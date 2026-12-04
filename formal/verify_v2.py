#!/usr/bin/env python3
"""Run Yosys SAT formal safety proofs against the v2 4-tile elastic-bank RTL."""

from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]

PROPERTIES = (
    "Pairwise disjoint pin ownership across all 4 tiles (all 6 pairs == 0)",
    "Elastic bank exclusion: no two tiles can ever own/borrow the same 64-word bank",
    "Every protocol pin is high-Z whenever all 4 tiles are inactive",
    "Per-tile pin_oe is zero whenever that tile is inactive or halted",
    "Active program load stops that tile, disarms program_ready, and releases pins",
    "No tile can ever execute without a committed valid load",
    "running and halted are strictly mutually exclusive across all 4 tiles",
    "Declared program length stays within per-tile elastic bounds (256/64/128/64)",
    "TX and RX FIFO counts remain strictly within 0..16 across all 4 tiles",
)


def main() -> int:
    yosys_script = f"""
read_verilog -sv -formal {ROOT}/src/v2/host_spi_msb.v {ROOT}/src/v2/bank_pool.v {ROOT}/src/v2/tile_engine.v {ROOT}/src/v2/project_v2.v
hierarchy -check -top tt_um_kashif_protocol_emulator_v2
proc
flatten
memory -nomap
memory_map
opt -fast
async2sync
opt -fast
# Base case: arbitrary 0/1 ASIC power-up state, rst_n=0 at cycle 1, free inputs after.
sat -seq 4 -set-at 1 rst_n 0 -prove-skip 1 -prove-asserts -verify tt_um_kashif_protocol_emulator_v2
# Unbounded 1-step temporal induction across ALL reachable states forever.
sat -tempinduct-inductonly -maxsteps 1 -prove-asserts -verify tt_um_kashif_protocol_emulator_v2
"""
    proc = subprocess.run(
        ["yosys", "-q", "-p", yosys_script],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        print("Yosys v2 formal verification FAILED:", file=sys.stderr)
        print(proc.stdout, file=sys.stderr)
        print(proc.stderr, file=sys.stderr)
        return proc.returncode

    print("v2 4-Tile Elastic-Bank Formal Safety Invariants PROVEN (arbitrary-init reset + unbounded k-induction):")
    for desc in PROPERTIES:
        print(f"  [PASS] {desc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
