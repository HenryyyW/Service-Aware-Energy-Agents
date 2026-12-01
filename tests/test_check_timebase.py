"""Tests for the time-base gate (scripts/check_timebase.py).

The gate enforces the three invariants behind the reviewer's time-base
finding: artifacts must declare the dataset-native effective step, the
metric/settlement/clock layers must derive hours from that step (not the
stale configured ``timestep_minutes``), and recorded kWh must equal the
trajectory kW sums at the declared step (1 kW over one 1-hour step records
1.0 kWh).
"""

from __future__ import annotations

import gzip
import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "check_timebase.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("check_timebase", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


check_timebase = _load_module()

DATASET_STEP = 60


def _write_run(
    run_dir: Path,
    *,
    effective_field: int | None = DATASET_STEP,
    configured_step: int = 15,
    steps: int = 4,
    buildings: int = 2,
    import_kw: float = 1.0,
    export_kw: float = 0.5,
    energy_scale: float | None = None,
) -> Path:
    """One synthetic run directory in the bundle's artifact shape.

    Each step draws ``import_kw`` on building_0 and ``-export_kw`` on
    building_1. ``energy_scale`` overrides the factor applied to the
    trajectory sums when writing result.json (default: the declared step
    in hours, i.e. the consistent case).
    """
    run_dir.mkdir(parents=True)
    manifest: dict = {"timestep_minutes": configured_step, "history_steps": steps}
    if effective_field is not None:
        manifest["effective_timestep_minutes"] = effective_field
    (run_dir / "manifest.json").write_text(json.dumps(manifest))

    scale = (
        energy_scale
        if energy_scale is not None
        else (effective_field or configured_step) / 60.0
    )
    result = {
        "energy": {
            "grid_import_kwh": import_kw * steps * scale,
            "grid_export_kwh": export_kw * steps * scale,
        },
        "energy_sharing": {"timestep_minutes": configured_step},
    }
    (run_dir / "result.json").write_text(json.dumps(result))

    with gzip.open(run_dir / "trajectories.jsonl.gz", "wt") as handle:
        for step in range(steps):
            handle.write(
                json.dumps(
                    {
                        "timestep": step,
                        "observations": {
                            "building_0_net_electricity_consumption": import_kw,
                            "building_1_net_electricity_consumption": -export_kw,
                        },
                    }
                )
                + "\n"
            )
    return run_dir


def _write_src(root: Path, metrics_body: str) -> Path:
    src = root / "src"
    (src / "evaluation").mkdir(parents=True)
    (src / "evaluation" / "metrics.py").write_text(metrics_body)
    return src


class TestArtifactChecks:
    def test_consistent_one_kw_one_hour_run_passes(self, tmp_path: Path):
        # 4 steps of 1 kW import / 0.5 kW export at a 60-minute effective
        # step must record 4.0 / 2.0 kWh.
        run_dir = _write_run(tmp_path / "run")
        assert check_timebase.check_run_timebase(run_dir, DATASET_STEP) == []

    def test_stale_quarter_hour_scaling_fails_with_numbers(self, tmp_path: Path):
        # The reviewer's bug: recorded kWh = kW x 0.25 h while the dataset
        # step is 60 min. The violation must quote both numbers.
        run_dir = _write_run(tmp_path / "run", effective_field=None, energy_scale=0.25)
        violations = check_timebase.check_run_timebase(run_dir, DATASET_STEP)
        assert any("does not declare" in v for v in violations)
        assert any("recorded grid_import_kwh=1.000000" in v for v in violations)
        assert any("imply 4.000000" in v for v in violations)

    def test_wrong_declared_effective_step_fails(self, tmp_path: Path):
        run_dir = _write_run(tmp_path / "run", effective_field=15)
        violations = check_timebase.check_run_timebase(run_dir, DATASET_STEP)
        assert any("dataset-native step is 60" in v for v in violations)

    def test_missing_manifest_is_reported(self, tmp_path: Path):
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        violations = check_timebase.check_run_timebase(run_dir, DATASET_STEP)
        assert any("manifest.json not found" in v for v in violations)

    def test_truncated_trajectory_cannot_masquerade(self, tmp_path: Path):
        # Fewer trajectory steps than the energy was computed from: the
        # step count is part of the implied sum, so the mismatch is caught.
        run_dir = _write_run(tmp_path / "run", steps=4)
        with gzip.open(run_dir / "trajectories.jsonl.gz", "wt") as handle:
            handle.write(
                json.dumps(
                    {
                        "timestep": 0,
                        "observations": {
                            "building_0_net_electricity_consumption": 1.0,
                            "building_1_net_electricity_consumption": -0.5,
                        },
                    }
                )
                + "\n"
            )
        violations = check_timebase.check_run_timebase(run_dir, DATASET_STEP)
        assert any("imply 1.000000" in v for v in violations)

    def test_nan_observations_are_excluded_not_violations(self, tmp_path: Path, capsys):
        # Scenario E's sensor failure records NaN net consumption for one
        # building. Non-finite readings must be excluded from the sums and
        # reported separately — never as a time-base violation.
        run_dir = _write_run(tmp_path / "run")
        with gzip.open(run_dir / "trajectories.jsonl.gz", "at") as handle:
            # A step whose only reading is the failed sensor: excluded from
            # the sums, so the recorded energies stay consistent.
            handle.write(
                json.dumps(
                    {
                        "timestep": 99,
                        "observations": {
                            "building_0_net_electricity_consumption": float("nan"),
                        },
                    }
                )
                + "\n"
            )
        violations = check_timebase.check_run_timebase(run_dir, DATASET_STEP)
        assert violations == []
        output = capsys.readouterr().out + capsys.readouterr().err
        assert "1 invalid reading(s)" in output
        assert "excluded" in output
        # The sums must not leak NaN into the implied numbers.
        assert "imply nan" not in output.lower()
        assert "nan kwh" not in output.lower()

    def test_uncompressed_trajectory_file_is_accepted(self, tmp_path: Path):
        # A raw protected run dir carries trajectories.jsonl (uncompressed).
        run_dir = _write_run(tmp_path / "run")
        (run_dir / "trajectories.jsonl.gz").unlink()
        with open(run_dir / "trajectories.jsonl", "w") as handle:
            for step in range(4):
                handle.write(
                    json.dumps(
                        {
                            "timestep": step,
                            "observations": {
                                "building_0_net_electricity_consumption": 1.0,
                                "building_1_net_electricity_consumption": -0.5,
                            },
                        }
                    )
                    + "\n"
                )
        assert check_timebase.check_run_timebase(run_dir, DATASET_STEP) == []


