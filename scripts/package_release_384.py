#!/usr/bin/env python3
"""Package the paper_artifacts_384 bundle into a publishable release asset set.

The 383 script stays untouched (its release is published and its asset names
are part of the record); this is the 384 counterpart, written against the same
bundle shape:

    <staging>/paper-artifacts-384.zip            the full bundle (split if needed)
    <staging>/paper-artifacts-384-gate-evidence-382.zip
    <staging>/paper-artifacts-381-m2a-contaminated-429.zip
    <staging>/paper-artifacts-381-m2b.zip        the 381-era M2b leg (legacy)
    <staging>/paper-artifacts-384-release-aggregate-382.zip
    <staging>/paper-artifacts-384-rl-policies-382.zip
    <staging>/INDEX.json                         asset-set index
    <staging>/SHA256SUMS.txt                     checksums of the staged assets
    <staging>/README_paper-artifacts-384.md      release notes + verification steps

Nothing is uploaded: the Project Manager creates the GitHub release and
uploads the staged assets.  The bundle directories are opened read-only.

What changed against the 383 release
------------------------------------
* the bundle's ``m2b/`` is the **lightning** hostile-proposer leg on the
  repaired 60-minute effective basis (the 383 bundle shipped the 381-era
  legacy leg there), so the M2b numbers in the paper come from this bundle;
* the M2a screen leg, the matrix legs and the reference cells are carried
  over unchanged: the 384 bundle's matrix and M2a legs are byte-identical to
  the published 383 bundle's, and the 383 release stays published;
* the 381-era M2b leg is still shipped beside the bundle, as the legacy leg
  the paper cites for provenance.

Usage::

    python3 scripts/package_release_384.py --bundle <bundle> --staging <dir> \
        --gate-evidence <dir> --quarantine-381 <dir> --m2b-381 <dir> \
        --release-aggregate-382 <dir> --rl-policies-382 <dir> \
        [--rl-training-logs-381 <dir>] [--keep-existing]
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "package_release_383", REPO / "scripts" / "package_release_383.py"
)
pkg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pkg)

TAG = "384"


def write_readme(staging: Path, index: dict, summary: dict) -> None:
    dc = summary["digest_check"]
    sc = summary["structure_check"]
    manifest = summary["manifest"]
    m2b = (manifest.get("legs") or {}).get("m2b") or {}
    lines = [
        f"# paper-artifacts-{TAG} — SAEA release artifacts",
        "",
        f"Release tag: `paper-artifacts-{TAG}`  ",
        f"URL: <{index['release_url']}>  ",
        f"Bundle manifest: built {index.get('bundle_built_at')}, reviewed commit "
        f"`{index.get('reviewed_commit')}`  ",
        f"CityLearn: {', '.join(index.get('citylearn_versions') or ['see cell manifests'])}",
        "",
        "## Assets",
        "",
        "| Asset | Size | What it holds |",
        "|---|---|---|",
        f"| `paper-artifacts-{TAG}.zip` | "
        f"{pkg.human(next((a['bytes'] for a in index['assets'] if a['name'] == f'paper-artifacts-{TAG}.zip'), 0))} "
        "| the full artifact bundle: `matrix/{pool_tou,lmp,p2p}` (250 runs per leg, plus the "
        "three `*_d_rerun` audit subsets), the `m2a` lightning screen leg (180 published-clean "
        "cells), `m2a_contaminated/` quarantine evidence, `m2b/` (60 hostile-proposer cells) "
        "with `m2b/reference_basis/` (15 reference cells), `m2b_contaminated/` (the M2b leg's "
        "quarantined attempts), `ablation/` (the 50 fallback-mode ablation cells, re-measured "
        "on the leg of record's basis), `probe/`, `transport/`, `screen_manifest.jsonl`, "
        "`BUNDLE_MANIFEST.json` and `DIGESTS.json` |",
        f"| `paper-artifacts-{TAG}-gate-evidence-382.zip` | "
        f"{pkg.human(next((a['bytes'] for a in index['assets'] if 'gate-evidence' in a['name']), 0))} "
        "| the 382 release-gate reports (dispatch-regime, time-base and release-completeness "
        "evidence) the paper cites for its determinism-evidence claims |",
        "| `paper-artifacts-381-m2a-contaminated-429.zip` | "
        f"{pkg.human(next((a['bytes'] for a in index['assets'] if 'contaminated-429' in a['name']), 0))} "
        "| the 381-era provider-failure (HTTP 429) quarantine evidence that motivated the "
        "transport layer |",
        "| `paper-artifacts-381-m2b.zip` | "
        f"{pkg.human(next((a['bytes'] for a in index['assets'] if a['name'] == 'paper-artifacts-381-m2b.zip'), 0))} "
        "| the 381 machine-local layout of the **legacy** M2b hostile-proposer leg (pre-repair "
        "time base); the paper's M2b numbers do not come from it |",
        "| `INDEX.json` / `SHA256SUMS.txt` | — | the asset index and the SHA-256 of every "
        "asset above |",
        f"| `paper-artifacts-{TAG}-release-aggregate-382.zip` | "
        f"{pkg.human(next((a['bytes'] for a in index['assets'] if 'release-aggregate' in a['name']), 0))} "
        "| the 382 release-completion record (`release_aggregate/`: `merge_status.json`, "
        "`merge_summary.json`) the paper cites for its gate evidence |",
        f"| `paper-artifacts-{TAG}-rl-policies-382.zip` | "
        f"{pkg.human(next((a['bytes'] for a in index['assets'] if 'rl-policies' in a['name']), 0))} "
        "| the ten 3.8.1-trained RL policy files (`rl_policies_382/`, with `PROVENANCE.md`), "
        "byte-identical to the 381 policies, plus the ten 381 training logs "
        "(`training_logs_381/train_base_*.log`, `train_lmp_*.log`) that produced them |",
        "",
        "## Verification",
        "",
        "```bash",
        "# 1. the asset checksums",
        "sha256sum -c SHA256SUMS.txt",
        "# 2. the bundle's own per-file checksums (inside the main archive)",
        f"unzip -p paper-artifacts-{TAG}.zip SHA256SUMS > bundle.SHA256SUMS",
        f"unzip -o -q paper-artifacts-{TAG}.zip -d bundle_check",
        "cd bundle_check && sha256sum -c SHA256SUMS | grep -v ': OK' ; cd ..",
        "# 3. the bundle's DIGESTS.json (screen legs) and BUNDLE_MANIFEST.json structure",
        "python scripts/package_release_384.py --bundle <bundle> --staging <staging>",
        "```",
        "",
        "Checks already run by the packaging script (see `package_summary.json`):",
        "",
        f"* DIGESTS.json: **{dc['digest_entries_checked']} entries checked, "
        f"{len(dc['digest_mismatches'])} mismatches, "
        f"{len(dc['indexed_but_absent_on_disk'])} indexed files absent on disk**.",
        f"* Structure: **{sc['matrix_run_dirs']} matrix run directories (manifest declares "
        f"{sc['manifest_declared_matrix_cells']}); screen cells on disk "
        f"{sc['screen_cells_on_disk']}; {len(sc['contract_violations'])} contract violations**.",
        "",
        "## M2b provenance (which bundle the paper's M2b numbers come from)",
        "",
        f"The bundle manifest records the released `m2b/` leg as the **{m2b.get('source')}** "
        f"(model `{m2b.get('model')}`, {m2b.get('cells')} cells, {m2b.get('regime')} regime, "
        f"{m2b.get('max_steps')}-step cells). Its basis: {m2b.get('basis')}.",
        "",
        f"So the M2b numbers come from the lightning hostile-proposer leg, which ships inside "
        f"`paper-artifacts-{TAG}.zip` as `m2b/` (60 cells) plus `m2b/reference_basis/` (15 "
        "reference cells: the M2a screen's own deterministic `multi_agent` cells on the same "
        "repaired basis) and `m2b_contaminated/` (the leg's quarantined attempts, which "
        "contribute no number).",
        "",
        "The 381-era M2b leg is the **legacy** leg: it stays published as "
        "`paper-artifacts-381-m2b.zip` and inside the 383 release, but the paper's M2b "
        "numbers do not come from it (its absolute kWh/USD are on the pre-repair 15-minute "
        "basis).",
        "",
        "The M2a leg is the P2 lightning screen re-run on the repaired basis "
        "(model `nvidia/nemotron-3.5-lightning-30b-a3b`); the matrix, M2a and reference "
        "legs of this bundle are byte-identical to the published 383 bundle's, and the 383 "
        "release stays published.",
        "",
        "## Ablation provenance (the §4.3 wall-time figure)",
        "",
        "The `ablation/` leg is the fallback-mode ablation (50 cells: 5 scenarios x 2 arms x "
        "5 seeds). It was **re-measured on the leg of record's basis** --- CityLearn "
        f"{(manifest.get('legs') or {}).get('ablation', {}).get('citylearn')}, the repaired "
        "60-minute effective time base, "
        f"`{(manifest.get('legs') or {}).get('ablation', {}).get('git_commit', '')[:7]}` --- "
        "because the wall time the paper used to report matched no surviving artefact. The "
        "leg is fallback-mode (the deterministic rule-based proposer), so it made zero hosted "
        "LLM calls and cost no API spend.",
        "",
    ]
    (staging / f"README_paper-artifacts-{TAG}.md").write_text("\n".join(lines))


def write_index(staging: Path, manifest: dict, summary: dict, assets: list) -> dict:
    """The staging area's INDEX.json and SHA256SUMS.txt (the 384 release tag)."""
    asset_rows = []
    for asset in assets:
        for key in ("asset", "assets"):
            names = (
                [asset[key]] if key == "asset" and key in asset else asset.get(key, [])
            )
            for asset_name in names:
                if not asset_name:
                    continue
                path = staging / asset_name
                if path.is_file():
                    asset_rows.append(
                        {
                            "name": asset_name,
                            "bytes": path.stat().st_size,
                            "sha256": pkg.sha256_file(path),
                        }
                    )
    sums = "".join(f"{row['sha256']}  {row['name']}\n" for row in asset_rows)
    (staging / "SHA256SUMS.txt").write_text(sums)
    index = {
        "release_tag": f"paper-artifacts-{TAG}",
        "release_url": "https://github.com/HenryyyW/Service-Aware-Energy-Agents/"
        f"releases/tag/paper-artifacts-{TAG}",
        "bundle": manifest.get("bundle"),
        "bundle_built_at": manifest.get("built_at"),
        "reviewed_commit": manifest.get("reviewed_commit"),
        "citylearn_versions": pkg.citylearn_versions(Path(manifest["bundle"])),
        "assets": asset_rows,
        "verification": summary,
    }
    (staging / "INDEX.json").write_text(json.dumps(index, indent=1))
    return index


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True, type=Path)
    ap.add_argument("--staging", required=True, type=Path)
    ap.add_argument("--gate-evidence", type=Path, default=None)
    ap.add_argument("--quarantine-381", type=Path, default=None)
    ap.add_argument("--m2b-381", type=Path, default=None)
    ap.add_argument("--release-aggregate-382", type=Path, default=None)
    ap.add_argument("--rl-policies-382", type=Path, default=None)
    ap.add_argument("--rl-training-logs-381", type=Path, default=None)
    ap.add_argument("--keep-existing", action="store_true")
    args = ap.parse_args()

    bundle = args.bundle.resolve()
    staging = args.staging.resolve()
    staging.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((bundle / "BUNDLE_MANIFEST.json").read_text())
    legs, _ = pkg.load_digests(bundle)

    print(f"[verify] digest entries against {bundle.name} …")
    digest_check = pkg.verify_against_digests(bundle, legs)
    print(
        f"[verify] {digest_check['digest_entries_checked']} digest entries checked; "
        f"{len(digest_check['digest_mismatches'])} mismatches; "
        f"{len(digest_check['indexed_but_absent_on_disk'])} indexed files absent on disk"
    )
    structure_check = pkg.verify_structure(bundle, manifest)
    print(
        f"[verify] matrix run dirs {structure_check['matrix_run_dirs']} "
        f"(manifest {structure_check['manifest_declared_matrix_cells']}); "
        f"screen cells {structure_check['screen_cells_on_disk']}; "
        f"{len(structure_check['contract_violations'])} contract violations"
    )

    print("[package] zipping the bundle …")
    assets = [
        pkg.build_asset(
            bundle, staging, f"paper-artifacts-{TAG}", keep_existing=args.keep_existing
        )
    ]
    if args.gate_evidence and args.gate_evidence.is_dir():
        assets.append(
            pkg.build_simple_asset(
                args.gate_evidence,
                staging,
                f"paper-artifacts-{TAG}-gate-evidence-382",
                keep_existing=args.keep_existing,
            )
        )
    if args.quarantine_381 and args.quarantine_381.is_dir():
        assets.append(
            pkg.build_simple_asset(
                args.quarantine_381,
                staging,
                "paper-artifacts-381-m2a-contaminated-429",
                keep_existing=args.keep_existing,
            )
        )
    if args.m2b_381 and args.m2b_381.is_dir():
        assets.append(
            pkg.build_simple_asset(
                args.m2b_381,
                staging,
                "paper-artifacts-381-m2b",
                keep_existing=args.keep_existing,
            )
        )
    if args.release_aggregate_382 and args.release_aggregate_382.is_dir():
        assets.append(
            pkg.build_simple_asset(
                args.release_aggregate_382,
                staging,
                f"paper-artifacts-{TAG}-release-aggregate-382",
                keep_existing=args.keep_existing,
            )
        )
    if args.rl_policies_382 and args.rl_policies_382.is_dir():
        extra = None
        if args.rl_training_logs_381 and args.rl_training_logs_381.is_dir():
            extra = [(args.rl_training_logs_381, "training_logs_381")]
        assets.append(
            pkg.build_simple_asset(
                args.rl_policies_382,
                staging,
                f"paper-artifacts-{TAG}-rl-policies-382",
                extra=extra,
                keep_existing=args.keep_existing,
            )
        )

    summary = {
        "digest_check": digest_check,
        "structure_check": structure_check,
        "manifest": manifest,
        "assets": assets,
    }
    index = write_index(staging, manifest, summary, assets)
    write_readme(staging, index, summary)
    (bundle / "package_summary.json").write_text(json.dumps(summary, indent=1))
    print(f"[done] staged {len(assets)} asset(s) in {staging}")
    for asset in assets:
        print(f"  - {asset.get('asset') or asset.get('assets')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
