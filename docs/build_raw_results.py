#!/usr/bin/env python3
"""Build ``raw_results.json`` for protected separate-root invocations.

Each protected invocation has its own canonical output root and exactly one
receipt. This packager derives the planned cells from the authoritative plan,
flattens only those cells with ``run_benchmark.extract_run_metrics``, and
writes one ``raw_results.json`` into each invocation root. Figures and tables
therefore consume exactly the receipt-bound planned matrix.

Protected packaging gates (run before any write; failures exit 2 with zero
writes):

* git gate -- actual ``HEAD`` equals ``--reviewed-commit`` and the worktree
  is clean including untracked files;
* complete-plan coverage -- every required plan subset has exactly one
  canonical invocation root and receipt, with a one-to-one root/receipt
  mapping;
* hardened receipts -- every ``--receipt`` must be ``completed``, re-validate
  against its own stored approval identity (the approval file is re-read and
  its raw-byte digest recomputed, so tampering with either side is
  rejected), bind the reviewed commit and the packaged invocation root by
  name, pass the config/policy/uv.lock byte bindings recomputed against the
  actual repository files, and have a complete artifact set for every
  recorded cell;
* the output is written through an exclusive temp file committed with
  ``os.replace`` -- no predictable ``raw_results.json.tmp`` and no symlinked
  or non-regular target is ever followed.

Usage::

    python -m docs.build_raw_results \\
        --matrix <approval-root>/primary/pooltou/main/<invocation-root> \\
        --receipt <main-root>/receipts/main.json \\
        --matrix <approval-root>/primary/pooltou/d_audit/<invocation-root> \\
        --receipt <audit-root>/receipts/d_audit.json \\
        --plan primary --phase pooltou --reviewed-commit <40-hex> \\
        --experiment-module experiments.run_experiment \\
        [--plan-file docs/release/run_plan.json]
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from scripts import release_gate as rg
except ImportError:  # direct script execution / flat import
    import release_gate as rg  # type: ignore

from experiments.run_benchmark import extract_run_metrics

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT


def build_payload(
    matrix_dir: Path,
    cells: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Flatten exactly the receipt-bound planned cells without writing."""
    rows: List[Dict[str, Any]] = []
    for cell in cells:
        scenario_id = str(cell["scenario_id"])
        controller = str(cell["controller"])
        seed = int(cell["seed"])
        run_id = rg.run_id_for_cell(cell)
        result_file = matrix_dir / scenario_id / run_id / "result.json"
        data, error = rg.load_json_checked(result_file, f"result {result_file}")
        if data is None:
            raise ValueError(error or f"result {result_file} is not a JSON object")
        rows.append(
            extract_run_metrics(
                data,
                scenario_id,
                controller,
                seed,
                runtime=0.0,
                run_id=run_id,
            )
        )
    return rows


def build(matrix_dir: Path, cells: List[Dict[str, Any]]) -> Path:
    """Flatten and write one invocation's protected raw-results payload."""
    rows = build_payload(matrix_dir, cells)
    out = matrix_dir / "raw_results.json"
    rg.atomic_write_json(out, rows)
    print(f"{matrix_dir}: {len(rows)} runs -> {out}")
    return out


