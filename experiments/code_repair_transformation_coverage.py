#!/usr/bin/env python3
"""Executable atomic transformation coverage of the deterministic catalogue.

Deterministic, read-only, zero LLM calls. For every task in the benchmark's
task list, each of the task's named expected transformations
(``src/agents/coder.py`` ``_add_*``) is applied ALONE to the mutated
controller, and the task's own detector is run on the result. An atom "flips"
the detector when the mutated controller fails and the single-atom patched
controller passes.

This measures what the deterministic comparator can actually attempt: a task
whose transformation flips the detector is in the comparator's scope; a task
with no flipping atom is not, whatever its 0-or-1 measured repair looks like.
Publishing the comparator's score without this number reads as a full-scope
attempt.

Usage:
    python -m experiments.code_repair_transformation_coverage [--out PATH]

Output: a JSON report (default docs/reviewer_response/code_repair_transformation_coverage.json)
and a one-line summary on stdout.
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from experiments.code_repair_tasks import (  # noqa: E402
    CONTROLLER_FILE,
    TASKS,
    _load_controller,
    apply_mutation,
)
import experiments.code_repair_detectors as D  # noqa: E402
from src.agents.coder import CoderAgent  # noqa: E402

CODER = CoderAgent()
PREFIX = "cov_"  # module-name prefix for the throwaway controller modules


def detector_for(task):
    detector = D.DETECTORS.get(task.detector)
    if detector is None:
        raise KeyError(f"unknown detector {task.detector!r}")
    return detector


def apply_atom(source: str, task, atom: str) -> str:
    """Apply ONE named catalogue transformation to the controller source."""
    fn = getattr(CODER, atom, None)
    if fn is None:
        raise KeyError(f"catalogue has no transformation {atom!r}")
    tree = ast.parse(source)
    target = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == task.target_function:
            target = node
            break
    if target is None:
        raise KeyError(f"target function {task.target_function!r} not found")
    fn(target)
    return ast.unparse(tree)


def measure(task) -> Dict:
    """One task's per-atom detector flips."""
    mutated = apply_mutation((ROOT / CONTROLLER_FILE).read_text(), task)
    config = D.config_for(task.detector)
    detector = detector_for(task)
    broken_cls = _load_controller(mutated, f"{PREFIX}broken_{task.task_id}")
    broken_ok, broken_detail = detector(broken_cls, config)

    atoms: List[Dict] = []
    for atom in task.expected_transformations:
        row: Dict[str, Optional[object]] = {"atom": atom}
        try:
            patched = apply_atom(mutated, task, atom)
            cls = _load_controller(patched, f"{PREFIX}{task.task_id}_{atom}")
            ok, detail = detector(cls, config)
            row["flips"] = bool(ok is True and broken_ok is False)
            row["detector_after"] = detail
        except Exception as exc:  # noqa: BLE001 - recorded, never assumed
            row["flips"] = None
            row["error"] = f"{type(exc).__name__}: {exc}"
        atoms.append(row)

    flips = [a["atom"] for a in atoms if a.get("flips") is True]
    return {
        "task_id": task.task_id,
        "kind": "negative_control" if task.negative_control else "measured",
        "detector": task.detector,
        "target_function": task.target_function,
        "detector_fails_on_mutated": broken_ok is False,
        "detector_detail_on_mutated": broken_detail,
        "atoms": atoms,
        "flipping_atoms": flips,
        "covered": bool(flips),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--out",
        type=Path,
        default=ROOT
        / "docs"
        / "reviewer_response"
        / "code_repair_transformation_coverage.json",
    )
    args = ap.parse_args()

    rows = [measure(t) for t in TASKS]
    measured = [r for r in rows if r["kind"] == "measured"]
    covered = [r["task_id"] for r in measured if r["covered"]]
    report = {
        "producer": "experiments/code_repair_transformation_coverage.py",
        "task_list": str(ROOT / "experiments" / "code_repair_tasks.py"),
        "catalogue": "src/agents/coder.py",
        "measured_tasks": len(measured),
        "measured_tasks_with_a_flipping_atom": covered,
        "coverage": f"{len(covered)}/{len(measured)}",
        "tasks": rows,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1))
    print(
        f"executable atomic transformation coverage: {len(covered)}/{len(measured)} "
        f"measured tasks ({', '.join(covered) or 'none'})"
    )
    print(f"report: {args.out}")
    for r in measured:
        print(
            f"  {r['task_id']:32s} covered={str(r['covered']):5s} "
            f"flipping_atoms={r['flipping_atoms']}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
