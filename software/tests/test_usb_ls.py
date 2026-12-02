from architecture.density import TimedPair, WideStore, trace
from software.usb_ls import data0_byte_words, data0_timed_pair


def test_literal_usb_data_packets_exceed_the_64_word_store():
    lengths = [len(data0_byte_words(value)) for value in range(256)]
    assert (min(lengths), max(lengths)) == (84, 114)


def test_timed_pair_fits_all_usb_data0_payloads_with_the_same_waveform():
    lengths = []
    for value in range(256):
        compact = data0_timed_pair(value)
        lengths.append(len(compact))
        _, baseline = trace(WideStore, data0_byte_words(value))
        _, candidate = trace(TimedPair, compact)
        assert candidate == baseline, f"USB payload 0x{value:02x}"
    assert (min(lengths), max(lengths)) == (27, 35)


def test_usb_data0_ff_model_preserves_stuffing_and_crc():
    _, waveform = trace(WideStore, data0_byte_words(0xFF))
    count = round((len(waveform) - 1) * 1.5 / 50)
    symbols = [waveform[round((bit + 0.5) * 50 / 1.5)][0] for bit in range(count)]
    # Decode the DATA0 PID, payload and CRC from the sampled wire states.
    eop = symbols.index(0)
    assert symbols[eop:] == [0, 0, 2]
    decoded = []
    previous, ones, stuffed = symbols[7], 1, 0
    for symbol in symbols[8:eop]:
        bit = int(symbol == previous)
        previous = symbol
        if ones == 6:
            assert bit == 0
            ones = 0
            stuffed += 1
        else:
            decoded.append(bit)
            ones = ones + 1 if bit else 0
    assert stuffed > 0
    assert decoded == [byte >> bit & 1 for byte in (0xC3, 0xFF, 0x00, 0xFF) for bit in range(8)]
