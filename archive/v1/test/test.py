# SPDX-FileCopyrightText: (c) 2026 Kashif Rasul
# SPDX-License-Identifier: Apache-2.0

"""End-to-end tests for the Tiny Tapeout wrapper and host SPI interface."""

import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import (
    ClockCycles,
    FallingEdge,
    ReadOnly,
    RisingEdge,
    Timer,
)

from architecture import density
from architecture.pio_isa import OPCODES, instruction
from architecture.pio_machine import PioMachine
from software.ethernet_10bt import preamble_sfd as ethernet_preamble_sfd
from software.ethernet_10bt import minimum_frame_program
from software.examples import i2c_write, spi_mode0_tx, uart_rx, uart_tx, uart_tx_fifo
from software.held_out import jtag_scan_dr, onewire_read_slot, ws2812b_tx
from software.ps2 import decode_frame as decode_ps2_frame, receive_frame as receive_ps2_frame
from software.stream_examples import ws2812b_stream_pixel
from software.symbol_stream import symbol_stream
from software.timed_pair import hold_pair, select_pair
from software.usb_ls import data0_timed_pair
from software.usb_ls import handshake as usb_ls_handshake
from software.protocol_engine import (
    Response,
    fifo_clear_frame,
    load_begin_frame,
    load_commit_frame,
    program_frame,
    rx_pop_frame,
    select_frame,
    start_frame,
    stop_frame,
    sync_bypass_frame,
    tx_push_frame,
)

TIMED_PINS_ENABLED = os.getenv("TIMED_PINS", "1") == "1"
TIMED_PAIR_ENABLED = os.getenv("TIMED_PAIR", "1") == "1"
SYMBOL_TX_ENABLED = os.getenv("SYMBOL_TX", "1") == "1"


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


async def spi_frame(dut, frame):
    """Send one LSB-first frame and wait for the public command to settle."""

    await clock_spi_bits(dut, frame, 32)
    await ClockCycles(dut.clk, 8)
    await FallingEdge(dut.clk)


async def clock_spi_bits(dut, frame, bit_count):
    """Clock bits at clk/8, then release CS on a falling system-clock edge."""

    await FallingEdge(dut.clk)
    set_spi(dut, cs=0)
    await ClockCycles(dut.clk, 4)
    for bit_index in range(bit_count):
        bit = (frame >> bit_index) & 1
        set_spi(dut, mosi=bit, cs=0, sclk=0)
        await ClockCycles(dut.clk, 4)
        set_spi(dut, mosi=bit, cs=0, sclk=1)
        await ClockCycles(dut.clk, 4)
    await FallingEdge(dut.clk)
    set_spi(dut)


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
        await Timer(half_period_ns, unit="ns")
    set_spi(dut)
    await ClockCycles(dut.clk, 8)
    await FallingEdge(dut.clk)


async def load_program(dut, words):
    assert 1 <= len(words) <= 64
    await spi_frame(dut, load_begin_frame(len(words)))
    for address, word in enumerate(words):
        await spi_frame(dut, program_frame(address, word))
    await spi_frame(dut, load_commit_frame())


async def start_aligned(dut, model):
    await start_example(dut)
    model.start()


async def start_example(dut):
    """Align the first instruction to the public RUNNING status transition."""

    assert not (int(dut.uo_out.value) & 0x80)
    await clock_spi_bits(dut, start_frame(), 32)
    for _ in range(16):
        await RisingEdge(dut.clk)
        await ReadOnly()
        running = bool(int(dut.uo_out.value) & 0x80)
        await FallingEdge(dut.clk)
        if running:
            return
    raise AssertionError("START did not assert RUNNING")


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


async def capture_usb_ls(dut, program):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)
    await load_program(dut, program)
    await start_example(dut)

    # Collect the driven pair from the first low-speed K state until release.
    waveform = []
    for _ in range(1800):
        await RisingEdge(dut.clk)
        await ReadOnly()
        enables = int(dut.uio_oe.value)
        lines = int(dut.uio_out.value)
        halted = bool(int(dut.uo_out.value) & 0x40)
        if waveform or (enables == 3 and lines == 1):
            if halted:
                assert enables == 0
                break
            assert enables == 3 and lines in (0, 1, 2)
            waveform.append(lines)
        await FallingEdge(dut.clk)
    else:
        raise AssertionError("USB packet did not finish")

    # Check every cycle within each 1.5 Mbit/s symbol and decode NRZI
    # independently of the generator. USB line states are K=1, J=2, SE0=0.
    symbols = []
    for bit in range(round(len(waveform) * 1.5 / 50)):
        start = round(bit * 50 / 1.5)
        end = round((bit + 1) * 50 / 1.5)
        segment = waveform[start:end]
        assert len(segment) in (33, 34) and len(set(segment)) == 1
        symbols.append(segment[0])
    assert len(waveform) == round(len(symbols) * 50 / 1.5)
    assert symbols[:8] == [1, 2, 1, 2, 1, 2, 1, 1]
    assert symbols[-3:] == [0, 0, 2]
    return waveform, symbols


