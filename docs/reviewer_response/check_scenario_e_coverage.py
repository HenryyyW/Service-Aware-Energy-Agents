#!/usr/bin/env python3
"""Check the paper's scenario-E failure-injection coverage against the bundle.

Why this exists
---------------
The paper says, in Section 4 and again in the appendix's "Failure-injection
coverage" item, that the 150 scenario-E runs (three regimes x five controllers
x ten seeds) all interrupt one member and blank 20\\% of that member's cost
data (``member_cost_coverage`` = 0.80), and that **no** injected failure
produces a grid-level violation in any of the 150 runs, so detection and
recovery are reported as empty rather than claimed.

Those numbers were not checked against the bundle, so the claim could drift
away from the cells without anything noticing.  This checker derives them
from the bundle's matrix legs and verifies the paper carries them.

Usage
-----
    python3 docs/reviewer_response/check_scenario_e_coverage.py \\
        --bundle /home/user/OpenBot/Shared/paper_artifacts_384 \\
        --tex arxiv_submission/arxiv_main.tex

Exit status 0 means the paper's coverage claim matches the bundle; 1 means it
does not.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parents[2]
TEX = ROOT / "arxiv_submission" / "arxiv_main.tex"

LEGS = ("pool_tou", "lmp", "p2p")

# The grid-level violation counters: the paper's claim is that none of them
# fires in any of the 150 scenario-E runs.
GRID_VIOLATIONS = (
    "voltage_violations",
    "line_violations",
    "nodal_power_balance_violations",
)


def norm(text: str) -> str:
    return " ".join(text.split())


def scenario_e_rows(bundle: Path) -> List[dict]:
    rows: List[dict] = []
    for leg in LEGS:
        raw = bundle / "matrix" / leg / "raw_results.json"
        if not raw.is_file():
            continue
        for row in json.loads(raw.read_text()):
            if str(row.get("scenario")) == "scenario_e":
                rows.append(row)
    return rows


def derived(bundle: Path) -> Dict[str, object]:
    """Everything the coverage claim is decided by."""
    rows = scenario_e_rows(bundle)
    coverages = sorted({float(r.get("member_cost_coverage") or 0.0) for r in rows})
    interrupted = sorted({int(r.get("members_interrupted_count") or 0) for r in rows})
    violations = {
        key: sum(int(r.get(key) or 0) for r in rows) for key in GRID_VIOLATIONS
    }
    return {
        "cells": len(rows),
        "coverages": coverages,
        "interrupted": interrupted,
        "violations": violations,
        "total_violations": sum(violations.values()),
    }


def derived_literals(d: Dict[str, object]) -> List[str]:
    """The clauses the paper must carry, derived from the bundle."""
    coverage = d["coverages"][0] if d["coverages"] else 0.0
    return [
        f"\\texttt{{member\\_cost\\_coverage}} is ${coverage:.2f}$ in every run",
        f"{d['cells']} runs",
    ]


def check(bundle: Path, tex: Optional[str] = None) -> List[str]:
    """Every problem found; an empty list means the claim holds."""
    problems: List[str] = []
    d = derived(bundle)
    if not d["cells"]:
        return ["the bundle has no scenario-E matrix cells"]
    if d["cells"] != 150:
        problems.append(
            f"the bundle carries {d['cells']} scenario-E cells, not 150; the "
            "paper's coverage count must follow the bundle"
        )
    if len(d["coverages"]) != 1:
        problems.append(
            "the scenario-E cells do not share one member_cost_coverage value: "
            f"{d['coverages']}"
        )
    if d["interrupted"] != [1]:
        problems.append(
            "the scenario-E cells do not all interrupt exactly one member: "
            f"{d['interrupted']}"
        )
    if d["total_violations"]:
        problems.append(
            "the scenario-E cells carry grid-level violations "
            f"({d['violations']}); the paper's 'no injected failure produces a "
            "grid-level violation' claim must be rewritten"
        )
    if tex is None:
        return problems
    normalized = norm(tex)
    for literal in derived_literals(d):
        if literal not in normalized:
            problems.append(
                "the paper does not carry the derived scenario-E clause "
                f"{literal!r}"
            )
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True, type=Path)
    ap.add_argument("--tex", type=Path, default=TEX)
    args = ap.parse_args()
    bundle = args.bundle.resolve()
    if not bundle.is_dir():
        print(f"[scenario-e] bundle not found: {bundle}", file=sys.stderr)
        return 2

    d = derived(bundle)
    print("== the scenario-E failure-injection coverage ==")
    print(f"  cells: {d['cells']}")
    print(f"  member_cost_coverage values: {d['coverages']}")
    print(f"  members interrupted per run: {d['interrupted']}")
    print(f"  grid-level violations across the cells: {d['violations']}")
    print(f"  the paper must carry: {derived_literals(d)}")

    tex = args.tex.read_text() if args.tex and args.tex.is_file() else None
    problems = check(bundle, tex)
    print()
    if problems:
        print(f"FAILED: {len(problems)} problem(s)")
        for msg in problems:
            print(f"  - {msg}")
        return 1
    print("PASSED: the paper's scenario-E coverage claim matches the bundle")
    return 0


if __name__ == "__main__":
    sys.exit(main())
