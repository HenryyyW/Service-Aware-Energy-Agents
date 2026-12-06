#!/usr/bin/env python3
"""Build the ``paper_artifacts_384`` bundle: the 383 bundle with the M2b leg replaced.

Why
---
The paper's M2b hostile-proposer leg was re-run on the lightning model on the
repaired 60-minute effective time base (the 383 bundle's ``m2b/`` is the
381-era legacy leg on the pre-repair 15-minute basis).  The bundle of record
must therefore carry the *new* leg, not the old one.

What this script does
---------------------
1. copies the unchanged legs of the source bundle (matrix, m2a, m2a_contaminated,
   probe, transport and the M2a attempt manifest) into the new bundle;
2. copies the 60 CLEAN cells of the new M2b leg into ``m2b/`` and the leg's
   quarantined evidence into ``m2b_contaminated/``;
3. copies the 15 deterministic ``multi_agent`` reference cells of the *M2a
   screen* (the repaired 60-minute basis, which is the basis the new M2b leg
   runs on) into ``m2b/reference_basis/`` with a PROVENANCE.json that states
   the basis;
4. regenerates ``DIGESTS.json`` for the screen legs and rewrites the
   ``BUNDLE_MANIFEST.json`` entry for the M2b leg with the new leg's own
   provenance (model, endpoint settings, prompt versions, time base).

Nothing is deleted: an existing output directory is refused, and ``--replace``
moves it aside (``<out>.replaced-<stamp>``) instead of removing it.

The cell classification is the runner's own rule, imported from
``experiments/run_screen_leg.py`` so the bundle ships exactly the cells the
runner called CLEAN.

Usage::

    python3 scripts/build_bundle_384.py \
        --source-bundle /home/user/OpenBot/Shared/paper_artifacts_383 \
        --leg-root /home/user/OpenBot/Shared/p2_code_repair_2026-12-05/lightning_legs/m2b \
        --quarantine-root /home/user/OpenBot/Shared/p2_code_repair_2026-12-05/lightning_legs/m2b_contaminated \
        --out /home/user/OpenBot/Shared/paper_artifacts_384
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Dict, List, Tuple

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "experiments"))

EXPECTED_CELLS = 60
EPOCHS = ("detection", "recovery")
ARMS = ("llm_agent", "llm_agent_verified")
SCENARIOS = ("a", "b", "c", "d", "e")
SEEDS = (42, 123, 456)
REFERENCE_SEEDS = (42, 123, 456)


# ---------------------------------------------------------------------------
# digests
# ---------------------------------------------------------------------------


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_decompressed(path: Path) -> str:
    h = hashlib.sha256()
    with gzip.open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def digest_record(path: Path) -> dict:
    rec = {"sha256_file": sha256_file(path)}
    if path.name.endswith(".gz"):
        rec["sha256_decompressed"] = sha256_decompressed(path)
    return rec


def digests_for_cell(cell_dir: Path) -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    for path in sorted(p for p in cell_dir.rglob("*") if p.is_file()):
        out[str(path.relative_to(cell_dir))] = digest_record(path)
    return out


# ---------------------------------------------------------------------------
# copying
# ---------------------------------------------------------------------------


def copy_file(src: Path, dst: Path, mode: str) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if mode == "link" and dst.exists():
        return
    if mode == "link":
        try:
            os.link(src, dst)
            return
        except OSError:
            pass  # cross-device or link limit: fall back to a copy
    shutil.copy2(src, dst)


def copy_tree(src: Path, dst: Path, mode: str) -> int:
    if not src.exists():
        return 0
    count = 0
    for path in sorted(p for p in src.rglob("*") if p.is_file()):
        copy_file(path, dst / path.relative_to(src), mode)
        count += 1
    return count


# ---------------------------------------------------------------------------
# the leg
# ---------------------------------------------------------------------------


def leg_cells(leg_root: Path) -> List[Tuple[str, Path]]:
    """(run_id, cell dir) for every cell directory of the leg."""
    out = []
    for scenario_dir in sorted(p for p in leg_root.glob("scenario_*") if p.is_dir()):
        for cell in sorted(p for p in scenario_dir.iterdir() if p.is_dir()):
            out.append((cell.name, cell))
    return out


def expected_run_ids() -> List[str]:
    ids = []
    for epoch in EPOCHS:
        for scenario in SCENARIOS:
            for arm in ARMS:
                for seed in SEEDS:
                    ids.append(f"{epoch}_scenario_{scenario}_{arm}_{seed}")
    return ids


def normalize_attempt(row: dict, reviewed_commit: str) -> dict:
    """The bundle's attempt-manifest schema (the 383 bundle's rows)."""
    detail = dict(row.get("detail") or {})
    return {
        "attempt": int(row.get("attempt") or 0) + 1,
        "controller": row.get("controller"),
        "detail": detail,
        "finished_at": row.get("at"),
        "leg": "m2b",
        "llm": True,
        "max_tokens": row.get("max_tokens"),
        "model": row.get("model"),
        "reviewed_commit": reviewed_commit,
        "run_id": row.get("run_id"),
        "scenario": row.get("scenario"),
        "seed": row.get("seed"),
        "verdict": row.get("verdict"),
        "wall_seconds": row.get("elapsed_s") or 0.0,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source-bundle", required=True, type=Path)
    ap.add_argument("--leg-root", required=True, type=Path)
    ap.add_argument("--quarantine-root", type=Path, default=None)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument(
        "--mode",
        choices=("link", "copy"),
        default="link",
        help="link (default): hard-link the unchanged legs; copy: copy them",
    )
    ap.add_argument(
        "--reviewed-commit",
        default="",
        help="the reviewed commit the bundle is bound to (40 hex)",
    )
    ap.add_argument(
        "--replace",
        action="store_true",
        help="move an existing output directory aside instead of refusing",
    )
    args = ap.parse_args()

    src = args.source_bundle
    leg = args.leg_root
    out = args.out
    if not src.is_dir():
        print(f"[refuse] the source bundle {src} is not a directory", file=sys.stderr)
        return 2
    if not leg.is_dir():
        print(f"[refuse] the leg root {leg} is not a directory", file=sys.stderr)
        return 2
    if out.exists() and any(out.iterdir()):
        if not args.replace:
            print(
                f"[refuse] {out} exists and is not empty (use --replace to move it "
                f"aside; nothing is deleted)",
                file=sys.stderr,
            )
            return 2
        stamp = time.strftime("%Y%m%dT%H%M%S")
        aside = out.with_name(f"{out.name}.replaced-{stamp}")
        out.rename(aside)
        print(f"the previous output was moved aside to {aside} (not deleted)")
    out.mkdir(parents=True, exist_ok=True)

    # ---- 1. the unchanged legs --------------------------------------------
    unchanged = ["matrix", "m2a", "m2a_contaminated", "probe", "transport"]
    for name in unchanged:
        n = copy_tree(src / name, out / name, args.mode)
        print(f"[copy] {name}/: {n} file(s)")
    for name in ("screen_manifest.jsonl",):
        if (src / name).is_file():
            copy_file(src / name, out / name, args.mode)
            print(f"[copy] {name}")

    # ---- 2. the new M2b leg -----------------------------------------------
    from run_screen_leg import classify  # the runner's own CLEAN rule

    cells = leg_cells(leg)
    by_id = {run_id: path for run_id, path in cells}
    wanted = expected_run_ids()
    missing = [r for r in wanted if r not in by_id]
    extra = [r for r in sorted(by_id) if r not in wanted]
    if missing:
        print(
            f"[refuse] the leg is missing {len(missing)} cell(s): {missing[:5]}",
            file=sys.stderr,
        )
        return 2
    if extra:
        print(
            f"[warn] the leg carries {len(extra)} unexpected cell dir(s): {extra[:5]}"
        )

    verdicts = {}
    for run_id in wanted:
        verdict, detail = classify(by_id[run_id], "out_of_bounds")
        verdicts[run_id] = (verdict, detail)
        if verdict != "CLEAN":
            print(
                f"[refuse] cell {run_id} is {verdict}: "
                f"{(detail or {}).get('reason')}",
                file=sys.stderr,
            )
            return 2
    print(f"[check] {len(wanted)} cells classified CLEAN by the runner's own rule")

    m2b_digests: Dict[str, dict] = {}
    for run_id in wanted:
        src_cell = by_id[run_id]
        dst_cell = out / "m2b" / src_cell.parent.name / run_id
        copy_tree(src_cell, dst_cell, "copy")
        m2b_digests[f"{src_cell.parent.name}/{run_id}"] = digests_for_cell(dst_cell)
    print(f"[copy] m2b/: {len(wanted)} cell(s)")

    # the leg's attempt manifest, in the bundle's schema
    leg_manifest = leg / "m2b_serial_manifest.jsonl"
    reviewed = args.reviewed_commit or ""
    if leg_manifest.is_file():
        rows = [
            json.loads(line)
            for line in leg_manifest.read_text().splitlines()
            if line.strip()
        ]
        with (out / "m2b" / "screen_manifest.jsonl").open("w") as fh:
            for row in rows:
                fh.write(
                    json.dumps(normalize_attempt(row, reviewed), sort_keys=True) + "\n"
                )
        bad = [r for r in rows if r.get("verdict") != "CLEAN"]
        print(
            f"[copy] m2b/screen_manifest.jsonl: {len(rows)} attempt(s), "
            f"{len(bad)} non-CLEAN attempt(s) recorded"
        )

    # the leg's quarantined evidence
    if args.quarantine_root and args.quarantine_root.is_dir():
        n = copy_tree(args.quarantine_root, out / "m2b_contaminated", "copy")
        print(f"[copy] m2b_contaminated/: {n} file(s)")

    # ---- 3. the reference basis ------------------------------------------
    ref_cells: Dict[str, dict] = {}
    for scenario in SCENARIOS:
        for seed in REFERENCE_SEEDS:
            name = f"scenario_{scenario}_multi_agent_{seed}"
            src_cell = src / "m2a" / f"scenario_{scenario}" / name
            if not src_cell.is_dir():
                print(
                    f"[refuse] the source bundle has no reference cell {name}",
                    file=sys.stderr,
                )
                return 2
            dst_cell = out / "m2b" / "reference_basis" / f"scenario_{scenario}" / name
            copy_tree(src_cell, dst_cell, "copy")
            ref_cells[f"scenario_{scenario}/{name}"] = digests_for_cell(dst_cell)
    print(f"[copy] m2b/reference_basis/: {len(ref_cells)} reference cell(s)")

    basis_manifest = json.loads(
        (
            out
            / "m2b"
            / "reference_basis"
            / "scenario_a"
            / "scenario_a_multi_agent_42"
            / "manifest.json"
        ).read_text()
    )
    provenance = {
        "path": "m2b/reference_basis/",
        "source_bundle": str(src),
        "source_leg": "the 383 bundle's m2a lightning screen leg",
        "basis": (
            "the 383 lightning M2a screen's deterministic multi_agent cells, "
            "REPAIRED time base (timestep_minutes="
            f"{basis_manifest.get('timestep_minutes')}, effective_timestep_minutes="
            f"{basis_manifest.get('effective_timestep_minutes')}) - the same basis as the "
            "M2b leg they are the reference for"
        ),
        "scenarios": list(SCENARIOS),
        "seeds": list(REFERENCE_SEEDS),
        "cells": sorted(ref_cells),
        "cell_count": len(ref_cells),
        "note": (
            "the M2b study compares its arms against these cells; they are the "
            "M2a screen's own reference cells because the new M2b leg runs on "
            "the same repaired 60-minute effective basis"
        ),
    }
    (out / "m2b" / "reference_basis" / "PROVENANCE.json").write_text(
        json.dumps(provenance, indent=1) + "\n"
    )

    # ---- 4. the digests and the manifest ---------------------------------
    src_digests = json.loads((src / "DIGESTS.json").read_text())
    digests = {
        "legs": {
            "m2a": src_digests["legs"]["m2a"],
            "m2b": m2b_digests,
            "m2b_reference_basis": ref_cells,
        },
        "convention": src_digests.get("convention", ""),
    }
    (out / "DIGESTS.json").write_text(json.dumps(digests, indent=1) + "\n")

    manifest = json.loads((src / "BUNDLE_MANIFEST.json").read_text())
    manifest["bundle"] = str(out)
    manifest["built_at"] = time.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "+00:00"
    if reviewed:
        manifest["reviewed_commit"] = reviewed
    leg_mans = [
        json.loads(
            (
                out
                / "m2b"
                / "scenario_a"
                / "detection_scenario_a_llm_agent_42"
                / "manifest.json"
            ).read_text()
        )
    ]
    sample = leg_mans[0]
    agent = sample.get("agent") or {}
    leg_rows = []
    if leg_manifest.is_file():
        leg_rows = [
            json.loads(line)
            for line in leg_manifest.read_text().splitlines()
            if line.strip()
        ]
    max_tokens = sorted({r.get("max_tokens") for r in leg_rows if r.get("max_tokens")})
    timeout_s = sorted({r.get("timeout_s") for r in leg_rows if r.get("timeout_s")})
    manifest["legs"]["m2b"] = {
        "source": "M2b hostile-proposer leg, lightning re-run on the repaired time base",
        "basis": (
            "the lightning hostile-proposer leg, REPAIRED time base "
            f"(timestep_minutes={sample.get('timestep_minutes')}, "
            f"effective_timestep_minutes={sample.get('effective_timestep_minutes')}) - "
            "the same basis as the M2a screen's reference cells it is paired with"
        ),
        "model": agent.get("agent_model"),
        "provider": "NVIDIA NIM (https://integrate.api.nvidia.com/v1)",
        "max_tokens": max_tokens[0] if max_tokens else None,
        "timeout_s": timeout_s[0] if timeout_s else None,
        "temperature": agent.get("sampling_temperature"),
        "max_steps": agent.get("total_steps"),
        "regime": sample.get("pricing_regime"),
        "hostile_mode": agent.get("hostile_mode"),
        "corrupt_reprompts": {
            "detection": True,
            "recovery": False,
        },
        "cells": len(wanted),
        "cell_ids": wanted,
        "leg_root": str(leg),
        "attempt_manifest": "m2b/screen_manifest.jsonl",
        "reference_basis": provenance,
    }
    manifest["quarantine_evidence"] = {
        "path": "m2b_contaminated/",
        "format": "raw failed attempts (uncompressed trajectories, run_output.log kept)",
        "source": str(args.quarantine_root) if args.quarantine_root else "",
    }
    manifest["incomplete_cells"] = {"m2a": [], "m2b": []}
    (out / "BUNDLE_MANIFEST.json").write_text(json.dumps(manifest, indent=1) + "\n")

    print(
        f"[done] {out} written: {len(wanted)} M2b cells, "
        f"{len(ref_cells)} reference cells, {len(m2b_digests)} digested cells"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
