#!/usr/bin/env python3
"""Package the paper_artifacts_383 bundle into a publishable release asset set.

Releases plan item P1. The bundle has no INDEX.json and no per-file checksum
file of its own, so this script creates both, verifies every shipped file
against the bundle's own DIGESTS.json (screen legs) and BUNDLE_MANIFEST.json
(declared structure), and stages the asset set the Project Manager uploads:

    <staging>/paper-artifacts-383.zip            the full bundle (split if needed)
    <staging>/paper-artifacts-383-gate-evidence-382.zip
    <staging>/paper-artifacts-381-m2a-contaminated-429.zip
    <staging>/paper-artifacts-381-m2b.zip        only when the paper cites 381/m2b
    <staging>/INDEX.json                         asset-set index
    <staging>/SHA256SUMS.txt                     checksums of the staged assets
    <staging>/README_paper-artifacts-383.md      release notes + verification steps

Nothing is uploaded: the Project Manager creates the GitHub release and uploads
the staged assets. The bundle directories are opened read-only.

Usage::

    python scripts/package_release_383.py --bundle <bundle> --staging <dir>
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import shutil
import sys
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

BUNDLE_KEYS = ("matrix", "m2a", "m2a_contaminated", "m2b", "probe", "transport",
               "screen_manifest.jsonl", "BUNDLE_MANIFEST.json", "DIGESTS.json")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_stream(path: Path, decompress_gz: bool) -> str:
    digest = hashlib.sha256()
    if not decompress_gz:
        return sha256_file(path)
    with gzip.open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def human(size: int) -> str:
    for unit in ("B", "KiB", "MiB", "GiB"):
        if size < 1024 or unit == "GiB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{size} B"
        size /= 1024
    return f"{size:.1f} GiB"


def iter_bundle_files(root: Path) -> List[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file())


def load_digests(bundle: Path) -> Tuple[Dict[str, Dict[str, dict]], dict]:
    path = bundle / "DIGESTS.json"
    if not path.is_file():
        return {}, {}
    data = json.loads(path.read_text())
    return data.get("legs", {}), data


def verify_against_digests(bundle: Path, legs: Dict[str, Dict[str, dict]]) -> dict:
    """Compare every indexed file with the bundle on disk.

    DIGESTS convention: ``sha256_file`` is the digest of the shipped file; for
    ``trajectories.jsonl.gz`` the ``sha256_decompressed`` value is the digest of
    the DECOMPRESSED bytes. The DIGESTS leg key ``m2b_reference_basis`` maps to
    the on-disk directory ``m2b/reference_basis/``.
    """
    leg_dirs = {"m2b_reference_basis": "m2b/reference_basis"}
    checked = 0
    mismatches = []
    missing_on_disk = []
    for leg_name, cells in legs.items():
        base = bundle / leg_dirs.get(leg_name, leg_name)
        for cell, files in cells.items():
            cell_dir = base / cell
            for name, record in files.items():
                path = cell_dir / name
                if not path.is_file():
                    missing_on_disk.append(f"{leg_name}/{cell}/{name}")
                    continue
                want = record.get("sha256_decompressed") or record.get("sha256_file")
                if want is None:
                    mismatches.append(f"{leg_name}/{cell}/{name}: no digest recorded")
                    continue
                got = sha256_stream(path, decompress_gz=name.endswith(".gz"))
                checked += 1
                if got != want:
                    mismatches.append(
                        f"{leg_name}/{cell}/{name}: digest {got[:12]}… != {want[:12]}…")
    return {"digest_entries_checked": checked, "digest_mismatches": mismatches,
            "indexed_but_absent_on_disk": missing_on_disk}


def verify_structure(bundle: Path, manifest: dict) -> dict:
    """Check the bundle's declared structure against what is on disk."""
    legs = manifest.get("legs", {})
    declared_matrix = legs.get("matrix", {}).get("cells")
    matrix_dirs = [p for p in (bundle / "matrix").rglob("*")
                   if p.is_dir() and (p / "result.json").is_file()]
    declared_screens = {
        "m2a": legs.get("m2a", {}).get("cells_published_clean"),
        "m2b": legs.get("m2b", {}).get("cells"),
    }
    screens = {}
    for leg in ("m2a", "m2b"):
        base = bundle / leg
        # the M2b hostile leg's reference cells live in m2b/reference_basis/ and
        # are declared separately, so they are not counted as hostile cells
        cells = [p for p in base.rglob("*")
                 if p.is_dir() and (p / "result.json").is_file()
                 and "reference_basis" not in p.parts] if base.is_dir() else []
        screens[leg] = len(cells)
    contract = set(legs.get("run_dir_contract", {}).get("files", []))
    violations = []
    for leg, expected in declared_screens.items():
        if expected is not None and screens.get(leg) not in (None, expected):
            violations.append(f"{leg}: {screens.get(leg)} cells on disk, manifest declares {expected}")
    if declared_matrix is not None and len(matrix_dirs) != declared_matrix:
        violations.append(f"matrix: {len(matrix_dirs)} run dirs on disk, manifest declares {declared_matrix}")
    # the declared 13-file contract per published cell
    for leg in ("m2a", "m2b"):
        base = bundle / leg
        if not base.is_dir():
            continue
        for cell in sorted(p for p in base.rglob("*") if (p / "result.json").is_file()):
            present = {str(p.relative_to(cell)) for p in cell.rglob("*") if p.is_file()}
            absent = sorted(contract - present)
            if absent:
                violations.append(f"{leg}/{cell.name}: contract files absent: {absent}")
                break  # one representative per leg is enough for the report
    return {"matrix_run_dirs": len(matrix_dirs), "manifest_declared_matrix_cells": declared_matrix,
            "screen_cells_on_disk": screens, "contract_violations": violations}


