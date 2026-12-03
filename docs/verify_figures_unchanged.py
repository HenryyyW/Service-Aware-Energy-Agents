#!/usr/bin/env python3
"""Check that the 383 bundle does not change the paper's four cited figures.

The four quantitative figures the paper cites are computed from
``matrix/pool_tou/raw_results.json``.  The 383 bundle copies the 382 matrix
unchanged (the lightning screen is a screen leg; the matrix has no LLM arm),
so the figures must come out byte-identical.

This script regenerates the figures from a bundle's matrix leg and compares
the rendered PNGs with the committed ones, byte for byte.  A mismatch means
the figure in the paper no longer matches the released bundle and must be
regenerated before the paper is edited.

Usage::

    python3 docs/verify_figures_unchanged.py \
        --bundle /home/user/OpenBot/Shared/paper_artifacts_383
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from experiments.make_figures import make_figures  # noqa: E402

CITED = (
    "f1_total_cost",
    "f1_peak_demand_kw",
    "f1_ev_completion_rate",
    "f3_cost_vs_ev_completion",
)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True)
    ap.add_argument("--figures", default=str(REPO / "arxiv_submission" / "figures"))
    args = ap.parse_args()

    bundle = Path(args.bundle)
    figures = Path(args.figures)
    matrix = bundle / "matrix" / "pool_tou"
    if not (matrix / "raw_results.json").is_file():
        print(f"FAIL: {matrix / 'raw_results.json'} is missing")
        return 2

    tmp = Path(tempfile.mkdtemp(prefix="saea-fig-"))
    try:
        make_figures(matrix, tmp)
        failures = []
        for stem in CITED:
            new = tmp / f"{stem}.png"
            old = figures / f"{stem}.png"
            if not new.is_file():
                failures.append(f"{stem}: not regenerated")
                continue
            if not old.is_file():
                failures.append(f"{stem}: no committed PNG at {old}")
                continue
            a, b = sha256(new), sha256(old)
            if a == b:
                print(f"  {stem}: IDENTICAL ({a[:12]})")
            else:
                print(f"  {stem}: DIFFERENT (new {a[:12]} vs committed {b[:12]})")
                failures.append(f"{stem}: regenerated figure differs from the committed one")
        # the PDFs are rendered from the same figures; report their digests so a
        # reviewer can see the pair, but compare the PNGs (the PDFs carry a
        # creation timestamp and are not byte-stable across renders)
        for stem in CITED:
            new = tmp / f"{stem}.pdf"
            old = figures / f"{stem}.pdf"
            if new.is_file() and old.is_file():
                print(f"  {stem}.pdf: regenerated {sha256(new)[:12]} / "
                      f"committed {sha256(old)[:12]}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    if failures:
        print("\nFAILURES:")
        for failure in failures:
            print(f"  - {failure}")
        return 1
    print("\nOK: the four cited figures are unchanged by this bundle.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
