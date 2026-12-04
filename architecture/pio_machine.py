"""Independent full-machine contract for the provisional PIO RTL."""

from dataclasses import dataclass

from architecture.pio_isa import OPCODES


@dataclass(frozen=True)
class MachineSnapshot:
    pc: int
    pin_out: int
    pin_oe: int
    sample_data: int
    rx_data: int
    tx_empty: bool
    tx_full: bool
    rx_empty: bool
    rx_full: bool
    running: bool
    halted: bool
    wait_timeout: bool


class PioMachine:
    PROGRAM_WORDS = 64
    FIFO_DEPTH = 4

    def __init__(self) -> None:
        self.imem = [OPCODES["halt"] << 12] * self.PROGRAM_WORDS
        self.tx_fifo: list[int] = []
        self.rx_fifo: list[int] = []
        self.reset()

    def reset(self) -> None:
        self.program_words = 0
        self.pc = 0
        self.pin_out = 0
        self.pin_oe = 0
        self.sample_data = 0
        self.expect_value = 0
        self.shift_reg = 0
        self.loop_count = 0
        self.hold_count = 0
        self.sample_pending = False
        self.sample_mask = 0
        self.wait_active = False
        self.wait_count = 0
        self.wait_timeout = False
        self.running = False
        self.halted = False
        self.tx_fifo.clear()
        self.rx_fifo.clear()

    def load_program(self, words: list[int]) -> None:
        if len(words) > self.PROGRAM_WORDS:
            raise ValueError(f"program exceeds {self.PROGRAM_WORDS} words")
        self.imem = [OPCODES["halt"] << 12] * self.PROGRAM_WORDS
        self.imem[: len(words)] = words
        self.program_words = len(words)

    def start(self) -> None:
        self.pc = 0
        self.pin_out = 0
        self.pin_oe = 0
        self.sample_data = 0
        self.expect_value = 0
        self.shift_reg = 0
        self.loop_count = 0
        self.hold_count = 0
        self.sample_pending = False
        self.wait_active = False
        self.wait_timeout = False
        self.running = True
        self.halted = False

    def stop(self) -> None:
        self.running = False
        self.halted = True
        self.pin_oe = 0
        self.hold_count = 0
        self.sample_pending = False
        self.wait_active = False

    def clear_fifos(self, *, tx: bool = True, rx: bool = True) -> None:
        if tx:
            self.tx_fifo.clear()
        if rx:
            self.rx_fifo.clear()

    def tx_push(self, value: int) -> bool:
        if len(self.tx_fifo) == self.FIFO_DEPTH:
            return False
        self.tx_fifo.append(value & 0xFF)
        return True

    def rx_pop(self) -> int | None:
        return None if not self.rx_fifo else self.rx_fifo.pop(0)

    def snapshot(self) -> MachineSnapshot:
        return MachineSnapshot(
            self.pc, self.pin_out, self.pin_oe, self.sample_data,
            self.rx_fifo[0] if self.rx_fifo else 0,
            not self.tx_fifo, len(self.tx_fifo) == self.FIFO_DEPTH,
            not self.rx_fifo, len(self.rx_fifo) == self.FIFO_DEPTH,
            self.running, self.halted, self.wait_timeout,
        )

    def step(self, pin_in: int) -> MachineSnapshot:
        pin_in &= 0xFF
        if not self.running:
            return self.snapshot()

        if self.pc >= self.program_words:
            self.running = False
            self.halted = True
            self.pin_oe = 0
            return self.snapshot()

        if self.hold_count:
            self.hold_count -= 1
            if self.hold_count == 0:
                if self.sample_pending:
                    self.sample_data = pin_in & self.sample_mask
                self.sample_pending = False
                self.pc += 1
            return self.snapshot()

        word = self.imem[self.pc]
        opcode = word >> 12
        delay = (word >> 8) & 0xF
        immediate = word & 0xFF

        def hold_or_advance() -> None:
            self.hold_count = delay
            if delay == 0:
                self.pc += 1

        if opcode == OPCODES["set_out"]:
            self.pin_out = immediate
            hold_or_advance()
        elif opcode == OPCODES["set_oe"]:
            self.pin_oe = immediate
            hold_or_advance()
        elif opcode == OPCODES["sample"]:
            if delay == 0:
                self.sample_data = pin_in & immediate
                self.pc += 1
            else:
                self.sample_mask = immediate
                self.sample_pending = True
                self.hold_count = delay
        elif opcode in (OPCODES["delay"], OPCODES["nop"]):
            hold_or_advance()
        elif opcode == OPCODES["jump"]:
            self.pc = immediate & (self.PROGRAM_WORDS - 1)
        elif opcode == OPCODES["set_expect"]:
            self.expect_value = immediate
            hold_or_advance()
        elif opcode == OPCODES["wait_mask"]:
            if (pin_in & immediate) == (self.expect_value & immediate):
                self.wait_active = False
                self.pc += 1
            elif not self.wait_active:
                self.wait_active = True
                self.wait_count = delay
            elif delay and self.wait_count == 0:
                self.wait_active = False
                self.wait_timeout = True
                self.pc += 1
            elif delay:
                self.wait_count -= 1
        elif opcode == OPCODES["load_tx"]:
            if self.tx_fifo:
                self.shift_reg = self.tx_fifo.pop(0)
                self.pc += 1
        elif opcode == OPCODES["shift_out"]:
            pin = immediate & 0x7
            self.pin_out = (self.pin_out & ~(1 << pin)) | ((self.shift_reg & 1) << pin)
            self.pin_oe |= 1 << pin
            self.shift_reg >>= 1
            hold_or_advance()
        elif opcode == OPCODES["shift_in"]:
            pin = immediate & 0x7
            self.shift_reg = ((pin_in >> pin) & 1) << 7 | self.shift_reg >> 1
            hold_or_advance()
        elif opcode == OPCODES["push_rx"]:
            if len(self.rx_fifo) < self.FIFO_DEPTH:
                self.rx_fifo.append(self.shift_reg)
                self.pc += 1
        elif opcode == OPCODES["set_loop"]:
            self.loop_count = immediate
            hold_or_advance()
        elif opcode == OPCODES["loop_jnz"]:
            if self.loop_count > 1:
                self.loop_count -= 1
                self.pc = immediate & (self.PROGRAM_WORDS - 1)
            else:
                self.loop_count = 0
                self.pc += 1
        elif opcode == OPCODES["clear_flags"]:
            self.wait_timeout = False
            self.pc += 1
        elif opcode == OPCODES["halt"]:
            self.running = False
            self.halted = True
            self.pin_oe = 0
        else:
            raise AssertionError(f"unhandled opcode {opcode}")
        return self.snapshot()
