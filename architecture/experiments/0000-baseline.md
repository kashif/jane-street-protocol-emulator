# Experiment 0000: six-bit baseline

## Status

Accepted as the flow-validation baseline, not as the competition architecture.

## Hypothesis

A minimal drive-with-delay ISA is sufficient to validate reloadable program
execution, exact cycle accounting, model/RTL agreement and the IHP tool flow.

## Configuration

- 16 words × 6 bits, asynchronous read.
- `DRIVE 0`, `DRIVE 1`, `JUMP` and `HALT`.
- One programmable bidirectional pin.
- 50 MHz initial physical target.

## Initial findings

- UART-style output fits in 11 words and halts after 41 execution cycles at
  four clocks per bit.
- A continuous square wave fits in three words.
- `JUMP` consumes a clock and must be included in waveform scheduling.
- Generic Yosys synthesis expands the 96-bit instruction memory into registers.
- The design is useful as a baseline but lacks input sampling, general pin
  masks, FIFOs, shifting, practical host loading and sufficient program depth.

## Decision

Retain unchanged as `baseline-000`. Compare later candidates against its
scorecard rather than incrementally turning it into the final ISA.
