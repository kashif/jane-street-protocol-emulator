# Experiment 0005: host boundaries and generic synthesis

## Status

Accepted as the final pre-physical RTL gate.

## Design questions

Does the public host interface behave deterministically at FIFO boundaries and
across asynchronous SPI phases, and does the complete design synthesize without
structural errors before IHP place-and-route?

## RTL-simulation results

- Four TX writes assert full; a fifth write is ignored.
- The first four TX bytes transfer to RX in order.
- Four RX entries assert full and pop in order.
- An RX pop while empty is ignored.
- Asynchronous host frames pass with varied phase offsets and SCLK rates from
  clk/10 through clk/6.
- At the specified 50 MHz system clock, clk/6 corresponds to an 8.33 MHz
  RTL-verified host SCLK limit.

The complete top-level cocotb suite has ten passing tests. The standalone
model-to-engine suite has three passing tests, and the combined
architecture/host suite has 30 passing tests.

## Generic synthesis result

Yosys 0.66 synthesizes the complete design with zero structural problems and
reports 4,356 generic primitive cells. The 64x16 instruction memory is expanded
into enabled flip-flops, contributing to 1,088 enabled DFF primitives.

This count is neither IHP-mapped area nor a routed timing result. It is useful
as a structural and relative baseline only. The 8x4 floorplan conclusion must
come from the official IHP LibreLane flow.

## Decision

Proceed to IHP hardening after Docker access is available. Do not raise the
documented host SCLK above clk/6 without a CDC redesign and new phase-sweep
verification. Revisit instruction-memory implementation if mapped area or
routing shows that the register array is a dominant constraint.
