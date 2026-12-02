"""Assemble packed data and a programmable two-phase symbol table."""

from software.protocol_engine import validate_program
from software.timed_pair import select_pair


def symbol_stream(
    data: bytes,
    *,
    pins: tuple[int, int],
    zero: tuple[tuple[int, int], tuple[int, int]],
    one: tuple[tuple[int, int], tuple[int, int]],
) -> list[int]:
    """Emit packed bytes LSB first. Each phase is a (pair value, clocks) tuple."""
    if not 1 <= len(data) <= 255:
        raise ValueError("the symbol stream requires 1..255 bytes")
    if len(zero) != 2 or len(one) != 2:
        raise ValueError("each bit value requires exactly two phases")
    levels, durations = 0, []
    for index, (level, clocks) in enumerate((*zero, *one)):
        if not 0 <= level <= 3 or not 1 <= clocks <= 256:
            raise ValueError("a symbol phase requires a two-bit value and 1..256 clocks")
        levels |= level << (2 * index)
        durations.append(((0xE9 + index) << 8) | (clocks - 1))
    packed = [
        int.from_bytes(data[index:index + 2], "little")
        for index in range(0, len(data), 2)
    ]
    return validate_program([
        select_pair(*pins), 0xE200 | levels, *durations, 0xE300 | len(data), *packed,
    ])
