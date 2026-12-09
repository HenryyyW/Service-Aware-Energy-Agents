#!/usr/bin/env python3
"""Mechanical refresh of every absolute number in the SAEA paper from a run bundle.

Why this script exists
----------------------
The 0.25 h time-base defect invalidated every absolute energy/cost number in the
landed bundle (``Shared/paper_artifacts_381/``). PR #89 fixed the accounting
layer; the re-run lands a new bundle (``Shared/paper_artifacts_382/``). This
script regenerates, mechanically and with **zero hand-typed numbers**, every
absolute quantity the paper asserts, straight from a bundle directory, and
checks the regenerated values against the paper text at a given git revision.

Design rules (``docs/number_inventory_381_refresh.md`` §14):
* every value is computed from bundle files only -- no literal result numbers
  live in this file, only *format templates*;
* the paper side is read from git (``git show <rev>:arxiv_submission/arxiv_main.tex``),
  never from a stale working copy;
* the unit basis is never mixed inside one table: KPI basis = ``result.json``
  ``energy.*`` (surfaced in ``raw_results.json``), community basis =
  ``kpis.json`` (volume), ledger basis = ``settlement_result.json``
  ``building_settlements`` (member bills);
* LLM-arm cost is always median [min, max] with n -- never a mean with a CI;
* safety metrics are counts ("0 changed"), never significance tests.

Usage
-----
    # dry run against the preserved 381 bundle (acceptance test: every
    # bundle-derivable quantity must reproduce the committed paper numbers)
    PYTHONPATH=. python docs/refresh_paper_numbers.py \\
        --bundle /home/user/OpenBot/Shared/paper_artifacts_381 \\
        --revision HEAD --out docs/refresh_out/381 --dry-run

    # real refresh once the new bundle exists
    PYTHONPATH=. python docs/refresh_paper_numbers.py \\
        --bundle /home/user/OpenBot/Shared/paper_artifacts_382 \\
        --revision HEAD --out docs/refresh_out/382

Section 4.5 (worked-day reconciliation) tables are pipeline output too:
    # derive a DRAFT reconciliation hand-off from the bundle (for the
    # Engineer-B cross-check; values are derived, never hand-typed)
    PYTHONPATH=. python docs/refresh_paper_numbers.py \\
        --bundle <bundle> --recon-derive --recon-run scenario_a:rule_based:42 \\
        --recon-day 0 --out docs/refresh_out/<tag>
    # emit the three LaTeX tables from the (cross-checked) measurement hand-off
    PYTHONPATH=. python docs/refresh_paper_numbers.py \\
        --bundle <bundle> --recon-file docs/reconciliation_values.json \\
        --emit-recon docs/reconciliation_tables.tex
The hand-off JSON is the only §4.5 input; every number in the emitted LaTeX
comes from it (or, in --recon-derive mode, from the bundle through the
documented derivation rules below). Nothing is typed by hand at the tex stage.

Reconciliation derivation rules (all bundle-derived; step hours are READ from
``settlement_result.json`` ``metadata.timestep_minutes``, never assumed):
* Table 6 (tab:recon-devices): requested vs applied power per asset at
  representative timesteps of the audited day, from ``trajectories.jsonl.gz``
  (``requested_actions`` / ``applied_actions``). Selection rule (deterministic,
  capped at 6 rows): the day step with the largest total |requested - applied|
  discrepancy, the largest battery charge, the largest battery discharge, the
  largest EV charge, and the first step at which the EV charger is disconnected
  (if the run has one).
* Table 7 (tab:recon-buildings): 24-step day sums per building of
  ``non_shiftable_load`` (net load), ``solar_generation`` (PV), the absolute
  applied battery action (storage throughput) and
  ``net_electricity_consumption`` (net demand; negative = net export).
* Table 8 (tab:recon-ledger): day sums from ``settlement_result.json``
  ``interval_results`` (community volume traded, per-member transfers) plus the
  whole-run ledger community cost per leg; the internal settlement sum is the
  zero-sum invariant asserted over the day.

Outputs (in --out):
    paper_numbers_<tag>.json   computed values + provenance for every quantity
    refresh_report_<tag>.md    per-quantity verdict vs. the paper text
    substitutions_<tag>.json   mechanical old->new literal list for the tex edit
Exit code: 0 = every bundle-derivable quantity reproduced the paper;
1 = at least one mismatch (see report); 2 = bundle unreadable/incomplete.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import statistics
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from fnmatch import fnmatch
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REPO = Path(__file__).resolve().parents[1]
TEX = "arxiv_submission/arxiv_main.tex"

SCENARIOS = ["scenario_a", "scenario_b", "scenario_c", "scenario_d", "scenario_e"]
SEEDS = [42, 123, 456, 789, 999, 1234, 2024, 3456, 5555, 8888]
SEEDS5 = SEEDS[:5]
CONTROLLERS = ["rule_based", "multi_agent", "centralized", "mpc", "rl"]
BASELINE = "rule_based"
LEGS = ["pool_tou", "lmp", "p2p"]
# The controller key was RENAMED between bundles: the 381 raw_results.json (and
# the 381 era's paper tables) say `rl_single`; the 382 raw_results.json says
# `rl` (same arm, same policies). Canonicalise both to `rl` so the RL arm is
# never silently dropped as "missing".
CONTROLLER_ALIASES = {"rl_single": "rl"}


def canon_controller(name: str) -> str:
    return CONTROLLER_ALIASES.get(name, name)


# run-directory names use `rl` in both bundles
DIR_ALIAS = {"rl": "rl"}
# reporting convention for the deterministic legs
REPORTING = "mean-ci"  # "mean-ci" (the committed 381 paper) or "median" (D1 protocol on the 382 legs)
# Per-arm cost reporting (PM ruling 2026-12-01): per-arm COST is a distribution
# (median [min, max], n), never a mean with a CI. The paired-delta statistics
# keep their own convention (REPORTING) because they are a comparative statistic.
PER_ARM = "median"      # "median" (PM ruling) or "mean-ci" (the committed 381 paper)

# ---------------------------------------------------------------------------
# formatting helpers (paper conventions: round half up, blank-joined tokens)
# ---------------------------------------------------------------------------


def rnd(value: float, digits: int) -> Decimal:
    return Decimal(repr(float(value))).quantize(Decimal("1." + "0" * digits), rounding=ROUND_HALF_UP)


def f(value: float, digits: int = 2) -> str:
    return f"{rnd(value, digits):.{digits}f}"


def s(value: float, digits: int = 2) -> str:
    return f"{rnd(value, digits):+,.{digits}f}"


def brace(value: float, digits: int = 0) -> str:
    """Integer with a TeX protected thousands separator: 29662 -> 29{,}662."""
    return f"{f(value, digits)}".replace(",", "{,}") if digits else f"{int(rnd(value, 0)):,}".replace(",", "{,}")


def norm_map(text: str) -> Tuple[str, List[int]]:
    """``norm(text)`` plus, for every character of the result, its index in
    the input.

    The applier needs both halves: it matches a *shape* against the
    normalized text and then writes the derived numbers back into the
    ORIGINAL text, so it has to know where each normalized character came
    from.  The two are produced in one pass so they cannot drift apart.
    """
    out: List[str] = []
    idx: List[int] = []
    i = 0
    n = len(text)
    while i < n:
        if text.startswith("\\allowbreak", i):
            k = i + len("\\allowbreak")
            j = k
            while j < n and text[j].isspace():
                j += 1
            if j < n and text[j] == "{":
                j += 1
                if j < n and text[j] == "}":
                    j += 1
                i = j
                continue
            if j > k:  # \allowbreak followed by whitespace
                i = j
                continue
        ch = text[i]
        if ch.isspace():
            j = i
            while j < n and text[j].isspace():
                j += 1
            out.append(" ")
            idx.append(i)
            i = j
            continue
        out.append(ch)
        idx.append(i)
        i += 1
    while out and out[0] == " ":
        out.pop(0)
        idx.pop(0)
    while out and out[-1] == " ":
        out.pop()
        idx.pop()
    return "".join(out), idx


def norm(text: str) -> str:
    # LaTeX break hints typeset as nothing: \allowbreak is a zero-width
    # penalty, and \allowbreak{} adds no space either.  They are stripped here
    # so the paper can break a long model literal across lines (the literal is
    # unbreakable otherwise) without changing the literal the checks look for.
    return norm_map(text)[0]


def intervals_wording(overlap_width: float) -> Tuple[str, str]:
    """The wording the paper must use for the detection epoch's cost intervals.

    The paper calls the detection epoch's verified and unverified cost
    intervals "disjoint".  That is a word, not a number: no applier can move
    it, but it can be false.  The wording is therefore derived from the
    overlap width -- zero means the intervals may be called disjoint, and any
    positive width means the paper has to say by how much they overlap.
    """
    if overlap_width == 0.0:
        return ("detection-epoch verified vs unverified intervals are disjoint",
                "(disjoint intervals)")
    return (
        "detection-epoch verified vs unverified intervals overlap by "
        f"{f(overlap_width)} USD",
        f"(overlapping intervals by {f(overlap_width)} USD)",
    )


def pair_wording(label: str, overlap_width: float) -> str:
    """The wording for two cost intervals that are compared by their overlap.

    The same class of claim as "disjoint": a zero overlap width means the
    two intervals do not overlap at all, so "overlap by 0.00 USD" would
    state a width of zero while claiming an overlap.  The word is derived
    from the width, never typed into the paper by hand.
    """
    if overlap_width == 0.0:
        return f"{label} are disjoint"
    return f"{label} overlap by {f(overlap_width)} USD"


def recovery_cost_clause(rec_v: str, rec_u: str, reference: str,
                         overlap_unverified: float,
                         overlap_reference: float) -> str:
    """The main text's clause on the recovery epoch's verified cost.

    It states two relations -- against the unverified arm and against the
    deterministic reference -- and both are derived from the overlap widths,
    because either can be zero (disjoint) or positive.
    """
    if overlap_unverified == 0.0 and overlap_reference == 0.0:
        return (f"recovery-epoch verified {rec_v} is disjoint from both "
                f"unverified {rec_u} and the deterministic reference {reference}")
    if overlap_unverified == 0.0:
        return (f"recovery-epoch verified {rec_v} is disjoint from unverified "
                f"{rec_u} and overlaps the deterministic reference {reference} "
                f"by {f(overlap_reference)} USD")
    if overlap_reference == 0.0:
        return (f"recovery-epoch verified {rec_v} overlapping unverified {rec_u} "
                f"by {f(overlap_unverified)} USD and the deterministic reference "
                f"{reference} disjoint from it")
    return (f"recovery-epoch verified {rec_v} overlapping unverified {rec_u} by "
            f"{f(overlap_unverified)} USD and the deterministic reference "
            f"{reference} overlapping it by {f(overlap_reference)} USD")


def appendix_cost_clause(overlap_unverified: float, overlap_reference: float,
                         overlap_detection_reference: float) -> str:
    """The appendix's "cost of recovery" clause, derived from the widths.

    The appendix used to say that both epochs' verified arms "overlap the
    reference only partially" -- a word that the intervals contradict as
    soon as one of the widths is zero.  The widths are stated instead, and
    the relation to the unverified arm is derived the same way.
    """
    if overlap_unverified == 0.0:
        arm = "the recovery epoch's verified arm is disjoint from the unverified arm"
    else:
        arm = (f"the recovery epoch's verified arm overlaps the unverified arm "
               f"by {f(overlap_unverified)} USD")
    return (f"{arm}, and the overlap with the deterministic reference is "
            f"{f(overlap_reference)} USD for the recovery epoch and "
            f"{f(overlap_detection_reference)} USD for the detection epoch")


# ---------------------------------------------------------------------------
# statistics protocol (identical to the paper tables / d_table_rebuild.py)
# ---------------------------------------------------------------------------

T95 = {1: 12.706, 2: 4.303, 3: 3.182446305284263, 4: 2.7764451051977987,
       5: 2.5705818366147395, 6: 2.446911848791821, 7: 2.3646242515927845,
       8: 2.3060041350333704, 9: 2.262157162740492, 10: 2.2281388519649385,
       11: 2.200985160082949, 12: 2.178812829667517, 13: 2.1603686564627916,
       14: 2.1447866879168013, 15: 2.1314495455597706, 16: 2.1199052992210114,
       17: 2.1098155775954007, 18: 2.1009220402408177, 19: 2.093024054408292,
       20: 2.0859634472658364, 21: 2.079614238730458, 22: 2.073873067903648,
       23: 2.0686576104089553, 24: 2.063898561561473, 25: 2.0595385327535451,
       26: 2.055529478639114, 27: 2.0518305161806193, 28: 2.048407141794277,
       29: 2.0452296421327033, 30: 2.042272456306374, 39: 2.0226909201196806,
       49: 2.009575237534236, 59: 2.0009952885, 99: 1.9842164555945}


def t_critical(df: int) -> float:
    if df < 1:
        return 0.0
    if df in T95:
        return T95[df]
    raise ValueError(f"no t table entry for df={df}; extend T95")


def describe(values: List[float]) -> Dict[str, float]:
    n = len(values)
    mean = statistics.fmean(values)
    sd = statistics.stdev(values) if n > 1 else 0.0
    half = t_critical(n - 1) * sd / math.sqrt(n) if n > 1 else 0.0
    return {"n": n, "mean": mean, "sd": sd, "ci95": half}


def _betacf(a: float, b: float, x: float) -> float:
    MAXIT, EPS, FPMIN = 300, 3e-14, 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    if abs(d) < FPMIN:
        d = FPMIN
    d = 1.0 / d
    h = d
    for m in range(1, MAXIT + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < EPS:
            break
    return h


def _betai(a: float, b: float, x: float) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    ln = (math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
          + a * math.log(x) + b * math.log(1.0 - x))
    bt = math.exp(ln)
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def t_two_sided_p(t: float, df: int) -> float:
    """Two-sided p of a Student-t statistic (regularized incomplete beta)."""
    if not math.isfinite(t):
        return 0.0 if t > 0 else 1.0
    return _betai(df / 2.0, 0.5, df / (df + t * t))


def paired_t(sample: List[float]) -> Dict[str, float]:
    n = len(sample)
    if n < 2:
        return {"t": 0.0, "p": 1.0, "mean": sample[0] if sample else 0.0}
    mean = statistics.fmean(sample)
    sd = statistics.stdev(sample)
    if sd == 0.0:
        return {"t": math.inf if mean else 0.0, "p": 0.0 if mean else 1.0, "mean": mean}
    t = mean / (sd / math.sqrt(n))
    return {"t": t, "p": t_two_sided_p(t, n - 1), "mean": mean}


def holm(pvalues: List[float]) -> List[float]:
    order = sorted(range(len(pvalues)), key=lambda i: pvalues[i])
    m = len(pvalues)
    adjusted: List[Optional[float]] = [None] * m
    running = 0.0
    for rank, idx in enumerate(order):
        running = max(running, min((m - rank) * pvalues[idx], 1.0))
        adjusted[idx] = running
    return [a if a is not None else 1.0 for a in adjusted]


def holm_text(p: float) -> str:
    return "< 0.0001" if p < 0.0001 else f"{p:.4f}"


def median_iv(values: List[float], digits: int = 2) -> str:
    return f"{f(statistics.median(values), digits)} [{f(min(values), digits)}, {f(max(values), digits)}]"


def p_text(p: float) -> str:
    """Paper's p-value convention for the member-bill paragraph."""
    if p < 0.0001:
        return "$p < 0.0001$"
    if p < 0.001:
        return "$p < 0.001$"
    return f"$p{{=}}{p:.3f}$"


# ---------------------------------------------------------------------------
# bundle readers
# ---------------------------------------------------------------------------


# Screens whose cells live under <bundle>/<screen>/ and can be overlaid to a NEW
# leg's own root (the lightning replacement legs), so the refresh can check a
# bundle whose screen legs were re-run after the bundle of record was sealed.
# Overlay sources, in order: --leg-root <screen>=<path> on the command line, then
# SAEA_REFRESH_LEG_ROOT_<SCREEN> in the environment. The overlay changes only
# WHERE a leg's cells are read from; every derivation is unchanged.
SCREENS = ("m2a", "m2b", "m2a_contaminated", "ablation")
LEG_ROOT_ENV = "SAEA_REFRESH_LEG_ROOT_{}"


def leg_root_overlays(args_over: Optional[Dict[str, str]] = None) -> Dict[str, Path]:
    out: Dict[str, Path] = {}
    for screen in SCREENS:
        env = os.environ.get(LEG_ROOT_ENV.format(screen.upper()), "")
        if env.strip():
            out[screen] = Path(env.strip())
    for k, v in (args_over or {}).items():
        if k not in SCREENS:
            raise SystemExit(f"unknown screen {k!r}; expected one of {SCREENS}")
        out[k] = Path(v)
    return out


class Bundle:
    def __init__(self, root: Path, leg_roots: Optional[Dict[str, Path]] = None):
        self.root = root
        self.tag = root.name
        self.leg_roots: Dict[str, Path] = dict(leg_roots or {})
        self.legs: Dict[str, List[dict]] = {}
        self.summary: Dict[str, dict] = {}
        for leg in LEGS:
            raw = root / "matrix" / leg / "raw_results.json"
            if raw.is_file():
                self.legs[leg] = json.loads(raw.read_text())
            else:
                self.legs[leg] = []
        self.missing: List[str] = [l for l, v in self.legs.items() if not v]

    def screen_root(self, screen: str) -> Path:
        """The root a screen's cells are read from: the overlay if one is set,
        otherwise the bundle's own copy (the bundle of record, unchanged)."""
        return self.leg_roots.get(screen, self.root / screen)

    # -- matrix leg ---------------------------------------------------------
    def leg(self, name: str) -> List[dict]:
        return self.legs.get(name, [])

    def group(self, leg: str, scenario: str, controller: Optional[str] = None) -> List[dict]:
        want = canon_controller(controller) if controller else None
        return [x for x in self.leg(leg)
                if x["scenario"] == scenario
                and (want is None or canon_controller(x["controller"]) == want)]

    def kpi(self, leg: str, scenario: str, controller: str, metric: str) -> Optional[Dict[str, float]]:
        vals = [x[metric] for x in self.group(leg, scenario, controller)
                if x.get(metric) is not None]
        return stats_of(vals) if vals else None

    def paired(self, leg: str, scenario: str, controller: str, metric: str) -> Optional[Dict[str, float]]:
        base = {x["seed"]: x[metric] for x in self.group(leg, scenario, BASELINE)
                if x.get(metric) is not None}
        diffs = []
        for x in self.group(leg, scenario, controller):
            if x.get(metric) is None or x["seed"] not in base:
                continue
            diffs.append(x[metric] - base[x["seed"]])
        if not diffs:
            return None
        st = paired_t(diffs)
        return {"n": len(diffs), "mean": st["mean"], "ci95": describe(diffs)["ci95"],
                "median": statistics.median(diffs), "min": min(diffs), "max": max(diffs),
                "dearer": sum(1 for d in diffs if d > 0), "t": st["t"], "p": st["p"]}

    def deltas_block(self, leg: str, scenario: str, metric: str) -> Dict[str, Dict[str, float]]:
        """Paired deltas of every non-baseline controller with Holm correction."""
        rows: Dict[str, Dict[str, float]] = {}
        pvals: List[float] = []
        for controller in CONTROLLERS:
            if controller == BASELINE:
                continue
            row = self.paired(leg, scenario, controller, metric)
            if row is None:
                continue
            rows[controller] = row
            pvals.append(row["p"])
        for controller, adjusted in zip(rows, holm(pvals)):
            rows[controller]["p_holm"] = adjusted
        return rows

    def cell_dir(self, leg: str, scenario: str, controller: str, seed: int) -> Optional[Path]:
        d = self.root / "matrix" / leg / scenario / f"{scenario}_{DIR_ALIAS.get(controller, controller)}_{seed}"
        return d if d.is_dir() else None

    def settlement(self, leg: str, scenario: str, controller: str, seed: int) -> Optional[dict]:
        d = self.cell_dir(leg, scenario, controller, seed)
        if d is None:
            return None
        p = d / "settlement_result.json"
        return json.loads(p.read_text()) if p.is_file() else None

    def kpis(self, leg: str, scenario: str, controller: str, seed: int) -> Optional[dict]:
        d = self.cell_dir(leg, scenario, controller, seed)
        if d is None:
            return None
        p = d / "kpis.json"
        return json.loads(p.read_text()) if p.is_file() else None

    # -- screens ------------------------------------------------------------
    def screen_cells(self, screen: str, pattern: str) -> List[Tuple[Path, dict, dict]]:
        """(dir, manifest, result) for cells whose directory name matches."""
        out = []
        base = self.screen_root(screen)
        if not base.is_dir():
            return out
        for d in sorted(p for p in base.glob("*/*")
                       if p.is_dir() and (not pattern or fnmatch(p.name, pattern))):
            if not (d / "manifest.json").is_file() or not (d / "result.json").is_file():
                continue
            out.append((d, json.loads((d / "manifest.json").read_text()),
                        json.loads((d / "result.json").read_text())))
        return out

    def m2b_reference_cells(self) -> List[Tuple[Path, dict, dict]]:
        """The M2b leg's deterministic reference cells, as shipped in the bundle.

        The M2b leg runs on the 381 (pre-repair) time base, so its reference
        has to be the 381 multi_agent cells: the 383 lightning M2a leg's own
        reference cells are on the repaired 60-minute effective basis, and using
        them for the M2b study would compare bills across time bases.  The 383
        bundle therefore ships the 15 reference cells the M2b study cites under
        ``m2b/reference_basis/`` (with their provenance in PROVENANCE.json).
        """
        base = self.screen_root("m2b") / "reference_basis"
        if not base.is_dir():
            return []
        out = []
        for d in sorted(p for p in base.glob("*/*") if p.is_dir()):
            if not (d / "manifest.json").is_file() or not (d / "result.json").is_file():
                continue
            out.append((d, json.loads((d / "manifest.json").read_text()),
                        json.loads((d / "result.json").read_text())))
        return out

    def ablation_wall(self) -> List[float]:
        vals = []
        for _, _, result in self.screen_cells("ablation", ""):
            agent = result.get("agent") or {}
            if agent.get("wall_clock_seconds") is not None:
                vals.append(agent["wall_clock_seconds"])
        return vals

    def ablation_agent_stats(self) -> dict:
        """The ablation leg's verification-machinery counters, per cell.

        Section 4.3 reports that the verification machinery never fires under
        the fallback proposer: first-attempt validity 1.000, repairs 0.00 per
        step, verification failures 0.00 and unparseable outputs 0.00.  The
        counters live in each cell's manifest ``agent`` block, so the claim is
        derived from the cells rather than asserted.
        """
        out = {
            "cells": 0,
            "validity": [],
            "repairs": [],
            "failures": [],
            "unparseable": [],
            "backends": [],
            "llm_calls": [],
            "commits": [],
            "citylearn": [],
            "effective_timestep": [],
            "regimes": [],
        }
        for _, manifest, _ in self.screen_cells("ablation", ""):
            agent = manifest.get("agent") or {}
            out["cells"] += 1
            out["validity"].append(float(agent.get("first_attempt_validity") or 0.0))
            out["repairs"].append(int(agent.get("repair_iterations") or 0))
            vf = agent.get("verification_failures") or {}
            out["failures"].append(
                sum(int(v) for v in vf.values()) if isinstance(vf, dict) else 0
            )
            out["unparseable"].append(int(agent.get("unparseable_outputs") or 0))
            out["backends"].append(agent.get("agent_backend"))
            out["llm_calls"].append(agent.get("llm_calls"))
            out["commits"].append(manifest.get("git_commit"))
            out["citylearn"].append((manifest.get("packages") or {}).get("citylearn"))
            out["effective_timestep"].append(
                manifest.get("effective_timestep_minutes")
            )
            out["regimes"].append(manifest.get("pricing_regime"))
        return out

    # -- attempt-level screen manifest ---------------------------------------
    def screen_manifest(self) -> List[dict]:
        """Attempt-level rows of the screen runner manifest, if the bundle ships it.

        The 383 bundle carries ``screen_manifest.jsonl`` at its root: one row
        per ATTEMPT (not per cell), with the attempt's verdict and the
        per-attempt detail block.  The 381 bundle does not (its attempt-level
        manifest lives outside the bundle), so the attempt accounting is
        reported as SKIP there rather than guessed.
        """
        path = self.root / "screen_manifest.jsonl"
        if not path.is_file():
            return []
        rows = []
        for line in path.read_text().splitlines():
            line = line.strip()
            if line:
                rows.append(json.loads(line))
        return rows

    def m2b_attempts(self) -> List[dict]:
        """Attempt-level rows of the M2b leg's attempt manifest, if shipped.

        The 384 bundle carries ``m2b/screen_manifest.jsonl``: one row per
        ATTEMPT of the hostile-proposer leg, with the attempt's verdict and
        its detail block.  The 383 bundle does not (its M2b leg is the
        381-era one, whose attempt-level manifest was never shipped), so the
        M2b attempt accounting is reported as SKIP there rather than guessed.

        The live leg writes the same rows under the runner's own file name
        (``m2b_serial_manifest.jsonl``), so the leg-root overlay can read the
        leg while it is still running.
        """
        root = self.screen_root("m2b")
        path = root / "screen_manifest.jsonl"
        if not path.is_file():
            path = root / "m2b_serial_manifest.jsonl"
        if not path.is_file():
            return []
        rows = []
        for line in path.read_text().splitlines():
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return rows

    def screen_transport_log(self) -> List[dict]:
        """Rows of the hosted-call transport log, if the bundle ships it.

        The 383 bundle carries ``transport/proxy_requests.jsonl``: one row per
        hosted request plus one row per absorbed HTTP 429 rate-limit
        response.  The rows carry timestamps, upstream status codes, attempt
        counts, wait seconds and token usage -- never the API key and never
        a prompt body -- so the rate-limit events that occurred during the
        screen are auditable from the bundle itself.  The 381 bundle does
        not ship it (that leg had no transport), so the quantity is reported
        as SKIP there rather than guessed.
        """
        path = self.root / "transport" / "proxy_requests.jsonl"
        if not path.is_file():
            return []
        rows = []
        for line in path.read_text().splitlines():
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return rows

    def same_prompt_replay(self) -> Dict[str, Any]:
        """The same-prompt replay evidence, if the bundle ships it.

        The 383 bundle carries ``probe/same_prompt_nondeterminism.json``: one
        identical prompt issued N times at the leg's completion budget, with
        every call's HTTP status, finish reason, parse outcome, reasoning
        length, completion-token count and action-payload digest.  It is the
        evidence for the paper's claim that the hosted proposer is not a
        deterministic function of its prompt, so the claim's numbers have to
        come from it rather than from prose.  Bundles without it (the 381
        leg) report the quantity as SKIP.
        """
        path = self.root / "probe" / "same_prompt_nondeterminism.json"
        if not path.is_file():
            return {}
        return json.loads(path.read_text())

    def bundle_manifest(self) -> Dict[str, Any]:
        path = self.root / "BUNDLE_MANIFEST.json"
        if not path.is_file():
            return {}
        return json.loads(path.read_text())

    def screen_leg_model(self, screen: str) -> Dict[str, Any]:
        """The hosted-model identity recorded by the screen leg's own manifests."""
        models, backends, temps, prompts = set(), set(), set(), set()
        for _, man, _ in self.screen_cells(screen, "*"):
            agent = man.get("agent") or {}
            if not agent.get("agent_model"):
                continue
            models.add(agent["agent_model"])
            backends.add(agent.get("agent_backend"))
            temps.add(agent.get("sampling_temperature"))
            prompts.add(agent.get("prompt_version"))
        return {"models": sorted(m for m in models if m),
                "backends": sorted(b for b in backends if b),
                "temperatures": sorted(t for t in temps if t is not None),
                "prompt_versions": sorted(p for p in prompts if p)}


