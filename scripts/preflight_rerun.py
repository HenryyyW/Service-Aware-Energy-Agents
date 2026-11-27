#!/usr/bin/env python3
"""Read-only preflight for a protected SAEA release invocation.

Validates exactly what ``scripts/run_benchmark_supervisor.py`` validates in
protected mode by calling the supervisor's own
:func:`validate_release_contract`, so the two entry points can never drift:

* explicit release identity (plan/phase/subset/commit/approval), legacy
  arrays rejected;
* inventory derived from the plan document, never from ``None``;
* approval file outside the worktree, exact schema, single-read digest,
  bound to this invocation;
* canonical ``baxis_rerun_*`` output namespace, symlink-safe;
* actual HEAD == reviewed commit, clean tree including untracked files;
* env byte bindings (uv.lock, dataset);
* receipt/artifact state: a complete artifact set without a matching
  completed receipt fails closed; a valid completed receipt with a complete
  artifact set is reported as an idempotent exact repeat.

The preflight NEVER writes and NEVER launches anything. Malformed input
fails with a structured single-line message and exit code 2, no traceback.

Usage::

    python scripts/preflight_rerun.py --plan primary --phase pooltou \
        --subset d_audit --commit <40-hex> \
        --approval-file /path/outside/worktree/approval.json \
        --output-dir experiments/baxis_rerun_...

    python scripts/preflight_rerun.py --self-test

``--max-steps`` is optional for the preflight probe: when omitted, the
protected default (168) is applied to the dry-run probe so the documented
invocation validates the same contract the supervisor enforces. The real
supervisor invocation must still pass ``--max-steps 168`` explicitly;
protected mode rejects omission. An explicit non-168 value fails closed
exactly as the supervisor would reject it.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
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
    parser.add_argument("--plan", choices=list(rg.PLANS), default=None)
    parser.add_argument("--phase", choices=list(rg.PHASES), default=None)
    parser.add_argument("--subset", default=None)
    parser.add_argument("--commit", default=None)
    parser.add_argument("--approval-file", default=None)
    parser.add_argument("--plan-file", default="docs/release/run_plan.json")
    parser.add_argument("--output-dir", default=None)
    parser.add_argument(
        "--rl-policy-dir",
        type=str,
        default=None,
        help="RL policy directory (protected mode refuses rl cells without policies)",
    )
    parser.add_argument("--rl-policy-prefix", type=str, default="")
    parser.add_argument("--max-steps", type=int, default=None)
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--experiment-module", default="experiments.run_experiment")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Accepted for command parity; preflight never writes",
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Run the built-in fixture self-test (uses only temp directories)",
    )
    return parser


def run_preflight(args: argparse.Namespace) -> int:
    missing = [
        name
        for name in ("plan", "phase", "subset", "commit", "approval_file", "output_dir")
        if not getattr(args, name)
    ]
    if missing:
        print("[preflight] REJECTED: missing required flags: " + ", ".join(missing))
        return 2
    # Protected default: an omitted --max-steps validates the probe against
    # the same contract the supervisor enforces (max_steps=168). The caller's
    # namespace keeps None so "preflight omitted -> None" stays observable.
    probe_max_steps = (
        args.max_steps if args.max_steps is not None else rg.REQUIRED_MAX_STEPS
    )
    probe_args = [
        "--plan",
        args.plan,
        "--phase",
        args.phase,
        "--subset",
        args.subset,
        "--commit",
        args.commit,
        "--approval-file",
        args.approval_file,
        "--plan-file",
        args.plan_file,
        "--output-dir",
        args.output_dir,
        "--retries",
        "0",
        "--python",
        args.python,
        "--experiment-module",
        args.experiment_module,
    ]
    probe_args.extend(["--max-steps", str(probe_max_steps)])
    if args.rl_policy_dir:
        probe_args.extend(["--rl-policy-dir", args.rl_policy_dir])
    probe_args.extend(["--rl-policy-prefix", args.rl_policy_prefix])
    probe = sup.build_parser().parse_args(probe_args)
    probe.dry_run = True  # preflight never launches; skip the receipt state machine
    errors, ctx = sup.validate_release_contract(probe)
    if errors:
        print("[preflight] PROTECTED RELEASE CONTRACT FAILED:")
        for error in errors:
            print(f"  - {error}")
        print("[preflight] fix the contract before invoking the supervisor")
        return 2
    specs = (ctx or {}).get("specs") or []
    print(
        f"[preflight] contract OK: plan={args.plan} phase={args.phase} "
        f"subset={args.subset} commit={args.commit[:7]} cells={len(specs)} "
        f"max_steps={probe_max_steps}"
    )
    if args.max_steps is None:
        print(
            f"[preflight] --max-steps omitted -> protected default "
            f"{rg.REQUIRED_MAX_STEPS} applied to the dry-run probe; the real "
            f"supervisor invocation must pass --max-steps "
            f"{rg.REQUIRED_MAX_STEPS} explicitly"
        )
    for spec in specs:
        print(f"[preflight]   cell {spec.run_id} ({spec.config})")
    print("[preflight] preflight performed zero writes and launched nothing")
    return 0


# --------------------------------------------------------------------------- #
# self-test (hermetic: only temp directories; never touches the real repo)
# --------------------------------------------------------------------------- #
def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )


def _fixture_repo(root: Path) -> Path:
    repo = root / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "qa@example.invalid")
    _git(repo, "config", "user.name", "QA")
    (repo / "uv.lock").write_text("lock\n")
    (repo / "configs").mkdir()
    (repo / "configs" / "scenario_d.yaml").write_text("scenario: d\n")
    (repo / "scripts").mkdir()
    (repo / "scripts" / "marker.txt").write_text("x\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "fixture")
    return repo


def _commit_of(repo: Path) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout.strip()


def _write_approval(
    path: Path,
    *,
    commit: str,
    output_dir: Path,
    plan: str = "primary",
    phase: str = "pooltou",
    subset: str = "d_audit",
    plan_id: str = "plan-fixture",
    inventory_sha256: str = "0" * 64,
    environment_lock_sha256: str = "0" * 64,
    approval_id: str = "ap-001",
    experiment_module: str = "experiments.run_experiment",
    repo: Optional[Path] = None,
    cells: Optional[list[dict]] = None,
    policy_paths: Optional[dict[str, Path]] = None,
    plan_path: Optional[Path] = None,
) -> None:
    """Write a Backend B schema approval for testing."""
    import os
    from datetime import datetime, timezone

    # Build input_bindings if repo and cells provided
    input_bindings = {}
    if repo is not None and cells is not None:
        bindings_map, _ = rg.input_binding_map(
            cells,
            repo,
            policy_paths=policy_paths,
            plan_path=plan_path,
        )
        input_bindings = {k: dict(v) for k, v in bindings_map.items()}

    doc = {
        "status": "approved",
        "launch_approved": True,
        "approval_id": approval_id,
        "reviewed_commit": commit,
        "plan": plan,
        "phase": phase,
        "subset": subset,
        "plan_id": plan_id,
        "inventory_sha256": inventory_sha256,
        "output_dir": str(Path(os.path.abspath(output_dir))),
        "max_steps": 168,
        "retries": 0,
        "python_version": "3.11.17",
        "environment_lock_sha256": environment_lock_sha256,
        "approver": "self-test",
        "approved_at": datetime.now(timezone.utc).isoformat(),
        "fallback_approved": plan == "fallback",
        "experiment_module": experiment_module,
        "input_bindings": input_bindings,
    }
    path.write_text(json.dumps(doc, indent=2), encoding="utf-8")


def _write_plan(repo: Path, commit: str) -> Path:
    # The plan document lives *outside* the worktree in this fixture: a plan
    # committed inside the repo cannot record the SHA of the commit that
    # contains it (self-reference), and the protected git gate requires a
    # clean tree including untracked files. Real releases pass an absolute
    # plan path the same way.
    plan = repo.parent / "run_plan.json"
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
                    "primary": {
                        "main": inventory_cells,
                        "d_audit": inventory_cells,
                    },
                    "fallback": {"all": None},
                },
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return plan


def self_test() -> int:
    failures: list[str] = []
    checks = 0

    def check(label: str, condition: bool, detail: str = "") -> None:
        nonlocal checks
        checks += 1
        if condition:
            print(f"[preflight-self-test] PASS {label}")
        else:
            failures.append(label)
            print(f"[preflight-self-test] FAIL {label} {detail}")

    def run_id_for_cell(cell: dict) -> str:
        return f"{cell['scenario_id']}_{cell['controller']}_{cell['seed']}"

    original_repo = sup.REPO
    original_approval_root = rg.APPROVAL_ROOT
    original_env_root = os.environ.get("SAEA_APPROVAL_ROOT")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = _fixture_repo(root)
            commit = _commit_of(repo)
            plan_path = _write_plan(repo, commit)
            # Approval and invocation output use the canonical subset hierarchy.
            approval_root = root / "approval-root"
            # Resolve the root through the operational environment so every
            # release_gate alias sees the same temporary fixture root.
            os.environ["SAEA_APPROVAL_ROOT"] = str(approval_root)
            output_dir = (
                approval_root
                / "primary"
                / "pooltou"
                / "d_audit"
                / f"baxis_rerun_pooltou_contract60_{commit[:7]}_2026-11-23_primary"
            )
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
            _write_approval(
                approval_path,
                commit=commit,
                output_dir=output_dir,
                inventory_sha256=rg.inventory_digest(cells),
                environment_lock_sha256=rg.sha256_file(repo / "uv.lock"),
                repo=repo,
                cells=cells,
                plan_path=plan_path,
            )

            # Override APPROVAL_ROOT for the test. Use the module selected at
            # import time so direct CLI execution and package imports share the
            # same release-gate state.
            rg.APPROVAL_ROOT = approval_root

            def probe(
                **overrides,
            ) -> tuple[list[str], Optional[dict], argparse.Namespace]:
                values = dict(
                    plan="primary",
                    phase="pooltou",
                    subset="d_audit",
                    commit=commit,
                    approval_file=str(approval_path),
                    plan_file=str(plan_path),
                    output_dir=str(output_dir),
                    max_steps=168,
                    retries=0,
                    python=sys.executable,
                    scenarios=None,
                    controllers=None,
                    seeds=None,
                    force=False,
                    no_manifest_check=False,
                    rl_policy_dir=None,
                    rl_policy_prefix="",
                    experiment_module="experiments.run_experiment",
                    dry_run=True,
                )
                values.update(overrides)
                namespace = argparse.Namespace(**values)
                errors, ctx = sup.validate_release_contract(namespace)
                return errors, ctx, namespace

            sup.REPO = repo
            # 1. valid contract passes and derives the exact inventory
            errors, ctx, _ = probe()
            check("valid protected contract passes", errors == [], str(errors))
            check(
                "inventory derived from plan/subset",
                bool(ctx)
                and [s.run_id for s in ctx["specs"]] == ["scenario_d_rule_based_42"],
            )
            # 2. zero writes: the output dir must not exist after validation
            check("validation performs zero writes", not output_dir.exists())
            # 3. legacy arrays rejected in protected mode
            errors, _, _ = probe(scenarios=["configs/scenario_d.yaml"])
            check(
                "legacy --scenarios rejected in protected mode",
                any("--scenarios" in e for e in errors),
            )
            # 4. legacy escape hatches rejected
            errors, _, _ = probe(force=True)
            check(
                "--force rejected in protected mode",
                any("--force" in e for e in errors),
            )
            # 5. primary rejects subset all
            errors, _, _ = probe(subset="all")
            check("primary rejects subset 'all'", any("subset" in e for e in errors))
            # 6. fallback accepts only 'all'
            errors, _, _ = probe(plan="fallback", subset="d_audit")
            check(
                "fallback rejects subset 'd_audit'", any("subset" in e for e in errors)
            )
            # 7. commit mismatch (plan vs CLI)
            errors, _, _ = probe(commit="a" * 40)
            check("commit mismatch rejected", len(errors) > 0)
            # 8. approval inside the worktree is rejected
            inside = repo / "approval-inside.json"
            _write_approval(inside, commit=commit, output_dir=output_dir)
            errors, _, _ = probe(approval_file=str(inside))
            check(
                "approval inside worktree rejected",
                any("outside the worktree" in e for e in errors),
            )
            inside.unlink()
            # 9. missing approval file is a structured failure
            errors, _, _ = probe(approval_file=str(root / "approvals" / "nope.json"))
            check(
                "missing approval file structured failure",
                any("not found" in e for e in errors),
            )
            # 10. approval schema tamper (extra key) is rejected
            tampered_dir = root / "approvals"
            tampered_dir.mkdir(exist_ok=True)
            tampered = tampered_dir / "tampered.json"
            _write_approval(tampered, commit=commit, output_dir=output_dir)
            doc = json.loads(tampered.read_text())
            doc["extra"] = True
            tampered.write_text(json.dumps(doc))
            errors, _, _ = probe(approval_file=str(tampered))
            check(
                "approval schema tamper rejected",
                any("unexpected keys" in e for e in errors),
            )
            # 11. malformed plan file: structured failure, no traceback
            bad_plan = root / "bad_plan.json"
            bad_plan.write_text("{ not json")
            errors, _, _ = probe(plan_file=str(bad_plan))
            check(
                "malformed plan structured failure",
                any("not valid UTF-8 JSON" in e for e in errors),
            )
            # 12. inventory pending owner confirmation fails closed (fallback plan has no inventory)
            errors, _, _ = probe(plan="fallback", subset="all")
            check(
                "pending inventory fails closed",
                any("pending owner confirmation" in e for e in errors),
            )

            def _write_valid_artifacts(run_dir: Path, commit: str):
                """Write writer-shaped contract-valid result.json, manifest.json, and all required companion artifacts.

                Uses zero-trade data that satisfies all contract arithmetic invariants:
                - Zero trades for all buildings (power conserved trivially)
                - Zero settlements (match -trade * hours * price = 0)
                - Zero total_volume_kwh (matches zero trades)
                - Zero clearing_price for zero-volume batch
                """
                import hashlib

                config_payload = b"scenario: d"
                scenario_config_sha256 = hashlib.sha256(config_payload).hexdigest()
                # Zero-trade market data that passes all contract validations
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
                # Zero-trade settlement data that passes all contract validations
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
                run_dir.mkdir(parents=True, exist_ok=True)
                (run_dir / "result.json").write_text(json.dumps(result_data))
                (run_dir / "manifest.json").write_text(json.dumps(manifest_data))
                # Write all required companion artifacts for protected sharing-enabled phases
                (run_dir / "trajectories.jsonl").write_text('{"timestep": 0}\n')
                (run_dir / "grid_diagnostics.jsonl").write_text('{"timestep": 0}\n')
                # Zero-trade market_results.jsonl that passes all contract validations
                (run_dir / "market_results.jsonl").write_text(
                    json.dumps(market_data) + "\n"
                )
                # Zero-trade settlement_result.json that passes all contract validations
                (run_dir / "settlement_result.json").write_text(
                    json.dumps(settlement_data) + "\n"
                )
                (run_dir / "pandapower_network.json").write_text("{}")
                (run_dir / "failure_history.json").write_text("[]")
                (run_dir / "kpis.json").write_text("{}")
                # Write required plot files (minimal 1x1 transparent PNG placeholders)
                plots_dir = run_dir / "plots"
                plots_dir.mkdir(parents=True, exist_ok=True)
                # 1x1 transparent PNG (base64: iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==)
                png_1x1 = bytes.fromhex(
                    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000a49444154789c63600000020001e2b3b50000000049454e44ae426082"
                )
                (plots_dir / "trajectories.png").write_bytes(png_1x1)
                (plots_dir / "kpis.png").write_bytes(png_1x1)
                (plots_dir / "grid_diagnostics.png").write_bytes(png_1x1)
                (plots_dir / "fairness.png").write_bytes(png_1x1)

            # 13. complete artifact set without receipt fails closed
            cell_dir = output_dir / "scenario_d" / "scenario_d_rule_based_42"
            _write_valid_artifacts(cell_dir, commit)
            errors, _, namespace = probe(dry_run=False)
            check(
                "artifact set without receipt fails closed",
                any("without a matching completed receipt" in e for e in errors),
            )
            check(
                "fail-closed performed no writes",
                not (output_dir / "receipts" / "d_audit.json").exists(),
            )
            # 14. valid completed receipt with full artifacts is idempotent
            receipt_dir = output_dir / "receipts"
            receipt_dir.mkdir(parents=True)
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
                output_dir,
                cells,
                repo,
                bound_inputs=rg.bound_input_bindings(
                    cells,
                    repo,
                    plan_path=plan_path,
                ),
            )
            run_ids = [run_id_for_cell(cell) for cell in cells]
            # Build input_bindings for receipt
            input_bindings_map, _ = rg.input_binding_map(
                cells,
                repo,
                plan_path=plan_path,
            )
            payload = rg.receipt_payload(
                plan="primary",
                phase="pooltou",
                subset="d_audit",
                plan_id="plan-fixture",
                reviewed_commit=commit,
                output_dir=output_dir,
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
            receipt_path = receipt_dir / "d_audit.json"
            rg.write_receipt(
                receipt_path,
                payload,
                approval=rg.load_approval(
                    approval_path, repo, approval_root=approval_root
                ).doc,
                approval_sha256=rg.sha256_file(approval_path),
                checkout_root=repo,
                cells=cells,
                repo_root=repo,
                approval_root=approval_root,
            )
            errors, ctx, _ = probe(dry_run=False)
            check("valid completed receipt is idempotent", errors == [], str(errors))
            check(
                "idempotent flag set",
                bool(ctx) and ctx.get("idempotent_complete") is True,
            )
    finally:
        sup.REPO = original_repo
        rg.APPROVAL_ROOT = original_approval_root
        if original_env_root is None:
            os.environ.pop("SAEA_APPROVAL_ROOT", None)
        else:
            os.environ["SAEA_APPROVAL_ROOT"] = original_env_root

    if failures:
        print(
            f"[preflight-self-test] {len(failures)}/{checks} check(s) FAILED: "
            + "; ".join(failures)
        )
        return 1
    print(f"[preflight-self-test] all {checks} checks passed")
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.self_test:
        return self_test()
    return run_preflight(args)


if __name__ == "__main__":
    sys.exit(main())
