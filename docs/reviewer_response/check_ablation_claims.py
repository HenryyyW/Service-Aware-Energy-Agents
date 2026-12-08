#!/usr/bin/env python3
"""Check the paper's Section 4.3 ablation claims against the leg of record.

Why this exists
---------------
The paper reported the ablation's wall time as ``16--33 s per run (median
20.8 s)``.  That figure matched NO surviving artefact: the legacy 3.0.2
bundle's per-run walls are 14.9--41.6 s (median 19.3 s) -- the paper's range
was the bundle's *group-mean* range (16.03--32.69 s) mislabelled as a
per-run range -- and the surviving 3.8.1 ``null`` parity leg runs on the
PRE-repair time base, so it is not a substitute.

The ablation was therefore re-measured on the leg of record's basis
(CityLearn 3.8.1, repaired 60-minute effective time base, ``pool_tou``
regime, reviewed commit 7c2d4a0b) by
``docs/reviewer_response/run_ablation_384.py``.  This checker verifies every
Section 4.3 ablation claim against those cells, so the numbers cannot drift
again:

1. the leg's shape: 50 cells, 5 scenarios x 2 arms x 5 seeds;
2. every cell is on the leg of record's basis (the same
   ``effective_timestep_minutes=60``, ``pricing_regime``, CityLearn 3.8.1
   and reviewed commit as the bundle's matrix leg) and is fallback-mode with
   zero hosted LLM calls;
3. the arms are KPI-identical to ``rule_based``: each cell's energy/service
   KPIs equal the bundle's matrix ``rule_based`` cell for the same
   scenario/seed, and the two arms agree with each other;
4. the verification machinery never fires: first-attempt validity 1.000,
   repairs 0.00/step, verification failures 0.00, unparseable outputs 0.00;
5. the wall-time figures the paper quotes.

Usage
-----
    python3 docs/reviewer_response/check_ablation_claims.py \
        --bundle /home/user/OpenBot/Shared/paper_artifacts_384 \
        --leg-root /home/user/OpenBot/Shared/paper_artifacts_384/ablation_384_serial \
        --tex arxiv_submission/arxiv_main.tex

The bundle's own ``ablation/`` copy is used when it exists; otherwise the
leg root is read directly (so the checker can run before the bundle is
built).  Exit code 0 = every claim holds; 1 = at least one does not.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import List, Optional, Tuple

SCENARIOS = ("a", "b", "c", "d", "e")
SEEDS = (42, 123, 456, 789, 999)
ARMS = ("llm_agent", "llm_agent_verified")

# The leg of record's basis (the 383/384 bundle's matrix leg).
EXPECTED_COMMIT = "7c2d4a0bd498c8d3d18a4dd90e9e842b02afd517"
EXPECTED_CITYLEARN = "3.8.1"
EXPECTED_EFFECTIVE_TIMESTEP = 60
EXPECTED_REGIME = "pool_tou"

# The KPIs the paper's "KPI-identical to rule_based" claim covers.
ENERGY_KPIS = ("total_cost", "grid_import_kwh", "peak_demand_kw")
SERVICE_KPIS = ("ev_completion_rate", "member_cost_coverage")


def cell_id(scenario: str, arm: str, seed: int) -> str:
    return f"scenario_{scenario}_{arm}_{seed}"


def expected_cells() -> List[str]:
    return [
        cell_id(s, a, seed)
        for s in SCENARIOS
        for a in ARMS
        for seed in SEEDS
    ]


def load_cell(cell_dir: Path) -> Tuple[dict, dict]:
    manifest = json.loads((cell_dir / "manifest.json").read_text())
    result = json.loads((cell_dir / "result.json").read_text())
    return manifest, result


def flat_kpis(result: dict) -> dict:
    energy = result.get("energy") or {}
    service = result.get("service") or {}
    out = {k: energy.get(k) for k in ENERGY_KPIS}
    out.update({k: service.get(k) for k in SERVICE_KPIS})
    return out


def find_leg_root(bundle: Path, leg_root: Optional[Path]) -> Path:
    """The ablation cells: the bundle's own copy if present, else the leg."""
    in_bundle = bundle / "ablation"
    if in_bundle.is_dir() and any(in_bundle.glob("scenario_*/*")):
        return in_bundle
    if leg_root and leg_root.is_dir():
        return leg_root
    return in_bundle


