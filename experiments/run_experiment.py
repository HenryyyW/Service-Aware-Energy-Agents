"""Experiment runner for service-aware energy agents."""

import json
import yaml
import argparse
import time
import hashlib
import os
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, List, Any

import numpy as np

from src.paths import get_run_output_root
from src.schemas.scenario import (
    ScenarioConfig,
    EnergySharingConfig,
    DynamicPricingConfig,
    get_effective_timestep_minutes,
)
from src.schemas.report import (
    ExperimentResult,
    ExperimentStatus,
    ControllerType,
    KPIResult,
    EnergySharingMetrics,
    MemberSettlementMetrics,
)
from src.simulation import SimulationCoupler
from src.controllers import (
    RuleBasedController,
    BaseController,
    MultiAgentController,
    CentralizedController,
    MPCController,
    QLearningController,
    LLMAgentController,
    LLMVerifiedController,
    DeterministicSafetyController,
)
from src.schemas.action import RequestedActions
from src.evaluation import (
    compute_all_metrics,
    generate_report_plots,
    compute_per_member_metrics,
)

# ---------------------------------------------------------------------------
# Phase 2 pricing regimes (docs/phase2_experiment_plan.md section 4.1).
#
# A regime is an override layer on top of a base scenario config so the same
# base config runs under all three regimes; ``scenario_id`` stays clean so
# paired analysis keys on (scenario, controller, seed). ``pricing_regime`` and
# ``cost_basis`` are recorded in result.json + manifest.json whenever a regime
# is applied (plan section 8: fields written by the runner, no post-processing).
#
# p2p is wireable but SCHEDULE-LATER (plan section 6, M3): the clearing engine
# and matching engine exist, but the invariant suite + settlement-ledger gate
# have not gated a p2p matrix, so no p2p runs are scheduled this phase.
# ---------------------------------------------------------------------------
REGIMES = ("tou_solo", "pool_tou", "lmp", "p2p")


def _sanitize_for_json(obj: Any) -> Any:
    """Recursively convert numpy types to Python native types for JSON serialization.

    This replaces `default=str` which converts numpy scalars to strings.
    Instead, we convert them to proper JSON numbers (float/int).
    """
    if isinstance(obj, (np.integer, np.int64, np.int32, np.int16, np.int8)):
        return int(obj)
    elif isinstance(obj, (np.floating, np.float64, np.float32, np.float16)):
        val = float(obj)
        return val if np.isfinite(val) else None
    elif isinstance(obj, np.bool_):
        return bool(obj)
    elif isinstance(obj, np.ndarray):
        return obj.tolist()
    elif isinstance(obj, dict):
        return {k: _sanitize_for_json(v) for k, v in obj.items()}
    elif isinstance(obj, (list, tuple)):
        return [_sanitize_for_json(v) for v in obj]
    else:
        return obj


def _citylearn_version(value: Any, field: str) -> int:
    """Return a current CityLearn version as an integer, never a float."""
    if isinstance(value, bool) or isinstance(value, float):
        raise ValueError(f"{field} must be integer 2, got {value!r}")
    if isinstance(value, str):
        normalized = value.removeprefix("v")
        if not normalized.isdigit():
            raise ValueError(f"{field} must be integer 2, got {value!r}")
        value = int(normalized)
    if not isinstance(value, (int, np.integer)) or int(value) != 2:
        raise ValueError(f"{field} must be integer 2, got {value!r}")
    return int(value)


def _citylearn_reward_version(reward: Any) -> int:
    """Return the reward contract version of the live CityLearn reward.

    CityLearn 3.8.1 ships one live reward contract version: v2 (the v1 reward
    of CityLearn 3.6.0 was removed in 3.8.1 - see
    ``citylearn/internal/versions.py``). The versioned reward classes expose
    it as ``reward.version`` (``Electric_Vehicles_Reward_Function``,
    ``ComfortReward``). The classes that take no version argument
    (``RewardFunction``, ``MARL``, ``IndependentSACReward``,
    ``SolarPenaltyReward``, ``OutageUnservedEnergyReward``) have a single,
    unversioned definition, so the contract they run under is the release's
    own: 2. The reward CLASS NAME is recorded next to the version, so the
    manifest pins the contract and the class.

    Before 2026-12-06 this raised ``reward_version must be integer 2, got
    None`` for every scenario whose reward class is unversioned, which
    blocked the P1 scenario-authoring leg on 12 of its 16 corpus items: the
    measurement was stopped by the manifest writer, not by the model. The
    other four version fields keep the strict rule unchanged.
    """
    version = getattr(reward, "version", None)
    if version is None:
        members = getattr(reward, "reward_functions", None) or {}
        member_versions = {
            getattr(member, "version", None) for member in members.values()
        }
        if len(member_versions) == 1:
            version = member_versions.pop()
        elif len(member_versions) > 1:
            raise ValueError(
                "reward_version is ambiguous: the per-building reward "
                f"functions report {sorted(str(v) for v in member_versions)}"
            )
    if version is None:
        version = 2
    return _citylearn_version(version, "reward_version")


def _citylearn_manifest_metadata(adapter: Any) -> Dict[str, Any]:
    """Extract the version and storage contract from CityLearn's live metadata."""
    env = getattr(adapter, "env", None)
    if env is None:
        raise ValueError("CityLearn environment is unavailable for manifest provenance")
    metadata = env.get_metadata()
    reward = getattr(env, "reward_function", None)
    reward_version = _citylearn_reward_version(reward)

    versions = {
        "physics_version": _citylearn_version(
            metadata.get("physics_version"), "physics_version"
        ),
        "baseline_version": _citylearn_version(
            metadata.get("baseline_version"), "baseline_version"
        ),
        "random_stream_version": _citylearn_version(
            metadata.get("random_stream_version"), "random_stream_version"
        ),
        "reward_version": reward_version,
        "settlement_version": _citylearn_version(
            (metadata.get("community_market") or {}).get("settlement_version"),
            "settlement_version",
        ),
    }

    device_metadata: Dict[str, Any] = {}
    for building in metadata.get("buildings") or []:
        storage_metadata = {}
        for storage_name in (
            "electrical_storage",
            "cooling_storage",
            "heating_storage",
            "dhw_storage",
        ):
            storage = building.get(storage_name) or {}
            storage_metadata[storage_name] = {
                key: storage.get(key)
                for key in (
                    "one_way_efficiency",
                    "loss_coefficient",
                    "step_loss_fraction",
                )
            }
        device_metadata[str(building.get("name"))] = storage_metadata

    temporal = metadata.get("temporal_reproducibility") or {}
    return {
        **versions,
        "reward_function": metadata.get("reward_function"),
        "storage_loss_units": {
            "loss_coefficient": temporal.get("storage_loss_coefficient"),
            "step_loss_fraction": temporal.get("storage_step_loss_fraction"),
        },
        "device_metadata": device_metadata,
    }


