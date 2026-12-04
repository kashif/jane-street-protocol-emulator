"""Reference model for the opt-in two-phase symbol stream."""

from collections import deque

from architecture.density import TimedPair


class SymbolMachine(TimedPair):
    def start(self):
        super().start()
        self.stream = deque()
        self.levels = 0
        self.stream_end = 0

    def stop(self):
        super().stop()
        self.stream.clear()
        self.phases.clear()
        self.phase_left = 0

    def step(self, pin_in):
        if self.running and self.stream:
            self.pin_out = self.stream.popleft()
            if not self.stream:
                self.pc = self.stream_end
            return self.snapshot()
        if self.running and not self.phases and not self.hold_count and self.pc < self.program_words:
            word = self.imem[self.pc]
            if word & 0xFF00 == 0xE200:
                self.levels = word & 0xFF
                self.pc += 1
                return self.snapshot()
            if word & 0xFF00 == 0xE300:
                count = word & 0xFF
                start = self.pc + 1
                end = start + (count + 1) // 2
                if not count or end > self.program_words or self.clock_pin == self.sample_pin:
                    self.running = False
                    self.halted = True
                    self.pin_oe = 0
                    return self.snapshot()
                positive, negative = 1 << self.clock_pin, 1 << self.sample_pin
                other_pins = self.pin_out & ~(positive | negative)
                data = b"".join(word.to_bytes(2, "little") for word in self.imem[start:end])
                for byte in data[:count]:
                    for index in range(8):
                        bit = (byte >> index) & 1
                        for phase, clocks in enumerate((self.high[bit], self.low[bit])):
                            level = self.levels >> (4 * bit + 2 * phase) & 3
                            output = other_pins
                            if level & 1:
                                output |= positive
                            if level & 2:
                                output |= negative
                            self.stream.extend([output] * clocks)
                self.stream_end = end
                return self.snapshot()
        return super().step(pin_in)
