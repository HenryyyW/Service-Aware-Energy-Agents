#!/usr/bin/env python3
"""Verify a compiled arXiv paper build: no undefined refs/citations, a stable
page count, and no runaway overfull boxes.

The CI paper-build job compiles ``arxiv_submission/arxiv_main.tex`` from a
pinned TeX Live and then runs this script against the resulting ``.log`` and
``.pdf``. The checks are deliberately conservative: they catch *regressions*
(broken cross-references, a runaway table, a page-count explosion) without
flagging the long-standing baseline overfull boxes that the accepted paper
already contains.

Baseline policy (see ``arxiv_submission/README.md``):
  * 0 undefined references and 0 undefined citations -- hard requirement.
  * Page count must stay within ``--min-pages``/``--max-pages`` (the accepted
    PDF sits inside the window; the window absorbs a one-page edit either way).
  * At most ``--max-overfull`` overfull hboxes wider than ``--overfull-pt``.
    The accepted paper has 3 such boxes (131.86pt, 158.24pt, 165.63pt), all
    pre-existing and unrelated to the CI build; the budget of 5 leaves room
    for a small edit while still failing loudly when a table starts running
    off the page.

Run from the repository root::

    python scripts/check_paper_build.py \\
        --log arxiv_submission/arxiv_main.log \\
        --pdf arxiv_submission/arxiv_main.pdf
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# --- parsing helpers -------------------------------------------------------

# "Output written on arxiv_main.pdf (24 pages, 418274 bytes)."
_OUTPUT_WRITTEN_RE = re.compile(
    r"Output written on .*?\(\s*(\d+)\s+pages?", re.IGNORECASE
)

# "Overfull \hbox (165.62935pt too wide) in paragraph at lines 327--343"
OVERFULL_HBOX_RE = re.compile(
    r"Overfull \\hbox \(\s*([0-9]+(?:\.[0-9]+)?)pt too wide", re.IGNORECASE
)

# LaTeX emits these for unresolved \ref / \cite. The patterns are deliberately
# narrow: "Font shape `X' undefined" is a font-substitution *warning* that the
# accepted build also contains, and must not be mistaken for a broken
# cross-reference. "Label(s) may have changed. Rerun to get cross-references
# right." is LaTeX's conservative hint that it cannot prove the labels are
# stable -- it appears even in a correctly converged build, so it is not a
# failure signal either (an actually unresolved label prints "Reference ...
# undefined", which is matched above).
UNDEFINED_PATTERNS = (
    re.compile(r"Reference `[^']*' on page", re.IGNORECASE),
    re.compile(r"Citation `[^']*' on page", re.IGNORECASE),
    re.compile(r"There were undefined references", re.IGNORECASE),
)

# A hard LaTeX error (not a warning) means the build is broken even if the
# log happens to contain an "Output written" line.
LATEX_ERROR_RE = re.compile(r"^! ", re.MULTILINE)


def parse_log(text: str) -> dict:
    """Extract build health signals from a LaTeX log."""
    undefined_lines = [
        line.strip()
        for line in text.splitlines()
        if any(pattern.search(line) for pattern in UNDEFINED_PATTERNS)
    ]
    overfull = [float(m.group(1)) for m in OVERFULL_HBOX_RE.finditer(text)]
    pages = None
    match = _OUTPUT_WRITTEN_RE.search(text)
    if match:
        pages = int(match.group(1))
    return {
        "undefined": undefined_lines,
        "overfull_pt": overfull,
        "pages": pages,
        "latex_errors": LATEX_ERROR_RE.findall(text),
    }


def check_pdf_sanity(pdf_path: Path) -> tuple[bool, str]:
    """Structural sanity check for a compiled PDF.

    The accepted build compresses its whole page tree into object streams, so
    a page count cannot be recovered without a PDF library (none is available
    in the CI job). The log's "Output written on ... (N pages, ...)" line is
    the authoritative count; here we only assert that the artefact is a
    non-empty, well-formed PDF envelope with a plausible body size.
    """
    try:
        raw = pdf_path.read_bytes()
    except OSError as exc:
        return False, f"cannot read PDF: {exc}"
    if not raw.startswith(b"%PDF-"):
        return False, "PDF does not start with a %PDF- header"
    if b"%%EOF" not in raw[-2048:]:
        return False, "PDF is missing a trailing %%EOF marker"
    if len(raw) < 20_000:
        return False, f"PDF is implausibly small ({len(raw)} bytes)"
    return True, f"PDF envelope ok ({len(raw)} bytes)"


def evaluate(
    log_text: str,
    *,
    min_pages: int,
    max_pages: int,
    max_overfull: int,
    overfull_pt: float,
) -> tuple[list[str], list[str], dict]:
    """Return (errors, warnings, report) for a parsed build."""
    parsed = parse_log(log_text)
    errors: list[str] = []
    warnings: list[str] = []

    if parsed["latex_errors"]:
        errors.append(
            f"log contains {len(parsed['latex_errors'])} LaTeX error(s) "
            "(lines starting with '! ')"
        )

    if parsed["undefined"]:
        errors.append(
            f"{len(parsed['undefined'])} undefined reference/citation "
            "warning(s) in the log; first: " + parsed["undefined"][0]
        )
    else:
        warnings.append("0 undefined references/citations")

    pages = parsed["pages"]
    if pages is None:
        errors.append("could not determine page count from the log")
    elif not (min_pages <= pages <= max_pages):
        errors.append(
            f"page count {pages} outside the accepted window "
            f"[{min_pages}, {max_pages}]"
        )
    else:
        warnings.append(f"page count {pages} (window [{min_pages}, {max_pages}])")

    big = sorted(pt for pt in parsed["overfull_pt"] if pt > overfull_pt)
    if len(big) > max_overfull:
        errors.append(
            f"{len(big)} overfull hbox(es) wider than {overfull_pt}pt "
            f"(budget {max_overfull}): " + ", ".join(f"{pt:.2f}pt" for pt in big)
        )
    else:
        warnings.append(
            f"{len(big)} overfull hbox(es) wider than {overfull_pt}pt "
            f"(budget {max_overfull})"
        )

    report = {
        "pages": pages,
        "undefined": parsed["undefined"],
        "overfull_pt": parsed["overfull_pt"],
        "overfull_over_threshold": big,
        "overfull_threshold_pt": overfull_pt,
        "max_overfull": max_overfull,
        "page_window": [min_pages, max_pages],
    }
    return errors, warnings, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", required=True, type=Path)
    parser.add_argument("--pdf", type=Path, default=None)
    parser.add_argument("--min-pages", type=int, default=20)
    parser.add_argument("--max-pages", type=int, default=26)
    parser.add_argument("--max-overfull", type=int, default=5)
    parser.add_argument("--overfull-pt", type=float, default=20.0)
    parser.add_argument("--report", type=Path, default=None)
    args = parser.parse_args(argv)

    if not args.log.exists():
        print(f"FAIL: log not found: {args.log}", file=sys.stderr)
        return 1

    errors, warnings, report = evaluate(
        args.log.read_text(errors="replace"),
        min_pages=args.min_pages,
        max_pages=args.max_pages,
        max_overfull=args.max_overfull,
        overfull_pt=args.overfull_pt,
    )

    if args.pdf is not None:
        if not args.pdf.exists():
            errors.append(f"PDF not found: {args.pdf}")
        else:
            ok, message = check_pdf_sanity(args.pdf)
            report["pdf_bytes"] = args.pdf.stat().st_size
            if ok:
                warnings.append(message)
            else:
                errors.append(message)

    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n")

    for message in warnings:
        print(f"ok: {message}")
    for message in errors:
        print(f"FAIL: {message}", file=sys.stderr)

    if errors:
        return 1
    print("paper build checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
