"""The M2b leg's model sentence is checked against the leg, tightly.

The paper names one hosted model.  The refresh tool's ``m2b.model_identity``
quantity checks that the sentence which names the M2b hostile-proposer leg's
model names the model the leg's own manifests record.  That check is only
worth anything if it is *scoped* to that sentence: the model's name appears in
the abstract, the screen section, the limitations and the appendix, so a wider
scope would let any of those satisfy the check and the check would pass even
when the M2b sentence names the wrong model.

This test pins the scope (one line, two sentences) and proves the two
properties that matter:

* a wrong model in the M2b sentence is caught;
* a wrong model in a *different* sentence is not allowed to leak into the
  check (the scope is the M2b sentence, not the paper).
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

LIGHTNING = "nvidia/nemotron-3.5-lightning-30b-a3b"
LAGUNA = "poolside/laguna-xs-2.1"
# the paper breaks the long literal with \allowbreak, which typesets as
# nothing; the refresh tool's norm() strips it
LIGHTNING_TEX = r"\texttt{nvidia/nemotron-3.5-\allowbreak lightning-30b-a3b}"
LIGHTNING_TEX_PLAIN = r"\texttt{nvidia/nemotron-3.5-lightning-30b-a3b}"
LAGUNA_TEX = r"\texttt{poolside/laguna-xs-2.1}"


@pytest.fixture(scope="module")
def tex() -> str:
    return TEX.read_text()


def _quantity(key: str, scope: str):
    return refresh.Q(
        key=key,
        disposition="REGEN",
        value={},
        literals=[f"\\texttt{{{LIGHTNING}}}"],
        line_re=scope,
        source="test",
        detail="",
        window=refresh.M2B_MODEL_SCOPE_WINDOW,
    )


def test_scope_is_one_line():
    assert refresh.M2B_MODEL_SCOPE_WINDOW == 1
    assert refresh.M2B_MODEL_SCOPE_RE == r"hostile-proposer leg uses"
    assert refresh.M2B_MODEL_SECTION_SCOPE_RE == (
        r"The M2b leg is a separate leg on the same hosted model as the"
    )


def test_the_paper_names_the_model_in_both_sentences(tex):
    lines = tex.split("\n")
    for scope in (refresh.M2B_MODEL_SCOPE_RE, refresh.M2B_MODEL_SECTION_SCOPE_RE):
        hits = [i for i, ln in enumerate(lines) if scope in ln]
        assert hits, f"the scope {scope!r} matches no line of the tex"
        for i in hits:
            window = " ".join(lines[j] for j in range(i, min(len(lines), i + 2)))
            assert LIGHTNING in refresh.norm(window), (
                f"the sentence matching {scope!r} does not name {LIGHTNING}: "
                f"{window!r}"
            )


def test_a_wrong_model_in_the_m2b_sentence_is_caught(tex):
    q = _quantity("m2b.model_identity", refresh.M2B_MODEL_SCOPE_RE)
    assert refresh.check([q], tex)[0].ok

    broken = tex.replace(
        f"hostile-proposer leg uses {LIGHTNING_TEX}",
        f"hostile-proposer leg uses {LAGUNA_TEX}",
    )
    assert broken != tex, "the test's replacement did not apply"
    verdict = refresh.check([q], broken)[0]
    assert not verdict.ok, "the check accepted a wrong model in the M2b sentence"
    assert verdict.missing == [f"\\texttt{{{LIGHTNING}}}"]


def test_another_sentence_does_not_leak_into_the_check(tex):
    q = _quantity("m2b.model_identity", refresh.M2B_MODEL_SCOPE_RE)
    # the M2a screen's model literal, one sentence above the M2b one
    broken = tex.replace(
        f"M2a real-LLM arm uses {LIGHTNING_TEX_PLAIN}",
        f"M2a real-LLM arm uses {LAGUNA_TEX}",
    )
    assert broken != tex, "the test's replacement did not apply"
    verdict = refresh.check([q], broken)[0]
    assert (
        verdict.ok
    ), "the M2b check was satisfied by the M2a sentence: its scope leaks"


def test_the_section_sentence_is_checked_separately(tex):
    q = _quantity("m2b.model_identity_section", refresh.M2B_MODEL_SECTION_SCOPE_RE)
    assert refresh.check([q], tex)[0].ok
    broken = tex.replace(LIGHTNING_TEX, LAGUNA_TEX)
    assert broken != tex, "the test's replacement did not apply"
    verdict = refresh.check([q], broken)[0]
    assert not verdict.ok, "the check accepted a wrong model in sec:m2b"
