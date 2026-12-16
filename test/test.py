"""End-to-end RTL verification and differential fuzzer for the v2 4-tile elastic cluster."""

import os
import random
from zlib import crc32

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

GL_TEST = os.getenv("GL_TEST") == "1"

from architecture.v2_isa import (
    FifoSubOp,
    JmpCond,
    Opcode,
    Response,
    SymCfgSubOp,
    SymStreamSubOp,
    encode_delay,
    encode_hold_pair,
    encode_shift_imm,
    encode_word,
    fifo_clear_frame,
    load_begin_frame,
    load_commit_frame,
    program_frame,
    rx_pop_frame,
    select_frame,
    set_owner_frame,
    start_frame,
    stop_frame,
    sync_bypass_frame,
    tx_push_frame,
)
from architecture.v2_machine import TileMachine
from software.v2_assembler import ProgramBuilder
from software.v2_examples import (
    ethernet_10bt_frame_v2,
    i2c_write_driver,
    spi_fullduplex_driver,
    uart_rx_driver,
    uart_tx_driver,
    ws2812b_fifo_driver,
)
from software.v2_held_out import can_nrz_stuffed_tx, ps2_rx_v2, swd_read


def set_spi(dut, *, mosi=0, cs=1, sclk=0):
    dut.ui_in.value = mosi | (cs << 1) | (sclk << 2)


async def reset_all(dut):
    dut.ena.value = 1
    set_spi(dut)
    dut.uio_in.value = 0xFF
    if not GL_TEST:
        dut.t_prog_we.value = 0
        dut.t_prog_addr.value = 0
        dut.t_prog_data.value = 0
        dut.t_start.value = 0
        dut.t_stop.value = 0
        dut.t_abort.value = 0
        dut.t_program_words.value = 256
        dut.t_pin_in.value = 0
        dut.t_cycle_cnt.value = 0
        dut.t_evt_flags.value = 0
        dut.t_tx_we.value = 0
        dut.t_tx_data.value = 0
        dut.t_rx_pop.value = 0
        dut.t_tx_clr.value = 0
        dut.t_rx_clr.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 4)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 4)


async def spi_frame_msb(dut, frame: int):
    """Transmit one 32-bit MSB-first Mode-0 SPI frame and wait for acceptance."""
    await FallingEdge(dut.clk)
    set_spi(dut, cs=0)
    await ClockCycles(dut.clk, 4)
    for bit_idx in range(31, -1, -1):
        bit = (frame >> bit_idx) & 1
        set_spi(dut, mosi=bit, cs=0, sclk=0)
        await ClockCycles(dut.clk, 4)
        set_spi(dut, mosi=bit, cs=0, sclk=1)
        await ClockCycles(dut.clk, 4)
    await FallingEdge(dut.clk)
    set_spi(dut, cs=1)
    await ClockCycles(dut.clk, 8)
    await FallingEdge(dut.clk)


async def load_tile(dut, tile: int, words: list[int]):
    await spi_frame_msb(dut, load_begin_frame(tile, len(words)))
    for addr, word in enumerate(words):
        await spi_frame_msb(dut, program_frame(tile, addr, word))
    await spi_frame_msb(dut, load_commit_frame(tile))


async def read_resp(dut, tile: int, resp: Response) -> int:
    await spi_frame_msb(dut, select_frame(tile, resp))
    return int(dut.uo_out.value)


