"""Cycle-accurate model of baseline-000, independent of the RTL source."""

from dataclasses import dataclass


PROGRAM_WORDS = 16


def drive(level: int, clocks: int) -> int:
    if level not in (0, 1):
        raise ValueError("level must be 0 or 1")
    if not 1 <= clocks <= 16:
        raise ValueError("clocks must be in the range 1..16")
    return (level << 4) | (clocks - 1)


def jump(address: int) -> int:
    if not 0 <= address < PROGRAM_WORDS:
        raise ValueError("jump address must fit the four-bit program counter")
    return 0b10_0000 | address


def halt() -> int:
    return 0b11_0000


@dataclass(frozen=True)
class Snapshot:
    cycle: int
    pc: int
    pin_out: int
    pin_oe: int
    running: bool
    halted: bool


class BaselineEngine:
    """Small executable contract for the current six-bit prototype ISA."""

    def __init__(self) -> None:
        self.imem = [halt()] * PROGRAM_WORDS
        self.reset()

    def reset(self) -> None:
        self.pc = 0
        self.delay_count = 0
        self.pin_out = 0
        self.pin_oe = 0
        self.running = False
        self.halted = False
        self.cycle = 0

    def load(self, words: list[int]) -> None:
        if len(words) > PROGRAM_WORDS:
            raise ValueError(f"program exceeds {PROGRAM_WORDS} words")
        if any(not 0 <= word < 64 for word in words):
            raise ValueError("every instruction must fit six bits")
        self.imem = [halt()] * PROGRAM_WORDS
        self.imem[: len(words)] = words
        self.running = False
        self.halted = False
        self.delay_count = 0

    def start(self) -> None:
        self.pc = 0
        self.delay_count = 0
        self.running = True
        self.halted = False
        self.pin_oe = 0

    def snapshot(self) -> Snapshot:
        return Snapshot(
            cycle=self.cycle,
            pc=self.pc,
            pin_out=self.pin_out,
            pin_oe=self.pin_oe,
            running=self.running,
            halted=self.halted,
        )

    def step(self) -> Snapshot:
        """Advance exactly one system clock and return post-edge state."""
        self.cycle += 1
        if not self.running:
            return self.snapshot()

        if self.delay_count:
            self.delay_count -= 1
            if self.delay_count == 0:
                self.pc = (self.pc + 1) & 0xF
            return self.snapshot()

        instruction = self.imem[self.pc]
        opcode = instruction >> 4
        operand = instruction & 0xF

        if opcode in (0b00, 0b01):
            self.pin_out = opcode & 1
            self.pin_oe = 1
            self.delay_count = operand
            if operand == 0:
                self.pc = (self.pc + 1) & 0xF
        elif opcode == 0b10:
            self.pc = operand
        else:
            self.running = False
            self.halted = True
        return self.snapshot()

    def run(self, max_cycles: int, *, stop_on_halt: bool = True) -> list[Snapshot]:
        trace = []
        for _ in range(max_cycles):
            trace.append(self.step())
            if stop_on_halt and self.halted:
                break
        return trace