@cocotb.test(skip=not SYMBOL_TX_ENABLED)
@cocotb.parametrize(clock_mhz=[40, 50])
async def test_symbol_stream_ethernet_full_frame(dut, clock_mhz):
    period = 1000 // clock_mhz
    cocotb.start_soon(Clock(dut.clk, period, unit="ns").start())
    await reset(dut)
    payload = bytes((37 * index + 19) % 256 for index in range(46))
    program = minimum_frame_program(payload, clock_mhz)
    await load_program(dut, program)
    await start_example(dut)

    waveform = []
    for _ in range(3500):
        await RisingEdge(dut.clk)
        await ReadOnly()
        line, enable = int(dut.uio_out.value), int(dut.uio_oe.value)
        if int(dut.uo_out.value) & 0x40:
            assert enable == 0
            break
        if waveform or (enable == 3 and line == 2):
            assert enable == 3 and line in (0, 1, 2)
            waveform.append(line)
        await FallingEdge(dut.clk)
    else:
        raise AssertionError("Ethernet frame did not finish")

    clocks = 100 // period
    center = 2 if clock_mhz == 40 else 3
    recovered = bytearray(72)
    for index in range(72 * 8):
        cell = waveform[index * clocks : (index + 1) * clocks]
        assert cell in ([2] * center + [1] * (clocks - center),
                        [1] * center + [2] * (clocks - center)), index
        recovered[index // 8] |= int(cell[-1] == 1) << (index % 8)
    assert recovered[:8] == b"\x55" * 7 + b"\xD5"
    assert recovered[8:22] == bytes.fromhex("ffffffffffff 020000000001 88b5")
    assert recovered[22:-4] == payload

    residue = 0xFFFFFFFF
    for byte in recovered[8:]:
        for bit in range(8):
            feedback = (residue ^ (byte >> bit)) & 1
            residue = (residue >> 1) ^ (0xEDB88320 if feedback else 0)
    assert residue == 0xDEBB20E3
    trailer = waveform[72 * 8 * clocks:]
    assert trailer == [1] * (10 if clock_mhz == 40 else 13) + [0] * (96 * clocks)
    dut._log.info("Ethernet full frame at %d MHz: %d words, %d waveform clocks",
                  clock_mhz, len(program), len(waveform))


@cocotb.test(skip=not SYMBOL_TX_ENABLED)
async def test_symbol_stream_non_manchester_odd_length(dut):
    """Two data codes with unequal phase durations and all four levels."""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)
    # Two packed words resemble LOAD_TX and PUSH_RX opcodes. Streaming
    # them as data must leave both FIFOs alone.
    data = b"\x81\x70\xA6\xA0\x06"
    program = [
        instruction("set_out", 1),
        instruction("set_oe", 0xA1),
        *symbol_stream(data, pins=(5, 7), zero=((2, 1), (3, 2)), one=((1, 3), (0, 1))),
        instruction("halt"),
    ]
    await load_program(dut, program)
    await spi_frame(dut, tx_push_frame(0x5A))
    await start_example(dut)

    actual = []
    started = False
    for _ in range(200):
        await RisingEdge(dut.clk)
        await ReadOnly()
        if int(dut.uo_out.value) & 0x40:
            assert int(dut.uio_oe.value) == 0
            break
        value = int(dut.uio_out.value)
        started = started or value != 1
        if started:
            assert int(dut.uio_oe.value) == 0xA1
            actual.append(value)
        await FallingEdge(dut.clk)
    else:
        raise AssertionError("generic symbol stream did not finish")
    expected = []
    for byte in data:
        for bit in range(8):
            expected.extend([0x21, 0x21, 0x21, 0x01] if byte >> bit & 1 else [0x81, 0xA1, 0xA1])
    assert actual == expected
    assert int(dut.uo_out.value) & 0x0C == 0
    assert int(dut.uo_out.value) & 0x02


