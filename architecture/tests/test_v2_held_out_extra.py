"""Cycle-accurate model tests for additional held-out v2 protocols (1-Wire, JTAG)."""

import pytest

from architecture.v2_machine import TileMachine
from software.v2_held_out import jtag_read_idcode, onewire_reset_write_read


@pytest.mark.parametrize("present", (True, False))
def test_held_out_onewire_reset_presence_write_and_read(present):
    """Independent 1-Wire target verifies reset/presence, open-drain safety, 1B write & 1B read."""
    prog = onewire_reset_write_read(
        dq_pin=0,
        reset_low_ticks=12,
        presence_wait_ticks=3,
        recovery_ticks=8,
        slot_low_ticks=1,
        slot_hold_ticks=4,
        slot_rec_ticks=2,
        read_sample_ticks=2,
    )
    assert len(prog) <= 64  # fits in a single 64-word bank!

    tx_byte = 0x33  # READ ROM command
    rx_byte = 0xA6  # simulated target reply byte

    m = TileMachine()
    m.load_program(prog)
    assert m.tx_push(tx_byte)
    m.start()

    # Drive a minimal independent 1-Wire target model on pin 0.
    low_run = 0
    phase = "reset"
    presence_left = 0
    wait_after_reset = 0
    wr_bits: list[int] = []
    rd_idx = 0
    prev_bus = 1
    slot_timer = 0
    slot_sampled = False

    for _ in range(400):
        target_low = presence_left > 0 or (
            phase == "read" and slot_timer > 0 and slot_timer <= 4 and ((rx_byte >> rd_idx) & 1) == 0
        )
        host_oe = m.pin_oe & 1
        host_out = m.pin_out & 1
        if host_oe:
            assert host_out == 0, "1-Wire open-drain must never drive push-pull high"
        bus = 0 if (host_oe or target_low) else 1
        snap = m.step(bus)

        if phase == "reset":
            if bus == 0:
                low_run += 1
            else:
                if low_run >= 10:
                    phase = "presence_wait"
                    wait_after_reset = 1
                low_run = 0
        elif phase == "presence_wait":
            if wait_after_reset > 0:
                wait_after_reset -= 1
            else:
                if present:
                    presence_left = 4
                phase = "presence_recover"
                slot_timer = 6
        elif phase == "presence_recover":
            if presence_left > 0:
                presence_left -= 1
            if slot_timer > 0:
                slot_timer -= 1
            elif presence_left == 0 and bus == 1:
                phase = "write"
                slot_timer = 0
        elif phase == "write":
            if prev_bus == 1 and bus == 0:
                slot_timer = 3
                slot_sampled = False
            elif slot_timer > 0:
                slot_timer -= 1
                if slot_timer == 0 and not slot_sampled:
                    wr_bits.append(bus)
                    slot_sampled = True
                    if len(wr_bits) == 8:
                        phase = "read"
                        slot_timer = 0
        elif phase == "read":
            if prev_bus == 1 and host_oe == 1:
                slot_timer = 5
            elif slot_timer > 0:
                slot_timer -= 1
                if slot_timer == 0 and rd_idx < 8:
                    rd_idx += 1

        prev_bus = bus
        if snap.halted:
            break
    else:
        raise AssertionError("1-Wire transaction did not halt")

    assert m.rx_fifo[0] == (0x00 if present else 0x01)
    got_tx = sum(b << i for i, b in enumerate(wr_bits))
    assert got_tx == tx_byte
    assert m.rx_fifo[1] == rx_byte


def test_held_out_jtag_idcode_read():
    """Independent IEEE 1149.1 TAP state machine verifies TLR -> Shift-DR and 32-bit IDCODE."""
    idcode = 0x149511C3  # classic ARM Cortex-M style IDCODE (LSB = 1)
    prog = jtag_read_idcode(tck_pin=0, tms_pin=1, tdi_pin=2, tdo_pin=3, half_ticks=2)
    assert len(prog) <= 64  # fits in a single 64-word bank!

    # Simplified IEEE 1149.1 TAP state transitions on rising TCK edges.
    transitions = {
        "TLR": ("RTI", "TLR"),
        "RTI": ("RTI", "SELECT_DR"),
        "SELECT_DR": ("CAPTURE_DR", "SELECT_IR"),
        "CAPTURE_DR": ("SHIFT_DR", "EXIT1_DR"),
        "SHIFT_DR": ("SHIFT_DR", "EXIT1_DR"),
        "EXIT1_DR": ("PAUSE_DR", "UPDATE_DR"),
        "PAUSE_DR": ("PAUSE_DR", "EXIT2_DR"),
        "EXIT2_DR": ("SHIFT_DR", "UPDATE_DR"),
        "UPDATE_DR": ("RTI", "SELECT_DR"),
        "SELECT_IR": ("CAPTURE_IR", "TLR"),
        "CAPTURE_IR": ("SHIFT_IR", "EXIT1_IR"),
        "SHIFT_IR": ("SHIFT_IR", "EXIT1_IR"),
        "EXIT1_IR": ("PAUSE_IR", "UPDATE_IR"),
        "PAUSE_IR": ("PAUSE_IR", "EXIT2_IR"),
        "EXIT2_IR": ("SHIFT_IR", "UPDATE_IR"),
        "UPDATE_IR": ("RTI", "SELECT_DR"),
    }

    m = TileMachine()
    m.load_program(prog)
    m.start()

    state = "SELECT_IR"  # start in an arbitrary non-TLR state!
    dr_shift = 0
    prev_tck = 0
    visited_shift_dr = 0

    for _ in range(400):
        tdo = dr_shift & 1
        snap = m.step(tdo << 3)
        tck = snap.pin_out & 1 if (snap.pin_oe & 1) else 0
        tms = (snap.pin_out >> 1) & 1 if (snap.pin_oe & 2) else 0
        if prev_tck == 0 and tck == 1:
            if state == "CAPTURE_DR":
                dr_shift = idcode
            elif state == "SHIFT_DR":
                dr_shift >>= 1
                visited_shift_dr += 1
            state = transitions[state][tms]
        prev_tck = tck
        if snap.halted:
            break
    else:
        raise AssertionError("JTAG IDCODE read did not halt")

    assert visited_shift_dr == 32
    assert state == "RTI"
    assert int.from_bytes(bytes(m.rx_fifo), "little") == idcode
    assert m.pin_oe == 0
