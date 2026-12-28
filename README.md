![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg)

# Programmable Protocol Emulator (4-Tile Elastic-Bank ASIC)

Submission for the [Jane Street Tiny Tapeout Protocol Emulator ASIC Competition](https://tinytapeout.com/competitions/jane-street-tt-protocol-emulator/) targeting the **IHP SG13CMOS5L `8x4` floorplan (`50 MHz`)**.

Rather than implementing fixed single-purpose peripherals, `tt_um_kashif_protocol_emulator` packs **four independent, pin-owned, cycle-deterministic protocol tiles (`T0`–`T3`)** sharing an **elastic `192`-word (`64 + 32 + 64 + 32`) instruction bank pool**, **`64` bytes of local TX/RX FIFOs**, a **shared `16`-bit `20 ns` edge-timestamping timer**, and a **`4`-bit inter-tile hardware event bus**, all configured over standard **MSB-first Mode-0 host SPI** compatible with the Tiny Tapeout RP2350 demo board.

## Architecture highlights

- **4 concurrent pin-owned tiles (`T0`–`T3`)**: Each tile executes independently on its host-assigned `owner_mask` subset of `uio[7:0]`. Hardware rejects overlapping pin assignments (`CMD_SET_OWNER`) and forces `uio_oe == 0x00` whenever a tile is reset, halted, stopped, or loading.
- **Elastic `192`-word (`64 + 32 + 64 + 32`) bank pool** ([src/bank_pool.v](src/bank_pool.v)):
  - Run **4 protocols simultaneously** (`64w + 32w + 64w + 32w`),
  - Run **2 medium tiles** (`96w + 96w`),
  - Borrow `B0+B1+B2` on `T0` (**`160w`**, e.g. a 248-byte 10BASE-T Ethernet frame) while `T3` runs concurrently on `B3` (`32w`), or
  - Combine all four banks into a **`192w` super-tile** on `T0`.
- **Orthogonal 16-bit ISA (`0x0`–`0xF`)** ([architecture/v2_isa.py](architecture/v2_isa.py)):
  - 12-bit `DELAY` (`1..4096` ticks) + 12-bit per-tile clock prescaler (`1..4096` clocks/tick),
  - 16-condition `JMP_COND` (`PIN_EQ/NE`, `TIMEOUT`, `TX_EMPTY`, `RX_FULL`, `RX_BIT0/7`, `SAMPLE_NZ/Z`, `EVT_NZ/Z`, `RX_PARITY_ODD`, `OUT_BIT_ONE`, etc.),
  - Separate `tx_shift`/`rx_shift` with MSB/LSB, open-drain, and atomic side-set clock `SHIFT_OUT`/`SHIFT_IN`,
  - Two nested loop counters (`L0`/`L1`), atomic two-pin `HOLD_PAIR`, and `SYM_STREAM` (`INLINE` + FIFO `TX_BYTE`),
  - Automatic 16-bit `edge_ts` capture on every `WAIT_MASK` match (`20 ns` resolution at `50 MHz`).
- **Silicon-safe host interface** ([src/host_spi_msb.v](src/host_spi_msb.v)): 32-bit MSB-first Mode-0 SPI with 3-stage input sync, transactional `LOAD_BEGIN` / `PROGRAM` / `LOAD_COMMIT`, `CMD_STOP`, `CMD_FIFO_CLEAR`, and default-on 2-FF `uio_in` synchronizers with per-pin `CMD_SYNC_BYPASS`.

## Measured CMOS5L `8x4` physical signoff (`post-route` measured)

The loader revision uses a 55% slew repair margin after placement and global routing. All 10 Tiny Tapeout prechecks passed on the 8×4 build, including full KLayout SG13CMOS5L DRC.

Hardened on `ihp-sg13cmos5l` (`1724.16 × 710.64 µm`, `1,208,170 µm²` core area, `RT_MAX_LAYER=Metal4`, `CLOCK_PERIOD=20 ns`, LibreLane `3.1.0.dev4`):

| Metric (`post-route` measured) | Hardened v1 (`f887e6a`) | Production v2 (`runs/repair16`) |
|---|---:|---:|
| Verilator lint errors / warnings | 0 / 1 | **0 / 0** |
| Post-route standard-cell utilization | 14.12% | **54.48%** (`658,166 µm²`, `39,875` cells) |
| Worst-corner setup slack @ 50 MHz (`slow 1.08V 125°C`) | +5.906 ns | **+6.176 ns** (~72.3 MHz worst-corner) |
| Typical setup slack @ 50 MHz (`typ 1.20V 25°C`) | — | **+11.155 ns** (~113.1 MHz typical) |
| Worst hold slack (`fast 1.32V -40°C`) | +0.109 ns | **+0.108 ns** (`0` hold violations) |
| Max slew / Max cap violations | 0 / 0 | **0 / 0** |
| Detailed-router DRC / Antenna violations | 0 / 0 | **0 / 0** |
| Magic DRC / Illegal overlaps | 0 / 0 | **0 / 0** |
| Netgen LVS errors | 0 | **0** |

## Workload & held-out generalization scorecard

Three protocols (**ARM SWD**, **Bosch CAN 2.0A**, and **PS/2 RX**) were held out until after the v2 ISA was frozen and implemented with **zero RTL changes**:

| Workload | Code Size | Label | Capability |
|---|---:|---|---|
| UART 115200 baud full-duplex @ 50 MHz | `13 + 14` words | `RTL measured` / `post-route` | Concurrent TX + 2-FF-synced RX on 2 tiles |
| SPI controller (Modes 0–3, full-duplex) | `16` words | `RTL measured` / `post-route` | Up to 8 bytes prefilled, ends on TX empty |
| I2C write (clock stretch + NACK abort) | `29` words | `RTL measured` / `post-route` | Multi-byte open-drain FIFO + conditional STOP |
| WS2812B LED strip (50 MHz) | `18` words | `RTL measured` / `post-route` | FIFO playback latches on empty |
| 10BASE-T Ethernet (50 MHz) | `48`w min / `136`w for 248 B | `RTL measured` / `post-route` | 64 B min through 248 B via elastic banks |
| **[Held-out] PS/2 keyboard RX** | `32` words | `RTL measured` / `post-route` | On-chip start / odd-parity / stop validation |
| **[Held-out] ARM SWD 32-bit read** | `55` words | `RTL measured` / `post-route` | Turnaround, autonomous `WAIT` retry, `FAULT`, parity |
| **[Held-out] Bosch CAN 2.0A TX** | `48` words | `RTL measured` / `post-route` | Zero-jitter dynamic 5-bit NRZ bit-stuffing |
| **[Held-out] 1-Wire reset/presence + 1B wr/rd** | `27` words | `modeled` | Open-drain reset/presence, LSB write & read |
| **[Held-out] JTAG TAP `IDCODE` read** | `36` words | `modeled` | Exact IEEE 1149.1 5×TLR → 32-bit TDO → Exit1-DR |

## Verification methodology

1. **Python architecture, assembler & loader suite (`modeled`):** `71/71` passing (`make architecture-test`).
2. **Yosys SAT formal safety proofs (`RTL measured`, [formal/verify_v2.py](formal/verify_v2.py)):** `9/9` safety invariant families mathematically proven from arbitrary 0/1 ASIC power-up flip-flop states (reset base case + unbounded 1-step temporal k-induction):
   - All 6 pairwise disjoint pin-ownership invariants across Tiles 0–3;
   - All 4 elastic bank-exclusion invariants across Banks `B0`–`B3`;
   - High-Z `uio_oe == 0` on reset, halt, stop, and active loading; unarmed tile cannot execute; `running`/`halted` mutual exclusion; program-length and FIFO-count bounds.
3. **Cocotb RTL & routed CMOS5L gate-level verification ([test/test.py](test/test.py)):**
   - **RTL (`18/18` PASS):** 30-trial cycle-accurate differential fuzzer across all 16 opcodes and 16 branch conditions, 4 simultaneous protocols on Tiles 0–3, 248 B Ethernet elastic bank pooling, inter-tile hardware trigger + exact 1-clock edge timestamping, multi-byte I2C stretch/NACK, loader/ownership/async host SPI safety, and all 3 held-out protocols (ARM SWD, CAN 2.0A, PS/2 RX).
   - **Routed CMOS5L Gate-Level (`make -C test GATES=yes`):** 17 full-chip tests passed against the routed `39,875`-cell `ihp-sg13cmos5l` netlist.

## Quickstart

```sh
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -r test/requirements.txt
PATH="$PWD/.venv/bin:$PATH" make test
PATH="$PWD/.venv/bin:$PATH" make v2-scorecard
```

## Repository guide

- [docs/info.md](docs/info.md): Tiny Tapeout datasheet (pinout, SPI protocol, ISA, responses, external hardware).
- [docs/verification.md](docs/verification.md): Consolidated verification matrix, proven formal invariants, rejected alternatives, and known limits.
- [software/README.md](software/README.md): Symbolic assembler, protocol drivers, held-out workloads, RP2350 loader ([software/rp2350_loader.py](software/rp2350_loader.py)), and runnable 4-tile demo ([software/demo_rp2350.py](software/demo_rp2350.py)).
- [architecture/experiments/0014-frostbite-v2-architecture.md](architecture/experiments/0014-frostbite-v2-architecture.md): Quantitative design and CMOS5L physical closure log.
- [PLAN.md](PLAN.md): Milestone tracker and release checklist.
- `src/v1/` and `test/v1/`: Archived hardened v1 baseline preserved for apples-to-apples comparison (`make v1-test`).

## AI-assisted workflow disclosure

AI coding assistants (Codex / Claude / Antigravity) were used during architecture exploration, RTL authoring and refactoring, symbolic assembler and protocol driver creation, differential fuzzer and Yosys SAT formal proof development, and documentation. All design claims were independently validated using executable cycle models, Yosys SAT k-induction proofs, Icarus Verilog/cocotb RTL and routed CMOS5L gate-level simulations, and LibreLane (`ihp-sg13cmos5l`) physical signoff (STA, DRC, antenna, Magic DRC, Netgen LVS, and Tiny Tapeout precheck).
