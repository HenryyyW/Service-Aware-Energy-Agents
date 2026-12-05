"""Regression tests for D2 (one step basis) and D1 (external run artifacts).

D2: a completed run's ``current_step``, recorded trajectory, metrics sample
count and report must all describe the same steps.  Before the fix the API
reported 24/24 while the only artifact on disk was a 10-step validation run
and the manifest had no step metadata at all.

D1: run artifacts must never be written inside the watched checkout.  The
canonical root is overridable and validated to stay outside the project.
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.paths import (
    PROJECT_ROOT,
    get_run_output_dir,
    get_run_output_root,
    is_inside_project,
)
from src.schemas.scenario import BuildingConfig, ScenarioConfig

from backend.app.routers import reports, simulations


class _FakeStep:
    def __init__(self, timestep: int) -> None:
        self.timestep = timestep
        self.citylearn_result = SimpleNamespace(
            observations={},
            applied_actions=SimpleNamespace(actions=[]),
            costs={},
            grid_diagnostics={},
        )


class _FakeCoupler:
    def __init__(self, scenario, data_dir=None):
        self.scenario_config = scenario
        self.current_timestep = 0
        self.co_sim_history = []

    def reset(self, random_seed=None):
        self.current_timestep = 0
        self.co_sim_history = []
        return {}

    def step(self, requested_actions):
        self.co_sim_history.append(_FakeStep(self.current_timestep))
        self.current_timestep += 1
        return SimpleNamespace(terminated=False, truncated=False)

    def get_kpis(self):
        return {}

    def get_settlement_result(self):
        return None

    def compute_energy_summary(self):
        return {
            "grid_import_kwh": 12.5,
            "grid_export_kwh": 0.0,
            "peak_demand_kw": 3.0,
            "pv_self_consumption": 0.75,
            "pv_self_consumption_kwh": 3.0,
            "pv_self_consumption_ratio": 0.75,
            "pv_self_consumption_basis": "pv_self_consumption_kwh / pv_generation_kwh",
            "pv_generation_kwh": 4.0,
            "pv_curtailment": 0.0,
            "battery_throughput_kwh": 0.0,
            "carbon_emissions_kg": 6.25,
        }


class _FakeController:
    def get_actions(self, observations, step):
        return SimpleNamespace(timestep=step, actions=[])


@pytest.fixture()
def external_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "saea-runs"
    monkeypatch.setenv("SAEA_RUN_OUTPUT_ROOT", str(root))
    return root


def _scenario() -> ScenarioConfig:
    return ScenarioConfig(
        scenario_id="step_basis",
        name="Step basis regression",
        description="D2 step-basis regression fixture",
        buildings=[BuildingConfig(building_id="building_1")],
        timestep_minutes=60,
        effective_timestep_minutes=60,
    )


def test_completed_run_uses_one_step_basis(
    external_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = _scenario()
    monkeypatch.setattr(simulations, "SimulationCoupler", _FakeCoupler)
    monkeypatch.setattr(
        simulations, "_get_controller", lambda *args, **kwargs: _FakeController()
    )
    monkeypatch.setattr(
        simulations, "get_scenario_data_dir", lambda: tmp_path / "data" / "schemas"
    )
    # colorama is an optional runtime dependency of the background task.
    monkeypatch.setitem(sys.modules, "colorama", SimpleNamespace(deinit=lambda: None))

    run_id = "run_stepbasis"
    simulations._runs[run_id] = {
        "run_id": run_id,
        "scenario_id": scenario.scenario_id,
        "controller_type": "rule_based",
        "status": "pending",
        "start_time": datetime.utcnow().isoformat(),
        "end_time": None,
        "random_seed": 42,
        "max_steps": 24,
        "requested_max_steps": 24,
        "scenario_config": scenario.model_dump(mode="json"),
    }

    import asyncio

    asyncio.run(
        simulations._run_simulation_background(
            run_id, scenario, "rule_based", max_steps=24, random_seed=42
        )
    )

    run = simulations._runs[run_id]
    assert run["status"] == "completed"
    assert run["current_step"] == 24
    assert run["total_steps"] == 24
    assert run["steps_executed"] == 24
    assert run["trajectory_steps"] == 24
    assert run["metrics_steps"] == 24
    assert run["steps_basis"] == "co_sim_history"

    output_dir = Path(run["output_dir"])
    assert not is_inside_project(output_dir)
    assert output_dir.is_relative_to(external_root)

    trajectory_lines = [
        line
        for line in (output_dir / "trajectories.jsonl").read_text().splitlines()
        if line.strip()
    ]
    assert len(trajectory_lines) == 24

    result = json.loads((output_dir / "result.json").read_text())
    manifest = json.loads((output_dir / "manifest.json").read_text())
    assert result["current_step"] == result["steps_executed"] == 24
    assert result["trajectory_steps"] == result["metrics_steps"] == 24
    assert manifest["requested_max_steps"] == 24
    assert manifest["max_steps"] == 24
    assert manifest["steps_executed"] == 24
    assert manifest["trajectory_steps"] == 24
    assert manifest["metrics_steps"] == 24
    assert manifest["steps_basis"] == "co_sim_history"

    report = reports._generate_report_json(run)
    assert report["steps"]["requested_max_steps"] == 24
    assert report["steps"]["steps_executed"] == 24
    assert report["steps"]["trajectory_steps"] == 24
    assert report["steps"]["metrics_steps"] == 24
    assert "Steps executed: 24" in reports._generate_report(run)


def test_run_output_root_is_outside_checkout(
    external_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SAEA_RUN_OUTPUT_ROOT", raising=False)
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    root = get_run_output_root()
    assert root == Path.home() / ".local" / "state" / "saea" / "runs"
    assert not is_inside_project(root)


def test_validation_runs_are_namespaced_separately(external_root: Path) -> None:
    user = get_run_output_dir("scenario_base", "run_x", purpose="runs")
    validation = get_run_output_dir("scenario_base", "run_x", purpose="validation")
    assert user != validation
    assert user.parents[1].name == "runs"
    assert validation.parents[1].name == "validation"


def test_in_checkout_output_root_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SAEA_RUN_OUTPUT_ROOT", str(PROJECT_ROOT / "artifacts"))
    with pytest.raises(ValueError, match="outside the checkout"):
        get_run_output_root()


def _install_fakes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, coupler_cls
) -> None:
    monkeypatch.setattr(simulations, "SimulationCoupler", coupler_cls)
    monkeypatch.setattr(
        simulations, "_get_controller", lambda *args, **kwargs: _FakeController()
    )
    monkeypatch.setattr(
        simulations, "get_scenario_data_dir", lambda: tmp_path / "data" / "schemas"
    )
    monkeypatch.setitem(sys.modules, "colorama", SimpleNamespace(deinit=lambda: None))


def _drive_run(run_id: str, scenario: ScenarioConfig, max_steps) -> dict:
    simulations._runs[run_id] = {
        "run_id": run_id,
        "scenario_id": scenario.scenario_id,
        "controller_type": "rule_based",
        "status": "pending",
        "start_time": datetime.utcnow().isoformat(),
        "end_time": None,
        "random_seed": 42,
        "max_steps": max_steps,
        "requested_max_steps": max_steps,
        "scenario_config": scenario.model_dump(mode="json"),
    }
    asyncio.run(
        simulations._run_simulation_background(
            run_id, scenario, "rule_based", max_steps=max_steps, random_seed=42
        )
    )
    return simulations._runs[run_id]


def _trajectory_count(run: dict) -> int:
    path = Path(run["output_dir"]) / "trajectories.jsonl"
    return len([line for line in path.read_text().splitlines() if line.strip()])


class _HourlyDatasetCoupler(_FakeCoupler):
    """Simulate the adapter resolving an hourly dataset after construction."""

    def reset(self, random_seed=None):
        self.scenario_config.effective_timestep_minutes = 60
        return super().reset(random_seed)


def test_omitted_max_steps_resolves_after_adapter(
    external_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = ScenarioConfig(
        scenario_id="omitted_max",
        name="Omitted max steps",
        description="15-minute YAML on an hourly dataset must yield 168 steps",
        buildings=[BuildingConfig(building_id="building_1")],
        timestep_minutes=15,
        effective_timestep_minutes=None,
    )
    _install_fakes(monkeypatch, tmp_path, _HourlyDatasetCoupler)
    run = _drive_run("run_omitted", scenario, max_steps=None)

    # One week at the dataset-native hour, not 672 quarter-hours.
    assert run["requested_max_steps"] is None
    assert run["max_steps"] == 168
    assert run["total_steps"] == 168
    assert run["current_step"] == 168
    assert run["steps_executed"] == 168
    assert run["trajectory_steps"] == 168
    assert _trajectory_count(run) == 168


def test_backend_artifact_summary_uses_recorded_fields(
    external_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fakes(monkeypatch, tmp_path, _FakeCoupler)
    run = _drive_run("run_backend_summary", _scenario(), max_steps=24)

    from src.api.routes.runs import _summary

    recorded = json.loads((Path(run["output_dir"]) / "result.json").read_text())
    # The backend writes energy_metrics; the summary reader must not require
    # the ExperimentRunner energy key and zero out real values.
    assert "energy" not in recorded
    summary = _summary(recorded)
    energy = summary["energy_metrics"]
    assert energy["grid_import_kwh"] == 12.5
    assert energy["pv_generation_kwh"] == 4.0
    assert energy["pv_self_consumption_kwh"] == 3.0
    assert energy["pv_self_consumption_ratio"] == pytest.approx(0.75)
    assert energy["pv_self_consumption_basis"] == (
        "pv_self_consumption_kwh / pv_generation_kwh"
    )
    assert summary["steps_executed"] == 24
    assert summary["trajectory_steps"] == 24
    assert summary["metrics_steps"] == 24

    # The markdown report must accept the same energy_metrics artifact rather
    # than treating it as an incomplete run with an empty energy block.
    from src.api.routes import runs as runs_routes

    monkeypatch.setattr(
        runs_routes,
        "_find_run",
        lambda run_id: (recorded, Path(run["result_file"])),
    )
    markdown = runs_routes._markdown_report(run["run_id"])
    assert "Total cost: $3.75" in markdown
    assert "Grid import: 12.50 kWh" in markdown


def test_legacy_energy_shape_still_reads() -> None:
    from src.api.routes.runs import _summary

    legacy = {
        "run_id": "legacy_energy",
        "scenario_id": "scenario_base",
        "status": "completed",
        "energy": {
            "grid_import_kwh": 12.5,
            "pv_generation_kwh": 4.0,
            "pv_self_consumption_kwh": 3.0,
        },
        "service": {},
        "grid": {},
        "steps_executed": 24,
        "trajectory_steps": 24,
        "metrics_steps": 24,
    }
    summary = _summary(legacy)
    assert summary["energy_metrics"]["grid_import_kwh"] == 12.5
    assert summary["energy_metrics"]["pv_self_consumption_ratio"] == pytest.approx(0.75)
    assert summary["energy_metrics"]["pv_self_consumption_basis"] == (
        "pv_self_consumption_kwh / pv_generation_kwh"
    )
    assert summary["steps_executed"] == 24


def test_compare_backend_artifacts_uses_normalized_metrics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Comparison accepts energy_metrics artifacts without an energy key."""
    from src.api.routes import runs as runs_routes

    def artifact(run_id: str, cost: float, grid_import: float) -> dict:
        return {
            "run_id": run_id,
            "scenario_id": "scenario_base",
            "status": "completed",
            "energy_metrics": {
                "total_cost": cost,
                "grid_import_kwh": grid_import,
                "pv_generation_kwh": 4.0,
                "pv_self_consumption_kwh": 3.0,
            },
            "service_metrics": {},
            "grid_metrics": {},
            "steps_executed": 24,
            "trajectory_steps": 24,
            "metrics_steps": 24,
        }

    records = {
        "backend_a": artifact("backend_a", 3.75, 12.5),
        "backend_b": artifact("backend_b", 7.50, 25.0),
    }
    monkeypatch.setattr(
        runs_routes, "_find_run", lambda run_id: (records[run_id], None)
    )

    comparison = asyncio.run(runs_routes.compare_runs("backend_a", "backend_b"))

    assert comparison["run_a"]["energy_metrics"]["total_cost"] == 3.75
    assert comparison["run_b"]["energy_metrics"]["total_cost"] == 7.50
    assert comparison["run_a"]["energy_metrics"]["pv_self_consumption_ratio"] == (
        pytest.approx(0.75)
    )
    assert comparison["metrics_comparison"]["energy_metrics"]["grid_import_kwh"] == {
        "run_a": 12.5,
        "run_b": 25.0,
    }


