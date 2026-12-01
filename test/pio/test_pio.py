import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

from architecture.candidates import PioCandidate
from architecture.pio_isa import OPCODES, encode_program, instruction
from architecture.pio_machine import PioMachine
from architecture.protocols import SEARCH_SCENARIOS


async def reset(dut):
    dut.prog_we.value = 0
    dut.prog_addr.value = 0
    dut.prog_data.value = 0
    dut.start.value = 0
    dut.abort_execution.value = 0
    dut.program_words.value = 64
    dut.pin_in.value = 0xFF
    dut.host_tx_we.value = 0
    dut.host_tx_data.value = 0
    dut.host_rx_pop.value = 0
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
    for signal in (dut.start, dut.abort_execution, dut.prog_we):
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
