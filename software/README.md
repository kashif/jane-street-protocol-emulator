# Host software & assembler toolchain

The host software is the shared authority for the 4-tile protocol emulator ISA,
symbolic assembler, protocol drivers, held-out generalization proofs, and the
RP2350 Tiny Tapeout demo-board SPI loader.

## Core modules (production v2 cluster)

- [`architecture/v2_isa.py`](../architecture/v2_isa.py): Single source of truth
  for the orthogonal 16-bit instruction encoding (`0x0`–`0xF`), 16 branch
  conditions (`JmpCond`), 16 `FIFO_OP` sub-ops, 32-bit MSB-first host SPI
  command framing, and disassembler.
- [`software/v2_assembler.py`](v2_assembler.py): Two-pass symbolic assembler
  (`ProgramBuilder`) with forward/backward labels, bounds checks, and
  human-readable disassembly.
- [`software/v2_examples.py`](v2_examples.py): Reusable FIFO-fed drivers for
  UART TX (`13w`), UART RX (`14w`), full-duplex SPI Modes 0–3 (`16w`),
  multi-byte open-drain I2C with clock stretching and conditional NACK STOP
  (`29w`), FIFO WS2812B playback (`18w`), and 10BASE-T Ethernet
  (64 B min `48w` through 248 B `136w`).
- [`software/v2_held_out.py`](v2_held_out.py): Reserved held-out workloads
  implemented against the frozen v2 ISA with zero RTL changes:
  - **ARM SWD 32-bit read** (`55w`, turnaround + autonomous `WAIT` retry + `FAULT` abort),
  - **Bosch CAN 2.0A TX** (`48w`, zero-jitter dynamic 5-bit NRZ bit-stuffing),
  - **PS/2 keyboard RX** (`32w`, falling-edge scancode capture with odd-parity and stop-bit checking).
- [`software/rp2350_loader.py`](rp2350_loader.py): Transport-neutral and
  MicroPython RP2350 PL022 `machine.SPI` host loader (`ProtocolEmulatorHost`,
  `RP2350DemoBoardTransport`) using standard big-endian MSB-first Mode-0 SPI.

## Run software and model tests

```sh
PATH="$PWD/.venv/bin:$PATH" make architecture-test
PATH="$PWD/.venv/bin:$PATH" make v2-scorecard
```

## Legacy v1 modules

`protocol_engine.py`, `examples.py`, `held_out.py`, `ps2.py`, `timed_pair.py`,
`usb_ls.py`, `symbol_stream.py`, `stream_examples.py`, and `ethernet_10bt.py`
are retained for reproducibility of the v1 baseline experiments (`0001`–`0013`)
and archived `src/v1/` RTL.

## Board transfers

Copy architecture/{__init__,host_frames}.py and software/{__init__,rp2350_loader}.py
to the board, preserving directories. Assemble programs on the desktop and
transfer their integer word lists. Use a single host per command bus.

Each tile buffers eight bytes in each direction. Preload up to eight TX bytes.
For a running consumer, tx_push polls for room up to max_polls times per byte
(default 64). On FifoFull, service the consumer or drain RX and retry only
data[exc.accepted:]. An empty rx_pop raises RuntimeError. A rejected pin
assignment also raises RuntimeError. A fresh valid LOAD_BEGIN clears loader errors.

For gap-free WS2812B output, assemble ws2812b_frame(grb) on the desktop
and load it on tile 0 before starting. It embeds 1–85 complete pixels.
The FIFO variant latches as soon as its queue empties.

Run the SPI loopback regression with MICROPYTHON=/absolute/path/to/micropython
and make rtl-test to use the Unix MicroPython port. It defaults to CPython.
