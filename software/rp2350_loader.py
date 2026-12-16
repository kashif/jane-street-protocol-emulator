"""RP2350 Tiny Tapeout demo-board host loader for the v2 4-tile protocol emulator.

Works both on MicroPython (Tiny Tapeout RP2350 Commander / machine.SPI) and in
CPython simulations via a pluggable Transport interface.

Pin mapping on Tiny Tapeout demo board:
  ui_in[0] : host SPI MOSI (MSB-first, Mode 0: CPOL=0, CPHA=0)
  ui_in[1] : host SPI CS   (active low; hold high >= 4 system clocks between frames)
  ui_in[2] : host SPI SCLK (<= clk/6, e.g. <= 8 MHz at 50 MHz system clock; 1-4 MHz recommended)
  uo_out[7:0]  : selected 8-bit response register
  uio[7:0]     : programmable bidirectional protocol pins (hardware disjoint ownership across 4 tiles)
"""

from architecture.host_frames import (
    Response,
    fifo_clear_frame,
    frame_bytes_msb_first,
    load_begin_frame,
    load_commit_frame,
    program_frame,
    rx_pop_frame,
    select_frame,
    set_owner_frame,
    start_frame,
    stop_frame,
    sync_bypass_frame,
    tx_push_frame,
)


class FifoFull(RuntimeError):
    """Retry data[accepted:] after the consumer has made progress."""

    def __init__(self, accepted):
        self.accepted = accepted
        super().__init__("TX FIFO full after %d bytes" % accepted)


class RP2350DemoBoardTransport:
    """MicroPython transport for the Tiny Tapeout RP2350 demo board.

    Supply SPI and CS wired to ui[2], ui[0] and ui[1] respectively.
    """

    def __init__(self, spi, cs, read_uo_fn):
        self._spi = spi
        self._cs = cs
        self._read_uo = read_uo_fn
        self._cs.value(1)

    def send_frame(self, payload: bytes) -> None:
        if len(payload) != 4:
            raise ValueError("host SPI frames must be exactly 4 bytes")
        self._cs.value(0)
        try:
            self._spi.write(payload)
        finally:
            self._cs.value(1)

    def read_uo(self) -> int:
        return int(self._read_uo()) & 0xFF


class ProtocolEmulatorHost:
    """High-level controller for loading and operating all 4 protocol tiles."""

    def __init__(self, transport):
        self.transport = transport

    def send(self, frame: int) -> None:
        self.transport.send_frame(frame_bytes_msb_first(frame))

    def select(self, tile: int, resp) -> int:
        self.send(select_frame(tile, resp))
        return self.transport.read_uo()

    def set_owner(self, tile: int, mask: int) -> None:
        frame = set_owner_frame(tile, mask)
        if self.status(tile) & 0x80:
            raise RuntimeError("cannot change ownership while running")
        self.send(frame)
        if self.select(tile, Response.OWNER_MASK) != mask:
            raise RuntimeError("pin ownership rejected")

    def set_sync_bypass(self, mask: int) -> None:
        self.send(sync_bypass_frame(mask))

    def load_program(self, tile: int, words, *, verify: bool = True) -> int:
        """Transactionally load 16-bit instruction words into `tile` and commit."""
        begin = load_begin_frame(tile, len(words))
        frames = [program_frame(tile, addr, word) for addr, word in enumerate(words)]
        self.send(begin)
        for frame in frames:
            self.send(frame)
        self.send(load_commit_frame(tile))
        loader_status = self.select(tile, Response.LOADER)
        if verify and loader_status != 0x20:
            raise RuntimeError(
                f"tile {tile} program commit failed: loader_status=0x{loader_status:02X}"
            )
        return loader_status

    def tx_push(self, tile: int, data, *, max_polls=64) -> None:
        """Bound polling per byte. A single host must own the command bus."""
        if max_polls < 1:
            raise ValueError("max_polls must be positive")
        for index, byte in enumerate(data):
            frame = tx_push_frame(tile, int(byte))
            for _ in range(max_polls):
                status = self.status(tile)
                if not status & 0x10:
                    self.send(frame)
                    break
                if not status & 0x80:
                    raise FifoFull(index)
            else:
                raise FifoFull(index)

    def rx_pop(self, tile: int) -> int:
        if self.status(tile) & 0x02:
            raise RuntimeError("RX FIFO empty")
        return self._read_rx(tile)

    def _read_rx(self, tile):
        value = self.select(tile, Response.RX_DATA)
        self.send(rx_pop_frame(tile))
        return value

    def rx_drain(self, tile: int) -> list[int]:
        out: list[int] = []
        while (self.select(tile, Response.STATUS) & 0x02) == 0:
            out.append(self._read_rx(tile))
        return out

    def fifo_clear(self, tile: int, *, tx: bool = True, rx: bool = True) -> None:
        self.send(fifo_clear_frame(tile, tx=tx, rx=rx))

    def start(self, tile_mask: int) -> None:
        self.send(start_frame(tile_mask))

    def stop(self, tile_mask: int) -> None:
        self.send(stop_frame(tile_mask))

    def status(self, tile: int) -> int:
        return self.select(tile, Response.STATUS)
