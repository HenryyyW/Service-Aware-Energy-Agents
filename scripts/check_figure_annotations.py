#!/usr/bin/env python3
"""Gate the figure annotations against the paper's cost-basis statement.

The paper states (``arxiv_main.tex``, "Cost basis." paragraph) that
``total_cost`` is the community bill including settlement in *all five*
scenarios. Historically ``experiments/make_figures.py`` baked the opposite
claim into the two cost figures, so a reader of the compiled PDF saw Figure 1
and Figure 2 contradicting the text (external-reviewer finding, 2026-11-30).

This script keeps both sides honest *together*:

1. every PDF under ``arxiv_submission/figures/`` is text-extracted (pypdf)
   and scanned for strings the cost-basis paragraph contradicts
   (``FORBIDDEN_ANNOTATIONS``);
2. the anchor phrases of the cost-basis paragraph must be present in
   ``arxiv_main.tex`` — if the paragraph is rewritten, the forbidden list
   has to be revisited in the same change instead of silently drifting.

``pypdf`` is an explicit TOOLING dependency, not a runtime dependency of the
package: the Paper build CI job installs it (``pip install "pypdf>=4"``)
before running this script. matplotlib-generated figure PDFs extract fine
with pypdf (verified on the real figures). Exit codes: 0 = pass, 1 = gate
violation (forbidden annotation found, or anchor missing), 2 = environment
error (pypdf missing, figures directory or tex file missing).

Run from the repository root::

    python scripts/check_figure_annotations.py \\
        --figures-dir arxiv_submission/figures \\
        --tex arxiv_submission/arxiv_main.tex
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# Strings that must never appear inside a figure PDF: they contradict the
# paper's cost-basis paragraph ("community settlement active ... in all five
# scenarios"). Extend this tuple when a new contradictory annotation is
# found; every entry is matched case-insensitively against the extracted
# figure text.
FORBIDDEN_ANNOTATIONS = ("grid-only",)

# Anchor phrases of the cost-basis paragraph in arxiv_main.tex. Matched
# against whitespace-normalized tex (the paragraph line-wraps and uses
# \texttt{total\_cost} markup, so no single raw substring is stable).
COST_BASIS_ANCHOR_PHRASES = (
    "community bill including",
    "settlement in all five scenarios",
)

# Where the figures and the paper live, relative to the repository root.
DEFAULT_FIGURES_DIR = Path("arxiv_submission/figures")
DEFAULT_TEX_PATH = Path("arxiv_submission/arxiv_main.tex")


def extract_pdf_text(pdf_path: Path) -> str:
    """Extract the text of one PDF (all pages) with pypdf."""
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - environment guard
        raise RuntimeError(
            "pypdf is required to extract figure text. Install it with "
            '`pip install "pypdf>=4"` (the Paper build CI job does this).'
        ) from exc
    reader = PdfReader(str(pdf_path))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def find_forbidden_annotations(
    extracted_texts: dict[str, str],
    forbidden: tuple[str, ...] = FORBIDDEN_ANNOTATIONS,
) -> list[str]:
    """Return one violation line per (figure, forbidden string) pair.

    *extracted_texts* maps a figure label (path or fixture name) to the
    already-extracted text, so the matching logic is testable without pypdf.
    """
    violations: list[str] = []
    for label in sorted(extracted_texts):
        text = extracted_texts[label].lower()
        for needle in forbidden:
            if needle.lower() in text:
                violations.append(
                    f"figure '{label}' contains forbidden annotation '{needle}' "
                    "(contradicts the cost-basis statement in arxiv_main.tex)"
                )
    return violations


def normalize_tex(tex_text: str) -> str:
    """Collapse all whitespace so paragraph line-wraps do not hide phrases."""
    return re.sub(r"\s+", " ", tex_text)


def missing_anchor_phrases(tex_text: str) -> list[str]:
    """Anchor phrases of the cost-basis paragraph that are absent."""
    normalized = normalize_tex(tex_text)
    return [phrase for phrase in COST_BASIS_ANCHOR_PHRASES if phrase not in normalized]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--figures-dir",
        type=Path,
        default=DEFAULT_FIGURES_DIR,
        help="Directory containing the paper's figure PDFs",
    )
    parser.add_argument(
        "--tex",
        type=Path,
        default=DEFAULT_TEX_PATH,
        help="The paper's LaTeX source (arxiv_main.tex)",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=None,
        help="Optional path for a JSON summary of the check",
    )
    args = parser.parse_args(argv)

    if not args.figures_dir.is_dir():
        print(
            f"[figure-annotations] figures directory not found: {args.figures_dir}",
            file=sys.stderr,
        )
        return 2
    if not args.tex.is_file():
        print(f"[figure-annotations] tex file not found: {args.tex}", file=sys.stderr)
        return 2

    try:
        extracted: dict[str, str] = {}
        for pdf_path in sorted(args.figures_dir.glob("*.pdf")):
            extracted[pdf_path.name] = extract_pdf_text(pdf_path)
    except RuntimeError as exc:
        print(f"[figure-annotations] {exc}", file=sys.stderr)
        return 2

    violations = find_forbidden_annotations(extracted)
    tex_text = args.tex.read_text(encoding="utf-8", errors="replace")
    for phrase in missing_anchor_phrases(tex_text):
        violations.append(
            f"cost-basis anchor phrase missing from {args.tex}: '{phrase}' — "
            "if the paragraph was rewritten, revisit FORBIDDEN_ANNOTATIONS "
            "in scripts/check_figure_annotations.py in the same change"
        )

    summary = {
        "figures_scanned": len(extracted),
        "forbidden_annotations": list(FORBIDDEN_ANNOTATIONS),
        "violations": violations,
        "ok": not violations,
    }
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    if violations:
        print("[figure-annotations] FAIL:")
        for violation in violations:
            print(f"  - {violation}")
        print(
            "[figure-annotations] the figures contradict the paper's "
            "cost-basis statement; regenerate the figures or update the "
            "statement and the forbidden list together"
        )
        return 1

    print(
        f"[figure-annotations] OK: {len(extracted)} figure PDF(s) scanned, "
        f"no forbidden annotations, cost-basis anchor present in {args.tex}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
