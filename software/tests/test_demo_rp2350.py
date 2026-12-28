"""Tests for the runnable 4-tile RP2350 demo script."""

from architecture.host_frames import Command, Response
from software.demo_rp2350 import configure_four_tile_demo, run_demo
from software.rp2350_loader import ProtocolEmulatorHost


class RecordingDemoTransport:
    """Minimal fake transport that models owner_mask, loader status, and STATUS flags."""

    def __init__(self):
        self.frames: list[tuple[Command, int, int]] = []
        self.owners = [0xFF, 0x00, 0x00, 0x00]
        self.loader = [0x00, 0x00, 0x00, 0x00]
        self.status = [0x0A, 0x0A, 0x0A, 0x0A]
        self._sel_tile = 0
        self._sel_resp = Response.STATUS

    def send_frame(self, payload: bytes) -> None:
        assert len(payload) == 4
        word = int.from_bytes(payload, "big")
        cmd = Command(word >> 28)
        tile = (word >> 26) & 0x3
        data = word & 0x03FFFFFF
        self.frames.append((cmd, tile, data))
        if cmd == Command.SET_OWNER:
            others = 0
            for idx, mask in enumerate(self.owners):
                if idx != tile:
                    others |= mask
            if (data & others) == 0:
                self.owners[tile] = data & 0xFF
        elif cmd == Command.LOAD_COMMIT:
            self.loader[tile] = 0x20
        elif cmd == Command.START:
            mask = data & 0xF
            for t in range(4):
                if (mask >> t) & 1:
                    self.status[t] = 0x80  # running
        elif cmd == Command.SELECT:
            self._sel_tile = tile
            self._sel_resp = Response(data & 0x7)

    def read_uo(self) -> int:
        if self._sel_resp == Response.OWNER_MASK:
            return self.owners[self._sel_tile]
        if self._sel_resp == Response.LOADER:
            return self.loader[self._sel_tile]
        return self.status[self._sel_tile]


def test_four_tile_demo_loads_disjoint_owners_and_starts_simultaneously():
    tr = RecordingDemoTransport()
    result = run_demo(tr, uart_payload=b"OK", spi_payload=b"\x96\xA5", ws2812_grb=b"\x01\x02\x03")

    assert tr.owners == [0x01, 0x02, 0x3C, 0x40]
    assert tr.loader == [0x20, 0x20, 0x20, 0x20]
    assert result["word_counts"]["tile0"] <= 64
    assert result["word_counts"]["tile1"] <= 32
    assert result["word_counts"]["tile2"] <= 64
    assert result["word_counts"]["tile3"] <= 32
    assert result["status_after_start"] == [0x80, 0x80, 0x80, 0x80]
    assert (Command.START, 0, 0b1111) in tr.frames


def test_configure_four_tile_demo_fits_in_elastic_bank_limits():
    tr = RecordingDemoTransport()
    sizes = configure_four_tile_demo(ProtocolEmulatorHost(tr))
    assert sizes["tile0"] + sizes["tile1"] + sizes["tile2"] + sizes["tile3"] <= 192
