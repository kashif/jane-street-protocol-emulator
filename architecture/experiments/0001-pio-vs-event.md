# Experiment 0001: PIO-like versus 32-bit timed-event model

## Status

Model comparison complete. `pio-001` becomes the provisional candidate and now
has standalone RTL differential verification. `event-001` is rejected in its
current 32-bit encoding.

## Design question

Does a wide event word that atomically supplies output value, output enable,
duration and sampling reduce execution or program cost enough to justify its
instruction-memory width over a conventional 16-bit PIO-like engine?

## Workloads

- UART transmit of `0xA5`.
- Aligned UART receive of `0x3C` with nine samples.
- SPI mode-0 transmit of `0x96`.
- I2C write of `0xA5`, including open-drain direction changes and ACK sample.

JTAG, 1-Wire and WS2812 remain held out and were not used in this decision.

## Modeled results

| Candidate | Total words | Program bits | Total cycles | Result |
|---|---:|---:|---:|---|
| `pio-001` | 78 | 1,248 | 170 | All workloads pass |
| `event-001` | 76 | 2,432 | 168 | All workloads pass |

The event model saves two setup cycles and two instruction words across the
complete corpus, but requires 1,184 additional program bits, approximately 95%
more storage. The current workloads do not exercise timestamp capture, so no
credit is assigned for functionality that is not demonstrated.

## Important semantic finding

The PIO model cannot change pin direction and sample an I2C ACK in the same
instruction. Its program explicitly releases SCL and then samples SDA on the
following clock. This maintains the required waveform but makes the software
cost visible. The event model can combine those fields, yet its current wide
encoding still does not win overall.

## Decision

- Use `pio-001` as the provisional model baseline.
- Do not implement `event-001` RTL in its current form.
- Revisit timed events only with a narrower encoding or a workload that
  quantitatively benefits from timestamped capture or atomic multi-pin
  turnaround.
- Do not freeze the final ISA until wait-for-edge behavior, clock stretching,
  shifting/FIFO operations and mapped IHP costs are measured.

These are model measurements, not RTL, FPGA, post-route or silicon results.

## Provisional RTL gate

`src/pio_engine.v` implements the 16-bit candidate with a 64-word program
memory, eight-bit output and direction registers, masked input sampling, jump,
expected-input and wait-with-timeout support. It is deliberately not connected
to the production top level yet.

The cocotb test loads model-generated programs for all four search scenarios
and compares pin values, output enables and samples on every clock. This test
found an initial model/RTL mismatch over whether a new start preserved the
previous output latch. The contract now initializes output, output-enable,
sample and expectation state on every start.

Generic Yosys synthesis succeeds and reports 408 internal generic cells. This
is not an IHP-mapped area result: the 64×16 instruction memory is expanded into
registers and no place-and-route information is available.

The official IHP local configuration was generated successfully for the 8×4
floorplan. Local hardening is blocked because the current user cannot access
the Docker daemon and passwordless `sudo` is unavailable. Run the official GDS
workflow in the public repository, or grant Docker access, before making any
physical conclusions.

## Reproduction

```sh
python -m pytest -q architecture/tests
python -m architecture.compare
python -m architecture.compare --format json
make -C test/pio
```
