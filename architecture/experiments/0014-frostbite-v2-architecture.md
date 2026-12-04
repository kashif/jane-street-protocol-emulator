# Experiment 0014: Frostbite-inspired 4-tile elastic-bank v2 cluster

## Status

Verified in RTL, formal k-induction, and held-out protocol evaluation; ready for CMOS5L `8x4` physical hardening (LibreLane PnR + precheck).

## Design question

Hardened v1 (`TIMED_PINS=1 TIMED_PAIR=1 SYMBOL_TX=1`) uses only **14.12% standard-cell utilization** on the `8x4` CMOS5L allocation (`post-route`, [experiment 0013](0013-programmable-symbol-stream.md)), leaving ~86% of the die unused while hitting 64-word memory, single-engine concurrency, and missing conditional-branch limits.

Can a Frostbite-inspired **4-tile elastic-bank cluster (`v2`)**—using the available `8x4` area to pack 4 disjoint pin-owned tiles, a 4×64-word (256-word) elastic bank pool, 128 bytes of local TX/RX FIFOs, a 16-bit 1-clock edge timestamping timer, a 4-bit inter-tile event bus, and a clean orthogonal 16-bit ISA—achieve:
1. Simultaneous execution of **four independent protocols** on one Tiny Tapeout chip;
2. Elastic bank borrowing up to **256 words on Tile 0** (e.g., 248-byte jumbo 10BASE-T Ethernet frames) with zero multi-port storage overhead;
3. Reusable FIFO-driven drivers for UART (115200 baud full-duplex), SPI full-duplex (Modes 0–3), I2C (multi-byte stretching + conditional NACK abort), and unlimited WS2812B LED strips; and
4. Passing evaluation on two **reserved held-out reactive protocols** (**ARM SWD** with autonomous `WAIT` retry/FAULT, and **Bosch CAN 2.0A** zero-jitter dynamic 5-bit NRZ bit-stuffing) with **zero RTL changes after ISA freeze**?

## Architecture overview

1. **Four pin-owned tiles (`T0`–`T3`) + hardware-enforced disjoint pin ownership:**
   - Each tile has an 8-bit `owner_mask` (reset: `T0 = 0xFF`, `T1..T3 = 0x00`).
   - `CMD_SET_OWNER` rejects any overlap across the other 3 tiles or modification while running.
   - Top-level outputs are strictly owner-masked (`uio_oe = |(t_oe[i] & owner_mask[i])`).
2. **Elastic 4 × 64-word (256-word) bank pool ([bank_pool.v](../../src/v2/bank_pool.v)):**
   - Uses only 64:1 muxes per bank (same 4,096 instruction FFs as 2 × 128w, half the mux depth!).
   - Configurations supported dynamically at runtime:
     - **4 × 64 words** (`T0, T1, T2, T3` all concurrent),
     - **2 × 128 words** (`T0` borrows `B1`; `T2` borrows `B3`),
     - **1 × 192 words + 1 × 64 words** (`T0` borrows `B1+B2`; `T3` runs on `B3`), or
     - **1 × 256 words** (`T0` super-tile spanning `B0..B3`).
   - Hardware loader enforces bank exclusion so no two active/armed tiles can ever touch the same bank.
3. **Orthogonal 16-bit ISA (`0x0`–`0xF`, zero `OP_NOP` overloading):**
   - `0x3 DELAY`: 12-bit hold (`1..4096` ticks in 1 word).
   - `0x4 JMP_COND`: 16 branch conditions (`ALWAYS`, `PIN_EQ/NE`, `TIMEOUT/NOT_TIMEOUT`, `TX_EMPTY/NOT_EMPTY`, `RX_FULL`, `RX_BIT0/7`, `SAMPLE_NZ/Z`, `EVT_NZ/Z`, `RX_PARITY_ODD`, `OUT_BIT_ONE`).
   - `0x7 FIFO_OP`: 16 sub-ops (`LOAD_TX`, `PUSH_RX`, `CLEAR_FLAGS`, `SET_DIV_LO/HI` 12-bit prescaler, `SET_SHIFT_CFG`, `SET_PIN_MASK`, `MOV_TX_TO_RX`, `CAPTURE_TS_LO/HI`, `SET_EVT`, `CLR_EVT`, `WAIT_EVT`, `MOV_SAMPLE_TO_RX`, `MOV_RX_TO_TX`, `XOR_RX_IMM`).
   - `0x8/0x9 SHIFT_OUT/SHIFT_IN`: separate `tx_shift`/`rx_shift`, configurable MSB/LSB, push-pull or open-drain, plus atomic side-set clock toggle.
   - `0xA/0xB SET_LOOP/LOOP_JNZ`: two nested 8-bit loop counters (`L0`, `L1`).
   - `0xC/0xD/0xE HOLD_PAIR/SYM_CFG/SYM_STREAM`: first-class atomic two-pin holds and two-phase symbol streaming (both `INLINE` from `imem` and `TX_BYTE` directly from the TX FIFO).
