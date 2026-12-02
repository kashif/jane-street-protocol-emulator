"""Protocol examples built from the same programmable symbol stream."""

from software.held_out import _hold
from software.protocol_engine import assemble_instruction as insn, validate_program
from software.symbol_stream import symbol_stream


def ws2812b_stream_pixel(grb: bytes) -> list[int]:
    """Transmit one WS2812B-V5/W GRB pixel at a 50 MHz system clock."""
    if len(grb) != 3:
        raise ValueError("the WS2812B example requires three GRB bytes")
    # WS2812B sends MSB first. Reverse the bits for the generic LSB-first stream.
    data = bytes(sum((byte >> bit & 1) << (7 - bit) for bit in range(8)) for byte in grb)
    program = [
        insn("set_oe", 1),
        *symbol_stream(data, pins=(0, 1), zero=((1, 15), (0, 48)), one=((1, 32), (0, 31))),
    ]
    _hold(program, 15_000)
    program.append(insn("halt"))
    return validate_program(program)
