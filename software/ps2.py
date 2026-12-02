"""Receive one device-to-host PS/2 frame and validate it in host software."""

from software.protocol_engine import assemble_instruction as insn, validate_program


def receive_frame() -> list[int]:
    """Wait for one frame with data on uio[0] and clock on uio[1]."""
    clock = 0x02
    program = [
        insn("set_oe", 0),
        insn("set_expect", 0x03),
        insn("wait_mask", 0x03),
    ]
    for count in (8, 3):
        program.append(insn("set_loop", count))
        bit_address = len(program)
        program.extend((
            insn("set_expect", 0),
            insn("wait_mask", clock),
            insn("shift_in", 0),
            insn("set_expect", clock),
            insn("wait_mask", clock),
            insn("loop_jnz", bit_address),
            insn("push_rx"),
        ))
    program.append(insn("halt"))
    return validate_program(program)


def decode_frame(raw: bytes) -> int:
    """Validate the start, stop and odd parity bits in two FIFO entries."""
    if len(raw) != 2:
        raise ValueError("a PS/2 frame requires two RX FIFO entries")
    first, tail = raw
    frame = first | ((tail >> 5) << 8)
    if frame & 1 or not (frame & (1 << 10)):
        raise ValueError("invalid PS/2 start or stop bit")
    value = (frame >> 1) & 0xFF
    parity = (frame >> 9) & 1
    if (value.bit_count() + parity) % 2 != 1:
        raise ValueError("invalid PS/2 parity")
    return value