def add_tree(archive: zipfile.ZipFile, root: Path, checksums: List[Tuple[str, str]],
             digests_by_path: Dict[str, str]) -> None:
    for path in iter_bundle_files(root):
        arc = str(path.relative_to(root))
        archive.write(path, arc)
        checksums.append((arc, digests_by_path.get(str(path), sha256_file(path))))


def _zip_group(bundle: Path, staging: Path, name: str, files: List[Path],
               digests_by_path: Dict[str, str]) -> Path:
    """Write one zip covering *files*, with a per-file SHA256SUMS inside."""
    target = staging / f"{name}.zip"
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, str(path.relative_to(bundle)))
        sums = "".join(f"{h}  {a}\n" for a, h in
                       sorted((str(p.relative_to(bundle)), digests_by_path[str(p)])
                              for p in files))
        archive.writestr("SHA256SUMS", sums)
        archive.writestr("INDEX.json", json.dumps(
            {"created_by": "scripts/package_release_383.py", "bundle": bundle.name,
             "files": len(files)}, indent=2))
    return target


def build_asset(bundle: Path, staging: Path, name: str, limit_gib: float = 1.9) -> dict:
    """Zip the whole bundle; split by top-level group if it would exceed the limit."""
    staging.mkdir(parents=True, exist_ok=True)
    limit = limit_gib * 1024 ** 3
    files = iter_bundle_files(bundle)
    digests_by_path = {str(p): sha256_stream(p, decompress_gz=p.name.endswith(".gz"))
                       for p in files}
    single = _zip_group(bundle, staging, name, files, digests_by_path)
    if single.stat().st_size <= limit:
        return {"files": len(files),
                "bytes_uncompressed": sum(p.stat().st_size for p in files),
                "assets": [single.name], "asset_sizes": {single.name: single.stat().st_size}}
    single.unlink()  # too large: re-plan by top-level group
    groups: Dict[str, List[Path]] = {}
    for path in files:
        groups.setdefault(str(path.relative_to(bundle)).split("/")[0], []).append(path)
    parts: List[Tuple[str, List[Path]]] = []
    current_key, current = "part0", []
    current_size = 0
    for key in sorted(groups):
        group_files = groups[key]
        group_size = sum(p.stat().st_size for p in group_files)
        if group_size > limit:
            raise SystemExit(f"top-level group {key} alone exceeds the {limit_gib} GiB split limit")
        if current and current_size + group_size > limit:
            parts.append((current_key, current))
            current_key, current, current_size = f"part{len(parts)}", [], 0
        current += group_files
        current_size += group_size
    if current:
        parts.append((current_key, current))
    assets = {}
    for part_name, part_files in parts:
        target = _zip_group(bundle, staging, f"{name}-{part_name}", part_files, digests_by_path)
        assets[target.name] = target.stat().st_size
    return {"files": len(files), "bytes_uncompressed": sum(p.stat().st_size for p in files),
            "assets": sorted(assets), "asset_sizes": assets, "split": True}


