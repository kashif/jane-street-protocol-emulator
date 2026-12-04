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

from __future__ import annotations

from typing import Protocol, Sequence

from architecture.v2_isa import (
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


class HostTransport(Protocol):
    """Minimal transport interface for 32-bit MSB-first Mode-0 SPI + 8-bit parallel readback."""

    def send_frame(self, payload: bytes) -> None:
        """Assert CS low, clock 4 big-endian bytes MSB-first (Mode 0), deassert CS high."""

    def read_uo(self) -> int:
        """Read the 8-bit parallel response bus uo_out[7:0]."""


class RP2350DemoBoardTransport:
    """MicroPython transport for the Tiny Tapeout RP2350 demo board.

    Example on the TT demo board (MicroPython REPL):
        from machine import Pin, SPI
        from ttboard.demoboard import DemoBoard
        tt = DemoBoard()
        tt.shuttle.tt_um_kashif_protocol_emulator.enable()
        tt.clock_project_PWM(50_000_000)
        transport = RP2350DemoBoardTransport(
            spi=SPI(0, baudrate=2_000_000, polarity=0, phase=0, bits=8, firstbit=SPI.MSB,
                    sck=Pin(10), mosi=Pin(9)),
            cs=Pin(11, Pin.OUT, value=1),
            read_uo_fn=lambda: int(tt.output_byte),
        )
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

    def __init__(self, transport: HostTransport):
        self.transport = transport

    def send(self, frame: int) -> None:
        self.transport.send_frame(frame_bytes_msb_first(frame))

    def select(self, tile: int, resp: Response) -> int:
        self.send(select_frame(tile, resp))
        return self.transport.read_uo()

    def set_owner(self, tile: int, mask: int) -> None:
        self.send(set_owner_frame(tile, mask))

    def set_sync_bypass(self, mask: int) -> None:
        self.send(sync_bypass_frame(mask))

    def load_program(self, tile: int, words: Sequence[int], *, verify: bool = True) -> int:
        """Transactionally load 16-bit instruction words into `tile` and commit."""
        self.send(load_begin_frame(tile, len(words)))
        for addr, word in enumerate(words):
            self.send(program_frame(tile, addr, word))
        self.send(load_commit_frame(tile))
        loader_status = self.select(tile, Response.LOADER)
        if verify and loader_status != 0x20:
            raise RuntimeError(
                f"tile {tile} program commit failed: loader_status=0x{loader_status:02X}"
            )
        return loader_status

    def tx_push(self, tile: int, data: Sequence[int] | bytes) -> None:
        for byte in data:
            self.send(tx_push_frame(tile, int(byte)))

    def rx_pop(self, tile: int) -> int:
        value = self.select(tile, Response.RX_DATA)
        self.send(rx_pop_frame(tile))
        return value

    def rx_drain(self, tile: int) -> list[int]:
        out: list[int] = []
        while (self.select(tile, Response.STATUS) & 0x02) == 0:
            out.append(self.rx_pop(tile))
        return out

    def fifo_clear(self, tile: int, *, tx: bool = True, rx: bool = True) -> None:
        self.send(fifo_clear_frame(tile, tx=tx, rx=rx))

    def start(self, tile_mask: int) -> None:
        self.send(start_frame(tile_mask))

    def stop(self, tile_mask: int) -> None:
        self.send(stop_frame(tile_mask))

    def status(self, tile: int) -> int:
        return self.select(tile, Response.STATUS)
