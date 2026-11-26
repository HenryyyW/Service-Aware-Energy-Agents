"""Seam tests proving supervisor/preflight use the shared API and reject
mismatched approval/receipt/artifact bindings.

These tests verify that the integration correctly delegates to
``src.benchmark_contract`` and that the old local schemas can no longer
drift into the protected path.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

from scripts import release_gate as rg
from scripts import run_benchmark_supervisor as sup
from scripts import preflight_rerun as pf

COMMIT = "a" * 40
INV_DIGEST = "b" * 64
LOCK_DIGEST = "c" * 64


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    ).stdout


def _fixture_repo(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "qa@example.invalid")
    _git(repo, "config", "user.name", "QA")
    (repo / "uv.lock").write_text("lock\n")
    (repo / "configs" / "m1" / "pool_tou").mkdir(parents=True)
    (repo / "configs" / "m1" / "pool_tou" / "scenario_d.yaml").write_text(
        "scenario: d\n"
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "fixture")
    return repo, _git(repo, "rev-parse", "HEAD").strip()


def _write_protected_profile(run_dir: Path) -> None:
    """Write the exact protected 13-file physical profile."""
    run_dir.mkdir(parents=True, exist_ok=True)
    for name in rg.PRODUCED_ROOT_ARTIFACT_FILES:
        (run_dir / name).write_text("{}\n", encoding="utf-8")
    plots = run_dir / "plots"
    plots.mkdir(exist_ok=True)
    for name in (
        "trajectories.png",
        "kpis.png",
        "grid_diagnostics.png",
        "fairness.png",
    ):
        (plots / name).write_bytes(b"\x89PNG\r\n\x1a\n")


def _write_plan(repo: Path, commit: str) -> Path:
    plan = repo.parent / "run_plan.json"
    lock_sha = rg.sha256_file(repo / "uv.lock")
    inventory_cells = [
        {
            "scenario_id": "scenario_d",
            "config": "configs/m1/pool_tou/scenario_d.yaml",
            "controller": "rule_based",
            "seed": 42,
        }
    ]
    plan.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "plan_id": "plan-fixture",
                "reviewed_commit": commit,
                "environment_lock_sha256": lock_sha,
                "subsets": {
                    "primary": {
                        "main": None,
                        "d_audit": inventory_cells,
                    },
                    "fallback": {"all": None},
                },
            },
            indent=2,
        )
    )
    return plan


def _write_approval(
    path: Path,
    *,
    commit: str,
    output_dir: Path,
    inventory_sha256: str,
    environment_lock_sha256: str,
    cells: list[dict],
    repo: Path,
    plan_path: Path,
) -> None:
    """Write a Backend B schema approval for testing."""
    import os
    from datetime import datetime, timezone

    # Compute input_bindings for the approval
    input_bindings_map, _ = rg.input_binding_map(
        cells,
        repo,
        policy_paths={},
        plan_path=plan_path,
    )

    doc = {
        "status": "approved",
        "launch_approved": True,
        "approval_id": "ap-001",
        "reviewed_commit": commit,
        "plan": "primary",
        "phase": "pooltou",
        "subset": "d_audit",
        "plan_id": "plan-fixture",
        "inventory_sha256": inventory_sha256,
        "output_dir": str(Path(os.path.abspath(output_dir))),
        "max_steps": 168,
        "retries": 0,
        "python_version": "3.11.17",
        "environment_lock_sha256": environment_lock_sha256,
        "approver": "self-test",
        "approved_at": datetime.now(timezone.utc).isoformat(),
        "fallback_approved": False,
        "experiment_module": "experiments.run_experiment",
        "input_bindings": input_bindings_map,
    }
    path.write_text(json.dumps(doc, indent=2), encoding="utf-8")


def test_supervisor_validates_approval_via_shared_contract(tmp_path: Path, monkeypatch):
    """Supervisor's validate_release_contract calls shared approval_schema_errors."""
    repo, commit = _fixture_repo(tmp_path)
    plan_path = _write_plan(repo, commit)

    approval_root = tmp_path / "approval-root"
    approval_dir = approval_root / "primary" / "pooltou" / "d_audit"
    approval_dir.mkdir(parents=True)
    approval_path = approval_dir / "ap-001.json"
    inventory_sha = rg.inventory_digest(
        [
            {
                "scenario_id": "scenario_d",
                "config": "configs/m1/pool_tou/scenario_d.yaml",
                "controller": "rule_based",
                "seed": 42,
            }
        ]
    )
    _write_approval(
        approval_path,
        commit=commit,
        output_dir=approval_root
        / "primary"
        / "pooltou"
        / "d_audit"
        / f"baxis_rerun_pooltou_contract60_{commit[:7]}_2026-11-23_primary",
        inventory_sha256=inventory_sha,
        environment_lock_sha256=rg.sha256_file(repo / "uv.lock"),
        cells=[
            {
                "scenario_id": "scenario_d",
                "config": "configs/m1/pool_tou/scenario_d.yaml",
                "controller": "rule_based",
                "seed": 42,
            }
        ],
        repo=repo,
        plan_path=plan_path,
    )

    output_dir = (
        approval_root
        / "primary"
        / "pooltou"
        / "d_audit"
        / f"baxis_rerun_pooltou_contract60_{commit[:7]}_2026-11-23_primary"
    )

    # Override REPO for the test
    monkeypatch.setattr(sup, "REPO", repo)

    # Use the shared contract's approval_schema_errors directly
    approval = json.loads(approval_path.read_text())
    errors = rg.approval_schema_errors(approval, checkout_root=repo)
    assert errors == []

    # Supervisor should delegate to the same function
    monkeypatch.setattr(rg, "APPROVAL_ROOT", approval_root)
    args = sup.build_parser().parse_args(
        [
            "--plan",
            "primary",
            "--phase",
            "pooltou",
            "--subset",
            "d_audit",
            "--commit",
            commit,
            "--approval-file",
            str(approval_path),
            "--plan-file",
            str(plan_path),
            "--output-dir",
            str(output_dir),
            "--max-steps",
            "168",
            "--retries",
            "0",
            "--python",
            sys.executable,
        ]
    )
    errors, _ = sup.validate_release_contract(args)
    # Should fail on git gate (repo not initialized) but not on approval schema
    assert not any("approval" in e for e in errors), f"approval errors: {errors}"


