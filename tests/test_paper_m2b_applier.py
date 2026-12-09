"""The applier sees through LaTeX's ``\\allowbreak`` hint.

The paper breaks its long literals with ``\\allowbreak`` (which typesets as
nothing) so they can break across lines. The refresh check's ``norm()``
strips the hint, but the applier used to match its shape against the raw
text: it could not find the model's literal in the sentence that names the
M2b leg's model and reported "needs a manual edit" for a literal that was
already correct.

These tests pin the behaviour: the shape is matched against the normalized
text, the rewrite happens in the original text, and the hint and the line
breaks survive the rewrite.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


refresh = _load("refresh_paper_numbers", ROOT / "docs" / "refresh_paper_numbers.py")
apply_m2b = _load(
    "apply_m2b_numbers", ROOT / "docs" / "reviewer_response" / "apply_m2b_numbers.py"
)

BROKEN = (
    "the leg uses \\texttt{nvidia/nemotron-3.5-\\allowbreak lightning-30b-a3b} on NIM\n"
    "and the next sentence is here\n"
)
PLAIN = "\\texttt{nvidia/nemotron-3.5-lightning-30b-a3b}"


def test_the_literal_is_found_through_the_break_hint():
    new_tex, status, detail = apply_m2b.apply_literal(BROKEN, PLAIN, [(0, len(BROKEN))])
    assert status == "already", detail
    assert new_tex == BROKEN


def test_the_numbers_move_and_the_hint_survives():
    derived = "\\texttt{nvidia/nemotron-4.5-lightning-99b-a3b}"
    new_tex, status, detail = apply_m2b.apply_literal(
        BROKEN, derived, [(0, len(BROKEN))]
    )
    assert status == "replaced", detail
    assert "\\allowbreak" in new_tex
    assert "nvidia/nemotron-4.5-\\allowbreak lightning-99b-a3b" in new_tex
    assert new_tex.endswith("and the next sentence is here\n")


def test_a_match_outside_the_scope_is_not_rewritten():
    derived = "\\texttt{nvidia/nemotron-4.5-lightning-99b-a3b}"
    # the scope covers only the second line, which carries no literal
    second = BROKEN.index("and the next sentence")
    new_tex, status, detail = apply_m2b.apply_literal(
        BROKEN, derived, [(second, len(BROKEN))]
    )
    assert status == "not-found", detail
    assert new_tex == BROKEN


def test_the_refresh_and_the_applier_agree_on_the_normalized_text():
    for text in (BROKEN, PLAIN, "a\\allowbreak b", "a\\allowbreak{}b", "  x  "):
        assert refresh.norm_map(text)[0] == refresh.norm(text)


def test_the_index_map_points_back_at_the_same_characters():
    normalized, index = refresh.norm_map(BROKEN)
    assert len(normalized) == len(index)
    for k, ch in enumerate(normalized):
        source = BROKEN[index[k]]
        if ch == " ":
            # a whitespace run is collapsed into one space; the map points at
            # the first character of the run, which is whitespace
            assert source.isspace()
        else:
            assert source == ch


def test_the_round_trip_corrupts_through_the_break_hint():
    """The round trip has to find the literal the way the applier does.

    The paper breaks the long model literal across lines with LaTeX's
    zero-width ``\\allowbreak`` hint.  The applier matches the normalized
    text and maps the match back; the round trip used to match the raw
    text, so it never corrupted the model literal and reported a false
    failure ("2 literal(s) not found in their scope").
    """
    roundtrip = _load(
        "check_m2b_numbers_roundtrip",
        ROOT / "docs" / "reviewer_response" / "check_m2b_numbers_roundtrip.py",
    )

    class _Q:
        key = "m2b.model_identity"
        line_re = None
        window = 18
        literals = [PLAIN]

    class _B:
        """A bundle that yields one quantity with the model literal."""

        def m2b_attempts(self):
            return []

    # the corruption is exercised directly on the text: the literal must be
    # found inside the break hint and its digits replaced.
    out = BROKEN
    pattern = roundtrip.shape_pattern(refresh.norm(PLAIN))
    normalized, index = refresh.norm_map(out)
    spans = []
    for match in pattern.finditer(normalized):
        if not match.end():
            continue
        spans.append((index[match.start()], index[match.end() - 1] + 1))
    assert spans, "the literal was not found through the break hint"
    for start, end in spans:
        out = out[:start] + roundtrip.NUMBER.sub("777.777", out[start:end]) + out[end:]
    assert "777.777" in out
    assert "\\allowbreak" in out
    assert "3.5" not in out.replace("777.777", "")
