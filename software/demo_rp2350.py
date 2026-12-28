"""End-to-end 4-tile demo script for the Tiny Tapeout RP2350 demo board.

Demonstrates loading and running four independent protocols simultaneously on
disjoint bidirectional pins using the frozen v2 cluster:
  - Tile 0 (uio[0]):      UART TX (115,741 baud @ 50 MHz)
  - Tile 1 (uio[1]):      UART RX (115,741 baud @ 50 MHz, 2-FF synced)
  - Tile 2 (uio[5:2]):    Full-duplex SPI Mode 0 controller
  - Tile 3 (uio[6]):      WS2812B LED pixel transmitter (1 GRB pixel)

In MicroPython on the Tiny Tapeout RP2350 demo board, call `run_demo(transport)`
with an `RP2350DemoBoardTransport` wired to `ui_in[0]` (MOSI), `ui_in[1]` (CS_n),
and `ui_in[2]` (SCLK).
"""

from software.rp2350_loader import ProtocolEmulatorHost
from software.v2_examples import (
    spi_fullduplex_driver,
    uart_rx_driver,
    uart_tx_driver,
    ws2812b_fifo_driver,
)


def configure_four_tile_demo(
    host: ProtocolEmulatorHost,
    *,
    uart_payload: bytes = b"JS!",
    spi_payload: bytes = b"\x96\xA5",
    ws2812_grb: bytes = b"\x00\x20\x10",
    uart_clocks_per_tick: int = 54,
    uart_bit_ticks: int = 8,
    spi_half_ticks: int = 2,
) -> dict[str, int]:
    """Assign disjoint pin masks, load all 4 tiles, push TX data, and return word counts."""
    # Release T0's reset default (0xFF) before assigning disjoint masks to T1..T3.
    host.set_owner(0, 0x01)  # uio[0]: UART TX
    host.set_owner(1, 0x02)  # uio[1]: UART RX (samples uio[0] if externally looped back)
    host.set_owner(2, 0x3C)  # uio[5:2]: SPI Mode 0 (MOSI/MISO/SCLK/CS)
    host.set_owner(3, 0x40)  # uio[6]: WS2812B data

    programs = {
        0: uart_tx_driver(pin=0, clocks_per_tick=uart_clocks_per_tick, bit_ticks=uart_bit_ticks),
        1: uart_rx_driver(
            len(uart_payload), pin=0, clocks_per_tick=uart_clocks_per_tick, bit_ticks=uart_bit_ticks
        ),
        2: spi_fullduplex_driver(
            mosi_pin=2, miso_pin=3, sclk_pin=4, cs_pin=5, mode=0, half_ticks=spi_half_ticks
        ),
        3: ws2812b_fifo_driver(pin=6),
    }
    for tile, words in programs.items():
        host.fifo_clear(tile, tx=True, rx=True)
        host.load_program(tile, words)

    host.tx_push(0, uart_payload)
    host.tx_push(2, spi_payload)
    host.tx_push(3, ws2812_grb)
    return {f"tile{t}": len(words) for t, words in programs.items()}


def run_demo(transport, **kwargs) -> dict[str, object]:
    """Load, start all 4 tiles on the exact same clock edge, and return loaded sizes."""
    host = ProtocolEmulatorHost(transport)
    sizes = configure_four_tile_demo(host, **kwargs)
    # Start Tiles 0, 1, 2, and 3 simultaneously with a single START frame.
    host.start(0b1111)
    return {"word_counts": sizes, "status_after_start": [host.status(t) for t in range(4)]}
