# Experiment 0014: Frostbite-inspired 4-tile elastic-bank v2 cluster

## Status

Full CMOS5L `8x4` GDS signoff (**Magic DRC = 0**, **illegal overlaps = 0**, **Netgen LVS = 0**, **detailed-router DRC = 0**, **antenna = 0**, **54.13%** utilization, **+6.016 ns** worst-corner setup slack @ 50 MHz, **+0.107 ns** hold slack) and **9/9 routed-netlist gate-level cocotb tests PASSED** (`v2-gds-signoff`). Remaining signoff item before promoting `src/v2/` to `src/project.v`: set LibreLane 3's `DESIGN_REPAIR_MAX_SLEW_PCT` / `GRT_DESIGN_REPAIR_MAX_SLEW_PCT` to clear the 2 slow-corner max-slew pins on net `_20245_` to `0`, and run independent Tiny Tapeout precheck on the promoted top module (`tt_um_kashif_protocol_emulator`).

## Design question

Hardened v1 (`TIMED_PINS=1 TIMED_PAIR=1 SYMBOL_TX=1`) used only **14.12% standard-cell utilization** on the `8x4` CMOS5L floorplan (`post-route`, [experiment 0013](0013-programmable-symbol-stream.md)), leaving ~86% of the silicon unused while hitting 64-word capacity, single-engine concurrency, and missing conditional-branch limits.

Can a Frostbite-inspired **4-tile elastic-bank cluster (`v2`)**—packing 4 disjoint pin-owned tiles, a right-sized 192-word (`64 + 32 + 64 + 32`) elastic bank pool, 64 bytes of local TX/RX FIFOs (`8 B` TX + `8 B` RX per tile), a 16-bit 1-clock edge timestamping timer, a 4-bit inter-tile event bus, and a clean orthogonal 16-bit ISA—close timing at **50 MHz** on `ihp-sg13cmos5l` `8x4` with clean Metal4 routing while proving post-fabrication generality on two reserved held-out protocols (**ARM SWD** and **Bosch CAN 2.0A**)?

## Architecture overview

1. **Four pin-owned tiles (`T0`–`T3`) + hardware-enforced disjoint pin ownership:**
   - Each tile owns a host-configured 8-bit `owner_mask` (reset: `T0 = 0xFF`, `T1..T3 = 0x00`).
   - `CMD_SET_OWNER` rejects any overlap across the other 3 tiles or modification while running.
   - Top-level outputs are strictly owner-masked (`uio_oe = |(t_oe[i] & owner_mask[i])`).
2. **Right-sized elastic 192-word (`64 + 32 + 64 + 32`) bank pool ([bank_pool.v](../../src/v2/bank_pool.v)):**
   - Initial `256w + 16B FIFO` synthesis measured `698,676 µm²` (57.8% of the `1,208,173 µm²` `8x4` core area); right-sizing to `192w (64+32+64+32)` + `8 B` FIFOs dropped pre-PnR area to `559,601 µm²` (**47.6% pre-PnR / 54.13% post-route**), leaving clean Metal4 routing headroom for 0-DRC closure.
   - Dynamic runtime configurations:
     - **4 concurrent tiles**: `T0 (64w) + T1 (32w) + T2 (64w) + T3 (32w)`,
     - **2 large tiles**: `T0 (96w) + T2 (96w)`,
     - **Jumbo + helper**: `T0 (160w, B0+B1+B2) + T3 (32w, B3)`, or
     - **1 super-tile**: `T0 (192w, B0..B3)`.
3. **Orthogonal 16-bit ISA (`0x0`–`0xF`, zero `OP_NOP` overloading):**
   - `0x3 DELAY`: 12-bit hold (`1..4096` ticks in 1 word).
   - `0x4 JMP_COND`: 16 branch conditions (`ALWAYS`, `PIN_EQ/NE`, `TIMEOUT/NOT_TIMEOUT`, `TX_EMPTY/NOT_EMPTY`, `RX_FULL`, `RX_BIT0/7`, `SAMPLE_NZ/Z`, `EVT_NZ/Z`, `RX_PARITY_ODD`, `OUT_BIT_ONE`).
   - `0x7 FIFO_OP`: 16 sub-ops (`LOAD_TX`, `PUSH_RX`, `CLEAR_FLAGS`, `SET_DIV_LO/HI` 12-bit prescaler, `SET_SHIFT_CFG`, `SET_PIN_MASK`, `MOV_TX_TO_RX`, `CAPTURE_TS_LO/HI`, `SET_EVT`, `CLR_EVT`, `WAIT_EVT`, `MOV_SAMPLE_TO_RX`, `MOV_RX_TO_TX`, `XOR_RX_IMM`).
   - `0x8/0x9 SHIFT_OUT/SHIFT_IN`: separate `tx_shift`/`rx_shift`, configurable MSB/LSB, push-pull or open-drain, plus atomic side-set clock toggle.
   - `0xA/0xB SET_LOOP/LOOP_JNZ`: two nested 8-bit loop counters (`L0`, `L1`).
   - `0xC/0xD/0xE HOLD_PAIR/SYM_CFG/SYM_STREAM`: first-class atomic two-pin holds and two-phase symbol streaming (`INLINE` from `imem` and `TX_BYTE` directly from the TX FIFO).
