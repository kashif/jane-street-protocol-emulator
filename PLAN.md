# Protocol emulator plan

## Baseline

- `7182e76` contains the 64-word engine and its held-out protocol results.
- The [physical baseline](architecture/experiments/0006-ihp-physical-baseline.md)
  meets 50 MHz in post-route STA and passed LibreLane Magic DRC, LVS and
  independent Tiny Tapeout precheck.
- The [held-out results](architecture/experiments/0007-held-out-protocols.md)
  exposed program-size limits for arbitrary 32-bit JTAG and arbitrary GRB.

## Active experiment: program density

- [x] Compare literal and compressed software on multiple data patterns.
- [x] Score the 128-word store and 64-word timed-pin candidate in the cycle model.
- [x] Record code size, waveform timing and readback. Prototype timed pins in RTL.
- [x] Pass the baseline and opt-in cocotb suites. Record mapped IHP area.
- [x] Record timed-pin routing and worst-corner slack at 50 MHz.
- [x] Select timed pins for the next evaluation while keeping them opt-in.

See [experiment 0008](architecture/experiments/0008-program-density.md)
for the model and RTL evidence.

## Next gates

- [x] Snapshot the timed-pin ISA and evaluate the reserved PS/2 RX workload.
  The [PS/2 experiment](architecture/experiments/0009-ps2-generalization.md)
  passes five RTL and routed-netlist cases using a 20-word receiver.
- [x] Complete timed-pin GDS flow and independent Tiny Tapeout precheck.
  LibreLane completed with zero Magic DRC and LVS errors, and the final GDS
  passed precheck.
- [x] Enable timed pins, timed pair, and symbol streaming by default in RTL and tests.
- [x] Harden v1 silicon safety and verification:
  - Added 2-FF `uio_in` input synchronizers (enabled by default, per-pin bypass via `CMD_SYNC_BYPASS`).
  - Added `CMD_STOP` and `CMD_FIFO_CLEAR`, fixed Verilator `OP_HALT` lint warning, fixed `uart_rx` off-by-1 sample timing, and fixed stray `LOAD_COMMIT` during execution (caught by Yosys SAT k-induction).
  - Unified `SymbolMachine` model + `disassemble_instruction` / `disassemble_program`.
  - Added Yosys SAT formal safety proofs (`formal/verify_invariants.py`), 40-trial randomized differential fuzzer (`test/pio/test_pio.py`), and `uart_rx` + FIFO `uart_tx_fifo` + `STOP`/`FIFO_CLEAR`/`SYNC_BYPASS` cocotb tests (`49/49` passing).
- [x] Evaluate [Experiment 0014](architecture/experiments/0014-frostbite-v2-architecture.md) (Frostbite-inspired 4-tile elastic-bank v2 cluster):
  - Built 4 pin-owned concurrent tiles sharing a right-sized elastic `192`-word (`64 + 32 + 64 + 32`) bank pool, 64 B local TX/RX FIFOs (`8 B` TX + `8 B` RX per tile), 16-bit 1-clock edge timestamping, 4-bit inter-tile event bus, MSB-first RP2350-friendly SPI, and orthogonal 16-bit ISA.
  - Proved 9/9 formal safety invariants via Yosys SAT k-induction (including all 6 pairwise disjoint pin-ownership invariants and all 4 elastic bank-exclusion invariants).
  - Verified 4 simultaneous protocols (UART TX + live 2-FF-synced UART RX + full-duplex SPI + WS2812B), 248 B jumbo Ethernet frame via elastic bank borrowing, exact 1-clock edge timestamping, and both reserved held-out protocols (**ARM SWD** 55w + **CAN 2.0A** dynamic 5-bit stuffing 48w) with zero RTL changes.
- [x] Promote `src/v2/` to production `src/` (`tt_um_kashif_protocol_emulator`), clear max-slew to `0`, and complete full production CMOS5L `8x4` signoff (`runs/wokwi`):
  - **54.12%** post-route standard-cell utilization (`653,868 µm²`, `39,837` cells, `4,834` FFs), **+6.174 ns** worst-corner setup slack @ 50 MHz (~72.3 MHz worst-corner, **+11.179 ns** / ~113.4 MHz typical), **+0.107 ns** hold slack, **0** Verilator lint warnings, **0** max-slew, **0** max-cap, **0** detailed-router DRC, **0** antenna, **0** power-grid, **0** Magic DRC / illegal overlaps, and **0** Netgen LVS errors (**80/80 LibreLane stages PASS**).
  - **16/16** RTL cocotb tests (`6.45 s`) and **15/15** routed CMOS5L gate-level cocotb tests (`207.56 s`) **PASS** on the final 39,837-cell netlist (4 concurrent protocols, 248 B jumbo Ethernet, inter-tile timestamps, I2C stretch/NACK, loader/ownership/async SPI safety, and 3 held-out protocols: **ARM SWD**, **Bosch CAN 2.0A**, and **PS/2 RX**).
  - **9/9** Tiny Tapeout prechecks **PASS** (`klayout_checks`, `pin_check`, `boundary_check`, `layer_check`, `cell_name_check`, `analog_pin_check`, `verilog_syntax_check`, `zeroarea.rb.drc`, and `pin_label_purposes_overlapping_drawing.rb.drc`).