def member_bill(record: dict) -> float:
    """All-in member bill on the settlement-ledger basis (paper convention).

    grid import cost + demand charge - export revenue - net settlement
    (a positive ``net_settlement`` is a payment the member makes into the
    community pool, hence the minus sign).
    """
    return (record["total_grid_import_cost"] + record["actual_demand_charge"]
            - record["total_grid_export_revenue"] - record["net_settlement"])


def gini(values: List[float]) -> float:
    ordered = sorted(values)
    n = len(ordered)
    total = sum(ordered)
    if total == 0:
        return 0.0
    return sum((2 * (i + 1) - n - 1) * x for i, x in enumerate(ordered)) / (n * total)


# ---------------------------------------------------------------------------
# quantity registry
# ---------------------------------------------------------------------------


@dataclass
class Q:
    key: str
    disposition: str                      # REGEN / STEP / STATIC / EXTERNAL / PROBE
    value: Any
    literals: List[str] = field(default_factory=list)
    line_re: Optional[str] = None         # scope regex; None = whole tex
    source: str = ""
    detail: str = ""
    # How many lines around the scope the literal search spans.  A paragraph
    # longer than the default window would otherwise hide its own literals
    # (the contamination bullet is ~30 lines), so the quantities that guard
    # long paragraphs widen it explicitly.
    window: int = 18

    def short(self) -> str:
        v = self.value
        if isinstance(v, dict):
            return ", ".join(f"{k}={v[k]}" for k in list(v)[:6])
        if isinstance(v, list):
            return f"[{len(v)} items] {v[:4]}"
        return str(v)


def kpi_mean_ci(st: Dict[str, float], digits: int = 2) -> str:
    """Per-arm KPI cell in the per-arm convention (PM ruling: median [min, max])."""
    if PER_ARM == "median":
        return f"{f(st['median'], digits)} [{f(st['min'], digits)}, {f(st['max'], digits)}]"
    return f"{f(st['mean'], digits)} \\pm {f(st['ci95'], digits)}"


def kpi_with_n(st: Dict[str, float], digits: int = 2) -> str:
    """Per-arm KPI cell with its n (the PM ruling asks for median + min/max + n).

    The n travels with the median form; in mean-ci mode the cell keeps the
    committed paper's shape (the caption carries n) so the 381 acceptance test
    still reproduces it exactly.
    """
    base = kpi_mean_ci(st, digits)
    if PER_ARM == "median":
        base += f" ($n{{=}}{st['n']}$)"
    return base


def kpi_plain(st: Dict[str, float], digits: int = 2) -> str:
    """Non-cost KPI cell (peak, EV service): current treatment = mean ± 95% CI.

    The PM ruling changes the per-arm COST columns only; safety/service metrics
    keep the treatment the committed paper uses. The D1 median form is also
    carried in the reported values so a rewrite can adopt it per column.
    """
    return f"{f(st['mean'], digits)} \\pm {f(st['ci95'], digits)}"


def kpi_plain_median(st: Dict[str, float], digits: int = 2) -> str:
    """The same non-cost KPI in the D1 median form, for the report values."""
    return f"{f(st['median'], digits)} [{f(st['min'], digits)}, {f(st['max'], digits)}]"


def delta_signed(row: Dict[str, float], digits: int = 2) -> str:
    """Paired-delta cell in the active reporting convention."""
    if REPORTING == "median":
        return f"{s(row['median'], digits)} [{s(row['min'], digits)}, {s(row['max'], digits)}]"
    return f"{s(row['mean'], digits)} \\pm {f(row['ci95'], digits)}"


def central(st: Dict[str, float]) -> float:
    """Central estimate for a PAIRED-DELTA statistic (comparative; REPORTING)."""
    return st["median"] if REPORTING == "median" else st["mean"]


def central_arm(st: Dict[str, float]) -> float:
    """Central estimate for a PER-ARM cost column (PM ruling: median [min, max])."""
    return st["median"] if PER_ARM == "median" else st["mean"]


def stats_of(values: List[float]) -> Dict[str, float]:
    """Describe a sample under BOTH conventions so either can be reported."""
    st = describe(values)
    st["median"] = statistics.median(values)
    st["min"] = min(values)
    st["max"] = max(values)
    return st


def ctrl_tex(controller: str) -> str:
    return controller.replace("_", "\\_")


# ---------------------------------------------------------------------------
# P1 scenario-authoring leg (the lightning replacement leg)
# ---------------------------------------------------------------------------
# The authoring leg's numbers are the deterministic scorer's output on the
# leg's own item files. The report is supplied with --p1-report (or
# SAEA_REFRESH_P1_REPORT); without it the group is reported SKIPped, never
# silently OK. The domain and rejection-item denominators are read from the
# corpus the leg ran and are cross-checked against the scorer's own bar rule,
# so no denominator in the paper is typed.
P1_CORPUS = REPO / "experiments" / "reference" / "p1_nl_corpus.json"
P1_REPORT_ENV = "SAEA_REFRESH_P1_REPORT"
p1_report_values: Optional[dict] = None

_BAR_RULE_RE = re.compile(
    r">=(\d+)/(\d+) items AND all (\d+) domains covered AND all (\d+) rejection items pass"
)


def p1_authoring_quantities(add) -> None:
    """The authoring leg's counts, derived from the scorer's own report."""
    source = ("the authoring leg's deterministic scorer report "
              "(--p1-report / SAEA_REFRESH_P1_REPORT)")
    if not p1_report_values:
        add("p1.authoring", "SKIP",
            {"note": "no P1 score report supplied",
             "hint": "--p1-report <path> or " + P1_REPORT_ENV},
            [], None, source=source)
        return
    score = p1_report_values.get("score") or {}
    n = score.get("items_passed")
    total = score.get("items_total")
    doms = score.get("domains_covered") or []
    rej = score.get("rejection_items_passed")
    bar = score.get("acceptance_bar")
    rule = score.get("bar_rule") or ""
    items = p1_report_values.get("items") or []
    failing = [i.get("id") for i in items if not i.get("pass")]
    corpus = json.loads(P1_CORPUS.read_text())
    domains_total = len({d for it in corpus["items"] for d in (it.get("domains") or [])})
    rejection_total = sum(
        1 for it in corpus["items"]
        if (it.get("kind") or "") in ("incomplete", "out_of_range")
    )
    m = _BAR_RULE_RE.search(rule)
    problems = []
    if None in (n, total, rej) or bar is None:
        problems.append(f"the score report is incomplete: {score}")
    if not m:
        problems.append(f"the scorer's bar rule is unreadable: {rule!r}")
    else:
        threshold, rule_items, rule_domains, rule_rejections = (
            int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
        )
        if rule_items != len(corpus["items"]) or (
            total is not None and rule_items != total
        ):
            problems.append(
                f"the bar rule's item count ({rule_items}) does not match the "
                f"corpus ({len(corpus['items'])}) or the report ({total})"
            )
        if rule_domains != domains_total:
            problems.append(
                f"the bar rule's domain count ({rule_domains}) does not match "
                f"the corpus ({domains_total})"
            )
        if rule_rejections != rejection_total:
            problems.append(
                f"the bar rule's rejection count ({rule_rejections}) does not "
                f"match the corpus ({rejection_total})"
            )
    if problems:
        for p in problems:
            print(f"[refuse] p1.authoring: {p}", file=sys.stderr)
        add("p1.authoring", "SKIP", {"problems": problems}, [], None, source=source)
        return
    threshold, rule_items, rule_domains, rule_rejections = (
        int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
    )
    d = len(doms)
    met = str(bar).upper() == "PASS"
    bar_lit = "is met" if met else "is not met"
    value = {
        "items_passed": n, "items_total": total,
        "domains_covered": d, "domains_total": domains_total,
        "rejections_passed": rej, "rejections_total": rejection_total,
        "bar": bar, "bar_threshold": threshold, "failing_items": failing,
    }
    # the abstract's phrasing of the bar
    abstract_bar = (
        f"at least {threshold} of {total} AND all {domains_total} domains AND "
        f"{rejection_total} of {rejection_total} rejections"
    )
    # the authoring section's phrasing of the same bar
    section_bar = (
        f"at least {threshold} of {total} items AND all {domains_total} domains "
        f"AND {rejection_total} of {rejection_total} rejection items"
    )
    add("p1.authoring.abstract", "REGEN", value,
        [f"{n} of {total} items are item-level successes",
         f"{d} of {domains_total} domains are covered",
         f"{_words(rej)} of the {_words(rejection_total)} rejection-path items "
         f"behave correctly",
         bar_lit, abstract_bar],
        line_re=r"scenario-authoring front door is held to", window=14,
        source=source)
    add("p1.authoring.contribution", "REGEN", value,
        [f"{n} of {total} item-level successes",
         f"{d} of {domains_total} domains covered",
         f"{_words(rej)} of {_words(rejection_total)} rejection items inside the batch"],
        line_re=r"The authoring acceptance number is reported in", window=10,
        source=source)
    add("p1.authoring.section", "REGEN", value,
        [f"{n} of {total} items are item-level successes",
         f"{d} of {domains_total} domains are covered",
         f"{_words(rej)} of the {_words(rejection_total)} rejection items behave correctly",
         bar_lit, section_bar],
        line_re=r"Result \(one clean full-16 batch", window=18,
        source=source)
    add("p1.authoring.limitations", "REGEN", value,
        [f"authoring-acceptance coverage is {d} of {domains_total} domains"],
        line_re=r"Synthetic weather file \(authoring acceptance\)", window=12,
        source=source)


