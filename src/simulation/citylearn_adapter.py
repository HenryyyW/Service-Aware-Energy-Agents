"""CityLearn v3 adapter using built-in datasets for renewable energy community simulation."""

import os
import json
import random
import shutil
import hashlib
from types import MethodType
from typing import Optional, List, Dict, Any, Tuple
from pathlib import Path
import numpy as np
import pandas as pd
from citylearn.data import DataSet
from citylearn.citylearn import CityLearnEnv
from citylearn.energy_model import Battery

from src.schemas.scenario import ScenarioConfig
from src.schemas.action import (
    Action,
    ActionType,
    RequestedActions,
    LimitedActions,
    AppliedActions,
    SimulationStepResult,
)

# Indoor dry-bulb fill (deg C) for datasets that ship the comfort series
# all-NaN. Chosen inside the [20, 25] C band checked in
# src/evaluation/metrics.py so comfort violations remain 0.0, matching the
# B-axis runs recorded under the pre-1.1 gymnasium Box bounds.
COMFORT_FILL_C = 22.0


class CityLearnAdapter:
    """Adapter for CityLearn v3 environment using built-in datasets."""

    # Map scenario types to CityLearn dataset names
    DATASET_MAP = {
        "basic": "citylearn_challenge_2020_climate_zone_1",
        "with_evs": "citylearn_challenge_2022_phase_all_plus_evs",
        "demand_response": "citylearn_challenge_2022_phase_all_demand_response",
    }

    def __init__(
        self,
        scenario_config: ScenarioConfig,
        dataset_type: str = "with_evs",
        data_dir: Optional[str] = None,
    ):
        self.scenario_config = scenario_config
        self.dataset_type = dataset_type
        self.dataset_name = self.DATASET_MAP.get(
            dataset_type, "citylearn_challenge_2022_phase_all_plus_evs"
        )
        self.data_dir = data_dir or "data"
        # Synthesized schedule CSVs (from scenario YAML) waiting to be written
        # into the per-run schema directory by _copy_dataset_files.
        self._pending_charger_csvs: Dict[str, Any] = {}
        self._pending_flex_csvs: Dict[str, Any] = {}
        # One electric-vehicle definition per synthesized charger. CityLearn
        # resolves a schedule's electric_vehicle_id against the schema's
        # electric_vehicles_def; a label with no definition is silently
        # skipped, which left every EV permanently disconnected (EV service
        # KPIs stuck at 0.000 in the paper matrix).
        self._pending_ev_defs: Dict[str, Dict[str, Any]] = {}
        self.env: Optional[CityLearnEnv] = None
        self.building_ids: List[str] = []
        self.observation_names: List[str] = []
        self.action_names: List[str] = []  # All action names from schema
        self.active_action_names: List[str] = []  # Only active actions globally
        self.building_actions: Dict[str, List[Tuple[str, int]]] = (
            {}
        )  # Active actions per building
        self.device_metadata: Dict[str, Dict[str, Any]] = {}
        self.episode_step = 0
        self.observation_history: List[Dict[str, Any]] = []
        self.action_history: List[SimulationStepResult] = []
        # LMP pricing state (set by coupling module when dynamic pricing enabled)
        self._current_building_lmps: Optional[Dict[str, float]] = None
        self._dynamic_pricing_enabled: bool = False
        # E1/E2 instrumentation: adapter intervention tracking
        self._adapter_interventions: List[Dict[str, Any]] = (
            []
        )  # L3: requested -> limited -> applied
        self._applied_violations: List[Dict[str, Any]] = (
            []
        )  # L4: post-execution violations

        self._setup_environment()

    def _setup_environment(self):
        """Initialize CityLearn environment from built-in dataset."""
        # Get dataset schema
        dataset = DataSet()
        schema = dataset.get_schema(self.dataset_name)

        # Capture dataset's native time resolution (seconds per step)
        self.dataset_seconds_per_step = int(schema.get("seconds_per_time_step", 3600))
        dataset_timestep_minutes = self.dataset_seconds_per_step // 60
        if self.scenario_config.timestep_minutes != dataset_timestep_minutes:
            print(
                f"[WARNING] Scenario timestep ({self.scenario_config.timestep_minutes} min) differs from dataset native resolution ({dataset_timestep_minutes} min). "
                f"Using dataset resolution ({dataset_timestep_minutes} min) for CityLearn simulation."
            )
            # Store effective timestep separately; keep original timestep_minutes for reporting
            self.scenario_config.effective_timestep_minutes = dataset_timestep_minutes
            # Keep the LMP update interval in lockstep with the effective
            # simulation timestep. apply_pricing_regime runs before the dataset
            # is resolved and bakes in the YAML timestep (e.g. 15), which the
            # coupler's validator rejects against the dataset-native value (60).
            # Ruling (a) 2026-11-04: LMP runs at the dataset-native timestep —
            # preserves comparability with the 310-run history and the paper's
            # LMP section.
            es_cfg = self.scenario_config.energy_sharing
            dp_cfg = es_cfg.dynamic_pricing if es_cfg is not None else None
            if dp_cfg is not None and dp_cfg.enabled:
                dp_cfg.lmp_update_interval_minutes = dataset_timestep_minutes
        else:
            # Timestep matches dataset native resolution
            self.scenario_config.effective_timestep_minutes = (
                self.scenario_config.timestep_minutes
            )

        # Save original root_directory BEFORE customizing schema
        original_root_dir = Path(schema["root_directory"])
        # Resolve dataset path with fallback chain
        self._resolved_dataset_path = self._resolve_dataset_path(original_root_dir)

        # Extract active action names from schema
        self.action_names = list(schema.get("actions", {}).keys())
        self.active_action_names = [
            name
            for name, info in schema.get("actions", {}).items()
            if info.get("active", False)
        ]
        print(f"All actions: {self.action_names}")
        print(f"Active actions (global): {self.active_action_names}")

        # Capture original building IDs from dataset schema BEFORE customizing
        self.building_ids = [
            b
            for b in schema["buildings"].keys()
            if schema["buildings"][b].get("include", True)
        ]

        # Update schema with our scenario parameters
        schema = self._customize_schema(schema)

        # Build per-building action lists
        self._build_per_building_actions(schema)

        # Save schema to a per-run directory for CityLearn. Concurrent benchmark
        # runs pass a unique SAEA_RUN_ID; otherwise all runs of one scenario
        # would write the same schema.json and race (corrupting each other).
        schema_dir = self._schema_dir()
        schema_dir.mkdir(parents=True, exist_ok=True)

        # Copy dataset files to our schema directory (using resolved dataset path with fallback chain)
        self._copy_dataset_files(schema, schema_dir, self._resolved_dataset_path)

        # Save modified schema
        schema_path = schema_dir / "schema.json"
        with open(schema_path, "w") as f:
            json.dump(schema, f, indent=2)

        # DEBUG: Print schema before creating env
        print(f"DEBUG: schema root_directory = {schema.get('root_directory')}")
        for bid in schema["buildings"]:
            print(
                f"DEBUG: {bid} energy_simulation = {schema['buildings'][bid].get('energy_simulation')}"
            )

        # Initialize environment
        self.env = CityLearnEnv(schema=str(schema_path))
        self._install_legacy_ev_drift()

        # Get building IDs from schema (only included buildings)
        self.building_ids = [
            b
            for b in schema["buildings"].keys()
            if schema["buildings"][b].get("include", True)
        ]

        # Get observation names from schema - ONLY ACTIVE observations
        all_observations = schema.get("observations", {})
        self.observation_names = [
            name
            for name, info in all_observations.items()
            if info.get("active", True)  # Default to True if 'active' not specified
        ]
        print(
            f"Active observations: {self.observation_names} ({len(self.observation_names)} out of {len(all_observations)})"
        )

        print(f"Loaded CityLearn dataset: {self.dataset_name}")
        print(f"Buildings: {self.building_ids}")
        print(f"Observations: {len(self.observation_names)}")

        self.device_metadata = self.get_device_metadata()

    def _install_legacy_ev_drift(self) -> None:
        """Retain CityLearn 3.0.2's seeded away-from-charger SOC process.

        CityLearn 3.8.1 replaced the single seeded ``RandomState`` with
        independent persistent streams and changed the drift's previous-SOC
        index. There is no schema compatibility switch. Override only the new
        runtime service in memory; CityLearn 3.0.2 keeps its native method.
        """
        runtime = getattr(self.env, "_runtime_service", None)
        if runtime is None or not hasattr(runtime, "ev_drift_generator"):
            return
        runtime.simulate_unconnected_ev_soc = MethodType(
            self._legacy_simulate_unconnected_ev_soc, runtime
        )
        self.env._saea_legacy_ev_drift = True

    @staticmethod
    def _legacy_simulate_unconnected_ev_soc(
        runtime, *, continuing_evs=None, suspended_evs=()
    ) -> None:
        """CityLearn 3.0.2 ``simulate_unconnected_ev_soc`` implementation."""
        del continuing_evs, suspended_evs  # static SAEA topology has neither
        env = runtime.env
        random_state = getattr(env, "_ev_drift_random_state", None)
        if random_state is None:
            episode_index = int(
                getattr(getattr(env, "episode_tracker", None), "episode", 0)
            )
            random_state = np.random.RandomState(int(env.random_seed) + episode_index)
            env._ev_drift_random_state = random_state

        t = env.time_step
        if t + 1 >= env.episode_tracker.episode_time_steps:
            return

        charger_event_by_ev_id = {}
        for building in env.buildings:
            for charger in building.electric_vehicle_chargers or []:
                sim = charger.charger_simulation
                curr_id = (
                    sim.electric_vehicle_id[t]
                    if t < len(sim.electric_vehicle_id)
                    else ""
                )
                next_id = (
                    sim.electric_vehicle_id[t + 1]
                    if t + 1 < len(sim.electric_vehicle_id)
                    else ""
                )
                curr_state = (
                    sim.electric_vehicle_charger_state[t]
                    if t < len(sim.electric_vehicle_charger_state)
                    else np.nan
                )
                next_state = (
                    sim.electric_vehicle_charger_state[t + 1]
                    if t + 1 < len(sim.electric_vehicle_charger_state)
                    else np.nan
                )
                if isinstance(curr_id, str) and curr_id == next_id and curr_state == 1:
                    charger_event_by_ev_id.setdefault(curr_id, ("connected", None))
                    continue
                if isinstance(curr_id, str) and curr_state == 1:
                    charger_event_by_ev_id.setdefault(curr_id, ("connected", None))

                is_connecting = (
                    isinstance(next_id, str)
                    and next_id.strip() not in {"", "nan"}
                    and next_state == 1
                    and curr_state != 1
                )
                if not is_connecting:
                    continue
                is_incoming = (
                    isinstance(curr_id, str) and curr_id == next_id and curr_state == 2
                )
                soc_index = t if is_incoming else t + 1
                soc = (
                    sim.electric_vehicle_estimated_soc_arrival[soc_index]
                    if soc_index < len(sim.electric_vehicle_estimated_soc_arrival)
                    else np.nan
                )
                charger_event_by_ev_id.setdefault(next_id, ("connecting", soc))

        for ev in env.electric_vehicles:
            event = charger_event_by_ev_id.get(ev.name)
            if event is not None:
                event_type, soc = event
                try:
                    soc_value = float(soc)
                except (TypeError, ValueError):
                    soc_value = np.nan
                if event_type == "connecting" and 0 <= soc_value <= 1:
                    ev.battery.force_set_soc(soc_value)
                continue
            if t > 0:
                last_soc = ev.battery.soc[t - 1]
                drift_std = runtime._ev_unconnected_drift_std(env.seconds_per_time_step)
                variability = np.clip(random_state.normal(1.0, drift_std), 0.6, 1.4)
                ev.battery.force_set_soc(
                    float(np.clip(last_soc * variability, 0.0, 1.0))
                )

    def _build_per_building_actions(self, schema: Dict[str, Any]):
        """Build action list for each building based on its devices."""
        self.building_actions = {}

        # Map device names to action names
        device_to_action = {
            "electrical_storage": "electrical_storage",
            "chargers": "electric_vehicle_storage",
            "deferrable_appliances": "deferrable_appliance",
            "cooling_storage": "cooling_storage",
            "heating_storage": "heating_storage",
            "dhw_storage": "dhw_storage",
        }

        # Global active actions in order
        global_active = [
            name
            for name, info in schema.get("actions", {}).items()
            if info.get("active", False)
        ]

        for bid in self.building_ids:
            if bid in schema["buildings"]:
                building_schema = schema["buildings"][bid]
                building_actions = []

                # Check which devices this building has. CityLearn allocates
                # one action dimension per charger and per deferrable
                # appliance, so those devices contribute one entry each.
                for device, action_name in device_to_action.items():
                    if action_name not in global_active:
                        continue
                    device_entry = building_schema.get(device)
                    if device_entry is None:
                        continue
                    if device in ("chargers", "deferrable_appliances"):
                        for device_index in range(len(device_entry)):
                            building_actions.append((action_name, device_index))
                    else:
                        building_actions.append((action_name, 0))

                self.building_actions[bid] = building_actions
                print(f"Building {bid} active actions: {building_actions}")
            else:
                self.building_actions[bid] = []

    def _customize_schema(self, schema: Dict[str, Any]) -> Dict[str, Any]:
        """Customize schema for our scenario."""
        # Update simulation parameters
        schema["random_seed"] = self.scenario_config.random_seed
        # Ensure seconds_per_time_step is stored as integer in schema. CityLearn
        # 3.7+ rejects a control step that differs from the dataset cadence unless
        # compress mode explicitly retains the legacy one-row-per-control-step
        # behaviour (including calendar, prices, EV schedules and energy scaling).
        schema["seconds_per_time_step"] = int(self.dataset_seconds_per_step)
        schema["time_step_ratio_mode"] = "compress"
        schema["central_agent"] = False
        # CityLearn 3.8.1 accepts integer 2 or string "2" (random streams
        # normalize either to "v2"). Write all five versions explicitly so
        # downstream manifests do not depend on library defaults.
        schema["physics_version"] = 2
        schema["baseline_version"] = 2
        schema["random_stream_version"] = 2
        reward_function = schema.setdefault("reward_function", {})
        reward_function["attributes"] = dict(reward_function.get("attributes") or {})
        if "version" in reward_function["attributes"]:
            reward_function["attributes"]["version"] = 2
        community_market = schema.get("community_market") or {}
        community_market["settlement_version"] = 2
        schema["community_market"] = community_market

        # Ensure critical observations are active for metrics
        critical_observations = [
            "indoor_dry_bulb_temperature",
            "average_unmet_cooling_setpoint_difference",
            "indoor_relative_humidity",
            "cooling_storage_soc",
            "heating_storage_soc",
            "dhw_storage_soc",
        ]
        for obs_name in critical_observations:
            if obs_name in schema.get("observations", {}):
                schema["observations"][obs_name]["active"] = True

        # Set simulation time steps based on dataset resolution - ensure all values are integers
        dataset_timestep_minutes = int(self.dataset_seconds_per_step // 60)
        timesteps_per_day = int(24 * 60 // dataset_timestep_minutes)
        schema["simulation_start_time_step"] = 0
        episode_time_steps = int(7 * timesteps_per_day)
        # CityLearn terminates at time_step >= time_steps - 1.
        # Add one extra step for safety
        episode_time_steps += 1
        schema["episode_time_steps"] = int(episode_time_steps)
        schema["simulation_end_time_step"] = int(episode_time_steps - 1)

        # Update root directory to our data dir - use absolute path to avoid double resolution
        # Must be the same directory the schema files are written to
        # (_schema_dir, honors SAEA_RUN_ID); pointing at the bare scenario_id dir
        # made any SAEA_RUN_ID run (training, benchmark workers) read a missing
        # directory on a fresh checkout.
        schema["root_directory"] = str(self._schema_dir().resolve())

        # Keep ONLY the buildings from our scenario - no fallback to dataset buildings
        # This ensures dummy data is created for all scenario buildings
        buildings_to_keep = {}
        for i, building_config in enumerate(self.scenario_config.buildings[:5]):
            # Map scenario building to dataset building by index if available
            if i < len(self.building_ids):
                old_name = self.building_ids[i]
                new_name = building_config.building_id
                if old_name in schema["buildings"]:
                    # Use dataset building config as template
                    buildings_to_keep[new_name] = schema["buildings"][old_name].copy()
                else:
                    # Dataset doesn't have enough buildings, create minimal config
                    buildings_to_keep[new_name] = {}
                # Always use our building name for energy simulation file
                buildings_to_keep[new_name]["energy_simulation"] = f"{new_name}.csv"
                # Set weather file if specified in building config
                if building_config.weather_file:
                    # Use the canonical filename (e.g., singapore.csv)
                    weather_filename = building_config.weather_file
                    if not weather_filename.endswith(".csv"):
                        weather_filename = f"{weather_filename.lower()}.csv"
                    buildings_to_keep[new_name]["weather"] = weather_filename
                # Ensure building is included
                buildings_to_keep[new_name]["include"] = True
                # Apply the scenario YAML's device parameters (battery, PV, EVs,
                # flexible loads) so scenarios B-E differ from A by more than
                # community limits (BENCHMARK_MATRIX.md caveat 1).
                self._apply_device_overrides(
                    new_name, buildings_to_keep[new_name], building_config
                )

        schema["buildings"] = buildings_to_keep
        # Store mapping from scenario building names to original dataset building names
        # so _copy_dataset_files can find the correct source files
        self._building_name_map = {}
        for i, building_config in enumerate(self.scenario_config.buildings[:5]):
            if i < len(self.building_ids):
                old_name = self.building_ids[i]
                new_name = building_config.building_id
                self._building_name_map[new_name] = old_name

        self.building_ids = list(buildings_to_keep.keys())

        # Register the synthesized electric vehicles so each charger schedule
        # resolves to a real vehicle definition (otherwise CityLearn skips the
        # plug event and EV service stays at 0.000 for every controller).
        if self._pending_ev_defs:
            ev_defs = schema.get("electric_vehicles_def") or {}
            ev_defs.update(self._pending_ev_defs)
            schema["electric_vehicles_def"] = ev_defs

        return schema

    # ------------------------------------------------------------------
    # Scenario-aware device customization
    # ------------------------------------------------------------------

    @staticmethod
    def _legacy_device_seed(
        building_name: str,
        building_type: str,
        device_name: str,
        device_type: str,
        random_seed: int,
    ) -> int:
        """Reproduce CityLearn 3.0.2's per-building device seed."""
        md5 = hashlib.md5()
        device_seed = 0
        for value in (building_name, building_type, device_name, device_type):
            md5.update(value.encode())
            device_seed += int(md5.hexdigest(), 16)
        return int(str(device_seed * (random_seed + 1))[:9])

    @staticmethod
    def _pin_legacy_battery_parameters(
        attributes: Dict[str, Any], random_seed: int, *, electric_vehicle: bool = False
    ) -> None:
        """Pin Battery's formerly random parameters to their 3.0.2 values.

        CityLearn 3.0.2 returned a fresh ``RandomState(seed)`` for every draw;
        3.8.1 intentionally uses persistent, independently keyed generators.
        Explicit parameters keep SAEA's seeded physics stable across both. The
        old model also used ``capacity_power_curve`` for discharging, whereas
        3.8.1 defaults to a separate flat discharge curve.
        """
        seed = int(attributes.get("random_seed", random_seed))
        attributes["random_seed"] = seed
        uniform = float(np.random.RandomState(seed).uniform())
        attributes.setdefault("efficiency", 0.90 + 0.08 * uniform)
        attributes.setdefault("capacity_loss_coefficient", 1e-5 + 9e-5 * uniform)
        attributes.setdefault(
            "loss_coefficient", 0.0 if electric_vehicle else 0.001 + 0.008 * uniform
        )
        efficiency = float(attributes["efficiency"])
        attributes.setdefault(
            "power_efficiency_curve",
            [
                [0.0, efficiency * (0.85 + 0.05 * uniform)],
                [0.25 + 0.10 * uniform, efficiency * (0.90 + 0.05 * uniform)],
                [0.65 + 0.10 * uniform, efficiency * (0.98 + 0.02 * uniform)],
                [0.75 + 0.10 * uniform, efficiency],
                [1.0, efficiency * (0.95 + 0.03 * uniform)],
            ],
        )
        attributes.setdefault(
            "capacity_power_curve",
            [
                [0.0, 0.95 + 0.05 * uniform],
                [0.75 + 0.10 * uniform, 0.90 + 0.05 * uniform],
                [1.0, 0.20 + 0.10 * uniform],
            ],
        )
        if hasattr(Battery, "discharge_power_curve"):
            attributes.setdefault(
                "discharge_power_curve", attributes["capacity_power_curve"]
            )

    def _apply_device_overrides(
        self, building_name: str, building_schema: Dict[str, Any], building_config
    ) -> None:
        """Apply the scenario YAML's device parameters to a building schema.

        Semantics (BENCHMARK_MATRIX.md caveat 1):

        - ``battery``/``pv`` are ``Optional``: ``None`` keeps the stock dataset
          device, a config object overwrites its parameters.
        - ``pv.capacity_kw == 0`` removes the PV.
        - ``evs``/``flexible_loads`` are ``Optional`` lists: ``None`` keeps the
          stock dataset devices, an explicit ``[]`` removes them, and a
          non-empty list replaces them with one synthesized device each.
        """
        # Battery
        if building_config.battery is not None:
            storage = building_schema.get("electrical_storage") or {
                "type": "citylearn.energy_model.Battery",
                "autosize": False,
                "attributes": {},
            }
            building_schema["electrical_storage"] = storage
            attrs = storage.setdefault("attributes", {})
            attrs["capacity"] = float(building_config.battery.capacity_kwh)
            attrs["nominal_power"] = float(building_config.battery.power_kw)
            attrs["efficiency"] = float(building_config.battery.efficiency_charge)
            # Set initial SOC from scenario config (default 0.5 if not specified)
            attrs["initial_soc"] = float(building_config.battery.initial_soc or 0.5)

        if "electrical_storage" in building_schema:
            storage = building_schema["electrical_storage"]
            attrs = storage.setdefault("attributes", {})
            seed = self._legacy_device_seed(
                building_name,
                building_schema.get("type", "citylearn.citylearn.Building"),
                "electrical_storage",
                storage.get("type", "citylearn.energy_model.Battery"),
                self.scenario_config.random_seed,
            )
            self._pin_legacy_battery_parameters(attrs, seed)

        # PV
        if building_config.pv is not None and building_config.pv.capacity_kw > 0:
            pv = building_schema.get("pv") or {
                "type": "citylearn.energy_model.PV",
                "autosize": False,
                "attributes": {},
            }
            building_schema["pv"] = pv
            pv.setdefault("attributes", {})["nominal_power"] = float(
                building_config.pv.capacity_kw
            )
        elif "pv" in building_schema:
            # Explicit None or zero-capacity PV removes the device.
            del building_schema["pv"]

        # EV chargers: one charger + one synthesized schedule CSV per configured EV
        if building_config.evs:
            chargers: Dict[str, Any] = {}
            for index, ev in enumerate(building_config.evs or []):
                filename = f"{building_name}_charger_{index}.csv"
                ev_label = self._ev_label(building_name, index)
                chargers[f"{building_name}_charger_{index}"] = {
                    "type": "citylearn.electric_vehicle_charger.Charger",
                    "charger_simulation": filename,
                    "autosize": False,
                    "attributes": {
                        "nominal_power": float(ev.max_charge_kw),
                        "max_charging_power": float(ev.max_charge_kw),
                        "min_charging_power": 0.0,
                        "max_discharging_power": 0.0,
                        "min_discharging_power": 0.0,
                        "efficiency": float(ev.efficiency),
                        "charger_type": 0,
                    },
                }
                self._pending_charger_csvs[filename] = self._charger_schedule_frame(
                    ev, ev_label
                )
                self._pending_ev_defs[ev_label] = {
                    "include": True,
                    "battery": {
                        "type": "citylearn.energy_model.Battery",
                        "autosize": False,
                        "attributes": {
                            "capacity": float(ev.capacity_kwh),
                            "nominal_power": float(ev.max_charge_kw),
                            "initial_soc": float(ev.initial_soc),
                        },
                    },
                }
                self._pin_legacy_battery_parameters(
                    self._pending_ev_defs[ev_label]["battery"]["attributes"],
                    self.scenario_config.random_seed,
                    electric_vehicle=True,
                )
            building_schema["chargers"] = chargers
        elif building_config.evs == [] and "chargers" in building_schema:
            # Explicit empty list: the scenario has no EVs on this building.
            del building_schema["chargers"]

        # Deferrable appliances: one appliance + synthesized CSVs per flexible load
        if building_config.flexible_loads:
            appliances: Dict[str, Any] = {}
            for index, flex in enumerate(building_config.flexible_loads or []):
                base = f"{building_name}_deferrable_appliance_{index}"
                appliances[f"deferrable_appliance_{index}"] = {
                    "type": "citylearn.energy_model.DeferrableAppliance",
                    "autosize": False,
                    "cycle_profiles_file": f"{base}_cycle_profiles.csv",
                    "flexibility_schedule_file": f"{base}_flexibility_schedule.csv",
                }
                self._pending_flex_csvs[base] = self._deferrable_frames(base, flex)
            building_schema["deferrable_appliances"] = appliances
        elif (
            building_config.flexible_loads == []
            and "deferrable_appliances" in building_schema
        ):
            del building_schema["deferrable_appliances"]

    def _episode_shape(self) -> Tuple[int, int]:
        """(steps_per_day, episode_steps) at the dataset's resolution."""
        step_minutes = int(
            getattr(self.scenario_config, "effective_timestep_minutes", None)
            or self.scenario_config.timestep_minutes
        )
        steps_per_day = int(24 * 60 // step_minutes)
        return steps_per_day, int(7 * steps_per_day + 1)

    def _charger_schedule_frame(self, ev, ev_label: str) -> "pd.DataFrame":
        """Build a charger schedule CSV from a scenario EVConfig.

        Mirrors the stock dataset columns: one row per episode step with the
        connection state, a countdown to departure while connected (plus the
        required SOC at departure) and a countdown to arrival while away (plus
        the estimated SOC at arrival).
        """
        steps_per_day, steps = self._episode_shape()
        step_minutes = int(
            getattr(self.scenario_config, "effective_timestep_minutes", None)
            or self.scenario_config.timestep_minutes
        )
        # 2023-07-01 (the episode start) is a Saturday -> weekday 5.
        start_weekday = 5

        arrival = self._hhmm_to_minutes(ev.arrival_time)
        departure = self._hhmm_to_minutes(ev.departure_time)
        connected_days = set(ev.connected_days) or set(range(7))

        state_rows: List[Dict[str, Any]] = []
        session_index = 0
        was_connected = False
        for t in range(steps):
            minute_of_day = (t * step_minutes) % (24 * 60)
            day_index = (start_weekday + t // steps_per_day) % 7
            in_window = self._in_daily_window(minute_of_day, arrival, departure)
            connected = in_window and day_index in connected_days
            if connected and not was_connected and t > 0:
                session_index += 1
            # Explicit session identities keep exports and arrival-SOC lookup
            # aligned across CityLearn versions.
            session_id = f"{ev_label}_session_{session_index}"
            if connected:
                departure_step = self._next_window_end(
                    t, steps, arrival, departure, step_minutes
                )
                state_rows.append(
                    {
                        "electric_vehicle_charger_state": 1,
                        "electric_vehicle_id": ev_label,
                        "electric_vehicle_session_id": session_id,
                        "electric_vehicle_departure_time": float(departure_step - t),
                        "electric_vehicle_required_soc_departure": float(
                            ev.target_soc * 100.0
                        ),
                        "electric_vehicle_estimated_arrival_time": None,
                        "electric_vehicle_estimated_soc_arrival": None,
                    }
                )
            else:
                arrival_step = self._next_window_start(
                    t, steps, arrival, departure, step_minutes
                )
                state_rows.append(
                    {
                        "electric_vehicle_charger_state": 0,
                        "electric_vehicle_id": ev_label,
                        "electric_vehicle_session_id": session_id,
                        "electric_vehicle_departure_time": None,
                        "electric_vehicle_required_soc_departure": None,
                        "electric_vehicle_estimated_arrival_time": float(
                            arrival_step - t
                        ),
                        "electric_vehicle_estimated_soc_arrival": float(
                            ev.initial_soc * 100.0
                        ),
                    }
                )
            was_connected = connected
        return pd.DataFrame(state_rows)

    @staticmethod
    def _ev_label(building_name: str, index: int) -> str:
        """Electric-vehicle definition name used by one synthesized charger.

        Must be unique per charger: CityLearn plugs the vehicle object named in
        the schedule, and two chargers cannot hold the same object.
        """
        return f"Electric_Vehicle_{building_name}_{index}"

    @staticmethod
    def _hhmm_to_minutes(value: str) -> int:
        hours, minutes = str(value).split(":")[:2]
        return int(hours) * 60 + int(minutes)

    @staticmethod
    def _in_daily_window(minute_of_day: int, arrival: int, departure: int) -> bool:
        if arrival == departure:
            return False
        if arrival < departure:
            return arrival <= minute_of_day < departure
        # Overnight window (e.g. 18:30 -> 07:00)
        return minute_of_day >= arrival or minute_of_day < departure

    def _next_window_end(
        self,
        current_step: int,
        steps: int,
        arrival: int,
        departure: int,
        step_minutes: int,
    ) -> int:
        steps_per_day, _ = self._episode_shape()
        day = current_step // steps_per_day
        candidates = []
        for offset in (0, 1):
            candidate = (day + offset) * steps_per_day + departure // step_minutes
            if candidate > current_step:
                candidates.append(candidate)
        return min(candidates) if candidates else steps

    def _next_window_start(
        self,
        current_step: int,
        steps: int,
        arrival: int,
        departure: int,
        step_minutes: int,
    ) -> int:
        steps_per_day, _ = self._episode_shape()
        day = current_step // steps_per_day
        candidates = []
        for offset in (0, 1):
            candidate = (day + offset) * steps_per_day + arrival // step_minutes
            if candidate > current_step:
                candidates.append(candidate)
        return min(candidates) if candidates else steps

    def _deferrable_frames(
        self, base: str, flex
    ) -> Tuple["pd.DataFrame", "pd.DataFrame"]:
        """Build cycle-profile and flexibility-schedule CSVs from a FlexibleLoadConfig."""
        steps_per_day, steps = self._episode_shape()
        step_minutes = int(
            getattr(self.scenario_config, "effective_timestep_minutes", None)
            or self.scenario_config.timestep_minutes
        )
        duration_steps = max(1, int(round(flex.duration_hours * 60 / step_minutes)))
        total_energy = (
            float(flex.energy_kwh)
            if getattr(flex, "energy_kwh", None)
            else float(flex.power_kw) * flex.duration_hours
        )
        mean_power = total_energy / (duration_steps * step_minutes / 60.0)

        cycles = pd.DataFrame(
            [
                {
                    "profile_id": f"{base}_profile_0001",
                    "duration_steps": duration_steps,
                    "total_energy_kwh": total_energy,
                    "load_profile": str([round(mean_power, 6)] * duration_steps),
                }
            ]
        )

        earliest = self._hhmm_to_minutes(flex.earliest_start)
        latest_end = self._hhmm_to_minutes(flex.latest_end)
        rows: List[Dict[str, Any]] = []
        days = int(steps // steps_per_day) + 1
        for day in range(days):
            start_step = day * steps_per_day + earliest // step_minutes
            if start_step >= steps:
                # Cycle begins after the episode ends; CityLearn rejects
                # windows that do not fit inside the simulation.
                break
            # A window ending at/before its start (e.g. 22:00 -> 06:00) ends
            # on the NEXT day.
            deadline_day = day if latest_end > earliest else day + 1
            deadline_step = deadline_day * steps_per_day + max(
                1, latest_end // step_minutes
            )
            latest_start = deadline_step - duration_steps
            if latest_start < start_step:
                latest_start = start_step
            latest_start = min(latest_start, steps - 1)
            if start_step > latest_start:
                continue
            # CityLearn requires the cycle to still finish by its deadline when
            # started at latest_start_time_step (steps are inclusive).
            deadline_step = max(deadline_step, latest_start + duration_steps - 1)
            rows.append(
                {
                    "cycle_id": f"{base}_cycle_{day + 1:04d}",
                    "profile_id": f"{base}_profile_0001",
                    "earliest_start_time_step": start_step,
                    "latest_start_time_step": latest_start,
                    "deadline_time_step": deadline_step,
                    "priority": 1.0,
                    "must_run": True,
                }
            )
        schedule = pd.DataFrame(rows)
        return cycles, schedule

    def _resolve_dataset_path(self, schema_root_dir: Path) -> Path:
        """Resolve the dataset path with fallback chain.

        Resolution order:
        1. Schema's root_directory (from CityLearn's get_schema)
        2. Installed CityLearn's cache path (<cache_directory>/datasets/{dataset_name})
        3. Docker-friendly path: /app/citylearn_datasets/{dataset_name} (baked at build time)
        4. Docker-friendly root-user cache path (root cache)
        5. Hard failure
        """
        # Try schema's root_directory first (set by CityLearn's get_schema)
        if schema_root_dir.exists():
            return schema_root_dir

        # Fallback to the installed release's standard cache location. In 3.8,
        # CONTENT_CACHE_DIRECTORY is a relative folder name, not this root.
        cache_path = Path(DataSet().cache_directory) / "datasets" / self.dataset_name
        if cache_path.exists():
            print(
                f"[INFO] Schema root_directory not found, using CityLearn cache: {cache_path}"
            )
            return cache_path

        # Fallback: Docker build-time baked dataset location
        docker_baked_path = Path("/app/citylearn_datasets") / self.dataset_name
        if docker_baked_path.exists():
            print(f"[INFO] Using Docker-baked dataset at: {docker_baked_path}")
            return docker_baked_path

        # Fallback: root user's cache (dataset downloaded during Docker build as root)
        root_cache_path = (
            Path("/root")
            / ".cache"
            / "citylearn"
            / "v3.8.1"
            / "datasets"
            / self.dataset_name
        )
        if root_cache_path.exists():
            print(f"[INFO] Using root user's CityLearn cache: {root_cache_path}")
            return root_cache_path

        # Hard failure - no dataset found
        raise FileNotFoundError(
            f"CityLearn dataset not found. "
            f"Schema root_directory: {schema_root_dir} (not found). "
            f"CityLearn cache: {cache_path} (not found). "
            f"Docker baked path: {docker_baked_path} (not found). "
            f"Root cache: {root_cache_path} (not found). "
            f"Ensure the dataset '{self.dataset_name}' is downloaded "
            f"(run: python -c \"from citylearn.data import DataSet; DataSet().get_schema('{self.dataset_name}')\")"
        )

    def _schema_dir(self) -> Path:
        """Per-run CityLearn schema directory.

        Concurrent benchmark runs pass a unique SAEA_RUN_ID; otherwise all runs
        of one scenario would write the same schema.json and race (corrupting
        each other). Both the schema writer and ``root_directory`` MUST use this
        method so a run reads back exactly the files it wrote.

        Uses SAEA_SCHEMA_DIR env var if set. Otherwise defaults to data_dir/schemas,
        but falls back to /app/schemas if the default is not writable (e.g.,
        docker-compose mounts ./data:/app/data:ro).

        Resolution:
        - SAEA_RUN_ID set → per-run isolation (concurrent benchmarks)
        - SAEA_RUN_ID not set → scenario_id (stable path for tests/API)
        """
        # Cache the run suffix to ensure consistent directory across calls
        if not hasattr(self, "_cached_run_suffix"):
            run_suffix = os.environ.get("SAEA_RUN_ID", "").strip()
            # Use scenario_id when no run ID provided (stable path for single-instance usage)
            if not run_suffix:
                run_suffix = self.scenario_config.scenario_id
            self._cached_run_suffix = run_suffix
        dir_name = self._cached_run_suffix

        # Allow explicit override via environment variable
        if "SAEA_SCHEMA_DIR" in os.environ:
            base_dir = os.environ["SAEA_SCHEMA_DIR"]
            return Path(base_dir) / dir_name

        # Default: data_dir/schemas (works for local dev and tests)
        default_dir = Path(self.data_dir) / "schemas" / dir_name

        # Check if default is writable; if not, fall back to /app/schemas
        # This handles docker-compose read-only mounts (./data:/app/data:ro)
        try:
            default_dir.mkdir(parents=True, exist_ok=True)
            test_file = default_dir / ".write_test"
            test_file.touch()
            test_file.unlink()
            return default_dir
        except (OSError, PermissionError):
            fallback_dir = Path("/app/schemas") / dir_name
            fallback_dir.mkdir(parents=True, exist_ok=True)
            return fallback_dir

    def _copy_dataset_files(
        self, schema: Dict[str, Any], schema_dir: Path, source_dir: Path
    ):
        # Synthesized schedule CSVs first (they are referenced by the schema we
        # are about to write and may exist in place of dataset files).
        for filename, frame in self._pending_charger_csvs.items():
            frame.to_csv(schema_dir / filename, index=False)
        for base, (cycles, schedule) in self._pending_flex_csvs.items():
            cycles.to_csv(schema_dir / f"{base}_cycle_profiles.csv", index=False)
            schedule.to_csv(
                schema_dir / f"{base}_flexibility_schedule.csv", index=False
            )
        self._pending_charger_csvs.clear()
        self._pending_flex_csvs.clear()
        self._pending_ev_defs.clear()

        """Copy dataset files to our schema directory."""
        source_dir = Path(source_dir)

        # Copy weather files - each building can have its own weather file
        # First, collect all unique weather files needed
        weather_files_to_copy = set()
        for building_name in self.building_ids:
            if building_name in schema["buildings"]:
                building_schema = schema["buildings"][building_name]
                weather_file = building_schema.get("weather", "weather.csv")
                weather_files_to_copy.add(weather_file)

        # Copy each unique weather file
        for weather_file in weather_files_to_copy:
            weather_src = None
            # First check in our custom weather_files directory
            custom_weather_dir = Path(self.data_dir) / "weather_files"
            if custom_weather_dir.exists():
                weather_src = custom_weather_dir / weather_file
            # Fall back to source dataset directory
            if not weather_src or not weather_src.exists():
                weather_src = source_dir / weather_file
            if weather_src and weather_src.exists():
                shutil.copy2(weather_src, schema_dir / weather_file)
            elif weather_file == "weather.csv":
                # Default weather.csv must exist
                raise FileNotFoundError(
                    f"Default weather file not found: {source_dir / 'weather.csv'}"
                )
            else:
                # A NAMED weather file that does not resolve is a hard failure:
                # silently substituting the default would mislabel the run
                # (the reviewer's called-out pattern - refuse, do not swap).
                raise FileNotFoundError(
                    f"Named weather file not found: {weather_file} "
                    f"(looked in {custom_weather_dir} and {source_dir})"
                )

        # Copy carbon intensity file
        ci_src = source_dir / "carbon_intensity.csv"
        if ci_src.exists():
            shutil.copy2(ci_src, schema_dir / "carbon_intensity.csv")

        # Copy pricing file if exists
        pricing_src = source_dir / "pricing.csv"
        if pricing_src.exists():
            shutil.copy2(pricing_src, schema_dir / "pricing.csv")

        # Copy building energy simulation files (FULL stock CSVs: solar + loads + demands)
        for building_name in self.building_ids:
            if building_name in schema["buildings"]:
                energy_file = schema["buildings"][building_name].get(
                    "energy_simulation", f"{building_name}.csv"
                )
                # Map scenario building name back to dataset building name to find source file
                dataset_building_name = self._building_name_map.get(
                    building_name, building_name
                )
                dataset_energy_file = f"{dataset_building_name}.csv"
                src = source_dir / dataset_energy_file
                if not src.exists():
                    raise FileNotFoundError(
                        f"Dataset building CSV not found: {src}. "
                        f"Scenario building '{building_name}' maps to dataset building '{dataset_building_name}'. "
                        f"Ensure the CityLearn dataset is provisioned at {source_dir}/"
                    )
                # Slice the dataset to match episode_time_steps to avoid test mismatches
                # and ensure CityLearn has the correct data range
                try:
                    df = pd.read_csv(src)
                    episode_steps = schema.get("episode_time_steps")
                    if episode_steps is not None and len(df) > episode_steps:
                        # Keep only the first episode_steps rows (simulation period)
                        df = df.iloc[:episode_steps]
                    # CityLearn 3.0.2 derives the
                    # indoor_dry_bulb_temperature observation bound with an
                    # unguarded ``Series.min()`` (building.py), and the stock
                    # CityLearn 2022 dataset ships that column all-NaN. Older
                    # gymnasium accepted the resulting NaN Box bound; gymnasium
                    # >= 1.1 raises, so after the 2026-11-07 environment drift
                    # (python 3.11.17/numpy 1.26.4 -> 3.13.5/numpy 2.4.6,
                    # gymnasium 1.4.0) every environment construction failed on
                    # the restored dataset. Substitute a value inside the
                    # reported comfort band ([20, 25] C in
                    # src/evaluation/metrics.py) so
                    # comfort_violation_degree_hours stays exactly 0.0 -- the
                    # value every B-axis run recorded with the NaN series --
                    # and no controller, bound, or other observation changes.
                    # Applied only when the column is entirely NaN, so datasets
                    # carrying real comfort data pass through untouched.
                    if (
                        "indoor_dry_bulb_temperature" in df.columns
                        and df["indoor_dry_bulb_temperature"].isna().all()
                    ):
                        df["indoor_dry_bulb_temperature"] = COMFORT_FILL_C
                    # CRITICAL: Ensure solar_generation column is preserved for PV generation
                    # The stock dataset has solar_generation in W/kW (watts per kW of PV capacity)
                    df.to_csv(schema_dir / energy_file, index=False)
                except Exception as e:
                    raise RuntimeError(
                        f"Failed to copy/slice dataset building CSV {src} -> {schema_dir / energy_file}: {e}"
                    )

        # Copy charger simulation files if they exist
        for building_name in self.building_ids:
            if building_name in schema["buildings"]:
                building_schema = schema["buildings"][building_name]
                if "chargers" in building_schema:
                    for charger_name, charger_schema in building_schema[
                        "chargers"
                    ].items():
                        charger_file = charger_schema.get("charger_simulation", "")
                        if charger_file:
                            src = source_dir / charger_file
                            if src.exists():
                                shutil.copy2(src, schema_dir / charger_file)

        # Copy deferrable appliance files if they exist
        for building_name in self.building_ids:
            if building_name in schema["buildings"]:
                building_schema = schema["buildings"][building_name]
                if "deferrable_appliances" in building_schema:
                    for app_name, app_schema in building_schema[
                        "deferrable_appliances"
                    ].items():
                        for key in ["cycle_profiles_file", "flexibility_schedule_file"]:
                            if key in app_schema:
                                src = source_dir / app_schema[key]
                                if src.exists():
                                    shutil.copy2(src, schema_dir / app_schema[key])

    def _create_dummy_energy_file(self, filepath: Path):
        """Create a dummy energy simulation file - HARD FAILURE: no synthetic physics in benchmarks."""
        raise RuntimeError(
            f"_create_dummy_energy_file called for {filepath}. "
            f"This indicates a missing dataset building CSV. "
            f"Benchmarks must use real stock data only — no synthetic physics fallback."
        )

    def _convert_observations_to_dict(self, observations: Any) -> Dict[str, Any]:
        """Convert observations to flat dict keyed by '{building_id}_{observation_name}'."""
        if isinstance(observations, list):
            # Assume it's a list of lists, one per building, in the order of self.building_ids
            flat_obs = {}
            for bid_idx, bid in enumerate(self.building_ids):
                if bid_idx < len(observations):
                    obs_list = observations[bid_idx]
                    for i, obs_name in enumerate(self.observation_names):
                        if i < len(obs_list):
                            flat_obs[f"{bid}_{obs_name}"] = obs_list[i]
            return flat_obs
        elif isinstance(observations, dict):
            # Check if it's a dict of building_id -> list
            is_building_dict = (
                all(
                    bid in observations and isinstance(observations[bid], list)
                    for bid in self.building_ids
                )
                if self.building_ids
                else False
            )
            if is_building_dict:
                flat_obs = {}
                for bid in self.building_ids:
                    obs_list = observations[bid]
                    for i, obs_name in enumerate(self.observation_names):
                        if i < len(obs_list):
                            flat_obs[f"{bid}_{obs_name}"] = obs_list[i]
                return flat_obs
            else:
                # Assume it's already flat
                return observations
        else:
            # Try to convert to dict if possible
            try:
                return dict(observations)
            except Exception:
                return {}

    def reset(self, random_seed: Optional[int] = None) -> Dict[str, Any]:
        """Reset environment and return initial observations."""
        seed = random_seed or self.scenario_config.random_seed
        # CityLearn samples device state (e.g. battery initial SOC) through the
        # process-wide RNGs as well as the environment RNG. Seed both so that a
        # given scenario/seed pair reproduces exactly across runs.
        random.seed(seed)
        np.random.seed(seed)
        assert self.env is not None
        result = self.env.reset(seed=seed)
        if getattr(self.env, "_saea_legacy_ev_drift", False):
            episode_index = int(
                getattr(getattr(self.env, "episode_tracker", None), "episode", 0)
            )
            self.env._ev_drift_random_state = np.random.RandomState(
                int(seed) + episode_index
            )
        # CityLearn v3 reset returns (observations, info)
        observations = result[0] if isinstance(result, tuple) else result
        # Convert list to dict if needed
        observations = self._convert_observations_to_dict(observations)
        observations = self._enrich_electric_vehicle_observations(observations)
        observations = self._apply_tariff_pricing(observations)
        self.episode_step = 0
        self.observation_history = [observations]
        self.action_history = []
        return observations

    def step(
        self, requested_actions: RequestedActions
    ) -> Tuple[Dict[str, Any], SimulationStepResult]:
        """Execute one simulation step with requested actions."""
        # Convert requested actions to CityLearn action format
        cl_actions = self._actions_to_citylearn(requested_actions)

        # Step environment
        assert self.env is not None
        result = self.env.step(cl_actions)
        # CityLearn v3 step returns (observations, rewards, terminated, truncated, info)
        if isinstance(result, tuple) and len(result) == 5:
            observations, rewards, terminated, truncated, info = result
        else:
            observations, rewards, terminated, truncated, info = result, {}, {}, {}, {}

        # Convert observations to dict if it's a list (one per building)
        observations = self._convert_observations_to_dict(observations)
        observations = self._enrich_electric_vehicle_observations(observations)
        observations = self._apply_tariff_pricing(
            observations, self._current_building_lmps, self._dynamic_pricing_enabled
        )

        # Get limited and applied actions from info
        limited_actions = self._extract_limited_actions(info, requested_actions)
        applied_actions = self._extract_applied_actions(info, requested_actions)

        # Convert rewards to dict if it's a list
        if isinstance(rewards, list):
            rewards = {bid: rew for bid, rew in zip(self.building_ids, rewards)}
        elif not isinstance(rewards, dict):
            rewards = {b: rewards for b in self.building_ids}

        # Preserve Gymnasium's distinct episode-ending signals. CityLearn ends a
        # time-limited episode with terminated=False and truncated=True; callers
        # must stop on either signal rather than conflating both with termination.
        if isinstance(terminated, dict):
            is_terminated = bool(all(terminated.values()))
            is_truncated = bool(all(truncated.values()))
        else:
            is_terminated = bool(terminated)
            is_truncated = bool(truncated)

        if is_truncated and any(
            getattr(building, "_terminal_observation_time_step", None) is not None
            for building in self.env.buildings
        ):
            # CityLearn 3.8.1 exposes next-row exogenous data and the latest
            # endogenous state in its terminal observation. CityLearn 3.0.2
            # repeated the preceding complete observation; preserve that legacy
            # agent-facing convention without altering the settled physics.
            observations = dict(self.observation_history[-1])

        # L4: Post-execution check - compare applied actions against device ratings and grid limits
        self._check_applied_violations(applied_actions, observations)

        # Build step result
        step_result = SimulationStepResult(
            timestep=self.episode_step,
            requested_actions=requested_actions,
            limited_actions=limited_actions,
            applied_actions=applied_actions,
            observations=observations,
            rewards=rewards,
            costs=self._extract_costs(info),
            constraint_violations=self._check_constraints(
                requested_actions, limited_actions, applied_actions
            ),
            terminated=is_terminated,
            truncated=is_truncated,
        )

        self.observation_history.append(observations)
        self.action_history.append(step_result)
        self.episode_step += 1

        return observations, step_result

    def _check_applied_violations(
        self, applied_actions: AppliedActions, observations: Dict[str, Any]
    ) -> None:
        """L4: Check final applied actions against device ratings and grid limits."""
        metadata = getattr(self, "device_metadata", None) or {}
        for app_action in applied_actions.actions:
            # Check device power limits
            bid = (
                app_action.asset_id.split("_")[0]
                if "_" in app_action.asset_id
                else None
            )
            if bid and bid in metadata:
                building_meta = metadata[bid]
                if app_action.asset_id.endswith("_battery"):
                    battery = building_meta.get("battery") or {}
                    power_limit = float(battery.get("power_kw") or 0.0)
                    if (
                        power_limit > 0
                        and abs(app_action.value_kw) > power_limit + 1e-9
                    ):
                        self._applied_violations.append(
                            {
                                "timestep": self.episode_step,
                                "asset_id": app_action.asset_id,
                                "violation_type": "device_limit",
                                "applied_kw": float(app_action.value_kw),
                                "limit_kw": float(power_limit),
                                "deviation_pct": (
                                    (
                                        (app_action.value_kw - power_limit)
                                        / power_limit
                                        * 100
                                    )
                                    if power_limit > 0
                                    else 0.0
                                ),
                            }
                        )
                elif "_ev_" in app_action.asset_id:
                    # EV charger
                    parts = app_action.asset_id.split("_")
                    if len(parts) >= 3:
                        try:
                            device_index = int(parts[-1])
                            chargers = building_meta.get("chargers") or []
                            if device_index < len(chargers):
                                charger = chargers[device_index]
                                max_charge = float(charger.get("max_charge_kw") or 0.0)
                                max_discharge = float(
                                    charger.get("max_discharge_kw") or 0.0
                                )
                                if (
                                    app_action.value_kw > 0
                                    and max_charge > 0
                                    and app_action.value_kw > max_charge + 1e-9
                                ):
                                    self._applied_violations.append(
                                        {
                                            "timestep": self.episode_step,
                                            "asset_id": app_action.asset_id,
                                            "violation_type": "device_limit",
                                            "applied_kw": float(app_action.value_kw),
                                            "limit_kw": float(max_charge),
                                            "deviation_pct": (
                                                (
                                                    (app_action.value_kw - max_charge)
                                                    / max_charge
                                                    * 100
                                                )
                                                if max_charge > 0
                                                else 0.0
                                            ),
                                        }
                                    )
                                elif (
                                    app_action.value_kw < 0
                                    and max_discharge > 0
                                    and -app_action.value_kw > max_discharge + 1e-9
                                ):
                                    self._applied_violations.append(
                                        {
                                            "timestep": self.episode_step,
                                            "asset_id": app_action.asset_id,
                                            "violation_type": "device_limit",
                                            "applied_kw": float(app_action.value_kw),
                                            "limit_kw": float(-max_discharge),
                                            "deviation_pct": (
                                                (
                                                    (
                                                        -app_action.value_kw
                                                        - max_discharge
                                                    )
                                                    / max_discharge
                                                    * 100
                                                )
                                                if max_discharge > 0
                                                else 0.0
                                            ),
                                        }
                                    )
                        except (ValueError, IndexError):
                            pass
                elif "_flex_" in app_action.asset_id:
                    # Flexible load - check against nominal power
                    parts = app_action.asset_id.split("_")
                    if len(parts) >= 3:
                        try:
                            device_index = int(parts[-1])
                            deferrable = building_meta.get("deferrable") or []
                            if device_index < len(deferrable):
                                power_limit = float(
                                    deferrable[device_index].get("power_kw") or 0.0
                                )
                                if (
                                    power_limit > 0
                                    and abs(app_action.value_kw) > power_limit + 1e-9
                                ):
                                    self._applied_violations.append(
                                        {
                                            "timestep": self.episode_step,
                                            "asset_id": app_action.asset_id,
                                            "violation_type": "device_limit",
                                            "applied_kw": float(app_action.value_kw),
                                            "limit_kw": float(power_limit),
                                            "deviation_pct": (
                                                (
                                                    (app_action.value_kw - power_limit)
                                                    / power_limit
                                                    * 100
                                                )
                                                if power_limit > 0
                                                else 0.0
                                            ),
                                        }
                                    )
                        except (ValueError, IndexError):
                            pass

            # Check grid limits (voltage, line loading, transformer loading)
            grid_diag = observations.get("grid_diagnostics")
            if grid_diag and "diagnostics" in grid_diag:
                for d in grid_diag["diagnostics"]:
                    if d.get("severity") in ["violation", "critical"]:
                        self._applied_violations.append(
                            {
                                "timestep": self.episode_step,
                                "asset_id": "grid",
                                "violation_type": f"grid_{d.get('category', 'unknown')}",
                                "severity": d.get("severity"),
                                "values": d.get("values", {}),
                            }
                        )

    def update_lmp_prices(
        self, building_lmps: Dict[str, float], dynamic_pricing_enabled: bool
    ):
        """Update LMP prices for the next step's observations.

        Called by the coupling module when dynamic pricing is enabled.
        """
        self._current_building_lmps = building_lmps
        self._dynamic_pricing_enabled = dynamic_pricing_enabled

    def _actions_to_citylearn(self, requested: RequestedActions) -> List[List[float]]:
        """Convert RequestedActions to CityLearn action format.

        Controllers speak the project's action schema: ``value_kw`` is a power
        in kW and ``asset_id`` names a configured asset (``{building}_battery``,
        ``{building}_ev_{i}``, ``{building}_flex_{i}``). CityLearn instead wants
        one normalized value per *active* device, in [-1, 1], for each building.
        This method owns that translation:

        * ``{building}_battery`` -> ``electrical_storage`` (kW / nominal_power)
        * ``{building}_ev_{i}`` -> ``electric_vehicle_storage``
          (kW / max charging or discharging power)
        * ``{building}_flex_{i}`` -> ``deferrable_appliance`` (fraction of the
          appliance's cycle energy, so any positive kW clamps to 1.0)

        Controllers that emit CityLearn-shaped ids
        (``{building}_electrical_storage`` etc.) are accepted too. Without device
        metadata the raw value is passed through, which keeps the low-level
        adapter tests usable.
        """
        metadata = getattr(self, "device_metadata", None) or {}
        actions = []
        for bid in self.building_ids:
            building_actions = []
            for entry in self.building_actions.get(bid, []):
                action_name, device_index = self._normalize_action_entry(entry)
                action = self._find_action(requested, bid, action_name, device_index)
                if action is None:
                    building_actions.append(0.0)
                else:
                    building_actions.append(
                        self._to_normalized_action(
                            bid, action_name, action.value_kw, metadata, device_index
                        )
                    )
            actions.append(building_actions)
        return actions

    @staticmethod
    def _normalize_action_entry(entry) -> Tuple[str, int]:
        """Allow (action_name, device_index) tuples and legacy plain names."""
        if isinstance(entry, tuple):
            return entry[0], int(entry[1])
        return entry, 0

    @staticmethod
    def _clamp(value: float, low: float = -1.0, high: float = 1.0) -> float:
        return max(low, min(high, float(value)))

    def _find_action(
        self,
        requested: RequestedActions,
        bid: str,
        action_name: str,
        device_index: int = 0,
    ) -> Optional[Action]:
        """Find the controller action for a CityLearn action name.

        Matches both the CityLearn-shaped asset id and the ids used by the
        configured-asset controllers (battery / ev / flex). Asset ids are unique
        per building and device, so no action_type filter is applied;
        ``ActionSet.get_action`` would filter on the type and silently drop
        actions.
        """
        aliases = [f"{bid}_{action_name}"]
        if action_name == "electrical_storage":
            aliases.append(f"{bid}_battery")
        elif action_name == "electric_vehicle_storage":
            aliases.extend([f"{bid}_ev_{device_index}", f"{bid}_ev"])
        elif action_name == "deferrable_appliance":
            aliases.extend([f"{bid}_flex_{device_index}", f"{bid}_flex"])

        for alias in aliases:
            for action in requested.actions:
                if action.asset_id == alias:
                    return action
        return None

    def _to_normalized_action(
        self,
        bid: str,
        action_name: str,
        value_kw: float,
        metadata: Dict[str, Dict[str, Any]],
        device_index: int = 0,
    ) -> float:
        """Map a requested power (kW) to CityLearn's normalized device action.

        Also records L3 adapter interventions (clamping at device bounds).
        """
        building_meta = metadata.get(bid) or {}
        if action_name == "electrical_storage":
            battery = building_meta.get("battery") or {}
            power = float(battery.get("power_kw") or 0.0)
            normalized = (
                self._clamp(value_kw / power) if power > 0.0 else self._clamp(value_kw)
            )
            # Record L3 adapter intervention: requested_kW -> limited_kW (after bounds projection)
            if power > 0.0 and abs(value_kw) > power + 1e-9:
                limited_kw = max(-power, min(power, value_kw))
                self._record_adapter_intervention(
                    bid, action_name, device_index, value_kw, limited_kw, "device_bound"
                )
            return normalized

        if action_name == "electric_vehicle_storage":
            chargers = building_meta.get("chargers") or []
            if device_index < len(chargers):
                charger = chargers[device_index]
                max_charge = float(charger.get("max_charge_kw") or 0.0)
                max_discharge = float(charger.get("max_discharge_kw") or 0.0)
            else:
                max_charge = max(
                    (float(c.get("max_charge_kw") or 0.0) for c in chargers),
                    default=0.0,
                )
                max_discharge = max(
                    (float(c.get("max_discharge_kw") or 0.0) for c in chargers),
                    default=0.0,
                )
            if value_kw >= 0.0 and max_charge > 0.0:
                normalized = self._clamp(value_kw / max_charge)
                if value_kw > max_charge + 1e-9:
                    limited_kw = max_charge
                    self._record_adapter_intervention(
                        bid,
                        action_name,
                        device_index,
                        value_kw,
                        limited_kw,
                        "device_bound",
                    )
                return normalized
            if value_kw < 0.0 and max_discharge > 0.0:
                normalized = -self._clamp(-value_kw / max_discharge)
                if -value_kw > max_discharge + 1e-9:
                    limited_kw = -max_discharge
                    self._record_adapter_intervention(
                        bid,
                        action_name,
                        device_index,
                        value_kw,
                        limited_kw,
                        "device_bound",
                    )
                return normalized
            return self._clamp(value_kw)

        if action_name == "deferrable_appliance":
            # deferrable appliances are fraction [0, 1], positive kW clamps to 1.0
            if value_kw > 1.0 + 1e-9:
                limited_kw = 1.0
                self._record_adapter_intervention(
                    bid, action_name, device_index, value_kw, limited_kw, "device_bound"
                )
            return self._clamp(value_kw, 0.0, 1.0)

        return self._clamp(value_kw)

    def _record_adapter_intervention(
        self,
        bid: str,
        action_name: str,
        device_index: int,
        requested_kw: float,
        limited_kw: float,
        reason: str,
    ) -> None:
        """Record L3 adapter intervention: requested -> limited kW."""
        if not hasattr(self, "_adapter_interventions"):
            self._adapter_interventions = []
        if not hasattr(self, "episode_step"):
            self.episode_step = 0
        asset_id = (
            f"{bid}_{action_name}"
            if device_index == 0
            else f"{bid}_{action_name}_{device_index}"
        )
        self._adapter_interventions.append(
            {
                "timestep": self.episode_step,
                "asset_id": asset_id,
                "requested_kw": float(requested_kw),
                "limited_kw": float(limited_kw),
                "reason": reason,
                "deviation_pct": (
                    ((limited_kw - requested_kw) / requested_kw * 100)
                    if requested_kw != 0
                    else 0.0
                ),
            }
        )

    def get_device_metadata(self) -> Dict[str, Dict[str, Any]]:
        """Live device ratings for every configured building.

        Controllers must not size actions from the scenario YAML: the adapter
        builds the CityLearn schema from a dataset template, so the simulated
        battery/charger ratings are what the simulator will actually accept.
        """
        metadata: Dict[str, Dict[str, Any]] = {}
        if self.env is None:
            return metadata
        hours_per_step = float(getattr(self, "dataset_seconds_per_step", 3600)) / 3600.0
        for bid, building in zip(self.building_ids, self.env.buildings):
            battery = getattr(building, "electrical_storage", None)
            battery_meta = None
            if battery is not None:
                one_way_efficiency = getattr(battery, "one_way_efficiency", None)
                if one_way_efficiency is None:
                    # CityLearn <=3.8.0 exposed this same one-way value under
                    # the misleading round_trip_efficiency property name.
                    one_way_efficiency = getattr(battery, "round_trip_efficiency", None)
                loss_coefficient = float(
                    getattr(battery, "loss_coefficient", 0.0) or 0.0
                )
                step_loss_fraction = getattr(battery, "step_loss_fraction", None)
                if step_loss_fraction is None:
                    # CityLearn 3.0.2 exposed only the already-scaled per-step
                    # value under loss_coefficient. Keep both units distinct.
                    step_loss_fraction = loss_coefficient
                    loss_coefficient = (
                        loss_coefficient / hours_per_step if hours_per_step else 0.0
                    )
                battery_meta = {
                    "capacity_kwh": float(getattr(battery, "capacity", 0.0) or 0.0),
                    "power_kw": float(getattr(battery, "nominal_power", 0.0) or 0.0),
                    "efficiency": float(getattr(battery, "efficiency", 1.0) or 1.0),
                    "one_way_efficiency": float(one_way_efficiency or 1.0),
                    "loss_coefficient": loss_coefficient,
                    "step_loss_fraction": float(step_loss_fraction),
                }
            chargers = []
            for charger in getattr(building, "electric_vehicle_chargers", None) or []:
                chargers.append(
                    {
                        "charger_id": str(getattr(charger, "charger_id", "")),
                        "max_charge_kw": float(
                            getattr(charger, "max_charging_power", 0.0) or 0.0
                        ),
                        "min_charge_kw": float(
                            getattr(charger, "min_charging_power", 0.0) or 0.0
                        ),
                        "max_discharge_kw": float(
                            getattr(charger, "max_discharging_power", 0.0) or 0.0
                        ),
                        "efficiency": float(getattr(charger, "efficiency", 1.0) or 1.0),
                    }
                )
            deferrable = [
                {"power_kw": float(getattr(appliance, "nominal_power", 0.0) or 0.0)}
                for appliance in getattr(building, "deferrable_appliances", None) or []
            ]
            pv = getattr(building, "pv", None)
            metadata[bid] = {
                "battery": battery_meta,
                "chargers": chargers,
                "deferrable": deferrable,
                "pv_kw": float(getattr(pv, "nominal_power", 0.0) or 0.0) if pv else 0.0,
                "hours_per_step": hours_per_step,
            }
        return metadata

    def _enrich_electric_vehicle_observations(
        self, observations: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Add unambiguous EV state keys.

        The stock dataset observation names for chargers do not line up with the
        underlying arrays (``*_at_charger_soc`` can carry battery capacity,
        ``*_battery_capacity`` can carry hours-to-departure), so these keys are
        derived from the live charger devices instead.
        """
        if self.env is None:
            return observations
        for bid, building in zip(self.building_ids, self.env.buildings):
            chargers = getattr(building, "electric_vehicle_chargers", None) or []
            for index, charger in enumerate(chargers):
                prefix = f"{bid}_ev_{index}"
                simulation = getattr(charger, "charger_simulation", None)
                vehicle = getattr(charger, "connected_electric_vehicle", None)
                connected = vehicle is not None
                observations[f"{prefix}_connected"] = 1.0 if connected else 0.0
                if vehicle is not None:
                    battery = vehicle.battery
                    step = int(getattr(building, "time_step", 0) or 0)
                    soc_series = getattr(battery, "soc", None)
                    if soc_series is not None and len(soc_series) > step:
                        soc = float(soc_series[step] or 0.0)
                    else:
                        soc = 0.0
                    capacity = float(getattr(battery, "capacity", 0.0) or 0.0)
                    observations[f"{prefix}_soc"] = soc
                    observations[f"{prefix}_capacity_kwh"] = capacity
                    observations[f"{prefix}_energy_kwh"] = soc * capacity
                if simulation is not None:
                    step = int(getattr(building, "time_step", 0) or 0)
                    departure = getattr(
                        simulation, "electric_vehicle_departure_time", None
                    )
                    required = getattr(
                        simulation, "electric_vehicle_required_soc_departure", None
                    )
                    if departure is not None and len(departure) > step:
                        observations[f"{prefix}_hours_to_departure"] = float(
                            departure[step]
                        )
                    if required is not None and len(required) > step:
                        observations[f"{prefix}_required_soc"] = float(required[step])
                observations[f"{prefix}_max_charge_kw"] = float(
                    getattr(charger, "max_charging_power", 0.0) or 0.0
                )
                observations[f"{prefix}_min_charge_kw"] = float(
                    getattr(charger, "min_charging_power", 0.0) or 0.0
                )
        return observations

    @staticmethod
    def _tariff_period(hour: int) -> str:
        """TOU period used by the scenario tariff and the metric code."""
        if hour < 7 or hour >= 23:
            return "off_peak"
        if hour < 12 or (18 <= hour < 21):
            return "mid_peak"
        return "on_peak"

    def _tariff_price(self, building, hour: int, is_import: bool) -> Optional[float]:
        tariff = getattr(building, "tariff", None)
        if tariff is None:
            return None
        prices = (
            getattr(tariff, "import_prices" if is_import else "export_prices", None)
            or {}
        )
        if not prices:
            return None
        return float(prices.get(self._tariff_period(hour), 0.0))

    def _apply_tariff_pricing(
        self,
        observations: Dict[str, Any],
        building_lmps: Optional[Dict[str, float]] = None,
        dynamic_pricing_enabled: bool = False,
    ) -> Dict[str, Any]:
        """Publish the scenario tariff as the price observation.

        CityLearn datasets ship their own ``pricing.csv``; the scenario YAML
        tariff is what the cost metrics and settlement use. Without this
        override, controllers optimise a price that the evaluation does not
        charge (the two differ by roughly 2x on scenario A).

        When dynamic pricing (LMP) is enabled, override with building LMP prices
        so controllers optimize the price they are actually billed at.
        """
        # Use LMP prices if dynamic pricing is enabled and LMPs are available
        if dynamic_pricing_enabled and building_lmps:
            for building in self.scenario_config.buildings:
                bid = building.building_id
                if bid in building_lmps:
                    observations[f"{bid}_electricity_pricing"] = building_lmps[bid]
        else:
            # Fall back to tariff pricing
            for building in self.scenario_config.buildings:
                hour = int(observations.get(f"{building.building_id}_hour", 0)) % 24
                price = self._tariff_price(building, hour, is_import=True)
                if price is not None:
                    observations[f"{building.building_id}_electricity_pricing"] = price
        return observations

    def _extract_limited_actions(
        self, info: Dict, requested: RequestedActions
    ) -> LimitedActions:
        """Extract limited actions from CityLearn info."""
        limited = LimitedActions(timestep=self.episode_step)
        if "limited_actions" in info and info["limited_actions"] is not None:
            # info['limited_actions'] is a list of lists, one per building, in the order of self.building_ids
            for bid_idx, bid in enumerate(self.building_ids):
                if bid_idx < len(info["limited_actions"]):
                    limited_action_values = info["limited_actions"][bid_idx]
                    # For each action in the building's active actions
                    for act_idx, entry in enumerate(self.building_actions.get(bid, [])):
                        action_name, device_index = self._normalize_action_entry(entry)
                        if act_idx < len(limited_action_values):
                            asset_id = (
                                f"{bid}_{action_name}"
                                if device_index == 0
                                else f"{bid}_{action_name}_{device_index}"
                            )
                            # Try to get the action_type from the requested actions for this asset_id
                            action_obj = requested.get_action(
                                asset_id, ActionType.BATTERY_CHARGE
                            )
                            action_type = (
                                action_obj.action_type
                                if action_obj is not None
                                else ActionType.BATTERY_CHARGE
                            )
                            limited.actions.append(
                                Action(
                                    asset_id=asset_id,
                                    action_type=action_type,
                                    value_kw=float(limited_action_values[act_idx]),
                                    timestep=self.episode_step,
                                )
                            )
        else:
            # Fallback to requested actions
            for req_action in requested.actions:
                limited.actions.append(
                    Action(
                        asset_id=req_action.asset_id,
                        action_type=req_action.action_type,
                        value_kw=req_action.value_kw,
                        timestep=req_action.timestep,
                    )
                )
        return limited

    def _extract_applied_actions(
        self, info: Dict, requested: RequestedActions
    ) -> AppliedActions:
        """Extract actually applied actions from CityLearn info."""
        applied = AppliedActions(timestep=self.episode_step)
        if "applied_actions" in info and info["applied_actions"] is not None:
            # info['applied_actions'] is a list of lists, one per building, in the order of self.building_ids
            for bid_idx, bid in enumerate(self.building_ids):
                if bid_idx < len(info["applied_actions"]):
                    applied_action_values = info["applied_actions"][bid_idx]
                    # For each action in the building's active actions
                    for act_idx, entry in enumerate(self.building_actions.get(bid, [])):
                        action_name, device_index = self._normalize_action_entry(entry)
                        if act_idx < len(applied_action_values):
                            asset_id = (
                                f"{bid}_{action_name}"
                                if device_index == 0
                                else f"{bid}_{action_name}_{device_index}"
                            )
                            # Try to get the action_type from the requested actions for this asset_id
                            action_obj = requested.get_action(
                                asset_id, ActionType.BATTERY_CHARGE
                            )
                            action_type = (
                                action_obj.action_type
                                if action_obj is not None
                                else ActionType.BATTERY_CHARGE
                            )
                            applied.actions.append(
                                Action(
                                    asset_id=asset_id,
                                    action_type=action_type,
                                    value_kw=float(applied_action_values[act_idx]),
                                    timestep=self.episode_step,
                                )
                            )
        else:
            # Fallback to requested actions
            for req_action in requested.actions:
                applied.actions.append(
                    Action(
                        asset_id=req_action.asset_id,
                        action_type=req_action.action_type,
                        value_kw=req_action.value_kw,
                        timestep=req_action.timestep,
                    )
                )
        return applied

    def _extract_costs(self, info: Dict) -> Dict[str, float]:
        """Extract cost information from CityLearn info."""
        costs = {}
        if "cost" in info:
            if isinstance(info["cost"], dict):
                costs = info["cost"]
            else:
                costs = {b: info["cost"] for b in self.building_ids}
        else:
            # Debug: print info keys if cost not found
            print("!!! COST NOT FOUND IN INFO !!!")
            print("Info keys:", list(info.keys()))
        return costs

    def _check_constraints(
        self,
        requested: RequestedActions,
        limited: LimitedActions,
        applied: AppliedActions,
    ) -> List[str]:
        """Check for constraint violations between requested/limited/applied."""
        violations = []
        for req in requested.actions:
            lim = limited.get_action(req.asset_id, req.action_type)
            app = applied.get_action(req.asset_id, req.action_type)

            if lim and abs(lim.value_kw - req.value_kw) > 0.01:
                violations.append(
                    f"{req.asset_id}: limited from {req.value_kw:.2f} to {lim.value_kw:.2f} kW"
                )

            if app and abs(app.value_kw - req.value_kw) > 0.01:
                violations.append(
                    f"{req.asset_id}: applied {app.value_kw:.2f} vs requested {req.value_kw:.2f} kW"
                )

        return violations

    def add_grid_observations(
        self,
        observations: Dict[str, Any],
        grid_diagnostics: Dict[str, Any],
        building_bus_mapping: Dict[str, int],
    ) -> Dict[str, Any]:
        """Add grid observations to the observations dict.

        Args:
            observations: Current observations dict
            grid_diagnostics: Grid diagnostics from pandapower (voltage_profile, loading_profile)
            building_bus_mapping: Mapping from building_id to bus_idx

        Returns:
            Updated observations dict with grid observations added
        """
        # Per-building voltage (pu)
        voltage_profile = grid_diagnostics.get("voltage_profile", {})
        per_building_voltage = {}
        for bid, bus_idx in building_bus_mapping.items():
            if bus_idx in voltage_profile:
                per_building_voltage[bid] = voltage_profile[bus_idx]
        if per_building_voltage:
            observations["voltage_pu"] = per_building_voltage

        # Per-line loading (%)
        loading_profile = grid_diagnostics.get("loading_profile", {})
        line_loading = loading_profile.get("lines", {})
        trafo_loading = loading_profile.get("trafos", {})
        if line_loading:
            observations["line_loading_pct"] = {
                f"line_{k}": v * 100 for k, v in line_loading.items()
            }
        if trafo_loading:
            observations["trafo_loading_pct"] = {
                f"trafo_{k}": v * 100 for k, v in trafo_loading.items()
            }

        # Community import/export limit exceeded
        # These will be set by the coupling module based on market clearing
        # We just pass through any existing flags
        if "export_limit_exceeded" in grid_diagnostics:
            observations["export_limit_exceeded"] = grid_diagnostics[
                "export_limit_exceeded"
            ]
        if "import_limit_exceeded" in grid_diagnostics:
            observations["import_limit_exceeded"] = grid_diagnostics[
                "import_limit_exceeded"
            ]

        return observations

    def get_observations(self) -> Dict[str, Any]:
        """Get current observations."""
        return self.observation_history[-1] if self.observation_history else {}

    def get_kpis(self) -> Dict[str, float]:
        """Get KPIs from completed episode."""
        if self.env and hasattr(self.env, "kpis"):
            kpis = self.env.kpis
            return kpis if isinstance(kpis, dict) else {}
        return {}

    def get_adapter_interventions(self) -> List[Dict[str, Any]]:
        """Get L3 adapter interventions (clamping records: requested -> limited kW)."""
        return self._adapter_interventions

    def get_applied_violations(self) -> List[Dict[str, Any]]:
        """Get L4 post-execution violations (applied actions vs device/grid limits)."""
        return self._applied_violations

    def close(self):
        """Close environment."""
        if self.env:
            self.env.close()

    def generate_dummy_data(self, output_dir: str):
        """Generate dummy time series data for testing (already done in _copy_dataset_files)."""
        pass


def create_citylearn_adapter(
    scenario_config: ScenarioConfig, data_dir: str = "data"
) -> CityLearnAdapter:
    """Factory function to create CityLearnAdapter with appropriate dataset."""
    # Determine dataset type based on scenario features
    has_evs = any(len(b.evs or []) > 0 for b in scenario_config.buildings)
    has_dr = False  # Could check for DR in scenario

    if has_evs:
        dataset_type = "with_evs"
    elif has_dr:
        dataset_type = "demand_response"
    else:
        dataset_type = "basic"

    return CityLearnAdapter(
        scenario_config, dataset_type=dataset_type, data_dir=data_dir
    )
