"""Executable candidate models used for pre-RTL architecture comparison."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ProtocolStep:
    duration: int
    out: int
    oe: int
    input_value: int = 0xFF
    sample_mask: int = 0


@dataclass(frozen=True)
class CandidateSnapshot:
    cycle: int
    out: int
    oe: int
    sample: int | None = None


@dataclass(frozen=True)
class PioInstruction:
    operation: str
    value: int
    duration: int
    sample_mask: int = 0


@dataclass(frozen=True)
class EventInstruction:
    out: int
    oe: int
    duration: int
    sample_mask: int = 0


@dataclass(frozen=True)
class CandidateProgram:
    name: str
    word_bits: int
    instructions: tuple

    @property
    def program_bits(self) -> int:
        return self.word_bits * len(self.instructions)


class PioCandidate:
    """Conventional 16-bit PIO-like baseline with separate OUT and OE writes."""

    name = "pio-001"
    word_bits = 16

    def compile(self, steps: tuple[ProtocolStep, ...]) -> CandidateProgram:
        instructions = []
        current_out = 0
        current_oe = 0

        for step in steps:
            if step.duration < 1:
                raise ValueError("protocol steps must last at least one clock")
            out_changed = step.out != current_out
            oe_changed = step.oe != current_oe
            if step.sample_mask and (out_changed or oe_changed):
                raise ValueError("PIO sample steps must not also change pin state")

            # When pins are inputs, preload the output latch without an
            # externally visible transition before enabling the drivers.
            if out_changed and oe_changed and current_oe == 0:
                instructions.append(PioInstruction("set_out", step.out, 1))
                current_out = step.out
                out_changed = False

            if out_changed and oe_changed:
                # A split OUT/OE ISA cannot guarantee a simultaneous visible
                # change while already driving. Reject instead of hiding it.
                raise ValueError("PIO candidate cannot atomically change driven OUT and OE")

            if step.sample_mask:
                instructions.append(PioInstruction("sample", 0, step.duration, step.sample_mask))
            elif out_changed:
                instructions.append(PioInstruction("set_out", step.out, step.duration))
                current_out = step.out
            elif oe_changed:
                instructions.append(PioInstruction("set_oe", step.oe, step.duration))
                current_oe = step.oe
            else:
                instructions.append(PioInstruction("delay", 0, step.duration))

        return CandidateProgram(self.name, self.word_bits, tuple(instructions))

    def run(self, program: CandidateProgram, inputs: tuple[int, ...]) -> list[CandidateSnapshot]:
        out = 0
        oe = 0
        cycle = 0
        trace = []
        for instruction in program.instructions:
            if instruction.operation == "set_out":
                out = instruction.value
            elif instruction.operation == "set_oe":
                oe = instruction.value

            for local_cycle in range(instruction.duration):
                input_value = inputs[cycle] if cycle < len(inputs) else 0xFF
                sample = None
                if instruction.operation == "sample" and local_cycle == instruction.duration - 1:
                    sample = input_value & instruction.sample_mask
                cycle += 1
                trace.append(CandidateSnapshot(cycle, out, oe, sample))
        return trace


class TimedEventCandidate:
    """32-bit relative-deadline event words with atomic OUT/OE updates."""

    name = "event-001"
    word_bits = 32

    def compile(self, steps: tuple[ProtocolStep, ...]) -> CandidateProgram:
        instructions = tuple(
            EventInstruction(step.out, step.oe, step.duration, step.sample_mask)
            for step in steps
        )
        return CandidateProgram(self.name, self.word_bits, instructions)

    def run(self, program: CandidateProgram, inputs: tuple[int, ...]) -> list[CandidateSnapshot]:
        cycle = 0
        trace = []
        for event in program.instructions:
            for local_cycle in range(event.duration):
                input_value = inputs[cycle] if cycle < len(inputs) else 0xFF
                sample = None
                if event.sample_mask and local_cycle == event.duration - 1:
                    sample = input_value & event.sample_mask
                cycle += 1
                trace.append(CandidateSnapshot(cycle, event.out, event.oe, sample))
        return trace


CANDIDATES = (PioCandidate(), TimedEventCandidate())
