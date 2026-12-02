"""Regression tests for dataset-native timestep accounting.

The YAML value is only the configured value. Once the adapter resolves an
hourly dataset, all energy, tariff-clock, and settlement bookkeeping must use
``effective_timestep_minutes`` rather than the stale configured quarter hour.
"""

import json
from types import SimpleNamespace

import pandas as pd
import pytest

from src.evaluation.fairness import FairnessAnalyzer, compute_per_member_metrics
from src.evaluation.metrics import compute_energy_metrics, compute_service_metrics
from src.schemas.action import (
    Action,
    ActionType,
    AppliedActions,
    LimitedActions,
    RequestedActions,
    SimulationStepResult,
)
from src.schemas.scenario import (
    BatteryConfig,
    BuildingConfig,
    EnergySharingConfig,
    FlexibleLoadConfig,
    ScenarioConfig,
    TariffConfig,
)
from src.simulation.coupling import SimulationCoupler
from src.simulation.market import BuildingEnergyState, UniformPriceClearing
from src.simulation.pandapower_adapter import PandapowerAdapter
from src.simulation.settlement import SettlementEngine
from experiments.run_experiment import ExperimentRunner
from src.schemas.report import ExperimentResult


def _tariff() -> TariffConfig:
    return TariffConfig(
        import_prices={"off_peak": 0.10, "mid_peak": 0.20, "on_peak": 0.30},
        export_prices={"off_peak": 0.01, "mid_peak": 0.02, "on_peak": 0.03},
    )


def _scenario(*, with_sharing: bool = False) -> ScenarioConfig:
    return ScenarioConfig(
        scenario_id="native_hour_accounting",
        name="Native-hour accounting regression",
        description="Configured quarter hour, effective dataset-native hour.",
        timestep_minutes=15,
        effective_timestep_minutes=60,
        energy_sharing=(
            EnergySharingConfig(
                enabled=True,
                market_type="uniform_price",
                settlement_interval="15min",
            )
            if with_sharing
            else None
        ),
        buildings=[
            BuildingConfig(
                building_id="building_0",
                tariff=_tariff(),
                battery=BatteryConfig(capacity_kwh=10.0, power_kw=5.0),
                flexible_loads=[
                    FlexibleLoadConfig(
                        power_kw=1.0,
                        energy_kwh=1.0,
                        earliest_start="00:00",
                        latest_end="23:00",
                        duration_hours=1.0,
                    )
                ],
            ),
            BuildingConfig(building_id="building_1", tariff=_tariff()),
        ],
    )


def _step(timestep: int = 12) -> SimulationStepResult:
    actions = [
        Action(
            asset_id="building_0_battery",
            action_type=ActionType.BATTERY_CHARGE,
            value_kw=1.0,
            timestep=timestep,
        ),
        Action(
            asset_id="building_0_flex_0",
            action_type=ActionType.FLEXIBLE_LOAD,
            value_kw=1.0,
            timestep=timestep,
        ),
    ]
    return SimulationStepResult(
        timestep=timestep,
        requested_actions=RequestedActions(timestep=timestep, actions=actions),
        limited_actions=LimitedActions(timestep=timestep, actions=actions),
        applied_actions=AppliedActions(timestep=timestep, actions=actions),
        observations={
            "building_0_net_electricity_consumption": 1.0,
            "building_0_solar_generation": 1.0,
            "building_0_indoor_dry_bulb_temperature": 26.0,
            "building_1_net_electricity_consumption": 0.0,
            "building_1_solar_generation": 0.0,
        },
    )


def test_energy_and_service_metrics_use_effective_native_hour():
    scenario = _scenario()
    history = [_step()]

    energy = compute_energy_metrics(history, scenario.model_dump())
    service = compute_service_metrics(history, scenario.model_dump())

    # Noon is on-peak. One kW for the dataset-native hour is one kWh, and the
    # battery action is on exactly the same energy basis as grid and PV energy.
    assert energy.total_cost == pytest.approx(0.30)
    assert energy.grid_import_kwh == pytest.approx(1.0)
    assert energy.pv_generation_kwh == pytest.approx(1.0)
    assert energy.battery_throughput_kwh == pytest.approx(1.0)
    assert service.comfort_violation_degree_hours == pytest.approx(1.0)
    assert service.flexible_load_completion_rate == pytest.approx(1.0)


def test_fairness_and_per_member_metrics_use_effective_native_hour():
    scenario = _scenario()
    history = [_step()]

    fairness = FairnessAnalyzer(scenario).analyze(history)
    member = compute_per_member_metrics(history, scenario)[0]

    assert fairness.per_member_costs["building_0"] == pytest.approx(0.30)
    assert member.total_cost == pytest.approx(0.30)
    assert member.grid_import_kwh == pytest.approx(1.0)
    assert member.battery_cycles == pytest.approx(0.05)
    assert member.comfort_violations_hours == pytest.approx(1.0)


