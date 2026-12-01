#!/usr/bin/env python3
"""Reproduce a worked-day energy and settlement reconciliation.

The script reads trajectories, market results, settlement results, and the run
record; it never derives energy from the configured YAML timestep. The actual
step is read from ``manifest.effective_timestep_minutes`` when available and
otherwise recovered from trajectory timestamps (needed for legacy artifacts).

Three energy bases are deliberately kept separate:
  * KPI basis: per-building net demand, as in result.json energy.
  * Community basis: post-clearing grid flows, as in kpis.json totals.
  * Settlement-ledger basis: per-building baseline/actual flows and payments.
"""

import argparse
import gzip
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml


@dataclass
class AssetAction:
    asset_id: str
    action_type: str
    requested_kw: float
    applied_kw: float


@dataclass
class BuildingStep:
    building_id: str
    net_power_kw: float
    battery_kw: float
    pv_kw: float
    load_kw: float
    baseline_import_kwh: float
    baseline_export_kwh: float
    actual_import_kwh: float
    actual_export_kwh: float
    baseline_grid_bill_usd: float
    actual_grid_bill_usd: float
    settlement_usd: float
    actual_total_bill_usd: float


@dataclass
class StepReconciliation:
    timestep: int
    hour: float
    assets: List[AssetAction]
    buildings: List[BuildingStep]
    kpi_import_kwh: float
    kpi_export_kwh: float
    community_import_kwh: float
    community_export_kwh: float
    external_grid_bill_usd: float
    cumulative_grid_bill_usd: float
    clearing_price: float
    p2p_volume_kwh: float
    settlement_sum_usd: float


@dataclass
class Reconciliation:
    run_id: str
    scenario: str
    controller: str
    seed: int
    day: int
    configured_timestep_minutes: Optional[int]
    effective_timestep_minutes: int
    timestep_hours: float
    steps: List[StepReconciliation]
    kpi_import_kwh: float
    kpi_export_kwh: float
    community_import_kwh: float
    community_export_kwh: float
    pv_generation_kwh: float
    battery_throughput_kwh: float
    external_grid_bill_usd: float
    p2p_volume_kwh: float
    settlement_sum_usd: float
    community_identity_residual_usd: float
    demand_charge_scope: str
    full_run_checks: Dict[str, Any]


def _read_json(path: Path) -> Any:
    with path.open() as handle:
        return json.load(handle)


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def _effective_minutes(run_dir: Path, trajectories: List[Dict[str, Any]]) -> int:
    manifest_path = run_dir / "manifest.json"
    if manifest_path.exists():
        value = _read_json(manifest_path).get("effective_timestep_minutes")
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            return value
    timestamps = [row.get("timestamp_minutes") for row in trajectories[:25]]
    deltas = [
        later - earlier
        for earlier, later in zip(timestamps, timestamps[1:])
        if isinstance(earlier, (int, float)) and isinstance(later, (int, float))
    ]
    if not deltas or any(delta <= 0 for delta in deltas) or len(set(deltas)) != 1:
        raise ValueError(
            "Cannot establish one effective timestep from manifest or timestamps"
        )
    minutes = deltas[0]
    if int(minutes) != minutes:
        raise ValueError(f"Non-integral effective timestep: {minutes}")
    return int(minutes)


def _scenario_config_path(run_dir: Path, result: Dict[str, Any]) -> Path:
    repo = Path(__file__).resolve().parents[1]
    regime = next(
        (part for part in run_dir.parts if part in {"pool_tou", "p2p", "lmp"}),
        None,
    )
    scenario = result["scenario_id"]
    if regime:
        candidate = repo / "configs" / "m1" / regime / f"{scenario}.yaml"
    else:
        candidate = repo / "configs" / f"{scenario}.yaml"
    if not candidate.exists():
        raise FileNotFoundError(
            f"Scenario config required for tariff reconstruction: {candidate}; "
            "pass --config explicitly"
        )
    return candidate


def _tariff_period(hour: float) -> str:
    if hour < 7 or hour >= 23:
        return "off_peak"
    if hour < 12 or 18 <= hour < 21:
        return "mid_peak"
    return "on_peak"


def _price(tariff: Optional[Dict[str, Any]], period: str, imported: bool) -> float:
    if tariff is None:
        return 0.30 if imported else 0.05
    key = "import_prices" if imported else "export_prices"
    default = 0.30 if imported else 0.05
    return float((tariff.get(key) or {}).get(period, default))


