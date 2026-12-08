#!/usr/bin/env python3
"""Check the paper's CityLearn-version claim against the parity audit.

Why this exists
---------------
The appendix states that "all reported results were produced under CityLearn
v3.8.1", and backs that with a 62-cell paired audit: a maximum relative cost
difference of ``1.58 x 10^-5 %`` between 3.0.2 and 3.8.1, with identical
EV-completion and failure histories.  Those numbers had **no repo checker**:
they were read once from a report outside the repository and then typed into
the paper, so they could not drift back into disagreement with the audit
without anything noticing.

The audit's own machine-readable snapshots are the source:

* ``compare_all_snapshot.json``  -- the authoritative deterministic set (28
  paired cells), and the rejected 200-cell set with its reason;
* ``compare_legs_snapshot.json`` -- the research legs (34 paired cells).

So the paper's numbers are derived here from those snapshots, not retyped.

The checker also enforces the *scope* statement: every leg the paper's
version claim covers must be present in the audit, and the audit's own
"rejected set" must stay rejected (the paper must not quote its 29.6 % gap).

Usage
-----
    python3 docs/reviewer_response/check_version_audit.py \\
        --parity-dir /home/user/OpenBot/Shared/saea-381-fullepisode-storage/parity \\
        --tex arxiv_submission/arxiv_main.tex

Exit status 0 means every version claim holds; 1 means one does not.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parents[2]
TEX = ROOT / "arxiv_submission" / "arxiv_main.tex"

DEFAULT_PARITY = Path("/home/user/OpenBot/Shared/saea-381-fullepisode-storage/parity")

# The legs the paper's version claim covers.
CLAIMED_LEGS = ("lmp", "null", "p2p")


def _norm(text: str) -> str:
    return " ".join(text.split())


def load_snapshots(parity: Path) -> Dict[str, dict]:
    all_path = parity / "compare_all_snapshot.json"
    legs_path = parity / "compare_legs_snapshot.json"
    for path in (all_path, legs_path):
        if not path.is_file():
            raise FileNotFoundError(f"the parity snapshot {path} is missing")
    return {
        "all": json.loads(all_path.read_text()),
        "legs": json.loads(legs_path.read_text()),
    }


def audit(snapshots: Dict[str, dict]) -> dict:
    """The audit's own facts: the cell count, the bound and the identities."""
    authoritative = snapshots["all"]["authoritative"]
    legs = snapshots["legs"]

    pairs_all = authoritative.get("pairs") or []
    pairs_legs = legs.get("pairs") or []
    pairs = pairs_all + pairs_legs

    # The maximum relative cost difference, as a percentage.
    max_pct = max(
        float(authoritative.get("cost_rel_diff_max_pct") or 0.0),
        float(legs.get("cost_rel_diff_max_pct") or 0.0),
    )

    # The identities the paper claims: EV completion and the failure history.
    ev_mismatches = []
    failure_mismatches = []
    for pair in pairs:
        fields = pair.get("fields") or {}
        ev = fields.get("service.ev_completion_rate") or {}
        if ev.get("abs_diff"):
            ev_mismatches.append(pair.get("run_id"))
        failure = fields.get("artifact.failure_history.json") or {}
        if failure.get("identical") is False:
            failure_mismatches.append(pair.get("run_id"))

    by_leg = legs.get("by_leg") or {}

    return {
        "cells": int(authoritative.get("paired_cells") or 0)
        + int(legs.get("paired_cells") or 0),
        "cells_all": int(authoritative.get("paired_cells") or 0),
        "cells_legs": int(legs.get("paired_cells") or 0),
        "unpaired": int(authoritative.get("unpaired_cells") or 0)
        + int(legs.get("unpaired_cells") or 0),
        "max_rel_pct": max_pct,
        "pairs": len(pairs),
        "ev_mismatches": ev_mismatches,
        "failure_mismatches": failure_mismatches,
        "by_leg": {k: v.get("cells") for k, v in by_leg.items()},
        "rejected": snapshots["all"].get("rejected_set") or {},
    }