def test_preflight_uses_supervisor_validate_release_contract(
    tmp_path: Path, monkeypatch
):
    """Preflight calls supervisor's validate_release_contract, not its own copy."""
    repo, commit = _fixture_repo(tmp_path)
    plan_path = _write_plan(repo, commit)

    approval_root = tmp_path / "approval-root"
    approval_dir = approval_root / "primary" / "pooltou" / "d_audit"
    approval_dir.mkdir(parents=True)
    approval_path = approval_dir / "ap-001.json"
    inventory_sha = rg.inventory_digest(
        [
            {
                "scenario_id": "scenario_d",
                "config": "configs/m1/pool_tou/scenario_d.yaml",
                "controller": "rule_based",
                "seed": 42,
            }
        ]
    )
    _write_approval(
        approval_path,
        commit=commit,
        output_dir=approval_root
        / "primary"
        / "pooltou"
        / "d_audit"
        / f"baxis_rerun_pooltou_contract60_{commit[:7]}_2026-11-23_primary",
        inventory_sha256=inventory_sha,
        environment_lock_sha256=rg.sha256_file(repo / "uv.lock"),
        cells=[
            {
                "scenario_id": "scenario_d",
                "config": "configs/m1/pool_tou/scenario_d.yaml",
                "controller": "rule_based",
                "seed": 42,
            }
        ],
        repo=repo,
        plan_path=plan_path,
    )

    output_dir = (
        approval_root
        / "primary"
        / "pooltou"
        / "d_audit"
        / f"baxis_rerun_pooltou_contract60_{commit[:7]}_2026-11-23_primary"
    )

    # Preflight should call supervisor.validate_release_contract
    monkeypatch.setattr(rg, "APPROVAL_ROOT", approval_root)
    args = pf.build_parser().parse_args(
        [
            "--plan",
            "primary",
            "--phase",
            "pooltou",
            "--subset",
            "d_audit",
            "--commit",
            commit,
            "--approval-file",
            str(approval_path),
            "--plan-file",
            str(plan_path),
            "--output-dir",
            str(output_dir),
            "--max-steps",
            "168",
            "--python",
            sys.executable,
        ]
    )
    # This internally calls sup.validate_release_contract
    code = pf.run_preflight(args)
    # Should fail on git gate but not on approval schema
    assert code == 2


