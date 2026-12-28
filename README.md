![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg)

# Programmable Protocol Emulator

This is my submission for the [Jane Street Tiny Tapeout Protocol Emulator ASIC Competition](https://tinytapeout.com/competitions/jane-street-tt-protocol-emulator/), built for the **IHP SG13CMOS5L `8x4` floorplan at 50 MHz**.

The goal is simple: instead of hardcoding fixed UART, SPI, and I2C peripherals, the chip gives you **four tiny, cycle-deterministic protocol engines** (`T0`–`T3`) that you reprogram over host SPI after fabrication. Each tile gets its own slice of the eight bidirectional pins (`uio[7:0]`), its own 8-byte TX and RX FIFOs, and access to a shared **elastic 192-word instruction pool**.

## Why it ended up this way

The first single-engine design (`archive/v1/`) worked well enough to pass Tiny Tapeout DRC, LVS, and precheck, and it even sent a full minimum-size 10BASE-T Ethernet frame. The catch was obvious once we laid it out: it only used **14.12%** of the `8x4` die, could only run one protocol at a time, and ran out of flexibility whenever a protocol needed conditional branching (like ARM SWD retries or CAN bit-stuffing).

So we rebuilt around the full silicon budget while keeping the core simple and predictable:

- **Four concurrent pin-owned tiles (`T0`–`T3`).** The host assigns each tile a disjoint `owner_mask` on `uio[7:0]`. Hardware rejects overlapping masks and forces every pin high-Z whenever a tile is reset, halted, stopped, or being loaded.
- **Elastic 192-word bank pool (`64 + 32 + 64 + 32`).** Instead of wiring four rigid memories, `T0` and `T2` can borrow neighboring banks at load time. You can run four small protocols at once, two 96-word tiles, one 160-word jumbo tile alongside a 32-word helper (enough for a 248-byte Ethernet frame on `T0` while `T3` stays busy), or pool all 192 words onto `T0`.
- **A clean 16-bit ISA (`0x0`–`0xF`).** It has a 12-bit delay and 12-bit clock prescaler, 16 branch conditions (`JMP_COND`), separate TX/RX shift registers with MSB/LSB order, open-drain mode, atomic side-set clocks, two nested loop counters, two-pin holds, and a symbol streamer for Manchester/NRZ/WS2812B waveforms.
- **1-clock edge timestamping and inter-tile events.** Every `WAIT_MASK` match latches a shared 16-bit cycle counter (20 ns resolution at 50 MHz), and a 4-bit event bus lets one tile trigger another with zero jitter.
- **RP2350-friendly host interface.** Host SPI (`ui_in[2:0]`) is standard MSB-first Mode 0 with 3-stage input sync, transactional program loading, sticky load errors, and default-on 2-FF `uio_in` synchronizers (with per-pin bypass for synchronous loopback).

The first `256w + 16 B FIFO` attempt was too big for comfortable Metal4 routing (`698,676 µm²` before PnR). Right-sizing to `192w + 8 B FIFOs` gave us clean routing, zero DRC errors, and better timing margin than the original single-engine chip.

## Physical signoff (`ihp-sg13cmos5l`, `8x4`)

All numbers below are post-route measurements from LibreLane `3.1.0.dev4` (`runs/repair16`, `1724.16 × 710.64 µm` die, `1,208,170 µm²` core area, `Metal4` max routing layer, 50 MHz target clock, `RUN_POST_GRT_DESIGN_REPAIR: true`, 55% slew repair margin).

| Metric | Earlier baseline (`f887e6a`) | Production (`runs/repair16`) |
|---|---:|---:|
| Verilator lint errors / warnings | 0 / 1 | 0 / 0 |
| Standard-cell utilization | 14.12% | 54.48% (`658,166 µm²`, `39,875` cells) |
| Worst setup slack @ 50 MHz (`slow 1.08V 125°C`) | +5.906 ns | +6.176 ns (~72.3 MHz) |
| Typical setup slack @ 50 MHz (`typ 1.20V 25°C`) | — | +11.155 ns (~113.1 MHz) |
| Worst hold slack (`fast 1.32V -40°C`) | +0.109 ns | +0.108 ns |
| Max slew / Max cap violations | 0 / 0 | 0 / 0 |
| Router DRC / Antenna violations | 0 / 0 | 0 / 0 |
| Magic DRC / Illegal overlaps | 0 / 0 | 0 / 0 |
| Netgen LVS errors | 0 | 0 |

All 10 independent Tiny Tapeout prechecks passed on `runs/repair16`, including the full KLayout `ihp-sg13cmos5l` DRC deck.

## Protocols and held-out tests

The real test of a protocol emulator is whether it handles protocols you did not design it for. After freezing the ISA, we wrote five held-out protocols purely in software with **zero RTL changes**:

| Workload | Size | Status | Notes |
|---|---:|---|---|
| UART 115200 baud full-duplex | 13 + 14 w | RTL + gate-level | Concurrent TX and 2-FF-synced RX on two tiles |
| SPI controller (Modes 0–3) | 16 w | RTL + gate-level | Full-duplex MSB burst, up to 8 B prefilled |
| I2C write | 29 w | RTL + gate-level | Open-drain, clock stretching, conditional NACK STOP |
| WS2812B LED driver | 18 w | RTL + gate-level | FIFO playback via `SYM_STREAM` |
| 10BASE-T Ethernet (50 MHz) | 48 w / 136 w | RTL + gate-level | 64 B minimum frame, or 248 B jumbo via borrowed banks |
| Held-out: ARM SWD 32-bit read | 55 w | RTL + gate-level | Turnaround, `WAIT` retry, `FAULT` abort, parity |
| Held-out: Bosch CAN 2.0A TX | 48 w | RTL + gate-level | Dynamic 5-bit NRZ bit-stuffing, zero bit jitter |
| Held-out: PS/2 keyboard RX | 32 w | RTL + gate-level | On-chip start, odd-parity, and stop validation |
| Held-out: 1-Wire | 27 w | Cycle model | Open-drain reset/presence, 1 B write and read |
| Held-out: JTAG TAP `IDCODE` read | 36 w | Cycle model | IEEE 1149.1 `5×TLR → Shift-DR → Exit1-DR` on bit 32 |

SWD, CAN, and PS/2 are verified on both RTL and the routed CMOS5L gate-level netlist. 1-Wire and JTAG are verified against the cycle-accurate model (`TileMachine`), which matches `tile_engine.v` cycle-for-cycle across randomized fuzzing.

## Verification at a glance

- **Python models, assembler, loader & demo:** 76/76 tests pass in CI (`make architecture-test`), plus 6 optional OR-Tools CP-SAT planner tests locally (82/82 total).
- **Formal safety proofs (Yosys SAT):** All 9 invariant families are proven from arbitrary 0/1 ASIC power-up states using reset base case + unbounded 1-step k-induction ([formal/verify_v2.py](formal/verify_v2.py)). That covers disjoint pin ownership, elastic bank exclusion, high-Z pin release on reset/halt/load, and FIFO/length bounds.
- **RTL & routed gate-level simulation (Icarus Verilog + cocotb):** 18/18 RTL tests pass (including a 30-trial differential fuzzer across all 16 opcodes and conditions), and 17/17 full-chip tests pass on the routed 39,875-cell CMOS5L netlist.

See [docs/verification.md](docs/verification.md) for the full breakdown, rejected design options, and honest limitations (for example, external pull-ups/PHYs are still required for open-drain and differential buses, and the chip has not yet been tested on fabricated silicon).

## Software & quickstart

```sh
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -r test/requirements.txt
PATH="$PWD/.venv/bin:$PATH" make test
PATH="$PWD/.venv/bin:$PATH" make v2-scorecard
```

For an optional **OR-Tools CP-SAT** elastic-bank, pin-owner, and timing optimizer (not required for CI), run `uv pip install --python .venv/bin/python ortools` and check [software/v2_planner.py](software/v2_planner.py). On UART 115200 at 50 MHz, the solver found `div=31, bit_ticks=14` (**0.0064%** error), cutting the baud error by **73×** compared to our initial hand-picked `div=54, bit_ticks=8` (0.47%).

- [docs/info.md](docs/info.md): Tiny Tapeout datasheet (pinout, SPI commands, ISA, responses).
- [docs/verification.md](docs/verification.md): Verification evidence, formal proofs, design decisions, and limits.
- [software/README.md](software/README.md): Assembler, protocol drivers, and held-out programs.
- [software/rp2350_loader.py](software/rp2350_loader.py) & [software/demo_rp2350.py](software/demo_rp2350.py): Host loader and runnable 4-tile demo for the RP2350 demo board.
- [PLAN.md](PLAN.md) & [architecture/experiments/](architecture/experiments/): Engineering log and earlier experiments (`archive/v1/` keeps the original single-engine baseline intact for comparison via `make v1-test`).

## AI-assisted workflow disclosure

AI coding assistants (Codex, Claude, and Antigravity) helped speed up architecture exploration, RTL refactoring, assembler and driver authoring, fuzzing, formal proof scripting, and drafting documentation. Every claim in this repo was checked independently with executable cycle models, Yosys SAT proofs, cocotb RTL and routed gate-level simulations, LibreLane physical signoff, and Tiny Tapeout prechecks.
