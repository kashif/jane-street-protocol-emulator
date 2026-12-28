## How it works

The **Programmable Protocol Emulator** is a 4-tile, pin-owned, cycle-deterministic ASIC cluster designed for the Tiny Tapeout IHP SG13CMOS5L `8x4` floorplan (`50 MHz` system clock). Rather than hardcoding fixed peripherals, four independent protocol tiles (`T0`–`T3`) execute compact 16-bit microprograms loaded over host SPI after fabrication and drive all eight bidirectional pins (`uio[7:0]`) with single-cycle (`20 ns`) determinism.

### Architecture highlights

1. **Four concurrent pin-owned tiles (`T0`–`T3`) with hardware-enforced disjoint pin ownership:**
   - Each tile holds a host-configured 8-bit `owner_mask` (reset: `T0 = 0xFF`, `T1..T3 = 0x00`).
   - `CMD_SET_OWNER` rejects any pin overlap across the other three tiles or modification while a tile is running.
   - All outputs are hardware-masked (`uio_oe = |(t_oe[i] & owner_mask[i])`), and reset, halt, stop, or active loading guarantees `uio_oe == 0x00` (Hi-Z).
2. **Elastic 192-word (`64 + 32 + 64 + 32`) bank pool:**
   - Four physical banks (`B0 = 64w`, `B1 = 32w`, `B2 = 64w`, `B3 = 32w`) dynamically partition across tiles at load time:
     - **4 concurrent tiles**: `T0 (64w) + T1 (32w) + T2 (64w) + T3 (32w)`,
     - **2 medium tiles**: `T0 (96w) + T2 (96w)`,
     - **Jumbo + helper**: `T0 (160w, B0+B1+B2) + T3 (32w, B3)` (fits a 248-byte Ethernet frame while `T3` runs concurrently), or
     - **1 super-tile**: `T0 (192w, B0..B3)`.
   - Hardware enforces bank mutual exclusion at `CMD_LOAD_BEGIN`: borrowing a bank blocks its donor tile until the borrower reloads a smaller program.
3. **64 bytes of local TX/RX FIFOs (`8 B` TX + `8 B` RX per tile):**
   - Decouples real-time wire timing from host SPI traffic so reusable 13–29 word drivers stream arbitrary payloads.
4. **Shared 16-bit 1-clock edge timestamping + 4-bit inter-tile event bus:**
   - Every `WAIT_MASK` match latches `cycle_cnt[15:0]` (`20 ns` resolution at `50 MHz`) into the tile's `edge_ts[15:0]` register for pulse-width and latency capture.
   - Tiles coordinate with zero-jitter hardware triggers via `SET_EVT`, `CLR_EVT`, and `WAIT_EVT`.
5. **Default-on 2-FF `uio_in` synchronizers + MSB-first Mode-0 host SPI:**
   - All eight `uio_in` inputs pass through a two-stage flip-flop synchronizer after reset, with optional per-pin bypass (`CMD_SYNC_BYPASS`) for synchronous loopback.
   - Host SPI (`ui[0]=MOSI`, `ui[1]=CS_n`, `ui[2]=SCLK`) uses standard MSB-first Mode 0 (`CPOL=0, CPHA=0`), directly compatible with the Tiny Tapeout RP2350 demo board's hardware PL022 `machine.SPI`.

## Host SPI commands

Frames have **exactly 32 rising SCLK edges** while `CS_n` (`ui[1]`) is low, **MSB-first** (`[31:28]` command, `[27:26]` tile index `0..3`, `[25:0]` payload). Short or overlong frames are silently discarded. Hold `CS_n` high for at least 4 system clocks between frames and keep `SCLK <= clk/6` (`<= 8.33 MHz` at `50 MHz`; `1–4 MHz` recommended on hardware).

