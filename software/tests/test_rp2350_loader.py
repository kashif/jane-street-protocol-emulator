"""Unit tests for the RP2350 MSB-first Mode-0 host loader."""

import pytest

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
from software.rp2350_loader import ProtocolEmulatorHost
from software.v2_examples import uart_tx_driver


class FakeTransport:
    def __init__(self, responses: list[int] | None = None):
        self.frames: list[bytes] = []
        self._responses = list(responses or [0x20])

    def send_frame(self, payload: bytes) -> None:
        assert len(payload) == 4
        self.frames.append(payload)

    def read_uo(self) -> int:
        return self._responses.pop(0) if len(self._responses) > 1 else self._responses[0]


def test_load_program_emits_exact_msb_first_transactional_sequence():
    prog = uart_tx_driver(pin=0, clocks_per_tick=54, bit_ticks=8)
    tr = FakeTransport([0x20])
    host = ProtocolEmulatorHost(tr)

    loader = host.load_program(0, prog)
    assert loader == 0x20

    expected = [frame_bytes_msb_first(load_begin_frame(0, len(prog)))]
    expected.extend(
        frame_bytes_msb_first(program_frame(0, addr, word)) for addr, word in enumerate(prog)
    )
    expected.append(frame_bytes_msb_first(load_commit_frame(0)))
    expected.append(frame_bytes_msb_first(select_frame(0, Response.LOADER)))
    assert tr.frames == expected


def test_load_program_raises_on_commit_error():
    tr = FakeTransport([0x80])
    host = ProtocolEmulatorHost(tr)
    with pytest.raises(RuntimeError, match="0x80"):
        host.load_program(1, [0xF000])


def test_host_control_and_rx_drain():
    # STATUS=0x00 (not empty), RX_DATA=0xAB, STATUS=0x00, RX_DATA=0xCD, STATUS=0x02 (empty)
    tr = FakeTransport([0, 0x0C, 0, 0, 0x00, 0xAB, 0x00, 0xCD, 0x02])
    host = ProtocolEmulatorHost(tr)

    host.set_owner(1, 0x0C)
    host.set_sync_bypass(0x01)
    host.fifo_clear(1, tx=True, rx=True)
    host.tx_push(1, b"\x12\x34")
    host.start(0b0011)
    host.stop(0b0010)
    drained = host.rx_drain(1)

    assert drained == [0xAB, 0xCD]
    assert tr.frames[:11] == [
        frame_bytes_msb_first(select_frame(1, Response.STATUS)),
        frame_bytes_msb_first(set_owner_frame(1, 0x0C)),
        frame_bytes_msb_first(select_frame(1, Response.OWNER_MASK)),
        frame_bytes_msb_first(sync_bypass_frame(0x01)),
        frame_bytes_msb_first(fifo_clear_frame(1, tx=True, rx=True)),
        frame_bytes_msb_first(select_frame(1, Response.STATUS)),
        frame_bytes_msb_first(tx_push_frame(1, 0x12)),
        frame_bytes_msb_first(select_frame(1, Response.STATUS)),
        frame_bytes_msb_first(tx_push_frame(1, 0x34)),
        frame_bytes_msb_first(start_frame(0b0011)),
        frame_bytes_msb_first(stop_frame(0b0010)),
    ]
    assert frame_bytes_msb_first(rx_pop_frame(1)) in tr.frames


def test_running_fifo_backpressure_and_timeout():
    from software.rp2350_loader import FifoFull

    tr = FakeTransport([0x90, 0x80, 0x90])
    host = ProtocolEmulatorHost(tr)
    with pytest.raises(FifoFull) as error:
        host.tx_push(0, b"ab", max_polls=2)
    assert error.value.accepted == 1
    assert tr.frames.count(frame_bytes_msb_first(tx_push_frame(0, 97))) == 1
    assert frame_bytes_msb_first(tx_push_frame(0, 98)) not in tr.frames


def test_bad_word_preserves_current_program():
    tr = FakeTransport()
    with pytest.raises(ValueError):
        ProtocolEmulatorHost(tr).load_program(0, [0, 65536])
    assert not tr.frames
