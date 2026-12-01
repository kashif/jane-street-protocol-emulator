# SPDX-FileCopyrightText: (c) 2026 Kashif Rasul
# SPDX-License-Identifier: Apache-2.0

"""End-to-end tests for the Tiny Tapeout wrapper and host SPI interface."""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import (
    ClockCycles,
    FallingEdge,
    ReadOnly,
    RisingEdge,
    Timer,
    with_timeout,
)

from architecture.pio_isa import OPCODES, instruction
from architecture.pio_machine import PioMachine
from software.examples import i2c_write, spi_mode0_tx, uart_tx
from software.protocol_engine import (
    Response,
    load_begin_frame,
    load_commit_frame,
    program_frame,
    rx_pop_frame,
    select_frame,
    start_frame,
    tx_push_frame,
)


def set_spi(dut, *, mosi=0, cs=1, sclk=0):
    dut.ui_in.value = mosi | (cs << 1) | (sclk << 2)


async def reset(dut):
    dut.ena.value = 1
    set_spi(dut)
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 4)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 4)


async def spi_frame(dut, frame, *, return_before_command=False):
    """Send one LSB-first frame at clk/8.

    When return_before_command is true, return on the falling edge immediately
    before the engine consumes frame_valid. This provides exact alignment for
    the START command without bypassing the SPI receiver.
    """

    set_spi(dut, cs=0)
    await ClockCycles(dut.clk, 4)

    for bit_index in range(32):
        bit = (frame >> bit_index) & 1
        set_spi(dut, mosi=bit, cs=0, sclk=0)
        await ClockCycles(dut.clk, 4)
        set_spi(dut, mosi=bit, cs=0, sclk=1)
        if bit_index != 31:
            await ClockCycles(dut.clk, 4)
            continue

        # Synchronizer latency depends on phase, so align to the receiver's
        # accepted-frame pulse instead of encoding that latency in the test.
        await with_timeout(RisingEdge(dut.user_project.frame_valid), 2, "us")
        await FallingEdge(dut.clk)
        set_spi(dut)
        if return_before_command:
            return

    # Let CS propagate through the synchronizer and let the top level consume
    # frame_valid before another frame begins.
    await ClockCycles(dut.clk, 4)


async def spi_partial_frame(dut, frame, bit_count):
    """Clock fewer than 32 bits and abort the frame by raising CS."""

    assert 0 <= bit_count < 32
    set_spi(dut, cs=0)
    await ClockCycles(dut.clk, 4)
    for bit_index in range(bit_count):
        bit = (frame >> bit_index) & 1
        set_spi(dut, mosi=bit, cs=0, sclk=0)
        await ClockCycles(dut.clk, 4)
        set_spi(dut, mosi=bit, cs=0, sclk=1)
        await ClockCycles(dut.clk, 4)
    set_spi(dut)
    await ClockCycles(dut.clk, 5)


async def spi_frame_timed(dut, frame, *, half_period_ns, phase_ns):
    """Send a frame with asynchronous host timing."""

    await Timer(phase_ns, unit="ns")
    set_spi(dut, cs=0)
    await Timer(80, unit="ns")
    for bit_index in range(32):
        bit = (frame >> bit_index) & 1
        set_spi(dut, mosi=bit, cs=0, sclk=0)
        await Timer(half_period_ns, unit="ns")
        set_spi(dut, mosi=bit, cs=0, sclk=1)
        if bit_index == 31:
            await with_timeout(RisingEdge(dut.user_project.frame_valid), 2, "us")
            await FallingEdge(dut.clk)
            set_spi(dut)
            await ClockCycles(dut.clk, 4)
            return
        await Timer(half_period_ns, unit="ns")


async def load_program(dut, words):
    assert 1 <= len(words) <= 64
    await spi_frame(dut, load_begin_frame(len(words)))
    for address, word in enumerate(words):
        await spi_frame(dut, program_frame(address, word))
    await spi_frame(dut, load_commit_frame())


async def start_aligned(dut, model):
    await spi_frame(dut, start_frame(), return_before_command=True)
    model.start()
    # frame_valid is consumed by the engine on this edge. Execution begins on
    # the following edge, matching the first call to model.step().
    await RisingEdge(dut.clk)
    await ReadOnly()
    assert int(dut.uo_out.value) & 0x80
    await FallingEdge(dut.clk)