def derived_literals(a: dict) -> List[str]:
    """The clauses the paper must carry, derived from the audit."""
    # 1.58 x 10^-5 % -- the audit's bound, written the paper's way.
    exponent = 0
    scaled = a["max_rel_pct"]
    while scaled >= 10:
        scaled /= 10
        exponent += 1
    while scaled < 1:
        scaled *= 10
        exponent -= 1
    mantissa = f"{scaled:.2f}"
    if exponent == 0:
        bound = mantissa
    else:
        bound = f"{mantissa} \\times 10^{{{exponent}}}"
    # the setup section rounds the same bound to one decimal; both forms are
    # the audit's number, so both are required to be present
    rounded = f"{scaled:.1f}"
    return [
        f"{a['cells']}-cell paired audit",
        f"${bound}$\\%",
        f"${rounded} \\times 10^{{{exponent}}}$\\%",
    ]


def check(parity: Path, tex: Optional[str] = None) -> List[str]:
    """Every problem found; an empty list means every claim holds."""
    problems: List[str] = []
    snapshots = load_snapshots(parity)
    a = audit(snapshots)

    # 1. the audit's own consistency
    if a["unpaired"]:
        problems.append(
            f"{a['unpaired']} unpaired cell(s) in the audit: the paper calls it "
            "a paired audit"
        )
    if a["pairs"] != a["cells"]:
        problems.append(
            f"the audit reports {a['cells']} paired cells but carries "
            f"{a['pairs']} pair(s)"
        )
    for leg in CLAIMED_LEGS:
        if not a["by_leg"].get(leg):
            problems.append(
                f"the paper's version claim covers the {leg!r} leg, but the "
                "audit carries no such leg"
            )
    if a["ev_mismatches"]:
        problems.append(
            f"EV completion differs in {len(a['ev_mismatches'])} pair(s): "
            f"{a['ev_mismatches'][:3]}"
        )
    if a["failure_mismatches"]:
        problems.append(
            f"the failure history differs in {len(a['failure_mismatches'])} "
            f"pair(s): {a['failure_mismatches'][:3]}"
        )

    # 2. the rejected set must stay rejected
    rejected = a["rejected"]
    rejected_gap = (rejected.get("summary") or {}).get("cost_rel_diff_max")
    if rejected_gap and rejected_gap > 0.1:
        if tex is not None:
            for marker in ("29.6", "29.65", "29.647"):
                if marker in _norm(tex):
                    problems.append(
                        f"the paper quotes the rejected set's gap ({marker}%), "
                        "which the audit rejects as a code difference, not a "
                        "CityLearn effect"
                    )

    # 3. the paper must carry the derived numbers
    if tex is not None:
        normalized = _norm(tex)
        for literal in derived_literals(a):
            if literal not in normalized:
                problems.append(
                    f"the paper does not carry the derived version-audit "
                    f"clause {literal!r}"
                )
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--parity-dir", type=Path, default=DEFAULT_PARITY)
    ap.add_argument("--tex", type=Path, default=TEX)
    args = ap.parse_args()

    parity = args.parity_dir.resolve()
    if not parity.is_dir():
        print(
            f"[version-audit] the parity evidence {parity} is not on this machine",
            file=sys.stderr,
        )
        return 2

    snapshots = load_snapshots(parity)
    a = audit(snapshots)
    print("== the CityLearn version audit ==")
    print(
        f"  paired cells: {a['cells']} ({a['cells_all']} deterministic + "
        f"{a['cells_legs']} research legs), unpaired: {a['unpaired']}"
    )
    print(f"  max relative cost difference: {a['max_rel_pct']:.6e} %")
    print(f"  EV-completion mismatches: {len(a['ev_mismatches'])}")
    print(f"  failure-history mismatches: {len(a['failure_mismatches'])}")
    print(f"  legs covered: {', '.join(sorted(a['by_leg']))}")
    print(f"  the paper must carry: {derived_literals(a)}")

    tex = args.tex.read_text() if args.tex and args.tex.is_file() else None
    problems = check(parity, tex=tex)
    print()
    if problems:
        print(f"FAILED: {len(problems)} problem(s)")
        for msg in problems:
            print(f"  - {msg}")
        return 1
    print("PASSED: the paper's CityLearn-version claim matches the audit")
    return 0


if __name__ == "__main__":
    sys.exit(main())
