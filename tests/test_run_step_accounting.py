"""Regression tests for D2 (one step basis) and D1 (external run artifacts).

D2: a completed run's ``current_step``, recorded trajectory, metrics sample
count and report must all describe the same steps.  Before the fix the API
reported 24/24 while the only artifact on disk was a 10-step validation run
and the manifest had no step metadata at all.

D1: run artifacts must never be written inside the watched checkout.  The
canonical root is overridable and validated to stay outside the project.
"""

from __future__ import annotations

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
            "grid_import_kwh": 0.0,
            "grid_export_kwh": 0.0,
            "peak_demand_kw": 0.0,
            "pv_self_consumption": 0.0,
            "pv_self_consumption_kwh": 0.0,
            "pv_self_consumption_ratio": 0.0,
            "pv_self_consumption_basis": "pv_self_consumption_kwh / pv_generation_kwh",
            "pv_generation_kwh": 0.0,
            "pv_curtailment": 0.0,
            "battery_throughput_kwh": 0.0,
            "carbon_emissions_kg": 0.0,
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
    assert manifest["max_steps"] == 24
    assert manifest["steps_executed"] == 24
    assert manifest["trajectory_steps"] == 24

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
