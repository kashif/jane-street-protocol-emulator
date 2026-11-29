"""Evaluate baseline-000 against the registered architecture workloads."""

import argparse
import json
from dataclasses import asdict, dataclass

from architecture.model import BaselineEngine
from architecture.workloads import ALL_WORKLOADS


@dataclass(frozen=True)
class Result:
    workload: str
    split: str
    status: str
    program_words: int | None
    cycles: int | None
    pin_transitions: int | None
    output_enabled_cycles: int | None


def evaluate() -> list[Result]:
    results = []
    for workload in ALL_WORKLOADS:
        if workload.program_factory is None:
            results.append(Result(workload.name, workload.split, "reserved", None, None, None, None))
            continue

        program = workload.program_factory()
        engine = BaselineEngine()
        engine.load(program)
        engine.start()
        stop_on_halt = workload.protocol != "generic"
        trace = engine.run(workload.max_cycles, stop_on_halt=stop_on_halt)
        if workload.validator:
            workload.validator(trace)

        transitions = sum(
            current.pin_out != previous.pin_out
            for previous, current in zip(trace, trace[1:])
        )
        results.append(
            Result(
                workload=workload.name,
                split=workload.split,
                status="pass",
                program_words=len(program),
                cycles=len(trace),
                pin_transitions=transitions,
                output_enabled_cycles=sum(state.pin_oe for state in trace),
            )
        )
    return results


def print_markdown(results: list[Result]) -> None:
    print("| Workload | Split | Status | Words | Cycles | Transitions | OE cycles |")
    print("|---|---|---:|---:|---:|---:|---:|")
    for result in results:
        values = [
            result.workload,
            result.split,
            result.status,
            result.program_words,
            result.cycles,
            result.pin_transitions,
            result.output_enabled_cycles,
        ]
        print("| " + " | ".join("—" if value is None else str(value) for value in values) + " |")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    args = parser.parse_args()
    results = evaluate()
    if args.format == "json":
        print(json.dumps([asdict(result) for result in results], indent=2))
    else:
        print_markdown(results)


if __name__ == "__main__":
    main()