@cocotb.test(skip=not SYMBOL_TX_ENABLED)
async def test_symbol_stream_skips_data_at_top_of_memory(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)
    program = [
        instruction("set_oe", 3),
        *symbol_stream(bytes(112), pins=(0, 1), zero=((2, 1), (1, 1)), one=((1, 1), (2, 1))),
    ]
    assert len(program) == 64
    await load_program(dut, program)
    await start_example(dut)
    # 8 setup/launch cycles, 1792 output cycles and one bounds halt cycle.
    await ClockCycles(dut.clk, 1801)
    await ReadOnly()
    assert int(dut.uo_out.value) & 0x40
    assert int(dut.uio_oe.value) == 0
    await FallingEdge(dut.clk)
    assert await read_response(dut, Response.PC) == 64


@cocotb.test(skip=not SYMBOL_TX_ENABLED)
async def test_symbol_stream_load_begin_releases_outputs(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)
    program = minimum_frame_program(bytes(46))
    await load_program(dut, program)
    await start_example(dut)
    await ClockCycles(dut.clk, 15)
    await ReadOnly()
    assert int(dut.uo_out.value) & 0x80
    assert int(dut.uio_oe.value) == 3
    await FallingEdge(dut.clk)
    await spi_frame(dut, load_begin_frame(1))
    assert int(dut.uio_oe.value) == 0
    assert not (int(dut.uo_out.value) & 0x80)


@cocotb.test(skip=not SYMBOL_TX_ENABLED)
@cocotb.parametrize(count=[0, 5, 255])
async def test_symbol_stream_rejects_bad_length(dut, count):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)
    # Two packed words remain. No valid data may be transmitted for these counts.
    await load_program(dut, [select_pair(0, 1), instruction("set_oe", 3),
                             0xE300 | count, 0x5555, 0xFFFF])
    await start_example(dut)
    await ClockCycles(dut.clk, 3)
    await ReadOnly()
    assert int(dut.uo_out.value) & 0x40
    assert int(dut.uio_out.value) == 0
    assert int(dut.uio_oe.value) == 0


