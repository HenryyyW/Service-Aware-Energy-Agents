#!/usr/bin/env python3
"""Derive the paper's same-seed determinism probe from the bundle of record.

The paper claims that a deterministic cell re-run under the same seed
reproduces the recorded KPIs byte-for-byte.  The evidence is the
``*_d_rerun`` audit subset every matrix leg ships: a **second, separate
invocation** of the same cell (scenario D x rule_based x seed 42) whose KPI
file is byte-identical to the main leg's cell, with a different wall-clock
start time in its own ``result.json``.

This script

* proves that byte-identity for each of the three regimes (KPI file, manifest
  and failure history) and that the two invocations are genuinely separate
  (different start times, different output directories);
* derives the probe's numbers from the bundle -- never hand-typed;
* checks the paper's sentence against the derived numbers.

    python3 docs/reviewer_response/check_determinism_probe.py \\
        --bundle /home/user/OpenBot/Shared/paper_artifacts_384 \\
        --write docs/reviewer_response/determinism_probe_result.json

Exit status 0 means the paper's probe sentence matches the bundle; 1 means it
does not.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[2]
TEX = ROOT / "arxiv_submission" / "arxiv_main.tex"

LEGS = ("pool_tou", "lmp", "p2p")
PROBE_LEG = "pool_tou"
PROBE_CELL = "scenario_d/scenario_d_rule_based_42"

# The paper's sentence shape.  The numbers are derived below; this pattern only
# locates the sentence (its own numbers are checked literally afterwards).
PROBE_SENTENCE_RE = re.compile(
    r"probe cell: scenario D[^;]{0,600}?zero voltage violations",
    re.S,
)


def norm(text: str) -> str:
    """Collapse whitespace so a wrapped sentence matches one literal."""
    return re.sub(r"\s+", " ", text).strip()


def cell_paths(bundle: Path, leg: str) -> Dict[str, Path]:
    """The main-leg cell and its re-run cell."""
    return {
        "main": bundle / "matrix" / leg / PROBE_CELL,
        "rerun": bundle / "matrix" / f"{leg}_d_rerun" / PROBE_CELL,
    }


def compare_leg(bundle: Path, leg: str) -> List[str]:
    """The byte-identity problems for one regime (empty = identical)."""
    problems: List[str] = []
    paths = cell_paths(bundle, leg)
    for role, cell in paths.items():
        if not cell.is_dir():
            problems.append(f"{leg}: the {role} cell {cell} is missing")
    if problems:
        return problems
    for name in ("kpis.json", "manifest.json", "failure_history.json"):
        a, b = paths["main"] / name, paths["rerun"] / name
        if not a.is_file() or not b.is_file():
            problems.append(f"{leg}: {name} is missing from one of the two cells")
            continue
        if a.read_bytes() != b.read_bytes():
            problems.append(f"{leg}: {name} differs between the two cells")
    # the two invocations must be genuinely separate, not one copied twice
    starts = {}
    logs_paths = {}
    for role, cell in paths.items():
        res = cell / "result.json"
        if not res.is_file():
            problems.append(f"{leg}: the {role} cell has no result.json")
            continue
        data = json.loads(res.read_text())
        starts[role] = str(data.get("start_time") or "")
        logs = str(data.get("logs_file") or "")
        logs_paths[role] = logs
        if role == "main":
            if "/main/" not in logs or "d_audit" in logs:
                problems.append(
                    f"{leg}: the main cell's result.json does not point at the "
                    f"main invocation's output directory ({logs})"
                )
        else:
            if "d_audit" not in logs:
                problems.append(
                    f"{leg}: the re-run cell's result.json does not point at a "
                    f"re-run output directory ({logs})"
                )
    if len(logs_paths) == 2 and logs_paths["main"] == logs_paths["rerun"]:
        problems.append(
            f"{leg}: the two cells point at the same output directory "
            f"({logs_paths['main']}), so they are one invocation recorded twice"
        )
    if len(starts) == 2 and starts["main"] == starts["rerun"]:
        problems.append(
            f"{leg}: the two cells share the start time {starts['main']}, so "
            "they are one invocation recorded twice"
        )
    return problems


def derive(bundle: Path) -> Dict[str, object]:
    """The probe's numbers, read from the bundle of record."""
    cell = cell_paths(bundle, PROBE_LEG)["main"]
    kpis = json.loads((cell / "kpis.json").read_text())
    res = json.loads((cell / "result.json").read_text())
    energy = res.get("energy") or {}
    service = res.get("service") or {}
    return {
        "cost": kpis.get("actual_total_bill"),
        "peak": energy.get("peak_demand_kw"),
        "ev": service.get("ev_completion_rate"),
        "voltage_violations": kpis.get("voltage_violations_count"),
        "leg": PROBE_LEG,
        "cell": "scenario_d_rule_based_42",
        "bundle": str(bundle),
        "evidence": {
            "main_cell": str(cell),
            "rerun_cell": str(cell_paths(bundle, PROBE_LEG)["rerun"]),
            "byte_identical_files": [
                "kpis.json",
                "manifest.json",
                "failure_history.json",
            ],
            "legs_with_a_byte_identical_re_run": [
                leg for leg in LEGS if not compare_leg(bundle, leg)
            ],
        },
    }


