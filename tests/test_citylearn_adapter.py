"""Tests for CityLearn adapter - comprehensive regression tests for step convention."""

import pytest
import os
import tempfile
import shutil
import json
from types import SimpleNamespace

import pandas as pd
import numpy as np

from src.schemas.scenario import (
    ScenarioConfig,
    BuildingConfig,
    BuildingType,
    PVConfig,
    BatteryConfig,
    EVConfig,
    FlexibleLoadConfig,
    TariffConfig,
    PandapowerConfig,
    GridBusMapping,
)
from src.simulation.citylearn_adapter import CityLearnAdapter, create_citylearn_adapter


@pytest.fixture
def minimal_scenario():
    """Create a minimal scenario for testing that matches the basic dataset."""
    return ScenarioConfig(
        scenario_id="test_scenario",
        name="Test Scenario",
        description="Minimal test scenario",
        random_seed=42,
        timestep_minutes=60,  # Hourly to match dataset
        buildings=[
            BuildingConfig(
                building_id="test_building_0",
                building_type=BuildingType.RESIDENTIAL,
                location={"lat": 40.0, "lon": -105.0, "timezone": "UTC"},
                simulation_start="2023-01-01",
                simulation_end="2023-01-08",  # 1 week
            ),
            BuildingConfig(
                building_id="test_building_1",
                building_type=BuildingType.RESIDENTIAL,
                location={"lat": 40.0, "lon": -105.0, "timezone": "UTC"},
                simulation_start="2023-01-01",
                simulation_end="2023-01-08",
            ),
            BuildingConfig(
                building_id="test_building_2",
                building_type=BuildingType.RESIDENTIAL,
                location={"lat": 40.0, "lon": -105.0, "timezone": "UTC"},
                simulation_start="2023-01-01",
                simulation_end="2023-01-08",
            ),
        ],
        pandapower=PandapowerConfig(
            network_type="ieee_34",
            bus_mappings=[
                GridBusMapping(building_id="test_building_0", bus_idx=1),
                GridBusMapping(building_id="test_building_1", bus_idx=2),
                GridBusMapping(building_id="test_building_2", bus_idx=3),
            ],
        ),
    )


@pytest.fixture
def temp_data_dir():
    """Create a temporary data directory."""
    tmpdir = tempfile.mkdtemp()
    yield tmpdir
    shutil.rmtree(tmpdir)


@pytest.fixture
def predictable_run_id(monkeypatch):
    """Set a predictable SAEA_RUN_ID for tests."""
    run_id = "test_run_predictable"
    monkeypatch.setenv("SAEA_RUN_ID", run_id)
    return run_id


# ============================================================================
# Basic functionality tests (original tests)
# ============================================================================


def test_citylearn_adapter_creation(
    minimal_scenario, temp_data_dir, predictable_run_id
):
    """Test CityLearn adapter can be created."""
    adapter = create_citylearn_adapter(minimal_scenario, data_dir=temp_data_dir)
    assert adapter is not None
    assert adapter.scenario_config == minimal_scenario
    assert "test_building_0" in adapter.building_ids
    adapter.close()


def test_citylearn_adapter_reset(minimal_scenario, temp_data_dir, predictable_run_id):
    """Test CityLearn adapter reset."""
    adapter = create_citylearn_adapter(minimal_scenario, data_dir=temp_data_dir)
    observations = adapter.reset(random_seed=42)
    assert observations is not None
    assert isinstance(observations, dict)
    # Check for at least one flattened observation key (e.g., building_0_month)
    assert any(key.startswith("test_building_0_") for key in observations.keys())
    adapter.close()