def _random_v2_program(rng: random.Random) -> list[int]:
    target_len = rng.randint(14, 56)
    words: list[int] = []
    p0 = rng.randint(0, 7)
    p1 = (p0 + rng.randint(1, 7)) % 8
    words.extend((
        encode_word(Opcode.SYM_CFG, SymCfgSubOp.SELECT_PAIR, (p1 << 3) | p0),
        encode_word(Opcode.SYM_CFG, SymCfgSubOp.LEVELS, rng.randint(0, 255)),
        encode_word(Opcode.SYM_CFG, SymCfgSubOp.T0A, rng.randint(0, 2)),
        encode_word(Opcode.SYM_CFG, SymCfgSubOp.T0B, rng.randint(0, 2)),
        encode_word(Opcode.SYM_CFG, SymCfgSubOp.T1A, rng.randint(0, 2)),
        encode_word(Opcode.SYM_CFG, SymCfgSubOp.T1B, rng.randint(0, 2)),
    ))
    while len(words) < target_len - 1:
        kind = rng.choice((
            "set_out", "set_oe", "sample", "delay", "jmp_cond", "set_expect",
            "wait_mask", "fifo_op", "shift_out", "shift_in", "set_loop", "loop_jnz",
            "hold_pair", "sym_inline", "sym_tx",
        ))
        dur = rng.randint(0, 3)
        if kind == "set_out":
            words.append(encode_word(Opcode.SET_OUT, dur, rng.randint(0, 255)))
        elif kind == "set_oe":
            words.append(encode_word(Opcode.SET_OE, dur, rng.randint(0, 255)))
        elif kind == "sample":
            words.append(encode_word(Opcode.SAMPLE, dur, rng.randint(0, 255)))
        elif kind == "delay":
            words.append(encode_delay(rng.randint(1, 6)))
        elif kind == "jmp_cond":
            cond = rng.choice(list(JmpCond))
            target = min(target_len - 1, len(words) + rng.randint(1, 3))
            words.append(encode_word(Opcode.JMP_COND, cond, target))
        elif kind == "set_expect":
            words.append(encode_word(Opcode.SET_EXPECT, dur, rng.randint(0, 255)))
        elif kind == "wait_mask":
            words.append(encode_word(Opcode.WAIT_MASK, rng.randint(1, 4), rng.randint(0, 255)))
        elif kind == "fifo_op":
            sub = rng.choice((
                FifoSubOp.LOAD_TX, FifoSubOp.PUSH_RX, FifoSubOp.CLEAR_FLAGS,
                FifoSubOp.SET_DIV_LO, FifoSubOp.SET_SHIFT_CFG, FifoSubOp.SET_PIN_MASK,
                FifoSubOp.MOV_TX_TO_RX, FifoSubOp.CAPTURE_TS_LO, FifoSubOp.CAPTURE_TS_HI,
                FifoSubOp.SET_EVT, FifoSubOp.CLR_EVT, FifoSubOp.MOV_SAMPLE_TO_RX,
                FifoSubOp.MOV_RX_TO_TX, FifoSubOp.XOR_RX_IMM,
            ))
            imm = rng.randint(0, 2) if sub == FifoSubOp.SET_DIV_LO else rng.randint(0, 255)
            words.append(encode_word(Opcode.FIFO_OP, sub, imm))
        elif kind == "shift_out":
            clk = rng.randint(0, 7) if rng.random() < 0.5 else None
            imm = encode_shift_imm(rng.randint(0, 7), clk_pin=clk, clk_val=rng.randint(0, 1))
            words.append(encode_word(Opcode.SHIFT_OUT, dur, imm))
        elif kind == "shift_in":
            clk = rng.randint(0, 7) if rng.random() < 0.5 else None
            imm = encode_shift_imm(rng.randint(0, 7), clk_pin=clk, clk_val=rng.randint(0, 1))
            words.append(encode_word(Opcode.SHIFT_IN, dur, imm))
        elif kind == "set_loop":
            words.append(encode_word(Opcode.SET_LOOP, rng.randint(0, 1), rng.randint(0, 3)))
        elif kind == "loop_jnz":
            reg = rng.randint(0, 1)
            target = max(6, len(words) - rng.randint(0, 3))
            words.append(encode_word(Opcode.LOOP_JNZ, reg, target))
        elif kind == "hold_pair":
            words.append(encode_hold_pair(rng.randint(0, 3), rng.randint(1, 4)))
        elif kind == "sym_tx":
            words.append(encode_word(Opcode.SYM_STREAM, SymStreamSubOp.TX_BYTE, 0))
        elif kind == "sym_inline":
            if len(words) + 4 < target_len:
                nbytes = rng.randint(1, 3)
                words.append(encode_word(Opcode.SYM_STREAM, SymStreamSubOp.INLINE, nbytes))
                for _ in range((nbytes + 1) // 2):
                    words.append(rng.randint(0, 0xFFFF))
    words.append(encode_word(Opcode.HALT, 0, 0))
    return words[:256]


@cocotb.test(skip=GL_TEST)
async def test_v2_tile_differential_fuzzer(dut):
    """30 random v2 programs covering all 16 opcodes, 16 JMP_COND, timestamps, events, and FIFOs."""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    rng = random.Random(20261204)
    await reset_all(dut)

    for trial in range(30):
        words = _random_v2_program(rng)
        model = TileMachine()
        model.load_program(words)

        dut.t_program_words.value = len(words)
        for addr, word in enumerate(words):
            dut.t_prog_we.value = 1
            dut.t_prog_addr.value = addr
            dut.t_prog_data.value = word
            await RisingEdge(dut.clk)
            await FallingEdge(dut.clk)
        dut.t_prog_we.value = 0

        dut.t_tx_clr.value = 1
        dut.t_rx_clr.value = 1
        await RisingEdge(dut.clk)
        await FallingEdge(dut.clk)
        dut.t_tx_clr.value = 0
        dut.t_rx_clr.value = 0

        for _ in range(rng.randint(0, 6)):
            b = rng.randint(0, 255)
            model.tx_push(b)
            dut.t_tx_data.value = b
            dut.t_tx_we.value = 1
            await RisingEdge(dut.clk)
            await FallingEdge(dut.clk)
            dut.t_tx_we.value = 0

        model.start()
        dut.t_start.value = 1
        await RisingEdge(dut.clk)
        await FallingEdge(dut.clk)
        dut.t_start.value = 0

        stop_cycle = rng.randint(20, 80) if trial % 5 == 4 else -1
        evt_flags = 0
        for cycle in range(120):
            pin_in = rng.randint(0, 255)
            cyc_val = (trial * 137 + cycle) & 0xFFFF
            do_stop = cycle == stop_cycle
            do_tx = (not do_stop) and (rng.random() < 0.25)
            do_rx = (not do_stop) and (rng.random() < 0.25)
            tx_byte = rng.randint(0, 255)

            dut.t_pin_in.value = pin_in
            dut.t_cycle_cnt.value = cyc_val
            dut.t_evt_flags.value = evt_flags
            dut.t_stop.value = int(do_stop)
            dut.t_tx_we.value = int(do_tx)
            dut.t_tx_data.value = tx_byte
            dut.t_rx_pop.value = int(do_rx)

            if do_stop:
                model.stop()
                exp = model.snapshot()
                s_evt, c_evt = 0, 0
            else:
                was_tx_full = len(model.tx_fifo) == model.FIFO_DEPTH
                was_rx_empty = not model.rx_fifo
                _, s_evt, c_evt = model.step_with_cluster(pin_in, cycle_cnt=cyc_val, evt_flags=evt_flags)
                if do_tx and not was_tx_full:
                    model.tx_fifo.append(tx_byte)
                if do_rx and not was_rx_empty:
                    model.rx_fifo.pop(0)
                exp = model.snapshot()

            await RisingEdge(dut.clk)
            await ReadOnly()
            tag = f"trial={trial} cycle={cycle}"
            assert int(dut.t_pc.value) == exp.pc, tag
            assert int(dut.t_pin_out.value) == exp.pin_out, tag
            assert int(dut.t_pin_oe.value) == exp.pin_oe, tag
            assert int(dut.t_sample_data.value) == exp.sample_data, tag
            assert int(dut.t_rx_data.value) == exp.rx_data, tag
            assert bool(dut.t_tx_empty.value) == exp.tx_empty, tag
            assert bool(dut.t_tx_full.value) == exp.tx_full, tag
            assert bool(dut.t_rx_empty.value) == exp.rx_empty, tag
            assert bool(dut.t_rx_full.value) == exp.rx_full, tag
            assert bool(dut.t_running.value) == exp.running, tag
            assert bool(dut.t_halted.value) == exp.halted, tag
            assert bool(dut.t_timeout.value) == exp.wait_timeout, tag
            await FallingEdge(dut.clk)

            evt_flags = (evt_flags | s_evt) & (~c_evt & 0xF)
            dut.t_stop.value = 0
            dut.t_tx_we.value = 0
            dut.t_rx_pop.value = 0
            if exp.halted:
                break


@cocotb.test()
async def test_v2_four_protocols_concurrently_on_four_tiles(dut):
    """Run 4 independent protocols simultaneously on Tiles 0, 1, 2, and 3!

    - Tile 0 (pin 0): UART TX streaming 4 bytes
    - Tile 1 (pin 1, listening on pin 0): UART RX receiving all 4 bytes live
    - Tile 2 (pins 2, 4, 5; MISO on pin 3): Full-duplex SPI Mode 0 (3 bytes)
    - Tile 3 (pin 6): WS2812B LED strip streaming 1 GRB pixel (3 bytes) from TX FIFO
    """
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset_all(dut)

    uart_bytes = [0x55, 0xA5, 0x3C, 0xF0]
    spi_tx = [0x96, 0x3C, 0xA5]
    spi_rx = [0x5A, 0xF0, 0x0F]
    ws_pixel = bytes([0x96, 0x35, 0xA7])

    # Partition all 8 pins disjointly across the 4 tiles.
    await spi_frame_msb(dut, set_owner_frame(0, 0x01))  # pin 0: UART TX
    await spi_frame_msb(dut, set_owner_frame(1, 0x02))  # pin 1: Tile 1 reserve
    await spi_frame_msb(dut, set_owner_frame(2, 0x34))  # pins 2(MOSI), 4(SCLK), 5(CS)
    await spi_frame_msb(dut, set_owner_frame(3, 0xC0))  # pins 6(WS2812B), 7(dummy)
    # Bypass 2-FF sync only on SPI MISO (pin 3); UART RX (pin 0) runs 2-FF synced!
    await spi_frame_msb(dut, sync_bypass_frame(0x08))

    await load_tile(dut, 0, uart_tx_driver(pin=0, clocks_per_tick=8, bit_ticks=8))
    await load_tile(dut, 1, uart_rx_driver(len(uart_bytes), pin=0, clocks_per_tick=8, bit_ticks=8))
    await load_tile(dut, 2, spi_fullduplex_driver(mosi_pin=2, miso_pin=3, sclk_pin=4, cs_pin=5, mode=0, half_ticks=2))
    await load_tile(dut, 3, ws2812b_fifo_driver(pin=6, dummy_pin=7))

    for b in uart_bytes:
        await spi_frame_msb(dut, tx_push_frame(0, b))
    for b in spi_tx:
        await spi_frame_msb(dut, tx_push_frame(2, b))
    for b in ws_pixel:
        await spi_frame_msb(dut, tx_push_frame(3, b))

    # Launch ALL FOUR tiles on the exact same clock edge!
    await spi_frame_msb(dut, select_frame(3, Response.STATUS))
    miso_level = (spi_rx[0] >> 7) & 1
    dut.uio_in.value = 0xF7 | (miso_level << 3)
    await spi_frame_msb(dut, start_frame(0b1111))

    spi_mosi_got = []
    cur_mosi = 0
    spi_bits = 0
    spi_idx = 0
    spi_bit = 7
    prev_sclk = 0
    prev_cs = 1

    ws_high_runs = []
    ws_run = 0

    for _ in range(18_000):
        await RisingEdge(dut.clk)
        await ReadOnly()
        oe = int(dut.uio_oe.value)
        out = int(dut.uio_out.value)
        t3_halted = bool(int(dut.uo_out.value) & 0x40)

        # Observe SPI on pins 2 (MOSI), 4 (SCLK), 5 (CS).
        cs = (out >> 5) & 1 if (oe & 0x20) else 1
        sclk = (out >> 4) & 1 if (oe & 0x10) else 0
        mosi = (out >> 2) & 1
        if prev_cs == 1 and cs == 0:
            miso_level = (spi_rx[0] >> 7) & 1
        if cs == 0 and sclk != prev_sclk:
            if sclk == 1:
                cur_mosi = (cur_mosi << 1) | mosi
                spi_bits += 1
                if spi_bits == 8:
                    spi_mosi_got.append(cur_mosi)
                    cur_mosi = 0
                    spi_bits = 0
                    spi_idx += 1
                    spi_bit = 7
                else:
                    spi_bit -= 1
            else:
                if spi_idx < len(spi_rx):
                    miso_level = (spi_rx[spi_idx] >> spi_bit) & 1
        prev_sclk, prev_cs = sclk, cs

        # Observe WS2812B on pin 6.
        if (oe & 0x40) and (out & 0x40):
            ws_run += 1
        elif ws_run:
            ws_high_runs.append(ws_run)
            ws_run = 0

        await FallingEdge(dut.clk)
        # Loop UART TX pin 0 back into uio_in[0] + drive SPI MISO on uio_in[3].
        uart_line = (out & 1) if (oe & 1) else 1
        dut.uio_in.value = (0xF6) | uart_line | (miso_level << 3)
        if t3_halted:
            break
    else:
        raise AssertionError("4-tile concurrent run did not complete")

    # Verify ALL FOUR protocols succeeded simultaneously!
    got_uart = []
    for _ in uart_bytes:
        got_uart.append(await read_resp(dut, 1, Response.RX_DATA))
        await spi_frame_msb(dut, rx_pop_frame(1))
    assert got_uart == uart_bytes

    got_spi_rx = []
    for _ in spi_rx:
        got_spi_rx.append(await read_resp(dut, 2, Response.RX_DATA))
        await spi_frame_msb(dut, rx_pop_frame(2))
    assert spi_mosi_got == spi_tx
    assert got_spi_rx == spi_rx

    assert len(ws_high_runs) == 24
    ws_decoded = bytearray(3)
    for i, w in enumerate(ws_high_runs):
        assert w in (15, 32)
        if w == 32:
            ws_decoded[i // 8] |= 1 << (7 - (i % 8))
    assert bytes(ws_decoded) == ws_pixel


@cocotb.test()
async def test_v2_elastic_bank_pooling_jumbo_ethernet_frame(dut):
    """Tile 0 borrows Banks B0+B1+B2 (>128 words) to transmit a 220-byte Ethernet frame!"""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset_all(dut)

    # 194-byte payload -> 212-byte MAC frame + 8-byte preamble/SFD = 220 bytes = 110 packed words!
    # Total program = 122 words (borrows B0 + B1), or 248 bytes -> 136 words (borrows B0 + B1 + B2)!
    payload = bytes((29 * i + 7) % 256 for i in range(222))
    sync = b"\x55" * 7 + b"\xD5"
    header = bytes.fromhex("ffffffffffff 020000000001 88b5")
    body = header + payload
    frame = sync + body + crc32(body).to_bytes(4, "little")  # 248 bytes -> 124 packed words!

    b = ProgramBuilder()
    b.set_oe(0b11)
    b.configure_symbols(pins=(0, 1), zero=((1, 3), (2, 2)), one=((2, 3), (1, 2)))
    b.symbol_stream_inline(frame)
    b.set_out(1, dur=13)
    b.set_out(0)
    b.delay(96 * 5 - 1)
    b.halt()
    prog = b.build()
    assert len(prog) == 136  # spans B0 (0..63), B1 (64..127), and B2 (128..135)!

    await spi_frame_msb(dut, set_owner_frame(0, 0x03))
    await spi_frame_msb(dut, set_owner_frame(3, 0x04))
    await load_tile(dut, 0, prog)

    # Hardware must reject loading Tile 1 (B1 borrowed) and Tile 2 (B2 borrowed)...
    await spi_frame_msb(dut, load_begin_frame(1, 4))
    assert await read_resp(dut, 1, Response.LOADER) == 0x80
    await spi_frame_msb(dut, load_begin_frame(2, 4))
    assert await read_resp(dut, 2, Response.LOADER) == 0x80
    # ...while Tile 3 (Bank B3 still free!) loads and runs cleanly alongside Tile 0!
    await load_tile(dut, 3, [encode_word(Opcode.SET_OUT, 0, 0x04), encode_word(Opcode.SET_OE, 5, 0x04), encode_word(Opcode.HALT)])
    assert await read_resp(dut, 3, Response.LOADER) == 0x20

    await spi_frame_msb(dut, select_frame(0, Response.STATUS))
    await spi_frame_msb(dut, start_frame(0b1001))  # start Tile 0 + Tile 3 simultaneously!

    waveform = []
    t3_seen = False
    for _ in range(11_000):
        await RisingEdge(dut.clk)
        await ReadOnly()
        oe, out = int(dut.uio_oe.value), int(dut.uio_out.value)
        if (oe & 4) and (out & 4):
            t3_seen = True
        if int(dut.uo_out.value) & 0x40:
            assert (oe & 3) == 0
            break
        pair = out & 3
        if waveform or ((oe & 3) == 3 and pair == 2):
            waveform.append(pair)
        await FallingEdge(dut.clk)
    else:
        raise AssertionError("Jumbo Ethernet frame did not finish")

    assert t3_seen
    recovered = bytearray(len(frame))
    for i in range(len(frame) * 8):
        cell = waveform[i * 5 : (i + 1) * 5]
        assert cell in ([2, 2, 2, 1, 1], [1, 1, 1, 2, 2]), i
        recovered[i // 8] |= int(cell[-1] == 1) << (i % 8)
    assert recovered[:8] == sync
    assert recovered[22:-4] == payload
    # Check IEEE 802.3 CRC-32 residue across the entire 240-byte MAC frame!
    residue = 0xFFFFFFFF
    for byte in recovered[8:]:
        for bit in range(8):
            fb = (residue ^ (byte >> bit)) & 1
            residue = (residue >> 1) ^ (0xEDB88320 if fb else 0)
    assert residue == 0xDEBB20E3


@cocotb.test()
async def test_v2_inter_tile_events_and_edge_timestamps(dut):
    """Tile 0 triggers Tile 1 via event bus and Tile 1 captures exact 1-clock edge timestamps."""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset_all(dut)

    await spi_frame_msb(dut, set_owner_frame(0, 0x01))
    await spi_frame_msb(dut, set_owner_frame(1, 0x02))
    await spi_frame_msb(dut, sync_bypass_frame(0x01))

    # Tile 0: raise event bit 0, then emit low(5) -> high(12) -> low(27) -> high(10).
    p0 = ProgramBuilder()
    p0.set_out(0).set_oe(1, dur=4)
    p0.set_evt(0x1)
    p0.delay(5)
    p0.set_out(1).delay(11)   # 1 + 11 = 12 clocks high
    p0.set_out(0).delay(26)   # 1 + 26 = 27 clocks low
    p0.set_out(1, dur=10)
    p0.halt()

    # Tile 1: wait for event bit 0, capture timestamps of rising, falling, rising edges!
    p1 = ProgramBuilder()
    p1.wait_evt(0x1, 0x1)
    p1.clr_evt(0x1)
    for exp in (1, 0, 1):
        p1.set_expect(exp).wait_mask(1)
        p1.capture_ts_lo().push_rx()
        p1.capture_ts_hi().push_rx()
    p1.halt()

    await load_tile(dut, 0, p0.build())
    await load_tile(dut, 1, p1.build())
    await spi_frame_msb(dut, select_frame(1, Response.STATUS))
    await spi_frame_msb(dut, start_frame(0b0011))

    for _ in range(200):
        await FallingEdge(dut.clk)
        oe, out = int(dut.uio_oe.value), int(dut.uio_out.value)
        dut.uio_in.value = (out & oe)
        await RisingEdge(dut.clk)
        await ReadOnly()
        if int(dut.uo_out.value) & 0x40:
            break
    else:
        raise AssertionError("Timestamp capture tile did not halt")
    await FallingEdge(dut.clk)

    raw = []
    for _ in range(6):
        raw.append(await read_resp(dut, 1, Response.RX_DATA))
        await spi_frame_msb(dut, rx_pop_frame(1))
    ts = [raw[2 * i] | (raw[2 * i + 1] << 8) for i in range(3)]
    assert (ts[1] - ts[0]) & 0xFFFF == 12
    assert (ts[2] - ts[1]) & 0xFFFF == 27


@cocotb.test()
@cocotb.parametrize(nack_on_byte=[None, 1])
async def test_v2_i2c_multibyte_stretch_and_nack_abort(dut, nack_on_byte):
    """Multi-byte open-drain I2C writer with clock stretching & conditional NACK STOP."""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset_all(dut)

    tx_bytes = [0xA0, 0x55, 0x96]
    await load_tile(dut, 0, i2c_write_driver(phase_ticks=2, stretch_timeout=15))
    for byte in tx_bytes:
        await spi_frame_msb(dut, tx_push_frame(0, byte))
    await spi_frame_msb(dut, select_frame(0, Response.STATUS))
    dut.uio_in.value = 0xFF
    await spi_frame_msb(dut, start_frame(0b0001))

    received = []
    cur_bits = []
    started = stopped = ack_active = ack_seen = stretched = False
    stretch_rem = 0
    prev_sda = prev_scl = 1
    prev_ctrl_scl_low = False

    for _ in range(1500):
        await FallingEdge(dut.clk)
        oe = int(dut.uio_oe.value)
        ctrl_sda_low = bool(oe & 1)
        ctrl_scl_low = bool(oe & 2)

        if started and len(cur_bits) == 8 and ctrl_scl_low and not ctrl_sda_low and not ack_seen:
            ack_active = (nack_on_byte != len(received))
        if ack_seen and ctrl_scl_low:
            ack_active = False
            ack_seen = False
            cur_bits.clear()

        if started and len(received) == 0 and len(cur_bits) == 2 and prev_ctrl_scl_low and not ctrl_scl_low and not stretched:
            stretch_rem = 3
            stretched = True
        tgt_scl_low = stretch_rem > 0
        if stretch_rem:
            stretch_rem -= 1

        sda = 0 if (ctrl_sda_low or ack_active) else 1
        scl = 0 if (ctrl_scl_low or tgt_scl_low) else 1
        dut.uio_in.value = sda | (scl << 1) | 0xFC

        if not started and prev_sda == 1 and sda == 0 and scl == 1:
            started = True
        elif started and prev_scl == 0 and scl == 1:
            if len(cur_bits) < 8:
                cur_bits.append(sda)
            elif not ack_seen:
                val = 0
                for bit in cur_bits:
                    val = (val << 1) | bit
                received.append(val)
                ack_seen = True
        elif started and prev_sda == 0 and sda == 1 and scl == 1:
            stopped = True
            break

        prev_sda, prev_scl, prev_ctrl_scl_low = sda, scl, ctrl_scl_low
    else:
        raise AssertionError("I2C transaction did not reach STOP")

    assert started and stretched and stopped
    status = await read_resp(dut, 0, Response.STATUS)
    assert status & 0x40
    if nack_on_byte is None:
        assert received == tx_bytes
        assert status & 0x08
    else:
        assert received == tx_bytes[: nack_on_byte + 1]
        assert not (status & 0x08)


@cocotb.test()
@cocotb.parametrize(scenario=["ok", "wait_twice_then_ok", "fault"])
async def test_v2_held_out_swd_read_with_wait_retry_and_fault(dut, scenario):
    """Held-out ARM SWD 32-bit read on frozen v2 RTL (zero RTL changes!)."""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset_all(dut)

    request_byte = 0xA5  # Standard DPIDR read request
    dpidr = 0x2BA01477
    parity = dpidr.bit_count() & 1

    await spi_frame_msb(dut, sync_bypass_frame(0x01))  # fast SWDIO turnaround
    prog = swd_read(request=request_byte, half_ticks=2)
    assert len(prog) <= 64  # fits in a SINGLE 64-word bank!
    await load_tile(dut, 0, prog)
    await spi_frame_msb(dut, select_frame(0, Response.STATUS))
    dut.uio_in.value = 1
    await spi_frame_msb(dut, start_frame(0b0001))

    # Independent ARM SWD target BFM.
    wait_budget = 2 if scenario == "wait_twice_then_ok" else 0
    attempts = 0
    state = "REQ"
    req_bits = []
    tx_bits = []
    prev_clk = 0
    target_out = 1

    for _ in range(1500):
        await RisingEdge(dut.clk)
        await ReadOnly()
        if int(dut.uo_out.value) & 0x40:
            break
        oe, out = int(dut.uio_oe.value), int(dut.uio_out.value)
        swclk = (out >> 1) & 1 if (oe & 2) else 0
        swdio_host = out & 1 if (oe & 1) else 1

        # Sample host data on rising SWCLK; drive target data on falling SWCLK.
        if prev_clk == 0 and swclk == 1:
            if state == "REQ":
                req_bits.append(swdio_host)
                if len(req_bits) == 8:
                    got_req = sum(b << i for i, b in enumerate(req_bits))
                    assert got_req == request_byte
                    req_bits.clear()
                    attempts += 1
                    state = "TRN_IN"
            elif state == "TRN_IN":
                assert (oe & 1) == 0, "host must release SWDIO during TRN"
                if scenario == "fault":
                    tx_bits = [0, 0, 1]  # FAULT (001 MSB -> 100 LSB: ACK[0]=0, ACK[1]=0, ACK[2]=1)
                    state = "REPLY_FAULT"
                elif wait_budget > 0:
                    wait_budget -= 1
                    tx_bits = [0, 1, 0]  # WAIT (ACK[0]=0, ACK[1]=1, ACK[2]=0)
                    state = "REPLY_WAIT"
                else:
                    tx_bits = [1, 0, 0] + [(dpidr >> i) & 1 for i in range(32)] + [parity]
                    state = "REPLY_OK"
            elif state in ("REPLY_OK", "REPLY_WAIT", "REPLY_FAULT"):
                if not tx_bits:
                    state = "TRN_OUT"
            elif state == "TRN_OUT":
                state = "REQ"
        elif prev_clk == 1 and swclk == 0:
            if state in ("REPLY_OK", "REPLY_WAIT", "REPLY_FAULT") and tx_bits:
                target_out = tx_bits.pop(0)
            else:
                target_out = 1
        prev_clk = swclk
        await FallingEdge(dut.clk)
        dut.uio_in.value = target_out
    else:
        raise AssertionError("SWD transaction did not halt")
    await FallingEdge(dut.clk)

    if scenario == "fault":
        assert attempts == 1
        assert await read_resp(dut, 0, Response.RX_DATA) == 0xFF
    else:
        assert attempts == (3 if scenario == "wait_twice_then_ok" else 1)
        got = []
        for _ in range(5):
            got.append(await read_resp(dut, 0, Response.RX_DATA))
            await spi_frame_msb(dut, rx_pop_frame(0))
        word = int.from_bytes(bytes(got[:4]), "little")
        assert word == dpidr
        assert got[4] == ((parity << 7) | 1)


@cocotb.test()
async def test_v2_held_out_can_dynamic_bit_stuffing(dut):
    """Held-out Bosch CAN 2.0A dynamic 5-bit NRZ bit-stuffing on frozen v2 RTL!"""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset_all(dut)

    # Deliberately adversarial payload: 16 zeros, 16 ones across byte boundaries, then 0xA5!
    payload = [0x00, 0x00, 0xFF, 0xFF, 0xA5]
    clocks_per_tick = 2
    bit_ticks = 10
    bit_clocks = clocks_per_tick * bit_ticks  # 20 system clocks per CAN bit

    prog = can_nrz_stuffed_tx(tx_pin=0, clocks_per_tick=clocks_per_tick, bit_ticks=bit_ticks)
    assert len(prog) <= 64  # fits in a SINGLE 64-word bank!
    await load_tile(dut, 0, prog)
    for byte in payload:
        await spi_frame_msb(dut, tx_push_frame(0, byte))
    await spi_frame_msb(dut, select_frame(0, Response.STATUS))
    await spi_frame_msb(dut, start_frame(0b0001))

    # Record the open-drain bus (0 when driven low OE=1, 1 when released OE=0).
    bus_trace = []
    for _ in range(2500):
        await RisingEdge(dut.clk)
        await ReadOnly()
        oe, out = int(dut.uio_oe.value), int(dut.uio_out.value)
        if oe & 1:
            assert (out & 1) == 0, "CAN open-drain must never drive high push-pull"
        level = 0 if (oe & 1) else 1
        if bus_trace or level == 0:
            bus_trace.append(level)
        if int(dut.uo_out.value) & 0x40:
            break
        await FallingEdge(dut.clk)
    else:
        raise AssertionError("CAN TX did not halt")

    # Independent CAN 2.0A receiver: sample center of every bit cell, verify
    # zero runs of 6 identical bits before EOF, strip stuff bits, and recover payload!
    assert bus_trace[0] == 0
    total_bits = len(bus_trace) // bit_clocks
    wire_bits = []
    for idx in range(total_bits):
        cell = bus_trace[idx * bit_clocks : (idx + 1) * bit_clocks]
        # Verify the sampled center of the bit cell is clean and consistent.
        mid = cell[bit_clocks // 4 : (3 * bit_clocks) // 4]
        assert len(set(mid)) == 1, f"jitter/glitch inside CAN bit {idx}: {cell}"
        wire_bits.append(mid[0])

    # Destuff starting from SOF (wire_bits[0] == 0) until 32 payload bits are decoded.
    assert wire_bits[0] == 0
    last_bit = 0
    run_len = 1
    stuffed_count = 0
    destuffed = []
    pos = 1
    while len(destuffed) < len(payload) * 8:
        bit = wire_bits[pos]
        pos += 1
        if run_len == 5:
            # Must be a complementary stuff bit!
            assert bit != last_bit, f"CAN bit-stuff violation at wire bit {pos - 1}"
            stuffed_count += 1
            last_bit = bit
            run_len = 1
            continue
        destuffed.append(bit)
        if bit == last_bit:
            run_len += 1
        else:
            last_bit = bit
            run_len = 1

    # Verify we actually exercised multiple dynamic stuff bits AND recovered exact payload!
    assert stuffed_count >= 4
    recovered = [
        sum(destuffed[b * 8 + i] << (7 - i) for i in range(8))
        for b in range(len(payload))
    ]
    assert recovered == payload
    # Verify 7 recessive EOF bits follow!
    assert wire_bits[pos : pos + 7] == [1] * 7


@cocotb.test()
async def test_v2_loader_safety_stop_clear_and_owner_exclusion(dut):
    """Verify transactional loader safety, stray LOAD_COMMIT abort, STOP, FIFO_CLEAR, SYNC_BYPASS, and disjoint pin ownership."""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset_all(dut)

    # After reset: T0 owns 0xFF, T1..T3 own 0x00, all protocol pins Hi-Z, FIFOs empty (0x0A).
    assert int(dut.uio_oe.value) == 0x00
    assert await read_resp(dut, 0, Response.STATUS) == 0x0A
    assert await read_resp(dut, 0, Response.OWNER_MASK) == 0xFF
    assert await read_resp(dut, 1, Response.OWNER_MASK) == 0x00
    assert await read_resp(dut, 0, Response.SYNC_BYPASS) == 0x00

    # Disjoint ownership enforcement: T1 cannot claim pins owned by T0 until T0 releases them.
    await spi_frame_msb(dut, set_owner_frame(1, 0x0F))
    assert await read_resp(dut, 1, Response.OWNER_MASK) == 0x00
    await spi_frame_msb(dut, set_owner_frame(0, 0x0F))
    await spi_frame_msb(dut, set_owner_frame(1, 0xF0))
    assert await read_resp(dut, 0, Response.OWNER_MASK) == 0x0F
    assert await read_resp(dut, 1, Response.OWNER_MASK) == 0xF0

    # Transactional loader rejects out-of-order PROGRAM writes and prevents START.
    await spi_frame_msb(dut, load_begin_frame(0, 2))
    await spi_frame_msb(dut, program_frame(0, 1, encode_word(Opcode.HALT, 0, 0)))
    assert (await read_resp(dut, 0, Response.LOADER)) & 0x80  # load_error set
    await spi_frame_msb(dut, load_commit_frame(0))
    assert ((await read_resp(dut, 0, Response.LOADER)) & 0x20) == 0  # program_ready stays 0

    # Load a looping driver on T0 that drives pins 0..3 high, then test CMD_STOP and stray LOAD_COMMIT.
    b = ProgramBuilder()
    b.set_out(0x0F)
    b.set_oe(0xFF)  # Hardware must clamp to T0 owner_mask (0x0F)!
    b.label("spin")
    b.delay(16)
    b.jmp("spin")
    await load_tile(dut, 0, b.build())
    assert (await read_resp(dut, 0, Response.LOADER)) == 0x20  # program_ready=1

    await spi_frame_msb(dut, start_frame(0b0001))
    await ClockCycles(dut.clk, 10)
    await ReadOnly()
    assert int(dut.uio_oe.value) == 0x0F
    assert (int(dut.uio_out.value) & 0x0F) == 0x0F

    # CMD_STOP releases pins immediately while keeping program_ready=1 so START can re-run.
    await spi_frame_msb(dut, stop_frame(0b0001))
    await ReadOnly()
    assert int(dut.uio_oe.value) == 0x00
    assert (await read_resp(dut, 0, Response.LOADER)) == 0x20
    assert ((await read_resp(dut, 0, Response.STATUS)) & 0xC0) == 0x40  # halted=1, running=0

    # Restart, then send stray LOAD_COMMIT while running: must abort execution and release pins!
    await spi_frame_msb(dut, start_frame(0b0001))
    await ClockCycles(dut.clk, 10)
    await ReadOnly()
    assert int(dut.uio_oe.value) == 0x0F
    await spi_frame_msb(dut, load_commit_frame(0))
    await ReadOnly()
    assert int(dut.uio_oe.value) == 0x00
    assert (await read_resp(dut, 0, Response.LOADER)) == 0x80  # load_error=1, program_ready=0

    # CMD_FIFO_CLEAR empties TX FIFO, and CMD_SYNC_BYPASS round-trips cleanly.
    await spi_frame_msb(dut, tx_push_frame(0, 0x5A))
    assert ((await read_resp(dut, 0, Response.STATUS)) & 0x08) == 0  # tx_empty=0
    await spi_frame_msb(dut, fifo_clear_frame(0, tx=True, rx=True))
    assert ((await read_resp(dut, 0, Response.STATUS)) & 0x08) != 0  # tx_empty=1
    await spi_frame_msb(dut, sync_bypass_frame(0xA5))
    assert await read_resp(dut, 0, Response.SYNC_BYPASS) == 0xA5


@cocotb.test()
async def test_v2_host_spi_async_rates_phases_and_malformed_frames(dut):
    """Verify MSB-first host SPI across asynchronous SCLK rates/phases and reject short/overlong frames."""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset_all(dut)

    async def send_async_spi(frame: int, nbits: int, half_period_ns: int, phase_ns: int):
        await Timer(phase_ns, unit="ns")
        set_spi(dut, mosi=0, cs=0, sclk=0)
        await Timer(half_period_ns, unit="ns")
        for idx in range(nbits - 1, -1, -1):
            bit = (frame >> idx) & 1
            set_spi(dut, mosi=bit, cs=0, sclk=0)
            await Timer(half_period_ns, unit="ns")
            set_spi(dut, mosi=bit, cs=0, sclk=1)
            await Timer(half_period_ns, unit="ns")
        set_spi(dut, mosi=0, cs=0, sclk=0)
        await Timer(half_period_ns, unit="ns")
        set_spi(dut, mosi=0, cs=1, sclk=0)
        await Timer(160, unit="ns")

    # Test clk/6 (60 ns half-period = 8.33 MHz), clk/8 (80 ns), clk/10 (100 ns) at odd ns phases.
    for val, half_ns, phase_ns in ((0x3C, 60, 7), (0xC3, 80, 13), (0x55, 100, 3)):
        await send_async_spi(sync_bypass_frame(val), 32, half_ns, phase_ns)
        assert await read_resp(dut, 0, Response.SYNC_BYPASS) == val

    # Short (31-bit) and overlong (33-bit) frames must be silently ignored.
    await send_async_spi(sync_bypass_frame(0xAA) >> 1, 31, 80, 5)
    assert await read_resp(dut, 0, Response.SYNC_BYPASS) == 0x55
    await send_async_spi((sync_bypass_frame(0xFF) << 1) | 1, 33, 80, 11)
    assert await read_resp(dut, 0, Response.SYNC_BYPASS) == 0x55


@cocotb.test()
@cocotb.parametrize(case=["valid_1c", "valid_f0", "bad_parity", "bad_stop"])
async def test_v2_held_out_ps2_rx_parity_and_framing(dut, case):
    """Held-out PS/2 keyboard scancode receiver with odd-parity and stop-bit checking on frozen v2 RTL."""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset_all(dut)

    prog = ps2_rx_v2(clk_pin=0, data_pin=1)
    assert len(prog) <= 32  # fits even in a 32-word bank!
    await load_tile(dut, 0, prog)
    await spi_frame_msb(dut, select_frame(0, Response.STATUS))
    await spi_frame_msb(dut, start_frame(0b0001))

    scancode = 0x1C if case != "valid_f0" else 0xF0
    odd_parity = 1 ^ (bin(scancode).count("1") & 1)
    parity_bit = (odd_parity ^ 1) if case == "bad_parity" else odd_parity
    stop_bit = 0 if case == "bad_stop" else 1

    bits = [0] + [(scancode >> i) & 1 for i in range(8)] + [parity_bit, stop_bit]
    # Drive idle high first, then clock 11 PS/2 bits on falling CLK edges (~12.5 kHz-like timing scaled).
    dut.uio_in.value = 0xFF
    await ClockCycles(dut.clk, 12)
    for bit in bits:
        # Set DATA while CLK is high, then drop CLK low for falling-edge sample.
        dut.uio_in.value = 0x01 | (bit << 1)
        await ClockCycles(dut.clk, 16)
        dut.uio_in.value = 0x00 | (bit << 1)
        await ClockCycles(dut.clk, 16)
    dut.uio_in.value = 0x03
    await ClockCycles(dut.clk, 30)

    status = await read_resp(dut, 0, Response.STATUS)
    assert status & 0x40, "PS/2 RX program should halt after 11-bit frame"
    rx_empty = bool(status & 0x02)
    if case.startswith("valid"):
        assert not rx_empty
        assert await read_resp(dut, 0, Response.RX_DATA) == scancode
    else:
        assert rx_empty, f"Invalid PS/2 frame ({case}) must not push corrupted byte"


@cocotb.test()
async def test_public_loader(dut):
    import subprocess
    import sys
    from pathlib import Path
    from select import select

    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset_all(dut)
    for tile in range(4):
        await spi_frame_msb(dut, load_begin_frame(tile, 1))
        await spi_frame_msb(dut, program_frame(tile, 1, 0xF000))
        await spi_frame_msb(dut, set_owner_frame(tile, 0))
        await spi_frame_msb(dut, program_frame(tile, 0, 0xF000))
        await spi_frame_msb(dut, load_commit_frame(tile))
        assert await read_resp(dut, tile, Response.LOADER) == 0x80
    await reset_all(dut)

    root = Path(__file__).resolve().parents[1]
    interpreter = os.getenv("MICROPYTHON") or sys.executable
    with subprocess.Popen(
        [interpreter, "test/host_client.py"], cwd=root,
        env=dict(os.environ, PYTHONUNBUFFERED="1", MICROPYPATH=str(root)),
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    ) as client:
        try:
            while True:
                assert select([client.stdout], [], [], 5)[0], "loader stalled"
                line = client.stdout.readline()
                if not line:
                    break
                await spi_frame_msb(dut, int(line))
                await ClockCycles(dut.clk, 32)
                print(int(dut.uo_out.value), file=client.stdin, flush=True)
            assert client.wait(timeout=5) == 0
        finally:
            if client.poll() is None:
                client.kill()


@cocotb.test()
async def test_preloaded_pixels(dut):
    from software.v2_examples import ws2812b_frame

    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset_all(dut)
    pixels = bytes.fromhex("8101fe 7fc033 552a80")
    await load_tile(dut, 0, ws2812b_frame(pixels))
    await spi_frame_msb(dut, start_frame(1))
    for _ in range(32):
        await FallingEdge(dut.clk)
        if int(dut.uio_out.value) & 1:
            break
    for byte in pixels:
        for bit in reversed(range(8)):
            high = 32 if byte & (1 << bit) else 15
            for cycle in range(63):
                assert int(dut.uio_oe.value) & 1
                assert int(dut.uio_out.value) & 1 == (cycle < high)
                await FallingEdge(dut.clk)
    assert int(dut.uio_out.value) & 1 == 0
