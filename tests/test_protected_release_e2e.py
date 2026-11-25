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

from scripts import run_benchmark_supervisor as sup


def _write_fake_module(fake_dir: Path) -> None:
    """Write a fake experiment module by copying the working test module."""
    import shutil

    # Copy the working fake module from the test file
    source = Path(__file__).parent / "test_fake_module.py"
    shutil.copy2(source, fake_dir / "fake_experiment.py")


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
        / "out"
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
        "config/configs/m1/pool_tou/scenario_d.yaml": {"path": str(config_path.absolute()), "sha256": config_sha},
        "environment/uv.lock": {"path": str(uv_lock_path.absolute()), "sha256": lock_sha},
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
