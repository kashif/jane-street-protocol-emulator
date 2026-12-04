import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

from architecture.candidates import PioCandidate
from architecture.pio_isa import OPCODES, encode_program, instruction
from architecture.pio_machine import PioMachine
from architecture.protocols import SEARCH_SCENARIOS
from architecture.symbol_stream import SymbolMachine
from software.symbol_stream import symbol_stream
from software.timed_pair import hold_pair, select_pair


async def reset(dut):
    dut.prog_we.value = 0
    dut.prog_addr.value = 0
    dut.prog_data.value = 0
    dut.start.value = 0
    dut.stop_execution.value = 0
    dut.abort_execution.value = 0
    dut.program_words.value = 64
    dut.pin_in.value = 0xFF
    dut.host_tx_we.value = 0
    dut.host_tx_data.value = 0
    dut.host_rx_pop.value = 0
    dut.tx_clear.value = 0
    dut.rx_clear.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 4)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 2)


async def load(dut, words):
    for address, word in enumerate(words):
        dut.prog_we.value = 1
        dut.prog_addr.value = address
        dut.prog_data.value = word
        await RisingEdge(dut.clk)
    dut.prog_we.value = 0
    await RisingEdge(dut.clk)


def assert_machine_state(dut, state, label):
    assert int(dut.pc.value) == state.pc, label
    assert int(dut.pin_out.value) == state.pin_out, label
    assert int(dut.pin_oe.value) == state.pin_oe, label
    assert int(dut.sample_data.value) == state.sample_data, label
    assert int(dut.host_rx_data.value) == state.rx_data, label
    assert bool(dut.tx_empty.value) == state.tx_empty, label
    assert bool(dut.tx_full.value) == state.tx_full, label
    assert bool(dut.rx_empty.value) == state.rx_empty, label
    assert bool(dut.rx_full.value) == state.rx_full, label
    assert bool(dut.running.value) == state.running, label
    assert bool(dut.halted.value) == state.halted, label
    assert bool(dut.wait_timeout.value) == state.wait_timeout, label


@cocotb.test()
async def test_program_counter_halts_after_full_memory(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)
    words = [instruction("set_oe", 0xFF)] + [instruction("nop")] * 63
    model = PioMachine()
    model.load_program(words)
    await load(dut, words)
    await FallingEdge(dut.clk)
    model.start()
    dut.start.value = 1
    await FallingEdge(dut.clk)
    dut.start.value = 0
    for cycle in range(65):
        state = model.step(0)
        await RisingEdge(dut.clk)
        await ReadOnly()
        assert_machine_state(dut, state, f"cycle {cycle}")
        await FallingEdge(dut.clk)
    assert state.halted and state.pc == 64 and state.pin_oe == 0


