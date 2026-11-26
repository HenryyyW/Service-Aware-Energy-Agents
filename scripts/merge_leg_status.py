#!/usr/bin/env python3
"""Aggregate protected invocation receipts and per-subset summaries.

Reads ``receipts/<subset>.json`` and ``summary_<subset>.json`` from each
protected ``baxis_rerun_*`` invocation root and writes
``merge_status.json`` / ``merge_summary.json`` to a separate aggregate
directory with:

* ``invocation_states`` — per-subset receipt state, summary finished flag
  and counts;
* ``invocations_finished`` — how many expected invocations have a valid
  completed receipt, a finished summary and complete artifact sets;
* ``phase_complete`` — true only when *every* expected subset of the selected
  phase is finished (primary aggregates ``main`` AND ``d_audit``; a finished
  ``main`` alone never reports phase_complete);
* ``phase_finished`` — alias of ``phase_complete``.

Release-level aggregation uses explicit ``--invocation-root PHASE:SUBSET=PATH``
mappings and requires every phase/subset identity. Only that global mode may
emit ``plan_complete``.

Every receipt is hardened before any write: it must be ``completed``, bind
its own stored approval identity (the approval file is re-read from the
receipt's recorded path and its raw-byte digest recomputed — tampering with
either side is rejected), bind the reviewed commit / plan / phase / subset /
canonical output, pass the config/policy/uv.lock byte bindings recomputed
against the actual repository files, and every recorded cell must have a
complete artifact set. The git gate (actual HEAD == reviewed commit, clean
tree including untracked files) runs before any write. Every required subset
must have exactly one explicit invocation root and a valid completed receipt;
a missing, duplicate, unexpected, or invalid receipt fails closed with exit 2
and zero writes. All writes go through exclusive temp files committed with
``os.replace``; symlinked or non-regular targets are rejected.

Usage::

    python scripts/merge_leg_status.py --output-dir <aggregate-dir> \\
        --subset-root main=<main-root> --subset-root d_audit=<audit-root> \\
        --plan primary --phase pooltou --reviewed-commit <40-hex> \\
        --experiment-module experiments.run_experiment \\
        [--plan-file docs/release/run_plan.json]

    python scripts/merge_leg_status.py --output-dir <release-aggregate-dir> \\
        --invocation-root pooltou:main=<main-root> \\
        --invocation-root pooltou:d_audit=<audit-root> \\
        --invocation-root lmp:main=<lmp-main-root> \\
        --invocation-root lmp:d_audit=<lmp-audit-root> \\
        --invocation-root p2p:main=<p2p-main-root> \\
        --invocation-root p2p:d_audit=<p2p-audit-root> \\
        --plan primary --reviewed-commit <40-hex> \\
        --experiment-module experiments.run_experiment \\
        [--plan-file docs/release/run_plan.json]

    python scripts/merge_leg_status.py --self-test
"""

from __future__ import annotations

import argparse
import json
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional

try:
    from scripts import release_gate as rg
    from scripts import run_benchmark_supervisor as sup
except ImportError:  # direct script execution
    import release_gate as rg  # type: ignore
    import run_benchmark_supervisor as sup  # type: ignore

REPO = Path(__file__).resolve().parents[1]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        default=None,
        help="Aggregate output directory for merge_status.json/merge_summary.json",
    )
    parser.add_argument(
        "--subset-root",
        action="append",
        default=[],
        metavar="SUBSET=PATH",
        help="Phase-local invocation output root for one required subset; repeat "
        "for each subset in the selected phase",
    )
    parser.add_argument(
        "--invocation-root",
        action="append",
        default=[],
        metavar="PHASE:SUBSET=PATH",
        help="Release-level invocation root; repeat for every phase and subset",
    )
    parser.add_argument("--plan", default=None, choices=list(rg.PLANS))
    parser.add_argument("--phase", default=None, choices=list(rg.PHASES))
    parser.add_argument("--reviewed-commit", default=None)
    parser.add_argument("--plan-file", default="docs/release/run_plan.json")
    parser.add_argument(
        "--experiment-module",
        default=None,
        help="Authoritative experiment module bound by the reviewed approvals",
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Run the built-in fixture self-test (uses only temp directories)",
    )
    return parser


def _parse_subset_roots(values: list[str]) -> tuple[dict[str, Path], list[str]]:
    """Parse repeated ``subset=path`` arguments without silent replacement."""
    roots: dict[str, Path] = {}
    errors: list[str] = []
    for value in values:
        subset, separator, raw_path = value.partition("=")
        if not separator or not subset or not raw_path:
            errors.append(f"--subset-root must be SUBSET=PATH, got {value!r}")
            continue
        if subset in roots:
            errors.append(f"--subset-root duplicate subset {subset!r}")
            continue
        roots[subset] = Path(raw_path)
    return roots, errors


def _parse_invocation_roots(
    values: list[str],
) -> tuple[dict[tuple[str, str], Path], list[str]]:
    """Parse repeated ``phase:subset=path`` release-root arguments."""
    roots: dict[tuple[str, str], Path] = {}
    errors: list[str] = []
    for value in values:
        identity, separator, raw_path = value.partition("=")
        phase, phase_separator, subset = identity.partition(":")
        if (
            not separator
            or not phase_separator
            or not phase
            or not subset
            or not raw_path
        ):
            errors.append(f"--invocation-root must be PHASE:SUBSET=PATH, got {value!r}")
            continue
        key = (phase, subset)
        if key in roots:
            errors.append(f"--invocation-root duplicate invocation {phase}:{subset}")
            continue
        roots[key] = Path(raw_path)
    return roots, errors


def _subset_errors(plan: str, subsets: list[str]) -> list[str]:
    allowed = rg.FALLBACK_SUBSETS if plan == "fallback" else rg.PRIMARY_SUBSETS
    return [
        f"subset '{subset}' not allowed for plan '{plan}' "
        f"(allowed: {', '.join(allowed)})"
        for subset in subsets
        if subset not in allowed
    ]


def _load_json(path: Path) -> tuple[Optional[object], Optional[str]]:
    payload, error = rg.load_json_checked(Path(path), f"JSON file {path}")
    return payload, error


def _summary_state(path: Path) -> tuple[dict, Optional[str]]:
    """Read one invocation summary without following links or special files.

    A missing summary means the invocation is incomplete and is represented as
    ``finished: false``.  An existing but malformed, symlinked, or non-regular
    summary is an invalid release input and must fail closed.
    """
    payload, error = _load_json(Path(path))
    if error:
        if os.path.lexists(Path(path)):
            return {}, error
        return {"finished": False, "counts": {}}, None
    if not isinstance(payload, dict):
        return {}, f"JSON file {path} root must be a JSON object"
    counts = payload.get("counts")
    return {
        "finished": payload.get("finished") is True,
        "counts": counts if isinstance(counts, dict) else {},
    }, None


