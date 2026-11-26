import argparse
import json
import pathlib
import hashlib
import subprocess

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
try:
    git_commit = (
        subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10
        ).stdout.strip()
        or "a" * 40
    )
except Exception:
    git_commit = "a" * 40
pricing_regime = args.regime or "pool_tou"
cost_basis = "tariff" if pricing_regime in ("pool_tou", "tou_solo", "p2p") else "lmp"
market_type = {
    "pool_tou": "uniform_price",
    "tou_solo": "uniform_price",
    "lmp": "lmp",
    "p2p": "p2p",
}[pricing_regime]
per_member = {
    "building_0": {
        "baseline_grid_bill": 0.0,
        "actual_grid_bill": 0.0,
        "actual_total_bill": 0.0,
        "settlement_savings": 0.0,
        "baseline_grid_import_kwh": 0.0,
        "baseline_grid_export_kwh": 0.0,
        "grid_import_kwh": 0.0,
        "grid_export_kwh": 0.0,
        "grid_import_cost": 0.0,
        "grid_export_revenue": 0.0,
        "demand_charge": 0.0,
        "community_import_cost": 0.0,
        "community_export_revenue": 0.0,
        "net_settlement": 0.0,
    },
    "building_1": {
        "baseline_grid_bill": 0.0,
        "actual_grid_bill": 0.0,
        "actual_total_bill": 0.0,
        "settlement_savings": 0.0,
        "baseline_grid_import_kwh": 0.0,
        "baseline_grid_export_kwh": 0.0,
        "grid_import_kwh": 0.0,
        "grid_export_kwh": 0.0,
        "grid_import_cost": 0.0,
        "grid_export_revenue": 0.0,
        "demand_charge": 0.0,
        "community_import_cost": 0.0,
        "community_export_revenue": 0.0,
        "net_settlement": 0.0,
    },
    "building_2": {
        "baseline_grid_bill": 0.0,
        "actual_grid_bill": 0.0,
        "actual_total_bill": 0.0,
        "settlement_savings": 0.0,
        "baseline_grid_import_kwh": 0.0,
        "baseline_grid_export_kwh": 0.0,
        "grid_import_kwh": 0.0,
        "grid_export_kwh": 0.0,
        "grid_import_cost": 0.0,
        "grid_export_revenue": 0.0,
        "demand_charge": 0.0,
        "community_import_cost": 0.0,
        "community_export_revenue": 0.0,
        "net_settlement": 0.0,
    },
}
result_data = {
    "run_id": args.run_id,
    "scenario_id": pathlib.Path(args.config).stem,
    "controller_type": args.controller,
    "controller_config": {},
    "status": "completed",
    "random_seed": args.seed,
    "start_time": "2026-11-23T00:00:00+00:00",
    "end_time": "2026-11-23T00:30:00+00:00",
    "scenario_config_sha256": scenario_config_sha256,
    "git_commit": git_commit,
    "pricing_regime": pricing_regime,
    "cost_basis": cost_basis,
    "energy": {"total_cost": 1.0},
    "service": {},
    "grid": {},
    "agent": {},
    "energy_sharing": {
        "market_type": market_type,
        "timestep_minutes": 15,
        "total_community_volume_kwh": 0.0,
        "total_community_revenue": 0.0,
        "baseline_grid_bill": 0.0,
        "actual_grid_bill": 0.0,
        "actual_total_bill": 0.0,
        "total_savings_vs_baseline": 0.0,
        "per_member": per_member,
    },
}
(run_dir / "result.json").write_text(json.dumps(result_data))

manifest_data = {
    "run_id": args.run_id,
    "scenario_id": pathlib.Path(args.config).stem,
    "controller": {"type": args.controller},
    "random_seed": args.seed,
    "scenario_config_sha256": scenario_config_sha256,
    "git_commit": git_commit,
    "git_dirty": False,
    "python": "3.11.17",
    "packages": {"numpy": "1.26.0"},
    "timestep_minutes": 15,
    "history_steps": 168,
    "pricing_regime": pricing_regime,
    "cost_basis": cost_basis,
}
if args.rl_policy:
    manifest_data["rl_policy_path"] = str(pathlib.Path(args.rl_policy).resolve())
