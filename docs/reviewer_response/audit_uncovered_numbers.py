"""Which of the paper's numeric literals does NO quantity claim?

The refresh tool checks each quantity's derived literals against the paper.
A number in the paper that no quantity's literal contains is a number that
nothing verifies -- it could be stale and the gate would still be green.

This builds the quantity list from the bundle and asks, for every number in
the paper, whether any quantity's literal contains it.

    python3 docs/reviewer_response/audit_uncovered_numbers.py \\
        --bundle /home/user/OpenBot/Shared/paper_artifacts_383
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEX = ROOT / "arxiv_submission" / "arxiv_main.tex"

_spec = importlib.util.spec_from_file_location(
    "refresh_paper_numbers", ROOT / "docs" / "refresh_paper_numbers.py"
)
refresh = importlib.util.module_from_spec(_spec)
sys.modules["refresh_paper_numbers"] = refresh
_spec.loader.exec_module(refresh)

# a number: a decimal, or a decimal with a +/- sign, or an integer in a
# numeric context.  The audit only asks about DECIMALS -- integers are mostly
# counts (n=10, 250 cells, 168 steps) that the quantities carry inside
# their literals as bare integers.
NUM = re.compile(r"(?<![\w.])(\d{1,4}\.\d{1,4})(?![\w.])")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True, type=Path)
    ap.add_argument("--tex", type=Path, default=TEX)
    args = ap.parse_args()
    bundle = args.bundle.resolve()
    if not bundle.is_dir():
        print(f"[audit] bundle not found: {bundle}", file=sys.stderr)
        return 2

    # the probe-backed quantities live behind module globals, exactly as the
    # refresh tool's own main() sets them; without them the audit would report
    # the probe numbers as uncovered.
    probe = ROOT / "docs" / "reviewer_response" / "determinism_probe_result.json"
    if probe.is_file():
        refresh.probe_values = json.loads(probe.read_text())
    weather = ROOT / "docs" / "reviewer_response" / "weather_probe_result.json"
    if weather.is_file():
        refresh.weather_probe_values = json.loads(weather.read_text())
    p1 = ROOT / "docs" / "reviewer_response" / "p1_authoring_score_lightning.json"
    if p1.is_file():
        refresh.p1_report_values = json.loads(p1.read_text())
    qs = refresh.build_quantities(refresh.Bundle(bundle))
    qs += refresh.check_external({})
    # the literal set the gate actually looks for, normalized the same way
    covered_text = " ".join(refresh.norm(lit) for q in qs for lit in q.literals)
    covered_nums = set(NUM.findall(covered_text))

    lines = args.tex.read_text().splitlines()
    uncovered = {}
    for i, line in enumerate(lines, 1):
        if line.lstrip().startswith("%"):
            continue
        for n in NUM.findall(line):
            if n in covered_nums:
                continue
            uncovered.setdefault(n, []).append(i)

    print(f"{len(qs)} quantities, {len(covered_nums)} distinct decimal(s) they claim")
    print(f"{len(uncovered)} distinct decimal(s) in the paper are claimed by NO quantity:")
    for n in sorted(uncovered, key=lambda x: (len(x), x)):
        where = ", ".join(str(i) for i in uncovered[n][:8])
        more = "" if len(uncovered[n]) <= 8 else f" (+{len(uncovered[n]) - 8} more)"
        print(f"  {n:>10}  lines {where}{more}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