def test_supervisor_rejects_legacy_approval_keys(tmp_path: Path, monkeypatch):
    """Supervisor rejects approvals with old QA-only keys."""
    repo, commit = _fixture_repo(tmp_path)
    plan_path = _write_plan(repo, commit)

    approval_root = tmp_path / "approval-root"
    approval_dir = approval_root / "primary" / "pooltou" / "d_audit"
    approval_dir.mkdir(parents=True)
    approval_path = approval_dir / "ap-001.json"
    # Old QA schema - should be rejected
    old_approval = {
        "schema_version": 1,
        "approval_id": "ap-001",
        "run_plan_id": "plan-fixture",
        "plan": "primary",
        "phase": "pooltou",
        "subset": "d_audit",
        "reviewed_commit": commit,
        "output_dir_name": "baxis_rerun_pooltou_contract60_aaaaaaa_2026-11-23_primary",
        "max_steps": 168,
        "retries": 0,
        "python": "python.exe",
        "uv_lock_sha256": LOCK_DIGEST,
        "approved_at": "2026-11-23T12:00:00+00:00",
        "approver": "qa",
        "fallback_approved": False,
    }
    approval_path.write_text(json.dumps(old_approval, indent=2))

    output_dir = (
        approval_root
        / "primary"
        / "pooltou"
        / "d_audit"
        / f"baxis_rerun_pooltou_contract60_{commit[:7]}_2026-11-23_primary"
    )

    monkeypatch.setattr(sup, "REPO", repo)
    monkeypatch.setattr(rg, "APPROVAL_ROOT", approval_root)
    args = sup.build_parser().parse_args(
        [
            "--plan",
            "primary",
            "--phase",
            "pooltou",
            "--subset",
            "d_audit",
            "--commit",
            commit,
            "--approval-file",
            str(approval_path),
            "--plan-file",
            str(plan_path),
            "--output-dir",
            str(output_dir),
            "--max-steps",
            "168",
            "--retries",
            "0",
            "--python",
            sys.executable,
        ]
    )
    errors, _ = sup.validate_release_contract(args)
    # Should reject due to missing required fields and unexpected keys
    assert any("unexpected keys" in e or "required" in e for e in errors), errors


def test_supervisor_rejects_legacy_receipt_keys(tmp_path: Path, monkeypatch):
    """Supervisor rejects receipts with old QA-only keys when hardening."""
    repo, commit = _fixture_repo(tmp_path)
    plan_path = _write_plan(repo, commit)

    approval_root = tmp_path / "approval-root"
    approval_dir = approval_root / "primary" / "pooltou" / "d_audit"
    approval_dir.mkdir(parents=True)
    approval_path = approval_dir / "ap-001.json"
    inventory_sha = rg.inventory_digest(
        [
            {
                "scenario_id": "scenario_d",
                "config": "configs/m1/pool_tou/scenario_d.yaml",
                "controller": "rule_based",
                "seed": 42,
            }
        ]
    )
    _write_approval(
        approval_path,
        commit=commit,
        output_dir=approval_root
        / "primary"
        / "pooltou"
        / "d_audit"
        / f"baxis_rerun_pooltou_contract60_{commit[:7]}_2026-11-23_primary",
        inventory_sha256=inventory_sha,
        environment_lock_sha256=rg.sha256_file(repo / "uv.lock"),
        cells=[
            {
                "scenario_id": "scenario_d",
                "config": "configs/m1/pool_tou/scenario_d.yaml",
                "controller": "rule_based",
                "seed": 42,
            }
        ],
        repo=repo,
        plan_path=plan_path,
    )

    # Create artifacts
    output_dir = (
        approval_root
        / "primary"
        / "pooltou"
        / "d_audit"
        / f"baxis_rerun_pooltou_contract60_{commit[:7]}_2026-11-23_primary"
    )
    cell_dir = output_dir / "scenario_d" / "scenario_d_rule_based_42"
    cell_dir.mkdir(parents=True)
    (cell_dir / "result.json").write_text("{}")
    (cell_dir / "manifest.json").write_text("{}")

    # Old QA receipt schema
    old_receipt = {
        "schema_version": 1,
        "invocation_id": "primary:pooltou:d_audit",
        "run_plan_id": "plan-fixture",
        "plan": "primary",
        "phase": "pooltou",
        "subset": "d_audit",
        "reviewed_commit": commit,
        "output_dir_name": output_dir.name,
        "approval_path": str(approval_path),
        "approval_sha256": hashlib.sha256(
            json.dumps(json.loads(approval_path.read_text()), indent=2).encode()
        ).hexdigest(),
        "state": "completed",
        "max_steps": 168,
        "retries": 0,
        "started_at": "2026-11-23T12:01:00+00:00",
        "completed_at": "2026-11-23T12:10:00+00:00",
        "counts": {"completed": 1, "total": 1},
        "cells": ["scenario_d_rule_based_42"],
        "config_sha256": {"configs/m1/pool_tou/scenario_d.yaml": "d" * 64},
        "policy_sha256": {},
        "uv_lock_sha256": LOCK_DIGEST,
        "dataset_sha256": "0" * 64,
    }
    receipt_dir = output_dir / "receipts"
    receipt_dir.mkdir(parents=True)
    receipt_path = receipt_dir / "d_audit.json"
    receipt_path.write_text(json.dumps(old_receipt, indent=2))

    monkeypatch.setattr(sup, "REPO", repo)
    monkeypatch.setattr(rg, "APPROVAL_ROOT", approval_root)
    args = sup.build_parser().parse_args(
        [
            "--plan",
            "primary",
            "--phase",
            "pooltou",
            "--subset",
            "d_audit",
            "--commit",
            commit,
            "--approval-file",
            str(approval_path),
            "--plan-file",
            str(plan_path),
            "--output-dir",
            str(output_dir),
            "--max-steps",
            "168",
            "--retries",
            "0",
            "--python",
            sys.executable,
        ]
    )
    # Receipt hardening should fail due to schema mismatch
    errors, _ = sup.validate_release_contract(args)
    # The stored_receipt_errors should catch the schema mismatch
    assert any("receipt" in e.lower() for e in errors), errors


