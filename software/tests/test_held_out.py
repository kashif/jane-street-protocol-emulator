import pytest

from architecture.pio_machine import PioMachine
from software.held_out import jtag_scan_dr, onewire_read_slot, ws2812b_tx


def test_onewire_model_samples_at_12_microseconds():
    model = PioMachine()
    model.load_program(onewire_read_slot())
    model.start()
    slot_start = None
    for cycle in range(3600):
        state = model.step(1)
        if state.pin_oe and slot_start is None:
            slot_start = cycle
        if state.sample_data:
            assert slot_start is not None
            assert cycle - slot_start == 600
            return
    pytest.fail("the read slot never sampled the bus")


def test_literal_jtag_and_ws2812b_programs_exceed_current_memory():
    with pytest.raises(ValueError, match="exceeds 64 words"):
        jtag_scan_dr(outgoing=0x5C96A13E, bit_count=32)
    with pytest.raises(ValueError, match="exceeds 64 words"):
        ws2812b_tx(bytes((0x96, 0x35, 0xA7)))