def literal(probe: Dict[str, object]) -> str:
    """The paper's sentence fragment, with the derived numbers."""
    return (
        f"cost {probe['cost']!r} USD, peak {probe['peak']!r} kW, "
        f"EV completion {probe['ev']!r}"
    )


def bundle_problems(bundle: Path) -> List[str]:
    """The bundle-only problems (empty = the re-run cells are byte-identical)."""
    problems: List[str] = []
    for leg in LEGS:
        problems.extend(compare_leg(bundle, leg))
    return problems


def check(tex: str, bundle: Path) -> List[str]:
    """The problems found (empty list = the paper's sentence holds)."""
    problems = bundle_problems(bundle)
    if problems:
        return problems
    probe = derive(bundle)
    for key in ("cost", "peak", "ev"):
        if probe[key] is None:
            problems.append(f"the bundle's probe cell has no {key}")
    if problems:
        return problems
    if probe["voltage_violations"] != 0:
        problems.append(
            f"the probe cell records {probe['voltage_violations']} voltage "
            "violations, so the paper's 'zero voltage violations' is wrong"
        )
    m = PROBE_SENTENCE_RE.search(tex)
    if not m:
        problems.append(
            "the paper's determinism-probe sentence was not found (it must "
            "name scenario D x rule_based x seed 42 and end with 'zero "
            "voltage violations')"
        )
        return problems
    sentence = norm(m.group(0))
    wanted = norm(literal(probe))
    if wanted not in sentence:
        problems.append(
            f"the paper's probe sentence does not carry the derived numbers "
            f"({wanted!r}); found: {sentence!r}"
        )
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True, type=Path)
    ap.add_argument("--tex", type=Path, default=TEX)
    ap.add_argument("--write", type=Path, default=None)
    args = ap.parse_args()
    bundle = args.bundle.resolve()
    if not bundle.is_dir():
        print(f"[determinism-probe] bundle not found: {bundle}", file=sys.stderr)
        return 2
    tex = args.tex.read_text()
    problems = check(tex, bundle)
    if problems:
        print("[determinism-probe] FAIL:", file=sys.stderr)
        for p in problems:
            print(f"  {p}", file=sys.stderr)
        return 1
    probe = derive(bundle)
    if args.write:
        args.write.parent.mkdir(parents=True, exist_ok=True)
        args.write.write_text(json.dumps(probe, indent=1) + "\n")
    print(
        "[determinism-probe] OK: the re-run cell's kpis.json, manifest.json "
        "and failure_history.json are byte-identical to the main leg's cell in "
        f"all {len(LEGS)} regimes, the two invocations are separate; the "
        f"paper's probe sentence carries the derived numbers "
        f"({literal(probe)})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
