"""Compare executable architecture candidates on identical search scenarios."""

import argparse
import json
from dataclasses import asdict, dataclass

from architecture.candidates import CANDIDATES
from architecture.protocols import SEARCH_SCENARIOS


@dataclass(frozen=True)
class Comparison:
    candidate: str
    scenario: str
    status: str
    word_bits: int
    words: int | None
    program_bits: int | None
    cycles: int | None
    samples: int | None
    note: str = ""


def contains_trace(actual: list[tuple[int, int]], expected: tuple[tuple[int, int], ...]) -> bool:
    # Compiler setup cycles are permitted only while every pin is high-Z.
    # Once the protocol begins, the complete remaining trace must match; this
    # prevents a candidate from hiding glitches before or after a valid window.
    for start in range(len(actual) - len(expected) + 1):
        prefix_is_safe = all(oe == 0 for _, oe in actual[:start])
        if prefix_is_safe and actual[start:] == list(expected):
            return True
    return False


def compare() -> list[Comparison]:
    results = []
    for candidate in CANDIDATES:
        for scenario in SEARCH_SCENARIOS:
            try:
                program = candidate.compile(scenario.steps)
                trace = candidate.run(program, scenario.inputs)
                external = [(state.out & state.oe, state.oe) for state in trace]
                if not contains_trace(external, scenario.expected_external_trace):
                    raise AssertionError("external pin trace does not contain the required waveform")
                samples = tuple(state.sample for state in trace if state.sample is not None)
                if samples != scenario.expected_samples:
                    raise AssertionError(f"samples {samples} != {scenario.expected_samples}")
                results.append(
                    Comparison(
                        candidate.name,
                        scenario.name,
                        "pass",
                        program.word_bits,
                        len(program.instructions),
                        program.program_bits,
                        len(trace),
                        len(samples),
                    )
                )
            except (AssertionError, ValueError) as error:
                results.append(Comparison(candidate.name, scenario.name, "fail", candidate.word_bits, None, None, None, None, str(error)))
    return results


def print_markdown(results: list[Comparison]) -> None:
    print("| Candidate | Scenario | Status | Word bits | Words | Program bits | Cycles | Samples | Note |")
    print("|---|---|---:|---:|---:|---:|---:|---:|---|")
    for result in results:
        values = [
            result.candidate, result.scenario, result.status, result.word_bits,
            result.words, result.program_bits, result.cycles, result.samples,
            result.note,
        ]
        print("| " + " | ".join("—" if value is None else str(value) for value in values) + " |")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    args = parser.parse_args()
    results = compare()
    if args.format == "json":
        print(json.dumps([asdict(result) for result in results], indent=2))
    else:
        print_markdown(results)


if __name__ == "__main__":
    main()