async def start_example(dut):
    """Start an example at a known edge without using the machine model."""

    await spi_frame(dut, start_frame(), return_before_command=True)
    await RisingEdge(dut.clk)
    await ReadOnly()
    assert int(dut.uo_out.value) & 0x80
    await FallingEdge(dut.clk)


def status_for(state):
    return (
        (state.running << 7)
        | (state.halted << 6)
        | (state.wait_timeout << 5)
        | (state.tx_full << 4)
        | (state.tx_empty << 3)
        | (state.rx_full << 2)
        | (state.rx_empty << 1)
    )


async def read_response(dut, response):
    await spi_frame(dut, select_frame(response))
    return int(dut.uo_out.value)


@cocotb.test()
async def test_reset_and_incomplete_spi_frame_are_safe(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)

    assert int(dut.uio_out.value) == 0
    assert int(dut.uio_oe.value) == 0
    # Empty TX and RX FIFOs are status, not an error or an unsafe output.
    assert int(dut.uo_out.value) == 0x0A

    await spi_partial_frame(dut, start_frame(), 17)
    assert int(dut.uio_out.value) == 0
    assert int(dut.uio_oe.value) == 0
    assert int(dut.uo_out.value) == 0x0A


@cocotb.test()
async def test_transactional_loader_rejects_unsafe_start_and_bad_writes(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)

    # START is inert until a complete program has been committed.
    await spi_frame(dut, start_frame())
    assert not (int(dut.uo_out.value) & 0x80)
    assert await read_response(dut, Response.LOADER) == 0

    # A partial load cannot be started or committed.
    await spi_frame(dut, load_begin_frame(2))
    await spi_frame(dut, program_frame(0, instruction("nop")))
    await spi_frame(dut, start_frame())
    assert await read_response(dut, Response.STATUS) == 0x0A
    await spi_frame(dut, load_commit_frame())
    assert await read_response(dut, Response.LOADER) == 0x80

    # Out-of-order and duplicate addresses poison the current transaction.
    await spi_frame(dut, load_begin_frame(2))
    await spi_frame(dut, program_frame(1, instruction("halt")))
    await spi_frame(dut, load_commit_frame())
    assert await read_response(dut, Response.LOADER) == 0x80

    await spi_frame(dut, load_begin_frame(2))
    await spi_frame(dut, program_frame(0, instruction("nop")))
    await spi_frame(dut, program_frame(0, instruction("halt")))
    await spi_frame(dut, load_commit_frame())
    assert await read_response(dut, Response.LOADER) == 0x80

    # A committed program cannot fall through its declared length into stale
    # instruction memory.
    await load_program(dut, [instruction("set_oe", 0xFF)])
    assert await read_response(dut, Response.LOADER) == 0x20
    await spi_frame(dut, select_frame(Response.STATUS))
    await start_example(dut)
    await ClockCycles(dut.clk, 2)
    await ReadOnly()
    assert int(dut.uo_out.value) & 0x40
    assert not (int(dut.uo_out.value) & 0x80)
    assert int(dut.uio_oe.value) == 0


@cocotb.test()
async def test_load_begin_aborts_execution_and_reset_clears_loader(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)

    looping_program = [
        instruction("set_oe", 0xFF),
        instruction("jump", 1),
    ]
    await load_program(dut, looping_program)
    assert await read_response(dut, Response.LOADER) == 0x20
    await spi_frame(dut, select_frame(Response.STATUS))
    await start_example(dut)
    await ClockCycles(dut.clk, 4)
    await ReadOnly()
    assert int(dut.uo_out.value) & 0x80
    assert int(dut.uio_oe.value) == 0xFF
    await FallingEdge(dut.clk)

    # Beginning a replacement load invalidates the old program immediately
    # when the command is accepted and releases every protocol pin.
    await spi_frame(dut, load_begin_frame(1))
    assert not (int(dut.uo_out.value) & 0x80)
    assert int(dut.uio_oe.value) == 0
    assert await read_response(dut, Response.LOADER) == 0x40

    await reset(dut)
    assert int(dut.uio_oe.value) == 0
    assert await read_response(dut, Response.LOADER) == 0


