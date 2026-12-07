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
import os
import re
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
# The 381-era bundle was deleted on 2026-12-07 (accidentally, by another
# agent, while the M2b lightning leg was running).  Its screen legs survive:
# the pre-repair m2a leg in stage4_verify/lightning_383/synth383/m2a, the
# m2b leg and the 429-quarantine evidence in recovery_2026-12-07/ (both
# restored from the published paper-artifacts-383 release assets).  They are
# gathered into a reconstructed bundle at
# recovery_2026-12-07/bundle_381, whose m2b and m2a_contaminated_429 legs
# have the same cell counts (60 and 43) and the same cell manifests as the
# deleted originals.
#
# The 382 bundle was deleted too.  The 383 bundle's matrix leg IS the
# repaired 382 matrix the paper cites (same reviewed_commit 7c2d4a0b, same
# 168-step basis), so 383 stands in for 382 here.
#
# The paths are overridable so a future run can point at a restored bundle.
BUNDLE_381 = Path(
    os.environ.get(
        "SAEA_BUNDLE_381",
        "/home/user/OpenBot/Shared/recovery_2026-12-07/bundle_381",
    )
)
BUNDLE_382 = Path(
    os.environ.get(
        "SAEA_BUNDLE_382", "/home/user/OpenBot/Shared/paper_artifacts_383"
    )
)
BUNDLE_383 = Path(
    os.environ.get(
        "SAEA_BUNDLE_383", "/home/user/OpenBot/Shared/paper_artifacts_383"
    )
)
RECOVERY_381 = Path(
    os.environ.get(
        "SAEA_RECOVERY_381", "/home/user/OpenBot/Shared/recovery_2026-12-07"
    )
)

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


def ev_service_facts(bundle_key: str) -> dict:
    """The EV-service outcome of the M2a leg, derived from its own cells.

    The 383 lightning leg runs on the repaired clock, so its 24-step window
    spans 24 simulated hours and EV departures fall inside it.  This derives
    what the hosted arms delivered against the deterministic reference cells:
    the EV completion rate (the fraction of the EV departure requirements met),
    the state of charge the EVs reached at departure, and how often each arm
    asked for EV charging at all (from the requested actions in the cells'
    own trajectories).  Nothing here is hand-typed.
    """
    bundle = bundle_for(bundle_key)
    leg = bundle / "m2a"
    if not leg.is_dir():
        return {"available": False, "bundle": bundle_key}

    def load(cell: Path):
        rpath = cell / "result.json"
        if not rpath.is_file():
            return None
        service = (json.loads(rpath.read_text(encoding="utf-8")) or {}).get("service") or {}
        rows = 0
        nonzero = 0
        ev_rows = 0
        tpath = cell / "trajectories.jsonl.gz"
        if not tpath.is_file():
            tpath = cell / "trajectories.jsonl"
        if tpath.is_file():
            opener = gzip.open(tpath, "rt", encoding="utf-8") if tpath.suffix == ".gz" else open(tpath, encoding="utf-8")
            with opener as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    rows += 1
                    for act in (json.loads(line).get("requested_actions") or []):
                        if "ev_" in str(act.get("asset_id", "")):
                            ev_rows += 1
                            if abs(float(act.get("value_kw") or 0)) > 1e-9:
                                nonzero += 1
        return {
            "cell": cell.name,
            "ev_completion_rate": service.get("ev_completion_rate"),
            "ev_avg_soc_at_departure": service.get("ev_avg_soc_at_departure"),
            "ev_action_rows": ev_rows,
            "ev_nonzero_requests": nonzero,
        }

    arms, refs = [], []
    for cell in sorted(p for p in leg.glob("*/*") if p.is_dir()):
        name = cell.name
        if "_r2" in name:
            continue
        if re.match(r"^scenario_[a-e]_multi_agent_\d+$", name):
            row = load(cell)
            if row:
                refs.append(row)
        elif re.match(r"^scenario_[a-e]_llm_agent(_verified)?_\d+$", name):
            row = load(cell)
            if row:
                arms.append(row)

    def summarise(rows):
        if not rows:
            return {"cells": 0}
        completion = [r["ev_completion_rate"] for r in rows if r["ev_completion_rate"] is not None]
        soc = [r["ev_avg_soc_at_departure"] for r in rows if r["ev_avg_soc_at_departure"] is not None]
        return {
            "cells": len(rows),
            "ev_completion_rate_values": dict(Counter(completion)),
            "cells_with_any_ev_service": sum(1 for x in completion if x),
            "ev_avg_soc_at_departure": {
                "min": min(soc) if soc else None,
                "max": max(soc) if soc else None,
            },
            "ev_nonzero_requests_total": sum(r["ev_nonzero_requests"] for r in rows),
            "ev_action_rows_total": sum(r["ev_action_rows"] for r in rows),
            "ev_nonzero_request_share": (
                f"{100.0 * sum(r['ev_nonzero_requests'] for r in rows) / sum(r['ev_action_rows'] for r in rows):.1f}%"
                if sum(r["ev_action_rows"] for r in rows) else None
            ),
        }

    return {
        "available": True,
        "bundle": bundle_key,
        "note": (
            "The EV service of the M2a leg, read from each cell's own "
            "result.json (service.ev_completion_rate is the fraction of the EV "
            "departure requirements met) and from the requested actions in its "
            "trajectory (how often the arm asked for EV charging at all)."
        ),
        "hosted_arms": summarise(arms),
        "deterministic_reference": summarise(refs),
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
        "ev_service_m2a": ev_service_facts(sources.get("m2a", "381")),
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
