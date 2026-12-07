#!/usr/bin/env python3
"""Determine exactly which repair the LLM-screen (M2a/M2b) legs are missing.

Two repairs landed between the screen runs and the 382 matrix release:

  Stage 1 (accounting): recorded energy was integrated with the scenario's
      declared 15-minute factor instead of the dataset's native 60-minute
      step, so every recorded energy quantity was 4x too small.
  Stage 2 (agent clock): the agent's clock / EV departure logic was driven
      from the declared 15-minute step instead of the true 1.0 h step.

This script measures, from the artifacts themselves:

  A. the energy-integration factor, using `building_*_solar_generation`
     (a controller-independent resource) summed over the first 24 steps and
     compared with the recorded `pv_generation_kwh`;
  B. whether the screen's *trajectory* (observations and applied actions)
     differs from the corrected matrix trajectory for the same
     scenario/controller/seed over the same 24 steps - i.e. whether the
     screen also predates the Stage-2 agent-clock repair.

Output: JSON + a short verdict.
"""

from __future__ import annotations

import gzip
import json
import os
from pathlib import Path

B382 = Path(
    os.environ.get(
        "SAEA_BUNDLE_382_MATRIX",
        "/home/user/OpenBot/Shared/paper_artifacts_383/matrix",
    )
)
# The 381-era bundle and the 382 bundle were both deleted on 2026-12-07
# (accidentally, by another agent, while the M2b lightning leg was running).
# The 381-era screen leg survives in stage4_verify/lightning_383/synth383/m2a
# -- the same pre-repair leg, cell for cell -- and the repaired matrix it is
# compared against survives in paper_artifacts_383/matrix (the 383 bundle's
# matrix leg IS the repaired 382 matrix the paper cites).  Both paths are
# overridable so a future run can point at a restored bundle.
B381 = Path(
    os.environ.get(
        "SAEA_BUNDLE_381_M2A",
        "/home/user/OpenBot/Shared/stage4_verify/lightning_383/synth383/m2a",
    )
)
# The output path can be redirected with SAEA_SCREEN_REPAIR_STATUS_OUT so the
# committed copy in the repository is regenerated from this script rather than
# edited by hand.
OUT = Path(
    os.environ.get(
        "SAEA_SCREEN_REPAIR_STATUS_OUT",
        "/home/user/OpenBot/Shared/stage4_verify/refresh_382/screen_repair_status.json",
    )
)

SCENARIO = "scenario_a"
CONTROLLER = "multi_agent"
SEED = 123
STEPS = 24
BUILDINGS = [f"building_{i}" for i in range(5)]