@cocotb.test()
async def test_fifo_full_empty_and_overflow_behavior(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)

    transfer_program = []
    for _ in range(4):
        transfer_program.extend((instruction("load_tx"), instruction("push_rx")))
    transfer_program.append(instruction("halt"))
    await load_program(dut, transfer_program)

    for value in (0x10, 0x20, 0x30, 0x40, 0x50):
        await spi_frame(dut, tx_push_frame(value))
    status = await read_response(dut, Response.STATUS)
    assert status & 0x10
    assert not (status & 0x08)

    await start_example(dut)
    for _ in range(32):
        await RisingEdge(dut.clk)
        await ReadOnly()
        if int(dut.uo_out.value) & 0x40:
            break
        await FallingEdge(dut.clk)
    else:
        raise AssertionError("FIFO transfer program did not halt")
    await FallingEdge(dut.clk)

    status = int(dut.uo_out.value)
    assert status & 0x08
    assert status & 0x04
    for expected in (0x10, 0x20, 0x30, 0x40):
        assert await read_response(dut, Response.RX_DATA) == expected
        await spi_frame(dut, rx_pop_frame())

    # The fifth TX write and an RX pop on empty are both ignored.
    await spi_frame(dut, rx_pop_frame())
    status = await read_response(dut, Response.STATUS)
    assert status & 0x02
    assert not (status & 0x04)


@cocotb.test()
async def test_host_spi_accepts_supported_rates_and_phases(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)

    frames = (
        (load_begin_frame(1), 60, 1),
        (program_frame(0, instruction("jump", 0)), 80, 7),
        (load_commit_frame(), 100, 13),
    )
    for frame, half_period_ns, phase_ns in frames:
        await spi_frame_timed(
            dut,
            frame,
            half_period_ns=half_period_ns,
            phase_ns=phase_ns,
        )
    assert await read_response(dut, Response.LOADER) == 0x20
    await spi_frame(dut, select_frame(Response.STATUS))
    await spi_frame_timed(dut, start_frame(), half_period_ns=60, phase_ns=11)
    assert int(dut.uo_out.value) & 0x80


@cocotb.test()
async def test_spi_program_start_and_responses_match_model(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)

    words = [
        instruction("set_out", 0xA5),
        instruction("set_oe", 0xFF),
        instruction("sample", 0xFF, duration=3),
        instruction("set_out", 0x5A, duration=2),
        instruction("halt"),
    ]
    model = PioMachine()
    model.load_program(words)
    await load_program(dut, words)
    await start_aligned(dut, model)

    for cycle in range(32):
        pin_in = (0xD3 + cycle * 7) & 0xFF
        dut.uio_in.value = pin_in
        expected = model.step(pin_in)
        await RisingEdge(dut.clk)
        await ReadOnly()
        assert int(dut.uio_out.value) == expected.pin_out, f"cycle {cycle} output"
        assert int(dut.uio_oe.value) == expected.pin_oe, f"cycle {cycle} OE"
        assert int(dut.uo_out.value) == status_for(expected), f"cycle {cycle} status"
        await FallingEdge(dut.clk)
        if expected.halted:
            break
    else:
        raise AssertionError("program did not halt")

    # Response mux selections are themselves exercised over SPI.
    await spi_frame(dut, select_frame(Response.SAMPLE))
    assert int(dut.uo_out.value) == model.sample_data
    await spi_frame(dut, select_frame(Response.PC))
    assert int(dut.uo_out.value) == model.pc
    await spi_frame(dut, select_frame(Response.STATUS))
    assert int(dut.uo_out.value) == status_for(model.snapshot())