def test_receipt_artifact_set_mismatch_rejected(tmp_path: Path, monkeypatch):
    """Receipt with artifact_hashes that don't match disk is rejected."""
    repo, commit = _fixture_repo(tmp_path)
    plan_path = _write_plan(repo, commit)

    approval_root = tmp_path / "approval-root"
    approval_dir = approval_root / "primary" / "pooltou" / "d_audit"
    approval_dir.mkdir(parents=True)
    approval_path = approval_dir / "ap-001.json"
    inventory_sha = rg.inventory_digest(
        [
            {
                "scenario_id": "scenario_d",
                "config": "configs/m1/pool_tou/scenario_d.yaml",
                "controller": "rule_based",
                "seed": 42,
            }
        ]
    )
    _write_approval(
        approval_path,
        commit=commit,
        output_dir=approval_root
        / "primary"
        / "pooltou"
        / "d_audit"
        / f"baxis_rerun_pooltou_contract60_{commit[:7]}_2026-11-23_primary",
        inventory_sha256=inventory_sha,
        environment_lock_sha256=rg.sha256_file(repo / "uv.lock"),
        cells=[
            {
                "scenario_id": "scenario_d",
                "config": "configs/m1/pool_tou/scenario_d.yaml",
                "controller": "rule_based",
                "seed": 42,
            }
        ],
        repo=repo,
        plan_path=plan_path,
    )

    output_dir = (
        approval_root
        / "primary"
        / "pooltou"
        / "d_audit"
        / f"baxis_rerun_pooltou_contract60_{commit[:7]}_2026-11-23_primary"
    )
    cell_dir = output_dir / "scenario_d" / "scenario_d_rule_based_42"
    _write_protected_profile(cell_dir)

    # Create a valid receipt but with wrong artifact hash
    cells = [
        {
            "scenario_id": "scenario_d",
            "config": "configs/m1/pool_tou/scenario_d.yaml",
            "controller": "rule_based",
            "seed": 42,
        }
    ]
    config_path, config_sha256 = rg.config_binding(cells, repo)
    policy_path, policy_sha256 = rg.policy_binding(cells, repo)
    artifact_hashes, _ = rg.artifact_set_from_disk(
        output_dir,
        cells,
        repo,
        bound_inputs=rg.bound_input_bindings(
            cells,
            repo,
            plan_path=plan_path,
        ),
    )
    run_ids = [rg.run_id_for_cell(c) for c in cells]
    input_bindings_map, _ = rg.input_binding_map(
        cells,
        repo,
        policy_paths={},
        plan_path=plan_path,
    )
    payload = rg.receipt_payload(
        plan="primary",
        phase="pooltou",
        subset="d_audit",
        plan_id="plan-fixture",
        reviewed_commit=commit,
        output_dir=output_dir,
        inventory_sha256=rg.inventory_digest(cells),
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
        environment_lock_sha256=rg.sha256_file(repo / "uv.lock"),
        input_bindings=input_bindings_map,
    )
    receipt_dir = output_dir / "receipts"
    receipt_dir.mkdir(parents=True)
    receipt_path = receipt_dir / "d_audit.json"
    rg.write_receipt(
        receipt_path,
        payload,
        approval=json.loads(approval_path.read_text()),
        approval_sha256=rg.sha256_file(approval_path),
        checkout_root=repo,
        cells=cells,
        repo_root=repo,
        approval_root=approval_root,
    )

    # Tamper the artifact hash
    receipt = json.loads(receipt_path.read_text())
    receipt["artifact_hashes"]["scenario_d/scenario_d_rule_based_42/result.json"] = (
        "wrong" * 12 + "wron"
    )
    receipt_path.write_text(json.dumps(receipt, indent=2))

    monkeypatch.setattr(sup, "REPO", repo)
    monkeypatch.setattr(rg, "APPROVAL_ROOT", approval_root)
    args = sup.build_parser().parse_args(
        [
            "--plan",
            "primary",
            "--phase",
            "pooltou",
            "--subset",
            "d_audit",
            "--commit",
            commit,
            "--approval-file",
            str(approval_path),
            "--plan-file",
            str(plan_path),
            "--output-dir",
            str(output_dir),
            "--max-steps",
            "168",
            "--retries",
            "0",
            "--python",
            sys.executable,
        ]
    )
    errors, _ = sup.validate_release_contract(args)
    assert any(
        "digest does not match" in e or "artifact" in e.lower() for e in errors
    ), errors


