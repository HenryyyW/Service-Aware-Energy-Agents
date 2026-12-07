#!/usr/bin/env python3
"""Check the paper's reading of the recorded ``repair_success_rate`` field.

The M2b main text says that the detection epoch's recorded 0.5
``repair success`` field "is not a repair rate but the share of repair
iterations that did not take the replacement --- 2 per step, the re-prompt
and the replacement".  That is a claim about what the field *is*, so it is
checked here against the leg's own cells:

* every verified cell's recorded rate must equal
  ``(repair_iterations - llm_fallback_steps) / repair_iterations``
  (the controller's own definition, so "share of the iterations that did
  not take the replacement" is what the number is);
* the detection epoch's verified cells must count two repair iterations per
  step and one replacement per step, so the field is not a rate over steps;
* the paper must carry the derived rate and the derived iterations per step.

    python3 docs/reviewer_response/check_m2b_repair_accounting.py \\
        --bundle /home/user/OpenBot/Shared/paper_artifacts_384

Exit status 0 means the paper's reading holds; 1 means it does not.
"""

from __future__ import annotations

import argparse
import importlib.util
import re
import sys
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[2]
TEX = ROOT / "arxiv_submission" / "arxiv_main.tex"

_spec = importlib.util.spec_from_file_location(
    "refresh_paper_numbers", ROOT / "docs" / "refresh_paper_numbers.py"
)
refresh = importlib.util.module_from_spec(_spec)
sys.modules["refresh_paper_numbers"] = refresh
_spec.loader.exec_module(refresh)


def verified_cells(bundle: Path, leg_root: str = "") -> List[Dict[str, object]]:
    """The M2b leg's verified-arm cells, from the bundle or a live leg root."""
    overlays = refresh.leg_root_overlays({"m2b": leg_root} if leg_root else {})
    b = refresh.Bundle(bundle, overlays)
    out = []
    for cdir, man, _res in b.screen_cells("m2b", "*_llm_agent_verified_*"):
        agent = man.get("agent") or {}
        out.append(
            {
                "name": cdir.name,
                "epoch": (
                    "detection" if cdir.name.startswith("detection") else "recovery"
                ),
                "iterations": int(agent.get("repair_iterations") or 0),
                "fallback": int(agent.get("llm_fallback_steps") or 0),
                "steps": int(agent.get("total_steps") or 0),
                "rate": agent.get("repair_success_rate"),
            }
        )
    return out


def derived(cells: List[Dict[str, object]]) -> Dict[str, object]:
    """The rates and the iteration counts the paper must state."""
    det = [c for c in cells if c["epoch"] == "detection"]
    rec = [c for c in cells if c["epoch"] == "recovery"]
    out: Dict[str, object] = {}
    for name, group in (("detection", det), ("recovery", rec)):
        rates = sorted({round(float(c["rate"]), 3) for c in group})
        ratios = sorted({c["iterations"] / max(1, c["steps"]) for c in group})
        out[f"{name}_rates"] = rates
        out[f"{name}_iterations_per_step"] = (
            f"{ratios[0]:.0f}"
            if len(ratios) == 1
            else (f"{min(ratios):.0f}--{max(ratios):.0f}" if ratios else "")
        )
        out[f"{name}_fallback_per_step"] = sorted(
            {c["fallback"] / max(1, c["steps"]) for c in group}
        )
    return out


def check(tex: str, bundle: Path, leg_root: str = "") -> List[str]:
    """The problems found (empty list = the paper's reading holds)."""
    problems: List[str] = []
    cells = verified_cells(bundle, leg_root)
    if not cells:
        return ["the bundle's M2b leg has no verified-arm cells"]

    # 1. the field is what the paper says it is
    for c in cells:
        if c["iterations"] == 0:
            problems.append(f"{c['name']}: no repair iterations recorded")
            continue
        expected = (c["iterations"] - c["fallback"]) / c["iterations"]
        if abs(expected - float(c["rate"])) > 1e-9:
            problems.append(
                f"{c['name']}: repair_success_rate {c['rate']} is not "
                f"(iterations - fallback) / iterations = {expected:.6f}"
            )

    d = derived(cells)
    det_rate = d["detection_rates"][0] if d["detection_rates"] else None
    det_ratio = d["detection_iterations_per_step"]
    det_fb = d["detection_fallback_per_step"]

    # 2. the detection epoch counts iterations, not steps
    if det_ratio != "2":
        problems.append(
            f"the detection epoch counts {det_ratio!r} repair iterations per step, "
            "not the two the paper states"
        )
    if det_fb and det_fb != [1.0]:
        problems.append(
            f"the detection epoch's replacements per step are {det_fb}, not 1"
        )

    # 3. the paper carries the derived rate and the derived iteration count
    normalized = refresh.norm(tex)
    if det_rate is not None:
        want = (
            f"the recorded {det_rate} ``repair success'' field is not a repair "
            "rate but the share of repair iterations that did not take the "
            f"replacement --- {det_ratio} per step, the re-prompt and the "
            "replacement"
        )
        if want not in normalized:
            problems.append(
                "the paper does not carry the derived reading of the recorded "
                f"repair-success field (expected: {want!r})"
            )
        if re.search(r"repair success'' field is that replacement rate", normalized):
            problems.append(
                "the paper still calls the recorded field 'that replacement rate', "
                "which the cell accounting contradicts"
            )
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True, type=Path)
    ap.add_argument(
        "--leg-root",
        default="",
        help="the live M2b leg root, if the leg is still running",
    )
    ap.add_argument("--tex", type=Path, default=TEX)
    args = ap.parse_args()
    bundle = args.bundle.resolve()
    if not bundle.is_dir():
        print(f"[repair-accounting] bundle not found: {bundle}", file=sys.stderr)
        return 2
    tex = args.tex.read_text()
    problems = check(tex, bundle, args.leg_root)
    if problems:
        print("[repair-accounting] FAIL:", file=sys.stderr)
        for p in problems:
            print(f"  {p}", file=sys.stderr)
        return 1
    cells = verified_cells(bundle, args.leg_root)
    d = derived(cells)
    print(
        f"[repair-accounting] OK: {len(cells)} verified cell(s); the recorded "
        f"field is (iterations - fallback) / iterations in every cell; the "
        f"detection epoch counts {d['detection_iterations_per_step']} repair "
        f"iterations per step and its recorded rate is "
        f"{d['detection_rates'][0]}; the recovery epoch's is "
        f"{d['recovery_rates'][0] if d['recovery_rates'] else 'n/a'}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
