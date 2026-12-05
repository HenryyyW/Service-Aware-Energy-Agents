"""PV self-consumption formula, provenance, and no-generation behavior."""

from types import SimpleNamespace

import pytest

from backend.app.routers.reports import _format_pv_self_consumption
from src.api.routes.runs import _summary
from src.evaluation.pv import (
    PV_SELF_CONSUMPTION_FORMULA,
    PV_SELF_CONSUMPTION_NO_GENERATION,
    pv_self_consumption_ratio,
)
from src.schemas.scenario import BuildingConfig, ScenarioConfig
from src.simulation.coupling import SimulationCoupler


def test_d8_artifact_uses_conventional_self_consumed_over_generated():
    consumed = 14.023316591978073
    generated = 14.624833315610886

    ratio, basis = pv_self_consumption_ratio(consumed, generated)
    summary = _summary(
        {
            "run_id": "d8-run",
            "scenario_id": "scenario_base",
            "energy": {
                "pv_self_consumption_kwh": consumed,
                "pv_generation_kwh": generated,
            },
        }
    )

    assert ratio == pytest.approx(consumed / generated)
    assert ratio == pytest.approx(0.958870, abs=1e-6)
    assert basis == PV_SELF_CONSUMPTION_FORMULA
    metrics = summary["energy_metrics"]
    assert metrics["pv_self_consumption_kwh"] == consumed
    assert metrics["pv_generation_kwh"] == generated
    assert metrics["pv_self_consumption_ratio"] == ratio
    assert metrics["pv_self_consumption"] == ratio  # legacy ratio alias
    assert metrics["pv_self_consumption_basis"] == basis


def test_zero_generation_is_explicitly_unavailable_never_a_percentage():
    ratio, basis = pv_self_consumption_ratio(0.0, 0.0)
    summary = _summary(
        {
            "run_id": "zero-pv",
            "scenario_id": "scenario_base",
            "energy": {
                "pv_self_consumption_kwh": 0.0,
                "pv_generation_kwh": 0.0,
                "pv_curtailment_kwh": 0.0,
            },
        }
    )
    metrics = summary["energy_metrics"]

    assert ratio is None
    assert basis == PV_SELF_CONSUMPTION_NO_GENERATION
    assert metrics["pv_self_consumption_ratio"] is None
    assert metrics["pv_self_consumption"] is None
    assert metrics["pv_self_consumption"] != 1.0
    assert metrics["pv_self_consumption_basis"] == basis
    assert _format_pv_self_consumption(metrics) == "N/A (zero PV generation)"


def _coupler_with_observations(observations):
    coupler = SimulationCoupler.__new__(SimulationCoupler)
    coupler.scenario_config = ScenarioConfig(
        scenario_id="pv-test",
        name="PV test",
        description="PV ratio fixture",
        timestep_minutes=15,
        effective_timestep_minutes=60,
        buildings=[BuildingConfig(building_id="building_0")],
    )
    coupler.co_sim_history = [
        SimpleNamespace(
            citylearn_result=SimpleNamespace(
                grid_diagnostics={}, observations=observations
            )
        )
    ]
    return coupler


def test_coupler_stores_numerator_ratio_and_basis():
    summary = _coupler_with_observations(
        {
            "building_0_net_electricity_consumption": -1.0,
            "building_0_solar_generation": 2.0,
        }
    ).compute_energy_summary()

    assert summary["pv_self_consumption_kwh"] == pytest.approx(1.0)
    assert summary["pv_generation_kwh"] == pytest.approx(2.0)
    assert summary["pv_self_consumption_ratio"] == pytest.approx(0.5)
    assert summary["pv_self_consumption"] == pytest.approx(0.5)
    assert summary["pv_self_consumption_basis"] == PV_SELF_CONSUMPTION_FORMULA


def test_coupler_zero_generation_has_no_ratio_record():
    summary = _coupler_with_observations(
        {
            "building_0_net_electricity_consumption": 1.0,
            "building_0_solar_generation": 0.0,
        }
    ).compute_energy_summary()

    assert summary["pv_self_consumption_kwh"] == 0.0
    assert summary["pv_generation_kwh"] == 0.0
    assert summary["pv_self_consumption_ratio"] is None
    assert summary["pv_self_consumption"] is None
    assert summary["pv_self_consumption_basis"] == PV_SELF_CONSUMPTION_NO_GENERATION
