#!/usr/bin/env python3
"""Compare EV-charge timing before and after the agent-clock fix.

This reads existing trajectories only; it does not run a simulation. The
``same_record`` columns reproduce a direct trajectory-field audit. The
``request_aligned`` columns use the previous record's post-step observations,
which represent the state at which the current request was made.
"""

from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path
from typing import Any, Iterable


def records(run_dir: Path) -> Iterable[dict[str, Any]]:
    plain = run_dir / "trajectories.jsonl"
    compressed = run_dir / "trajectories.jsonl.gz"
    if plain.exists():
        with plain.open(encoding="utf-8") as handle:
            for line in handle:
                yield json.loads(line)
        return
    with gzip.open(compressed, "rt", encoding="utf-8") as handle:
        for line in handle:
            yield json.loads(line)


def measure(run_dir: Path) -> dict[str, Any]:
    request_count = 0
    same_record_disconnected = 0
    request_aligned_disconnected = 0
    previous_observations = None
    for record in records(run_dir):
        request_observations = (
            previous_observations
            if previous_observations is not None
            else record["observations"]
        )
        for action in record["requested_actions"]:
            if action["action_type"] != "ev_charge":
                continue
            request_count += 1
            building_id = action["asset_id"].split("_ev_")[0]
            key = f"{building_id}_ev_0_connected"
            if not record["observations"].get(key):
                same_record_disconnected += 1
            if not request_observations.get(key):
                request_aligned_disconnected += 1
        previous_observations = record["observations"]

    result = json.loads((run_dir / "result.json").read_text())
    return {
        "run_dir": str(run_dir),
        "requests": request_count,
        "same_record": {
            "disconnected": same_record_disconnected,
            "connected": request_count - same_record_disconnected,
            "connected_fraction": (
                (request_count - same_record_disconnected) / request_count
                if request_count
                else None
            ),
        },
        "request_aligned": {
            "disconnected": request_aligned_disconnected,
            "connected": request_count - request_aligned_disconnected,
            "connected_fraction": (
                (request_count - request_aligned_disconnected) / request_count
                if request_count
                else None
            ),
        },
        "total_cost": result["energy"]["total_cost"],
        "ev_completion_rate": result["service"]["ev_completion_rate"],
        "peak_demand_kw": result["energy"]["peak_demand_kw"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before-rule", type=Path, required=True)
    parser.add_argument("--before-multi", type=Path, required=True)
    parser.add_argument("--after-rule", type=Path, required=True)
    parser.add_argument("--after-multi", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    report = {
        "rule_based": {
            "before": measure(args.before_rule),
            "after": measure(args.after_rule),
        },
        "multi_agent": {
            "before": measure(args.before_multi),
            "after": measure(args.after_multi),
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")

    for controller, pair in report.items():
        for basis in ("same_record", "request_aligned"):
            before = pair["before"][basis]
            after = pair["after"][basis]
            print(
                f"{controller} {basis}: "
                f"{before['connected_fraction']:.4%} -> "
                f"{after['connected_fraction']:.4%} connected "
                f"({before['disconnected']} -> {after['disconnected']} disconnected)"
            )
    print(f"Wrote {args.output}")


if __name__ == "__main__":
    main()