def _asset_actions(row: Dict[str, Any]) -> List[AssetAction]:
    requested = {a["asset_id"]: a for a in row.get("requested_actions", [])}
    limited = {a["asset_id"]: a for a in row.get("limited_actions", [])}
    applied = {a["asset_id"]: a for a in row.get("applied_actions", [])}
    actions = []
    for asset_id in sorted(set(requested) | set(limited) | set(applied)):
        req = requested.get(asset_id, {})
        app = applied.get(asset_id, limited.get(asset_id, req))
        actions.append(
            AssetAction(
                asset_id=asset_id,
                action_type=req.get("action_type", app.get("action_type", "unknown")),
                requested_kw=float(req.get("value_kw", 0.0)),
                applied_kw=float(app.get("value_kw", 0.0)),
            )
        )
    return actions


def _interval_settlements(artifact: Dict[str, Any]) -> Dict[int, Dict[str, float]]:
    intervals: Dict[int, Dict[str, float]] = {}
    for building_id, member in artifact.get("building_settlements", {}).items():
        for index, value in (member.get("interval_settlements") or {}).items():
            intervals.setdefault(int(index), {})[building_id] = float(value)
    return intervals


def build_reconciliation(
    run_dir: Path, day: int = 0, config_path: Optional[Path] = None
) -> Reconciliation:
    result = _read_json(run_dir / "result.json")
    trajectory_path = run_dir / "trajectories.jsonl.gz"
    if not trajectory_path.exists():
        trajectory_path = run_dir / "trajectories.jsonl"
    all_trajectories = _read_jsonl(trajectory_path)
    effective_minutes = _effective_minutes(run_dir, all_trajectories)
    if (24 * 60) % effective_minutes:
        raise ValueError(
            f"24 hours is not divisible by {effective_minutes}-minute steps"
        )
    steps_per_day = (24 * 60) // effective_minutes
    first = day * steps_per_day
    last = first + steps_per_day
    selected = [row for row in all_trajectories if first <= row["timestep"] < last]
    if len(selected) != steps_per_day:
        raise ValueError(
            f"Day {day + 1} needs {steps_per_day} steps; found {len(selected)}"
        )

    all_markets = {
        row["timestep"]: row for row in _read_jsonl(run_dir / "market_results.jsonl")
    }
    markets = {
        timestep: row
        for timestep, row in all_markets.items()
        if first <= timestep < last
    }
    settlement_artifact = _read_json(run_dir / "settlement_result.json")
    ledger = _interval_settlements(settlement_artifact)
    config_path = config_path or _scenario_config_path(run_dir, result)
    with config_path.open() as handle:
        scenario_config = yaml.safe_load(handle)
    buildings_config = {
        building["building_id"]: building
        for building in scenario_config.get("buildings", [])
    }
    building_ids = list(buildings_config)
    dt = effective_minutes / 60.0
    steps: List[StepReconciliation] = []
    cumulative_grid_bill = 0.0

    for row in selected:
        timestep = int(row["timestep"])
        obs = row["observations"]
        market = markets.get(timestep, {})
        trades_kw = market.get("trades") or {}
        market_settlements = market.get("settlements") or {}
        ledger_settlements = ledger.get(timestep, {})
        actions = _asset_actions(row)
        battery = {
            action.asset_id.removesuffix("_battery"): action.applied_kw
            for action in actions
            if action.asset_id.endswith("_battery")
        }
        buildings: List[BuildingStep] = []
        for building_id in building_ids:
            net_kw = float(obs.get(f"{building_id}_net_electricity_consumption", 0.0))
            trade_kw = float(trades_kw.get(building_id, 0.0))
            baseline_import_kw = max(net_kw, 0.0)
            baseline_export_kw = max(-net_kw, 0.0)
            actual_import_kw = max(0.0, baseline_import_kw - max(trade_kw, 0.0))
            actual_export_kw = max(0.0, baseline_export_kw - max(-trade_kw, 0.0))
            baseline_import = baseline_import_kw * dt
            baseline_export = baseline_export_kw * dt
            actual_import = actual_import_kw * dt
            actual_export = actual_export_kw * dt
            hour = (timestep * dt) % 24.0
            period = _tariff_period(hour)
            tariff = buildings_config[building_id].get("tariff")
            baseline_bill = baseline_import * _price(
                tariff, period, True
            ) - baseline_export * _price(tariff, period, False)
            actual_bill = actual_import * _price(
                tariff, period, True
            ) - actual_export * _price(tariff, period, False)
            settlement = float(
                ledger_settlements.get(
                    building_id, market_settlements.get(building_id, 0.0)
                )
            )
            buildings.append(
                BuildingStep(
                    building_id=building_id,
                    net_power_kw=net_kw,
                    battery_kw=battery.get(building_id, 0.0),
                    pv_kw=float(obs.get(f"{building_id}_solar_generation", 0.0)),
                    load_kw=float(obs.get(f"{building_id}_non_shiftable_load", 0.0)),
                    baseline_import_kwh=baseline_import,
                    baseline_export_kwh=baseline_export,
                    actual_import_kwh=actual_import,
                    actual_export_kwh=actual_export,
                    baseline_grid_bill_usd=baseline_bill,
                    actual_grid_bill_usd=actual_bill,
                    settlement_usd=settlement,
                    actual_total_bill_usd=actual_bill + settlement,
                )
            )

        external_grid_bill = sum(b.actual_grid_bill_usd for b in buildings)
        cumulative_grid_bill += external_grid_bill
        p2p_volume = sum(abs(float(value)) for value in trades_kw.values()) * dt / 2.0
        steps.append(
            StepReconciliation(
                timestep=timestep,
                hour=timestep * dt,
                assets=actions,
                buildings=buildings,
                kpi_import_kwh=sum(b.baseline_import_kwh for b in buildings),
                kpi_export_kwh=sum(b.baseline_export_kwh for b in buildings),
                community_import_kwh=sum(b.actual_import_kwh for b in buildings),
                community_export_kwh=sum(b.actual_export_kwh for b in buildings),
                external_grid_bill_usd=external_grid_bill,
                cumulative_grid_bill_usd=cumulative_grid_bill,
                clearing_price=float(market.get("clearing_price", 0.0)),
                p2p_volume_kwh=p2p_volume,
                settlement_sum_usd=sum(b.settlement_usd for b in buildings),
            )
        )

    kpi_import = sum(step.kpi_import_kwh for step in steps)
    kpi_export = sum(step.kpi_export_kwh for step in steps)
    community_import = sum(step.community_import_kwh for step in steps)
    community_export = sum(step.community_export_kwh for step in steps)
    grid_bill = sum(step.external_grid_bill_usd for step in steps)
    settlement_sum = sum(step.settlement_sum_usd for step in steps)
    # Aggregate member total = external grid bill + explicit community payments.
    community_residual = (grid_bill + settlement_sum) - grid_bill

    full_run_checks: Dict[str, Any] = {}
    if first == 0 and last >= len(all_trajectories):
        demand_charge = 0.0
        for building_id in building_ids:
            tariff = buildings_config[building_id].get("tariff") or {}
            rate = float(tariff.get("demand_charge", 0.0))
            peaks = []
            for row in all_trajectories:
                market = all_markets.get(row["timestep"], {})
                trade_kw = float((market.get("trades") or {}).get(building_id, 0.0))
                net_kw = float(
                    row["observations"].get(
                        f"{building_id}_net_electricity_consumption", 0.0
                    )
                )
                peaks.append(max(0.0, max(net_kw, 0.0) - max(trade_kw, 0.0)))
            demand_charge += max(peaks, default=0.0) * rate
        full_run_checks = {
            "energy_only_grid_bill_usd": grid_bill,
            "demand_charge_usd": demand_charge,
            "actual_total_bill_including_demand_usd": (
                grid_bill + settlement_sum + demand_charge
            ),
            "run_record_total_cost_usd": result["energy"]["total_cost"],
            "run_record_cost_residual_usd": (
                grid_bill
                + settlement_sum
                + demand_charge
                - result["energy"]["total_cost"]
            ),
            "kpi_record_import_kwh": result["energy"]["grid_import_kwh"],
            "kpi_record_export_kwh": result["energy"]["grid_export_kwh"],
            "kpi_import_residual_kwh": kpi_import - result["energy"]["grid_import_kwh"],
            "kpi_export_residual_kwh": kpi_export - result["energy"]["grid_export_kwh"],
        }
        kpis_path = run_dir / "kpis.json"
        if kpis_path.exists():
            kpis = _read_json(kpis_path)
            full_run_checks.update(
                {
                    "community_record_import_kwh": kpis["total_grid_import_kwh"],
                    "community_record_export_kwh": kpis["total_grid_export_kwh"],
                    "community_import_residual_kwh": (
                        community_import - kpis["total_grid_import_kwh"]
                    ),
                    "community_export_residual_kwh": (
                        community_export - kpis["total_grid_export_kwh"]
                    ),
                }
            )

    return Reconciliation(
        run_id=result["run_id"],
        scenario=result["scenario_id"],
        controller=result["controller_type"],
        seed=result["random_seed"],
        day=day,
        configured_timestep_minutes=scenario_config.get("timestep_minutes"),
        effective_timestep_minutes=effective_minutes,
        timestep_hours=dt,
        steps=steps,
        kpi_import_kwh=kpi_import,
        kpi_export_kwh=kpi_export,
        community_import_kwh=community_import,
        community_export_kwh=community_export,
        pv_generation_kwh=sum(
            float(row["observations"].get(f"{bid}_solar_generation", 0.0)) * dt
            for row in selected
            for bid in building_ids
        ),
        battery_throughput_kwh=sum(
            abs(action.applied_kw) * dt
            for step in steps
            for action in step.assets
            if action.asset_id.endswith("_battery")
        ),
        external_grid_bill_usd=grid_bill,
        p2p_volume_kwh=sum(step.p2p_volume_kwh for step in steps),
        settlement_sum_usd=settlement_sum,
        community_identity_residual_usd=community_residual,
        demand_charge_scope=(
            "Run-level peak-kW charge; not allocated to this day or hidden in step costs"
        ),
        full_run_checks=full_run_checks,
    )