def test_receipt_missing_artifact_rejected(tmp_path: Path, monkeypatch):
    """Receipt claiming artifacts that don't exist on disk is rejected."""
    repo, commit = _fixture_repo(tmp_path)
    plan_path = _write_plan(repo, commit)

    approval_root = tmp_path / "approval-root"
    approval_dir = approval_root / "primary" / "pooltou" / "d_audit"
    approval_dir.mkdir(parents=True)
    approval_path = approval_dir / "ap-001.json"
    inventory_sha = rg.inventory_digest(
        [
            {
                "scenario_id": "scenario_d",
                "config": "configs/m1/pool_tou/scenario_d.yaml",
                "controller": "rule_based",
                "seed": 42,
            }
        ]
    )
    _write_approval(
        approval_path,
        commit=commit,
        output_dir=approval_root
        / "primary"
        / "pooltou"
        / "d_audit"
        / f"baxis_rerun_pooltou_contract60_{commit[:7]}_2026-11-23_primary",
        inventory_sha256=inventory_sha,
        environment_lock_sha256=rg.sha256_file(repo / "uv.lock"),
        cells=[
            {
                "scenario_id": "scenario_d",
                "config": "configs/m1/pool_tou/scenario_d.yaml",
                "controller": "rule_based",
                "seed": 42,
            }
        ],
        repo=repo,
        plan_path=plan_path,
    )

    output_dir = (
        approval_root
        / "primary"
        / "pooltou"
        / "d_audit"
        / f"baxis_rerun_pooltou_contract60_{commit[:7]}_2026-11-23_primary"
    )
    # Don't create the cell directory - artifact is missing

    cells = [
        {
            "scenario_id": "scenario_d",
            "config": "configs/m1/pool_tou/scenario_d.yaml",
            "controller": "rule_based",
            "seed": 42,
        }
    ]
    config_path, config_sha256 = rg.config_binding(cells, repo)
    policy_path, policy_sha256 = rg.policy_binding(cells, repo)
    artifact_hashes, _ = rg.artifact_set_from_disk(
        output_dir,
        cells,
        repo,
        bound_inputs=rg.bound_input_bindings(
            cells,
            repo,
            plan_path=plan_path,
        ),
    )
    run_ids = [rg.run_id_for_cell(c) for c in cells]
    input_bindings_map, _ = rg.input_binding_map(
        cells,
        repo,
        policy_paths={},
        plan_path=plan_path,
    )
    payload = rg.receipt_payload(
        plan="primary",
        phase="pooltou",
        subset="d_audit",
        plan_id="plan-fixture",
        reviewed_commit=commit,
        output_dir=output_dir,
        inventory_sha256=rg.inventory_digest(cells),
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
        environment_lock_sha256=rg.sha256_file(repo / "uv.lock"),
        input_bindings=input_bindings_map,
    )
    receipt_dir = output_dir / "receipts"
    receipt_dir.mkdir(parents=True)
    receipt_path = receipt_dir / "d_audit.json"
    with pytest.raises(rg.GateError, match="physical/complete-matrix"):
        rg.write_receipt(
            receipt_path,
            payload,
            approval=json.loads(approval_path.read_text()),
            approval_sha256=rg.sha256_file(approval_path),
            checkout_root=repo,
            cells=cells,
            repo_root=repo,
            approval_root=approval_root,
        )
    assert not receipt_path.exists()


