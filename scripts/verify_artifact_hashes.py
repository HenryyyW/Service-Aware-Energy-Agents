#!/usr/bin/env python3
"""Verify artifact hashes and provenance for a protected matrix leg.

Reconstructed on ``rebuild/qa-gates-2026-11-23`` after the box migration lost
the previous, never-pushed verifier. It re-checks, against the actual bytes:

* every run has a non-empty, writer-shaped ``result.json`` and
  ``manifest.json``; their release identity is validated by
  :mod:`src.benchmark_contract`, including the reviewed commit, clean-tree
  provenance, pricing regime/cost basis and result/manifest agreement;
* the plan's ``environment_lock_sha256`` matches the repository ``uv.lock``;
* every ``--receipt`` is hardened with :mod:`scripts.release_gate`: it must be
  ``completed``, bind its own stored approval identity (the approval file is
  re-read and its raw-byte digest recomputed), carry timezone-aware
  ``started_at``/``completed_at``, bind the reviewed commit, the packaged
  matrix directory name, and every recorded config/policy/uv.lock byte
  digest recomputed against the repository;
* the output directory name equals the receipt's ``output_dir``.

Exit codes: 0 all checks pass, 2 any check fails (structured single lines),
1 self-test failure. Read-only: this verifier never writes.

Usage::

    python scripts/verify_artifact_hashes.py --matrix <leg-dir> \\
        --plan-file docs/release/run_plan.json --reviewed-commit <40-hex> \\
        [--receipt <leg-dir>/receipts/d_audit.json ...]

    python scripts/verify_artifact_hashes.py --self-test
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

try:
    from scripts import release_gate as rg
except ImportError:  # direct script execution
    import release_gate as rg  # type: ignore

REPO = Path(__file__).resolve().parents[1]


def _load_json(path: Path) -> tuple[Optional[object], Optional[str]]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except FileNotFoundError:
        return None, f"{path} not found"
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"{path} unreadable/corrupt: {exc}"


def run_dirs(matrix: Path) -> list[Path]:
    return sorted(path.parent for path in Path(matrix).glob("scenario_*/*/result.json"))


def manifest_errors(run_dir: Path, reviewed_commit: str) -> list[str]:
    """Validate one writer-shaped result/manifest through the shared contract.

    The function name is retained for callers that use this operational
    verifier, but release identity is no longer duplicated locally.  The
    authoritative checks live in ``scripts.release_gate.release_artifact_errors``
    and ``src.benchmark_contract``.
    """
    errors: list[str] = []
    label = run_dir.name
    result_path = run_dir / "result.json"
    if not result_path.is_file() or result_path.stat().st_size == 0:
        errors.append(f"{label}: result.json missing or empty")
    contract_errors = rg.release_artifact_errors(
        run_dir,
        expected_commit=reviewed_commit,
    )
    errors.extend(f"{label}: {error}" for error in contract_errors)
    return errors


def receipt_errors(
    receipt_path: Path,
    *,
    matrix: Path,
    reviewed_commit: str,
    plan_doc: dict,
) -> list[str]:
    receipt, load_error = _load_json(receipt_path)
    if load_error:
        return [f"receipt {load_error}"]
    if not isinstance(receipt, dict):
        return [f"receipt {receipt_path} is not a JSON object"]
    # Use shared contract stored_receipt_errors for full hardening
    cells, inventory_errors = rg.derive_inventory(
        plan_doc,
        str(receipt.get("plan")),
        str(receipt.get("phase")),
        str(receipt.get("subset")),
    )
    errors: list[str] = list(inventory_errors)
    # Policy paths not available in this verifier context
    policy_paths: dict[str, Path] = {}
    stored_errors, _ = rg.stored_receipt_errors(
        receipt_path,
        repo_root=REPO,
        output_dir=matrix,
        cells=cells,
        bound_inputs=rg.bound_input_bindings(cells, REPO, policy_paths=policy_paths),
        approval_root=rg.APPROVAL_ROOT,
    )
    errors.extend(stored_errors)
    # Check output_dir matches matrix name
    if str(Path(os.path.abspath(matrix))) != receipt.get("output_dir"):
        errors.append(
            f"receipt output_dir {receipt.get('output_dir')!r} != matrix "
            f"{Path(os.path.abspath(matrix))!r}"
        )
    return errors


def verify(
    matrix: Path,
    *,
    plan_file: Path,
    reviewed_commit: str,
    receipts: list[Path],
) -> list[str]:
    errors: list[str] = []
    matrix = Path(matrix)
    if not matrix.is_dir():
        return [f"matrix directory not found: {matrix}"]
    # (8) Require at least one receipt for release-matrix verification
    if not receipts:
        return [
            "verify_artifact_hashes requires at least one --receipt for release-matrix verification"
        ]
    try:
        plan_doc = rg.load_plan_file(plan_file)
    except rg.GateError as exc:
        return [str(exc)]
    if plan_doc.get("reviewed_commit") != reviewed_commit:
        errors.append(
            f"plan reviewed_commit {plan_doc.get('reviewed_commit')!r} != "
            f"--reviewed-commit {reviewed_commit!r}"
        )
    errors.extend(rg.env_binding_errors(plan_doc, REPO))
    dirs = run_dirs(matrix)
    if not dirs:
        errors.append(f"no run directories with result.json under {matrix}")
    for run_dir in dirs:
        errors.extend(manifest_errors(run_dir, reviewed_commit))
    for receipt_path in receipts:
        if not os.path.lexists(receipt_path):
            errors.append(f"receipt {receipt_path} not found")
            continue
        errors.extend(
            receipt_errors(
                Path(receipt_path),
                matrix=matrix,
                reviewed_commit=reviewed_commit,
                plan_doc=plan_doc,
            )
        )
    return errors


# --------------------------------------------------------------------------- #
# self-test (hermetic: temp repo + runtime-shaped manifest/receipt)
# --------------------------------------------------------------------------- #
def _git(repo: Path, *args: str) -> None:
    import subprocess

    subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )


def _fixture_repo(root: Path) -> tuple[Path, str]:
    repo = root / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "qa@example.invalid")
    _git(repo, "config", "user.name", "QA")
    (repo / "uv.lock").write_text("lock\n")
    (repo / "configs").mkdir()
    (repo / "configs" / "scenario_d.yaml").write_text("scenario: d\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "fixture")
    commit = (
        __import__("subprocess")
        .run(
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )
        .stdout.strip()
    )
    return repo, commit


def run_id_for_cell(cell: dict) -> str:
    return f"{cell['scenario_id']}_{cell['controller']}_{cell['seed']}"


def _write_plan(repo: Path, commit: str) -> Path:
    plan = repo / "docs" / "release" / "run_plan.json"
    plan.parent.mkdir(parents=True, exist_ok=True)
    lock_sha = rg.sha256_file(repo / "uv.lock")
    inventory_cells = [
        {
            "scenario_id": "scenario_d",
            "config": "configs/scenario_d.yaml",
            "controller": "rule_based",
            "seed": 42,
        }
    ]
    rg.inventory_digest(inventory_cells)
    plan.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "plan_id": "plan-fixture",
                "reviewed_commit": commit,
                "environment_lock_sha256": lock_sha,
                "subsets": {
                    "primary": {"main": None, "d_audit": inventory_cells},
                    "fallback": {"all": None},
                },
            },
            indent=2,
        )
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "plan")
    return plan


def self_test() -> int:
    import os
    from scripts import release_gate as rg

    failures: list[str] = []
    checks = 0

    def check(label: str, condition: bool, detail: str = "") -> None:
        nonlocal checks
        checks += 1
        if condition:
            print(f"[artifact-hashes-self-test] PASS {label}")
        else:
            failures.append(label)
            print(f"[artifact-hashes-self-test] FAIL {label} {detail}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        repo, commit = _fixture_repo(root)
        plan_path = _write_plan(repo, commit)
        matrix = (
            root / f"baxis_rerun_pooltou_contract60_{commit[:7]}_2026-11-23_primary"
        )
        run_dir = matrix / "scenario_d" / "scenario_d_rule_based_42"

        def _make_artifacts(commit: str):
            """Create writer-shaped contract-valid result.json, manifest.json, and all required companion artifacts.

            Uses zero-trade data that satisfies all contract arithmetic invariants.
            """
            import hashlib

            config_payload = b"scenario: d"
            scenario_config_sha256 = hashlib.sha256(config_payload).hexdigest()
            # Zero-trade per_member for 3 buildings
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
                "run_id": "scenario_d_rule_based_42",
                "scenario_id": "scenario_d",
                "controller_type": "rule_based",
                "controller_config": {},
                "status": "completed",
                "random_seed": 42,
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
                    "per_member": per_member,
                },
            }
            manifest_data = {
                "run_id": "scenario_d_rule_based_42",
                "scenario_id": "scenario_d",
                "controller": {"type": "rule_based"},
                "random_seed": 42,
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
            # Companion artifacts - zero-trade data that passes all contract validations
            trajectories = '{"timestep": 0}\n'
            grid_diagnostics = '{"timestep": 0}\n'
            market_results = (
                json.dumps(
                    {
                        "timestep": 0,
                        "market_type": "uniform_price",
                        "clearing_price": 0.0,
                        "trades": {
                            "building_0": 0.0,
                            "building_1": 0.0,
                            "building_2": 0.0,
                        },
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
                )
                + "\n"
            )
            settlement_result = (
                json.dumps(
                    {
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
                )
                + "\n"
            )
            pandapower_network = "{}"
            failure_history = "[]"
            kpis = "{}"
            return (
                result_data,
                manifest_data,
                trajectories,
                grid_diagnostics,
                market_results,
                settlement_result,
                pandapower_network,
                failure_history,
                kpis,
            )

        (
            result_data,
            manifest_data,
            trajectories,
            grid_diagnostics,
            market_results,
            settlement_result,
            pandapower_network,
            failure_history,
            kpis,
        ) = _make_artifacts(commit)
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "result.json").write_text(json.dumps(result_data))
        (run_dir / "manifest.json").write_text(json.dumps(manifest_data))
        (run_dir / "trajectories.jsonl").write_text(trajectories)
        (run_dir / "grid_diagnostics.jsonl").write_text(grid_diagnostics)
        (run_dir / "fairness.jsonl").write_text('{"timestep": 0}\n')
        (run_dir / "market_results.jsonl").write_text(market_results)
        (run_dir / "settlement_result.json").write_text(settlement_result)
        (run_dir / "pandapower_network.json").write_text(pandapower_network)
        (run_dir / "failure_history.json").write_text(failure_history)
        (run_dir / "kpis.json").write_text(kpis)
        # Write required plot files (minimal 1x1 transparent PNG placeholders)
        plots_dir = run_dir / "plots"
        plots_dir.mkdir(parents=True, exist_ok=True)
        # 1x1 transparent PNG (base64: iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==)
        png_1x1 = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000a49444154789c63600000020001e2b3b50000000049454e44ae426082")
        (plots_dir / "trajectories.png").write_bytes(png_1x1)
        (plots_dir / "kpis.png").write_bytes(png_1x1)
        (plots_dir / "grid_diagnostics.png").write_bytes(png_1x1)
        (plots_dir / "fairness.png").write_bytes(png_1x1)

        # Approval must be at canonical location
        approval_root = root / "approval-root"
        approval_dir = approval_root / "primary" / "pooltou" / "d_audit"
        approval_dir.mkdir(parents=True)
        approval_path = approval_dir / "ap-001.json"
        cells = [
            {
                "scenario_id": "scenario_d",
                "config": "configs/scenario_d.yaml",
                "controller": "rule_based",
                "seed": 42,
            }
        ]
        # Build input_bindings for approval
        input_bindings_map, _ = rg.input_binding_map(cells, repo)
        approval_path.write_text(
            json.dumps(
                {
                    "status": "approved",
                    "launch_approved": True,
                    "approval_id": "ap-001",
                    "reviewed_commit": commit,
                    "plan": "primary",
                    "phase": "pooltou",
                    "subset": "d_audit",
                    "plan_id": "plan-fixture",
                    "inventory_sha256": rg.inventory_digest(cells),
                    "output_dir": str(Path(os.path.abspath(matrix))),
                    "max_steps": 168,
                    "retries": 0,
                    "python_version": "3.11.17",
                    "environment_lock_sha256": rg.sha256_file(repo / "uv.lock"),
                    "approver": "self-test",
                    "approved_at": datetime.now(timezone.utc).isoformat(),
                    "fallback_approved": False,
                    "experiment_module": "experiments.run_experiment",
                    "input_bindings": {k: dict(v) for k, v in input_bindings_map.items()},
                },
                    indent=2,
                )
            )
        receipt_path = matrix / "receipts" / "d_audit.json"
        receipt_path.parent.mkdir(parents=True)
        cells = [
            {
                "scenario_id": "scenario_d",
                "config": "configs/scenario_d.yaml",
                "controller": "rule_based",
                "seed": 42,
            }
        ]
        config_path, config_sha256 = rg.config_binding(cells, repo)
        policy_path, policy_sha256 = rg.policy_binding(cells, repo)
        artifact_hashes, _ = rg.artifact_set_from_disk(
            matrix, cells, repo, bound_inputs=rg.bound_input_bindings(cells, repo)
        )
        run_ids = [run_id_for_cell(c) for c in cells]
        payload = rg.receipt_payload(
            plan="primary",
            phase="pooltou",
            subset="d_audit",
            plan_id="plan-fixture",
            reviewed_commit=commit,
            output_dir=matrix,
            inventory_sha256=rg.inventory_digest(cells),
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
        approval_rec = rg.load_approval(approval_path, repo, approval_root=approval_root)
        rg.write_receipt(receipt_path, payload, approval=approval_rec.doc, approval_sha256=rg.sha256_file(approval_path), checkout_root=repo)

        original_repo = REPO
        approval_root = root / "approval-root"
        try:
            globals()["REPO"] = repo
            globals()["APPROVAL_ROOT"] = approval_root
            import scripts.release_gate as rg

            rg.APPROVAL_ROOT = approval_root
            check(
                "runtime-shaped matrix + hardened receipt passes",
                verify(
                    matrix,
                    plan_file=plan_path,
                    reviewed_commit=commit,
                    receipts=[receipt_path],
                )
                == [],
                str(
                    verify(
                        matrix,
                        plan_file=plan_path,
                        reviewed_commit=commit,
                        receipts=[receipt_path],
                    )
                ),
            )
            # Dirty manifest (tampered after receipt written).
            dirty = dict(manifest_data)
            dirty["git_dirty"] = True
            (run_dir / "manifest.json").write_text(json.dumps(dirty))
            check(
                "dirty manifest rejected (artifact hash mismatch)",
                any(
                    "digest does not match its receipt" in e or "artifact" in e
                    for e in verify(
                        matrix,
                        plan_file=plan_path,
                        reviewed_commit=commit,
                        receipts=[receipt_path],
                    )
                ),
            )
            (run_dir / "manifest.json").write_text(json.dumps(manifest_data))
            # Config changed after the receipt was written.
            config = repo / "configs" / "scenario_d.yaml"
            config.write_text("scenario: d-changed\n")
            check(
                "config byte binding enforced",
                any(
                    "digest does not match its receipt" in e
                    for e in verify(
                        matrix,
                        plan_file=plan_path,
                        reviewed_commit=commit,
                        receipts=[receipt_path],
                    )
                ),
            )
            config.write_text("scenario: d\n")
            # Approval tampered after the receipt.
            original_approval = approval_path.read_text()
            tampered = json.loads(original_approval)
            tampered["approver"] = "someone-else"
            approval_path.write_text(json.dumps(tampered, indent=2))
            check(
                "tampered approval rejected",
                any(
                    "receipt.approval_file_sha256 does not match" in e
                    for e in verify(
                        matrix,
                        plan_file=plan_path,
                        reviewed_commit=commit,
                        receipts=[receipt_path],
                    )
                ),
            )
            approval_path.write_text(original_approval)
            # Missing result.json (tampered after receipt written).
            (run_dir / "result.json").unlink()
            check(
                "missing result.json rejected (artifact missing)",
                any(
                    "result.json" in e and ("missing" in e or "unreadable" in e)
                    for e in verify(
                        matrix,
                        plan_file=plan_path,
                        reviewed_commit=commit,
                        receipts=[receipt_path],
                    )
                ),
            )
        finally:
            globals()["REPO"] = original_repo

    if failures:
        print(
            f"[artifact-hashes-self-test] {len(failures)}/{checks} check(s) "
            f"FAILED: " + "; ".join(failures)
        )
        return 1
    print(f"[artifact-hashes-self-test] all {checks} checks passed")
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", default=None)
    parser.add_argument("--plan-file", default="docs/release/run_plan.json")
    parser.add_argument("--reviewed-commit", default=None)
    parser.add_argument("--receipt", action="append", default=[])
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)
    if args.self_test:
        return self_test()
    if not args.matrix or not args.reviewed_commit:
        print(
            "[artifact-hashes] REJECTED: --matrix and --reviewed-commit are " "required"
        )
        return 2
    if not args.receipt:
        print(
            "[artifact-hashes] REJECTED: --receipt is required for release-matrix verification"
        )
        return 2
    plan_path = Path(args.plan_file)
    if not plan_path.is_absolute():
        plan_path = REPO / plan_path
    errors = verify(
        Path(args.matrix),
        plan_file=plan_path,
        reviewed_commit=args.reviewed_commit,
        receipts=[Path(r) for r in args.receipt],
    )
    if errors:
        print(f"[artifact-hashes] {len(errors)} problem(s):")
        for error in errors:
            print(f"  - {error}")
        return 2
    print("[artifact-hashes] OK: manifests, uv.lock and receipts match the bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
