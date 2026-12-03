#!/usr/bin/env python3
"""Derive the provenance/time-base facts for the LLM-screen (M2a/M2b) legs.

The paper's matrix numbers now come from the 382 bundle (corrected 1-hour
effective basis).  The screen legs were produced earlier, under the
pre-repair adapter.  This script derives, from the artifacts themselves
(no number is hand-typed):

  * how many cells each screen leg has,
  * which `timestep_minutes` / `effective_timestep_minutes` the manifests
    record,
  * the simulated window each cell actually covers, read from the cell's own
    trajectory clock,
  * the energy accounting factor the cell's bill was integrated with,
  * which git commits the screen cells were produced at, versus the
    reviewed commit of the released 382 bundle.

Two different quantities must not be confused:

  * the **simulated window** is how much simulated time the run covered.  It
    is read from the artifact's trajectory timestamps (`timestamp_minutes`),
    because that is the clock the simulator actually advanced.  On this
    hourly dataset the screen cells cover 24 h even though their manifests
    record `timestep_minutes=15`.
  * the **energy accounting factor** is the step length the cost/energy
    layer multiplied kW by.  Before the repair it was the raw
    `timestep_minutes` (0.25 h) even though the dataset steps hourly, which
    understated every kWh and the energy-priced part of every bill by 4x.
    The demand charge is a power-based charge and was never affected.

Output: JSON + a LaTeX-ready sentence fragment for the paper.
"""

from __future__ import annotations

import argparse
import gzip
import json
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BUNDLE_381 = Path("/home/user/OpenBot/Shared/paper_artifacts_381")
BUNDLE_382 = Path("/home/user/OpenBot/Shared/paper_artifacts_382")
BUNDLE_383 = Path("/home/user/OpenBot/Shared/paper_artifacts_383")

SCREEN_LEGS = ("m2a", "m2b", "m2a_contaminated_429", "m2b_contaminated_429")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument(
        "--out",
        action="append",
        default=[],
        help="output JSON path (repeatable); default: the committed facts file",
    )
    p.add_argument(
        "--leg-source",
        action="append",
        default=[],
        metavar="LEG=BUNDLE_KEY",
        help=(
            "which bundle a screen leg is read from "
            "(BUNDLE_KEY in 381/382/383); default: m2a from 383 when it exists, "
            "every other leg from 381"
        ),
    )
    return p.parse_args()


def leg_sources(overrides: list[str]) -> dict:
    """Map each screen leg to the bundle key it is read from."""
    sources = {}
    for item in overrides:
        leg, _, key = item.partition("=")
        if not leg or not key:
            raise SystemExit(f"--leg-source expects LEG=BUNDLE_KEY, got {item!r}")
        sources[leg] = key
    for leg in SCREEN_LEGS:
        if leg in sources:
            continue
        # The default is the legacy 381 leg.  A rerun leg is only switched in
        # explicitly (--leg-source m2a=383), never because a directory happens
        # to exist: an in-flight or partial leg must not silently replace the
        # released evidence.
        sources[leg] = "381"
    return sources


def bundle_for(key: str) -> Path:
    return {"381": BUNDLE_381, "382": BUNDLE_382, "383": BUNDLE_383}[key]


def trajectory_clock(cell: Path) -> tuple[int | None, int | None, int | None]:
    """(first_ts_minutes, last_ts_minutes, rows) from the cell's trajectory.

    Handles both the plain `.jsonl` (381 bundle) and the gzipped
    `.jsonl.gz` (382/383 bundles) forms.  Returns (None, None, None) when the
    cell ships no trajectory.
    """
    plain = cell / "trajectories.jsonl"
    gz = cell / "trajectories.jsonl.gz"
    if plain.is_file():
        lines = plain.read_text(encoding="utf-8", errors="ignore").splitlines()
    elif gz.is_file():
        with gzip.open(gz, "rt", encoding="utf-8", errors="ignore") as fh:
            lines = [ln for ln in fh.read().splitlines() if ln.strip()]
    else:
        return None, None, None
    lines = [ln for ln in lines if ln.strip()]
    if not lines:
        return None, None, None
    try:
        first = json.loads(lines[0]).get("timestamp_minutes")
        last = json.loads(lines[-1]).get("timestamp_minutes")
    except json.JSONDecodeError:
        return None, None, len(lines)
    return first, last, len(lines)


