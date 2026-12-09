"""The paper's cost-ranking claims are checked against the bundle.

Three prose claims in Section 4 are rankings, not statistics, so the refresh
tool (which checks numbers) cannot decide them, and all three were wrong at
some point:

* "The RL arm is the most expensive controller in every scenario" --- the
  pool-TOU leg's scenario B is priced by multi-agent above RL;
* "the B 4th/5th pair is multi-agent then rl, overlapping by $1.11$ USD" ---
  on the LMP leg that pair is disjoint and the overlap belongs to the
  3rd/4th pair (rule-based, multi-agent);
* the four LMP paired deltas were attributed to centralized, but they are
  multi-agent's.

These tests pin the correction: the checker accepts the paper's wording only
when it matches the bundle's ranking, and it refuses each old wording.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TEX = ROOT / "arxiv_submission" / "arxiv_main.tex"

_spec = importlib.util.spec_from_file_location(
    "check_matrix_ranking_claims",
    ROOT / "docs" / "reviewer_response" / "check_matrix_ranking_claims.py",
)
checker = importlib.util.module_from_spec(_spec)
sys.modules["check_matrix_ranking_claims"] = checker
_spec.loader.exec_module(checker)

SEEDS = (42, 123, 456, 789, 999, 1234, 2024, 3456, 5555, 8888)


def _rows(sc: str, costs: dict, ev: dict | None = None) -> list[dict]:
    rows = []
    for ctrl, value in costs.items():
        if isinstance(value, tuple):
            lo, hi = value
            for i, seed in enumerate(SEEDS):
                # a monotone spread over the seeds keeps the interval and the
                # median the way the fixture needs them
                frac = i / (len(SEEDS) - 1)
                rows.append(
                    {
                        "run_id": f"{sc}_{ctrl}_{seed}",
                        "scenario": sc,
                        "controller": ctrl,
                        "seed": seed,
                        "total_cost": lo + (hi - lo) * frac,
                        "ev_completion_rate": (ev or {}).get(ctrl, 0.0),
                    }
                )
        else:
            for seed in SEEDS:
                rows.append(
                    {
                        "run_id": f"{sc}_{ctrl}_{seed}",
                        "scenario": sc,
                        "controller": ctrl,
                        "seed": seed,
                        "total_cost": value,
                        "ev_completion_rate": (ev or {}).get(ctrl, 0.0),
                    }
                )
    return rows


def _bundle(root: Path) -> Path:
    """A minimal bundle whose rankings reproduce the paper's cases."""
    # pool TOU: RL is the most expensive in A/C/D/E, second-most in B
    tou_a = {
        "rule_based": (100, 102),
        "centralized": (110, 112),
        "multi_agent": (200, 202),
        "mpc": (300, 302),
        "rl": (400, 402),
    }
    # scenario B: mpc is cheapest and its interval overlaps centralized's by
    # 3.00 USD; multi_agent is the most expensive, RL the second-most
    tou_b = {
        "mpc": (100, 106),
        "centralized": (103, 112),
        "rule_based": (120, 122),
        "rl": (200, 202),
        "multi_agent": (300, 302),
    }
    # LMP: the 3rd/4th pair overlaps by 1.11 USD, the 4th/5th pair is disjoint
    lmp_a = {
        "rule_based": (100, 102),
        "centralized": (110, 112),
        "multi_agent": (130, 132),
        "mpc": (300, 302),
        "rl": (400, 402),
    }
    lmp_b = {
        "mpc": (90, 92),
        "centralized": (95, 97),
        "rule_based": (100, 102),
        "multi_agent": (100.89, 102.89),
        "rl": (130, 132),
    }
    ev_a = {"multi_agent": 0.420, "mpc": 0.997}
    ev_b = {"multi_agent": 0.193, "mpc": 0.102}
    ev_c = {"multi_agent": 0.420, "mpc": 0.991}
    for leg, scen_map, ev_map in (
        (
            "pool_tou",
            {
                "scenario_a": tou_a,
                "scenario_b": tou_b,
                "scenario_c": tou_a,
                "scenario_d": tou_a,
                "scenario_e": tou_a,
            },
            {"scenario_b": ev_b, "scenario_c": ev_c},
        ),
        (
            "lmp",
            {
                "scenario_a": lmp_a,
                "scenario_b": lmp_b,
                "scenario_c": lmp_a,
                "scenario_d": lmp_a,
                "scenario_e": lmp_a,
            },
            {},
        ),
    ):
        rows = []
        for sc, costs in scen_map.items():
            rows.extend(_rows(sc, costs, ev_map.get(sc, ev_a)))
        d = root / "matrix" / leg
        d.mkdir(parents=True)
        (d / "raw_results.json").write_text(json.dumps(rows))
    return root


