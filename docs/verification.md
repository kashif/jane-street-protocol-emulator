# Verification & Design Decisions

This page pulls together the evidence behind **`tt_um_kashif_protocol_emulator`** (IHP SG13CMOS5L `8x4`, 50 MHz). To keep projections separate from measurements, every result is labeled as **`modeled`**, **`RTL measured`**, **`post-route`**, or **`not yet silicon-measured`**.

## 1. Test and signoff summary

| Check | Command / Tool | Result | Label |
|---|---|---|---|
| Models, ISA, assembler, loader & demo | `make architecture-test` | 76/76 pass (82/82 with optional `ortools` planner tests) | `modeled` |
| Formal safety proofs (production) | `python3 formal/verify_v2.py` | 9/9 invariant families proven (Yosys SAT) | `RTL measured` |
| Formal safety proofs (archived baseline) | `python3 formal/verify_invariants.py` | 7/7 invariant families proven | `RTL measured` |
| Production RTL suite + 30-trial fuzzer | `make -C test` | 18/18 pass (Icarus Verilog 13, cocotb) | `RTL measured` |
| Archived PIO fuzzer (40 trials) | `make -C archive/v1/pio` | 6/6 pass | `RTL measured` |
| CMOS5L `8x4` PnR, STA, DRC & LVS | LibreLane `3.1.0.dev4` (`runs/repair16`) | 54.48% util (`658,166 µm²`, `39,875` cells), +6.176 ns setup, +0.108 ns hold, 0 DRC/LVS/slew/cap/antenna/lint | `post-route` |
| Routed gate-level simulation | `make -C test GATES=yes` (`runs/repair16`) | 17/17 full-chip tests pass (standalone `u_solo` fuzzer skipped in GL) | `post-route` |
| Tiny Tapeout precheck | `tt/precheck/precheck.py` + KLayout `ihp-sg13cmos5l.drc` | 10/10 pass (byte-identical to `runs/repair16`) | `post-route` |
| RP2350 MicroPython loopback | Unix MicroPython vs simulated SPI loopback | Pass | `modeled` |
| Demo-board & fabricated silicon test | March 2027 CMOS5L shuttle | Waiting on fabrication and bench hardware | `not yet silicon-measured` |

## 2. Formal safety proofs (`formal/verify_v2.py`)

In real ASICs, flip-flops do not reliably power up at zero. Our Yosys SAT script handles that explicitly:

1. **Reset base case:** Start from any arbitrary 0/1 flip-flop state, assert `rst_n = 0` for one cycle, and verify every invariant holds from then on.
2. **Unbounded 1-step k-induction:** From any state where the invariants hold, prove no sequence of host SPI frames or `uio_in` pin transitions can break them.

The nine proven invariant families cover:

- Pairwise disjoint pin ownership across all 4 tiles (all 6 pairs satisfy `owner_i & owner_j == 0`).
- Elastic bank exclusion across `B0`–`B3` (`T0` never overlaps `T1`/`T2`/`T3`, and `T2` never overlaps `T3`).
- Top-level `uio_oe == 0` whenever all four tiles are inactive.
- Per-tile `pin_oe == 0` whenever a tile is inactive or halted.
- Starting a program load stops that tile, clears `program_ready`, and releases its pins.
- No tile can run without a committed, valid program load.
- `running` and `halted` are mutually exclusive on every tile.
- Declared program lengths stay within elastic bounds (`192 / 32 / 96 / 32`).
- TX and RX FIFO counts stay strictly within `0..8` on every tile.

In the earlier baseline, this exact proof setup caught a real bug where a stray `LOAD_COMMIT` sent during execution cleared `program_ready` without aborting the running engine.

## 3. Held-out protocols (zero RTL changes)

After freezing the ISA, we wrote five held-out protocols purely in software in [software/v2_held_out.py](../software/v2_held_out.py):