- [x] Prepare the public submission package:
  - RP2350 demo-board MSB-first Mode-0 SPI loader (`software/rp2350_loader.py` + unit tests).
  - Updated Tiny Tapeout datasheet (`docs/info.md`, passes `tt_tool.py --check-docs --pdk ihp-sg13cmos5l`), `README.md`, `software/README.md`, verification methodology, and AI-assisted workflow disclosure.
- [x] Push `main` to GitHub to trigger Tiny Tapeout CI (`https://github.com/kashif/jane-street-protocol-emulator`): `docs`, `test`, and `architecture` passed on `c61a30b`; `gds` pipeline running.
- [x] Close the full held-out protocol table and consolidate judge-facing docs:
  - Added **1-Wire** (`27w`, open-drain reset/presence + 1 B write/read) and **IEEE 1149.1 JTAG TAP `IDCODE` read** (`36w`, exact 5×TLR → Shift-DR → Exit1-DR on bit 32) on the frozen v2 ISA with zero RTL changes (`modeled`).
  - Added tested runnable 4-tile demo script (`software/demo_rp2350.py` + `software/tests/test_demo_rp2350.py`).
  - Consolidated verification evidence, formal invariants, rejected alternatives, and known limits in `docs/verification.md`, and synced `JANE_STREET_PROTOCOL_EMULATOR.md`.
- [ ] Submit `https://github.com/kashif/jane-street-protocol-emulator` via the Jane Street form before **January 18, 2027, 11:59 PM AoE** once `gds` CI turns green.

## Submission finish line

- Demonstrate UART, SPI and I2C from the public loader, plus an independently
  tested held-out workload such as PS/2 RX.
- Validate the chosen RTL, routed netlist, GDS and Tiny Tapeout precheck as
  one release candidate.
- Package reproducible examples, the ISA and verification write-up. Treat
  new protocol ideas as future experiments once these conditions are met.

## Stretch track

- [x] Measure low-speed USB digital transmit on the existing ISA.
  [Experiment 0010](architecture/experiments/0010-usb-low-speed-tx.md) records
  the two handshake passes and the DATA0 program-size limit.
- [x] Fit every one-byte USB DATA0 program in the 64-word store on the
  optional timed-pair build. [Experiment 0011](architecture/experiments/0011-usb-timed-pair.md)
  records 27–35 words and identical model waveforms across all payloads.
- [x] Test 10 Mbit/s Ethernet preamble and delimiter in RTL and evaluate
  complete minimum-size frames with FCS in the expanded-memory model.
  [Experiment 0012](architecture/experiments/0012-ethernet-10bt.md) records
  the program-size and host-bandwidth gaps.
- [x] Transmit a full minimum Ethernet frame in RTL using an opt-in
  programmable symbol stream. [Experiment 0013](architecture/experiments/0013-programmable-symbol-stream.md)
  also verifies a non-Manchester mapping.
- [x] Record routed IHP area and timing for the combined symbol-stream variant.
  The 8x4 run meets 50 MHz, reports zero detailed-router violations and
  passes all 43 routed-netlist functional tests.
- [x] Complete symbol-stream GDS export and independent precheck.
  The combined build from `f887e6a` with all three experimental parameters
  enabled passed Magic DRC, LVS and independent Tiny Tapeout precheck.
- Keep USB receive, enumeration, electrical compliance, Ethernet link bring-up
  and receive as optional future work.

## Host integration follow-up

- [x] Verify bounded FIFO retries, rejected ownership, sticky load errors and preloaded WS2812B playback. Unix MicroPython passed the simulated SPI loopback. Full suite passed 71 Python tests, 9 formal checks and 18 RTL tests.
- [x] Rebuild the loader revision in `runs/repair16`. The initial route had five slow-corner slew violations. Enabling post-global-route repair and setting both slew repair margins to 55% cleared them. The 8×4 layout uses 54.48% standard-cell area and meets 50 MHz with +6.176 ns setup and +0.108 ns hold slack. Magic DRC and Netgen LVS reported zero errors. All 17 full-chip gate tests passed.
- [x] All 10 independent Tiny Tapeout checks passed, including full KLayout SG13CMOS5L DRC. The checked GDS, LEF and netlist match the final outputs byte for byte.
- [ ] Check SPI wiring and timing on the RP2350 demo board.
