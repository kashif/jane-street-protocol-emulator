# Experiment 0014: Frostbite-inspired multi-tile v2 architecture

## Status

Proposed (v1 hardening, formal k-induction proofs, and differential fuzzing completed first).

## Design question

Our hardened v1 single-engine build (`TIMED_PINS=1 TIMED_PAIR=1 SYMBOL_TX=1`) closes timing at 50 MHz with `+5.906 ns` worst-corner setup slack and uses only **14.12% standard-cell utilization** on the `8x4` CMOS5L allocation (post-route measured in [experiment 0013](0013-programmable-symbol-stream.md)).

Can a decentralized **2-tile pin-owned protocol engine (`v2`)** with an orthogonal ISA—adding conditional branching, a per-engine clock divider, MSB/LSB + open-drain shifting, deeper local FIFOs, and larger instruction/data storage—stay below **55% post-route utilization at 50 MHz** while enabling:
1. True concurrent protocols (e.g., simultaneous full-duplex UART TX + RX at 115200 baud);
2. Reusable FIFO-driven multi-byte UART, SPI full-duplex, and I2C read/write programs (zero unrolled literal payload instructions); and
3. Held-out reactive protocols that require conditional control flow (**SWD** turnaround + `WAIT`/`FAULT` retry, and **CAN** bit-stuffing / arbitration) without RTL changes?

## Hypothesis and acceptance threshold

**Hypothesis:** Moving from one 64-word sequential engine with `OP_NOP`-overloaded extensions to **two disjoint pin-owned tiles** with conditional jumps, a 12-bit clock prescaler, and configurable shift modes will:
- Cut reusable multi-byte I2C/SPI/UART program size by **>= 2x** while handling arbitrary-length FIFO streams instead of single hardcoded bytes;
- Enable real-world baud rates (`9600` / `115200` baud UART, `100` / `400` kHz I2C) at 50 MHz without multi-instruction delay loops;
- Keep post-route CMOS5L `8x4` utilization under **55%** and preserve **50 MHz** positive setup/hold slack with zero DRC/LVS/precheck errors.

**Unacceptable regressions:**
- Any violation of formal reset/output-enable/pin-ownership safety invariants (proven via Yosys SAT k-induction);
- Any timing regression below 50 MHz post-route STA;
- Any loss of passing status on the existing 1-Wire, JTAG, WS2812B, PS/2 RX, USB LS TX, and 10BASE-T Ethernet workloads.

## Software-first evidence

### Key v1 bottlenecks observed in software
- **Unrolled payload bytes:** In `software/examples.py`, `spi_mode0_tx` (19 words) and `i2c_write` (54 words) compile constant bytes into literal instructions because v1 `OP_SHIFT_OUT` is LSB-only and forces push-pull (`pin_oe <= 1`).
- **Missing conditional branches:** v1 records `wait_timeout` and `sample_data` for the host, but programs cannot branch on pin state, timeout, FIFO status, or shift bits—blocking I2C NACK abort, I2C/SPI target mode, 1-Wire presence detection, and SWD `WAIT`/`FAULT` retry.
- **No clock prescaler:** v1 `uart_rx` only supports `bit_cycles` in `2..11` (4.5–25 Mbaud at 50 MHz); 115200 baud requires 434 clocks/bit.
- **Single-engine serialization:** Simultaneous UART TX + RX or protocol emulation + live capture cannot run concurrently.

### Proposed v2 architectural changes
1. **Two pin-owned tiles (`E0`, `E1`):**
   - Each tile has an explicit `owner_mask[7:0]` configured by the host before `START`.
   - Hardware enforces disjoint ownership (`(owner_mask[0] & owner_mask[1]) == 0` required to arm both tiles; `uio_oe` / `uio_out` of each pin is driven exclusively by its owner tile).
   - Each tile has its own local program store (`128`–`256` words, or shared/banked IHP CMOS5L SRAM macro evaluated against register arrays), local `16`-byte TX/RX FIFOs, local shift register, loop counter, and `12`-bit clock divider (`1..4096` system clocks per tick).
2. **Clean orthogonal ISA (retiring `0xE2..0xEF` NOP overloading):**
   - **Conditional branch (`JMP_COND`):** Branch on `pin_match`, `wait_timeout`, `tx_empty`, `rx_full`, or `shift_lsb`/`shift_msb`.
   - **Configurable shift (`SHIFT_CFG`):** Select MSB-first vs. LSB-first, push-pull (`pin_out`) vs. open-drain (`pin_oe <= ~bit`), and optional side-set clock pin toggle during `SHIFT_OUT`/`SHIFT_IN`.
   - **Clock divider (`SET_DIV`):** Per-tile prescaler for standard baud/bus rates with single-cycle precision preserved when `div == 0`.
   - **First-class `HOLD_PAIR` and `SYMBOL_STREAM`:** Dedicated opcodes decoded natively by one canonical model and symbolic assembler/disassembler.
