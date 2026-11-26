"""End-to-end protected-release tests with a full-artifact fixture harness.

A tiny stub experiment module is launched as a real child process (the same
``python -m <module>`` path the supervisor uses), so these tests exercise the
whole invocation: gate validation, inventory derivation, subprocess launch,
artifact completion and immutable receipt writing.

Covered E2E cases required by the release review:

* a complete artifact set with **no receipt** fails closed with exit 2, zero
  writes and no auto-seal;
* a **partial repeat** (any pre-existing cell directory without a valid
  completed receipt) writes nothing and does not relaunch;
* an exact repeat with a valid completed receipt is idempotent (no writes);
* a protected dry-run performs zero writes;
* protected mode never needs (and rejects) the legacy arrays, and does not
  iterate ``None``;
* legacy mode still requires all three arrays and refuses the reserved
  ``baxis_rerun_*`` namespace before any write or launch.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from scripts import release_gate as rg
from scripts import run_benchmark_supervisor as sup


def _write_fake_module(fake_dir: Path) -> None:
    """Write a fake experiment module by copying the working test module."""
    import shutil

    # Copy the working fake module from the test file (in repo root)
    source = Path(__file__).resolve().parents[1] / "test_fake_module.py"
    shutil.copy2(source, fake_dir / "fake_experiment.py")


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    ).stdout


def _fixture(tmp_path: Path) -> dict:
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
    commit = _git(repo, "rev-parse", "HEAD").strip()

    output_dir = (
        tmp_path
        / "approval-root"
        / "primary"
        / "pooltou"
        / "d_audit"
        / f"baxis_rerun_pooltou_contract60_{commit[:7]}_2026-11-23_primary"
    )
    plan = tmp_path / "run_plan.json"
    lock_sha = hashlib.sha256((repo / "uv.lock").read_bytes()).hexdigest()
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
                        "d_audit": [
                            {
                                "scenario_id": "scenario_d",
                                "config": "configs/m1/pool_tou/scenario_d.yaml",
                                "controller": "rule_based",
                                "seed": 42,
                            }
                        ],
                    },
                    "fallback": {"all": None},
                },
            },
            indent=2,
        )
    )
    # Approval must be at canonical location outside checkout
    approval_root = tmp_path / "approval-root"
    approval_dir = approval_root / "primary" / "pooltou" / "d_audit"
    approval_dir.mkdir(parents=True)
    approval = approval_dir / "ap-d_audit.json"
    inventory_cells = [
        {
            "scenario_id": "scenario_d",
            "config": "configs/m1/pool_tou/scenario_d.yaml",
            "controller": "rule_based",
            "seed": 42,
        }
    ]
    inventory_sha = hashlib.sha256(
        json.dumps(inventory_cells, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()
    # Build input_bindings for this fixture (single config + uv.lock, no RL policy)
    config_path = repo / "configs" / "m1" / "pool_tou" / "scenario_d.yaml"
    uv_lock_path = repo / "uv.lock"
    config_sha = hashlib.sha256(config_path.read_bytes()).hexdigest()
    lock_sha = hashlib.sha256(uv_lock_path.read_bytes()).hexdigest()
    input_bindings = {
        "config/configs/m1/pool_tou/scenario_d.yaml": {
            "path": str(config_path.absolute()),
            "sha256": config_sha,
        },
        "environment/uv.lock": {
            "path": str(uv_lock_path.absolute()),
            "sha256": lock_sha,
        },
        rg.artifact_key("plan", plan, repo): {
            "path": str(plan.absolute()),
            "sha256": hashlib.sha256(plan.read_bytes()).hexdigest(),
        },
    }
    approval.write_text(
        json.dumps(
            {
                "status": "approved",
                "launch_approved": True,
                "approval_id": "ap-d_audit",
                "reviewed_commit": commit,
                "plan": "primary",
                "phase": "pooltou",
                "subset": "d_audit",
                "plan_id": "plan-fixture",
                "inventory_sha256": inventory_sha,
                "output_dir": str(output_dir.absolute()),
                "max_steps": 168,
                "retries": 0,
                "python_version": "3.11.17",
                "environment_lock_sha256": lock_sha,
                "approver": "e2e",
                "approved_at": datetime.now(timezone.utc).isoformat(),
                "fallback_approved": False,
                "experiment_module": "fake_experiment",
                "input_bindings": input_bindings,
            },
            indent=2,
        )
    )
    fake_dir = tmp_path / "fake_module"
    fake_dir.mkdir()
    _write_fake_module(fake_dir)
    return {
        "repo": repo,
        "commit": commit,
        "output_dir": output_dir,
        "plan": plan,
        "approval": approval,
        "fake_dir": fake_dir,
        "approval_root": approval_root,
    }


def _rewrite_json(path: Path, mutate) -> None:
    doc = json.loads(path.read_text(encoding="utf-8"))
    mutate(doc)
    path.write_text(json.dumps(doc, indent=2), encoding="utf-8")


def _protected_args(fx: dict) -> list[str]:
    return [
        "--plan",
        "primary",
        "--phase",
        "pooltou",
        "--subset",
        "d_audit",
        "--commit",
        fx["commit"],
        "--approval-file",
        str(fx["approval"]),
        "--plan-file",
        str(fx["plan"]),
        "--output-dir",
        str(fx["output_dir"]),
        "--python",
        sys.executable,
        "--experiment-module",
        "fake_experiment",
        "--max-steps",
        "168",
        "--retries",
        "0",
    ]


def _snapshot(root: Path) -> dict[str, tuple[int, int, str]]:
    """Path -> (size, mtime_ns, sha256) for every file under *root*."""
    snapshot: dict[str, tuple[int, int, str]] = {}
    if not root.exists():
        return snapshot
    for path in sorted(root.rglob("*")):
        if path.is_file():
            stat = path.stat()
            snapshot[str(path.relative_to(root))] = (
                stat.st_size,
                stat.st_mtime_ns,
                hashlib.sha256(path.read_bytes()).hexdigest(),
            )
    return snapshot


@pytest.fixture()
def fx(tmp_path: Path, monkeypatch):
    fixture = _fixture(tmp_path)
    monkeypatch.setattr(sup, "REPO", fixture["repo"])
    # Override APPROVAL_ROOT for the test
    import scripts.release_gate as rg

    monkeypatch.setattr(rg, "APPROVAL_ROOT", fixture["approval_root"])
    existing = os.environ.get("PYTHONPATH", "")
    monkeypatch.setenv(
        "PYTHONPATH",
        str(fixture["fake_dir"]) + (os.pathsep + existing if existing else ""),
    )
    return fixture


def test_full_artifact_run_writes_one_immutable_receipt(fx):
    code = sup.main(_protected_args(fx))
    assert code == 0
    receipt = fx["output_dir"] / "receipts" / "d_audit.json"
    assert receipt.is_file()
    doc = json.loads(receipt.read_text())
    assert doc["status"] == "completed"
    assert doc["run_ids"] == ["scenario_d_rule_based_42"]
    assert doc["approval_path"] == str(fx["approval"])
    assert (
        doc["approval_file_sha256"]
        == hashlib.sha256(fx["approval"].read_bytes()).hexdigest()
    )
    assert (fx["output_dir"] / "summary_d_audit.json").is_file()


def test_complete_artifact_set_without_receipt_exits_2_and_writes_nothing(fx):
    assert sup.main(_protected_args(fx)) == 0
    receipt = fx["output_dir"] / "receipts" / "d_audit.json"
    receipt.unlink()
    before = _snapshot(fx["output_dir"])

    code = sup.main(_protected_args(fx))

    assert code == 2
    assert not receipt.exists(), "a missing receipt must never be auto-sealed"
    assert _snapshot(fx["output_dir"]) == before


def test_partial_repeat_writes_nothing_and_does_not_relaunch(fx):
    assert sup.main(_protected_args(fx)) == 0
    receipt = fx["output_dir"] / "receipts" / "d_audit.json"
    receipt.unlink()
    cell_dir = fx["output_dir"] / "scenario_d" / "scenario_d_rule_based_42"
    (cell_dir / "manifest.json").unlink()  # partial: result only
    before = _snapshot(fx["output_dir"])

    code = sup.main(_protected_args(fx))

    assert code == 2
    assert _snapshot(fx["output_dir"]) == before
    assert not receipt.exists()


def test_exact_repeat_with_valid_receipt_is_idempotent(fx):
    assert sup.main(_protected_args(fx)) == 0
    before = _snapshot(fx["output_dir"])
    code = sup.main(_protected_args(fx))
    assert code == 0
    assert _snapshot(fx["output_dir"]) == before


def test_protected_run_uses_approval_bound_opaque_rl_policy(fx, tmp_path: Path):
    """The canonical scenario key is authoritative, not a policy filename."""
    plan = json.loads(fx["plan"].read_text(encoding="utf-8"))
    cell = plan["subsets"]["primary"]["d_audit"][0]
    cell["controller"] = "rl"
    fx["plan"].write_text(json.dumps(plan, indent=2), encoding="utf-8")

    policy = tmp_path / "opaque-policy.bin"
    policy.write_bytes(b"{}\n")
    cells = [cell]
    input_bindings, binding_errors = rg.input_binding_map(
        cells,
        fx["repo"],
        policy_paths={"scenario_d": policy},
        plan_path=fx["plan"],
    )
    assert binding_errors == []

    def update_approval(doc: dict) -> None:
        doc["inventory_sha256"] = rg.inventory_digest(cells)
        doc["input_bindings"] = input_bindings

    _rewrite_json(fx["approval"], update_approval)

    assert sup.main(_protected_args(fx)) == 0
    run_dir = fx["output_dir"] / "scenario_d" / "scenario_d_rl_42"
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["rl_policy_path"] == str(policy.resolve())

    receipt = json.loads(
        (fx["output_dir"] / "receipts" / "d_audit.json").read_text(encoding="utf-8")
    )
    assert receipt["input_bindings"][rg.policy_artifact_key("scenario_d")] == {
        "path": str(policy.absolute()),
        "sha256": hashlib.sha256(policy.read_bytes()).hexdigest(),
    }
    assert "rl_policy/scenario_d" in receipt["artifact_hashes"]

    # The stored-receipt path must also resolve the canonical policy key.
    before = _snapshot(fx["output_dir"])
    assert sup.main(_protected_args(fx)) == 0
    assert _snapshot(fx["output_dir"]) == before


@pytest.mark.parametrize(
    ("flag", "value"),
    [
        ("--llm-backend", "unsupported-backend"),
        ("--llm-model", "unsupported-model"),
    ],
)
def test_protected_mode_rejects_llm_override(fx, flag, value, capsys):
    code = sup.main(_protected_args(fx) + [flag, value])
    assert code == 2
    output = capsys.readouterr().out
    assert f"{flag} is not supported in protected mode" in output
    assert not fx["output_dir"].exists()


def test_protected_mode_rejects_llm_controller_cell(fx, capsys):
    plan = json.loads(fx["plan"].read_text(encoding="utf-8"))
    plan["subsets"]["primary"]["d_audit"][0]["controller"] = "llm_agent_verified"
    fx["plan"].write_text(json.dumps(plan, indent=2), encoding="utf-8")

    code = sup.main(_protected_args(fx))
    assert code == 2
    output = capsys.readouterr().out
    assert "protected LLM cell" in output
    assert not fx["output_dir"].exists()


def test_protected_mode_rejects_contradictory_regime(fx, capsys):
    code = sup.main(_protected_args(fx) + ["--regime", "lmp"])
    assert code == 2
    output = capsys.readouterr().out
    assert "--regime 'lmp' contradicts --phase 'pooltou'" in output
    assert not fx["output_dir"].exists()


@pytest.mark.parametrize("mutation", ["approval", "config"])
def test_protected_launch_rechecks_current_bytes_before_side_effects(
    fx, monkeypatch, capsys, mutation
):
    real_validate = sup.validate_release_contract
    real_run = subprocess.run
    child_calls: list[object] = []

    def validate_then_mutate(args):
        errors, context = real_validate(args)
        if context is not None:
            if mutation == "approval":
                with fx["approval"].open("ab") as handle:
                    handle.write(b"\n")
            else:
                config = fx["repo"] / "configs" / "m1" / "pool_tou" / "scenario_d.yaml"
                config.write_text("scenario: changed\n", encoding="utf-8")
        return errors, context

    def run_spy(command, *args, **kwargs):
        if isinstance(command, (list, tuple)) and "-m" in command:
            child_calls.append(command)
        return real_run(command, *args, **kwargs)

    monkeypatch.setattr(sup, "validate_release_contract", validate_then_mutate)
    monkeypatch.setattr(sup.subprocess, "run", run_spy)

    code = sup.main(_protected_args(fx))
    assert code == 2
    output = capsys.readouterr().out
    assert "PROTECTED LAUNCH INPUTS CHANGED" in output
    assert child_calls == []
    assert not fx["output_dir"].exists()


def test_receipt_sealing_rechecks_approval_bytes_at_write_boundary(
    fx, monkeypatch, capsys
):
    """A concurrent approval replacement cannot be sealed under stale bytes."""
    real_scan = rg.artifact_set_from_disk
    calls = {"count": 0}

    def scan_then_mutate(*args, **kwargs):
        result = real_scan(*args, **kwargs)
        calls["count"] += 1
        if calls["count"] == 1:
            with fx["approval"].open("ab") as handle:
                handle.write(b"\n")
        return result

    monkeypatch.setattr(rg, "artifact_set_from_disk", scan_then_mutate)

    code = sup.main(_protected_args(fx))
    assert code == 1
    output = capsys.readouterr().out
    assert "RECEIPT WRITE FAILED" in output
    assert "approval file bytes changed before receipt sealing" in output
    assert not (fx["output_dir"] / "receipts" / "d_audit.json").exists()


def test_protected_dry_run_performs_zero_writes(fx):
    args = _protected_args(fx) + ["--dry-run"]
    code = sup.main(args)
    assert code == 0
    assert not fx["output_dir"].exists()


def test_protected_mode_rejects_legacy_arrays_without_launch(fx):
    args = _protected_args(fx) + ["--scenarios", "configs/m1/pool_tou/scenario_d.yaml"]
    code = sup.main(args)
    assert code == 2
    assert not fx["output_dir"].exists()


def test_protected_mode_never_iterates_none_arrays(fx):
    # Regression for the protected-mode TypeError: no --scenarios/--controllers/
    # --seeds at all must be a valid protected invocation, not a None iteration.
    args = _protected_args(fx)
    assert "--scenarios" not in args
    assert "--controllers" not in args
    assert "--seeds" not in args
    assert sup.main(args) == 0


def test_legacy_mode_requires_all_three_arrays(tmp_path: Path):
    out = tmp_path / "legacy"
    code = sup.main(["--output-dir", str(out), "--dry-run"])
    assert code == 2
    assert not out.exists()


def test_legacy_mode_refuses_reserved_namespace_before_launch(tmp_path: Path):
    out = tmp_path / "baxis_rerun_pooltou_contract60_aaaaaaa_2026-11-23_primary"
    code = sup.main(
        [
            "--scenarios",
            "configs/m1/pool_tou/scenario_d.yaml",
            "--controllers",
            "rule_based",
            "--seeds",
            "42",
            "--output-dir",
            str(out),
            "--experiment-module",
            "module_that_must_not_run",
        ]
    )
    assert code == 2
    assert not out.exists()


def test_legacy_mode_still_runs_with_explicit_arrays(fx, tmp_path: Path):
    out = tmp_path / "legacy_out"
    code = sup.main(
        [
            "--scenarios",
            "configs/m1/pool_tou/scenario_d.yaml",
            "--controllers",
            "rule_based",
            "--seeds",
            "42",
            "--output-dir",
            str(out),
            "--python",
            sys.executable,
            "--experiment-module",
            "fake_experiment",
            "--retries",
            "0",
        ]
    )
    assert code == 0
    status = json.loads((out / "status.json").read_text())
    assert status["counts"] == {"completed": 1}
