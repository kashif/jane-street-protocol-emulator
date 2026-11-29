"""Protocol-neutral search workloads shared by every architecture candidate."""

from dataclasses import dataclass

from architecture.candidates import ProtocolStep


@dataclass(frozen=True)
class ProtocolScenario:
    name: str
    protocol: str
    description: str
    steps: tuple[ProtocolStep, ...]
    expected_samples: tuple[int, ...] = ()

    @property
    def inputs(self) -> tuple[int, ...]:
        return tuple(value for step in self.steps for value in [step.input_value] * step.duration)

    @property
    def expected_external_trace(self) -> tuple[tuple[int, int], ...]:
        # Output latch values are irrelevant on pins whose output enable is 0.
        return tuple(
            (step.out & step.oe, step.oe)
            for step in self.steps
            for _ in range(step.duration)
        )


def uart_tx(value: int, bit_clocks: int = 4) -> ProtocolScenario:
    bits = [1, 0] + [(value >> bit) & 1 for bit in range(8)] + [1]
    durations = [2] + [bit_clocks] * 10
    steps = tuple(ProtocolStep(duration, bit, 0x01) for bit, duration in zip(bits, durations))
    return ProtocolScenario(f"uart_tx_{value:02x}", "UART", f"8N1 transmit of 0x{value:02X}.", steps)


def uart_rx(value: int, bit_clocks: int = 4) -> ProtocolScenario:
    bits = [1, 0] + [(value >> bit) & 1 for bit in range(8)] + [1]
    steps = [ProtocolStep(2, 0, 0, input_value=bits[0])]
    steps.append(ProtocolStep(bit_clocks, 0, 0, input_value=bits[1]))
    expected = []
    for bit in bits[2:10]:
        steps.append(ProtocolStep(bit_clocks, 0, 0, input_value=bit, sample_mask=0x01))
        expected.append(bit)
    steps.append(ProtocolStep(bit_clocks, 0, 0, input_value=1, sample_mask=0x01))
    expected.append(1)
    return ProtocolScenario(f"uart_rx_{value:02x}", "UART", f"Aligned 8N1 receive of 0x{value:02X}.", tuple(steps), tuple(expected))


def spi_mode0_tx(value: int, half_clocks: int = 2) -> ProtocolScenario:
    mosi, sclk, cs = 0x01, 0x02, 0x04
    steps = [ProtocolStep(2, cs, mosi | sclk | cs)]
    steps.append(ProtocolStep(1, 0, mosi | sclk | cs))
    for bit_index in reversed(range(8)):
        bit = mosi if (value >> bit_index) & 1 else 0
        steps.append(ProtocolStep(half_clocks, bit, mosi | sclk | cs))
        steps.append(ProtocolStep(half_clocks, bit | sclk, mosi | sclk | cs))
    steps.append(ProtocolStep(1, 0, mosi | sclk | cs))
    steps.append(ProtocolStep(2, cs, mosi | sclk | cs))
    return ProtocolScenario(f"spi0_tx_{value:02x}", "SPI", f"Mode-0 transmit of 0x{value:02X}, MSB first.", tuple(steps))


def i2c_write(value: int) -> ProtocolScenario:
    sda, scl = 0x01, 0x02
    both = sda | scl
    steps = [
        ProtocolStep(2, 0, 0),             # bus idle: both released
        ProtocolStep(2, 0, sda),           # START: SDA low while SCL released
        ProtocolStep(1, 0, both),          # pull SCL low
    ]
    for bit_index in reversed(range(8)):
        bit_is_one = (value >> bit_index) & 1
        low_phase_oe = scl if bit_is_one else both
        steps.append(ProtocolStep(1, 0, low_phase_oe))
        steps.append(ProtocolStep(2, 0, sda if not bit_is_one else 0))
        steps.append(ProtocolStep(1, 0, low_phase_oe))

    # Release SDA for ACK, raise SCL, sample a target-driven low, lower SCL.
    steps.append(ProtocolStep(1, 0, scl))
    steps.append(ProtocolStep(1, 0, 0))
    steps.append(ProtocolStep(1, 0, 0, input_value=0, sample_mask=sda))
    steps.append(ProtocolStep(1, 0, scl))
    # STOP: drive SDA low, release SCL, then release SDA.
    steps.append(ProtocolStep(1, 0, both))
    steps.append(ProtocolStep(2, 0, sda))
    steps.append(ProtocolStep(2, 0, 0))
    return ProtocolScenario(f"i2c_write_{value:02x}", "I2C", f"Write 0x{value:02X} with an ACK and STOP.", tuple(steps), (0,))


SEARCH_SCENARIOS = (
    uart_tx(0xA5),
    uart_rx(0x3C),
    spi_mode0_tx(0x96),
    i2c_write(0xA5),
)