def test_zero_pv_generation_is_an_explicit_no_record() -> None:
    from src.api.routes.runs import _summary

    recorded = {
        "run_id": "zero_pv",
        "scenario_id": "scenario_base",
        "status": "completed",
        "energy_metrics": {"pv_generation_kwh": 0.0, "pv_self_consumption_kwh": 0.0},
        "service_metrics": {},
        "grid_metrics": {},
    }
    energy = _summary(recorded)["energy_metrics"]
    assert energy["pv_self_consumption_ratio"] is None
    assert energy["pv_self_consumption"] is None
    assert energy["pv_self_consumption_basis"] == "not_available_zero_pv_generation"


def test_adapter_resolved_timestep_replaces_null_in_run_and_manifest(
    external_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = ScenarioConfig(
        scenario_id="effective_label",
        name="Effective timestep label",
        description="Pre-adapter null must become the dataset-native 60 minutes",
        buildings=[BuildingConfig(building_id="building_1")],
        timestep_minutes=15,
        effective_timestep_minutes=None,
    )
    _install_fakes(monkeypatch, tmp_path, _HourlyDatasetCoupler)
    run = _drive_run("run_effective_label", scenario, max_steps=1)

    assert run["scenario_config"]["effective_timestep_minutes"] == 60
    result = json.loads((Path(run["result_file"]).read_text()))
    manifest = json.loads((Path(run["output_dir"]) / "manifest.json").read_text())
    assert result["scenario_config"]["effective_timestep_minutes"] == 60
    assert result["scenario_config"]["timestep_minutes"] == 15
    assert manifest["effective_timestep_minutes"] == 60
    assert manifest["timestep_minutes"] == 15
    assert "Timestep: 15 min (effective: 60 min)" in reports._generate_report(run)
    # The label fix is provenance-only; the recorded energy value is unchanged.
    assert run["energy_metrics"]["grid_import_kwh"] == 12.5


def test_unknown_effective_timestep_is_not_replaced_by_configured_value() -> None:
    scenario = _scenario().model_dump(mode="json")
    scenario["timestep_minutes"] = 15
    scenario["effective_timestep_minutes"] = None
    run = {
        "run_id": "unknown_effective",
        "scenario_id": scenario["scenario_id"],
        "controller_type": "rule_based",
        "status": "completed",
        "start_time": datetime.utcnow().isoformat(),
        "scenario_config": scenario,
    }

    report = reports._generate_report(run)

    assert "Timestep: 15 min (effective: unknown)" in report
    assert "effective: 15 min" not in report


def test_cancel_persists_partial_steps(
    external_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_id = "run_cancel"

    class CancellingCoupler(_FakeCoupler):
        def step(self, requested_actions):
            result = super().step(requested_actions)
            if len(self.co_sim_history) == 5:
                simulations._runs[run_id]["cancelled"] = True
            return result

    _install_fakes(monkeypatch, tmp_path, CancellingCoupler)
    run = _drive_run(run_id, _scenario(), max_steps=24)

    assert run["status"] == "cancelled"
    assert run["stage"] == "cancelled"
    assert run["end_time"]
    assert run["current_step"] == 5
    assert run["steps_executed"] == 5
    assert run["trajectory_steps"] == 5
    assert _trajectory_count(run) == 5


def test_failure_persists_partial_steps(
    external_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FailingCoupler(_FakeCoupler):
        def step(self, requested_actions):
            if len(self.co_sim_history) == 3:
                raise RuntimeError("boom at step 3")
            return super().step(requested_actions)

    _install_fakes(monkeypatch, tmp_path, FailingCoupler)
    run = _drive_run("run_failure", _scenario(), max_steps=24)

    assert run["status"] == "failed"
    assert "boom at step 3" in run["error"]
    assert run["steps_executed"] == 3
    assert run["trajectory_steps"] == 3
    assert _trajectory_count(run) == 3


def test_trajectories_readable_from_artifact_and_legacy_paths(
    external_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fakes(monkeypatch, tmp_path, _FakeCoupler)
    run = _drive_run("run_disk_read", _scenario(), max_steps=24)

    # Cross-process read: no live coupler, canonical artifact directory.
    simulations._couplers.pop(run["run_id"], None)
    records = asyncio.run(simulations.get_trajectories(run["run_id"]))
    assert len(records) == 24

    # Pre-fix artifacts under results/<run_id> remain readable.
    monkeypatch.chdir(tmp_path)
    legacy_dir = tmp_path / "results" / "run_legacy"
    legacy_dir.mkdir(parents=True)
    (legacy_dir / "trajectories.jsonl").write_text(
        json.dumps({"timestep": 0}) + "\n" + json.dumps({"timestep": 1}) + "\n"
    )
    legacy = asyncio.run(simulations.get_trajectories("run_legacy"))
    assert [record["timestep"] for record in legacy] == [0, 1]
