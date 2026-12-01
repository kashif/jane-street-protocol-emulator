"""Assembler and host-command encoder for the protocol-emulator ASIC.

Frames are transferred least-significant bit first. A conventional SPI
controller must therefore be configured for LSB-first operation when using
frame_bytes_lsb_first.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import IntEnum


PROGRAM_WORDS = 64

OPCODES = {
    "set_out": 0x0,
    "set_oe": 0x1,
    "sample": 0x2,
    "delay": 0x3,
    "jump": 0x4,
    "set_expect": 0x5,
    "wait_mask": 0x6,
    "load_tx": 0x7,
    "shift_out": 0x8,
    "shift_in": 0x9,
    "push_rx": 0xA,
    "set_loop": 0xB,
    "loop_jnz": 0xC,
    "clear_flags": 0xD,
    "nop": 0xE,
    "halt": 0xF,
}
OPCODE_NAMES = {value: name for name, value in OPCODES.items()}


class Command(IntEnum):
    PROGRAM = 0x0
    START = 0x1
    TX_PUSH = 0x2
    SELECT = 0x3
    RX_POP = 0x4
    LOAD_BEGIN = 0x5
    LOAD_COMMIT = 0x6


class Response(IntEnum):
    STATUS = 0
    SAMPLE = 1
    RX_DATA = 2
    PC = 3
    LOADER = 4


@dataclass(frozen=True)
class DecodedInstruction:
    operation: str
    immediate: int
    duration: int


def assemble_instruction(operation: str, immediate: int = 0, duration: int = 1) -> int:
    """Assemble one 16-bit instruction."""

    if operation not in OPCODES:
        raise ValueError(f"unknown PIO operation: {operation}")
    if not 1 <= duration <= 16:
        raise ValueError("PIO instruction duration must be in the range 1..16")
    if not 0 <= immediate <= 0xFF:
        raise ValueError("PIO immediate must fit eight bits")
    return (OPCODES[operation] << 12) | ((duration - 1) << 8) | immediate


def disassemble_instruction(word: int) -> DecodedInstruction:
    """Decode one 16-bit instruction and reject wider values."""

    if not 0 <= word <= 0xFFFF:
        raise ValueError("PIO instruction must fit 16 bits")
    opcode = word >> 12
    return DecodedInstruction(
        OPCODE_NAMES[opcode],
        word & 0xFF,
        ((word >> 8) & 0xF) + 1,
    )


def validate_program(words: Iterable[int]) -> list[int]:
    """Return a validated materialized program."""

    result = list(words)
    if not result:
        raise ValueError("program must contain at least one instruction")
    if len(result) > PROGRAM_WORDS:
        raise ValueError(f"program exceeds {PROGRAM_WORDS} words")
    if any(not 0 <= word <= 0xFFFF for word in result):
        raise ValueError("all program instructions must fit 16 bits")
    return result


def encode_command(command: Command | int, payload: int = 0) -> int:
    """Encode a generic 32-bit host command."""

    command_value = int(command)
    if not 0 <= command_value <= 0xF:
        raise ValueError("command must fit four bits")
    if not 0 <= payload < (1 << 28):
        raise ValueError("command payload must fit 28 bits")
    return (command_value << 28) | payload


def program_frame(address: int, word: int) -> int:
    if not 0 <= address < PROGRAM_WORDS:
        raise ValueError(f"program address must be in 0..{PROGRAM_WORDS - 1}")
    if not 0 <= word <= 0xFFFF:
        raise ValueError("PIO instruction must fit 16 bits")
    return encode_command(Command.PROGRAM, (address << 22) | (word << 6))


def program_frames(words: Iterable[int]) -> list[int]:
    return [program_frame(address, word) for address, word in enumerate(validate_program(words))]


def start_frame() -> int:
    return encode_command(Command.START)


def load_begin_frame(length: int) -> int:
    if not 1 <= length <= PROGRAM_WORDS:
        raise ValueError(f"program length must be in 1..{PROGRAM_WORDS}")
    return encode_command(Command.LOAD_BEGIN, length)


def load_commit_frame() -> int:
    return encode_command(Command.LOAD_COMMIT)


def tx_push_frame(value: int) -> int:
    if not 0 <= value <= 0xFF:
        raise ValueError("TX value must fit eight bits")
    return encode_command(Command.TX_PUSH, value)


def select_frame(response: Response | int) -> int:
    response_value = int(response)
    if not 0 <= response_value <= int(Response.LOADER):
        raise ValueError("unknown response selector")
    return encode_command(Command.SELECT, response_value)


def rx_pop_frame() -> int:
    return encode_command(Command.RX_POP)


def frame_bits_lsb_first(frame: int) -> tuple[int, ...]:
    if not 0 <= frame <= 0xFFFFFFFF:
        raise ValueError("SPI frame must fit 32 bits")
    return tuple((frame >> bit) & 1 for bit in range(32))


def frame_bytes_lsb_first(frame: int) -> bytes:
    """Return little-endian bytes for an SPI controller in LSB-first mode."""

    if not 0 <= frame <= 0xFFFFFFFF:
        raise ValueError("SPI frame must fit 32 bits")
    return frame.to_bytes(4, "little")


class ProtocolEngineHost:
    """Transport-neutral synchronous loader.

    send_frame receives a complete 32-bit integer. Board-specific code is
    responsible for clocking its bits LSB first on the physical SPI pins.
    """

    def __init__(self, send_frame: Callable[[int], None]) -> None:
        self._send_frame = send_frame

    def load_program(self, words: Iterable[int]) -> None:
        program = validate_program(words)
        self._send_frame(load_begin_frame(len(program)))
        for frame in program_frames(program):
            self._send_frame(frame)
        self._send_frame(load_commit_frame())

    def start(self) -> None:
        self._send_frame(start_frame())

    def tx_push(self, value: int) -> None:
        self._send_frame(tx_push_frame(value))

    def select(self, response: Response | int) -> None:
        self._send_frame(select_frame(response))

    def rx_pop(self) -> None:
        self._send_frame(rx_pop_frame())