def simulated_window_hours(cell: Path, manifest: dict) -> tuple[float | None, str]:
    """Hours of simulated time the cell covered, and where that came from.

    Preferred source is the artifact's own trajectory clock.  The manifest's
    `effective_timestep_minutes` is used when the cell records it (the
    adapter's effective step is the dataset-native simulated clock); a
    pre-repair cell that records only `timestep_minutes` falls back to the
    trajectory, because `timestep_minutes` is the accounting factor there,
    not the simulation clock.
    """
    eff = manifest.get("effective_timestep_minutes")
    steps = manifest.get("history_steps")
    first, last, rows = trajectory_clock(cell)
    if first is not None and last is not None and rows and rows > 1:
        step = (last - first) / float(rows - 1)
        if step > 0:
            return (last + step) / 60.0, "trajectory_timestamp_minutes"
    if eff and steps:
        return steps * eff / 60.0, "manifest_effective_timestep_minutes"
    return None, "unavailable"


def scan(leg: str, bundle_key: str) -> dict:
    bundle = bundle_for(bundle_key)
    cells = []
    for cell in sorted((bundle / leg).glob("*/*/")):
        mpath = cell / "manifest.json"
        if not mpath.is_file():
            continue
        m = json.loads(mpath.read_text(encoding="utf-8"))
        window, window_source = simulated_window_hours(cell, m)
        eff = m.get("effective_timestep_minutes")
        raw = m.get("timestep_minutes")
        steps = m.get("history_steps")
        # The factor the energy/cost layer actually multiplied kW by.
        accounting = (eff if eff is not None else raw)
        cells.append(
            {
                "cell": cell.name,
                "timestep_minutes": raw,
                "effective_timestep_minutes": eff,
                "history_steps": steps,
                "git_commit": m.get("git_commit"),
                "git_dirty": m.get("git_dirty"),
                "packages_citylearn": (m.get("packages") or {}).get("citylearn"),
                "simulated_window_hours": window,
                "simulated_window_source": window_source,
                "energy_accounting_factor_hours": (
                    accounting / 60.0 if accounting else None
                ),
            }
        )

    def window_stats(key):
        vals = [c[key] for c in cells if c.get(key) is not None]
        return {
            "min": min(vals) if vals else None,
            "max": max(vals) if vals else None,
            "values": dict(Counter(vals)),
        }

    def commit_stats():
        return dict(Counter(c["git_commit"] for c in cells))

    return {
        "leg": leg,
        "bundle": bundle_key,
        "cells": len(cells),
        "timestep_minutes_values": dict(Counter(c["timestep_minutes"] for c in cells)),
        "effective_timestep_minutes_values": dict(
            Counter(c["effective_timestep_minutes"] for c in cells)
        ),
        "cells_with_effective_timestep": sum(
            1 for c in cells if c["effective_timestep_minutes"] is not None
        ),
        "history_steps_values": dict(Counter(c["history_steps"] for c in cells)),
        "git_commits": commit_stats(),
        "git_dirty_values": dict(Counter(c["git_dirty"] for c in cells)),
        "citylearn_versions": dict(Counter(c["packages_citylearn"] for c in cells)),
        "simulated_window_hours": window_stats("simulated_window_hours"),
        "simulated_window_source": dict(
            Counter(c["simulated_window_source"] for c in cells)
        ),
        "energy_accounting_factor_hours": window_stats(
            "energy_accounting_factor_hours"
        ),
    }


