# Architecture exploration workflow

This directory is the executable architecture notebook. It keeps fast design
exploration separate from RTL implementation while holding both to measurable,
versioned contracts.

The process is informed by Architect Labs' public
[Frostbite](https://architectlabs.com/blog/frostbite) and
[Redwood](https://architectlabs.com/blog/redwood) articles. We adopt their
workload-driven, end-to-end iteration principles, not their proprietary tools,
unreleased designs or performance claims.

## Rules

1. Search workloads may influence an architecture candidate.
2. Held-out workloads remain registered but unimplemented until the ISA is
   frozen.
3. Every candidate needs a cycle-accurate model before substantial RTL.
4. Every claimed improvement must include the same workload scorecard plus
   mapped area and timing when RTL exists.
5. Changes to instruction timing require model, RTL, tests and documentation
   changes in the same review.
6. Rejected ideas remain in the decision log with their measured reason.
7. Protocol software is written before candidate RTL so hardware cost is tied
   to visible software benefit.
8. A candidate is not complete at model success: model, RTL, verification,
   assembler, examples and physical measurements form one vertical slice.
9. Results identify whether they are modeled, RTL measured, FPGA measured,
   post-route or silicon measured.
10. The target turnaround for a small architectural iteration is 48 hours;
    reduce scope when an experiment cannot be regenerated and reverified in
    that window.

## Baseline

`baseline-000` models the current six-bit prototype. Run:

```sh
python -m pytest -q architecture/tests
python -m architecture.evaluate
python -m architecture.evaluate --format json
python -m architecture.compare
```

The evaluator verifies each executable search workload before reporting its
program size, execution cycles, pin transitions and output-enabled cycles.
Held-out workloads appear as `reserved` and cannot silently enter the search
set.

## Adding a candidate

1. Copy the model behind a new candidate name; never redefine baseline results.
2. Run the existing search workloads unchanged.
3. Record the motivation and expected measurable improvement in an experiment
   document before implementing RTL.
4. Add mapped IHP cell area, routed frequency and memory implementation once
   RTL exists.
5. Keep the candidate only if it improves the stated objective without breaking
   protocol correctness or reset/timing contracts.

The first comparison, recorded in
[`0001-pio-vs-event.md`](experiments/0001-pio-vs-event.md), rejects the initial
32-bit event encoding: it nearly doubles program bits for only two saved cycles
across the search corpus. The 16-bit PIO-like model is the provisional baseline;
timed events remain eligible only as a narrower or capture-driven experiment.

The next vertical slice, recorded in
[`0002-host-software-vertical-slice.md`](experiments/0002-host-software-vertical-slice.md),
uses one instruction and command encoding contract across host software, the
architecture model and end-to-end SPI cocotb verification. Its example protocol
programs remain workloads rather than proof that the provisional ISA is frozen.

[`0003-independent-protocol-bfms.md`](experiments/0003-independent-protocol-bfms.md)
then verifies those examples through the production RTL using independent UART,
SPI mode-0 and clock-stretching I2C bus models. These remain RTL-simulation
results rather than physical measurements.

[`0004-transactional-loader.md`](experiments/0004-transactional-loader.md)
closes the partial-load execution gap with begin/commit framing, contiguous
writes and committed program bounds. The single-bank mechanism is retained
until a workload demonstrates that atomic live program swapping is worth a
second memory bank.

[`0005-host-boundaries-and-generic-synthesis.md`](experiments/0005-host-boundaries-and-generic-synthesis.md)
adds FIFO boundary checks, asynchronous SPI phase/rate coverage and the first
complete generic-synthesis baseline. It is the final gate before official IHP
hardening, not a substitute for mapped area or routed timing.

[`0006-ihp-physical-baseline.md`](experiments/0006-ihp-physical-baseline.md)
records the first CMOS5L routed baseline and functional netlist regression.

[`0007-held-out-protocols.md`](experiments/0007-held-out-protocols.md)
evaluates 1-Wire, JTAG and WS2812B with the same RTL and records where literal
programs hit the 64-word memory limit.

[`0008-program-density.md`](experiments/0008-program-density.md) compares
software loops, a larger instruction store and an opt-in timed-pin encoding
on the same workloads.

[`0009-ps2-generalization.md`](experiments/0009-ps2-generalization.md)
evaluates an independently clocked PS/2 keyboard frame on the frozen candidate.

[`0010-usb-low-speed-tx.md`](experiments/0010-usb-low-speed-tx.md)
measures low-speed USB digital transmit and the literal encoder's memory limit.

[`0011-usb-timed-pair.md`](experiments/0011-usb-timed-pair.md) evaluates a
general two-pin hold instruction against that limit.

[`0012-ethernet-10bt.md`](experiments/0012-ethernet-10bt.md) measures a
10 Mbit/s Manchester preamble and the cost of a complete minimum-size frame.

[`0013-programmable-symbol-stream.md`](experiments/0013-programmable-symbol-stream.md)
packs a full minimum frame into the 64-word store using a programmable
two-phase symbol stream and tests a non-Manchester mapping.

## End-to-end candidate gates

Frostbite motivates workload search and held-out evaluation. Redwood adds the
implementation discipline that prevents a promising model from drifting away
from real software or physical hardware.

Each serious candidate progresses through these gates:

1. Protocol program or compiler experiment demonstrates the need.
2. Cycle model passes all search workloads and invariants.
3. RTL matches the model cycle by cycle.
4. Directed, randomized and formal checks cover the changed behavior.
5. Assembler, examples and documentation regenerate with the ISA.
6. Synthesis reports mapped IHP area and critical timing paths.
7. Place-and-route reports congestion, clock-tree cost and routed timing.
8. FPGA or gate-level execution validates external behavior when practical.
9. The decision log compares the candidate against an unchanged baseline.

Use [the experiment template](experiments/TEMPLATE.md) for every architectural
change intended to survive beyond a short spike.
