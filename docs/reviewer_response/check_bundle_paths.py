#!/usr/bin/env python3
"""Check that the paper names the bundle of record, and only that bundle.

The paper points the reader at the artifacts by path: "leg of record
``paper_artifacts_<tag>/matrix/...``".  A path that names a bundle the
release does not carry is a dead pointer -- the reader cannot resolve it --
and the 384 release made that possible twice: the 382 bundle was deleted
after the paper was written, and the 381 bundle's quarantine evidence is
published as an asset rather than as a directory.

So the rule is checked here rather than trusted:

* every ``paper_artifacts_<tag>/`` path in the paper must name the bundle of
  record;
* a legacy bundle may be named only as a published asset name
  (``paper-artifacts-<tag>-<what>.zip``), never as a directory path;
* the paper must name the bundle of record at all, and must name it in a
  "leg of record" line.

    python3 docs/reviewer_response/check_bundle_paths.py \\
        --bundle /home/user/OpenBot/Shared/paper_artifacts_384

Exit status 0 means the paper's artifact pointers resolve; 1 means one does
not.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEX = ROOT / "arxiv_submission" / "arxiv_main.tex"

# A bundle directory path, in any LaTeX spelling: paper_artifacts_384/,
# paper\_artifacts\_384/, paper-artifacts-384.zip, ...
DIR_PATH = re.compile(
    r"paper[\\_-]artifacts[\\_-](\d{3})(?![\w-])",
    re.IGNORECASE,
)
# A published release asset: paper-artifacts-384.zip, paper-artifacts-381-m2b.zip
ASSET = re.compile(r"paper-artifacts-(\d{3})")


def normalize(text: str) -> str:
    """Undo the LaTeX escaping so the patterns see plain paths."""
    return (
        text.replace("\\allowbreak", "")
        .replace("\\_", "_")
        .replace("\\texttt{", "")
        .replace("{", "")
        .replace("}", "")
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True, type=Path)
    ap.add_argument("--tex", type=Path, default=TEX)
    args = ap.parse_args()
    bundle = args.bundle.resolve()
    # The bundle of record need not be built yet: this check is about the
    # paper's pointers, so the tag comes from the directory's name.
    tag = bundle.name  # paper_artifacts_384
    if not re.fullmatch(r"paper_artifacts_\d{3}", tag):
        print(
            f"[bundle-paths] not a bundle-of-record name: {tag!r}",
            file=sys.stderr,
        )
        return 2

    lines = args.tex.read_text().splitlines()
    problems: list[str] = []

    # 1. every bundle directory path must name the bundle of record
    for i, line in enumerate(lines, 1):
        for m in DIR_PATH.finditer(normalize(line)):
            if m.group(1) != tag.split("_")[-1]:
                problems.append(
                    f"line {i}: the path names bundle {m.group(0)!r}, but the "
                    f"bundle of record is {tag!r}"
                )

    # 2. the bundle of record must be named, in a "leg of record" line
    named = [i for i, line in enumerate(lines, 1) if tag in normalize(line)]
    if not named:
        problems.append(f"the paper never names the bundle of record {tag!r}")
    leg_lines = [
        i
        for i, line in enumerate(lines, 1)
        if "leg of record" in normalize(line) and tag in normalize(line)
    ]
    if not leg_lines:
        problems.append(f"the paper never names {tag!r} in a 'leg of record' line")

    # 3. a legacy bundle may be named only as a published asset
    for i, line in enumerate(lines, 1):
        plain = normalize(line)
        for m in ASSET.finditer(plain):
            if m.group(1) == tag.split("_")[-1]:
                continue
            # a legacy asset name is fine; a legacy directory path is not
            if f"paper_artifacts_{m.group(1)}" in plain:
                problems.append(
                    f"line {i}: the legacy bundle {m.group(1)} is named as a "
                    f"directory path; a legacy bundle is published as an asset "
                    f"name, not as a path"
                )

    if problems:
        print("[bundle-paths] FAIL:", file=sys.stderr)
        for p in problems:
            print(f"  {p}", file=sys.stderr)
        return 1
    print(
        f"[bundle-paths] OK: the paper names {tag!r} only (on lines "
        f"{', '.join(str(i) for i in named)}), and it is named in a "
        f"'leg of record' line (line {leg_lines[0]})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
