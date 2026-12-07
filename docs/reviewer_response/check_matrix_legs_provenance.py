#!/usr/bin/env python3
"""Check the paper's matrix legs-of-record provenance claim against the bundle.

The paper's main text says (Section 3, "legs of record"):

    "The legs of record are the complete three-regime re-run executed
     <date> at the reviewed commit <commit> under CityLearn v3.8.1
     (every manifest git_dirty=false and packages.citylearn=3.8.1)"

and later calls them "the <date> v3.8.1 legs of record above".

That sentence is checked here against the bundle the paper cites, by reading
the matrix legs' own artifacts:

* the commit named in the paper must be the commit every matrix manifest
  records (the paper may name any prefix of at least seven hex characters of
  it, the way the paper names it everywhere else);
* the paper's "every manifest git_dirty=false" must hold for every matrix
  manifest;
* the paper's "packages.citylearn=3.8.1" must hold for every matrix manifest;
* the paper's "executed <date>" must match the bundle's own recorded run date
  (the dates the cells' own ``result.json`` records), because the matrix legs
  were re-run as a whole when the time base and the P2P market were repaired;
* the second place the same legs are named by date must agree.

    python3 docs/reviewer_response/check_matrix_legs_provenance.py \\
        --bundle /home/user/OpenBot/Shared/paper_artifacts_384

Exit status 0 means the paper's provenance claim matches the bundle; 1 means
it does not.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[2]
TEX = ROOT / "arxiv_submission" / "arxiv_main.tex"

MATRIX_LEGS = ("pool_tou", "lmp", "p2p")

# The sentence in the main text that names the legs of record.
LEGS_OF_RECORD_RE = re.compile(
    r"The legs of record are the\s+"
    r"complete three-regime re-run executed\s+"
    r"(?P<date>\d{4}-\d{2}-\d{2})\s+at the reviewed commit\s+"
    r"\\texttt\{(?P<commit>[0-9a-f]{7,40})\}\s+under\s+"
    r"CityLearn v(?P<citylearn>[\d.]+)\s+"
    r"\(every manifest\s+"
    r"\\texttt\{git\\_dirty=false\}\s+and\s+"
    r"\\texttt\{packages\.citylearn=(?P<cl>[\d.]+)\}\)",
    re.S,
)

# The other place the same legs are named by date.
DATED_LEGS_RE = re.compile(
    r"superseded by the (?P<date>\d{4}-\d{2}-\d{2}) v(?P<citylearn>[\d.]+) "
    r"legs of record above"
)


def matrix_manifests(bundle: Path) -> List[Dict[str, object]]:
    """Every matrix leg's manifest, across the three regimes."""
    out: List[Dict[str, object]] = []
    for leg in MATRIX_LEGS:
        leg_dir = bundle / "matrix" / leg
        if not leg_dir.is_dir():
            continue
        for man_path in sorted(leg_dir.rglob("manifest.json")):
            out.append(json.loads(man_path.read_text()))
    return out


def cell_run_dates(bundle: Path) -> Counter:
    """The dates the matrix cells' own result files record."""
    dates: Counter = Counter()
    for leg in MATRIX_LEGS:
        leg_dir = bundle / "matrix" / leg
        if not leg_dir.is_dir():
            continue
        for res_path in sorted(leg_dir.rglob("result.json")):
            try:
                res = json.loads(res_path.read_text())
            except (OSError, ValueError):
                continue
            for key in ("start_time", "end_time", "created_at"):
                value = str(res.get(key) or "")
                hit = re.match(r"(\d{4}-\d{2}-\d{2})", value)
                if hit:
                    dates[hit.group(1)] += 1
    return dates


def derived(bundle: Path) -> Dict[str, object]:
    """What the bundle's own matrix artifacts say."""
    mans = matrix_manifests(bundle)
    commits = Counter(str(m.get("git_commit")) for m in mans)
    dirty = Counter(str(m.get("git_dirty")) for m in mans)
    citylearn = Counter(
        str((m.get("packages") or {}).get("citylearn")) for m in mans
    )
    effective = Counter(str(m.get("effective_timestep_minutes")) for m in mans)
    plan = json.loads((bundle / "BUNDLE_MANIFEST.json").read_text())
    matrix_leg = (plan.get("legs") or {}).get("matrix") or {}
    plan_file = str(matrix_leg.get("plan_file") or "")
    dates = re.findall(r"(\d{4}-\d{2}-\d{2})", plan_file)
    return {
        "cells": len(mans),
        "commits": dict(commits),
        "dirty": dict(dirty),
        "citylearn": dict(citylearn),
        "effective_timestep_minutes": dict(effective),
        "plan_file": plan_file,
        "plan_date": dates[-1] if dates else "",
        "run_dates": dict(cell_run_dates(bundle)),
        "reviewed_commit": str(plan.get("reviewed_commit") or ""),
    }


