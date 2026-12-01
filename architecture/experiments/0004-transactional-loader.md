# Experiment 0004: transactional program loader

## Status

Accepted as a required correctness mechanism for the provisional host
interface.

## Design question

Can the engine prevent execution of partial, out-of-order or stale programs
without requiring a second instruction-memory bank?

## Implementation

LOAD_BEGIN declares a program length from one through 64 words, stops execution,
releases every protocol output enable and invalidates the previous program.
PROGRAM writes are accepted only in contiguous address order beginning at zero.
LOAD_COMMIT arms execution only when the exact declared word count arrived
without error. START is ignored until the program is armed.

The engine also receives the committed program length and halts with all pins
released if the program counter leaves that range. This prevents a short
program from falling through into stale instruction-memory contents.

The loader-status response reports load_error, load_active and program_ready.
The transport-neutral host loader emits the complete begin/write/commit
sequence automatically.

## RTL-simulation results

The end-to-end cocotb suite verifies:

- START before a committed load is ignored.
- START during an incomplete load is ignored.
- An incomplete commit reports an error.
- Out-of-order and duplicate addresses poison the transaction.
- A valid subsequent LOAD_BEGIN clears the prior error.
- A short program cannot fall through its committed boundary.
- LOAD_BEGIN while running aborts execution and releases all pins.
- Reset during an active load clears loader state and leaves pins safe.

The complete top-level suite has eight passing tests. The standalone
model-to-engine suite has three passing tests, and the combined
architecture/host suite has 30 passing tests.

These are RTL-simulation results, not gate-level, FPGA, post-route or silicon
measurements.

## Decision

Keep the transactional loader in the baseline. A dual-bank atomic program swap
is not justified by the current workloads; it would add memory cost without a
demonstrated requirement. Random host-clock timing and physical IHP cost remain
later gates.
