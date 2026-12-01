"""Programs for evaluating the provisional ISA at a 50 MHz system clock."""

from software.protocol_engine import assemble_instruction as insn, validate_program


def _hold(program: list[int], cycles: int) -> None:
    """Append cycle-exact delay instructions, using the loop counter if needed."""
    while cycles > 32:
        # SET_LOOP takes one clock. Each iteration takes 16 + 1 clocks.
        iterations = min(255, (cycles - 1) // 17)
        program.append(insn("set_loop", iterations))
        loop_address = len(program)
        program.extend((insn("delay", duration=16), insn("loop_jnz", loop_address)))
        cycles -= 1 + 17 * iterations
    while cycles:
        chunk = min(16, cycles)
        program.append(insn("delay", duration=chunk))
        cycles -= chunk


def onewire_read_slot() -> list[int]:
    """Read one standard-speed bit on uio[0] from a target ready to reply."""
    program = [insn("set_out", 0), insn("set_oe", 1)]
    _hold(program, 99)  # Release the bus 2 us after the falling edge.
    program.append(insn("set_oe", 0))
    _hold(program, 499)
    program.append(insn("sample", 1))  # Sample at 12 us from the falling edge.
    _hold(program, 2899)
    program.append(insn("halt"))  # Complete the isolated slot at 70 us.
    return validate_program(program)


def jtag_scan_dr(*, outgoing: int = 0, bit_count: int = 8) -> list[int]:
    """Scan the reset-selected DR. uio[3:0] are TDO, TDI, TMS, TCK."""
    if bit_count not in (8, 32) or not 0 <= outgoing < 1 << bit_count:
        raise ValueError("expected an 8- or 32-bit outgoing value")
    tck, tms, tdi = 1, 2, 4
    program = [insn("set_out", 0), insn("set_oe", tck | tms | tdi)]

    def clock(*, mode: int = 0, data: int = 0, capture: bool = False) -> None:
        pins = (tms if mode else 0) | (tdi if data else 0)
        program.append(insn("set_out", pins, duration=4))
        program.append(insn("set_out", pins | tck, duration=3 if capture else 4))
        if capture:
            program.append(insn("shift_in", 3))

    for mode in (1, 1, 1, 1, 1, 0, 1, 0, 0):
        clock(mode=mode)

    # Uniform TDI can reuse a byte loop. Arbitrary TDI uses a literal per bit.
    uniform = outgoing in (0, (1 << bit_count) - 1)
    for first_bit in range(0, bit_count, 8):
        last_byte = first_bit + 8 == bit_count
        if uniform:
            program.append(insn("set_loop", 7 if last_byte else 8))
            loop_address = len(program)
            clock(data=bool(outgoing), capture=True)
            program.append(insn("loop_jnz", loop_address))
            if last_byte:
                clock(mode=1, data=bool(outgoing), capture=True)
        else:
            for bit in range(first_bit, first_bit + 8):
                clock(mode=bit == bit_count - 1, data=(outgoing >> bit) & 1, capture=True)
        program.append(insn("push_rx"))
    clock(mode=1)  # Update-DR
    clock(mode=0)  # Run-Test/Idle
    program.extend((insn("set_out", 0), insn("halt")))
    return validate_program(program)


def ws2812b_tx(data: bytes) -> list[int]:
    """Send a test byte or one GRB pixel on uio[0], with the V5/W latch gap."""
    if len(data) not in (1, 3):
        raise ValueError("expected one test byte or three GRB bytes")
    program = [insn("set_out", 0), insn("set_oe", 1)]
    repeat_byte = len(data) == 3 and data == data[:1] * 3
    if repeat_byte:
        program.append(insn("set_loop", 3))
    byte_address = len(program)
    for value in (data[:1] if repeat_byte else data):
        for index in reversed(range(8)):
            high_cycles = 32 if (value >> index) & 1 else 15
            low_cycles = 63 - high_cycles
            program.append(insn("set_out", 1, duration=min(16, high_cycles)))
            _hold(program, high_cycles - min(16, high_cycles))
            program.append(insn("set_out", 0, duration=16))
            # The loop branch occupies the final clock of each byte's low phase.
            _hold(program, low_cycles - 16 - int(repeat_byte and index == 0))
    if repeat_byte:
        program.append(insn("loop_jnz", byte_address))
    _hold(program, 15_000)
    program.append(insn("halt"))
    return validate_program(program)
