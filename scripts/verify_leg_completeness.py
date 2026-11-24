#!/usr/bin/env python3
"""Verify that a protected matrix leg is complete and runtime-shaped.

Reconstructed on ``rebuild/qa-gates-2026-11-23`` after the box migration lost
the previous, never-pushed verifier. The validators below are the strict form
agreed in the release review; only the self-test *fixtures* were corrected to
match what ``experiments/run_experiment.py`` actually writes at runtime:

* ``pricing_regime`` / ``cost_basis`` live at the **result root** (and are
  mirrored in ``manifest.json``), never inside a metric block;
* every ``market_results.jsonl`` trade map carries **all runtime members**
  (the ``energy_sharing.per_member`` keys), not a partial subset;
* ``manifest.json`` records ``git_commit`` and ``git_dirty``.

Checks per plan cell (inventory derived from the plan document, never from a
cartesian product):

1. ``result.json`` and ``manifest.json`` exist and parse;
2. the result carries the runtime blocks (energy/service/grid/agent), the
   cell identity (run_id, scenario_id, random_seed) and, when a regime is
   recorded, root-level ``pricing_regime``/``cost_basis`` matching the
   manifest;
3. the manifest binds the reviewed commit and reports a clean tree
   (``git_dirty`` false);
4. when ``--require-trajectories`` is set, ``trajectories.jsonl`` is present
   and non-empty;
5. every ``market_results.jsonl`` line is an object whose ``trades`` map has
   exactly the runtime member set with numeric values.

Exit codes: 0 all checks pass, 2 any check fails (structured single lines),
1 self-test failure. Read-only: this verifier never writes.

Usage::

    python scripts/verify_leg_completeness.py --matrix <leg-dir> \\
        --plan-file docs/release/run_plan.json --plan primary --phase pooltou \\
        --subset d_audit --reviewed-commit <40-hex> [--require-trajectories]

    python scripts/verify_leg_completeness.py --self-test
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Optional

try:
    from scripts import release_gate as rg
except ImportError:  # direct script execution
    import release_gate as rg  # type: ignore

REPO = Path(__file__).resolve().parents[1]
REQUIRED_RESULT_BLOCKS = ("energy", "service", "grid", "agent")
REQUIRED_MANIFEST_KEYS = (
    "run_id",
    "scenario_id",
    "controller",
    "random_seed",
    "scenario_config_sha256",
    "git_commit",
    "git_dirty",
)
MEMBER_KEYS = ("member_id", "building_id", "id")


def _load_json(path: Path) -> tuple[Optional[object], Optional[str]]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except FileNotFoundError:
        return None, f"{path} not found"
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"{path} unreadable/corrupt: {exc}"


def runtime_members(result: dict) -> list[str]:
    """The runtime member set for one run (energy_sharing.per_member keys)."""
    sharing = result.get("energy_sharing") or {}
    per_member = sharing.get("per_member") if isinstance(sharing, dict) else None
    if isinstance(per_member, dict) and per_member:
        return sorted(per_member)
    members = result.get("per_member")
    if isinstance(members, list):
        ids = []
        for entry in members:
            if isinstance(entry, dict):
                for key in MEMBER_KEYS:
                    if isinstance(entry.get(key), str):
                        ids.append(entry[key])
                        break
        if ids:
            return sorted(set(ids))
    return []


def result_shape_errors(result: dict, cell: dict, manifest: dict) -> list[str]:
    errors: list[str] = []
    run_id = f"{cell['scenario_id']}_{cell['controller']}_{cell['seed']}"
    for key in REQUIRED_RESULT_BLOCKS:
        if not isinstance(result.get(key), dict):
            errors.append(f"{run_id}: result.{key} must be an object")
    if result.get("run_id") != run_id:
        errors.append(f"{run_id}: result.run_id {result.get('run_id')!r} != {run_id!r}")
    if result.get("scenario_id") != cell["scenario_id"]:
        errors.append(
            f"{run_id}: result.scenario_id {result.get('scenario_id')!r} != "
            f"{cell['scenario_id']!r}"
        )
    if result.get("random_seed") != cell["seed"]:
        errors.append(
            f"{run_id}: result.random_seed {result.get('random_seed')!r} != "
            f"{cell['seed']!r}"
        )
    if not isinstance(result.get("status"), str) or not result.get("status"):
        errors.append(f"{run_id}: result.status must be a non-empty string")
    # Root-level regime bookkeeping only. ``energy.cost_basis`` is a real
    # runtime EnergyMetrics field, so only ``pricing_regime`` (and a nested
    # ``cost_basis`` outside the energy block) indicates stale bookkeeping.
    for block in REQUIRED_RESULT_BLOCKS + ("energy_sharing",):
        payload = result.get(block)
        if not isinstance(payload, dict):
            continue
        if "pricing_regime" in payload:
            errors.append(
                f"{run_id}: result.{block}.pricing_regime is nested; "
                f"pricing_regime must be at the result root"
            )
        if block != "energy" and "cost_basis" in payload:
            errors.append(
                f"{run_id}: result.{block}.cost_basis is nested; "
                f"cost_basis must be at the result root"
            )
    manifest_regime = manifest.get("pricing_regime")
    if manifest_regime is not None:
        if result.get("pricing_regime") != manifest_regime:
            errors.append(
                f"{run_id}: result.pricing_regime {result.get('pricing_regime')!r} "
                f"!= manifest {manifest_regime!r}"
            )
        if result.get("cost_basis") != manifest.get("cost_basis"):
            errors.append(
                f"{run_id}: result.cost_basis {result.get('cost_basis')!r} != "
                f"manifest {manifest.get('cost_basis')!r}"
            )
    if (
        cell.get("regime") is not None
        and result.get("pricing_regime") != cell["regime"]
    ):
        errors.append(
            f"{run_id}: plan regime {cell['regime']!r} != result "
            f"{result.get('pricing_regime')!r}"
        )
    return errors


def market_errors(run_dir: Path, result: dict) -> list[str]:
    path = run_dir / "market_results.jsonl"
    if not path.is_file():
        return []
    errors: list[str] = []
    members = runtime_members(result)
    if not members:
        return [f"{path}: result has no runtime member set to compare trades to"]
    expected = set(members)
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        return [f"{path} unreadable: {exc}"]
    for index, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(f"{path}:{index}: invalid JSON: {exc}")
            continue
        trades = record.get("trades") if isinstance(record, dict) else None
        if not isinstance(trades, dict):
            errors.append(f"{path}:{index}: trades must be an object")
            continue
        keys = set(trades)
        if keys != expected:
            missing = sorted(expected - keys)
            extra = sorted(keys - expected)
            errors.append(
                f"{path}:{index}: trades member set mismatch "
                f"(missing={missing}, unexpected={extra}); a trades map must "
                f"carry every runtime member"
            )
        for member, value in trades.items():
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                errors.append(
                    f"{path}:{index}: trade for {member} is not numeric: {value!r}"
                )
    return errors


def verify(
    matrix: Path,
    *,
    plan_file: Path,
    plan: str,
    phase: str,
    subset: str,
    reviewed_commit: str,
    require_trajectories: bool,
) -> list[str]:
    errors: list[str] = []
    try:
        plan_doc = rg.load_plan_file(plan_file)
    except rg.GateError as exc:
        return [str(exc)]
    if plan_doc.get("reviewed_commit") != reviewed_commit:
        errors.append(
            f"plan reviewed_commit {plan_doc.get('reviewed_commit')!r} != "
            f"--reviewed-commit {reviewed_commit!r}"
        )
    cells, inventory_errors = rg.derive_inventory(plan_doc, plan, phase, subset)
    errors.extend(inventory_errors)
    if errors:
        return errors
    for cell in cells:
        run_id = f"{cell['scenario_id']}_{cell['controller']}_{cell['seed']}"
        run_dir = Path(matrix) / cell["scenario_id"] / run_id
        result_path = run_dir / "result.json"
        manifest_path = run_dir / "manifest.json"
        if not result_path.is_file() or result_path.stat().st_size == 0:
            errors.append(f"{run_id}: result.json missing or empty ({result_path})")
            continue
        result, load_error = _load_json(result_path)
        if load_error:
            errors.append(f"{run_id}: {load_error}")
            continue
        manifest, manifest_error = _load_json(manifest_path)
        if manifest_error:
            errors.append(f"{run_id}: {manifest_error}")
            continue
        if not isinstance(result, dict) or not isinstance(manifest, dict):
            errors.append(f"{run_id}: result.json/manifest.json must be JSON objects")
            continue
        missing = [key for key in REQUIRED_MANIFEST_KEYS if key not in manifest]
        if missing:
            errors.append(f"{run_id}: manifest missing keys {missing}")
        if manifest.get("run_id") != run_id:
            errors.append(
                f"{run_id}: manifest.run_id {manifest.get('run_id')!r} != {run_id!r}"
            )
        if manifest.get("scenario_id") != cell["scenario_id"]:
            errors.append(f"{run_id}: manifest.scenario_id mismatch")
        if manifest.get("random_seed") != cell["seed"]:
            errors.append(f"{run_id}: manifest.random_seed mismatch")
        if manifest.get("git_commit") != reviewed_commit:
            errors.append(
                f"{run_id}: manifest.git_commit {manifest.get('git_commit')!r} != "
                f"reviewed {reviewed_commit!r}"
            )
        if manifest.get("git_dirty") is not False:
            errors.append(
                f"{run_id}: manifest.git_dirty {manifest.get('git_dirty')!r} is not "
                f"false (a release run must be produced from a clean tree)"
            )
        errors.extend(result_shape_errors(result, cell, manifest))
        if require_trajectories:
            traj = run_dir / "trajectories.jsonl"
            if not traj.is_file() or traj.stat().st_size == 0:
                errors.append(f"{run_id}: trajectories.jsonl missing or empty")
        errors.extend(market_errors(run_dir, result))
    return errors


# --------------------------------------------------------------------------- #
# self-test (hermetic: temp repo + runtime-shaped fixtures)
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
    (repo / "configs" / "m1" / "pool_tou").mkdir(parents=True)
    (repo / "configs" / "m1" / "pool_tou" / "scenario_d.yaml").write_text(
        "scenario: d\n"
    )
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


def _write_plan(repo: Path, commit: str, cell: dict) -> Path:
    plan = repo / "docs" / "release" / "run_plan.json"
    plan.parent.mkdir(parents=True, exist_ok=True)
    lock_sha = rg.sha256_file(repo / "uv.lock")
    plan.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "plan_id": "plan-fixture",
                "reviewed_commit": commit,
                "environment_lock_sha256": lock_sha,
                "subsets": {
                    "primary": {"main": None, "d_audit": [cell]},
                    "fallback": {"all": None},
                },
            },
            indent=2,
        )
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "plan")
    return plan


def _runtime_result(cell: dict, *, nested_regime: bool = False) -> dict:
    run_id = f"{cell['scenario_id']}_{cell['controller']}_{cell['seed']}"
    members = [f"building_{i}" for i in range(5)]
    result = {
        "run_id": run_id,
        "scenario_id": cell["scenario_id"],
        "controller_type": cell["controller"],
        "status": "completed",
        "random_seed": cell["seed"],
        "start_time": "2026-11-23T00:00:00+00:00",
        "end_time": "2026-11-23T00:30:00+00:00",
        "energy": {"total_cost": 10.0, "cost_basis": "tariff"},
        "service": {"ev_completion_rate": 1.0},
        "grid": {"voltage_violations_count": 0},
        "agent": {},
        "energy_sharing": {
            "market_type": "uniform_price",
            "per_member": {member: {"actual_total_bill": 1.0} for member in members},
        },
    }
    if nested_regime:
        result["energy"]["pricing_regime"] = "pool_tou"
    else:
        result["pricing_regime"] = "pool_tou"
        result["cost_basis"] = "tariff"
    return result


def _runtime_manifest(cell: dict, commit: str) -> dict:
    run_id = f"{cell['scenario_id']}_{cell['controller']}_{cell['seed']}"
    return {
        "run_id": run_id,
        "scenario_id": cell["scenario_id"],
        "controller": {"type": cell["controller"]},
        "random_seed": cell["seed"],
        "scenario_config_sha256": "0" * 64,
        "git_commit": commit,
        "git_dirty": False,
        "python": "3.11.17",
        "packages": {"numpy": "1.26.0"},
        "timestep_minutes": 60,
        "history_steps": 168,
        "pricing_regime": "pool_tou",
        "cost_basis": "tariff",
    }


def self_test() -> int:
    failures: list[str] = []
    checks = 0

    def check(label: str, condition: bool, detail: str = "") -> None:
        nonlocal checks
        checks += 1
        if condition:
            print(f"[leg-completeness-self-test] PASS {label}")
        else:
            failures.append(label)
            print(f"[leg-completeness-self-test] FAIL {label} {detail}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        repo, commit = _fixture_repo(root)
        cell = {
            "scenario_id": "scenario_d",
            "config": "configs/m1/pool_tou/scenario_d.yaml",
            "controller": "rule_based",
            "seed": 42,
        }
        plan_path = _write_plan(repo, commit, cell)
        matrix = root / "matrix"
        run_id = "scenario_d_rule_based_42"
        run_dir = matrix / "scenario_d" / run_id
        run_dir.mkdir(parents=True)
        (run_dir / "result.json").write_text(json.dumps(_runtime_result(cell)))
        (run_dir / "manifest.json").write_text(
            json.dumps(_runtime_manifest(cell, commit))
        )
        (run_dir / "trajectories.jsonl").write_text('{"timestep": 0}\n')
        (run_dir / "market_results.jsonl").write_text(
            json.dumps(
                {
                    "timestep": 0,
                    "trades": {f"building_{i}": 0.0 for i in range(5)},
                }
            )
            + "\n"
        )

        def run(**overrides) -> list[str]:
            values = dict(
                plan_file=plan_path,
                plan="primary",
                phase="pooltou",
                subset="d_audit",
                reviewed_commit=commit,
                require_trajectories=True,
            )
            values.update(overrides)
            return verify(matrix, **values)

        check("runtime-shaped leg passes", run() == [], str(run()))
        # Missing trajectories.
        traj = run_dir / "trajectories.jsonl"
        traj.rename(run_dir / "trajectories.bak")
        check(
            "missing trajectories fails",
            any("trajectories.jsonl" in e for e in run()),
        )
        (run_dir / "trajectories.bak").rename(traj)

        # Nested regime bookkeeping is a fixture/validator failure.
        result_path = run_dir / "result.json"
        good_result = json.loads(result_path.read_text())
        result_path.write_text(json.dumps(_runtime_result(cell, nested_regime=True)))
        check(
            "nested pricing_regime rejected (root required)",
            any("must be at the result root" in e for e in run()),
        )
        result_path.write_text(json.dumps(good_result))

        # Trades map missing a runtime member.
        market_path = run_dir / "market_results.jsonl"
        good_market = market_path.read_text()
        market_path.write_text(
            json.dumps({"timestep": 0, "trades": {"building_0": 0.0}}) + "\n"
        )
        check(
            "partial trades member set rejected",
            any("every runtime member" in e for e in run()),
        )
        market_path.write_text(good_market)

        # Dirty-tree manifest.
        manifest_path = run_dir / "manifest.json"
        good_manifest = manifest_path.read_text()
        dirty = _runtime_manifest(cell, commit)
        dirty["git_dirty"] = True
        manifest_path.write_text(json.dumps(dirty))
        check("git_dirty manifest rejected", any("git_dirty" in e for e in run()))
        manifest_path.write_text(good_manifest)

        # Missing manifest.
        manifest_path.rename(run_dir / "manifest.bak")
        check("missing manifest fails", any("manifest.json" in e for e in run()))
        (run_dir / "manifest.bak").rename(manifest_path)

        # Wrong reviewed commit.
        check(
            "wrong reviewed commit rejected",
            len(run(reviewed_commit="b" * 40)) > 0,
        )
        # Pending main inventory fails closed, not silently empty.
        check(
            "pending inventory fails closed",
            any("pending owner confirmation" in e for e in run(subset="main")),
        )

    if failures:
        print(
            f"[leg-completeness-self-test] {len(failures)}/{checks} check(s) "
            f"FAILED: " + "; ".join(failures)
        )
        return 1
    print(f"[leg-completeness-self-test] all {checks} checks passed")
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", default=None)
    parser.add_argument("--plan-file", default="docs/release/run_plan.json")
    parser.add_argument("--plan", choices=list(rg.PLANS), default=None)
    parser.add_argument("--phase", choices=list(rg.PHASES), default=None)
    parser.add_argument("--subset", default=None)
    parser.add_argument("--reviewed-commit", default=None)
    parser.add_argument("--require-trajectories", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)
    if args.self_test:
        return self_test()
    missing = [
        name
        for name in ("matrix", "plan", "phase", "subset", "reviewed_commit")
        if not getattr(args, name)
    ]
    if missing:
        print("[leg-completeness] REJECTED: missing flags: " + ", ".join(missing))
        return 2
    plan_path = Path(args.plan_file)
    if not plan_path.is_absolute():
        plan_path = REPO / plan_path
    errors = verify(
        Path(args.matrix),
        plan_file=plan_path,
        plan=args.plan,
        phase=args.phase,
        subset=args.subset,
        reviewed_commit=args.reviewed_commit,
        require_trajectories=args.require_trajectories,
    )
    if errors:
        print(f"[leg-completeness] {len(errors)} problem(s):")
        for error in errors:
            print(f"  - {error}")
        return 2
    print("[leg-completeness] OK: every plan cell has a complete runtime-shaped set")
    return 0


if __name__ == "__main__":
    sys.exit(main())
