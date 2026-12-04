"""Cycle-accurate model tests for the Frostbite-inspired v2 dual-tile architecture."""

import pytest

from architecture.v2_machine import DualTileEmulator, TileMachine
from software.v2_assembler import disassemble_v2
from software.v2_examples import (
    ethernet_10bt_frame_v2,
    i2c_write_driver,
    spi_fullduplex_driver,
    uart_rx_driver,
    uart_tx_driver,
    ws2812b_fifo_driver,
)


def test_disjoint_pin_ownership_enforced():
    emu = DualTileEmulator()
    assert emu.owner_mask == [0xFF, 0x00, 0x00, 0x00]
    assert not emu.set_owner(1, 0x01)  # overlaps tile 0
    assert emu.set_owner(0, 0x03)
    assert emu.set_owner(1, 0x0C)
    assert emu.set_owner(2, 0x30)
    assert emu.set_owner(3, 0xC0)
    assert not emu.set_owner(0, 0x07)  # overlaps tile 1
    assert not emu.set_owner(2, 0x70)  # overlaps tile 3


def test_simultaneous_full_duplex_uart_115200_baud_loopback():
    """Tile 0 transmits 4 bytes at 115,741 baud (50 MHz) while Tile 1 receives them live."""
    payload = [0x55, 0xA5, 0x3C, 0xF0]
    emu = DualTileEmulator()
    assert emu.set_owner(0, 0x01)  # pin 0: TX
    assert emu.set_owner(1, 0x02)  # pin 1: unused RX tile output

    tx_prog = uart_tx_driver(pin=0, clocks_per_tick=54, bit_ticks=8)
    rx_prog = uart_rx_driver(len(payload), pin=0, clocks_per_tick=54, bit_ticks=8)
    emu.load(0, tx_prog)
    emu.load(1, rx_prog)
    for byte in payload:
        assert emu.tiles[0].tx_push(byte)

    emu.start(0b11)
    for _ in range(30_000):
        # Wire Tile 0's pin 0 output directly to pin_in (pull-up when high-Z).
        bus = emu.uio_out | (~emu.uio_oe & 0xFF)
        emu.step(bus)
        if emu.tiles[0].halted and emu.tiles[1].halted:
            break
    else:
        raise AssertionError("concurrent UART TX+RX did not finish")

    assert emu.tiles[0].tx_fifo == []
    assert emu.tiles[1].rx_fifo == payload


@pytest.mark.parametrize("mode", (0, 1, 2, 3))
def test_spi_fullduplex_all_four_modes(mode):
    tx_bytes = [0x96, 0xA5, 0x3C, 0x01]
    rx_bytes = [0x5A, 0xF0, 0x0F, 0xC3]
    cpol = (mode >> 1) & 1
    cpha = mode & 1

    m = TileMachine()
    m.load_program(spi_fullduplex_driver(mode=mode, half_ticks=2))
    for byte in tx_bytes:
        assert m.tx_push(byte)
    m.start()

    mosi_got = []
    cur_mosi = 0
    bit_count = 0
    tx_idx = 0
    tx_bit = 7
    prev_sclk = cpol
    prev_cs = 1
    miso_level = (rx_bytes[0] >> 7) & 1

    for _ in range(600):
        snap = m.step(miso_level << 1)
        if snap.halted:
            break
        cs = (snap.pin_out >> 3) & 1 if (snap.pin_oe & 8) else 1
        sclk = (snap.pin_out >> 2) & 1 if (snap.pin_oe & 4) else cpol
        mosi = snap.pin_out & 1

        if prev_cs == 1 and cs == 0 and cpha == 0:
            miso_level = (rx_bytes[0] >> 7) & 1
        if cs == 0 and sclk != prev_sclk:
            is_leading = (sclk != cpol)
            is_sample_edge = (is_leading and cpha == 0) or (not is_leading and cpha == 1)
            if is_sample_edge:
                cur_mosi = (cur_mosi << 1) | mosi
                bit_count += 1
                if bit_count == 8:
                    mosi_got.append(cur_mosi)
                    cur_mosi = 0
                    bit_count = 0
                    tx_idx += 1
                    tx_bit = 7
                else:
                    tx_bit -= 1
                if cpha == 0:
                    # Target updates MISO on trailing edge, except prepare next bit after shift.
                    pass
            else:
                # Shift edge: present current bit for target MISO.
                if tx_idx < len(rx_bytes):
                    miso_level = (rx_bytes[tx_idx] >> tx_bit) & 1
            if is_sample_edge and cpha == 0 and tx_idx < len(rx_bytes):
                # For CPHA=0, we'll advance MISO on the trailing edge below; keep stable during sample edge.
                pass
        prev_sclk = sclk
        prev_cs = cs

    assert m.halted
    assert mosi_got == tx_bytes
    assert m.rx_fifo == rx_bytes