@cocotb.test()
async def test_spi_tx_rx_fifos_and_shift_loop_match_model(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)

    words = [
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
    model.load_program(words)
    assert model.tx_push(0xA5)

    await load_program(dut, words)
    await spi_frame(dut, tx_push_frame(0xA5))
    await start_aligned(dut, model)

    received = 0x3C
    input_bit = 0
    for cycle in range(160):
        word = model.imem[model.pc]
        shifting_in = (
            model.running
            and model.hold_count == 0
            and (word >> 12) == OPCODES["shift_in"]
        )
        pin_in = ((received >> input_bit) & 1) if shifting_in else 0
        if shifting_in:
            input_bit += 1
        dut.uio_in.value = pin_in
        expected = model.step(pin_in)
        await RisingEdge(dut.clk)
        await ReadOnly()
        assert int(dut.uio_out.value) == expected.pin_out, f"cycle {cycle} output"
        assert int(dut.uio_oe.value) == expected.pin_oe, f"cycle {cycle} OE"
        assert int(dut.uo_out.value) == status_for(expected), f"cycle {cycle} status"
        await FallingEdge(dut.clk)
        if expected.halted:
            break
    else:
        raise AssertionError("FIFO/shift program did not halt")

    assert input_bit == 8
    await spi_frame(dut, select_frame(Response.RX_DATA))
    assert int(dut.uo_out.value) == received

    assert model.rx_pop() == received
    await spi_frame(dut, rx_pop_frame())
    await spi_frame(dut, select_frame(Response.STATUS))
    assert int(dut.uo_out.value) == status_for(model.snapshot())


@cocotb.test()
async def test_uart_example_against_independent_receiver(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)

    value = 0xA5
    bit_cycles = 4
    await load_program(dut, uart_tx(value, bit_cycles=bit_cycles))
    await start_example(dut)

    # Locate the start bit from externally visible pin state.
    for _ in range(32):
        await RisingEdge(dut.clk)
        await ReadOnly()
        if int(dut.uio_oe.value) & 1 and not (int(dut.uio_out.value) & 1):
            break
        await FallingEdge(dut.clk)
    else:
        raise AssertionError("UART receiver did not observe a start bit")

    samples = []
    for bit_index in range(10):
        clocks = bit_cycles // 2 if bit_index == 0 else bit_cycles
        await ClockCycles(dut.clk, clocks)
        await ReadOnly()
        samples.append(int(dut.uio_out.value) & 1)

    decoded = sum(samples[bit + 1] << bit for bit in range(8))
    assert samples[0] == 0
    assert decoded == value
    assert samples[9] == 1


@cocotb.test()
async def test_spi_example_against_independent_mode0_target(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)

    value = 0x96
    await load_program(dut, spi_mode0_tx(value, half_period_cycles=2))
    await start_example(dut)

    previous_sclk = 0
    received = 0
    received_bits = 0
    for _ in range(128):
        await RisingEdge(dut.clk)
        await ReadOnly()
        outputs = int(dut.uio_out.value)
        enables = int(dut.uio_oe.value)
        sclk = (outputs >> 1) & 1
        if (enables & 0x03) == 0x03 and not previous_sclk and sclk:
            received = (received << 1) | (outputs & 1)
            received_bits += 1
            if received_bits == 8:
                break
        previous_sclk = sclk
        await FallingEdge(dut.clk)
    else:
        raise AssertionError("SPI target did not observe eight rising clock edges")

    assert received == value


@cocotb.test()
async def test_i2c_example_against_independent_stretching_target(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)

    value = 0xA5
    dut.uio_in.value = 0xFF
    await load_program(dut, i2c_write(value, phase_cycles=2, stretch_timeout=8))
    await start_example(dut)

    bits = []
    started = False
    stopped = False
    ack_active = False
    ack_seen = False
    stretched = False
    stretch_remaining = 0
    previous_sda = 1
    previous_scl = 1
    previous_controller_scl_low = False

    for _ in range(512):
        await FallingEdge(dut.clk)
        enables = int(dut.uio_oe.value)
        controller_sda_low = bool(enables & 0x01)
        controller_scl_low = bool(enables & 0x02)

        # ACK begins while the controller holds the ninth clock low and has
        # released SDA. It remains asserted through that clock's high phase.
        if (
            started
            and len(bits) == 8
            and controller_scl_low
            and not controller_sda_low
            and not ack_seen
        ):
            ack_active = True
        if ack_active and ack_seen and controller_scl_low:
            ack_active = False

        # Stretch the third data clock for three system clocks. This target
        # reacts only to bus ownership and observed edges, not engine state.
        if (
            started
            and len(bits) == 2
            and previous_controller_scl_low
            and not controller_scl_low
            and not stretched
        ):
            stretch_remaining = 3
            stretched = True
        target_scl_low = stretch_remaining > 0
        if stretch_remaining:
            stretch_remaining -= 1

        sda = 0 if controller_sda_low or ack_active else 1
        scl = 0 if controller_scl_low or target_scl_low else 1
        dut.uio_in.value = sda | (scl << 1) | 0xFC

        if not started and previous_sda == 1 and sda == 0 and scl == 1:
            started = True
        if started and previous_scl == 0 and scl == 1:
            if len(bits) < 8:
                bits.append(sda)
            elif not ack_seen:
                assert sda == 0, "I2C target did not hold ACK low"
                ack_seen = True
        if ack_seen and previous_sda == 0 and sda == 1 and scl == 1:
            stopped = True
            break

        previous_sda = sda
        previous_scl = scl
        previous_controller_scl_low = controller_scl_low
    else:
        raise AssertionError("I2C transaction did not reach STOP")

    decoded = 0
    for bit in bits:
        decoded = (decoded << 1) | bit
    assert started
    assert stretched
    assert ack_seen
    assert stopped
    assert decoded == value