def test_citylearn_adapter_step(minimal_scenario, temp_data_dir, predictable_run_id):
    """Test CityLearn adapter step with electrical_storage action."""
    adapter = create_citylearn_adapter(minimal_scenario, data_dir=temp_data_dir)
    adapter.reset(random_seed=42)

    # Create requested actions for electrical_storage (all buildings have this)
    from src.schemas.action import RequestedActions, Action, ActionType

    requested = RequestedActions(
        timestep=0,
        actions=[
            Action(
                asset_id="test_building_0_electrical_storage",
                action_type=ActionType.BATTERY_CHARGE,
                value_kw=2.0,
                timestep=0,
            ),
            Action(
                asset_id="test_building_1_electrical_storage",
                action_type=ActionType.BATTERY_CHARGE,
                value_kw=1.0,
                timestep=0,
            ),
            Action(
                asset_id="test_building_2_electrical_storage",
                action_type=ActionType.BATTERY_CHARGE,
                value_kw=0.5,
                timestep=0,
            ),
        ],
    )

    observations, step_result = adapter.step(requested)
    assert observations is not None
    assert step_result is not None
    assert step_result.timestep == 0
    assert isinstance(step_result.rewards, dict)
    assert "test_building_0" in step_result.rewards
    adapter.close()


def test_citylearn_dummy_data_generation(
    minimal_scenario, temp_data_dir, predictable_run_id
):
    """Test that dataset files are copied to schema directory."""
    adapter = create_citylearn_adapter(minimal_scenario, data_dir=temp_data_dir)

    # Check that schema directory was created with copied files
    schema_dir = os.path.join(temp_data_dir, "schemas", "test_run_predictable")
    assert os.path.exists(schema_dir)
    assert os.path.exists(os.path.join(schema_dir, "schema.json"))
    assert os.path.exists(os.path.join(schema_dir, "weather.csv"))
    # Building energy files should be copied
    for bid in adapter.building_ids:
        energy_file = f"{bid}.csv"
        assert os.path.exists(
            os.path.join(schema_dir, energy_file)
        ), f"Missing {energy_file}"

    adapter.close()


# ============================================================================
# REGRESSION TESTS: Step Convention Protection
# ============================================================================