@pytest.mark.parametrize("nack_on_byte", (None, 1))
def test_i2c_multibyte_stretch_and_conditional_nack_abort(nack_on_byte):
    tx_bytes = [0xA0, 0x55, 0x96]
    m = TileMachine()
    m.load_program(i2c_write_driver(phase_ticks=2, stretch_timeout=15))
    for byte in tx_bytes:
        assert m.tx_push(byte)
    m.start()

    received_bytes = []
    cur_bits = []
    started = False
    stopped = False
    ack_active = False
    ack_seen = False
    stretched = False
    stretch_rem = 0
    prev_sda = 1
    prev_scl = 1
    prev_ctrl_scl_low = False

    for _ in range(1200):
        ctrl_sda_low = bool(m.pin_oe & 1)
        ctrl_scl_low = bool(m.pin_oe & 2)

        if started and len(cur_bits) == 8 and ctrl_scl_low and not ctrl_sda_low and not ack_seen:
            byte_num = len(received_bytes)
            ack_active = (nack_on_byte != byte_num)
        if ack_seen and ctrl_scl_low:
            ack_active = False
            ack_seen = False
            cur_bits.clear()

        if started and len(received_bytes) == 0 and len(cur_bits) == 2 and prev_ctrl_scl_low and not ctrl_scl_low and not stretched:
            stretch_rem = 3
            stretched = True
        tgt_scl_low = stretch_rem > 0
        if stretch_rem:
            stretch_rem -= 1

        sda = 0 if (ctrl_sda_low or ack_active) else 1
        scl = 0 if (ctrl_scl_low or tgt_scl_low) else 1
        snap = m.step(sda | (scl << 1) | 0xFC)

        if not started and prev_sda == 1 and sda == 0 and scl == 1:
            started = True
        elif started and prev_scl == 0 and scl == 1:
            if len(cur_bits) < 8:
                cur_bits.append(sda)
            elif not ack_seen:
                byte_val = 0
                for bit in cur_bits:
                    byte_val = (byte_val << 1) | bit
                received_bytes.append(byte_val)
                ack_seen = True
        elif started and prev_sda == 0 and sda == 1 and scl == 1:
            stopped = True
            break

        prev_sda = sda
        prev_scl = scl
        prev_ctrl_scl_low = ctrl_scl_low
        if snap.halted:
            break

    assert started and stretched and stopped
    if nack_on_byte is None:
        assert received_bytes == tx_bytes
        assert m.tx_fifo == []
    else:
        # Aborted immediately after NACK on byte index 1; byte 2 stayed unsent in TX FIFO!
        assert received_bytes == tx_bytes[: nack_on_byte + 1]
        assert m.tx_fifo == tx_bytes[nack_on_byte + 1 :]


def test_ws2812b_fifo_streams_multiple_pixels():
    pixels = bytes([0x96, 0x35, 0xA7, 0x00, 0xFF, 0x5A])  # 2 full GRB pixels
    m = TileMachine()
    prog = ws2812b_fifo_driver()
    assert len(prog) <= 18
    m.load_program(prog)
    for byte in pixels:
        assert m.tx_push(byte)
    m.start()

    high_runs = []
    run = 0
    for _ in range(25_000):
        snap = m.step(0)
        if snap.pin_out & 1:
            run += 1
        elif run:
            high_runs.append(run)
            run = 0
        if snap.halted:
            break
    assert m.halted
    assert len(high_runs) == len(pixels) * 8
    decoded = bytearray(len(pixels))
    for i, width in enumerate(high_runs):
        assert width in (15, 32)
        if width == 32:
            decoded[i // 8] |= 1 << (7 - (i % 8))
    assert bytes(decoded) == pixels


def test_ethernet_10bt_v2_disassembly_and_waveform():
    payload = bytes((37 * i + 19) % 256 for i in range(46))
    prog = ethernet_10bt_frame_v2(payload, 50)
    assert len(prog) == 48
    listing = disassemble_v2(prog)
    assert any("sym_inline 0x48" in line for line in listing)

    m = TileMachine()
    m.load_program(prog)
    m.start()
    waveform = []
    for _ in range(3600):
        snap = m.step(0)
        if snap.halted:
            assert snap.pin_oe == 0
            break
        if waveform or (snap.pin_oe == 3 and snap.pin_out == 2):
            waveform.append(snap.pin_out)
    assert m.halted
    recovered = bytearray(72)
    for i in range(72 * 8):
        cell = waveform[i * 5 : (i + 1) * 5]
        assert cell in ([2, 2, 2, 1, 1], [1, 1, 1, 2, 2])
        recovered[i // 8] |= int(cell[-1] == 1) << (i % 8)
    assert recovered[22:-4] == payload