def check(tex: str, bundle: Path) -> List[str]:
    """The problems found (empty list = the paper's claim holds)."""
    problems: List[str] = []
    d = derived(bundle)
    if not d["cells"]:
        return ["the bundle has no matrix manifests to check against"]

    # the paper's sentence must exist at all
    m = LEGS_OF_RECORD_RE.search(tex)
    if not m:
        return [
            "the paper's 'legs of record' sentence was not found in the form "
            "the checker expects (date, reviewed commit, CityLearn version, "
            "dirty flag and packages.citylearn)"
        ]

    paper_commit = m.group("commit")
    bundle_commits = d["commits"]
    if len(bundle_commits) != 1:
        problems.append(
            f"the bundle's {d['cells']} matrix manifests record "
            f"{len(bundle_commits)} different commits {sorted(bundle_commits)}, "
            "so no single commit can be named for the legs of record"
        )
    else:
        full = next(iter(bundle_commits))
        if not full.startswith(paper_commit):
            problems.append(
                f"the paper names commit {paper_commit} for the matrix legs of "
                f"record, but the bundle's {d['cells']} matrix manifests record "
                f"{full}"
            )
        elif len(paper_commit) < 7:
            problems.append(
                f"the paper names commit {paper_commit!r}, which is too short "
                "to identify a commit"
            )
    if list(d["dirty"]) != ["False"]:
        problems.append(
            "the paper says every matrix manifest records git_dirty=false, "
            f"but the bundle records {d['dirty']}"
        )
    if list(d["citylearn"]) != [m.group("cl")]:
        problems.append(
            f"the paper says packages.citylearn={m.group('cl')}, but the "
            f"bundle's matrix manifests record {d['citylearn']}"
        )
    if m.group("citylearn") != m.group("cl"):
        problems.append(
            f"the paper says CityLearn v{m.group('citylearn')} but "
            f"packages.citylearn={m.group('cl')}"
        )

    # the run date the paper states must be the bundle's own recorded date
    run_dates = d["run_dates"] or {}
    if run_dates:
        if len(run_dates) > 1:
            problems.append(
                f"the bundle's matrix cells record {len(run_dates)} run dates "
                f"{sorted(run_dates)}, so no single date can be named"
            )
        else:
            cell_date = next(iter(run_dates))
            if m.group("date") != cell_date:
                problems.append(
                    f"the paper says the legs of record were 'executed "
                    f"{m.group('date')}', but the bundle's matrix cells record "
                    f"the run date {cell_date}"
                )
    plan_date = str(d["plan_date"])
    if plan_date and m.group("date") != plan_date:
        problems.append(
            f"the paper says the legs of record were 'executed "
            f"{m.group('date')}', but the bundle's matrix leg was run under "
            f"the plan {d['plan_file']!r} (date {plan_date})"
        )

    # the second place the same legs are named by date must agree
    for dm in DATED_LEGS_RE.finditer(tex):
        if dm.group("date") != m.group("date"):
            problems.append(
                f"the paper calls the legs of record '{dm.group('date')}' in "
                f"one place and '{m.group('date')}' in another"
            )

    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True, type=Path)
    ap.add_argument("--tex", type=Path, default=TEX)
    args = ap.parse_args()
    bundle = args.bundle.resolve()
    if not bundle.is_dir():
        print(f"[matrix-provenance] bundle not found: {bundle}", file=sys.stderr)
        return 2
    tex = args.tex.read_text()
    problems = check(tex, bundle)
    if problems:
        print("[matrix-provenance] FAIL:", file=sys.stderr)
        for p in problems:
            print(f"  {p}", file=sys.stderr)
        return 1
    d = derived(bundle)
    print(
        f"[matrix-provenance] OK: {d['cells']} matrix manifest(s) all record "
        f"commit {list(d['commits'])[0][:8]}, git_dirty=false, "
        f"packages.citylearn={list(d['citylearn'])[0]}, effective step "
        f"{list(d['effective_timestep_minutes'])[0]} min; the paper's "
        "legs-of-record sentence matches the bundle"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
