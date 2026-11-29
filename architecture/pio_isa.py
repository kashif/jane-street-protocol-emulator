"""Encoding contract for the provisional 16-bit PIO-like candidate."""

from architecture.candidates import CandidateProgram, PioInstruction
from software.protocol_engine import OPCODES, assemble_instruction


def encode_instruction(instruction: PioInstruction) -> int:
    value = instruction.sample_mask if instruction.operation == "sample" else instruction.value
    return assemble_instruction(instruction.operation, value, instruction.duration)


def encode_program(program: CandidateProgram, *, append_halt: bool = True) -> list[int]:
    encoded = [encode_instruction(instruction) for instruction in program.instructions]
    if append_halt:
        encoded.append(OPCODES["halt"] << 12)
    if len(encoded) > 64:
        raise ValueError("PIO program exceeds the 64-word prototype memory")
    return encoded


def instruction(operation: str, immediate: int = 0, duration: int = 1) -> int:
    return assemble_instruction(operation, immediate, duration)
