"""Encoders for the opt-in timed two-pin output experiment."""


def select_pair(low_bit_pin: int, high_bit_pin: int) -> int:
    if not (0 <= low_bit_pin <= 7 and 0 <= high_bit_pin <= 7) or low_bit_pin == high_bit_pin:
        raise ValueError("the timed pair requires two distinct pins in 0..7")
    # Reuse the timed-pin selector. The sample pin becomes the second output.
    return 0xE800 | (high_bit_pin << 3) | low_bit_pin


def hold_pair(value: int, clocks: int) -> int:
    if not 0 <= value <= 3 or not 1 <= clocks <= 256:
        raise ValueError("expected a two-bit output and a hold of 1..256 clocks")
    return 0xE400 | (value << 8) | (clocks - 1)
