"""The appendix's screen-repair and scenario-E paragraphs are gated.

Two appendix paragraphs quote measurements that were derived from the
artifacts but not checked against the paper:

* the "Screen legs and the time-base repair" item (the 0.25 h integration
  factor, the 45.52 / 182.09 kWh day-1 PV and the 23-of-24 differing
  applied-action rows), whose source is the derived
  ``docs/reviewer_response/screen_repair_status.json``;
* the "Failure-injection coverage" item (the 150 scenario-E runs, the
  ``member_cost_coverage`` of 0.80 and the claim that no injected failure
  produces a grid-level violation), whose source is the bundle's matrix
  legs.

These tests pin both: the checkers accept the paper only when it matches the
evidence, and they refuse a stale figure.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TEX = ROOT / "arxiv_submission" / "arxiv_main.tex"
BUNDLE = Path("/home/user/OpenBot/Shared/paper_artifacts_383")

# A clean CI runner has none of the measurement machine's evidence.  The
# switch points the roots at nothing so the suite proves it skips there
# instead of failing (tests/test_ci_runner_paths.py).
if os.environ.get("SAEA_CI_ABSENT_EVIDENCE"):
    BUNDLE = Path("/nonexistent/ci-evidence")


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


repair = _load(
    "check_screen_repair_status",
    ROOT / "docs" / "reviewer_response" / "check_screen_repair_status.py",
)
coverage = _load(
    "check_scenario_e_coverage",
    ROOT / "docs" / "reviewer_response" / "check_scenario_e_coverage.py",
)


@pytest.fixture(scope="module")
def status() -> dict:
    path = ROOT / "docs" / "reviewer_response" / "screen_repair_status.json"
    if not path.is_file():
        pytest.skip("the derived screen-repair status is not in the repo")
    return json.loads(path.read_text())


# ---------------------------------------------------------------------------
# the screen-repair paragraph
# ---------------------------------------------------------------------------


def test_the_derived_literals_are_the_papers_figures(status):
    literals = repair.derived_literals(status)
    assert "pre-repair integration factor is 0.25 h" in literals
    assert "day-1 PV is 45.52 kWh" in literals
    assert "corrected basis gives 182.09 kWh" in literals
    assert "23 of that cell's 24 applied-action rows also differ" in literals


def test_the_checker_accepts_the_paper(status):
    assert repair.check(status, TEX.read_text()) == []


def test_the_checker_refuses_a_stale_integration_factor(status):
    stale = TEX.read_text().replace(
        "pre-repair integration factor is 0.25 h",
        "pre-repair integration factor is 0.50 h",
    )
    problems = repair.check(status, stale)
    assert any("does not carry the derived clause" in p for p in problems)


def test_the_checker_refuses_a_stale_pv_figure(status):
    stale = TEX.read_text().replace("day-1 PV is 45.52 kWh", "day-1 PV is 40.00 kWh")
    problems = repair.check(status, stale)
    assert any("does not carry the derived clause" in p for p in problems)


def test_the_checker_refuses_an_incomplete_status(status):
    broken = dict(status)
    broken["A_energy_integration"] = {}
    problems = repair.check(broken, TEX.read_text())
    assert any("no screen_integration_factor_hours" in p for p in problems)


def test_the_paper_carries_the_screen_repair_paragraph():
    tex = " ".join(TEX.read_text().split())
    assert "pre-repair integration factor is 0.25 h" in tex
    assert "day-1 PV is 45.52 kWh" in tex
    assert "corrected basis gives 182.09 kWh" in tex


# ---------------------------------------------------------------------------
# the scenario-E coverage paragraph
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def bundle() -> Path:
    if not BUNDLE.is_dir():
        pytest.skip("the 383 bundle is not on this machine")
    return BUNDLE


def test_the_scenario_e_cells_all_interrupt_one_member(bundle: Path):
    d = coverage.derived(bundle)
    assert d["cells"] == 150
    assert d["coverages"] == [0.8]
    assert d["interrupted"] == [1]
    assert d["total_violations"] == 0


def test_the_coverage_checker_accepts_the_paper(bundle: Path):
    assert coverage.check(bundle, TEX.read_text()) == []


def test_the_coverage_checker_refuses_a_stale_coverage(bundle: Path):
    stale = TEX.read_text().replace(
        "\\texttt{member\\_cost\\_coverage} is $0.80$ in every run",
        "\\texttt{member\\_cost\\_coverage} is $0.90$ in every run",
    )
    problems = coverage.check(bundle, stale)
    assert any("does not carry the derived scenario-E clause" in p for p in problems)


def _synthetic_bundle(root: Path, voltage_violations: int = 0) -> Path:
    """A minimal bundle with the same shape as the released one.

    The checker only reads ``matrix/<leg>/raw_results.json`` and counts the
    scenario-E rows, so a synthetic bundle exercises it without copying
    gigabytes of matrix cells.
    """
    for leg in coverage.LEGS:
        rows = [
            {
                "scenario": "scenario_e",
                "member_cost_coverage": 0.8,
                "members_interrupted_count": 1,
                "voltage_violations": voltage_violations,
                "line_violations": 0,
                "nodal_power_balance_violations": 0,
            }
            for _ in range(50)
        ]
        path = root / "matrix" / leg
        path.mkdir(parents=True, exist_ok=True)
        (path / "raw_results.json").write_text(json.dumps(rows))
    return root


def test_the_coverage_checker_refuses_a_grid_violation(tmp_path: Path):
    scratch = _synthetic_bundle(tmp_path / "bundle", voltage_violations=3)
    problems = coverage.check(scratch)
    assert any("grid-level violations" in p for p in problems)


def test_the_coverage_checker_refuses_a_wrong_cell_count(tmp_path: Path):
    scratch = _synthetic_bundle(tmp_path / "bundle")
    raw = scratch / "matrix" / "lmp" / "raw_results.json"
    rows = json.loads(raw.read_text())[:49]
    raw.write_text(json.dumps(rows))
    problems = coverage.check(scratch)
    assert any("not 150" in p for p in problems)


def test_the_paper_carries_the_scenario_e_figures():
    tex = " ".join(TEX.read_text().split())
    assert "\\texttt{member\\_cost\\_coverage} is $0.80$ in every run" in tex
    assert "in any of the 150 runs" in tex