class TestStepConventionRegression:
    """Regression tests to protect the time step convention.

    These tests ensure:
    1. All schema time step values are integers (not floats)
    2. CSV data length matches episode_time_steps exactly
    3. Both int (3600) and float (3600.0) seconds_per_time_step work correctly
    4. No non-integer slice indexing errors occur
    5. Sub-hourly control steps retain legacy compression, not resampling
    """

    @staticmethod
    def _assert_compress_semantics(adapter, schema, seconds_per_timestep):
        """Assert the legacy one-row-per-step clock and energy scaling contract."""
        seconds = int(seconds_per_timestep)
        assert schema["time_step_ratio_mode"] == "compress"
        assert schema["episode_time_steps"] == 7 * (24 * 3600 // seconds) + 1
        assert adapter.env.seconds_per_time_step == seconds
        assert adapter.env.time_step_ratio == pytest.approx(seconds / 3600.0)
        if seconds != 3600:
            temporal = adapter.env.get_metadata().get("temporal_reproducibility")
            if temporal is not None:  # CityLearn 3.8+ exposes this metadata.
                assert temporal["time_step_ratio_mode"] == "compress"
                assert temporal["resampling"] == "none_runtime_energy_scaling_only"
                assert temporal["control_seconds_per_time_step"] == seconds
                assert set(temporal["inferred_dataset_seconds_by_member"].values()) == {
                    3600.0
                }

    @pytest.mark.parametrize(
        "seconds_per_timestep", [3600, 3600.0, 1800, 1800.0, 900, 900.0]
    )
    def test_schema_time_steps_are_integers(
        self, seconds_per_timestep, minimal_scenario, temp_data_dir, predictable_run_id
    ):
        """Test that all schema time step fields are integers regardless of input type.

        This is a REGRESSION TEST for the TypeError: slice indices must be integers
        that occurred when seconds_per_time_step was a float (e.g., 3600.0).
        """
        # Create a mock dataset schema with the given seconds_per_timestep
        # We'll monkey-patch the dataset loading to inject our test value
        from citylearn.data import DataSet

        original_get_schema = DataSet.get_schema

        def mock_get_schema(self, name):
            schema = original_get_schema(self, name)
            schema["seconds_per_time_step"] = seconds_per_timestep
            return schema

        DataSet.get_schema = mock_get_schema
        try:
            adapter = create_citylearn_adapter(minimal_scenario, data_dir=temp_data_dir)

            # Load the generated schema and verify all time step fields are integers
            schema_dir = os.path.join(temp_data_dir, "schemas", "test_run_predictable")
            schema_path = os.path.join(schema_dir, "schema.json")

            with open(schema_path, "r") as f:
                schema = json.load(f)

            self._assert_compress_semantics(adapter, schema, seconds_per_timestep)

            # These fields MUST be integers (not floats)
            time_step_fields = [
                "simulation_start_time_step",
                "simulation_end_time_step",
                "episode_time_steps",
                "seconds_per_time_step",
            ]

            for field in time_step_fields:
                assert field in schema, f"Missing field: {field}"
                value = schema[field]
                assert isinstance(
                    value, int
                ), f"Field {field} = {value} is {type(value).__name__}, expected int"
                assert value == int(
                    value
                ), f"Field {field} = {value} is not a whole number"

            # Verify the +1 safety margin convention
            assert (
                schema["simulation_end_time_step"] == schema["episode_time_steps"] - 1
            )
            assert schema["simulation_start_time_step"] == 0

            adapter.close()
        finally:
            DataSet.get_schema = original_get_schema

    @pytest.mark.parametrize("seconds_per_timestep", [3600, 3600.0, 1800, 1800.0])
    def test_csv_length_matches_episode_time_steps(
        self, seconds_per_timestep, minimal_scenario, temp_data_dir, predictable_run_id
    ):
        """Test that dummy energy CSV files have exactly episode_time_steps rows.

        This is a REGRESSION TEST for the ValueError: operands could not be broadcast
        together with shapes (168,) (169,) that occurred when CSV had 168 rows
        but CityLearn expected 169 (episode_time_steps).
        """
        from citylearn.data import DataSet

        original_get_schema = DataSet.get_schema

        def mock_get_schema(self, name):
            schema = original_get_schema(self, name)
            schema["seconds_per_time_step"] = seconds_per_timestep
            return schema

        DataSet.get_schema = mock_get_schema
        try:
            adapter = create_citylearn_adapter(minimal_scenario, data_dir=temp_data_dir)

            # Load the generated schema
            schema_dir = os.path.join(temp_data_dir, "schemas", "test_run_predictable")
            schema_path = os.path.join(schema_dir, "schema.json")

            with open(schema_path, "r") as f:
                schema = json.load(f)

            self._assert_compress_semantics(adapter, schema, seconds_per_timestep)
            expected_rows = schema["episode_time_steps"]

            # Check each building's energy CSV
            for bid in adapter.building_ids:
                energy_file = os.path.join(schema_dir, f"{bid}.csv")
                assert os.path.exists(energy_file), f"Missing energy file for {bid}"

                df = pd.read_csv(energy_file)
                actual_rows = len(df)

                assert actual_rows == expected_rows, (
                    f"CSV row count mismatch for {bid}: "
                    f"got {actual_rows}, expected {expected_rows} (episode_time_steps)"
                )

            adapter.close()
        finally:
            DataSet.get_schema = original_get_schema

    @pytest.mark.parametrize("seconds_per_timestep", [3600, 3600.0, 1800, 1800.0])
    def test_no_float_slice_indexing_error(
        self, seconds_per_timestep, minimal_scenario, temp_data_dir, predictable_run_id
    ):
        """Test that no TypeError occurs from float slice indices.

        This directly tests the original failure: TypeError: slice indices must be integers
        """
        from citylearn.data import DataSet

        original_get_schema = DataSet.get_schema

        def mock_get_schema(self, name):
            schema = original_get_schema(self, name)
            schema["seconds_per_time_step"] = seconds_per_timestep
            return schema

        DataSet.get_schema = mock_get_schema
        try:
            # This should not raise TypeError about slice indices
            adapter = create_citylearn_adapter(minimal_scenario, data_dir=temp_data_dir)
            observations = adapter.reset(random_seed=42)
            assert observations is not None
            schema_dir = os.path.join(temp_data_dir, "schemas", "test_run_predictable")
            with open(os.path.join(schema_dir, "schema.json"), encoding="utf-8") as f:
                schema = json.load(f)
            self._assert_compress_semantics(adapter, schema, seconds_per_timestep)
            initial_hour = int(observations["test_building_0_hour"])

            # Do a few steps to ensure no slicing errors during simulation
            from src.schemas.action import RequestedActions, Action, ActionType

            for step in range(3):
                requested = RequestedActions(
                    timestep=step,
                    actions=[
                        Action(
                            asset_id="test_building_0_electrical_storage",
                            action_type=ActionType.BATTERY_CHARGE,
                            value_kw=1.0,
                            timestep=step,
                        ),
                        Action(
                            asset_id="test_building_1_electrical_storage",
                            action_type=ActionType.BATTERY_CHARGE,
                            value_kw=1.0,
                            timestep=step,
                        ),
                        Action(
                            asset_id="test_building_2_electrical_storage",
                            action_type=ActionType.BATTERY_CHARGE,
                            value_kw=1.0,
                            timestep=step,
                        ),
                    ],
                )
                observations, step_result = adapter.step(requested)
                assert step_result is not None
                assert step_result.timestep == step
                # Compression advances one dataset row per control step. It must
                # not interpolate/resample the hourly calendar into substeps.
                assert int(observations["test_building_0_hour"]) == (
                    (initial_hour - 1 + step + 1) % 24 + 1
                )

            adapter.close()
        finally:
            DataSet.get_schema = original_get_schema

    def test_episode_time_steps_calculation_consistency(
        self, minimal_scenario, temp_data_dir, predictable_run_id
    ):
        """Test that episode_time_steps is calculated consistently across schema and CSV.

        Verifies: episode_time_steps = 7 * timesteps_per_day + 1
        Where timesteps_per_day = 24 * 60 / (seconds_per_time_step / 60)
        """
        from citylearn.data import DataSet

        original_get_schema = DataSet.get_schema

        # Test with hourly data (3600 seconds)
        def mock_get_schema(self, name):
            schema = original_get_schema(self, name)
            schema["seconds_per_time_step"] = 3600  # 1 hour
            return schema

        DataSet.get_schema = mock_get_schema
        try:
            adapter = create_citylearn_adapter(minimal_scenario, data_dir=temp_data_dir)

            schema_dir = os.path.join(temp_data_dir, "schemas", "test_run_predictable")
            schema_path = os.path.join(schema_dir, "schema.json")

            with open(schema_path, "r") as f:
                schema = json.load(f)

            # For hourly data: 24 steps/day * 7 days + 1 = 169
            dataset_timestep_minutes = schema["seconds_per_time_step"] // 60
            timesteps_per_day = 24 * 60 // dataset_timestep_minutes
            expected_episode_steps = 7 * timesteps_per_day + 1

            assert schema["episode_time_steps"] == expected_episode_steps
            assert schema["simulation_end_time_step"] == expected_episode_steps - 1

            # Verify CSV matches
            for bid in adapter.building_ids:
                df = pd.read_csv(os.path.join(schema_dir, f"{bid}.csv"))
                assert len(df) == expected_episode_steps

            adapter.close()
        finally:
            DataSet.get_schema = original_get_schema

    def test_dataset_seconds_per_step_stored_as_int(
        self, minimal_scenario, temp_data_dir, predictable_run_id
    ):
        """Test that adapter stores dataset_seconds_per_step as integer."""
        from citylearn.data import DataSet

        original_get_schema = DataSet.get_schema

        def mock_get_schema(self, name):
            schema = original_get_schema(self, name)
            schema["seconds_per_time_step"] = 3600.0  # float input
            return schema

        DataSet.get_schema = mock_get_schema
        try:
            adapter = create_citylearn_adapter(minimal_scenario, data_dir=temp_data_dir)

            # The adapter should store it as int
            assert isinstance(adapter.dataset_seconds_per_step, int)
            assert adapter.dataset_seconds_per_step == 3600

            adapter.close()
        finally:
            DataSet.get_schema = original_get_schema


class TestMultiStepSimulation:
    """Test multi-step simulation to catch off-by-one errors."""

    def test_full_episode_simulation(
        self, minimal_scenario, temp_data_dir, predictable_run_id
    ):
        """Run a full episode simulation to verify no off-by-one errors."""
        adapter = create_citylearn_adapter(minimal_scenario, data_dir=temp_data_dir)
        observations = adapter.reset(random_seed=42)

        from src.schemas.action import RequestedActions, Action, ActionType

        # Run until termination
        max_steps = 200  # Safety limit
        for step in range(max_steps):
            requested = RequestedActions(
                timestep=step,
                actions=[
                    Action(
                        asset_id="test_building_0_electrical_storage",
                        action_type=ActionType.BATTERY_CHARGE,
                        value_kw=1.0,
                        timestep=step,
                    ),
                    Action(
                        asset_id="test_building_1_electrical_storage",
                        action_type=ActionType.BATTERY_CHARGE,
                        value_kw=1.0,
                        timestep=step,
                    ),
                    Action(
                        asset_id="test_building_2_electrical_storage",
                        action_type=ActionType.BATTERY_CHARGE,
                        value_kw=1.0,
                        timestep=step,
                    ),
                ],
            )
            previous_observations = observations
            observations, step_result = adapter.step(requested)

            if step_result.terminated or step_result.truncated:
                # Episode ended correctly. Legacy CityLearn repeats the last
                # complete agent-facing observation at the terminal transition.
                assert step_result.timestep == step
                assert observations == previous_observations
                break
        else:
            pytest.fail(f"Episode did not terminate within {max_steps} steps")

        # 3.8.1 reports a time-limit truncation; 3.0.2 reports termination.
        # Both releases must preserve the distinction rather than setting both.
        assert step_result.terminated != step_result.truncated
        adapter.close()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


def test_saea_run_id_reads_back_its_own_schema_dir(
    minimal_scenario, temp_data_dir, monkeypatch
):
    """A SAEA_RUN_ID run must read the schema files it wrote, not the bare scenario dir.

    Regression: root_directory pointed at data/schemas/<scenario_id> while the
    files were written to data/schemas/<SAEA_RUN_ID>, so every run that set a
    run id (RL training, benchmark workers) hit FileNotFoundError on a fresh
    checkout.
    """
    import json
    import os

    run_id = "regression_run_id_check"
    monkeypatch.setenv("SAEA_RUN_ID", run_id)
    adapter = create_citylearn_adapter(minimal_scenario, data_dir=temp_data_dir)
    try:
        run_dir = os.path.join(temp_data_dir, "schemas", run_id)
        with open(os.path.join(run_dir, "schema.json"), encoding="utf-8") as handle:
            saved = json.load(handle)
        from pathlib import Path as _Path

        assert _Path(saved["root_directory"]).resolve() == _Path(run_dir).resolve()
        # At least one building energy file lives in the exact directory the
        # schema points at.
        energy_files = [
            name
            for name in os.listdir(run_dir)
            if name.endswith(".csv") and "building" in name
        ]
        assert energy_files, f"no building energy files in {run_dir}"
    finally:
        adapter.close()


def test_synthesized_chargers_reference_registered_ev_definitions(
    temp_data_dir, predictable_run_id
):
    """Every synthesized charger schedule must name an EV in electric_vehicles_def.

    Regression: schedules spelled a fixed ``Electric_Vehicle_scenario`` that had
    no definition, so CityLearn never plugged an EV and ev_completion_rate was
    0.000 in all 125 paper-matrix runs.
    """
    scenario = ScenarioConfig(
        scenario_id="ev_definition_check",
        name="EV definition check",
        description="Two buildings, one synthesized EV each",
        random_seed=42,
        timestep_minutes=60,
        buildings=[
            BuildingConfig(
                building_id=f"test_building_{i}",
                building_type=BuildingType.RESIDENTIAL,
                simulation_start="2023-01-01",
                simulation_end="2023-01-08",
                evs=[
                    EVConfig(
                        capacity_kwh=40.0,
                        max_charge_kw=7.0,
                        arrival_time="18:00",
                        departure_time="07:00",
                        initial_soc=0.3,
                        target_soc=0.8,
                    )
                ],
            )
            for i in range(2)
        ],
    )
    adapter = create_citylearn_adapter(scenario, data_dir=temp_data_dir)
    try:
        schema_dir = os.path.join(temp_data_dir, "schemas", "test_run_predictable")
        with open(os.path.join(schema_dir, "schema.json"), encoding="utf-8") as handle:
            schema = json.load(handle)

        charger_ids = [
            charger_id
            for building in schema["buildings"].values()
            for charger_id in (building.get("chargers") or {})
        ]
        assert set(charger_ids) == {
            "test_building_0_charger_0",
            "test_building_1_charger_0",
        }
        assert len(charger_ids) == len(set(charger_ids))

        # The schema-global IDs must reach CityLearn's expanded observation and
        # action names; stable SAEA aliases are checked separately below.
        raw_action_names = {
            name for names in adapter.env.action_names for name in names
        }
        raw_observation_names = {
            name for names in adapter.env.observation_names for name in names
        }
        for charger_id in charger_ids:
            assert f"electric_vehicle_storage_{charger_id}" in raw_action_names
            assert any(
                f"at_charger_{charger_id}_" in name for name in raw_observation_names
            )
            owner = charger_id.rsplit("_charger_", 1)[0]
            assert (
                adapter.device_metadata[owner]["chargers"][0]["charger_id"]
                == charger_id
            )

        ev_defs = schema.get("electric_vehicles_def") or {}
        labels = []
        for building in schema["buildings"].values():
            for charger in (building.get("chargers") or {}).values():
                schedule = pd.read_csv(
                    os.path.join(schema_dir, charger["charger_simulation"])
                )
                ids = {
                    value
                    for value in schedule["electric_vehicle_id"].dropna().unique()
                    if str(value).strip()
                }
                assert ids, f"charger {charger['charger_simulation']} names no EV"
                labels.extend(ids)

        assert labels, "no synthesized chargers in schema"
        for label in labels:
            assert (
                label in ev_defs
            ), f"{label} scheduled but not defined in electric_vehicles_def"
        assert len(labels) == len(
            set(labels)
        ), f"EV labels reused across chargers: {labels}"

        # Controller-facing IDs remain positional and building-scoped even
        # though CityLearn's raw action prefix now contains the global ID.
        from src.schemas.action import Action, ActionType, RequestedActions

        requested = RequestedActions(
            timestep=0,
            actions=[
                Action(
                    asset_id="test_building_0_ev_0",
                    action_type=ActionType.EV_CHARGE,
                    value_kw=3.5,
                    timestep=0,
                ),
                Action(
                    asset_id="test_building_1_ev_0",
                    action_type=ActionType.EV_CHARGE,
                    value_kw=7.0,
                    timestep=0,
                ),
            ],
        )
        normalized = adapter._actions_to_citylearn(requested)
        for building_index, expected in enumerate((0.5, 1.0)):
            bid = f"test_building_{building_index}"
            ev_index = adapter.building_actions[bid].index(
                ("electric_vehicle_storage", 0)
            )
            assert normalized[building_index][ev_index] == pytest.approx(expected)
    finally:
        adapter.close()


def test_legacy_ev_drift_uses_shared_seed_and_previous_soc():
    class Battery:
        def __init__(self, soc):
            self.soc = np.asarray(soc, dtype=float)
            self.forced = []

        def force_set_soc(self, value):
            self.forced.append(value)

    batteries = [Battery([0.5, 0.4, 0.3]), Battery([0.8, 0.7, 0.6])]
    env = SimpleNamespace(
        random_seed=42,
        time_step=1,
        seconds_per_time_step=3600,
        episode_tracker=SimpleNamespace(episode=0, episode_time_steps=4),
        buildings=[],
        electric_vehicles=[
            SimpleNamespace(name="ev_0", battery=batteries[0]),
            SimpleNamespace(name="ev_1", battery=batteries[1]),
        ],
    )
    runtime = SimpleNamespace(
        env=env,
        _ev_unconnected_drift_std=lambda seconds: 0.2,
    )

    CityLearnAdapter._legacy_simulate_unconnected_ev_soc(runtime)

    random_state = np.random.RandomState(42)
    expected = [
        np.clip(previous * np.clip(random_state.normal(1.0, 0.2), 0.6, 1.4), 0.0, 1.0)
        for previous in (0.5, 0.8)
    ]
    assert batteries[0].forced == [pytest.approx(expected[0])]
    assert batteries[1].forced == [pytest.approx(expected[1])]
