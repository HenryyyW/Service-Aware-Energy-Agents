#!/usr/bin/env python3
"""Re-derive the Scenario-C grid-exchange claim from the CityLearn 3.8.1 legs.

Background
----------
The paper used to state, in the pool-TOU results paragraph, that "Scenario C
remains a net energy exporter under the repaired PV path (grid export
245--253 vs.\\ import 138--148 kWh per run)". Those numbers were introduced in
commit 0fda3e1 (2026-11-14) from the **3.0.2-era B-axis re-run**
(``baxis_rerun_pooltou``, commit 9763bd7b0); the Stage 4 migration to the
CityLearn 3.8.1 legs of record rewrote every cost and KPI number but left that
sentence untouched. The quoted pair was never a well-defined quantity even in
its own generation (its two endpoints are the global min/max over the whole
50-cell Scenario-C set, not a per-controller range).

This script recomputes the claim from the 3.8.1 bundle so the paper's numbers
are machine-derived rather than hand-entered, and reports the direction of
the grid exchange per controller so the sentence can state it correctly
(the direction is controller-dependent, not a property of the scenario).

Two accounting bases exist and must not be mixed:

* **KPI basis** -- ``result.json`` -> ``kpis[].grid_import_kwh`` and
  ``energy.grid_export_kwh``: the whole-building grid exchange. This is the
  basis the paper's other grid numbers use (e.g. the Scenario-A rule-based
  import mean of 198.48 kWh in ``analysis/d_pool_tou_vs_rule_based.md``).
* **Community basis** -- ``kpis.json`` -> ``total_grid_import_kwh`` /
  ``total_grid_export_kwh``: the post-settlement community totals.

The script reports both and writes the summary the paper quotes from.

Usage::

    python docs/scenario_c_grid_exchange.py
    python docs/scenario_c_grid_exchange.py \\
        --bundle /home/user/OpenBot/Shared/paper_artifacts_381 \\
        --out docs/scenario_c_grid_exchange.md
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

SCENARIO = "scenario_c"
SEEDS = (42, 123, 456, 789, 999, 1234, 2024, 3456, 5555, 8888)
CONTROLLERS = ("rule_based", "multi_agent", "centralized", "mpc", "rl")
LEGS = ("pool_tou", "lmp", "p2p")

DEFAULT_BUNDLE = Path("/home/user/OpenBot/Shared/paper_artifacts_381")


def _cell_dir(bundle: Path, leg: str, controller: str, seed: int) -> Path:
    return bundle / "matrix" / leg / SCENARIO / f"{SCENARIO}_{controller}_{seed}"


def _read_cell(bundle: Path, leg: str, controller: str, seed: int):
    """Return (kpi_import, kpi_export, comm_import, comm_export, total_cost).

    ``None`` entries mean the field is absent from that cell; they are never
    silently coerced to zero.
    """
    cell = _cell_dir(bundle, leg, controller, seed)
    result_path = cell / "result.json"
    kpis_path = cell / "kpis.json"
    if not result_path.exists():
        return None

    result = json.loads(result_path.read_text())
    kpi_map = {x["kpi_id"]: x.get("value") for x in (result.get("kpis") or [])}
    energy = result.get("energy") or {}

    comm_import = comm_export = None
    if kpis_path.exists():
        comm = json.loads(kpis_path.read_text())
        comm_import = comm.get("total_grid_import_kwh")
        comm_export = comm.get("total_grid_export_kwh")

    return (
        kpi_map.get("grid_import_kwh"),
        energy.get("grid_export_kwh"),
        comm_import,
        comm_export,
        kpi_map.get("total_cost"),
    )


def collect(bundle: Path, leg: str):
    """Collect the Scenario-C cells of one leg, grouped by controller."""
    by_controller = {}
    for controller in CONTROLLERS:
        rows = []
        for seed in SEEDS:
            cell = _read_cell(bundle, leg, controller, seed)
            if cell is not None:
                rows.append(
                    {
                        "seed": seed,
                        **dict(
                            zip(
                                (
                                    "kpi_import",
                                    "kpi_export",
                                    "comm_import",
                                    "comm_export",
                                    "total_cost",
                                ),
                                cell,
                            )
                        ),
                    }
                )
        if rows:
            by_controller[controller] = rows
    return by_controller


def _span(values):
    vals = [v for v in values if v is not None]
    if not vals:
        return None
    return (min(vals), max(vals))


def summarise(bundle: Path, leg: str, basis: str) -> dict:
    """Summarise one leg on one accounting basis.

    ``basis`` is ``"kpi"`` (whole-building grid exchange) or ``"community"``
    (post-settlement community totals).
    """
    import_key = "kpi_import" if basis == "kpi" else "comm_import"
    export_key = "kpi_export" if basis == "kpi" else "comm_export"

    per_controller = {}
    for controller, rows in collect(bundle, leg).items():
        imports = [r[import_key] for r in rows]
        exports = [r[export_key] for r in rows]
        costs = [r["total_cost"] for r in rows]
        import_span = _span(imports)
        export_span = _span(exports)
        nets = [
            e - i for e, i in zip(exports, imports) if e is not None and i is not None
        ]
        per_controller[controller] = {
            "n": len(rows),
            "import_min": import_span[0] if import_span else None,
            "import_max": import_span[1] if import_span else None,
            "export_min": export_span[0] if export_span else None,
            "export_max": export_span[1] if export_span else None,
            "net_min": min(nets) if nets else None,
            "net_max": max(nets) if nets else None,
            "net_exporter_cells": sum(1 for x in nets if x > 0),
            "net_importer_cells": sum(1 for x in nets if x < 0),
            "negative_cost_cells": sum(1 for c in costs if c is not None and c < 0),
        }

    all_imports = [
        r[import_key]
        for rows in collect(bundle, leg).values()
        for r in rows
        if r[import_key] is not None
    ]
    all_exports = [
        r[export_key]
        for rows in collect(bundle, leg).values()
        for r in rows
        if r[export_key] is not None
    ]
    all_nets = []
    for rows in collect(bundle, leg).values():
        for r in rows:
            if r[export_key] is not None and r[import_key] is not None:
                all_nets.append(r[export_key] - r[import_key])
    all_costs = [
        r["total_cost"]
        for rows in collect(bundle, leg).values()
        for r in rows
        if r["total_cost"] is not None
    ]

    return {
        "leg": leg,
        "basis": basis,
        "per_controller": per_controller,
        "all": {
            "n": len(all_costs),
            "import_min": min(all_imports) if all_imports else None,
            "import_max": max(all_imports) if all_imports else None,
            "export_min": min(all_exports) if all_exports else None,
            "export_max": max(all_exports) if all_exports else None,
            "net_min": min(all_nets) if all_nets else None,
            "net_max": max(all_nets) if all_nets else None,
            "net_exporter_cells": sum(1 for x in all_nets if x > 0),
            "net_importer_cells": sum(1 for x in all_nets if x < 0),
            "negative_cost_cells": sum(1 for c in all_costs if c < 0),
        },
    }


def render(bundle: Path) -> str:
    lines = [
        "# Scenario-C grid exchange, recomputed from the CityLearn 3.8.1 bundle",
        "",
        f"Bundle: `{bundle}`",
        "",
        "Scenario C, 5 controllers x 10 seeds per leg. Two accounting bases are",
        "reported; they must not be mixed. The **KPI basis** is the whole-building",
        "grid exchange (`result.json` -> `kpis[].grid_import_kwh`,",
        "`energy.grid_export_kwh`) and is the basis the paper's other grid numbers",
        "use. The **community basis** is the post-settlement community total",
        "(`kpis.json` -> `total_grid_import_kwh` / `total_grid_export_kwh`).",
        "",
    ]

    for leg in LEGS:
        for basis in ("kpi", "community"):
            summary = summarise(bundle, leg, basis)
            if not summary["per_controller"]:
                continue
            lines.append(f"## {leg} leg — {basis} basis")
            lines.append("")
            lines.append(
                "| controller | n | import (kWh) | export (kWh) | net (kWh) | "
                "net-exporter cells | negative-cost cells |"
            )
            lines.append("|---|---|---|---|---|---|---|")
            for controller in CONTROLLERS:
                row = summary["per_controller"].get(controller)
                if row is None:
                    continue
                lines.append(
                    f"| {controller} | {row['n']} | "
                    f"{row['import_min']:.2f}–{row['import_max']:.2f} | "
                    f"{row['export_min']:.2f}–{row['export_max']:.2f} | "
                    f"{row['net_min']:+.2f} to {row['net_max']:+.2f} | "
                    f"{row['net_exporter_cells']}/{row['n']} | "
                    f"{row['negative_cost_cells']}/{row['n']} |"
                )
            all_row = summary["all"]
            lines.append(
                f"| **all** | {all_row['n']} | "
                f"{all_row['import_min']:.2f}–{all_row['import_max']:.2f} | "
                f"{all_row['export_min']:.2f}–{all_row['export_max']:.2f} | "
                f"{all_row['net_min']:+.2f} to {all_row['net_max']:+.2f} | "
                f"{all_row['net_exporter_cells']}/{all_row['n']} | "
                f"{all_row['negative_cost_cells']}/{all_row['n']} |"
            )
            lines.append("")

    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, default=DEFAULT_BUNDLE)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    if not args.bundle.is_dir():
        print(f"bundle not found: {args.bundle}")
        return 1

    text = render(args.bundle)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)
        print(f"wrote {args.out}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
