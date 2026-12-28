# Verification & Architecture Decision Summary

This document consolidates the verification evidence, measurement labels, rejected alternatives, and known limits for **`tt_um_kashif_protocol_emulator`** (4-tile elastic-bank protocol emulator, IHP SG13CMOS5L `8x4`).

Every metric below is explicitly labeled as **`modeled`**, **`RTL measured`**, **`post-route`**, or **`not yet silicon-measured`** so projections are never mixed with measurements.

---

## 1. Evidence Summary

| Layer | Suite / Tool | Result | Label |
|---|---|---|---|
| Python models, ISA, assembler, RP2350 loader & demo | `python3 -m pytest -q architecture/tests software/tests` | **76/76 PASS** (incl. 1-Wire & JTAG held-out models + `demo_rp2350.py`) | `modeled` |
| Formal safety proofs (v2 production) | `python3 formal/verify_v2.py` (Yosys SAT) | **9/9 invariant families PROVEN** (arbitrary 0/1 power-up reset + unbounded 1-step k-induction) | `RTL measured` |
| Formal safety proofs (v1 archived baseline) | `python3 formal/verify_invariants.py` (Yosys SAT) | **7/7 invariant families PROVEN** | `RTL measured` |
| Production RTL cocotb + 30-trial differential fuzzer | `make -C test` (Icarus Verilog 13, cocotb) | **18/18 PASS** | `RTL measured` |
| Archived v1 PIO differential fuzzer (40 trials) | `make -C test/pio` | **6/6 PASS** | `RTL measured` |
| Physical CMOS5L `8x4` PnR, STA, DRC & LVS | LibreLane `3.1.0.dev4` (`runs/repair16`) | **54.48%** util (`658,166 µm²`, `39,875` cells), **+6.176 ns** slow setup, **+0.108 ns** fast hold, **0** DRC/LVS/slew/cap/antenna/lint | `post-route` |
| Routed CMOS5L gate-level cocotb | `make -C test GATES=yes` (`runs/repair16` netlist) | **17/17 full-chip tests PASS** (standalone `u_solo` fuzzer skipped in `GATES=yes`) | `post-route` |
| Independent Tiny Tapeout precheck | `tt/precheck/precheck.py` + full KLayout `ihp-sg13cmos5l.drc` | **10/10 PASS** (GDS/LEF/netlist byte-identical to `runs/repair16`) | `post-route` |
| RP2350 MicroPython loopback | Unix MicroPython vs simulated SPI loopback | **PASS** | `modeled` |
| Physical RP2350 demo-board bring-up & shuttle silicon | March 2027 CMOS5L shuttle | Pending fabrication / bench test | `not yet silicon-measured` |

---

## 2. Formally Proven Safety Invariants (`formal/verify_v2.py`)

Both checks run with **no zero-init assumption** on flip-flops:
1. **Reset base case:** Starting from any arbitrary 0/1 ASIC power-up state, asserting `rst_n=0` for 1 clock establishes every invariant.
2. **Unbounded 1-step k-induction:** From any state satisfying the invariants, no sequence of SPI or `uio_in` inputs can ever violate them.

Proven families:
1. Pairwise disjoint pin ownership across all 4 tiles (all 6 pairs: `owner_i & owner_j == 0`).
2. Elastic bank exclusion across `B0..B3` (`T0` vs `T1/T2/T3`, `T2` vs `T3`).
3. Top-level `uio_oe == 0` whenever all 4 tiles are inactive.
4. Per-tile `pin_oe == 0` whenever inactive or halted.
5. Active program load stops that tile, disarms `program_ready`, and releases its pins.
6. No tile can execute without a committed valid load.
7. `running` and `halted` are strictly mutually exclusive across all 4 tiles.
8. Declared program length stays within elastic bounds (`192 / 32 / 96 / 32`).
9. TX and RX FIFO counts remain strictly within `0..8` across all 4 tiles.

---

## 3. Held-Out Generalization Proof (Zero RTL Changes)

