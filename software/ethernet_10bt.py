"""10 Mbit/s Manchester digital waveform experiments on two GPIO latches."""

from itertools import groupby
from zlib import crc32

from software.held_out import _hold
from software.protocol_engine import PROGRAM_WORDS, assemble_instruction as insn, validate_program
from software.symbol_stream import symbol_stream


SYNC = b"\x55" * 7 + b"\xD5"
POSITIVE, NEGATIVE = 1, 2  # Positive pin uio[0], negative pin uio[1].


def _lsb_bits(data: bytes):
    return [byte >> bit & 1 for byte in data for bit in range(8)]


def _half_clocks(clock_mhz: int) -> tuple[int, int]:
    if clock_mhz not in (40, 50):
        raise ValueError("the Manchester experiment supports 40 or 50 MHz")
    first = (clock_mhz + 10) // 20
    return first, clock_mhz // 10 - first


def _encode(data: bytes, clock_mhz: int, *, compress: bool) -> list[int]:
    first, second = _half_clocks(clock_mhz)
    if data[:8] != SYNC:
        raise ValueError("a study packet must begin with the Ethernet preamble and SFD")
    program = [insn("set_oe", 3)]

    def literal(bits):
        levels = []
        for bit in bits:
            a, b = (NEGATIVE, POSITIVE) if bit else (POSITIVE, NEGATIVE)
            levels.extend([a] * first)
            levels.extend([b] * second)
        for level, run in groupby(levels):
            clocks = sum(1 for _ in run)
            program.append(insn("set_out", level, duration=clocks))

    # The first 62 bits repeat 10. The loop branch consumes the last
    # clock of the second bit's negative half, maintaining exact bit timing.
    program.append(insn("set_loop", 31))
    address = len(program)
    program.extend((
        insn("set_out", NEGATIVE, duration=first),
        insn("set_out", POSITIVE, duration=first + second),
        insn("set_out", NEGATIVE, duration=second - 1),
        insn("loop_jnz", address),
    ))
    remaining = _lsb_bits(data)[62:]
    pending = []
    for bit, run in groupby(remaining):
        count = sum(1 for _ in run)
        if not compress or count < 4:
            pending.extend([bit] * count)
            continue
        literal(pending)
        pending.clear()
        a, b = (NEGATIVE, POSITIVE) if bit else (POSITIVE, NEGATIVE)
        while count >= 4 and len(program) + 3 < PROGRAM_WORDS:
            # Use one clock from the first bit for SET_LOOP and one
            # clock per subsequent bit for LOOP_JNZ.
            repeat = min(count, 256)
            program.extend((
                insn("set_out", a, duration=first),
                insn("set_out", b, duration=second - 1),
                insn("set_loop", repeat - 1),
            ))
            address = len(program)
            program.extend((
                insn("set_out", a, duration=first),
                insn("set_out", b, duration=second - 1),
                insn("loop_jnz", address),
            ))
            count -= repeat
        pending.extend([bit] * count)
    literal(pending)
    program.append(insn("halt"))
    return program


def preamble_sfd(clock_mhz: int = 50) -> list[int]:
    """Assemble seven 0x55 octets and the 0xD5 delimiter for the real engine."""
    return validate_program(_encode(SYNC, clock_mhz, compress=False))


def minimum_frame(payload: bytes) -> bytes:
    """Return one 64-byte MAC test frame with a 46-byte payload and FCS."""
    if len(payload) != 46:
        raise ValueError("the minimum-frame experiment requires 46 payload bytes")
    header = bytes.fromhex("ffffffffffff 020000000001 88b5")
    body = header + payload
    return body + crc32(body).to_bytes(4, "little")


def frame_study_words(payload: bytes, *, compress: bool = True) -> list[int]:
    """Return model-study words, including programs larger than the real store."""
    return _encode(SYNC + minimum_frame(payload), 50, compress=compress)


def minimum_frame_program(payload: bytes, clock_mhz: int = 50) -> list[int]:
    """Generate an isolated minimum Ethernet packet including a digital idle tail."""
    first, second = _half_clocks(clock_mhz)
    stream = symbol_stream(
        SYNC + minimum_frame(payload), pins=(0, 1),
        zero=((POSITIVE, first), (NEGATIVE, second)),
        one=((NEGATIVE, first), (POSITIVE, second)),
    )
    program = [insn("set_oe", 3), *stream]
    # Positive start-of-idle waveform, nominally 250 ns rounded up, then
    # zero differential output for 96 bit periods before releasing the pads.
    program.append(insn("set_out", POSITIVE, duration=(clock_mhz + 3) // 4))
    program.append(insn("set_out", 0))
    _hold(program, 96 * (first + second) - 1)
    program.append(insn("halt"))
    return validate_program(program)