3. **Host interface improvements (RP2350 demo-board ergonomics):**
   - Evaluate switching `host_spi` to **MSB-first Mode 0** (native RP2350 PL022 hardware SPI without bit-reversal) plus a compact 16-bit TX streaming frame format to raise host-to-FIFO throughput.
   - Retain transactional `LOAD_BEGIN` / `PROGRAM` / `LOAD_COMMIT`, `STOP`, `FIFO_CLEAR`, and per-pin `SYNC_BYPASS` (reset default: 2-FF synchronized).
4. **Symbolic assembler & Pareto scorecard:**
   - Replace manual `len(program)` jump arithmetic with a label-resolving assembler/disassembler generated from a single ISA table.
   - Replace legacy `baseline-000` evaluation in `architecture/evaluate.py` with a unified Pareto scorecard comparing v1 vs. v2 across code size, max bit rate, FIFO throughput, area, and held-out pass rate.

### Predicted workload impact (modeled / projected, not yet measured)
- **FIFO-fed UART TX + RX (simultaneous, 115200 baud):** ~12 words (E0) + ~14 words (E1) using `SET_DIV` — currently impossible concurrently on v1.
- **FIFO-fed SPI full-duplex (Modes 0–3, multi-byte):** ~10 words vs. 19 words single-byte TX-only in v1.
- **FIFO-fed I2C multi-byte write/read with NACK abort:** ~20 words vs. 54 words single-byte constant write in v1.
- **Reserved held-out workloads (frozen ISA before coding):**
  1. **SWD** (bidirectional turnaround + conditional `OK`/`WAIT`/`FAULT` response handling).
  2. **CAN 2.0A** (5-bit NRZ bit-stuffing / destuffing + arbitration loss detection).

## Executable contract

- **Model version:** `v2-multi-tile` (to be built as a single unified reference model before RTL).
- **Safety and progress invariants (to be formally proven with Yosys SAT k-induction):**
  1. Disjoint pin ownership: no pin can ever be driven simultaneously by both tiles.
  2. Reset/halt/load safety: any inactive, halted, or loading tile drives `0` on all owned `uio_oe` bits.
  3. Loader integrity: a tile cannot run without a committed valid load and valid length bounds.
  4. FIFO bounds: every tile's TX/RX count stays strictly within `[0, FIFO_DEPTH]`.
  5. Differential fuzzing: >= 100 random dual-tile programs + random `uio_in` + random FIFO traffic matched cycle-by-cycle against RTL.

## Implementation evidence

Pending model sign-off. Baseline measurements from hardened v1 (`post-route` from [experiment 0013](0013-programmable-symbol-stream.md) plus v1 formal/fuzz hardening):
- **v1 IHP mapped cell area (post-route baseline, `f887e6a`):** `137,584 µm²` (`14.12%` utilization on `8x4`), `+5.906 ns` setup slack at `50 MHz`, `0` Magic DRC / LVS / precheck errors.
- **v1 verification (RTL measured after hardening):** `56/56` pytest, `7/7` Yosys SAT formal invariants (arbitrary-init reset base case + unbounded 1-step k-induction), `49/49` top-level cocotb tests (with 2-FF `uio_in` synchronizer enabled by default), `6/6` standalone PIO cocotb tests including `40`-trial unified differential fuzzer.

## Comparison

| Metric | Hardened v1 (measured) | Candidate v2 (target / gate) |
|---|---:|---:|
| Engines / concurrency | 1 engine (`RTL measured`) | 2 pin-owned tiles |
| Instruction memory | 64 × 16b (`RTL measured`) | 128–256 words/tile or IHP SRAM |
| FIFO depth | 4 bytes TX / 4 bytes RX (`RTL measured`) | 16 bytes TX / 16 bytes RX per tile |
| Conditional branching | None (`RTL measured`) | Pin, timeout, FIFO, shift-bit |
| Clock prescaler | None, 1–16 cycle delay (`RTL measured`) | 12-bit per-tile divider |
| Post-route utilization (`8x4`) | 14.12% (`post-route`, `f887e6a`) | <= 55% at 50 MHz |
| Formal invariants | 7/7 SAT k-induction (`RTL measured`) | >= 9/9 incl. disjoint pin ownership |

## Decision

Proposed — next step is building the unified `v2` Python cycle model and running the search-workload scorecard (before writing v2 RTL), keeping **SWD** and **CAN 2.0A** strictly reserved until the v2 ISA is frozen.

## Reproduction

Run the hardened v1 baseline verification suite:

```sh
PATH="$PWD/.venv/bin:$PATH" make test
```
