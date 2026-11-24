"""Unit tests for the protected-release gate primitives.

Covers the QA gates that do not depend on Backend B's shared contract:
exact approval schema with a single-read digest, approval placement outside
the worktree, the reserved ``baxis_rerun_*`` namespace, canonical output
names, symlink-safe atomic writes, the actual-HEAD/clean-tree git gate,
receipt identity and byte bindings, plan inventory derivation, and
unambiguous run-id parsing.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from scripts import release_gate as rg

COMMIT = "a" * 40


def _approval(**overrides) -> dict:
    doc = {
        "schema_version": 1,
        "approval_id": "ap-001",
        "run_plan_id": "plan-fixture",
        "plan": "primary",
        "phase": "pooltou",
        "subset": "d_audit",
        "reviewed_commit": COMMIT,
        "output_dir_name": "baxis_rerun_pooltou_contract60_aaaaaaa_2026-11-23_primary",
        "max_steps": 168,
        "retries": 0,
        "python": "python.exe",
        "uv_lock_sha256": "0" * 64,
        "approved_at": datetime.now(timezone.utc).isoformat(),
        "approver": "qa",
        "fallback_approved": False,
    }
    doc.update(overrides)
    return doc


def _write_approval(tmp_path: Path, **overrides) -> Path:
    path = tmp_path / "approvals" / "ap.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_approval(**overrides), indent=2))
    return path


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    ).stdout


def _repo(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "qa@example.invalid")
    _git(repo, "config", "user.name", "QA")
    (repo / "uv.lock").write_text("lock\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "fixture")
    return repo, _git(repo, "rev-parse", "HEAD").strip()


# --------------------------------------------------------------------------- #
# approval schema
# --------------------------------------------------------------------------- #
def test_valid_approval_doc_has_no_schema_errors():
    assert rg.approval_schema_errors(_approval()) == []


@pytest.mark.parametrize(
    "mutation, needle",
    [
        ({"extra": True}, "unexpected keys"),
        ({"approval_id": ""}, "approval_id"),
        ({"schema_version": 2}, "schema_version"),
        ({"plan": "tertiary"}, "plan"),
        ({"subset": "all"}, "subset"),
        ({"max_steps": 100}, "max_steps"),
        ({"retries": 1}, "retries"),
        ({"reviewed_commit": "abc"}, "reviewed_commit"),
        ({"output_dir_name": "not_reserved"}, "output_dir_name"),
        ({"approved_at": "2026-11-23T00:00:00"}, "timezone-aware"),
        ({"fallback_approved": True}, "fallback_approved"),
    ],
)
def test_approval_schema_tampering_is_rejected(mutation, needle):
    errors = rg.approval_schema_errors(_approval(**mutation))
    assert any(needle in error for error in errors), errors


def test_missing_approval_keys_are_reported():
    doc = _approval()
    doc.pop("approver")
    errors = rg.approval_schema_errors(doc)
    assert any("missing keys" in error for error in errors)


def test_load_approval_reads_the_file_once_and_returns_raw_byte_digest(
    tmp_path: Path, monkeypatch
):
    repo, _ = _repo(tmp_path)
    path = _write_approval(tmp_path)
    expected = hashlib.sha256(path.read_bytes()).hexdigest()
    calls = {"count": 0}
    original = Path.read_bytes

    def counting(self):
        if self == path:
            calls["count"] += 1
        return original(self)

    monkeypatch.setattr(Path, "read_bytes", counting)
    record = rg.load_approval(path, repo)
    assert calls["count"] == 1
    assert record.sha256 == expected
    assert record.doc["approval_id"] == "ap-001"


def test_approval_inside_worktree_is_rejected(tmp_path: Path):
    repo, _ = _repo(tmp_path)
    inside = repo / "approval.json"
    inside.write_text(json.dumps(_approval()))
    with pytest.raises(rg.GateError, match="outside the worktree"):
        rg.load_approval(inside, repo)


def test_approval_missing_is_a_structured_error(tmp_path: Path):
    repo, _ = _repo(tmp_path)
    with pytest.raises(rg.GateError, match="not found"):
        rg.load_approval(tmp_path / "nope.json", repo)


def test_approval_symlink_alias_into_worktree_is_rejected(tmp_path: Path):
    repo, _ = _repo(tmp_path)
    inside = repo / "approval.json"
    inside.write_text(json.dumps(_approval()))
    alias = tmp_path / "alias.json"
    try:
        os.symlink(inside, alias)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation is not permitted on this account")
    with pytest.raises(rg.GateError, match="symlink alias"):
        rg.load_approval(alias, repo)


# --------------------------------------------------------------------------- #
# reserved namespace / canonical output name
# --------------------------------------------------------------------------- #
def test_reserved_namespace_detected_lexically(tmp_path: Path):
    violations = rg.reserved_namespace_violations(
        tmp_path / "baxis_rerun_pooltou_x_aaaaaaa_2026-11-23_primary"
    )
    assert violations and "reserved" in violations[0]


def test_reserved_namespace_detected_through_symlink_component(tmp_path: Path):
    reserved = tmp_path / "baxis_rerun_lmp_x_aaaaaaa_2026-11-23_primary"
    reserved.mkdir()
    link = tmp_path / "plain"
    try:
        os.symlink(reserved, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation is not permitted on this account")
    violations = rg.reserved_namespace_violations(link / "scenario_d")
    assert any("symlink component" in violation for violation in violations)


def test_plain_output_path_is_clean(tmp_path: Path):
    assert rg.reserved_namespace_violations(tmp_path / "experiments" / "m1") == []


def test_canonical_output_name_must_match_phase_plan_and_short_sha(tmp_path: Path):
    good = tmp_path / "baxis_rerun_pooltou_contract60_aaaaaaa_2026-11-23_primary"
    assert rg.canonical_output_name_errors(good, "pooltou", "primary", COMMIT) == []

    wrong_phase = tmp_path / "baxis_rerun_lmp_contract60_aaaaaaa_2026-11-23_primary"
    assert rg.canonical_output_name_errors(wrong_phase, "pooltou", "primary", COMMIT)

    wrong_sha = tmp_path / "baxis_rerun_pooltou_contract60_bbbbbbb_2026-11-23_primary"
    assert any(
        "short SHA" in error
        for error in rg.canonical_output_name_errors(
            wrong_sha, "pooltou", "primary", COMMIT
        )
    )


# --------------------------------------------------------------------------- #
# atomic, symlink-safe writes
# --------------------------------------------------------------------------- #
def test_atomic_write_creates_file_and_replaces_existing(tmp_path: Path):
    target = tmp_path / "sub" / "receipt.json"
    rg.atomic_write_json(target, {"a": 1})
    assert json.loads(target.read_text()) == {"a": 1}
    rg.atomic_write_json(target, {"a": 2})
    assert json.loads(target.read_text()) == {"a": 2}
    assert list(target.parent.glob(".receipt.json.*.tmp")) == []


def test_atomic_write_rejects_symlink_target(tmp_path: Path):
    victim = tmp_path / "victim.txt"
    victim.write_text("do not clobber")
    target = tmp_path / "target.txt"
    try:
        os.symlink(victim, target)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation is not permitted on this account")
    with pytest.raises(rg.GateError, match="symlink"):
        rg.atomic_write_text(target, "new")
    assert victim.read_text() == "do not clobber"


def test_atomic_write_rejects_directory_target(tmp_path: Path):
    target = tmp_path / "adir"
    target.mkdir()
    with pytest.raises(rg.GateError, match="not a regular file"):
        rg.atomic_write_text(target, "new")


def test_write_receipt_is_immutable(tmp_path: Path):
    path = tmp_path / "receipts" / "d_audit.json"
    rg.write_receipt(path, {"state": "completed"})
    with pytest.raises(rg.GateError, match="immutable"):
        rg.write_receipt(path, {"state": "completed"})


# --------------------------------------------------------------------------- #
# git gate
# --------------------------------------------------------------------------- #
def test_git_gate_accepts_exact_head_and_clean_tree(tmp_path: Path):
    repo, commit = _repo(tmp_path)
    assert rg.git_gate_errors(repo, commit) == []


def test_git_gate_rejects_untracked_file(tmp_path: Path):
    repo, commit = _repo(tmp_path)
    (repo / "stray.txt").write_text("x")
    errors = rg.git_gate_errors(repo, commit)
    assert any("not clean" in error and "untracked" in error for error in errors)


def test_git_gate_rejects_wrong_head(tmp_path: Path):
    repo, _ = _repo(tmp_path)
    errors = rg.git_gate_errors(repo, "b" * 40)
    assert any("actual HEAD" in error for error in errors)


# --------------------------------------------------------------------------- #
# receipts
# --------------------------------------------------------------------------- #
def _receipt(**overrides) -> dict:
    doc = {
        "schema_version": 1,
        "invocation_id": "primary:pooltou:d_audit",
        "run_plan_id": "plan-fixture",
        "plan": "primary",
        "phase": "pooltou",
        "subset": "d_audit",
        "reviewed_commit": COMMIT,
        "output_dir_name": "baxis_rerun_pooltou_contract60_aaaaaaa_2026-11-23_primary",
        "approval_path": "/outside/ap.json",
        "approval_sha256": "c" * 64,
        "state": "completed",
        "max_steps": 168,
        "retries": 0,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "counts": {"completed": 1, "total": 1},
        "cells": ["scenario_d_rule_based_42"],
        "config_sha256": {},
        "policy_sha256": {},
        "uv_lock_sha256": "d" * 64,
        "dataset_sha256": "e" * 64,
    }
    doc.update(overrides)
    return doc


def _identity(receipt: dict) -> dict:
    return dict(
        invocation_id=receipt["invocation_id"],
        run_plan_id=receipt["run_plan_id"],
        plan=receipt["plan"],
        phase=receipt["phase"],
        subset=receipt["subset"],
        reviewed_commit=receipt["reviewed_commit"],
        output_dir_name=receipt["output_dir_name"],
        approval_path=receipt["approval_path"],
        approval_sha256=receipt["approval_sha256"],
        max_steps=receipt["max_steps"],
        retries=receipt["retries"],
    )


def test_receipt_identity_accepts_completed_binding():
    receipt = _receipt()
    assert rg.receipt_identity_errors(receipt, **_identity(receipt)) == []


@pytest.mark.parametrize("state", ["partial", "running", "failed", "sealed"])
def test_receipt_rejects_non_completed_state(state):
    receipt = _receipt(state=state)
    errors = rg.receipt_identity_errors(receipt, **_identity(receipt))
    assert any("state" in error for error in errors)


def test_receipt_requires_timezone_aware_completion():
    receipt = _receipt(completed_at="2026-11-23T00:00:00")
    errors = rg.receipt_identity_errors(receipt, **_identity(receipt))
    assert any("timezone-aware" in error for error in errors)


def test_receipt_counts_must_match_cells():
    receipt = _receipt(counts={"completed": 2, "total": 2})
    errors = rg.receipt_identity_errors(receipt, **_identity(receipt))
    assert any("len(cells)" in error for error in errors)


def test_receipt_config_byte_binding_is_recomputed(tmp_path: Path):
    repo, _ = _repo(tmp_path)
    config = repo / "configs" / "scenario_d.yaml"
    config.parent.mkdir(parents=True)
    config.write_text("scenario: d\n")
    digest = rg.sha256_file(config)
    receipt = _receipt(
        config_sha256={"configs/scenario_d.yaml": digest},
        uv_lock_sha256=rg.sha256_file(repo / "uv.lock"),
    )
    assert rg.receipt_binding_errors(receipt, repo) == []
    config.write_text("scenario: d-changed\n")
    errors = rg.receipt_binding_errors(receipt, repo)
    assert any("changed after the invocation" in error for error in errors)


# --------------------------------------------------------------------------- #
# plan / inventory
# --------------------------------------------------------------------------- #
def _plan(tmp_path: Path, *, main=None) -> Path:
    path = tmp_path / "plan.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "run_plan_id": "plan-fixture",
                "reviewed_commit": COMMIT,
                "uv_lock_sha256": "0" * 64,
                "subsets": {
                    "primary": {
                        "main": main,
                        "d_audit": [
                            {
                                "scenario_id": "scenario_d",
                                "config": "configs/scenario_d.yaml",
                                "controller": "rule_based",
                                "seed": 42,
                            }
                        ],
                    },
                    "fallback": {"all": None},
                },
            }
        )
    )
    return path


def test_derive_inventory_returns_exact_cells(tmp_path: Path):
    doc = rg.load_plan_file(_plan(tmp_path))
    cells, errors = rg.derive_inventory(doc, "primary", "pooltou", "d_audit")
    assert errors == []
    assert [cell["scenario_id"] for cell in cells] == ["scenario_d"]


def test_derive_inventory_fails_closed_when_pending(tmp_path: Path):
    doc = rg.load_plan_file(_plan(tmp_path))
    cells, errors = rg.derive_inventory(doc, "primary", "pooltou", "main")
    assert cells == []
    assert any("pending owner confirmation" in error for error in errors)


def test_derive_inventory_rejects_duplicate_cells(tmp_path: Path):
    doc = rg.load_plan_file(_plan(tmp_path))
    cell = {
        "scenario_id": "scenario_d",
        "config": "configs/scenario_d.yaml",
        "controller": "rule_based",
        "seed": 42,
    }
    doc["subsets"]["primary"]["main"] = [cell, dict(cell)]
    _, errors = rg.derive_inventory(doc, "primary", "pooltou", "main")
    assert any("duplicate cell" in error for error in errors)


def test_derive_inventory_rejects_escaping_config(tmp_path: Path):
    doc = rg.load_plan_file(_plan(tmp_path))
    doc["subsets"]["primary"]["d_audit"][0]["config"] = "../outside.yaml"
    _, errors = rg.derive_inventory(doc, "primary", "pooltou", "d_audit")
    assert any("escape the repo" in error for error in errors)


def test_plan_rejects_unknown_subset_name(tmp_path: Path):
    path = _plan(tmp_path)
    doc = json.loads(path.read_text())
    doc["subsets"]["primary"]["bogus"] = []
    path.write_text(json.dumps(doc))
    with pytest.raises(rg.GateError, match="subset not allowed"):
        rg.load_plan_file(path)


# --------------------------------------------------------------------------- #
# run id parsing
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "run_id, expected",
    [
        ("scenario_d_rule_based_42", ("scenario_d", "rule_based", 42)),
        ("scenario_a_multi_agent_2024", ("scenario_a", "multi_agent", 2024)),
        (
            "scenario_e_llm_agent_verified_999",
            ("scenario_e", "llm_agent_verified", 999),
        ),
    ],
)
def test_parse_run_id_handles_underscored_controllers(run_id, expected):
    assert rg.parse_run_id(run_id) == expected


def test_parse_run_id_rejects_malformed():
    assert rg.parse_run_id("scenario_d_rule_based") is None
    assert rg.parse_run_id("not_a_run") is None