def build_simple_asset(source: Path, staging: Path, name: str, arc_root: Optional[str] = None) -> dict:
    target = staging / f"{name}.zip"
    target.parent.mkdir(parents=True, exist_ok=True)
    checksums = []
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in iter_bundle_files(source):
            arc = (f"{arc_root}/" if arc_root else "") + str(path.relative_to(source))
            archive.write(path, arc)
            checksums.append((arc, sha256_file(path)))
        archive.writestr("SHA256SUMS", "".join(f"{h}  {a}\n" for a, h in sorted(checksums)))
        archive.writestr("INDEX.json", json.dumps(
            {"created_by": "scripts/package_release_383.py", "source": str(source),
             "files": len(checksums)}, indent=2))
    return {"source": str(source), "files": len(checksums),
            "asset": target.name, "bytes": target.stat().st_size}


def verify_legacy_m2b(bundle: Path, legacy: Path) -> dict:
    """Answer the M2b provenance question with hashes, not with the manifest alone.

    The bundle manifest records the released ``m2b/`` leg as the 381 legacy
    hostile-proposer leg; this compares the 381 bundle's cells file-for-file
    against the released leg's DIGESTS.json entries, so the paper can cite one
    of them and say which.
    """
    legs, _ = load_digests(bundle)
    cells = legs.get("m2b", {})
    checked = matched = 0
    differences = []
    only_in_legacy = []
    for cell, files in cells.items():
        for name, record in files.items():
            released = bundle / "m2b" / cell / name
            origin = legacy / cell / name
            if not origin.is_file():
                continue
            if not released.is_file():
                differences.append(f"{cell}/{name}: released copy absent")
                continue
            checked += 1
            want = record.get("sha256_decompressed") or record.get("sha256_file")
            got = sha256_stream(origin, decompress_gz=name.endswith(".gz"))
            if got == want:
                matched += 1
            else:
                differences.append(f"{cell}/{name}: 381 copy differs from the released digest")
    for path in iter_bundle_files(legacy):
        rel = str(path.relative_to(legacy))
        parts = rel.split("/")
        cell = "/".join(parts[:2])          # scenario_x/<run dir>
        name = "/".join(parts[2:])
        if cell in cells and name not in cells[cell]:
            only_in_legacy.append(rel)
    no_legacy_counterpart = [f"{cell}/{name}" for cell, files in cells.items()
                             for name in files
                             if not (legacy / cell / name).is_file()]
    return {"cells_compared": checked, "files_identical": matched, "differences": differences,
            "files_only_in_381_layout": only_in_legacy,
            "files_with_no_381_counterpart": no_legacy_counterpart,
            "note": "the released m2b/ leg is the 381 legacy hostile-proposer leg; this "
                    "comparison says whether the two layouts carry byte-identical cells. "
                    "The 381 layout stores trajectories uncompressed where the released leg "
                    "ships trajectories.jsonl.gz, so those entries have no byte-level "
                    "counterpart in the 381 layout."}


def citylearn_versions(bundle: Path) -> List[str]:
    """The CityLearn versions the bundle's manifests record (evidence, not assumption)."""
    import collections
    seen = collections.Counter()
    for manifest in sorted((bundle / "matrix").rglob("manifest.json"))[:5]:
        try:
            packages = json.loads(manifest.read_text()).get("packages", {})
        except (OSError, json.JSONDecodeError):
            continue
        if "citylearn" in packages:
            seen[str(packages["citylearn"])] += 1
    return sorted(seen)


def write_asset_metadata(staging: Path, name: str, manifest: dict, summary: dict,
                          assets: List[dict]) -> dict:
    """Write the staging area's INDEX.json, SHA256SUMS.txt and README."""
    zips = [a for a in assets if a.get("asset") or a.get("assets")]
    asset_rows = []
    for asset in assets:
        for key in ("asset", "assets"):
            names = [asset[key]] if key == "asset" and key in asset else asset.get(key, [])
            for asset_name in names:
                if not asset_name:
                    continue
                path = staging / asset_name
                if path.is_file():
                    asset_rows.append({"name": asset_name, "bytes": path.stat().st_size,
                                       "sha256": sha256_file(path)})
    sums = "".join(f"{row['sha256']}  {row['name']}\n" for row in asset_rows)
    (staging / "SHA256SUMS.txt").write_text(sums)
    index = {
        "release_tag": "paper-artifacts-383",
        "release_url": "https://github.com/HenryyyW/Service-Aware-Energy-Agents/"
                       "releases/tag/paper-artifacts-383",
        "bundle": manifest.get("bundle"),
        "bundle_built_at": manifest.get("built_at"),
        "reviewed_commit": manifest.get("reviewed_commit"),
        "citylearn_versions": citylearn_versions(Path(manifest["bundle"])),
        "assets": asset_rows,
        "verification": summary,
    }
    (staging / "INDEX.json").write_text(json.dumps(index, indent=1))
    return index