@cocotb.test()
@cocotb.parametrize(clock_mhz=[40, 50])
async def test_ethernet_10bt_preamble_sfd(dut, clock_mhz):
    system_period = 1000 // clock_mhz
    cocotb.start_soon(Clock(dut.clk, system_period, unit="ns").start())
    await reset(dut)
    program = ethernet_preamble_sfd(clock_mhz)
    await load_program(dut, program)
    await start_example(dut)

    samples = []
    for _ in range(340):
        await RisingEdge(dut.clk)
        await ReadOnly()
        line = int(dut.uio_out.value)
        enable = int(dut.uio_oe.value)
        if int(dut.uo_out.value) & 0x40:
            assert enable == 0
            break
        if samples or line:
            assert enable == 3 and line in (1, 2)
            samples.append(line)
        await FallingEdge(dut.clk)
    else:
        raise AssertionError("Manchester preamble did not halt")

    clocks_per_bit = 100 // system_period
    assert len(samples) == 64 * clocks_per_bit
    result = bytearray(8)
    midpoints_ns = set()
    for bit in range(64):
        cell = samples[bit * clocks_per_bit : (bit + 1) * clocks_per_bit]
        transitions = [i for i in range(1, len(cell)) if cell[i - 1] != cell[i]]
        assert len(transitions) == 1, (bit, cell)
        midpoints_ns.add(transitions[0] * system_period)
        result[bit // 8] |= int(cell[-1] == 1) << (bit % 8)
    assert result == b"\x55" * 7 + b"\xD5"
    assert midpoints_ns == ({50} if clock_mhz == 40 else {60})
    dut._log.info("Manchester preamble at %d MHz: %d words, %d waveform clocks",
                  clock_mhz, len(program), len(samples))


@cocotb.test()
@cocotb.parametrize(packet=[("ACK", 0xD2), ("NAK", 0x5A)])
async def test_usb_ls_handshake_waveform(dut, packet):
    name, expected_pid = packet
    program = usb_ls_handshake(name)
    waveform, symbols = await capture_usb_ls(dut, program)
    assert len(symbols) == 19
    previous = symbols[7]
    decoded_pid = 0
    for index, current in enumerate(symbols[8:16]):
        assert current in (1, 2)
        decoded_pid |= int(previous == current) << index
        previous = current
    assert decoded_pid == expected_pid
    assert (decoded_pid >> 4) ^ (decoded_pid & 0x0F) == 0x0F
    dut._log.info("USB low-speed %s: %d words, %d waveform clocks",
                  name, len(program), len(waveform))


@cocotb.test(skip=not TIMED_PAIR_ENABLED)
@cocotb.parametrize(payload=[0x00, 0x14, 0x55, 0xFF])
async def test_usb_ls_data0_waveform(dut, payload):
    program = data0_timed_pair(payload)
    waveform, symbols = await capture_usb_ls(dut, program)

    decoded = []
    previous, consecutive_ones, stuffed = symbols[7], 1, 0
    for current in symbols[8:-3]:
        assert current in (1, 2)
        bit = int(current == previous)
        previous = current
        if consecutive_ones == 6:
            assert bit == 0, "missing USB stuffed zero"
            stuffed += 1
            consecutive_ones = 0
        else:
            decoded.append(bit)
            consecutive_ones = consecutive_ones + 1 if bit else 0
    assert len(decoded) == 32 and consecutive_ones < 6
    if payload == 0xFF:
        assert stuffed > 0
    pid, recovered = (sum(decoded[base + bit] << bit for bit in range(8)) for base in (0, 8))
    assert (pid, recovered) == (0xC3, payload)

    # USB CRC-16 takes the data and transmitted CRC to residue 0xB001.
    remainder = 0xFFFF
    for bit in decoded[8:]:
        feedback = (remainder & 1) ^ bit
        remainder = (remainder >> 1) ^ (0xA001 if feedback else 0)
    assert remainder == 0xB001
    dut._log.info("USB DATA0 0x%02x: %d words, %d waveform clocks",
                  payload, len(program), len(waveform))


@cocotb.test()
@cocotb.parametrize(case=[
    (0x1C, 3, None),
    (0x83, 13, None),
    (0xA6, 7, "parity"),
    (0xA6, 11, "start"),
    (0xA6, 17, "stop"),
])
async def test_ps2_keyboard_rx_with_independent_clock(dut, case):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)
    dut.uio_in.value = 3
    value, offset_ns, fault = case
    program = receive_ps2_frame()
    await load_program(dut, program)
    await start_example(dut)

    data = [(value >> bit) & 1 for bit in range(8)]
    parity = int(sum(data) % 2 == 0)
    bits = [int(fault == "start"), *data, parity ^ int(fault == "parity"),
            int(fault != "stop")]
    # The keyboard owns both wires and advances in simulator time. Neither
    # its clock nor its data sequence depends on the receiver's state.
    await Timer(40_000 + offset_ns, unit="ns")
    for index, bit in enumerate(bits):
        dut.uio_in.value = 2 | bit
        await Timer(9_000, unit="ns")
        dut.uio_in.value = bit
        await Timer(16_000 + (index * 1703) % 8000, unit="ns")
        assert int(dut.uio_oe.value) == 0
        dut.uio_in.value = 2 | bit
        await Timer(7_000 + (index * 1301) % 8000, unit="ns")
    dut.uio_in.value = 3
    await Timer(1000, unit="ns")
    assert int(dut.uo_out.value) & 0x40, "PS/2 receiver did not halt"
    assert int(dut.uio_oe.value) == 0

    received = []
    for _ in range(2):
        assert not (await read_response(dut, Response.STATUS) & 0x02)
        received.append(await read_response(dut, Response.RX_DATA))
        await spi_frame(dut, rx_pop_frame())
    assert await read_response(dut, Response.STATUS) & 0x02
    raw = bytes(received)
    assert raw[0] == sum(bit << index for index, bit in enumerate(bits[:8]))
    assert raw[1] >> 5 == sum(bit << index for index, bit in enumerate(bits[8:]))
    if fault is None:
        assert decode_ps2_frame(raw) == value
    else:
        try:
            decode_ps2_frame(raw)
        except ValueError as exc:
            assert fault in str(exc)
        else:
            raise AssertionError(f"PS/2 {fault} fault was accepted")
    dut._log.info("PS/2 %s: %d words, raw %s", fault or "valid", len(program), raw.hex())