(run_dir / "manifest.json").write_text(json.dumps(manifest_data))

# Write all required companion artifacts for protected sharing-enabled phases
(run_dir / "trajectories.jsonl").write_text('{"timestep": 0}\n')
(run_dir / "grid_diagnostics.jsonl").write_text('{"timestep": 0}\n')

# Zero-trade market_results.jsonl that passes all contract validations
market_data = {
    "timestep": 0,
    "market_type": market_type,
    "clearing_price": 0.0,
    "trades": {"building_0": 0.0, "building_1": 0.0, "building_2": 0.0},
    "settlements": {"building_0": 0.0, "building_1": 0.0, "building_2": 0.0},
    "total_volume_kwh": 0.0,
    "external_grid": {
        "residual_pool_semantics": "unmatched_p2p_energy_remains_on_grid",
        "members": {
            "building_0": {
                "baseline_import_kw": 0.0,
                "baseline_export_kw": 0.0,
                "matched_p2p_import_kw": 0.0,
                "matched_p2p_export_kw": 0.0,
                "grid_import_kw": 0.0,
                "grid_export_kw": 0.0,
            },
            "building_1": {
                "baseline_import_kw": 0.0,
                "baseline_export_kw": 0.0,
                "matched_p2p_import_kw": 0.0,
                "matched_p2p_export_kw": 0.0,
                "grid_import_kw": 0.0,
                "grid_export_kw": 0.0,
            },
            "building_2": {
                "baseline_import_kw": 0.0,
                "baseline_export_kw": 0.0,
                "matched_p2p_import_kw": 0.0,
                "matched_p2p_export_kw": 0.0,
                "grid_import_kw": 0.0,
                "grid_export_kw": 0.0,
            },
        },
        "residual_pool_kwh": 0.0,
    },
}
(run_dir / "market_results.jsonl").write_text(json.dumps(market_data) + "\n")