4. **Shared 16-bit cycle timer + 4-bit inter-tile event bus:**
   - Every `WAIT_MASK` match automatically latches `cycle_cnt[15:0]` into per-tile `edge_ts[15:0]` (20 ns resolution at 50 MHz).
   - `SET_EVT` / `CLR_EVT` / `WAIT_EVT` let tiles synchronize and trigger one another with single-cycle determinism.
5. **RP2350-friendly MSB-first Mode-0 host SPI + 2-FF `uio_in` synchronizers:**
   - [host_spi_msb.v](../../src/v2/host_spi_msb.v) matches native RP2350 PL022 hardware SPI (no bit-reversal needed).
   - All 8 `uio_in` pins are 2-FF synchronized by default after reset, with per-pin `CMD_SYNC_BYPASS`.

## Verification evidence

- **Python model & contract suite ([test_v2_model.py](../tests/test_v2_model.py)):** `66/66` passing (`modeled`).
- **Formal safety proofs ([verify_v2.py](../../formal/verify_v2.py)):** `9/9` safety invariant families **PROVEN** via Yosys SAT (`RTL measured`, arbitrary 0/1 ASIC power-up reset base case + unbounded 1-step temporal k-induction):
  - All 6 pairwise disjoint pin-ownership invariants across Tiles 0–3;
  - All 4 elastic bank-exclusion invariants (`T0` vs `T1/T2/T3`, `T2` vs `T3`);
  - Inactive/halted/loading `pin_oe == 0`, unarmed tile cannot run, `running`/`halted` mutual exclusion, length bounds (`256/64/128/64`), and FIFO bounds (`0..16`) across all 4 tiles.
- **RTL cocotb verification ([test_v2.py](../../test/v2/test_v2.py)):** `10/10` passing (`RTL measured`, 5.14 s):
  - `30`-trial randomized differential fuzzer across all 16 opcodes, 16 `JMP_COND`, timestamps, events, and FIFOs matching `TileMachine` cycle-for-cycle;
  - **4 concurrent protocols on 4 tiles simultaneously** (Tile 0 UART TX + Tile 1 2-FF-synced UART RX + Tile 2 full-duplex SPI Mode 0 + Tile 3 FIFO WS2812B LED strip);
  - **Elastic bank pooling**: 136-word 248-byte jumbo 10BASE-T Ethernet frame (`B0+B1+B2`, IEEE 802.3 CRC-32 residue `0xDEBB20E3`) while hardware rejects `T1`/`T2` loads and runs `T3` concurrently on `B3`;
  - **Inter-tile trigger + 1-clock edge timestamping**: exact 12-clock and 27-clock pulse deltas captured with 0-cycle jitter;
  - **Multi-byte I2C** with clock stretching and conditional NACK abort;
  - **[Held-out, 0 RTL changes] ARM SWD 32-bit read ([v2_held_out.py](../../software/v2_held_out.py)):** `55` words (single 64-word bank); passes `OK`, autonomous `WAIT×2 -> OK` retry, and `FAULT` abort against an independent SWD target BFM;
  - **[Held-out, 0 RTL changes] Bosch CAN 2.0A TX ([v2_held_out.py](../../software/v2_held_out.py)):** `48` words (single 64-word bank); zero-jitter dynamic 5-bit NRZ bit-stuffing across 5 adversarial FIFO bytes (`[0x00, 0x00, 0xFF, 0xFF, 0xA5]`) decoded by an independent CAN receiver.

## Synthesis & area comparison (`Yosys 0.66`, `synth -flatten`)

| Configuration | Generic cells (`RTL measured`) | Flip-flops (`RTL measured`) | Memory FFs | Projected `8x4` CMOS5L util. |
|---|---:|---:|---:|---:|
| Hardened v1 (1 tile, 64w, 4B FIFOs) | 5,454 | 1,397 | 1,088 | **14.12%** (`post-route` measured) |
| v2 4-tile elastic cluster (`FIFO_BITS=3`, 64B FIFOs) | 24,867 | 5,858 | 4,608 | ~60–64% (`projected`) |
| v2 4-tile elastic cluster (`FIFO_BITS=4`, 128B FIFOs) | 26,726 | 6,394 | 5,120 | ~65–69% (`projected`) |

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

All architecture, formal, fuzzing, concurrency, and held-out generalization gates are **PASSED**. Next step is running CMOS5L `8x4` LibreLane place-and-route and Tiny Tapeout precheck on `src/v2/` (tuning `FIFO_BITS=4` vs `FIFO_BITS=3` or `PL_TARGET_DENSITY_PCT` based on real Metal4 routing congestion and 50 MHz STA slack), then promoting `src/v2/` to `src/project.v` once physical closure passes.

## Reproduction

```sh
PATH="$PWD/.venv/bin:$PATH" make v2-scorecard
PATH="$PWD/.venv/bin:$PATH" make v2-test
```
