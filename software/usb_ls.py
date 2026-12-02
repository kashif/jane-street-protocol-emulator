"""Low-speed USB digital transmit workloads for a 50 MHz PIO clock."""

from itertools import groupby

from software.held_out import _hold
from software.protocol_engine import assemble_instruction as insn, validate_program
from software.timed_pair import hold_pair, select_pair


J, K, SE0 = 0b10, 0b01, 0


def _packet_words(packet: bytes, *, timed_pair: bool = False) -> list[int]:
    # Low-speed idle J is D- high. The pin pair changes atomically.
    symbols = [K, J, K, J, K, J, K, K]  # SYNC
    symbol, ones = K, 1
    for byte in packet:
        for index in range(8):
            if byte & (1 << index):
                ones += 1
            else:
                symbol = J if symbol == K else K
                ones = 0
            symbols.append(symbol)
            if ones == 6:
                symbol = J if symbol == K else K
                symbols.append(symbol)
                ones = 0
    symbols.extend((SE0, SE0, J))

    program = [insn("set_out", J), insn("set_oe", 3)]
    if timed_pair:
        program.insert(0, select_pair(0, 1))
    index = 0
    for level, run in groupby(symbols):
        end = index + sum(1 for _ in run)
        # Round each boundary independently to the nearest 20 ns tick.
        clocks = (100 * end + 1) // 3 - (100 * index + 1) // 3
        if timed_pair:
            while clocks:
                hold = min(clocks, 256)
                program.append(hold_pair(level, hold))
                clocks -= hold
        else:
            first = min(16, clocks)
            program.append(insn("set_out", level, duration=first))
            _hold(program, clocks - first)
        index = end
    program.append(insn("halt"))
    return program


def handshake(name: str) -> list[int]:
    """Assemble an isolated ACK or NAK on uio[0]=D+ and uio[1]=D-."""
    pid = {"ACK": 0xD2, "NAK": 0x5A}.get(name)
    if pid is None:
        raise ValueError("expected ACK or NAK")
    return validate_program(_packet_words(bytes((pid,))))


def _data0_byte(value: int) -> bytes:
    payload = bytes((value,))
    crc = 0xFFFF ^ value
    for _ in range(8):
        crc = (crc >> 1) ^ (0xA001 if crc & 1 else 0)
    return b"\xC3" + payload + (crc ^ 0xFFFF).to_bytes(2, "little")


def data0_byte_words(value: int) -> list[int]:
    """Build the unbounded literal words for a one-byte DATA0 study."""
    return _packet_words(_data0_byte(value))


def data0_timed_pair(value: int) -> list[int]:
    """Assemble a one-byte DATA0 packet for the opt-in timed-pair engine."""
    return validate_program(_packet_words(_data0_byte(value), timed_pair=True))
