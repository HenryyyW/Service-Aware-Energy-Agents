#!/usr/bin/env python3
"""Re-measure the fallback-mode ablation leg on CityLearn 3.8.1.

Why
---
The paper's Section 4.3 reports the ablation's wall time as
``16--33 s per run (median 20.8 s)``.  That figure matches NO surviving
artefact:

* the legacy 3.0.2 bundle (``Shared/paper_artifacts/ablation``) has per-run
  walls of 14.9--41.6 s (median 19.3 s) -- the paper's range is its
  *group-mean* range (16.03--32.69 s), mislabelled as a per-run range;
* the 381-era bundle gave 8.5--14.8 s (median 9.1 s);
* the surviving 3.8.1 ``null`` parity leg is only 10 cells and runs on the
  PRE-repair time base (no ``effective_timestep_minutes``), so it is not a
  substitute for the leg of record.

So the number was never gated.  The fix is to re-measure it, not to
re-derive it from a stale bundle.

Why this costs nothing
----------------------
The ablation is the *fallback* mode: ``agent_backend: fallback`` runs the
deterministic rule-based proposer and makes ZERO hosted LLM calls.  The
spend guard therefore sees no hosted call, and the whole leg costs CPU
time only -- no API spend, no tokens, no quota.

What this leg is
----------------
The same 50 cells as the legacy ablation (5 scenarios x 2 arms x 5 seeds),
on the leg of record's basis:

* CityLearn 3.8.1 (the reviewed commit's pinned version),
* the REPAIRED 60-minute effective time base (the same basis as the 383
  bundle's matrix and M2a legs),
* the ``pool_tou`` regime (the same regime as the matrix leg of record),
* the reviewed commit ``7c2d4a0b`` -- the commit the 383 bundle's matrix
  legs were produced at, so the leg is comparable to the leg of record.

The arms' KPIs are expected to be identical to the ``rule_based`` cells of
the matrix leg of record for the same scenario/seed (the fallback proposer
IS the rule-based proposer); the checker verifies that.

Usage
-----
    python3 docs/reviewer_response/run_ablation_384.py \
        --root /home/user/OpenBot/Shared/paper_artifacts_384/ablation_384 \
        --workers 2
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

# The worktree checked out at the reviewed commit.  The leg MUST run there:
# the manifest records the worktree's HEAD as ``git_commit``, and the leg of
# record's matrix cells were produced at that same commit.
DEFAULT_REPO = Path("/home/user/OpenBot/Shared/saea-rerun-383")

# The reviewed commit the 383 bundle's matrix legs were produced at.
DEFAULT_COMMIT = "7c2d4a0bd498c8d3d18a4dd90e9e842b02afd517"

# The leg of record's interpreter: CityLearn 3.8.1 on Python 3.11.
DEFAULT_PYTHON = (
    "/home/user/OpenBot/Shared/SAEA-CityLearn-Adapter-A/.venv/bin/python"
)

SCENARIOS = ("a", "b", "c", "d", "e")
SEEDS = (42, 123, 456, 789, 999)
ARMS = ("llm_agent", "llm_agent_verified")

# The leg of record's regime and horizon.
REGIME = "pool_tou"
MAX_STEPS = 168


def cell_id(scenario: str, arm: str, seed: int) -> str:
    return f"scenario_{scenario}_{arm}_{seed}"


def cells() -> list[tuple[str, str, int]]:
    return [
        (scenario, arm, seed)
        for scenario in SCENARIOS
        for arm in ARMS
        for seed in SEEDS
    ]


def is_complete(cell_dir: Path) -> bool:
    return (cell_dir / "result.json").is_file() and (
        cell_dir / "manifest.json"
    ).is_file()


def run_cell(
    spec: tuple[str, str, int],
    root: Path,
    python: str,
    commit: str,
    timeout: int,
    repo: Path,
) -> tuple[str, bool, str]:
    scenario, arm, seed = spec
    run_id = cell_id(scenario, arm, seed)
    cell_dir = root / f"scenario_{scenario}" / run_id
    if is_complete(cell_dir):
        return run_id, True, "already complete"

    cell_dir.mkdir(parents=True, exist_ok=True)
    log_path = root / "logs" / f"{run_id}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        python,
        "-m",
        "experiments.run_experiment",
        "--config",
        f"configs/scenario_{scenario}.yaml",
        "--controller",
        arm,
        "--seed",
        str(seed),
        "--run-id",
        run_id,
        "--output-dir",
        str(root),
        "--regime",
        REGIME,
        "--llm-backend",
        "fallback",
        "--max-steps",
        str(MAX_STEPS),
    ]
    env = dict(os.environ)
    # Per-run CityLearn schema isolation (the same variable the matrix
    # runner sets) so concurrent cells cannot race on the schema file.
    env["SAEA_RUN_ID"] = run_id
    env["PYTHONHASHSEED"] = str(seed)
    # The fallback proposer makes no hosted call; make the guard say so
    # explicitly rather than relying on the default provider resolution.
    env["AGENT_BACKEND"] = "fallback"
    env["LLM_PROVIDER"] = "fallback"

    started = time.time()
    with log_path.open("a", encoding="utf-8") as log:
        log.write(f"\n=== {run_id} at {time.strftime('%Y-%m-%dT%H:%M:%S')} ===\n")
        log.write(f"$ {' '.join(cmd)}\n")
        log.flush()
        try:
            completed = subprocess.run(
                cmd,
                stdout=log,
                stderr=subprocess.STDOUT,
                timeout=timeout,
                env=env,
                cwd=str(repo),
            )
            rc = completed.returncode
        except subprocess.TimeoutExpired:
            rc = 124
            log.write(f"\n=== timeout after {timeout}s ===\n")
    elapsed = time.time() - started

    ok = rc == 0 and is_complete(cell_dir)
    note = f"rc={rc} elapsed={elapsed:.1f}s"
    if ok:
        manifest = json.loads((cell_dir / "manifest.json").read_text())
        backend = (manifest.get("agent") or {}).get("agent_backend")
        if backend != "fallback":
            ok = False
            note += f" agent_backend={backend!r} (expected fallback)"
        else:
            note += " agent_backend=fallback"
        note += f" commit={manifest.get('git_commit')}"
    return run_id, ok, note


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--python", default=DEFAULT_PYTHON)
    ap.add_argument("--commit", default=DEFAULT_COMMIT)
    ap.add_argument("--repo", type=Path, default=DEFAULT_REPO)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("--only", default="", help="substring filter on the cell id")
    args = ap.parse_args()

    root = args.root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    repo = args.repo.resolve()
    if not (repo / "experiments" / "run_experiment.py").is_file():
        print(f"[ablation] {repo} is not a checkout of this project", file=sys.stderr)
        return 2

    todo = cells()
    if args.only:
        todo = [s for s in todo if args.only in cell_id(*s)]

    print(f"[ablation] root: {root}")
    print(f"[ablation] repo: {repo}")
    print(f"[ablation] commit: {args.commit}")
    print(f"[ablation] cells: {len(todo)} (workers={args.workers})")
    print(f"[ablation] regime={REGIME} max_steps={MAX_STEPS} backend=fallback")

    started = time.time()
    failures: list[str] = []
    done = 0
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {
            pool.submit(
                run_cell, spec, root, args.python, args.commit, args.timeout, repo
            ): spec
            for spec in todo
        }
        for fut in as_completed(futures):
            run_id, ok, note = fut.result()
            done += 1
            status = "OK  " if ok else "FAIL"
            print(f"[ablation] {status} {done}/{len(todo)} {run_id}: {note}", flush=True)
            if not ok:
                failures.append(run_id)

    print(f"[ablation] finished in {time.time() - started:.1f}s")
    if failures:
        print(f"[ablation] FAILED {len(failures)} cell(s): {failures[:10]}", file=sys.stderr)
        return 1
    print(f"[ablation] all {len(todo)} cell(s) complete")
    return 0


if __name__ == "__main__":
    sys.exit(main())
