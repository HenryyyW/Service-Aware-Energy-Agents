"""The Section 4.3 ablation claims are derived from the leg of record.

The paper used to report the ablation's wall time as ``16--33 s per run
(median 20.8 s)``.  That figure matched NO surviving artefact: the legacy
3.0.2 bundle's per-run walls are 14.9--41.6 s (median 19.3 s) -- the paper's
range was that bundle's *group-mean* range mislabelled as a per-run range --
and the surviving 3.8.1 parity leg runs on the pre-repair time base.  The
ablation was re-measured on the leg of record's basis instead.

These tests pin the derivation and the paper's state, and the checker that
verifies the claims against the leg's own cells.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TEX = ROOT / "arxiv_submission" / "arxiv_main.tex"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


refresh = _load("refresh_paper_numbers", ROOT / "docs" / "refresh_paper_numbers.py")
checker = _load(
    "check_ablation_claims",
    ROOT / "docs" / "reviewer_response" / "check_ablation_claims.py",
)


# ---------------------------------------------------------------------------
# a synthetic leg: the same shape as the leg of record
# ---------------------------------------------------------------------------

CELL_COUNT = 50


def _write_cell(root: Path, scenario: str, arm: str, seed: int, **overrides) -> None:
    cell = root / f"scenario_{scenario}" / f"scenario_{scenario}_{arm}_{seed}"
    cell.mkdir(parents=True, exist_ok=True)
    manifest = {
        "run_id": f"scenario_{scenario}_{arm}_{seed}",
        "scenario_config_sha256": "abc",
        "git_commit": checker.EXPECTED_COMMIT,
        "git_dirty": False,
        "packages": {"citylearn": checker.EXPECTED_CITYLEARN},
        "timestep_minutes": 15,
        "effective_timestep_minutes": checker.EXPECTED_EFFECTIVE_TIMESTEP,
        "history_steps": 168,
        "pricing_regime": checker.EXPECTED_REGIME,
        "agent": {
            "agent_backend": "fallback",
            "llm_calls": 0,
            "first_attempt_validity": 1.0,
            "repair_iterations": 0,
            "verification_failures": {},
            "unparseable_outputs": 0,
        },
    }
    manifest["agent"].update(overrides.pop("agent", {}))
    manifest.update(overrides.pop("manifest", {}))
    result = {
        "agent": {"wall_clock_seconds": overrides.get("wall", 8.7)},
        "energy": {
            "total_cost": 100.0,
            "grid_import_kwh": 10.0,
            "peak_demand_kw": 1.0,
        },
        "service": {"ev_completion_rate": 0.5, "member_cost_coverage": 1.0},
    }
    result.update(overrides.pop("result", {}))
    (cell / "manifest.json").write_text(json.dumps(manifest))
    (cell / "result.json").write_text(json.dumps(result))


@pytest.fixture()
def synthetic_leg(tmp_path: Path) -> Path:
    root = tmp_path / "ablation"
    for scenario in checker.SCENARIOS:
        for arm in checker.ARMS:
            for seed in checker.SEEDS:
                _write_cell(root, scenario, arm, seed)
    return root


@pytest.fixture()
def synthetic_bundle(tmp_path: Path, synthetic_leg: Path) -> Path:
    """A bundle whose matrix leg carries the matching rule_based cells."""
    bundle = tmp_path / "bundle"
    matrix = bundle / "matrix" / "pool_tou"
    matrix.mkdir(parents=True)
    rows = []
    for scenario in checker.SCENARIOS:
        for seed in checker.SEEDS:
            rows.append(
                {
                    "scenario": f"scenario_{scenario}",
                    "seed": seed,
                    "controller": "rule_based",
                    "total_cost": 100.0,
                    "grid_import_kwh": 10.0,
                    "peak_demand_kw": 1.0,
                    "ev_completion_rate": 0.5,
                    "member_cost_coverage": 1.0,
                }
            )
    (matrix / "raw_results.json").write_text(json.dumps(rows))
    # the bundle's own copy of the leg
    import shutil

    shutil.copytree(synthetic_leg, bundle / "ablation")
    return bundle


# ---------------------------------------------------------------------------
# the derivation
# ---------------------------------------------------------------------------


def test_the_wall_literal_is_derived_from_the_cells():
    assert checker.wall_literal([7.9, 9.2, 8.7]) == (
        "wall time 7.9--9.2\\,s per run (median 8.7\\,s)"
    )


def test_the_median_is_the_median_not_the_mean():
    walls = [1.0, 2.0, 3.0, 100.0]
    literal = checker.wall_literal(walls)
    # median of 1,2,3,100 is 2.5; the mean would be 26.5
    assert "median 2.5" in literal
    assert "median 26.5" not in literal


def test_the_null_counters_are_read_from_the_leg(synthetic_bundle: Path):
    b = refresh.Bundle(synthetic_bundle, refresh.leg_root_overlays({}))
    stats = b.ablation_agent_stats()
    assert stats["cells"] == CELL_COUNT
    assert set(stats["validity"]) == {1.0}
    assert set(stats["repairs"]) == {0}
    assert set(stats["failures"]) == {0}
    assert set(stats["unparseable"]) == {0}
    assert set(stats["backends"]) == {"fallback"}
    assert set(stats["citylearn"]) == {checker.EXPECTED_CITYLEARN}
    assert set(stats["effective_timestep"]) == {checker.EXPECTED_EFFECTIVE_TIMESTEP}


def test_the_wall_times_are_read_from_the_leg(synthetic_bundle: Path):
    b = refresh.Bundle(synthetic_bundle, refresh.leg_root_overlays({}))
    walls = b.ablation_wall()
    assert len(walls) == CELL_COUNT
    assert walls == [8.7] * CELL_COUNT


# ---------------------------------------------------------------------------
# the checker
# ---------------------------------------------------------------------------


def test_the_checker_passes_on_a_sound_leg(synthetic_bundle: Path):
    assert checker.check(synthetic_bundle) == []


def test_the_checker_catches_a_non_fallback_cell(synthetic_bundle: Path):
    cell = (
        synthetic_bundle
        / "ablation"
        / "scenario_a"
        / "scenario_a_llm_agent_42"
        / "manifest.json"
    )
    manifest = json.loads(cell.read_text())
    manifest["agent"]["agent_backend"] = "nvidia/nemotron-3.5-lightning-30b-a3b"
    manifest["agent"]["llm_calls"] = 12
    cell.write_text(json.dumps(manifest))
    problems = checker.check(synthetic_bundle)
    assert any("not in fallback mode" in p for p in problems)
    assert any("hosted LLM call" in p for p in problems)


def test_the_checker_catches_a_verification_that_fired(synthetic_bundle: Path):
    cell = (
        synthetic_bundle
        / "ablation"
        / "scenario_b"
        / "scenario_b_llm_agent_verified_123"
        / "manifest.json"
    )
    manifest = json.loads(cell.read_text())
    manifest["agent"]["repair_iterations"] = 3
    manifest["agent"]["verification_failures"] = {"reason": 2}
    cell.write_text(json.dumps(manifest))
    problems = checker.check(synthetic_bundle)
    assert any("repairs are not zero" in p for p in problems)
    assert any("verification failures are not zero" in p for p in problems)


def test_the_checker_catches_a_kpi_mismatch(synthetic_bundle: Path):
    cell = (
        synthetic_bundle
        / "ablation"
        / "scenario_c"
        / "scenario_c_llm_agent_456"
        / "result.json"
    )
    result = json.loads(cell.read_text())
    result["energy"]["total_cost"] = 123.0
    cell.write_text(json.dumps(result))
    problems = checker.check(synthetic_bundle)
    assert any("differ from the matrix rule_based cell" in p for p in problems)


def test_the_checker_catches_a_missing_cell(synthetic_bundle: Path):
    import shutil

    shutil.rmtree(
        synthetic_bundle
        / "ablation"
        / "scenario_e"
        / "scenario_e_llm_agent_verified_999"
    )
    problems = checker.check(synthetic_bundle)
    assert any("cell(s) missing" in p for p in problems)


def test_the_checker_catches_a_stale_paper_clause(synthetic_bundle: Path):
    stale = (
        "All 50 fallback-mode ablation runs use a deterministic rule-based "
        "proposer. Under it both LLM arms are KPI-identical to rule_based and "
        "the verification machinery never fires: first-attempt validity "
        "1.000, repairs 0.00/step, verification failures 0.00, unparseable "
        "outputs 0.00, wall time 16--33\\,s per run (median 20.8\\,s), no arm "
        "separation."
    )
    problems = checker.check(synthetic_bundle, tex=stale)
    assert any(
        "wall-time clause does not carry the derived figure" in p for p in problems
    )


def test_the_checker_passes_on_the_paper_clause(synthetic_bundle: Path):
    good = (
        "All 50 fallback-mode ablation runs use a deterministic rule-based "
        "proposer. Under it both LLM arms are KPI-identical to rule_based and "
        "the verification machinery never fires: first-attempt validity "
        "1.000, repairs 0.00/step, verification failures 0.00, unparseable "
        "outputs 0.00, wall time 8.7--8.7\\,s per run (median 8.7\\,s), no arm "
        "separation."
    )
    assert checker.check(synthetic_bundle, tex=good) == []


# ---------------------------------------------------------------------------
# the paper
# ---------------------------------------------------------------------------


def test_the_paper_no_longer_carries_the_stale_wall_time():
    tex = TEX.read_text()
    assert "wall time 16--33" not in tex
    assert "median 20.8" not in tex


def test_the_paper_carries_the_derived_wall_time():
    tex = " ".join(TEX.read_text().split())
    assert "wall time" in tex
    # the clause's numbers come from the leg; the checker verifies them
    import re

    match = re.search(
        r"wall time ([\d.]+)--([\d.]+)\\\,s per run \(median ([\d.]+)\\\,s\)", tex
    )
    assert match, "the paper has no wall-time clause"
    lo, hi, med = (float(x) for x in match.groups())
    assert lo <= med <= hi
