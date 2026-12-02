"""Tests for the figure-annotation gate (scripts/check_figure_annotations.py).

The gate keeps the paper's figures and its cost-basis statement honest
together: no figure PDF may carry an annotation the "Cost basis." paragraph
contradicts (the external-reviewer finding: a baked-in "A/B/C/E: grid-only
bill" note while the text says settlement is active in all five scenarios),
and the paragraph's anchor phrases must stay in arxiv_main.tex so the two
sides cannot drift apart silently.

The matching logic is tested against plain text maps (no pypdf needed). The
matplotlib round-trip tests exercise real PDF extraction and are skipped
when pypdf is not installed (it is an explicit tooling dependency of the
Paper build CI job, not a runtime dependency of the package).
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "check_figure_annotations.py"


def _load_module():
    spec = importlib.util.spec_from_file_location(
        "check_figure_annotations", SCRIPT_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


check_figure_annotations = _load_module()


# --- pure matching logic (no pypdf) ----------------------------------------


class TestForbiddenAnnotations:
    def test_flags_the_reviewer_found(self):
        texts = {
            "f1_total_cost.pdf": "Scenario D: community bill incl. settlement; A/B/C/E: grid-only bill",
        }
        violations = check_figure_annotations.find_forbidden_annotations(texts)
        assert len(violations) == 1
        assert "f1_total_cost.pdf" in violations[0]
        assert "grid-only" in violations[0]

    def test_matching_is_case_insensitive(self):
        texts = {"f2_total_cost.pdf": "Note: GRID-ONLY bill for A/B/C/E"}
        assert check_figure_annotations.find_forbidden_annotations(texts)

    def test_clean_figures_produce_no_violations(self):
        texts = {
            "f1_total_cost.pdf": "All scenarios: community bill incl. settlement",
            "f3_cost_vs_ev_completion.pdf": "Total cost vs EV completion",
        }
        assert check_figure_annotations.find_forbidden_annotations(texts) == []

    def test_multiple_figures_and_needles_are_all_reported(self):
        texts = {
            "a.pdf": "grid-only note",
            "b.pdf": "clean",
            "c.pdf": "another settlement-split note",
        }
        violations = check_figure_annotations.find_forbidden_annotations(
            texts, forbidden=("grid-only", "settlement-split")
        )
        assert len(violations) == 2
        assert any("a.pdf" in v for v in violations)
        assert any("c.pdf" in v for v in violations)


class TestCostBasisAnchor:
    def test_anchor_phrases_survive_line_wraps_and_markup(self):
        tex = (
            "\\textbf{Cost basis.} On the regime recipes every scenario runs with community\n"
            "settlement active, so \\texttt{total\\_cost} is the community bill including\n"
            "settlement in all five scenarios --- there is no grid-only/settlement-inclusive\n"
            "split between scenarios.\n"
        )
        assert check_figure_annotations.missing_anchor_phrases(tex) == []

    def test_missing_paragraph_is_reported(self):
        tex = "\\section{Results}\nNothing about settlement here.\n"
        missing = check_figure_annotations.missing_anchor_phrases(tex)
        assert len(missing) == 2

    def test_partially_rewritten_paragraph_is_reported(self):
        tex = (
            "the community bill including\n"
            "settlement in the three sharing scenarios --- there is a\n"
            "split between scenarios.\n"
        )
        missing = check_figure_annotations.missing_anchor_phrases(tex)
        assert "settlement in all five scenarios" in missing


# --- end-to-end on real PDFs (pypdf + matplotlib) ---------------------------


def _write_figure_pdf(path: Path, annotation: str | None) -> None:
    """Generate one matplotlib figure PDF like experiments/make_figures.py."""
    matplotlib = pytest.importorskip("matplotlib")
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figure, axis = plt.subplots(figsize=(4, 3))
    axis.plot([0, 1, 2], [1, 2, 3])
    axis.set_title("Total cost by scenario")
    if annotation:
        # Inside the axes: an annotate() at out-of-range data coordinates is
        # clipped away and would never reach the PDF text layer.
        axis.text(0.3, 2.2, annotation)
    figure.savefig(path, format="pdf", bbox_inches="tight")
    plt.close(figure)


@pytest.fixture()
def _paper_tree(tmp_path: Path):
    figures_dir = tmp_path / "figures"
    figures_dir.mkdir()
    tex = tmp_path / "arxiv_main.tex"
    tex.write_text(
        "\\textbf{Cost basis.} On the regime recipes every scenario runs with community\n"
        "settlement active, so \\texttt{total\\_cost} is the community bill including\n"
        "settlement in all five scenarios --- there is no grid-only/settlement-inclusive\n"
        "split between scenarios.\n",
        encoding="utf-8",
    )
    return figures_dir, tex


@pytest.mark.usefixtures("_paper_tree")
class TestEndToEnd:
    def test_annotated_figure_fails_the_gate(self, tmp_path: Path):
        pytest.importorskip("pypdf")
        pytest.importorskip("matplotlib")
        figures_dir = tmp_path / "figures"
        tex = tmp_path / "arxiv_main.tex"
        _write_figure_pdf(figures_dir / "f1_total_cost.pdf", "A/B/C/E: grid-only bill")
        code = check_figure_annotations.main(
            ["--figures-dir", str(figures_dir), "--tex", str(tex)]
        )
        assert code == 1

    def test_clean_figure_passes_the_gate(self, tmp_path: Path):
        pytest.importorskip("pypdf")
        pytest.importorskip("matplotlib")
        figures_dir = tmp_path / "figures"
        tex = tmp_path / "arxiv_main.tex"
        _write_figure_pdf(
            figures_dir / "f1_total_cost.pdf",
            "All scenarios: community bill incl. settlement",
        )
        code = check_figure_annotations.main(
            ["--figures-dir", str(figures_dir), "--tex", str(tex)]
        )
        assert code == 0

    def test_missing_figures_directory_is_an_environment_error(self, tmp_path: Path):
        code = check_figure_annotations.main(
            [
                "--figures-dir",
                str(tmp_path / "nope"),
                "--tex",
                str(tmp_path / "arxiv_main.tex"),
            ]
        )
        assert code == 2
