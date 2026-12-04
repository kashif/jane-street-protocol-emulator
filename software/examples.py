"""Protocol workloads expressed using the provisional instruction set."""

from software.protocol_engine import assemble_instruction as insn


def uart_tx(value: int, *, pin: int = 0, bit_cycles: int = 8) -> list[int]:
    """Transmit one 8N1 UART byte, least-significant data bit first."""

    if not 0 <= value <= 0xFF:
        raise ValueError("UART value must fit eight bits")
    if not 0 <= pin <= 7:
        raise ValueError("pin must be in 0..7")
    mask = 1 << pin
    bits = [0, *((value >> bit) & 1 for bit in range(8)), 1]
    program = [insn("set_out", mask), insn("set_oe", mask)]
    program.extend(insn("set_out", mask if bit else 0, bit_cycles) for bit in bits)
    program.append(insn("halt"))
    return program


def uart_rx(*, pin: int = 0, bit_cycles: int = 8) -> list[int]:
    """Receive an 8N1 byte after detecting an idle-high to low start bit."""

    if not 0 <= pin <= 7:
        raise ValueError("pin must be in 0..7")
    if not 2 <= bit_cycles <= 11:
        raise ValueError("bit_cycles must be in 2..11 for this example")
    mask = 1 << pin
    # wait_mask consumes cycle 0 of the start bit, so delay B + B//2 - 1
    # cycles to sample near the center of data bit 0.
    first_sample_delay = bit_cycles + bit_cycles // 2 - 1
    program = [
        insn("set_oe", 0),
        insn("set_expect", mask),
        insn("wait_mask", mask),
        insn("set_expect", 0),
        insn("wait_mask", mask),
        insn("delay", duration=first_sample_delay),
    ]
    program.extend(insn("shift_in", pin, bit_cycles) for _ in range(8))
    program.extend((insn("push_rx"), insn("halt")))
    return program


def uart_tx_fifo(count: int, *, pin: int = 0, bit_cycles: int = 8) -> list[int]:
    """Transmit `count` 8N1 UART bytes pulled from the TX FIFO."""

    if not 1 <= count <= 255:
        raise ValueError("count must be in 1..255")
    if not 0 <= pin <= 7:
        raise ValueError("pin must be in 0..7")
    if not 2 <= bit_cycles <= 16:
        raise ValueError("bit_cycles must be in 2..16")
    mask = 1 << pin
    program = [
        insn("set_out", mask),
        insn("set_oe", mask, bit_cycles),
        insn("set_loop", count),
    ]
    byte_loop = len(program)
    program.extend((
        insn("load_tx"),
        insn("set_out", 0, bit_cycles),
        *(insn("shift_out", pin, bit_cycles) for _ in range(8)),
        insn("set_out", mask, max(1, bit_cycles - 2)),
        insn("loop_jnz", byte_loop),
        insn("set_out", mask, bit_cycles),
        insn("halt"),
    ))
    return program


def spi_mode0_tx(
    value: int,
    *,
    mosi_pin: int = 0,
    sclk_pin: int = 1,
    half_period_cycles: int = 2,
) -> list[int]:
    """Transmit one byte MSB first as an SPI mode-0 controller."""

    if not 0 <= value <= 0xFF:
        raise ValueError("SPI value must fit eight bits")
    if mosi_pin == sclk_pin or not 0 <= mosi_pin <= 7 or not 0 <= sclk_pin <= 7:
        raise ValueError("MOSI and SCLK must be distinct pins in 0..7")
    mosi = 1 << mosi_pin
    sclk = 1 << sclk_pin
    program = [insn("set_out", 0), insn("set_oe", mosi | sclk)]
    for bit_index in reversed(range(8)):
        data = mosi if (value >> bit_index) & 1 else 0
        program.append(insn("set_out", data, half_period_cycles))
        program.append(insn("set_out", data | sclk, half_period_cycles))
    program.extend((insn("set_out", 0), insn("halt")))
    return program


def i2c_write(
    value: int,
    *,
    sda_pin: int = 0,
    scl_pin: int = 1,
    phase_cycles: int = 2,
    stretch_timeout: int = 16,
) -> list[int]:
    """Write one I2C byte and sample ACK using open-drain pin enables."""

    if not 0 <= value <= 0xFF:
        raise ValueError("I2C value must fit eight bits")
    if sda_pin == scl_pin or not 0 <= sda_pin <= 7 or not 0 <= scl_pin <= 7:
        raise ValueError("SDA and SCL must be distinct pins in 0..7")
    if not 1 <= stretch_timeout <= 16:
        raise ValueError("stretch_timeout must be in 1..16")
    sda = 1 << sda_pin
    scl = 1 << scl_pin
    program = [
        insn("set_out", 0),
        insn("set_oe", 0),
        insn("set_oe", sda, phase_cycles),
    ]
    for bit_index in reversed(range(8)):
        drive_sda = 0 if (value >> bit_index) & 1 else sda
        program.extend(
            (
                insn("set_oe", scl | drive_sda, phase_cycles),
                insn("set_oe", drive_sda),
                insn("set_expect", scl),
                insn("wait_mask", scl, stretch_timeout),
                insn("delay", duration=phase_cycles),
            )
        )
    program.extend(
        (
            insn("set_oe", scl, phase_cycles),
            insn("set_oe", 0),
            insn("set_expect", scl),
            insn("wait_mask", scl, stretch_timeout),
            insn("sample", sda, phase_cycles),
            insn("set_oe", scl, phase_cycles),
            insn("set_oe", sda, phase_cycles),
            insn("set_oe", 0, phase_cycles),
            insn("halt"),
        )
    )
    return program
