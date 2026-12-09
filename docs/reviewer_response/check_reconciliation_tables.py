#!/usr/bin/env python3
"""Check the paper's §4.5 worked-day reconciliation tables against the bundle.

Section 4.5 is the paper's one audited day: the device power, the building
power and the settlement ledger, from the same run, derived from the
bundle's own trajectories and settlement records.  It is the most
audit-sensitive table in the paper, and its numbers were checked by hand
rather than by a gate, so a stale or transcribed value could survive.

This derives the three tables from the bundle (the same derivation the
refresh tool's ``--recon-derive`` mode uses) and compares every cell with
the table the paper carries.

    python3 docs/reviewer_response/check_reconciliation_tables.py \\
        --bundle /home/user/OpenBot/Shared/paper_artifacts_384 \\
        --run scenario_a:rule_based:42

Exit status 0 means the paper's tables are the bundle's; 1 means one cell
is not.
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

TOL = 5e-3


def table_body(tex: str, label: str) -> List[List[str]]:
    """The rows of the tabular that carries `label`, as cell lists."""
    m = re.search(
        r"\\label\{" + re.escape(label) + r"\}(.*?)\\end\{tabular\}",
        tex,
        re.DOTALL,
    )
    if not m:
        raise SystemExit(f"[recon-tables] the paper has no table labelled {label}")
    body = m.group(1)
    body = body.split("\\midrule", 1)[-1]
    body = body.split("\\bottomrule", 1)[0]
    rows = []
    for raw in body.split("\\\\"):
        raw = raw.strip()
        if not raw:
            continue
        cells = [c.strip() for c in raw.split("&")]
        rows.append(cells)
    return rows


def num(cell: str) -> float:
    """A table cell as a number (the paper writes +1.08 and -0.00)."""
    cell = cell.strip().replace("$", "").replace("\\", "").replace(",", "")
    return float(cell)


def signed(value: float, digits: int = 2) -> str:
    return f"{value:+.{digits}f}"


def check(tex: str, bundle: Path, run: str, day_start: int) -> List[str]:
    problems: List[str] = []
    values = refresh.derive_recon(refresh.Bundle(bundle), run, day_start)

    # ---- the device table ---------------------------------------------------
    rows = table_body(tex, "tab:recon-devices")
    want = values.get("devices", [])
    if len(rows) != len(want):
        problems.append(
            f"the device table has {len(rows)} rows, the bundle's derivation "
            f"has {len(want)}"
        )
    for row, exp in zip(rows, want):
        if len(row) < 5:
            problems.append(f"a device row has {len(row)} cells: {row}")
            continue
        if row[0].strip() != str(exp["timestep"]):
            problems.append(
                f"device row {row}: the paper's timestep is {row[0]}, the "
                f"bundle's is {exp['timestep']}"
            )
        if row[1].replace("\\_", "_") != exp["asset"]:
            problems.append(
                f"device row {row}: the paper's asset is {row[1]}, the "
                f"bundle's is {exp['asset']}"
            )
        for cell, key in ((row[2], "requested_kw"), (row[3], "applied_kw")):
            if abs(num(cell) - exp[key]) > 10 ** -3:
                problems.append(
                    f"device row {row}: the paper's {key} is {cell}, the "
                    f"bundle's is {exp[key]:.3f}"
                )
        within = "yes" if exp["within_limits"] else "no"
        if row[4].strip() != within:
            problems.append(
                f"device row {row}: the paper's within-limits cell is {row[4]}, "
                f"the bundle's is {within}"
            )

    # ---- the building table -------------------------------------------------
    rows = table_body(tex, "tab:recon-buildings")
    want = values.get("buildings", [])
    if len(rows) != len(want):
        problems.append(
            f"the building table has {len(rows)} rows, the bundle's derivation "
            f"has {len(want)}"
        )
    for row, exp in zip(rows, want):
        if len(row) < 5:
            problems.append(f"a building row has {len(row)} cells: {row}")
            continue
        if row[0].replace("\\_", "_") != exp["building"]:
            problems.append(
                f"building row {row}: the paper's building is {row[0]}, the "
                f"bundle's is {exp['building']}"
            )
        for cell, key in (
            (row[1], "net_load_kwh"),
            (row[2], "pv_kwh"),
            (row[3], "storage_kwh"),
            (row[4], "net_demand_kwh"),
        ):
            if abs(num(cell) - exp[key]) > TOL:
                problems.append(
                    f"building row {row}: the paper's {key} is {cell}, the "
                    f"bundle's is {exp[key]:.2f}"
                )

    # ---- the ledger table ---------------------------------------------------
    rows = table_body(tex, "tab:recon-ledger")
    ledger = values.get("ledger", {})
    tou = ledger.get("pool_tou", {})
    p2p = ledger.get("p2p", {})
    checks = [
        # (the row's label in the paper, the path into the bundle's leg
        #  record, the digits the paper prints it with)
        ("Community volume traded (kWh)", ("volume_kwh",), 2),
        ("Clearing / settlement price", ("price",), 4),
        ("Member transfer, building_0", ("transfers", "building_0"), 2),
        ("Member transfer, building_2", ("transfers", "building_2"), 2),
        ("Internal settlement sum", ("internal_sum",), 2),
        ("Community cost, full run", ("community_cost_run",), 2),
    ]
    by_label = {r[0].replace("\\_", "_").strip(): r for r in rows if r}
    for label, path, digits in checks:
        row = next(
            (r for name, r in by_label.items() if name.startswith(label)), None
        )
        if row is None:
            problems.append(f"the ledger table has no row named {label!r}")
            continue
        if len(row) < 3:
            problems.append(f"the ledger row {label!r} has {len(row)} cells")
            continue
        for cell, leg, src in ((row[1], "pool_tou", tou), (row[2], "p2p", p2p)):
            want_value = src
            for part in path:
                if not isinstance(want_value, dict):
                    want_value = None
                    break
                want_value = want_value.get(part)
            if want_value is None:
                problems.append(
                    f"the bundle's {leg} ledger has no {'.'.join(path)} for the "
                    f"row {label!r}"
                )
                continue
            if abs(num(cell) - want_value) > 10 ** -(digits - 1):
                problems.append(
                    f"the ledger row {label!r} ({leg}): the paper's value is "
                    f"{cell}, the bundle's is {want_value:.{digits}f}"
                )
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True, type=Path)
    ap.add_argument("--tex", type=Path, default=TEX)
    ap.add_argument("--run", default="scenario_a:rule_based:42")
    ap.add_argument("--day-start", type=int, default=0)
    args = ap.parse_args()
    bundle = args.bundle.resolve()
    if not bundle.is_dir():
        print(f"[recon-tables] bundle not found: {bundle}", file=sys.stderr)
        return 2
    tex = args.tex.read_text()
    problems = check(tex, bundle, args.run, args.day_start)
    if problems:
        print("[recon-tables] FAIL:", file=sys.stderr)
        for p in problems:
            print(f"  {p}", file=sys.stderr)
        return 1
    print(
        "[recon-tables] OK: the paper's three worked-day tables (devices, "
        f"buildings, ledger) are the bundle's, for {args.run}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