def matrix_rule_based(bundle: Path) -> dict:
    """The bundle's matrix ``rule_based`` cells, keyed by (scenario, seed)."""
    raw = bundle / "matrix" / "pool_tou" / "raw_results.json"
    if not raw.is_file():
        return {}
    rows = json.loads(raw.read_text())
    return {
        (r["scenario"], r["seed"]): r
        for r in rows
        if r.get("controller") == "rule_based"
    }


def wall_literal(walls: List[float]) -> str:
    """The paper's wall-time clause, derived from the leg's own cells.

    The paper writes it as ``wall time X--Y\\,s per run (median Z\\,s)``;
    this returns the same text with the derived numbers.
    """
    return (
        f"wall time {min(walls):.1f}--{max(walls):.1f}\\,s per run "
        f"(median {statistics.median(walls):.1f}\\,s)"
    )


def _norm(text: str) -> str:
    """Whitespace-collapsed text (the paper's LaTeX breaks its literals)."""
    return " ".join(text.split())


def check(bundle: Path, leg_root: Optional[Path] = None, tex: Optional[str] = None) -> List[str]:
    """Every problem found; an empty list means every claim holds."""
    problems: List[str] = []
    bundle = Path(bundle).resolve()
    leg = find_leg_root(bundle, leg_root)
    if not leg.is_dir():
        return [f"the ablation leg root {leg} does not exist"]

    # ---- 1. the leg's shape ----------------------------------------------
    found: dict = {}
    for cell_dir in sorted(p for p in leg.glob("scenario_*/*") if p.is_dir()):
        if (cell_dir / "manifest.json").is_file() and (
            cell_dir / "result.json"
        ).is_file():
            found[cell_dir.name] = cell_dir
    wanted = expected_cells()
    missing = [c for c in wanted if c not in found]
    extra = [c for c in found if c not in wanted]
    if missing:
        problems.append(f"{len(missing)} cell(s) missing: {missing[:5]}")
    if extra:
        problems.append(f"{len(extra)} unexpected cell(s): {extra[:5]}")

    # ---- 2. the basis, cell by cell ---------------------------------------
    basis_bad: List[str] = []
    commit_bad: List[str] = []
    backend_bad: List[str] = []
    call_bad: List[str] = []
    for run_id in wanted:
        if run_id not in found:
            continue
        manifest, _ = load_cell(found[run_id])
        agent = manifest.get("agent") or {}
        if manifest.get("effective_timestep_minutes") != EXPECTED_EFFECTIVE_TIMESTEP:
            basis_bad.append(f"{run_id}: effective_timestep_minutes")
        if manifest.get("pricing_regime") != EXPECTED_REGIME:
            basis_bad.append(f"{run_id}: pricing_regime")
        if (manifest.get("packages") or {}).get("citylearn") != EXPECTED_CITYLEARN:
            basis_bad.append(f"{run_id}: citylearn")
        if manifest.get("git_commit") != EXPECTED_COMMIT:
            commit_bad.append(f"{run_id}: git_commit")
        if manifest.get("git_dirty") is not False:
            commit_bad.append(f"{run_id}: git_dirty")
        if agent.get("agent_backend") != "fallback":
            backend_bad.append(run_id)
        if agent.get("llm_calls") not in (0, None):
            call_bad.append(run_id)
    if basis_bad:
        problems.append(
            f"{len(basis_bad)} cell(s) off the leg of record's basis: {basis_bad[:3]}"
        )
    if commit_bad:
        problems.append(
            f"{len(commit_bad)} cell(s) with an unexpected commit or dirty tree: "
            f"{commit_bad[:3]}"
        )
    if backend_bad:
        problems.append(f"{len(backend_bad)} cell(s) not in fallback mode: {backend_bad[:3]}")
    if call_bad:
        problems.append(f"{len(call_bad)} cell(s) made a hosted LLM call: {call_bad[:3]}")

    # ---- 3. the arms are KPI-identical to rule_based ----------------------
    rb = matrix_rule_based(bundle)
    if rb:
        mismatched: List[str] = []
        arm_mismatched: List[str] = []
        for scenario in SCENARIOS:
            for seed in SEEDS:
                ref = rb.get((f"scenario_{scenario}", seed))
                if ref is None:
                    continue
                per_arm: dict = {}
                for arm in ARMS:
                    run_id = cell_id(scenario, arm, seed)
                    if run_id not in found:
                        continue
                    _, result = load_cell(found[run_id])
                    kpis = flat_kpis(result)
                    per_arm[arm] = kpis
                    diffs = [
                        k for k, v in kpis.items() if v is not None and v != ref.get(k)
                    ]
                    if diffs:
                        mismatched.append(f"{run_id}:{diffs}")
                if len(per_arm) == 2:
                    a, b = per_arm["llm_agent"], per_arm["llm_agent_verified"]
                    if any(a[k] != b[k] for k in a):
                        arm_mismatched.append(
                            f"{scenario}/{seed}:{[k for k in a if a[k] != b[k]]}"
                        )
        if mismatched:
            problems.append(
                f"{len(mismatched)} cell(s) differ from the matrix rule_based cell: "
                f"{mismatched[:3]}"
            )
        if arm_mismatched:
            problems.append(f"the two arms differ: {arm_mismatched[:3]}")

    # ---- 4. the verification machinery never fires ------------------------
    validities: List[float] = []
    repairs: List[int] = []
    failures_n: List[int] = []
    unparseable: List[int] = []
    for run_id in wanted:
        if run_id not in found:
            continue
        manifest, _ = load_cell(found[run_id])
        agent = manifest.get("agent") or {}
        validities.append(float(agent.get("first_attempt_validity") or 0.0))
        repairs.append(int(agent.get("repair_iterations") or 0))
        vf = agent.get("verification_failures") or {}
        failures_n.append(sum(int(v) for v in vf.values()) if isinstance(vf, dict) else 0)
        unparseable.append(int(agent.get("unparseable_outputs") or 0))
    if validities:
        if not (min(validities) == max(validities) == 1.0):
            problems.append(
                f"first-attempt validity is not 1.000 everywhere: {sorted(set(validities))}"
            )
        if max(repairs) != 0:
            problems.append(f"repairs are not zero everywhere: {sorted(set(repairs))}")
        if max(failures_n) != 0:
            problems.append(
                f"verification failures are not zero everywhere: {sorted(set(failures_n))}"
            )
        if max(unparseable) != 0:
            problems.append(
                f"unparseable outputs are not zero everywhere: {sorted(set(unparseable))}"
            )

    # ---- 5. the wall-time figures ----------------------------------------
    walls: List[float] = []
    for run_id in wanted:
        if run_id not in found:
            continue
        _, result = load_cell(found[run_id])
        agent = result.get("agent") or {}
        value = agent.get("wall_clock_seconds")
        if value is not None:
            walls.append(float(value))
    if not walls:
        problems.append("no wall_clock_seconds in the leg's result files")
    else:
        literal = wall_literal(walls)
        if tex is not None:
            if literal not in _norm(tex):
                problems.append(
                    "the paper's wall-time clause does not carry the derived "
                    f"figure: it must read {literal!r}"
                )
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", type=Path, required=True)
    ap.add_argument("--leg-root", type=Path, default=None)
    ap.add_argument("--tex", type=Path, default=None, help="the paper's .tex to check")
    args = ap.parse_args()

    bundle = args.bundle.resolve()
    leg = find_leg_root(bundle, args.leg_root)
    tex = args.tex.read_text() if args.tex and args.tex.is_file() else None

    print("== the ablation leg of record ==")
    print(f"  leg root: {leg}")
    problems = check(bundle, args.leg_root, tex=tex)

    walls: List[float] = []
    for run_id in expected_cells():
        cell_dir = leg / f"scenario_{run_id.split('_')[1]}" / run_id
        if (cell_dir / "result.json").is_file():
            _, result = load_cell(cell_dir)
            value = (result.get("agent") or {}).get("wall_clock_seconds")
            if value is not None:
                walls.append(float(value))
    if walls:
        print(
            f"  per-run wall time: n={len(walls)} "
            f"min={min(walls):.1f}s max={max(walls):.1f}s "
            f"median={statistics.median(walls):.1f}s"
        )
        print(f"  the paper's clause must read: {wall_literal(walls)}")

    print()
    if problems:
        print(f"FAILED: {len(problems)} problem(s)")
        for msg in problems:
            print(f"  - {msg}")
        return 1
    print("PASSED: every Section 4.3 ablation claim holds on the leg of record")
    return 0


if __name__ == "__main__":
    sys.exit(main())
