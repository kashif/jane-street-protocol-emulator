![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg)

# Programmable Protocol Emulator

An end-to-end provisional candidate for the Jane Street Protocol Emulator ASIC
Competition, built from the Tiny Tapeout IHP CMOS5L Verilog template.

- a 32-bit LSB-first host SPI interface reloads programs after fabrication;
- transactional loading prevents partial or out-of-order programs from running;
- a provisional 16-bit PIO-like engine controls all eight bidirectional pins;
- 64 instruction words, four-byte TX/RX FIFOs, shifting, loops, sampling,
  masked waits and timeout reporting support serial-protocol workloads;
- reset and halt leave every protocol pin high impedance;
- independent Python models and cocotb compare execution cycle by cycle;
- independent UART, SPI and clock-stretching I2C observers verify the emitted
  RTL-level protocol behavior.

See [the project documentation](docs/info.md) for the instruction encoding and
pinout.

The [competition brief and engineering plan](JANE_STREET_PROTOCOL_EMULATOR.md)
records the official constraints, judging implications, architecture options,
Frostbite-derived process, verification plan and submission checklist.

The executable [architecture exploration workflow](architecture/README.md)
contains the cycle model, search and held-out workload registry, quantitative
evaluator, model tests and versioned experiment log.
The [working plan](PLAN.md) tracks the current experiment and sign-off status.

The [host software](software/README.md) is the shared authority for instruction
and SPI-command encoding. It includes transport-neutral loading helpers and
UART, SPI mode-0 and I2C example workloads. The ISA remains provisional until
IHP physical measurements and held-out protocol evaluation are complete.

## Run the prototype

```sh
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -r test/requirements.txt
PATH="$PWD/.venv/bin:$PATH" make test
```

The Python 3.13 environment is intentional: cocotb 2.0.1 supports Python up
to 3.13. The local `.venv` is ignored by Git.

The production `src/config.json` remains unmodified from the current template.
The project uses the required IHP CMOS5L template `main` branch and an 8x4
competition allocation.
