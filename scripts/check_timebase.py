#!/usr/bin/env python3
"""Gate the simulation time base against the dataset-native step.

External-reviewer finding (2026-11-30): the simulation steps one 1.0 h
dataset hour per step, but the accounting layer multiplied kW by the stale
configured ``timestep_minutes / 60 = 0.25 h`` and the agents' clocks ran at
0.25 h — every absolute energy number in the paper was 4x too small and the
tariff period was mis-assigned on 162/168 steps. Three checks keep that
class of defect out:

1. **artifact declaration** — every run's ``manifest.json`` must declare
   ``effective_timestep_minutes`` (the dataset-native step, already derived
   by ``src/simulation/citylearn_adapter.py`` from the CityLearn schema's
   ``seconds_per_time_step``) and it must equal the dataset step; a
   manifest that only carries the stale configured ``timestep_minutes: 15``
   fails.
2. **source check** (grep-style, curated expressions — not a parser): the
   metric/settlement/clock layers must derive hours from
   ``effective_timestep_minutes`` and must not divide or multiply the
   *configured* ``timestep_minutes`` for time-base math.
3. **kWh consistency** — the recorded ``result.json`` grid energies must
   equal the trajectory sum of |net demand kW| x the declared step in
   hours: a 1-hour step of 1 kW import must record 1.0 kWh. On the
   pre-fix bundle this check reproduces the reviewer's numbers exactly
   (recorded 206.165193 kWh vs 824.660772 kWh implied).

Interface contract (agreed with the accounting/clock owners): the metric,
settlement and controller layers read hours from
``scenario_config.effective_timestep_minutes`` with the fallback chain
``(effective_timestep_minutes or timestep_minutes) / 60``; if the owners
rename the field, update ``REQUIRED_EFFECTIVE_FIELD`` here in the same
change.

Exit codes: 0 = pass, 1 = gate violation, 2 = environment error.

Run from the repository root::

    python scripts/check_timebase.py \\
        --run-dir BUNDLE/matrix/pool_tou/scenario_a/scenario_a_rule_based_42/matrix/pool_tou/scenario_a/scenario_a_rule_based_42 \\
        --dataset-step-minutes 60
"""

from __future__ import annotations

import argparse
import gzip
import json
import math
import re
import sys
from pathlib import Path

# The field the simulation adapter derives from the dataset schema and the
# artifact layers must declare and consume.
REQUIRED_EFFECTIVE_FIELD = "effective_timestep_minutes"

# Dataset-native step of the paper's dataset (CityLearn challenge 2020,
# climate zone 1: hourly). Overridable via --dataset-step-minutes.
DEFAULT_DATASET_STEP_MINUTES = 60

# Source layers whose time-base math must come from the effective step.
WATCHED_SOURCE_DIRS = (
    "src/evaluation",
    "src/simulation",
    "src/controllers",
)

# Grep-style stale patterns: any occurrence in the watched layers is a
# violation. (?<!effective_) lets the sanctioned fallback chain
# ``(effective_timestep_minutes or timestep_minutes) / 60`` pass while
# flagging every bare use of the configured step for time-base math.
STALE_TIMEBASE_PATTERNS = (
    (
        r'scenario_config\.get\("timestep_minutes",\s*15\)',
        "stale hardcoded default timestep_minutes=15 in the metric layer",
    ),
    (
        r"(?<!effective_)timestep_minutes\s*/\s*60(?:\.0+)?\b",
        "hours derived from the configured timestep_minutes instead of the "
        "effective (dataset-native) step",
    ),
    (
        r"(?<!effective_)timestep_minutes\b\s*\*",
        "energy computed by multiplying the configured timestep_minutes "
        "instead of the effective step",
    ),
)

# Relative tolerance for the kWh consistency check.
KWH_REL_TOL = 1e-6


