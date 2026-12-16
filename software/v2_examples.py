"""Reusable FIFO-driven protocol drivers for the v2 dual-tile architecture."""

from zlib import crc32

from architecture.v2_isa import JmpCond
from software.v2_assembler import ProgramBuilder


def uart_tx_driver(*, pin: int = 0, clocks_per_tick: int = 1, bit_ticks: int = 8) -> list[int]:
    """Drain all bytes from TX FIFO as 8N1 UART frames.

    Example: at 50 MHz, clocks_per_tick=54 and bit_ticks=8 yields 115,741 baud (0.47% error).
    """
    mask = 1 << pin
    b = ProgramBuilder()
    b.set_div(clocks_per_tick)
    b.set_out(mask)
    b.set_oe(mask, dur=bit_ticks)
    b.label("next_byte")
    b.jmp("done", JmpCond.TX_EMPTY)
    b.load_tx()
    b.set_out(0, dur=bit_ticks)  # start bit
    b.set_loop(8, reg=0)
    b.label("bit_loop")
    b.shift_out(pin, dur=bit_ticks - 1)  # +1 tick for loop_jnz = bit_ticks
    b.loop_jnz("bit_loop", reg=0)
    b.set_out(mask, dur=max(1, bit_ticks - 2))  # +2 ticks (jmp + load_tx) = bit_ticks stop bit
    b.jmp("next_byte")
    b.label("done")
    b.set_out(mask, dur=bit_ticks)
    b.halt()
    return b.build()