def matrix_basis(leg: str) -> dict:
    """The basis recorded by the released 382 matrix legs (for contrast)."""
    seen = Counter()
    steps = Counter()
    for cell in sorted((BUNDLE_382 / "matrix" / leg).glob("*/*/")):
        mpath = cell / "manifest.json"
        if not mpath.is_file():
            continue
        m = json.loads(mpath.read_text(encoding="utf-8"))
        seen[(m.get("timestep_minutes"), m.get("effective_timestep_minutes"))] += 1
        steps[m.get("history_steps")] += 1
    return {
        "leg": leg,
        "(timestep_minutes, effective_timestep_minutes)": {
            f"{k[0]}/{k[1]}": v for k, v in seen.items()
        },
        "history_steps": dict(steps),
    }


def latex_fragment(facts: dict) -> str:
    """LaTeX-ready sentence fragment, assembled from the derived facts."""
    m2a = facts["screen_legs"]["m2a"]
    m2b = facts["screen_legs"]["m2b"]
    pool = facts["matrix_legs_382"]["pool_tou"]
    p_steps = sorted(pool["history_steps"])[0]
    p_basis = list(pool["(timestep_minutes, effective_timestep_minutes)"].keys())[0]

    def leg_sentence(leg: dict, label: str) -> str:
        a_h = leg["simulated_window_hours"]["min"]
        b_h = leg["simulated_window_hours"]["max"]
        acc = leg["energy_accounting_factor_hours"]["values"]
        if a_h is None or b_h is None:
            return (
                f"the {label} leg has no complete cell yet "
                f"({leg['cells']} cells present)"
            )
        span = f"{a_h:g}" if a_h == b_h else f"{a_h:g}--{b_h:g}"
        acc_txt = ", ".join(f"{k:g} h" for k in sorted(acc))
        if leg["cells_with_effective_timestep"]:
            return (
                f"the {label} leg's {leg['cells']} cells record "
                f"\\texttt{{effective\\_timestep\\_minutes}} and cover "
                f"{span} h of simulated time with a {acc_txt} energy accounting factor"
            )
        return (
            f"the {label} leg's {leg['cells']} cells record "
            f"\\texttt{{timestep\\_minutes=15}} and no "
            f"\\texttt{{effective\\_timestep\\_minutes}}, yet their "
            f"{sorted(leg['history_steps_values'])[0]}-step horizons cover "
            f"{span} h of simulated time (the trajectory clock advances "
            f"60 min per step) while the energy-priced part of their bills was "
            f"integrated with a {acc_txt} factor"
        )

    return (
        leg_sentence(m2a, "M2a")
        + "; "
        + leg_sentence(m2b, "M2b")
        + f"; the released matrix legs record a {p_steps}-step "
        f"({p_basis.split('/')[1]} min effective) basis."
    )


def main() -> int:
    args = parse_args()
    outs = [Path(p) for p in args.out] or [
        REPO / "docs" / "reviewer_response" / "screen_basis_facts.json"
    ]
    sources = leg_sources(args.leg_source)
    reviewed = json.loads(
        (BUNDLE_382 / "BUNDLE_MANIFEST.json").read_text(encoding="utf-8")
    )["reviewed_commit"]

    facts = {
        "note": (
            "Derived from the artifacts' own manifests and trajectory clocks; "
            "no value is hand-typed. `simulated_window_hours` is the time the "
            "simulator actually advanced (read from `timestamp_minutes`); "
            "`energy_accounting_factor_hours` is the step length the "
            "energy/cost layer multiplied kW by. The two differ for the "
            "pre-repair screen legs, whose energy-priced bills are therefore "
            "understated 4-fold while their demand charge is not."
        ),
        "reviewed_commit_382_bundle": reviewed,
        "screen_leg_sources": sources,
        "screen_legs": {
            leg: scan(leg, sources[leg]) for leg in SCREEN_LEGS
        },
        "matrix_legs_382": {leg: matrix_basis(leg) for leg in ("pool_tou", "lmp", "p2p")},
    }

    for out in outs:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(facts, indent=2), encoding="utf-8")
        print(f"wrote {out}")
    print(json.dumps(facts, indent=2))
    print()
    print("--- LaTeX-ready ---")
    print(latex_fragment(facts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