def test_market_and_settlement_use_effective_energy_and_tariff_clock():
    scenario = _scenario(with_sharing=True)
    sharing = scenario.energy_sharing
    engine = SettlementEngine(scenario, sharing)
    market = UniformPriceClearing(scenario, sharing)
    states = {
        "building_0": BuildingEnergyState(
            building_id="building_0",
            net_demand_kw=1.0,
            pv_generation_kw=0.0,
            battery_power_kw=0.0,
            battery_soc=0.5,
            max_import_kw=10.0,
            max_export_kw=10.0,
            tariff_config=_tariff(),
        ),
        "building_1": BuildingEnergyState(
            building_id="building_1",
            net_demand_kw=-1.0,
            pv_generation_kw=1.0,
            battery_power_kw=0.0,
            battery_soc=0.5,
            max_import_kw=10.0,
            max_export_kw=10.0,
            tariff_config=_tariff(),
        ),
    }

    assert engine._timestep_to_period(12) == "on_peak"
    assert market._timestep_to_period(12) == "on_peak"

    cleared = engine.process_timestep(
        12,
        states,
        grid_imports={"building_0": 1.0, "building_1": 0.0},
        grid_exports={"building_0": 0.0, "building_1": 1.0},
    )
    settled = engine.building_settlements

    assert cleared.total_volume_kwh == pytest.approx(1.0)
    assert settled["building_0"].baseline_grid_import_kwh == pytest.approx(1.0)
    assert settled["building_1"].baseline_grid_export_kwh == pytest.approx(1.0)
    assert settled["building_0"].baseline_grid_import_cost == pytest.approx(0.30)
    assert settled["building_1"].baseline_grid_export_revenue == pytest.approx(0.03)

    final = engine.finalize()
    assert final.metadata["timestep_minutes"] == 15
    assert final.metadata["effective_timestep_minutes"] == 60


def test_coupling_energy_summary_uses_effective_native_hour():
    scenario = _scenario()
    coupler = SimulationCoupler.__new__(SimulationCoupler)
    coupler.scenario_config = scenario
    coupler.co_sim_history = [
        SimpleNamespace(
            citylearn_result=SimpleNamespace(
                grid_diagnostics={},
                observations={
                    "building_0_net_electricity_consumption": 1.0,
                    "building_0_solar_generation": 0.0,
                    "building_1_net_electricity_consumption": 0.0,
                    "building_1_solar_generation": 0.0,
                },
            )
        )
    ]

    summary = coupler.compute_energy_summary()

    assert summary["grid_import_kwh"] == pytest.approx(1.0)


def test_grid_losses_use_supplied_effective_hour():
    adapter = SimpleNamespace(
        convergence_history=[True, True],
        loss_history=[2.0, 2.0],
        voltage_history=[{"bus": 1.0}],
        loading_history=[{"lines": {"line": 0.1}, "trafos": {"trafo": 0.2}}],
        # The cumulative KPI must use per-step history, not the final-step rate.
        calculate_losses=lambda: {"total_active_loss_kw": 100.0},
    )

    kpis = PandapowerAdapter.get_enhanced_kpis(adapter, timestep_hours=1.0)

    assert kpis["total_active_loss_kwh"] == pytest.approx(4.0)


def test_losses_use_solved_pandapower_results_not_loading_estimate():
    net = SimpleNamespace(
        converged=True,
        res_line=pd.DataFrame(
            {"pl_mw": [0.001, 0.002], "ql_mvar": [0.003, 0.004]},
            index=[4, 9],
        ),
        res_trafo=pd.DataFrame({"pl_mw": [0.005], "ql_mvar": [0.006]}, index=[2]),
    )

    losses = PandapowerAdapter.calculate_losses(SimpleNamespace(net=net))

    assert losses["line_losses_kw"] == {4: 1.0, 9: 2.0}
    assert losses["trafo_losses_kw"] == {2: 5.0}
    assert losses["total_active_loss_kw"] == pytest.approx(8.0)
    assert losses["total_reactive_loss_kvar"] == pytest.approx(13.0)


def test_losses_skip_non_finite_values_and_allow_empty_transformers():
    net = SimpleNamespace(
        converged=True,
        res_line=pd.DataFrame(
            {"pl_mw": [float("nan"), 0.002, float("inf")], "ql_mvar": [0.0] * 3}
        ),
        # Empty and lacking pl_mw/ql_mvar columns must be valid on any supported
        # pandapower version.
        res_trafo=pd.DataFrame(),
    )

    losses = PandapowerAdapter.calculate_losses(SimpleNamespace(net=net))

    assert losses["line_losses_kw"] == {1: 2.0}
    assert losses["trafo_losses_kw"] == {}
    assert losses["total_active_loss_kw"] == pytest.approx(2.0)
    assert losses["total_reactive_loss_kvar"] == pytest.approx(0.0)


def test_manifest_records_configured_and_effective_steps(tmp_path):
    scenario = _scenario()
    runner = ExperimentRunner.__new__(ExperimentRunner)
    runner.scenario_config = scenario
    runner.run_dir = tmp_path
    runner.history = []
    runner.pricing_regime = None
    runner.controller = None
    reward = SimpleNamespace(version=2)
    env = SimpleNamespace(
        reward_function=reward,
        get_metadata=lambda: {
            "physics_version": 2,
            "baseline_version": 2,
            "random_stream_version": 2,
            "community_market": {"settlement_version": 2},
            "reward_function": "test_reward",
            "buildings": [],
            "temporal_reproducibility": {},
        },
    )
    runner.coupler = SimpleNamespace(citylearn=SimpleNamespace(env=env))
    result = ExperimentResult(
        run_id="native_hour_test",
        scenario_id=scenario.scenario_id,
        controller_type="rule_based",
    )

    runner._write_manifest(
        result,
        provenance={
            "scenario_config_sha256": "a" * 64,
            "git_commit": "b" * 40,
            "git_dirty": False,
        },
    )

    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["timestep_minutes"] == 15
    assert manifest["effective_timestep_minutes"] == 60
