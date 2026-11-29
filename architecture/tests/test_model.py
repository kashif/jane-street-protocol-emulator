import pytest

from architecture.evaluate import evaluate
from architecture.model import BaselineEngine, drive, halt, jump
from architecture.workloads import HELD_OUT_WORKLOADS, square_wave_program, uart_program, validate_square_wave, validate_uart


def test_instruction_validation():
    assert drive(0, 1) == 0b00_0000
    assert drive(1, 16) == 0b01_1111
    assert jump(15) == 0b10_1111
    assert halt() == 0b11_0000
    with pytest.raises(ValueError):
        drive(0, 17)
    with pytest.raises(ValueError):
        jump(16)


@pytest.mark.parametrize("value", [0x00, 0x3C, 0xA5, 0xFF])
def test_uart_model(value):
    engine = BaselineEngine()
    engine.load(uart_program(value))
    engine.start()
    trace = engine.run(256)
    validate_uart(trace, value)


def test_loop_timing_includes_branch_cost():
    engine = BaselineEngine()
    engine.load(square_wave_program())
    engine.start()
    trace = engine.run(64, stop_on_halt=False)
    validate_square_wave(trace)


def test_reset_and_reload_contract():
    engine = BaselineEngine()
    engine.load(uart_program(0xA5))
    engine.start()
    engine.run(4)
    engine.reset()
    state = engine.snapshot()
    assert (state.pin_oe, state.running, state.halted, state.pc) == (0, False, False, 0)
    engine.load(uart_program(0x3C))
    engine.start()
    validate_uart(engine.run(256), 0x3C)


def test_held_out_workloads_are_not_implemented():
    assert HELD_OUT_WORKLOADS
    assert all(workload.program_factory is None for workload in HELD_OUT_WORKLOADS)
    results = evaluate()
    assert all(result.status == "reserved" for result in results if result.split == "held-out")
