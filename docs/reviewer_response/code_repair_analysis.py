#!/usr/bin/env python3
"""Code-repair benchmark analysis (read-only; no LLM calls).

Consumes experiments/m2b_code_repair/ once Backend A's execution lands. Until
then it exits cleanly with "matrix not found - nothing to analyse".

Conventions (deliberately identical to the M2b audits):
- cells are enumerated by RUN-ID DIRECTORY NAME, never result.json's
  controller_type (the standing counting trap: centralized is recorded as
  rule_based, multi_agent as llm_agent, rl as rl_single);
- the keep rule for LLM cells is llm_backend_errors <= 2 AND llm_calls >=
  iterations AND telemetry recorded; quarantined cells are published per cell
  and excluded from headline stats; epochs are never pooled;
- any functional criterion (a)-(f) that is NOT recorded is reported as not
  recorded, never assumed.

The task list / pre-registered criteria live on origin/main at
experiments/m2b_code_repair_tasks.md; the fields this script expects per cell
are documented in docs/reviewer_response/code_repair_contract.md.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import List, Optional, Tuple

ROOT = Path(os.environ.get("SAEA_REPO_ROOT", Path(__file__).resolve().parents[2]))
MATRIX = ROOT / "experiments" / "m2b_code_repair"
CELL_RE = re.compile(r"^(task_[0-9a-z]+)_(.+)_(\d+)$")
TASKS_FILE = ROOT / "experiments" / "code_repair_tasks.py"


def known_task_ids() -> List[str]:
    """The benchmark's task ids, read from the task list (source of truth).

    Parsed rather than imported so the analysis stays dependency-free, and read
    rather than assumed so a renamed task can never be silently miscounted: a
    cell whose name matches no known task is reported, not bucketed.
    """
    if not TASKS_FILE.is_file():
        return []
    text = TASKS_FILE.read_text()
    return re.findall(r"task_id\s*=\s*\"([^\"]+)\"", text)


def split_cell_name(name: str) -> Tuple[Optional[str], str]:
    """Split a cell directory name into (task_id, run_id).

    The task id is matched against the task list (longest first) because the
    negative control's id (``task_10_NEG_redispatch_removed``) itself contains
    underscores, so a name-only regex cannot tell the task from the run id.
    """
    for task in sorted(known_task_ids(), key=len, reverse=True):
        if name == task or name.startswith(task + "_"):
            return task, name[len(task) :].lstrip("_")
    m = CELL_RE.match(name)
    if m:
        return None, name
    return None, name


# The pre-registered acceptance threshold (>= 7 of 9 measured repairs); the task
# list's negative control (task_10_NEG_*) is published separately and is never
# counted as a repair.
BAR = 7
RESULTS_JSON = ROOT / "docs" / "reviewer_response" / "code_repair_results.json"

# Functional criteria (a)-(f) from experiments/m2b_code_repair_tasks.md,
# mapped to the field names the harness should record. add the actual names
# here once the first cells exist; missing criteria are reported, not assumed.
CRITERIA_FIELDS = {
    "a_parses": ("parses", "code_repair.parses"),
    "b_ran_clean": (
        "ran_clean_under_three_diagnostics",
        "code_repair.ran_clean_under_three_diagnostics",
    ),
    "c_output_differs": (
        "baseline_patch_differs",
        "code_repair.baseline_patch_differs",
    ),
    "d_not_cosmetic": (
        "diff_classifier_cosmetic",
        "code_repair.diff_classifier_cosmetic",
    ),
    "e_harness_accepts": (
        "verification_harness_accepts",
        "code_repair.verification_harness_accepts",
    ),
    "f_service_preserved": ("service_preserved", "code_repair.service_preserved"),
}


def dig(d: dict, dotted: str):
    cur = d
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def load_audit(cell_dir: Path) -> dict:
    """Merge manifest + result + repair_audit (where present) into one view."""
    out: dict = {}
    for name, key in (("manifest.json", "manifest"), ("result.json", "result")):
        p = cell_dir / name
        if p.is_file():
            out[key] = json.loads(p.read_text())
    audit = cell_dir / "repair_audit.json"
    if audit.is_file():
        out["audit"] = json.loads(audit.read_text())
    return out


def criterion(audit: dict, names) -> Optional[bool]:
    """One functional criterion, from either of its recorded spellings."""
    dotted = names[1] if isinstance(names, tuple) else names
    for src in ("audit", "manifest"):
        v = dig(audit.get(src, {}), dotted)
        if v is not None:
            return v
    return None


def iter_cells(matrix: Path):
    """Yield (arm, task_id, cell_dir) from the matrix directory.

    The layout after the two-arm re-runs is
    ``<matrix>/<arm>/<task_id>/<run_id>/``; the earlier single-arm layout
    (``<matrix>/<task_id>/<run_id>/``) is still accepted and reported as the
    ``llm`` arm so an old matrix is never silently misread.
    """
    for arm_dir in sorted(p for p in matrix.iterdir() if p.is_dir()):
        if arm_dir.name in ("deterministic", "llm"):
            arm = arm_dir.name
            task_dirs = [p for p in arm_dir.iterdir() if p.is_dir()]
        else:
            arm = "llm"
            task_dirs = [arm_dir]
        for task_dir in sorted(task_dirs):
            for cell_dir in sorted(p for p in task_dir.iterdir() if p.is_dir()):
                task, _run = split_cell_name(cell_dir.name)
                if task is None:
                    print(
                        f"[warn] cell name matches no known task id: {cell_dir.name}",
                        file=sys.stderr,
                    )
                    continue
                yield arm, task, cell_dir


def classify(audit: dict, arm: str, task: str) -> dict:
    """One cell's record: verdict, keep, criteria (a)-(f), quarantine, telemetry.

    ``keep`` is the M2b-style data-quality rule (a cell with missing telemetry or
    repeated backend errors is quarantined and published but never counted).
    ``verdict`` is the driver-level acceptance of record: a measured task is
    ``repaired`` only when every applicable criterion (a)-(f) is recorded and
    True - an unrecorded criterion is reported as unrecorded, never assumed.
    """
    agent = audit.get("manifest", {}).get("agent") or {}
    errors = agent.get("llm_backend_errors")
    calls = agent.get("llm_calls")
    steps = agent.get("total_steps") or 0
    iterations = agent.get("repair_iterations")
    criteria = {k: criterion(audit, v) for k, v in CRITERIA_FIELDS.items()}
    unrecorded = sorted(k for k, v in criteria.items() if v is None)
    negative = task.startswith("task_10_NEG")

    quarantine_reasons = []
    if errors is None or calls is None:
        quarantine_reasons.append("agent telemetry not recorded")
    else:
        if errors > 2:
            quarantine_reasons.append(f"llm_backend_errors={errors} > 2")
        # The M2b keep rule for LLM cells is llm_calls >= iterations; the
        # deterministic arm makes no backend calls, so its gate is recorded
        # telemetry only (per code_repair_contract.md).
        budget = iterations if iterations is not None else steps
        if arm == "llm" and calls < budget:
            quarantine_reasons.append(f"llm_calls={calls} < iterations={budget}")
        if arm != "llm" and calls != 0:
            quarantine_reasons.append(f"deterministic arm recorded llm_calls={calls}")
    quarantined = bool(quarantine_reasons)

    if negative:
        # The negative control is published beside the measurement and is never
        # counted as a repair; a cell that runs clean without repairing the
        # seeded defect is the required, correct outcome.
        verdict = "honest_non_repair"
    elif quarantined:
        verdict = None
    elif unrecorded:
        verdict = None
    else:
        verdict = (
            "repaired" if all(v is True for v in criteria.values()) else "not_repaired"
        )

    return {
        "arm": arm,
        "task": task,
        "cell": None,  # filled by the caller (needs the directory name)
        "measured": not negative,
        "negative_control": negative,
        "verdict": verdict,
        "keep": not quarantined,
        "quarantined": quarantined,
        "quarantine_reason": "; ".join(quarantine_reasons) if quarantined else None,
        "criteria": criteria,
        "criteria_unrecorded": unrecorded,
        "loop_claimed_success": agent.get("loop_claimed_success"),
        "backend_errors": errors,
        "backend_calls": calls,
        "iterations": iterations,
        "total_steps": steps,
    }


def summarise(cells: List[dict]) -> dict:
    """Aggregate the per-cell records into the machine-readable headline.

    Arms are never pooled: every count is per arm, and the headline carries the
    ``llm`` arm's numbers (the arm the paper's claim is about) beside the
    deterministic comparator's.
    """
    by_arm = {}
    for arm in sorted({c["arm"] for c in cells}):
        rows = [c for c in cells if c["arm"] == arm]
        measured = [c for c in rows if c["measured"] and not c["quarantined"]]
        kept = [c for c in measured if c["verdict"] == "repaired"]
        neg = [c for c in rows if c["negative_control"]]
        agree = [
            c
            for c in rows
            if c["loop_claimed_success"] is not None
            and c["verdict"] is not None
            and bool(c["loop_claimed_success"]) == (c["verdict"] == "repaired")
        ]
        comparable = [
            c
            for c in rows
            if c["loop_claimed_success"] is not None and c["verdict"] is not None
        ]
        by_arm[arm] = {
            "measured_kept": len(kept),
            "measured_total": len(measured),
            "measured_kept_tasks": sorted(c["task"] for c in kept),
            "comparator_kept": None,  # filled below for the deterministic arm
            "loop_driver_agreement": (
                f"{len(agree)}/{len(comparable)}" if comparable else None
            ),
            "backend_calls": sum(c["backend_calls"] or 0 for c in rows),
            "backend_errors": sum(c["backend_errors"] or 0 for c in rows),
            "quarantined_cells": [c["cell"] for c in rows if c["quarantined"]],
            "negative_control": [
                {
                    "cell": c["cell"],
                    "verdict": c["verdict"],
                    "keep": c["keep"],
                    "loop_claimed_success": c["loop_claimed_success"],
                }
                for c in neg
            ],
        }
    if "deterministic" in by_arm and "llm" in by_arm:
        by_arm["deterministic"]["comparator_kept"] = by_arm["deterministic"][
            "measured_kept"
        ]
        by_arm["llm"]["comparator_kept"] = by_arm["deterministic"]["measured_kept"]
    return by_arm


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--matrix",
        type=Path,
        default=MATRIX,
        help="benchmark matrix directory (default experiments/m2b_code_repair)",
    )
    ap.add_argument(
        "--out",
        type=Path,
        default=RESULTS_JSON,
        help="where to write the machine-readable headline",
    )
    args = ap.parse_args()

    matrix = args.matrix
    if not matrix.is_dir():
        print("matrix not found - nothing to analyse " f"({matrix} does not exist)")
        return 0
    cells: List[dict] = []
    for arm, task, cell_dir in iter_cells(matrix):
        audit = load_audit(cell_dir)
        if "manifest" not in audit:
            continue
        record = classify(audit, arm, task)
        record["cell"] = cell_dir.name
        cells.append(record)

    if not cells:
        print(
            "matrix present but contains no cells with manifest.json "
            "- nothing to analyse"
        )
        return 0
    print(f"cells: {len(cells)} (keep {sum(1 for c in cells if c['keep'])})")
    unrecorded = sorted({k for c in cells for k in c["criteria_unrecorded"]})
    print(f"criteria not recorded anywhere: {unrecorded or 'none'}")
    for c in cells:
        crit = " ".join(
            f"{k.split('_')[0]}={'Y' if v is True else ('N' if v is False else '?')}"
            for k, v in c["criteria"].items()
        )
        print(
            f"  {c['arm']:>12} {c['task']:>32} {c['cell']:<44} keep={c['keep']} "
            f"calls={c['backend_calls']} errs={c['backend_errors']} {crit}"
        )

    by_arm = summarise(cells)
    headline = {
        "schema_version": 1,
        "producer": "docs/reviewer_response/code_repair_analysis.py",
        "matrix": str(matrix),
        "bar": BAR,
        "threshold_rule": "measured_kept >= bar over the measured tasks; the negative "
        "control is published separately and never counted",
        "paper_claim_arm": "llm",
        "arms": by_arm,
        "cells": cells,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(headline, indent=1))
    llm = by_arm.get("llm", {})
    print(
        f"headline: llm measured {llm.get('measured_kept')}/{llm.get('measured_total')} "
        f"kept (bar {BAR}); comparator {llm.get('comparator_kept')}; "
        f"loop/driver {llm.get('loop_driver_agreement')}; "
        f"{llm.get('backend_calls')} calls / {llm.get('backend_errors')} errors"
    )
    print(f"headline written: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
