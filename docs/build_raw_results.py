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

* git gate -- actual ``HEAD`` equals ``--reviewed-commit`` and the worktree
  is clean including untracked files;
* hardened receipts -- every ``--receipt`` must be ``completed``, re-validate
  against its own stored approval identity (the approval file is re-read and
  its raw-byte digest recomputed, so tampering with either side is
  rejected), bind the reviewed commit and the packaged matrix directory by
  name, pass the config/policy/uv.lock byte bindings recomputed against the
  actual repository files, and have a complete artifact set for every
  recorded cell;
* the output is written through an exclusive temp file committed with
  ``os.replace`` -- no predictable ``raw_results.json.tmp`` and no symlinked
  or non-regular target is ever followed.

Usage::

    python -m docs.build_raw_results --matrix experiments/matrix_full \\
        --reviewed-commit <40-hex> --receipt <output>/receipts/main.json \\
        [--matrix ... --receipt ...]
"""

from __future__ import annotations

import argparse
import json
import os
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
    receipt, load_error = rg.load_json(receipt_path)
    if load_error:
        return [f"receipt {receipt_path}: {load_error}"]
    if not isinstance(receipt, dict):
        return [f"receipt {receipt_path} is not a JSON object"]
    # Use shared contract stored_receipt_errors for full hardening
    try:
        plan_doc = rg.load_plan_file(REPO / "docs" / "release" / "run_plan.json")
    except rg.GateError as exc:
        return [f"plan load failed: {exc}"]
    cells, inventory_errors = rg.derive_inventory(
        plan_doc,
        str(receipt.get("plan")),
        str(receipt.get("phase")),
        str(receipt.get("subset")),
    )
    errors: list[str] = list(inventory_errors)
    policy_paths: dict[str, Path] = {}  # builder doesn't have policy context
    input_bindings_map, binding_errors = rg.input_binding_map(cells, REPO, policy_paths=policy_paths)
    if binding_errors:
        errors.extend(binding_errors)
    expected_approval = None
    if not errors:
        expected_approval = rg.expected_approval_identity(
            plan=str(receipt.get("plan")),
            phase=str(receipt.get("phase")),
            subset=str(receipt.get("subset")),
            plan_id=plan_doc.get("plan_id", ""),
            reviewed_commit=reviewed_commit,
            inventory_sha256=rg.inventory_digest(cells),
            output_dir=matrix_dir,
            environment_lock_sha256=plan_doc.get("environment_lock_sha256", ""),
            max_steps=rg.REQUIRED_MAX_STEPS,
            retries=rg.REQUIRED_RETRIES,
            python_version=rg.REQUIRED_PYTHON_VERSION,
            experiment_module=receipt.get("experiment_module", "experiments.run_experiment"),
            input_bindings=input_bindings_map,
        )
    stored_errors, _ = rg.stored_receipt_errors(
        receipt_path,
        repo_root=REPO,
        output_dir=matrix_dir,
        cells=cells,
        expected_approval=expected_approval,
        bound_inputs=rg.bound_input_bindings(cells, REPO, policy_paths=policy_paths),
        approval_root=rg.APPROVAL_ROOT,
    )
    errors.extend(stored_errors)
    # Check output_dir matches matrix name
    if str(Path(os.path.abspath(matrix_dir))) != receipt.get("output_dir"):
        errors.append(
            f"receipt output_dir {receipt.get('output_dir')!r} != matrix "
            f"{Path(os.path.abspath(matrix_dir))!r}"
        )
    # Check receipt/approval reviewed_commit matches --reviewed-commit
    if receipt.get("reviewed_commit") != reviewed_commit:
        errors.append(
            f"receipt reviewed_commit {receipt.get('reviewed_commit')!r} != "
            f"--reviewed-commit {reviewed_commit!r}"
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
    receipt_paths = [
        Path(r) if Path(r).is_absolute() else ROOT / r for r in args.receipt
    ]

    errors: List[str] = rg.git_gate_errors(REPO, args.reviewed_commit)
    for matrix_dir in matrices:
        if not matrix_dir.is_dir():
            errors.append(f"matrix directory not found: {matrix_dir}")

    # (6) Enforce one-to-one receipt-to-matrix mapping:
    # - Every requested matrix must have exactly one matching receipt
    # - Every receipt must match exactly one requested matrix
    # - Reject unused/duplicate receipts
    # - Bind receipt/approval reviewed_commit to --reviewed-commit
    if len(matrices) != len(receipt_paths):
        errors.append(
            f"one-to-one mapping required: {len(matrices)} matrix(es) but "
            f"{len(receipt_paths)} receipt(s) provided"
        )
    else:
        # Check each matrix has exactly one matching receipt
        matrix_matched = [False] * len(matrices)
        receipt_used = [False] * len(receipt_paths)
        for i, matrix_dir in enumerate(matrices):
            matching_receipts = []
            for j, receipt_path in enumerate(receipt_paths):
                receipt_errors = _receipt_hardening_errors(
                    receipt_path, matrix_dir, args.reviewed_commit
                )
                if not receipt_errors:
                    matching_receipts.append(j)
            if not matching_receipts:
                errors.append(f"matrix {matrix_dir} has no matching receipt")
            elif len(matching_receipts) > 1:
                errors.append(
                    f"matrix {matrix_dir} matches multiple receipts: "
                    f"{[str(receipt_paths[j]) for j in matching_receipts]}"
                )
            else:
                matrix_matched[i] = True
                receipt_used[matching_receipts[0]] = True
        # Check for unused receipts
        for j, used in enumerate(receipt_used):
            if not used:
                errors.append(
                    f"receipt {receipt_paths[j]} does not match any requested matrix (unused)"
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