REGIME_COST_BASIS = {
    "tou_solo": "tariff",  # no community pool, static TOU
    "pool_tou": "tariff",  # pool clearing at TOU
    "lmp": "lmp",  # pool clearing at locational prices, billed at LMP
    "p2p": "tariff",  # bilateral trades clear first; residual pool at TOU
}


def apply_pricing_regime(
    scenario_config: ScenarioConfig, regime: str
) -> ScenarioConfig:
    """Apply a pricing regime's energy_sharing/dynamic_pricing overrides in place.

    - ``tou_solo``: no community pool, static TOU (sharing disabled);
    - ``pool_tou``: pool clearing at TOU (``uniform_price``, dynamic pricing off);
    - ``lmp``: pool clearing at locational prices (``lmp`` + dynamic pricing on,
      ``lmp_update_interval_minutes`` forced to the simulation timestep as the
      coupler's validator requires);
    - ``p2p``: bilateral P2P matching, residual clears in the pool
      (SCHEDULE-LATER — see REGIMES above).

    The manifest's ``scenario_config_sha256`` hashes the in-memory config, so
    the overrides are automatically reflected in the run's config hash.
    """
    es = scenario_config.energy_sharing
    if es is None:
        es = EnergySharingConfig()
        scenario_config.energy_sharing = es

    if regime == "tou_solo":
        es.enabled = False
        if es.dynamic_pricing is not None:
            es.dynamic_pricing.enabled = False
    elif regime == "pool_tou":
        es.enabled = True
        es.market_type = "uniform_price"
        if es.dynamic_pricing is not None:
            es.dynamic_pricing.enabled = False
    elif regime == "lmp":
        es.enabled = True
        es.market_type = "lmp"
        dp = (
            es.dynamic_pricing
            if es.dynamic_pricing is not None
            else DynamicPricingConfig()
        )
        dp.enabled = True
        dp.pricing_type = "lmp"
        dp.lmp_update_interval_minutes = scenario_config.timestep_minutes
        es.dynamic_pricing = dp
    elif regime == "p2p":
        es.enabled = True
        es.market_type = "p2p"
    else:  # defensive: argparse choices already restrict this
        raise ValueError(f"Unknown pricing regime: {regime}")
    return scenario_config