All five protocols below were implemented **solely in software** against the frozen v2 ISA ([`software/v2_held_out.py`](../software/v2_held_out.py)):

| Held-Out Protocol | Words | Bank Fit | Verification | Label |
|---|---:|---|---|---|
| **ARM SWD 32-bit read** (turnaround, `WAIT` retry, `FAULT`, parity) | `55` | Single `64w` bank | `OK`, `WAIT×2→OK`, `FAULT` | `RTL measured` + `post-route` |
| **Bosch CAN 2.0A TX** (zero-jitter dynamic 5-bit NRZ stuffing) | `48` | Single `64w` bank | 5 adversarial bytes (`[0x00, 0x00, 0xFF, 0xFF, 0xA5]`) | `RTL measured` + `post-route` |
| **PS/2 keyboard RX** (on-chip start, odd-parity, stop reject) | `32` | Single `32w` bank | Valid `0x1C`/`0xF0`, bad parity, bad stop | `RTL measured` + `post-route` |
| **1-Wire** (open-drain reset/presence, 1 B write, 1 B read) | `27` | Single `32w` bank | Present & absent target, open-drain check | `modeled` |
| **IEEE 1149.1 JTAG TAP `IDCODE` read** (5×TLR → 32-bit TDO → Exit1-DR) | `36` | Single `64w` bank | Full 16-state TAP FSM starting from `SELECT_IR` | `modeled` |

---

## 4. Key Architecture Decisions & Rejected Alternatives

Summarized from [`architecture/experiments/`](../architecture/experiments/):

| Decision | Chosen | Rejected Alternative | Measured Reason |
|---|---|---|---|
| Execution model | Cycle-executed PIO-like tiles (`0001`) | Deadline/event queue | Better determinism and simpler worst-case timing closure on 130 nm CMOS |
| Instruction width | 16-bit orthogonal ISA (`0x0`–`0xF`) | 24/32-bit words | Fits more instructions per bank without doubling register/mux area |
| Concurrency | 4 pin-owned tiles (`T0`–`T3`) | Single 64w engine (`v1`) | `v1` used only **14.12%** of the `8x4` die (`0013`); `v2` uses **54.48%** and runs 4 protocols simultaneously |
| Program storage | Elastic `192w` FF pool (`64+32+64+32`) | Fixed `256w` + `16 B` FIFOs | `256w` synthesis was `698,676 µm²` (57.8% pre-PnR); right-sizing to `192w` + `8 B` FIFOs closed Metal4 with **0 DRC** and **+6.176 ns** slack |
| Host SPI order | Standard MSB-first Mode 0 (`host_spi_msb.v`) | `v1` LSB-first SPI | Matches RP2350 PL022 hardware `machine.SPI` natively |
| Slow-corner slew closure | `RUN_POST_GRT_DESIGN_REPAIR: true`, `55%` slew margin | Legacy deprecated OpenLane keys | Cleared 5 slow-corner slew violations to **0** while improving setup slack to **+6.176 ns** |
| Core cell exclusion | `EXTRA_EXCLUDED_CELLS: ["sg13cmos5l_IOPad*"]` | Default cell list | Prevented ABC from mapping a high-fanout internal buffer to a 3.3 V bond-pad cell |

---

## 5. Known Limitations (Honest Scope)

- **8-byte local FIFO depth:** SPI and WS2812B drivers demonstrated here prefill up to 8 bytes before starting and finish on `TX_EMPTY`. Higher-rate continuous streaming would require host pacing or deeper FIFOs/DMA in a future revision.
- **External physical layers required:** Open-drain buses (I2C, 1-Wire) need external pull-ups; CAN and 10BASE-T require external transceivers/magnetics.
- **Sticky loader errors:** After `b751b73`, a successful `CMD_SET_OWNER` preserves any sticky `load_error` until a fresh valid `LOAD_BEGIN` clears it.
- **Silicon not yet fabricated:** All timing and electrical numbers are post-route STA (`ihp-sg13cmos5l`) until the March 2027 shuttle returns.
