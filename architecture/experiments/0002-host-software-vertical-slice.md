# Experiment 0002: host-software vertical slice

## Status

Accepted as the provisional software and encoding contract. The ISA remains
provisional until physical measurements and held-out evaluation are complete.

## Design question

Can one shared host-side definition encode the ISA and SPI command protocol,
drive the RTL integration tests, and express representative protocol workloads
without duplicating constants across the model and testbench?

## Implementation

- software/protocol_engine.py owns instruction assembly, disassembly, SPI
  command construction, bit order and a transport-neutral loader.
- architecture/pio_isa.py uses that assembler instead of maintaining a second
  opcode table.
- The top-level cocotb tests use the same command constructors to program the
  real host_spi and project RTL.
- software/examples.py expresses UART TX/RX, SPI mode-0 TX and I2C write/ACK
  workloads.

## Measured model results

| Workload | Words | Program bits | Model check |
|---|---:|---:|---|
| UART TX 0xA5 | 13 | 208 | 8N1 waveform matches |
| UART RX | 14 | 224 | 0x3C reaches RX FIFO |
| SPI mode-0 TX 0x96 | 20 | 320 | Clock/data waveform matches |
| I2C write 0xA5 | 52 | 832 | Clock wait and low ACK complete |

All examples fit the 64-word instruction memory. These are cycle-model
measurements, not FPGA, post-route or silicon results.

## Verification result

- Host/software and architecture unit tests: 29 passed.
- Top-level SPI-to-engine cocotb tests: 3 passed.
- Standalone model-to-RTL cocotb tests: 3 passed.

The cocotb integration tests validate that commands produced by the shared host
library traverse the physical SPI receiver and control the RTL. The individual
example programs are checked against the independent cycle model. Dedicated
independent UART, SPI and I2C bus-functional models remain a later verification
gate; this experiment does not claim those RTL-level protocol checks yet.

## Decision

Keep the shared software encoding contract and require future ISA or command
changes to update software, model, RTL tests and documentation together. Do not
freeze the ISA until mapped IHP costs and held-out workloads are available.