| Command | Name | Frame fields |
|---:|---|---|
| `0x0` | `PROGRAM` | `[27:26]` tile, `[25:18]` word address, `[17:2]` 16-bit instruction |
| `0x1` | `START` | `[3:0]` 4-bit tile start mask (starts selected armed tiles on the exact same cycle) |
| `0x2` | `TX_PUSH` | `[27:26]` tile, `[7:0]` TX byte |
| `0x3` | `SELECT` | `[27:26]` tile, `[2:0]` response selector (`uo_out[7:0]`) |
| `0x4` | `RX_POP` | `[27:26]` tile — pops oldest byte from tile RX FIFO |
| `0x5` | `LOAD_BEGIN` | `[27:26]` tile, `[8:0]` declared program length (`1..192` / `32` / `96` / `32`) |
| `0x6` | `LOAD_COMMIT` | `[27:26]` tile — arms program if exact contiguous load succeeded (aborts & releases pins if sent while running) |
| `0x7` | `STOP` | `[3:0]` 4-bit tile stop mask — halts & releases pins while keeping committed programs armed |
| `0x8` | `FIFO_CLEAR` | `[27:26]` tile, `[1:0]` bit 0 clears TX FIFO, bit 1 clears RX FIFO (`0` clears both) |
| `0x9` | `SET_OWNER` | `[27:26]` tile, `[7:0]` pin ownership mask (rejected if overlapping another tile or while running) |
| `0xA` | `SYNC_BYPASS` | `[7:0]` per-pin bypass mask for the 2-FF `uio_in` input synchronizers (reset `0x00`) |

## Instruction set

All instructions are 16 bits wide (`[15:12]` opcode, `[11:8]` 4-bit aux/duration/condition/sub-op, `[7:0]` immediate). Each SET_OUT, SET_OE, SAMPLE, SHIFT_OUT or SHIFT_IN instruction executes for `(aux + 1)` prescaled ticks (`1..16` ticks, where each tick is `(div + 1)` system clocks via a 12-bit prescaler `1..4096`).

| Opcode | Mnemonic | Operation |
|---:|---|---|
| `0x0` | `SET_OUT` | Drive output values (`imm[7:0]`), all eight local bits replaced, externally masked by `owner_mask` |
| `0x1` | `SET_OE` | Drive output enables (`imm[7:0]`), all eight local bits replaced, externally masked by `owner_mask` |
| `0x2` | `SAMPLE` | Latch `synced_pin_in & imm[7:0]` into `sample_data` |
| `0x3` | `DELAY` | Hold current pin state for `1..4096` ticks (`{aux, imm} + 1`) |
| `0x4` | `JMP_COND` | Conditional jump to `imm[7:0]` on 16 conditions (`ALWAYS`, `PIN_EQ/NE`, `TIMEOUT/NOT_TIMEOUT`, `TX_EMPTY/NOT_EMPTY`, `RX_FULL`, `RX_BIT0/7`, `SAMPLE_NZ/Z`, `EVT_NZ/Z`, `RX_PARITY_ODD`, `OUT_BIT_ONE`) |
| `0x5` | `SET_EXPECT` | Set expected pin-input value `expect_val = imm[7:0]` |
| `0x6` | `WAIT_MASK` | Wait until `(synced_pin_in & imm) == (expect_val & imm)` (`aux=0` indefinite, `1..15` timeout); latches 16-bit `edge_ts` on match |
| `0x7` | `FIFO_OP` | 16 sub-ops: `LOAD_TX`, `PUSH_RX`, `CLEAR_FLAGS`, `SET_DIV_LO/HI`, `SET_SHIFT_CFG`, `SET_PIN_MASK`, `MOV_TX_TO_RX`, `CAPTURE_TS_LO/HI`, `SET_EVT`, `CLR_EVT`, `WAIT_EVT`, `MOV_SAMPLE_TO_RX`, `MOV_RX_TO_TX`, `XOR_RX_IMM` |
| `0x8` | `SHIFT_OUT` | Shift 1 bit from `tx_shift` to selected pin (MSB/LSB, push-pull or open-drain) with optional atomic side-set clock pin |
| `0x9` | `SHIFT_IN` | Shift 1 bit from selected pin into `rx_shift` with optional atomic side-set clock pin |
| `0xA` | `SET_LOOP` | Load 8-bit loop counter `L0` (`aux[0]=0`) or `L1` (`aux[0]=1`) |
| `0xB` | `LOOP_JNZ` | Decrement `L0`/`L1` and branch to `imm[7:0]` if nonzero |
| `0xC` | `HOLD_PAIR` | Hold selected two-pin level `{p1, p0}` for `1..256` ticks |
| `0xD` | `SYM_CFG` | Configure symbol pair pins, 4 two-bit phase levels, and 4 phase durations (`T0A/T0B/T1A/T1B`) |
| `0xE` | `SYM_STREAM` | Stream `INLINE` packed bytes from instruction memory or `TX_BYTE` from `tx_shift` after `LOAD_TX` |
| `0xF` | `HALT` | Halt tile execution and immediately release all owned protocol pins |

