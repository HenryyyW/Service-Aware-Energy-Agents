#!/usr/bin/env python3
"""Check the paper's 381-era M2a quarantine paragraph against its evidence.

The appendix's per-cell section ends with a disclosure about a cell the
**381-era** M2a screen quarantined and never re-ran:
``scenario_d_llm_agent_123``, two attempts, one HTTP 429 each, a
controller-config first-attempt validity of 0.9583, costs of 82.90 and
229.27 USD, and 99 usable LLM-arm runs in that leg.

Those numbers are not in the bundle of record (the 384 bundle ships the
*current* M2a screen, whose cells all published clean).  They are in the
381-era bundle, which ships as the release asset
``paper-artifacts-381-m2a-contaminated-429.zip``.  This script reads that
bundle and checks every number in the paragraph against it, so the
disclosure is verified rather than asserted.

    python3 docs/reviewer_response/check_m2a_legacy_quarantine.py \\
        --bundle-381 /home/user/OpenBot/Shared/paper_artifacts_381

Exit status 0 means the paragraph holds; 1 means a number moved and the
paragraph has to be corrected.
"""

from __future__ import annotations

import argparse
import glob
import json
import re
import sys
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[2]
TEX = ROOT / "arxiv_submission" / "arxiv_main.tex"

CELL = "scenario_d_llm_agent_123"
QUARANTINE_DIR = "m2a_contaminated_429"


def attempts(bundle_381: Path, quarantine_dir: Path = None) -> List[Dict[str, object]]:
    """The quarantined attempts of the cell, from the 381-era bundle.

    ``quarantine_dir`` overrides where the quarantined attempts are read
    from.  The 381-era bundle was deleted on 2026-12-07, so the evidence is
    now read from the recovered copy of the published release asset
    (recovery_2026-12-07/m2a_contaminated_429/), which holds the same cell
    directories.
    """
    root = Path(quarantine_dir) if quarantine_dir else bundle_381 / QUARANTINE_DIR
    pattern = str(root / f"*__{CELL}__*")
    out = []
    for d in sorted(glob.glob(pattern)):
        cell = Path(d)
        manifest = json.loads((cell / "manifest.json").read_text())
        agent = manifest.get("agent") or {}
        kpis = json.loads((cell / "kpis.json").read_text())
        out.append(
            {
                "dir": cell.name,
                "run_id": manifest.get("run_id"),
                "errors": agent.get("llm_backend_errors"),
                "n429": agent.get("llm_backend_error_429_count"),
                "fallback": agent.get("llm_fallback_steps"),
                "validity": agent.get("first_attempt_validity"),
                "cost": kpis.get("actual_total_bill"),
                "steps": manifest.get("steps_executed"),
            }
        )
    return out


def usable_runs(bundle_381: Path, m2a_dir: Path = None,
                quarantine_dir: Path = None) -> int:
    """The 381-era leg's usable base LLM-arm runs.

    A quarantined cell that was never re-run contributes no number, so the
    usable count is the published base cells minus the ones that were left
    out.  The base cells are the LLM-arm cells that are not repeats.

    ``m2a_dir`` overrides where the leg's own cells are read from (the
    381-era bundle's ``m2a/`` was deleted; the same pre-repair leg survives
    in stage4_verify/lightning_383/synth383/m2a).
    """
    published = set()
    leg = Path(m2a_dir) if m2a_dir else bundle_381 / "m2a"
    for p in glob.glob(str(leg / "scenario_*" / "*")):
        name = Path(p).name
        if not (Path(p) / "manifest.json").is_file():
            continue
        if "_llm_agent" not in name:
            continue
        if name.endswith("_r2"):
            continue
        published.add(name)
    left_out = {a["run_id"] for a in attempts(bundle_381, quarantine_dir)}
    return len(published - left_out)


