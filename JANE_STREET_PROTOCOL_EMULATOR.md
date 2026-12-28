# Jane Street Protocol Emulator ASIC Competition

This document records the official competition constraints and our current
engineering plan. It is not an official rules document. When anything here
conflicts with the competition website, the website takes precedence.

- Official page: <https://tinytapeout.com/competitions/jane-street-tt-protocol-emulator/>
- Jane Street announcement and FAQ: <https://blog.janestreet.com/protocol-emulator-asic-competition/>
- Required IHP Verilog template: <https://github.com/TinyTapeout/ttihp-verilog-template>
- Last checked: 2026-11-29

## Objective

Build an open-source, general-purpose protocol emulator ASIC. The protocol must
live in a program that can be loaded after fabrication. A collection of fixed
UART, SPI and I2C peripherals does not meet the central goal.

The hardware should provide deterministic operations for reading pins, driving
pins, changing pin direction and controlling timing. The submission must also
include the software needed to create and load programs.

## Official requirements and constraints

| Item | Requirement |
|---|---|
| Deadline | January 18, 2027 |
| Winners | Planned announcement in early February 2027 |
| Shuttle | March 2027 CMOS5L, subject to foundry schedule |
| Process | IHP 130 nm CMOS5L |
| Template | Current `main` branch of the Tiny Tapeout IHP Verilog template |
| Allocation | `8x4` in `info.yaml`, 32 tiles, approximately 1.0 mm² nominal area |
| Rough capacity guidance | Approximately 1K logic cells per tile before physical overheads |
| Pins | 8 dedicated inputs, 8 dedicated outputs and 8 bidirectional pins, plus `clk` and `rst_n` |
| Clock | No required frequency; the demo-board RP2350 can provide 60 MHz |
| I/O estimate | Approximately 10 ns round trip and approximately 66 MHz maximum output frequency; not yet silicon-measured |
| Source | Public, open-source submission repository |
| Team | Solo or team; no team-size limit; one entry per team; teams recommended |

SRAM macros are permitted, including multiple IHP SRAM macros, provided the
design fits and passes Tiny Tapeout precheck. External pull-ups, level shifters
and transceivers may be placed on a Pmod because the Tiny Tapeout interface is
digital and the demo board exposes 3.3 V I/O.

All sequential state must reach a known value through `rst_n`; ASIC flip-flops
must not be assumed to power up at zero. The design loses state when it is
deselected and powered down, so programs must be reloadable after selection.

## Expected submission

- Public repository containing RTL and tests.
- Passing Tiny Tapeout GDS and precheck using the IHP flow.
- Architecture and instruction-set documentation.
- Assembler, compiler or equivalent programming tool.
- Program loader and documented host interface.
- Example programs for supported protocols.
- Verification-methodology write-up.
- Gate-level simulation is strongly recommended.
- A demonstration video is optional but will be considered.
- AI-assisted design is allowed and must be described in the write-up.

The official page recommends running synthesis and place-and-route early. A
design that appears to fit after synthesis can still fail routing, clock-tree
insertion or timing.

## Judging implications

There is no published fixed scoring formula. The dominant criterion is whether
the chip can be reprogrammed to support protocols that were not built into its
RTL. Judges will also consider demonstrated protocols, architectural novelty,
design and verification methodology, and the clarity of the write-up.

A smaller protocol set with a strong general architecture and convincing
verification can be competitive. We should therefore optimize for evidence of
generality rather than the length of a protocol checklist.

## Current design

> **Note:** The initial `16×6` spike described in the original Nov 29 draft below has been superseded by the promoted **4-tile elastic-bank v2 cluster** (`tt_um_kashif_protocol_emulator`, `54.48%` utilization on `8x4` CMOS5L, `+6.176 ns` worst setup slack @ 50 MHz, `0` DRC/LVS/slew/cap, `10/10` prechecks, `17/17` GL tests). See [README.md](README.md), [docs/info.md](docs/info.md), and [docs/verification.md](docs/verification.md) for the current signed-off release.

## Obvious baseline and possible differentiation