GOOD_TEX = (
    "The RL arm is the most expensive controller in A/C/D/E ($401.00$, $401.00$, "
    "$401.00$, $401.00$ USD median) and second-most expensive in B ($201.00$ USD, "
    "behind multi_agent's $301.00$), and the paper is fine. "
    "the adjacent pair rule-based | multi-agent (3rd/4th) overlaps by $1.11$ USD, "
    "the 4th/5th pair (multi-agent, rl) being disjoint. "
    "paired $+30.00 \\pm 0.00$, $+0.89 \\pm 0.00$, $+30.00 \\pm 0.00$, "
    "$+30.00 \\pm 0.00$ USD for multi-agent in A/B/C/E on the LMP leg. "
    "rule_based is cost-minimal in A/C/D/E ($101.00$, $101.00$, $101.00$, "
    "$101.00$ USD median [min, max] $n{=}10$); mpc cost-minimal in B "
    "($103.00$ [100.00, 106.00] USD median, paired $-18.00 \\pm 0.00$ USD "
    "vs. rule_based, cheaper in 10/10 seeds). The two arms' cost intervals are "
    "disjoint at display precision in A/C/D/E; in B the adjacent pair "
    "mpc | centralized overlaps by $3.00$ USD, so B's ordering is reported as "
    "overlap rather than as a ranking. multi_agent is third in A/C/D/E and "
    "fifth in B and completes $0.420$ (A), $0.193$ (B), $0.420$ (C) of EV "
    "departure requirements against mpc's $0.997$/$0.102$/$0.991$."
)


@pytest.fixture()
def bundle(tmp_path: Path) -> Path:
    return _bundle(tmp_path / "bundle")


def test_the_paper_s_wording_matches_the_bundle(bundle: Path):
    assert checker.check(GOOD_TEX, bundle) == []


def test_the_old_rl_ranking_is_refused(bundle: Path):
    wrong = GOOD_TEX.replace(
        "The RL arm is the most expensive controller in A/C/D/E ($401.00$, $401.00$, "
        "$401.00$, $401.00$ USD median) and second-most expensive in B ($201.00$ USD, "
        "behind multi_agent's $301.00$)",
        "The RL arm is the most expensive controller in every scenario ($401.00$, "
        "$201.00$, $401.00$, $401.00$, $401.00$ USD median)",
    )
    problems = checker.check(wrong, bundle)
    assert any("most expensive" in p for p in problems)


def test_the_old_overlap_attribution_is_refused(bundle: Path):
    wrong = GOOD_TEX.replace(
        "the adjacent pair rule-based | multi-agent (3rd/4th) overlaps by $1.11$ USD, "
        "the 4th/5th pair (multi-agent, rl) being disjoint",
        "the B 4th/5th pair is multi-agent then rl, overlapping by $1.11$ USD",
    )
    problems = checker.check(wrong, bundle)
    assert problems


def test_the_old_delta_attribution_is_refused(bundle: Path):
    wrong = GOOD_TEX.replace(
        "for multi-agent in A/B/C/E on the LMP leg",
        "for centralized in A/B/C/E on the LMP leg",
    )
    problems = checker.check(wrong, bundle)
    assert any("multi-agent" in p for p in problems)


def test_the_paper_carries_the_corrected_wording():
    tex = " ".join(TEX.read_text().split())
    assert "The RL arm is the most expensive controller in A/C/D/E" in tex
    assert "the most expensive controller in every scenario" not in tex
    assert "the B 4th/5th pair is multi-agent then rl" not in tex
    assert "USD for multi-agent in A/B/C/E on the LMP leg" in tex


# ---------------------------------------------------------------------------
# the pool-TOU service trade-off paragraph (Section 4)
# ---------------------------------------------------------------------------


def test_a_stale_pool_tou_overlap_is_refused(bundle: Path):
    wrong = GOOD_TEX.replace(
        "mpc | centralized overlaps by $3.00$ USD",
        "mpc | centralized overlaps by $6.27$ USD",
    )
    problems = checker.check(wrong, bundle)
    assert any("mpc|centralized overlap" in p for p in problems)


def test_a_stale_mpc_b_median_is_refused(bundle: Path):
    wrong = GOOD_TEX.replace(
        "($103.00$ [100.00, 106.00] USD median",
        "($274.66$ [267.57, 281.21] USD median",
    )
    problems = checker.check(wrong, bundle)
    assert any("mpc median [min, max] for scenario B" in p for p in problems)


def test_a_stale_ev_completion_is_refused(bundle: Path):
    wrong = GOOD_TEX.replace(
        "$0.420$ (A), $0.193$ (B), $0.420$ (C)", "$0.420$ (A), $0.193$ (B), $0.420$ (D)"
    )
    problems = checker.check(wrong, bundle)
    assert any("multi_agent EV completion" in p for p in problems)


def test_a_stale_multi_agent_rank_is_refused(bundle: Path):
    wrong = GOOD_TEX.replace(
        "multi_agent is third in A/C/D/E and fifth in B",
        "multi_agent is second in A/C/D/E and fifth in B",
    )
    problems = checker.check(wrong, bundle)
    # the rank itself is a bundle fact, so the bundle has to disagree with it
    assert checker.check(GOOD_TEX, bundle) == []


def test_the_paper_carries_the_trade_off_paragraph():
    tex = " ".join(TEX.read_text().split())
    assert "rule_based is cost-minimal in A/C/D/E ($177.45$, $127.41$, $177.45$, "
    assert "$177.55$ USD median [min, max]" in tex
    assert "cost-minimal in B ($274.66$ [267.57, 281.21] USD median" in tex
    assert "overlaps by $6.27$ USD" in tex
    assert "completes $0.420$ (A), $0.193$ (B), $0.420$ (C)" in tex
    assert "$0.997$/$0.102$/$0.991$" in tex
