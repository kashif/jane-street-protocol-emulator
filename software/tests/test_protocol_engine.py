import pytest

from architecture.pio_machine import PioMachine
from software.examples import i2c_write, spi_mode0_tx, uart_rx, uart_tx
from software.protocol_engine import (
    Command,
    ProtocolEngineHost,
    Response,
    assemble_instruction,
    disassemble_instruction,
    frame_bits_lsb_first,
    frame_bytes_lsb_first,
    load_begin_frame,
    load_commit_frame,
    program_frame,
    program_frames,
    rx_pop_frame,
    select_frame,
    start_frame,
    tx_push_frame,
)


def test_instruction_round_trip():
    for operation, immediate, duration in (
        ("set_out", 0xA5, 1),
        ("sample", 0x3C, 16),
        ("loop_jnz", 7, 2),
        ("halt", 0, 1),
    ):
        word = assemble_instruction(operation, immediate, duration)
        decoded = disassemble_instruction(word)
        assert (decoded.operation, decoded.immediate, decoded.duration) == (
            operation,
            immediate,
            duration,
        )


def test_command_layout_matches_rtl_contract():
    assert program_frame(0x2A, 0xBEEF) == (0x2A << 22) | (0xBEEF << 6)
    assert start_frame() == Command.START << 28
    assert load_begin_frame(64) == (Command.LOAD_BEGIN << 28) | 64
    assert load_commit_frame() == Command.LOAD_COMMIT << 28
    assert tx_push_frame(0xA5) == (Command.TX_PUSH << 28) | 0xA5
    assert select_frame(Response.RX_DATA) == (Command.SELECT << 28) | 2
    assert rx_pop_frame() == Command.RX_POP << 28


def test_wire_order_is_explicit():
    frame = 0x12345678
    bits = frame_bits_lsb_first(frame)
    assert bits[:8] == tuple((0x78 >> bit) & 1 for bit in range(8))
    assert frame_bytes_lsb_first(frame) == bytes((0x78, 0x56, 0x34, 0x12))


def test_transport_neutral_host_emits_complete_sequence():
    sent = []
    host = ProtocolEngineHost(sent.append)
    words = [assemble_instruction("nop"), assemble_instruction("halt")]
    host.load_program(words)
    host.tx_push(0x96)
    host.select(Response.STATUS)
    host.start()
    host.rx_pop()
    assert sent == [
        load_begin_frame(len(words)),
        *program_frames(words),
        load_commit_frame(),
        tx_push_frame(0x96),
        select_frame(Response.STATUS),
        start_frame(),
        rx_pop_frame(),
    ]


@pytest.mark.parametrize(
    "program",
    (uart_tx(0xA5), uart_rx(), spi_mode0_tx(0x96), i2c_write(0xA5)),
)
def test_examples_fit_instruction_memory_and_end_in_halt(program):
    assert 1 <= len(program) <= 64
    assert disassemble_instruction(program[-1]).operation == "halt"


def run_to_halt(program, pin_input=lambda machine: 0, limit=512):
    machine = PioMachine()
    machine.load_program(program)
    machine.start()
    trace = []
    for _ in range(limit):
        trace.append(machine.step(pin_input(machine)))
        if machine.halted:
            return machine, trace
    raise AssertionError("example program did not halt")


def test_uart_tx_example_waveform():
    bit_cycles = 4
    machine, trace = run_to_halt(uart_tx(0xA5, bit_cycles=bit_cycles))
    bits = [0, 1, 0, 1, 0, 0, 1, 0, 1, 1]
    observed = [state.pin_out & 1 for state in trace[2 : 2 + 10 * bit_cycles]]
    assert observed == [bit for bit in bits for _ in range(bit_cycles)]
    assert machine.halted


def test_uart_rx_example_captures_byte():
    value = 0x3C
    next_bit = 0

    def uart_input(machine):
        nonlocal next_bit
        operation = disassemble_instruction(machine.imem[machine.pc]).operation
        if machine.running and machine.hold_count == 0 and operation == "shift_in":
            level = (value >> next_bit) & 1
            next_bit += 1
            return level
        return 0

    machine, _ = run_to_halt(uart_rx(bit_cycles=4), uart_input)
    assert next_bit == 8
    assert machine.rx_fifo == [value]


def test_spi_mode0_example_waveform():
    half_period = 2
    value = 0x96
    _, trace = run_to_halt(
        spi_mode0_tx(value, half_period_cycles=half_period)
    )
    observed = [
        (state.pin_out & 1, (state.pin_out >> 1) & 1)
        for state in trace[2 : 2 + 16 * half_period]
    ]
    expected = []
    for bit_index in reversed(range(8)):
        data = (value >> bit_index) & 1
        expected.extend([(data, 0)] * half_period)
        expected.extend([(data, 1)] * half_period)
    assert observed == expected


def test_i2c_example_handles_released_clock_and_ack():
    scl_high_sda_low = 1 << 1
    machine, _ = run_to_halt(
        i2c_write(0xA5),
        lambda _machine: scl_high_sda_low,
    )
    assert machine.sample_data & 1 == 0
    assert not machine.wait_timeout
    assert machine.pin_oe == 0


@pytest.mark.parametrize(
    ("call", "message"),
    (
        (lambda: assemble_instruction("bad"), "unknown"),
        (lambda: assemble_instruction("nop", duration=17), "duration"),
        (lambda: program_frame(64, 0), "address"),
        (lambda: tx_push_frame(256), "eight bits"),
        (lambda: select_frame(5), "unknown"),
        (lambda: load_begin_frame(0), "length"),
    ),
)
def test_invalid_values_are_rejected(call, message):
    with pytest.raises(ValueError, match=message):
        call()