4. **Shared 16-bit cycle timer + 4-bit inter-tile event bus + MSB-first host SPI:**
   - Every `WAIT_MASK` match automatically latches `cycle_cnt[15:0]` into per-tile `edge_ts[15:0]` (20 ns resolution at 50 MHz).
   - [host_spi_msb.v](../../src/v2/host_spi_msb.v) uses standard MSB-first Mode-0 SPI (native RP2350 PL022 hardware SPI) and 2-FF `uio_in` input synchronizers (default active after reset, per-pin bypass via `CMD_SYNC_BYPASS`).

## Verification evidence

- **Python model & contract suite ([test_v2_model.py](../tests/test_v2_model.py)):** `66/66` passing (`modeled`).
- **Formal safety proofs ([verify_v2.py](../../formal/verify_v2.py)):** `9/9` safety invariant families **PROVEN** via Yosys SAT (`RTL measured`, arbitrary 0/1 ASIC power-up reset base case + unbounded 1-step temporal k-induction):
  - All 6 pairwise disjoint pin-ownership invariants across Tiles 0–3;
  - All 4 elastic bank-exclusion invariants (`T0` vs `T1/T2/T3`, `T2` vs `T3`);
  - Inactive/halted/loading `pin_oe == 0`, unarmed tile cannot run, `running`/`halted` mutual exclusion, length bounds (`192/32/96/32`), and FIFO bounds (`0..8`) across all 4 tiles.
- **RTL cocotb verification ([test_v2.py](../../test/v2/test_v2.py)):** `10/10` passing (`RTL measured`, 5.13 s):
  - `30`-trial randomized differential fuzzer across all 16 opcodes, 16 `JMP_COND`, timestamps, events, and FIFOs matching `TileMachine` cycle-for-cycle;
  - **4 concurrent protocols on 4 tiles simultaneously** (Tile 0 UART TX + Tile 1 2-FF-synced UART RX + Tile 2 full-duplex SPI Mode 0 + Tile 3 FIFO WS2812B LED strip);
  - **Elastic bank pooling**: 136-word 248-byte jumbo 10BASE-T Ethernet frame (`B0+B1+B2`, IEEE 802.3 CRC-32 residue `0xDEBB20E3`) while hardware rejects `T1`/`T2` loads and runs `T3` concurrently on `B3`;
  - **Inter-tile trigger + 1-clock edge timestamping**: exact 12-clock and 27-clock pulse deltas captured with 0-cycle jitter;
  - **Multi-byte I2C** with clock stretching and conditional NACK abort;
  - **[Held-out, 0 RTL changes] ARM SWD 32-bit read ([v2_held_out.py](../../software/v2_held_out.py)):** `55` words (single 64-word bank); passes `OK`, autonomous `WAIT×2 -> OK` retry, and `FAULT` abort;
  - **[Held-out, 0 RTL changes] Bosch CAN 2.0A TX ([v2_held_out.py](../../software/v2_held_out.py)):** `48` words (single 64-word bank); zero-jitter dynamic 5-bit NRZ bit-stuffing across 5 adversarial FIFO bytes (`[0x00, 0x00, 0xFF, 0xFF, 0xA5]`).

- **Routed CMOS5L gate-level cocotb verification ([test_v2.py](../../test/v2/test_v2.py), `GATES=yes`):** `9/9` full-chip protocol tests **PASS** (`post-route` measured, `163.26 s` on the `39,866`-cell `v2-gds-signoff` netlist; standalone single-tile `u_solo` fuzzer skipped in `GATES=yes` mode):
  - `test_v2_four_protocols_concurrently_on_four_tiles` (4 simultaneous protocols: UART TX, 2-FF-synced UART RX, full-duplex SPI, WS2812B);
  - `test_v2_elastic_bank_pooling_jumbo_ethernet_frame` (248-byte Ethernet frame spanning `B0+B1+B2` with concurrent `T3` on `B3`);
  - `test_v2_inter_tile_events_and_edge_timestamps`;
  - `test_v2_i2c_multibyte_stretch_and_nack_abort` (ACK and NACK abort);
  - `test_v2_held_out_swd_read_with_wait_retry_and_fault` (`OK`, `WAIT×2 -> OK`, `FAULT`);
  - `test_v2_held_out_can_dynamic_bit_stuffing`.

## Physical CMOS5L `8x4` measurements (`LibreLane 3.1.0.dev4`, `ihp-sg13cmos5l`)