def check_source_timebase(
    repo_root: Path,
) -> tuple[list[str], list[str]]:
    """Return (violations, notes) for the grep-style source check."""
    violations: list[str] = []
    notes: list[str] = []
    compiled = [
        (re.compile(pattern), reason) for pattern, reason in STALE_TIMEBASE_PATTERNS
    ]
    seen_required: dict[str, bool] = {}
    for watch_dir in WATCHED_SOURCE_DIRS:
        watch_path = repo_root / watch_dir
        if not watch_path.is_dir():
            notes.append(f"watched source directory not found: {watch_dir}")
            continue
        for py_file in sorted(watch_path.rglob("*.py")):
            if "test" in py_file.name:
                continue
            relative = py_file.relative_to(repo_root).as_posix()
            text = py_file.read_text(encoding="utf-8", errors="replace")
            has_effective = REQUIRED_EFFECTIVE_FIELD in text
            if relative in (
                "src/evaluation/metrics.py",
                "src/evaluation/fairness.py",
            ):
                seen_required[relative] = has_effective
            for line_number, line in enumerate(text.splitlines(), start=1):
                for pattern, reason in compiled:
                    if pattern.search(line):
                        violations.append(
                            f"{relative}:{line_number}: {reason}: {line.strip()[:120]}"
                        )
    for relative, has_effective in sorted(seen_required.items()):
        if not has_effective:
            violations.append(
                f"{relative}: does not reference {REQUIRED_EFFECTIVE_FIELD} — "
                "the metric layer must derive its time base from the "
                "dataset-native step"
            )
    return violations, notes


def trajectory_path(run_dir: Path) -> Path | None:
    """Locate a run's trajectory file: compressed bundle or raw output.

    The 381-style bundle stores ``trajectories.jsonl.gz``; a raw protected
    run directory carries the uncompressed ``trajectories.jsonl``. Both are
    accepted.
    """
    for name in ("trajectories.jsonl.gz", "trajectories.jsonl"):
        candidate = run_dir / name
        if candidate.is_file():
            return candidate
    return None


def _trajectory_energy_kwh(
    run_dir: Path,
) -> tuple[float, float, int, int, list[str]]:
    """Sum |net demand| kW split into import/export over all steps/buildings.

    Non-finite observations (sensor failures record NaN, e.g. scenario E's
    ``sensor_failure_building_3``) are NOT a time-base violation: they are
    excluded from the sums and returned as ``invalid_readings`` so the
    report can show them separately.
    """
    trajectory = trajectory_path(run_dir)
    if trajectory is None:
        raise FileNotFoundError(
            f"neither trajectories.jsonl.gz nor trajectories.jsonl found in {run_dir}"
        )
    opener = gzip.open if trajectory.suffix == ".gz" else open
    import_kw = 0.0
    export_kw = 0.0
    steps = 0
    invalid_readings = 0
    errors: list[str] = []
    with opener(trajectory, "rt") as handle:  # type: ignore[operator]
        for line_number, line in enumerate(handle, start=1):
            record = json.loads(line)
            observations = record.get("observations")
            if not isinstance(observations, dict):
                errors.append(f"trajectories line {line_number}: no observations")
                continue
            steps += 1
            for key, value in observations.items():
                if not key.endswith("_net_electricity_consumption"):
                    continue
                if not isinstance(value, (int, float)):
                    errors.append(
                        f"trajectories line {line_number}: {key} is not numeric"
                    )
                    continue
                value = float(value)
                if not math.isfinite(value):
                    invalid_readings += 1
                    continue
                if value >= 0:
                    import_kw += value
                else:
                    export_kw += -value
    return import_kw, export_kw, steps, invalid_readings, errors