@cocotb.test()
@cocotb.parametrize(reply=[0, 1])
async def test_held_out_onewire_read_slot(dut, reply):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)
    dut.uio_in.value = 1  # Pull-up on the idle bus.
    program = onewire_read_slot()
    await load_program(dut, program)
    await start_example(dut)

    start = release = None
    for cycle in range(3600):
        await RisingEdge(dut.clk)
        await ReadOnly()
        drives_low = bool(int(dut.uio_oe.value) & 1)
        if drives_low:
            assert not (int(dut.uio_out.value) & 1), "open-drain output drove high"
            assert release is None, "controller drove a second pulse"
            if start is None:
                start = cycle
        elif start is not None and release is None:
            release = cycle
        halted = bool(int(dut.uo_out.value) & 0x40)
        await FallingEdge(dut.clk)
        if halted:
            break
        # A zero reply pulls low from 4 us to 15 us after slot start.
        target_low = start is not None and reply == 0 and 200 <= cycle - start < 750
        dut.uio_in.value = int(not (drives_low or target_low))
    else:
        raise AssertionError("1-Wire slot did not finish")

    assert start is not None and release is not None
    assert release - start == 100
    assert cycle - start == 3500
    assert await read_response(dut, Response.SAMPLE) == reply
    dut._log.info("1-Wire reply %d: %d words, %d cycles", reply, len(program), cycle - start)


@cocotb.test()
@cocotb.parametrize(case=[(8, False), (32, False)] + ([(32, True)] if TIMED_PINS_ENABLED else []))
async def test_held_out_jtag_readback(dut, case):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)
    bit_count, compact = case
    outgoing, reply = (0xA6, 0x53) if bit_count == 8 else (0, 0xD293A65C)
    if compact:
        outgoing = 0x5C96A13E
        program = density.compact_jtag(outgoing)
    else:
        program = jtag_scan_dr(outgoing=outgoing, bit_count=bit_count)
    await load_program(dut, program)
    await start_example(dut)

    # Independent TAP transitions for the reset and data-register path.
    transitions = {
        "reset": ("idle", "reset"),
        "idle": ("idle", "select_dr"),
        "select_dr": ("capture_dr", "select_ir"),
        "select_ir": ("capture_ir", "reset"),
        "capture_dr": ("shift_dr", "exit1_dr"),
        "shift_dr": ("shift_dr", "exit1_dr"),
        "exit1_dr": ("pause_dr", "update_dr"),
        "update_dr": ("idle", "select_dr"),
    }
    state = "idle"
    previous_tck = False
    shifted_tdi = []
    modes = []
    last_transition = None
    driven_data = 0
    for cycle in range(512):
        await RisingEdge(dut.clk)
        await ReadOnly()
        pins, enables = int(dut.uio_out.value), int(dut.uio_oe.value)
        assert not enables & 0x08, "controller drove the TDO input"
        tck = bool(pins & enables & 1)
        if tck != previous_tck:
            if last_transition is not None:
                assert cycle - last_transition >= 4
            last_transition = cycle
        if tck and previous_tck:
            assert pins & 0x06 == driven_data, "TMS or TDI shifted while TCK was high"
        if tck and not previous_tck:
            assert enables & 0x07 == 0x07
            driven_data = pins & 0x06
            mode = (pins >> 1) & 1
            modes.append(mode)
            if state == "shift_dr":
                shifted_tdi.append((pins >> 2) & 1)
            state = transitions[state][mode]
        previous_tck = tck
        halted = bool(int(dut.uo_out.value) & 0x40)
        await FallingEdge(dut.clk)
        if halted:
            break
        if not tck:
            dut.uio_in.value = ((reply >> len(shifted_tdi)) & 1) << 3 if state == "shift_dr" else 0
    else:
        raise AssertionError("JTAG scan did not finish")

    assert modes == [1] * 5 + [0, 1, 0, 0] + [0] * (bit_count - 1) + [1, 1, 0]
    assert state == "idle"
    assert shifted_tdi == [(outgoing >> bit) & 1 for bit in range(bit_count)]
    received = []
    for _ in range(bit_count // 8):
        received.append(await read_response(dut, Response.RX_DATA))
        await spi_frame(dut, rx_pop_frame())
    assert int.from_bytes(bytes(received), "little") == reply
    assert await read_response(dut, Response.STATUS) & 0x02
    dut._log.info("JTAG %d bits: %d words, %d cycles", bit_count, len(program), cycle + 1)


@cocotb.test()
@cocotb.parametrize(case=(
    [(b"\x96", False), (b"\x96\x96\x96", False)]
    + ([(b"\x96\x35\xA7", False)] if TIMED_PINS_ENABLED else [])
    + ([(b"\x96\x35\xA7", True)] if SYMBOL_TX_ENABLED else [])
))
async def test_held_out_ws2812b_waveform(dut, case):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)
    data, packed = case
    if packed:
        program = ws2812b_stream_pixel(data)
    elif len(set(data)) > 1:
        program = density.compact_ws2812b(data)
    else:
        program = ws2812b_tx(data)
    await load_program(dut, program)
    await start_example(dut)

    rises, falls = [], []
    previous_high = False
    for cycle in range(17_000):
        await RisingEdge(dut.clk)
        await ReadOnly()
        enabled = bool(int(dut.uio_oe.value) & 1)
        high = enabled and bool(int(dut.uio_out.value) & 1)
        if high != previous_high:
            (rises if high else falls).append(cycle)
        previous_high = high
        halted = bool(int(dut.uo_out.value) & 0x40)
        if rises and not halted:
            assert enabled, "output floated before the latch interval"
        await FallingEdge(dut.clk)
        if halted:
            break
    else:
        raise AssertionError("WS2812B transmission did not finish")

    assert len(rises) == len(falls) == 8 * len(data)
    decoded = []
    for index, (rise, fall) in enumerate(zip(rises, falls, strict=True)):
        high_ns = (fall - rise) * 20
        assert 220 <= high_ns <= 380 or 580 <= high_ns <= 1000
        decoded.append(int(high_ns >= 580))
        assert high_ns == (640 if decoded[-1] else 300)
        if index + 1 < len(rises):
            low_ns = (rises[index + 1] - fall) * 20
            assert 580 <= low_ns <= 1000
            assert rises[index + 1] - rise == 63
    assert decoded == [(value >> bit) & 1 for value in data for bit in reversed(range(8))]
    assert (cycle - falls[-1]) * 20 > 280_000
    dut._log.info("WS2812B %d bits: %d words, %d cycles", len(decoded), len(program), cycle + 1)


