#!/usr/bin/env python3
"""Check the M2b leg's commit range against the paper's runtime-path claim.

The M2b leg of record ran while the paper's text and its tooling were being
committed, so its cells do not all record the same commit.  The appendix says
so, and adds that those commits touch no runtime path (``src/``,
``experiments/``, ``configs/``) -- so the leg's cells are the leg's cells and
not a mix of two code versions.

That second half is a claim about the repository, not about the bundle, so it
is checked here: the script reads the commit range from the bundle's own cell
manifests (in the leg's attempt order) and asks git whether any runtime path
changed across it.

    python3 docs/reviewer_response/check_m2b_commit_range.py \\
        --bundle /home/user/OpenBot/Shared/paper_artifacts_384

Exit status 0 means the claim holds; 1 means a runtime path changed and the
appendix sentence has to be corrected.
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import subprocess
import sys
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[2]
REFRESH = ROOT / "docs" / "refresh_paper_numbers.py"
RUNTIME_PATHS = ("src", "experiments", "configs")

_spec = importlib.util.spec_from_file_location("refresh_paper_numbers", REFRESH)
refresh = importlib.util.module_from_spec(_spec)
sys.modules["refresh_paper_numbers"] = refresh
_spec.loader.exec_module(refresh)


def commit_range(bundle: Path) -> Dict[str, object]:
    """The leg's commit range, read from the bundle's cells and attempts."""
    b = refresh.Bundle(bundle, refresh.leg_root_overlays({}))
    cell_mans: Dict[str, dict] = {}
    for cdir, man, res in b.screen_cells("m2b", "*"):
        cell_mans[man.get("run_id") or cdir.name] = man
    order: List[str] = []
    commits: List[str] = []
    dirty = 0
    for row in b.m2b_attempts():
        rid = row.get("run_id")
        if rid and rid not in order:
            order.append(rid)
    for rid in order:
        man = cell_mans.get(rid)
        if not man:
            continue
        commit = man.get("git_commit")
        if commit and commit not in commits:
            commits.append(commit)
        if man.get("git_dirty"):
            dirty += 1
    return {
        "cells": len(cell_mans),
        "commits": commits,
        "first": commits[0] if commits else "",
        "last": commits[-1] if commits else "",
        "dirty_cells": dirty,
    }


def _has_parent(repo: Path, commit: str) -> bool:
    proc = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--verify", f"{commit}~1"],
        capture_output=True,
        text=True,
    )
    return proc.returncode == 0


def _ast_dump(repo: Path, rev: str, path: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), "show", f"{rev}:{path}"],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return ""
    try:
        return ast.dump(ast.parse(proc.stdout))
    except SyntaxError:
        return ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True, type=Path)
    ap.add_argument(
        "--repo", type=Path, default=ROOT, help="the repository the commits live in"
    )
    args = ap.parse_args()
    bundle = args.bundle.resolve()
    if not bundle.is_dir():
        print(f"bundle not found: {bundle}", file=sys.stderr)
        return 2

    info = commit_range(bundle)
    commits = info["commits"]
    if not commits:
        print(
            "[commit-range] the bundle's M2b cells record no git_commit",
            file=sys.stderr,
        )
        return 2
    first, last = info["first"], info["last"]
    print(
        f"[commit-range] {info['cells']} cell(s), {len(commits)} distinct "
        f"commit(s), {info['dirty_cells']} with git_dirty=true"
    )
    print(f"[commit-range] range: {first[:8]} .. {last[:8]}")

    # the whole range, first commit's parent to the last commit
    base = f"{first}~1" if _has_parent(args.repo, first) else first
    proc = subprocess.run(
        [
            "git",
            "-C",
            str(args.repo),
            "diff",
            "--name-only",
            f"{base}..{last}",
            "--",
            *RUNTIME_PATHS,
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        print(f"[commit-range] git diff failed: {proc.stderr.strip()}", file=sys.stderr)
        return 2
    changed = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    if not changed:
        print(
            f"[commit-range] OK: no runtime path ({', '.join(RUNTIME_PATHS)}) changed "
            f"across {base[:8]}..{last[:8]}"
        )
        return 0

    # a runtime path changed: was it a formatting-only change?  For Python
    # files the parsed code is the test -- an identical AST means the
    # statements are the same, whatever the line breaks are.
    semantic = []
    for path in changed:
        before = _ast_dump(args.repo, base, path)
        after = _ast_dump(args.repo, last, path)
        if before and after and before == after:
            print(
                f"[commit-range] formatting-only change: {path} "
                f"(its parsed code is unchanged)"
            )
        else:
            semantic.append(path)
    if semantic:
        print(
            "[commit-range] FAIL: runtime paths changed semantically across the "
            "range:",
            file=sys.stderr,
        )
        for path in semantic:
            print(f"  {path}", file=sys.stderr)
        return 1
    print(
        f"[commit-range] OK: the only runtime-path changes are formatting "
        f"({', '.join(changed)}); the parsed code is unchanged"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
