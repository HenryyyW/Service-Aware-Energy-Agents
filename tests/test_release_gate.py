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
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

from scripts import release_gate as rg

COMMIT = "a" * 40
INV_DIGEST = "b" * 64
LOCK_DIGEST = "c" * 64
OUT_DIR = str(Path(tempfile.gettempdir()) / "saea-release-out")


def _approval(**overrides) -> dict:
    # Minimal input_bindings for the test fixture (single config + uv.lock)
    input_bindings = {
        "config/configs/scenario_a.yaml": {
            "path": "/abs/configs/scenario_a.yaml",
            "sha256": "a" * 64,
        },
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


def _write_protected_profile(run_dir: Path) -> None:
    """Write the exact protected 13-file physical profile."""
    run_dir.mkdir(parents=True, exist_ok=True)
    for name in rg.PRODUCED_ROOT_ARTIFACT_FILES:
        (run_dir / name).write_text("{}\n", encoding="utf-8")
    plots = run_dir / "plots"
    plots.mkdir()
    for name in (
        "trajectories.png",
        "kpis.png",
        "grid_diagnostics.png",
        "fairness.png",
    ):
        (plots / name).write_bytes(b"\x89PNG\r\n\x1a\n")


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
    original = rg.read_regular_file_bytes

    def counting(file_path, label):
        calls["count"] += 1
        return original(file_path, label)

    monkeypatch.setattr(rg, "read_regular_file_bytes", counting)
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
def test_approval_root_honors_environment_override(tmp_path: Path, monkeypatch):
    configured = tmp_path / "operator-approvals"
    monkeypatch.setenv("SAEA_APPROVAL_ROOT", str(configured))
    assert rg.resolve_approval_root() == configured

    env = dict(os.environ)
    env["SAEA_APPROVAL_ROOT"] = str(configured)
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            "from scripts import release_gate as rg; print(rg.APPROVAL_ROOT)",
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert Path(completed.stdout.strip()) == configured


def test_read_approval_rejects_fifo_without_opening_it(tmp_path: Path):
    if not hasattr(os, "mkfifo"):
        pytest.skip("FIFO creation is not supported on this platform")
    approval_path = tmp_path / "approval.fifo"
    os.mkfifo(approval_path)
    with pytest.raises(rg.GateError, match="not a regular file"):
        rg.read_approval(approval_path)


def test_read_approval_rejects_non_regular_file(tmp_path: Path):
    approval_path = tmp_path / "approval.json"
    approval_path.mkdir()
    with pytest.raises(rg.GateError, match="not a regular file"):
        rg.read_approval(approval_path)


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

    wrong_contract = (
        tmp_path / "baxis_rerun_pooltou_contract61_aaaaaaa_2026-11-23_primary"
    )
    assert rg.canonical_output_name_errors(wrong_contract, "pooltou", "primary", COMMIT)

    wrong_sha = tmp_path / "baxis_rerun_pooltou_contract60_bbbbbbb_2026-11-23_primary"
    assert any(
        "short SHA" in error
        for error in rg.canonical_output_name_errors(
            wrong_sha, "pooltou", "primary", COMMIT
        )
    )

    approval_root = tmp_path / "approval-root"
    canonical = (
        approval_root
        / "primary"
        / "pooltou"
        / "d_audit"
        / "baxis_rerun_pooltou_contract60_aaaaaaa_2026-11-23_primary"
    )
    assert (
        rg.canonical_output_name_errors(
            canonical,
            "pooltou",
            "primary",
            COMMIT,
            subset="d_audit",
            approval_root=approval_root,
        )
        == []
    )
    wrong_parent = (
        approval_root
        / "primary"
        / "pooltou"
        / "main"
        / "baxis_rerun_pooltou_contract60_aaaaaaa_2026-11-23_primary"
    )
    assert any(
        "canonical" in error and "parent" in error
        for error in rg.canonical_output_name_errors(
            wrong_parent,
            "pooltou",
            "primary",
            COMMIT,
            subset="d_audit",
            approval_root=approval_root,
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

    # Create approval and invocation root outside the checkout, using the
    # canonical approval-root/<plan>/<phase>/<subset> hierarchy.
    outside_dir = tmp_path.parent / "outside_checkout"
    outside_dir.mkdir(parents=True, exist_ok=True)
    approval_root = outside_dir / "approval-root"
    approval_path = approval_root / "primary" / "pooltou" / "d_audit" / "ap-001.json"
    approval_path.parent.mkdir(parents=True, exist_ok=True)

    # Output directory must be outside the checkout.
    output_dir = (
        approval_root
        / "primary"
        / "pooltou"
        / "d_audit"
        / f"baxis_rerun_pooltou_contract60_{commit[:7]}_2026-11-23_primary"
    )
    output_dir.mkdir(parents=True, exist_ok=True)

    # Compute input_bindings for the approval using the repo
    cells = [
        {
            "scenario_id": "scenario_d",
            "config": "configs/scenario_d.yaml",
            "controller": "rule_based",
            "seed": 42,
        }
    ]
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
    _write_protected_profile(output_dir / "scenario_d" / "scenario_d_rule_based_42")
    artifact_hashes, artifact_errors = rg.artifact_set_from_disk(
        output_dir, cells, repo, bound_inputs=rg.bound_input_bindings(cells, repo)
    )
    assert artifact_errors == []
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
    rg.write_receipt(
        path,
        payload,
        approval=approval_doc,
        approval_sha256=approval_sha,
        checkout_root=tmp_path,
        cells=cells,
        repo_root=repo,
        approval_root=approval_root,
    )
    original_receipt = path.read_bytes()
    original_approval = approval_path.read_bytes()

    # Second write must fail without changing the original receipt bytes.
    with pytest.raises(rg.GateError, match="immutable|already exists"):
        rg.write_receipt(
            path,
            payload,
            approval=approval_doc,
            approval_sha256=approval_sha,
            checkout_root=tmp_path,
            cells=cells,
            repo_root=repo,
            approval_root=approval_root,
        )
    assert path.read_bytes() == original_receipt

    # A fresh approval-byte mutation is detected before any receipt is sealed.
    path.unlink()
    approval_path.write_bytes(original_approval + b" \n")
    with pytest.raises(rg.GateError, match="approval file bytes changed"):
        rg.write_receipt(
            path,
            payload,
            approval=approval_doc,
            approval_sha256=approval_sha,
            checkout_root=tmp_path,
            cells=cells,
            repo_root=repo,
            approval_root=approval_root,
        )
    assert not path.exists()

    # A self-declared invocation identity is rejected before any receipt write.
    approval_path.write_bytes(original_approval)
    bad_payload = dict(payload)
    bad_payload["invocation_id"] = "self-declared"
    with pytest.raises(rg.GateError, match="canonical plan:phase:subset"):
        rg.write_receipt(
            path,
            bad_payload,
            approval=approval_doc,
            approval_sha256=approval_sha,
            checkout_root=tmp_path,
            cells=cells,
            repo_root=repo,
            approval_root=approval_root,
        )
    assert not path.exists()


# --------------------------------------------------------------------------- #
# exact physical artifact profile
# --------------------------------------------------------------------------- #
def test_protected_artifact_profile_is_exactly_thirteen_files():
    assert len(rg.PRODUCED_ARTIFACT_FILES) == 13
    assert set(rg.PRODUCED_ARTIFACT_FILES) == {
        "result.json",
        "manifest.json",
        "trajectories.jsonl",
        "grid_diagnostics.jsonl",
        "market_results.jsonl",
        "settlement_result.json",
        "pandapower_network.json",
        "failure_history.json",
        "kpis.json",
        "plots/trajectories.png",
        "plots/kpis.png",
        "plots/grid_diagnostics.png",
        "plots/fairness.png",
    }
    assert "fairness.jsonl" not in rg.PRODUCED_ARTIFACT_FILES


def _physical_fixture(tmp_path: Path) -> tuple[Path, list[dict], Path]:
    repo, _ = _repo(tmp_path)
    config = repo / "configs" / "scenario_d.yaml"
    config.parent.mkdir(parents=True)
    config.write_text("scenario: d\n", encoding="utf-8")
    cells = [
        {
            "scenario_id": "scenario_d",
            "config": "configs/scenario_d.yaml",
            "controller": "rule_based",
            "seed": 42,
        }
    ]
    output = tmp_path / "matrix"
    run_dir = output / "scenario_d" / "scenario_d_rule_based_42"
    _write_protected_profile(run_dir)
    return repo, cells, output


def test_exact_physical_profile_is_accepted(tmp_path: Path):
    repo, cells, output = _physical_fixture(tmp_path)
    hashes, errors = rg.artifact_set_from_disk(
        output,
        cells,
        repo,
        bound_inputs=rg.bound_input_bindings(cells, repo),
    )
    assert errors == []
    assert len([key for key in hashes if key.startswith("scenario_d/")]) == 13


@pytest.mark.parametrize("artifact_name", rg.PRODUCED_ARTIFACT_FILES)
def test_each_missing_physical_artifact_is_rejected(tmp_path: Path, artifact_name):
    repo, cells, output = _physical_fixture(tmp_path)
    run_dir = output / "scenario_d" / "scenario_d_rule_based_42"
    (run_dir / artifact_name).unlink()
    _hashes, errors = rg.artifact_set_from_disk(
        output,
        cells,
        repo,
        bound_inputs=rg.bound_input_bindings(cells, repo),
    )
    assert any("missing" in error for error in errors), errors


def test_extra_physical_file_and_empty_directory_are_rejected(tmp_path: Path):
    repo, cells, output = _physical_fixture(tmp_path)
    run_dir = output / "scenario_d" / "scenario_d_rule_based_42"
    (run_dir / "unexpected.txt").write_text("x\n", encoding="utf-8")
    (run_dir / "empty").mkdir()
    _hashes, errors = rg.artifact_set_from_disk(
        output,
        cells,
        repo,
        bound_inputs=rg.bound_input_bindings(cells, repo),
    )
    assert any("unexpected artifact file" in error for error in errors), errors
    assert any("unexpected artifact directory" in error for error in errors), errors


def test_unplanned_scenario_and_run_directories_are_rejected(tmp_path: Path):
    repo, cells, output = _physical_fixture(tmp_path)
    (output / "scenario_extra").mkdir()
    (output / "scenario_d" / "scenario_d_rule_based_43").mkdir()
    _hashes, errors = rg.artifact_set_from_disk(
        output,
        cells,
        repo,
        bound_inputs=rg.bound_input_bindings(cells, repo),
    )
    assert any("unexpected entry in protected output root" in error for error in errors)
    assert any("unplanned run directory" in error for error in errors), errors


def test_symlinked_run_entry_is_rejected(tmp_path: Path):
    repo, cells, output = _physical_fixture(tmp_path)
    run_dir = output / "scenario_d" / "scenario_d_rule_based_42"
    target = run_dir / "result.json"
    try:
        os.symlink(target, run_dir / "result-link.json")
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation is not permitted on this account")
    _hashes, errors = rg.artifact_set_from_disk(
        output,
        cells,
        repo,
        bound_inputs=rg.bound_input_bindings(cells, repo),
    )
    assert any("symlink" in error for error in errors), errors


def test_extra_protected_root_file_is_rejected(tmp_path: Path):
    repo, cells, output = _physical_fixture(tmp_path)
    (output / "unexpected.txt").write_text("x\n", encoding="utf-8")
    _hashes, errors = rg.artifact_set_from_disk(
        output,
        cells,
        repo,
        bound_inputs=rg.bound_input_bindings(cells, repo),
    )
    assert any("unexpected entry in protected output root" in error for error in errors)


def test_policy_context_uses_explicit_scenario_key_not_filename(tmp_path: Path):
    policy = tmp_path / "lmp_scenario_d.json"
    policy.write_text("{}\n", encoding="utf-8")
    bindings = {
        rg.policy_artifact_key("scenario_d"): {
            "path": str(policy),
            "sha256": "a" * 64,
        }
    }
    assert rg.policy_paths_from_input_bindings(bindings, tmp_path) == {
        "scenario_d": policy
    }
    legacy = {
        "rl_policy/experiments/reference/rl_policy/lmp_scenario_d.json": {
            "path": str(policy),
            "sha256": "a" * 64,
        }
    }
    assert rg.policy_paths_from_input_bindings(legacy, tmp_path) == {}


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


def test_load_plan_file_rejects_non_regular_file(tmp_path: Path):
    plan_path = tmp_path / "run_plan.json"
    plan_path.mkdir()
    with pytest.raises(rg.GateError, match="not a regular file"):
        rg.load_plan_file(plan_path)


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


def test_derive_inventory_rejects_unsafe_path_components(tmp_path: Path):
    doc = rg.load_plan_file(_plan(tmp_path))
    doc["subsets"]["primary"]["d_audit"][0]["scenario_id"] = "../scenario_d"
    doc["subsets"]["primary"]["d_audit"][0]["controller"] = "rule/../other"
    _, errors = rg.derive_inventory(doc, "primary", "pooltou", "d_audit")
    assert any(
        "scenario_id must be one safe path component" in error for error in errors
    )
    assert any(
        "controller must be one safe path component" in error for error in errors
    )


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
