# Experiment 0003: independent protocol bus models

## Status

Accepted as an RTL verification gate for the provisional UART, SPI mode-0 and
I2C example workloads.

## Design question

Do programs produced by the host software still implement valid protocols when
observed by independent bus-functional models, after loading through the real
host SPI receiver and executing in the production top level?

## Method

The cocotb testbench loads each software example using 32-bit LSB-first host SPI
frames. The protocol observers do not use the PIO machine model:

- A UART receiver locates the start bit, samples bit centers and decodes 8N1.
- An SPI mode-0 target samples MOSI on externally observed SCLK rising edges.
- An open-drain I2C target resolves pull-ups and controller output enables,
  decodes data, stretches the third data clock for three system clocks, drives
  ACK low and observes STOP.

## RTL-simulation results

| Workload | Independent observation | Result |
|---|---|---|
| UART TX | Decode 8N1 byte | 0xA5, pass |
| SPI mode-0 TX | Sample eight rising edges, MSB first | 0x96, pass |
| I2C write | Decode byte, stretch SCL, ACK and STOP | 0xA5, pass |

The complete top-level cocotb suite now has six passing tests. The separate
model-to-engine differential suite has three passing tests, and the combined
architecture/host unit suite has 29 passing tests.

These are RTL simulation results. They are not gate-level, FPGA, post-route or
silicon measurements.

## Decision

Keep the example workloads and independent observers as required regression
tests. This closes the first protocol-level RTL verification gap, but does not
freeze the ISA. Random host timing, FIFO boundary behavior, interrupted loading,
reset interruption and physical IHP measurements remain separate gates.