class TestSourceCheck:
    def test_stale_metric_layer_fails(self, tmp_path: Path):
        src = _write_src(
            tmp_path,
            'timestep_hours = scenario_config.get("timestep_minutes", 15) / 60.0\n',
        )
        violations, _ = check_timebase.check_source_timebase(tmp_path)
        assert any("stale hardcoded default" in v for v in violations)
        assert any(
            "does not reference effective_timestep_minutes" in v for v in violations
        )
        del src

    def test_fixed_fallback_chain_passes(self, tmp_path: Path):
        src = _write_src(
            tmp_path,
            "hours = (scenario_config.effective_timestep_minutes "
            "or scenario_config.timestep_minutes) / 60.0\n",
        )
        violations, _ = check_timebase.check_source_timebase(tmp_path)
        assert not any("timestep_minutes" in v for v in violations)
        del src

    def test_stale_division_in_controller_fails(self, tmp_path: Path):
        root = tmp_path
        (root / "src" / "controllers").mkdir(parents=True)
        (root / "src" / "controllers" / "centralized.py").write_text(
            "energy_this_step = power_kw * self.scenario_config.timestep_minutes / 60\n"
        )
        (root / "src" / "evaluation").mkdir(parents=True)
        (root / "src" / "evaluation" / "metrics.py").write_text(
            "hours = (c.effective_timestep_minutes or c.timestep_minutes) / 60.0\n"
        )
        violations, _ = check_timebase.check_source_timebase(root)
        assert any(
            "hours derived from the configured timestep_minutes" in v
            for v in violations
        )

    def test_missing_watch_directory_is_a_note_not_a_crash(self, tmp_path: Path):
        violations, notes = check_timebase.check_source_timebase(tmp_path)
        assert notes and not violations


class TestMain:
    def test_main_pass_and_fail_paths(self, tmp_path: Path, capsys):
        good = _write_run(tmp_path / "good")
        assert (
            check_timebase.main(
                [
                    "--run-dir",
                    str(good),
                    "--skip-source-check",
                ]
            )
            == 0
        )
        bad = _write_run(tmp_path / "bad", effective_field=None, energy_scale=0.25)
        assert (
            check_timebase.main(
                [
                    "--run-dir",
                    str(bad),
                    "--skip-source-check",
                ]
            )
            == 1
        )
        assert "FAIL" in capsys.readouterr().out

    def test_main_source_check_wired(self, tmp_path: Path, capsys):
        src = _write_src(
            tmp_path,
            'timestep_hours = scenario_config.get("timestep_minutes", 15) / 60.0\n',
        )
        code = check_timebase.main(["--src", str(tmp_path)])
        assert code == 1
        assert "stale hardcoded default" in capsys.readouterr().out

    def test_missing_run_dir_is_environment_error(self, tmp_path: Path):
        assert (
            check_timebase.main(
                ["--run-dir", str(tmp_path / "nope"), "--skip-source-check"]
            )
            == 2
        )
