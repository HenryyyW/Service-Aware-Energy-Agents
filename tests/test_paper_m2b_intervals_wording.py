"""The word "disjoint" is derived from the overlap width.

The paper calls the detection epoch's verified and unverified cost intervals
"disjoint" in two places (the main text's headline and the appendix
caption's cost sentence). That is a word, not a number: the mechanical
applier cannot move it, but it can be false.

The wording is therefore derived from the overlap width, and the refresh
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


def test_no_overlap_means_the_word_disjoint():
    caption, main = refresh.intervals_wording(0.0)
    assert caption == "detection-epoch verified vs unverified intervals are disjoint"
    assert main == "(disjoint intervals)"


def test_an_overlap_means_the_paper_has_to_say_by_how_much():
    caption, main = refresh.intervals_wording(12.34)
    assert "disjoint" not in caption
    assert caption.endswith("overlap by 12.34 USD")
    assert "disjoint" not in main
    assert main == "(overlapping intervals by 12.34 USD)"


def test_the_paper_carries_the_derived_wording(tex):
    caption, main = refresh.intervals_wording(0.0)
    assert caption in refresh.norm(tex)
    assert main in refresh.norm(tex)


def test_a_stale_disjoint_would_not_satisfy_the_derived_wording(tex):
    caption, main = refresh.intervals_wording(12.34)
    assert caption not in refresh.norm(tex)
    assert main not in refresh.norm(tex)
