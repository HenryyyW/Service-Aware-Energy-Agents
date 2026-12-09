#!/usr/bin/env python3
"""Verify the paper's dispatch-vs-regime claims against the run artifacts.

The paper claims (``arxiv_main.tex``, dispatch-parity paragraph):

* under LMP only MPC and RL change dispatch — rule_based, multi_agent and
  centralized keep per-step applied actions identical to the pool_tou leg
  (10/10 paired seeds with equal action hashes), while MPC and RL change
  dispatch in every paired seed;
* under P2P dispatch is identical for every controller (5 controllers x
  5 scenarios x 10 seeds = 250/250 paired seeds with equal action hashes).

These numbers were previously asserted in prose only, with no committed
script deriving them, so nothing in CI could catch a stale or transposed
figure (one shipped as "0/10" where the truth is 10/10).

How it works: for every run directory the script hashes the per-step
``applied_actions`` read from ``trajectories.jsonl.gz`` (``result.json``
points at an uncompressed ``.jsonl`` path that does not exist in the
bundle — always read the ``.gz``), pairs runs across two regime legs by
``(scenario, controller, seed)``, and counts paired seeds whose action
hashes differ. The observed pattern must match ``EXPECTED_DIFFER`` exactly.

Controller naming: run directory names use ``rl``, ``raw_results.json``
uses ``rl_single``; both are accepted everywhere a controller name is
read (``CONTROLLER_ALIASES``).

The run bundle lives outside the repository (default
the standard Shared layout under the user home directory) and is ~3.5 GB, so it
is a CLI argument: pass ``--bundle`` to point at another checkout of the
bundle. When the bundle directory is absent the script prints a clear
message and exits 0, so CI on a fork or a fresh clone stays green; when
the bundle is PRESENT but a required cell is missing or the observed
pattern deviates, the script exits 1.

Run from the repository root::

    python scripts/check_dispatch_regimes.py \\
        --bundle "$SAEA_PAPER_BUNDLE"
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import sys
from pathlib import Path

# Canonical run-directory controller names (raw_results.json spells rl as
# "rl_single"; both are accepted via CONTROLLER_ALIASES).
CONTROLLERS = ("rule_based", "multi_agent", "centralized", "mpc", "rl")

CONTROLLER_ALIASES = {"rl_single": "rl"}

# The paper's dispatch-parity claims: (baseline leg, regime leg) ->
# per-controller number of paired seeds whose applied actions are expected
# to DIFFER. Under LMP only MPC and RL change dispatch; under P2P nothing
# changes for any controller.
EXPECTED_DIFFER: dict[tuple[str, str], dict[str, str]] = {
    ("pool_tou", "lmp"): {
        "rule_based": "none",
        "multi_agent": "none",
        "centralized": "none",
        "mpc": "all",
        "rl": "all",
    },
    ("pool_tou", "p2p"): {
        "rule_based": "none",
        "multi_agent": "none",
        "centralized": "none",
        "mpc": "none",
        "rl": "none",
    },
}

SCENARIOS = ("scenario_a", "scenario_b", "scenario_c", "scenario_d", "scenario_e")


def default_bundle() -> Path:
    """Default bundle location, without hardcoding a machine-specific path.

    Resolution order: the ``SAEA_PAPER_BUNDLE`` environment variable, then
    the standard Shared layout under the user's home directory (where the
    paper bundle is kept on the team's build machine).
    """
    from_env = os.environ.get("SAEA_PAPER_BUNDLE")
    if from_env:
        return Path(from_env)
    # The 381-era bundle was deleted on 2026-12-07 (accidentally, by another
    # agent).  The 383 bundle carries the same repaired matrix leg the paper
    # cites (reviewed commit 7c2d4a0b), so it is the default now.
    return Path.home() / "OpenBot" / "Shared" / "paper_artifacts_383"


def legs_root(bundle: Path) -> Path:
    """Directory that holds the regime legs.

    Accepts either the bundle root (which stores the legs under
    ``matrix/``) or the ``matrix`` directory itself.
    """
    if (bundle / "matrix").is_dir():
        return bundle / "matrix"
    return bundle


def canonical_controller(name: str) -> str:
    """Map raw_results.json-style controller names to run-directory names."""
    return CONTROLLER_ALIASES.get(name, name)


def trajectory_path(run_dir: Path) -> Path | None:
    """Locate a run's trajectory file: compressed bundle or raw output.

    The bundle stores ``trajectories.jsonl.gz``; a raw protected run
    directory carries the uncompressed ``trajectories.jsonl``. Both are
    accepted.
    """
    for name in ("trajectories.jsonl.gz", "trajectories.jsonl"):
        candidate = run_dir / name
        if candidate.is_file():
            return candidate
    return None


def action_hash(run_dir: Path) -> str:
    """Stable hash of the per-step applied actions of one run.

    Reads ``trajectories.jsonl.gz`` or the uncompressed
    ``trajectories.jsonl`` (a raw protected run directory carries the
    latter). Each step contributes the sorted set of
    ``(asset_id, action_type, value_kw)`` tuples; the step count is part
    of the hash so a truncated trajectory can never masquerade as an
    equal one. Uses sha256 (not ``hash()``) so the result is stable
    across processes regardless of PYTHONHASHSEED.
    """
    trajectory = trajectory_path(run_dir)
    if trajectory is None:
        raise FileNotFoundError(
            f"neither trajectories.jsonl.gz nor trajectories.jsonl found in {run_dir}"
        )
    opener = gzip.open if trajectory.suffix == ".gz" else open
    digest = hashlib.sha256()
    steps = 0
    with opener(trajectory, "rt") as handle:  # type: ignore[operator]
        for line in handle:
            record = json.loads(line)
            actions = record.get("applied_actions") or []
            entries = tuple(
                sorted(
                    (
                        str(action.get("asset_id")),
                        str(action.get("action_type")),
                        f'{float(action.get("value_kw") or 0.0):.6f}',
                    )
                    for action in actions
                )
            )
            digest.update(repr(entries).encode())
            steps += 1
    return f"{steps}:{digest.hexdigest()}"


def paired_action_hashes(
    bundle: Path, leg: str, scenario: str, controller: str
) -> dict[str, str]:
    """Map seed -> action hash for one (leg, scenario, controller) cell."""
    controller = canonical_controller(controller)
    cell_dir = legs_root(bundle) / leg / scenario
    if not cell_dir.is_dir():
        return {}
    hashes: dict[str, str] = {}
    for run_dir in sorted(cell_dir.iterdir()):
        if not run_dir.is_dir():
            continue
        if not run_dir.name.startswith(f"{scenario}_{controller}_"):
            continue
        if trajectory_path(run_dir) is None:
            continue
        seed = run_dir.name.rsplit("_", 1)[-1]
        hashes[seed] = action_hash(run_dir)
    return hashes


def compare_leg_pair(
    bundle: Path, baseline_leg: str, regime_leg: str
) -> tuple[list[str], int, int, list[str]]:
    """Compare one leg pair across all scenarios.

    Returns (violations, paired, differing, table_lines) where table_lines
    are the per-(scenario, controller) "differ/paired" rows of the dispatch
    table.
    """
    violations: list[str] = []
    table_lines: list[str] = []
    expected = EXPECTED_DIFFER[(baseline_leg, regime_leg)]
    total_paired = 0
    total_differing = 0
    for scenario in SCENARIOS:
        for controller in CONTROLLERS:
            baseline = paired_action_hashes(bundle, baseline_leg, scenario, controller)
            regime = paired_action_hashes(bundle, regime_leg, scenario, controller)
            common = sorted(set(baseline) & set(regime))
            differing = sum(1 for seed in common if baseline[seed] != regime[seed])
            total_paired += len(common)
            total_differing += differing
            table_lines.append(
                f"  {scenario:12s} {controller:14s} {differing:3d}/{len(common):<3d} "
                f"seeds differ (expected {expected[controller]} to differ)"
            )
            expectation = expected[controller]
            if not common:
                violations.append(
                    f"{scenario}/{controller}: no paired seeds between "
                    f"{baseline_leg} and {regime_leg}"
                )
            elif expectation == "none" and differing != 0:
                violations.append(
                    f"{scenario}/{controller}: {differing}/{len(common)} paired seeds "
                    f"differ between {baseline_leg} and {regime_leg}, expected 0 "
                    "(dispatch must be identical for this controller)"
                )
            elif expectation == "all" and differing != len(common):
                violations.append(
                    f"{scenario}/{controller}: {differing}/{len(common)} paired seeds "
                    f"differ between {baseline_leg} and {regime_leg}, expected "
                    f"{len(common)} (dispatch must change for this controller)"
                )
    return violations, total_paired, total_differing, table_lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bundle",
        type=Path,
        default=default_bundle(),
        help="Path to the paper run bundle (default: $SAEA_PAPER_BUNDLE or "
        "~/{OpenBot/Shared/paper_artifacts_383})",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=None,
        help="Optional path for a JSON summary of the check",
    )
    args = parser.parse_args(argv)

    if not args.bundle.is_dir():
        print(
            f"[dispatch-regimes] run bundle not found at {args.bundle} — "
            "skipping: the dispatch-vs-regime gate needs the paper run "
            "bundle (pass --bundle to point at it); CI without the bundle "
            "stays green",
        )
        return 0

    all_violations: list[str] = []
    summary_pairs: dict[str, dict[str, int]] = {}
    for baseline_leg, regime_leg in EXPECTED_DIFFER:
        violations, paired, differing, table_lines = compare_leg_pair(
            args.bundle, baseline_leg, regime_leg
        )
        all_violations.extend(violations)
        summary_pairs[f"{baseline_leg}_vs_{regime_leg}"] = {
            "paired_seeds": paired,
            "differing_seeds": differing,
        }
        print(
            f"[dispatch-regimes] {baseline_leg} vs {regime_leg}: "
            f"{differing}/{paired} paired seeds differ "
            f"({'matches' if not violations else 'DEVIATES from'} the paper's claim)"
        )
        for line in table_lines:
            print(line)
        for violation in violations:
            print(f"  - {violation}")

    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            json.dumps(
                {
                    "bundle": str(args.bundle),
                    "pairs": summary_pairs,
                    "violations": all_violations,
                    "ok": not all_violations,
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    if all_violations:
        print(
            f"[dispatch-regimes] FAIL: {len(all_violations)} deviation(s) from "
            "the paper's dispatch-parity claims"
        )
        return 1
    print(
        "[dispatch-regimes] OK: observed dispatch pattern matches the paper's "
        "claims (LMP: only MPC/RL change dispatch; P2P: identical for all)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