# Zero-trade settlement_result.json that passes all contract validations
settlement_data = {
    "building_settlements": {
        "building_0": {
            "net_settlement": 0.0,
            "total_bought_kwh": 0.0,
            "total_sold_kwh": 0.0,
            "total_grid_import_kwh": 0.0,
            "total_grid_export_kwh": 0.0,
            "baseline_grid_import_kwh": 0.0,
            "baseline_grid_export_kwh": 0.0,
            "peak_grid_import_kw": 0.0,
            "baseline_peak_grid_import_kw": 0.0,
            "demand_charge_rate": 0.0,
            "actual_demand_charge": 0.0,
            "baseline_demand_charge": 0.0,
            "total_grid_import_cost": 0.0,
            "total_grid_export_revenue": 0.0,
            "baseline_grid_import_cost": 0.0,
            "baseline_grid_export_revenue": 0.0,
            "total_community_import_cost": 0.0,
            "total_community_export_revenue": 0.0,
            "total_community_import_kwh": 0.0,
            "total_community_export_kwh": 0.0,
            "cost_basis": cost_basis,
            "lmp_cost_usd": 0.0,
            "lmp_revenue_usd": 0.0,
            "interval_settlements": {"0": 0.0},
            "metadata": {
                "baseline_grid_bill": 0.0,
                "actual_grid_bill": 0.0,
                "actual_total_bill": 0.0,
                "savings_vs_baseline": 0.0,
                "self_sufficiency": 1.0,
                "market_type": market_type,
            },
        },
        "building_1": {
            "net_settlement": 0.0,
            "total_bought_kwh": 0.0,
            "total_sold_kwh": 0.0,
            "total_grid_import_kwh": 0.0,
            "total_grid_export_kwh": 0.0,
            "baseline_grid_import_kwh": 0.0,
            "baseline_grid_export_kwh": 0.0,
            "peak_grid_import_kw": 0.0,
            "baseline_peak_grid_import_kw": 0.0,
            "demand_charge_rate": 0.0,
            "actual_demand_charge": 0.0,
            "baseline_demand_charge": 0.0,
            "total_grid_import_cost": 0.0,
            "total_grid_export_revenue": 0.0,
            "baseline_grid_import_cost": 0.0,
            "baseline_grid_export_revenue": 0.0,
            "total_community_import_cost": 0.0,
            "total_community_export_revenue": 0.0,
            "total_community_import_kwh": 0.0,
            "total_community_export_kwh": 0.0,
            "cost_basis": cost_basis,
            "lmp_cost_usd": 0.0,
            "lmp_revenue_usd": 0.0,
            "interval_settlements": {"0": 0.0},
            "metadata": {
                "baseline_grid_bill": 0.0,
                "actual_grid_bill": 0.0,
                "actual_total_bill": 0.0,
                "savings_vs_baseline": 0.0,
                "self_sufficiency": 1.0,
                "market_type": market_type,
            },
        },
        "building_2": {
            "net_settlement": 0.0,
            "total_bought_kwh": 0.0,
            "total_sold_kwh": 0.0,
            "total_grid_import_kwh": 0.0,
            "total_grid_export_kwh": 0.0,
            "baseline_grid_import_kwh": 0.0,
            "baseline_grid_export_kwh": 0.0,
            "peak_grid_import_kw": 0.0,
            "baseline_peak_grid_import_kw": 0.0,
            "demand_charge_rate": 0.0,
            "actual_demand_charge": 0.0,
            "baseline_demand_charge": 0.0,
            "total_grid_import_cost": 0.0,
            "total_grid_export_revenue": 0.0,
            "baseline_grid_import_cost": 0.0,
            "baseline_grid_export_revenue": 0.0,
            "total_community_import_cost": 0.0,
            "total_community_export_revenue": 0.0,
            "total_community_import_kwh": 0.0,
            "total_community_export_kwh": 0.0,
            "cost_basis": cost_basis,
            "lmp_cost_usd": 0.0,
            "lmp_revenue_usd": 0.0,
            "interval_settlements": {"0": 0.0},
            "metadata": {
                "baseline_grid_bill": 0.0,
                "actual_grid_bill": 0.0,
                "actual_total_bill": 0.0,
                "savings_vs_baseline": 0.0,
                "self_sufficiency": 1.0,
                "market_type": market_type,
            },
        },
    },
    "interval_results": [
        {
            "interval_idx": 0,
            "start_timestep": 0,
            "end_timestep": 0,
            "building_settlements": {
                "building_0": 0.0,
                "building_1": 0.0,
                "building_2": 0.0,
            },
            "avg_clearing_price": 0.0,
            "total_volume_kwh": 0.0,
        }
    ],
    "total_community_volume_kwh": 0.0,
    "total_community_revenue": 0.0,
    "metadata": {
        "num_intervals": 1,
        "settlement_interval_timesteps": 1,
        "timestep_minutes": 15,
        "market_type": market_type,
    },
}
(run_dir / "settlement_result.json").write_text(json.dumps(settlement_data) + "\n")

(run_dir / "pandapower_network.json").write_text("{}")
(run_dir / "failure_history.json").write_text("[]")
(run_dir / "kpis.json").write_text("{}")
# Write the 4 plot files (deterministic release evidence)
plots_dir = run_dir / "plots"
plots_dir.mkdir(parents=True, exist_ok=True)
(plots_dir / "trajectories.png").write_bytes(b"\x89PNG\r\n\x1a\n")  # minimal PNG header
(plots_dir / "kpis.png").write_bytes(b"\x89PNG\r\n\x1a\n")
(plots_dir / "grid_diagnostics.png").write_bytes(b"\x89PNG\r\n\x1a\n")
(plots_dir / "fairness.png").write_bytes(b"\x89PNG\r\n\x1a\n")
