from architecture.candidates import CANDIDATES, PioCandidate, TimedEventCandidate
from architecture.compare import compare
from architecture.protocols import SEARCH_SCENARIOS, i2c_write, spi_mode0_tx, uart_rx, uart_tx


def test_search_corpus_covers_required_protocols():
    assert {scenario.protocol for scenario in SEARCH_SCENARIOS} == {"UART", "SPI", "I2C"}


def test_protocol_scenarios_have_deterministic_expectations():
    for scenario in (uart_tx(0xA5), uart_rx(0x3C), spi_mode0_tx(0x96), i2c_write(0xA5)):
        assert scenario.steps
        assert scenario.expected_external_trace
        assert len(scenario.inputs) == len(scenario.expected_external_trace)


def test_all_candidates_pass_all_search_scenarios():
    results = compare()
    assert len(results) == len(CANDIDATES) * len(SEARCH_SCENARIOS)
    failures = [result for result in results if result.status != "pass"]
    assert not failures, failures


def test_event_candidate_trades_wider_words_for_no_more_instructions():
    pio = PioCandidate()
    event = TimedEventCandidate()
    for scenario in SEARCH_SCENARIOS:
        pio_program = pio.compile(scenario.steps)
        event_program = event.compile(scenario.steps)
        assert len(event_program.instructions) <= len(pio_program.instructions)
        assert event_program.word_bits > pio_program.word_bits
