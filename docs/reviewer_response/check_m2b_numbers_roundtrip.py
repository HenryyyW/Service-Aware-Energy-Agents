#!/usr/bin/env python3
"""Round-trip check for the M2b numbers in the paper text.

The leg of record can change (a re-run on a different model, a repaired time
base, a new bundle), and then every number the paper states about the M2b
study has to move with it.  The numbers are never typed by hand: the refresh
tool derives them from the bundle's own cells and checks the paper's literals
against them.

This script proves that the mechanical path is complete.  It

1. takes the paper's tex,
2. corrupts every number of every ``m2b.*`` literal (each literal's shape is
   found in the tex and its digits are replaced by a sentinel),
3. runs ``apply_m2b_numbers.py`` against the bundle, which must restore every
   literal from the bundle's own numbers, and
4. requires the restored file to be byte-identical to the original.

A literal that is not covered by the applier, or a scope that reaches the
wrong sentence, shows up here as a diff -- the check fails before a stale
number can reach the paper.

    python3 docs/reviewer_response/check_m2b_numbers_roundtrip.py \\
        --bundle /home/user/OpenBot/Shared/paper_artifacts_383
"""

from __future__ import annotations

import argparse
import importlib.util
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List

ROOT = Path(__file__).resolve().parents[2]
REFRESH = ROOT / "docs" / "refresh_paper_numbers.py"
APPLIER = ROOT / "docs" / "reviewer_response" / "apply_m2b_numbers.py"
TEX = ROOT / "arxiv_submission" / "arxiv_main.tex"

_spec = importlib.util.spec_from_file_location("refresh_paper_numbers", REFRESH)
refresh = importlib.util.module_from_spec(_spec)
sys.modules["refresh_paper_numbers"] = refresh
_spec.loader.exec_module(refresh)

_applier_spec = importlib.util.spec_from_file_location(
    "apply_m2b_numbers", ROOT / "docs" / "reviewer_response" / "apply_m2b_numbers.py"
)
applier = importlib.util.module_from_spec(_applier_spec)
sys.modules["apply_m2b_numbers"] = applier
_applier_spec.loader.exec_module(applier)

NUMBER = applier.NUMBER
shape_pattern = applier.shape_pattern

SENTINEL = "777.777"


def corrupt(tex: str, bundle) -> tuple:
    """Replace every number of every m2b literal with the sentinel."""
    b = refresh.Bundle(bundle, refresh.leg_root_overlays({}))
    quantities = [q for q in refresh.build_quantities(b) if q.key.startswith("m2b.")]
    out = tex
    touched = 0
    missed: List[str] = []
    for q in quantities:
        for literal in q.literals:
            # the scope is recomputed from the current text: a corruption
            # changes the text's length, so offsets taken before it would
            # point at the wrong place.
            ranges = []
            lines = out.split("\n")
            offsets = []
            pos = 0
            for line in lines:
                offsets.append((pos, pos + len(line)))
                pos += len(line) + 1
            if q.line_re:
                scope = [i for i, ln in enumerate(lines) if re.search(q.line_re, ln)]
            else:
                scope = list(range(len(lines)))
            radius = getattr(q, "window", 18)
            window = set()
            for i in scope:
                for j in range(max(0, i - radius), min(len(lines), i + radius + 1)):
                    window.add(j)
            for j in sorted(window):
                start, end = offsets[j]
                ranges.append((start, end))
            # The literal is matched the way the applier matches it: the
            # normalized text (LaTeX's zero-width ``\allowbreak`` stripped),
            # with every match mapped back to the ORIGINAL text.  The paper
            # breaks the long model literal across lines with that hint, so a
            # raw-text match would miss it and report a false failure.
            pattern = shape_pattern(refresh.norm(literal))
            normalized, index = refresh.norm_map(out)
            spans = []
            for match in pattern.finditer(normalized):
                if not match.end():
                    continue
                start = index[match.start()]
                end = index[match.end() - 1] + 1
                if not any(s <= start < e for s, e in ranges):
                    continue
                spans.append((start, end))
            if not spans:
                missed.append(f"{q.key}: {literal}")
                continue
            touched += len(spans)
            pieces = []
            last = 0
            for start, end in spans:
                matched = out[start:end]
                corrupted = NUMBER.sub(SENTINEL, matched)
                pieces.append(out[last:start])
                pieces.append(corrupted)
                last = end
            pieces.append(out[last:])
            out = "".join(pieces)
    return out, touched, missed


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True, type=Path)
    ap.add_argument(
        "--keep",
        type=Path,
        default=None,
        help="write the corrupted copy here (for inspection)",
    )
    args = ap.parse_args()
    bundle = args.bundle.resolve()
    if not bundle.is_dir():
        print(f"bundle not found: {bundle}", file=sys.stderr)
        return 2

    original = TEX.read_text()
    corrupted, touched, missed = corrupt(original, bundle)
    if touched == 0:
        print(
            "[roundtrip] nothing was corrupted -- the literals are not in the tex",
            file=sys.stderr,
        )
        return 2
    if missed:
        print(
            f"[roundtrip] {len(missed)} literal(s) not found in their scope:",
            file=sys.stderr,
        )
        for m in missed:
            print(f"  {m}", file=sys.stderr)
        return 2
    if corrupted == original:
        print("[roundtrip] the corruption did not change the tex", file=sys.stderr)
        return 2

    with tempfile.TemporaryDirectory(prefix="m2b-roundtrip-") as tmp:
        work = Path(tmp) / "arxiv_main.tex"
        work.write_text(corrupted)
        if args.keep:
            args.keep.write_text(corrupted)
        proc = subprocess.run(
            [
                sys.executable,
                str(APPLIER),
                "--bundle",
                str(bundle),
                "--tex",
                str(work),
                "--apply",
            ],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            print(proc.stdout)
            print(proc.stderr, file=sys.stderr)
            return 2
        restored = work.read_text()

    if restored != original:
        print(
            "[roundtrip] FAIL: the restored tex differs from the original",
            file=sys.stderr,
        )
        import difflib

        diff = difflib.unified_diff(
            original.split("\n"),
            restored.split("\n"),
            "original",
            "restored",
            lineterm="",
            n=1,
        )
        for line in list(diff)[:60]:
            print(line, file=sys.stderr)
        return 1
    print(
        f"[roundtrip] OK: {touched} corrupted number(s) restored byte-identically "
        f"from {bundle.name}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