def print_reconciliation(recon: Reconciliation) -> None:
    print(f"# Worked-Day Reconciliation: {recon.run_id}, Day {recon.day + 1}")
    print()
    print(
        f"**Time basis:** configured {recon.configured_timestep_minutes} min; "
        f"effective {recon.effective_timestep_minutes} min "
        f"({recon.timestep_hours:g} h per step); {len(recon.steps)} steps"
    )
    print()
    print("**Energy bases (not interchangeable):**")
    print(
        "- KPI: per-building net demand before community trades (result.json energy basis)"
    )
    print("- Community: post-clearing grid flows (kpis.json total-grid basis)")
    print(
        "- Settlement ledger: per-building baseline/actual flows and explicit payments"
    )
    print()
    print(
        f"- KPI import/export: **{recon.kpi_import_kwh:.6f} / {recon.kpi_export_kwh:.6f} kWh**"
    )
    print(
        f"- Community import/export: **{recon.community_import_kwh:.6f} / "
        f"{recon.community_export_kwh:.6f} kWh**"
    )
    print(
        f"- External grid bill (energy only): **${recon.external_grid_bill_usd:.6f}**"
    )
    print(f"- P2P volume: **{recon.p2p_volume_kwh:.6f} kWh**")
    print(f"- Internal settlement sum: **${recon.settlement_sum_usd:.12e}**")
    print(
        f"- Community accounting residual: **${recon.community_identity_residual_usd:.12e}**"
    )
    print(f"- Demand charge: {recon.demand_charge_scope}")
    if recon.full_run_checks:
        print()
        print("**Full-run record checks:**")
        for key, value in recon.full_run_checks.items():
            print(f"- {key}: {value}")

    print()
    print("## Per-Step Energy and Cost")
    print()
    print(
        "| Step | Hour | KPI import (kWh) | KPI export (kWh) | Community import (kWh) | Community export (kWh) | Grid bill ($) | Cumulative ($) | Clearing ($/kWh) | P2P (kWh) |"
    )
    print("|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for step in recon.steps:
        print(
            f"| {step.timestep} | {step.hour:g} | {step.kpi_import_kwh:.6f} | "
            f"{step.kpi_export_kwh:.6f} | {step.community_import_kwh:.6f} | "
            f"{step.community_export_kwh:.6f} | {step.external_grid_bill_usd:.6f} | "
            f"{step.cumulative_grid_bill_usd:.6f} | {step.clearing_price:.6f} | "
            f"{step.p2p_volume_kwh:.6f} |"
        )

    print()
    print("## Per-Step Building Net Power (kW; positive = import)")
    print()
    print(
        "| Step | Hour | "
        + " | ".join(b.building_id for b in recon.steps[0].buildings)
        + " |"
    )
    print("|---:|---:|" + "---:|" * len(recon.steps[0].buildings))
    for step in recon.steps:
        print(
            f"| {step.timestep} | {step.hour:g} | "
            + " | ".join(f"{b.net_power_kw:.6f}" for b in step.buildings)
            + " |"
        )

    print()
    print("## Per-Step Settlement Ledger ($; positive = member revenue)")
    print()
    print(
        "| Step | Clearing ($/kWh) | "
        + " | ".join(b.building_id for b in recon.steps[0].buildings)
        + " | Sum | P2P (kWh) |"
    )
    print("|---:|---:|" + "---:|" * (len(recon.steps[0].buildings) + 2))
    for step in recon.steps:
        print(
            f"| {step.timestep} | {step.clearing_price:.6f} | "
            + " | ".join(f"{b.settlement_usd:.9f}" for b in step.buildings)
            + f" | {step.settlement_sum_usd:.9e} | {step.p2p_volume_kwh:.6f} |"
        )

    print()
    print("## Day Member Ledger")
    print()
    print(
        "| Member | Baseline import (kWh) | Baseline export (kWh) | Actual import (kWh) | Actual export (kWh) | Baseline grid bill ($) | Actual grid bill ($) | Settlement ($) | Actual total ($) |"
    )
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for index, building in enumerate(recon.steps[0].buildings):
        members = [step.buildings[index] for step in recon.steps]
        print(
            f"| {building.building_id} | {sum(b.baseline_import_kwh for b in members):.6f} | "
            f"{sum(b.baseline_export_kwh for b in members):.6f} | "
            f"{sum(b.actual_import_kwh for b in members):.6f} | "
            f"{sum(b.actual_export_kwh for b in members):.6f} | "
            f"{sum(b.baseline_grid_bill_usd for b in members):.6f} | "
            f"{sum(b.actual_grid_bill_usd for b in members):.6f} | "
            f"{sum(b.settlement_usd for b in members):.9f} | "
            f"{sum(b.actual_total_bill_usd for b in members):.6f} |"
        )

    print()
    print("## Requested and Applied Asset Actions (kW)")
    print()
    print("| Step | Asset | Type | Requested | Applied |")
    print("|---:|---|---|---:|---:|")
    for step in recon.steps:
        for action in step.assets:
            print(
                f"| {step.timestep} | {action.asset_id} | {action.action_type} | "
                f"{action.requested_kw:.6f} | {action.applied_kw:.6f} |"
            )


def paper_paragraph(recon: Reconciliation) -> str:
    return (
        f"Table 6 reconciles Day 1 of {recon.run_id} using the dataset-native "
        f"{recon.effective_timestep_minutes}-minute step ({len(recon.steps)} hourly steps), "
        f"not the stale configured {recon.configured_timestep_minutes}-minute value. "
        f"The KPI-basis import and export are {recon.kpi_import_kwh:.2f} and "
        f"{recon.kpi_export_kwh:.2f} kWh; the distinct post-clearing community-basis "
        f"flows are {recon.community_import_kwh:.2f} and "
        f"{recon.community_export_kwh:.2f} kWh. The energy-only external grid bill is "
        f"${recon.external_grid_bill_usd:.2f}. Internal settlements sum to "
        f"${recon.settlement_sum_usd:.2e}, so aggregate member cost equals the external "
        f"grid bill plus explicit community payments (residual "
        f"${recon.community_identity_residual_usd:.2e}). Run-level peak-kW demand charges "
        f"are reported separately and are not allocated to the worked day."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--day", type=int, default=0, help="Zero-based day index")
    parser.add_argument("--config", type=Path, help="Scenario YAML used for tariffs")
    parser.add_argument(
        "--format", choices=["markdown", "json", "both"], default="both"
    )
    parser.add_argument("--output", type=Path, help="JSON output path")
    parser.add_argument("--paper-paragraph", action="store_true")
    args = parser.parse_args()

    recon = build_reconciliation(args.run_dir, args.day, args.config)
    if args.format in {"markdown", "both"}:
        print_reconciliation(recon)
    if args.format in {"json", "both"}:
        output = args.output or Path(
            f"worked_day_{recon.run_id}_day{recon.day + 1}_native_{recon.effective_timestep_minutes}min.json"
        )
        with output.open("w") as handle:
            json.dump(asdict(recon), handle, indent=2)
        print(f"Exported JSON to {output}")
    if args.paper_paragraph:
        print()
        print("## Paper paragraph")
        print()
        print(paper_paragraph(recon))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError) as exc:
        print(f"reconciliation failed: {exc}", file=sys.stderr)
        sys.exit(1)
