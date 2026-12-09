#!/usr/bin/env python3
"""Dry-run the three lightning replacement legs' refresh/wiring BEFORE they land.

Read-only, no hosted calls. Two modes:

1. ``--map`` (default): the static dependency map - for each new leg, which
   refresh quantities read that leg's cells, which paper literals they move
   (refresh-derived, so the refresh rewrites them), and which numbers live only
   in prose and therefore need a new approved-wording entry. No bundle needed.

2. ``--leg-root <screen>=<path>``: point a screen leg at a NEW leg's own root
   (the same overlay the refresh itself accepts) and run the real check, then
   print the substitution list the refresh would apply. Use this the moment a
   leg lands; an empty root is refused instead of silently SKIPping the leg.

Usage:
    PYTHONPATH=. python docs/reviewer_response/refresh_leg_dry_run.py --map
    PYTHONPATH=. python docs/reviewer_response/refresh_leg_dry_run.py \\
        --bundle /home/user/OpenBot/Shared/paper_artifacts_383 \\
        --leg-root m2b=/home/user/OpenBot/Shared/p2_code_repair_2026-12-05/lightning_legs/m2b \\
        --leg-root m2a=/home/user/OpenBot/Shared/p2_code_repair_2026-12-05/lightning_legs/m2a
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[2]  # the repository root
sys.path.insert(0, str(ROOT / "docs"))

# Which refresh quantities read which leg, and what moves with it.
#   "refresh"  - the quantity's literal is REGEN-derived: the refresh rewrites
#                the paper's own text from the new leg's cells (substitution
#                list, then one --apply-wording pass).
#   "wording"  - the number lives in prose the refresh has no literal for: a new
#                approved-wording entry must be drafted and approved first.
LEG_MAP: Dict[str, List[Dict[str, str]]] = {
    "p1": [
        {
            "what": "the authoring item counts (14 of 16, 8 of 8 domains, 3 of 4 "
            "rejection items) in the abstract, contribution (4) and the "
            "authoring result paragraph",
            "mechanism": "wording",
            "note": "the refresh has NO P1 quantity; the scorer's report "
            "(p1_score_report_lightning.json) is the source and the "
            "numbers need approved-wording entries",
        },
        {
            "what": "the c07 weather caveat's probe numbers",
            "mechanism": "refresh (c07.weather_probe, PROBE) if the probe is re-run",
            "note": "unchanged unless the weather file or the probe changes",
        },
    ],
    "case_study": [
        {
            "what": "tab:m2b's recovery-epoch cost row and the case study's own "
            "numbers (418.00 / 417.94 / 219.84 USD)",
            "mechanism": "refresh (m2b.cost_rows, m2b.case_study)",
            "note": "derived from the new leg's cells",
        },
        {
            "what": "the case-study narrative's repair-success sentence "
            "(24 of 24, 1.000)",
            "mechanism": "wording (the sentence has no REGEN literal)",
            "note": "drafted in "
            "docs/reviewer_response/lightning_leg_wording_drafts.md",
        },
        {
            "what": "the M2b hostile leg's model literal in the per-leg "
            "model-of-record passage",
            "mechanism": "refresh (m2b.model_identity)",
        },
    ],
    "m2b": [
        {
            "what": "tab:m2b's four cost medians (165.15 / 417.85 / 417.28 / 417.33 "
            "and the reference 183.03), unsafe acceptance 240-312 "
            "(10-13 per step), verified 0, fallback 0/24, repair success "
            "0.5 / 1.000",
            "mechanism": "refresh (m2b.cost_rows, m2b.unsafe_acceptance, "
            "m2b.verified_zero, m2b.overlaps, m2b.reference_cells)",
        },
        {"what": "the case-study numbers", "mechanism": "refresh (m2b.case_study)"},
        {
            "what": "the M2b leg's model literal",
            "mechanism": "refresh (m2b.model_identity)",
        },
        {
            "what": "contribution (3)'s M2b restatement and the conclusion's M2b "
            "restatement",
            "mechanism": "wording",
            "note": "the two hand-written sentences; drafted in "
            "docs/reviewer_response/lightning_leg_wording_drafts.md",
        },
        {
            "what": "the reproducibility section's M2b leg statement",
            "mechanism": "wording",
        },
    ],
    "m2a": [
        {
            "what": "the M2a leg's tables and model literal",
            "mechanism": "refresh (m2a.*, m2a.model_identity)",
            "note": "the 383 bundle already carries the lightning M2a leg; the "
            "overlay exists for the case where the leg is re-run again",
        },
    ],
}

# Every place the paper still names laguna for a leg this programme replaces.
FLIP_LIST = [
    (
        "arxiv_submission/arxiv_main.tex",
        "L488",
        "the P1 authoring batch envelope's model literal "
        "\\texttt{poolside/laguna-xs-2.1}",
        "wording (the sentence's model id) - the P1 numbers move with it",
    ),
    (
        "arxiv_submission/arxiv_main.tex",
        "L1025",
        "the M2b hostile-proposer leg's model literal "
        "\\texttt{poolside/laguna-xs-2.1}",
        "refresh (m2b.model_identity) once the new leg lands",
    ),
    (
        "arxiv_submission/arxiv_main.tex",
        "L1158",
        "the per-leg model-of-record passage's M2b clause",
        "refresh (m2b.model_identity)",
    ),
    (
        "arxiv_submission/arxiv_main.tex",
        "L1238",
        "the LLM-proposer scope statement's M2b model literal",
        "wording",
    ),
    (
        "arxiv_submission/arxiv_main.tex",
        "L1328-1329",
        "the recovery-pilot case study's model literal",
        "wording (one clause in the case-study paragraph)",
    ),
    (
        "arxiv_submission/arxiv_main.tex",
        "the compressed code-repair comparator "
        "sentence (kept by PR #111's pre-registration)",
        "\\texttt{poolside/laguna-xs-2.1} kept 6 of 9",
        "KEPT - do not flip; the merged pre-registration publishes that arm "
        "beside the lightning arm",
    ),
]


def print_map() -> int:
    for leg in ("p1", "case_study", "m2b", "m2a"):
        print(f"== {leg}")
        for row in LEG_MAP[leg]:
            print(f"   [{row['mechanism']}] {row['what']}")
            if row.get("note"):
                print(f"       note: {row['note']}")
        print()
    print("== places that still name laguna and must flip (or stay, by design)")
    for path, line, literal, mech in FLIP_LIST:
        print(f"   {path} {line}: {literal}\n       -> {mech}")
    return 0


def run_check(bundle: Path, leg_roots: Dict[str, str], revision: str) -> int:
    import refresh_paper_numbers as rp

    argv = [
        "--bundle",
        str(bundle),
        "--revision",
        revision,
        "--out",
        "/tmp/opencode/leg_dry_run_out",
    ]
    for kv in leg_roots:
        argv += ["--leg-root", kv]
    old = sys.argv
    sys.argv = ["refresh_paper_numbers.py"] + argv
    try:
        code = rp.main()
    finally:
        sys.argv = old
    if code != 0:
        return code
    report = json.loads(
        Path(
            "/tmp/opencode/leg_dry_run_out/paper_numbers_%s.json" % bundle.name
        ).read_text()
    )
    moves = []
    for q in report["quantities"]:
        if q["disposition"] in ("REGEN", "STEP", "PROBE") and not q["ok"]:
            moves.append(q)
    print(f"\nlegs checked: {sorted(leg_roots) or 'none (bundle of record)'}")
    print(
        f"REGEN/STEP/PROBE quantities whose literals no longer match: " f"{len(moves)}"
    )
    for q in moves[:20]:
        print(
            f"   {q['key']}: "
            + "; ".join(" ".join(m.split())[:90] for m in q["literals_missing"][:2])
        )
    print("prose numbers that need approved-wording entries (not literal-checked):")
    for leg in ("p1", "case_study", "m2b"):
        for row in LEG_MAP[leg]:
            if row["mechanism"].startswith("wording"):
                print(f"   [{leg}] {row['what']}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--map", action="store_true", help="print the dependency map")
    ap.add_argument("--bundle", type=Path, default=None)
    ap.add_argument("--leg-root", action="append", default=[])
    ap.add_argument("--revision", default="WORKTREE")
    args = ap.parse_args()
    if args.bundle is not None:
        return run_check(args.bundle, args.leg_root, args.revision)
    return print_map()


if __name__ == "__main__":
    sys.exit(main())
