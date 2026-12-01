"""Controllers and coordination agents must share the dataset-native clock."""

from types import SimpleNamespace

import pytest

from src.controllers import CentralizedController, RuleBasedController
from src.coordination.base import CoordinationMessage, CoordinationPhase
from src.coordination.coordinator import MultiAgentCoordinator
from src.coordination.ev_agent import EVAgent
from src.schemas.scenario import ScenarioConfig


def _scenario() -> ScenarioConfig:
    return ScenarioConfig(
        scenario_id="agent_clock_test",
        name="Agent clock test",
        description="Hourly dataset driving a 15-minute YAML configuration",
        random_seed=42,
        timestep_minutes=15,
        effective_timestep_minutes=60,
        buildings=[
            {
                "building_id": "building_0",
                "building_type": "residential",
                "location": {"lat": 40.0, "lon": -105.0, "timezone": "UTC"},
                "simulation_start": "2023-07-01",
                "simulation_end": "2023-07-08",
                "battery": {
                    "capacity_kwh": 10.0,
                    "power_kw": 1.0,
                    "efficiency_charge": 1.0,
                    "efficiency_discharge": 1.0,
                    "soc_min": 0.1,
                    "soc_max": 0.9,
                    "initial_soc": 0.5,
                },
                "evs": [
                    {
                        "capacity_kwh": 60.0,
                        "max_charge_kw": 11.0,
                        "efficiency": 0.9,
                        "arrival_time": "08:00",
                        "departure_time": "12:00",
                        "target_soc": 0.9,
                        "initial_soc": 0.1,
                    }
                ],
            }
        ],
    )


def _observations():
    return {
        "building_0_net_electricity_consumption": 0.0,
        "building_0_solar_generation": 4.0,
        "building_0_non_shiftable_load": 0.0,
    }


def test_coordinator_passes_effective_hours_per_step():
    coordinator = MultiAgentCoordinator(_scenario())
    captured = {}

    class CaptureAgent:
        def propose(self, context):
            captured.update(context)
            return SimpleNamespace(payload={"proposal": None})

    coordinator.building_agents = {"building_0": CaptureAgent()}
    coordinator.current_timestep = 12
    coordinator._collect_local_proposals()

    assert captured["hours_per_step"] == 1.0
    assert (12 * captured["hours_per_step"]) % 24 == 12.0


def test_coordinator_ev_and_battery_proposals_use_one_hour_steps():
    coordinator = MultiAgentCoordinator(_scenario())
    coordinator.current_observations = _observations()
    coordinator.current_timestep = 12

    proposal = coordinator._collect_local_proposals()["building_0"]

    # 12:00 is the departure boundary, so no charge may be requested. One hour
    # of 1 kW charging moves SOC from 0.5 to 0.6 (not the legacy 0.525).
    assert all(ev.requested_power_kw == 0.0 for ev in proposal.ev_proposals)
    assert proposal.battery_proposal.target_soc == pytest.approx(0.6)


@pytest.mark.parametrize("controller_cls", [RuleBasedController, CentralizedController])
def test_controllers_use_effective_clock_and_energy_duration(controller_cls):
    controller = controller_cls(_scenario())

    connected = controller.get_actions(_observations(), timestep=9)
    ev_actions = [a for a in connected.actions if a.asset_id == "building_0_ev_0"]
    assert len(ev_actions) == 1
    assert ev_actions[0].value_kw > 0.0
    assert controller.battery_soc["building_0_battery"] == pytest.approx(0.6)

    disconnected = controller.get_actions(_observations(), timestep=12)
    assert not [a for a in disconnected.actions if a.asset_id == "building_0_ev_0"]


def test_disconnected_ev_allocation_clears_previous_charge_action():
    ev = EVAgent("building_0_ev_0", _scenario().buildings[0].evs[0])

    connected = ev.propose(
        {"observations": {}, "timestep": 9, "hours_per_step": 1.0}
    ).payload["proposal"]
    ev.receive(
        CoordinationMessage(
            sender="building_0",
            receiver=ev.agent_id,
            phase=CoordinationPhase.FINAL_ALLOCATION,
            payload={"allocation": connected},
        )
    )
    assert len(ev.get_actions()) == 1

    disconnected = ev.propose(
        {"observations": {}, "timestep": 12, "hours_per_step": 1.0}
    ).payload["proposal"]
    assert disconnected.requested_power_kw == 0.0
    ev.receive(
        CoordinationMessage(
            sender="building_0",
            receiver=ev.agent_id,
            phase=CoordinationPhase.FINAL_ALLOCATION,
            payload={"allocation": disconnected},
        )
    )
    assert ev.get_actions() == []