@cocotb.test()
async def test_host_control_suppresses_fifo_instructions(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    for signal in (dut.start, dut.stop_execution, dut.abort_execution, dut.prog_we):
        for opcode in ("load_tx", "push_rx"):
            await reset(dut)
            await load(dut, [instruction(opcode)])
            await FallingEdge(dut.clk)
            dut.host_tx_data.value = 0xA5
            dut.host_tx_we.value = 1
            dut.start.value = 1
            await FallingEdge(dut.clk)
            dut.host_tx_we.value = 0
            dut.start.value = 0
            signal.value = 1
            await RisingEdge(dut.clk)
            await ReadOnly()
            assert not int(dut.tx_empty.value), (signal, opcode)
            assert int(dut.rx_empty.value), (signal, opcode)
            await FallingEdge(dut.clk)


@cocotb.test()
async def test_pio_rtl_matches_model(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)
    candidate = PioCandidate()

    for scenario in SEARCH_SCENARIOS:
        program = candidate.compile(scenario.steps)
        expected = candidate.run(program, scenario.inputs)
        await load(dut, encode_program(program))

        dut.start.value = 1
        await RisingEdge(dut.clk)
        dut.start.value = 0

        for cycle, state in enumerate(expected):
            dut.pin_in.value = scenario.inputs[cycle] if cycle < len(scenario.inputs) else 0xFF
            await RisingEdge(dut.clk)
            await ReadOnly()
            assert int(dut.pin_out.value) == state.out, scenario.name
            assert int(dut.pin_oe.value) == state.oe, scenario.name
            if state.sample is not None:
                assert int(dut.sample_data.value) == state.sample, scenario.name
            await FallingEdge(dut.clk)

        await RisingEdge(dut.clk)
        await ReadOnly()
        assert int(dut.halted.value) == 1, scenario.name
        assert int(dut.running.value) == 0, scenario.name
        assert int(dut.pin_oe.value) == 0, scenario.name
        await FallingEdge(dut.clk)


@cocotb.test()
async def test_shift_loops_and_fifos_match_machine_model(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)

    program = [
        instruction("load_tx"),
        instruction("set_loop", 8),
        instruction("shift_out", 0, duration=2),
        instruction("loop_jnz", 2),
        instruction("set_oe", 0),
        instruction("set_loop", 8),
        instruction("shift_in", 0, duration=2),
        instruction("loop_jnz", 6),
        instruction("push_rx"),
        instruction("halt"),
    ]
    model = PioMachine()
    model.load_program(program)
    assert model.tx_push(0xA5)

    dut.host_tx_data.value = 0xA5
    dut.host_tx_we.value = 1
    await RisingEdge(dut.clk)
    dut.host_tx_we.value = 0
    await FallingEdge(dut.clk)

    await load(dut, program)
    model.start()
    dut.start.value = 1
    await RisingEdge(dut.clk)
    dut.start.value = 0
    await FallingEdge(dut.clk)

    rx_value = 0x3C
    rx_bit = 0
    for cycle in range(200):
        word = model.imem[model.pc]
        executing_shift_in = model.running and model.hold_count == 0 and (word >> 12) == OPCODES["shift_in"]
        pin_in = ((rx_value >> rx_bit) & 1) if executing_shift_in else 0
        if executing_shift_in:
            rx_bit += 1
        dut.pin_in.value = pin_in
        expected = model.step(pin_in)
        await RisingEdge(dut.clk)
        await ReadOnly()
        assert_machine_state(dut, expected, f"cycle {cycle}")
        await FallingEdge(dut.clk)
        if expected.halted:
            break
    else:
        raise AssertionError("shift/FIFO program did not halt")

    assert rx_bit == 8
    assert int(dut.host_rx_data.value) == rx_value
    assert model.rx_pop() == rx_value
    dut.host_rx_pop.value = 1
    await RisingEdge(dut.clk)
    dut.host_rx_pop.value = 0
    await ReadOnly()
    assert bool(dut.rx_empty.value)


@cocotb.test()
async def test_wait_and_timeout_match_machine_model(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)

    for satisfy in (True, False):
        program = [
            instruction("set_expect", 1),
            instruction("wait_mask", 1, duration=4),
            instruction("halt"),
        ]
        model = PioMachine()
        model.load_program(program)
        await load(dut, program)
        model.start()
        dut.start.value = 1
        await RisingEdge(dut.clk)
        dut.start.value = 0
        await FallingEdge(dut.clk)

        for cycle in range(16):
            pin_in = 1 if satisfy and cycle >= 3 else 0
            dut.pin_in.value = pin_in
            expected = model.step(pin_in)
            await RisingEdge(dut.clk)
            await ReadOnly()
            assert_machine_state(dut, expected, f"wait cycle {cycle}, satisfy={satisfy}")
            await FallingEdge(dut.clk)
            if expected.halted:
                break
        assert expected.halted
        assert expected.wait_timeout is (not satisfy)


def _random_program(rng: random.Random) -> list[int]:
    """Generate a bounded program covering base, timed-pin, timed-pair, and symbol-stream opcodes."""
    target_len = rng.randint(8, 36)
    words: list[int] = []
    # Optional timed-pin / timed-pair setup so extended opcodes exercise small phase counts.
    if rng.random() < 0.7:
        p0 = rng.randint(0, 7)
        p1 = (p0 + rng.randint(1, 7)) % 8
        words.extend((
            select_pair(p0, p1),
            0xE900 | rng.randint(0, 3),
            0xEA00 | rng.randint(0, 3),
            0xEB00 | rng.randint(0, 3),
            0xEC00 | rng.randint(0, 3),
        ))
    while len(words) < target_len - 1:
        kind = rng.choice((
            "set_out", "set_oe", "sample", "delay", "set_expect", "wait_mask",
            "load_tx", "shift_out", "shift_in", "push_rx", "set_loop", "loop_jnz",
            "clear_flags", "nop", "pulse", "shift_clock", "hold_pair", "symbol_stream",
            "jump",
        ))
        dur = rng.randint(1, 4)
        if kind in ("set_out", "set_oe", "sample", "set_expect"):
            words.append(instruction(kind, rng.randint(0, 255), duration=dur))
        elif kind == "delay":
            words.append(instruction("delay", 0, duration=dur))
        elif kind == "nop":
            words.append(instruction("nop", 0, duration=rng.randint(1, 2)))
        elif kind == "wait_mask":
            # Use finite timeout (dur >= 2 -> delay >= 1) so fuzz programs make progress.
            words.append(instruction("wait_mask", rng.randint(0, 255), duration=rng.randint(2, 5)))
        elif kind in ("load_tx", "push_rx", "clear_flags"):
            words.append(instruction(kind))
        elif kind in ("shift_out", "shift_in"):
            words.append(instruction(kind, rng.randint(0, 7), duration=dur))
        elif kind == "set_loop":
            words.append(instruction("set_loop", rng.randint(0, 4), duration=dur))
        elif kind == "loop_jnz":
            target = rng.randint(0, len(words)) if words else 0
            words.append(instruction("loop_jnz", target))
        elif kind == "jump":
            # Forward-only or self-bounded jump to avoid infinite loops in fuzzing.
            target = min(target_len - 1, len(words) + rng.randint(1, 3))
            words.append(instruction("jump", target))
        elif kind == "pulse":
            words.append(rng.choice((0xED00, 0xEE00)))
        elif kind == "shift_clock":
            words.append(0xEF00 | rng.randint(0, 255))
        elif kind == "hold_pair":
            words.append(hold_pair(rng.randint(0, 3), rng.randint(1, 4)))
        elif kind == "symbol_stream":
            if len(words) + 10 < target_len:
                nbytes = rng.randint(1, 4)
                p0 = rng.randint(0, 7)
                p1 = (p0 + rng.randint(1, 7)) % 8
                data = bytes(rng.randint(0, 255) for _ in range(nbytes))
                words.extend(symbol_stream(
                    data,
                    pins=(p0, p1),
                    zero=((rng.randint(0, 3), rng.randint(1, 3)), (rng.randint(0, 3), rng.randint(1, 3))),
                    one=((rng.randint(0, 3), rng.randint(1, 3)), (rng.randint(0, 3), rng.randint(1, 3))),
                ))
    if rng.random() < 0.85:
        words.append(instruction("halt"))
    return words[:64]


@cocotb.test()
async def test_random_programs_match_unified_model(dut):
    """Differential fuzzer: 40 random programs + FIFO traffic + mid-run stops/clears."""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    rng = random.Random(20261203)
    await reset(dut)

    for trial in range(40):
        words = _random_program(rng)
        model = SymbolMachine()
        model.load_program(words)
        dut.program_words.value = len(words)
        await load(dut, words)

        # Clear FIFOs cleanly between trials and seed random TX bytes.
        await FallingEdge(dut.clk)
        dut.tx_clear.value = 1
        dut.rx_clear.value = 1
        await RisingEdge(dut.clk)
        await FallingEdge(dut.clk)
        dut.tx_clear.value = 0
        dut.rx_clear.value = 0

        for _ in range(rng.randint(0, 4)):
            byte = rng.randint(0, 255)
            model.tx_push(byte)
            dut.host_tx_data.value = byte
            dut.host_tx_we.value = 1
            await RisingEdge(dut.clk)
            await FallingEdge(dut.clk)
            dut.host_tx_we.value = 0

        model.start()
        dut.start.value = 1
        await RisingEdge(dut.clk)
        await FallingEdge(dut.clk)
        dut.start.value = 0

        stop_cycle = rng.randint(15, 70) if trial % 5 == 4 else -1
        for cycle in range(96):
            pin_in = rng.randint(0, 255)
            do_stop = cycle == stop_cycle
            do_tx_push = (not do_stop) and (rng.random() < 0.25)
            do_rx_pop = (not do_stop) and (rng.random() < 0.25)
            tx_byte = rng.randint(0, 255)

            dut.pin_in.value = pin_in
            dut.stop_execution.value = int(do_stop)
            dut.host_tx_we.value = int(do_tx_push)
            dut.host_tx_data.value = tx_byte
            dut.host_rx_pop.value = int(do_rx_pop)

            if do_stop:
                model.stop()
                expected = model.snapshot()
            else:
                # RTL checks FIFO full/empty BEFORE simultaneous push/pop.
                was_tx_full = len(model.tx_fifo) == model.FIFO_DEPTH
                was_rx_empty = not model.rx_fifo
                expected = model.step(pin_in)
                if do_tx_push and not was_tx_full:
                    model.tx_fifo.append(tx_byte)
                if do_rx_pop and not was_rx_empty:
                    model.rx_fifo.pop(0)
                expected = model.snapshot()

            await RisingEdge(dut.clk)
            await ReadOnly()
            assert_machine_state(dut, expected, f"trial={trial} cycle={cycle}")
            await FallingEdge(dut.clk)

            dut.stop_execution.value = 0
            dut.host_tx_we.value = 0
            dut.host_rx_pop.value = 0

            if expected.halted:
                break