def _receipt_hardening_errors(
    receipt_path: Path,
    matrix_dir: Path,
    reviewed_commit: str,
    plan_snapshot: rg.PlanSnapshot,
    expected_plan: str,
    expected_phase: str,
    expected_experiment_module: str,
) -> List[str]:
    receipt = rg.load_json(receipt_path)
    if not isinstance(receipt, dict):
        return [
            f"receipt {receipt_path} is missing, unreadable/corrupt, or not a JSON object"
        ]
    # Use shared contract stored_receipt_errors for full hardening.
    plan_doc = plan_snapshot.doc
    plan_path = plan_snapshot.path
    subset = receipt.get("subset")
    if not isinstance(subset, str) or not subset:
        return [f"receipt {receipt_path} has no subset"]
    if receipt.get("plan") != expected_plan:
        return [
            f"receipt plan {receipt.get('plan')!r} != expected plan {expected_plan!r}"
        ]
    if receipt.get("phase") != expected_phase:
        return [
            f"receipt phase {receipt.get('phase')!r} != expected phase {expected_phase!r}"
        ]
    cells, inventory_errors = rg.derive_inventory(
        plan_doc,
        expected_plan,
        expected_phase,
        subset,
    )
    errors: list[str] = list(inventory_errors)
    errors.extend(
        rg.canonical_output_name_errors(
            matrix_dir,
            expected_phase,
            expected_plan,
            reviewed_commit,
            subset=subset,
            approval_root=rg.resolve_approval_root(),
        )
    )

    # Extract policy paths from receipt input_bindings for RL inventories
    receipt_input_bindings = (
        receipt.get("input_bindings") if isinstance(receipt, dict) else {}
    )
    if not isinstance(receipt_input_bindings, dict):
        receipt_input_bindings = {}
    policy_paths = rg.policy_paths_from_input_bindings(receipt_input_bindings, REPO)

    input_bindings_map, binding_errors = rg.input_binding_map(
        cells,
        REPO,
        policy_paths=policy_paths,
        plan_doc=plan_doc,
        plan_path=plan_path,
        plan_sha256=plan_snapshot.sha256,
    )
    if binding_errors:
        errors.extend(binding_errors)
    expected_approval = None
    if not errors:
        expected_approval = rg.expected_approval_identity(
            plan=expected_plan,
            phase=expected_phase,
            subset=subset,
            plan_id=plan_doc.get("plan_id", ""),
            reviewed_commit=reviewed_commit,
            inventory_sha256=rg.inventory_digest(cells),
            output_dir=matrix_dir,
            environment_lock_sha256=plan_doc.get("environment_lock_sha256", ""),
            max_steps=rg.REQUIRED_MAX_STEPS,
            retries=rg.REQUIRED_RETRIES,
            python_version=rg.REQUIRED_PYTHON_VERSION,
            experiment_module=expected_experiment_module,
            input_bindings=input_bindings_map,
        )
    stored_errors, _ = rg.stored_receipt_errors(
        receipt_path,
        repo_root=REPO,
        output_dir=matrix_dir,
        cells=cells,
        expected_approval=expected_approval,
        bound_inputs=rg.bound_input_bindings(
            cells,
            REPO,
            policy_paths=policy_paths,
            plan_doc=plan_doc,
            plan_path=plan_path,
        ),
        approval_root=rg.resolve_approval_root(),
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
        "--plan-file",
        default="docs/release/run_plan.json",
        help="Machine-readable release plan used to derive every receipt inventory",
    )
    parser.add_argument(
        "--reviewed-commit",
        required=True,
        help="Full 40-hex reviewed commit; actual HEAD must equal it and the "
        "worktree must be clean (untracked included) before any write",
    )
    parser.add_argument("--plan", choices=list(rg.PLANS), required=True)
    parser.add_argument("--phase", choices=list(rg.PHASES), required=True)
    parser.add_argument(
        "--experiment-module",
        required=True,
        help="Authoritative experiment module bound by the reviewed approval",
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
        errors.extend(
            rg.canonical_output_name_errors(
                matrix_dir,
                args.phase,
                args.plan,
                args.reviewed_commit,
                approval_root=rg.resolve_approval_root(),
            )
        )

    plan_path = Path(args.plan_file)
    if not plan_path.is_absolute():
        plan_path = ROOT / plan_path
    plan_doc: dict = {}
    try:
        plan_snapshot = rg.load_plan_snapshot(plan_path)
    except rg.GateError as exc:
        errors.append(str(exc))
        plan_snapshot = None
    else:
        plan_doc = plan_snapshot.doc
    if plan_doc:
        if plan_doc.get("reviewed_commit") != args.reviewed_commit:
            errors.append(
                f"plan reviewed_commit {plan_doc.get('reviewed_commit')!r} != "
                f"--reviewed-commit {args.reviewed_commit!r}"
            )
        errors.extend(rg.env_binding_errors(plan_doc, REPO))

    required = rg.required_subsets_for_plan(args.plan)

    if len(matrices) != len(receipt_paths):
        errors.append(
            f"one-to-one mapping required: {len(matrices)} matrix(es) but "
            f"{len(receipt_paths)} receipt(s) provided"
        )

    matrix_keys = [
        os.path.normcase(os.path.abspath(str(matrix_dir))) for matrix_dir in matrices
    ]
    if len(set(matrix_keys)) != len(matrix_keys):
        errors.append("duplicate matrix directory was provided more than once")

    receipt_docs: List[Optional[dict]] = []
    present_subsets: set[str] = set()
    for receipt_path in receipt_paths:
        receipt = rg.load_json(receipt_path)
        receipt_docs.append(receipt)
        if not isinstance(receipt, dict):
            errors.append(f"receipt {receipt_path} is not a JSON object")
            continue
        plan = receipt.get("plan")
        phase = receipt.get("phase")
        subset = receipt.get("subset")
        if not all(isinstance(value, str) and value for value in (plan, phase, subset)):
            errors.append(f"receipt {receipt_path} has invalid plan/phase/subset")
            continue
        if plan != args.plan or phase != args.phase:
            errors.append(
                f"receipt {receipt_path} identity {plan}/{phase} does not match "
                f"expected {args.plan}/{args.phase}"
            )
            continue
        if subset not in required:
            errors.append(
                f"receipt {receipt_path} subset '{subset}' is not required for "
                f"plan '{args.plan}'"
            )
            continue
        if subset in present_subsets:
            errors.append(
                f"duplicate receipt for plan/phase/subset {plan}/{phase}/{subset}"
            )
        present_subsets.add(subset)

    missing = [subset for subset in required if subset not in present_subsets]
    if missing:
        errors.append(
            f"plan/phase {args.plan}/{args.phase} is missing required "
            f"receipt subset(s): {missing}"
        )

    matched_pairs: list[tuple[Path, Path, str]] = []
    matched_matrix_indexes: set[int] = set()
    for receipt_index, (receipt_path, receipt) in enumerate(
        zip(receipt_paths, receipt_docs)
    ):
        if not isinstance(receipt, dict):
            continue
        output_value = receipt.get("output_dir")
        if not isinstance(output_value, str) or not output_value:
            errors.append(f"receipt {receipt_path} has no output_dir")
            continue
        receipt_key = os.path.normcase(os.path.abspath(output_value))
        matches = [
            index
            for index, matrix_key in enumerate(matrix_keys)
            if matrix_key == receipt_key
        ]
        if len(matches) != 1:
            errors.append(
                f"receipt {receipt_path} matches {len(matches)} requested matrices; "
                "exactly one is required"
            )
            continue
        matrix_index = matches[0]
        if matrix_index in matched_matrix_indexes:
            errors.append(f"matrix {matrices[matrix_index]} matches multiple receipts")
            continue
        matched_matrix_indexes.add(matrix_index)
        subset = str(receipt.get("subset"))
        expected_receipt_path = matrices[matrix_index] / "receipts" / f"{subset}.json"
        if os.path.normcase(os.path.abspath(receipt_path)) != os.path.normcase(
            os.path.abspath(expected_receipt_path)
        ):
            errors.append(
                f"receipt {receipt_path} is not at its canonical matrix path "
                f"{expected_receipt_path}"
            )
        matched_pairs.append((receipt_path, matrices[matrix_index], subset))

    for index, matrix_dir in enumerate(matrices):
        if index not in matched_matrix_indexes:
            errors.append(f"matrix {matrix_dir} has no matching receipt")

    if plan_snapshot is not None:
        for receipt_path, matrix_dir, _subset in matched_pairs:
            errors.extend(
                _receipt_hardening_errors(
                    receipt_path,
                    matrix_dir,
                    args.reviewed_commit,
                    plan_snapshot,
                    args.plan,
                    args.phase,
                    args.experiment_module,
                )
            )

    if errors:
        print("[build-raw-results] GATE FAILED (nothing written):")
        for error in errors:
            print(f"  - {error}")
        sys.exit(2)

    # Parse and validate every output payload before writing any of them. A
    # malformed later matrix therefore cannot leave an earlier matrix with a
    # newly published raw_results.json.
    prepared: list[tuple[Path, list[dict[str, Any]]]] = []
    for _receipt_path, matrix_dir, subset in matched_pairs:
        cells, inventory_errors = rg.derive_inventory(
            plan_doc,
            args.plan,
            args.phase,
            subset,
        )
        if inventory_errors:
            errors.extend(inventory_errors)
            continue
        try:
            rows = build_payload(matrix_dir, cells)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            errors.append(f"{matrix_dir}: cannot build raw results: {exc}")
            continue
        prepared.append((matrix_dir, rows))

    # Final write-boundary freshness check: the same plan snapshot, approvals,
    # bound inputs, receipts, and physical artifacts must still be current.
    if plan_snapshot is not None:
        errors.extend(rg.plan_snapshot_current_errors(plan_snapshot))
        for receipt_path, matrix_dir, _subset in matched_pairs:
            errors.extend(
                _receipt_hardening_errors(
                    receipt_path,
                    matrix_dir,
                    args.reviewed_commit,
                    plan_snapshot,
                    args.plan,
                    args.phase,
                    args.experiment_module,
                )
            )

    # Preflight every destination so one bad target cannot be discovered only
    # after an earlier target has already been published.
    for matrix_dir, _rows in prepared:
        target = matrix_dir / "raw_results.json"
        if os.path.lexists(target) and (
            os.path.islink(target) or not os.path.isfile(target)
        ):
            errors.append(
                f"raw-results target {target} is a symlink or non-regular file"
            )
        links = rg.symlink_component_names(Path(os.path.abspath(matrix_dir)))
        if links:
            errors.append(
                f"raw-results target parent has a symlink/reparse component: {links[0]}"
            )

    if errors:
        print("[build-raw-results] GATE FAILED (nothing written):")
        for error in errors:
            print(f"  - {error}")
        sys.exit(2)

    for matrix_dir, rows in prepared:
        out = matrix_dir / "raw_results.json"
        rg.atomic_write_json(out, rows)
        print(f"{matrix_dir}: {len(rows)} runs -> {out}")


if __name__ == "__main__":
    main()
