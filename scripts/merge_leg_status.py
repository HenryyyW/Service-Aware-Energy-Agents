#!/usr/bin/env python3
"""Aggregate protected invocation receipts and per-subset summaries.

Reads ``receipts/<subset>.json`` and ``summary_<subset>.json`` from a
protected ``baxis_rerun_*`` output directory and writes
``merge_status.json`` / ``merge_summary.json`` with:

* ``invocation_states`` — per-subset receipt state, summary finished flag
  and counts;
* ``invocations_finished`` — how many expected invocations have a valid
  completed receipt, a finished summary and complete artifact sets;
* ``plan_complete`` — true only when *every* expected subset is finished
  (primary aggregates ``main`` AND ``d_audit``; a finished ``main`` alone
  never reports plan_complete);
* ``finished`` — alias of ``plan_complete``.

Every receipt is hardened before any write: it must be ``completed``, bind
its own stored approval identity (the approval file is re-read from the
receipt's recorded path and its raw-byte digest recomputed — tampering with
either side is rejected), bind the reviewed commit / plan / phase / subset /
canonical output, pass the config/policy/uv.lock byte bindings recomputed
against the actual repository files, and every recorded cell must have a
complete artifact set. The git gate (actual HEAD == reviewed commit, clean
tree including untracked files) runs before any write. A present-but-invalid
receipt fails closed with exit 2 and zero writes; a missing receipt is
aggregated as ``missing`` with ``plan_complete=false`` (exit 0). All writes
go through exclusive temp files committed with ``os.replace``; symlinked or
non-regular targets are rejected.

Usage::

    python scripts/merge_leg_status.py --output-dir experiments/baxis_rerun_... \\
        --plan primary --phase pooltou --subsets main d_audit \\
        --reviewed-commit <40-hex> [--plan-file docs/release/run_plan.json]

    python scripts/merge_leg_status.py --self-test
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional

try:
    from scripts import release_gate as rg
    from scripts import run_benchmark_supervisor as sup
except ImportError:  # direct script execution
    import release_gate as rg  # type: ignore
    import run_benchmark_supervisor as sup  # type: ignore

REPO = Path(__file__).resolve().parents[1]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", default=None)
    parser.add_argument("--plan", default=None, choices=list(rg.PLANS))
    parser.add_argument("--phase", default=None, choices=list(rg.PHASES))
    parser.add_argument("--subsets", nargs="+", default=None)
    parser.add_argument("--reviewed-commit", default=None)
    parser.add_argument("--plan-file", default="docs/release/run_plan.json")
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Run the built-in fixture self-test (uses only temp directories)",
    )
    return parser


def _subset_errors(plan: str, subsets: list[str]) -> list[str]:
    allowed = rg.FALLBACK_SUBSETS if plan == "fallback" else rg.PRIMARY_SUBSETS
    return [
        f"subset '{subset}' not allowed for plan '{plan}' "
        f"(allowed: {', '.join(allowed)})"
        for subset in subsets
        if subset not in allowed
    ]


def _load_json(path: Path) -> tuple[Optional[object], Optional[str]]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except FileNotFoundError:
        return None, f"{path} not found"
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"{path} unreadable/corrupt: {exc}"


def hardened_subset_errors(
    receipt_path: Path,
    output_dir: Path,
    *,
    plan: str,
    phase: str,
    subset: str,
    reviewed_commit: str,
    plan_doc: dict,
) -> list[str]:
    """Full hardening of one stored receipt (read-only)."""
    errors: list[str] = []
    receipt, load_error = _load_json(receipt_path)
    if load_error:
        return [f"receipt {load_error}"]
    rg.invocation_id_for(plan, phase, subset)
    approval_path = receipt.get("approval_path") if isinstance(receipt, dict) else None
    if not isinstance(approval_path, str) or not approval_path:
        return ["receipt approval_path missing"]
    approval_file = Path(approval_path)
    if not approval_file.is_absolute():
        approval_file = Path(os.path.abspath(REPO / approval_file))
    try:
        approval = rg.load_approval(approval_file, REPO, approval_root=rg.APPROVAL_ROOT)
    except rg.GateError as exc:
        return [
            f"receipt's stored approval identity failed: {exc} "
            f"(approval tamper or move rejected)"
        ]
    cells, inventory_errors = rg.derive_inventory(plan_doc, plan, phase, subset)
    errors.extend(inventory_errors)
    policy_paths: dict[str, Path] = {}  # merge doesn't have policy context
    input_bindings_map, _ = rg.input_binding_map(cells, REPO, policy_paths=policy_paths)
    expected_identity = rg.expected_approval_identity(
        plan=plan,
        phase=phase,
        subset=subset,
        plan_id=plan_doc.get("plan_id", ""),
        reviewed_commit=reviewed_commit,
        inventory_sha256=rg.inventory_digest(cells),
        output_dir=output_dir,
        environment_lock_sha256=plan_doc.get("environment_lock_sha256", ""),
        max_steps=rg.REQUIRED_MAX_STEPS,
        retries=rg.REQUIRED_RETRIES,
        python_version=rg.REQUIRED_PYTHON_VERSION,
        input_bindings=input_bindings_map,
    )
    # Use shared contract stored_receipt_errors which validates receipt schema,
    # approval binding, artifact set, and run_ids.
    policy_paths: dict[str, Path] = {}  # merge doesn't have policy context
    stored_errors, _ = rg.stored_receipt_errors(
        receipt_path,
        repo_root=REPO,
        output_dir=output_dir,
        cells=cells,
        expected_approval=expected_identity,
        bound_inputs=rg.bound_input_bindings(cells, REPO, policy_paths=policy_paths),
        approval_root=rg.APPROVAL_ROOT,
    )
    errors.extend(stored_errors)

    # Additional checks: approval/receipt field consistency
    approval_doc = approval.doc
    for key in ("plan", "phase", "subset", "reviewed_commit"):
        if approval_doc.get(key) != receipt.get(key):
            errors.append(
                f"approval {key} {approval_doc.get(key)!r} != receipt "
                f"{receipt.get(key)!r} (approval/recipient mismatch)"
            )
    if approval_doc.get("output_dir") != str(Path(os.path.abspath(output_dir))):
        errors.append(
            f"approval output_dir {approval_doc.get('output_dir')!r} "
            f"!= output dir {output_dir!r}"
        )
    # Verify every receipt cell has complete artifacts
    cells_list = receipt.get("cells") if isinstance(receipt, dict) else None
    if isinstance(cells_list, list):
        for run_id in cells_list:
            parsed = rg.parse_run_id(str(run_id))
            if parsed is None:
                errors.append(f"receipt cell '{run_id}' is not a run id")
                continue
            scenario_id, controller, seed = parsed
            cell_dir = (
                Path(output_dir) / scenario_id / f"{scenario_id}_{controller}_{seed}"
            )
            result, manifest = cell_dir / "result.json", cell_dir / "manifest.json"
            if not (
                result.is_file() and result.stat().st_size > 0 and manifest.is_file()
            ):
                errors.append(
                    f"receipt cell {run_id}: artifact set missing/incomplete "
                    f"({result})"
                )
    return errors


def merge(
    output_dir: Path,
    *,
    plan: str,
    phase: str,
    subsets: list[str],
    reviewed_commit: str,
    plan_file: str,
) -> int:
    output_dir = Path(output_dir)
    plan_path = Path(plan_file)
    if not plan_path.is_absolute():
        plan_path = REPO / plan_path
    # Gate order: CLI sanity, git gate (before any write), then receipts.
    errors: list[str] = _subset_errors(plan, subsets)
    if errors:
        print("[merge] REJECTED:")
        for error in errors:
            print(f"  - {error}")
        return 2
    gate_errors = rg.git_gate_errors(REPO, reviewed_commit)
    if gate_errors:
        print("[merge] GIT GATE FAILED (nothing written):")
        for error in gate_errors:
            print(f"  - {error}")
        return 2
    try:
        plan_doc = rg.load_plan_file(plan_path)
    except rg.GateError as exc:
        print(f"[merge] REJECTED: {exc}")
        return 2
    if plan_doc.get("reviewed_commit") != reviewed_commit:
        print(
            f"[merge] REJECTED: plan reviewed_commit "
            f"{plan_doc.get('reviewed_commit')!r} != --reviewed-commit "
            f"{reviewed_commit!r}"
        )
        return 2

    # (7) Determine required subsets from plan document, not CLI subset length
    # Primary requires main AND d_audit; fallback requires all
    required_subsets = (
        list(rg.PRIMARY_SUBSETS) if plan == "primary" else list(rg.FALLBACK_SUBSETS)
    )
    # Validate CLI subsets are subset of required
    for subset in subsets:
        if subset not in required_subsets:
            print(
                f"[merge] REJECTED: subset '{subset}' not in required subsets for plan '{plan}'"
            )
            return 2

    invocation_states: dict[str, dict] = {}
    invalid = False
    for subset in required_subsets:
        receipt_path = output_dir / "receipts" / f"{subset}.json"
        if not os.path.lexists(receipt_path):
            invocation_states[subset] = {"receipt_state": "missing"}
            print(f"[merge] {subset}: receipt missing (plan stays incomplete)")
            continue
        subset_errors = hardened_subset_errors(
            receipt_path,
            output_dir,
            plan=plan,
            phase=phase,
            subset=subset,
            reviewed_commit=reviewed_commit,
            plan_doc=plan_doc,
        )
        if subset_errors:
            invalid = True
            print(f"[merge] {subset}: RECEIPT HARDENING FAILED (nothing written):")
            for error in subset_errors:
                print(f"  - {error}")
            continue
        summary, summary_error = _load_json(output_dir / f"summary_{subset}.json")
        summary_finished = bool(
            isinstance(summary, dict) and summary.get("finished") is True
        )
        counts = (
            summary.get("counts")
            if isinstance(summary, dict) and isinstance(summary.get("counts"), dict)
            else {}
        )
        invocation_states[subset] = {
            "receipt_state": "completed",
            "summary_finished": summary_finished,
            "counts": counts,
        }
        print(
            f"[merge] {subset}: valid completed receipt, summary finished={summary_finished}"
        )
    if invalid:
        print("[merge] failing closed: invalid receipt present, nothing written")
        return 2

    invocations_finished = sum(
        1
        for state in invocation_states.values()
        if state.get("receipt_state") == "completed"
        and state.get("summary_finished") is True
    )
    # plan_complete=true only when ALL required subsets are finished
    plan_complete = (
        invocations_finished == len(required_subsets) and invocations_finished > 0
    )
    aggregate = {
        "schema_version": 1,
        "output_dir": str(output_dir),
        "output_dir_name": output_dir.name,
        "run_plan_id": plan_doc.get("plan_id"),
        "plan": plan,
        "phase": phase,
        "expected_subsets": required_subsets,
        "reviewed_commit": reviewed_commit,
        "invocation_states": invocation_states,
        "invocations_finished": invocations_finished,
        "plan_complete": plan_complete,
        "finished": plan_complete,
        "updated_at": sup.utc_now(),
    }
    for name in ("merge_status.json", "merge_summary.json"):
        target = output_dir / name
        if os.path.lexists(target) and (
            os.path.islink(target) or not os.path.isfile(target)
        ):
            print(f"[merge] REJECTED: {target} is a symlink or non-regular file")
            return 2
    rg.atomic_write_json(output_dir / "merge_status.json", aggregate)
    rg.atomic_write_json(output_dir / "merge_summary.json", aggregate)
    print(
        f"[merge] wrote merge_status.json/merge_summary.json: "
        f"invocations_finished={invocations_finished}/{len(required_subsets)} "
        f"plan_complete={plan_complete}"
    )
    return 0


# --------------------------------------------------------------------------- #
# self-test (hermetic fixtures; never touches the real repo)
# --------------------------------------------------------------------------- #
def self_test() -> int:
    from datetime import datetime, timezone

    try:
        from scripts import preflight_rerun as pf
    except ImportError:  # direct script execution
        import preflight_rerun as pf  # type: ignore

    failures: list[str] = []
    checks = 0

    def check(label: str, condition: bool, detail: str = "") -> None:
        nonlocal checks
        checks += 1
        if condition:
            print(f"[merge-self-test] PASS {label}")
        else:
            failures.append(label)
            print(f"[merge-self-test] FAIL {label} {detail}")

    def run_id_for_cell(cell: dict) -> str:
        return f"{cell['scenario_id']}_{cell['controller']}_{cell['seed']}"

    original_repo = REPO
    global_repos = [sup.REPO]
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = pf._fixture_repo(root)
            commit = pf._commit_of(repo)
            plan_path = pf._write_plan(repo, commit)
            output_dir = (
                root
                / "out"
                / (f"baxis_rerun_pooltou_contract60_{commit[:7]}_2026-11-23_primary")
            )
            # Approvals must be at canonical location
            approval_root = root / "approval-root"

            def _write_valid_artifacts(
                run_dir: Path, commit: str, scenario_id: str, controller: str, seed: int
            ):
                """Write writer-shaped contract-valid result.json, manifest.json, and all required companion artifacts."""
                import hashlib

                config_payload = b"scenario: d"
                scenario_config_sha256 = hashlib.sha256(config_payload).hexdigest()
                result_data = {
                    "run_id": run_dir.name,
                    "scenario_id": scenario_id,
                    "controller_type": controller,
                    "controller_config": {},
                    "status": "completed",
                    "random_seed": seed,
                    "start_time": "2026-11-23T00:00:00+00:00",
                    "end_time": "2026-11-23T00:30:00+00:00",
                    "scenario_config_sha256": scenario_config_sha256,
                    "git_commit": commit,
                    "pricing_regime": "pool_tou",
                    "cost_basis": "tariff",
                    "energy": {"total_cost": 1.0},
                    "service": {},
                    "grid": {},
                    "agent": {},
                    "energy_sharing": {
                        "market_type": "uniform_price",
                        "timestep_minutes": 15,
                        "total_community_volume_kwh": 0.0,
                        "total_community_revenue": 0.0,
                        "baseline_grid_bill": 0.0,
                        "actual_grid_bill": 0.0,
                        "actual_total_bill": 0.0,
                        "total_savings_vs_baseline": 0.0,
                        "per_member": {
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
                        },
                    },
                }
                manifest_data = {
                    "run_id": run_dir.name,
                    "scenario_id": scenario_id,
                    "controller": {"type": controller},
                    "random_seed": seed,
                    "scenario_config_sha256": scenario_config_sha256,
                    "git_commit": commit,
                    "git_dirty": False,
                    "python": "3.11.17",
                    "packages": {"numpy": "1.26.0"},
                    "timestep_minutes": 15,
                    "history_steps": 168,
                    "pricing_regime": "pool_tou",
                    "cost_basis": "tariff",
                }
                run_dir.mkdir(parents=True, exist_ok=True)
                (run_dir / "result.json").write_text(json.dumps(result_data))
                (run_dir / "manifest.json").write_text(json.dumps(manifest_data))
                # Write all required companion artifacts for protected sharing-enabled phases
                (run_dir / "trajectories.jsonl").write_text('{"timestep": 0}\n')
                (run_dir / "grid_diagnostics.jsonl").write_text('{"timestep": 0}\n')
                (run_dir / "fairness.jsonl").write_text('{"timestep": 0}\n')
                # Zero-trade market_results.jsonl that passes all contract validations
                market_data = {
                    "timestep": 0,
                    "market_type": "uniform_price",
                    "clearing_price": 0.0,
                    "trades": {"building_0": 0.0, "building_1": 0.0, "building_2": 0.0},
                    "settlements": {
                        "building_0": 0.0,
                        "building_1": 0.0,
                        "building_2": 0.0,
                    },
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
                (run_dir / "market_results.jsonl").write_text(
                    json.dumps(market_data) + "\n"
                )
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
                            "cost_basis": "tariff",
                            "lmp_cost_usd": 0.0,
                            "lmp_revenue_usd": 0.0,
                            "interval_settlements": {"0": 0.0},
                            "metadata": {
                                "baseline_grid_bill": 0.0,
                                "actual_grid_bill": 0.0,
                                "actual_total_bill": 0.0,
                                "savings_vs_baseline": 0.0,
                                "self_sufficiency": 1.0,
                                "market_type": "uniform_price",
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
                            "cost_basis": "tariff",
                            "lmp_cost_usd": 0.0,
                            "lmp_revenue_usd": 0.0,
                            "interval_settlements": {"0": 0.0},
                            "metadata": {
                                "baseline_grid_bill": 0.0,
                                "actual_grid_bill": 0.0,
                                "actual_total_bill": 0.0,
                                "savings_vs_baseline": 0.0,
                                "self_sufficiency": 1.0,
                                "market_type": "uniform_price",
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
                            "cost_basis": "tariff",
                            "lmp_cost_usd": 0.0,
                            "lmp_revenue_usd": 0.0,
                            "interval_settlements": {"0": 0.0},
                            "metadata": {
                                "baseline_grid_bill": 0.0,
                                "actual_grid_bill": 0.0,
                                "actual_total_bill": 0.0,
                                "savings_vs_baseline": 0.0,
                                "self_sufficiency": 1.0,
                                "market_type": "uniform_price",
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
                        "market_type": "uniform_price",
                    },
                }
                (run_dir / "settlement_result.json").write_text(
                    json.dumps(settlement_data) + "\n"
                )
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

            def make_invocation(subset: str, cell: tuple[str, str, str, int]) -> Path:
                scenario_id, config, controller, seed = cell
                approval_dir = approval_root / "primary" / "pooltou" / subset
                approval_dir.mkdir(parents=True, exist_ok=True)
                approval_path = approval_dir / "ap-001.json"
                # Use the same inventory cell for both subsets
                inventory_cell = {
                    "scenario_id": scenario_id,
                    "config": config,
                    "controller": controller,
                    "seed": seed,
                }
                inventory_sha = rg.inventory_digest([inventory_cell])
                lock_sha = rg.sha256_file(repo / "uv.lock")
                pf._write_approval(
                    approval_path,
                    commit=commit,
                    output_dir=output_dir,
                    subset=subset,
                    approval_id="ap-001",
                    inventory_sha256=inventory_sha,
                    environment_lock_sha256=lock_sha,
                    repo=repo,
                    cells=[inventory_cell],
                )
                run_id = f"{scenario_id}_{controller}_{seed}"
                cell_dir = output_dir / scenario_id / run_id
                _write_valid_artifacts(cell_dir, commit, scenario_id, controller, seed)
                summary = {
                    "finished": True,
                    "counts": {"completed": 1},
                    "runs": [{"run_id": run_id, "state": "completed"}],
                }
                (output_dir / f"summary_{subset}.json").write_text(
                    json.dumps(summary, indent=2)
                )
                # Build proper receipt using shared contract
                cells_list = [
                    {
                        "scenario_id": scenario_id,
                        "config": config,
                        "controller": controller,
                        "seed": seed,
                    }
                ]
                config_path, config_sha256 = rg.config_binding(cells_list, repo)
                policy_path, policy_sha256 = rg.policy_binding(cells_list, repo)
                artifact_hashes, _ = rg.artifact_set_from_disk(
                    output_dir,
                    cells_list,
                    repo,
                    bound_inputs=rg.bound_input_bindings(cells_list, repo),
                )
                run_ids = [run_id_for_cell(c) for c in cells_list]
                # Build input_bindings for receipt
                input_bindings_map, _ = rg.input_binding_map(cells_list, repo)
                payload = rg.receipt_payload(
                    plan="primary",
                    phase="pooltou",
                    subset=subset,
                    plan_id="plan-fixture",
                    reviewed_commit=commit,
                    output_dir=output_dir,
                    inventory_sha256=rg.inventory_digest(cells_list),
                    approval_path=approval_path,
                    approval_sha256=rg.sha256_file(approval_path),
                    config_path=config_path,
                    config_sha256=config_sha256,
                    policy_path=policy_path,
                    policy_sha256=policy_sha256,
                    started_at=datetime.now(timezone.utc).isoformat(),
                    completed_at=datetime.now(timezone.utc).isoformat(),
                    run_ids=run_ids,
                    artifact_hashes=artifact_hashes,
                    input_bindings=input_bindings_map,
                    environment_lock_sha256=rg.sha256_file(repo / "uv.lock"),
                )
                receipts = output_dir / "receipts"
                receipts.mkdir(parents=True, exist_ok=True)
                receipt_path = receipts / f"{subset}.json"
                approval_rec = rg.load_approval(approval_path, repo, approval_root=approval_root)
                rg.write_receipt(receipt_path, payload, approval=approval_rec.doc, approval_sha256=rg.sha256_file(approval_path), checkout_root=repo)
                return receipt_path

            def run_merge(**overrides) -> int:
                values = dict(
                    output_dir=str(output_dir),
                    plan="primary",
                    phase="pooltou",
                    subsets=["main", "d_audit"],
                    reviewed_commit=commit,
                    plan_file=str(plan_path),
                    self_test=False,
                )
                values.update(overrides)
                args = argparse.Namespace(**values)
                # Override APPROVAL_ROOT for the test
                import scripts.release_gate as rg

                rg.APPROVAL_ROOT = approval_root
                return merge(
                    Path(args.output_dir),
                    plan=args.plan,
                    phase=args.phase,
                    subsets=args.subsets,
                    reviewed_commit=args.reviewed_commit,
                    plan_file=args.plan_file,
                )

            sup.REPO = repo
            globals()["REPO"] = repo
            main_cell = ("scenario_d", "configs/scenario_d.yaml", "rule_based", 42)
            audit_cell = ("scenario_d", "configs/scenario_d.yaml", "rule_based", 42)
            (repo / "configs" / "scenario_d.yaml").write_text("scenario: d\n")
            _git_quiet(repo, "add", "-A")
            try:
                _git_quiet(repo, "commit", "-qm", "scenario d config")
            except subprocess.CalledProcessError:
                pass  # No changes to commit
            commit = pf._commit_of(repo)
            plan_path = pf._write_plan(repo, commit)

            make_invocation("main", main_cell)
            make_invocation("d_audit", audit_cell)
            # 1. both invocations valid -> plan_complete
            code = run_merge()
            status = json.loads((output_dir / "merge_status.json").read_text())
            check("both invocations aggregated (exit 0)", code == 0)
            check(
                "plan_complete true with main+d_audit finished",
                status["plan_complete"] is True,
            )
            check("invocations_finished == 2", status["invocations_finished"] == 2)
            check("finished mirrors plan_complete", status["finished"] is True)
            # 2. tampered receipt digest fails closed
            receipt_path = output_dir / "receipts" / "main.json"
            receipt = json.loads(receipt_path.read_text())
            receipt["artifact_hashes"]["result.json"] = "f" * 64
            receipt_path.write_text(json.dumps(receipt, indent=2))
            code = run_merge()
            check("tampered receipt artifact fails closed (exit 2)", code == 2)
            # Restore
            (output_dir / "receipts" / "main.json").unlink()
            make_invocation("main", main_cell)
            # 3. tampered approval file (digest mismatch) fails closed
            approval_path = (
                approval_root / "primary" / "pooltou" / "main" / "ap-001.json"
            )
            original = approval_path.read_text()
            doc = json.loads(original)
            doc["approver"] = "someone-else"
            approval_path.write_text(json.dumps(doc, indent=2))
            code = run_merge()
            check("tampered approval file fails closed (exit 2)", code == 2)
            approval_path.write_text(original)
            # 4. missing artifact set for a receipt cell fails closed
            cell_dir = output_dir / "scenario_d" / "scenario_d_rule_based_42"
            (cell_dir / "result.json").unlink()
            code = run_merge()
            check("receipt cell without artifacts fails closed", code == 2)
            # Restore valid artifacts for subsequent tests
            _write_valid_artifacts(cell_dir, commit, "scenario_d", "rule_based", 42)
            # 5. missing d_audit receipt -> partial aggregation, plan_complete false
            receipt_path = output_dir / "receipts" / "d_audit.json"
            saved = receipt_path.read_text()
            receipt_path.unlink()
            code = run_merge()
            status = json.loads((output_dir / "merge_status.json").read_text())
            check("missing receipt aggregates as missing (exit 0)", code == 0)
            check(
                "plan_complete false with a missing receipt",
                status["plan_complete"] is False,
            )
            check(
                "d_audit state missing",
                status["invocation_states"]["d_audit"]["receipt_state"] == "missing",
            )
            check("invocations_finished == 1", status["invocations_finished"] == 1)
            receipt_path.write_text(saved)
            # 6. symlinked merge_status.json target is rejected
            victim = root / "victim.json"
            victim.write_text("do not clobber\n")
            link = output_dir / "merge_status.json"
            (output_dir / "merge_status.json").unlink()
            symlink_supported = True
            try:
                os.symlink(victim, link)
            except (OSError, NotImplementedError):
                symlink_supported = False
                print(
                    "[merge-self-test] SKIP symlink target check "
                    "(creating symlinks is not permitted on this account)"
                )
            if symlink_supported:
                code = run_merge()
                check("symlinked merge target rejected (exit 2)", code == 2)
                check(
                    "symlink victim untouched",
                    victim.read_text() == "do not clobber\n",
                )
                link.unlink()
            # 7. dirty tree fails the git gate
            (repo / "untracked.txt").write_text("dirty\n")
            code = run_merge()
            check("dirty/untracked tree fails the git gate (exit 2)", code == 2)
            (repo / "untracked.txt").unlink()
            # 8. wrong reviewed commit
            code = run_merge(reviewed_commit="b" * 40)
            check("wrong reviewed commit rejected (exit 2)", code == 2)
    finally:
        sup.REPO = global_repos[0]
        globals()["REPO"] = original_repo

    if failures:
        print(
            f"[merge-self-test] {len(failures)}/{checks} check(s) FAILED: "
            + "; ".join(failures)
        )
        return 1
    print(f"[merge-self-test] all {checks} checks passed")
    return 0


def _git_quiet(repo: Path, *args: str) -> None:
    import subprocess

    subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.self_test:
        return self_test()
    missing = [
        name
        for name in ("output_dir", "plan", "phase", "subsets", "reviewed_commit")
        if not getattr(args, name)
    ]
    if missing:
        print(
            "[merge] REJECTED: missing flags: "
            + ", ".join(f"--{name.replace('_', '-')}" for name in missing)
        )
        return 2
    return merge(
        Path(args.output_dir),
        plan=args.plan,
        phase=args.phase,
        subsets=args.subsets,
        reviewed_commit=args.reviewed_commit,
        plan_file=args.plan_file,
    )


if __name__ == "__main__":
    sys.exit(main())
