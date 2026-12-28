"""Frostbite-style Pareto scorecard comparing Hardened v1 vs Candidate v2."""

from dataclasses import dataclass

from software.ethernet_10bt import minimum_frame_program as v1_eth
from software.examples import i2c_write as v1_i2c, spi_mode0_tx as v1_spi, uart_tx_fifo as v1_uart_tx
from software.stream_examples import ws2812b_stream_pixel as v1_ws2812
from software.v2_examples import (
    ethernet_10bt_frame_v2,
    i2c_write_driver,
    spi_fullduplex_driver,
    uart_rx_driver,
    uart_tx_driver,
    ws2812b_fifo_driver,
)
from software.ps2 import receive_frame as v1_ps2
from software.v2_held_out import (
    can_nrz_stuffed_tx,
    jtag_read_idcode,
    onewire_reset_write_read,
    ps2_rx_v2,
    swd_read,
)


@dataclass(frozen=True)
class ScorecardRow:
    workload: str
    v1_words: str
    v2_words: str
    v1_capability: str
    v2_capability: str


def build_scorecard() -> list[ScorecardRow]:
    payload46 = bytes((37 * i + 19) % 256 for i in range(46))
    return [
        ScorecardRow(
            "UART full-duplex (115200 baud @ 50 MHz)",
            f"{len(v1_uart_tx(4))} (TX only, >=3.1 Mbaud)",
            f"{len(uart_tx_driver(clocks_per_tick=54))} + {len(uart_rx_driver(8, clocks_per_tick=54))} (2 tiles)",
            "Single-engine, no prescaler",
            "Concurrent TX+RX, 115200 baud, FIFO-fed",
        ),
        ScorecardRow(
            "SPI controller (multi-byte full-duplex)",
            f"{len(v1_spi(0x96))} (1 constant byte TX)",
            f"{len(spi_fullduplex_driver(mode=0))} (8 bytes prefilled, Modes 0-3)",
            "Unrolled literal TX only",
            "Full-duplex MSB FIFO burst, Modes 0-3",
        ),
        ScorecardRow(
            "I2C write (clock stretch + NACK abort)",
            f"{len(v1_i2c(0xA5))} (1 constant byte)",
            f"{len(i2c_write_driver())} (multi-byte FIFO)",
            "Unrolled literal, no NACK branch",
            "Open-drain FIFO burst + NACK STOP",
        ),
        ScorecardRow(
            "WS2812B LED strip (50 MHz)",
            f"{len(v1_ws2812(bytes((0x96, 0x35, 0xA7))))} (1 static pixel)",
            f"{len(ws2812b_fifo_driver())} (FIFO latches on empty)",
            "Inline static 1-pixel data",
            "Reusable FIFO TX_BYTE serializer",
        ),
        ScorecardRow(
            "10BASE-T Ethernet frame (50 MHz)",
            f"{len(v1_eth(payload46, 50))} words (64B min only)",
            f"{len(ethernet_10bt_frame_v2(payload46, 50))} words (up to 248B via elastic banks)",
            "Fixed 64-word store (13 words free)",
            "192w elastic pool (64+32+64+32, up to 192w on Tile 0)",
        ),
        ScorecardRow(
            "[Held-out] PS/2 keyboard RX (odd parity + framing)",
            f"{len(v1_ps2())} words (parity checked on host only)",
            f"{len(ps2_rx_v2())} words (fits 32w bank, on-chip parity & stop reject)",
            "No on-chip parity/framing branch",
            "On-chip start/odd-parity/stop validation",
        ),
        ScorecardRow(
            "[Held-out] ARM SWD 32-bit read + WAIT retry",
            "Unsupported (no conditional branch)",
            f"{len(swd_read())} words (single 64w bank, 0 RTL changes)",
            "Cannot branch on ACK[2:0]",
            "Turnaround + OK/WAIT-retry/FAULT + parity",
        ),
        ScorecardRow(
            "[Held-out] CAN 2.0A dynamic 5-bit stuffing",
            "Unsupported (no bit branch/open-drain shift)",
            f"{len(can_nrz_stuffed_tx())} words (single 64w bank, 0 RTL changes)",
            "Cannot dynamically stuff FIFO stream",
            "Zero-jitter 1 Mbps open-drain NRZ stuffing",
        ),
        ScorecardRow(
            "[Held-out] 1-Wire reset/presence + 1B wr/rd",
            "Partial (no dynamic open-drain presence branch)",
            f"{len(onewire_reset_write_read())} words (single 32w bank, 0 RTL changes)",
            "No open-drain shift or presence capture",
            "Open-drain reset/presence + LSB write/read",
        ),
        ScorecardRow(
            "[Held-out] JTAG TAP IDCODE read (IEEE 1149.1)",
            "63 words (fixed 1-byte limit)",
            f"{len(jtag_read_idcode())} words (single 64w bank, 0 RTL changes)",
            "Near 64w limit on arbitrary 32-bit shift",
            "5x TLR -> Shift-DR -> 32-bit TDO -> Exit1-DR",
        ),
    ]


def main() -> None:
    print("| Workload | Hardened v1 (modeled) | Candidate v2 (modeled) | v1 limit | v2 capability |")
    print("|---|---|---|---|---|")
    for row in build_scorecard():
        print(f"| {row.workload} | {row.v1_words} | {row.v2_words} | {row.v1_capability} | {row.v2_capability} |")


if __name__ == "__main__":
    main()