def hardened_subset_errors(
    receipt_path: Path,
    output_dir: Path,
    *,
    plan: str,
    phase: str,
    subset: str,
    reviewed_commit: str,
    plan_doc: dict,
    plan_path: Path,
    plan_sha256: str,
    expected_experiment_module: str,
) -> list[str]:
    """Full hardening of one stored receipt (read-only)."""
    errors: list[str] = []
    errors.extend(
        rg.canonical_output_name_errors(
            output_dir,
            phase,
            plan,
            reviewed_commit,
            subset=subset,
            approval_root=rg.resolve_approval_root(),
        )
    )
    expected_receipt_path = Path(output_dir) / "receipts" / f"{subset}.json"
    if os.path.normcase(os.path.abspath(receipt_path)) != os.path.normcase(
        os.path.abspath(expected_receipt_path)
    ):
        errors.append(
            f"receipt path {receipt_path} is not canonical {expected_receipt_path}"
        )
    receipt, load_error = _load_json(receipt_path)
    if load_error:
        return [f"receipt {load_error}"]
    rg.invocation_id_for(plan, phase, subset)
    approval_path = receipt.get("approval_path") if isinstance(receipt, dict) else None
    if not isinstance(approval_path, str) or not approval_path:
        return ["receipt approval_path missing"]
    approval_file = Path(approval_path)
    if not approval_file.is_absolute():
        approval_file = Path(os.path.abspath(REPO / approval_file))
    try:
        approval = rg.load_approval(
            approval_file, REPO, approval_root=rg.resolve_approval_root()
        )
    except rg.GateError as exc:
        return [
            f"receipt's stored approval identity failed: {exc} "
            f"(approval tamper or move rejected)"
        ]
    cells, inventory_errors = rg.derive_inventory(plan_doc, plan, phase, subset)
    errors.extend(inventory_errors)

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
        plan_sha256=plan_sha256,
    )
    errors.extend(binding_errors)
    expected_identity = rg.expected_approval_identity(
        plan=plan,
        phase=phase,
        subset=subset,
        plan_id=plan_doc.get("plan_id", ""),
        reviewed_commit=reviewed_commit,
        inventory_sha256=rg.inventory_digest(cells),
        output_dir=output_dir,
        environment_lock_sha256=plan_doc.get("environment_lock_sha256", ""),
        max_steps=rg.REQUIRED_MAX_STEPS,
        retries=rg.REQUIRED_RETRIES,
        python_version=rg.REQUIRED_PYTHON_VERSION,
        experiment_module=expected_experiment_module,
        input_bindings=input_bindings_map,
    )
    # Use shared contract stored_receipt_errors which validates receipt schema,
    # approval binding, artifact set, and run_ids.
    stored_errors, _ = rg.stored_receipt_errors(
        receipt_path,
        repo_root=REPO,
        output_dir=output_dir,
        cells=cells,
        expected_approval=expected_identity,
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

    # Additional checks: approval/receipt field consistency
    approval_doc = approval.doc
    for key in ("plan", "phase", "subset", "reviewed_commit"):
        if approval_doc.get(key) != receipt.get(key):
            errors.append(
                f"approval {key} {approval_doc.get(key)!r} != receipt "
                f"{receipt.get(key)!r} (approval/recipient mismatch)"
            )
    if approval_doc.get("output_dir") != str(Path(os.path.abspath(output_dir))):
        errors.append(
            f"approval output_dir {approval_doc.get('output_dir')!r} "
            f"!= output dir {output_dir!r}"
        )
    # The shared receipt/store checks already bind the exact planned run ids
    # and physical cells. Do not re-parse scenario ids from filenames: the plan
    # cell is the authoritative identity.
    return errors


def merge(
    output_dir: Path,
    *,
    plan: str,
    phase: str,
    subset_roots: dict[str, Path],
    reviewed_commit: str,
    plan_file: str,
    experiment_module: str,
) -> int:
    output_dir = Path(output_dir)
    plan_path = Path(plan_file)
    if not plan_path.is_absolute():
        plan_path = REPO / plan_path
    errors: list[str] = []
    required_subsets = list(rg.required_subsets_for_plan(plan))
    supplied_subsets = set(subset_roots)
    missing = [subset for subset in required_subsets if subset not in supplied_subsets]
    unexpected = sorted(supplied_subsets - set(required_subsets))
    if missing:
        errors.append(f"missing required subset root(s): {missing}")
    if unexpected:
        errors.append(f"unexpected subset root(s): {unexpected}")
    root_keys = [
        os.path.normcase(os.path.abspath(str(root))) for root in subset_roots.values()
    ]
    if len(set(root_keys)) != len(root_keys):
        errors.append("an invocation output root was reused by multiple subsets")
    aggregate_key = os.path.normcase(os.path.abspath(str(output_dir)))
    if aggregate_key in set(root_keys) or any(
        rg.paths_overlap(output_dir, root) for root in subset_roots.values()
    ):
        errors.append(
            "aggregate output directory must be separate from invocation roots"
        )
    if not output_dir.is_absolute():
        errors.append("aggregate output directory must be absolute")
    if os.path.lexists(output_dir) and not output_dir.is_dir():
        errors.append(
            "aggregate output directory must be a directory, not a file or special path"
        )
    aggregate_links = rg.symlink_component_names(Path(os.path.abspath(output_dir)))
    if aggregate_links:
        errors.append(
            "aggregate output directory has a symlink/reparse path component: "
            f"{aggregate_links[0]}"
        )
    try:
        aggregate_inside_repo = os.path.commonpath(
            [os.path.abspath(output_dir), os.path.abspath(REPO)]
        ) == os.path.abspath(REPO)
    except ValueError:
        aggregate_inside_repo = False
    if aggregate_inside_repo:
        errors.append("aggregate output directory must be outside the checkout")
    if errors:
        print("[merge] REJECTED:")
        for error in errors:
            print(f"  - {error}")
        return 2

    gate_errors = rg.git_gate_errors(REPO, reviewed_commit)
    if gate_errors:
        print("[merge] GIT GATE FAILED (nothing written):")
        for error in gate_errors:
            print(f"  - {error}")
        return 2
    try:
        plan_snapshot = rg.load_plan_snapshot(plan_path)
    except rg.GateError as exc:
        print(f"[merge] REJECTED: {exc}")
        return 2
    plan_doc = plan_snapshot.doc
    if plan_doc.get("reviewed_commit") != reviewed_commit:
        print(
            f"[merge] REJECTED: plan reviewed_commit "
            f"{plan_doc.get('reviewed_commit')!r} != --reviewed-commit "
            f"{reviewed_commit!r}"
        )
        return 2
    errors.extend(rg.env_binding_errors(plan_doc, REPO))

    invocation_states: dict[str, dict] = {}
    for subset in required_subsets:
        invocation_root = Path(subset_roots[subset])
        receipt_path = invocation_root / "receipts" / f"{subset}.json"
        if not os.path.lexists(receipt_path):
            errors.append(f"{subset}: receipt missing at {receipt_path}")
            continue
        subset_errors = hardened_subset_errors(
            receipt_path,
            invocation_root,
            plan=plan,
            phase=phase,
            subset=subset,
            reviewed_commit=reviewed_commit,
            plan_doc=plan_doc,
            plan_path=plan_snapshot.path,
            plan_sha256=plan_snapshot.sha256,
            expected_experiment_module=experiment_module,
        )
        if subset_errors:
            errors.extend(f"{subset}: {error}" for error in subset_errors)
            continue
        summary_state, summary_error = _summary_state(
            invocation_root / f"summary_{subset}.json"
        )
        if summary_error:
            errors.append(f"{subset}: summary {summary_error}")
            continue
        invocation_states[subset] = {
            "receipt_state": "completed",
            "summary_finished": summary_state["finished"],
            "counts": summary_state["counts"],
            "output_dir": str(Path(os.path.abspath(invocation_root))),
        }
        print(f"[merge] {subset}: valid completed receipt")
    if errors:
        print("[merge] failing closed: incomplete or invalid plan coverage")
        for error in errors:
            print(f"  - {error}")
        print("[merge] nothing written")
        return 2

    # Re-read the plan and every receipt-bound input immediately before the
    # state-changing aggregate write. A concurrent replacement cannot leave an
    # aggregate attesting stale plan, approval, input, or artifact bytes.
    errors.extend(rg.plan_snapshot_current_errors(plan_snapshot))
    for subset in required_subsets:
        invocation_root = Path(subset_roots[subset])
        receipt_path = invocation_root / "receipts" / f"{subset}.json"
        errors.extend(
            f"{subset}: {error}"
            for error in hardened_subset_errors(
                receipt_path,
                invocation_root,
                plan=plan,
                phase=phase,
                subset=subset,
                reviewed_commit=reviewed_commit,
                plan_doc=plan_doc,
                plan_path=plan_snapshot.path,
                plan_sha256=plan_snapshot.sha256,
                expected_experiment_module=experiment_module,
            )
        )
        summary_state, summary_error = _summary_state(
            invocation_root / f"summary_{subset}.json"
        )
        if summary_error:
            errors.append(f"{subset}: summary {summary_error}")
            continue
        state = invocation_states.get(subset)
        if state is not None:
            state["summary_finished"] = summary_state["finished"]
            state["counts"] = summary_state["counts"]
    if errors:
        print("[merge] failing closed: release inputs changed before aggregate write")
        for error in errors:
            print(f"  - {error}")
        print("[merge] nothing written")
        return 2

    invocations_finished = sum(
        1
        for state in invocation_states.values()
        if state.get("receipt_state") == "completed"
        and state.get("summary_finished") is True
    )
    phase_complete = (
        invocations_finished == len(required_subsets) and invocations_finished > 0
    )
    aggregate = {
        "schema_version": 1,
        "output_dir": str(Path(os.path.abspath(output_dir))),
        "output_dir_name": output_dir.name,
        "run_plan_id": plan_doc.get("plan_id"),
        "plan": plan,
        "phase": phase,
        "expected_subsets": required_subsets,
        "reviewed_commit": reviewed_commit,
        "invocation_states": invocation_states,
        "invocations_finished": invocations_finished,
        "phase_complete": phase_complete,
        "phase_finished": phase_complete,
        "updated_at": sup.utc_now(),
    }
    for name in ("merge_status.json", "merge_summary.json"):
        target = output_dir / name
        if os.path.lexists(target) and (
            _is_reparse_target(target) or not os.path.isfile(target)
        ):
            print(f"[merge] REJECTED: {target} is a symlink or non-regular file")
            return 2
    rg.atomic_write_json(output_dir / "merge_status.json", aggregate)
    rg.atomic_write_json(output_dir / "merge_summary.json", aggregate)
    print(
        f"[merge] wrote merge_status.json/merge_summary.json: "
        f"invocations_finished={invocations_finished}/{len(required_subsets)} "
        f"phase_complete={phase_complete}"
    )
    return 0


def merge_release(
    output_dir: Path,
    *,
    plan: str,
    invocation_roots: dict[tuple[str, str], Path],
    reviewed_commit: str,
    plan_file: str,
    experiment_module: str,
) -> int:
    """Validate and aggregate every phase/subset invocation of one plan.

    This is the only release-level coordinator that may emit
    ``plan_complete``. Phase-local aggregation remains available for operator
    feedback, but it reports ``phase_complete`` only.
    """
    output_dir = Path(output_dir)
    plan_path = Path(plan_file)
    if not plan_path.is_absolute():
        plan_path = REPO / plan_path
    errors: list[str] = []
    required_subsets = list(rg.required_subsets_for_plan(plan))
    expected_keys = {
        (phase, subset) for phase in rg.PHASES for subset in required_subsets
    }
    supplied_keys = set(invocation_roots)
    missing = sorted(expected_keys - supplied_keys)
    unexpected = sorted(supplied_keys - expected_keys)
    if missing:
        errors.append(
            "missing required release invocation root(s): "
            + ", ".join(f"{phase}:{subset}" for phase, subset in missing)
        )
    if unexpected:
        errors.append(
            "unexpected release invocation root(s): "
            + ", ".join(f"{phase}:{subset}" for phase, subset in unexpected)
        )

    root_keys = [
        os.path.normcase(os.path.abspath(str(root)))
        for root in invocation_roots.values()
    ]
    if len(set(root_keys)) != len(root_keys):
        errors.append("an invocation output root was reused by multiple identities")
    if any(rg.paths_overlap(output_dir, root) for root in invocation_roots.values()):
        errors.append(
            "aggregate output directory must be separate from invocation roots"
        )
    if not output_dir.is_absolute():
        errors.append("aggregate output directory must be absolute")
    if os.path.lexists(output_dir) and not output_dir.is_dir():
        errors.append(
            "aggregate output directory must be a directory, not a file or special path"
        )
    aggregate_links = rg.symlink_component_names(Path(os.path.abspath(output_dir)))
    if aggregate_links:
        errors.append(
            "aggregate output directory has a symlink/reparse path component: "
            f"{aggregate_links[0]}"
        )
    try:
        aggregate_inside_repo = os.path.commonpath(
            [os.path.abspath(output_dir), os.path.abspath(REPO)]
        ) == os.path.abspath(REPO)
    except ValueError:
        aggregate_inside_repo = False
    if aggregate_inside_repo:
        errors.append("aggregate output directory must be outside the checkout")
    if errors:
        print("[merge-release] REJECTED:")
        for error in errors:
            print(f"  - {error}")
        print("[merge-release] nothing written")
        return 2

    gate_errors = rg.git_gate_errors(REPO, reviewed_commit)
    if gate_errors:
        print("[merge-release] GIT GATE FAILED (nothing written):")
        for error in gate_errors:
            print(f"  - {error}")
        return 2
    try:
        plan_snapshot = rg.load_plan_snapshot(plan_path)
    except rg.GateError as exc:
        print(f"[merge-release] REJECTED: {exc}")
        return 2
    plan_doc = plan_snapshot.doc
    if plan_doc.get("reviewed_commit") != reviewed_commit:
        print(
            f"[merge-release] REJECTED: plan reviewed_commit "
            f"{plan_doc.get('reviewed_commit')!r} != --reviewed-commit "
            f"{reviewed_commit!r}"
        )
        return 2
    errors.extend(rg.env_binding_errors(plan_doc, REPO))

    invocation_states: dict[str, dict] = {}
    phase_states: dict[str, dict] = {}
    for phase in rg.PHASES:
        phase_finished = 0
        for subset in required_subsets:
            invocation_root = Path(invocation_roots[(phase, subset)])
            receipt_path = invocation_root / "receipts" / f"{subset}.json"
            if not os.path.lexists(receipt_path):
                errors.append(f"{phase}:{subset}: receipt missing at {receipt_path}")
                continue
            subset_errors = hardened_subset_errors(
                receipt_path,
                invocation_root,
                plan=plan,
                phase=phase,
                subset=subset,
                reviewed_commit=reviewed_commit,
                plan_doc=plan_doc,
                plan_path=plan_snapshot.path,
                plan_sha256=plan_snapshot.sha256,
                expected_experiment_module=experiment_module,
            )
            if subset_errors:
                errors.extend(f"{phase}:{subset}: {error}" for error in subset_errors)
                continue
            summary_state, summary_error = _summary_state(
                invocation_root / f"summary_{subset}.json"
            )
            if summary_error:
                errors.append(f"{phase}:{subset}: summary {summary_error}")
                continue
            invocation_id = rg.invocation_id_for(plan, phase, subset)
            invocation_states[invocation_id] = {
                "receipt_state": "completed",
                "summary_finished": summary_state["finished"],
                "counts": summary_state["counts"],
                "output_dir": str(Path(os.path.abspath(invocation_root))),
            }
            phase_finished += int(summary_state["finished"])
            print(f"[merge-release] {invocation_id}: valid completed receipt")
        phase_states[phase] = {
            "expected_invocations": len(required_subsets),
            "invocations_finished": phase_finished,
            "phase_complete": phase_finished == len(required_subsets),
        }
    if errors:
        print("[merge-release] failing closed: incomplete or invalid release coverage")
        for error in errors:
            print(f"  - {error}")
        print("[merge-release] nothing written")
        return 2

    # Final write-boundary revalidation of the plan and every bound receipt.
    errors.extend(rg.plan_snapshot_current_errors(plan_snapshot))
    for phase in rg.PHASES:
        for subset in required_subsets:
            invocation_root = Path(invocation_roots[(phase, subset)])
            receipt_path = invocation_root / "receipts" / f"{subset}.json"
            errors.extend(
                f"{phase}:{subset}: {error}"
                for error in hardened_subset_errors(
                    receipt_path,
                    invocation_root,
                    plan=plan,
                    phase=phase,
                    subset=subset,
                    reviewed_commit=reviewed_commit,
                    plan_doc=plan_doc,
                    plan_path=plan_snapshot.path,
                    plan_sha256=plan_snapshot.sha256,
                    expected_experiment_module=experiment_module,
                )
            )
            summary_state, summary_error = _summary_state(
                invocation_root / f"summary_{subset}.json"
            )
            if summary_error:
                errors.append(f"{phase}:{subset}: summary {summary_error}")
                continue
            state = invocation_states.get(rg.invocation_id_for(plan, phase, subset))
            if state is not None:
                state["summary_finished"] = summary_state["finished"]
                state["counts"] = summary_state["counts"]
    if errors:
        print("[merge-release] failing closed: release inputs changed before write")
        for error in errors:
            print(f"  - {error}")
        print("[merge-release] nothing written")
        return 2

    invocations_finished = sum(
        1
        for state in invocation_states.values()
        if state.get("receipt_state") == "completed"
        and state.get("summary_finished") is True
    )
    plan_complete = (
        invocations_finished == len(expected_keys) and invocations_finished > 0
    )
    for phase in rg.PHASES:
        phase_finished = sum(
            1
            for subset in required_subsets
            if invocation_states.get(rg.invocation_id_for(plan, phase, subset), {}).get(
                "summary_finished"
            )
            is True
        )
        phase_states[phase] = {
            "expected_invocations": len(required_subsets),
            "invocations_finished": phase_finished,
            "phase_complete": phase_finished == len(required_subsets),
        }
    aggregate = {
        "schema_version": 1,
        "output_dir": str(Path(os.path.abspath(output_dir))),
        "output_dir_name": output_dir.name,
        "run_plan_id": plan_doc.get("plan_id"),
        "plan": plan,
        "expected_invocations": [
            rg.invocation_id_for(plan, phase, subset)
            for phase in rg.PHASES
            for subset in required_subsets
        ],
        "reviewed_commit": reviewed_commit,
        "invocation_states": invocation_states,
        "phase_states": phase_states,
        "invocations_finished": invocations_finished,
        "plan_complete": plan_complete,
        "finished": plan_complete,
        "updated_at": sup.utc_now(),
    }
    for name in ("merge_status.json", "merge_summary.json"):
        target = output_dir / name
        if os.path.lexists(target) and (
            _is_reparse_target(target) or not os.path.isfile(target)
        ):
            print(
                f"[merge-release] REJECTED: {target} is a symlink or non-regular file"
            )
            return 2
    rg.atomic_write_json(output_dir / "merge_status.json", aggregate)
    rg.atomic_write_json(output_dir / "merge_summary.json", aggregate)
    print(
        f"[merge-release] wrote merge_status.json/merge_summary.json: "
        f"invocations_finished={invocations_finished}/{len(expected_keys)} "
        f"plan_complete={plan_complete}"
    )
    return 0


def _is_reparse_target(path: Path) -> bool:
    """True when a merge target is a symlink/reparse point."""
    try:
        attributes = os.lstat(path).st_file_attributes
    except (AttributeError, OSError):
        return os.path.islink(path)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return bool(attributes & reparse_flag)


# --------------------------------------------------------------------------- #
# self-test (hermetic fixtures; never touches the real repo)
# --------------------------------------------------------------------------- #
def self_test() -> int:
    from datetime import datetime, timezone

    try:
        from scripts import preflight_rerun as pf
    except ImportError:  # direct script execution
        import preflight_rerun as pf  # type: ignore

    failures: list[str] = []
    checks = 0

    def check(label: str, condition: bool, detail: str = "") -> None:
        nonlocal checks
        checks += 1
        if condition:
            print(f"[merge-self-test] PASS {label}")
        else:
            failures.append(label)
            print(f"[merge-self-test] FAIL {label} {detail}")

    def run_id_for_cell(cell: dict) -> str:
        return f"{cell['scenario_id']}_{cell['controller']}_{cell['seed']}"

    original_repo = REPO
    original_approval_root = rg.APPROVAL_ROOT
    global_repos = [sup.REPO]
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = pf._fixture_repo(root)
            commit = pf._commit_of(repo)
            plan_path = pf._write_plan(repo, commit)
            output_dir = root / "aggregate"
            # Approvals and invocation roots use the canonical subset hierarchy.
            approval_root = root / "approval-root"
            canonical_name = (
                f"baxis_rerun_pooltou_contract60_{commit[:7]}_2026-11-23_primary"
            )

            def subset_root(subset: str) -> Path:
                return approval_root / "primary" / "pooltou" / subset / canonical_name

            def _write_valid_artifacts(
                run_dir: Path, commit: str, scenario_id: str, controller: str, seed: int
            ):
                """Write writer-shaped contract-valid result.json, manifest.json, and all required companion artifacts."""
                import hashlib

                config_payload = b"scenario: d"
                scenario_config_sha256 = hashlib.sha256(config_payload).hexdigest()
                result_data = {
                    "run_id": run_dir.name,
                    "scenario_id": scenario_id,
                    "controller_type": controller,
                    "controller_config": {},
                    "status": "completed",
                    "random_seed": seed,
                    "start_time": "2026-11-23T00:00:00+00:00",
                    "end_time": "2026-11-23T00:30:00+00:00",
                    "scenario_config_sha256": scenario_config_sha256,
                    "git_commit": commit,
                    "pricing_regime": "pool_tou",
                    "cost_basis": "tariff",
                    "energy": {"total_cost": 1.0},
                    "service": {},
                    "grid": {},
                    "agent": {},
                    "energy_sharing": {
                        "market_type": "uniform_price",
                        "timestep_minutes": 15,
                        "total_community_volume_kwh": 0.0,
                        "total_community_revenue": 0.0,
                        "baseline_grid_bill": 0.0,
                        "actual_grid_bill": 0.0,
                        "actual_total_bill": 0.0,
                        "total_savings_vs_baseline": 0.0,
                        "per_member": {
                            "building_0": {
                                "baseline_grid_bill": 0.0,
                                "actual_grid_bill": 0.0,
                                "actual_total_bill": 0.0,
                                "settlement_savings": 0.0,
                                "baseline_grid_import_kwh": 0.0,
                                "baseline_grid_export_kwh": 0.0,
                                "grid_import_kwh": 0.0,
                                "grid_export_kwh": 0.0,
                                "grid_import_cost": 0.0,
                                "grid_export_revenue": 0.0,
                                "demand_charge": 0.0,
                                "community_import_cost": 0.0,
                                "community_export_revenue": 0.0,
                                "net_settlement": 0.0,
                            },
                            "building_1": {
                                "baseline_grid_bill": 0.0,
                                "actual_grid_bill": 0.0,
                                "actual_total_bill": 0.0,
                                "settlement_savings": 0.0,
                                "baseline_grid_import_kwh": 0.0,
                                "baseline_grid_export_kwh": 0.0,
                                "grid_import_kwh": 0.0,
                                "grid_export_kwh": 0.0,
                                "grid_import_cost": 0.0,
                                "grid_export_revenue": 0.0,
                                "demand_charge": 0.0,
                                "community_import_cost": 0.0,
                                "community_export_revenue": 0.0,
                                "net_settlement": 0.0,
                            },
                            "building_2": {
                                "baseline_grid_bill": 0.0,
                                "actual_grid_bill": 0.0,
                                "actual_total_bill": 0.0,
                                "settlement_savings": 0.0,
                                "baseline_grid_import_kwh": 0.0,
                                "baseline_grid_export_kwh": 0.0,
                                "grid_import_kwh": 0.0,
                                "grid_export_kwh": 0.0,
                                "grid_import_cost": 0.0,
                                "grid_export_revenue": 0.0,
                                "demand_charge": 0.0,
                                "community_import_cost": 0.0,
                                "community_export_revenue": 0.0,
                                "net_settlement": 0.0,
                            },
                        },
                    },
                }
                manifest_data = {
                    "run_id": run_dir.name,
                    "scenario_id": scenario_id,
                    "controller": {"type": controller},
                    "random_seed": seed,
                    "scenario_config_sha256": scenario_config_sha256,
                    "git_commit": commit,
                    "git_dirty": False,
                    "python": "3.11.17",
                    "packages": {"numpy": "1.26.0"},
                    "timestep_minutes": 15,
                    "history_steps": 168,
                    "pricing_regime": "pool_tou",
                    "cost_basis": "tariff",
                }
                run_dir.mkdir(parents=True, exist_ok=True)
                (run_dir / "result.json").write_text(json.dumps(result_data))
                (run_dir / "manifest.json").write_text(json.dumps(manifest_data))
                # Write all required companion artifacts for protected sharing-enabled phases
                (run_dir / "trajectories.jsonl").write_text('{"timestep": 0}\n')
                (run_dir / "grid_diagnostics.jsonl").write_text('{"timestep": 0}\n')
                # Zero-trade market_results.jsonl that passes all contract validations
                market_data = {
                    "timestep": 0,
                    "market_type": "uniform_price",
                    "clearing_price": 0.0,
                    "trades": {"building_0": 0.0, "building_1": 0.0, "building_2": 0.0},
                    "settlements": {
                        "building_0": 0.0,
                        "building_1": 0.0,
                        "building_2": 0.0,
                    },
                    "total_volume_kwh": 0.0,
                    "external_grid": {
                        "residual_pool_semantics": "unmatched_p2p_energy_remains_on_grid",
                        "members": {
                            "building_0": {
                                "baseline_import_kw": 0.0,
                                "baseline_export_kw": 0.0,
                                "matched_p2p_import_kw": 0.0,
                                "matched_p2p_export_kw": 0.0,
                                "grid_import_kw": 0.0,
                                "grid_export_kw": 0.0,
                            },
                            "building_1": {
                                "baseline_import_kw": 0.0,
                                "baseline_export_kw": 0.0,
                                "matched_p2p_import_kw": 0.0,
                                "matched_p2p_export_kw": 0.0,
                                "grid_import_kw": 0.0,
                                "grid_export_kw": 0.0,
                            },
                            "building_2": {
                                "baseline_import_kw": 0.0,
                                "baseline_export_kw": 0.0,
                                "matched_p2p_import_kw": 0.0,
                                "matched_p2p_export_kw": 0.0,
                                "grid_import_kw": 0.0,
                                "grid_export_kw": 0.0,
                            },
                        },
                        "residual_pool_kwh": 0.0,
                    },
                }
                (run_dir / "market_results.jsonl").write_text(
                    json.dumps(market_data) + "\n"
                )
                # Zero-trade settlement_result.json that passes all contract validations
                settlement_data = {
                    "building_settlements": {
                        "building_0": {
                            "net_settlement": 0.0,
                            "total_bought_kwh": 0.0,
                            "total_sold_kwh": 0.0,
                            "total_grid_import_kwh": 0.0,
                            "total_grid_export_kwh": 0.0,
                            "baseline_grid_import_kwh": 0.0,
                            "baseline_grid_export_kwh": 0.0,
                            "peak_grid_import_kw": 0.0,
                            "baseline_peak_grid_import_kw": 0.0,
                            "demand_charge_rate": 0.0,
                            "actual_demand_charge": 0.0,
                            "baseline_demand_charge": 0.0,
                            "total_grid_import_cost": 0.0,
                            "total_grid_export_revenue": 0.0,
                            "baseline_grid_import_cost": 0.0,
                            "baseline_grid_export_revenue": 0.0,
                            "total_community_import_cost": 0.0,
                            "total_community_export_revenue": 0.0,
                            "total_community_import_kwh": 0.0,
                            "total_community_export_kwh": 0.0,
                            "cost_basis": "tariff",
                            "lmp_cost_usd": 0.0,
                            "lmp_revenue_usd": 0.0,
                            "interval_settlements": {"0": 0.0},
                            "metadata": {
                                "baseline_grid_bill": 0.0,
                                "actual_grid_bill": 0.0,
                                "actual_total_bill": 0.0,
                                "savings_vs_baseline": 0.0,
                                "self_sufficiency": 1.0,
                                "market_type": "uniform_price",
                            },
                        },
                        "building_1": {
                            "net_settlement": 0.0,
                            "total_bought_kwh": 0.0,
                            "total_sold_kwh": 0.0,
                            "total_grid_import_kwh": 0.0,
                            "total_grid_export_kwh": 0.0,
                            "baseline_grid_import_kwh": 0.0,
                            "baseline_grid_export_kwh": 0.0,
                            "peak_grid_import_kw": 0.0,
                            "baseline_peak_grid_import_kw": 0.0,
                            "demand_charge_rate": 0.0,
                            "actual_demand_charge": 0.0,
                            "baseline_demand_charge": 0.0,
                            "total_grid_import_cost": 0.0,
                            "total_grid_export_revenue": 0.0,
                            "baseline_grid_import_cost": 0.0,
                            "baseline_grid_export_revenue": 0.0,
                            "total_community_import_cost": 0.0,
                            "total_community_export_revenue": 0.0,
                            "total_community_import_kwh": 0.0,
                            "total_community_export_kwh": 0.0,
                            "cost_basis": "tariff",
                            "lmp_cost_usd": 0.0,
                            "lmp_revenue_usd": 0.0,
                            "interval_settlements": {"0": 0.0},
                            "metadata": {
                                "baseline_grid_bill": 0.0,
                                "actual_grid_bill": 0.0,
                                "actual_total_bill": 0.0,
                                "savings_vs_baseline": 0.0,
                                "self_sufficiency": 1.0,
                                "market_type": "uniform_price",
                            },
                        },
                        "building_2": {
                            "net_settlement": 0.0,
                            "total_bought_kwh": 0.0,
                            "total_sold_kwh": 0.0,
                            "total_grid_import_kwh": 0.0,
                            "total_grid_export_kwh": 0.0,
                            "baseline_grid_import_kwh": 0.0,
                            "baseline_grid_export_kwh": 0.0,
                            "peak_grid_import_kw": 0.0,
                            "baseline_peak_grid_import_kw": 0.0,
                            "demand_charge_rate": 0.0,
                            "actual_demand_charge": 0.0,
                            "baseline_demand_charge": 0.0,
                            "total_grid_import_cost": 0.0,
                            "total_grid_export_revenue": 0.0,
                            "baseline_grid_import_cost": 0.0,
                            "baseline_grid_export_revenue": 0.0,
                            "total_community_import_cost": 0.0,
                            "total_community_export_revenue": 0.0,
                            "total_community_import_kwh": 0.0,
                            "total_community_export_kwh": 0.0,
                            "cost_basis": "tariff",
                            "lmp_cost_usd": 0.0,
                            "lmp_revenue_usd": 0.0,
                            "interval_settlements": {"0": 0.0},
                            "metadata": {
                                "baseline_grid_bill": 0.0,
                                "actual_grid_bill": 0.0,
                                "actual_total_bill": 0.0,
                                "savings_vs_baseline": 0.0,
                                "self_sufficiency": 1.0,
                                "market_type": "uniform_price",
                            },
                        },
                    },
                    "interval_results": [
                        {
                            "interval_idx": 0,
                            "start_timestep": 0,
                            "end_timestep": 0,
                            "building_settlements": {
                                "building_0": 0.0,
                                "building_1": 0.0,
                                "building_2": 0.0,
                            },
                            "avg_clearing_price": 0.0,
                            "total_volume_kwh": 0.0,
                        }
                    ],
                    "total_community_volume_kwh": 0.0,
                    "total_community_revenue": 0.0,
                    "metadata": {
                        "num_intervals": 1,
                        "settlement_interval_timesteps": 1,
                        "timestep_minutes": 15,
                        "market_type": "uniform_price",
                    },
                }
                (run_dir / "settlement_result.json").write_text(
                    json.dumps(settlement_data) + "\n"
                )
                (run_dir / "pandapower_network.json").write_text("{}")
                (run_dir / "failure_history.json").write_text("[]")
                (run_dir / "kpis.json").write_text("{}")
                # Write the 4 plot files (deterministic release evidence)
                plots_dir = run_dir / "plots"
                plots_dir.mkdir(parents=True, exist_ok=True)
                (plots_dir / "trajectories.png").write_bytes(
                    b"\x89PNG\r\n\x1a\n"
                )  # minimal PNG header
                (plots_dir / "kpis.png").write_bytes(b"\x89PNG\r\n\x1a\n")
                (plots_dir / "grid_diagnostics.png").write_bytes(b"\x89PNG\r\n\x1a\n")
                (plots_dir / "fairness.png").write_bytes(b"\x89PNG\r\n\x1a\n")

            def make_invocation(subset: str, cell: tuple[str, str, str, int]) -> Path:
                scenario_id, config, controller, seed = cell
                invocation_root = subset_root(subset)
                approval_dir = approval_root / "primary" / "pooltou" / subset
                approval_dir.mkdir(parents=True, exist_ok=True)
                approval_path = approval_dir / "ap-001.json"
                # Use the same inventory cell for both subsets
                inventory_cell = {
                    "scenario_id": scenario_id,
                    "config": config,
                    "controller": controller,
                    "seed": seed,
                }
                inventory_sha = rg.inventory_digest([inventory_cell])
                lock_sha = rg.sha256_file(repo / "uv.lock")
                pf._write_approval(
                    approval_path,
                    commit=commit,
                    output_dir=invocation_root,
                    subset=subset,
                    approval_id="ap-001",
                    inventory_sha256=inventory_sha,
                    environment_lock_sha256=lock_sha,
                    repo=repo,
                    cells=[inventory_cell],
                    plan_path=plan_path,
                )
                run_id = f"{scenario_id}_{controller}_{seed}"
                cell_dir = invocation_root / scenario_id / run_id
                _write_valid_artifacts(cell_dir, commit, scenario_id, controller, seed)
                summary = {
                    "finished": True,
                    "counts": {"completed": 1},
                    "runs": [{"run_id": run_id, "state": "completed"}],
                }
                (invocation_root / f"summary_{subset}.json").write_text(
                    json.dumps(summary, indent=2)
                )
                # Build proper receipt using shared contract
                cells_list = [
                    {
                        "scenario_id": scenario_id,
                        "config": config,
                        "controller": controller,
                        "seed": seed,
                    }
                ]
                config_path, config_sha256 = rg.config_binding(cells_list, repo)
                policy_path, policy_sha256 = rg.policy_binding(cells_list, repo)
                artifact_hashes, _ = rg.artifact_set_from_disk(
                    invocation_root,
                    cells_list,
                    repo,
                    bound_inputs=rg.bound_input_bindings(
                        cells_list,
                        repo,
                        plan_path=plan_path,
                    ),
                )
                run_ids = [run_id_for_cell(c) for c in cells_list]
                # Build input_bindings for receipt
                input_bindings_map, _ = rg.input_binding_map(
                    cells_list,
                    repo,
                    plan_path=plan_path,
                )
                payload = rg.receipt_payload(
                    plan="primary",
                    phase="pooltou",
                    subset=subset,
                    plan_id="plan-fixture",
                    reviewed_commit=commit,
                    output_dir=invocation_root,
                    inventory_sha256=rg.inventory_digest(cells_list),
                    approval_path=approval_path,
                    approval_sha256=rg.sha256_file(approval_path),
                    config_path=config_path,
                    config_sha256=config_sha256,
                    policy_path=policy_path,
                    policy_sha256=policy_sha256,
                    started_at=datetime.now(timezone.utc).isoformat(),
                    completed_at=datetime.now(timezone.utc).isoformat(),
                    run_ids=run_ids,
                    artifact_hashes=artifact_hashes,
                    input_bindings=input_bindings_map,
                    environment_lock_sha256=rg.sha256_file(repo / "uv.lock"),
                )
                receipts = invocation_root / "receipts"
                receipts.mkdir(parents=True, exist_ok=True)
                receipt_path = receipts / f"{subset}.json"
                approval_rec = rg.load_approval(
                    approval_path, repo, approval_root=approval_root
                )
                rg.write_receipt(
                    receipt_path,
                    payload,
                    approval=approval_rec.doc,
                    approval_sha256=rg.sha256_file(approval_path),
                    checkout_root=repo,
                    cells=cells_list,
                    repo_root=repo,
                    approval_root=approval_root,
                )
                return receipt_path

            def run_merge(**overrides) -> int:
                values = dict(
                    output_dir=str(output_dir),
                    plan="primary",
                    phase="pooltou",
                    subset_roots={
                        "main": subset_root("main"),
                        "d_audit": subset_root("d_audit"),
                    },
                    reviewed_commit=commit,
                    plan_file=str(plan_path),
                    experiment_module="experiments.run_experiment",
                )
                values.update(overrides)
                # Override APPROVAL_ROOT for the test. Use the module selected at
                # import time so direct CLI execution and package imports share
                # the same release-gate state.
                rg.APPROVAL_ROOT = approval_root
                return merge(
                    Path(values["output_dir"]),
                    plan=values["plan"],
                    phase=values["phase"],
                    subset_roots=values["subset_roots"],
                    reviewed_commit=values["reviewed_commit"],
                    plan_file=values["plan_file"],
                    experiment_module=values["experiment_module"],
                )

            sup.REPO = repo
            globals()["REPO"] = repo
            main_cell = ("scenario_d", "configs/scenario_d.yaml", "rule_based", 42)
            audit_cell = ("scenario_d", "configs/scenario_d.yaml", "rule_based", 42)
            (repo / "configs" / "scenario_d.yaml").write_text("scenario: d\n")
            _git_quiet(repo, "add", "-A")
            try:
                _git_quiet(repo, "commit", "-qm", "scenario d config")
            except subprocess.CalledProcessError:
                pass  # No changes to commit
            commit = pf._commit_of(repo)
            plan_path = pf._write_plan(repo, commit)
            canonical_name = (
                f"baxis_rerun_pooltou_contract60_{commit[:7]}_2026-11-23_primary"
            )

            make_invocation("main", main_cell)
            make_invocation("d_audit", audit_cell)
            # 1. both phase-local invocations valid -> phase_complete
            code = run_merge()
            status = json.loads((output_dir / "merge_status.json").read_text())
            check("both invocations aggregated (exit 0)", code == 0)
            check(
                "phase_complete true with main+d_audit finished",
                status["phase_complete"] is True,
            )
            check("invocations_finished == 2", status["invocations_finished"] == 2)
            check(
                "phase_finished mirrors phase_complete",
                status["phase_finished"] is True,
            )
            # 2. tampered receipt digest fails closed
            receipt_path = subset_root("main") / "receipts" / "main.json"
            receipt = json.loads(receipt_path.read_text())
            receipt["artifact_hashes"][
                "scenario_d/scenario_d_rule_based_42/result.json"
            ] = ("f" * 64)
            receipt_path.write_text(json.dumps(receipt, indent=2))
            code = run_merge()
            check("tampered receipt artifact fails closed (exit 2)", code == 2)
            # Restore
            receipt_path.unlink()
            make_invocation("main", main_cell)
            # 3. tampered approval file (digest mismatch) fails closed
            approval_path = (
                approval_root / "primary" / "pooltou" / "main" / "ap-001.json"
            )
            original = approval_path.read_text()
            doc = json.loads(original)
            doc["approver"] = "someone-else"
            approval_path.write_text(json.dumps(doc, indent=2))
            code = run_merge()
            check("tampered approval file fails closed (exit 2)", code == 2)
            approval_path.write_text(original)
            # 4. missing artifact set for a receipt cell fails closed
            cell_dir = subset_root("main") / "scenario_d" / "scenario_d_rule_based_42"
            (cell_dir / "result.json").unlink()
            code = run_merge()
            check("receipt cell without artifacts fails closed", code == 2)
            # Restore valid artifacts for subsequent tests
            _write_valid_artifacts(cell_dir, commit, "scenario_d", "rule_based", 42)
            # 5. missing d_audit receipt -> phase-local aggregation fails closed
            receipt_path = subset_root("d_audit") / "receipts" / "d_audit.json"
            saved = receipt_path.read_text()
            receipt_path.unlink()
            for aggregate_name in ("merge_status.json", "merge_summary.json"):
                aggregate_target = output_dir / aggregate_name
                if aggregate_target.exists():
                    aggregate_target.unlink()
            code = run_merge()
            check("missing required receipt fails closed (exit 2)", code == 2)
            check(
                "missing required receipt writes no aggregate",
                not (output_dir / "merge_status.json").exists()
                and not (output_dir / "merge_summary.json").exists(),
            )
            receipt_path.write_text(saved)
            run_merge()
            # 6. symlinked merge_status.json target is rejected
            victim = root / "victim.json"
            victim.write_text("do not clobber\n")
            link = output_dir / "merge_status.json"
            (output_dir / "merge_status.json").unlink()
            symlink_supported = True
            try:
                os.symlink(victim, link)
            except (OSError, NotImplementedError):
                symlink_supported = False
                print(
                    "[merge-self-test] SKIP symlink target check "
                    "(creating symlinks is not permitted on this account)"
                )
            if symlink_supported:
                code = run_merge()
                check("symlinked merge target rejected (exit 2)", code == 2)
                check(
                    "symlink victim untouched",
                    victim.read_text() == "do not clobber\n",
                )
                link.unlink()
            # 7. dirty tree fails the git gate
            (repo / "untracked.txt").write_text("dirty\n")
            code = run_merge()
            check("dirty/untracked tree fails the git gate (exit 2)", code == 2)
            (repo / "untracked.txt").unlink()
            # 8. wrong reviewed commit
            code = run_merge(reviewed_commit="b" * 40)
            check("wrong reviewed commit rejected (exit 2)", code == 2)
    finally:
        sup.REPO = global_repos[0]
        globals()["REPO"] = original_repo
        rg.APPROVAL_ROOT = original_approval_root

    if failures:
        print(
            f"[merge-self-test] {len(failures)}/{checks} check(s) FAILED: "
            + "; ".join(failures)
        )
        return 1
    print(f"[merge-self-test] all {checks} checks passed")
    return 0


def _git_quiet(repo: Path, *args: str) -> None:
    import subprocess

    subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.self_test:
        return self_test()
    if args.subset_root and args.invocation_root:
        print(
            "[merge] REJECTED: --subset-root and --invocation-root are mutually "
            "exclusive"
        )
        return 2
    release_mode = bool(args.invocation_root)
    required_names = [
        "output_dir",
        "plan",
        "reviewed_commit",
        "experiment_module",
    ]
    if not release_mode:
        required_names.append("phase")
    missing = [name for name in required_names if not getattr(args, name)]
    if release_mode:
        if args.phase:
            print(
                "[merge] REJECTED: --phase is only valid with phase-local "
                "--subset-root mode"
            )
            return 2
    elif not args.subset_root:
        missing.append("subset_root")
    if missing:
        print(
            "[merge] REJECTED: missing flags: "
            + ", ".join(f"--{name.replace('_', '-')}" for name in missing)
        )
        return 2

    if release_mode:
        invocation_roots, root_errors = _parse_invocation_roots(args.invocation_root)
        if root_errors:
            print("[merge] REJECTED:")
            for error in root_errors:
                print(f"  - {error}")
            return 2
        return merge_release(
            Path(args.output_dir),
            plan=args.plan,
            invocation_roots=invocation_roots,
            reviewed_commit=args.reviewed_commit,
            plan_file=args.plan_file,
            experiment_module=args.experiment_module,
        )

    subset_roots, root_errors = _parse_subset_roots(args.subset_root)
    if root_errors:
        print("[merge] REJECTED:")
        for error in root_errors:
            print(f"  - {error}")
        return 2
    return merge(
        Path(args.output_dir),
        plan=args.plan,
        phase=args.phase,
        subset_roots=subset_roots,
        reviewed_commit=args.reviewed_commit,
        plan_file=args.plan_file,
        experiment_module=args.experiment_module,
    )


if __name__ == "__main__":
    sys.exit(main())