def uart_rx_driver(
    count: int,
    *,
    pin: int = 1,
    clocks_per_tick: int = 1,
    bit_ticks: int = 8,
) -> list[int]:
    """Receive `count` 8N1 UART bytes into the RX FIFO."""
    if not 1 <= count <= 255:
        raise ValueError("count must be in 1..255")
    mask = 1 << pin
    b = ProgramBuilder()
    b.set_div(clocks_per_tick)
    b.set_oe(0)
    b.set_loop(count, reg=1)
    b.label("next_byte")
    b.set_expect(mask)
    b.wait_mask(mask)  # idle high
    b.set_expect(0)
    b.wait_mask(mask)  # start bit falling edge (consumes tick 0 of start bit)
    b.delay(bit_ticks + bit_ticks // 2 - 2)  # +1 tick for set_loop = center of bit 0
    b.set_loop(8, reg=0)
    b.label("bit_loop")
    b.shift_in(pin, dur=bit_ticks - 1)  # +1 tick for loop_jnz = bit_ticks
    b.loop_jnz("bit_loop", reg=0)
    b.push_rx()
    b.loop_jnz("next_byte", reg=1)
    b.halt()
    return b.build()


def spi_fullduplex_driver(
    *,
    mosi_pin: int = 0,
    miso_pin: int = 1,
    sclk_pin: int = 2,
    cs_pin: int = 3,
    mode: int = 0,
    clocks_per_tick: int = 1,
    half_ticks: int = 2,
) -> list[int]:
    """Reusable full-duplex SPI controller (Modes 0..3) draining TX FIFO into RX FIFO."""
    if mode not in (0, 1, 2, 3):
        raise ValueError("SPI mode must be 0..3")
    cpol = (mode >> 1) & 1
    cpha = mode & 1
    mosi, sclk, cs = 1 << mosi_pin, 1 << sclk_pin, 1 << cs_pin
    idle_clk = sclk if cpol else 0
    first_clk = cpol ^ cpha
    second_clk = 1 - first_clk

    b = ProgramBuilder()
    b.set_div(clocks_per_tick)
    b.set_shift_cfg(msb_first=True)
    b.set_out(cs | idle_clk)
    b.set_oe(mosi | sclk | cs, dur=2)
    b.set_out(idle_clk, dur=2)  # assert CS low
    b.label("next_byte")
    b.jmp("done", JmpCond.TX_EMPTY)
    b.load_tx()
    b.set_loop(8, reg=0)
    b.label("bit_loop")
    b.shift_out(mosi_pin, dur=half_ticks, clk_pin=sclk_pin, clk_val=first_clk)
    b.shift_in(miso_pin, dur=max(1, half_ticks - 1), clk_pin=sclk_pin, clk_val=second_clk)
    b.loop_jnz("bit_loop", reg=0)
    b.push_rx()
    b.jmp("next_byte")
    b.label("done")
    b.set_out(idle_clk, dur=2)
    b.set_out(cs | idle_clk, dur=2)  # release CS high
    b.halt()
    return b.build()


def i2c_write_driver(
    *,
    sda_pin: int = 0,
    scl_pin: int = 1,
    clocks_per_tick: int = 1,
    phase_ticks: int = 2,
    stretch_timeout: int = 15,
) -> list[int]:
    """Reusable open-drain I2C multi-byte writer with clock stretching & conditional NACK abort."""
    sda, scl = 1 << sda_pin, 1 << scl_pin
    b = ProgramBuilder()
    b.set_div(clocks_per_tick)
    b.set_shift_cfg(msb_first=True, open_drain=True, sideset_open_drain=True)
    b.set_pin_mask(sda)
    b.set_out(0)
    b.set_oe(0, dur=phase_ticks)
    b.set_oe(sda, dur=phase_ticks)  # START: pull SDA low while SCL high
    b.label("next_byte")
    b.jmp("stop", JmpCond.TX_EMPTY)
    b.load_tx()
    b.set_loop(8, reg=0)
    b.label("bit_loop")
    # Drive SDA from MSB while holding SCL low (open-drain clk_val=0 -> pull SCL low).
    b.shift_out(sda_pin, dur=phase_ticks, clk_pin=scl_pin, clk_val=0)
    # Release SCL (clk_val=1 -> release SCL OE) while keeping SDA untouched:
    # We use set_expect + wait_mask after releasing SCL via shift_in side-set.
    b.shift_in(sda_pin, dur=1, clk_pin=scl_pin, clk_val=1)
    b.set_expect(scl)
    b.wait_mask(scl, timeout=stretch_timeout)
    b.jmp("stop", JmpCond.TIMEOUT)
    b.delay(phase_ticks)
    b.loop_jnz("bit_loop", reg=0)
    # 9th clock: pull SCL low, release SDA, release SCL, wait for stretch, sample ACK.
    b.set_oe(scl, dur=phase_ticks)
    b.set_oe(0)
    b.set_expect(scl)
    b.wait_mask(scl, timeout=stretch_timeout)
    b.jmp("stop", JmpCond.TIMEOUT)
    b.sample(sda, dur=phase_ticks)
    b.set_oe(scl, dur=phase_ticks)
    # If SDA sampled high (NACK), abort remaining TX bytes and issue STOP!
    b.jmp("stop", JmpCond.SAMPLE_NZ)
    b.jmp("next_byte")
    b.label("stop")
    b.set_oe(scl | sda, dur=phase_ticks)
    b.set_oe(sda, dur=phase_ticks)
    b.set_oe(0, dur=phase_ticks)
    b.halt()
    return b.build()


def ws2812b_fifo_driver(*, pin: int = 0, dummy_pin: int = 7) -> list[int]:
    """Transmit prefilled FIFO bytes, latching on empty."""
    return _ws2812b_program(pin, dummy_pin, None)


def ws2812b_frame(grb: bytes, *, pin: int = 0, dummy_pin: int = 7) -> list[int]:
    """Preload up to 85 pixels for uninterrupted playback at 50 MHz."""
    if not grb or len(grb) % 3 or len(grb) > 255:
        raise ValueError("expected 1..85 complete GRB pixels")
    return _ws2812b_program(pin, dummy_pin, grb)


def _ws2812b_program(pin, dummy_pin, grb):
    b = ProgramBuilder()
    b.set_shift_cfg(msb_first=True)
    b.set_out(0)
    b.set_oe(1 << pin)
    b.configure_symbols(
        pins=(pin, dummy_pin),
        zero=((1, 15), (0, 48)),  # 300 ns high, 960 ns low
        one=((1, 32), (0, 31)),   # 640 ns high, 620 ns low
    )
    if grb is None:
        b.label("next_byte")
        b.jmp("latch", JmpCond.TX_EMPTY)
        b.load_tx()
        b.symbol_stream_tx_byte()
        b.jmp("next_byte")
        b.label("latch")
    else:
        # INLINE consumes bit 0 first, WS2812B sends the MSB first.
        b.symbol_stream_inline(bytes(int(f"{byte:08b}"[::-1], 2) for byte in grb))
    b.delay(15_000)  # 300 us reset latch at 50 MHz (only 4 DELAY instructions!)
    b.halt()
    return b.build()


def ethernet_10bt_frame_v2(payload: bytes, clock_mhz: int = 50) -> list[int]:
    """Full minimum 64-byte 10BASE-T MAC frame + FCS + TP_IDL + 96-bit IFG."""
    if len(payload) != 46:
        raise ValueError("minimum Ethernet frame requires 46 payload bytes")
    if clock_mhz not in (40, 50):
        raise ValueError("clock_mhz must be 40 or 50")
    first = (clock_mhz + 10) // 20
    second = clock_mhz // 10 - first
    sync = b"\x55" * 7 + b"\xD5"
    header = bytes.fromhex("ffffffffffff 020000000001 88b5")
    body = header + payload
    frame = sync + body + crc32(body).to_bytes(4, "little")

    b = ProgramBuilder()
    b.set_oe(0b11)
    b.configure_symbols(
        pins=(0, 1),
        zero=((1, first), (2, second)),
        one=((2, first), (1, second)),
    )
    b.symbol_stream_inline(frame)
    b.set_out(1, dur=(clock_mhz + 3) // 4)  # TP_IDL positive trailer
    b.set_out(0)
    b.delay(96 * (first + second) - 1)  # 96-bit IFG in ONE instruction!
    b.halt()
    return b.build()