| Protocol | Words | Bank fit | What is checked | Label |
|---|---:|---|---|---|
| ARM SWD 32-bit read | 55 | One 64w bank | Turnaround, `WAIT×2 → OK` retry, `FAULT` abort, parity | `RTL measured` + `post-route` |
| Bosch CAN 2.0A TX | 48 | One 64w bank | Dynamic 5-bit NRZ bit-stuffing across `[0x00, 0x00, 0xFF, 0xFF, 0xA5]` | `RTL measured` + `post-route` |
| PS/2 keyboard RX | 32 | One 32w bank | Valid `0x1C`/`0xF0`, bad odd parity, bad stop bit rejected on-chip | `RTL measured` + `post-route` |
| 1-Wire | 27 | One 32w bank | Open-drain reset/presence (present & absent), 1 B write and read | `modeled` |
| JTAG TAP `IDCODE` read | 36 | One 64w bank | 16-state IEEE 1149.1 FSM from `SELECT_IR`, 32-bit TDO capture, `Exit1-DR` on bit 32 | `modeled` |

## 4. Key design decisions and what we rejected

Full experiment notes live in [architecture/experiments/](../architecture/experiments/). Here are the main calls that shaped the final chip:

| Choice | What we picked | What we dropped | Why |
|---|---|---|---|
| Execution model | Cycle-executed PIO-like tiles (`0001`) | Deadline / event queue | Simpler worst-case timing and exact cycle determinism on 130 nm CMOS |
| Instruction width | 16-bit orthogonal ISA (`0x0`–`0xF`) | 24- or 32-bit words | Doubles density per bank without bloating muxes and registers |
| Concurrency | 4 pin-owned tiles (`T0`–`T3`) | Single 64w engine (`archive/v1/`) | Baseline left 86% of the `8x4` die unused (`14.12%`); current chip uses 54.48% and runs 4 protocols at once |
| Program memory | Elastic `192w` FF pool (`64+32+64+32`) | `256w` + `16 B` FIFOs | `256w` synthesized to `698,676 µm²` (57.8% pre-PnR); `192w` + `8 B` FIFOs closed Metal4 with 0 DRC and +6.176 ns slack |
| Host SPI format | MSB-first Mode 0 (`host_spi_msb.v`) | Earlier LSB-first SPI | Matches RP2350 PL022 hardware `machine.SPI` natively |
| Slow-corner slew fix | `RUN_POST_GRT_DESIGN_REPAIR: true`, 55% slew margin | Deprecated OpenLane keys | Cleared 5 slow-corner slew violations to 0 while keeping +6.176 ns setup slack |
| Cell exclusion | `EXTRA_EXCLUDED_CELLS: ["sg13cmos5l_IOPad*"]` | Default cell list | Stopped ABC from choosing a 3.3 V bond-pad cell as an internal high-fanout buffer |

## 5. Optional OR-Tools CP-SAT toolchain (`software/v2_planner.py`)

We also built an optional OR-Tools (`9.15`) solver for the software side (no RTL impact, skipped automatically in CI when `ortools` is not installed):

- **Elastic bank & pin-owner packing:** Confirmed that all four held-out protocols (`CAN 48w + PS/2 32w + SWD 55w + 1-Wire 27w` = 162/192 words) fit simultaneously with disjoint pins, and cleanly flags infeasible requests.
- **Timing optimization @ 50 MHz:** Found `div=31, bit_ticks=14` for UART 115200 (**0.0064%** error vs 0.47% hand-picked), exact **0.0000%** solutions for MIDI (31,250 Hz) and CAN (1 MHz), and `0.79%` for WS2812B (800 kHz).
- **Peephole `DELAY` audit:** Verified all 11 protocol drivers already have 0 foldable consecutive `DELAY` words.

## 6. Known limitations

- **8-byte local FIFOs:** The SPI and WS2812B examples prefill up to 8 bytes before starting and stop on `TX_EMPTY`. Continuous streaming of long payloads would need host pacing or deeper FIFOs in a future revision.
- **External electrical layers:** Open-drain buses (I2C, 1-Wire) need external pull-ups. Differential standards like CAN and 10BASE-T need external transceivers or magnetics.
- **Sticky load errors:** After `b751b73`, a valid `CMD_SET_OWNER` preserves any sticky `load_error` until a fresh `LOAD_BEGIN` clears it.
- **No fabricated silicon yet:** All physical timing and power figures are post-route STA (`ihp-sg13cmos5l`) until the March 2027 shuttle returns.
