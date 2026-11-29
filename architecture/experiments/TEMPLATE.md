# Experiment NNNN: short name

## Status

Proposed, running, accepted or rejected.

## Design question

State one question that can be answered with measurements.

## Hypothesis and acceptance threshold

Describe the predicted improvement and the numerical threshold required to
keep the change. Define which regressions are unacceptable.

## Software-first evidence

- Example programs or compiler changes:
- Search workloads affected:
- Predicted program words and cycles:
- New programmer-visible complexity:

## Executable contract

- Model version:
- New or changed architectural state:
- Instruction timing:
- Safety and progress invariants:

## Implementation evidence

- RTL revision:
- Differential tests:
- Random/formal tests and coverage:
- FPGA result, if available:
- IHP mapped cell area:
- Memory implementation and area:
- Routed clock frequency and slack:
- GDS/precheck status:

Mark every number as `modeled`, `RTL measured`, `FPGA measured`, `post-route`
or `silicon measured`. Do not present projections as measurements.

## Comparison

Compare with the unchanged baseline and other candidates on the same workload
and tool versions.

| Metric | Baseline | Candidate | Change |
|---|---:|---:|---:|
| Program words | | | |
| Protocol cycles | | | |
| Maximum pin rate | | | |
| Mapped area | | | |
| Routed frequency | | | |
| Test/contract coverage | | | |

## Decision

Accept or reject the hypothesis, cite the evidence, and record follow-up work.

## Reproduction

List exact commands, tool versions and input workload versions.
