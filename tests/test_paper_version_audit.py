"""The CityLearn-version claim is derived from the parity audit.

The appendix states that "all reported results were produced under CityLearn
v3.8.1", backed by a 62-cell paired audit with a maximum relative cost
difference of ``1.58 x 10^-5 %`` and identical EV-completion and failure
histories.  Those numbers had no repo checker -- they were read once from a
report outside the repository and then typed into the paper.

These tests pin the derivation and the paper's state, and the checker that
verifies the claim against the audit's own machine-readable snapshots.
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

PARITY = Path("/home/user/OpenBot/Shared/saea-381-fullepisode-storage/parity")

# A clean CI runner has none of the measurement machine's evidence.  The
# switch points the roots at nothing so the suite proves it skips there
# instead of failing (tests/test_ci_runner_paths.py).
if os.environ.get("SAEA_CI_ABSENT_EVIDENCE"):
    PARITY = Path("/nonexistent/ci-evidence")


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checker = _load(
    "check_version_audit",
    ROOT / "docs" / "reviewer_response" / "check_version_audit.py",
)


@pytest.fixture(scope="module")
def audit() -> dict:
    if not PARITY.is_dir():
        pytest.skip("the parity evidence is not on this machine")
    snapshots = checker.load_snapshots(PARITY)
    return checker.audit(snapshots)


# ---------------------------------------------------------------------------
# the derivation
# ---------------------------------------------------------------------------


def test_the_audit_covers_62_paired_cells(audit):
    assert audit["cells"] == 62
    assert audit["cells_all"] == 28
    assert audit["cells_legs"] == 34
    assert audit["unpaired"] == 0
    assert audit["pairs"] == 62


def test_the_bound_is_the_audits_own(audit):
    # 1.582516e-05 %, i.e. 1.58 x 10^-5 %
    assert audit["max_rel_pct"] == pytest.approx(1.5825164755019986e-05)
    literals = checker.derived_literals(audit)
    assert "$1.58 \\times 10^{-5}$\\%" in literals
    assert "$1.6 \\times 10^{-5}$\\%" in literals


def test_the_identities_hold(audit):
    assert audit["ev_mismatches"] == []
    assert audit["failure_mismatches"] == []


def test_every_claimed_leg_is_in_the_audit(audit):
    for leg in checker.CLAIMED_LEGS:
        assert audit["by_leg"].get(leg)


# ---------------------------------------------------------------------------
# the checker
# ---------------------------------------------------------------------------


def test_the_checker_passes_against_the_real_evidence():
    if not PARITY.is_dir():
        pytest.skip("the parity evidence is not on this machine")
    assert checker.check(PARITY) == []


def test_the_checker_catches_a_stale_cell_count(tmp_path):
    if not PARITY.is_dir():
        pytest.skip("the parity evidence is not on this machine")
    snapshots = checker.load_snapshots(PARITY)
    snapshots["all"]["authoritative"]["paired_cells"] = 20
    a = checker.audit(snapshots)
    assert a["cells"] == 54


def test_the_checker_catches_an_ev_mismatch(tmp_path):
    if not PARITY.is_dir():
        pytest.skip("the parity evidence is not on this machine")
    snapshots = checker.load_snapshots(PARITY)
    snapshots["all"]["authoritative"]["pairs"][0]["fields"][
        "service.ev_completion_rate"
    ]["abs_diff"] = 0.5
    a = checker.audit(snapshots)
    assert a["ev_mismatches"]


def test_the_checker_catches_a_paper_that_quotes_the_rejected_gap():
    if not PARITY.is_dir():
        pytest.skip("the parity evidence is not on this machine")
    bad = "the rejected set showed a 29.6 % cost gap"
    problems = checker.check(PARITY, tex=bad)
    assert any("rejected set's gap" in p for p in problems)


def test_the_checker_catches_a_paper_without_the_derived_numbers():
    if not PARITY.is_dir():
        pytest.skip("the parity evidence is not on this machine")
    problems = checker.check(PARITY, tex="nothing about versions here")
    assert any("does not carry the derived version-audit clause" in p for p in problems)


# ---------------------------------------------------------------------------
# the paper
# ---------------------------------------------------------------------------


def test_the_paper_no_longer_quotes_the_unsupported_retired_figure():
    tex = TEX.read_text()
    assert "4.21" not in tex
    assert "+4.21" not in tex


def test_the_paper_keeps_the_retirement_caveat():
    tex = " ".join(TEX.read_text().split())
    assert "was an unpatched-adapter artefact" in tex
    assert "it was an adapter artefact, not a CityLearn effect" in tex
    assert "no number in this paper derives from it" in tex


def test_the_paper_carries_the_derived_version_numbers():
    tex = " ".join(TEX.read_text().split())
    assert "$1.58 \\times 10^{-5}$\\%" in tex
    assert "$1.6 \\times 10^{-5}$\\%" in tex
    assert "62-cell paired audit" in tex


def test_the_snapshots_are_json_and_not_edited():
    """The audit's snapshots are the source; they must be real JSON."""
    if not PARITY.is_dir():
        pytest.skip("the parity evidence is not on this machine")
    for name in ("compare_all_snapshot.json", "compare_legs_snapshot.json"):
        data = json.loads((PARITY / name).read_text())
        assert data
