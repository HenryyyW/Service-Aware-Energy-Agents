"""The wording about the deterministic reference is derived from the widths.

The paper used to say that the recovery epoch's verified arm overlaps "the
deterministic reference ... partially" and that "both overlap the reference
only partially". Both are words, not numbers: the mechanical applier cannot
move them, and they are false as soon as one of the overlap widths is zero --
which it is for the recovery epoch against the bundle of record's reference
interval.

The wording is therefore derived from the overlap widths, and the refresh
check compares the paper against the derived wording. These tests pin the
derivation and the paper's current state.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TEX = ROOT / "arxiv_submission" / "arxiv_main.tex"

_spec = importlib.util.spec_from_file_location(
    "refresh_paper_numbers", ROOT / "docs" / "refresh_paper_numbers.py"
)
refresh = importlib.util.module_from_spec(_spec)
sys.modules["refresh_paper_numbers"] = refresh
_spec.loader.exec_module(refresh)


@pytest.fixture(scope="module")
def tex() -> str:
    return TEX.read_text()


def test_a_zero_width_means_the_intervals_are_disjoint():
    assert (
        refresh.pair_wording("a vs b intervals", 0.0) == "a vs b intervals are disjoint"
    )


def test_a_positive_width_means_the_paper_has_to_say_by_how_much():
    wording = refresh.pair_wording("a vs b intervals", 12.34)
    assert "disjoint" not in wording
    assert wording == "a vs b intervals overlap by 12.34 USD"


def test_the_main_text_clause_states_both_relations():
    clause = refresh.recovery_cost_clause(
        "417.85 [325.93, 421.17]",
        "417.33 [317.21, 418.66]",
        "183.03 [117.96, 219.84]",
        92.73,
        0.0,
    )
    assert clause == (
        "recovery-epoch verified 417.85 [325.93, 421.17] overlapping unverified "
        "417.33 [317.21, 418.66] by 92.73 USD and the deterministic reference "
        "183.03 [117.96, 219.84] disjoint from it"
    )


def test_the_main_text_clause_handles_both_disjoint():
    clause = refresh.recovery_cost_clause("a [1, 2]", "b [3, 4]", "c [5, 6]", 0.0, 0.0)
    assert "disjoint from both unverified" in clause


def test_the_appendix_clause_states_the_widths_instead_of_claiming_a_partial_overlap():
    clause = refresh.appendix_cost_clause(92.73, 0.0, 52.38)
    assert "partially" not in clause
    assert "overlaps the unverified arm by 92.73 USD" in clause
    assert (
        "the overlap with the deterministic reference is 0.00 USD for the "
        "recovery epoch and 52.38 USD for the detection epoch" in clause
    )


def test_the_paper_no_longer_claims_a_partial_overlap_with_the_reference(tex):
    normalized = refresh.norm(tex)
    assert "partially" not in normalized
    assert "only partially" not in normalized


BUNDLE = Path("/home/user/OpenBot/Shared/paper_artifacts_384")


@pytest.fixture(scope="module")
def bundle() -> Path:
    if not BUNDLE.is_dir():
        pytest.skip("the 384 bundle is not on this machine")
    return BUNDLE


def test_the_paper_carries_the_derived_wording(tex, bundle):
    """The paper must carry the wording THIS bundle derives.

    The wording used to be pinned to the numbers of one leg (52.38 USD for
    the detection epoch's overlap with the reference, and the recovery
    epoch's "disjoint" relation).  When the leg changed, those numbers
    changed and the pinned expectations went stale -- so the expectations are
    now derived from the bundle of record, by the same quantities the refresh
    tool uses.
    """
    b = refresh.Bundle(bundle, refresh.leg_root_overlays({}))
    quantities = {q.key: q for q in refresh.build_quantities(b)}
    for key in (
        "m2b.intervals_wording",
        "m2b.intervals_wording_main",
        "m2b.prose_headline",
        "m2b.prose_appendix_cost",
    ):
        for literal in quantities[key].literals:
            assert refresh.norm(literal) in refresh.norm(tex), f"{key}: {literal}"


def test_the_case_study_relation_is_derived_from_the_gap(bundle):
    """The case study's KPI relation follows the sign of the gap."""
    b = refresh.Bundle(bundle, refresh.leg_root_overlays({}))
    quantities = {q.key: q for q in refresh.build_quantities(b)}
    literals = quantities["m2b.case_study"].literals
    relations = [
        lit
        for lit in literals
        if "USD cheaper" in lit or "USD dearer" in lit or "cost the same" in lit
    ]
    assert len(relations) == 1, literals
    relation = relations[0]
    assert "to within" not in relation
    # the sign of the gap decides the word, so the relation cannot be stale
    gap = float(quantities["m2b.case_study"].value["verified"]) - float(
        quantities["m2b.case_study"].value["unverified"]
    )
    assert ("cheaper" in relation) == (gap < 0)
    assert ("dearer" in relation) == (gap > 0)
