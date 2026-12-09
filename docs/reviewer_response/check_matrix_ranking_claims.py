#!/usr/bin/env python3
"""Check the paper's cost-ranking claims against the bundle's matrix legs.

Three prose claims in Section 4 are rankings, not statistics, so the refresh
tool (which checks numbers) cannot decide them.  All three were wrong at
some point and are checked here:

1. "The RL arm is the most expensive controller in every scenario" --- the
   pool-TOU leg's scenario B is priced by \\_agent{multi\\_agent} (median
   456.76 USD) above \\_agent{rl} (406.24 USD), so RL is the most expensive
   in A/C/D/E and second-most expensive in B.
2. "the B 4th/5th pair is multi-agent then rl, overlapping by $1.11$ USD"
   --- on the LMP leg the 4th/5th pair (multi-agent, rl) is disjoint; the
   $1.11 USD overlap belongs to the 3rd/4th pair (rule-based, multi-agent).
3. "paired $+82.72 \\pm 2.95$, $+10.77 \\pm 8.02$, $+82.88 \\pm 3.68$,
   $+82.83 \\pm 2.81$ USD for centralized in A/B/C/E on the LMP leg" --- those
   four paired deltas are \\_agent{multi\\_agent}'s, not
   \\_agent{centralized}'s.

    python3 docs/reviewer_response/check_matrix_ranking_claims.py \\
        --bundle /home/user/OpenBot/Shared/paper_artifacts_384

Exit status 0 means the paper's rankings match the bundle; 1 means they do
not.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import sys
from pathlib import Path
from typing import Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[2]
TEX = ROOT / "arxiv_submission" / "arxiv_main.tex"

LEGS = ("pool_tou", "lmp", "p2p")
SCENARIOS = ("a", "b", "c", "d", "e")
CONTROLLERS = ("rule_based", "centralized", "mpc", "multi_agent", "rl")
T_CRIT_9 = 2.262157  # Student-t, 9 degrees of freedom (n = 10 seeds)


def norm(text: str) -> str:
    """Collapse whitespace so a wrapped sentence matches one literal."""
    return re.sub(r"\s+", " ", text).strip()


def leg_rows(bundle: Path, leg: str) -> List[dict]:
    path = bundle / "matrix" / leg / "raw_results.json"
    if not path.is_file():
        return []
    return json.loads(path.read_text())


def per_arm(bundle: Path, leg: str) -> Dict[str, Dict[str, Dict[str, float]]]:
    """{scenario: {controller: {median, min, max, mean}}}."""
    out: Dict[str, Dict[str, Dict[str, float]]] = {}
    for row in leg_rows(bundle, leg):
        sc = str(row.get("scenario") or "")
        ctrl = str(row.get("controller") or "")
        if ctrl not in CONTROLLERS:
            continue
        out.setdefault(sc, {}).setdefault(ctrl, {})[str(row.get("seed"))] = float(
            row.get("total_cost") or 0.0
        )
    summary: Dict[str, Dict[str, Dict[str, float]]] = {}
    for sc, by_ctrl in out.items():
        summary[sc] = {}
        for ctrl, by_seed in by_ctrl.items():
            costs = list(by_seed.values())
            summary[sc][ctrl] = {
                "median": statistics.median(costs),
                "min": min(costs),
                "max": max(costs),
                "mean": statistics.mean(costs),
                "n": len(costs),
            }
    return summary


def paired_deltas(bundle: Path, leg: str, ctrl: str) -> Dict[str, Tuple[float, float]]:
    """{scenario: (mean delta vs rule_based, 95% CI half-width)}."""
    rows = leg_rows(bundle, leg)
    by: Dict[str, Dict[str, Dict[str, float]]] = {}
    for row in rows:
        sc = str(row.get("scenario") or "")
        c = str(row.get("controller") or "")
        if c not in (ctrl, "rule_based"):
            continue
        by.setdefault(sc, {}).setdefault(c, {})[str(row.get("seed"))] = float(
            row.get("total_cost") or 0.0
        )
    out: Dict[str, Tuple[float, float]] = {}
    for sc, by_ctrl in by.items():
        rb = by_ctrl.get("rule_based", {})
        other = by_ctrl.get(ctrl, {})
        deltas = [other[s] - rb[s] for s in other if s in rb]
        if len(deltas) < 2:
            continue
        sd = statistics.stdev(deltas)
        half = T_CRIT_9 * sd / math.sqrt(len(deltas))
        out[sc] = (statistics.mean(deltas), half)
    return out


def ranking(arms: Dict[str, Dict[str, float]]) -> List[str]:
    """The controllers ordered by median cost, cheapest first."""
    return [c for c, _ in sorted(arms.items(), key=lambda kv: kv[1]["median"])]


def interval_overlap(a: Dict[str, float], b: Dict[str, float]) -> float:
    """The overlap of two [min, max] cost intervals (negative = disjoint)."""
    return min(a["max"], b["max"]) - max(a["min"], b["min"])


def ev_completion(bundle: Path, leg: str, scenario: str, controller: str) -> float:
    """The arm's mean EV completion rate over the leg's seeds."""
    values = [
        float(row.get("ev_completion_rate") or 0.0)
        for row in leg_rows(bundle, leg)
        if str(row.get("scenario")) == f"scenario_{scenario}"
        and str(row.get("controller")) == controller
    ]
    if not values:
        return 0.0
    return statistics.mean(values)


def derived(bundle: Path) -> Dict[str, object]:
    """Everything the three claims are decided by."""
    tou = per_arm(bundle, "pool_tou")
    lmp = per_arm(bundle, "lmp")
    rl_medians = {sc: tou[f"scenario_{sc}"]["rl"]["median"] for sc in SCENARIOS}
    tou_order = {sc: ranking(tou[f"scenario_{sc}"]) for sc in SCENARIOS}
    lmp_order = {sc: ranking(lmp[f"scenario_{sc}"]) for sc in SCENARIOS}
    b_lmp = lmp["scenario_b"]
    adjacent = []
    for i in range(len(lmp_order["b"]) - 1):
        c1, c2 = lmp_order["b"][i], lmp_order["b"][i + 1]
        adjacent.append((i + 1, c1, c2, interval_overlap(b_lmp[c1], b_lmp[c2])))
    overlapping = [a for a in adjacent if a[3] > 0]
    deltas = {
        ctrl: paired_deltas(bundle, "lmp", ctrl)
        for ctrl in ("centralized", "multi_agent")
    }
    # the pool-TOU service trade-off paragraph (Section 4)
    tou_b = tou["scenario_b"]
    tou_overlap_b = interval_overlap(tou_b["mpc"], tou_b["centralized"])
    return {
        "tou": tou,
        "lmp": lmp,
        "rl_medians": rl_medians,
        "tou_order": tou_order,
        "lmp_order": lmp_order,
        "lmp_b_adjacent": adjacent,
        "lmp_b_overlapping": overlapping,
        "lmp_deltas": deltas,
        "tou_b_overlap": tou_overlap_b,
        "tou_b_order": tou_order["b"],
        "ev_multi": {
            sc: ev_completion(bundle, "pool_tou", sc, "multi_agent")
            for sc in ("a", "b", "c")
        },
        "ev_mpc": {
            sc: ev_completion(bundle, "pool_tou", sc, "mpc") for sc in ("a", "b", "c")
        },
    }


def fmt(value: float, digits: int = 2) -> str:
    return f"{value:.{digits}f}"


def check(tex: str, bundle: Path) -> List[str]:
    """The problems found (empty list = the paper's claims hold)."""
    problems: List[str] = []
    d = derived(bundle)
    flat = norm(tex)

    # ---- 1. the RL ranking ------------------------------------------------
    tou = d["tou"]
    rl_max = [sc for sc in SCENARIOS if d["tou_order"][sc][-1] == "rl"]
    rl_second = [
        sc
        for sc in SCENARIOS
        if d["tou_order"][sc][-2] == "rl" and d["tou_order"][sc][-1] != "rl"
    ]
    if rl_max != ["a", "c", "d", "e"] or rl_second != ["b"]:
        problems.append(
            "the bundle's pool-TOU ranking changed: RL is the most expensive "
            f"in {rl_max} and second-most expensive in {rl_second}; the "
            "paper's sentence must follow the bundle"
        )
    want_rl = ", ".join(
        f"${fmt(tou[f'scenario_{sc}']['rl']['median'])}$" for sc in ("a", "c", "d", "e")
    )
    if "The RL arm is the most expensive controller in A/C/D/E" not in flat:
        problems.append(
            "the paper does not say that the RL arm is the most expensive "
            "controller in A/C/D/E (the bundle's pool-TOU ranking)"
        )
    if want_rl.replace("$ ", "$") not in flat.replace("$ ", "$"):
        problems.append(
            f"the paper's RL medians for A/C/D/E are not the bundle's ({want_rl})"
        )
    b_rl = tou["scenario_b"]["rl"]["median"]
    b_top = tou["scenario_b"][d["tou_order"]["b"][-1]]["median"]
    if f"second-most expensive in B (${fmt(b_rl)}$ USD, behind" not in flat:
        problems.append(
            "the paper does not state that RL is second-most expensive in "
            f"scenario B (RL {fmt(b_rl)} USD, behind {fmt(b_top)} USD)"
        )

    # ---- 2. the LMP scenario-B overlap ------------------------------------
    overlapping = d["lmp_b_overlapping"]
    if len(overlapping) != 1:
        problems.append(
            f"the LMP leg's scenario B has {len(overlapping)} overlapping "
            "adjacent pairs, so the paper's overlap claim must be rewritten"
        )
    else:
        rank, c1, c2, width = overlapping[0]
        if f"${fmt(width)}$ USD" not in flat:
            problems.append(
                f"the paper does not carry the bundle's LMP-B overlap "
                f"(${fmt(width)}$ USD)"
            )
        if (
            f"{rank}rd/{rank + 1}th" not in flat
            and f"{rank}th/{rank + 1}th" not in flat
        ):
            problems.append(
                f"the paper does not name the overlapping pair's ranks "
                f"({rank}/{rank + 1})"
            )
        if "being disjoint" not in flat:
            problems.append(
                "the paper does not state that the LMP-B 4th/5th pair is "
                "disjoint (the bundle's intervals do not overlap)"
            )

    # ---- 3. the attribution of the four LMP deltas -----------------------
    want = d["lmp_deltas"]["multi_agent"]
    other = d["lmp_deltas"]["centralized"]
    m = re.search(
        r"paired (\$[^$]+\$, \$[^$]+\$, \$[^$]+\$, \$[^$]+\$ USD) for ([a-z-]+) "
        r"in A/B/C/E on the LMP leg",
        flat,
    )
    if not m:
        problems.append(
            "the paper's LMP paired-delta parenthetical was not found in the "
            "expected form"
        )
    else:
        arm = m.group(2).replace("-", "_")
        numbers = [float(x) for x in re.findall(r"[-+]?\d+\.\d+", m.group(1))]
        for (sc, (mean, half)), value, half_value in zip(
            (
                ("scenario_a", want["scenario_a"]),
                ("scenario_b", want["scenario_b"]),
                ("scenario_c", want["scenario_c"]),
                ("scenario_e", want["scenario_e"]),
            ),
            numbers[::2],
            numbers[1::2],
        ):
            if abs(value - mean) > 0.005:
                problems.append(
                    f"the paper's LMP delta for {sc} ({value}) is not the "
                    f"bundle's ({fmt(mean)})"
                )
            if abs(half_value - half) > 0.005:
                problems.append(
                    f"the paper's LMP CI half-width for {sc} ({half_value}) is "
                    f"not the bundle's ({fmt(half)})"
                )
        if arm != "multi_agent":
            problems.append(
                f"the paper attributes the LMP deltas to {arm}, but they are "
                "multi-agent's (centralized's are "
                + ", ".join(
                    fmt(other[sc][0])
                    for sc in ("scenario_a", "scenario_b", "scenario_c", "scenario_e")
                )
                + ")"
            )

    # ---- 4. the pool-TOU service trade-off paragraph -----------------------
    # The paragraph's medians, the B overlap, the EV-completion means and the
    # "disjoint at display precision" statement are all decided by the
    # bundle's pool-TOU leg.
    rb = {sc: tou[f"scenario_{sc}"]["rule_based"] for sc in SCENARIOS}
    want_rb = ", ".join(f"${fmt(rb[sc]['median'])}$" for sc in ("a", "c", "d", "e"))
    if want_rb not in flat:
        problems.append(
            "the paper's rule_based medians for A/C/D/E are not the bundle's "
            f"({want_rb})"
        )
    # The paper reports the medians with "median [min, max]" as the reporting
    # form; the per-scenario bounds are in tab:d-kpis, not in this sentence,
    # so only the medians are gated here.
    b_mpc = tou["scenario_b"]["mpc"]
    want_mpc_b = (
        f"${fmt(b_mpc['median'])}$ [{fmt(b_mpc['min'])}, {fmt(b_mpc['max'])}] USD"
    )
    if want_mpc_b not in flat:
        problems.append(
            "the paper's mpc median [min, max] for scenario B is not the "
            f"bundle's ({want_mpc_b})"
        )
    width = d["tou_b_overlap"]
    if width <= 0:
        problems.append(
            "the bundle's pool-TOU scenario-B mpc|centralized intervals do not "
            "overlap, so the paper's overlap claim must be rewritten"
        )
    elif f"overlaps by ${fmt(width)}$ USD" not in flat:
        problems.append(
            "the paper does not carry the bundle's pool-TOU scenario-B "
            f"mpc|centralized overlap (${fmt(width)}$ USD)"
        )
    # the mpc|centralized pair must be the adjacent pair the paper names
    tou_b_order = d["tou_b_order"]
    try:
        i_mpc = tou_b_order.index("mpc")
        i_cen = tou_b_order.index("centralized")
    except ValueError:
        i_mpc = i_cen = -1
    if i_mpc >= 0 and abs(i_mpc - i_cen) != 1:
        problems.append(
            "the bundle's pool-TOU scenario-B order is "
            f"{' < '.join(tou_b_order)}, so mpc and centralized are not "
            "adjacent; the paper's overlap sentence must follow the bundle"
        )
    # multi_agent's rank: third in A/C/D/E, fifth in B
    for sc in ("a", "c", "d", "e"):
        rank = d["tou_order"][sc].index("multi_agent") + 1
        if rank != 3:
            problems.append(
                f"the bundle's pool-TOU scenario {sc.upper()} ranks "
                f"multi_agent {rank}th, not third; the paper's sentence must "
                "follow the bundle"
            )
    b_rank = (
        tou_b_order.index("multi_agent") + 1 if "multi_agent" in tou_b_order else -1
    )
    if b_rank != 5:
        problems.append(
            f"the bundle's pool-TOU scenario B ranks multi_agent {b_rank}th, "
            "not fifth; the paper's sentence must follow the bundle"
        )
    # the EV-completion means: the paper writes them with the scenario label
    # between them ("$0.420$ (A), $0.193$ (B), $0.420$ (C)")
    want_ev_multi = ", ".join(
        f"${fmt(d['ev_multi'][sc], 3)}$ ({sc.upper()})" for sc in ("a", "b", "c")
    )
    want_ev_mpc = "/".join(f"${fmt(d['ev_mpc'][sc], 3)}$" for sc in ("a", "b", "c"))
    if want_ev_multi not in flat:
        problems.append(
            "the paper's multi_agent EV completion for A/B/C is not the "
            f"bundle's ({want_ev_multi})"
        )
    if want_ev_mpc not in flat:
        problems.append(
            "the paper's mpc EV completion for A/B/C is not the bundle's "
            f"({want_ev_mpc})"
        )
    # the "disjoint at display precision" statement: the two arms' intervals
    # must not overlap in A/C/D/E
    for sc in ("a", "c", "d", "e"):
        if (
            interval_overlap(
                tou[f"scenario_{sc}"]["rule_based"],
                tou[f"scenario_{sc}"]["centralized"],
            )
            > 0
        ):
            problems.append(
                f"the bundle's scenario {sc.upper()} rule_based and "
                "centralized intervals overlap, so the paper's 'disjoint at "
                "display precision' statement must be rewritten"
            )

    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True, type=Path)
    ap.add_argument("--tex", type=Path, default=TEX)
    args = ap.parse_args()
    bundle = args.bundle.resolve()
    if not bundle.is_dir():
        print(f"[matrix-ranking] bundle not found: {bundle}", file=sys.stderr)
        return 2
    tex = args.tex.read_text()
    problems = check(tex, bundle)
    if problems:
        print("[matrix-ranking] FAIL:", file=sys.stderr)
        for p in problems:
            print(f"  {p}", file=sys.stderr)
        return 1
    d = derived(bundle)
    print(
        "[matrix-ranking] OK: the paper's RL ranking, the LMP scenario-B "
        f"overlap ({fmt(d['lmp_b_overlapping'][0][3])} USD between "
        f"{d['lmp_b_overlapping'][0][1]} and {d['lmp_b_overlapping'][0][2]}) and "
        "the LMP paired-delta attribution match the bundle"
    )
    print(
        "[matrix-ranking] OK: the pool-TOU service trade-off paragraph matches "
        f"the bundle (rule_based A/C/D/E medians, mpc B "
        f"${fmt(d['tou']['scenario_b']['mpc']['median'])}$ "
        f"[{fmt(d['tou']['scenario_b']['mpc']['min'])}, "
        f"{fmt(d['tou']['scenario_b']['mpc']['max'])}], the B mpc|centralized "
        f"overlap {fmt(d['tou_b_overlap'])} USD, and the multi_agent/mpc EV "
        "completion means)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
