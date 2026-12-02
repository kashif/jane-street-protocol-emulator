"""Compare program density on the 50 MHz JTAG and WS2812B workloads."""

from architecture.pio_machine import PioMachine
from software.held_out import _jtag_words, _ws2812b_words


class WideStore(PioMachine):
    PROGRAM_WORDS = 128


EXTENSION = 0xE
SELECT_PINS = 0
HIGH_0, LOW_0, HIGH_1, LOW_1 = range(1, 5)
PULSE_0, PULSE_1, SHIFT_CLOCK = range(5, 8)


def ext(operation, immediate=0):
    return (EXTENSION << 12) | 0x800 | (operation << 8) | immediate


class TimedPins(PioMachine):
    """Experimental NOP replacement with configured two-phase pin operations."""

    def start(self):
        super().start()
        self.clock_pin = self.sample_pin = 0
        self.high = [1, 1]
        self.low = [1, 1]
        self.phases = []
        self.phase_left = 0
        self.capture = False

    def step(self, pin_in):
        if self.running and self.phases:
            return self._step_phase(pin_in)
        if not self.running or self.hold_count or self.pc >= self.program_words:
            return super().step(pin_in)
        word = self.imem[self.pc]
        if word >> 12 != EXTENSION or not (word & 0x800):
            return super().step(pin_in)
        operation, immediate = (word >> 8) & 7, word & 0xFF
        clock_mask = 1 << self.clock_pin
        if operation in (PULSE_0, PULSE_1):
            profile = operation - PULSE_0
            self.phases = [
                (self.pin_out | clock_mask, self.high[profile], False),
                (self.pin_out & ~clock_mask, self.low[profile], False),
            ]
        elif operation == SHIFT_CLOCK:
            low_value = immediate & ~clock_mask
            self.phases = [
                (low_value, self.low[0], False),
                (low_value | clock_mask, self.high[0], True),
            ]
        elif operation == SELECT_PINS:
            self.clock_pin, self.sample_pin = immediate & 7, (immediate >> 3) & 7
        elif operation in (HIGH_0, HIGH_1):
            self.high[(operation - HIGH_0) // 2] = immediate + 1
        elif operation in (LOW_0, LOW_1):
            self.low[(operation - LOW_0) // 2] = immediate + 1
        else:
            raise ValueError(f"unknown timed-pin operation {operation}")
        if self.phases:
            return self._step_phase(pin_in)
        self.pc += 1
        return self.snapshot()

    def _step_phase(self, pin_in):
        if not self.phase_left:
            self.pin_out, self.phase_left, self.capture = self.phases[0]
        self.phase_left -= 1
        if not self.phase_left:
            if self.capture:
                self.shift_reg = ((pin_in >> self.sample_pin) & 1) << 7 | self.shift_reg >> 1
            self.phases.pop(0)
            if not self.phases:
                self.pc += 1
        return self.snapshot()


class TimedPair(TimedPins):
    """Timed pins plus an atomic hold on the selected pair of outputs."""

    def step(self, pin_in):
        if self.running and not self.phases and not self.hold_count and self.pc < self.program_words:
            word = self.imem[self.pc]
            if word & 0xFC00 == 0xE400:
                value = (word >> 8) & 3
                first, second = 1 << self.clock_pin, 1 << self.sample_pin
                outputs = self.pin_out & ~(first | second)
                if value & 1:
                    outputs |= first
                if value & 2:
                    outputs |= second
                self.phases = [(outputs, (word & 0xFF) + 1, False)]
                return self._step_phase(pin_in)
        return super().step(pin_in)


def compact_jtag(outgoing):
    return _jtag_words(
        outgoing, 32, compress=True,
        setup=(ext(SELECT_PINS, 3 << 3), ext(HIGH_0, 3), ext(LOW_0, 3)),
        shift_clock=lambda pins: ext(SHIFT_CLOCK, pins),
    )


def compact_ws2812b(data):
    return _ws2812b_words(
        data,
        setup=(ext(SELECT_PINS), ext(HIGH_0, 14), ext(LOW_0, 47),
               ext(HIGH_1, 31), ext(LOW_1, 30)),
        pulse=lambda bit: ext(PULSE_0 + bit),
    )


def trace(machine_type, program, *, jtag=False):
    """Stimulate TDO on low TCK according to the observed edge count."""
    machine = machine_type()
    machine.load_program(program)
    machine.start()
    pins = []
    tdo, edges = 0, 0
    expected_reply = 0xD293A65C
    for _ in range(20_000):
        before = machine.pin_out & 1
        state = machine.step(tdo)
        after = state.pin_out & 1
        if jtag and not before and after:
            edges += 1
        if jtag and not after:
            bit = edges - 9
            tdo = ((expected_reply >> bit) & 1) << 3 if 0 <= bit < 32 else 0
        pins.append((state.pin_out, state.pin_oe))
        if state.halted:
            break
    else:
        raise AssertionError("candidate failed to halt")
    if jtag:
        assert edges == 43
        assert int.from_bytes(bytes(machine.rx_fifo), "little") == expected_reply
    first_edge = next(i for i, (out, oe) in enumerate(pins) if out & oe & 1)
    return first_edge, pins[first_edge:]


PATTERNS = (
    ("uniform", 0x00000000, bytes.fromhex("000000")),
    ("alternating", 0xAAAAAAAA, bytes.fromhex("AA55AA")),
    ("partial-repeat", 0xF0F00F0F, bytes.fromhex("969635")),
    ("mixed", 0x5C96A13E, bytes.fromhex("9635A7")),
)


def evaluate():
    for pattern, tdi, grb in PATTERNS:
        for protocol, literal, compressed, compact in (
            ("JTAG", _jtag_words(tdi, 32), _jtag_words(tdi, 32, compress=True), compact_jtag(tdi)),
            ("WS2812B", _ws2812b_words(grb), _ws2812b_words(grb, compress=True), compact_ws2812b(grb)),
        ):
            is_jtag = protocol == "JTAG"
            baseline_start, baseline_trace = trace(WideStore, literal, jtag=is_jtag)
            for candidate, words, machine in (
                ("literal-64", literal, PioMachine),
                ("software-64", compressed, PioMachine),
                ("store-128", literal, WideStore),
                ("timed-pins-64", compact, TimedPins),
            ):
                if len(words) > machine.PROGRAM_WORDS:
                    yield protocol, pattern, candidate, len(words), "oversize", None
                    continue
                start, waveform = trace(machine, words, jtag=is_jtag)
                # Final WS low may extend by one loop-control cycle. Pin
                # timing up to the final falling edge must agree exactly.
                if not is_jtag:
                    end = 1 + max(i for i, (out, _) in enumerate(baseline_trace) if out & 1)
                    assert waveform[:end] == baseline_trace[:end]
                    assert len(waveform) - end >= 15_000
                    assert all(out == 0 and oe == 1 for out, oe in waveform[end:-1])
                    assert waveform[-1] == (0, 0)
                else:
                    assert waveform == baseline_trace, (pattern, candidate)
                yield protocol, pattern, candidate, len(words), "pass", start - baseline_start


if __name__ == "__main__":
    print("Protocol,Pattern,Candidate,Words,Result,Startup delta (cycles)")
    for row in evaluate():
        print(",".join("" if value is None else str(value) for value in row))
