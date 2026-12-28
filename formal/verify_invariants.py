#!/usr/bin/env python3
"""Run Yosys SAT formal safety proofs against the production RTL.

Proves two things mathematically:
  1. Reset base case: from ANY arbitrary 0/1 ASIC power-up flip-flop state,
     asserting rst_n=0 for one cycle establishes all safety invariants.
  2. Unbounded 1-step temporal induction: once the invariants hold, no
     reachable sequence of SPI or protocol-pin inputs can ever violate them.
"""

from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]

PROPERTIES = (
    "Every protocol pin is high-Z whenever not running (project + pio_engine)",
    "Every protocol pin is high-Z whenever halted",
    "Active program load stops execution, disarms program_ready, and releases pins",
    "Engine can never run without a committed valid load",
    "running and halted are strictly mutually exclusive",
    "Declared program length is strictly in 1..64 whenever loading or armed",
    "TX and RX FIFO counts remain strictly within 0..4 under all transitions",
)


def main() -> int:
    yosys_script = f"""
read_verilog -sv -formal {ROOT}/archive/v1/src/host_spi.v {ROOT}/archive/v1/src/pio_engine.v {ROOT}/archive/v1/src/project.v
hierarchy -check -top tt_um_kashif_protocol_emulator
proc
flatten
opt -fast
async2sync
opt -fast
# Base case: arbitrary power-up 0/1 FF state, rst_n=0 at cycle 1,
# unconstrained inputs afterwards; prove assertions hold for all post-reset steps.
sat -seq 5 -set-at 1 rst_n 0 -prove-skip 1 -prove-asserts -verify tt_um_kashif_protocol_emulator
# Unbounded temporal induction: prove the invariant set is 1-step inductive for all t >= 0.
sat -tempinduct-inductonly -maxsteps 1 -prove-asserts -verify tt_um_kashif_protocol_emulator
"""
    proc = subprocess.run(
        ["yosys", "-q", "-p", yosys_script],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        print("Yosys formal verification FAILED:", file=sys.stderr)
        print(proc.stdout, file=sys.stderr)
        print(proc.stderr, file=sys.stderr)
        return proc.returncode

    print("Formal safety invariants PROVEN (arbitrary-init reset base case + unbounded k-induction):")
    for desc in PROPERTIES:
        print(f"  [PASS] {desc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