def check_run_timebase(run_dir: Path, dataset_step_minutes: int) -> list[str]:
    """Artifact checks for one run directory (manifest + kWh consistency)."""
    violations: list[str] = []
    manifest_path = run_dir / "manifest.json"
    result_path = run_dir / "result.json"
    if not manifest_path.is_file():
        return [f"{run_dir}: manifest.json not found"]
    if not result_path.is_file():
        return [f"{run_dir}: result.json not found"]

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    result = json.loads(result_path.read_text(encoding="utf-8"))

    # 1. the manifest must declare the effective (dataset-native) step.
    effective = manifest.get(REQUIRED_EFFECTIVE_FIELD)
    if effective is None:
        violations.append(
            f"{run_dir}: manifest.json does not declare "
            f"{REQUIRED_EFFECTIVE_FIELD} — the stale configured step "
            f"({manifest.get('timestep_minutes')!r} min) must not masquerade "
            "as the simulated step"
        )
    elif effective != dataset_step_minutes:
        violations.append(
            f"{run_dir}: manifest declares {REQUIRED_EFFECTIVE_FIELD}="
            f"{effective} min but the dataset-native step is "
            f"{dataset_step_minutes} min"
        )

    # 2. the recorded grid energies must equal the trajectory sums at the
    #    DATASET-native step (the simulation steps one dataset hour per
    #    step regardless of what the manifest declares): 1 kW over one
    #    1-hour step records 1.0 kWh.
    step_hours = dataset_step_minutes / 60.0

    try:
        import_kw, export_kw, steps, invalid_readings, errors = (
            _trajectory_energy_kwh(run_dir)
        )
    except FileNotFoundError as exc:
        violations.append(f"{run_dir}: {exc}")
        return violations
    violations.extend(f"{run_dir}: {error}" for error in errors)
    if invalid_readings:
        print(
            f"[timebase] note: {run_dir}: {invalid_readings} invalid reading(s) "
            "(non-finite observations, e.g. a sensor failure) excluded from "
            "the energy sums — reported separately, not a time-base violation"
        )

    energy = result.get("energy") or {}
    recorded_import = energy.get("grid_import_kwh")
    recorded_export = energy.get("grid_export_kwh")
    if not isinstance(recorded_import, (int, float)) or not isinstance(
        recorded_export, (int, float)
    ):
        violations.append(
            f"{run_dir}: result.json energy.grid_import_kwh/grid_export_kwh "
            "missing or not numeric"
        )
        return violations

    implied_import = import_kw * step_hours
    implied_export = export_kw * step_hours
    for label, implied, recorded in (
        ("grid_import_kwh", implied_import, recorded_import),
        ("grid_export_kwh", implied_export, recorded_export),
    ):
        if not math.isclose(implied, recorded, rel_tol=KWH_REL_TOL):
            violations.append(
                f"{run_dir}: recorded {label}={recorded:.6f} kWh but "
                f"trajectories imply {implied:.6f} kWh "
                f"(sum |net| kW x {step_hours} h over {steps} steps) — the "
                "recorded energy does not follow the declared time base"
            )
    return violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run-dir",
        type=Path,
        action="append",
        default=None,
        help="Run directory to check (repeatable); each must contain "
        "manifest.json, result.json and trajectories.jsonl.gz",
    )
    parser.add_argument(
        "--dataset-step-minutes",
        type=int,
        default=DEFAULT_DATASET_STEP_MINUTES,
        help="Dataset-native step in minutes (default: %(default)s)",
    )
    parser.add_argument(
        "--src",
        type=Path,
        default=Path("."),
        help="Repository root whose src/ layers are scanned for stale "
        "time-base math (default: the current directory)",
    )
    parser.add_argument(
        "--skip-source-check",
        action="store_true",
        help="Skip the source-layer time-base check (artifact checks only)",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=None,
        help="Optional path for a JSON summary of the check",
    )
    args = parser.parse_args(argv)

    if args.dataset_step_minutes <= 0:
        print("[timebase] --dataset-step-minutes must be positive", file=sys.stderr)
        return 2

    violations: list[str] = []
    notes: list[str] = []

    if not args.skip_source_check:
        source_violations, source_notes = check_source_timebase(args.src)
        violations.extend(source_violations)
        notes.extend(source_notes)

    runs = args.run_dir or []
    for run_dir in runs:
        if not run_dir.is_dir():
            print(f"[timebase] run directory not found: {run_dir}", file=sys.stderr)
            return 2
        violations.extend(check_run_timebase(run_dir, args.dataset_step_minutes))

    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            json.dumps(
                {
                    "dataset_step_minutes": args.dataset_step_minutes,
                    "runs_checked": [str(r) for r in runs],
                    "violations": violations,
                    "notes": notes,
                    "ok": not violations,
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    for note in notes:
        print(f"[timebase] note: {note}")
    if violations:
        print(f"[timebase] FAIL: {len(violations)} violation(s):")
        for violation in violations:
            print(f"  - {violation}")
        return 1
    print(
        "[timebase] OK: source layers derive the time base from "
        f"{REQUIRED_EFFECTIVE_FIELD} and "
        f"{len(runs)} run dir(s) declare the {args.dataset_step_minutes}-minute "
        "dataset-native step with consistent recorded energies"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