class ExperimentRunner:
    """Runs experiments with given scenario and controller."""

    def __init__(
        self,
        scenario_config: ScenarioConfig,
        output_dir: Optional[str] = None,
        run_id: Optional[str] = None,
        pricing_regime: Optional[str] = None,
        cost_basis: Optional[str] = None,
        run_purpose: str = "run",
    ):
        self.scenario_config = scenario_config
        if output_dir is None:
            # Product default: outside the checkout, in the purpose namespace
            # so validation runs can never be mistaken for user runs.
            namespace = "validation" if run_purpose == "validation" else "runs"
            output_dir = str(get_run_output_root() / namespace)
        self.run_purpose = run_purpose
        self.requested_max_steps: Optional[int] = None
        self.steps_executed: int = 0
        self.output_dir = Path(output_dir) / scenario_config.scenario_id
        self.output_dir.mkdir(parents=True, exist_ok=True)
        if run_id is None:
            seed = scenario_config.random_seed
            self.run_id = f"{scenario_config.scenario_id}_{seed}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        else:
            self.run_id = run_id
        self.run_dir = self.output_dir / self.run_id
        self.run_dir.mkdir(parents=True, exist_ok=True)
        # Phase 2 pricing regime bookkeeping (recorded in result.json +
        # manifest.json when a regime is applied; None for phase 1 runs).
        self.pricing_regime = pricing_regime
        self.cost_basis = cost_basis

        self.coupler: Optional[SimulationCoupler] = None
        self.controller: Optional[BaseController] = None
        self.history: List = []
        self.start_time: Optional[float] = None
        self.end_time: Optional[float] = None

    def setup(
        self,
        controller_type: str = "rule_based",
        rl_policy: Optional[str] = None,
        llm_backend: Optional[str] = None,
        llm_model: Optional[str] = None,
        llm_prompt_template: Optional[str] = None,
        llm_max_usd: Optional[float] = None,
        llm_max_latency_ms: Optional[int] = None,
        llm_max_tokens: Optional[int] = None,
    ):
        """Setup simulator and controller."""
        # Create LLM config if using LLM controllers
        llm_config = None
        if controller_type in ("llm_agent", "llm_agent_verified"):
            from src.agents.backend.config import LLMConfig

            llm_config = LLMConfig()
            if llm_backend:
                llm_config._backend_raw = llm_backend
            if llm_model:
                llm_config.model = llm_model
            if llm_prompt_template:
                llm_config.prompt_template_id = llm_prompt_template
            if llm_max_usd is not None:
                llm_config.max_usd = llm_max_usd
            if llm_max_latency_ms is not None:
                llm_config.max_latency_ms = llm_max_latency_ms
            if llm_max_tokens is not None:
                llm_config.max_tokens = llm_max_tokens

        # Create controller FIRST (needed by coupler for grid loop re-dispatch)
        if controller_type == "rule_based":
            self.controller = RuleBasedController(self.scenario_config)
        elif controller_type == "multi_agent":
            self.controller = MultiAgentController(self.scenario_config)
        elif controller_type == "centralized":
            self.controller = CentralizedController(self.scenario_config)
        elif controller_type == "mpc":
            self.controller = MPCController(
                self.scenario_config,
                device_metadata=None,  # Will be set after coupler creation
            )
        elif controller_type in ("rl", "rl_single"):
            if not rl_policy:
                raise ValueError("--rl-policy is required for the rl controller")
            encoder = "lmp" if self.pricing_regime == "lmp" else "base"
            self.controller = QLearningController(
                self.scenario_config,
                policy_path=rl_policy,
                device_metadata=None,  # Will be set after coupler creation
                encoder=encoder,
            )
        elif controller_type in ("llm_agent", "llm_agent_verified"):
            controller_cls = (
                LLMVerifiedController
                if controller_type == "llm_agent_verified"
                else LLMAgentController
            )
            self.controller = controller_cls(
                self.scenario_config,
                device_metadata=None,  # Will be set after coupler creation
                llm_config=llm_config,
            )
        elif controller_type == "deterministic_safety":
            # For deterministic safety, we need a proposer. Default to rule_based.
            # Proposer is passed as constructor arg (not env var only); env var
            # SAEA_DET_SAFETY_PROPOSER selects the proposer type for the runner.
            proposer_type = os.environ.get("SAEA_DET_SAFETY_PROPOSER", "rule_based")
            proposer = self._create_proposer(proposer_type, llm_config)
            self.controller = DeterministicSafetyController(
                self.scenario_config,
                proposer=proposer,
                device_metadata=None,  # Will be set after coupler creation
            )
        else:
            raise ValueError(f"Unknown controller type: {controller_type}")

        # Create coupler (pass controller for grid loop re-dispatch)
        self.coupler = SimulationCoupler(
            self.scenario_config, data_dir="data", controller=self.controller
        )

        # Update controller with device metadata now that coupler exists
        if controller_type == "mpc":
            self.controller.device_metadata = (
                self.coupler.citylearn.get_device_metadata()
            )
        elif controller_type in ("rl", "rl_single"):
            encoder = "lmp" if self.pricing_regime == "lmp" else "base"
            self.controller.device_metadata = (
                self.coupler.citylearn.get_device_metadata()
            )
        elif controller_type in ("llm_agent", "llm_agent_verified"):
            self.controller.device_metadata = (
                self.coupler.citylearn.get_device_metadata()
            )
        elif controller_type == "deterministic_safety":
            self.controller.device_metadata = (
                self.coupler.citylearn.get_device_metadata()
            )
            # Also set on proposer if it has the attribute
            if hasattr(self.controller, "proposer") and self.controller.proposer:
                self.controller.proposer.device_metadata = (
                    self.coupler.citylearn.get_device_metadata()
                )
            # Set adapter reference for stratification recording
            self.controller.set_adapter(self.coupler.citylearn)

    def _create_proposer(
        self, proposer_type: str, llm_config
    ) -> Optional[BaseController]:
        """Create a proposer controller for the deterministic safety wrapper."""
        if proposer_type == "rule_based":
            return RuleBasedController(self.scenario_config)
        elif proposer_type == "llm_agent":
            return LLMAgentController(
                self.scenario_config,
                device_metadata=None,
                llm_config=llm_config,
            )
        elif proposer_type == "llm_agent_verified":
            return LLMVerifiedController(
                self.scenario_config,
                device_metadata=None,
                llm_config=llm_config,
            )
        elif proposer_type == "multi_agent":
            return MultiAgentController(self.scenario_config)
        elif proposer_type == "centralized":
            return CentralizedController(self.scenario_config)
        elif proposer_type == "mpc":
            return MPCController(
                self.scenario_config,
                device_metadata=None,
            )
        elif proposer_type in ("rl", "rl_single"):
            rl_policy = os.environ.get("SAEA_RL_POLICY")
            if not rl_policy:
                raise ValueError(
                    "--rl-policy / SAEA_RL_POLICY required for rl proposer"
                )
            encoder = "lmp" if self.pricing_regime == "lmp" else "base"
            return QLearningController(
                self.scenario_config,
                policy_path=rl_policy,
                device_metadata=None,
                encoder=encoder,
            )
        else:
            raise ValueError(f"Unknown proposer type: {proposer_type}")

    def run(self, max_steps: Optional[int] = None) -> ExperimentResult:
        """Run the experiment."""
        if not self.coupler or not self.controller:
            self.setup()

        self.start_time = time.time()
        # D2: record the requested horizon once, so result/manifest/report can
        # all state the same step basis instead of leaving readers to infer it.
        self.requested_max_steps = max_steps
        print(f"Starting experiment: {self.run_id}")

        # Reset
        assert self.coupler is not None
        observations = self.coupler.reset(random_seed=self.scenario_config.random_seed)

        # Generate dummy data if needed
        data_dir = Path("data") / self.scenario_config.scenario_id
        if not data_dir.exists():
            print("Generating dummy data...")
            assert self.coupler.citylearn is not None
            self.coupler.citylearn.generate_dummy_data(str(data_dir))
            # Re-reset with data
            observations = self.coupler.reset(
                random_seed=self.scenario_config.random_seed
            )

        assert self.controller is not None
        self.controller.reset()
        step = 0
        last_grid_diagnostics = None

        # Fallback tracking: count steps where controller falls back to rule_based behavior
        self.fallback_steps = 0
        self.fallback_reason = None

        # Check if controller has a rule_based fallback
        has_rule_based_fallback = hasattr(self.controller, "_rule_based")

        while True:
            # Get actions from controller (pass grid diagnostics from previous step)
            assert self.controller is not None
            requested_actions = self.controller.get_actions(observations, step)

            # Detect semantic fallback: if controller has rule_based fallback and
            # produces actions identical to what rule_based would produce, mark as fallback
            if has_rule_based_fallback:
                rule_based_actions = self.controller._rule_based.get_actions(
                    observations, step
                )
                if self._actions_equal(requested_actions, rule_based_actions):
                    self.fallback_steps += 1
                    if self.fallback_reason is None:
                        self.fallback_reason = "semantic_fallback_to_rule_based"

            # Step co-simulation
            assert self.coupler is not None
            cosim_result = self.coupler.step(requested_actions)
            self.history.append(cosim_result)

            # Record stratification for deterministic safety controller
            if hasattr(self.controller, "record_adapter_interventions"):
                self.controller.record_adapter_interventions(
                    requested_actions,
                    cosim_result.citylearn_result.limited_actions,
                    cosim_result.citylearn_result.applied_actions,
                )
            if hasattr(self.controller, "record_post_execution_violations"):
                self.controller.record_post_execution_violations(
                    cosim_result.citylearn_result.grid_diagnostics,
                    cosim_result.citylearn_result.observations,
                )

            # Extract grid diagnostics for next step's controller
            last_grid_diagnostics = cosim_result.citylearn_result.grid_diagnostics

            # Update controller with grid diagnostics from this step for next step's action selection
            if hasattr(self.controller, "update_grid_diagnostics"):
                self.controller.update_grid_diagnostics(last_grid_diagnostics)

            # Update controller with simulation observations for state tracking (SOC, etc.)
            if hasattr(self.controller, "update_from_simulation"):
                self.controller.update_from_simulation(observations)

            # Update observations
            observations = cosim_result.citylearn_result.observations
            step += 1

            # Progress
            if step % 100 == 0:
                print(f"  Step {step}...")

            # Check termination from CityLearn
            if cosim_result.terminated or cosim_result.truncated:
                print(f"Episode terminated at step {step}")
                break

            # Check termination
            if max_steps and step >= max_steps:
                print(f"Reached max steps: {max_steps}")
                break

            # Check if all buildings terminated (simplified)
            # In reality, CityLearn would have proper termination
            if step >= self._calculate_max_steps():
                print(f"Completed full episode: {step} steps")
                break

        self.end_time = time.time()
        self.steps_executed = len(self.history)
        assert self.coupler is not None
        self.coupler.close()

        # Compute metrics and generate results
        result = self._create_result()

        # Save results
        self._save_results(result)

        print(f"Experiment completed in {self.end_time - self.start_time:.1f}s")
        return result

    def _actions_equal(
        self, actions_a: RequestedActions, actions_b: RequestedActions
    ) -> bool:
        """Check if two RequestedActions have the same battery actions."""
        actions_a_dict = {
            (a.asset_id, a.action_type): a.value_kw for a in actions_a.actions
        }
        actions_b_dict = {
            (a.asset_id, a.action_type): a.value_kw for a in actions_b.actions
        }

        # Compare battery actions only
        battery_keys_a = {
            k: v for k, v in actions_a_dict.items() if "battery" in k[0].lower()
        }
        battery_keys_b = {
            k: v for k, v in actions_b_dict.items() if "battery" in k[0].lower()
        }

        if battery_keys_a.keys() != battery_keys_b.keys():
            return False

        for key in battery_keys_a:
            if abs(battery_keys_a[key] - battery_keys_b[key]) > 1e-6:
                return False

        return True

    def _calculate_max_steps(self) -> int:
        """Calculate max steps from simulation period."""
        start = self.scenario_config.buildings[0].simulation_start
        end = self.scenario_config.buildings[0].simulation_end
        # Approximate
        days = (datetime.fromisoformat(end) - datetime.fromisoformat(start)).days
        return days * 24 * 60 // get_effective_timestep_minutes(self.scenario_config)

    def _create_result(self) -> ExperimentResult:
        """Create ExperimentResult from history."""
        # Convert history to dict format for metrics
        history_dicts = []
        for h in self.history:
            history_dicts.append(
                {
                    "timestep": h.timestep,
                    "requested_actions": [
                        a.model_dump()
                        for a in h.citylearn_result.requested_actions.actions
                    ],
                    "limited_actions": [
                        a.model_dump()
                        for a in h.citylearn_result.limited_actions.actions
                    ],
                    "applied_actions": [
                        a.model_dump()
                        for a in h.citylearn_result.applied_actions.actions
                    ],
                    "observations": h.citylearn_result.observations,
                    "rewards": h.citylearn_result.rewards,
                    "costs": h.citylearn_result.costs,
                    "constraint_violations": h.citylearn_result.constraint_violations,
                    "grid_diagnostics": h.citylearn_result.grid_diagnostics,
                    # E1/E2 instrumentation: adapter interventions and applied violations
                    "adapter_interventions": getattr(
                        self.coupler.citylearn, "get_adapter_interventions", lambda: []
                    )(),
                    "applied_violations": getattr(
                        self.coupler.citylearn, "get_applied_violations", lambda: []
                    )(),
                }
            )

        # Scenario config as dict
        scenario_dict = self.scenario_config.model_dump()

        # Extract CityLearn results for metrics computation
        cl_history = [h.citylearn_result for h in self.history]

        # Compute metrics
        kpis = self.coupler.get_kpis() if hasattr(self.coupler, "get_kpis") else {}
        all_metrics = compute_all_metrics(
            history=cl_history,
            scenario_config=scenario_dict,
            repair_history=[],
            token_usage=0,
            wall_clock_seconds=(
                self.end_time - self.start_time
                if self.end_time and self.start_time
                else 0
            ),
            re_dispatch_count=kpis.get("re_dispatch_count", 0),
            voltage_violations_detected=kpis.get("voltage_violations_detected", 0),
            voltage_violations_resolved=kpis.get("voltage_violations_resolved", 0),
            loading_violations_detected=kpis.get("loading_violations_detected", 0),
            loading_violations_resolved=kpis.get("loading_violations_resolved", 0),
            resolution_rate=kpis.get("resolution_rate", 0.0),
            avg_resolution_steps=kpis.get("avg_resolution_steps", 0.0),
        )
        energy = all_metrics["energy"]
        service = all_metrics["service"]
        grid = all_metrics["grid"]

        # Per-member metrics
        per_member = compute_per_member_metrics(cl_history, self.scenario_config)
        energy_sharing = None
        settlement_result = (
            self.coupler.get_settlement_result() if self.coupler else None
        )

        # Populate LMP fields in EnergyMetrics from settlement layer
        if settlement_result:
            # Get LMP metrics from settlement
            lmp_costs = [
                s.lmp_cost_usd
                for s in settlement_result.building_settlements.values()
                if s.cost_basis == "lmp"
            ]
            lmp_prices = []
            for s in settlement_result.building_settlements.values():
                if s.cost_basis == "lmp" and s.total_grid_import_kwh > 0:
                    lmp_prices.append(s.lmp_cost_usd / s.total_grid_import_kwh)
                elif s.cost_basis == "lmp" and s.total_grid_export_kwh > 0:
                    lmp_prices.append(s.lmp_revenue_usd / s.total_grid_export_kwh)

            energy.cost_basis = "lmp" if lmp_costs else "tariff"
            energy.lmp_cost_usd = sum(lmp_costs)
            if lmp_prices:
                energy.lmp_price_mean = float(np.mean(lmp_prices))
                energy.lmp_price_spread = float(np.max(lmp_prices) - np.min(lmp_prices))
                energy.lmp_price_spread_pct = (
                    (energy.lmp_price_spread / energy.lmp_price_mean * 100)
                    if energy.lmp_price_mean > 0
                    else 0.0
                )
            energy.lmp_total_cost_usd = sum(lmp_costs)
        if settlement_result:
            settlement_members = {}
            settlement_savings = {}
            for (
                building_id,
                settlement,
            ) in settlement_result.building_settlements.items():
                savings = float(settlement.metadata.get("savings_vs_baseline", 0.0))
                settlement_savings[building_id] = savings
                settlement_members[building_id] = MemberSettlementMetrics(
                    baseline_grid_bill=float(
                        settlement.metadata.get("baseline_grid_bill", 0.0)
                    ),
                    actual_grid_bill=float(
                        settlement.metadata.get("actual_grid_bill", 0.0)
                    ),
                    actual_total_bill=float(
                        settlement.metadata.get("actual_total_bill", 0.0)
                    ),
                    settlement_savings=savings,
                    baseline_grid_import_kwh=settlement.baseline_grid_import_kwh,
                    baseline_grid_export_kwh=settlement.baseline_grid_export_kwh,
                    grid_import_kwh=settlement.total_grid_import_kwh,
                    grid_export_kwh=settlement.total_grid_export_kwh,
                    grid_import_cost=settlement.total_grid_import_cost,
                    grid_export_revenue=settlement.total_grid_export_revenue,
                    demand_charge=settlement.actual_demand_charge,
                    community_import_cost=settlement.total_community_import_cost,
                    community_export_revenue=settlement.total_community_export_revenue,
                    net_settlement=settlement.net_settlement,
                )
            per_member_by_id = {member.building_id: member for member in per_member}
            for building_id, savings in settlement_savings.items():
                if building_id in per_member_by_id:
                    per_member_by_id[building_id].settlement_savings = savings
            service.per_member_savings = settlement_savings
            energy_sharing = EnergySharingMetrics(
                market_type=settlement_result.metadata.get(
                    "market_type", "uniform_price"
                ),
                settlement_interval_timesteps=settlement_result.metadata.get(
                    "settlement_interval_timesteps", 0
                ),
                timestep_minutes=settlement_result.metadata.get("timestep_minutes", 0),
                effective_timestep_minutes=settlement_result.metadata.get(
                    "effective_timestep_minutes"
                ),
                total_community_volume_kwh=settlement_result.total_community_volume_kwh,
                total_community_revenue=settlement_result.total_community_revenue,
                baseline_grid_bill=sum(
                    m.baseline_grid_bill for m in settlement_members.values()
                ),
                actual_grid_bill=sum(
                    m.actual_grid_bill for m in settlement_members.values()
                ),
                actual_total_bill=sum(
                    m.actual_total_bill for m in settlement_members.values()
                ),
                total_savings_vs_baseline=sum(settlement_savings.values()),
                per_member=settlement_members,
            )
            # Update energy.total_cost to include community settlement costs
            energy.total_cost = energy_sharing.actual_total_bill

        # Collect hostile proposer metrics from aggregator (M2b experiment)
        hostile_metrics = None
        if (
            self.controller
            and hasattr(self.controller, "coordinator")
            and hasattr(self.controller.coordinator, "aggregator")
            and hasattr(self.controller.coordinator.aggregator, "_last_corruptor")
        ):
            corruptor = self.controller.coordinator.aggregator._last_corruptor
            if corruptor:
                hostile_metrics = corruptor.get_metrics()

        # Create KPI results
        kpi_results = []

        # Use actual total bill from energy sharing (includes community settlement)
        # when energy sharing is enabled; otherwise use grid-only cost
        total_cost_value = energy.total_cost
        if energy_sharing is not None:
            total_cost_value = energy_sharing.actual_total_bill

        kpi_defs = [
            ("total_cost", "Total Cost", "$", total_cost_value, "minimize"),
            (
                "grid_import_kwh",
                "Grid Import",
                "kWh",
                energy.grid_import_kwh,
                "minimize",
            ),
            ("peak_demand_kw", "Peak Demand", "kW", energy.peak_demand_kw, "minimize"),
            (
                "pv_self_consumption_kwh",
                "PV Self-Consumption",
                "kWh",
                energy.pv_self_consumption_kwh,
                "maximize",
            ),
            ("load_factor", "Load Factor", "-", energy.load_factor, "maximize"),
            (
                "ev_completion_rate",
                "EV Completion Rate",
                "-",
                service.ev_completion_rate,
                "maximize",
            ),
            (
                "comfort_violations",
                "Comfort Violations",
                "degree-hours",
                service.comfort_violation_degree_hours,
                "minimize",
            ),
            (
                "pf_convergence",
                "PF Convergence Rate",
                "-",
                grid.power_flow_convergence_rate,
                "maximize",
            ),
            (
                "voltage_violations",
                "Voltage Violations",
                "count",
                grid.voltage_violations_count,
                "minimize",
            ),
        ]
        if energy_sharing:
            kpi_defs.extend(
                [
                    (
                        "community_savings",
                        "Community Savings",
                        "$",
                        energy_sharing.total_savings_vs_baseline,
                        "maximize",
                    ),
                    (
                        "community_settlement_volume",
                        "Community Settlement Volume",
                        "kWh",
                        energy_sharing.total_community_volume_kwh,
                        "maximize",
                    ),
                    (
                        "community_actual_bill",
                        "Community Actual Bill",
                        "$",
                        energy_sharing.actual_total_bill,
                        "minimize",
                    ),
                ]
            )
        # LMP KPIs
        if energy.cost_basis == "lmp":
            kpi_defs.extend(
                [
                    (
                        "lmp_price_mean",
                        "LMP Price Mean",
                        "$/kWh",
                        energy.lmp_price_mean,
                        "none",
                    ),
                    (
                        "lmp_price_spread",
                        "LMP Price Spread",
                        "$/kWh",
                        energy.lmp_price_spread,
                        "minimize",
                    ),
                    (
                        "lmp_price_spread_pct",
                        "LMP Price Spread %",
                        "%",
                        energy.lmp_price_spread_pct,
                        "minimize",
                    ),
                    (
                        "lmp_total_cost_usd",
                        "LMP Total Cost",
                        "$",
                        energy.lmp_total_cost_usd,
                        "minimize",
                    ),
                ]
            )

        for kpi_id, name, unit, value, direction in kpi_defs:
            kpi_results.append(
                KPIResult(
                    kpi_id=kpi_id,
                    name=name,
                    value=value,
                    unit=unit,
                    target=None,
                )
            )

        # Determine controller type from the actual controller instance
        if isinstance(self.controller, LLMVerifiedController):
            controller_type_enum = ControllerType.LLM_AGENT_VERIFIED
            controller_config = {
                "type": "llm_agent_verified",
                **self.controller.agent_stats(),
            }
        elif isinstance(self.controller, LLMAgentController):
            controller_type_enum = ControllerType.LLM_AGENT
            controller_config = {"type": "llm_agent", **self.controller.agent_stats()}
        elif isinstance(self.controller, MultiAgentController):
            controller_type_enum = ControllerType.MULTI_AGENT
            controller_config = {
                "type": "multi_agent",
                "workflow": "planner_coder_executor_verifier_reporter",
            }
        elif isinstance(self.controller, MPCController):
            controller_type_enum = ControllerType.MPC
            controller_config = {
                "type": "mpc",
                "approach": "deterministic_receding_horizon_lp",
                "horizon_steps": self.controller.horizon_steps,
                "fallback_steps": self.controller.fallback_steps,
            }
        elif isinstance(self.controller, QLearningController):
            controller_type_enum = ControllerType.RL_SINGLE
            controller_config = {
                "type": "rl_single",
                "algorithm": "tabular_q_learning",
                "policy_path": str(self.controller.policy_path),
                "unseen_states": self.controller.unseen_states,
            }
        elif isinstance(self.controller, CentralizedController):
            controller_type_enum = ControllerType.RULE_BASED
            controller_config = {
                "type": "centralized",
                "approach": "joint_optimization",
            }
        elif isinstance(self.controller, DeterministicSafetyController):
            controller_type_enum = (
                ControllerType.RULE_BASED
            )  # Treat as deterministic baseline
            # Proposer type is from constructor (not just env var)
            proposer_type = "none"
            if hasattr(self.controller, "proposer") and self.controller.proposer:
                proposer_type = type(self.controller.proposer).__name__
            controller_config = {
                "type": "deterministic_safety",
                "proposer_type": proposer_type,
                **self.controller.agent_stats(),
                "stratification": self.controller.get_stratification_summary(),
                "stratification_history": self.controller.get_stratification_history(),
            }
        else:
            # Default to rule_based for backward compatibility
            controller_type_enum = ControllerType.RULE_BASED
            controller_config = {"type": "rule_based"}

        # Create result
        result = ExperimentResult(
            run_id=self.run_id,
            scenario_id=self.scenario_config.scenario_id,
            controller_type=controller_type_enum,
            controller_config=controller_config,
            status=ExperimentStatus.COMPLETED,
            start_time=(
                datetime.fromtimestamp(self.start_time)
                if self.start_time
                else datetime.now()
            ),
            end_time=(
                datetime.fromtimestamp(self.end_time)
                if self.end_time
                else datetime.now()
            ),
            random_seed=self.scenario_config.random_seed,
            energy=energy,
            service=service,
            grid=grid,
            agent=all_metrics["agent"],
            energy_sharing=energy_sharing,
            kpis=kpi_results,
            per_member=per_member,
            diagnostic_reports=[
                h.grid_diagnostics.model_dump()
                for h in self.history
                if h.grid_diagnostics
            ],
            trajectories_file=str(self.run_dir / "trajectories.jsonl"),
            logs_file=str(self.run_dir / "experiment.log"),
            hostile_metrics=hostile_metrics,
            adapter_interventions=(
                self.coupler.citylearn.get_adapter_interventions()
                if hasattr(self.coupler, "citylearn")
                and hasattr(self.coupler.citylearn, "get_adapter_interventions")
                else []
            ),
            applied_violations=(
                self.coupler.citylearn.get_applied_violations()
                if hasattr(self.coupler, "citylearn")
                and hasattr(self.coupler.citylearn, "get_applied_violations")
                else []
            ),
            controller_fallback_steps=(
                self.controller.fallback_steps
                if hasattr(self.controller, "fallback_steps")
                else 0
            ),
            controller_fallback_reason=(
                "fallback_to_rule_based"
                if hasattr(self.controller, "fallback_steps")
                and self.controller.fallback_steps > 0
                and hasattr(self.controller, "_rule_based")
                else None
            ),
        )

        return result

    def _release_provenance(self) -> dict:
        """Return the release provenance shared by result and manifest.

        The semantic scenario-config digest and git identity must be captured
        once so the two release documents cannot disagree about the bytes they
        describe.
        """
        import subprocess

        config_payload = json.dumps(
            self.scenario_config.model_dump(), sort_keys=True, default=str
        ).encode("utf-8")
        try:
            git_commit = (
                subprocess.run(
                    ["git", "rev-parse", "HEAD"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                ).stdout.strip()
                or None
            )
            git_dirty = bool(
                subprocess.run(
                    ["git", "status", "--porcelain"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                ).stdout.strip()
            )
        except Exception:
            git_commit, git_dirty = None, None
        return {
            "scenario_config_sha256": hashlib.sha256(config_payload).hexdigest(),
            "git_commit": git_commit,
            "git_dirty": git_dirty,
        }

    def _write_manifest(
        self, result: ExperimentResult, provenance: Optional[dict] = None
    ):
        """Write the reproducibility manifest for this run.

        Records the semantic scenario-config hash, seed, git commit and library
        versions so a published number can be traced back to its inputs.
        """
        import platform

        release_provenance = provenance or self._release_provenance()

        versions: Dict[str, str] = {}
        for package in ("citylearn", "pandapower", "numpy", "pandas"):
            try:
                versions[package] = getattr(
                    __import__(package), "__version__", "unknown"
                )
            except Exception:
                versions[package] = "missing"

        manifest = {
            "run_id": result.run_id,
            "scenario_id": result.scenario_id,
            "controller": result.controller_config,
            "random_seed": result.random_seed,
            "scenario_config_sha256": release_provenance["scenario_config_sha256"],
            "git_commit": release_provenance["git_commit"],
            "git_dirty": release_provenance["git_dirty"],
            "python": platform.python_version(),
            "packages": versions,
            # Keep the configured value for provenance, and record the actual
            # dataset-native step used for every energy and clock conversion.
            "timestep_minutes": self.scenario_config.timestep_minutes,
            "effective_timestep_minutes": get_effective_timestep_minutes(
                self.scenario_config
            ),
            # D2 step contract: these four values must describe the same run.
            # ``max_steps`` is the caller's request (None = full episode);
            # the rest are measured from the executed co-simulation history.
            "requested_max_steps": getattr(self, "requested_max_steps", None),
            "max_steps": getattr(self, "requested_max_steps", None),
            "steps_executed": getattr(self, "steps_executed", len(self.history)),
            "trajectory_steps": len(self.history),
            "metrics_steps": len(self.history),
            "steps_basis": "co_sim_history",
            "run_purpose": getattr(self, "run_purpose", "run"),
            "history_steps": len(self.history),
        }
        if versions["citylearn"] != "3.0.2":
            # The extended version/storage contract was introduced after 3.0.2.
            # Keep legacy runs writable without inventing unsupported version 2
            # metadata; current releases retain Writer B's strict validation.
            manifest["citylearn"] = _citylearn_manifest_metadata(self.coupler.citylearn)
        # Pricing regime bookkeeping (phase 2 M1): recorded whenever a regime
        # is applied; phase 1 runs (no --regime) keep their manifest shape.
        if self.pricing_regime is not None:
            manifest["pricing_regime"] = self.pricing_regime
            manifest["cost_basis"] = self.cost_basis
        with open(self.run_dir / "manifest.json", "w") as f:
            json.dump(_sanitize_for_json(manifest), f, indent=2)

        # Agent traceability for the verified-vs-unverified ablation
        # (ABLATION_DESIGN.md section 4): backend, prompt hash and sampling
        # parameters must be present in manifest.json AND result.json.
        agent_stats = getattr(self.controller, "agent_stats", None)
        if callable(agent_stats):
            manifest["agent"] = agent_stats()
            with open(self.run_dir / "manifest.json", "w") as f:
                json.dump(_sanitize_for_json(manifest), f, indent=2)

    def _save_results(self, result: ExperimentResult):
        """Save experiment results."""
        # Capture release provenance once, before any output is written, and
        # mirror it into both result.json and manifest.json.
        provenance = self._release_provenance()

        # Export trajectories and diagnostics
        assert self.coupler is not None
        self.coupler.export_results(str(self.run_dir))

        # Save result summary
        result_dict = result.model_dump()
        # Convert datetime to string
        result_dict["start_time"] = result.start_time.isoformat()
        result_dict["end_time"] = result.end_time.isoformat() if result.end_time else ""
        result_dict["scenario_config_sha256"] = provenance["scenario_config_sha256"]
        result_dict["git_commit"] = provenance["git_commit"]
        result_dict["git_dirty"] = provenance["git_dirty"]
        # D2 step contract, mirrored into result.json next to the metrics it
        # qualifies (trajectories.jsonl has the same number of lines).
        result_dict["max_steps"] = getattr(self, "requested_max_steps", None)
        result_dict["steps_executed"] = getattr(
            self, "steps_executed", len(self.history)
        )
        result_dict["trajectory_steps"] = len(self.history)
        result_dict["metrics_steps"] = len(self.history)
        result_dict["steps_basis"] = "co_sim_history"
        result_dict["run_purpose"] = getattr(self, "run_purpose", "run")
        # Pricing regime bookkeeping (phase 2 M1); absent for phase 1 runs.
        if self.pricing_regime is not None:
            result_dict["pricing_regime"] = self.pricing_regime
            result_dict["cost_basis"] = self.cost_basis

        with open(self.run_dir / "result.json", "w") as f:
            json.dump(_sanitize_for_json(result_dict), f, indent=2)

        self._write_manifest(result, provenance)

        # Generate plots
        plots_dir = self.run_dir / "plots"
        plots_dir.mkdir(exist_ok=True)

        # Load history for plotting
        history_dicts = []
        for h in self.history:
            history_dicts.append(
                {
                    "timestep": h.timestep,
                    "observations": h.citylearn_result.observations,
                    "applied_actions": [
                        a.model_dump()
                        for a in h.citylearn_result.applied_actions.actions
                    ],
                    "grid_diagnostics": h.citylearn_result.grid_diagnostics,
                }
            )

        kpis_dict = {kpi.kpi_id: kpi.value for kpi in result.kpis}

        generate_report_plots(
            history=history_dicts,
            kpis=kpis_dict,
            per_member=[m.model_dump() for m in result.per_member],
            output_dir=str(plots_dir),
            scenario_config=self.scenario_config.model_dump(),
        )

        print(f"Results saved to {self.run_dir}")


def load_scenario(config_path: str) -> ScenarioConfig:
    """Load scenario configuration from YAML file."""
    with open(config_path, "r") as f:
        config_dict = yaml.safe_load(f)
    return ScenarioConfig(**config_dict)


def main():
    parser = argparse.ArgumentParser(description="Run energy community experiment")
    parser.add_argument(
        "--config", type=str, required=True, help="Path to scenario YAML config"
    )
    parser.add_argument(
        "--controller",
        type=str,
        default="rule_based",
        choices=[
            "rule_based",
            "multi_agent",
            "centralized",
            "mpc",
            "rl",
            "rl_single",
            "llm_agent",
            "llm_agent_verified",
        ],
        help="Controller type",
    )
    parser.add_argument(
        "--rl-policy",
        type=str,
        default=None,
        help="Path to a trained RL policy JSON (required for --controller rl)",
    )
    parser.add_argument(
        "--max-steps", type=int, default=None, help="Maximum steps to run"
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default=None,
        help="Output directory (default: $SAEA_RUN_OUTPUT_ROOT/runs, outside the checkout)",
    )
    parser.add_argument(
        "--seed", type=int, default=None, help="Random seed (overrides scenario config)"
    )
    parser.add_argument(
        "--run-id", type=str, default=None, help="Custom run ID (optional)"
    )
    parser.add_argument(
        "--regime",
        type=str,
        default=None,
        choices=REGIMES,
        help="Phase 2 pricing regime applied as energy_sharing/dynamic_pricing "
        "overrides on the base config (docs/phase2_experiment_plan.md 4.1): "
        "tou_solo | pool_tou | lmp | p2p (p2p is SCHEDULE-LATER: engine "
        "exists, but no p2p matrix is gated or scheduled this phase). "
        "Records pricing_regime + cost_basis in result.json and manifest.json.",
    )

    # LLM arguments
    parser.add_argument(
        "--llm-backend",
        type=str,
        default=None,
        help="LLM backend for llm_agent/llm_agent_verified: "
        "fallback | ollama[:<model>] (e.g. ollama:qwen2.5-coder:7b) | "
        "openai_gpt4 | anthropic_claude",
    )
    parser.add_argument(
        "--llm-model",
        type=str,
        default=None,
        help="Model name (e.g., qwen2.5-coder:7b for ollama, gpt-4-turbo for openai)",
    )
    parser.add_argument(
        "--llm-prompt-template",
        type=str,
        default=None,
        help="Prompt template ID (e.g., llm_agent_v1)",
    )
    parser.add_argument(
        "--llm-max-usd", type=float, default=None, help="Maximum USD budget per run"
    )
    parser.add_argument(
        "--llm-max-latency-ms",
        type=int,
        default=None,
        help="Maximum latency budget per step in milliseconds",
    )
    parser.add_argument(
        "--llm-max-tokens", type=int, default=None, help="Maximum token budget per run"
    )

    args = parser.parse_args()

    # Paid-LLM spend guard (docs/incident_2026-11-08_dashscope_spend.md):
    # enforced only when THIS run will actually call a hosted LLM - an LLM
    # controller, or the deterministic safety proposer configured as an LLM.
    from experiments.llm_spend_guard import enforce_authorized_llm

    _LLM_CONTROLLERS = ("llm_agent", "llm_agent_verified")
    enforce_authorized_llm(
        hosted_call_expected=(
            args.controller in _LLM_CONTROLLERS
            or os.environ.get("SAEA_DET_SAFETY_PROPOSER", "") in _LLM_CONTROLLERS
        )
    )

    # Load scenario
    scenario = load_scenario(args.config)

    # Override seed if provided
    if args.seed is not None:
        scenario.random_seed = args.seed

    # Apply the pricing regime overrides (phase 2 M1); scenario_id stays clean.
    pricing_regime = args.regime
    cost_basis = REGIME_COST_BASIS.get(args.regime) if args.regime else None
    if args.regime:
        scenario = apply_pricing_regime(scenario, args.regime)

    # Run experiment
    runner = ExperimentRunner(
        scenario,
        args.output_dir,
        run_id=args.run_id,
        pricing_regime=pricing_regime,
        cost_basis=cost_basis,
    )
    runner.setup(
        args.controller,
        rl_policy=args.rl_policy,
        llm_backend=args.llm_backend,
        llm_model=args.llm_model,
        llm_prompt_template=args.llm_prompt_template,
        llm_max_usd=args.llm_max_usd,
        llm_max_latency_ms=args.llm_max_latency_ms,
        llm_max_tokens=args.llm_max_tokens,
    )
    result = runner.run(args.max_steps)

    # Verify result matches command line
    assert (
        result.scenario_id == scenario.scenario_id
    ), f"Scenario mismatch: {result.scenario_id} vs {scenario.scenario_id}"
    assert (
        result.random_seed == scenario.random_seed
    ), f"Seed mismatch: {result.random_seed} vs {scenario.random_seed}"
    # controller_type is enum, compare value
    expected_controller = args.controller
    if expected_controller == "rule_based":
        expected_enum = ControllerType.RULE_BASED
    elif expected_controller == "multi_agent":
        expected_enum = ControllerType.MULTI_AGENT
    elif expected_controller == "centralized":
        expected_enum = (
            ControllerType.RULE_BASED
        )  # centralized maps to RULE_BASED in _create_result
    elif expected_controller == "mpc":
        expected_enum = ControllerType.MPC
    elif expected_controller in ("rl", "rl_single"):
        expected_enum = ControllerType.RL_SINGLE
    elif expected_controller == "llm_agent":
        expected_enum = ControllerType.LLM_AGENT
    elif expected_controller == "llm_agent_verified":
        expected_enum = ControllerType.LLM_AGENT_VERIFIED
    else:
        expected_enum = ControllerType.RULE_BASED
    assert (
        result.controller_type == expected_enum
    ), f"Controller mismatch: {result.controller_type} vs {expected_enum}"
    print(
        f"Verification passed: scenario={result.scenario_id}, controller={result.controller_type.value}, seed={result.random_seed}"
    )
    print(f"Result file: {runner.run_dir / 'result.json'}")

    print("\nExperiment Summary:")
    print(f"  Run ID: {result.run_id}")
    if runner.pricing_regime is not None:
        print(
            f"  Pricing Regime: {runner.pricing_regime} (cost basis: {runner.cost_basis})"
        )
    print(f"  Total Cost: ${result.energy.total_cost:.2f}")
    print(f"  Grid Import: {result.energy.grid_import_kwh:.1f} kWh")
    print(f"  Peak Demand: {result.energy.peak_demand_kw:.1f} kW")
    print(f"  PV Self-Consumption: {result.energy.pv_self_consumption_kwh:.1f} kWh")
    print(f"  PF Convergence: {result.grid.power_flow_convergence_rate:.1%}")
    print(f"  Voltage Violations: {result.grid.voltage_violations_count}")
    print(f"  Line Violations: {result.grid.line_loading_violations}")


if __name__ == "__main__":
    main()