The obvious solution is a small PIO-like processor with operations resembling
`SET`, `IN`, `OUT`, `WAIT`, `JMP`, `PULL` and `PUSH`, plus instruction delay or
side-set fields. It is a useful comparison point, but several entries may
choose it.

Our leading differentiated candidate is a timed-event engine:

- Instructions describe an action at a relative deadline, `now + delta`.
- Pin value and output-enable masks change atomically.
- Input edges can be captured with timestamps into a FIFO.
- Generic shift and bounded-loop primitives compress repetitive bit timing.
- Pin mapping remains programmable rather than fixed to named protocols.
- A compiler reports exact cycle timing, resource use and pin ownership.
- Two engines may execute concurrently on disjoint pin masks if physical
  measurements justify the area and routing cost.

This would combine deterministic protocol generation with lightweight protocol
capture and analysis. It must still be compared quantitatively with the
simpler PIO-like baseline before the architecture is selected.

## Frostbite- and Redwood-derived development method

The applicable lesson from Architect Labs' Frostbite and Redwood work is the
process, not their interaction-net CPU or AI-accelerator architectures:

1. Define representative workloads before fixing the ISA.
2. Keep separate search and held-out workloads.
3. Build a fast, cycle-accurate executable model before expanding RTL.
4. Co-design the ISA, assembler, example programs and hardware.
5. Give each engine explicit ownership of pins and local state.
6. Measure architectural experiments rather than selecting features by taste.
7. Feed synthesis, routing and timing results back into the model early.
8. Maintain machine-checkable contracts and differential verification.
9. Record rejected alternatives and the evidence behind each decision.
10. Develop example programs and toolchain consequences before candidate RTL.
11. Move every serious candidate through a complete model, RTL, verification,
    software and physical-design vertical slice rather than sequential handoffs.
12. Target a short regeneration loop so a candidate can be modified,
    reverified and physically remeasured without accumulating stale artifacts.
13. Track correctness/coverage, program performance, area, timing and memory
    cost together rather than optimizing a single metric.
14. Label results as modeled, RTL measured, FPGA measured, post-route or
    silicon measured; do not mix projections with measurements.

We should retain the versioned specifications and decision history in the
public repository even when an experiment is rejected.

Redwood also suggests a useful partition: keep host/control complexity in
software and a replaceable front end, while the timing-critical pin engine stays
small, local and deterministic. Hardware features are justified only when they
remove a measured software bottleneck across the workload set.

## Workload plan

Search workloads influence the architecture. Held-out workloads evaluate
whether it generalized without RTL or ISA changes.

| Capability | Search workloads | Held-out evaluation |
|---|---|---|
| Asynchronous serial | UART TX/RX | MIDI-style serial or autobaud experiment |
| Clocked serial | SPI controller/target, modes 0–3 | JTAG |
| Open-drain and turnaround | I2C controller/target, clock stretching | 1-Wire |
| Precisely timed output | UART and SPI clocks | WS2812 |
| Bidirectional direction changes | I2C | SWD or PS/2 |

The ISA should be frozen before implementing the held-out programs. Success
without RTL changes is direct evidence that the silicon is a general-purpose
protocol emulator.

## Architecture experiments

Each experiment should report program size, cycles per transferred bit,
maximum sustainable pin rate, timing jitter, mapped area, routed frequency and
memory demand.

- Cycle-executed PIO instructions versus deadline/event instructions.
- 16-, 24- and 32-bit instruction formats.
- Delay field versus explicit delay instruction.
- Side-set field versus atomic general pin-mask operation.
- Hardware shift register versus software shifts.
- Hardware loop counter versus branch-only loops.
- One engine versus two independent engines.
- Shared versus per-engine FIFOs.
- Register-based versus IHP SRAM instruction memory.
- Pure emulation versus integrated timestamped edge capture.

## Verification plan

- One cycle-accurate reference model independent of the RTL implementation.
- A shared ISA description used to generate or validate assembler encodings,
  disassembly and documentation.
- Differential, cycle-by-cycle comparison of PC, pin values, output enables,
  FIFO state and captured timestamps.
