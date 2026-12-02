import pytest

from architecture.pio_machine import PioMachine
from architecture.symbol_stream import SymbolMachine
from software.ethernet_10bt import frame_study_words, minimum_frame_program
from software.protocol_engine import validate_program


class ReferenceStore(PioMachine):
    """Expanded model for checking the complete over-budget waveform."""

    PROGRAM_WORDS = 2048


def decode_frame_waveform(program):
    model = ReferenceStore()
    model.load_program(program)
    model.start()
    samples = []
    for _ in range(3000):
        state = model.step(0)
        if state.halted:
            break
        if samples or state.pin_out:
            assert state.pin_oe == 3
            samples.append(state.pin_out)
    else:
        pytest.fail("the reference program did not halt")

    assert len(samples) == 72 * 8 * 5
    decoded = bytearray(72)
    for bit_index in range(72 * 8):
        cycles = samples[5 * bit_index : 5 * bit_index + 5]
        assert cycles in ([2, 2, 2, 1, 1], [1, 1, 1, 2, 2])
        decoded[bit_index // 8] |= int(cycles[-1] == 1) << (bit_index % 8)
    return bytes(decoded)


@pytest.mark.parametrize(("payload", "literal_words", "compressed_words"), [
    (bytes(46), 1005, 112),
    (b"\x55" * 46, 636, 464),
    (bytes((37 * i + 19) % 256 for i in range(46)), 823, 667),
])
def test_full_frame_round_trip_and_store_limit(payload, literal_words, compressed_words):
    literal = frame_study_words(payload, compress=False)
    compressed = frame_study_words(payload)
    assert (len(literal), len(compressed)) == (literal_words, compressed_words)
    with pytest.raises(ValueError, match="exceeds 64 words"):
        validate_program(compressed)
    recovered = decode_frame_waveform(compressed)
    assert recovered == decode_frame_waveform(literal)
    assert recovered[:8] == b"\x55" * 7 + b"\xD5"
    assert recovered[8:22] == bytes.fromhex("ffffffffffff 020000000001 88b5")
    assert recovered[22:-4] == payload

    # Check the on-wire FCS independently of the generator's zlib call.
    remainder = 0xFFFFFFFF
    for byte in recovered[8:]:
        for bit_index in range(8):
            feedback = (remainder & 1) ^ ((byte >> bit_index) & 1)
            remainder = (remainder >> 1) ^ (0xEDB88320 if feedback else 0)
    assert remainder == 0xDEBB20E3


@pytest.mark.parametrize("clock_mhz", [40, 50])
def test_packed_frame_fits_and_matches_literal_waveform(clock_mhz):
    payload = bytes((37 * i + 19) % 256 for i in range(46))
    words = minimum_frame_program(payload, clock_mhz)
    assert len(words) == 51
    machine = SymbolMachine()
    machine.load_program(words)
    machine.start()
    samples = []
    for _ in range(3500):
        state = machine.step(0)
        if state.halted:
            break
        if samples or state.pin_out:
            samples.append(state.pin_out)
    else:
        pytest.fail("the packed frame did not halt")

    w, center = clock_mhz // 10, 2 if clock_mhz == 40 else 3
    bits = []
    for offset in range(0, 72 * 8 * w, w):
        cell = samples[offset : offset + w]
        assert cell in ([2] * center + [1] * (w - center), [1] * center + [2] * (w - center))
        bits.append(int(cell[-1] == 1))
    recovered = bytes(sum(bits[offset + bit] << bit for bit in range(8))
                      for offset in range(0, len(bits), 8))
    assert recovered == decode_frame_waveform(frame_study_words(payload))
    assert len(samples) == 72 * 8 * w + (10 if clock_mhz == 40 else 13) + 96 * w