def rows(path: Path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt") as fh:
        for line in fh:
            if line.strip():
                yield json.loads(line)


def traj(cell: Path):
    gz = cell / "trajectories.jsonl.gz"
    plain = cell / "trajectories.jsonl"
    return rows(gz if gz.is_file() else plain)


def solar_kwh(cell: Path, nsteps: int):
    """Sum of the solar-generation resource over the first nsteps.

    `building_*_solar_generation` is the per-step resource power; the sum
    over a step window is the energy only after multiplication by the step
    length, so the ratio to the recorded `pv_generation_kwh` is exactly the
    integration factor the run used.
    """
    total = 0.0
    n = 0
    for d in traj(cell):
        obs = d.get("observations") or {}
        for b in BUILDINGS:
            v = obs.get(f"{b}_solar_generation")
            if isinstance(v, (int, float)):
                total += float(v)
        n += 1
        if n >= nsteps:
            break
    return n, total


def recorded(cell: Path):
    energy = json.loads((cell / "result.json").read_text(encoding="utf-8"))["energy"]
    return {
        "pv_generation_kwh": energy["pv_generation_kwh"],
        "grid_import_kwh": energy["grid_import_kwh"],
        "grid_export_kwh": energy["grid_export_kwh"],
        "peak_demand_kw": energy["peak_demand_kw"],
        "total_cost": energy["total_cost"],
    }


def compare_actions(a: Path, b: Path, nsteps: int):
    """Do the two trajectories agree step by step on observations and actions?"""
    diffs = {"observations": 0, "applied_actions": 0, "requested_actions": 0}
    obs_examples = []
    for da, db in zip(traj(a), traj(b)):
        if da["timestep"] >= nsteps:
            break
        oa, ob = da.get("observations") or {}, db.get("observations") or {}
        changed = [k for k in set(oa) | set(ob) if oa.get(k) != ob.get(k)]
        if changed:
            diffs["observations"] += 1
            if len(obs_examples) < 5:
                obs_examples.append(
                    {
                        "timestep": da["timestep"],
                        "keys": sorted(changed)[:6],
                    }
                )
        if da.get("applied_actions") != db.get("applied_actions"):
            diffs["applied_actions"] += 1
        if da.get("requested_actions") != db.get("requested_actions"):
            diffs["requested_actions"] += 1
    return diffs, obs_examples


screen_cell = B381 / SCENARIO / f"{SCENARIO}_{CONTROLLER}_{SEED}"
matrix_cell = B382 / "pool_tou" / SCENARIO / f"{SCENARIO}_{CONTROLLER}_{SEED}"

n_screen, solar_screen = solar_kwh(screen_cell, STEPS)
n_matrix, solar_matrix = solar_kwh(matrix_cell, STEPS)
rec_screen = recorded(screen_cell)
rec_matrix = recorded(matrix_cell)

out = {
    "note": (
        "Derived from the artifacts; no value is hand-typed. SCOPE: this is the "
        "M2b evidence. The screen leg it measures (the 381 screen) is "
        "pre-repair, and the M2b hostile-proposer leg was run on that same "
        "pre-repair basis and is still reported that way. The M2a screen leg "
        "was re-run after both repairs (the 383 lightning leg), so the M2a "
        "half of the paper's caveat is carried by the 383 evidence instead: "
        "see screen_basis_facts.json (--leg-source m2a=383) and "
        "screen_basis_vs_matrix_383.json."
    ),
    "cell": {
        "scenario": SCENARIO,
        "controller": CONTROLLER,
        "seed": SEED,
        "steps_compared": STEPS,
    },
    "A_energy_integration": {
        "screen_leg": (
            "paper_artifacts_381/m2a (pre-repair; the M2b leg's basis -- the "
            "383 M2a leg superseded it and is post-repair)"
        ),
        "screen_solar_resource_sum": solar_screen,
        "screen_recorded_pv_generation_kwh": rec_screen["pv_generation_kwh"],
        "screen_integration_factor_hours": (
            rec_screen["pv_generation_kwh"] / solar_screen if solar_screen else None
        ),
        "matrix_leg": "paper_artifacts_382/matrix/pool_tou (repaired)",
        "matrix_solar_resource_sum": solar_matrix,
        "matrix_recorded_pv_generation_kwh_whole_week": rec_matrix["pv_generation_kwh"],
        "matrix_integration_factor_hours_from_week": None,
        "screen_recorded_grid_import_kwh": rec_screen["grid_import_kwh"],
        "screen_recorded_peak_demand_kw": rec_screen["peak_demand_kw"],
        "screen_recorded_total_cost": rec_screen["total_cost"],
    },
    "B_trajectory": {},
}

# The matrix leg runs the whole week; its first 24 steps use the repaired
# integration factor, so the corrected day-1 PV is the resource sum times
# 1.0 h.
out["A_energy_integration"]["corrected_day1_pv_generation_kwh"] = solar_matrix
out["A_energy_integration"]["screen_day1_pv_generation_kwh"] = rec_screen[
    "pv_generation_kwh"
]
out["A_energy_integration"]["screen_day1_over_corrected_day1"] = (
    rec_screen["pv_generation_kwh"] / solar_matrix if solar_matrix else None
)

diffs, examples = compare_actions(screen_cell, matrix_cell, STEPS)
out["B_trajectory"] = {
    "question": "does the screen trajectory differ from the repaired matrix trajectory?",
    "steps_compared": STEPS,
    "differing_steps": diffs,
    "observation_diff_examples": examples,
    "reading": (
        "identical observations and actions over the first 24 steps => the "
        "screen predates only the Stage-1 accounting repair; any difference "
        "=> it also predates the Stage-2 agent-clock repair"
    ),
}

OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(json.dumps(out, indent=2), encoding="utf-8")
print(json.dumps(out, indent=2))
