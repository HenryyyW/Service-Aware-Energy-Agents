#!/usr/bin/env python3
"""Verify the regenerated figures carry the 382 numbers.

The figure generator aggregates the bundle's raw_results.json itself.  This
script checks its aggregation against an independent computation (median /
min / max / mean straight from the JSON, no shared helper), so the published
figure cannot silently disagree with the paper's tables.

It also checks that every arm the paper reports is present in the figure
data - the 381 -> 382 controller-key rename (rl_single -> rl) is exactly the
kind of change that can drop an arm from a plot without any error.
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

REPO = Path("/home/user/OpenBot/Shared/clver-paper")
BUNDLE = Path("/home/user/OpenBot/Shared/paper_artifacts_382/matrix/pool_tou")

sys.path.insert(0, str(REPO))
from experiments.make_figures import (  # noqa: E402
    D1_DISTRIBUTION_METRICS,
    distribution_center,
    load_results,
    summarize,
)

rows = load_results(BUNDLE)
summary = summarize(rows, ["total_cost", "peak_demand_kw", "ev_completion_rate"])

failures = []
print(f"figure data: {len(rows)} rows -> {len(summary)} (scenario, controller) records")
print(f"controllers in the figure: {sorted({r['controller'] for r in summary})}")
print(f"D1 distribution metrics: {D1_DISTRIBUTION_METRICS}")

for record in summary:
    scenario = record["scenario"]
    controller = record["controller"]
    values = [
        float(row["total_cost"])
        for row in rows
        if row["scenario"] == scenario and row["controller"] == controller
    ]
    expected_median = statistics.median(values)
    expected_min = min(values)
    expected_max = max(values)
    plotted = distribution_center(record, "total_cost")
    if abs(plotted - expected_median) > 1e-9:
        failures.append(
            f"{scenario}/{controller}: plotted centre {plotted} != median {expected_median}"
        )
    stats = record["total_cost"]
    if abs(float(stats["min"]) - expected_min) > 1e-9:
        failures.append(f"{scenario}/{controller}: min mismatch")
    if abs(float(stats["max"]) - expected_max) > 1e-9:
        failures.append(f"{scenario}/{controller}: max mismatch")
    if int(stats["count"]) != len(values):
        failures.append(f"{scenario}/{controller}: n mismatch")

# The arms the paper's tables report must all be in the figure data.
expected_arms = {"rule_based", "multi_agent", "centralized", "mpc", "rl"}
present = {record["controller"] for record in summary}
if present != expected_arms:
    failures.append(f"figure arms {sorted(present)} != {sorted(expected_arms)}")

# Spot values the paper quotes, on the plotted (median) basis.
quoted = {
    ("scenario_a", "rule_based"): 177.45,
    ("scenario_c", "rule_based"): 127.41,
    ("scenario_d", "rule_based"): 177.45,
    ("scenario_e", "rule_based"): 177.55,
    ("scenario_b", "mpc"): 274.66,
}
for (scenario, controller), expected in quoted.items():
    match = next(
        (
            record
            for record in summary
            if record["scenario"] == scenario and record["controller"] == controller
        ),
        None,
    )
    if match is None:
        failures.append(f"{scenario}/{controller}: missing from the figure data")
        continue
    plotted = distribution_center(match, "total_cost")
    ok = abs(plotted - expected) <= 0.005
    print(
        f"  {scenario}/{controller}: plotted median {plotted:.2f} (paper says {expected:.2f})"
    )
    if not ok:
        failures.append(
            f"{scenario}/{controller}: plotted {plotted} != paper {expected}"
        )

if failures:
    print("\nFAILURES:")
    for failure in failures:
        print("  -", failure)
    raise SystemExit(1)
print("\nOK: the regenerated figure data matches the paper's 382 values.")
