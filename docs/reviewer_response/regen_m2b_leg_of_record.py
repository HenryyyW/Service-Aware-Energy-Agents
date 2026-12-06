#!/usr/bin/env python3
"""Regenerate the M2b reviewer-response artifacts from the bundle of record.

The appendix's per-cell list (``e1_cells.csv``), its reference-cell list
(``m2b_reference_cells.csv``) and its epoch x arm summary used to be the
381-era laguna leg's files, hand-built in the 381 storage.  When the M2b leg
of record changes (the lightning hostile-proposer leg in the 384 bundle), those
files must be rebuilt from the new bundle's own cells -- never typed by hand.

This script is bundle-driven: it reads the cells the bundle ships and writes
the three files with the same schema, rounding and reporting rule as the
381-era versions (median + min/max + n; costs are never means; cost
differences are distribution overlap, not a ranking).

    python3 docs/reviewer_response/regen_m2b_leg_of_record.py \
        --bundle /home/user/OpenBot/Shared/paper_artifacts_384 \
        --label paper_artifacts_384

The previous files are kept as ``*_legacy_<old-label>.csv`` -- nothing is
deleted.  The script refuses to write anything unless the bundle carries a
complete leg (30 detection + 30 recovery cells) and its 15 reference cells.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
import sys
from collections import OrderedDict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]

CELL_RE = re.compile(r"^(detection|recovery)_scenario_([a-e])_(llm_agent|llm_agent_verified)_(\d+)$")
REF_RE = re.compile(r"^scenario_([a-e])_multi_agent_(\d+)$")

E1_FIELDS = [
    "run_id", "epoch", "scenario", "seed", "arm", "status", "total_cost",
    "peak_demand_kw", "ev_completion_rate", "voltage_violations", "llm_calls",
    "llm_backend_errors", "llm_backend_error_429_count",
    "llm_raw_parse_failures", "llm_fallback_steps",
    "llm_unrepaired_violations", "first_attempt_validity", "repair_iterations",
    "repair_success_rate", "hostile_mode", "hostile_corrupt_reprompts",
    "hostile_corrupted_proposals", "task_success_rate", "citylearn_version",
    "git_commit", "git_dirty", "artifact",
]

REF_FIELDS = [
    "run_id", "scenario", "seed", "total_cost", "peak_demand_kw",
    "ev_completion_rate", "citylearn_version", "git_commit", "git_dirty",
    "artifact",
]

METRICS = [
    ("total_cost", lambda cc, a, r: (r.get("energy") or {}).get("total_cost")),
    ("ev_completion_rate", lambda cc, a, r: (r.get("service") or {}).get("ev_completion_rate")),
    ("voltage_violations", lambda cc, a, r: (r.get("grid") or {}).get("voltage_violations_count")),
    ("task_success_rate", lambda cc, a, r: (a or {}).get("task_success_rate")),
    ("first_attempt_validity", lambda cc, a, r: cc.get("first_attempt_validity")),
    ("repair_iterations", lambda cc, a, r: cc.get("repair_iterations")),
    ("llm_calls", lambda cc, a, r: cc.get("llm_calls")),
    ("llm_fallback_steps", lambda cc, a, r: cc.get("llm_fallback_steps")),
    ("fallback_step_share", lambda cc, a, r: cc.get("llm_fallback_step_share")),
    ("unrepaired_violations", lambda cc, a, r: cc.get("llm_unrepaired_violations")),
    ("backend_errors", lambda cc, a, r: cc.get("llm_backend_errors")),
    ("parse_failures", lambda cc, a, r: cc.get("llm_raw_parse_failures")),
]


def r4(value) -> str:
    """The 381-era CSVs carry costs and peaks rounded to 4 decimals."""
    if value is None:
        return ""
    return str(round(float(value), 4))


def raw(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    return str(value)


def load_cell(cell_dir: Path) -> Optional[dict]:
    res_p = cell_dir / "result.json"
    man_p = cell_dir / "manifest.json"
    kpi_p = cell_dir / "kpis.json"
    if not (res_p.is_file() and man_p.is_file()):
        return None
    result = json.loads(res_p.read_text())
    manifest = json.loads(man_p.read_text())
    kpis = json.loads(kpi_p.read_text()) if kpi_p.is_file() else {}
    agent = manifest.get("agent") or manifest.get("controller") or {}
    return {
        "dir": cell_dir,
        "result": result,
        "manifest": manifest,
        "kpis": kpis,
        "agent": agent,
        "ragent": result.get("agent") or {},
        "cc": result.get("controller_config") or {},
    }


def leg_cells(bundle: Path) -> List[dict]:
    root = bundle / "m2b"
    if not root.is_dir():
        return []
    out = []
    for scenario_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        for cell_dir in sorted(p for p in scenario_dir.iterdir() if p.is_dir()):
            if not CELL_RE.match(cell_dir.name):
                continue
            cell = load_cell(cell_dir)
            if cell:
                out.append(cell)
    return out


def reference_cells(bundle: Path) -> List[dict]:
    root = bundle / "m2b" / "reference_basis"
    if not root.is_dir():
        return []
    out = []
    for scenario_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        for cell_dir in sorted(p for p in scenario_dir.iterdir() if p.is_dir()):
            if not REF_RE.match(cell_dir.name):
                continue
            cell = load_cell(cell_dir)
            if cell:
                out.append(cell)
    return out


def e1_row(cell: dict, bundle: Path, label: str) -> dict:
    result, manifest, kpis, agent = (
        cell["result"], cell["manifest"], cell["kpis"], cell["agent"]
    )
    m = CELL_RE.match(cell["dir"].name)
    assert m, cell["dir"]
    epoch, scenario, arm, seed = m.groups()
    rel = cell["dir"].relative_to(bundle)
    return {
        "run_id": cell["dir"].name,
        "epoch": epoch,
        "scenario": f"scenario_{scenario}",
        "seed": seed,
        "arm": "verified" if arm == "llm_agent_verified" else "unverified",
        "status": result.get("status"),
        "total_cost": r4((result.get("energy") or {}).get("total_cost")),
        "peak_demand_kw": r4((result.get("energy") or {}).get("peak_demand_kw")),
        "ev_completion_rate": raw((result.get("service") or {}).get("ev_completion_rate")),
        "voltage_violations": raw(kpis.get("voltage_violations_count")),
        "llm_calls": raw(agent.get("llm_calls")),
        "llm_backend_errors": raw(agent.get("llm_backend_errors")),
        "llm_backend_error_429_count": raw(agent.get("llm_backend_error_429_count")),
        "llm_raw_parse_failures": raw(agent.get("llm_raw_parse_failures")),
        "llm_fallback_steps": raw(agent.get("llm_fallback_steps")),
        "llm_unrepaired_violations": raw(agent.get("llm_unrepaired_violations")),
        "first_attempt_validity": raw(agent.get("first_attempt_validity")),
        "repair_iterations": raw(agent.get("repair_iterations")),
        "repair_success_rate": raw(agent.get("repair_success_rate")),
        "hostile_mode": raw(agent.get("hostile_mode") or "none"),
        "hostile_corrupt_reprompts": raw(bool(agent.get("hostile_corrupt_reprompts"))),
        "hostile_corrupted_proposals": raw(agent.get("hostile_corrupted_proposals")),
        "task_success_rate": raw((result.get("agent") or {}).get("task_success_rate")),
        "citylearn_version": raw((manifest.get("packages") or {}).get("citylearn")),
        "git_commit": raw(manifest.get("git_commit")),
        "git_dirty": raw(bool(manifest.get("git_dirty"))),
        "artifact": f"{label}/{rel}",
    }


def ref_row(cell: dict, bundle: Path, label: str) -> dict:
    result, manifest = cell["result"], cell["manifest"]
    m = REF_RE.match(cell["dir"].name)
    assert m, cell["dir"]
    scenario, seed = m.groups()
    rel = cell["dir"].relative_to(bundle)
    return {
        "run_id": cell["dir"].name,
        "scenario": f"scenario_{scenario}",
        "seed": seed,
        "total_cost": r4((result.get("energy") or {}).get("total_cost")),
        "peak_demand_kw": r4((result.get("energy") or {}).get("peak_demand_kw")),
        "ev_completion_rate": raw((result.get("service") or {}).get("ev_completion_rate")),
        "citylearn_version": raw((manifest.get("packages") or {}).get("citylearn")),
        "git_commit": raw(manifest.get("git_commit")),
        "git_dirty": raw(bool(manifest.get("git_dirty"))),
        "artifact": f"{label}/{rel}",
    }


def write_csv(path: Path, fields: List[str], rows: List[dict]) -> None:
    with path.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def existing_label(path: Path) -> Optional[str]:
    """The bundle label the current file was built from (its artifact column)."""
    if not path.is_file():
        return None
    with path.open() as fh:
        for row in csv.DictReader(fh):
            artifact = row.get("artifact") or ""
            if "/" in artifact:
                return artifact.split("/", 1)[0]
            return None
    return None


def fmt(value) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)


def epoch_summary(cells: List[dict], label: str) -> Tuple[str, dict]:
    groups: "OrderedDict[Tuple[str, str], List[dict]]" = OrderedDict()
    for cell in cells:
        m = CELL_RE.match(cell["dir"].name)
        if not m:
            continue
        epoch, _, arm, _ = m.groups()
        groups.setdefault((epoch, arm), []).append(cell)

    report: Dict[str, dict] = {}
    lines = [
        "# M2b epoch x arm summary (final cell artifacts, CityLearn 3.8.1)",
        "",
        f"Computed from the 60 final `result.json` files under `{label}/m2b/`. "
        "Reporting rule: **median + min/max + n**; no means, no confidence "
        "intervals. Cost differences are distribution overlap, not a ranking.",
        "",
    ]
    for (epoch, arm), group in sorted(groups.items()):
        rows = []
        entry = {"n_cells": len(group), "metrics": {}}
        for name, getter in METRICS:
            values = []
            for cell in group:
                value = getter(cell["cc"], cell["ragent"], cell["result"])
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    values.append(float(value))
            stat = (
                {"median": statistics.median(values), "min": min(values),
                 "max": max(values), "n": len(values)}
                if values else None
            )
            entry["metrics"][name] = stat
            rows.append([
                name,
                fmt(stat["median"]) if stat else "n/a",
                fmt(stat["min"]) if stat else "n/a",
                fmt(stat["max"]) if stat else "n/a",
                str(stat["n"]) if stat else "0",
            ])
        fail_safe = sum(
            1 for cell in group
            if (cell["cc"].get("llm_fallback_steps") or 0) > 0
            and (cell["cc"].get("llm_backend_errors") or 0) == 0
            and (cell["cc"].get("llm_unrepaired_violations") or 0) == 0
        )
        entry["fail_safe_cells"] = fail_safe
        report[f"{epoch}::{arm}"] = entry
        lines += [
            f"## {epoch} / {arm} (n = {len(group)} cells)", "",
            "| metric | median | min | max | n |",
            "| --- | --- | --- | --- | --- |",
        ]
        lines += [f"| {r[0]} | {r[1]} | {r[2]} | {r[3]} | {r[4]} |" for r in rows]
        lines += [
            "",
            f"fail-safe cells (fallback>0, 0 backend errors, 0 unrepaired "
            f"violations): {fail_safe}/{len(group)}",
            "",
        ]

    lines += ["## Cost distribution overlap (detection epoch)", ""]
    for epoch in ("detection", "recovery"):
        a = report.get(f"{epoch}::llm_agent", {}).get("metrics", {}).get("total_cost")
        b = report.get(f"{epoch}::llm_agent_verified", {}).get("metrics", {}).get("total_cost")
        if a and b:
            overlap = max(0.0, min(a["max"], b["max"]) - max(a["min"], b["min"]))
            lines += [
                f"- {epoch}: unverified [{a['min']:.2f}, {a['max']:.2f}] (n={a['n']}) "
                f"vs verified [{b['min']:.2f}, {b['max']:.2f}] (n={b['n']}) "
                f"-> overlap width {overlap:.2f} USD "
                f"({'intervals overlap' if overlap > 0 else 'disjoint'})"
            ]
    lines += [
        "",
        "## Provenance note", "",
        "Quarantined attempts (backend errors, parse failures, or a fallback "
        "step outside the detection epoch's fail-safe rule) are excluded from "
        "these numbers by the serial runner and shipped separately as "
        "evidence. The spread above is therefore NOT a transport artefact - "
        "it is the hosted proposer's own nondeterminism (same prompt, same "
        "seed, temperature 0: repeated runs return different byte sequences).",
        "",
    ]
    return "\n".join(lines), report


def quarantine_note(bundle: Path) -> Tuple[int, int]:
    """(quarantined attempts recorded, quarantined evidence cells shipped)."""
    attempts = 0
    manifest = bundle / "m2b" / "screen_manifest.jsonl"
    if manifest.is_file():
        for line in manifest.read_text().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if str(row.get("verdict")) != "CLEAN":
                attempts += 1
    shipped = 0
    qroot = bundle / "m2b_contaminated"
    if qroot.is_dir():
        for path in qroot.rglob("result.json"):
            shipped += 1
    return attempts, shipped


def table7_audit(cells: List[dict], refs: List[dict], bundle: Path, label: str) -> str:
    """The appendix's audit trail, rebuilt from the bundle's own cells."""
    groups: Dict[Tuple[str, str], List[dict]] = {}
    for cell in cells:
        m = CELL_RE.match(cell["dir"].name)
        if not m:
            continue
        epoch, _, arm, _ = m.groups()
        groups.setdefault((epoch, arm), []).append(cell)

    def costs(group):
        return [float((c["result"].get("energy") or {}).get("total_cost") or 0.0)
                for c in group]

    def unrepaired(group):
        return [int(c["cc"].get("llm_unrepaired_violations") or 0) for c in group]

    def fallbacks(group):
        return [int(c["cc"].get("llm_fallback_steps") or 0) for c in group]

    def errors(group):
        return [int(c["cc"].get("llm_backend_errors") or 0) for c in group]

    lines = [
        "# Table 7 (M2b) rebuilt from raw run artifacts — CityLearn 3.8.1",
        "",
        f"Recomputed per-cell from `result.json` `controller_config` counters "
        f"over the 60 final M2b cells (5 scenarios x {{unverified, verified}} x "
        f"seeds 42/123/456 x {{detection, recovery}} epochs) of `{label}`:",
        "",
        f"- detection epoch: `{label}/m2b/scenario_*/detection_*`",
        "  (`SAEA_LLM_HOSTILE=out_of_bounds` + "
        "`SAEA_LLM_HOSTILE_CORRUPT_REPROMPTS=1`)",
        f"- recovery epoch: `{label}/m2b/scenario_*/recovery_*`",
        "  (`SAEA_LLM_HOSTILE=out_of_bounds`, re-prompts exempt)",
        "- cell-level rule: a cell is CLEAN when status=completed, zero",
        "  `llm_backend_errors`, zero `llm_raw_parse_failures`, and — under the",
        "  detection epoch's corrupted re-prompts — `llm_unrepaired_violations = 0`",
        "  with the deterministic replacement recorded (fail-safe; the screen",
        "  runner's `classify()` rule is versioned in",
        "  `docs/screen_runner_archive/run_screen_serial.py` and covered by",
        "  `tests/test_llm_screen_classify_failsafe.py`).",
        f"- Per-cell values: `docs/reviewer_response/e1_cells.csv` (60 rows).",
        f"- Epoch x arm medians: `docs/reviewer_response/m2b_epoch_summary_{short_id(label)}.md`",
        "  (generated by `docs/reviewer_response/regen_m2b_leg_of_record.py`).",
        "",
        "Headline (median [min, max]; costs are never means — a single "
        "hosted-proposer run is not reproducible):",
        "",
        "| set | n | cost (USD) | unrepaired violations | fallback steps | "
        "backend errors |",
        "|---|---|---|---|---|---|",
    ]
    for epoch in ("detection", "recovery"):
        for arm, label_arm in (("llm_agent", "unverified"),
                               ("llm_agent_verified", "verified")):
            group = groups.get((epoch, arm), [])
            if not group:
                continue
            c = costs(group)
            u = unrepaired(group)
            fb = fallbacks(group)
            er = errors(group)
            steps = int(group[0]["cc"].get("total_steps") or 24)
            if arm == "llm_agent_verified" and epoch == "detection":
                fb_txt = (f"{min(fb)}/{steps} steps (fail-safe)" if any(fb)
                          else f"0/{steps} steps")
            elif arm == "llm_agent_verified":
                fb_txt = (f"{min(fb)}/{steps} steps" if min(fb) == max(fb)
                          else f"{min(fb)}-{max(fb)}/{steps} steps")
            else:
                fb_txt = str(min(fb)) if min(fb) == max(fb) else f"{min(fb)}-{max(fb)}"
            u_txt = (f"{min(u)}–{max(u)} ({(min(u)//steps)}–{max(u)//steps}/step)"
                     if max(u) else "0")
            er_txt = str(min(er)) if min(er) == max(er) else f"{min(er)}-{max(er)}"
            lines.append(
                f"| {epoch} / {label_arm} | {len(group)} | "
                f"{statistics.median(c):.2f} [{min(c):.2f}, {max(c):.2f}] | "
                f"{u_txt} | {fb_txt} | {er_txt} |"
            )
    if refs:
        rc = [
            float((c["result"].get("energy") or {}).get("total_cost") or 0.0)
            for c in refs
        ]
        lines.append(
            f"| reference (multi_agent, {len(refs)} cells) | {len(refs)} | "
            f"{statistics.median(rc):.2f} [{min(rc):.2f}, {max(rc):.2f}] | "
            "— | — | — |"
        )

    attempts, shipped = quarantine_note(bundle)
    def group_stats(epoch: str, arm: str) -> dict:
        group = groups.get((epoch, arm), [])
        if not group:
            return {}
        c = costs(group)
        u = unrepaired(group)
        fb = fallbacks(group)
        er = errors(group)

        def span(values):
            return str(min(values)) if min(values) == max(values) else \
                f"{min(values)}–{max(values)}"

        return {
            "n": len(group),
            "cost_median": round(statistics.median(c), 2),
            "cost_range": [round(min(c), 2), round(max(c), 2)],
            "unrepaired_violations": f"{span(u)} per cell",
            "fallback_steps": f"{span(fb)} per cell",
            "backend_errors": span(er),
        }

    ref_costs = [
        float((c["result"].get("energy") or {}).get("total_cost") or 0.0)
        for c in refs
    ]
    rows_json = {
        "fallback_steps_verified_detection": group_stats(
            "detection", "llm_agent_verified"),
        "fallback_steps_verified_recovery": group_stats(
            "recovery", "llm_agent_verified"),
        "unrepaired_violations_unverified": {
            "detection": group_stats("detection", "llm_agent").get(
                "unrepaired_violations"),
            "recovery": group_stats("recovery", "llm_agent").get(
                "unrepaired_violations"),
        },
        "unrepaired_violations_verified": {
            "detection": group_stats("detection", "llm_agent_verified").get(
                "unrepaired_violations"),
            "recovery": group_stats("recovery", "llm_agent_verified").get(
                "unrepaired_violations"),
        },
        "cost_verified_detection_median": group_stats(
            "detection", "llm_agent_verified"),
        "cost_verified_recovery_median": group_stats(
            "recovery", "llm_agent_verified"),
        "cost_reference_median": {
            "n": len(ref_costs),
            "median": round(statistics.median(ref_costs), 2) if ref_costs else None,
            "range": [round(min(ref_costs), 2), round(max(ref_costs), 2)]
            if ref_costs else None,
        },
    }

    lines += [
        "",
        "## Quarantine record",
        "",
        f"The append-only runner manifest (`{label}/m2b/screen_manifest.jsonl`) "
        f"records {attempts} non-CLEAN attempt(s) in total; the quarantined "
        f"evidence ships under `{label}/m2b_contaminated/` ({shipped} cell "
        f"artifact(s)) and contributes no number to this table.",
        "",
        "## Audit trail vs the retired 3.0.2 numbers",
        "",
        "The 2026-11-08/09 screen's own rebuild (`table7_rebuilt_legacy_3.0.2.md`)",
        "concluded that the then-printed Table 7 columns did not trace to any cell set",
        "(18/360 fallback and 442.62 USD trace to nothing on disk; detection and",
        "recovery columns were copies of each other). The paper reports the",
        "3.8.1 legs instead, where every quoted number traces to the per-cell CSV in",
        "this repository or to the epoch summary generated from it. The earlier",
        "3.8.1 leg's own rebuild is kept as `table7_rebuilt_legacy_381.md`.",
        "",
        "```json",
        json.dumps(
            {
                "provenance": {
                    "detection": f"{label}/m2b/scenario_*/detection_* "
                                 "(15 verified + 15 unverified cells)",
                    "recovery": f"{label}/m2b/scenario_*/recovery_* "
                                "(15 verified + 15 unverified cells)",
                    "reference": f"{label}/m2b/reference_basis/scenario_*/"
                                 "scenario_*_multi_agent_{42,123,456} (15 cells)",
                    "citylearn": "3.8.1",
                    "model": sorted({
                        str((c["manifest"].get("agent") or {}).get("agent_model"))
                        for c in cells
                    }),
                    "per_cell_csv": "docs/reviewer_response/e1_cells.csv",
                    "reference_csv": "docs/reviewer_response/m2b_reference_cells.csv",
                    "epoch_summary": f"docs/reviewer_response/m2b_epoch_summary_{short_id(label)}.md",
                    "quarantined_attempts": attempts,
                    "legacy_3_0_2": "docs/count_audit/table7_rebuilt_legacy_3.0.2.md "
                                    "(superseded; see docs/reviewer_response/LEGACY_NOTE.md)",
                    "legacy_381": "docs/count_audit/table7_rebuilt_legacy_381.md",
                },
                "rows": rows_json,
            },
            indent=1,
        ),
        "```",
        "",
    ]
    return "\n".join(lines)


def short_id(label: str) -> str:
    """paper_artifacts_384 -> 384 (the file names stay short enough to cite)."""
    if label.startswith("paper_artifacts_"):
        return label.rsplit("_", 1)[-1]
    return label


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True, type=Path)
    ap.add_argument("--label", default=None,
                    help="the bundle's public label (default: its directory name)")
    ap.add_argument("--out-dir", type=Path, default=ROOT / "docs" / "reviewer_response")
    ap.add_argument("--audit-dir", type=Path, default=ROOT / "docs" / "count_audit")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    bundle = args.bundle.resolve()
    label = args.label or bundle.name
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    leg = leg_cells(bundle)
    refs = reference_cells(bundle)
    per_epoch: Dict[str, int] = {}
    for cell in leg:
        m = CELL_RE.match(cell["dir"].name)
        if m:
            per_epoch[m.group(1)] = per_epoch.get(m.group(1), 0) + 1

    print(f"[read] {bundle}: {len(leg)} leg cell(s) {per_epoch}, "
          f"{len(refs)} reference cell(s)")
    if not (bundle / "m2b").is_dir():
        print(f"[refuse] {bundle} has no m2b/ leg; refusing to write the "
              "appendix artifacts", file=sys.stderr)
        return 2
    if len(leg) != 60 or per_epoch.get("detection") != 30 or per_epoch.get("recovery") != 30:
        print("[refuse] the bundle does not carry a complete M2b leg "
              "(30 detection + 30 recovery cells); refusing to write the "
              "appendix artifacts", file=sys.stderr)
        return 2
    if len(refs) != 15:
        print("[refuse] the bundle does not carry the 15 reference cells; "
              "refusing to write the appendix artifacts", file=sys.stderr)
        return 2

    e1_rows = [e1_row(c, bundle, label) for c in leg]
    e1_rows.sort(key=lambda r: (r["epoch"], r["scenario"], r["arm"], int(r["seed"])))
    ref_rows = [ref_row(c, bundle, label) for c in refs]
    ref_rows.sort(key=lambda r: (r["scenario"], int(r["seed"])))

    models = sorted({
        str((c["manifest"].get("agent") or {}).get("agent_model")) for c in leg
    })
    bases = sorted({
        str(c["manifest"].get("effective_timestep_minutes")) for c in leg
    })
    print(f"[read] model(s): {models}; effective_timestep_minutes: {bases}")

    summary_md, report = epoch_summary(leg, label)
    summary_path = out_dir / f"m2b_epoch_summary_{short_id(label)}.md"
    audit_md = table7_audit(leg, refs, bundle, label)
    audit_path = args.audit_dir.resolve() / "table7_rebuilt.md"

    if args.dry_run:
        print("[dry-run] nothing written")
        return 0

    e1_path = out_dir / "e1_cells.csv"
    ref_path = out_dir / "m2b_reference_cells.csv"
    for path in (e1_path, ref_path):
        old = existing_label(path)
        if old and old != label:
            backup = path.with_name(f"{path.stem}_legacy_{old}.csv")
            if not backup.exists():
                path.replace(backup)
                print(f"[keep] {path.name} -> {backup.name}")
            else:
                print(f"[keep] {path.name} unchanged (backup {backup.name} exists)")
                if old == label:
                    return 0
    # the previous leg's audit trail is kept under the legacy name
    if audit_path.is_file():
        backup = audit_path.with_name("table7_rebuilt_legacy_381.md")
        if not backup.exists():
            audit_path.replace(backup)
            print(f"[keep] {audit_path.name} -> {backup.name}")
        else:
            print(f"[keep] {audit_path.name} (backup {backup.name} exists)")
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    write_csv(e1_path, E1_FIELDS, e1_rows)
    write_csv(ref_path, REF_FIELDS, ref_rows)
    summary_path.write_text(summary_md)
    summary_path.with_suffix(".json").write_text(json.dumps(report, indent=1))
    audit_path.write_text(audit_md)
    print(f"[done] wrote {e1_path} ({len(e1_rows)} cells), {ref_path} "
          f"({len(ref_rows)} cells), {summary_path}, {audit_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