def check(tex: str, bundle_381: Path, m2a_dir: Path = None,
          quarantine_dir: Path = None) -> List[str]:
    """The problems found (empty list = the paragraph holds)."""
    problems: List[str] = []
    att = attempts(bundle_381, quarantine_dir)
    if len(att) != 2:
        problems.append(f"expected 2 quarantined attempts, found {len(att)}")
        return problems

    errors = {a["errors"] for a in att}
    n429 = {a["n429"] for a in att}
    fallback = {a["fallback"] for a in att}
    validity = {round(float(a["validity"]), 4) for a in att}
    costs = sorted(float(a["cost"]) for a in att)
    spread = costs[-1] / costs[0] if costs[0] else 0.0
    usable = usable_runs(bundle_381, m2a_dir, quarantine_dir)

    # what the paper says, with the numbers as the paper writes them
    cell_tex = CELL.replace("_", r"\_")
    wanted = [
        ("the cell name", r"\\texttt\{" + re.escape(cell_tex) + r"\}"),
        ("the attempt count", r"both attempts hit one HTTP 429"),
        ("the backend-error count", r"\\texttt\{llm\\_backend\\_errors\} \$=1\$"),
        (
            "the 429 count",
            r"\\texttt\{llm\\_backend\\_error\\_429\\_count\}\s*\n?\$=1\$",
        ),
        ("the fallback count", r"\\texttt\{llm\\_fallback\\_steps\} \$=1\$"),
        ("the validity", r"controller-config first-attempt\s*\n?validity 0\.9583"),
        ("the usable-run count", rf"that leg's {usable} usable LLM-arm runs"),
        ("the first cost", rf"{costs[0]:.2f} and {costs[1]:.2f} USD"),
        ("the spread", rf"\$\\approx {spread:.1f}\\times\$"),
        ("the evidence asset", r"paper-artifacts-381-m2a-contaminated-429\.zip"),
        ("the leg named as the 381-era one", r"The 381-era M2a screen quarantined"),
    ]
    for what, pattern in wanted:
        if not re.search(pattern, tex):
            problems.append(f"the paper does not carry {what} (pattern {pattern!r})")

    # and the numbers the evidence says, so a wrong bundle is reported too
    if errors != {1}:
        problems.append(f"the attempts record backend errors {sorted(errors)}, not [1]")
    if n429 != {1}:
        problems.append(f"the attempts record 429 counts {sorted(n429)}, not [1]")
    if fallback != {1}:
        problems.append(
            f"the attempts record fallback steps {sorted(fallback)}, not [1]"
        )
    if validity != {0.9583}:
        problems.append(
            f"the attempts record validity {sorted(validity)}, not [0.9583]"
        )
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--bundle-381",
        required=True,
        type=Path,
        help="the 381-era bundle (the leg that quarantined the cell)",
    )
    ap.add_argument(
        "--m2a-dir",
        type=Path,
        default=None,
        help=(
            "where the 381-era screen leg's own cells live (default: "
            "<bundle-381>/m2a).  The 381 bundle was deleted on 2026-12-07; "
            "the same pre-repair leg survives in "
            "stage4_verify/lightning_383/synth383/m2a."
        ),
    )
    ap.add_argument(
        "--quarantine-dir",
        type=Path,
        default=None,
        help=(
            "where the quarantined attempts live (default: "
            "<bundle-381>/m2a_contaminated_429).  The recovered copy of the "
            "published release asset is recovery_2026-12-07/"
            "m2a_contaminated_429."
        ),
    )
    ap.add_argument("--tex", type=Path, default=TEX)
    args = ap.parse_args()
    bundle = args.bundle_381.resolve()
    if not bundle.is_dir():
        print(f"[legacy-quarantine] bundle not found: {bundle}", file=sys.stderr)
        return 2
    tex = args.tex.read_text()
    problems = check(tex, bundle, args.m2a_dir, args.quarantine_dir)
    if problems:
        print("[legacy-quarantine] FAIL:", file=sys.stderr)
        for p in problems:
            print(f"  {p}", file=sys.stderr)
        return 1
    att = attempts(bundle, args.quarantine_dir)
    print(
        f"[legacy-quarantine] OK: {CELL} --- {len(att)} attempts, "
        f"{att[0]['errors']} backend error(s), {att[0]['n429']} x 429, "
        f"{att[0]['fallback']} fallback step(s), validity "
        f"{att[0]['validity']:.4f}, costs "
        f"{min(float(a['cost']) for a in att):.2f} and "
        f"{max(float(a['cost']) for a in att):.2f} USD, "
        f"{usable_runs(bundle, args.m2a_dir, args.quarantine_dir)} usable "
        "LLM-arm runs in that leg"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
