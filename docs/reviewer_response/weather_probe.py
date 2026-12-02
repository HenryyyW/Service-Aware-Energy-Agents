"""B4 probe: does the named weather file actually enter the simulation physics?

The reviewer (item B4 in ``REVIEWER_TRIAGE.md``) read the paper's c07
sentence -- "the weather domain passes because a Singapore weather file is
now resolvable" -- as a claim about simulated physics, and the paper
itself only claims *resolvability*, not a downstream KPI effect.  The
paper's own wording is careful, but the reviewer's underlying demand is
legitimate: show that the weather series changes a reported KPI.

This probe runs the same scenario, controller, seed and horizon twice:

* **arm A (default)** -- the base scenario config, which names the
  CityLearn dataset's own ``weather.csv``;
* **arm B (probe)** -- the *same* config with one change: every building's
  ``weather_file`` is rewritten to the repo's Singapore-class profile
  (``data/weather_files/singapore.csv``).

Everything else -- the tariff, the PV and battery envelopes, the controller,
the seed, the horizon, the pricing regime -- is identical, so any KPI
difference is attributable to the weather series and nothing else.

The rewrite is textual (``weather_file: "weather.csv"`` ->
``weather_file: "singapore.csv"``), so arm A's config file is byte-identical
to the base config and arm B differs from it in exactly one token.  The
runner's own manifest then records the two ``scenario_config_sha256`` values
and the ``git_commit``/``git_dirty`` of the checkout, so the arms can be
tied back to the released matrix cell.

Usage::

    python docs/reviewer_response/weather_probe.py \
        --repo-root /path/to/clean/checkout \
        --out docs/reviewer_response/weather_probe_result.json

``--repo-root`` must be a **clean** checkout: the runner stamps
``git_dirty`` into every manifest, and a dirty tree would make the probe's
provenance unusable.  The script refuses to run on a dirty tree.

Note on the Singapore file: it is a *synthetic* tropical profile (daytime
means 28.5 degC / 82 % RH, stand-in irradiance) authored for the authoring
acceptance, not measured Singapore data.  Any result quoting this probe
must say so.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_WEATHER_KEY = 'weather_file: "weather.csv"'


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def git(repo: Path, *args: str) -> str:
    out = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=60
    )
    return out.stdout.strip()


def read_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def iter_rows(traj: Path):
    opener = gzip.open if traj.suffix == ".gz" else open
    with opener(traj, "rt", encoding="utf-8") as fh:  # type: ignore[operator]
        for line in fh:
            line = line.strip()
            if line:
                yield json.loads(line)


def find_traj(run_dir: Path) -> Path:
    for name in ("trajectories.jsonl.gz", "trajectories.jsonl"):
        candidate = run_dir / name
        if candidate.exists():
            return candidate
    raise FileNotFoundError(f"no trajectory file in {run_dir}")


# ---------------------------------------------------------------------------
# the two arms
# ---------------------------------------------------------------------------


def write_probe_config(base: Path, target: Path, weather_name: str) -> None:
    """Copy ``base`` with only the weather_file token rewritten."""
    text = base.read_text(encoding="utf-8")
    count = text.count(DEFAULT_WEATHER_KEY)
    if count == 0:
        raise SystemExit(
            f"probe config rewrite found no {DEFAULT_WEATHER_KEY!r} in {base}; "
            "the base config's weather naming must be inspected before running"
        )
    target.write_text(
        text.replace(DEFAULT_WEATHER_KEY, f'weather_file: "{weather_name}"'),
        encoding="utf-8",
    )


def run_arm(
    repo: Path,
    python: str,
    config: Path,
    controller: str,
    seed: int,
    max_steps: Optional[int],
    regime: Optional[str],
    output_dir: Path,
    run_id: str,
) -> Path:
    cmd = [
        python,
        "-m",
        "experiments.run_experiment",
        "--config",
        str(config),
        "--controller",
        controller,
        "--seed",
        str(seed),
        "--run-id",
        run_id,
        "--output-dir",
        str(output_dir),
    ]
    if max_steps is not None:
        cmd += ["--max-steps", str(max_steps)]
    if regime:
        cmd += ["--regime", regime]
    env = dict(os.environ)
    env["PYTHONPATH"] = str(repo)
    proc = subprocess.run(
        cmd, cwd=str(repo), env=env, capture_output=True, text=True, timeout=7200
    )
    if proc.returncode != 0:
        sys.stderr.write(proc.stdout[-4000:])
        sys.stderr.write(proc.stderr[-4000:])
        raise SystemExit(f"arm failed ({run_id}) with exit code {proc.returncode}")
    return output_dir / "scenario_a" / run_id


def extract(run_dir: Path) -> Dict[str, Any]:
    manifest = read_json(run_dir / "manifest.json")
    result = read_json(run_dir / "result.json")
    kpis = read_json(run_dir / "kpis.json")
    traj = find_traj(run_dir)

    buildings = sorted(
        {
            key.split("_outdoor_dry_bulb_temperature")[0]
            for key in next(iter_rows(traj)).get("observations", {})
            if key.endswith("_outdoor_dry_bulb_temperature")
        }
    )

    first_temp: Dict[str, Optional[float]] = {}
    load_sum_kw: List[float] = []
    net_sum_kw: List[float] = []
    rows = 0
    for row in iter_rows(traj):
        obs = row.get("observations", {})
        if rows == 0:
            for b in buildings:
                value = obs.get(f"{b}_outdoor_dry_bulb_temperature")
                first_temp[b] = None if value is None else float(value)
        load_sum_kw.append(
            sum(
                float(obs.get(f"{b}_non_shiftable_load", 0.0) or 0.0) for b in buildings
            )
        )
        net_sum_kw.append(
            sum(
                float(obs.get(f"{b}_net_electricity_consumption", 0.0) or 0.0)
                for b in buildings
            )
        )
        rows += 1

    step_hours = float(manifest.get("effective_timestep_minutes", 60)) / 60.0
    return {
        "run_dir": str(run_dir),
        "manifest": {
            "git_commit": manifest.get("git_commit"),
            "git_dirty": manifest.get("git_dirty"),
            "scenario_config_sha256": manifest.get("scenario_config_sha256"),
            "timestep_minutes": manifest.get("timestep_minutes"),
            "effective_timestep_minutes": manifest.get("effective_timestep_minutes"),
            "history_steps": manifest.get("history_steps"),
            "python": manifest.get("python"),
            "packages": manifest.get("packages"),
        },
        "weather": {
            "first_step_outdoor_dry_bulb_temperature_c": first_temp,
            "first_step_mean_c": (
                sum(v for v in first_temp.values() if v is not None)
                / max(1, sum(1 for v in first_temp.values() if v is not None))
            ),
        },
        "load": {
            "community_non_shiftable_load_kw_step0": (
                load_sum_kw[0] if load_sum_kw else None
            ),
            "community_non_shiftable_energy_kwh": sum(load_sum_kw) * step_hours,
            "community_net_consumption_kwh": sum(net_sum_kw) * step_hours,
            "steps": rows,
            "step_hours": step_hours,
        },
        "kpis": {
            "total_cost_usd": result.get("energy", {}).get("total_cost"),
            "grid_import_kwh_kpi_basis": result.get("energy", {}).get(
                "grid_import_kwh"
            ),
            "grid_export_kwh_kpi_basis": result.get("energy", {}).get(
                "grid_export_kwh"
            ),
            "peak_demand_kw": result.get("energy", {}).get("peak_demand_kw"),
            "pv_generation_kwh": result.get("energy", {}).get("pv_generation_kwh"),
            "total_grid_import_kwh_community_basis": kpis.get("total_grid_import_kwh"),
            "actual_total_bill_usd_community_basis": kpis.get("actual_total_bill"),
            "ev_completion_rate": result.get("service", {}).get("ev_completion_rate"),
        },
    }


def cross_check_released_cell(
    bundle: Path, arm: Dict[str, Any], scenario: str, controller: str, seed: int
) -> Dict[str, Any]:
    """Compare the probe's default arm with the released bundle cell.

    The default arm must be the *release* path, not merely a similar run: if
    it reproduces the bundle cell's KPIs and the cell's config digest
    bit-for-bit, then every difference the probe attributes to the weather
    file is a difference in the weather file and nothing else.
    """
    raw = bundle / "matrix" / "pool_tou" / "raw_results.json"
    if not raw.is_file():
        return {"checked": False, "reason": f"{raw} not found"}
    rows = read_json(raw)
    hits = [
        r
        for r in rows
        if r.get("scenario") == scenario
        and r.get("controller") == controller
        and int(r.get("seed", -1)) == seed
    ]
    if len(hits) != 1:
        return {"checked": False, "reason": f"{len(hits)} bundle rows for the cell"}
    row = hits[0]
    kpis = arm["kpis"]
    pairs = {
        "total_cost": (kpis["total_cost_usd"], row.get("total_cost")),
        "grid_import_kwh": (
            kpis["grid_import_kwh_kpi_basis"],
            row.get("grid_import_kwh"),
        ),
        "grid_export_kwh": (
            kpis["grid_export_kwh_kpi_basis"],
            row.get("grid_export_kwh"),
        ),
        "peak_demand_kw": (kpis["peak_demand_kw"], row.get("peak_demand_kw")),
        "pv_self_consumption_kwh": (
            kpis["pv_generation_kwh"],
            row.get("pv_self_consumption_kwh"),
        ),
        "ev_completion_rate": (
            kpis["ev_completion_rate"],
            row.get("ev_completion_rate"),
        ),
    }
    # pv_self_consumption_kwh is not the same quantity as pv_generation_kwh;
    # compare only the quantities that are the same on both sides.
    del pairs["pv_self_consumption_kwh"]
    equal = {k: (a == b) for k, (a, b) in pairs.items()}
    return {
        "checked": True,
        "bundle": str(bundle),
        "cell": f"{scenario}_{controller}_{seed}",
        "bundle_row": row,
        "arm_values": {k: a for k, (a, _) in pairs.items()},
        "identical": equal,
        "all_identical": all(equal.values()),
    }


def delta(
    probe: Dict[str, Any], default: Dict[str, Any], path: List[str]
) -> Optional[float]:
    def get(d: Dict[str, Any]) -> Optional[float]:
        cur: Any = d
        for key in path:
            if not isinstance(cur, dict) or key not in cur:
                return None
            cur = cur[key]
        return None if cur is None else float(cur)

    a, b = get(default), get(probe)
    if a is None or b is None:
        return None
    return b - a


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--repo-root",
        default=str(Path(__file__).resolve().parents[2]),
        help="Clean checkout to run the arms in (default: the repo containing this script)",
    )
    ap.add_argument(
        "--out",
        default=str(Path(__file__).resolve().parent / "weather_probe_result.json"),
        help="Where to write the evidence JSON",
    )
    ap.add_argument(
        "--python",
        default=sys.executable,
        help="Interpreter with citylearn 3.8.1 + pandapower installed",
    )
    ap.add_argument("--scenario", default="configs/scenario_a.yaml")
    ap.add_argument("--controller", default="rule_based")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--max-steps", type=int, default=168)
    ap.add_argument("--regime", default="pool_tou")
    ap.add_argument("--weather-name", default="singapore.csv")
    ap.add_argument(
        "--scratch",
        default=None,
        help="Scratch directory for the run outputs (default: a temp dir, removed after)",
    )
    ap.add_argument(
        "--bundle",
        default="/home/user/OpenBot/Shared/paper_artifacts_382",
        help="Released bundle to cross-check the default arm against",
    )
    args = ap.parse_args()

    repo = Path(args.repo_root).resolve()
    status = git(repo, "status", "--porcelain")
    if status:
        raise SystemExit(
            "the probe needs a clean checkout (the runner stamps git_dirty into "
            f"every manifest):\n{status}"
        )
    commit = git(repo, "rev-parse", "HEAD")

    base_cfg = repo / args.scenario
    if not base_cfg.is_file():
        raise SystemExit(f"scenario config not found: {base_cfg}")
    weather_src = repo / "data" / "weather_files" / args.weather_name
    if not weather_src.is_file():
        raise SystemExit(f"weather file not found: {weather_src}")

    scratch = (
        Path(args.scratch)
        if args.scratch
        else Path(tempfile.mkdtemp(prefix="weather-probe-"))
    )
    scratch.mkdir(parents=True, exist_ok=True)
    probe_cfg = scratch / f"{base_cfg.stem}_{Path(args.weather_name).stem}.yaml"
    write_probe_config(base_cfg, probe_cfg, args.weather_name)

    arms: Dict[str, Any] = {}
    try:
        for label, cfg in (("default", base_cfg), ("probe", probe_cfg)):
            run_id = f"scenario_a_{args.controller}_{args.seed}_weather_{label}"
            out_dir = scratch / label
            run_dir = run_arm(
                repo=repo,
                python=args.python,
                config=cfg,
                controller=args.controller,
                seed=args.seed,
                max_steps=args.max_steps,
                regime=args.regime,
                output_dir=out_dir,
                run_id=run_id,
            )
            arms[label] = extract(run_dir)
    finally:
        if args.scratch is None:
            shutil.rmtree(scratch, ignore_errors=True)

    default, probe = arms["default"], arms["probe"]
    comparison = {
        "outdoor_dry_bulb_temperature_c": {
            "default_first_step_mean": default["weather"]["first_step_mean_c"],
            "probe_first_step_mean": probe["weather"]["first_step_mean_c"],
            "delta_c": (
                probe["weather"]["first_step_mean_c"]
                - default["weather"]["first_step_mean_c"]
            ),
        },
        "community_non_shiftable_energy_kwh": {
            "default": default["load"]["community_non_shiftable_energy_kwh"],
            "probe": probe["load"]["community_non_shiftable_energy_kwh"],
            "delta": delta(
                probe, default, ["load", "community_non_shiftable_energy_kwh"]
            ),
        },
        "community_net_consumption_kwh": {
            "default": default["load"]["community_net_consumption_kwh"],
            "probe": probe["load"]["community_net_consumption_kwh"],
            "delta": delta(probe, default, ["load", "community_net_consumption_kwh"]),
        },
        "grid_import_kwh_kpi_basis": {
            "default": default["kpis"]["grid_import_kwh_kpi_basis"],
            "probe": probe["kpis"]["grid_import_kwh_kpi_basis"],
            "delta": delta(probe, default, ["kpis", "grid_import_kwh_kpi_basis"]),
        },
        "total_grid_import_kwh_community_basis": {
            "default": default["kpis"]["total_grid_import_kwh_community_basis"],
            "probe": probe["kpis"]["total_grid_import_kwh_community_basis"],
            "delta": delta(
                probe, default, ["kpis", "total_grid_import_kwh_community_basis"]
            ),
        },
        "total_cost_usd": {
            "default": default["kpis"]["total_cost_usd"],
            "probe": probe["kpis"]["total_cost_usd"],
            "delta": delta(probe, default, ["kpis", "total_cost_usd"]),
        },
        "peak_demand_kw": {
            "default": default["kpis"]["peak_demand_kw"],
            "probe": probe["kpis"]["peak_demand_kw"],
            "delta": delta(probe, default, ["kpis", "peak_demand_kw"]),
        },
    }

    payload = {
        "generated": __import__("datetime")
        .datetime.now(__import__("datetime").timezone.utc)
        .isoformat(),
        "repo_commit": commit,
        "repo_root": str(repo),
        "invocation": {
            "scenario": args.scenario,
            "controller": args.controller,
            "seed": args.seed,
            "max_steps": args.max_steps,
            "regime": args.regime,
            "weather_file_default": "weather.csv (CityLearn dataset)",
            "weather_file_probe": f"data/weather_files/{args.weather_name}",
            "probe_weather_is_synthetic": True,
        },
        "arms": arms,
        "comparison": comparison,
        "released_cell_cross_check": cross_check_released_cell(
            Path(args.bundle),
            default,
            Path(args.scenario).stem,
            args.controller,
            args.seed,
        ),
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(payload, indent=2, sort_keys=False) + "\n", encoding="utf-8"
    )
    print(f"wrote {out_path}")
    for key, value in comparison.items():
        print(f"  {key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
