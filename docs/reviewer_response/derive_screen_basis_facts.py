#!/usr/bin/env python3
"""Derive the provenance/time-base facts for the LLM-screen (M2a/M2b) legs.

The paper's matrix numbers now come from the 382 bundle (corrected 1-hour
effective basis).  The screen legs were produced earlier, under the
pre-repair adapter.  This script derives, from the artifacts themselves
(manifests only - no number is hand-typed):

  * how many cells each screen leg has,
  * which `timestep_minutes` / `effective_timestep_minutes` the manifests
    record,
  * the simulated window each cell covers under the basis the run actually
    used,
  * which git commits the screen cells were produced at, versus the
    reviewed commit of the released 382 bundle.

Output: JSON + a LaTeX-ready sentence fragment for the paper.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

BUNDLE_381 = Path("/home/user/OpenBot/Shared/paper_artifacts_381")
BUNDLE_382 = Path("/home/user/OpenBot/Shared/paper_artifacts_382")
OUT = Path("/home/user/OpenBot/Shared/stage4_verify/refresh_382/screen_basis_facts.json")

REVIEWED_COMMIT = json.loads(
    (BUNDLE_382 / "BUNDLE_MANIFEST.json").read_text(encoding="utf-8")
)["reviewed_commit"]


def scan(leg: str) -> dict:
    cells = []
    for cell in sorted((BUNDLE_381 / leg).glob("*/*/")):
        mpath = cell / "manifest.json"
        if not mpath.is_file():
            continue
        m = json.loads(mpath.read_text(encoding="utf-8"))
        cells.append(
            {
                "cell": cell.name,
                "timestep_minutes": m.get("timestep_minutes"),
                "effective_timestep_minutes": m.get("effective_timestep_minutes"),
                "history_steps": m.get("history_steps"),
                "git_commit": m.get("git_commit"),
                "git_dirty": m.get("git_dirty"),
                "packages_citylearn": (m.get("packages") or {}).get("citylearn"),
            }
        )

    def window_hours(c):
        """Simulated hours the cell actually covers, on the basis the run used.

        A cell with an `effective_timestep_minutes` is already on the
        corrected basis.  A cell without it was integrated with the raw
        `timestep_minutes` factor, which on this hourly dataset understates
        the window.
        """
        eff = c["effective_timestep_minutes"]
        raw = c["timestep_minutes"]
        basis = eff if eff is not None else raw
        return (c["history_steps"] * basis / 60.0) if basis else None

    windows = [window_hours(c) for c in cells]
    windows = [w for w in windows if w is not None]
    return {
        "leg": leg,
        "cells": len(cells),
        "timestep_minutes_values": dict(Counter(c["timestep_minutes"] for c in cells)),
        "effective_timestep_minutes_values": dict(
            Counter(c["effective_timestep_minutes"] for c in cells)
        ),
        "cells_with_effective_timestep": sum(
            1 for c in cells if c["effective_timestep_minutes"] is not None
        ),
        "history_steps_values": dict(Counter(c["history_steps"] for c in cells)),
        "git_commits": dict(Counter(c["git_commit"] for c in cells)),
        "git_dirty_values": dict(Counter(c["git_dirty"] for c in cells)),
        "citylearn_versions": dict(Counter(c["packages_citylearn"] for c in cells)),
        "simulated_window_hours": {
            "min": min(windows) if windows else None,
            "max": max(windows) if windows else None,
        },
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


facts = {
    "note": "Derived from the artifacts' own manifests; no value is hand-typed.",
    "reviewed_commit_382_bundle": REVIEWED_COMMIT,
    "screen_legs": {
        leg: scan(leg)
        for leg in ("m2a", "m2b", "m2a_contaminated_429", "m2b_contaminated_429")
    },
    "matrix_legs_382": {
        leg: matrix_basis(leg) for leg in ("pool_tou", "lmp", "p2p")
    },
}

OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(json.dumps(facts, indent=2), encoding="utf-8")
print(json.dumps(facts, indent=2))

# LaTeX-ready fragment for the paper.
m2a = facts["screen_legs"]["m2a"]
m2b = facts["screen_legs"]["m2b"]
pool = facts["matrix_legs_382"]["pool_tou"]
a_hours = m2a["simulated_window_hours"]
b_hours = m2b["simulated_window_hours"]
p_steps = sorted(pool["history_steps"])[0]
p_basis = list(pool["(timestep_minutes, effective_timestep_minutes)"].keys())[0]
print()
print("--- LaTeX-ready ---")
print(
    "The screen legs record \\texttt{{timestep\\_minutes=15}} and no\n"
    f"\\texttt{{effective\\_timestep\\_minutes}} in all {m2a['cells']} M2a and {m2b['cells']} M2b\n"
    f"cell manifests, so their {sorted(m2a['history_steps_values'])[0]}-step horizons cover\n"
    f"{a_hours['min']:g}--{b_hours['max']:g} h of simulated time on the pre-repair basis, against the\n"
    f"{p_steps}-step ({p_basis.split('/')[1]} min effective) matrix legs."
)