## Responses

`uo_out[7:0]` reflects the selected tile's register set by `CMD_SELECT`:

| Selector | Response | Format |
|---:|---|---|
| `0` | `STATUS` | `{running, halted, wait_timeout, tx_full, tx_empty, rx_full, rx_empty, 1'b0}` (reset `0x0A`) |
| `1` | `SAMPLE` | Last masked input sample `sample_data[7:0]` |
| `2` | `RX_DATA` | Oldest byte at head of selected tile's RX FIFO |
| `3` | `PC_LO` | Lower 8 bits of selected tile program counter |
| `4` | `LOADER` | `{load_error, load_active, program_ready, 5'b0}` |
| `5` | `OWNER_MASK` | Selected tile's 8-bit pin ownership mask |
| `6` | `SYNC_BYPASS` | Global 8-bit `pin_sync_bypass` mask |
| `7` | `EVT_FLAGS` | `{4'b0, evt_flags[3:0]}` inter-tile event bus state |

A successful SET_OWNER preserves any loader error. Begin a fresh valid load to clear the error.

## How to test

1. **Software, formal SAT, and RTL cocotb verification:**
   ```sh
   PATH="$PWD/.venv/bin:$PATH" make test
   ```
   This runs `71` Python architecture/assembler/loader tests, proves `9` Yosys SAT safety invariant families (arbitrary power-up reset base case + unbounded 1-step k-induction across all 4 tiles, disjoint pin ownership, and elastic bank exclusion), and executes `18` cocotb RTL tests covering:
   - 30-trial randomized differential fuzzing across all 16 opcodes and 16 branch conditions;
   - **4 simultaneous protocols** across Tiles 0–3 (UART TX, 2-FF-synced UART RX, full-duplex SPI Mode 0, FIFO WS2812B);
   - **Elastic bank pooling** (248-byte 10BASE-T Ethernet frame spanning `B0+B1+B2` while Tile 3 runs concurrently on `B3`);
   - Inter-tile hardware triggers and 1-clock (`20 ns`) edge timestamping;
   - Multi-byte open-drain I2C with clock stretching and conditional NACK abort;
   - Transactional loader, `CMD_STOP`, `CMD_FIFO_CLEAR`, `CMD_SYNC_BYPASS`, disjoint `CMD_SET_OWNER`, and asynchronous host SPI SCLK rate/phase + malformed-frame checks;
   - **Three held-out protocols** implemented on the frozen ISA with zero RTL changes: **ARM SWD 32-bit read** (55w, turnaround + `WAIT` retry + `FAULT` abort), **Bosch CAN 2.0A TX** (48w, dynamic 5-bit NRZ bit-stuffing), and **PS/2 keyboard RX** (32w, odd-parity + stop-bit framing).
2. **On the Tiny Tapeout RP2350 demo board:**
   Use `software/rp2350_loader.py` (`ProtocolEmulatorHost` + `RP2350DemoBoardTransport`) with `machine.SPI(..., polarity=0, phase=0, firstbit=SPI.MSB)` wired to `ui_in[2:0]` (`SCLK`, `CS_n`, `MOSI`) to partition `uio[7:0]`, load any driver from `software/v2_examples.py` or `software/v2_held_out.py`, push TX payloads, and start/poll tiles.

## External hardware

- Open-drain buses (I2C, 1-Wire) require external pull-up resistors (typically `4.7 kΩ` to `3.3 V`).
- Non-CMOS physical layers (differential CAN transceivers, RS-232/RS-485, 10BASE-T magnetics/line drivers) require an external PHY/transceiver.
- The host interface is receive-only MSB-first Mode-0 SPI on `ui_in[2:0]`; responses are read in parallel on `uo_out[7:0]`.

## AI-assisted workflow disclosure

AI coding assistants (Codex / Claude / Antigravity) were used throughout this project to accelerate RTL refactoring, symbolic assembler and protocol-driver authoring, differential fuzzer generation, Yosys SAT formal invariant scripts, and documentation. Every architectural trade-off was validated quantitatively against independent Python cycle models, Yosys SAT k-induction proofs, Icarus Verilog/cocotb RTL and routed CMOS5L gate-level simulations, and LibreLane (`ihp-sg13cmos5l`) physical PnR, STA, Magic DRC, Netgen LVS, and Tiny Tapeout precheck runs.
