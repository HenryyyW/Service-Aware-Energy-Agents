"""The numbers that no quantity and no dedicated checker claimed are gone.

The audit tool answers one question: which decimals in the paper does
nothing verify?  It used to report 68 of them, because it only knew about
the refresh tool's quantities -- not the dedicated checkers, and not the
fact that the LaTeX layout commands carry decimals that are page geometry
rather than claims.

These tests pin the three things that changed:

* the layout widths (``\\includegraphics[width=0.7\\textwidth]`` and
  ``\\begin{subfigure}[b]{0.48\\textwidth}``) are not audited;
* the checkers that COMPUTE their literals (the ranking claims, the
  reconciliation tables, the version audit, the ablation wall time and the
  legacy quarantine) are asked for their numbers, so their decimals are
  attributed to them;
* the scenario-E configuration gate (the injected severity and the grid
  limit) is part of the scenario-E checker.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TEX = ROOT / "arxiv_submission" / "arxiv_main.tex"
BUNDLE = Path("/home/user/OpenBot/Shared/paper_artifacts_383")
# The bundle of record.  It carries the ablation leg in its own ``ablation/``
# directory, so the ablation wall time is derived from it directly -- no
# scratch build directory is needed for the number to be checkable.
BUNDLE_384 = Path("/home/user/OpenBot/Shared/paper_artifacts_384")
# The version audit reads the 381-era parity snapshots, and the legacy
# quarantine reads the recovered 381-era contaminated attempts.  Both live
# outside the repository, so a clean CI runner has neither: these two checks
# are skipped there instead of failing.
PARITY = Path("/home/user/OpenBot/Shared/saea-381-fullepisode-storage/parity")
RECOVERY_381 = Path("/home/user/OpenBot/Shared/recovery_2026-12-07")

# A clean CI runner has none of the measurement machine's evidence.  The
# switch points the roots at nothing so the suite proves it skips there
# instead of failing (tests/test_ci_runner_paths.py).
if os.environ.get("SAEA_CI_ABSENT_EVIDENCE"):
    BUNDLE = Path("/nonexistent/ci-evidence")
    BUNDLE_384 = Path("/nonexistent/ci-evidence")
    PARITY = Path("/nonexistent/ci-evidence")
    RECOVERY_381 = Path("/nonexistent/ci-evidence")


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


audit = _load(
    "audit_uncovered_numbers",
    ROOT / "docs" / "reviewer_response" / "audit_uncovered_numbers.py",
)
coverage = _load(
    "check_scenario_e_coverage",
    ROOT / "docs" / "reviewer_response" / "check_scenario_e_coverage.py",
)


# ---------------------------------------------------------------------------
# the layout filter
# ---------------------------------------------------------------------------


def test_the_layout_widths_are_not_audited():
    line = "\\begin{subfigure}[b]{0.48\\textwidth}"
    assert audit.NUM.findall(line) == ["0.48"]
    assert audit.NUM.findall(audit.LAYOUT.sub(" ", line)) == []


def test_the_includegraphics_width_is_not_audited():
    line = (
        "\\includegraphics[width=0.7\\textwidth]{figures/f3_cost_vs_ev_completion.pdf}"
    )
    assert audit.NUM.findall(audit.LAYOUT.sub(" ", line)) == []


def test_a_measurement_on_a_layout_line_is_still_audited():
    # the filter removes the layout command, not the line
    line = "\\includegraphics[width=0.7\\textwidth]{x.pdf} $274.66$ USD"
    assert "274.66" in audit.NUM.findall(audit.LAYOUT.sub(" ", line))


# ---------------------------------------------------------------------------
# the computed checkers
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def bundle() -> Path:
    if not BUNDLE.is_dir():
        pytest.skip("the 383 bundle is not on this machine")
    return BUNDLE


def test_the_ranking_checker_is_asked_for_its_numbers(bundle: Path):
    claims = audit.computed_claims(bundle)
    nums = claims.get("check_matrix_ranking_claims.py", set())
    assert {"274.66", "267.57", "281.21", "127.41", "177.55"} <= nums


def test_the_reconciliation_checker_is_asked_for_its_numbers(bundle: Path):
    claims = audit.computed_claims(bundle)
    nums = claims.get("check_reconciliation_tables.py", set())
    # the device, building and ledger tables' cells
    assert {"4.286", "38.59", "18.97", "0.1088"} <= nums


def test_the_version_audit_is_asked_for_its_numbers():
    if not PARITY.is_dir():
        pytest.skip("the 381-era parity snapshots are not on this machine")
    claims = audit.computed_claims(BUNDLE)
    nums = claims.get("check_version_audit.py", set())
    assert "1.6" in nums


def test_the_legacy_quarantine_is_asked_for_its_numbers():
    if not (RECOVERY_381 / "m2a_contaminated_429").is_dir():
        pytest.skip("the recovered 381-era quarantine is not on this machine")
    claims = audit.computed_claims(BUNDLE)
    nums = claims.get("check_m2a_legacy_quarantine.py", set())
    assert "2.8" in nums


def test_the_ablation_wall_time_is_asked_for_its_numbers():
    if not BUNDLE_384.is_dir():
        pytest.skip("the bundle of record (with the ablation leg) is not here")
    claims = audit.computed_claims(BUNDLE_384)
    nums = claims.get("check_ablation_claims.py", set())
    assert {"7.7", "8.3", "8.9"} <= nums


# ---------------------------------------------------------------------------
# the scenario-E configuration gate
# ---------------------------------------------------------------------------


def test_the_config_carries_the_severities_the_paper_states():
    cfg = coverage.scenario_e_config()
    assert cfg["asset_severities"] == [1.0]
    assert cfg["grid_limit_severity"] == 0.95


def test_the_checker_refuses_a_paper_without_the_severity(bundle: Path):
    stale = TEX.read_text().replace("severity 1.0", "severity 0.5")
    problems = coverage.check(bundle, stale)
    assert any("does not state the injected failure severity" in p for p in problems)


def test_the_checker_refuses_a_paper_without_the_grid_limit(bundle: Path):
    stale = (
        TEX.read_text()
        .replace(
            "grid-service limit reduction to 95\\%",
            "grid-service limit reduction to 90\\%",
        )
        .replace(
            "grid-service limit reduced to 95\\%", "grid-service limit reduced to 90\\%"
        )
    )
    problems = coverage.check(bundle, stale)
    assert any("does not state the grid-service limit reduction" in p for p in problems)


def test_the_checker_accepts_the_paper(bundle: Path):
    assert coverage.check(bundle, TEX.read_text()) == []