@cocotb.test(skip=not TIMED_PINS_ENABLED)
async def test_timed_pin_phase_limits_match_model(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)
    ext = density.ext
    words = [
        instruction("set_oe", 0x21),
        instruction("set_out", 1),
        ext(density.SELECT_PINS, 5 | (7 << 3)),
        ext(density.HIGH_0, 0),
        ext(density.LOW_0, 255),
        ext(density.HIGH_1, 255),
        ext(density.LOW_1, 0),
        ext(density.PULSE_0),
        ext(density.PULSE_1),
        ext(density.SHIFT_CLOCK, 1),
        instruction("push_rx"),
        instruction("halt"),
    ]
    if TIMED_PAIR_ENABLED:
        words[10:10] = [select_pair(5, 6), hold_pair(3, 256), hold_pair(2, 1)]
    model = density.TimedPair() if TIMED_PAIR_ENABLED else density.TimedPins()
    model.load_program(words)
    dut.uio_in.value = 0x80
    await load_program(dut, words)
    await start_aligned(dut, model)
    for cycle in range(1100):
        state = model.step(0x80)
        await RisingEdge(dut.clk)
        await ReadOnly()
        assert int(dut.uio_out.value) == state.pin_out, cycle
        assert int(dut.uio_oe.value) == state.pin_oe, cycle
        assert int(dut.uo_out.value) == status_for(state), cycle
        await FallingEdge(dut.clk)
        if state.halted:
            break
    else:
        raise AssertionError("timed-pin boundary program did not halt")
    assert await read_response(dut, Response.RX_DATA) == 0x80


