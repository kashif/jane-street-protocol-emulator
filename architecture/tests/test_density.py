from architecture.density import evaluate


def test_program_density_candidates():
    results = list(evaluate())
    assert len(results) == 32
    scores = {
        (protocol, pattern, candidate): (words, result)
        for protocol, pattern, candidate, words, result, _ in results
    }
    for (protocol, pattern, candidate), (words, result) in scores.items():
        if candidate in ("timed-pins-64", "store-128"):
            assert result == "pass", (protocol, pattern, candidate)
            assert words <= (64 if candidate == "timed-pins-64" else 128)
    assert scores["JTAG", "mixed", "timed-pins-64"] == (59, "pass")
    assert scores["WS2812B", "mixed", "timed-pins-64"] == (45, "pass")
    assert scores["JTAG", "mixed", "software-64"] == (120, "oversize")
    assert scores["WS2812B", "partial-repeat", "software-64"] == (82, "oversize")
