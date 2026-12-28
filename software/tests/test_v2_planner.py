"""Tests for optional OR-Tools CP-SAT elastic-bank, pin, and timing planner."""

import pytest

pytest.importorskip("ortools")

from software.v2_examples import (
    ethernet_10bt_frame_v2,
    i2c_write_driver,
    spi_fullduplex_driver,
    uart_rx_driver,
    uart_tx_driver,
    ws2812b_fifo_driver,
)
from software.v2_held_out import (
    can_nrz_stuffed_tx,
    jtag_read_idcode,
    onewire_reset_write_read,
    ps2_rx_v2,
    swd_read,
)
from software.v2_planner import (
    ProtocolSpec,
    equalize_branch_delays,
    pack_protocols,
    peephole_compact,
    solve_timing,
)
from architecture.v2_isa import encode_delay


def test_pack_four_concurrent_protocols_disjoint_pins_and_banks():
    specs = [
        ProtocolSpec("uart_tx", len(uart_tx_driver(clocks_per_tick=54)), 1),
        ProtocolSpec("uart_rx", len(uart_rx_driver(4, clocks_per_tick=54)), 1),
        ProtocolSpec("spi_m0", len(spi_fullduplex_driver(mode=0)), 4),
        ProtocolSpec("ws2812b", len(ws2812b_fifo_driver()), 1),
    ]
    sol = pack_protocols(specs)
    assert sol is not None
    assert len(sol) == 4
    # Verify pairwise disjoint pins and banks.
    seen_pins = 0
    seen_banks: set[int] = set()
    for a in sol:
        assert a.words <= a.capacity
        assert (seen_pins & a.owner_mask) == 0
        seen_pins |= a.owner_mask
        assert not (seen_banks & set(a.banks))
        seen_banks.update(a.banks)
    assert bin(seen_pins).count("1") == 7


def test_pack_jumbo_ethernet_plus_helper_uses_elastic_borrowing():
    # Measured 248 B jumbo 10BASE-T frame = 136 words (spans B0+B1+B2 = 160w).
    sol = pack_protocols([
        ProtocolSpec("jumbo_eth", 136, 2),
        ProtocolSpec("onewire", len(onewire_reset_write_read()), 1),
    ])
    assert sol is not None
    eth = next(a for a in sol if a.name == "jumbo_eth")
    ow = next(a for a in sol if a.name == "onewire")
    assert eth.tile == 0 and eth.banks == (0, 1, 2)
    assert ow.tile == 3 and ow.banks == (3,)


def test_pack_detects_infeasible_bank_and_pin_allocations():
    # Three 64-word programs cannot fit because only T0 and T2 have >=64w capacity.
    assert pack_protocols([
        ProtocolSpec("swd", len(swd_read()), 2),
        ProtocolSpec("can", len(can_nrz_stuffed_tx()), 1),
        ProtocolSpec("jtag", len(jtag_read_idcode()), 4),
    ]) is None
    # More than 8 total pins is infeasible.
    assert pack_protocols([
        ProtocolSpec("a", 16, 5),
        ProtocolSpec("b", 16, 4),
    ]) is None


def test_solve_timing_finds_exact_or_near_exact_dividers():
    # 50 MHz / (1 Mbps * 10 bit_ticks) = 5 clocks_per_tick exact (0% error).
    can = solve_timing(1_000_000, sys_clk_hz=50_000_000, min_bit_ticks=10, max_bit_ticks=10)
    assert can.clocks_per_tick == 5 and can.bit_ticks == 10 and can.error_pct == 0.0

    # 115200 baud @ 50 MHz: solver finds better-than-hand-picked error (< 0.5%).
    uart = solve_timing(115_200, sys_clk_hz=50_000_000, min_bit_ticks=8, max_bit_ticks=16)
    assert uart.error_pct < 0.5


def test_equalize_branch_delays_matches_can_padding():
    # Intra-byte loop path = 4 ticks shorter than byte-boundary path -> pad = [4, 0].
    target, pads = equalize_branch_delays([6, 10])
    assert target == 10
    assert pads == [4, 0]


def test_peephole_compact_folds_adjacent_delays():
    words = [encode_delay(5), encode_delay(7), 0xF000]
    compacted, saved = peephole_compact(words)
    assert saved == 1
    assert compacted == [encode_delay(12), 0xF000]