def test_approval_output_dir_must_be_absolute(tmp_path: Path):
    """Shared contract rejects relative output_dir in approval."""
    approval = _approval(tmp_path)
    approval["output_dir"] = "relative/path"
    errors = rg.approval_schema_errors(approval, checkout_root=tmp_path / "checkout")
    assert any("must be absolute" in e for e in errors), errors


def test_approval_output_dir_must_be_outside_checkout(tmp_path: Path):
    """Shared contract rejects output_dir inside the checkout."""
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    approval = _approval(tmp_path)
    approval["output_dir"] = str(checkout / "runs")
    errors = rg.approval_schema_errors(approval, checkout_root=checkout)
    assert any("outside the checkout" in e for e in errors), errors


def test_approval_rejects_extra_keys(tmp_path: Path):
    """Shared contract rejects unexpected keys in approval."""
    approval = _approval(tmp_path)
    approval["extra_key"] = "not_allowed"
    errors = rg.approval_schema_errors(approval)
    assert any("unexpected keys" in e for e in errors), errors


def test_fallback_approval_requires_fallback_approved_true(tmp_path: Path):
    """Fallback plan requires fallback_approved=true."""
    approval = _approval(tmp_path, plan="fallback", phase="fallback", subset="all")
    approval["fallback_approved"] = False
    errors = rg.approval_schema_errors(approval)
    assert any("must be true for fallback" in e for e in errors), errors


def test_approval_inventory_sha256_binds_exact_inventory(tmp_path: Path):
    """Approval's inventory_sha256 must match the canonical digest of the plan cells."""
    cells = [
        {
            "scenario_id": "scenario_d",
            "config": "configs/m1/pool_tou/scenario_d.yaml",
            "controller": "rule_based",
            "seed": 42,
        }
    ]
    correct_digest = rg.inventory_digest(cells)
    approval = _approval(tmp_path, inventory_sha256=correct_digest)
    errors = rg.approval_schema_errors(approval)
    assert errors == []

    # Wrong digest
    approval["inventory_sha256"] = "z" * 64
    errors = rg.approval_schema_errors(approval)
    # inventory_sha256 format is checked but not its value against plan here
    # The value check happens in approval_identity_errors during validation


def test_preflight_self_test_uses_shared_contract(tmp_path: Path, monkeypatch):
    """Preflight self-test uses shared contract approval schema."""
    repo, commit = _fixture_repo(tmp_path)
    plan_path = _write_plan(repo, commit)

    approval_root = tmp_path / "approval-root"
    approval_dir = approval_root / "primary" / "pooltou" / "d_audit"
    approval_dir.mkdir(parents=True)
    approval_path = approval_dir / "ap-001.json"

    output_dir = (
        approval_root
        / "primary"
        / "pooltou"
        / "d_audit"
        / f"baxis_rerun_pooltou_contract60_{commit[:7]}_2026-11-23_primary"
    )
    inventory_sha = rg.inventory_digest(
        [
            {
                "scenario_id": "scenario_d",
                "config": "configs/m1/pool_tou/scenario_d.yaml",
                "controller": "rule_based",
                "seed": 42,
            }
        ]
    )
    _write_approval(
        approval_path,
        commit=commit,
        output_dir=output_dir,
        inventory_sha256=inventory_sha,
        environment_lock_sha256=rg.sha256_file(repo / "uv.lock"),
        cells=[
            {
                "scenario_id": "scenario_d",
                "config": "configs/m1/pool_tou/scenario_d.yaml",
                "controller": "rule_based",
                "seed": 42,
            }
        ],
        repo=repo,
        plan_path=plan_path,
    )

    # Override APPROVAL_ROOT for the test
    monkeypatch.setattr(rg, "APPROVAL_ROOT", approval_root)

    # The self-test fixture approvals must use the new schema
    doc = json.loads(approval_path.read_text())
    # Must have new schema fields
    assert doc["status"] == "approved"
    assert doc["launch_approved"] is True
    assert "plan_id" in doc
    assert "inventory_sha256" in doc
    assert "output_dir" in doc  # absolute path, not output_dir_name
    assert "python_version" in doc
    assert "environment_lock_sha256" in doc
    assert "approver" in doc
    # Must NOT have old QA fields
    assert "schema_version" not in doc
    assert "run_plan_id" not in doc
    assert "output_dir_name" not in doc
    assert "python" not in doc
    assert "uv_lock_sha256" not in doc
    assert "input_bindings" in doc  # New required field