- Directed UART, SPI and I2C tests against independent bus models.
- Random instruction programs, pin transitions and FIFO backpressure.
- Formal properties for reset safety, PC bounds, FIFO integrity, pin ownership,
  output-enable behavior and bounded progress.
- Explicit tests for incomplete program loads, reload after reset, execution
  during host access and malformed programs.
- Gate-level execution of the same protocol suites.
- FPGA testing if a suitable board is available.
- Passing IHP synthesis, place-and-route, timing and Tiny Tapeout precheck.

## Engineering advice

- Do not edit `src/config.json` merely to make a failing flow pass. First find
  the design or physical cause and change documented configuration values only
  when justified by the IHP flow.
- Run an initial 8x4 GDS early, even while the core is tiny, to validate the
  current template and CI environment.
- Treat 60 MHz as a possible board clock, not a guaranteed design requirement.
- Budget for clock-tree, reset, routing and SRAM-macro overhead rather than
  assuming the full rough logic-cell estimate is usable.
- Define electrical behavior for open-drain buses and document required Pmods.
- Keep host loading separate from protocol pins where possible so loading and
  observation remain understandable on the demo board.
- Ensure output enables are safe during reset, loading, halt and malformed
  execution.
- Prefer one thoroughly verified engine over several incomplete cores.
- Keep low-speed USB and 10 Mbit Ethernet as stretch goals until the baseline
  architecture, toolchain and GDS are stable.
- Join the Tiny Tapeout competition channel and use the official sign-up form
  to receive deadline or template updates.

## Submission checklist

- [x] Clone the current IHP Verilog template `main` branch.
- [x] Set `info.yaml` allocation to `8x4`.
- [x] Preserve the protected Tiny Tapeout section of `src/config.json` (only documented top-section slew/exclusion keys added).
- [x] Establish a reset-safe, reloadable minimal execution prototype.
- [x] Establish cocotb 2.0 verification under supported Python 3.13.
- [x] Establish an executable architecture model and search/held-out workflow.
- [x] Create a public project repository and CI history (`https://github.com/kashif/jane-street-protocol-emulator`).
- [x] Run IHP synthesis, GDS and precheck (`runs/repair16`: 0 DRC/LVS/slew/cap, 10/10 prechecks; CI `gds` running on `c61a30b`).
- [x] Define the initial workload corpus and quantitative scoring model.
- [x] Implement independent cycle-accurate architectural models.
- [x] Complete the first model-only PIO-like versus timed-event comparison.
- [x] Differentially verify provisional PIO RTL against the model workloads.
- [x] Implement and physically measure the selected complete candidate (4-tile elastic-bank v2 cluster).
- [x] Freeze the ISA and host-loading interface.
- [x] Implement assembler/compiler and disassembler.
- [x] Demonstrate UART, SPI and I2C programs.
- [x] Freeze RTL/ISA before held-out protocol evaluation.
- [x] Demonstrate held-out protocols without RTL changes (**ARM SWD**, **CAN 2.0A**, **PS/2 RX** in RTL + GL; **1-Wire**, **JTAG `IDCODE`** in cycle model).
- [x] Add formal properties, randomized tests and gate-level simulation.
- [x] Complete architecture, ISA, verification and AI-usage write-ups (`README.md`, `docs/info.md`, `docs/verification.md`).
- [x] Produce a final passing GDS and Tiny Tapeout precheck (`runs/repair16`).
- [ ] Submit by January 18, 2027 (11:59 PM AoE) via the Jane Street submission form.

## Proposed schedule

| Date | Milestone |
|---|---|
| Nov 29–Dec 5 | Requirements, workload corpus, executable model and baseline IHP GDS |
| Dec 6–Dec 18 | Architecture experiments and mapped comparisons |
| Dec 19–Dec 22 | Select architecture and freeze the first complete ISA |
| Dec 23–Jan 3 | RTL, assembler, loader, UART/SPI/I2C and continuous GDS runs |
| Jan 4–Jan 10 | Held-out protocols, formal/random verification and gate-level tests |
| Jan 11–Jan 15 | Physical closure, precheck and documentation |
| Jan 16–Jan 17 | Submission buffer and final reproducibility audit |
| Jan 18 | Submission deadline |
