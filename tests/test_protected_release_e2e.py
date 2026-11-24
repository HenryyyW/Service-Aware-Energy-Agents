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

FAKE_MODULE = """\
import argparse, json, pathlib, hashlib, subprocess, sys

parser = argparse.ArgumentParser()
parser.add_argument("--config")
parser.add_argument("--controller")
parser.add_argument("--seed", type=int)
parser.add_argument("--run-id")
parser.add_argument("--output-dir")
parser.add_argument("--max-steps", type=int, default=None)
parser.add_argument("--regime", default=None)
parser.add_argument("--rl-policy", default=None)
parser.add_argument("--llm-backend", default=None)
parser.add_argument("--llm-model", default=None)
args, _unknown = parser.parse_known_args()
run_dir = pathlib.Path(args.output_dir) / pathlib.Path(args.config).stem / args.run_id
run_dir.mkdir(parents=True, exist_ok=True)

# Capture release provenance once, mirror into both result.json and manifest.json
config_payload = b"scenario: d"  # simplified for test
scenario_config_sha256 = hashlib.sha256(config_payload).hexdigest()
try:
    git_commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10
    ).stdout.strip() or "a" * 40
except Exception:
    git_commit = "a" * 40

pricing_regime = args.regime or "pool_tou"
cost_basis = "tariff" if pricing_regime in ("pool_tou", "tou_solo", "p2p") else "lmp"

provenance = {
    "scenario_config_sha256": scenario_config_sha256,
    "git_commit": git_commit,
    "git_dirty": False,
}

result_data = {
    "run_id": args.run_id,
    "scenario_id": pathlib.Path(args.config).stem,
    "controller_type": args.controller,
    "controller_config": {},
    "status": "completed",
    "random_seed": args.seed,
    "start_time": "2026-11-23T00:00:00+00:00",
    "end_time": "2026-11-23T00:30:00+00:00",
    "scenario_config_sha256": scenario_config_sha256,
    "git_commit": git_commit,
    "pricing_regime": pricing_regime,
    "cost_basis": cost_basis,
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
        "per_member": {"building_0": {
            "baseline_grid_bill": 0.0, "actual_grid_bill": 0.0,
            "actual_total_bill": 0.0, "settlement_savings": 0.0,
            "baseline_grid_import_kwh": 0.0, "baseline_grid_export_kwh": 0.0,
            "grid_import_kwh": 0.0, "grid_export_kwh": 0.0,
            "grid_import_cost": 0.0, "grid_export_revenue": 0.0,
            "demand_charge": 0.0, "community_import_cost": 0.0,
            "community_export_revenue": 0.0, "net_settlement": 0.0
        }}
    },
}
(run_dir / "result.json").write_text(json.dumps(result_data))

manifest_data = {
    "run_id": args.run_id,
    "scenario_id": pathlib.Path(args.config).stem,
    "controller": {"type": args.controller},
    "random_seed": args.seed,
    "scenario_config_sha256": scenario_config_sha256,
    "git_commit": git_commit,
    "git_dirty": False,
    "python": "3.11.17",
    "packages": {"numpy": "1.26.0"},
    "timestep_minutes": 15,
    "history_steps": 168,
    "pricing_regime": pricing_regime,
    "cost_basis": cost_basis,
}
(run_dir / "manifest.json").write_text(json.dumps(manifest_data))
"""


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
        json.dumps(inventory_cells, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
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
            },
            indent=2,
        )
    )
    fake_dir = tmp_path / "fake_module"
    fake_dir.mkdir()
    (fake_dir / "fake_experiment.py").write_text(FAKE_MODULE)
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
