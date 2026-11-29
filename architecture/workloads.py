"""Versioned search and held-out workloads for architecture evaluation."""

from dataclasses import dataclass
from typing import Callable

from architecture.model import drive, halt, jump


@dataclass(frozen=True)
class Workload:
    name: str
    split: str
    category: str
    protocol: str
    description: str
    program_factory: Callable[[], list[int]] | None = None
    max_cycles: int = 256
    validator: Callable[[list], None] | None = None


def uart_program(value: int, bit_clocks: int = 4) -> list[int]:
    bits = [0] + [(value >> bit) & 1 for bit in range(8)] + [1]
    return [drive(bit, bit_clocks) for bit in bits] + [halt()]


def validate_uart(trace: list, value: int, bit_clocks: int = 4) -> None:
    expected_bits = [0] + [(value >> bit) & 1 for bit in range(8)] + [1]
    expected = [bit for bit in expected_bits for _ in range(bit_clocks)]
    actual = [state.pin_out for state in trace[: len(expected)]]
    if actual != expected:
        raise AssertionError(f"UART waveform mismatch: {actual} != {expected}")
    if len(trace) != len(expected) + 1 or not trace[-1].halted:
        raise AssertionError("UART program did not halt on the expected cycle")


def square_wave_program() -> list[int]:
    # JUMP costs one clock, so the high DRIVE is one clock shorter.
    return [drive(0, 2), drive(1, 1), jump(0)]


def validate_square_wave(trace: list) -> None:
    expected = ([0, 0, 1, 1] * ((len(trace) + 3) // 4))[: len(trace)]
    actual = [state.pin_out for state in trace]
    if actual != expected:
        raise AssertionError(f"loop waveform mismatch: {actual} != {expected}")


SEARCH_WORKLOADS = (
    Workload(
        name="uart_tx_a5",
        split="search",
        category="asynchronous-serial",
        protocol="UART",
        description="Transmit 0xA5, 8N1, LSB first, four clocks per bit.",
        program_factory=lambda: uart_program(0xA5),
        validator=lambda trace: validate_uart(trace, 0xA5),
    ),
    Workload(
        name="uart_tx_3c",
        split="search",
        category="asynchronous-serial",
        protocol="UART",
        description="Reload and transmit 0x3C using the same engine.",
        program_factory=lambda: uart_program(0x3C),
        validator=lambda trace: validate_uart(trace, 0x3C),
    ),
    Workload(
        name="clock_loop",
        split="search",
        category="timed-output",
        protocol="generic",
        description="Generate a continuous two-low/two-high clock waveform.",
        program_factory=square_wave_program,
        max_cycles=64,
        validator=validate_square_wave,
    ),
)


# These entries define evaluation intent only. They deliberately contain no
# program generator so architecture search cannot tune against held-out code.
HELD_OUT_WORKLOADS = (
    Workload("jtag_shift", "held-out", "clocked-serial", "JTAG", "Shift a JTAG data register."),
    Workload("onewire_slot", "held-out", "open-drain", "1-Wire", "Generate and sample a 1-Wire time slot."),
    Workload("ws2812_byte", "held-out", "pulse-width", "WS2812", "Encode one byte using pulse widths."),
)


ALL_WORKLOADS = SEARCH_WORKLOADS + HELD_OUT_WORKLOADS
