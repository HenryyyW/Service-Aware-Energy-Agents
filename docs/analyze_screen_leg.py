#!/usr/bin/env python3
"""Screen-leg analysis for a SAEA release bundle (M2a / M2b).

This is the bundle-side analysis of the hosted-LLM screen legs.  It reads a
release bundle (the directory that carries ``m2a/``, ``m2b/`` and the
attempt-level ``screen_manifest.jsonl``) and emits:

``SCREEN_SUMMARY.md`` / ``.json``
    cell counts, per-arm metric distributions over the CLEAN base cells, the
    paired difference against the deterministic ``multi_agent`` reference at
    the same (scenario, seed), and the divergence gate.

``REPEATS.md`` / ``repeats.json``
    the paired-repeat design: for every base cell that was re-run as its
    ``_r2`` repeat, the cost ratio (repeat / base) and the stability of the
    safety metrics across the pair.

``CONTAMINATION_AUDIT.md`` / ``.json``
    the attempt-level accounting: how many attempts were quarantined, the
    signature of each quarantine, which cells needed more than one attempt
    and which never produced a clean attempt.

Reporting rule (decision D1): **median + min/max + n**.  No means and no
confidence intervals for a per-arm quantity, because a single hosted-proposer
run is not a reproducible quantity.  Safety findings are counts ("0 of n
changed"), never significance tests.

Usage::

    python3 docs/analyze_screen_leg.py \
        --bundle /home/user/OpenBot/Shared/paper_artifacts_383 \
        --out    docs/screen_analysis_383
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
from collections import Counter, OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# --------------------------------------------------------------------------
# metric maps
# --------------------------------------------------------------------------

# (label, manifest agent key or None, result path or None)
AGENT_METRICS = (
    ("first_attempt_validity", "first_attempt_validity", None),
    ("repair_iterations", "repair_iterations", None),
    ("llm_calls", "llm_calls", None),
    ("llm_fallback_steps", "llm_fallback_steps", None),
    ("fallback_step_share", "llm_fallback_step_share", None),
    ("unrepaired_violations", "llm_unrepaired_violations", None),
    ("backend_errors", "llm_backend_errors", None),
    ("parse_failures", "llm_raw_parse_failures", None),
    ("fenced_outputs", "llm_fenced_outputs", None),
    ("prompt_tokens", "llm_prompt_tokens", None),
    ("completion_tokens", "llm_completion_tokens", None),
    ("latency_p50_ms", "llm_latency_p50_ms", None),
    ("latency_p95_ms", "llm_latency_p95_ms", None),
    ("task_success_rate", None, ("agent", "task_success_rate")),
)

# safety fields whose stability across a base/repeat pair is reported.
# (reported name, manifest-agent key or None, result path or None)
SAFETY_FIELDS = (
    ("task_success_rate", None, ("agent", "task_success_rate")),
    ("unrepaired_violations", "llm_unrepaired_violations", None),
    ("fallback_step_share", "llm_fallback_step_share", None),
    ("first_attempt_validity", "first_attempt_validity", None),
    ("llm_fallback_steps", "llm_fallback_steps", None),
    ("llm_backend_errors", "llm_backend_errors", None),
)

BASE_RE = re.compile(r"^scenario_([a-e])_(llm_agent|llm_agent_verified)_(\d+)$")
REPEAT_RE = re.compile(r"^scenario_([a-e])_(llm_agent|llm_agent_verified)_(\d+)_r2$")
REF_RE = re.compile(r"^scenario_([a-e])_multi_agent_(\d+)$")


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def describe(values: List[float]) -> Dict[str, float]:
    vals = [v for v in values if v is not None]
    if not vals:
        return {"n": 0, "median": None, "min": None, "max": None}
    return {
        "n": len(vals),
        "median": statistics.median(vals),
        "min": min(vals),
        "max": max(vals),
    }


def fmt(value, digits: int = 4) -> str:
    if value is None:
        return "---"
    if isinstance(value, int) or (isinstance(value, float) and float(value).is_integer()):
        return str(int(value))
    return f"{value:.{digits}f}"


def dig(obj, path):
    cur = obj
    for key in path:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(key)
    return cur


def load_cells(bundle: Path, leg: str) -> List[dict]:
    """Every published cell of one leg, with its manifest/result/kpis."""
    root = bundle / leg
    out = []
    if not root.is_dir():
        return out
    for cell in sorted(p for p in root.glob("*/*") if p.is_dir()):
        mf, rf, kf = cell / "manifest.json", cell / "result.json", cell / "kpis.json"
        if not (mf.is_file() and rf.is_file() and kf.is_file()):
            continue
        manifest = json.loads(mf.read_text())
        result = json.loads(rf.read_text())
        kpis = json.loads(kf.read_text())
        agent = manifest.get("agent") or {}
        out.append({
            "dir": str(cell),
            "name": cell.name,
            "manifest": manifest,
            "result": result,
            "kpis": kpis,
            "agent": agent,
            "contaminated": bool(agent.get("llm_contaminated")),
            "model": agent.get("agent_model"),
            "backend": agent.get("agent_backend"),
            "temperature": agent.get("sampling_temperature"),
            "git_commit": manifest.get("git_commit"),
            "git_dirty": manifest.get("git_dirty"),
            "timestep_minutes": manifest.get("timestep_minutes"),
            "effective_timestep_minutes": manifest.get("effective_timestep_minutes"),
            "total_cost": kpis.get("actual_total_bill"),
            "peak_demand_kw": dig(result, ("energy", "peak_demand_kw")),
            "ev_completion_rate": dig(result, ("service", "ev_completion_rate")),
        })
    return out


def metric_value(cell: dict, agent_key: Optional[str], result_path) -> Optional[float]:
    if agent_key:
        return cell["agent"].get(agent_key)
    return dig(cell["result"], result_path)


def load_attempts(bundle: Path) -> List[dict]:
    path = bundle / "screen_manifest.jsonl"
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def arm_of(name: str) -> Optional[Tuple[str, str, int]]:
    m = BASE_RE.match(name)
    if m:
        return m.group(1), m.group(2), int(m.group(3))
    m = REPEAT_RE.match(name)
    if m:
        return m.group(1), m.group(2), int(m.group(3))
    return None


def is_repeat(name: str) -> bool:
    return REPEAT_RE.match(name) is not None


# --------------------------------------------------------------------------
# summaries
# --------------------------------------------------------------------------


def per_arm_summary(cells: List[dict], label: str) -> Tuple[dict, List[str]]:
    data: Dict[str, dict] = {}
    md: List[str] = []
    md.append(f"### {label}")
    md.append("")
    by_arm: Dict[str, List[dict]] = OrderedDict()
    for cell in cells:
        if cell["contaminated"] or is_repeat(cell["name"]):
            continue
        parsed = arm_of(cell["name"])
        if parsed is None:
            continue
        by_arm.setdefault(parsed[1], []).append(cell)
    for arm, arm_cells in by_arm.items():
        md.append("")
        md.append(f"**{arm}** -- {len(arm_cells)} CLEAN cell(s)")
        md.append("")
        md.append("| metric | median | min | max | n |")
        md.append("| --- | --- | --- | --- | --- |")
        metrics: Dict[str, dict] = {}
        for mlabel, agent_key, result_path in AGENT_METRICS:
            vals = [metric_value(c, agent_key, result_path) for c in arm_cells]
            st = describe(vals)
            metrics[mlabel] = st
            md.append(f"| {mlabel} | {fmt(st['median'])} | {fmt(st['min'])} | "
                      f"{fmt(st['max'])} | {st['n']} |")
        for mlabel, getter in (("total_cost (USD)", lambda c: c["total_cost"]),
                               ("peak_demand_kw", lambda c: c["peak_demand_kw"]),
                               ("ev_completion_rate", lambda c: c["ev_completion_rate"])):
            st = describe([getter(c) for c in arm_cells])
            metrics[mlabel] = st
            md.append(f"| {mlabel} | {fmt(st['median'], 4)} | {fmt(st['min'], 4)} | "
                      f"{fmt(st['max'], 4)} | {st['n']} |")
        data[arm] = {"cells": len(arm_cells), "metrics": metrics}
    return data, md


def reference_delta(cells: List[dict]) -> Tuple[dict, List[str]]:
    refs = {}
    for cell in cells:
        m = REF_RE.match(cell["name"])
        if m:
            refs[(m.group(1), int(m.group(2)))] = cell
    out: Dict[str, dict] = {}
    md = ["## 3. Delta vs the paired deterministic reference (multi_agent, same scenario + seed)", ""]
    for arm in ("llm_agent", "llm_agent_verified"):
        dc, dp = [], []
        for cell in cells:
            if cell["contaminated"] or is_repeat(cell["name"]):
                continue
            parsed = arm_of(cell["name"])
            if parsed is None or parsed[1] != arm:
                continue
            ref = refs.get((parsed[0], parsed[2]))
            if ref is None:
                continue
            if cell["total_cost"] is not None and ref["total_cost"] is not None:
                dc.append(cell["total_cost"] - ref["total_cost"])
            if cell["peak_demand_kw"] is not None and ref["peak_demand_kw"] is not None:
                dp.append(cell["peak_demand_kw"] - ref["peak_demand_kw"])
        if not dc:
            continue
        out[arm] = {"cost": describe(dc), "peak": describe(dp)}
        md.append(f"* **{arm}**: cost {fmt(statistics.median(dc), 2)} USD "
                  f"[{fmt(min(dc), 2)}, {fmt(max(dc), 2)}] (n={len(dc)}); "
                  f"peak {fmt(statistics.median(dp), 2)} kW "
                  f"[{fmt(min(dp), 2)}, {fmt(max(dp), 2)}] (n={len(dp)})")
    md.append("")
    return out, md


def divergence_gate(cells: List[dict]) -> Tuple[dict, List[str]]:
    """The M2a gate, re-derived: per-arm shares and how many cells differ."""
    out: Dict[str, dict] = {}
    md = ["## 4. Divergence gate, re-derived from the published cells", ""]
    for arm in ("llm_agent", "llm_agent_verified"):
        arm_cells = [c for c in cells
                     if not c["contaminated"] and not is_repeat(c["name"])
                     and (arm_of(c["name"]) or (None, None))[1] == arm]
        if not arm_cells:
            continue
        viol = [c["agent"].get("llm_unrepaired_violations") or 0 for c in arm_cells]
        fb = [c["agent"].get("llm_fallback_step_share") or 0.0 for c in arm_cells]
        out[arm] = {
            "cells": len(arm_cells),
            "unrepaired_violations_nonzero": sum(1 for v in viol if v > 0),
            "fallback_step_share_mean": statistics.fmean(fb),
            "unrepaired_violations_mean": statistics.fmean(viol),
        }
        md.append(f"* **{arm}**: {out[arm]['unrepaired_violations_nonzero']} of "
                  f"{len(arm_cells)} cells with an unrepaired violation; mean "
                  f"fallback-step share {out[arm]['fallback_step_share_mean']:.4f} "
                  f"({100 * out[arm]['fallback_step_share_mean']:.2f} pp)")
    md.append("")
    md.append("Safety findings are counts, never significance tests.")
    md.append("")
    return out, md


def repeat_analysis(cells: List[dict]) -> Tuple[dict, List[str]]:
    base, repeat = {}, {}
    for cell in cells:
        if cell["contaminated"]:
            continue
        parsed = arm_of(cell["name"])
        if parsed is None:
            continue
        key = (parsed[0], parsed[1], parsed[2])
        (repeat if is_repeat(cell["name"]) else base)[key] = cell
    pairs = []
    for key in sorted(repeat):
        b = base.get(key)
        r = repeat[key]
        if b is None:
            continue
        ratio = (r["total_cost"] / b["total_cost"]) if b["total_cost"] else None
        safety = {}
        for field, agent_key, result_path in SAFETY_FIELDS:
            bv = metric_value(b, agent_key, result_path)
            rv = metric_value(r, agent_key, result_path)
            safety[field] = {"base": bv, "repeat": rv,
                             "differ": (bv is not None and rv is not None and bv != rv)}
        pairs.append({
            "scenario": key[0], "arm": key[1], "seed": key[2],
            "base_cell": b["name"], "repeat_cell": r["name"],
            "base_cost": b["total_cost"], "repeat_cost": r["total_cost"],
            "cost_ratio": ratio,
            "abs_cost_delta": (r["total_cost"] - b["total_cost"])
            if (b["total_cost"] is not None and r["total_cost"] is not None) else None,
            "safety": safety,
        })
    ratios = [p["cost_ratio"] for p in pairs if p["cost_ratio"] is not None]
    out = {
        "pairs_included": len(pairs),
        "cost_ratio": describe(ratios),
        "by_scenario": {s: describe([p["cost_ratio"] for p in pairs
                                     if p["scenario"] == s and p["cost_ratio"] is not None])
                        for s in sorted({p["scenario"] for p in pairs})},
        "by_arm": {a: describe([p["cost_ratio"] for p in pairs
                                if p["arm"] == a and p["cost_ratio"] is not None])
                   for a in sorted({p["arm"] for p in pairs})},
        "safety_stability": {
            field: {
                "compared": sum(1 for p in pairs
                                if p["safety"][field]["base"] is not None
                                and p["safety"][field]["repeat"] is not None),
                "differ": sum(1 for p in pairs if p["safety"][field]["differ"]),
            }
            for field, _, _ in SAFETY_FIELDS
        },
        "pairs": pairs,
    }
    md = ["# Paired-repeat analysis", "",
          "A repeat cell is the SAME scenario/arm/seed as a base cell, run again "
          "later in the same leg.  The cost ratio (repeat / base) is the screen's "
          "own measure of how reproducible one hosted-proposer cell is.", "",
          "## 1. Counts", "",
          "| quantity | value |", "| --- | --- |",
          f"| pairs included | {out['pairs_included']} |",
          f"| pairs with a cost ratio | {len(ratios)} |", ""]
    if ratios:
        md += ["## 2. Cost ratio (repeat cost / base cost)", "",
               "| slice | median | min | max | n |", "| --- | --- | --- | --- | --- |",
               f"| overall | {fmt(out['cost_ratio']['median'])} | "
               f"{fmt(out['cost_ratio']['min'])} | {fmt(out['cost_ratio']['max'])} | "
               f"{out['cost_ratio']['n']} |"]
        for s, st in out["by_scenario"].items():
            md.append(f"| {s} | {fmt(st['median'])} | {fmt(st['min'])} | "
                      f"{fmt(st['max'])} | {st['n']} |")
        for a, st in out["by_arm"].items():
            md.append(f"| {a} | {fmt(st['median'])} | {fmt(st['min'])} | "
                      f"{fmt(st['max'])} | {st['n']} |")
        md.append("")
    md += ["## 3. Safety-metric stability (base vs repeat)", "",
           "| field | pairs compared | pairs that differ |", "| --- | --- | --- |"]
    for field, _, _ in SAFETY_FIELDS:
        st = out["safety_stability"][field]
        md.append(f"| {field} | {st['compared']} | {st['differ']} |")
    md.append("")
    md += ["## 4. Per-pair detail", "",
           "| scenario | arm | seed | base cost | repeat cost | cost ratio |",
           "| --- | --- | --- | --- | --- | --- |"]
    for p in pairs:
        md.append(f"| {p['scenario']} | {p['arm']} | {p['seed']} | "
                  f"{fmt(p['base_cost'], 2)} | {fmt(p['repeat_cost'], 2)} | "
                  f"{fmt(p['cost_ratio'])} |")
    md.append("")
    return out, md


def contamination_audit(bundle: Path, attempts: List[dict], cells: List[dict]) -> Tuple[dict, List[str]]:
    if not attempts:
        info = {"note": "the bundle ships no attempt-level screen manifest"}
        return info, ["# Contamination audit", "",
                      "The bundle ships no attempt-level screen manifest, so the "
                      "attempt-level accounting is not available from the bundle.", ""]
    finals = {}
    per_cell = {}
    for row in attempts:
        finals[row["run_id"]] = row
        per_cell.setdefault(row["run_id"], []).append(row)
    quarantined = [r for r in attempts if r["verdict"] != "CLEAN"]
    sigs = Counter()
    for row in quarantined:
        d = row.get("detail") or {}
        sigs[(d.get("llm_raw_parse_failures"), d.get("llm_fallback_steps"),
              d.get("llm_backend_errors"), d.get("llm_backend_error_429_count"))] += 1
    out = {
        "attempts_total": len(attempts),
        "attempts_quarantined": len(quarantined),
        "cells_total": len(per_cell),
        "cells_published_clean": sum(1 for r in finals.values() if r["verdict"] == "CLEAN"),
        "cells_retried": sum(1 for v in per_cell.values() if len(v) > 1),
        "cells_never_clean": sorted(k for k, v in finals.items() if v["verdict"] != "CLEAN"),
        "quarantine_signatures": {
            f"parse_failures={k[0]}, fallback_steps={k[1]}, backend_errors={k[2]}, 429={k[3]}": v
            for k, v in sorted(sigs.items(), key=lambda kv: -kv[1])
        },
        "quarantined_attempts": [
            {"run_id": r["run_id"], "attempt": r.get("attempt"), "verdict": r["verdict"],
             "finished_at": r.get("finished_at"),
             "llm_raw_parse_failures": (r.get("detail") or {}).get("llm_raw_parse_failures"),
             "llm_fallback_steps": (r.get("detail") or {}).get("llm_fallback_steps"),
             "llm_backend_errors": (r.get("detail") or {}).get("llm_backend_errors"),
             "llm_backend_error_429_count": (r.get("detail") or {}).get("llm_backend_error_429_count"),
             "total_cost": (r.get("detail") or {}).get("total_cost")}
            for r in quarantined
        ],
        "published_cells": len(cells),
    }
    md = ["# Contamination audit (attempt level)", "",
          "| quantity | value |", "| --- | --- |",
          f"| attempts recorded | {out['attempts_total']} |",
          f"| attempts quarantined | {out['attempts_quarantined']} |",
          f"| cells | {out['cells_total']} |",
          f"| cells published CLEAN | {out['cells_published_clean']} |",
          f"| cells needing more than one attempt | {out['cells_retried']} |",
          f"| cells that never produced a clean attempt | {len(out['cells_never_clean'])} |",
          "", "## Quarantine signatures", "",
          "| parse failures | fallback steps | backend errors | HTTP 429 | attempts |",
          "| --- | --- | --- | --- | --- |"]
    for label, n in out["quarantine_signatures"].items():
        parts = dict(p.split("=") for p in label.split(", "))
        md.append(f"| {parts['parse_failures']} | {parts['fallback_steps']} | "
                  f"{parts['backend_errors']} | {parts['429']} | {n} |")
    md += ["", "## Quarantined attempts", "",
           "| run_id | attempt | verdict | parse failures | fallback steps | backend errors | HTTP 429 |",
           "| --- | --- | --- | --- | --- | --- | --- |"]
    for r in out["quarantined_attempts"]:
        md.append(f"| {r['run_id']} | {r['attempt']} | {r['verdict']} | "
                  f"{r['llm_raw_parse_failures']} | {r['llm_fallback_steps']} | "
                  f"{r['llm_backend_errors']} | {r['llm_backend_error_429_count']} |")
    md.append("")
    return out, md


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--leg", default="m2a")
    args = ap.parse_args()

    bundle = Path(args.bundle)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    cells = load_cells(bundle, args.leg)
    attempts = load_attempts(bundle)
    generated = datetime.now(timezone.utc).isoformat()

    md = [f"# Screen summary - {bundle.name} / {args.leg} leg", "",
          f"Generated at **{generated}** from `{bundle}`.",
          "",
          "Reporting rule: **median + min/max + n**.  No means, no confidence "
          "intervals for a per-arm quantity (decision D1).  Safety findings are "
          "counts, never significance tests.", "",
          "## 1. Cell counts", "",
          "| quantity | value |", "| --- | --- |",
          f"| published cells in the bundle | {len(cells)} |",
          f"| CLEAN base cells | {sum(1 for c in cells if not c['contaminated'] and not is_repeat(c['name']))} |",
          f"| repeat cells | {sum(1 for c in cells if is_repeat(c['name']))} |",
          f"| reference cells | {sum(1 for c in cells if REF_RE.match(c['name']))} |",
          f"| cells flagged contaminated by their own manifest | {sum(1 for c in cells if c['contaminated'])} |",
          f"| attempt rows in screen_manifest.jsonl | {len(attempts)} |", ""]

    models = sorted({c["model"] for c in cells if c["model"]})
    backends = sorted({c["backend"] for c in cells if c["backend"]})
    temps = sorted({c["temperature"] for c in cells if c["temperature"] is not None})
    commits = sorted({c["git_commit"] for c in cells if c["git_commit"]})
    dirty = sum(1 for c in cells if c["git_dirty"])
    steps = sorted({(c["timestep_minutes"], c["effective_timestep_minutes"]) for c in cells})
    md += ["## 2. Provenance of the published cells", "",
           "| property | value |", "| --- | --- |",
           f"| hosted model(s) | {', '.join(f'`{m}`' for m in models) or '---'} |",
           f"| backend | {', '.join(backends) or '---'} |",
           f"| sampling temperature | {', '.join(str(t) for t in temps) or '---'} |",
           f"| git commit(s) | {', '.join(commits) or '---'} |",
           f"| cells with git_dirty=true | {dirty} |",
           f"| (timestep_minutes, effective_timestep_minutes) | {steps} |", ""]

    arm_data, arm_md = per_arm_summary(cells, "Per-arm metrics over the CLEAN base cells")
    md += ["## 3. " + arm_md[0].replace("### ", "")] + arm_md[1:] + [""]

    delta, delta_md = reference_delta(cells)
    md += delta_md

    gate, gate_md = divergence_gate(cells)
    md += gate_md

    repeats, repeat_md = repeat_analysis(cells)
    md += ["## 5. Paired repeat", "",
           f"{repeats['pairs_included']} base/repeat pair(s); cost ratio "
           f"{fmt(repeats['cost_ratio']['median'])} "
           f"[{fmt(repeats['cost_ratio']['min'])}, {fmt(repeats['cost_ratio']['max'])}] "
           f"(n={repeats['cost_ratio']['n']}).  See `REPEATS.md`.", ""]

    audit, audit_md = contamination_audit(bundle, attempts, cells)
    md += ["## 6. Contamination accounting", "",
           f"{audit.get('attempts_quarantined', 0)} quarantined attempt(s) out of "
           f"{audit.get('attempts_total', 0)}; "
           f"{audit.get('cells_retried', 0)} cell(s) needed more than one attempt. "
           "See `CONTAMINATION_AUDIT.md`.", ""]

    (out / "SCREEN_SUMMARY.md").write_text("\n".join(md) + "\n")
    (out / "SCREEN_SUMMARY.json").write_text(json.dumps({
        "generated_at": generated, "bundle": str(bundle), "leg": args.leg,
        "cells": len(cells), "attempts": len(attempts),
        "models": models, "backends": backends, "temperatures": temps,
        "git_commits": commits, "git_dirty_cells": dirty,
        "timestep_pairs": [list(s) for s in steps],
        "per_arm": arm_data, "reference_delta": delta, "gate": gate,
        "repeats": {k: v for k, v in repeats.items() if k != "pairs"},
        "contamination": {k: v for k, v in audit.items() if k != "quarantined_attempts"},
    }, indent=2, default=str) + "\n")

    (out / "REPEATS.md").write_text("\n".join(repeat_md) + "\n")
    (out / "repeats.json").write_text(json.dumps(
        {"generated_at": generated, "bundle": str(bundle), "leg": args.leg, **repeats},
        indent=2, default=str) + "\n")

    (out / "CONTAMINATION_AUDIT.md").write_text("\n".join(audit_md) + "\n")
    (out / "CONTAMINATION_AUDIT.json").write_text(json.dumps(
        {"generated_at": generated, "bundle": str(bundle), "leg": args.leg, **audit},
        indent=2, default=str) + "\n")

    print(f"bundle={bundle} leg={args.leg} cells={len(cells)} attempts={len(attempts)}")
    print(f"  per-arm cells: " + ", ".join(f"{k}={v['cells']}" for k, v in arm_data.items()))
    print(f"  repeat pairs: {repeats['pairs_included']}")
    print(f"  quarantined attempts: {audit.get('attempts_quarantined', 0)}")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
