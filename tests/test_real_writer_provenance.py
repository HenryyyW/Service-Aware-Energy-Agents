"""Tests for real writer provenance: verify experiments/run_experiment.py writes
correct release identity to result.json and manifest.json, and that protected
completion/receipt sealing validates them correctly."""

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
from scripts import run_benchmark_supervisor as sup
from src.schemas.scenario import (
    BatteryConfig,
    BuildingConfig,
    BuildingType,
    DynamicPricingConfig,
    EnergySharingConfig,
    EVConfig,
    FlexibleLoadConfig,
    PVConfig,
    ScenarioConfig,
)


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    ).stdout


def _load_json(path: Path) -> dict:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def _scenario_yaml(scenario: ScenarioConfig, tmp_path: Path) -> Path:
    import yaml

    config_path = tmp_path / f"{scenario.scenario_id}.yaml"
    config_path.write_text(yaml.safe_dump(json.loads(scenario.model_dump_json())))
    return config_path


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    ).stdout


def _setup_clean_repo(tmp_path: Path) -> Path:
    """Create a clean git repo for testing."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "qa@example.invalid")
    _git(repo, "config", "user.name", "QA")
    (repo / "uv.lock").write_text("lock\n")
    (repo / "configs").mkdir()
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "fixture")
    return repo


def _run_experiment_real(
    config_path: Path,
    tmp_path: Path,
    regime: str,
    run_id: str,
    max_steps: int = 4,
    git_repo: Path = None,
) -> subprocess.CompletedProcess:
    """Run the real experiments/run_experiment.py as a subprocess.

    If git_repo is provided, git commands will run in that repo via GIT_DIR/GIT_WORK_TREE.
    The subprocess cwd is always the project root so the experiments module is found.
    """
    project_root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    if git_repo:
        env["GIT_DIR"] = str(git_repo / ".git")
        env["GIT_WORK_TREE"] = str(git_repo)
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "experiments.run_experiment",
            "--config",
            str(config_path),
            "--controller",
            "rule_based",
            "--seed",
            "42",
            "--max-steps",
            str(max_steps),
            "--output-dir",
            str(tmp_path / regime),
            "--run-id",
            run_id,
            "--regime",
            regime,
        ],
        capture_output=True,
        text=True,
        timeout=600,
        cwd=str(project_root),
        env=env,
    )


@pytest.fixture()
def scenario():
    """A minimal scenario with >=2 buildings so sharing/market layer runs."""
    return ScenarioConfig(
        scenario_id="provenance_test",
        name="Provenance Test",
        description="Real writer provenance test",
        random_seed=42,
        timestep_minutes=60,
        community_import_limit_kw=200.0,
        community_export_limit_kw=150.0,
        buildings=[
            BuildingConfig(
                building_id=f"rb_{i}",
                building_type=BuildingType.RESIDENTIAL,
                location={"lat": 40.0, "lon": -105.0, "timezone": "America/Denver"},
                simulation_start="2023-07-01",
                simulation_end="2023-07-08",
                pv=PVConfig(capacity_kw=5.0 + i),
                battery=BatteryConfig(capacity_kwh=13.5, power_kw=6.0, initial_soc=0.5),
                evs=[
                    EVConfig(
                        capacity_kwh=60.0,
                        max_charge_kw=7.0,
                        initial_soc=0.3,
                        target_soc=0.8,
                        arrival_time="18:00",
                        departure_time="07:00",
                    )
                ],
                flexible_loads=[
                    FlexibleLoadConfig(
                        power_kw=3.0,
                        energy_kwh=6.0,
                        earliest_start="20:00",
                        latest_end="06:00",
                        duration_hours=2.0,
                    )
                ],
            )
            for i in range(3)
        ],
    )


def test_real_writer_matching_provenance_root_fields(tmp_path, scenario):
    """Real writer writes matching scenario_config_sha256 and git_commit to
    both result.json and manifest.json at the document root."""
    repo = _setup_clean_repo(tmp_path)
    config_path = _scenario_yaml(scenario, tmp_path)
    result = _run_experiment_real(
        config_path,
        tmp_path,
        "pool_tou",
        "provenance_test_rule_based_42",
        git_repo=repo,
    )
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]

    run_dir = (
        tmp_path / "pool_tou" / "provenance_test" / "provenance_test_rule_based_42"
    )
    result_data = _load_json(run_dir / "result.json")
    manifest_data = _load_json(run_dir / "manifest.json")

    # Root-level provenance fields match between result and manifest
    assert (
        result_data["scenario_config_sha256"] == manifest_data["scenario_config_sha256"]
    )
    assert result_data["git_commit"] == manifest_data["git_commit"]
    assert result_data["git_dirty"] == manifest_data["git_dirty"]
    assert result_data["git_dirty"] is False

    # git_commit is a valid 40-hex SHA
    assert len(result_data["git_commit"]) == 40
    assert all(c in "0123456789abcdef" for c in result_data["git_commit"])

    # scenario_config_sha256 is a valid 64-hex digest
    assert len(result_data["scenario_config_sha256"]) == 64
    assert all(c in "0123456789abcdef" for c in result_data["scenario_config_sha256"])


def test_real_writer_root_pricing_regime_cost_basis_match(tmp_path, scenario):
    """Real writer writes matching pricing_regime and cost_basis at the root
    of both result.json and manifest.json."""
    repo = _setup_clean_repo(tmp_path)
    config_path = _scenario_yaml(scenario, tmp_path)
    result = _run_experiment_real(
        config_path,
        tmp_path,
        "pool_tou",
        "provenance_test_rule_based_42",
        git_repo=repo,
    )
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]

    run_dir = (
        tmp_path / "pool_tou" / "provenance_test" / "provenance_test_rule_based_42"
    )
    result_data = _load_json(run_dir / "result.json")
    manifest_data = _load_json(run_dir / "manifest.json")

    # Root-level regime bookkeeping matches
    assert result_data["pricing_regime"] == manifest_data["pricing_regime"]
    assert result_data["cost_basis"] == manifest_data["cost_basis"]
    assert result_data["pricing_regime"] == "pool_tou"
    assert result_data["cost_basis"] == "tariff"

    # Not nested in energy_sharing
    assert "pricing_regime" not in result_data.get("energy_sharing", {})


def test_real_writer_manifest_git_dirty_false_on_clean_fixture(tmp_path, scenario):
    """Real writer writes git_dirty=false in manifest.json when the repo is clean."""
    repo = _setup_clean_repo(tmp_path)
    config_path = _scenario_yaml(scenario, tmp_path)
    result = _run_experiment_real(
        config_path,
        tmp_path,
        "pool_tou",
        "provenance_test_rule_based_42",
        git_repo=repo,
    )
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]

    run_dir = (
        tmp_path / "pool_tou" / "provenance_test" / "provenance_test_rule_based_42"
    )
    manifest_data = _load_json(run_dir / "manifest.json")

    assert manifest_data["git_dirty"] is False


def test_real_writer_passes_release_artifact_errors(tmp_path, scenario):
    """Real writer output passes rg.release_artifact_errors for the expected phase/commit."""
    repo = _setup_clean_repo(tmp_path)
    config_path = _scenario_yaml(scenario, tmp_path)
    result = _run_experiment_real(
        config_path,
        tmp_path,
        "pool_tou",
        "provenance_test_rule_based_42",
        git_repo=repo,
    )
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]

    run_dir = (
        tmp_path / "pool_tou" / "provenance_test" / "provenance_test_rule_based_42"
    )
    result_data = _load_json(run_dir / "result.json")
    commit = result_data["git_commit"]

    errors = rg.release_artifact_errors(
        run_dir,
        expected_commit=commit,
        expected_pricing_regime=rg.PHASE_REGIMES["pooltou"],
        expected_python_version=rg.REQUIRED_PYTHON_VERSION,
        expected_run_id="provenance_test_rule_based_42",
        expected_scenario_id="provenance_test",
        expected_random_seed=42,
    )
    assert errors == [], f"release_artifact_errors: {errors}"


def test_real_writer_lmp_regime_passes_release_artifact_errors(tmp_path, scenario):
    """Real writer output for LMP regime passes rg.release_artifact_errors."""
    repo = _setup_clean_repo(tmp_path)
    config_path = _scenario_yaml(scenario, tmp_path)
    result = _run_experiment_real(
        config_path, tmp_path, "lmp", "provenance_test_rule_based_42", git_repo=repo
    )
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]

    run_dir = tmp_path / "lmp" / "provenance_test" / "provenance_test_rule_based_42"
    result_data = _load_json(run_dir / "result.json")
    commit = result_data["git_commit"]

    errors = rg.release_artifact_errors(
        run_dir,
        expected_commit=commit,
        expected_pricing_regime=rg.PHASE_REGIMES["lmp"],
        expected_python_version=rg.REQUIRED_PYTHON_VERSION,
        expected_run_id="provenance_test_rule_based_42",
        expected_scenario_id="provenance_test",
        expected_random_seed=42,
    )
    assert errors == [], f"release_artifact_errors: {errors}"


def test_missing_result_root_scenario_config_sha256_rejected(tmp_path, scenario):
    """Protected completion rejects result.json missing root scenario_config_sha256."""
    repo = _setup_clean_repo(tmp_path)
    config_path = _scenario_yaml(scenario, tmp_path)
    result = _run_experiment_real(
        config_path,
        tmp_path,
        "pool_tou",
        "provenance_test_rule_based_42",
        git_repo=repo,
    )
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]

    run_dir = (
        tmp_path / "pool_tou" / "provenance_test" / "provenance_test_rule_based_42"
    )
    result_data = _load_json(run_dir / "result.json")

    # Tamper: remove root scenario_config_sha256
    del result_data["scenario_config_sha256"]
    (run_dir / "result.json").write_text(json.dumps(result_data))

    commit = result_data["git_commit"]
    errors = rg.release_artifact_errors(
        run_dir,
        expected_commit=commit,
        expected_pricing_regime=rg.PHASE_REGIMES["pooltou"],
    )
    assert any("scenario_config_sha256 is required" in e for e in errors), errors


def test_mismatched_result_root_scenario_config_sha256_rejected(tmp_path, scenario):
    """Protected completion rejects mismatched scenario_config_sha256 between result and manifest."""
    repo = _setup_clean_repo(tmp_path)
    config_path = _scenario_yaml(scenario, tmp_path)
    result = _run_experiment_real(
        config_path,
        tmp_path,
        "pool_tou",
        "provenance_test_rule_based_42",
        git_repo=repo,
    )
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]

    run_dir = (
        tmp_path / "pool_tou" / "provenance_test" / "provenance_test_rule_based_42"
    )
    result_data = _load_json(run_dir / "result.json")
    manifest_data = _load_json(run_dir / "manifest.json")

    # Tamper: mismatch scenario_config_sha256 in result only
    result_data["scenario_config_sha256"] = "f" * 64
    (run_dir / "result.json").write_text(json.dumps(result_data))

    commit = result_data["git_commit"]
    errors = rg.release_artifact_errors(
        run_dir,
        expected_commit=commit,
        expected_pricing_regime=rg.PHASE_REGIMES["pooltou"],
    )
    assert any(
        "does not match" in e and "scenario_config_sha256" in e for e in errors
    ), errors


def test_missing_result_root_git_commit_rejected(tmp_path, scenario):
    """Protected completion rejects result.json missing root git_commit."""
    repo = _setup_clean_repo(tmp_path)
    config_path = _scenario_yaml(scenario, tmp_path)
    result = _run_experiment_real(
        config_path,
        tmp_path,
        "pool_tou",
        "provenance_test_rule_based_42",
        git_repo=repo,
    )
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]

    run_dir = (
        tmp_path / "pool_tou" / "provenance_test" / "provenance_test_rule_based_42"
    )
    result_data = _load_json(run_dir / "result.json")

    # Tamper: remove root git_commit
    del result_data["git_commit"]
    (run_dir / "result.json").write_text(json.dumps(result_data))

    manifest_data = _load_json(run_dir / "manifest.json")
    commit = manifest_data["git_commit"]
    errors = rg.release_artifact_errors(
        run_dir,
        expected_commit=commit,
        expected_pricing_regime=rg.PHASE_REGIMES["pooltou"],
    )
    assert any("git_commit is required" in e for e in errors), errors


def test_mismatched_result_root_git_commit_rejected(tmp_path, scenario):
    """Protected completion rejects mismatched git_commit between result and manifest."""
    repo = _setup_clean_repo(tmp_path)
    config_path = _scenario_yaml(scenario, tmp_path)
    result = _run_experiment_real(
        config_path,
        tmp_path,
        "pool_tou",
        "provenance_test_rule_based_42",
        git_repo=repo,
    )
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]

    run_dir = (
        tmp_path / "pool_tou" / "provenance_test" / "provenance_test_rule_based_42"
    )
    result_data = _load_json(run_dir / "result.json")
    manifest_data = _load_json(run_dir / "manifest.json")

    # Tamper: mismatch git_commit in result only
    result_data["git_commit"] = "b" * 40
    (run_dir / "result.json").write_text(json.dumps(result_data))

    commit = manifest_data["git_commit"]
    errors = rg.release_artifact_errors(
        run_dir,
        expected_commit=commit,
        expected_pricing_regime=rg.PHASE_REGIMES["pooltou"],
    )
    assert any("does not match" in e and "git_commit" in e for e in errors), errors


def test_missing_manifest_root_git_dirty_rejected(tmp_path, scenario):
    """Protected completion rejects manifest.json with git_dirty=true."""
    repo = _setup_clean_repo(tmp_path)
    config_path = _scenario_yaml(scenario, tmp_path)
    result = _run_experiment_real(
        config_path,
        tmp_path,
        "pool_tou",
        "provenance_test_rule_based_42",
        git_repo=repo,
    )
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]

    run_dir = (
        tmp_path / "pool_tou" / "provenance_test" / "provenance_test_rule_based_42"
    )
    manifest_data = _load_json(run_dir / "manifest.json")

    # Tamper: set git_dirty to true
    manifest_data["git_dirty"] = True
    (run_dir / "manifest.json").write_text(json.dumps(manifest_data))

    result_data = _load_json(run_dir / "result.json")
    commit = result_data["git_commit"]
    errors = rg.release_artifact_errors(
        run_dir,
        expected_commit=commit,
        expected_pricing_regime=rg.PHASE_REGIMES["pooltou"],
    )
    assert any("git_dirty" in e for e in errors), errors


def test_protected_supervisor_rejects_tampered_artifacts(tmp_path):
    """Protected supervisor's is_complete/receipt sealing rejects contract-invalid artifacts."""
    # Create a clean temp repo
    repo = _setup_clean_repo(tmp_path)
    (repo / "configs" / "m1" / "pool_tou").mkdir(parents=True)
    (repo / "configs" / "m1" / "pool_tou" / "scenario_d.yaml").write_text(
        "scenario: d\n"
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "add scenario config")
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

    # Approval at canonical location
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

    # Create a fake module that writes valid contract-compliant artifacts
    fake_dir = tmp_path / "fake_module"
    fake_dir.mkdir()
    FAKE_MODULE_TEMPLATE = """\
import argparse, json, pathlib, hashlib, sys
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
config_payload = b"scenario: d"
scenario_config_sha256 = hashlib.sha256(config_payload).hexdigest()
git_commit = "COMMIT_PLACEHOLDER"
pricing_regime = args.regime or "pool_tou"
cost_basis = "tariff" if pricing_regime in ("pool_tou", "tou_solo", "p2p") else "lmp"
result_data = {"run_id": args.run_id, "scenario_id": pathlib.Path(args.config).stem, "controller_type": args.controller, "controller_config": {}, "status": "completed", "random_seed": args.seed, "start_time": "2026-11-23T00:00:00+00:00", "end_time": "2026-11-23T00:30:00+00:00", "scenario_config_sha256": scenario_config_sha256, "git_commit": git_commit, "git_dirty": False, "pricing_regime": pricing_regime, "cost_basis": cost_basis, "energy": {"total_cost": 1.0}, "service": {}, "grid": {}, "agent": {}, "energy_sharing": {"market_type": "uniform_price", "timestep_minutes": 15, "total_community_volume_kwh": 0.0, "total_community_revenue": 0.0, "baseline_grid_bill": 0.0, "actual_grid_bill": 0.0, "actual_total_bill": 0.0, "total_savings_vs_baseline": 0.0, "per_member": {"building_0": {"baseline_grid_bill": 0.0, "actual_grid_bill": 0.0, "actual_total_bill": 0.0, "settlement_savings": 0.0, "baseline_grid_import_kwh": 0.0, "baseline_grid_export_kwh": 0.0, "grid_import_kwh": 0.0, "grid_export_kwh": 0.0, "grid_import_cost": 0.0, "grid_export_revenue": 0.0, "demand_charge": 0.0, "community_import_cost": 0.0, "community_export_revenue": 0.0, "net_settlement": 0.0}}}}
(run_dir / "result.json").write_text(json.dumps(result_data))
manifest_data = {"run_id": args.run_id, "scenario_id": pathlib.Path(args.config).stem, "controller": {"type": args.controller}, "random_seed": args.seed, "scenario_config_sha256": scenario_config_sha256, "git_commit": git_commit, "git_dirty": False, "python": "3.11.17", "packages": {"numpy": "1.26.0"}, "timestep_minutes": 15, "history_steps": 168, "pricing_regime": pricing_regime, "cost_basis": cost_basis}
(run_dir / "manifest.json").write_text(json.dumps(manifest_data))
"""
    FAKE_MODULE = FAKE_MODULE_TEMPLATE.replace("COMMIT_PLACEHOLDER", commit)
    (fake_dir / "fake_experiment.py").write_text(FAKE_MODULE)

    import os

    existing = os.environ.get("PYTHONPATH", "")
    os.environ["PYTHONPATH"] = str(fake_dir) + (
        os.pathsep + existing if existing else ""
    )

    # Override REPO and APPROVAL_ROOT for the test
    import scripts.release_gate as rg

    original_repo = sup.REPO
    original_approval_root = rg.APPROVAL_ROOT
    sup.REPO = repo
    rg.APPROVAL_ROOT = approval_root

    try:
        # First run: should succeed and write receipt
        args = [
            "--plan",
            "primary",
            "--phase",
            "pooltou",
            "--subset",
            "d_audit",
            "--commit",
            commit,
            "--approval-file",
            str(approval),
            "--plan-file",
            str(plan),
            "--output-dir",
            str(output_dir),
            "--python",
            sys.executable,
            "--experiment-module",
            "fake_experiment",
            "--max-steps",
            "168",
            "--retries",
            "0",
        ]
        code = sup.main(args)
        assert code == 0, "First run should succeed and write receipt"

        # Verify receipt was written
        receipt = output_dir / "receipts" / "d_audit.json"
        assert receipt.exists(), "Receipt should be written for valid artifacts"

        # Now tamper with the result.json to remove scenario_config_sha256
        run_dir = output_dir / "scenario_d" / "scenario_d_rule_based_42"
        result_data = _load_json(run_dir / "result.json")
        del result_data["scenario_config_sha256"]
        (run_dir / "result.json").write_text(json.dumps(result_data))

        # Remove receipt to force re-validation
        receipt.unlink()

        # Second run: should fail because artifacts are contract-invalid
        code = sup.main(args)
        assert code == 2, "Second run should fail due to contract-invalid artifacts"
        assert not receipt.exists(), "Receipt must not be written for invalid artifacts"
    finally:
        sup.REPO = original_repo
        rg.APPROVAL_ROOT = original_approval_root
        os.environ["PYTHONPATH"] = existing


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
