#!/usr/bin/env python3
"""Check a screen leg's time base against the released matrix leg.

The paper's limitation about the screen legs has two halves:

* the 381-era screen legs (M2a and M2b) were produced **before** the two
  time-base repairs, so their absolute kWh/USD are not comparable with the
  matrix legs;
* the 383 M2a leg was re-run **after** the repairs, so its absolute costs
  sit on the same basis as the matrix legs.

This script produces the evidence for both statements, from the artifacts:

A. the **energy-integration factor**: the ratio between the recorded
   `pv_generation_kwh` and the sum of the per-step
   `building_*_solar_generation` resource over the same step window. The
   ratio *is* the step length the run integrated with (0.25 h for the
   pre-repair legs, 1.0 h for the repaired ones);
B. whether the screen cell's **trajectory** agrees with the released matrix
   cell for the same (scenario, controller, seed) over the same first 24
   steps -- i.e. whether the cell also sits on the repaired agent clock.

The screen cell must be a **deterministic** reference cell
(`multi_agent`); an LLM-arm cell cannot be compared step by step with the
matrix cell, because the proposer is a different policy.

Usage::

    python3 docs/reviewer_response/check_screen_basis_vs_matrix.py \
        --screen-bundle /home/user/OpenBot/Shared/paper_artifacts_383 \
        --matrix-bundle /home/user/OpenBot/Shared/paper_artifacts_382 \
        --leg m2a --scenario scenario_a --controller multi_agent --seed 123 \
        --out /tmp/screen_basis_m2a_383.json
"""

from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path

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
                obs_examples.append({"timestep": da["timestep"], "keys": sorted(changed)[:6]})
        if da.get("applied_actions") != db.get("applied_actions"):
            diffs["applied_actions"] += 1
        if da.get("requested_actions") != db.get("requested_actions"):
            diffs["requested_actions"] += 1
    return diffs, obs_examples


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--screen-bundle", required=True)
    ap.add_argument("--matrix-bundle", required=True)
    ap.add_argument("--leg", default="m2a")
    ap.add_argument("--scenario", default="scenario_a")
    ap.add_argument("--controller", default="multi_agent")
    ap.add_argument("--seed", type=int, default=123)
    ap.add_argument("--steps", type=int, default=STEPS)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    screen = Path(args.screen_bundle)
    matrix = Path(args.matrix_bundle)
    screen_cell = screen / args.leg / args.scenario / f"{args.scenario}_{args.controller}_{args.seed}"
    matrix_cell = matrix / "matrix" / "pool_tou" / args.scenario / f"{args.scenario}_{args.controller}_{args.seed}"

    if not (screen_cell / "result.json").is_file():
        raise SystemExit(f"screen cell missing: {screen_cell}")
    if not (matrix_cell / "result.json").is_file():
        raise SystemExit(f"matrix cell missing: {matrix_cell}")

    n_screen, solar_screen = solar_kwh(screen_cell, args.steps)
    rec_screen = recorded(screen_cell)
    rec_matrix = recorded(matrix_cell)
    diffs, obs_examples = compare_actions(screen_cell, matrix_cell, args.steps)

    screen_manifest = json.loads((screen_cell / "manifest.json").read_text(encoding="utf-8"))
    factor = rec_screen["pv_generation_kwh"] / solar_screen if solar_screen else None

    out = {
        "screen_bundle": str(screen),
        "matrix_bundle": str(matrix),
        "leg": args.leg,
        "cell": {"scenario": args.scenario, "controller": args.controller,
                 "seed": args.seed, "steps_compared": args.steps},
        "A_energy_integration": {
            "screen_cell": str(screen_cell),
            "screen_solar_resource_sum": solar_screen,
            "screen_recorded_pv_generation_kwh": rec_screen["pv_generation_kwh"],
            "screen_integration_factor_hours": factor,
            "screen_recorded_grid_import_kwh": rec_screen["grid_import_kwh"],
            "screen_recorded_peak_demand_kw": rec_screen["peak_demand_kw"],
            "screen_recorded_total_cost": rec_screen["total_cost"],
            "matrix_cell": str(matrix_cell),
            "matrix_recorded_pv_generation_kwh_whole_week": rec_matrix["pv_generation_kwh"],
            "matrix_recorded_grid_import_kwh": rec_matrix["grid_import_kwh"],
            "matrix_recorded_peak_demand_kw": rec_matrix["peak_demand_kw"],
            "matrix_recorded_total_cost": rec_matrix["total_cost"],
        },
        "B_trajectory": {
            "question": ("does the screen cell's trajectory agree with the released "
                         "matrix cell for the same scenario/controller/seed over the "
                         "same first steps?"),
            "steps_compared": args.steps,
            "differing_steps": diffs,
            "observation_diff_examples": obs_examples,
        },
        "manifest_basis": {
            "timestep_minutes": screen_manifest.get("timestep_minutes"),
            "effective_timestep_minutes": screen_manifest.get("effective_timestep_minutes"),
            "git_commit": screen_manifest.get("git_commit"),
            "git_dirty": screen_manifest.get("git_dirty"),
            "history_steps": screen_manifest.get("history_steps"),
        },
        "verdict": {
            "integration_factor_hours": factor,
            "on_repaired_basis": (factor is not None and abs(factor - 1.0) < 0.01),
            "trajectory_identical_to_matrix": (
                diffs["observations"] == 0
                and diffs["applied_actions"] == 0
                and diffs["requested_actions"] == 0
            ),
        },
    }

    text = json.dumps(out, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
        print(f"wrote {args.out}")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
