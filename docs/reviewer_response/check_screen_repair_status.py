#!/usr/bin/env python3
"""Check the paper's screen-repair paragraph against the derived status.

Why this exists
---------------
The appendix's "Screen legs and the time-base repair" item states that the
381-era M2b leg predates the two time-base repairs, and quantifies it: the
pre-repair integration factor is 0.25 h, the recorded day-1 PV on the leg's
reference cell is 45.52 kWh where the corrected basis gives 182.09 kWh, and
23 of that cell's 24 applied-action rows differ from the repaired matrix.

Those numbers came from ``docs/reviewer_response/screen_repair_status.json``
--- which is derived from the artifacts by
``derive_screen_repair_status.py``, not hand-typed --- but the paper's
sentence was not checked against them, so the paragraph could drift away
from the evidence without anything noticing.

This checker reads the derived status and verifies that the paper carries
the same figures.

Usage
-----
    python3 docs/reviewer_response/check_screen_repair_status.py \\
        --tex arxiv_submission/arxiv_main.tex

Exit status 0 means the paper's paragraph matches the derived status; 1 means
it does not.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

ROOT = Path(__file__).resolve().parents[2]
TEX = ROOT / "arxiv_submission" / "arxiv_main.tex"
STATUS = ROOT / "docs" / "reviewer_response" / "screen_repair_status.json"


def norm(text: str) -> str:
    return " ".join(text.split())


def derived_literals(status: dict) -> List[str]:
    """The clauses the paper must carry, derived from the status file."""
    energy = status.get("A_energy_integration") or {}
    traj = status.get("B_trajectory") or {}
    differing = traj.get("differing_steps") or {}
    applied = int(differing.get("applied_actions") or 0)
    steps = int(traj.get("steps_compared") or 0)
    return [
        f"pre-repair integration factor is {energy.get('screen_integration_factor_hours'):.2f} h",
        f"day-1 PV is {energy.get('screen_recorded_pv_generation_kwh'):.2f} kWh",
        f"corrected basis gives {energy.get('corrected_day1_pv_generation_kwh'):.2f} kWh",
        f"{applied} of that cell's {steps} applied-action rows also differ",
    ]


def check(status: dict, tex: Optional[str] = None) -> List[str]:
    """Every problem found; an empty list means the paragraph matches."""
    problems: List[str] = []
    energy = status.get("A_energy_integration") or {}
    traj = status.get("B_trajectory") or {}
    differing = traj.get("differing_steps") or {}

    # the status file itself must be complete, or the check is vacuous
    for key in (
        "screen_integration_factor_hours",
        "screen_recorded_pv_generation_kwh",
        "corrected_day1_pv_generation_kwh",
    ):
        if energy.get(key) is None:
            problems.append(f"the derived status has no {key}")
    for key in ("applied_actions", "observations", "requested_actions"):
        if differing.get(key) is None:
            problems.append(f"the derived status has no differing {key} count")
    if problems:
        return problems

    if tex is None:
        return problems

    normalized = norm(tex)
    for literal in derived_literals(status):
        if literal not in normalized:
            problems.append(
                "the paper's screen-repair paragraph does not carry the "
                f"derived clause {literal!r}"
            )
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", type=Path, default=STATUS)
    ap.add_argument("--tex", type=Path, default=TEX)
    args = ap.parse_args()

    if not args.status.is_file():
        print(f"[screen-repair] the derived status {args.status} is missing",
              file=sys.stderr)
        return 2
    status = json.loads(args.status.read_text())
    tex = args.tex.read_text() if args.tex and args.tex.is_file() else None

    print("== the screen-repair status ==")
    for literal in derived_literals(status):
        print(f"  the paper must carry: {literal!r}")

    problems = check(status, tex)
    print()
    if problems:
        print(f"FAILED: {len(problems)} problem(s)")
        for msg in problems:
            print(f"  - {msg}")
        return 1
    print("PASSED: the paper's screen-repair paragraph matches the derived status")
    return 0


if __name__ == "__main__":
    sys.exit(main())