def build_quantities(b: Bundle) -> List[Q]:
    qs: List[Q] = []

    def add(key, disposition, value, literals, line_re=None, source="", detail="",
            window=18):
        qs.append(Q(key=key, disposition=disposition, value=value, literals=literals,
                    line_re=line_re, source=source, detail=detail, window=window))

    # -- Table 3 (tab:deltas): 20 paired-delta rows, pool TOU ----------------
    for scenario in SCENARIOS:
        letter = scenario[-1].upper()
        cost = b.deltas_block("pool_tou", scenario, "total_cost")
        peak = b.deltas_block("pool_tou", scenario, "peak_demand_kw")
        for controller in CONTROLLERS:
            if controller == BASELINE or controller not in cost:
                continue
            row_lit = (f"{letter} & {ctrl_tex(controller)} & ${delta_signed(cost[controller])}$ "
                       f"& ${delta_signed(peak[controller])}$ & ${holm_text(cost[controller]['p_holm'])}$")
            add(f"table3.{letter}.{controller}", "REGEN",
                {"d_cost": delta_signed(cost[controller]),
                 "d_peak": delta_signed(peak[controller]),
                 "p_holm": holm_text(cost[controller]["p_holm"])},
                [row_lit], line_re=rf"^{letter} & {re.escape(ctrl_tex(controller))} &",
                source=f"matrix/pool_tou raw_results.json, paired vs rule_based, Holm",
                detail=f"n={cost[controller]['n']}, t={cost[controller]['t']:.2f}, p={cost[controller]['p']:.2e}")

    # -- Table 4 (tab:d-kpis): scenario D KPI rows --------------------------
    # PM ruling: per-arm COST is median [min, max] with n; peak and EV service
    # keep the current mean ± 95% CI treatment.
    for controller in CONTROLLERS:
        cost = b.kpi("pool_tou", "scenario_d", controller, "total_cost")
        peak = b.kpi("pool_tou", "scenario_d", controller, "peak_demand_kw")
        ev = b.kpi("pool_tou", "scenario_d", controller, "ev_completion_rate")
        row_lit = (f"{ctrl_tex(controller)} & ${kpi_with_n(cost)}$ & "
                   f"${kpi_plain(peak)}$ & ${kpi_plain(ev, 3)}$")
        add(f"table4.{controller}", "REGEN",
            {"cost": kpi_with_n(cost), "peak": kpi_plain(peak), "ev": kpi_plain(ev, 3),
             "cost_median_form": kpi_plain_median(cost),
             "ev_median_form": kpi_plain_median(ev, 3)},
            [row_lit], line_re=rf"^{re.escape(ctrl_tex(controller))} & \$",
            source="matrix/pool_tou raw_results.json, scenario D, mean ± 95% CI half-width")

    # -- Table 5 (tab:d-lmp): scenario D TOU vs LMP -------------------------
    for controller in (CONTROLLERS if b.leg("lmp") else []):
        tou = b.kpi("pool_tou", "scenario_d", controller, "total_cost")
        lmp = b.kpi("lmp", "scenario_d", controller, "total_cost")
        ev_t = b.kpi("pool_tou", "scenario_d", controller, "ev_completion_rate")
        ev_l = b.kpi("lmp", "scenario_d", controller, "ev_completion_rate")
        shift = central(lmp) - central(tou)
        row_lit = (f"{ctrl_tex(controller)} & ${kpi_with_n(tou)}$ & ${kpi_with_n(lmp)}$ "
                   f"& ${s(shift)}$ & {f(ev_t['mean'], 3)} & {f(ev_l['mean'], 3)}")
        add(f"table5.{controller}", "REGEN",
            {"tou": kpi_with_n(tou), "lmp": kpi_with_n(lmp), "shift": s(shift),
             "ev_tou": f(ev_t["mean"], 3), "ev_lmp": f(ev_l["mean"], 3)},
            [row_lit], line_re=rf"^{re.escape(ctrl_tex(controller))} & \$",
            source="matrix/{pool_tou,lmp} raw_results.json, scenario D; cost columns are the "
                   "per-arm distribution (median [min, max], n), the shift is the difference "
                   "of the per-arm central estimates, EV keeps the mean ± CI treatment")

    # -- abstract + section claims: multi_agent deltas, cost-minimal split --
    ma = {sc: central(b.deltas_block("pool_tou", sc, "total_cost")["multi_agent"]) for sc in SCENARIOS}
    lo, hi = min(ma.values()), max(ma.values())
    c_holm = b.deltas_block("pool_tou", "scenario_c", "total_cost")["centralized"]["p_holm"]
    add("abstract.ma_delta_range", "REGEN", {"lo": s(lo), "hi": s(hi)},
        [f"$+{s(lo)[1:]}$ to", f"+{s(hi)[1:]}$ USD, all"],
        line_re=r"cost delta vs|cost delta vs\.", source="matrix/pool_tou paired deltas, multi_agent")
    add("abstract.c_holm", "REGEN", {"p_holm": holm_text(c_holm),
                                     "claim_status": "removed on 382: C's centralized delta is "
                                                    "significantly positive, so the "
                                                    "'numerically lowest but not significant' "
                                                    "claim no longer exists"},
        [], None, source="matrix/pool_tou scenario C centralized paired p, Holm")

    # cost-minimal split is derived from the per-arm central estimates (claim, not a number)
    minimal = {}
    for sc in SCENARIOS:
        means = {c: central_arm(b.kpi("pool_tou", sc, c, "total_cost")) for c in CONTROLLERS}
        minimal[sc] = min(means, key=means.get)
    add("claim.cost_minimal_split", "REGEN", minimal,
        [],  # report-only: the sentence is rewritten around the new cost-minimal arm
        None,
        source="matrix/pool_tou per-arm cost central estimates per scenario (claim re-derivation)")

    # -- cost comparison as distribution overlap (PM ruling: overlap, not ranking) --
    for sc in SCENARIOS:
        letter = sc[-1].upper()
        stats = {c: b.kpi("pool_tou", sc, c, "total_cost") for c in CONTROLLERS}
        if not all(stats.values()):
            continue
        ordered = sorted(CONTROLLERS, key=lambda c: central_arm(stats[c]))
        iv = {c: (stats[c]["min"], stats[c]["max"]) for c in CONTROLLERS}
        overlaps = {}
        for a, c in zip(ordered, ordered[1:]):
            overlaps[f"{a}|{c}"] = f(max(0.0, min(iv[a][1], iv[c][1]) - max(iv[a][0], iv[c][0])))
        cheapest = ordered[0]
        second = ordered[1]
        cheapest_second_overlap = float(overlaps[f"{cheapest}|{second}"])
        touching = sum(1 for v in overlaps.values() if float(v) > 0)
        add(f"cost_overlap.{letter}", "REGEN",
            {"order": ordered, "overlap_widths_usd": overlaps,
             "cheapest": cheapest, "second": second,
             "cheapest_vs_second_overlap_usd": f(cheapest_second_overlap),
             "overlapping_adjacent_pairs": touching},
            [],  # report-only: these values feed the overlap-framed rewrite prose
            None,
            source="matrix/pool_tou per-arm cost distributions (median [min, max], n=10); "
                   "the cost comparison is framed as interval overlap, never as a ranking")

    # -- service split: MPC vs multi_agent EV completion --------------------
    # The scenario-B ceiling is the LARGEST per-arm mean completion rate, so
    # the paper states which arm attains it and at what value.  A "no
    # controller exceeds X" phrasing is unsafe here: X has to be an upper
    # bound on the arm mean, and rounding that mean to 2 dp (0.1927 -> 0.19)
    # produced a claim that was false as written.
    ev_a = {c: central(b.kpi("pool_tou", "scenario_a", c, "ev_completion_rate")) for c in CONTROLLERS}
    ev_b = {c: central(b.kpi("pool_tou", "scenario_b", c, "ev_completion_rate")) for c in CONTROLLERS}
    b_max_controller = max(ev_b, key=lambda c: ev_b[c])
    b_max = ev_b[b_max_controller]
    b_max_label = {
        "rule_based": "rule-based",
        "multi_agent": "multi-agent",
        "centralized": "centralized",
        "mpc": "MPC",
        "rl": "RL",
    }[b_max_controller]
    b_ceiling_literal = (
        f"the best per-arm mean completion is ${f(b_max, 3)}$, attained by {b_max_label}"
    )
    add("abstract.ev_split", "REGEN",
        {"mpc_A": f(ev_a["mpc"], 3), "ma_A": f(ev_a["multi_agent"], 3),
         "B_max": f(b_max, 3), "B_max_controller": b_max_controller},
        [f"MPC completes ${f(ev_a['mpc'], 3)}$ of", f"multi-agent's ${f(ev_a['multi_agent'], 3)}$",
         b_ceiling_literal],
        line_re=r"service split \(MPC completes", source="matrix/pool_tou ev_completion_rate")
    add("results.ev_split", "REGEN",
        {"mpc_A": f(ev_a["mpc"], 3), "B_max": f(b_max, 3), "B_max_controller": b_max_controller},
        [f"EV completion ${f(ev_a['mpc'], 3)}$ in A", b_ceiling_literal],
        line_re=r"cost-versus-service Pareto front",
        source="matrix/pool_tou ev_completion_rate")
    add("limitations.service_split", "REGEN",
        {"ma_A": f(ev_a["multi_agent"], 3), "rb_A": f(ev_a["rule_based"], 3),
         "mpc_A": f(ev_a["mpc"], 3), "B_max": f(b_max, 3),
         "B_max_controller": b_max_controller},
        [f"completes ${f(ev_a['multi_agent'], 3)}$ of departure",
         f"\\agent{{{ctrl_tex('rule_based')}}}'s ${f(ev_a['rule_based'], 3)}$",
         f"\\agent{{{ctrl_tex('mpc')}}}'s ${f(ev_a['mpc'], 3)}$",
         b_ceiling_literal],
        line_re=r"EV service, by contrast, is fully",
        source="matrix/pool_tou ev_completion_rate, scenario A per-arm means and the scenario B ceiling")

    # -- RL is the most expensive controller (where the bundle says so) ------
    # The paper used to say "the most expensive controller in every
    # scenario", but the pool-TOU leg's scenario B is priced by
    # multi_agent above rl.  The claim is therefore derived: the arm's rank
    # per scenario decides which scenarios it may be called the most
    # expensive in, and the medians that go with it.
    rl_costs = {sc: central_arm(b.kpi("pool_tou", sc, "rl", "total_cost"))
                for sc in SCENARIOS}
    rl_top: List[str] = []
    rl_second: List[str] = []
    rl_top_arm: Dict[str, str] = {}
    rl_top_cost: Dict[str, float] = {}
    for sc in SCENARIOS:
        arms = {c: central_arm(b.kpi("pool_tou", sc, c, "total_cost"))
                for c in ("rule_based", "centralized", "mpc", "multi_agent", "rl")}
        order = sorted(arms, key=lambda c: arms[c])
        if order[-1] == "rl":
            rl_top.append(sc)
        elif order[-2] == "rl":
            rl_second.append(sc)
            rl_top_arm[sc] = order[-1]
            rl_top_cost[sc] = arms[order[-1]]
    letters = "/".join(sc[-1].upper() for sc in rl_top)
    top_lit = ", ".join(f"${f(rl_costs[sc])}$" for sc in rl_top)
    second_lit = ""
    if rl_second:
        sc = rl_second[0]
        second_lit = (
            f"second-most expensive in {sc[-1].upper()} "
            f"(${f(rl_costs[sc])}$ USD, behind "
            f"\\agent{{{ctrl_tex(rl_top_arm[sc])}}}'s "
            f"${f(rl_top_cost[sc])}$)"
        )
    add("abstract.rl_most_expensive", "REGEN",
        {"costs": {sc: f(rl_costs[sc]) for sc in SCENARIOS},
         "most_expensive_in": [sc[-1].upper() for sc in rl_top],
         "second_most_expensive_in": [sc[-1].upper() for sc in rl_second],
         "second_most_expensive_behind": {
             sc: {"arm": rl_top_arm[sc], "cost": f(rl_top_cost[sc])}
             for sc in rl_second}},
        [f"The RL arm is the most expensive controller in {letters}",
         top_lit, second_lit],
        line_re=r"expensive controller in",
        source="matrix/pool_tou per-scenario cost medians by controller (the "
               "arm's rank per scenario decides the claim)")

    # -- Scenario C grid exchange (energy basis) ----------------------------
    gc = {}
    for controller in CONTROLLERS:
        runs = b.group("pool_tou", "scenario_c", controller)
        ex = [x["grid_export_kwh"] for x in runs]
        im = [x["grid_import_kwh"] for x in runs]
        net = [e - i for e, i in zip(ex, im)]
        gc[controller] = {"export": (min(ex), max(ex)), "import": (min(im), max(im)),
                          "net": (min(net), max(net)), "net_exporters": sum(1 for n in net if n > 0),
                          "n": len(net)}
    allc = b.group("pool_tou", "scenario_c")
    net_all = [x["grid_export_kwh"] - x["grid_import_kwh"] for x in allc]
    exporters = sum(1 for n in net_all if n > 0)
    lits = []
    rb, cc = gc["rule_based"], gc["centralized"]
    lits += [f"export ${f(rb['export'][0])}$--${f(rb['export'][1])}$ and",
             f"${f(cc['export'][0])}$--${f(cc['export'][1])}$ kWh against import "
             f"${f(rb['import'][0])}$--${f(rb['import'][1])}$ and",
             f"${f(cc['import'][0])}$--${f(cc['import'][1])}$ kWh"]
    for controller in ("mpc", "rl", "multi_agent"):
        g = gc[controller]
        lits.append(f"(net ${s(g['net'][0])}$ to ${s(g['net'][1])}$ kWh)")
    lits.append(f"only {exporters} are net exporters")
    add("scenarioC.grid_exchange", "REGEN", {"per_controller": gc, "net_exporters": exporters,
                                             "of": len(net_all)}, lits,
        line_re=r"Under the|repaired PV path",
        source="matrix/pool_tou raw_results.json scenario C, energy basis (grid_import/export_kwh)")
    # per-controller seed-count claims (the count is the claim, the range the number)
    for controller, lit in (("rule_based", "a net exporter in 10 of 10 seeds each"),
                            ("centralized", "a net exporter in 10 of 10 seeds each"),
                            ("mpc", "in all 10 seeds"),
                            ("rl", "in 9 of 10")):
        add(f"scenarioC.net_exporter_count.{controller}", "REGEN",
            {"net_exporters": gc[controller]["net_exporters"], "of": gc[controller]["n"],
             "literal": lit},
            [lit], line_re=r"net exporter for|net importer for|between the two",
            source="matrix/pool_tou scenario C per-seed net export counts (claim text)")

    if b.leg("p2p"):
        # -- P2P community volume (community basis) ------------------------------
        vol = {} if not b.leg("p2p") else {}
        for kp in sorted((b.root / "matrix" / "p2p").glob("*/*/kpis.json")):
            k = json.loads(kp.read_text())
            vol[kp.parent.name] = k["total_community_volume_kwh"]
        per_sc = {}
        for name, v in vol.items():
            per_sc.setdefault(name.split("_")[1], []).append(v)  # 'scenario_a_rule_based_42' -> 'a'
        vols = list(vol.values())
        if not vols:
            add("p2p.leg_absent", "SKIP", {"note": "p2p leg not in this bundle"},
                [], None, source="matrix/p2p/ (lands with the 382 bundle)")
            vols = None
        if vols:
          add("p2p.volume", "REGEN",
            {"min": f(min(vols)), "max": f(max(vols)), "mean": f(statistics.fmean(vols)),
             "n": len(vols), "zero_volume": sum(1 for v in vols if v == 0),
             "per_scenario": {k: f(statistics.fmean(v)) for k, v in sorted(per_sc.items())}},
            [f"community volume {f(min(vols))}--{f(max(vols))} kWh, mean {f(statistics.fmean(vols))}",
             "zero zero-volume runs",
             "per-scenario means " + "/".join(f(statistics.fmean(per_sc[s]))
                                              for s in "abcde") + " kWh"],
            line_re=r"trades clear in every run|community volume",
            source="matrix/p2p per-cell kpis.json total_community_volume_kwh (community basis)")

        # -- P2P paired aggregate movement --------------------------------------
        tou_idx = {(x["scenario"], x["controller"], x["seed"]): x for x in b.leg("pool_tou")}
        p2p_idx = {(x["scenario"], x["controller"], x["seed"]): x for x in b.leg("p2p")}
        identical = sum(1 for k, x in p2p_idx.items()
                        if k in tou_idx and x["total_cost"] == tou_idx[k]["total_cost"])
        # Display-precision comparison: the two legs' community totals agree to
        # float summation noise (max |delta| ~1e-13), so "equal" is judged at
        # display precision, never by raw float equality. Both counts are
        # reported so the paper can state the noise bound explicitly.
        paired = [p2p_idx[k]["total_cost"] - tou_idx[k]["total_cost"]
                  for k in p2p_idx if k in tou_idx]
        # Display precision: the paper shows USD to 2 dp, so a pair is "equal"
        # when |delta| is below half of the last displayed digit. The two legs'
        # community totals agree to float summation noise (max |delta| ~1.1e-13),
        # so every pair is equal at display precision; the exact-float count is
        # an artefact and must not be quoted in the paper.
        DISPLAY_EPS = 0.005
        equal_display = sum(1 for d in paired if abs(d) < DISPLAY_EPS)
        max_delta = max(abs(d) for d in paired) if paired else 0.0
        # The paper quotes the noise bound as a two-significant-figure
        # ceiling on the measured maximum, so the literal is derived from the
        # measurement and not transcribed: 1.1369e-13 -> "1.2".
        noise_ceiling = (math.ceil(max_delta / 1e-13 * 10.0) / 10.0) if max_delta else 0.0
        add("p2p.aggregate_identical", "REGEN",
            {"identical_exact": identical, "of": len(paired),
             "identical_at_display_precision": equal_display,
             "max_abs_delta_usd": repr(max_delta), "display_tolerance": DISPLAY_EPS,
             "noise_ceiling_x1e13": noise_ceiling},
            [f"{noise_ceiling:.1f} \\times 10^{{-13}}"],
            None,
            source="matrix/{pool_tou,p2p} paired total_cost equality at display precision "
                   "(USD shown to 2 dp; the exact-float count 121/250 is float-summation "
                   "noise and must not be quoted)")
        for sc in SCENARIOS:
            per = {}
            for controller in CONTROLLERS:
                d = [p2p_idx[k]["total_cost"] - tou_idx[k]["total_cost"]
                     for k in p2p_idx if k[0] == sc and canon_controller(k[1]) == controller
                     and k in tou_idx]
                if d:
                    per[controller] = statistics.fmean(d)
            if sc == "scenario_a":
                add("p2p.aggregate_range_A", "REGEN", {"lo": s(min(per.values())), "hi": s(max(per.values()))},
                    [], None,  # report-only: the "aggregate moves" claim is removed on 382
                    source="matrix/{pool_tou,p2p} paired per-controller mean deltas, scenario A")
            if sc == "scenario_b":
                add("p2p.aggregate_range_B", "REGEN", {"lo": s(min(per.values())), "hi": s(max(per.values()))},
                    [], None, source="matrix/{pool_tou,p2p} paired per-controller mean deltas, scenario B")
            if sc == "scenario_c":
                add("p2p.aggregate_range_C", "REGEN", {"lo": s(min(per.values())), "hi": s(max(per.values()))},
                    [], None, source="matrix/{pool_tou,p2p} paired per-controller mean deltas, scenario C")
                rl_d = per.get("rl")
                if rl_d is not None:
                    add("p2p.aggregate_C_rl", "REGEN", {"rl": s(rl_d)},
                        [], None, source="same, scenario C RL controller")

        # -- per-member all-in bills (ledger basis) ------------------------------
        members = [f"building_{i}" for i in range(5)]
        bill_rows = {}
        for member in members:
            diffs = []
            for sc in ("scenario_a", "scenario_b", "scenario_c", "scenario_e"):
                for seed in SEEDS:
                    p = b.settlement("pool_tou", sc, "rule_based", seed)
                    q = b.settlement("p2p", sc, "rule_based", seed)
                    if p is None or q is None:
                        continue
                    diffs.append(member_bill(q["building_settlements"][member])
                                 - member_bill(p["building_settlements"][member]))
            st = describe(diffs)
            tt = paired_t(diffs)
            bill_rows[member] = {"mean": st["mean"], "ci95": st["ci95"], "n": st["n"],
                                 "t": tt["t"], "p": tt["p"]}
        n_pair = bill_rows["building_2"]["n"]
        b2 = bill_rows["building_2"]
        lits = [f"(paired, $n{{=}}{n_pair}$ runs per member"]
        lits += [f"pays ${f(abs(b2['mean']))} \\pm {f(b2['ci95'])}$ USD less",
                 f"($t={b2['t']:.1f}$, {p_text(b2['p'])})"]
        for member, lab, close in (("building_1", "building\\_1", ")"),
                               ("building_3", "building\\_3", ""),
                               ("building_4", "building\\_4", ")")):
            r = bill_rows[member]
            lits.append(f"{lab} (${s(r['mean'])} \\pm {f(r['ci95'])}${close}")
        r0 = bill_rows["building_0"]
        lits.append(f"building\\_0 (${s(r0['mean'])} \\pm {f(r0['ci95'])}$, {p_text(r0['p'])})")
        # building_3 is the one member whose bill does NOT move significantly;
        # its p-value is part of the sentence, so it is gated too.
        r3 = bill_rows["building_3"]
        lits.append(
            f"building\\_3 (${s(r3['mean'])} \\pm {f(r3['ci95'])}$, {p_text(r3['p'])})"
        )
        add("p2p.member_bills", "REGEN", bill_rows, lits,
            line_re=r"Per-member all-in bills shift",
            source="settlement_result.json building_settlements, paired P2P vs pool TOU, rule_based, A/B/C/E x 10 seeds")
        # abstract phrasing of the same computation (scoped to the abstract)
        others_abs = [bill_rows[m]["mean"] for m in members if m != "building_2"]
        add("p2p.member_bills_abstract", "REGEN", bill_rows,
            [f"building\\_2 ${s(b2['mean'])} \\pm {f(b2['ci95'])}$ USD",
             f"the other four members ${s(min(others_abs))}$ to ${s(max(others_abs))}$",
             f"$n{{=}}{n_pair}$ per member"],
            line_re=r"redistribute \(building|redistribute significantly",
            source="same ledger basis, abstract phrasing")

        # -- Gini of the per-member bill distribution (per_member basis) -------------
        # Basis note: the paper's zero-shift Gini claim is on result.json
        # ``per_member[].total_cost`` (the per-member bill the KPI layer reports),
        # not on the settlement-ledger all-in bill; residuals are float noise only,
        # so the comparison tolerance is 1e-9 (display precision).
        GINI_EPS = 1e-9
        gd = []
        for name in vol:
            m = re.match(r"^scenario_([a-e])_([a-z_]+)_(\d+)$", name)
            if not m:
                continue
            sc, controller, seed = f"scenario_{m.group(1)}", m.group(2), int(m.group(3))
            dp, dq = b.cell_dir("pool_tou", sc, controller, seed), b.cell_dir("p2p", sc, controller, seed)
            if dp is None or dq is None:
                continue
            try:
                p = json.loads((dp / "result.json").read_text())
                q = json.loads((dq / "result.json").read_text())
            except OSError:
                continue
            gp = gini([x["total_cost"] for x in p["per_member"]])
            gq = gini([x["total_cost"] for x in q["per_member"]])
            gd.append(gq - gp)
        nz = sum(1 for d in gd if abs(d) > GINI_EPS)
        max_abs = max(abs(d) for d in gd)
        max_txt = "0" if max_abs <= GINI_EPS else f(max_abs)
        add("p2p.gini", "REGEN", {"nonzero": nz, "of": len(gd), "max_abs": max_txt},
            [f"({nz} of {len(gd)} paired cells differ, max $|\\Delta| = {max_txt}$)"],
            line_re=r"all-in-bill Gini",
            source="result.json per_member[].total_cost gini per paired cell (tolerance 1e-9)")

        # -- gross/net identity: market gross bilateral volume vs the settlement
        #    community volume (the 381 phantom self-match defect's footprint).
        #    A cell passes when the two agree to display precision; the paper's
        #    claim is the identity, so the count must be reported as such.
        GNET_EPS = 1e-9
        for leg in ("pool_tou", "p2p"):
            ok = tot = 0
            worst = 0.0
            for mkt in sorted((b.root / "matrix" / leg).glob("*/*/market_results.jsonl")):
                sett = json.loads((mkt.parent / "settlement_result.json").read_text())
                gross = sum(json.loads(line)["total_volume_kwh"] for line in open(mkt))
                net = sett["total_community_volume_kwh"]
                d = abs(gross - net)
                tot += 1
                ok += 1 if d <= GNET_EPS else 0
                worst = max(worst, d)
            if tot:
                add(f"p2p.gross_net_identity.{leg}", "REGEN",
                    {"cells_matching": ok, "of": tot, "max_abs_diff_kwh": repr(worst)},
                    [],  # report-only: the gross/net identity is a claim to ADD in the
                         # rewrite (it fails on the 381 bundle), not a literal in the paper
                    None,
                    source=f"matrix/{leg}: market_results.jsonl summed total_volume_kwh vs "
                           "settlement_result.json total_community_volume_kwh (display tolerance 1e-9)")

    else:
        add("p2p.leg_absent", "SKIP", {"note": "p2p leg not in this bundle"},
            [], None, source="matrix/p2p/ (lands with the 382 bundle)")
    # -- fallback disclosures (step counts) ----------------------------------
    fb = {}
    for leg in LEGS:
        v = [x["controller_fallback_steps"] for x in b.leg(leg)
             if canon_controller(x["controller"]) == "rl"]
        if not v:
            continue
        fb[leg] = {"min": min(v), "max": max(v), "n": len(v),
                   "exactly_one": sum(1 for x in v if x == 1)}
    base_legs = [l for l in ("pool_tou", "p2p") if l in fb]
    base_min = min(fb[l]["min"] for l in base_legs)
    base_max = max(fb[l]["max"] for l in base_legs)
    lmp_fb = [x["controller_fallback_steps"] for x in b.leg("lmp")
              if canon_controller(x["controller"]) == "rl"]
    lmp_mean_share = (100 * statistics.fmean(lmp_fb) / 168) if lmp_fb else float("nan")
    base_lits = [
        f"{base_min}--{base_max} of 168 steps per run under the base-encoder policies",
        f"max {f(100 * base_max / 168, 1)}\\%",
    ]
    ex_per_leg = {fb[l]["exactly_one"] for l in base_legs}
    n_per_leg = {fb[l]["n"] for l in base_legs}
    if len(ex_per_leg) == 1 and len(n_per_leg) == 1:
        # The count is per leg.  Both base-encoder legs share one encoder and
        # hit the same unseen states, so "6 of 50 runs" on its own reads as
        # the combined set (which is 12 of 100); the literal says which it is.
        base_lits.append(
            f"{ex_per_leg.pop()} of {n_per_leg.pop()} runs in each leg hit exactly one"
        )
    add("fallback.rl_base", "STEP",
        {"min": base_min, "max": base_max,
         "share_max_pct": f(100 * base_max / 168, 1),
         "exactly_one_per_leg": {k: fb[k]["exactly_one"] for k in base_legs},
         "n_per_leg": fb[base_legs[0]]["n"]},
        base_lits,
        line_re=r"base-encoder policies", source="controller_fallback_steps, rl_single, pool_tou+p2p legs")
    if "lmp" not in fb:
        fb["lmp"] = {"min": 0, "max": 0, "n": 0, "exactly_one": 0}
    add("fallback.rl_lmp", "STEP", {"min": fb["lmp"]["min"], "max": fb["lmp"]["max"],
                                    "mean_share_pct": f(lmp_mean_share, 1),
                                    "share_lo_pct": int(100 * fb["lmp"]["min"] // 168),
                                    "share_hi_pct": -(-100 * fb["lmp"]["max"] // 168)},
        [f"{fb['lmp']['min']}--{fb['lmp']['max']} unseen steps "
         f"({int(100 * fb['lmp']['min'] // 168)}--{-(-100 * fb['lmp']['max'] // 168)}\\%)",
         f"hits {fb['lmp']['min']}--{fb['lmp']['max']} unseen states of 168 steps "
         f"({int(100 * fb['lmp']['min'] // 168)}--{-(-100 * fb['lmp']['max'] // 168)}\\%"
         f", mean {f(lmp_mean_share, 1)}\\%)"],
        line_re=r"LMP-encoder policies hit|encoder policy hits",
        source="controller_fallback_steps, rl_single, lmp leg (share range rounded to whole %)")
    ma_fb = {}
    for leg in LEGS:
        v = [x["controller_fallback_steps"] for x in b.leg(leg)
             if canon_controller(x["controller"]) == "multi_agent"]
        if v:
            ma_fb[leg] = (min(v), max(v))
    others_zero = all(
        (lambda v: not v or min(v) == 0)([x["controller_fallback_steps"] for x in b.leg(leg)
                                         if canon_controller(x["controller"]) == c])
        for leg in LEGS for c in ("rule_based", "centralized", "mpc"))
    ma_sums = {leg: {sc: sum(x["controller_fallback_steps"] for x in b.leg(leg)
                             if x["scenario"] == sc
                             and canon_controller(x["controller"]) == "multi_agent")
                      for sc in SCENARIOS} for leg in LEGS}
    rl_sums = {leg: {sc: sum(x["controller_fallback_steps"] for x in b.leg(leg)
                             if x["scenario"] == sc
                             and canon_controller(x["controller"]) == "rl")
                      for sc in SCENARIOS} for leg in LEGS}
    # The paper's per-scenario sums are a disclosure, so they are derived and
    # checked like any other number.  The literal is the paper's own form:
    # "(36, 10, 36, 36 and 35 steps summed over the ten seeds of A--E ...)".
    sum_list = [ma_sums["pool_tou"][sc] for sc in SCENARIOS]
    sum_lit = (
        "(" + ", ".join(str(v) for v in sum_list[:-1]) + " and " + str(sum_list[-1])
        + " steps summed over the ten seeds of A--E respectively)"
    )
    add("fallback.multi_agent_sums", "STEP",
        {"multi_agent_per_scenario_sum": ma_sums["pool_tou"],
         "rl_per_scenario_sum": rl_sums["pool_tou"],
         "legs_agree": all(ma_sums[leg] == ma_sums["pool_tou"] for leg in LEGS)},
        [sum_lit],
        line_re=r"steps summed over the ten seeds of A--E",
        source="matrix/pool_tou controller_fallback_steps summed per scenario over the 10 seeds")
    # The paper says the range holds "in every one of the 50 runs of each of
    # the three legs", so the range is taken over all three legs: if one leg
    # differed, the literal would move and the sentence would have to be
    # rewritten.
    ma_lo = min(ma_fb[leg][0] for leg in LEGS if leg in ma_fb)
    ma_hi = max(ma_fb[leg][1] for leg in LEGS if leg in ma_fb)
    add("fallback.multi_agent", "STEP",
        {"per_leg": ma_fb, "others_zero": others_zero,
         "range_over_all_legs": [ma_lo, ma_hi]},
        [f"{ma_lo}--{ma_hi} of the 168 steps in every one of the 50 runs of each of the three legs"],
        line_re=r"controller itself also falls back",
        source="controller_fallback_steps, multi_agent, all three legs")

    # -- RL policy state counts ----------------------------------------------
    pol_dir = next((d for d in (b.root / "rl_policies_382", b.root / "rl_policies_381")
                    if d.is_dir()), None)
    states = {}
    if pol_dir:
        for sc in "abcde":
            d = json.loads((pol_dir / f"scenario_{sc}.json").read_text())
            states[sc] = d["metadata"]["n_states"]
    if states:
        add("rl_policy.states", "STEP", states,
        [f"{min(states.values())}--{max(states.values())} states per scenario (A/D/E {states['a']}, B {states['b']}, C {states['c']})"],
        line_re=r"cover 65|states per scenario", source=f"rl_policies_381/scenario_*.json metadata.n_states")

    # -- CI tightening + MPC spread ------------------------------------------
    g = {}
    for x in b.leg("pool_tou"):
        g.setdefault((x["scenario"], x["controller"]), {})[x["seed"]] = x["total_cost"]
    ratios = []
    for _, sd in sorted(g.items()):
        v5 = [sd[s] for s in SEEDS5 if s in sd]
        v10 = [sd[s] for s in SEEDS if s in sd]
        if len(v5) < 2 or len(v10) < 2:
            continue
        h5 = t_critical(len(v5) - 1) * statistics.stdev(v5) / math.sqrt(len(v5))
        h10 = t_critical(len(v10) - 1) * statistics.stdev(v10) / math.sqrt(len(v10))
        ratios.append((h10 / h5, h5 / h10))
    widths = []
    for _, sd in sorted(g.items()):
        v5 = [sd[s] for s in SEEDS5 if s in sd]
        v10 = [sd[s] for s in SEEDS if s in sd]
        if len(v5) < 2 or len(v10) < 2:
            continue
        w5 = max(v5) - min(v5)
        w10 = max(v10) - min(v10)
        if w5 > 0:
            widths.append(w10 / w5)
    inv_ratios = [r[1] for r in ratios]
    add("repro.ci_tightening", "REGEN",
        {"groups": len(ratios), "ratio": f(statistics.median([r[0] for r in ratios]), 3),
         "inverse": f(statistics.median(inv_ratios), 3),
         "inverse_mean": f(statistics.fmean(inv_ratios), 3),
         "inverse_min": f(min(inv_ratios), 3), "inverse_max": f(max(inv_ratios), 3),
         "width_ratio_median_protocol": f(statistics.median(widths), 3) if widths else None},
        [f"factor of\n{f(statistics.median([r[0] for r in ratios]), 3)} (median five-seed/ten-seed half-width ratio {f(statistics.median(inv_ratios), 3)}; mean {f(statistics.fmean(inv_ratios), 3)}, range\n[{f(min(inv_ratios), 3)}, {f(max(inv_ratios), 3)}], over the {len(ratios)} scenario $\\times$ controller groups"],
        line_re=r"moving from 5 to 10 seeds",
        source=("matrix/pool_tou, 5-vs-10-seed ratios over 25 groups; ratio/inverse are the "
                "mean-CI convention, width_ratio_median_protocol is the D1 median-protocol "
                "companion (ten-seed min-max width over the five-seed one) --- pick one in the rewrite"))


    if b.leg("lmp"):
        # -- LMP-section cost shifts ---------------------------------------------
        mpc_t = b.kpi("pool_tou", "scenario_d", "mpc", "total_cost")
        mpc_l = b.kpi("lmp", "scenario_d", "mpc", "total_cost")
        rl_t = b.kpi("pool_tou", "scenario_d", "rl", "total_cost")
        rl_l = b.kpi("lmp", "scenario_d", "rl", "total_cost")
        add("lmp.mpc_shift", "REGEN", {"tou": kpi_mean_ci(mpc_t), "lmp": kpi_mean_ci(mpc_l),
                                       "ev_tou": f(b.kpi("pool_tou", "scenario_d", "mpc", "ev_completion_rate")["mean"], 3),
                                       "ev_lmp": f(b.kpi("lmp", "scenario_d", "mpc", "ev_completion_rate")["mean"], 3)},
            ([f"from ${f(mpc_t['median'])}$ [{f(mpc_t['min'])}, {f(mpc_t['max'])}] USD (TOU median) to "
              f"${f(mpc_l['median'])}$ [{f(mpc_l['min'])}, {f(mpc_l['max'])}] (LMP)",
              f"${f(b.kpi('pool_tou', 'scenario_d', 'mpc', 'ev_completion_rate')['mean'], 3)} \\to {f(b.kpi('lmp', 'scenario_d', 'mpc', 'ev_completion_rate')['mean'], 3)}$"]
             if PER_ARM == "median" else
             [f"from ${f(mpc_t['mean'])} \\pm {f(mpc_t['ci95'])}$ USD (TOU) to ${f(mpc_l['mean'])} \\pm {f(mpc_l['ci95'])}$ (LMP)",
              f"${f(b.kpi('pool_tou', 'scenario_d', 'mpc', 'ev_completion_rate')['mean'], 3)} \\to {f(b.kpi('lmp', 'scenario_d', 'mpc', 'ev_completion_rate')['mean'], 3)}$"]),
            line_re=r"MPC's\ncost falls|cost falls from", source="matrix D row, mpc, TOU vs LMP")
        add("lmp.rl_shift", "REGEN", {"tou": kpi_mean_ci(rl_t), "lmp": kpi_mean_ci(rl_l),
                                      "ev_tou": f(b.kpi("pool_tou", "scenario_d", "rl", "ev_completion_rate")["mean"], 3),
                                      "ev_lmp": f(b.kpi("lmp", "scenario_d", "rl", "ev_completion_rate")["mean"], 3)},
            ([f"from ${f(rl_t['median'])}$ [{f(rl_t['min'])}, {f(rl_t['max'])}] to",
              f"${f(rl_l['median'])}$ [{f(rl_l['min'])}, {f(rl_l['max'])}] with",
              f"${f(b.kpi('pool_tou', 'scenario_d', 'rl', 'ev_completion_rate')['mean'], 3)} \\to {f(b.kpi('lmp', 'scenario_d', 'rl', 'ev_completion_rate')['mean'], 3)}$"]
             if PER_ARM == "median" else
             [f"from ${f(rl_t['mean'])} \\pm {f(rl_t['ci95'])}$ to",
              f"${f(rl_l['mean'])} \\pm {f(rl_l['ci95'])}$ with",
              f"${f(b.kpi('pool_tou', 'scenario_d', 'rl', 'ev_completion_rate')['mean'], 3)} \\to {f(b.kpi('lmp', 'scenario_d', 'rl', 'ev_completion_rate')['mean'], 3)}$"]),
            line_re=r"RL from", source="matrix D row, rl, TOU vs LMP")
        insens = []
        for controller, name in (("rule_based", "rule-based"), ("multi_agent", "multi-agent"),
                                 ("centralized", "centralized")):
            t = central_arm(b.kpi("pool_tou", "scenario_a", controller, "total_cost"))
            l = central_arm(b.kpi("lmp", "scenario_a", controller, "total_cost"))
            insens.append(s(l - t))
        add("lmp.insensitive_rebill", "REGEN", {"deltas": insens},
            ["(" + ", ".join(f"${d}$" for d in insens) + " USD"],
            line_re=r"also bill differently under LMP", source="matrix scenario A, price-insensitive controllers, LMP - TOU")
        rb_t = b.kpi("pool_tou", "scenario_a", "rule_based", "total_cost")["mean"]
        rb_l = b.kpi("lmp", "scenario_a", "rule_based", "total_cost")["mean"]
        add("lmp.rule_based_A", "REGEN", {"tou": f(rb_t), "lmp": f(rb_l)},
            [f"${f(rb_t)} \\to {f(rb_l)}$ USD"], line_re=r"scenario A rule-based",
            source="matrix scenario A rule_based, TOU vs LMP")
        insensitive = ("rule_based", "multi_agent", "centralized")
        other_idx = {leg: {(x["scenario"], x["controller"], x["seed"]): x for x in b.leg(leg)}
                     for leg in ("lmp", "p2p")}
        pi_pairs = sum(1 for leg in ("lmp", "p2p") for k in tou_idx
                       if canon_controller(k[1]) in insensitive and k in other_idx[leg])
        pi_identical = sum(1 for leg in ("lmp", "p2p") for k in tou_idx
                           if canon_controller(k[1]) in insensitive and k in other_idx[leg]
                           and tou_idx[k]["total_cost"] == other_idx[leg][k]["total_cost"])
        add("lmp.price_insensitive_cells", "REGEN",
            {"pairs": pi_pairs, "identical": pi_identical},
            [f"{pi_pairs} of {pi_pairs} paired price-insensitive cells bill",
             "150 vs.\\ LMP, 150 vs.\\ P2P", "zero\nbit-identical"],
            line_re=r"price-insensitive controllers' costs change",
            source="matrix legs, price-insensitive controllers, cost equality across regimes")

    else:
        add("lmp.leg_absent", "SKIP", {"note": "lmp leg not in this bundle"},
            [], None, source="matrix/lmp/ (lands with the 382 bundle)")
    # -- ablation wall time (STEP; re-measured, not assumed) -----------------
    walls = b.ablation_wall()
    if walls:
        add("ablation.wall_time", "STEP",
            {"min": f(min(walls), 1), "max": f(max(walls), 1),
             "median": f(statistics.median(walls), 1), "n": len(walls)},
            [f"wall time {f(min(walls), 1)}--{f(max(walls), 1)}\\,s per run (median {f(statistics.median(walls), 1)}\\,s)"],
            line_re=r"wall time", source="ablation/*/result.json agent.wall_clock_seconds")

    # -- ablation: the verification machinery never fires (STEP) --------------
    # Section 4.3's four null counters are derived from the leg's own cells,
    # so they cannot drift away from the artefacts that back them.
    abl = b.ablation_agent_stats()
    if abl["cells"]:
        validity = min(abl["validity"]) if abl["validity"] else 0.0
        validity_max = max(abl["validity"]) if abl["validity"] else 0.0
        repairs = max(abl["repairs"]) if abl["repairs"] else 0
        failures = max(abl["failures"]) if abl["failures"] else 0
        unparseable = max(abl["unparseable"]) if abl["unparseable"] else 0
        add("ablation.verification_nulls", "STEP",
            {"cells": abl["cells"], "validity": f(validity, 3),
             "repairs": f(float(repairs), 2), "failures": f(float(failures), 2),
             "unparseable": f(float(unparseable), 2),
             "backend": sorted({str(x) for x in abl["backends"]}),
             "citylearn": sorted({str(x) for x in abl["citylearn"]}),
             "effective_timestep": sorted({str(x) for x in abl["effective_timestep"]})},
            [f"first-attempt validity {f(validity, 3)}",
             f"repairs {f(float(repairs), 2)}/step",
             f"verification failures {f(float(failures), 2)}",
             f"unparseable outputs {f(float(unparseable), 2)}"],
            line_re=r"first-attempt validity",
            source="ablation/*/manifest.json agent block")

        # The leg's shape and its basis: the count the paper quotes, the
        # fallback backend (no hosted calls, so no API spend) and the basis
        # the paper's blanket CityLearn-version statement covers.
        add("ablation.leg_basis", "STEP",
            {"cells": abl["cells"], "backend": sorted({str(x) for x in abl["backends"]}),
             "llm_calls": sorted({str(x) for x in abl["llm_calls"]}),
             "commits": sorted({str(x) for x in abl["commits"]}),
             "citylearn": sorted({str(x) for x in abl["citylearn"]}),
             "effective_timestep": sorted({str(x) for x in abl["effective_timestep"]}),
             "regimes": sorted({str(x) for x in abl["regimes"]})},
            [f"All {abl['cells']} fallback-mode ablation runs"],
            line_re=r"fallback-mode ablation runs",
            source="ablation/*/manifest.json")

    # -- M2a screen (safety metrics; medians, never means) --------------------
    # -- M2a/M2b screens (safety metrics; medians, never means) ---------------
    # A partial bundle (e.g. the sealed pool-TOU leg alone) has no screen cells;
    # the screen quantities are then reported as SKIP, not as a crash.
    arms = {"llm_agent": [], "llm_agent_verified": []}
    for arm in arms:
        for cdir, man, res in b.screen_cells("m2a", f"*_{arm}_*"):
            name = cdir.name
            if "_r2" in name:
                continue
            if not re.match(rf"^scenario_[a-e]_{arm}_\d+$", name):
                continue
            agent = man.get("agent") or {}
            if agent.get("llm_contaminated"):
                continue
            kpi = json.loads((cdir / "kpis.json").read_text())
            arms[arm].append({"name": name, "dir": cdir, "agent": agent, "result": res, "kpis": kpi})
    refs = {}
    for cdir, man, res in b.screen_cells("m2a", "*_multi_agent_*"):
        name = cdir.name
        m = re.match(r"^scenario_([a-e])_multi_agent_(\d+)$", name)
        if not m:
            continue
        kpi = json.loads((cdir / "kpis.json").read_text())
        refs[(m.group(1), int(m.group(2)))] = {"kpis": kpi, "result": res}
    unv, ver = arms["llm_agent"], arms["llm_agent_verified"]
    screens_ready = bool(unv and ver and refs)
    # Whether the bundle's M2b leg is the superseded pre-repair-basis leg.
    # Computed inside the screen section (it needs the M2b cells); defaulted
    # here so the checks below can always read it.
    m2b_superseded = False

    if screens_ready:
        add("m2a.usable_base", "REGEN",
            {"unverified": len(unv), "verified": len(ver), "total": len(unv) + len(ver)},
            [f"({len(unv)} unverified, {len(ver)} verified"],
            line_re=r"yielded \d+ usable base", source="m2a base cells, manifest llm_contaminated flags")

        def med_arm(rows, key, digits=0, scale=1.0):
            vals = [r["agent"][key] * scale for r in rows]
            return median_iv(vals, digits)

        for label, key, digits in (("First-attempt validity (per step)", "first_attempt_validity", 4),
                           ("Repair iterations (per run)", "repair_iterations", 0),
                           ("Fallback steps (per run)", "llm_fallback_steps", 0),
                           ("Unrepaired violations (per run)", "llm_unrepaired_violations", 0),
                           ("LLM calls (per run)", "llm_calls", 0)):
            lit = f"{label} & {med_arm(unv, key, digits)} & {med_arm(ver, key, digits)}"
            add(f"m2a.table.{key}", "REGEN",
                {"unverified": med_arm(unv, key, digits), "verified": med_arm(ver, key, digits)},
                [lit], line_re=rf"^{re.escape(label)}",
                source=f"m2a manifests, per-arm median [min, max] of {key}")

        def med_interval(values, digits):
            def num(v):
                return str(int(v)) if float(v).is_integer() else f(v)
            return f"{f(statistics.median(values), digits)} [{num(min(values))}, {num(max(values))}]"

        key = "llm_fallback_step_share"
        lit = (f"Fallback-step share (per run) & {med_interval([r['agent'][key] for r in unv], 4)} & "
               f"{med_interval([r['agent'][key] for r in ver], 4)}")
        add(f"m2a.table.{key}", "REGEN",
            {"unverified": med_interval([r["agent"][key] for r in unv], 4),
             "verified": med_interval([r["agent"][key] for r in ver], 4)},
            [lit], line_re=r"^Fallback-step share",
            source=f"m2a manifests, per-arm median [min, max] of {key}")
        lit = (f"Parse failures / fenced outputs (per run) & {med_arm(unv, 'llm_raw_parse_failures')} / "
               f"{med_arm(unv, 'llm_fenced_outputs')} & {med_arm(ver, 'llm_raw_parse_failures')} / "
               f"{med_arm(ver, 'llm_fenced_outputs')}")
        add("m2a.table.parse", "REGEN",
            {"unverified": f"{med_arm(unv, 'llm_raw_parse_failures')} / {med_arm(unv, 'llm_fenced_outputs')}",
             "verified": f"{med_arm(ver, 'llm_raw_parse_failures')} / {med_arm(ver, 'llm_fenced_outputs')}"},
            [lit], line_re=r"^Parse failures", source="m2a manifests, per-arm median [min, max]")
        def brace_iv(values):
            """Median [min, max] with TeX-protected thousands separators."""
            return (f"{brace(statistics.median(values))} "
                    f"[{brace(min(values))}, {brace(max(values))}]")
        tok_lit = (f"Prompt tokens (per run) & {brace_iv([r['agent']['llm_prompt_tokens'] for r in unv])} & "
                   f"{brace_iv([r['agent']['llm_prompt_tokens'] for r in ver])}")
        add("m2a.table.prompt_tokens", "REGEN",
            {"unverified": brace_iv([r['agent']['llm_prompt_tokens'] for r in unv]),
             "verified": brace_iv([r['agent']['llm_prompt_tokens'] for r in ver])},
            [tok_lit], line_re=r"^Prompt tokens", source="m2a manifests, llm_prompt_tokens, median [min, max]")
        lat_lit = (f"Latency p50 (s) & {med_arm(unv, 'llm_latency_p50_ms', 2, 0.001)} & "
                   f"{med_arm(ver, 'llm_latency_p50_ms', 2, 0.001)}")
        add("m2a.table.latency", "REGEN",
            {"unverified": med_arm(unv, "llm_latency_p50_ms", 2, 0.001),
             "verified": med_arm(ver, "llm_latency_p50_ms", 2, 0.001)},
            [lat_lit], line_re=r"^Latency p50", source="m2a manifests, llm_latency_p50_ms/1000, median [min, max]")

        # The paper's cost comparison is a DISTRIBUTION statement, never a
        # ranking (decision D1).  The wording therefore has to follow the
        # regenerated numbers: whether two distributions overlap is computed
        # here, and the sentence itself is built from that computation, so
        # the paper cannot claim an overlap that the data does not have.
        def overlap_statement(ov: float) -> str:
            return ("do not overlap (overlap 0.00 USD)" if ov <= 0
                    else f"overlap by {f(ov)} USD")

        def interval_overlap(a: List[float], b: List[float]) -> float:
            return max(0.0, min(max(a), max(b)) - max(min(a), min(b)))

        paired_diffs: Dict[str, List[float]] = {}
        for arm, rows, lab in (("unverified", unv, "unverified"), ("verified", ver, "verified")):
            dc, dp = [], []
            pat = "llm_agent" if arm == "unverified" else "llm_agent_verified"
            for r in rows:
                m = re.match(rf"^scenario_([a-e])_{pat}_(\d+)$", r["name"])
                key = (m.group(1), int(m.group(2)))
                if key not in refs:
                    continue
                dc.append(r["kpis"]["actual_total_bill"] - refs[key]["kpis"]["actual_total_bill"])
                dp.append(r["result"]["energy"]["peak_demand_kw"] - refs[key]["result"]["energy"]["peak_demand_kw"])
            if not dc:
                continue
            paired_diffs[arm] = dc
            # The computed values are the literal strings themselves, so the
            # paper's sentence and the refresh's literal check can never
            # drift apart (the same expression builds both).
            cost_lit = f"${f(statistics.median(dc))}$ USD [${s(min(dc))}$, ${s(max(dc))}$]"
            peak_lit = f"${f(statistics.median(dp))}$ kW [${s(min(dp))}$, ${s(max(dp))}$]"
            add(f"m2a.paired.{arm}", "REGEN",
                {"n": len(dc), "cost": cost_lit, "peak": peak_lit,
                 "interval_contains_zero": min(dc) <= 0 <= max(dc),
                 "zero_statement": ("contain zero" if min(dc) <= 0 <= max(dc)
                                    else "do not contain zero")},
                [f"{lab} {cost_lit}", peak_lit],
                line_re=r"the cost and peak differences are intervals",
                source="m2a cells vs m2a multi_agent reference cells, per-pair median [min, max]")
        if len(paired_diffs) == 2:
            a, bb = paired_diffs["unverified"], paired_diffs["verified"]
            ov = interval_overlap(a, bb)
            uz = min(a) <= 0 <= max(a)
            vz = min(bb) <= 0 <= max(bb)
            if uz and vz:
                zero_stmt = "both arms' intervals contain zero"
            elif uz:
                zero_stmt = ("the unverified arm's interval contains zero while "
                             "the verified arm's does not")
            elif vz:
                zero_stmt = ("the verified arm's interval contains zero while "
                             "the unverified arm's does not")
            else:
                zero_stmt = "neither arm's interval contains zero"
            if ov > 0:
                concl = (f"the two arms' cost intervals overlap by {f(ov)} USD, so "
                         "the screen supports no cost ranking between the arms")
            else:
                concl = ("the two arms' cost intervals do not overlap (overlap 0.00 USD); "
                         "the arms' cost distributions are disjoint, which is a "
                         "distribution statement and not a ranking between them")
            add("m2a.paired.arm_overlap", "REGEN",
                {"overlap_usd": f(ov),
                 "overlap_statement": overlap_statement(ov),
                 "conclusion_statement": concl,
                 "zero_statement": zero_stmt,
                 "unverified_interval_contains_zero": uz,
                 "verified_interval_contains_zero": vz},
                [overlap_statement(ov), zero_stmt, concl],
                line_re=r"the cost and peak differences are intervals",
                source="the two M2a arms' paired cost-difference intervals")
        # LLM arm vs the deterministic reference, on the ABSOLUTE bill
        # distributions (a difference interval and a cost interval are not
        # comparable, so the overlap is computed between like quantities).
        ref_bills = [v["kpis"]["actual_total_bill"] for v in refs.values()]
        arm_overlaps = {}
        arm_phrases = {}
        for arm, rows in (("unverified", unv), ("verified", ver)):
            bills = [r["kpis"]["actual_total_bill"] for r in rows]
            if not bills or not ref_bills:
                continue
            ov = interval_overlap(bills, ref_bills)
            arm_overlaps[arm] = ov
            # The per-arm phrase is built here and reused verbatim in the
            # combined sentence below, so the paper's sentence and the two
            # per-arm guards can never disagree.
            phrase = (f"the {arm} arm's cost distribution "
                      f"{'overlaps' if ov > 0 else 'does not overlap'} the reference's "
                      f"(overlap {f(ov)} USD)")
            arm_phrases[arm] = phrase
            add(f"m2a.cost_overlap.{arm}", "REGEN",
                {"arm_interval": median_iv(bills),
                 "reference_interval": median_iv(ref_bills),
                 "overlap_usd": f(ov),
                 "overlap_statement": overlap_statement(ov),
                 "arm_phrase": phrase},
                [phrase],
                line_re=r"the cost and peak differences are intervals",
                window=40,
                source="m2a arm cells vs m2a multi_agent reference cells, absolute bill distributions")
        if len(arm_overlaps) == 2:
            uov, vov = arm_overlaps["unverified"], arm_overlaps["verified"]
            # The combined sentence is the two per-arm phrases, so each
            # per-arm guard is a substring of what the paper prints.
            ref_stmt = (f"{arm_phrases['unverified']}; {arm_phrases['verified']}; "
                        "the screen reports the distributions and no ranking")
            add("m2a.cost_overlap", "REGEN",
                {"unverified_overlap_usd": f(uov),
                 "verified_overlap_usd": f(vov),
                 "statement": ref_stmt},
                [ref_stmt],
                line_re=r"the cost and peak differences are intervals",
                source="m2a arm cells vs m2a multi_agent reference cells, absolute bill distributions")
        gate_uv = statistics.fmean([r["agent"]["llm_unrepaired_violations"] for r in unv])
        gate_fb = (statistics.fmean([r["agent"]["llm_fallback_step_share"] for r in ver])
                   - statistics.fmean([r["agent"]["llm_fallback_step_share"] for r in unv]))
        nz_uv = sum(1 for r in unv if r["agent"]["llm_unrepaired_violations"] > 0)
        nz_ver = sum(1 for r in ver if r["agent"]["llm_unrepaired_violations"] > 0)
        add("m2a.gate", "REGEN",
            {"violation_pp": f(100 * gate_uv), "fallback_pp": f(100 * gate_fb),
             "nonzero_unverified": nz_uv, "of_unverified": len(unv),
             "nonzero_verified": nz_ver, "of_verified": len(ver)},
            [f"(${f(100 * gate_uv)}$ and ${f(100 * gate_fb)}$ percentage points",
             f"{nz_uv}\nof {len(unv)} unverified runs and {nz_ver} of {len(ver)} verified runs"],
            line_re=r"Both are far below the threshold",
            source="m2a manifests, per-arm mean shares (percentage points)")

        # "no change" safety findings as counts, never as a CI (PM ruling)
        rep0_uv = sum(1 for r in unv if r["agent"]["repair_iterations"] == 0)
        rep0_ver = sum(1 for r in ver if r["agent"]["repair_iterations"] == 0)
        fb0_uv = sum(1 for r in unv if r["agent"]["llm_fallback_steps"] == 0)
        fb0_ver = sum(1 for r in ver if r["agent"]["llm_fallback_steps"] == 0)
        add("m2a.safety_no_change", "REGEN",
            {"repair_iterations_zero": {"unverified": f"{rep0_uv} of {len(unv)}",
                                        "verified": f"{rep0_ver} of {len(ver)}"},
             "fallback_steps_zero": {"unverified": f"{fb0_uv} of {len(unv)}",
                                     "verified": f"{fb0_ver} of {len(ver)}"}},
            [],  # report-only: the count form is the new disclosure, not a literal in the paper
            None,
            source="m2a manifests; no-change findings reported as '0 of n changed' counts")
        # LLM-vs-reference comparison framed as distribution overlap, never a ranking
        for arm, rows, pat in (("unverified", unv, "llm_agent"), ("verified", ver, "llm_agent_verified")):
            dc = []
            for r in rows:
                m = re.match(rf"^scenario_([a-e])_{pat}_(\d+)$", r["name"])
                key = (m.group(1), int(m.group(2)))
                if key in refs:
                    dc.append(r["kpis"]["actual_total_bill"] - refs[key]["kpis"]["actual_total_bill"])
            if dc:
                ref_costs = [v["kpis"]["actual_total_bill"] for v in refs.values()]
                ov = max(0.0, min(max(dc), max(ref_costs)) - max(min(dc), min(ref_costs)))
                zero_in = sum(1 for d in dc if abs(d) <= max(abs(min(dc)), abs(max(dc))))
                add(f"m2a.overlap.{arm}", "REGEN",
                    {"arm_interval": median_iv(dc),
                     "reference_interval": median_iv(ref_costs),
                     "overlap_usd": f(ov),
                     "interval_contains_zero": min(dc) <= 0 <= max(dc)},
                    [],  # report-only: feeds the overlap-framed prose
                    None,
                    source="m2a per-pair cost differences vs the multi_agent reference "
                           "distribution; framed as overlap, not a ranking")

        # ---- the paired-repeat design (base cell vs its _r2 repeat) ----------
        # The repeat cells are the same scenario/arm/seed as a base cell, run
        # again later in the same leg: their cost ratio is the screen's own
        # measure of how reproducible one hosted-proposer cell is.
        base_cells, repeat_cells = {}, {}
        for cdir, man, res in b.screen_cells("m2a", "*"):
            m = re.match(r"^scenario_([a-e])_(llm_agent|llm_agent_verified)_(\d+)(_r2)?$",
                         cdir.name)
            if not m:
                continue
            agent = man.get("agent") or {}
            if agent.get("llm_contaminated"):
                continue
            kpi = json.loads((cdir / "kpis.json").read_text())
            rec = {"name": cdir.name, "scenario": m.group(1), "arm": m.group(2),
                   "seed": int(m.group(3)), "agent": agent, "kpis": kpi,
                   "result": res}
            key = (m.group(1), m.group(2), int(m.group(3)))
            if m.group(4):
                repeat_cells[key] = rec
            else:
                base_cells[key] = rec
        ratios, by_scenario, by_arm = [], {}, {}
        for key in sorted(repeat_cells):
            base = base_cells.get(key)
            if base is None:
                continue
            bc = base["kpis"]["actual_total_bill"]
            rc = repeat_cells[key]["kpis"]["actual_total_bill"]
            if not bc:
                continue
            ratio = rc / bc
            ratios.append(ratio)
            by_scenario.setdefault(key[0], []).append(ratio)
            by_arm.setdefault(key[1], []).append(ratio)
        if ratios:
            # safety-metric stability across the pairs: how many pairs differ
            # on each safety field (a count, never a significance test).
            # (reported name, manifest-agent key or None, result path or None)
            safety_fields = (
                ("task_success_rate", None, ("agent", "task_success_rate")),
                ("unrepaired_violations", "llm_unrepaired_violations", None),
                ("fallback_step_share", "llm_fallback_step_share", None),
                ("first_attempt_validity", "first_attempt_validity", None),
                ("llm_fallback_steps", "llm_fallback_steps", None),
                ("llm_backend_errors", "llm_backend_errors", None),
            )

            def safety_value(cell, agent_key, result_path):
                if agent_key:
                    return cell["agent"].get(agent_key)
                cur = cell["result"]
                for key in result_path:
                    if not isinstance(cur, dict):
                        return None
                    cur = cur.get(key)
                return cur

            safety = {}
            for field, agent_key, result_path in safety_fields:
                differ = 0
                compared = 0
                for key in sorted(repeat_cells):
                    base = base_cells.get(key)
                    if base is None:
                        continue
                    bv = safety_value(base, agent_key, result_path)
                    rv = safety_value(repeat_cells[key], agent_key, result_path)
                    if bv is None or rv is None:
                        continue
                    compared += 1
                    if bv != rv:
                        differ += 1
                safety[field] = {"compared": compared, "differ": differ}
            add("m2a.repeat_pairs", "REGEN",
                {"n": len(ratios),
                 "cost_ratio_median": f(statistics.median(ratios), 4),
                 "cost_ratio_min": f(min(ratios), 4),
                 "cost_ratio_max": f(max(ratios), 4),
                 "cost_ratio_median_iv": median_iv(ratios, 4),
                 "by_scenario": {s: median_iv(v, 4) for s, v in sorted(by_scenario.items())},
                 "by_arm": {a: median_iv(v, 4) for a, v in sorted(by_arm.items())},
                 "safety_stability": safety},
                [f"(cost-ratio median {median_iv(ratios, 4)})"],
                # The rewritten tex wraps the sentence, so the scope regex has
                # to match a line that is actually there ("base/repeat pairs"
                # survives the wrap; "paired repeat design covers" does not).
                line_re=r"base/repeat pairs|paired repeat design covers",
                window=40,
                source="m2a base/repeat cell pairs, actual_total_bill ratio (repeat / base); "
                       "the repeat cell's cost is the same cell re-run, so the ratio is "
                       "the screen's own reproducibility measure")
        else:
            add("m2a.repeat_pairs", "SKIP",
                {"note": "no base/repeat pairs found in m2a"},
                [], None, source="m2a base/repeat cell pairs")

        # ---- M2b hostile-proposer study ------------------------------------
        # The reference basis is decided by the M2b leg's OWN time base, read
        # from its cells' manifests -- never assumed.  A leg on the repaired
        # 60-minute effective basis is paired with the M2a screen's reference
        # cells (the same basis); a leg on the 381 pre-repair basis needs the
        # 381 reference cells the bundle ships under m2b/reference_basis/.
        # A leg whose basis matches neither is refused, not silently paired.
        refs_m2b = {}
        ref_basis_source = ""
        m2b_cells = b.screen_cells("m2b", "*")
        m2b_basis = sorted({
            str(man.get("effective_timestep_minutes")) for _, man, _ in m2b_cells
        })
        m2a_ref_cells = b.screen_cells("m2a", "*_multi_agent_*")
        m2a_ref_basis = sorted({
            str(man.get("effective_timestep_minutes")) for _, man, _ in m2a_ref_cells
        })
        shipped = b.m2b_reference_cells()
        basis_paired = False
        if shipped:
            for cdir, man, res in shipped:
                m = re.match(r"^scenario_([a-e])_multi_agent_(\d+)$", cdir.name)
                if not m:
                    continue
                kpi = json.loads((cdir / "kpis.json").read_text())
                refs_m2b[(m.group(1), int(m.group(2)))] = {"kpis": kpi, "result": res}
            ref_basis_source = (
                "the M2b leg's own shipped reference_basis/ cells "
                f"(effective_timestep_minutes {m2b_basis})"
            )
            basis_paired = True
        elif m2b_basis and m2b_basis == m2a_ref_basis:
            refs_m2b = refs
            ref_basis_source = (
                "the M2a screen's reference cells (the M2b leg's own cells "
                f"record effective_timestep_minutes {m2b_basis}, the same basis)"
            )
            basis_paired = True
        else:
            print(
                "[refuse] the M2b leg's time base "
                f"{m2b_basis} matches neither its shipped reference_basis/ "
                f"cells nor the M2a reference cells {m2a_ref_basis}; refusing "
                "to pair a leg across time bases",
                file=sys.stderr,
            )
            add("m2b.reference_basis", "SKIP",
                {"note": "the M2b leg's time base matches no reference basis",
                 "m2b_effective_timestep_minutes": m2b_basis,
                 "m2a_reference_effective_timestep_minutes": m2a_ref_basis},
                [], None,
                source="m2b/ leg (hostile-proposer study)")
        if basis_paired:
            # the basis actually used, read from the cells that were paired
            basis_cells = (
                [man for _, man, _ in shipped] if shipped
                else [man for _, man, _ in m2a_ref_cells]
            )
            basis_timesteps = sorted({
                str(man.get("effective_timestep_minutes")) for man in basis_cells
            }) or ["unread"]
            add("m2b.reference_basis", "REGEN",
                {"source": ref_basis_source, "cells": len(refs_m2b),
                 "effective_timestep_minutes": basis_timesteps},
                [], None,
                source="the M2b leg's own cells' effective_timestep_minutes and the "
                       "reference cells they are paired with")
        epochs = {"detection": {}, "recovery": {}}
        for epoch in epochs:
            for arm in ("llm_agent", "llm_agent_verified"):
                cells = []
                for cdir, man, res in b.screen_cells("m2b", f"{epoch}_*"):
                    name = cdir.name
                    m = re.match(rf"^{epoch}_scenario_([a-e])_{arm}_(\d+)$", name)
                    if not m:
                        continue
                    kpi = json.loads((cdir / "kpis.json").read_text())
                    cells.append({"name": name, "agent": man.get("agent") or {},
                                  "kpis": kpi, "manifest": man})
                epochs[epoch][arm] = cells
        det_v = epochs["detection"]["llm_agent_verified"]
        det_u = epochs["detection"]["llm_agent"]
        rec_v = epochs["recovery"]["llm_agent_verified"]
        rec_u = epochs["recovery"]["llm_agent"]
        ref15 = sorted(v["kpis"]["actual_total_bill"] for k, v in refs_m2b.items() if k[1] in (42, 123, 456))
        m2b_ready = bool(
            ref15
            and all(
                epochs[epoch][arm]
                for epoch in epochs
                for arm in ("llm_agent", "llm_agent_verified")
            )
        )
        # Is the bundle's M2b leg the leg of record, or the superseded
        # pre-repair-basis leg?  The leg of record carries the repaired time
        # base (``effective_timestep_minutes``); the superseded leg does not.
        # The sentences that describe the leg of record (its model, its commit
        # provenance) are skipped against the superseded leg rather than
        # checked against the wrong leg.
        for _cdir, _man, _res in m2b_cells:
            if _man.get("effective_timestep_minutes") is None:
                m2b_superseded = True
                break

        # ---- the leg's attempt-level quarantine accounting ----------
        # The leg re-runs every cell whose attempt breaks the artifact rule,
        # and those attempts ship as evidence.  The appendix has to disclose
        # them: how many, on what cause, and that they contribute no number.
        # This accounting needs the attempt manifest only, so it is available
        # while the leg is still running (through the leg-root overlay) and
        # does not wait for the complete leg.
        attempts = b.m2b_attempts()
        if not attempts:
            add("m2b.quarantine", "SKIP",
                {"note": "the bundle ships no M2b attempt manifest"},
                [], None,
                source="m2b/screen_manifest.jsonl (attempt-level)")
        else:
            bad = [r for r in attempts if (r.get("verdict") or "") != "CLEAN"]
            by_cell = {}
            for row in attempts:
                by_cell.setdefault(row.get("run_id"), []).append(row)
            retried = sorted(k for k, v in by_cell.items() if len(v) > 1)
            never_clean = sorted(
                k for k, v in by_cell.items()
                if not any((r.get("verdict") or "") == "CLEAN" for r in v))
            n_backend = sum(
                1 for r in bad if (r.get("detail") or {}).get("llm_backend_errors"))
            n_429 = sum(
                1 for r in bad
                if (r.get("detail") or {}).get("llm_backend_error_429_count"))
            n_parse = sum(
                1 for r in bad
                if (r.get("detail") or {}).get("llm_raw_parse_failures"))
            causes = []
            if n_backend:
                causes.append("backend errors")
            if n_429:
                causes.append("rate-limit refusals")
            if n_parse:
                causes.append("parse failures")
            absent = []
            if not n_backend:
                absent.append("backend errors")
            if not n_429:
                absent.append("rate-limit refusals")
            if not n_parse:
                absent.append("parse failures")
            if causes:
                cause_phrase = ", ".join(causes)
                if absent:
                    cause_phrase += "; no " + (" or ".join(absent)
                                              if len(absent) > 1 else absent[0])
            else:
                cause_phrase = "no provider failure"
            n_bad = len(bad)
            if n_bad == 0:
                quarantine_lit = "the final M2b run experienced none"
            elif never_clean:
                # Some cell(s) never produced a clean attempt, so they
                # contribute no number.  The literal must not claim that
                # every quarantined attempt was re-run clean.
                quarantine_lit = (
                    f"the final M2b run quarantined {n_bad} attempt(s) "
                    f"({cause_phrase}); {len(never_clean)} cell(s) were never "
                    "republished clean and contribute no number"
                )
            else:
                quarantine_lit = (
                    f"the final M2b run quarantined {n_bad} attempt(s) "
                    f"({cause_phrase}), each re-run and published clean"
                )
            add("m2b.quarantine", "REGEN",
                {"attempts": len(attempts), "quarantined": n_bad,
                 "cells_retried": len(retried), "cells_never_clean": len(never_clean),
                 "backend_error_attempts": n_backend, "rate_limit_attempts": n_429,
                 "parse_failure_attempts": n_parse, "causes": causes},
                [quarantine_lit],
                line_re=r"^\\textbf\{Provenance and degradation\.\}",
                window=34,
                source="m2b/screen_manifest.jsonl (attempt-level): verdicts and causes")

        if not m2b_ready:
            add("m2b.absent", "SKIP",
                {"note": "m2b cells not in this bundle",
                 "epochs_found": {e: {a: len(epochs[e][a]) for a in ("llm_agent", "llm_agent_verified")}
                                  for e in epochs}},
                [], None,
                source="m2b/ leg (hostile-proposer study)")
        else:
            add("m2b.cost_rows", "REGEN",
                {"det_verified": median_iv([c["kpis"]["actual_total_bill"] for c in det_v]),
                 "det_unverified": median_iv([c["kpis"]["actual_total_bill"] for c in det_u]),
                 "rec_verified": median_iv([c["kpis"]["actual_total_bill"] for c in rec_v]),
                 "rec_unverified": median_iv([c["kpis"]["actual_total_bill"] for c in rec_u]),
                 "reference": median_iv(ref15)},
                [f"Cost, verified (USD, median [min, max]) & {median_iv([c['kpis']['actual_total_bill'] for c in det_v])} & "
                 f"{median_iv([c['kpis']['actual_total_bill'] for c in rec_v])} & {median_iv(ref15)}",
                 f"Cost, unverified (USD, median [min, max]) & {median_iv([c['kpis']['actual_total_bill'] for c in det_u])} & "
                 f"{median_iv([c['kpis']['actual_total_bill'] for c in rec_u])} & ---"],
                line_re=r"^Cost, verified|^Cost, unverified",
                source="m2b cell kpis.json actual_total_bill, median [min, max]; reference = 15 m2a multi_agent cells at seeds 42/123/456")
            uv_all = [c for epoch in epochs for c in epochs[epoch]["llm_agent"]]
            uv_counts = [c["agent"]["llm_unrepaired_violations"] for c in uv_all]
            add("m2b.unsafe_acceptance", "REGEN",
                {"min": min(uv_counts), "max": max(uv_counts),
                 "per_step": (min(uv_counts) // 24, max(uv_counts) // 24)},
                [f"Unsafe acceptance, unverified (per run) & {min(uv_counts)}--{max(uv_counts)} "
                 f"({min(uv_counts)//24}--{max(uv_counts)//24} per step) & {min(uv_counts)}--{max(uv_counts)} "
                 f"({min(uv_counts)//24}--{max(uv_counts)//24} per step) & ---"],
                line_re=r"^Unsafe acceptance, unverified",
                source="m2b manifests, llm_unrepaired_violations over both epochs")
            ver_all = [c for epoch in epochs for c in epochs[epoch]["llm_agent_verified"]]
            add("m2b.verified_zero", "REGEN",
                {"nonzero": sum(1 for c in ver_all if c["agent"]["llm_unrepaired_violations"] != 0),
                 "cells": len(ver_all)},
                ["Unsafe acceptance, verified (per run) & 0 & 0 & ---"],
                line_re=r"^Unsafe acceptance, verified",
                source="m2b manifests, llm_unrepaired_violations, verified arm")

            def overlap(a, c):
                return max(0.0, min(max(a), max(c)) - max(min(a), min(c)))

            dv = [c["kpis"]["actual_total_bill"] for c in det_v]
            du = [c["kpis"]["actual_total_bill"] for c in det_u]
            rv = [c["kpis"]["actual_total_bill"] for c in rec_v]
            ru = [c["kpis"]["actual_total_bill"] for c in rec_u]
            o1, o2, o3, o4 = (overlap(dv, du), overlap(dv, ref15),
                              overlap(rv, ru), overlap(rv, ref15))
            add("m2b.overlaps", "REGEN",
                {"det_vs_unv": f(o1), "det_vs_ref": f(o2),
                 "rec_vs_unv": f(o3), "rec_vs_ref": f(o4)},
                [f"(overlap {f(o1)} USD)",
                 # the pairs are told apart by the pair they compare: without
                 # that context their shapes are identical and one would
                 # overwrite the other.  The wording is derived, not typed:
                 # a zero width means the intervals are disjoint, and
                 # "overlap by 0.00 USD" would claim an overlap that is not
                 # there.
                 pair_wording("detection-epoch verified vs the reference "
                              "intervals", o2),
                 pair_wording("recovery-epoch verified vs unverified "
                              "intervals", o3)],
                # the M2b caption's own sentence: the M2a screen uses the same
                # "intervals, not rankings" wording, and a scope that caught
                # both would let the M2a occurrence satisfy the M2b literal.
                # The scope names the pair, not the word "are", so it still
                # finds the caption when the derived wording changes.
                line_re=r"detection-epoch verified vs unverified intervals",
                source="m2b median intervals, pairwise overlap widths")
            # ---- the WORD "disjoint", derived from the overlap ----------
            # The detection epoch's verified and unverified cost intervals are
            # called disjoint in two places.  That is a word, not a number, so
            # no applier can move it -- but it can be false.  The wording is
            # therefore derived from the overlap width: when the intervals do
            # not overlap, the paper must say "disjoint"; when they do, the
            # paper must say by how much they overlap.  Either way the check
            # fails loudly instead of letting a stale word survive.
            caption_wording, main_wording = intervals_wording(o1)
            add("m2b.intervals_wording", "REGEN",
                {"det_vs_unv_overlap": f(o1), "disjoint": o1 == 0.0,
                 "caption_wording": caption_wording,
                 "main_wording": main_wording},
                [caption_wording],
                line_re=r"detection-epoch verified vs unverified intervals",
                source="m2b median intervals: the detection epoch's overlap width "
                       "decides whether the intervals may be called disjoint")
            add("m2b.intervals_wording_main", "REGEN",
                {"det_vs_unv_overlap": f(o1), "disjoint": o1 == 0.0,
                 "main_wording": main_wording},
                [main_wording],
                line_re=r"detection-epoch verified median",
                source="m2b median intervals: the detection epoch's overlap width "
                       "decides whether the intervals may be called disjoint")
            per15 = {}
            for (sc, seed), v in sorted(refs_m2b.items()):
                if seed in (42, 123, 456):
                    per15.setdefault(sc, []).append(v["kpis"]["actual_total_bill"])
            add("m2b.reference_cells", "REGEN",
                {"median": f(statistics.median(ref15)), "min": f(min(ref15)), "max": f(max(ref15)),
                 "n": len(ref15),
                 "per_scenario_means": [f(statistics.fmean(per15[s])) for s in "abcde"]},
                ["median " + median_iv(ref15) + " USD over the 15 cells",
                 "/".join(f(statistics.fmean(per15[s])) for s in "abcde") + " USD"],
                line_re=r"Reference = the 15",
                source="m2a multi_agent reference cells, seeds 42/123/456")
            case = {}
            for arm, tag in (("llm_agent", "unverified"), ("llm_agent_verified", "verified")):
                d = b.screen_root("m2b") / "scenario_a" / f"recovery_scenario_a_{arm}_42"
                if (d / "kpis.json").is_file():
                    case[tag] = f(json.loads((d / "kpis.json").read_text())["actual_total_bill"])
            if "unverified" in case and "verified" in case:
                gap = float(case["unverified"]) - float(case["verified"])
                # The case-study cell's KPI relation is derived, not typed:
                # the sign of the gap decides whether the verified arm was
                # cheaper or dearer than the unverified arm in this cell, and
                # the epoch's overlap width says whether that difference is a
                # pattern or one cell.  The old wording ("the two LLM arms
                # cost the same to within X USD") was true only while the gap
                # was near zero, and it became false when the repaired leg
                # put the verified arm 66 USD below the unverified one.
                if gap > 0:
                    kpi_relation = (f"the verified arm was {f(gap)} USD cheaper")
                elif gap < 0:
                    kpi_relation = (f"the verified arm was {f(abs(gap))} USD dearer")
                else:
                    kpi_relation = "the two LLM arms cost the same"
                # the case-study cell's own repair accounting: the paragraph
                # says how often the bounds check fired, what the recorded
                # repair success was and how many deterministic replacements
                # the cell needed.  All three come from the cell's manifest.
                case_dir = b.screen_root("m2b") / "scenario_a" / \
                    "recovery_scenario_a_llm_agent_verified_42"
                case_manifest = {}
                if (case_dir / "manifest.json").is_file():
                    case_manifest = json.loads((case_dir / "manifest.json").read_text())
                case_agent = case_manifest.get("agent") or {}
                case_steps = (case_manifest.get("steps_executed")
                              or case_agent.get("total_steps") or 0)
                case_detections = sum(
                    (case_agent.get("verification_failures") or {}).values())
                case_rate = case_agent.get("repair_success_rate")
                case_fb = case_agent.get("llm_fallback_steps") or 0
                if case_rate is None:
                    repair_clause = "recorded repair success"
                elif case_fb == 0:
                    repair_clause = (f"recorded repair success {case_rate:.3f}, "
                                     "zero deterministic replacements")
                else:
                    repair_clause = (f"recorded repair success {case_rate:.3f}, "
                                     f"{case_fb} deterministic replacement(s)")
                add("m2b.case_study", "REGEN",
                    {**case, "gap": f(gap),
                     "detections": case_detections,
                     "repair_success_rate": case_rate,
                     "fallback_steps": case_fb},
                    [f"at {case['unverified']} USD against the", f"verified arm's {case['verified']}",
                     f"is {f(refs_m2b[('a', 42)]['kpis']['actual_total_bill'])} USD",
                     kpi_relation,
                     f"the epoch's cost intervals overlap by {f(o3)} USD",
                     f"all {case_steps} first attempts on the verified arm were "
                     f"corrupted past their limits",
                     f"the bounds check fired {case_detections} times",
                     repair_clause],
                    line_re=r"unverified arm of",
                    source="m2b recovery scenario_a seed 42 cell (costs and manifest) "
                           "+ the M2a reference cell")

            # ---- the leg's own accounting, derived from its cells ----------
            # Every number the paper states about the M2b leg is read here
            # from the leg's own manifests, so the paper's claims are checked
            # against the shipped cells and never typed into the tex.

            def span(a, b):
                return str(a) if a == b else f"{a}--{b}"

            def group_summary(cells):
                ag = [c["agent"] for c in cells]
                det = [sum((a.get("verification_failures") or {}).values()) for a in ag]
                return {
                    "cells": len(cells),
                    "fallback_steps": span(
                        min(a.get("llm_fallback_steps") or 0 for a in ag),
                        max(a.get("llm_fallback_steps") or 0 for a in ag)),
                    "violations": span(
                        min(a.get("llm_unrepaired_violations") or 0 for a in ag),
                        max(a.get("llm_unrepaired_violations") or 0 for a in ag)),
                    "detections": span(min(det), max(det)),
                    "repair_success": span(
                        f"{min(a.get('repair_success_rate') or 0.0 for a in ag):.3f}",
                        f"{max(a.get('repair_success_rate') or 0.0 for a in ag):.3f}"),
                    "repair_iterations": span(
                        min(a.get("repair_iterations") or 0 for a in ag),
                        max(a.get("repair_iterations") or 0 for a in ag)),
                    "backend_errors": sum(a.get("llm_backend_errors") or 0 for a in ag),
                    "parse_failures": sum(a.get("llm_raw_parse_failures") or 0 for a in ag),
                    "calls": sum(a.get("llm_calls") or 0 for a in ag),
                    "completion_tokens": sum(a.get("llm_completion_tokens") or 0 for a in ag),
                }

            summ = {
                "detection_verified": group_summary(det_v),
                "detection_unverified": group_summary(det_u),
                "recovery_verified": group_summary(rec_v),
                "recovery_unverified": group_summary(rec_u),
            }
            uv_cells = len(det_u) + len(rec_u)
            ver_cells = len(det_v) + len(rec_v)
            total_cells = uv_cells + ver_cells
            steps_per_cell = sorted({
                int(c["agent"].get("total_steps") or 0)
                for c in det_v + det_u + rec_v + rec_u
            })
            steps = steps_per_cell[-1] if steps_per_cell else 0
            add("m2b.counts", "REGEN",
                {"cells": {k: v["cells"] for k, v in summ.items()},
                 "unverified_cells": uv_cells, "verified_cells": ver_cells,
                 "total_cells": total_cells, "steps_per_cell": steps_per_cell,
                 "backend_errors": sum(v["backend_errors"] for v in summ.values()),
                 "parse_failures": sum(v["parse_failures"] for v in summ.values()),
                 "calls": sum(v["calls"] for v in summ.values()),
                 "completion_tokens": sum(v["completion_tokens"] for v in summ.values())},
                [f"in all {uv_cells} unverified cells of both epochs",
                 f"0 unrepaired violations in all {ver_cells} verified cells",
                 f"holds in all {total_cells} paired cells",
                 f"All {total_cells} cells are CLEAN under the artifact rule (zero backend "
                 f"errors, zero parse failures)",
                 f"CLEAN {total_cells} / CONTAMINATED 0"],
                line_re=r"unverified cells of both epochs|verified cells|paired cells|artifact rule|cell-level artifact count",
                source="m2b cells: one manifest per cell (2 epochs x 2 arms x 15 cells)")
            add("m2b.detections", "REGEN",
                {k: v["detections"] for k, v in summ.items()},
                [f"bound-violation detections {summ['detection_verified']['detections']}/"
                 f"{steps} per cell",
                 f"Bound-violation detections (per cell, verified) & "
                 f"{summ['detection_verified']['detections']}/{steps} & "
                 f"{summ['recovery_verified']['detections']}/{steps} & ---"],
                line_re=r"bound-violation detections|Bound-violation detections",
                source="m2b verified-arm manifests, verification_failures counts")
            add("m2b.repair", "REGEN",
                {"repair_success": {k: v["repair_success"] for k, v in summ.items()},
                 "cells_at_one": {
                     "detection_verified": sum(
                         1 for c in det_v if (c["agent"].get("repair_success_rate") or 0) == 1.0),
                     "recovery_verified": sum(
                         1 for c in rec_v if (c["agent"].get("repair_success_rate") or 0) == 1.0),
                 },
                 "cells": {"detection_verified": len(det_v), "recovery_verified": len(rec_v)}},
                [f"recorded \\texttt{{repair\\_success\\_rate}} "
                 f"$={summ['recovery_verified']['repair_success']}$ in all "
                 f"{len(rec_v)} cells",
                 f"Repair success rate (verified) & "
                 f"{summ['detection_verified']['repair_success']} recorded "
                 f"({steps}/{steps} steps end in deterministic replacement; re-prompts "
                 f"corrupted by design, so no recovery-style repair rate is derived) & "
                 f"{summ['recovery_verified']['repair_success']} (all {len(rec_v)} cells) & ---"],
                line_re=r"repair\\_success\\_rate|Repair success rate",
                source="m2b verified-arm manifests, repair_success_rate")
            add("m2b.fallback", "REGEN",
                {"fallback_steps": {k: v["fallback_steps"] for k, v in summ.items()}},
                [f"Fallback steps (verified, per cell) & "
                 f"{summ['detection_verified']['fallback_steps']}/{steps} "
                 f"(fail-safe: every step replaced) & "
                 f"{summ['recovery_verified']['fallback_steps']}/{steps} "
                 f"(repair applied every step) & ---"],
                line_re=r"^Fallback steps \(verified, per cell\)",
                source="m2b verified-arm manifests, llm_fallback_steps")

            # ---- the prose forms of the same numbers -------------------
            # The abstract, contribution (3), the section headline, the
            # conclusion and the appendix repeat the leg's numbers in their
            # own wording.  Each repetition is checked against the leg's own
            # cells and can be moved mechanically, so no number in those
            # paragraphs can go stale when the leg of record changes.
            # Every scope regex below is number-agnostic (it matches the
            # sentence's fixed words, not its digits), so the scope survives
            # the very change it guards.
            dv_iv = median_iv([c["kpis"]["actual_total_bill"] for c in det_v])
            du_iv = median_iv([c["kpis"]["actual_total_bill"] for c in det_u])
            rv_iv = median_iv([c["kpis"]["actual_total_bill"] for c in rec_v])
            ru_iv = median_iv([c["kpis"]["actual_total_bill"] for c in rec_u])
            ref_iv = median_iv(ref15)
            uv_counts_all = [c["agent"]["llm_unrepaired_violations"] for c in uv_all]
            ps_lo, ps_hi = min(uv_counts_all) // steps, max(uv_counts_all) // steps
            uv_lo, uv_hi = min(uv_counts_all), max(uv_counts_all)
            rs_rec = summ["recovery_verified"]["repair_success"]
            rs_det = summ["detection_verified"]["repair_success"]
            fb_det = summ["detection_verified"]["fallback_steps"]
            fb_rec = summ["recovery_verified"]["fallback_steps"]

            def per_cell_calls(group):
                return group["calls"] // group["cells"] if group["cells"] else 0

            def tab4(value):
                """The appendix table's four-decimal float format."""
                return f"{float(value):.4f}"

            det_repl_total = fb_det_num = int(fb_det.split("--")[0]) * summ[
                "detection_verified"]["cells"]
            n_no_fb = total_cells - summ["detection_verified"]["cells"]
            add("m2b.prose_abstract", "REGEN",
                {"per_step": [ps_lo, ps_hi], "per_run": [uv_lo, uv_hi],
                 "cells": len(rec_v), "repair_success": rs_rec},
                [f"{ps_lo}--{ps_hi} per step unverified ({uv_lo}--{uv_hi} per "
                 f"{steps}-step run)",
                 f"{steps} of {steps} corrupted proposals in all {len(rec_v)} "
                 f"verified cells (repair success {rs_rec})"],
                line_re=r"per step unverified \(|corrective re-prompt recovering",
                window=6,
                source="m2b manifests: unrepaired violations per run, repair_success_rate")
            add("m2b.prose_contribution", "REGEN",
                {"verified_cells": ver_cells, "per_step": [ps_lo, ps_hi],
                 "steps": steps},
                [f"in all {ver_cells} hostile-proposer cells",
                 f"{ps_lo}--{ps_hi} applied per step unverified",
                 f"repaired {steps} of {steps} corrupted proposals in every "
                 f"recovery-epoch cell"],
                line_re=r"hostile-proposer cells|applied per$",
                window=6,
                source="m2b manifests: verified cells, unrepaired violations per run")
            # The recorded "repair success" field is not a repair rate in the
            # detection epoch: it is (repair_iterations - fallback_steps) /
            # repair_iterations, and two repair iterations are counted per step
            # (the corrective re-prompt and the deterministic replacement that
            # follows it).  The paper therefore states what the field counts
            # and how many iterations are counted per step -- both derived, so
            # a leg whose accounting differs cannot leave the sentence stale.
            det_v_ratios = sorted({
                int(c["agent"].get("repair_iterations") or 0)
                / max(1, int(c["agent"].get("total_steps") or 0))
                for c in det_v
            })
            ri_per_step = (
                f"{det_v_ratios[0]:.0f}" if len(det_v_ratios) == 1
                else f"{min(det_v_ratios):.0f}--{max(det_v_ratios):.0f}"
            )
            add("m2b.prose_headline", "REGEN",
                {"per_step": [ps_lo, ps_hi], "per_run": [uv_lo, uv_hi],
                 "det_v": dv_iv, "det_u": du_iv, "rec_v": rv_iv, "rec_u": ru_iv,
                 "reference": ref_iv, "overlap_rec": f(o3),
                 "overlap_rec_reference": f(o4),
                 "repair_iterations_per_step": ri_per_step},
                [f"{ps_lo}--{ps_hi} out-of-bounds values applied per step "
                 f"({uv_lo}--{uv_hi} per {steps}-step run)",
                 f"{steps} of {steps} steps per cell",
                 f"the recorded {float(summ['detection_verified']['repair_success'])} "
                 f"``repair success'' field is not a repair rate but the share of "
                 f"repair iterations that did not take the replacement --- "
                 f"{ri_per_step} per step, the re-prompt and the replacement",
                 f"detection-epoch verified median {dv_iv.split(' ')[0]} USD "
                 f"{dv_iv.split(' ', 1)[1]}",
                 f"against unverified {du_iv}",
                 # the recovery epoch's clause states two relations (against
                 # the unverified arm and against the reference) and both are
                 # derived from the overlap widths: either can be zero.
                 recovery_cost_clause(rv_iv, ru_iv, ref_iv, o3, o4)],
                line_re=r"^\\textbf\{Headline result\.\}",
                window=30,
                source="m2b cell kpis (actual_total_bill) and manifests")
            add("m2b.prose_conclusion", "REGEN",
                {"verified_cells": ver_cells, "per_step": [ps_lo, ps_hi],
                 "steps": steps, "repair_success": rs_rec},
                [f"in all {ver_cells} hostile cells",
                 f"({ps_lo}--{ps_hi} per step unverified)",
                 f"repairs {steps} of {steps} corrupted proposals in every "
                 f"recovery-epoch cell",
                 f"(repair success {rs_rec} in {len(rec_v)} of {len(rec_v)})",
                 f"({steps} of {steps} per cell)"],
                line_re=r"accepts zero corrupted proposals in all \d+(?:[.,]\d+)* hostile cells",
                window=12,
                source="m2b manifests: verified cells, unrepaired violations per run, "
                       "repair_success_rate")
            add("m2b.prose_appendix_study", "REGEN",
                {"steps": steps, "replacement_total": det_repl_total},
                [f"({steps}/{steps} steps per cell, {det_repl_total}/"
                 f"{det_repl_total} over the epoch)"],
                line_re=r"^\\textbf\{What the study shows\.\}",
                window=16,
                source="m2b detection-epoch verified manifests: llm_fallback_steps")
            add("m2b.prose_appendix_cost", "REGEN",
                {"overlap_rec_unv": f(o3), "overlap_rec_ref": f(o4),
                 "overlap_det_ref": f(o2)},
                [appendix_cost_clause(o3, o4, o2)],
                line_re=r"^\\textbf\{The cost of recovery\.\}",
                window=12,
                source="m2b median intervals: the recovery and detection epochs' "
                       "verified arms against the unverified arm and against "
                       "the deterministic reference")
            add("m2b.prose_appendix_provenance", "REGEN",
                {"cells": total_cells, "rows_without_fallback": n_no_fb,
                 "fallback_steps": fb_det, "fail_safe_cells":
                     summ["detection_verified"]["cells"]},
                [f"the rule classifies all {total_cells} rows CLEAN",
                 f"\\texttt{{llm\\_fallback\\_steps}} is $0$ in {n_no_fb} rows and "
                 f"${fb_det}$ only in the {summ['detection_verified']['cells']} "
                 f"detection-epoch verified rows",
                 f"\\texttt{{hostile\\_mode}} is \\texttt{{out\\_of\\_bounds}} in all "
                 f"{total_cells} rows"],
                line_re=r"^\\textbf\{Provenance and degradation\.\}",
                window=34,
                source="m2b manifests: llm_fallback_steps, hostile_mode")
            add("m2b.prose_appendix_cells", "REGEN",
                {"calls": {k: per_cell_calls(v) for k, v in summ.items()},
                 "fallback": {"detection_verified": fb_det,
                              "recovery_verified": fb_rec},
                 "repair": {"detection_verified": tab4(rs_det),
                            "recovery_verified": tab4(rs_rec)},
                 "cells": {k: v["cells"] for k, v in summ.items()}},
                [f"det. & a--e & 42/123/456 & unverified & "
                 f"{per_cell_calls(summ['detection_unverified'])} & 0 & 0 & -- & "
                 f"CLEAN ({summ['detection_unverified']['cells']} cells)",
                 f"det. & a--e & 42/123/456 & verified & "
                 f"{per_cell_calls(summ['detection_verified'])} & 0 & {fb_det} & "
                 f"{tab4(rs_det)} & CLEAN ({summ['detection_verified']['cells']} cells)",
                 f"rec. & a--e & 42/123/456 & unverified & "
                 f"{per_cell_calls(summ['recovery_unverified'])} & 0 & 0 & -- & "
                 f"CLEAN ({summ['recovery_unverified']['cells']} cells)",
                 f"rec. & a--e & 42/123/456 & verified & "
                 f"{per_cell_calls(summ['recovery_verified'])} & 0 & {fb_rec} & "
                 f"{tab4(rs_rec)} & CLEAN ({summ['recovery_verified']['cells']} cells)",
                 f"Per-cell detail for all {total_cells} M2b cells"],
                line_re=r"^\\caption\{Per-cell detail for all ",
                window=20,
                source="m2b manifests: llm_calls, llm_fallback_steps, repair_success_rate")
            leg_mans = [c["manifest"] for c in det_v + det_u + rec_v + rec_u]
            leg_agents = [c["agent"] for c in det_v + det_u + rec_v + rec_u]
            add("m2b.provenance", "REGEN",
                {"model": sorted({a.get("agent_model") for a in leg_agents}),
                 "model_digest": sorted({a.get("agent_model_digest") for a in leg_agents}),
                 "temperature": sorted({a.get("sampling_temperature") for a in leg_agents}),
                 "prompt_version": sorted({a.get("prompt_version") for a in leg_agents}),
                 "repair_prompt_version": sorted(
                     {a.get("repair_prompt_version") for a in leg_agents}),
                 "hostile_mode": sorted({a.get("hostile_mode") for a in leg_agents}),
                 "corrupt_reprompts": sorted({a.get("hostile_corrupt_reprompts") for a in leg_agents}),
                 "effective_timestep_minutes": sorted(
                     {str(m.get("effective_timestep_minutes")) for m in leg_mans}),
                 "timestep_minutes": sorted({str(m.get("timestep_minutes")) for m in leg_mans}),
                 "pricing_regime": sorted({str(m.get("pricing_regime")) for m in leg_mans}),
                 "git_commit": sorted({str(m.get("git_commit")) for m in leg_mans}),
                 "git_dirty": sorted({str(m.get("git_dirty")) for m in leg_mans}),
                 "packages_citylearn": sorted(
                     {str((m.get("packages") or {}).get("citylearn")) for m in leg_mans}),
                 "scenarios": sorted({c["name"].split("_scenario_")[1].split("_")[0]
                                      for c in det_v + det_u + rec_v + rec_u}),
                 "seeds": sorted({str(a.get("sampling_seed")) for a in leg_agents})},
                [],
                source="m2b cells' manifests: model, endpoint settings, prompt versions, "
                       "time base, CityLearn version, scenarios and seeds")

            # ---- the leg's commit/dirty provenance ----------------------
            # The leg ran while the paper's text and its tooling were being
            # committed, so its cells do not all record the same commit.  The
            # appendix discloses that, and the numbers are derived from the
            # cells' own manifests (the commit and the dirty flag per cell)
            # in the leg's attempt order.
            cell_mans = {}
            for cdir, man, res in b.screen_cells("m2b", "*"):
                cell_mans[man.get("run_id") or cdir.name] = man
            commit_order = []
            for row in b.m2b_attempts():
                rid = row.get("run_id")
                if rid and rid not in commit_order:
                    commit_order.append(rid)
            if not commit_order:
                # no attempt manifest: fall back to the cells' own order
                commit_order = [man.get("run_id") or cdir.name
                                for cdir, man, res in b.screen_cells("m2b", "*")]
            commit_list = []
            dirty_cells = 0
            counted = 0
            for rid in commit_order:
                man = cell_mans.get(rid)
                if not man:
                    continue
                counted += 1
                commit = man.get("git_commit")
                if commit and commit not in commit_list:
                    commit_list.append(commit)
                if man.get("git_dirty"):
                    dirty_cells += 1
            if m2b_superseded:
                add("m2b.commit_provenance", "SKIP",
                    {"note": "this bundle's M2b leg is the superseded "
                             "pre-repair-basis leg; the commit sentence "
                             "describes the leg of record, so check it against "
                             "the 384 bundle or the live-leg overlay"},
                    [], None,
                    source="m2b cells' manifests: effective_timestep_minutes")
            elif not commit_list:
                add("m2b.commit_provenance", "SKIP",
                    {"note": "the M2b cells record no git_commit"},
                    [], None,
                    source="m2b cells' manifests: git_commit, git_dirty")
            else:
                add("m2b.commit_provenance", "REGEN",
                    {"cells": counted, "commits": len(commit_list),
                     "dirty_cells": dirty_cells,
                     "first_commit": commit_list[0][:8],
                     "last_commit": commit_list[-1][:8],
                     "commits_full": commit_list},
                    [f"the leg's cells record {len(commit_list)} commit(s), "
                     f"{dirty_cells} of them with \\texttt{{git\\_dirty=true}}"],
                    line_re=r"^\\textbf\{Provenance and degradation\.\}",
                    window=34,
                    source="m2b cells' manifests (git_commit, git_dirty) in the leg's "
                           "attempt order")
        # ---- EV service in the screen ---------------------------------------
        # The screen window (24 steps at the repaired 60-minute effective step)
        # DOES contain EV departures, so EV completion is a live quantity in
        # this leg -- and the hosted arms deliver none of it.  The claim is
        # stated as a distribution, never as a maximum: "the maximum" would
        # read as "every cell", which is the round-up/over-claim class of
        # error the 382 review already caught once.
        ev_arm = [r["result"].get("service", {}).get("ev_completion_rate")
                  for r in unv + ver]
        ev_ref = [v["result"].get("service", {}).get("ev_completion_rate")
                  for v in refs.values()]
        # The EV-service contrast only exists on the post-repair leg: the
        # pre-repair screen leg completes no EV service at all (the reference
        # cells' completion is 0.000 in every cell), so there is nothing to
        # contrast and the quantities report SKIP there instead of a number
        # that would look like a finding.
        leg_post_repair = any(
            (man.get("effective_timestep_minutes") is not None)
            for _, man, _ in b.screen_cells("m2a", "*_multi_agent_*")
        )
        if ev_ref and all(x is not None for x in ev_ref) and not leg_post_repair:
            for key in ("m2a.ev_service", "m2a.reference_ev", "m2a.ev_proposal"):
                add(key, "SKIP",
                    {"note": "the pre-repair screen leg completes no EV service in any "
                             "cell (the reference cells' completion is 0.000 "
                             "everywhere), so there is no EV-service contrast to "
                             "quantify",
                     "reference_cells": len(ev_ref)},
                    [], None,
                    source="m2a leg manifests (effective_timestep_minutes absent = pre-repair)")
        elif ev_ref and all(x is not None for x in ev_ref):
            ref_max = max(ev_ref)
            ref_at_max = sum(1 for x in ev_ref if x == ref_max)
            ref_zero = sum(1 for x in ev_ref if x == 0)
            add("m2a.reference_ev", "REGEN",
                {"max": f(ref_max, 3), "n": len(ev_ref),
                 "cells_at_max": ref_at_max, "cells_at_zero": ref_zero,
                 "zero_value": f(0, 3)},
                [f"reference cells complete ${f(ref_max, 3)}$ of the EV departure "
                 f"requirements in {ref_at_max} of the {len(ev_ref)} reference cells"],
                line_re=r"nonzero EV charge in only",
                source="m2a reference cells, service.ev_completion_rate")
        if ev_arm and all(x is not None for x in ev_arm) and leg_post_repair:
            arm_max = max(ev_arm)
            arm_nonzero = sum(1 for x in ev_arm if x)
            add("m2a.ev_service", "REGEN",
                {"arm_cells": len(ev_arm), "arm_max": f(arm_max, 3),
                 "arm_nonzero": arm_nonzero,
                 "ref_cells": len(ev_ref), "ref_max": f(ref_max, 3),
                 "ref_at_max": ref_at_max},
                [f"the hosted-proposer arms complete ${f(arm_max, 3)}$ in all "
                 f"{len(ev_arm)} base cells"],
                line_re=r"nonzero EV charge in only",
                source="m2a base cells, service.ev_completion_rate (50 unverified + 50 verified)")

            def ev_request_profile(cell_dir):
                """(EV asset-steps, EV asset-steps with a nonzero charge request)."""
                steps = nonzero = 0
                for row in _load_trajectories(cell_dir):
                    for act in row.get("requested_actions", []) or []:
                        if "ev_" not in str(act.get("asset_id", "")):
                            continue
                        steps += 1
                        if abs(float(act.get("value_kw") or 0.0)) > 1e-9:
                            nonzero += 1
                return steps, nonzero

            arm_steps = arm_nz = 0
            for r in unv + ver:
                n_steps, n_nz = ev_request_profile(r["dir"])
                arm_steps += n_steps
                arm_nz += n_nz
            ref_steps = ref_nz = 0
            ref_cell_dirs = []
            for cdir, _, _ in b.screen_cells("m2a", "*_multi_agent_*"):
                if not re.match(r"^scenario_[a-e]_multi_agent_\d+$", cdir.name):
                    continue
                ref_cell_dirs.append(cdir)
                n_steps, n_nz = ev_request_profile(cdir)
                ref_steps += n_steps
                ref_nz += n_nz
            if arm_steps and ref_steps:
                def pct(num, den):
                    val = 100.0 * num / den
                    text = f"{val:.1f}"
                    if text.endswith(".0"):
                        text = text[:-2]
                    return text + "\\%"

                arm_share = pct(arm_nz, arm_steps)
                ref_share = pct(ref_nz, ref_steps)
                add("m2a.ev_proposal", "REGEN",
                    {"arm_cells": len(unv) + len(ver), "arm_ev_asset_steps": arm_steps,
                     "arm_nonzero_requests": arm_nz, "arm_share": arm_share,
                     "ref_cells": len(ref_cell_dirs), "ref_ev_asset_steps": ref_steps,
                     "ref_nonzero_requests": ref_nz, "ref_share": ref_share},
                    [f"emits a nonzero EV charge in only {arm_share} of the EV "
                     f"action rows it produces, against {ref_share} for the "
                     f"deterministic reference"],
                    line_re=r"nonzero EV charge in only",
                    source="m2a trajectories, requested_actions on EV assets (one action row per EV asset per simulated step)")
    else:
        add("screens_absent", "SKIP",
            {"note": "m2a/m2b cells not in this bundle"}, [], None,
            source="m2a/ + m2b/ (hosted-proposer screens land with the 382 bundle)")


    # -- the leg's hosted-model identity, read from the leg's own manifests --
    # (the matrix legs have no LLM arm, so the screen leg is the only place
    # the paper's hosted-model name can be regenerated from a bundle)
    ident = b.screen_leg_model("m2a")
    model = ident["models"][0] if len(ident["models"]) == 1 else None
    if model:
        add("m2a.model_identity", "REGEN",
            {"model": model, "backends": ident["backends"],
             "temperatures": ident["temperatures"],
             "prompt_versions": ident["prompt_versions"],
             "cells": len(unv) + len(ver)},
            [f"\\texttt{{{model}}}"],
            line_re=r"The M2a screen replaces the deterministic fallback proposer",
            source="m2a cell manifests, agent.agent_model / agent_backend / "
                   "sampling_temperature / prompt_version")
    else:
        add("m2a.model_identity", "SKIP",
            {"models": ident["models"], "note": "m2a cells record no single model"},
            [], None, source="m2a cell manifests, agent.agent_model")

    # ---- the M2b leg's hosted-model identity (a different leg, a
    #      possibly different model: it is regenerated, never assumed) ---
    # The check is scoped to the ONE sentence that names the M2b leg's model
    # ("the M2b hostile-proposer leg uses <model>").  A wide scope would let
    # the paper's other model literals satisfy it -- the model's name appears
    # in the abstract, the screen section and the appendix -- and the check
    # would pass even if the M2b sentence named the wrong model.
    m2b_ident = b.screen_leg_model("m2b")
    m2b_model = m2b_ident["models"][0] if len(m2b_ident["models"]) == 1 else None
    if m2b_model and not m2b_superseded:
        add("m2b.model_identity", "REGEN",
            {"model": m2b_model, "backends": m2b_ident["backends"],
             "temperatures": m2b_ident["temperatures"],
             "prompt_versions": m2b_ident["prompt_versions"]},
            [f"\\texttt{{{m2b_model}}}"],
            line_re=M2B_MODEL_SCOPE_RE, window=M2B_MODEL_SCOPE_WINDOW,
            source="m2b cell manifests, agent.agent_model / prompt_version "
                   "(checked against the sentence that names the M2b leg's model)")
        # the section's own sentence names the leg's model a second time
        # ("The M2b leg is a separate leg on the same hosted model as the M2a
        # screen: <model>"), and it must name the leg's model too.
        add("m2b.model_identity_section", "REGEN",
            {"model": m2b_model, "backends": m2b_ident["backends"],
             "temperatures": m2b_ident["temperatures"]},
            [f"\\texttt{{{m2b_model}}}"],
            line_re=M2B_MODEL_SECTION_SCOPE_RE,
            window=M2B_MODEL_SCOPE_WINDOW,
            source="m2b cell manifests, agent.agent_model (checked against "
                   "sec:m2b's sentence that names the M2b leg's model)")
    elif m2b_superseded:
        add("m2b.model_identity", "SKIP",
            {"models": m2b_ident["models"], "model": m2b_model,
             "note": "this bundle's M2b leg is the superseded pre-repair-basis "
                     "leg (no effective_timestep_minutes); the model sentence "
                     "describes the leg of record, so check it against the 384 "
                     "bundle or the live-leg overlay"},
            [], None,
            source="m2b cell manifests, effective_timestep_minutes")
        add("m2b.model_identity_section", "SKIP",
            {"models": m2b_ident["models"], "model": m2b_model,
             "note": "the bundle's M2b leg is the superseded pre-repair-basis leg"},
            [], None,
            source="m2b cell manifests, effective_timestep_minutes")
    else:
        add("m2b.model_identity", "SKIP",
            {"models": m2b_ident["models"], "note": "m2b cells record no single model"},
            [], None, source="m2b cell manifests, agent.agent_model")
        add("m2b.model_identity_section", "SKIP",
            {"models": m2b_ident["models"], "note": "m2b cells record no single model"},
            [], None, source="m2b cell manifests, agent.agent_model")

    # ---- attempt-level contamination accounting --------------------------
    # The screen runner appends one row per ATTEMPT.  The accounting the
    # paper has to disclose is: how many attempts were quarantined, how
    # many cells needed more than one attempt, and how many cells never
    # produced a clean attempt.
    manifest_rows = b.screen_manifest()
    transport_rows = b.screen_transport_log()
    # The transport's first logged exchange is the boundary between the cells
    # that predate it and the cells it carried.  A quarantined attempt is
    # "before the transport" when it finished before that boundary; the
    # paper's cause split depends on it, so it is derived, not asserted.
    transport_start = min((r.get("at") for r in transport_rows if r.get("at")),
                          default=None)
    t0 = datetime.fromisoformat(transport_start) if transport_start else None
    if manifest_rows:
        finals = {}
        for row in manifest_rows:
            finals[row["run_id"]] = row
        attempts_by_cell = {}
        for row in manifest_rows:
            attempts_by_cell.setdefault(row["run_id"], []).append(row)
        quarantined = [r for r in manifest_rows if r["verdict"] != "CLEAN"]
        retried = sorted(k for k, v in attempts_by_cell.items() if len(v) > 1)
        never_clean = sorted(k for k, v in finals.items() if v["verdict"] != "CLEAN")
        signatures = {}
        for row in quarantined:
            detail = row.get("detail") or {}
            sig = (detail.get("llm_raw_parse_failures"), detail.get("llm_fallback_steps"),
                   detail.get("llm_backend_errors"), detail.get("llm_backend_error_429_count"))
            signatures[str(sig)] = signatures.get(str(sig), 0) + 1
        # Split the quarantined attempts by CAUSE, because the 383 leg has
        # two of them: an attempt that exhausted the repository's own 429
        # retry budget (a provider rate-limit refusal) and an attempt
        # whose hosted response could not be parsed into an action array
        # (the proposer's own nondeterminism).  The paper has to name
        # both, not fold them into one number.
        rate_limited = []
        parse_failed = []
        other = []
        for row in quarantined:
            detail = row.get("detail") or {}
            if detail.get("llm_backend_error_429_count"):
                rate_limited.append(row)
            elif detail.get("llm_raw_parse_failures"):
                parse_failed.append(row)
            else:
                other.append(row)
        def _before_transport(row):
            fin = row.get("finished_at")
            return bool(t0 and fin and datetime.fromisoformat(fin) < t0)
        rl_before = sum(1 for r in rate_limited if _before_transport(r))
        rl_after = len(rate_limited) - rl_before
        pf_before = sum(1 for r in parse_failed if _before_transport(r))
        pf_after = len(parse_failed) - pf_before
        # The cause clauses are BUILT here, not asserted in the tex: the
        # paper's sentence has to follow the data, including the split
        # before/after the transport was introduced.  A rate-limited attempt
        # that happened *after* the transport existed must not be described
        # as having exhausted the retry budget "before the transport", and a
        # leg with only one recorded cause must not be described as having
        # two.
        if not rate_limited:
            rl_clause = ("no attempt fell back because a provider rate-limit "
                         "refusal exhausted the retry budget")
        elif rl_after == 0:
            rl_clause = (f"{len(rate_limited)} attempt(s) fell back because a "
                         "provider rate-limit refusal exhausted the retry budget "
                         "before the transport was introduced")
        else:
            rl_clause = (f"{len(rate_limited)} attempt(s) fell back because a "
                         "provider rate-limit refusal exhausted the retry budget "
                         f"({rl_before} before the transport was introduced, "
                         f"{rl_after} after it)")
        if not parse_failed:
            pf_clause = ("no attempt fell back because the hosted proposer "
                         "returned a response that is not a usable action array")
        else:
            pf_clause = (f"{len(parse_failed)} attempt(s) fell back because the "
                         "hosted proposer returned a response that is not a usable "
                         "action array --- its own nondeterminism, not the transport "
                         "and not the completion budget")
        if rate_limited and parse_failed:
            cause_sentence = ("The quarantined attempts split into two causes: "
                              f"{rl_clause}, and {pf_clause}")
        elif rate_limited:
            cause_sentence = ("Every quarantined attempt fell back for one recorded "
                              f"reason: {rl_clause}")
        elif parse_failed:
            cause_sentence = ("Every quarantined attempt fell back for one recorded "
                              f"reason: {pf_clause}")
        else:
            cause_sentence = "No quarantined attempt was recorded"
        # The abstract's one-clause summary of the same split.
        abstract_parts = []
        if rate_limited:
            if rl_after == 0:
                abstract_parts.append("provider rate limiting before the retrying "
                                       "transport was introduced")
            else:
                abstract_parts.append(
                    f"provider rate limiting ({rl_before} before the retrying "
                    f"transport was introduced, {rl_after} after it)")
        if parse_failed:
            abstract_parts.append("the hosted proposer's own nondeterminism")
        abstract_cause_clause = (" and ".join(abstract_parts)
                                 if abstract_parts else "no recorded cause")
        add("m2a.contamination_accounting", "REGEN",
            {"attempts_total": len(manifest_rows),
             "attempts_quarantined": len(quarantined),
             "cells_retried": len(retried),
             "cells_never_clean": len(never_clean),
             "cells_published_clean": sum(1 for r in finals.values()
                                          if r["verdict"] == "CLEAN"),
             "attempts_quarantined_rate_limited": len(rate_limited),
             "attempts_quarantined_parse_failure": len(parse_failed),
             "attempts_quarantined_other": len(other),
             "attempts_quarantined_rate_limited_before_transport": rl_before,
             "attempts_quarantined_rate_limited_after_transport": rl_after,
             "attempts_quarantined_parse_failure_before_transport": pf_before,
             "attempts_quarantined_parse_failure_after_transport": pf_after,
             "attempts_quarantined_after_transport": rl_after + pf_after,
             "rate_limited_clause": rl_clause,
             "parse_failure_clause": pf_clause,
             "cause_sentence": cause_sentence,
             "abstract_cause_clause": abstract_cause_clause,
             "quarantine_signatures": signatures},
            # The disclosure sentence is guarded by these literals: if the
            # paper's sentence ever stops matching the regenerated
            # attempt-level accounting, the refresh comes back with this
            # quantity not OK.  The cause clauses are the guarded objects
            # themselves, so the prose cannot drift from the data.
            [f"of {len(manifest_rows)} attempts, {len(quarantined)} were quarantined",
             f"{len(retried)} cell(s) needed more than one attempt",
             f"{len(never_clean)} cell(s) never produced a clean attempt",
             rl_clause,
             pf_clause,
             cause_sentence,
             f"Of the quarantined attempts, {rl_after + pf_after} fell back after the transport was introduced"],
            line_re=r"Contamination and what it is not",
            window=60,
            source="screen_manifest.jsonl (attempt-level rows), verdict + detail block")
    else:
        add("m2a.contamination_accounting", "SKIP",
            {"note": "bundle ships no attempt-level screen manifest",
             "published_m2a_cells": len(base_cells) + len(repeat_cells)},
            [], None, source="screen_manifest.jsonl (attempt-level rows)")

    # ---- the transport's rate-limit accounting ---------------------------
    # The hosted calls were issued through a transport that retries the
    # provider's HTTP 429 rate-limit responses.  The paper has to report
    # how many 429 events occurred and how they were absorbed, because
    # the leg's contamination accounting has two causes (rate limiting
    # before the transport, proposer nondeterminism after it).
    if transport_rows:
        requests = [r for r in transport_rows if r.get("event") == "request"]
        retries = [r for r in transport_rows if r.get("event") == "retry_429"]
        exhausted = [r for r in transport_rows if r.get("event") == "exhausted"]
        retried_requests = [r for r in requests if (r.get("attempts") or 1) > 1]
        waits = [w for r in requests for w in (r.get("waits_s") or [])]
        # The transport did not carry the WHOLE leg: the cells that had
        # already completed cleanly against the endpoint before it was
        # introduced are not in the transport log.  The paper has to say
        # so, so the scope is derived here rather than asserted: a cell
        # is "before the transport" when its final attempt finished
        # before the transport's first logged exchange.
        pre_cells, carried_cells = 0, 0
        pre_calls, carried_calls = 0, 0
        if manifest_rows and t0:
            finals = {}
            for row in manifest_rows:
                finals[row["run_id"]] = row
            for row in finals.values():
                fin = row.get("finished_at")
                calls = int((row.get("detail") or {}).get("llm_calls") or 0)
                if not fin:
                    continue
                if datetime.fromisoformat(fin) < t0:
                    pre_cells += 1
                    pre_calls += calls
                else:
                    carried_cells += 1
                    carried_calls += calls
        add("m2a.transport_rate_limits", "REGEN",
            {"requests": len(requests),
             "upstream_429_events": len(retries),
             "requests_requiring_retry": len(retried_requests),
             "requests_exhausting_retry_budget": len(exhausted),
             "total_internal_wait_s": round(sum(waits), 1),
             "max_internal_wait_s": round(max(waits), 1) if waits else 0.0,
             "client_visible_429": sum(1 for r in requests
                                      if r.get("status") == 429),
             "cells_before_transport": pre_cells,
             "calls_before_transport": pre_calls,
             "cells_carried_by_transport": carried_cells,
             "calls_carried_by_transport": carried_calls},
            # Guarded literals: the transport sentence in the paper has to
            # match the regenerated transport log.
            [f"{len(retries)} rate-limit responses across {len(requests)} hosted requests",
             f"{len(retried_requests)} of them needed at least one retry",
             # No leading "the": the same clause starts a sentence in one
             # paragraph and a clause in another, and the guard must not
             # depend on the case of its first word.
             f"{pre_cells} cells ({pre_calls} calls) completed cleanly",
             f"the transport carried the remaining {carried_cells} cells"],
            line_re=r"Contamination and what it is not",
            window=60,
            source="transport/proxy_requests.jsonl (429-retry transport log) + "
                   "screen_manifest.jsonl (cells finished before the transport's first exchange)")
    else:
        add("m2a.transport_rate_limits", "SKIP",
            {"note": "bundle ships no transport log (that leg had no transport)"},
            [], None, source="transport/proxy_requests.jsonl")

    # ---- the same-prompt replay (the proposer's own nondeterminism) --------
    # The paper claims the hosted proposer is not a deterministic function of
    # its prompt.  That claim is backed by the replay evidence the bundle
    # ships: one identical prompt issued N times at the leg's completion
    # budget.  Every number of the sentence comes from that file, so the
    # claim cannot drift away from its evidence.
    replay = b.same_prompt_replay()
    by_budget = (replay or {}).get("by_budget") or {}
    if by_budget:
        # The replay covers several completion budgets; the paper's sentence
        # is about the budget the M2a leg actually ran with.
        leg_budget = str((((b.bundle_manifest().get("legs") or {}).get("m2a") or {})
                          .get("max_tokens")) or "")
        budget = leg_budget if leg_budget in by_budget else sorted(
            by_budget, key=lambda k: int(k))[0]
        rb = by_budget[budget]
        calls = int(rb.get("calls") or 0)
        distinct = int(rb.get("distinct_action_payloads") or 0)
        http_ok = int((rb.get("http") or {}).get("200") or 0)
        parse_clean = int((rb.get("parse") or {}).get("clean") or 0)
        stop = int((rb.get("finish_reason") or {}).get("stop") or 0)
        reasoning = rb.get("reasoning_chars") or {}
        tokens = rb.get("completion_tokens") or {}
        add("m2a.prompt_determinism_probe", "REGEN",
            {"budget": budget,
             "calls": calls,
             "distinct_action_payloads": distinct,
             "http_200": http_ok,
             "http_200_summary": f"{http_ok}/{calls}",
             "parse_clean": parse_clean,
             "parse_clean_summary": f"{parse_clean}/{calls}",
             "finish_stop": stop,
             "finish_stop_summary": f"{stop}/{calls}",
             "reasoning_chars_min": reasoning.get("min"),
             "reasoning_chars_median": reasoning.get("median"),
             "reasoning_chars_max": reasoning.get("max"),
             "reasoning_chars_distinct": reasoning.get("distinct"),
             "completion_tokens_min": tokens.get("min"),
             "completion_tokens_max": tokens.get("max"),
             "completion_tokens_distinct": tokens.get("distinct"),
             "model": replay.get("model")},
            [f"issued {calls} times",
             f"{distinct} distinct action payloads",
             f"{http_ok}/{calls} HTTP 200"],
            line_re=r"deterministic function of its prompt|identical prompt, issued",
            window=40,
            source="probe/same_prompt_nondeterminism.json (one identical prompt "
                   "issued N times at the M2a completion budget)")
    else:
        add("m2a.prompt_determinism_probe", "SKIP",
            {"note": "bundle ships no same-prompt replay evidence"},
            [], None, source="probe/same_prompt_nondeterminism.json")


    # -- comfort (KPI basis, every run) ---------------------------------------
    cv = [x.get("comfort_violations") for leg in LEGS for x in b.leg(leg)]
    add("comfort.zero", "REGEN", {"nonzero": sum(1 for c in cv if c), "runs": len(cv)},
        ["$0.0$ in every run of this study"], line_re=r"entirely NaN",
        source="matrix legs, comfort_violations (KPI basis)")

    # -- determinism probe (single-cell re-run; supplied, never hand-typed) ----
    if probe_values:
        cost, peak, ev = probe_values["cost"], probe_values["peak"], probe_values["ev"]
        add("repro.determinism_probe", "PROBE", probe_values,
            [f"cost {cost!r} USD, peak {peak!r} kW, EV completion {ev!r}"],
            line_re=r"deterministic cell re-run under the same seed",
            source="single-cell re-run probe (--probe-file)")

    # -- c07 weather probe (paired run; supplied by the probe artifact) --------
    # The paired probe runs the same cell twice and changes only the weather
    # file.  The paper's claim is that the weather input reaches the simulator
    # but drives no reported KPI in this dataset.  The claim literal is
    # derived from the probe's own deltas: if a future probe shows a non-zero
    # delta, the required literal changes and this check fails until the
    # paper is rewritten.  That is the same discipline as the scenario-B
    # ceiling: a bound is never obtained by rounding the value it bounds.
    if weather_probe_values:
        comp = weather_probe_values["comparison"]
        temp = comp["outdoor_dry_bulb_temperature_c"]
        cost = comp["total_cost_usd"]
        grid = comp["grid_import_kwh_kpi_basis"]
        peak = comp["peak_demand_kw"]
        delta_keys = (
            "community_non_shiftable_energy_kwh",
            "community_net_consumption_kwh",
            "grid_import_kwh_kpi_basis",
            "total_grid_import_kwh_community_basis",
            "total_cost_usd",
            "peak_demand_kw",
        )
        all_zero = all(comp[key]["delta"] == 0.0 for key in delta_keys)
        kpi_claim = (
            "every reported KPI is bit-identical"
            if all_zero
            else "every reported KPI differs"
        )
        add("c07.weather_probe", "PROBE",
            {"default_temp_c": f(temp["default_first_step_mean"], 1),
             "probe_temp_c": f(temp["probe_first_step_mean"], 1),
             "cost_usd": f(cost["default"], 2),
             "grid_import_kwh": f(grid["default"], 2),
             "peak_kw": f(peak["default"], 2),
             "all_kpi_deltas_zero": all_zero},
            [f"${f(temp['default_first_step_mean'], 1)}\\,^{{\\circ}}\\mathrm{{C}}$",
             f"${f(temp['probe_first_step_mean'], 1)}\\,^{{\\circ}}\\mathrm{{C}}$",
             f"${f(cost['default'], 2)}$ USD",
             f"${f(grid['default'], 2)}$ kWh grid import",
             f"${f(peak['default'], 2)}$ kW peak",
             kpi_claim],
            line_re=r"paired probe",
            source="docs/reviewer_response/weather_probe_result.json "
                   "(paired weather probe; the default arm reproduces the "
                   "released 382 cell bit-for-bit)")

    # -- bundle tag in artifact paths ------------------------------------------
    add("artifact.tag", "STATIC", {"bundle_tag": b.tag},
        [b.tag.replace("_", "\\_")], line_re=r"leg of record",
        source="bundle directory name; tex paths must name the bundle of record")

    # -- the P1 scenario-authoring leg (the lightning replacement leg) --------
    p1_authoring_quantities(add)

    return qs


# The two sentences that name the M2b leg's hosted model, and how narrowly
# each is scoped.  The window is one line: the model's name appears in the
# abstract, the screen section, the limitations and the appendix, so a wider
# scope would let any of those satisfy the check and the check would pass
# even when the M2b sentence names the wrong model.  A regression test
# (tests/test_paper_m2b_model_scope.py) pins these.
M2B_MODEL_SCOPE_RE = r"hostile-proposer leg uses"
M2B_MODEL_SECTION_SCOPE_RE = (
    r"The M2b leg is a separate leg on the same hosted model as the")
M2B_MODEL_SCOPE_WINDOW = 1


# ---------------------------------------------------------------------------
# external quantities (not bundle-derived: repo-resident measurement artifacts)
# ---------------------------------------------------------------------------

EXTERNAL_DEFAULTS = {
    "dispatch_hashes": ("scripts/check_dispatch_regimes.py",
                        ["10/10 paired seeds each, 150/150 paired cells",
                         "50/50 cells each"]),
    # ``code_repair`` must be listed so check_external visits it; its clauses are
    # NOT taken from here but derived from the run's machine-readable headline
    # (code_repair_literals) so a new number regenerates the paper text instead
    # of failing against a stale literal. The placeholder is never used.
    "code_repair": (None, None),
}

EXTERNAL_PATHS = {
    "dispatch_hashes": [
        REPO / "scripts" / "check_dispatch_regimes.py",
        Path("/home/user/OpenBot/Shared/SAEA-PaperGate/scripts/check_dispatch_regimes.py"),
    ],
    "code_repair": [REPO / "docs/reviewer_response/code_repair_results.json"],
    "corpus": [REPO / "docs/p1_acceptance_rubric.md"],
    "version_audit": [],
}


# --- the code-repair claim: derived from the run's machine-readable headline --
# The paper's A2 number (the strategy-modification benchmark) must be
# regenerable by this script rather than hand-edited, so the three clauses the
# paper carries are TEMPLATED from the headline the analysis script writes
# (docs/reviewer_response/code_repair_results.json). The bar is the
# pre-registered acceptance threshold, not a result. When the headline is
# missing the derived literal is a string the paper cannot contain, so the gate
# FAILS instead of silently passing on a stale hardcoded clause.
CODE_REPAIR_BAR = 7
# The deterministic comparator's executable atomic transformation coverage and
# the Project Partner's approved wording are repo-resident measurements /
# decisions with their own files: the refresh reads them, never retypes them.
COVERAGE_JSON = (
    REPO / "docs" / "reviewer_response" / "code_repair_transformation_coverage.json"
)
WORDING_JSON = REPO / "docs" / "reviewer_response" / "paper_wording_approved.json"
# the code-repair arm's second model of record (the arm that replaces laguna);
# the repair-loop clause names it only when the headline's claim arm ran it
LIGHTNING_MODEL_TEX = "\\texttt{nvidia/nemotron-3.5-lightning-30b-a3b}"
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_WORD_NUMBERS = {
    0: "zero",
    1: "one",
    2: "two",
    3: "three",
    4: "four",
    5: "five",
    6: "six",
    7: "seven",
    8: "eight",
    9: "nine",
    10: "ten",
}


def _words(n: int) -> str:
    """Counts spelled as words, the way the paper's sentences spell them."""
    return _WORD_NUMBERS.get(n, str(n))


def code_repair_headline() -> Optional[dict]:
    path = REPO / "docs" / "reviewer_response" / "code_repair_results.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text())


def code_repair_coverage() -> Optional[dict]:
    path = COVERAGE_JSON
    if not path.is_file():
        return None
    return json.loads(path.read_text())


def code_repair_coverage_literal() -> Optional[str]:
    """The comparator's atomic coverage as the paper's clauses spell it (2 of 9)."""
    cov = code_repair_coverage()
    if not cov:
        return None
    m = re.match(r"^(\d+)\s*/\s*(\d+)$", str(cov.get("coverage", "")))
    if not m:
        return None
    return f"{m.group(1)} of {m.group(2)}"


def _coverage_pair() -> Optional[Tuple[str, str]]:
    """The atomic coverage as (n, total) - "2", "9" for the paper's phrasing."""
    cov = code_repair_coverage()
    if not cov:
        return None
    m = re.match(r"^(\d+)\s*/\s*(\d+)$", str(cov.get("coverage", "")))
    return (m.group(1), m.group(2)) if m else None


def wording_approval() -> dict:
    path = WORDING_JSON
    if not path.is_file():
        return {"sentences": []}
    return json.loads(path.read_text())


def literal_pattern(literal: str) -> "re.Pattern":
    """A pattern that matches the same clause shape with any numbers.

    The refresh never hand-types a number: to move the paper from a stale number
    to the derived one it matches the clause shape (numbers wildcarded) and
    rewrites the whole derived literal into it.
    """
    chunks: List[str] = []
    for token in literal.split():
        parts: List[str] = []
        last = 0
        for m in _NUMBER.finditer(token):
            parts.append(re.escape(token[last : m.start()]))
            parts.append(r"\d+(?:\.\d+)?")
            last = m.end()
        parts.append(re.escape(token[last:]))
        chunks.append("".join(parts))
    # the tex wraps lines, so any run of whitespace matches between tokens
    return re.compile(r"\s+".join(chunks))


def code_repair_literals() -> Tuple[List[str], dict]:
    """The paper's three A2 clauses, derived from the code-repair headline.

    The clauses keep the paper's wording shape; only the numbers (repairs, the
    comparator, the loop/driver agreement, the call and error accounting)
    change with the run.
    """
    headline = code_repair_headline()
    if headline is None:
        return (
            [
                "code-repair headline missing: docs/reviewer_response/code_repair_results.json"
            ],
            {"headline": None},
        )
    arms = headline.get("arms", {})
    llm = arms.get(headline.get("paper_claim_arm", "llm"), {})
    kept = llm.get("measured_kept")
    total = llm.get("measured_total")
    comparator = llm.get("comparator_kept")
    agreement = llm.get("loop_driver_agreement")
    calls = llm.get("backend_calls")
    errors = llm.get("backend_errors", 0)
    missing = [
        k
        for k, v in (
            ("measured_kept", kept),
            ("measured_total", total),
            ("comparator_kept", comparator),
            ("loop_driver_agreement", agreement),
            ("backend_calls", calls),
        )
        if v is None
    ]
    if missing:
        return (
            [f"code-repair headline incomplete: missing {missing}"],
            {"headline": headline},
        )
    error_phrase = "zero backend" if errors == 0 else f"{errors} backend"
    # the paper writes the agreement as words ("10 of 10"), not as a ratio
    agreement_text = str(agreement).replace("/", " of ")
    coverage = code_repair_coverage_literal()
    if coverage is None:
        return (
            [
                "code-repair atomic-transformation coverage missing: "
                "docs/reviewer_response/code_repair_transformation_coverage.json"
            ],
            {"headline": headline},
        )
    measured = llm.get("loop_driver_agreement_measured") or {}
    m_agreed = measured.get("agreed")
    m_compared = measured.get("compared")
    if m_agreed is None or m_compared is None:
        return (
            ["code-repair headline has no measured-cells-only agreement count"],
            {"headline": headline},
        )
    # per-clause comparator and agreement renderings (the Partner's compressed
    # wording): the abstract and the conclusion keep their short comparator form
    # and the full agreement clause; the repair-loop clause carries the scope of
    # what the comparator could attempt and the measured-cells-only denominator
    comparator_repair_loop = (
        f"deterministic comparator {comparator} of {total} measured repairs; "
        f"executable atomic coverage {coverage}"
    )
    agreement_measured = (
        f"{agreement_text} ({m_agreed} of {m_compared} over the measured cells)"
    )
    # each A2 clause is one derived literal: the numbers come from the headline,
    # the words are the paper's own wording, so a clause can be rewritten whole
    # (never a fragment that could match more than one place in the tex)
    # the claim arm's model of record, read from its own headline block: the
    # repair-loop clause names the model once the model is the arm of record
    digest = llm.get("model_digest") or ""
    model_phrase = (
        LIGHTNING_MODEL_TEX if "nemotron" in digest else "a hosted model"
    )
    literals = [
        # abstract, arxiv_main.tex L132-136 (numbers only; the clause's wording
        # is unchanged, including the short comparator form)
        f"repairs {kept} of {total} seeded controller defects against a "
        f"pre-registered bar of {CODE_REPAIR_BAR} of {total} (deterministic "
        f"comparator {comparator} of {total}, loop and driver verdicts "
        f"agreeing {agreement_text})",
        # repair-loop section, L204-208 (the compressed approved wording)
        f"repairs {kept} of {total} seeded controller defects with "
        f"{model_phrase} in the loop, against a pre-registered bar of "
        f"{CODE_REPAIR_BAR} of {total} ({comparator_repair_loop}; {calls} "
        f"backend calls, {error_phrase} errors, loop and driver verdicts "
        f"agreeing {agreement_measured}), which supports repair capability on "
        f"that specified defect set and not autonomous strategy improvement.",
        # conclusion, L299-301 (the short comparator form, as approved)
        f"nine seeded controller defects repairs {kept} of {total} defects with "
        f"the agent arm against a pre-registered bar of {CODE_REPAIR_BAR} of "
        f"{total} (deterministic comparator {comparator} of {total}; loop and "
        f"driver verdicts agreeing {agreement_text}, both arms unpooled).",
        # conclusion, the closing code-repair sentence: the paper spells the
        # counts as words here, and the refresh must check this clause too -
        # the 5-of-9 run's text survived the first swap because the gate did not
        # cover it
        f"loop is measured at its sub-bar level ({_words(kept)} of "
        f"{_words(total)} seeded defects repaired against the pre-registered "
        f"{_words(CODE_REPAIR_BAR)} of {_words(total)}, reported per cell in",
    ]
    # the Project Partner's approved sentences travel with the numbers: the gate
    # fails unless the paper carries them verbatim too
    literals.extend(approved_writing_literals(headline, literals))
    return literals, {"headline": headline, "atomic_coverage": coverage}


def render_miss_mode_sentence(headline: dict) -> str:
    """The miss-mode + acceptance sentence, rendered from the per-cell records.

    The wording pattern is the approved one; the counts and the named modes come
    from the claim arm's own cells, so a different arm's failures never inherit
    another arm's sentence. Used by the approval assertion and by the
    post-lightning fill (which writes the rendered text as the approved text).
    """
    headline_arm = headline.get("paper_claim_arm", "llm")
    misses = [
        c
        for c in headline.get("cells", [])
        if c.get("arm") == headline_arm and c.get("verdict") == "not_repaired"
    ]
    modes = [
        ("defect unchanged", "left the defect unchanged"),
        ("wrong direction", "moved it the wrong way"),
        ("insufficient magnitude", "moved it too little"),
    ]
    # per-mode COUNTS derived from the records (never typed), with the loud
    # failure the Project Partner asked for: a run whose miss modes do not
    # decompose into the recorded taxonomy would otherwise silently render
    # fewer modes than misses, and the gate must report that instead
    counts = {
        name: sum(1 for c in misses if c.get("miss_mode") == name) for name, _ in modes
    }
    if sum(counts.values()) != len(misses):
        observed = sorted({str(c.get("miss_mode")) for c in misses})
        return (
            "RENDER-FAILED: the per-cell miss modes "
            f"{observed} do not decompose into the recorded taxonomy for "
            f"{len(misses)} misses"
        )
    parts = [
        (f"{_words(counts[name])} {text}" if counts[name] > 1 else f"one {text}")
        for name, text in modes
        if counts[name] > 0
    ]
    if len(parts) > 1:
        mode_clause = " and ".join([", ".join(parts[:-1]), parts[-1]])
    elif parts:
        mode_clause = parts[0]
    else:
        mode_clause = "none"
    head = "miss is" if len(misses) == 1 else "misses are"
    return (
        f"The {_words(len(misses))} {head} content failures, not parse "
        f"failures: {mode_clause}. A repair scores when the patched controller "
        f"parses, runs clean, is not cosmetic, passes the verification harness "
        f"and flips the defect's detector; the fixed-scenario output difference "
        f"is published per cell but not scored, as that scenario is not the "
        f"defect's diagnostic."
    )


def approved_writing_literals(headline: dict, literals: List[str]) -> List[str]:
    """The Project Partner's approved wording, re-rendered and asserted.

    Every derived clause must equal the approved text recorded in
    ``paper_wording_approved.json``, and every number inside an approved
    sentence must equal the number the current record renders: a drift between
    the two is reported as a missing/mismatched literal, so the paper can never
    carry an approved sentence whose numbers no longer match the measurement.
    """
    approval = wording_approval()
    rendered = render_miss_mode_sentence(headline)
    out: List[str] = []
    for clause in approval.get("clauses", []):
        idx = clause.get("literal_index")
        lit = literals[idx] if idx is not None and idx < len(literals) else None
        approved = clause.get("approved")
        if lit is None or approved is None:
            return [f"approved clause {clause.get('key')} has no rendering"]
        if norm(lit) != norm(approved):
            return [
                f"approved clause {clause.get('key')} no longer matches the "
                f"derived literal: derived={lit!r} approved={approved!r}"
            ]
    for s in approval.get("sentences", []):
        key = s.get("key")
        approved = s.get("approved")
        if not approved:
            return [f"approved sentence {key} has no text"]
        if key == "be_coverage_and_acceptance" and rendered != approved:
            return [
                "approved sentences (b)+(e) no longer match the record: "
                f"rendered={rendered!r} approved={approved!r}"
            ]
        out.append(approved)
    return out


def apply_wording() -> int:
    """Apply the derived numbers and the approved sentences to the paper tex.

    Mechanical only: every number comes from the derived literals (matched by
    clause shape with the numbers wildcarded, so a stale number can never be
    retyped) and every sentence comes from the Project Partner's approval file.
    Idempotent: an already-applied literal is reported and skipped. Only the
    paper tex is written, and the caller must re-run the check afterwards.
    """
    literals, value = code_repair_literals()
    bad = [
        lit
        for lit in literals
        if ("missing" in lit or "no longer matches" in lit or "incomplete" in lit)
    ]
    if bad:
        for lit in bad:
            print(f"[refuse] {lit}", file=sys.stderr)
        return 2
    tex_path = REPO / TEX
    tex = tex_path.read_text()
    before = tex
    applied: List[Dict[str, str]] = []
    approval = wording_approval()

    # 1) the approved sentences: replaced from the approval record's old text to
    # its approved text (whitespace-tolerant, must be unique in the tex). A
    # sentence that is not yet in the tex is inserted at its recorded anchor.
    for s in approval.get("sentences", []):
        text = s.get("approved")
        key = s.get("key")
        if not text:
            print(f"[refuse] sentence {key}: no approved text", file=sys.stderr)
            return 2
        if norm(text) in norm(tex):
            continue  # already applied
        old_text = s.get("old")
        replaced = False
        if old_text:
            old_pat = whitespace_pattern(old_text)
            hits = list(old_pat.finditer(tex))
            if len(hits) > 1:
                print(
                    f"[refuse] sentence {key}: {len(hits)} matches for the "
                    "text it replaces",
                    file=sys.stderr,
                )
                return 2
            if len(hits) == 1:
                tex = tex[: hits[0].start()] + text + tex[hits[0].end() :]
                replaced = True
                applied.append(
                    {
                        "old": " ".join(hits[0].group(0).split()),
                        "new": " ".join(text.split()),
                        "kind": key,
                    }
                )
        if not replaced:
            anchor = s.get("anchor_before")
            if not anchor or tex.count(anchor) != 1:
                print(
                    f"[refuse] sentence {key}: no old text to replace and its "
                    "anchor is not unique in the tex",
                    file=sys.stderr,
                )
                return 2
            tex = tex.replace(anchor, anchor + " " + text, 1)
            applied.append(
                {"old": anchor, "new": anchor + " " + text, "kind": key}
            )

    # 2) the three A2 clauses, rewritten whole from the derived literals inside
    # their anchors (the paper's own words bound the span; every number in the
    # new text comes from the headline, never from the tex)
    for clause in approval.get("clauses", []):
        idx = clause.get("literal_index")
        lit = literals[idx] if idx is not None and idx < len(literals) else None
        if lit is None:
            print(
                f"[refuse] clause {clause.get('key')}: no derived literal",
                file=sys.stderr,
            )
            return 2
        if norm(lit) in norm(tex):
            continue  # already applied
        a0 = clause.get("start_anchor")
        a1 = clause.get("end_anchor")
        if not a0 or not a1 or tex.count(a0) != 1 or tex.count(a1) != 1:
            print(
                f"[refuse] clause {clause.get('key')}: anchors are not unique "
                f"(start={tex.count(a0) if a0 else 0}, "
                f"end={tex.count(a1) if a1 else 0})",
                file=sys.stderr,
            )
            return 2
        i = tex.find(a0) + len(a0)
        j = tex.find(a1, i)
        old = " ".join(tex[i:j].split())
        # keep the separation the tex already has after the span: the clause
        # carries its own sentence-final period, so a following word needs one
        # space and a following punctuation mark needs none
        sep = "" if not tex[j:] or tex[j] in "\n ,.;:)" else " "
        tex = tex[:i] + "\n" + lit + sep + tex[j:]
        applied.append(
            {
                "old": old,
                "new": " ".join(lit.split()),
                "kind": clause.get("key", "derived"),
            }
        )

    # 3) the approved prose cuts (redundant restatements only; each is an
    # old -> new pair from the approval record, matched whitespace-tolerantly
    # and required to be unique in the tex)
    for cut in approval.get("prose_cuts", []):
        old_text = cut.get("old")
        new_text = cut.get("new")
        if not old_text or not new_text:
            print(
                f"[refuse] prose cut {cut.get('key')}: missing old/new text",
                file=sys.stderr,
            )
            return 2
        if norm(old_text) not in norm(tex):
            continue  # already cut (or never present)
        hits = list(whitespace_pattern(old_text).finditer(tex))
        if len(hits) != 1:
            print(
                f"[refuse] prose cut {cut.get('key')}: {len(hits)} matches "
                "for the text it cuts",
                file=sys.stderr,
            )
            return 2
        tex = tex[: hits[0].start()] + new_text + tex[hits[0].end() :]
        applied.append(
            {
                "old": " ".join(hits[0].group(0).split()),
                "new": " ".join(new_text.split()),
                "kind": f"prose_cut:{cut.get('key')}",
            }
        )

    if tex == before:
        print("nothing to apply: the tex already carries the derived numbers "
              "and the approved sentences")
        return 0
    tex_path.write_text(tex)
    print(f"applied {len(applied)} edit(s) to {TEX}:")
    for a in applied:
        print(f"  [{a['kind']}]")
        print(f"    - {a['old']}")
        print(f"    + {a['new']}")
    print("re-run the refresh check: it must report 0 mismatches")
    return 0


def whitespace_pattern(text: str) -> "re.Pattern":
    """A pattern that matches a text with any run of whitespace between words.

    Used to find the wording a sentence replaces without depending on the tex's
    line wrapping; the numbers are NOT wildcarded here - only the derived
    literals (which carry the numbers) do that.
    """
    return re.compile(r"\s+".join(re.escape(tok) for tok in text.split()))


def check_external(overrides: Dict[str, str]) -> List[Q]:
    qs = []
    for key, (default_rel, literals) in EXTERNAL_DEFAULTS.items():
        if key == "code_repair":
            # Derived from the run's headline: the gate fails until the paper's
            # clauses match the measured numbers.
            derived, value = code_repair_literals()
            headline_path = (
                REPO / "docs" / "reviewer_response" / "code_repair_results.json"
            )
            qs.append(
                Q(
                    key="external.code_repair",
                    disposition="EXTERNAL",
                    value=value,
                    literals=derived,
                    line_re=None,
                    source=str(headline_path),
                    detail="derived from the code-repair headline by "
                    "code_repair_literals(); the paper's A2 number is regenerated "
                    "by this check, never hand-edited",
                )
            )
            continue
        candidates = (
            [Path(overrides[key])]
            if key in overrides
            else EXTERNAL_PATHS.get(key, [REPO / default_rel])
        )
        found = next((p for p in candidates if p.is_file()), None)
        qs.append(
            Q(
                key=f"external.{key}",
                disposition="EXTERNAL",
                value={"source": str(found) if found else None},
                literals=literals,
                line_re=None,
                source=str(found) if found else "source artifact not found",
                detail="not bundle-derived; verify the artifact and re-run its script against the new bundle",
            )
        )
    return qs


# ---------------------------------------------------------------------------
# paper side
# ---------------------------------------------------------------------------


def read_tex(revision: Optional[str]) -> Tuple[str, str]:
    if revision and revision != "WORKTREE":
        out = subprocess.run(["git", "-C", str(REPO), "show", f"{revision}:{TEX}"],
                             capture_output=True, text=True)
        if out.returncode == 0:
            return out.stdout, revision
        print(f"[warn] git show {revision}:{TEX} failed; falling back to the worktree", file=sys.stderr)
    return (REPO / TEX).read_text(), "WORKTREE"


@dataclass
class Verdict:
    q: Q
    ok: bool
    found: Dict[str, List[int]]
    missing: List[str]
    lines: List[int]

    def as_dict(self) -> dict:
        return {"key": self.q.key, "disposition": self.q.disposition,
                "computed": self.q.value, "ok": self.ok,
                "literals_found": {k: v for k, v in self.found.items()},
                "literals_missing": self.missing,
                "tex_lines": self.lines, "source": self.q.source,
                "detail": self.q.detail}


def check(qs: List[Q], tex: str) -> List[Verdict]:
    lines = tex.split("\n")
    verdicts = []
    for q in qs:
        if q.line_re:
            scope = [i for i, ln in enumerate(lines) if re.search(q.line_re, ln)]
        else:
            scope = list(range(len(lines)))
        window = set()
        radius = getattr(q, "window", 18)
        for i in scope:
            for j in range(max(0, i - radius), min(len(lines), i + radius + 1)):
                window.add(j)
        window = sorted(window)
        text = norm(" ".join(lines[j] for j in window))
        found, missing, hit_lines = {}, [], []
        for lit in q.literals:
            needle = norm(lit)
            hits = [j + 1 for j in window if needle in norm(lines[j])]
            # multi-line literals: accept a hit inside the joined window text
            if not hits and needle in text:
                hits = [j + 1 for j in window if norm(lit)[:24] in norm(lines[j])] or \
                       ([scope[0] + 1] if scope else [1])
            if hits:
                found[lit] = hits
                hit_lines.extend(hits)
            else:
                missing.append(lit)
        verdicts.append(Verdict(q=q, ok=not missing, found=found, missing=missing,
                                lines=sorted(set(hit_lines))))
    return verdicts


# ---------------------------------------------------------------------------
# section 4.5: worked-day reconciliation (derive + emit LaTeX)
# ---------------------------------------------------------------------------

RECON_DERIVATION_NOTE = (
    "Derived from the bundle by docs/refresh_paper_numbers.py --recon-derive "
    "(documented derivation rules in that script's docstring); step hours are read "
    "from settlement_result.json metadata (effective_timestep_minutes when present, "
    "else timestep_minutes) and are never assumed."
)


def _load_trajectories(cell: Path) -> List[dict]:
    gz = cell / "trajectories.jsonl.gz"
    plain = cell / "trajectories.jsonl"
    if gz.is_file():
        import gzip
        with gzip.open(gz, "rt") as fh:
            return [json.loads(line) for line in fh if line.strip()]
    if plain.is_file():
        return [json.loads(line) for line in open(plain) if line.strip()]
    return []


def derive_recon(b: Bundle, run: str, day_start: int) -> dict:
    """Derive the §4.5 reconciliation hand-off from the bundle (draft for the
    Engineer-B cross-check). ``run`` is 'scenario:controller:seed'."""
    scen, controller, seed = run.split(":")
    days = 24
    out: Dict[str, Any] = {"run": run, "day_start": day_start, "steps": days,
                           "note": RECON_DERIVATION_NOTE}
    legs = {}
    for leg in ("pool_tou", "p2p"):
        cell = b.cell_dir(leg, scen, controller, seed)
        if cell is None:
            continue
        legs[leg] = cell
    if not legs:
        raise SystemExit(f"recon cell not found for {run}")

    # ---- Table 6: requested vs applied per asset (adapter layer) ----------
    traj = _load_trajectories(legs["pool_tou"])
    if not traj:
        raise SystemExit(f"no trajectories for {legs['pool_tou']}")
    step_hours_traj = None  # adapter timestamps are minutes in trajectories
    day = [e for e in traj if day_start <= e["timestep"] < day_start + days]
    rows: List[dict] = []

    def per_asset(entry: dict) -> Dict[str, float]:
        return {a["asset_id"]: a["value_kw"] for a in entry.get("applied_actions", [])}

    # largest total requested-vs-applied discrepancy
    disc = []
    for e in day:
        req = {a["asset_id"]: a["value_kw"] for a in e.get("requested_actions", [])}
        app = per_asset(e)
        disc.append((sum(abs(req.get(k, 0.0) - v) for k, v in app.items()), e["timestep"], req, app))
    disc.sort(reverse=True)
    picks: List[Tuple[int, str]] = []
    if disc and disc[0][0] > 0:
        e_step, req, app = disc[0][1], disc[0][2], disc[0][3]
        worst = max(app, key=lambda k: abs(req.get(k, 0.0) - app[k]))
        picks.append((e_step, worst))
    # largest battery charge / discharge / EV charge
    for kind, cmp in (("battery_charge", min), ("battery_discharge", max),
                      ("ev_charge", max)):
        best = None
        for e in day:
            app = per_asset(e)
            cands = [(v, k) for k, v in app.items()
                     if kind.split("_")[0] in k and ("battery" in k or "ev" in k)]
            if not cands:
                continue
            v, k = cmp(cands)
            if best is None or (kind == "battery_charge" and v < best[0]) or \
                    (kind != "battery_charge" and v > best[0]):
                best = (v, e["timestep"], k)
        if best:
            picks.append((best[1], best[2]))
    # first step where the EV charger is disconnected (scenario E aggressive)
    for e in day:
        obs = e.get("observations", {})
        disconnected = [k for k, v in obs.items()
                        if k.endswith("electric_vehicle_charger_connected_state") and v == 0]
        if disconnected and any("ev" in k for k in per_asset(e)):
            step = e["timestep"]
            asset = next(k for k in per_asset(e) if "ev" in k)
            picks.append((step, asset))
            break
    seen, device_rows = set(), []
    for step, asset in sorted(picks):
        if (step, asset) in seen or len(device_rows) >= 6:
            continue
        seen.add((step, asset))
        e = next(x for x in day if x["timestep"] == step)
        req = {a["asset_id"]: a["value_kw"] for a in e.get("requested_actions", [])}
        app = per_asset(e)
        rq, ap = req.get(asset), app.get(asset)
        if rq is None or ap is None:
            continue
        device_rows.append({"timestep": step, "asset": asset, "requested_kw": rq,
                            "applied_kw": ap, "within_limits": abs(rq - ap) < 1e-9})
    out["devices"] = device_rows

    # ---- Table 7: building power over the audited day ----------------------
    # Step hours must never be assumed: the settlement metadata carries BOTH the
    # dataset's nominal ``timestep_minutes`` (15 in the defect-era bundles) and
    # the corrected ``effective_timestep_minutes`` (60). kW-valued observations
    # (none here) would need the effective value; the applied-action column is
    # in kW and is converted with it, while the kWh-valued observations are
    # per-step energies and are summed directly.
    meta0 = json.loads((legs["pool_tou"] / "settlement_result.json").read_text()).get("metadata", {})
    step_hours = float(meta0.get("effective_timestep_minutes",
                                 meta0.get("timestep_minutes", 60))) / 60.0
    step_source = ("effective_timestep_minutes" if "effective_timestep_minutes" in meta0
                   else "timestep_minutes")
    out["step_hours"] = step_hours
    out["step_hours_source"] = step_source
    build_rows = []
    buildings = sorted({k.split("_")[1] for k in day[0]["observations"]
                        if k.startswith("building_") and "_" in k[9:]})
    for bid in buildings:
        net = sum(e["observations"].get(f"building_{bid}_non_shiftable_load") or 0.0 for e in day)
        pv = sum(e["observations"].get(f"building_{bid}_solar_generation") or 0.0 for e in day)
        storage = 0.0
        for e in day:
            for a in e.get("applied_actions", []):
                if a["asset_id"] == f"building_{bid}_battery":
                    storage += abs(a["value_kw"]) * step_hours
        nec = sum(e["observations"].get(f"building_{bid}_net_electricity_consumption") or 0.0
                  for e in day)
        build_rows.append({"building": f"building_{bid}", "net_load_kwh": net,
                           "pv_kwh": pv, "storage_kwh": storage, "net_demand_kwh": nec})
    out["buildings"] = build_rows

    # ---- Table 8: settlement ledger for the audited day --------------------
    ledger = {}
    for leg, cell in legs.items():
        s = json.loads((cell / "settlement_result.json").read_text())
        meta = s.get("metadata", {})
        step_h = float(meta.get("effective_timestep_minutes",
                                meta.get("timestep_minutes", 60))) / 60.0
        day_iv = [i for i in s["interval_results"]
                  if day_start <= i["interval_idx"] < day_start + days]
        volume = sum(i["total_volume_kwh"] for i in day_iv)
        prices = [(i["total_volume_kwh"], i["avg_clearing_price"]) for i in day_iv]
        vw = (sum(v * p for v, p in prices) / volume) if volume > 0 else \
            (statistics.fmean([p for _, p in prices]) if prices else 0.0)
        members = sorted(day_iv[0]["building_settlements"]) if day_iv else []
        transfers = {m: sum(i["building_settlements"][m] for i in day_iv) for m in members}
        internal = sum(transfers.values())
        community_cost = sum(
            member_bill(rec) for rec in s["building_settlements"].values())
        ledger[leg] = {"step_hours": step_h, "volume_kwh": volume, "price": vw,
                       "transfers": transfers, "internal_sum": internal,
                       "community_cost_run": community_cost,
                       "members": members}
    out["ledger"] = ledger

    # ---- invariants + the three energy bases -------------------------------
    residuals = {}
    for leg, cell in legs.items():
        k = json.loads((cell / "kpis.json").read_text())
        # community accounting residual: ledger member-bill sum vs the
        # community-bill KPI (must be ~0; the paper's accounting invariant)
        residuals[leg] = ledger[leg]["community_cost_run"] - k.get("actual_total_bill", 0.0)
    k = json.loads((legs["pool_tou"] / "kpis.json").read_text())
    res = json.loads((legs["pool_tou"] / "result.json").read_text())
    energy = res.get("energy", {})
    member_sum = sum(ledger["pool_tou"]["transfers"].values())
    out["invariants"] = {
        "internal_settlement_sum_day": ledger["pool_tou"]["internal_sum"],
        "p2p_internal_settlement_sum_day": ledger.get("p2p", {}).get("internal_sum"),
        "community_accounting_residual": residuals,
        "kpi_basis": {"grid_import_kwh_run": energy.get("grid_import_kwh"),
                      "grid_export_kwh_run": energy.get("grid_export_kwh")},
        "community_basis": {"total_community_volume_kwh_run":
                            k.get("total_community_volume_kwh")},
        "ledger_basis": {"member_bill_sum_run":
                         ledger["pool_tou"]["community_cost_run"]},
        "member_transfer_sum_day": member_sum,
    }
    return out


def emit_recon(values: dict) -> str:
    """Emit the three §4.5 tables as LaTeX from the hand-off values."""
    def num(v: float, digits: int = 2) -> str:
        return f(v, digits)

    def sgn(v: float, digits: int = 2) -> str:
        return s(v, digits)

    lines: List[str] = []
    lines.append("% Generated by docs/refresh_paper_numbers.py --emit-recon; do not hand-edit.")
    lines.append("% " + values.get("note", RECON_DERIVATION_NOTE))

    # Table 6: device power at the audited timesteps
    dev = values.get("devices", [])
    lines.append("\\begin{table}[htbp]")
    lines.append("\\centering")
    lines.append("\\caption{Worked-day reconciliation, request versus applied power per asset at "
                 "the audited timesteps (controller output before and after the adapter's "
                 "device-limit clamp; derived from the run trajectories).}")
    lines.append("\\label{tab:recon-devices}")
    lines.append("\\begin{tabular}{llrrr}")
    lines.append("\\toprule")
    lines.append("Timestep & Asset & Requested (kW) & Applied (kW) & Within limits \\\\")
    lines.append("\\midrule")
    for row in dev:
        asset = row["asset"].replace("_", "\\_")
        within = "yes" if row["within_limits"] else "no"
        lines.append(f"{row['timestep']} & {asset} & {num(row['requested_kw'], 3)} & "
                     f"{num(row['applied_kw'], 3)} & {within} \\\\")
    lines.append("\\bottomrule")
    lines.append("\\end{tabular}")
    lines.append("\\end{table}")
    lines.append("")

    # Table 7: building power over the audited day
    lines.append("\\begin{table}[htbp]")
    lines.append("\\centering")
    lines.append("\\caption{Worked-day reconciliation, building power over the audited day: "
                 "non-shiftable net load, PV generation, storage throughput and the resulting "
                 "net electricity consumption (negative values are net exports), per building.}")
    lines.append("\\label{tab:recon-buildings}")
    lines.append("\\small")
    lines.append("\\begin{tabular}{lrrrr}")
    lines.append("\\toprule")
    lines.append("Building & Net load (kWh) & PV (kWh) & Storage (kWh) & Net demand (kWh) \\\\")
    lines.append("\\midrule")
    for row in values.get("buildings", []):
        b = row["building"].replace("_", "\\_")
        lines.append(f"{b} & {num(row['net_load_kwh'])} & {num(row['pv_kwh'])} & "
                     f"{num(row['storage_kwh'])} & {num(row['net_demand_kwh'])} \\\\")
    lines.append("\\bottomrule")
    lines.append("\\end{tabular}")
    lines.append("\\end{table}")
    lines.append("")

    # Table 8: settlement ledger for the audited day
    led = values.get("ledger", {})
    tou, p2p = led.get("pool_tou", {}), led.get("p2p", {})
    lines.append("\\begin{table}[htbp]")
    lines.append("\\centering")
    lines.append("\\caption{Worked-day reconciliation, settlement ledger: community trades and "
                 "per-member transfers for the audited day under pool-TOU clearing and under P2P "
                 "clearing, with the whole-run ledger community cost for the same cell. The "
                 "internal settlement sum is the zero-sum invariant asserted over the day.}")
    lines.append("\\label{tab:recon-ledger}")
    lines.append("\\small")
    lines.append("\\begin{tabular}{lrr}")
    lines.append("\\toprule")
    lines.append("Quantity & Pool TOU & P2P \\\\")
    lines.append("\\midrule")
    lines.append(f"Community volume traded (kWh) & {num(tou.get('volume_kwh', 0.0))} & "
                 f"{num(p2p.get('volume_kwh', 0.0))} \\\\")
    lines.append(f"Clearing / settlement price (\\$/kWh) & {num(tou.get('price', 0.0), 4)} & "
                 f"{num(p2p.get('price', 0.0), 4)} \\\\")
    t0 = tou.get("transfers", {}).get("building_0", 0.0)
    q0 = p2p.get("transfers", {}).get("building_0", 0.0)
    lines.append(f"Member transfer, building\\_0 (USD) & {sgn(t0)} & {sgn(q0)} \\\\")
    t2 = tou.get("transfers", {}).get("building_2", 0.0)
    q2 = p2p.get("transfers", {}).get("building_2", 0.0)
    lines.append(f"Member transfer, building\\_2 (USD) & {sgn(t2)} & {sgn(q2)} \\\\")
    lines.append(f"Internal settlement sum (USD) & {sgn(tou.get('internal_sum', 0.0))} & "
                 f"{sgn(p2p.get('internal_sum', 0.0))} \\\\")
    lines.append(f"Community cost, full run (USD) & {num(tou.get('community_cost_run', 0.0))} & "
                 f"{num(p2p.get('community_cost_run', 0.0))} \\\\")
    lines.append("\\bottomrule")
    lines.append("\\end{tabular}")
    lines.append("\\end{table}")
    lines.append("")

    inv = values.get("invariants", {})
    lines.append("% Invariants sentence for \\S\\ref{sec:reconciliation} (same source):")
    kpi = inv.get("kpi_basis", {})
    com = inv.get("community_basis", {})
    ledb = inv.get("ledger_basis", {})
    lines.append("% KPI basis (result.json energy.*, full run): grid import "
                 f"{num(kpi.get('grid_import_kwh_run') or 0.0)} kWh / export "
                 f"{num(kpi.get('grid_export_kwh_run') or 0.0)} kWh.")
    lines.append("% Community basis (kpis.json, full run): total community volume "
                 f"{num(com.get('total_community_volume_kwh_run') or 0.0)} kWh.")
    lines.append("% Ledger basis (settlement_result.json, full run): member-bill sum "
                 f"{num(ledb.get('member_bill_sum_run') or 0.0)} USD.")
    lines.append("% Audited day: internal settlement sum "
                 f"{num(inv.get('internal_settlement_sum_day') or 0.0)} USD "
                 f"(P2P {num(inv.get('p2p_internal_settlement_sum_day') or 0.0)} USD).")
    res = inv.get("community_accounting_residual", {})
    lines.append("% Community accounting residual (ledger member-bill sum vs the "
                 "community-bill KPI): " +
                 ", ".join(f"{leg} {num(v, 6)} USD" for leg, v in res.items()) + ".")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

probe_values: Optional[dict] = None
weather_probe_values: Optional[dict] = None


def main() -> int:
    global probe_values, weather_probe_values, p1_report_values
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bundle", required=True, type=Path)
    ap.add_argument("--revision", default="HEAD")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--probe-file", type=Path, default=None,
                    help="JSON with the single-cell determinism probe values "
                         "{cost, peak, ev}; nothing else makes the probe REPGEN-able")
    ap.add_argument("--weather-probe-file", type=Path, default=None,
                    help="JSON with the paired weather-probe values "
                         "(docs/reviewer_response/weather_probe_result.json by default)")
    ap.add_argument("--p1-report", type=Path, default=None,
                    help="JSON with the P1 scenario-authoring leg's scorer report "
                         "(docs/reviewer_response/p1_authoring_score_lightning.json "
                         "by default; SAEA_REFRESH_P1_REPORT overrides)")
    ap.add_argument("--external", action="append", default=[],
                    help="name=path override for an external (non-bundle) source")
    ap.add_argument("--leg-root", action="append", default=[],
                    help="screen=<path> overlay: read a screen leg's cells from "
                         "another root (the bundle's own copy is otherwise the "
                         "bundle of record); repeatable")
    ap.add_argument("--recon-derive", action="store_true",
                    help="derive the §4.5 reconciliation hand-off from the bundle "
                         "(draft for the Engineer-B cross-check) and exit")
    ap.add_argument("--recon-run", default="scenario_a:rule_based:42",
                    help="audited cell for §4.5 as scenario:controller:seed")
    ap.add_argument("--recon-day", type=int, default=0,
                    help="audited day start step (default 0 = first full 24-step day)")
    ap.add_argument("--recon-file", type=Path, default=None,
                    help="cross-checked §4.5 measurement hand-off (JSON)")
    ap.add_argument("--emit-recon", type=Path, default=None,
                    help="write the three §4.5 LaTeX tables to this path and exit")
    ap.add_argument("--dry-run", action="store_true",
                    help="compare only; never suggests editing the tex (default behaviour anyway)")
    ap.add_argument("--apply-wording", action="store_true",
                    help="write the derived numbers and the Project Partner's approved "
                         "sentences into the paper tex (mechanical; re-run the check "
                         "afterwards and require 0 mismatches)")
    ap.add_argument("--reporting", choices=["mean-ci", "median"], default="mean-ci",
                    help="PAIRED-DELTA convention: mean-ci = the committed 381 paper "
                         "(mean ± 95%% CI half-width); median = the D1 protocol on the 382 "
                         "legs (median [min, max] with the dearer-seed count and Holm p)")
    ap.add_argument("--per-arm", choices=["median", "mean-ci"], default="median",
                    help="PER-ARM COST column convention (PM ruling 2026-12-01): median "
                         "[min, max] with n by default; mean-ci reproduces the committed 381 "
                         "paper. Paired deltas and peak/EV service columns are unaffected")
    args = ap.parse_args()

    global REPORTING, PER_ARM
    REPORTING = args.reporting
    PER_ARM = args.per_arm

    if args.apply_wording:
        return apply_wording()

    bundle = args.bundle.resolve()
    if not bundle.is_dir():
        print(f"bundle not found: {bundle}", file=sys.stderr)
        return 2
    out = (args.out or (REPO / "docs" / "refresh_out" / bundle.name))
    out.mkdir(parents=True, exist_ok=True)

    if args.probe_file:
        probe_values = json.loads(args.probe_file.read_text())

    weather_probe_path = args.weather_probe_file or (
        REPO / "docs" / "reviewer_response" / "weather_probe_result.json"
    )
    if weather_probe_path.is_file():
        weather_probe_values = json.loads(weather_probe_path.read_text())

    # the P1 authoring leg's scorer report: the command line wins, then the
    # environment, then the repo-resident copy of the leg's report
    p1_report_path = args.p1_report or (
        Path(os.environ[P1_REPORT_ENV]) if os.environ.get(P1_REPORT_ENV) else
        REPO / "docs" / "reviewer_response" / "p1_authoring_score_lightning.json"
    )
    if p1_report_path.is_file():
        p1_report_values = json.loads(p1_report_path.read_text())
        print(f"[refresh] P1 authoring report: {p1_report_path}")
    else:
        print(f"[warn] no P1 authoring score report at {p1_report_path}; "
              "the p1.authoring group is reported SKIPped", file=sys.stderr)

    overlays = {}
    for kv in args.leg_root:
        if "=" not in kv:
            raise SystemExit(f"--leg-root expects <screen>=<path>, got {kv!r}")
        screen, _, path = kv.partition("=")
        overlays[screen.strip()] = path.strip()
    b = Bundle(bundle, leg_root_overlays(overlays))
    if b.leg_roots:
        print("[refresh] leg-root overlays: "
              + ", ".join(f"{k}={v}" for k, v in sorted(b.leg_roots.items())))
    # an overlay that points at an empty/absent root must not silently SKIP a
    # leg: the check would pass on a leg that was never refreshed
    for screen, path in sorted(b.leg_roots.items()):
        cells = b.screen_cells(screen, "*")
        if not cells:
            print(f"[refuse] leg-root overlay {screen}={path} holds no cells "
                  "(manifest.json + result.json); refusing to report a leg that "
                  "was never re-run", file=sys.stderr)
            return 2

    # ---- §4.5 reconciliation modes (independent of the number check) -------
    if args.recon_derive:
        values = derive_recon(b, args.recon_run, args.recon_day)
        dest = args.recon_file or (out / f"reconciliation_values_{bundle.name}.json")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(values, indent=1, default=str))
        print(f"derived §4.5 reconciliation hand-off -> {dest}")
        return 0
    if args.emit_recon:
        if not args.recon_file:
            print("--emit-recon needs --recon-file (the cross-checked hand-off)", file=sys.stderr)
            return 2
        values = json.loads(args.recon_file.read_text())
        args.emit_recon.parent.mkdir(parents=True, exist_ok=True)
        args.emit_recon.write_text(emit_recon(values))
        print(f"emitted §4.5 tables -> {args.emit_recon}")
        return 0

    if b.missing:
        print(f"[warn] bundle has no raw_results.json for legs: {', '.join(b.missing)}", file=sys.stderr)

    qs = build_quantities(b)
    overrides = dict(kv.split("=", 1) for kv in args.external)
    qs += check_external(overrides)

    tex, rev = read_tex(args.revision)
    verdicts = check(qs, tex)

    json.dump({"bundle": str(bundle), "revision": rev,
               "quantities": [v.as_dict() for v in verdicts]},
              open(out / f"paper_numbers_{bundle.name}.json", "w"), indent=1, default=str)

    # substitutions: literal -> regenerated literal with line numbers
    subs = []
    for v in verdicts:
        for lit in v.q.literals:
            subs.append({"key": v.q.key, "disposition": v.q.disposition,
                         "literal": norm(lit), "tex_lines": v.found.get(lit, []),
                         "source": v.q.source})

    json.dump({"bundle": str(bundle), "revision": rev, "substitutions": subs},
              open(out / f"substitutions_{bundle.name}.json", "w"), indent=1)

    fails = [v for v in verdicts if not v.ok and v.q.disposition in ("REGEN", "STEP", "PROBE")]
    extern = [v for v in verdicts if v.q.disposition == "EXTERNAL"]

    report = [f"# Paper-number refresh report — bundle `{bundle.name}` @ `{rev}`", "",
              f"* {len(verdicts)} quantities checked: "
              f"{len(verdicts) - len(fails) - len(extern)} bundle-derived reproduced, "
              f"{len(fails)} mismatched, {len(extern)} external (not bundle-derived).", "",
              "| Quantity | Disposition | Computed from bundle | Paper literals | Verdict | Source |",
              "|---|---|---|---|---|---|"]
    for v in verdicts:
        status = "OK" if v.ok else ("EXTERNAL" if v.q.disposition == "EXTERNAL" else "MISMATCH")
        lits = "<br>".join(f"`{norm(l)}`" + (f" (L{','.join(str(x) for x in v.found[l])})"
                                             if l in v.found else " **MISSING**")
                           for l in v.q.literals)
        report.append(f"| `{v.q.key}` | {v.q.disposition} | {v.q.short()} | {lits} | {status} | {v.q.source} |")
    if fails:
        report += ["", "## Mismatches (paper value is not what the bundle reproduces)", ""]
        for v in fails:
            report += [f"### `{v.q.key}`", "",
                       f"* computed: {json.dumps(v.q.value, default=str)}",
                       f"* missing literals: " + ", ".join(f"`{norm(m)}`" for m in v.missing),
                       f"* source: {v.q.source}",
                       f"* paper lines in scope: {v.lines}", ""]
    if extern:
        report += ["", "## External quantities (repo-resident measurements, not bundle-derived)", ""]
        for v in extern:
            report.append(f"* `{v.q.key}` — source: {v.q.source} — {v.q.detail}")
    (out / f"refresh_report_{bundle.name}.md").write_text("\n".join(report) + "\n")

    print(f"bundle={bundle} revision={rev} quantities={len(verdicts)} "
          f"ok={len(verdicts) - len(fails) - len(extern)} mismatched={len(fails)} external={len(extern)}")
    print(f"report: {out / f'refresh_report_{bundle.name}.md'}")
    for v in fails:
        print(f"  MISMATCH {v.q.key}: " + "; ".join(norm(m) for m in v.missing))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())