@cocotb.test()
async def test_reset_and_incomplete_spi_frame_are_safe(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)

    assert int(dut.uio_out.value) == 0
    assert int(dut.uio_oe.value) == 0
    # Empty TX and RX FIFOs are status, not an error or an unsafe output.
    assert int(dut.uo_out.value) == 0x0A

    # Arm an executable program so a wrongly accepted START is observable.
    await load_program(dut, [instruction("jump", 0)])
    for bit_count in (17, 33, 64):
        await clock_spi_bits(dut, start_frame(), bit_count)
        await ClockCycles(dut.clk, 8)
        await FallingEdge(dut.clk)
        assert int(dut.uio_out.value) == 0
        assert int(dut.uio_oe.value) == 0
        assert int(dut.uo_out.value) == 0x0A
    await start_example(dut)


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

    # A stray LOAD_COMMIT while running poisons the loader, stops execution,
    # and immediately releases every protocol pin.
    await load_program(dut, looping_program)
    await spi_frame(dut, select_frame(Response.STATUS))
    await start_example(dut)
    await ClockCycles(dut.clk, 4)
    await ReadOnly()
    assert int(dut.uo_out.value) & 0x80
    assert int(dut.uio_oe.value) == 0xFF
    await FallingEdge(dut.clk)
    await spi_frame(dut, load_commit_frame())
    assert not (int(dut.uo_out.value) & 0x80)
    assert int(dut.uio_oe.value) == 0
    assert await read_response(dut, Response.LOADER) == 0x80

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
async def test_committed_bounds_prevent_stale_fifo_operations(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)
    await spi_frame(dut, tx_push_frame(0xA5))

    for stale_opcode in ("load_tx", "push_rx"):
        # Leave a known FIFO instruction physically present at address one.
        await load_program(dut, [instruction("halt"), instruction(stale_opcode)])
        await load_program(dut, [instruction("nop")])
        await start_example(dut)
        await ClockCycles(dut.clk, 2)
        await ReadOnly()
        assert int(dut.uo_out.value) == 0x42, stale_opcode
        assert int(dut.uio_oe.value) == 0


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
    await spi_frame(dut, sync_bypass_frame(0xFF))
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

    await spi_frame(dut, sync_bypass_frame(0xFF))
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
@cocotb.parametrize(acknowledge=[True, False])
async def test_i2c_example_against_independent_stretching_target(dut, acknowledge):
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
            ack_active = acknowledge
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
                assert sda == int(not acknowledge)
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
    status = await read_response(dut, Response.STATUS)
    assert status & 0x40, "I2C program did not halt"
    assert not (status & 0x20), "I2C clock stretch timed out"
    assert await read_response(dut, Response.SAMPLE) == int(not acknowledge)


@cocotb.test()
@cocotb.parametrize(bit_cycles=[2, 4, 8])
async def test_uart_rx_example_against_independent_transmitter(dut, bit_cycles):
    """Independent time-based UART transmitter feeding the 2-FF synchronized pin."""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)

    value = 0xA5 if bit_cycles == 4 else (0x3C if bit_cycles == 8 else 0x5A)
    dut.uio_in.value = 1  # Idle high
    await load_program(dut, uart_rx(pin=0, bit_cycles=bit_cycles))
    await start_example(dut)

    # Hold idle high for a few cycles, then emit 8N1 frame LSB-first.
    await ClockCycles(dut.clk, 6)
    frame_bits = [0, *((value >> bit) & 1 for bit in range(8)), 1]
    for level in frame_bits:
        dut.uio_in.value = level
        await ClockCycles(dut.clk, bit_cycles)
    dut.uio_in.value = 1

    for _ in range(32):
        await RisingEdge(dut.clk)
        await ReadOnly()
        if int(dut.uo_out.value) & 0x40:
            break
        await FallingEdge(dut.clk)
    else:
        raise AssertionError("UART RX program did not halt")
    await FallingEdge(dut.clk)

    assert await read_response(dut, Response.RX_DATA) == value


@cocotb.test()
async def test_uart_tx_fifo_multi_byte_stream(dut):
    """Stream four distinct bytes from the TX FIFO through one compact program."""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)

    payload = [0x55, 0xA5, 0x00, 0xFF]
    bit_cycles = 4
    await load_program(dut, uart_tx_fifo(len(payload), bit_cycles=bit_cycles))
    for byte in payload:
        await spi_frame(dut, tx_push_frame(byte))
    await start_example(dut)

    trace = []
    for _ in range(400):
        await RisingEdge(dut.clk)
        await ReadOnly()
        if int(dut.uo_out.value) & 0x40:
            assert int(dut.uio_oe.value) == 0
            break
        trace.append((int(dut.uio_out.value) & 1, int(dut.uio_oe.value) & 1))
        await FallingEdge(dut.clk)
    else:
        raise AssertionError("FIFO UART TX did not halt")

    # Independent frame decoder over the captured waveform.
    decoded = []
    index = 0
    while index < len(trace) and not trace[index][1]:
        index += 1
    for _ in payload:
        while index < len(trace) and trace[index][0]:
            index += 1
        assert index < len(trace), "missing start bit"
        sample = index + bit_cycles // 2
        assert trace[sample][0] == 0
        byte = sum(trace[sample + (bit + 1) * bit_cycles][0] << bit for bit in range(8))
        assert trace[sample + 9 * bit_cycles][0] == 1
        decoded.append(byte)
        index = sample + 9 * bit_cycles
    assert decoded == payload


