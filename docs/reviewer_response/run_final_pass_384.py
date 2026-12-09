#!/usr/bin/env python3
"""Run the SAEA paper's final pass over the finished M2b lightning leg.

The pass is the runbook's steps 5--11 in one auditable command:

  1. build the 384 bundle (the unchanged legs hard-linked from 383, the
     lightning M2b leg and its quarantine evidence copied in);
  2. regenerate the appendix artifacts from the bundle of record (per-cell
     CSV, reference-cell CSV, epoch summary, Table-7 audit trail);
  3. apply the M2b numbers to the paper mechanically (the applier refuses to
     guess a word);
  4. refresh every bundle-derived quantity (must report 0 mismatches);
  5. prove the applier restores the paper byte-identically (round trip);
  6. re-run the provenance and accounting checks;
  7. build the PDF and run the page/reference/overfull gate.

Every step prints its own verdict; the script exits non-zero if any gate
fails, and it never deletes anything: the bundle builder moves an existing
output directory aside rather than overwriting it, and the appendix
regenerator keeps the old files as ``*_legacy_*``.

    python3 docs/reviewer_response/run_final_pass_384.py \\
        --leg-root /home/user/OpenBot/Shared/p2_code_repair_2026-12-05/lightning_legs/m2b \\
        --quarantine-root /home/user/OpenBot/Shared/p2_code_repair_2026-12-05/lightning_legs/m2b_contaminated

Useful flags: ``--skip-build`` (the bundle is already built),
``--reviewed-commit <sha>`` (the commit the bundle is bound to; defaults to
HEAD), ``--bundle``/``--source-bundle`` to point at other directories.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHARED = Path("/home/user/OpenBot/Shared")

DEFAULT_SOURCE = SHARED / "paper_artifacts_383"
DEFAULT_OUT = SHARED / "paper_artifacts_384"
DEFAULT_LEG = SHARED / "p2_code_repair_2026-12-05" / "lightning_legs" / "m2b"
DEFAULT_QUARANTINE = (
    SHARED / "p2_code_repair_2026-12-05" / "lightning_legs" / "m2b_contaminated"
)
# The re-measured fallback-mode ablation leg (the figure the paper used to
# report matched no surviving artefact, so the leg was re-measured on the
# leg of record's basis: CityLearn 3.8.1, repaired 60-minute effective time
# base, reviewed commit 7c2d4a0b).  It is fallback-mode, so it costs no
# hosted spend.
DEFAULT_ABLATION = SHARED / "paper_artifacts_384" / "ablation_384_serial"
# The 381-era bundle.  It was deleted on 2026-12-07 (accidentally, by another
# agent, while this leg was running).  Everything the final pass needs from it
# has been recovered into recovery_2026-12-07/:
#
#   * rl_policies_381/  the ten 381 RL training logs, taken from the published
#     paper-artifacts-383 release asset (paper-artifacts-383-rl-policies-382.zip,
#     which carries them as training_logs_381/);
#   * m2a_contaminated_429/  the 381-era 429-quarantine evidence, from the
#     published paper-artifacts-381-m2a-contaminated-429.zip asset;
#   * m2b_381/  the 381-era legacy M2b leg, from the published
#     paper-artifacts-381-m2b.zip asset (byte-identical to the 383 bundle's own
#     m2b/ leg, verified cell by cell);
#
# and the 381-era screen leg's own cells (the pre-repair m2a leg that the M2b
# leg's basis was measured on) survive in
# stage4_verify/lightning_383/synth383/m2a, which the legacy-quarantine and
# screen-repair-status checks read.
#
# bundle_381/ gathers them back into one bundle-shaped directory.
# The paths are overridable so a future run can point at a restored bundle.
BUNDLE_381 = SHARED / "paper_artifacts_381"
RECOVERY_381 = SHARED / "recovery_2026-12-07"
BUNDLE_381_RECONSTRUCTED = RECOVERY_381 / "bundle_381"
BUNDLE_381_M2A = Path(
    os.environ.get(
        "SAEA_BUNDLE_381_M2A",
        str(SHARED / "stage4_verify" / "lightning_383" / "synth383" / "m2a"),
    )
)
BUNDLE_381_QUARANTINE = Path(
    os.environ.get(
        "SAEA_BUNDLE_381_QUARANTINE",
        str(RECOVERY_381 / "m2a_contaminated_429"),
    )
)

FAILURES: list[str] = []


def run(
    label: str,
    cmd: list[str],
    *,
    allow: tuple[int, ...] = (0,),
    cwd: Path = ROOT,
    strict: bool = True,
) -> str:
    """Run a command, print its output, and record a failure if it failed."""
    print(f"\n=== {label} ===\n$ {' '.join(cmd)}", flush=True)
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    out = (proc.stdout or "") + (proc.stderr or "")
    tail = out.strip().splitlines()
    for line in tail[-25:]:
        print(f"  {line}")
    if proc.returncode not in allow:
        if strict:
            FAILURES.append(f"{label} (exit {proc.returncode})")
            print(f"  !! FAILED: {label} (exit {proc.returncode})")
        else:
            print(f"  (exit {proc.returncode}; a dry run reports this as "
                  "informational)")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--leg-root", type=Path, default=DEFAULT_LEG)
    ap.add_argument("--quarantine-root", type=Path, default=DEFAULT_QUARANTINE)
    ap.add_argument("--ablation-root", type=Path, default=DEFAULT_ABLATION)
    ap.add_argument("--source-bundle", type=Path, default=DEFAULT_SOURCE)
    ap.add_argument("--bundle", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--reviewed-commit", default="")
    ap.add_argument("--skip-build", action="store_true")
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="rehearse the pass without writing the appendix artifacts, the "
             "paper's numbers or the PDF (safe to run against any bundle)",
    )
    args = ap.parse_args()

    py = sys.executable
    commit = args.reviewed_commit
    if not commit:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True
        ).stdout.strip()
    print(f"[final-pass] reviewed commit: {commit}")

    bundle = args.bundle.resolve()

    # ---- 1. the bundle of record ------------------------------------------
    if not args.skip_build:
        run(
            "build the 384 bundle",
            [
                py,
                "scripts/build_bundle_384.py",
                "--source-bundle", str(args.source_bundle),
                "--leg-root", str(args.leg_root),
                "--quarantine-root", str(args.quarantine_root),
                "--ablation-root", str(args.ablation_root),
                "--out", str(bundle),
                "--reviewed-commit", commit,
                "--replace",
            ],
        )
    else:
        print(f"\n=== build the 384 bundle ===\n  skipped; using {bundle}")

    if not bundle.is_dir():
        FAILURES.append("the bundle of record does not exist")
        print("\n[final-pass] FAILED: the bundle of record does not exist")
        return 1

    # ---- 2. the appendix artifacts -----------------------------------------
    regen_cmd = [
        py,
        "docs/reviewer_response/regen_m2b_leg_of_record.py",
        "--bundle", str(bundle),
        "--label", bundle.name,
    ]
    if args.dry_run:
        regen_cmd.append("--dry-run")
    run("regenerate the appendix artifacts from the bundle", regen_cmd)

    # ---- 3. the numbers, mechanically --------------------------------------
    apply_cmd = [py, "docs/reviewer_response/apply_m2b_numbers.py", "--bundle", str(bundle)]
    if not args.dry_run:
        apply_cmd.append("--apply")
    run("apply the M2b numbers (mechanical)", apply_cmd)

    # ---- 4. every bundle-derived quantity ----------------------------------
    out = run(
        "refresh the paper's quantities (must be 0 mismatched)",
        [
            py,
            "docs/refresh_paper_numbers.py",
            "--bundle", str(bundle),
            "--revision", "WORKTREE",
            "--probe-file", "docs/reviewer_response/determinism_probe_result.json",
            "--out", str(SHARED / "refresh_out" / bundle.name),
        ],
        strict=not args.dry_run,
    )
    if "mismatched=0" not in out.replace(" ", ""):
        # In a dry run the applier has not written the new numbers yet, so the
        # quantities that depend on them still mismatch: that is the point of
        # the rehearsal, not a failure.
        if args.dry_run:
            print("  (dry run: the mismatches above are the numbers the "
                  "applier would write)")
        else:
            FAILURES.append("the refresh reported mismatches")

    # ---- 5. the applier's round trip ---------------------------------------
    roundtrip = run(
        "the applier's round trip (byte-identical restoration)",
        [py, "docs/reviewer_response/check_m2b_numbers_roundtrip.py", "--bundle", str(bundle)],
        strict=not args.dry_run,
    )
    if "not found in their scope" in roundtrip and args.dry_run:
        print("  (dry run: the literal the applier would write is not in the "
              "paper yet)")

    # ---- 6. the provenance and accounting checks ---------------------------
    run(
        "the M2b leg's commit range",
        [py, "docs/reviewer_response/check_m2b_commit_range.py", "--bundle", str(bundle)],
        strict=not args.dry_run,
    )
    run(
        "the 381-era M2a quarantine paragraph",
        [
            py,
            "docs/reviewer_response/check_m2a_legacy_quarantine.py",
            "--bundle-381", str(BUNDLE_381_RECONSTRUCTED),
            "--m2a-dir", str(BUNDLE_381_M2A),
            "--quarantine-dir", str(BUNDLE_381_QUARANTINE),
        ],
    )
    run(
        "the matrix legs-of-record provenance",
        [py, "docs/reviewer_response/check_matrix_legs_provenance.py", "--bundle", str(bundle)],
    )
    run(
        "the determinism probe",
        [py, "docs/reviewer_response/check_determinism_probe.py", "--bundle", str(bundle)],
    )
    run(
        "the recorded repair-success accounting",
        [py, "docs/reviewer_response/check_m2b_repair_accounting.py", "--bundle", str(bundle)],
    )
    run(
        "the paper's artifact pointers",
        [py, "docs/reviewer_response/check_bundle_paths.py", "--bundle", str(bundle)],
    )
    run(
        "the §4.5 worked-day reconciliation tables",
        [
            py,
            "docs/reviewer_response/check_reconciliation_tables.py",
            "--bundle", str(bundle),
        ],
    )
    run(
        "the §4.3 ablation claims",
        [
            py,
            "docs/reviewer_response/check_ablation_claims.py",
            "--bundle", str(bundle),
            "--leg-root", str(args.ablation_root),
            "--tex", str(ROOT / "arxiv_submission" / "arxiv_main.tex"),
        ],
    )
    run(
        "the CityLearn-version claim",
        [py, "docs/reviewer_response/check_version_audit.py"],
    )
    run(
        "the screen-repair paragraph",
        [py, "docs/reviewer_response/check_screen_repair_status.py"],
    )
    run(
        "the scenario-E failure-injection coverage",
        [
            py,
            "docs/reviewer_response/check_scenario_e_coverage.py",
            "--bundle", str(bundle),
        ],
    )

    # ---- 7. the build gate -------------------------------------------------
    paper = ROOT / "arxiv_submission"
    if args.dry_run:
        print("\n=== the build gate ===\n  skipped (dry run)")
    else:
        for i in (1, 2, 3):
            cmd = [
                "pdflatex",
                "-interaction=nonstopmode",
                "-halt-on-error",
                "arxiv_main.tex",
            ]
            if i == 2:
                run("bibtex", ["bibtex", "arxiv_main"], cwd=paper)
            run(f"pdflatex pass {i}", cmd, cwd=paper)
        run(
            "the build gate",
            [
                py,
                "scripts/check_paper_build.py",
                "--log", "arxiv_submission/arxiv_main.log",
                "--pdf", "arxiv_submission/arxiv_main.pdf",
                "--min-pages", "20",
                "--max-pages", "26",
                "--max-overfull", "5",
                "--overfull-pt", "20",
            ],
        )

    # ---- the summary -------------------------------------------------------
    print("\n=== final-pass summary ===")
    if FAILURES:
        for f in FAILURES:
            print(f"  FAILED: {f}")
        return 1
    print("  every step passed")
    print(f"  bundle of record: {bundle}")
    print(f"  refresh report:   {SHARED / 'refresh_out' / bundle.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