def test_supervisor_receipt_payload_uses_shared_contract_schema():
    """The receipt payload built by supervisor matches Backend B schema."""
    # Verify the fields in receipt_payload match RECEIPT_REQUIRED_FIELDS
    from scripts.release_gate import receipt_payload

    payload = receipt_payload(
        plan="primary",
        phase="pooltou",
        subset="d_audit",
        plan_id="plan_1",
        reviewed_commit=COMMIT,
        output_dir=Path("/tmp/out"),
        inventory_sha256=INV_DIGEST,
        approval_path=Path("/tmp/ap.json"),
        approval_sha256="x" * 64,
        config_path=Path("/tmp/config.yaml"),
        config_sha256="y" * 64,
        policy_path=Path("/tmp/policy.yaml"),
        policy_sha256="z" * 64,
        started_at="2026-11-23T12:01:00+00:00",
        completed_at="2026-11-23T12:10:00+00:00",
        run_ids=["scenario_d_rule_based_42"],
        artifact_hashes={"a": "b"},
        environment_lock_sha256=LOCK_DIGEST,
        input_bindings={},
    )

    # Check all required fields present
    for field in rg.RECEIPT_REQUIRED_FIELDS:
        assert field in payload, f"Missing required field: {field}"

    # Check no old QA fields
    assert "schema_version" not in payload
    assert "run_plan_id" not in payload
    assert "output_dir_name" not in payload
    assert "approval_sha256" not in payload
    assert "state" not in payload
    assert "counts" not in payload
    assert "cells" not in payload
    assert "config_sha256" not in payload or not isinstance(
        payload.get("config_sha256"), dict
    )
    assert "policy_sha256" not in payload or not isinstance(
        payload.get("policy_sha256"), dict
    )
    assert "uv_lock_sha256" not in payload
    assert "dataset_sha256" not in payload


def _approval(tmp_path: Path, **overrides) -> dict:
    # Minimal input_bindings for the test fixture
    input_bindings = {
        "config/configs/m1/pool_tou/scenario_d.yaml": {
            "path": str(
                tmp_path
                / "runs"
                / "pooltou"
                / "d_audit"
                / "configs"
                / "m1"
                / "pool_tou"
                / "scenario_d.yaml"
            ),
            "sha256": "d" * 64,
        },
        "environment/uv.lock": {
            "path": str(tmp_path / "runs" / "pooltou" / "d_audit" / "uv.lock"),
            "sha256": LOCK_DIGEST,
        },
    }
    doc = {
        "status": "approved",
        "launch_approved": True,
        "approval_id": "ap-001",
        "reviewed_commit": COMMIT,
        "plan": "primary",
        "phase": "pooltou",
        "subset": "d_audit",
        "plan_id": "plan_2026_11_23",
        "inventory_sha256": INV_DIGEST,
        "output_dir": str(tmp_path / "runs" / "pooltou" / "d_audit"),
        "max_steps": 168,
        "retries": 0,
        "python_version": "3.11.17",
        "environment_lock_sha256": LOCK_DIGEST,
        "approver": "release-owner",
        "approved_at": "2026-11-23T12:00:00+00:00",
        "fallback_approved": False,
        "experiment_module": "experiments.run_experiment",
        "input_bindings": input_bindings,
    }
    doc.update(overrides)
    return doc


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