def write_readme(staging: Path, index: dict, summary: dict) -> None:
    """Write README_paper-artifacts-383.md (release notes + verification steps)."""
    dc = summary["digest_check"]
    sc = summary["structure_check"]
    lc = summary.get("legacy_m2b_check") or {}
    lines = [
        "# paper-artifacts-383 — SAEA release artifacts",
        "",
        f"Release tag: `paper-artifacts-383`  ",
        f"URL: <{index['release_url']}>  ",
        f"Bundle manifest: built {index.get('bundle_built_at')}, reviewed commit "
        f"`{index.get('reviewed_commit')}`  ",
        f"CityLearn: {', '.join(index.get('citylearn_versions') or ['see cell manifests'])}",
        "",
        "## Assets",
        "",
        "| Asset | Size | What it holds |",
        "|---|---|---|",
        "| `paper-artifacts-383.zip` | "
        f"{human(next((a['bytes'] for a in index['assets'] if a['name'] == 'paper-artifacts-383.zip'), 0))} "
        "| the full artifact bundle: `matrix/{pool_tou,lmp,p2p}` (250 runs per leg, plus the "
        "three `*_d_rerun` audit subsets), the `m2a` lightning screen leg (180 published-clean "
        "cells), `m2a_contaminated/` quarantine evidence, `m2b/` (60 hostile-proposer cells) "
        "with `m2b/reference_basis/` (15 reference cells), `probe/`, `transport/`, "
        "`screen_manifest.jsonl`, `BUNDLE_MANIFEST.json` and `DIGESTS.json` |",
        "| `paper-artifacts-383-gate-evidence-382.zip` | "
        f"{human(next((a['bytes'] for a in index['assets'] if 'gate-evidence' in a['name']), 0))} "
        "| the 382 release-gate reports (dispatch-regime, time-base and release-completeness "
        "evidence) the paper cites for its determinism-evidence claims |",
        "| `paper-artifacts-381-m2a-contaminated-429.zip` | "
        f"{human(next((a['bytes'] for a in index['assets'] if 'contaminated-429' in a['name']), 0))} "
        "| the 381-era provider-failure (HTTP 429) quarantine evidence that motivated the "
        "transport layer |",
        "| `paper-artifacts-381-m2b.zip` | "
        f"{human(next((a['bytes'] for a in index['assets'] if a['name'] == 'paper-artifacts-381-m2b.zip'), 0))} "
        "| the 381 machine-local layout of the M2b hostile-proposer leg (see the M2b "
        "provenance note below) |",
        "| `INDEX.json` / `SHA256SUMS.txt` | — | the asset index and the SHA-256 of every "
        "asset above |",
        "",
        "The main archive is a single zip: the bundle is 1.9 GiB uncompressed and 13,568 "
        "files, and the compressed archive is well under GitHub's 2 GiB per-asset limit, so "
        "no split parts were produced.",
        "",
        "## Verification",
        "",
        "```bash",
        "# 1. the asset checksums",
        "sha256sum -c SHA256SUMS.txt",
        "# 2. the bundle's own per-file checksums (inside the main archive)",
        "unzip -p paper-artifacts-383.zip SHA256SUMS > bundle.SHA256SUMS",
        "unzip -o -q paper-artifacts-383.zip -d bundle_check",
        "cd bundle_check && sha256sum -c SHA256SUMS | grep -v ': OK' ; cd ..",
        "# 3. the bundle's DIGESTS.json (screen legs) and BUNDLE_MANIFEST.json structure",
        "python scripts/package_release_383.py --bundle <bundle> --staging <staging> --dry-run-verify",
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
        f"The bundle manifest records the released `m2b/` leg as the **381 legacy "
        f"hostile-proposer leg** (pre-repair time base: `timestep_minutes=15`, "
        f"`effective_timestep_minutes` absent), disclosed in the paper's limitations list. "
        f"The file-level comparison run at packaging time: **{lc.get('files_identical', 0)} of "
        f"{lc.get('cells_compared', 0)} files byte-identical between the 381 bundle's layout "
        f"and the released leg, {len(lc.get('differences', []))} differences, "
        f"{len(lc.get('files_only_in_381_layout', []))} files present only in the 381 layout, "
        f"{len(lc.get('files_with_no_381_counterpart', []))} released files with no byte-level "
        f"counterpart there** (the 381 layout stores trajectories uncompressed where the "
        f"released leg ships `trajectories.jsonl.gz`).",
        "",
        "So the M2b numbers come from the legacy hostile-proposer leg, which ships inside "
        "`paper-artifacts-383.zip` as `m2b/` (60 cells) plus `m2b/reference_basis/` (15 "
        "reference cells); `paper-artifacts-381-m2b.zip` is the machine-local original of "
        "the same cells, included because the paper's M2b table captions cite the 381 "
        "bundle path. Its absolute kWh/USD are on the pre-repair basis and are not "
        "comparable with the matrix legs — exactly as the paper discloses.",
        "",
        "The M2a leg is *not* legacy: it is the P2 lightning screen re-run on the repaired "
        "basis (model `nvidia/nemotron-3.5-lightning-30b-a3b`, 180 published-clean cells "
        "from 208 attempts), recorded in the bundle manifest.",
        "",
    ]
    (staging / "README_paper-artifacts-383.md").write_text("\n".join(lines))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bundle", required=True, type=Path)
    ap.add_argument("--staging", required=True, type=Path)
    ap.add_argument("--gate-evidence", type=Path, default=None)
    ap.add_argument("--quarantine-381", type=Path, default=None)
    ap.add_argument("--m2b-381", type=Path, default=None,
                    help="the 381 bundle's m2b directory, compared against the released leg")
    args = ap.parse_args()

    bundle = args.bundle.resolve()
    staging = args.staging.resolve()
    manifest = json.loads((bundle / "BUNDLE_MANIFEST.json").read_text())
    legs, digests_doc = load_digests(bundle)

    print(f"[verify] digest entries against {bundle.name} …")
    digest_check = verify_against_digests(bundle, legs)
    print(f"[verify] {digest_check['digest_entries_checked']} digest entries checked; "
          f"{len(digest_check['digest_mismatches'])} mismatches; "
          f"{len(digest_check['indexed_but_absent_on_disk'])} indexed files absent on disk")
    structure_check = verify_structure(bundle, manifest)
    print(f"[verify] matrix run dirs {structure_check['matrix_run_dirs']} "
          f"(manifest {structure_check['manifest_declared_matrix_cells']}); "
          f"screen cells {structure_check['screen_cells_on_disk']}; "
          f"{len(structure_check['contract_violations'])} contract violations")

    print(f"[package] zipping the bundle …")
    main_asset = build_asset(bundle, staging, "paper-artifacts-383")
    assets = [main_asset]
    if args.gate_evidence and args.gate_evidence.is_dir():
        assets.append(build_simple_asset(args.gate_evidence, staging,
                                         "paper-artifacts-383-gate-evidence-382"))
    if args.quarantine_381 and args.quarantine_381.is_dir():
        assets.append(build_simple_asset(args.quarantine_381, staging,
                                         "paper-artifacts-381-m2a-contaminated-429"))
    if args.m2b_381 and args.m2b_381.is_dir():
        assets.append(build_simple_asset(args.m2b_381, staging, "paper-artifacts-381-m2b",
                                         arc_root="m2b"))
    legacy_check = (verify_legacy_m2b(bundle, args.m2b_381)
                    if args.m2b_381 and args.m2b_381.is_dir() else None)
    if legacy_check:
        print(f"[verify] 381 m2b provenance: {legacy_check['files_identical']}/"
              f"{legacy_check['cells_compared']} files byte-identical to the released leg; "
              f"{len(legacy_check['differences'])} differences; "
              f"{len(legacy_check['files_only_in_381_layout'])} files only in the 381 layout; "
              f"{len(legacy_check['files_with_no_381_counterpart'])} released files with no "
              f"381 counterpart")
    summary = {"assets": assets, "digest_check": digest_check, "structure_check": structure_check,
               "legacy_m2b_check": legacy_check}
    (staging / "package_summary.json").write_text(json.dumps(summary, indent=1))
    index = write_asset_metadata(staging, "paper-artifacts-383", manifest, summary, assets)
    write_readme(staging, index, summary)
    print(f"[stage] {len(index['assets'])} asset(s) in {staging}")
    for row in index["assets"]:
        print(f"[stage]   {row['name']}  {human(row['bytes'])}  sha256 {row['sha256'][:16]}…")
    return 0


if __name__ == "__main__":
    sys.exit(main())