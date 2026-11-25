"""Unit tests for the protected-release gate primitives.

Covers the QA gates that do not depend on Backend B's shared contract:
exact approval schema with a single-read digest, approval placement outside
the worktree, the reserved ``baxis_rerun_*`` namespace, canonical output
names, symlink-safe atomic writes, the actual-HEAD/clean-tree git gate,
plan inventory derivation, and unambiguous run-id parsing.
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
INV_DIGEST = "b" * 64
LOCK_DIGEST = "c" * 64
OUT_DIR = "C:/tmp/out"


def _approval(**overrides) -> dict:
    # Minimal input_bindings for the test fixture (single config + uv.lock)
    input_bindings = {
        "config/configs/scenario_a.yaml": {"path": "/abs/configs/scenario_a.yaml", "sha256": "a" * 64},
        "environment/uv.lock": {"path": "/abs/uv.lock", "sha256": "b" * 64},
    }
    doc = {
        "status": "approved",
        "launch_approved": True,
        "approval_id": "ap-001",
        "reviewed_commit": COMMIT,
        "plan": "primary",
        "phase": "pooltou",
        "subset": "d_audit",
        "plan_id": "plan-fixture",
        "inventory_sha256": INV_DIGEST,
        "output_dir": OUT_DIR,
        "max_steps": 168,
        "retries": 0,
        "python_version": "3.11.17",
        "environment_lock_sha256": LOCK_DIGEST,
        "approver": "qa",
        "approved_at": datetime.now(timezone.utc).isoformat(),
        "fallback_approved": False,
        "experiment_module": "experiments.run_experiment",
        "input_bindings": input_bindings,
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
        ({"plan": "tertiary"}, "plan"),
        ({"subset": "all"}, "subset"),
        ({"max_steps": 100}, "max_steps"),
        ({"retries": 1}, "retries"),
        ({"reviewed_commit": "abc"}, "reviewed_commit"),
        ({"output_dir": "relative"}, "must be absolute"),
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
    assert any("required" in error for error in errors)


def test_load_approval_reads_the_file_once_and_returns_raw_byte_digest(
    tmp_path: Path, monkeypatch
):
    repo, _ = _repo(tmp_path)
    # Write approval to canonical location
    approval_root = tmp_path / "approval-root"
    approval_root.mkdir()
    approval_dir = approval_root / "primary" / "pooltou" / "d_audit"
    approval_dir.mkdir(parents=True)
    path = approval_dir / "ap-001.json"
    doc = _approval()
    doc["approval_id"] = "ap-001"
    path.write_text(json.dumps(doc, indent=2))
    expected = hashlib.sha256(path.read_bytes()).hexdigest()
    calls = {"count": 0}
    original = Path.read_bytes

    def counting(self):
        if self == path:
            calls["count"] += 1
        return original(self)

    monkeypatch.setattr(Path, "read_bytes", counting)
    record = rg.load_approval(path, repo, approval_root=approval_root)
    assert calls["count"] == 1
    assert record.sha256 == expected
    assert record.doc["approval_id"] == "ap-001"


def test_approval_inside_worktree_is_rejected(tmp_path: Path):
    repo, _ = _repo(tmp_path)
    inside = repo / "approval.json"
    inside.write_text(json.dumps(_approval()))
    with pytest.raises(rg.GateError, match="outside the worktree"):
        rg.load_approval(inside, repo, approval_root=rg.APPROVAL_ROOT)


def test_approval_missing_is_a_structured_error(tmp_path: Path):
    repo, _ = _repo(tmp_path)
    with pytest.raises(rg.GateError, match="not found"):
        rg.load_approval(tmp_path / "nope.json", repo, approval_root=rg.APPROVAL_ROOT)


def test_approval_symlink_alias_into_worktree_is_rejected(tmp_path: Path):
    repo, _ = _repo(tmp_path)
    inside = repo / "approval.json"
    inside.write_text(json.dumps(_approval()))
    alias = tmp_path / "alias.json"
    try:
        os.symlink(inside, alias)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation is not permitted on this account")
    with pytest.raises(rg.GateError, match="symlink alias|inside the worktree"):
        rg.load_approval(alias, repo, approval_root=rg.APPROVAL_ROOT)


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
    import hashlib
    import json
    from datetime import datetime, timezone
    repo, commit = _repo(tmp_path)
    # Create config file in repo and commit
    (repo / "configs" / "scenario_d.yaml").parent.mkdir(parents=True, exist_ok=True)
    (repo / "configs" / "scenario_d.yaml").write_text("scenario: d\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "add config")
    commit = _git(repo, "rev-parse", "HEAD").strip()

    # Create approval outside checkout
    outside_dir = tmp_path.parent / "outside_checkout"
    outside_dir.mkdir(parents=True, exist_ok=True)
    approval_path = outside_dir / "approvals" / "ap.json"
    approval_path.parent.mkdir(parents=True, exist_ok=True)

    # Output directory must be outside the checkout
    output_dir = outside_dir / "out"
    output_dir.mkdir(parents=True, exist_ok=True)

    # Compute input_bindings for the approval using the repo
    cells = [{"scenario_id": "scenario_d", "config": "configs/scenario_d.yaml", "controller": "rule_based", "seed": 42}]
    input_bindings_map, _ = rg.input_binding_map(cells, repo)

    approval_doc = {
        "status": "approved",
        "launch_approved": True,
        "approval_id": "ap-001",
        "reviewed_commit": commit,
        "plan": "primary",
        "phase": "pooltou",
        "subset": "d_audit",
        "plan_id": "plan-fixture",
        "inventory_sha256": rg.inventory_digest(cells),
        "output_dir": str(output_dir),
        "max_steps": 168,
        "retries": 0,
        "python_version": "3.11.17",
        "environment_lock_sha256": rg.sha256_file(repo / "uv.lock"),
        "approver": "qa",
        "approved_at": datetime.now(timezone.utc).isoformat(),
        "fallback_approved": False,
        "experiment_module": "experiments.run_experiment",
        "input_bindings": input_bindings_map,
    }
    approval_path.parent.mkdir(parents=True, exist_ok=True)
    approval_path.write_text(json.dumps(approval_doc, indent=2))
    approval_sha = hashlib.sha256(approval_path.read_bytes()).hexdigest()

    # Create config file in repo (for config_binding)
    config_path = repo / "configs" / "scenario_d.yaml"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text("scenario: d\n")

    policy_path = repo / "configs" / "policy.yaml"
    policy_path.parent.mkdir(parents=True, exist_ok=True)
    policy_path.write_text("policy: test\n")

    uv_lock_path = repo / "uv.lock"
    lock_sha = rg.sha256_file(uv_lock_path)

    path = output_dir / "receipts" / "d_audit.json"
    path.parent.mkdir(parents=True, exist_ok=True)

    config_path, config_sha256 = rg.config_binding(cells, repo)
    policy_path, policy_sha256 = rg.policy_binding(cells, repo)
    artifact_hashes, _ = rg.artifact_set_from_disk(
        output_dir, cells, repo, bound_inputs=rg.bound_input_bindings(cells, repo)
    )
    run_ids = [rg.run_id_for_cell(c) for c in cells]
    # Build input_bindings for receipt
    input_bindings_map, _ = rg.input_binding_map(cells, repo)
    payload = rg.receipt_payload(
        plan="primary",
        phase="pooltou",
        subset="d_audit",
        plan_id="plan-fixture",
        reviewed_commit=commit,
        output_dir=output_dir,
        inventory_sha256=rg.inventory_digest(cells),
        approval_path=approval_path,
        approval_sha256=approval_sha,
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
        experiment_module="experiments.run_experiment",
    )
    # Write first time - should succeed
    rg.write_receipt(path, payload, approval=approval_doc, approval_sha256=approval_sha, checkout_root=tmp_path)
    # Second write should fail - receipt is immutable
    with pytest.raises(rg.GateError, match="immutable|already exists"):
        rg.write_receipt(path, payload, approval=approval_doc, approval_sha256=approval_sha, checkout_root=tmp_path)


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
# plan / inventory
# --------------------------------------------------------------------------- #
def _plan(tmp_path: Path, *, main=None) -> Path:
    path = tmp_path / "plan.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "plan_id": "plan-fixture",
                "reviewed_commit": COMMIT,
                "environment_lock_sha256": "0" * 64,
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