Using the unmodified `8x4` floorplan (`1724.16 × 710.64 µm`, core area `1,208,170 µm²`, `CLOCK_PERIOD=20 ns`, `PL_TARGET_DENSITY_PCT=60`, `RT_MAX_LAYER=Metal4`) plus `EXTRA_EXCLUDED_CELLS: ["sg13cmos5l_IOPad*"]` (workaround for ABC occasionally selecting a 3.3 V bond-pad cell as a high-fanout core buffer):

| Physical Metric (`post-route` measured) | Hardened v1 (`f887e6a`) | Candidate v2 (`v2-gds-signoff`) |
|---|---:|---:|
| Verilator lint errors / warnings | 0 / 1 | **0 / 0** |
| Pre-PnR CMOS5L mapped cell area | 137,584 µm² | **559,601 µm²** (47.6% pre-PnR) |
| Post-route standard-cell area / count | ~138k µm² / ~6.8k | **654,017 µm² / 39,866 cells** (`4,834` FFs) |
| Post-route standard-cell utilization | 14.12% | **54.13%** |
| Worst setup slack @ 50 MHz (`slow 1.08V 125°C`) | +5.906 ns | **+6.016 ns** (~71.5 MHz worst-corner!) |
| Typical setup slack @ 50 MHz (`typ 1.20V 25°C`) | — | **+11.145 ns** (~112.9 MHz typical) |
| Worst hold slack (`fast 1.32V -40°C`) | +0.109 ns | **+0.107 ns** (0 hold violations) |
| Detailed-router DRC violations | 0 | **0** |
| OpenROAD antenna violations | 0 | **0** (51 diodes inserted) |
| Power-grid violations | 0 | **0** |
| Magic DRC / illegal overlaps | 0 / 0 | **0 / 0** |
| Netgen LVS errors | 0 | **0** |
| Max cap violations | 0 | **0** |
| Max slew violations (`slow 1.08V 125°C`) | 0 | 2 (1 net `_20245_` at 3.12 vs 2.51 ns; clear via LibreLane 3 `DESIGN_REPAIR_MAX_SLEW_PCT` / `GRT_DESIGN_REPAIR_MAX_SLEW_PCT` on promoted build) |

## Workload scorecard (`python -m architecture.v2_scorecard`)

| Workload | Hardened v1 | Candidate v2 | Label |
|---|---:|---:|---|
| UART 115200 baud full-duplex @ 50 MHz | Unsupported (TX only, >=3.1 Mbaud) | **13 + 14 words** (concurrent TX+RX) | `modeled` / `RTL measured` |
| SPI controller (Modes 0–3, full-duplex) | 20 words (1 literal byte TX) | **16 words** (arbitrary FIFO burst) | `RTL measured` |
| I2C write (clock stretch + NACK abort) | 52 words (1 literal byte, no NACK) | **29 words** (multi-byte FIFO + NACK STOP) | `RTL measured` |
| WS2812B LED strip (50 MHz) | 24 words (1 static pixel) | **18 words** (unlimited FIFO strip) | `RTL measured` |
| 10BASE-T Ethernet (50 MHz) | 51 words (64B min only) | **48 words** min / **136 words** 248B jumbo | `RTL measured` |
| [Held-out] ARM SWD 32-bit read + WAIT retry | Unsupported | **55 words** (0 RTL changes) | `RTL measured` |
| [Held-out] CAN 2.0A dynamic 5-bit stuffing | Unsupported | **48 words** (0 RTL changes) | `RTL measured` |

## Decision & next gate

**Accepted on all architectural, formal, RTL, GDS, Magic DRC, Netgen LVS, and routed-netlist gate-level gates:** `v2` uses **3.8× more of the `8x4` silicon cleanly (54.13% vs 14.12%)**, is **faster at worst-corner STA (+6.016 ns vs +5.906 ns @ 50 MHz)**, passes **Magic DRC = 0 / Netgen LVS = 0**, and passes **9/9 routed-netlist gate-level tests** (4 concurrent protocols, 248 B jumbo Ethernet, timestamps, I2C stretch/NACK, held-out SWD, held-out CAN).

Next gate: promote `src/v2/` to the production `src/` submission (`tt_um_kashif_protocol_emulator`), add LibreLane 3 `DESIGN_REPAIR_MAX_SLEW_PCT: 35` / `GRT_DESIGN_REPAIR_MAX_SLEW_PCT: 35` + `EXTRA_EXCLUDED_CELLS: ["sg13cmos5l_IOPad*"]` in `src/config.json` to clear the 2 slow-corner max-slew pins to `0`, and run final GDS + independent Tiny Tapeout precheck + GL test.

## Reproduction

```sh
PATH="$PWD/.venv/bin:$PATH" make v2-scorecard
PATH="$PWD/.venv/bin:$PATH" make v2-test
```
