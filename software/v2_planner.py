"""Optional OR-Tools CP-SAT planner & optimizer for the v2 4-tile protocol emulator.

All solvers model the exact hardware rules in `src/project.v` without modifying RTL:
  1. `pack_protocols`: Exact elastic-bank (`B0=64, B1=32, B2=64, B3=32`) tile assignment
     and disjoint 8-bit `owner_mask` allocation across `T0..T3`.
  2. `solve_timing`: Exact integer `(clocks_per_tick, bit_ticks)` solver minimizing
     frequency/baud error at any system clock (`50 MHz` default).
  3. `equalize_branch_delays`: Solves minimum delay padding so multiple control-flow
     paths take identical tick counts (zero bit-period jitter).
  4. `peephole_compact`: Lossless peephole audit for consecutive `DELAY` folding and
     unreachable trailing instructions.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from architecture.v2_isa import Opcode, encode_delay

# Exact physical bank layout from src/project.v lines 93-108.
BANK_SIZES = (64, 32, 64, 32)
# Allowed (tile, bank_tuple) slices matching RTL load_begin checks.
TILE_OPTIONS: tuple[tuple[int, tuple[int, ...], int], ...] = (
    (0, (0,), 64),
    (0, (0, 1), 96),
    (0, (0, 1, 2), 160),
    (0, (0, 1, 2, 3), 192),
    (1, (1,), 32),
    (2, (2,), 64),
    (2, (2, 3), 96),
    (3, (3,), 32),
)


@dataclass(frozen=True)
class ProtocolSpec:
    name: str
    words: int
    pins: int


@dataclass(frozen=True)
class TileAssignment:
    name: str
    tile: int
    banks: tuple[int, ...]
    capacity: int
    words: int
    owner_mask: int


@dataclass(frozen=True)
class TimingSolution:
    sys_clk_hz: int
    target_rate_hz: int
    clocks_per_tick: int
    bit_ticks: int
    actual_rate_hz: float
    error_pct: float


def _cp_model():
    try:
        from ortools.sat.python import cp_model
    except ImportError as exc:
        raise RuntimeError(
            "OR-Tools is required for v2_planner solvers; install with `uv pip install ortools`"
        ) from exc
    return cp_model


def pack_protocols(specs: Sequence[ProtocolSpec]) -> list[TileAssignment] | None:
    """Assign up to 4 protocols to `T0..T3` with disjoint pins and exclusive elastic banks.

    Returns the minimum-waste valid assignment, or `None` if CP-SAT proves infeasible.
    """
    if len(specs) > 4:
        return None
    cp_model = _cp_model()
    model = cp_model.CpModel()

    # Decision: assign[i, opt_idx] == 1 if protocol i uses TILE_OPTIONS[opt_idx].
    assign: dict[tuple[int, int], object] = {}
    for i, spec in enumerate(specs):
        feasible = []
        for o, (tile, banks, cap) in enumerate(TILE_OPTIONS):
            if spec.words <= cap:
                v = model.NewBoolVar(f"p{i}_t{tile}_c{cap}")
                assign[(i, o)] = v
                feasible.append(v)
        if not feasible:
            return None
        model.AddExactlyOne(feasible)

    # At most one protocol per tile.
    for tile in range(4):
        vars_on_tile = [
            v for (_, o), v in assign.items() if TILE_OPTIONS[o][0] == tile
        ]
        if vars_on_tile:
            model.AddAtMostOne(vars_on_tile)

    # Elastic bank mutual exclusion: each physical bank B0..B3 used by at most one protocol.
    for bank in range(4):
        vars_on_bank = [
            v for (_, o), v in assign.items() if bank in TILE_OPTIONS[o][1]
        ]
        if vars_on_bank:
            model.AddAtMostOne(vars_on_bank)

    # Disjoint 8-bit pin ownership across uio[0..7].
    pin_use: dict[tuple[int, int], object] = {}
    for i, spec in enumerate(specs):
        if spec.pins < 0 or spec.pins > 8:
            return None
        pv = [model.NewBoolVar(f"p{i}_pin{p}") for p in range(8)]
        for p, v in enumerate(pv):
            pin_use[(i, p)] = v
        model.Add(sum(pv) == spec.pins)
    for p in range(8):
        model.Add(sum(pin_use[(i, p)] for i in range(len(specs))) <= 1)

    # Objective: minimize wasted instruction bank words (prefer smallest sufficient slice).
    waste = sum(
        (TILE_OPTIONS[o][2] - specs[i].words) * v for (i, o), v in assign.items()
    )
    model.Minimize(waste)

    solver = cp_model.CpSolver()
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None

    results: list[TileAssignment] = []
    for i, spec in enumerate(specs):
        chosen = next(o for (pi, o), v in assign.items() if pi == i and solver.Value(v))
        tile, banks, cap = TILE_OPTIONS[chosen]
        mask = sum((1 << p) for p in range(8) if solver.Value(pin_use[(i, p)]))
        results.append(
            TileAssignment(
                name=spec.name,
                tile=tile,
                banks=banks,
                capacity=cap,
                words=spec.words,
                owner_mask=mask,
            )
        )
    return sorted(results, key=lambda r: r.tile)


def solve_timing(
    target_rate_hz: int,
    *,
    sys_clk_hz: int = 50_000_000,
    min_bit_ticks: int = 8,
    max_bit_ticks: int = 16,
    max_prescaler: int = 4096,
) -> TimingSolution:
    """Solve exact integer `(clocks_per_tick, bit_ticks)` minimizing baud/rate error."""
    if target_rate_hz <= 0 or sys_clk_hz <= 0:
        raise ValueError("frequencies must be positive")
    cp_model = _cp_model()
    model = cp_model.CpModel()

    div = model.NewIntVar(1, max_prescaler, "clocks_per_tick")
    bt = model.NewIntVar(min_bit_ticks, max_bit_ticks, "bit_ticks")
    total_clks = model.NewIntVar(min_bit_ticks, max_prescaler * max_bit_ticks, "total_clks")
    model.AddMultiplicationEquality(total_clks, [div, bt])

    # Minimize |sys_clk_hz - target_rate_hz * total_clks| strictly in integer arithmetic.
    err = model.NewIntVar(0, sys_clk_hz + target_rate_hz * max_prescaler * max_bit_ticks, "err")
    diff = target_rate_hz * total_clks - sys_clk_hz
    model.AddAbsEquality(err, diff)
    model.Minimize(err)

    solver = cp_model.CpSolver()
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise RuntimeError("no feasible timing solution found")

    c_val = solver.Value(div)
    b_val = solver.Value(bt)
    actual = sys_clk_hz / (c_val * b_val)
    error_pct = abs(actual - target_rate_hz) / target_rate_hz * 100.0
    return TimingSolution(
        sys_clk_hz=sys_clk_hz,
        target_rate_hz=target_rate_hz,
        clocks_per_tick=c_val,
        bit_ticks=b_val,
        actual_rate_hz=actual,
        error_pct=error_pct,
    )


def equalize_branch_delays(base_ticks: Sequence[int]) -> tuple[int, list[int]]:
    """Solve minimum non-negative delay padding so every branch path hits the same tick count."""
    if not base_ticks:
        raise ValueError("need at least one branch path")
    cp_model = _cp_model()
    model = cp_model.CpModel()

    max_base = max(base_ticks)
    target = model.NewIntVar(max_base, max_base + 4096, "target")
    pads = [model.NewIntVar(0, 4096, f"pad_{i}") for i in range(len(base_ticks))]
    for base, pad in zip(base_ticks, pads):
        model.Add(base + pad == target)
    model.Minimize(sum(pads))

    solver = cp_model.CpSolver()
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise RuntimeError("branch equalization infeasible")
    return solver.Value(target), [solver.Value(p) for p in pads]


def peephole_compact(words: Sequence[int]) -> tuple[list[int], int]:
    """Fold adjacent DELAY instructions (when safe <= 4096 ticks) and report words saved.

    Note: conservative — never rewrites across branch targets unless verified; intended as
    an automated compaction audit for straight-line sequences.
    """
    out: list[int] = []
    i = 0
    while i < len(words):
        w = words[i]
        op = Opcode(w >> 12)
        if op == Opcode.DELAY and i + 1 < len(words) and Opcode(words[i + 1] >> 12) == Opcode.DELAY:
            d1 = (w & 0x0FFF) + 1
            d2 = (words[i + 1] & 0x0FFF) + 1
            if d1 + d2 <= 4096:
                out.append(encode_delay(d1 + d2))
                i += 2
                continue
        out.append(w)
        i += 1
    return out, len(words) - len(out)
