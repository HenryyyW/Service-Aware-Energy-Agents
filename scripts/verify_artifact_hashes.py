#!/usr/bin/env python3
"""Verify artifact hashes and provenance for a protected matrix leg.

Reconstructed on ``rebuild/qa-gates-2026-11-23`` after the box migration lost
the previous, never-pushed verifier. It re-checks, against the actual bytes:

* every run has a non-empty ``result.json`` and a runtime-shaped
  ``manifest.json`` (``run_id``/``scenario_id``/``controller``/``random_seed``/
  ``scenario_config_sha256``/``git_commit``/``git_dirty``);
* ``manifest.git_commit`` equals ``--reviewed-commit`` and
  ``manifest.git_dirty`` is ``false`` (no run may claim a dirty tree);
* the plan's ``uv_lock_sha256`` matches the repository ``uv.lock``;
* every ``--receipt`` is hardened with :mod:`scripts.release_gate`: it must be
  ``completed``, bind its own stored approval identity (the approval file is
  re-read and its raw-byte digest recomputed), carry timezone-aware
  ``started_at``/``completed_at``, bind the reviewed commit, the packaged
  matrix directory name, and every recorded config/policy/uv.lock byte
  digest recomputed against the repository;
* the output directory name equals the receipt's ``output_dir_name``.

Exit codes: 0 all checks pass, 2 any check fails (structured single lines),
1 self-test failure. Read-only: this verifier never writes.

Usage::

    python scripts/verify_artifact_hashes.py --matrix <leg-dir> \\
        --plan-file docs/release/run_plan.json --reviewed-commit <40-hex> \\
        [--receipt <leg-dir>/receipts/d_audit.json ...]

    python scripts/verify_artifact_hashes.py --self-test
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Optional

try:
    from scripts import release_gate as rg
except ImportError:  # direct script execution
    import release_gate as rg  # type: ignore

REPO = Path(__file__).resolve().parents[1]
REQUIRED_MANIFEST_KEYS = (
    "run_id",
    "scenario_id",
    "controller",
    "random_seed",
    "scenario_config_sha256",
    "git_commit",
    "git_dirty",
)


def _load_json(path: Path) -> tuple[Optional[object], Optional[str]]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except FileNotFoundError:
        return None, f"{path} not found"
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"{path} unreadable/corrupt: {exc}"


def run_dirs(matrix: Path) -> list[Path]:
    return sorted(path.parent for path in Path(matrix).glob("scenario_*/*/result.json"))


def manifest_errors(run_dir: Path, reviewed_commit: str) -> list[str]:
    errors: list[str] = []
    label = run_dir.name
    result_path = run_dir / "result.json"
    if not result_path.is_file() or result_path.stat().st_size == 0:
        errors.append(f"{label}: result.json missing or empty")
    manifest, load_error = _load_json(run_dir / "manifest.json")
    if load_error:
        return errors + [f"{label}: {load_error}"]
    if not isinstance(manifest, dict):
        return errors + [f"{label}: manifest.json is not a JSON object"]
    missing = [key for key in REQUIRED_MANIFEST_KEYS if key not in manifest]
    if missing:
        errors.append(f"{label}: manifest missing keys {missing}")
    if manifest.get("run_id") != label:
        errors.append(
            f"{label}: manifest.run_id {manifest.get('run_id')!r} != directory "
            f"{label!r}"
        )
    digest = manifest.get("scenario_config_sha256")
    if not rg.SHA256_RE.match(str(digest)):
        errors.append(f"{label}: manifest.scenario_config_sha256 is not 64-hex")
    if manifest.get("git_commit") != reviewed_commit:
        errors.append(
            f"{label}: manifest.git_commit {manifest.get('git_commit')!r} != "
            f"reviewed {reviewed_commit!r}"
        )
    if manifest.get("git_dirty") is not False:
        errors.append(
            f"{label}: manifest.git_dirty {manifest.get('git_dirty')!r} is not false"
        )
    return errors


def receipt_errors(
    receipt_path: Path,
    *,
    matrix: Path,
    reviewed_commit: str,
    plan_doc: dict,
) -> list[str]:
    receipt, load_error = _load_json(receipt_path)
    if load_error:
        return [f"receipt {load_error}"]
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
    identity = dict(
        invocation_id=str(receipt.get("invocation_id")),
        run_plan_id=plan_doc.get("run_plan_id"),
        plan=approval.doc.get("plan"),
        phase=approval.doc.get("phase"),
        subset=approval.doc.get("subset"),
        reviewed_commit=reviewed_commit,
        output_dir_name=Path(matrix).name,
        approval_path=approval.path,
        approval_sha256=approval.sha256,
        max_steps=rg.REQUIRED_MAX_STEPS,
        retries=rg.REQUIRED_RETRIES,
    )
    errors = rg.receipt_identity_errors(receipt, **identity)
    errors.extend(rg.receipt_binding_errors(receipt, REPO))
    if approval.doc.get("reviewed_commit") != reviewed_commit:
        errors.append("receipt approval reviewed_commit != --reviewed-commit")
    if approval.doc.get("output_dir_name") != Path(matrix).name:
        errors.append(
            f"receipt approval output_dir_name "
            f"{approval.doc.get('output_dir_name')!r} != matrix name "
            f"{Path(matrix).name!r}"
        )
    return errors


def verify(
    matrix: Path,
    *,
    plan_file: Path,
    reviewed_commit: str,
    receipts: list[Path],
) -> list[str]:
    errors: list[str] = []
    matrix = Path(matrix)
    if not matrix.is_dir():
        return [f"matrix directory not found: {matrix}"]
    try:
        plan_doc = rg.load_plan_file(plan_file)
    except rg.GateError as exc:
        return [str(exc)]
    if plan_doc.get("reviewed_commit") != reviewed_commit:
        errors.append(
            f"plan reviewed_commit {plan_doc.get('reviewed_commit')!r} != "
            f"--reviewed-commit {reviewed_commit!r}"
        )
    errors.extend(rg.env_binding_errors(plan_doc, REPO))
    dirs = run_dirs(matrix)
    if not dirs:
        errors.append(f"no run directories with result.json under {matrix}")
    for run_dir in dirs:
        errors.extend(manifest_errors(run_dir, reviewed_commit))
    for receipt_path in receipts:
        if not os.path.lexists(receipt_path):
            errors.append(f"receipt {receipt_path} not found")
            continue
        errors.extend(
            receipt_errors(
                Path(receipt_path),
                matrix=matrix,
                reviewed_commit=reviewed_commit,
                plan_doc=plan_doc,
            )
        )
    return errors


# --------------------------------------------------------------------------- #
# self-test (hermetic: temp repo + runtime-shaped manifest/receipt)
# --------------------------------------------------------------------------- #
def _git(repo: Path, *args: str) -> None:
    import subprocess

    subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )


def _fixture_repo(root: Path) -> tuple[Path, str]:
    repo = root / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "qa@example.invalid")
    _git(repo, "config", "user.name", "QA")
    (repo / "uv.lock").write_text("lock\n")
    (repo / "configs").mkdir()
    (repo / "configs" / "scenario_d.yaml").write_text("scenario: d\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "fixture")
    commit = (
        __import__("subprocess")
        .run(
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )
        .stdout.strip()
    )
    return repo, commit


def _write_plan(repo: Path, commit: str) -> Path:
    plan = repo / "docs" / "release" / "run_plan.json"
    plan.parent.mkdir(parents=True, exist_ok=True)
    plan.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "run_plan_id": "plan-fixture",
                "reviewed_commit": commit,
                "uv_lock_sha256": rg.sha256_file(repo / "uv.lock"),
                "subsets": {
                    "primary": {"main": None, "d_audit": None},
                    "fallback": {"all": None},
                },
            },
            indent=2,
        )
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "plan")
    return plan


def self_test() -> int:
    from datetime import datetime, timezone

    failures: list[str] = []
    checks = 0

    def check(label: str, condition: bool, detail: str = "") -> None:
        nonlocal checks
        checks += 1
        if condition:
            print(f"[artifact-hashes-self-test] PASS {label}")
        else:
            failures.append(label)
            print(f"[artifact-hashes-self-test] FAIL {label} {detail}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        repo, commit = _fixture_repo(root)
        plan_path = _write_plan(repo, commit)
        matrix = (
            root / f"baxis_rerun_pooltou_contract60_{commit[:7]}_2026-11-23_primary"
        )
        run_dir = matrix / "scenario_d" / "scenario_d_rule_based_42"
        run_dir.mkdir(parents=True)
        (run_dir / "result.json").write_text(json.dumps({"run_id": run_dir.name}))
        manifest = {
            "run_id": run_dir.name,
            "scenario_id": "scenario_d",
            "controller": {"type": "rule_based"},
            "random_seed": 42,
            "scenario_config_sha256": "0" * 64,
            "git_commit": commit,
            "git_dirty": False,
            "python": "3.11.17",
            "packages": {"numpy": "1.26.0"},
            "timestep_minutes": 60,
            "history_steps": 168,
        }
        (run_dir / "manifest.json").write_text(json.dumps(manifest))

        approval_dir = root / "approvals"
        approval_dir.mkdir()
        approval_path = approval_dir / "ap-001.json"
        approval_path.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "approval_id": "ap-001",
                    "run_plan_id": "plan-fixture",
                    "plan": "primary",
                    "phase": "pooltou",
                    "subset": "d_audit",
                    "reviewed_commit": commit,
                    "output_dir_name": matrix.name,
                    "max_steps": 168,
                    "retries": 0,
                    "python": sys.executable,
                    "uv_lock_sha256": rg.sha256_file(repo / "uv.lock"),
                    "approved_at": datetime.now(timezone.utc).isoformat(),
                    "approver": "self-test",
                    "fallback_approved": False,
                },
                indent=2,
            )
        )
        receipt_path = matrix / "receipts" / "d_audit.json"
        receipt_path.parent.mkdir(parents=True)
        receipt = {
            "schema_version": 1,
            "invocation_id": "primary:pooltou:d_audit",
            "run_plan_id": "plan-fixture",
            "plan": "primary",
            "phase": "pooltou",
            "subset": "d_audit",
            "reviewed_commit": commit,
            "output_dir_name": matrix.name,
            "approval_path": str(approval_path),
            "approval_sha256": rg.sha256_file(approval_path),
            "state": "completed",
            "max_steps": 168,
            "retries": 0,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "counts": {"completed": 1, "total": 1},
            "cells": [run_dir.name],
            "config_sha256": {
                "configs/scenario_d.yaml": rg.sha256_file(
                    repo / "configs" / "scenario_d.yaml"
                )
            },
            "policy_sha256": {},
            "uv_lock_sha256": rg.sha256_file(repo / "uv.lock"),
            "dataset_sha256": "0" * 64,
        }
        receipt_path.write_text(json.dumps(receipt, indent=2))

        original_repo = REPO
        try:
            globals()["REPO"] = repo
            check(
                "runtime-shaped matrix + hardened receipt passes",
                verify(
                    matrix,
                    plan_file=plan_path,
                    reviewed_commit=commit,
                    receipts=[receipt_path],
                )
                == [],
                str(
                    verify(
                        matrix,
                        plan_file=plan_path,
                        reviewed_commit=commit,
                        receipts=[receipt_path],
                    )
                ),
            )
            # Dirty manifest.
            dirty = dict(manifest)
            dirty["git_dirty"] = True
            (run_dir / "manifest.json").write_text(json.dumps(dirty))
            check(
                "dirty manifest rejected",
                any(
                    "git_dirty" in e
                    for e in verify(
                        matrix,
                        plan_file=plan_path,
                        reviewed_commit=commit,
                        receipts=[],
                    )
                ),
            )
            (run_dir / "manifest.json").write_text(json.dumps(manifest))
            # Config changed after the receipt was written.
            config = repo / "configs" / "scenario_d.yaml"
            config.write_text("scenario: d-changed\n")
            check(
                "config byte binding enforced",
                any(
                    "config_sha256" in e
                    for e in verify(
                        matrix,
                        plan_file=plan_path,
                        reviewed_commit=commit,
                        receipts=[receipt_path],
                    )
                ),
            )
            config.write_text("scenario: d\n")
            # Approval tampered after the receipt.
            original_approval = approval_path.read_text()
            tampered = json.loads(original_approval)
            tampered["approver"] = "someone-else"
            approval_path.write_text(json.dumps(tampered, indent=2))
            check(
                "tampered approval rejected",
                any(
                    ("approval identity failed" in e) or ("approval_sha256" in e)
                    for e in verify(
                        matrix,
                        plan_file=plan_path,
                        reviewed_commit=commit,
                        receipts=[receipt_path],
                    )
                ),
            )
            approval_path.write_text(original_approval)
            # Missing result.
            (run_dir / "result.json").unlink()
            check(
                "missing result.json rejected",
                any(
                    "result.json" in e
                    for e in verify(
                        matrix,
                        plan_file=plan_path,
                        reviewed_commit=commit,
                        receipts=[],
                    )
                ),
            )
        finally:
            globals()["REPO"] = original_repo

    if failures:
        print(
            f"[artifact-hashes-self-test] {len(failures)}/{checks} check(s) "
            f"FAILED: " + "; ".join(failures)
        )
        return 1
    print(f"[artifact-hashes-self-test] all {checks} checks passed")
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", default=None)
    parser.add_argument("--plan-file", default="docs/release/run_plan.json")
    parser.add_argument("--reviewed-commit", default=None)
    parser.add_argument("--receipt", action="append", default=[])
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)
    if args.self_test:
        return self_test()
    if not args.matrix or not args.reviewed_commit:
        print(
            "[artifact-hashes] REJECTED: --matrix and --reviewed-commit are " "required"
        )
        return 2
    plan_path = Path(args.plan_file)
    if not plan_path.is_absolute():
        plan_path = REPO / plan_path
    errors = verify(
        Path(args.matrix),
        plan_file=plan_path,
        reviewed_commit=args.reviewed_commit,
        receipts=[Path(r) for r in args.receipt],
    )
    if errors:
        print(f"[artifact-hashes] {len(errors)} problem(s):")
        for error in errors:
            print(f"  - {error}")
        return 2
    print("[artifact-hashes] OK: manifests, uv.lock and receipts match the bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
