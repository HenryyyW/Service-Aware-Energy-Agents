#!/usr/bin/env python3
"""Build ``raw_results.json`` (the layout ``experiments/run_benchmark.py``
writes and ``experiments/make_figures.py`` reads) from a matrix directory
produced by ``scripts/run_benchmark_supervisor.py``.

The B-axis matrices were produced by the supervisor (per-run
``<matrix>/<scenario>/<run_id>/result.json`` + ``manifest.json``), which does
not emit the aggregated ``raw_results.json``. This script flattens every
result with the same ``run_benchmark.extract_run_metrics`` mapping, so figures
and tables can never disagree with the summaries computed from the same
directory.

Protected packaging gates (run before any write; failures exit 2 with zero
writes):

* git gate ??actual ``HEAD`` equals ``--reviewed-commit`` and the worktree
  is clean including untracked files;
* hardened receipts ??every ``--receipt`` must be ``completed``, re-validate
  against its own stored approval identity (the approval file is re-read and
  its raw-byte digest recomputed, so tampering with either side is
  rejected), bind the reviewed commit and the packaged matrix directory by
  name, pass the config/policy/uv.lock byte bindings recomputed against the
  actual repository files, and have a complete artifact set for every
  recorded cell;
* the output is written through an exclusive temp file committed with
  ``os.replace`` ??no predictable ``raw_results.json.tmp`` and no symlinked
  or non-regular target is ever followed.

Usage::

    python -m docs.build_raw_results --matrix experiments/matrix_full \\
        --reviewed-commit <40-hex> --receipt <output>/receipts/main.json \\
        [--matrix ... --receipt ...]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

try:
    from scripts import release_gate as rg
except ImportError:  # direct script execution / flat import
    import release_gate as rg  # type: ignore

from experiments.run_benchmark import extract_run_metrics

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT


def build(matrix_dir: Path) -> Path:
    rows: List[Dict[str, Any]] = []
    for result_file in sorted(matrix_dir.glob("scenario_*/*/result.json")):
        scenario_id = result_file.parent.parent.name
        run_id = result_file.parent.name
        parsed = rg.parse_run_id(run_id)
        if parsed is None or parsed[0] != scenario_id:
            continue
        _, controller, seed = parsed
        data = json.loads(result_file.read_text())
        rows.append(
            extract_run_metrics(
                data, scenario_id, controller, int(seed), runtime=0.0, run_id=run_id
            )
        )

    out = matrix_dir / "raw_results.json"
    rg.atomic_write_json(out, rows)
    print(f"{matrix_dir}: {len(rows)} runs -> {out}")
    return out


def _receipt_hardening_errors(
    receipt_path: Path, matrix_dir: Path, reviewed_commit: str
) -> List[str]:
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [f"receipt {receipt_path} not found"]
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return [f"receipt {receipt_path} unreadable/corrupt: {exc}"]
    if not isinstance(receipt, dict):
        return [f"receipt {receipt_path} is not a JSON object"]
    approval_path = receipt.get("approval_path")
    if not isinstance(approval_path, str) or not approval_path:
        return [f"receipt {receipt_path} has no approval_path"]
    approval_file = Path(approval_path)
    if not approval_file.is_absolute():
        approval_file = REPO / approval_file
    try:
        approval = rg.load_approval(approval_file, REPO)
    except rg.GateError as exc:
        return [f"receipt {receipt_path}: stored approval identity failed: {exc}"]
    output_name = Path(matrix_dir).name
    identity = dict(
        invocation_id=str(receipt.get("invocation_id")),
        run_plan_id=receipt.get("run_plan_id"),
        plan=approval.doc.get("plan"),
        phase=approval.doc.get("phase"),
        subset=approval.doc.get("subset"),
        reviewed_commit=reviewed_commit,
        output_dir_name=output_name,
        approval_path=approval.path,
        approval_sha256=approval.sha256,
        max_steps=rg.REQUIRED_MAX_STEPS,
        retries=rg.REQUIRED_RETRIES,
    )
    errors = rg.receipt_identity_errors(receipt, **identity)
    errors.extend(rg.receipt_binding_errors(receipt, REPO))
    if approval.doc.get("reviewed_commit") != reviewed_commit:
        errors.append("approval reviewed_commit != --reviewed-commit")
    if approval.doc.get("output_dir_name") != output_name:
        errors.append(
            f"approval output_dir_name {approval.doc.get('output_dir_name')!r} "
            f"!= packaged matrix name {output_name!r}"
        )
    cells = receipt.get("cells")
    if isinstance(cells, list):
        for run_id in cells:
            parsed = rg.parse_run_id(str(run_id))
            if parsed is None:
                errors.append(f"receipt cell '{run_id}' is not a run id")
                continue
            scenario_id, controller, seed = parsed
            result = (
                matrix_dir
                / scenario_id
                / f"{scenario_id}_{controller}_{seed}"
                / "result.json"
            )
            if not (result.is_file() and result.stat().st_size > 0):
                errors.append(
                    f"receipt cell {run_id}: result.json missing/incomplete "
                    f"({result})"
                )
    return errors


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", action="append", required=True)
    parser.add_argument(
        "--reviewed-commit",
        required=True,
        help="Full 40-hex reviewed commit; actual HEAD must equal it and the "
        "worktree must be clean (untracked included) before any write",
    )
    parser.add_argument(
        "--receipt",
        action="append",
        required=True,
        help="Invocation receipt for the packaged matrix(s); hardened before "
        "any write",
    )
    args = parser.parse_args()

    matrices = [Path(m) if Path(m).is_absolute() else ROOT / m for m in args.matrix]
    errors: List[str] = rg.git_gate_errors(REPO, args.reviewed_commit)
    for matrix_dir in matrices:
        if not matrix_dir.is_dir():
            errors.append(f"matrix directory not found: {matrix_dir}")
    for receipt_arg in args.receipt:
        receipt_path = Path(receipt_arg)
        if not receipt_path.is_absolute():
            receipt_path = REPO / receipt_path
        # A receipt hardens against every matrix it is claimed to package;
        # accept it when it binds at least one requested matrix by name.
        per_matrix = [
            _receipt_hardening_errors(receipt_path, matrix_dir, args.reviewed_commit)
            for matrix_dir in matrices
        ]
        if all(latest for latest in per_matrix):
            best = min(per_matrix, key=len)
            errors.append(
                f"receipt {receipt_path} does not harden against any requested "
                f"matrix; first failure: {best[0] if best else 'unknown'}"
            )
    if errors:
        print("[build-raw-results] GATE FAILED (nothing written):")
        for error in errors:
            print(f"  - {error}")
        sys.exit(2)

    for matrix_dir in matrices:
        build(matrix_dir)


if __name__ == "__main__":
    main()