@cocotb.test()
async def test_stop_and_fifo_clear_commands(dut):
    """CMD_STOP halts without losing program_ready; CMD_FIFO_CLEAR clears TX/RX."""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)

    # Program that drives all pins and blocks indefinitely on wait_mask.
    program = [
        instruction("set_out", 0xAA),
        instruction("set_oe", 0xFF),
        instruction("set_expect", 0x01),
        instruction("wait_mask", 0x01),
        instruction("halt"),
    ]
    await load_program(dut, program)
    await spi_frame(dut, tx_push_frame(0x11))
    await spi_frame(dut, tx_push_frame(0x22))
    await start_example(dut)
    await ClockCycles(dut.clk, 6)
    await ReadOnly()
    assert int(dut.uo_out.value) & 0x80
    assert int(dut.uio_oe.value) == 0xFF
    await FallingEdge(dut.clk)

    # STOP must halt, release all pins, and keep program_ready armed.
    await spi_frame(dut, stop_frame())
    status = await read_response(dut, Response.STATUS)
    assert status & 0x40 and not (status & 0x80)
    assert int(dut.uio_oe.value) == 0
    assert await read_response(dut, Response.LOADER) == 0x20

    # START restarts the same program without reloading.
    await spi_frame(dut, select_frame(Response.STATUS))
    await start_example(dut)
    await ClockCycles(dut.clk, 4)
    await ReadOnly()
    assert int(dut.uio_oe.value) == 0xFF
    await FallingEdge(dut.clk)
    await spi_frame(dut, stop_frame())

    # Clear TX FIFO selectively and verify tx_empty becomes 1.
    status = await read_response(dut, Response.STATUS)
    assert not (status & 0x08)
    await spi_frame(dut, fifo_clear_frame(tx=True, rx=False))
    status = await read_response(dut, Response.STATUS)
    assert status & 0x08

    # Populate RX FIFO via a small program, then clear RX FIFO selectively.
    await load_program(dut, [instruction("load_tx"), instruction("push_rx"), instruction("halt")])
    await spi_frame(dut, tx_push_frame(0x7E))
    await start_example(dut)
    await ClockCycles(dut.clk, 6)
    assert await read_response(dut, Response.RX_DATA) == 0x7E
    await spi_frame(dut, fifo_clear_frame(tx=False, rx=True))
    status = await read_response(dut, Response.STATUS)
    assert status & 0x02
    assert await read_response(dut, Response.RX_DATA) == 0


@cocotb.test()
async def test_pin_input_synchronizer_and_bypass(dut):
    """Verify default 2-FF input synchronization and per-pin bypass."""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset(dut)

    # Default after reset: all 8 pins synchronized (bypass mask == 0x00).
    assert await read_response(dut, Response.SYNC_BYPASS) == 0x00
    await load_program(dut, [instruction("sample", 0xFF), instruction("halt")])

    # Change uio_in right before the first execution cycle: synchronized pins
    # must still read 0 on cycle 0, while bypassed pins read the new value immediately.
    await spi_frame(dut, sync_bypass_frame(0x0F))
    assert await read_response(dut, Response.SYNC_BYPASS) == 0x0F
    await spi_frame(dut, select_frame(Response.STATUS))
    dut.uio_in.value = 0x00
    await ClockCycles(dut.clk, 4)
    await start_example(dut)
    dut.uio_in.value = 0xFF
    await ClockCycles(dut.clk, 3)
    # Lower nibble (bypassed) saw 0xF on cycle 0; upper nibble (2-FF synced) still saw 0x0.
    assert await read_response(dut, Response.SAMPLE) == 0x0F

    # After >= 2 cycles of stable uio_in=0xFF, all 8 bits propagate through the synchronizer.
    await spi_frame(dut, select_frame(Response.STATUS))
    await start_example(dut)
    await ClockCycles(dut.clk, 3)
    assert await read_response(dut, Response.SAMPLE) == 0xFF
