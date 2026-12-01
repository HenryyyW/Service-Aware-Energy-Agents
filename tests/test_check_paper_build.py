"""Tests for the CI paper-build checker (scripts/check_paper_build.py).

The checker is the tripwire that keeps a broken or degraded LaTeX build from
reaching main unnoticed: it must fail on unresolved cross-references, a page
count outside the accepted window, a runaway overfull box, and a hard LaTeX
error -- while passing on the accepted paper's log, which itself contains
pre-existing overfull boxes and a benign font-substitution warning.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "check_paper_build.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("check_paper_build", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


check_paper_build = _load_module()


# A minimal but realistic log mirroring the accepted build's shape: three
# overfull boxes wider than 20pt, one benign font-substitution warning, and a
# page count inside the accepted window.
BASELINE_LOG = r"""
This is pdfTeX, Version 3.141592653-2.6-1.40.29
LaTeX Font Warning: Font shape `OMS/cmtt/m/n' undefined
Overfull \hbox (1.5863pt too wide) in paragraph at lines 303--307
Overfull \hbox (131.8588pt too wide) in paragraph at lines 308--323
Overfull \hbox (165.62935pt too wide) in paragraph at lines 327--343
Overfull \hbox (158.24232pt too wide) in paragraph at lines 400--411
Output written on arxiv_main.pdf (24 pages, 418274 bytes).
"""


def _evaluate(log_text: str, **overrides):
    kwargs = {
        "min_pages": 20,
        "max_pages": 26,
        "max_overfull": 5,
        "overfull_pt": 20.0,
    }
    kwargs.update(overrides)
    return check_paper_build.evaluate(log_text, **kwargs)


def test_baseline_log_passes():
    errors, warnings, report = _evaluate(BASELINE_LOG)
    assert errors == []
    assert report["pages"] == 24
    assert report["overfull_over_threshold"] == [131.8588, 158.24232, 165.62935]
    assert any("0 undefined" in w for w in warnings)


def test_font_warning_is_not_an_undefined_reference():
    _, _, report = _evaluate(BASELINE_LOG)
    assert report["undefined"] == []


def test_label_changed_hint_is_not_a_failure():
    """LaTeX prints this even in a converged build; it must not trip CI."""
    log = BASELINE_LOG + (
        "\nLaTeX Warning: Label(s) may have changed. "
        "Rerun to get cross-references right.\n"
    )
    errors, _, report = _evaluate(log)
    assert errors == []
    assert report["undefined"] == []


def test_undefined_reference_fails():
    log = BASELINE_LOG + ("\nLaTeX Warning: Reference `tab:foo' on page 3 undefined.\n")
    errors, _, report = _evaluate(log)
    assert errors
    assert len(report["undefined"]) == 1
    assert "undefined reference/citation" in errors[0]


def test_undefined_citation_fails():
    log = BASELINE_LOG + (
        "\nLaTeX Warning: Citation `smith2020' on page 5 undefined.\n"
    )
    errors, _, _ = _evaluate(log)
    assert errors


def test_page_count_outside_window_fails():
    log = BASELINE_LOG.replace("(24 pages,", "(40 pages,")
    errors, _, report = _evaluate(log)
    assert report["pages"] == 40
    assert any("outside the accepted window" in e for e in errors)


def test_page_count_at_window_edges_passes():
    for pages in (20, 26):
        log = BASELINE_LOG.replace("(24 pages,", f"({pages} pages,")
        errors, _, report = _evaluate(log)
        assert errors == []
        assert report["pages"] == pages


def test_runaway_overfull_fails():
    extra = "".join(
        f"Overfull \\hbox ({900 + i}.0pt too wide) in paragraph at lines 1--2\n"
        for i in range(6)
    )
    errors, _, report = _evaluate(BASELINE_LOG + extra)
    assert any("overfull hbox(es) wider than" in e for e in errors)
    assert len(report["overfull_over_threshold"]) == 9


def test_small_overfull_does_not_consume_budget():
    extra = "".join(
        f"Overfull \\hbox ({5 + i}.0pt too wide) in paragraph at lines 1--2\n"
        for i in range(10)
    )
    errors, _, report = _evaluate(BASELINE_LOG + extra)
    assert errors == []
    assert len(report["overfull_over_threshold"]) == 3


def test_hard_latex_error_fails():
    log = BASELINE_LOG + "\n! Undefined control sequence.\n"
    errors, _, _ = _evaluate(log)
    assert any("LaTeX error(s)" in e for e in errors)


def test_missing_page_count_fails():
    log = "This is pdfTeX\n"
    errors, _, report = _evaluate(log)
    assert report["pages"] is None
    assert any("could not determine page count" in e for e in errors)


def test_check_pdf_sanity_accepts_real_pdf():
    pdf = REPO_ROOT / "arxiv_submission" / "arxiv_main.pdf"
    if not pdf.exists():  # pragma: no cover - PDF is committed, guard anyway
        pytest.skip("compiled PDF not present")
    ok, message = check_paper_build.check_pdf_sanity(pdf)
    assert ok, message


def test_check_pdf_sanity_rejects_garbage(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf at all")
    ok, _ = check_paper_build.check_pdf_sanity(bad)
    assert not ok


def test_check_pdf_sanity_rejects_truncated(tmp_path):
    truncated = tmp_path / "truncated.pdf"
    truncated.write_bytes(b"%PDF-1.7\n" + b"x" * 100)
    ok, _ = check_paper_build.check_pdf_sanity(truncated)
    assert not ok


def test_cli_exit_codes(tmp_path, capsys):
    log = tmp_path / "build.log"
    log.write_text(BASELINE_LOG)
    assert check_paper_build.main(["--log", str(log)]) == 0

    log.write_text(
        BASELINE_LOG + "\nLaTeX Warning: Citation `x' on page 1 undefined.\n"
    )
    assert check_paper_build.main(["--log", str(log)]) == 1


def test_cli_missing_log_fails(tmp_path):
    assert check_paper_build.main(["--log", str(tmp_path / "nope.log")]) == 1
