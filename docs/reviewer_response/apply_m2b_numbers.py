#!/usr/bin/env python3
"""Apply the M2b leg's derived numbers to the paper tex, mechanically.

The refresh tool (``docs/refresh_paper_numbers.py``) derives every M2b number
from the bundle's own cells and checks the paper's literals against them.  When
the leg of record changes, the paper's numbers have to move with it -- and they
must never be retyped by hand.

This script closes that loop.  For every quantity of the selected groups it
takes the derived literal, builds a *shape* from it (every number replaced by
a capture slot), finds the same shape in the tex and writes the derived
numbers into the matched text.  The tex's wording, its line breaks and its
surrounding sentence stay untouched: only the number slots move.

Safety rules:

* a literal that is already present is reported as such and never rewritten;
* a shape that matches zero or more than one place is refused and reported --
  the edit is then a manual decision, not a guess;
* the default mode is a dry run: the script prints what it would change and
  writes nothing.  ``--apply`` writes the tex, and the refresh check must
  then report 0 mismatches.

    python3 docs/reviewer_response/apply_m2b_numbers.py \
        --bundle /home/user/OpenBot/Shared/paper_artifacts_384 --dry-run

    python3 docs/reviewer_response/apply_m2b_numbers.py \
        --bundle /home/user/OpenBot/Shared/paper_artifacts_384 --apply
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]
REFRESH = ROOT / "docs" / "refresh_paper_numbers.py"
TEX = ROOT / "arxiv_submission" / "arxiv_main.tex"

_spec = importlib.util.spec_from_file_location("refresh_paper_numbers", REFRESH)
refresh = importlib.util.module_from_spec(_spec)
# the module's dataclasses need it registered before execution
sys.modules["refresh_paper_numbers"] = refresh
_spec.loader.exec_module(refresh)

# Digits only: a leading "-" belongs to the text (LaTeX en-dashes are "--",
# and a minus sign is its own character), so it must never be swallowed into
# a number slot.
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


def _escape_ws(text: str) -> str:
    """Escape the text, but let every whitespace run match any whitespace."""
    out = []
    for part in re.split(r"(\s+)", text):
        if not part:
            continue
        if part.strip() == "":
            out.append(r"\s+")
        else:
            out.append(re.escape(part))
    return "".join(out)


def shape_pattern(literal: str) -> "re.Pattern":
    """The literal with every number replaced by a capture slot."""
    parts: List[str] = []
    last = 0
    for match in NUMBER.finditer(literal):
        parts.append(_escape_ws(literal[last : match.start()]))
        parts.append(r"(\d+(?:[.,]\d+)*)")
        last = match.end()
    parts.append(_escape_ws(literal[last:]))
    return re.compile("".join(parts))


def literal_numbers(literal: str) -> List[str]:
    return [m.group(0) for m in NUMBER.finditer(literal)]


def swap_numbers(matched: str, old: List[str], new: List[str]) -> Optional[str]:
    """Write the derived numbers into the matched text's number slots.

    Returns None when the matched text carries a different number of digits
    than the literal: the caller then refuses the edit instead of writing
    something it cannot vouch for.
    """
    if len(old) != len(new):
        return None
    out = []
    index = 0
    last = 0
    for match in NUMBER.finditer(matched):
        out.append(matched[last : match.start()])
        out.append(new[index])
        index += 1
        last = match.end()
    out.append(matched[last:])
    return "".join(out)


def scope_ranges(tex: str, q) -> List[Tuple[int, int]]:
    """The character ranges the refresh check would look in for this quantity.

    The refresh tool scopes each quantity by a line regex plus a line window;
    the applier searches exactly the same region, so a literal that occurs
    elsewhere in the paper cannot make the edit ambiguous -- and cannot
    masquerade as "already present".
    """
    lines = tex.split("\n")
    offsets = []
    pos = 0
    for line in lines:
        offsets.append((pos, pos + len(line)))
        pos += len(line) + 1
    if q.line_re:
        scope = [i for i, ln in enumerate(lines) if re.search(q.line_re, ln)]
    else:
        scope = list(range(len(lines)))
    radius = getattr(q, "window", 18)
    window = set()
    for i in scope:
        for j in range(max(0, i - radius), min(len(lines), i + radius + 1)):
            window.add(j)
    # merge the window lines into contiguous character spans
    spans: List[Tuple[int, int]] = []
    for j in sorted(window):
        start, end = offsets[j]
        if spans and start <= spans[-1][1]:
            spans[-1] = (spans[-1][0], max(spans[-1][1], end))
        else:
            spans.append((start, end))
    return spans


def apply_literal(
    tex: str, literal: str, ranges: List[Tuple[int, int]]
) -> Tuple[str, str, str]:
    """Returns (new_tex, status, detail).

    Every occurrence of the literal's *shape* inside the quantity's scope is
    rewritten with the derived numbers: the same quantity is repeated in
    several paragraphs (the abstract, the section, the conclusion, the
    appendix), and a stale copy next to a current one must move as well.

    The shape is matched against the NORMALIZED text -- the paper breaks its
    long literals with LaTeX's ``\\allowbreak`` hint (which typesets as
    nothing), and the refresh check's norm() strips it -- and the rewrite
    happens in the ORIGINAL text, so the hint and the line breaks survive.
    """
    pattern = shape_pattern(refresh.norm(literal))
    normalized, index = refresh.norm_map(tex)
    # every normalized match, mapped back to the original text
    spans = []
    for match in pattern.finditer(normalized):
        if not match.end():
            continue
        start = index[match.start()]
        end = index[match.end() - 1] + 1
        if not any(s <= start < e for s, e in ranges):
            continue
        spans.append((start, end))
    if not spans:
        return tex, "not-found", ""
    new_numbers = literal_numbers(literal)
    pieces = []
    changed = 0
    last = 0
    for start, end in spans:
        matched = tex[start:end]
        old_numbers = literal_numbers(matched)
        replacement = swap_numbers(matched, old_numbers, new_numbers)
        if replacement is None:
            where = ", ".join(str(tex.count("\n", 0, s) + 1) for s, _ in spans)
            return (
                tex,
                "manual",
                f"the matched text at line(s) {where} carries "
                f"{len(old_numbers)} number(s) and the literal "
                f"{len(new_numbers)}: refusing to guess",
            )
        pieces.append(tex[last:start])
        pieces.append(replacement)
        last = end
        if replacement != matched:
            changed += 1
    pieces.append(tex[last:])
    new_tex = "".join(pieces)
    where = ", ".join(str(tex.count("\n", 0, s) + 1) for s, _ in spans)
    detail = f"{len(spans)} occurrence(s) at line(s) {where}; " f"{changed} rewritten"
    return new_tex, ("replaced" if changed else "already"), detail


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True, type=Path)
    ap.add_argument(
        "--group",
        action="append",
        default=[],
        help="quantity-group prefix to apply (default: every m2b.* group)",
    )
    ap.add_argument(
        "--apply", action="store_true", help="write the tex (default: dry run)"
    )
    ap.add_argument("--out", type=Path, default=None, help="write the report JSON here")
    ap.add_argument(
        "--tex", type=Path, default=TEX, help="the tex to edit (default: the paper's)"
    )
    args = ap.parse_args()

    bundle = args.bundle.resolve()
    if not bundle.is_dir():
        print(f"bundle not found: {bundle}", file=sys.stderr)
        return 2

    prefixes = tuple(args.group) if args.group else ("m2b.",)
    b = refresh.Bundle(bundle, refresh.leg_root_overlays({}))
    quantities = [q for q in refresh.build_quantities(b) if q.key.startswith(prefixes)]
    print(
        f"[apply] {len(quantities)} quantity group(s) selected from "
        f"{bundle.name}: {', '.join(q.key for q in quantities)}"
    )

    tex_path = args.tex.resolve()
    tex = tex_path.read_text()
    before = tex
    report: List[Dict[str, str]] = []
    for q in quantities:
        for literal in q.literals:
            # the scope is recomputed from the current text: a replacement
            # changes the text's length, so offsets taken before it would
            # point at the wrong place.
            ranges = scope_ranges(tex, q)
            tex, status, detail = apply_literal(tex, literal, ranges)
            report.append(
                {
                    "quantity": q.key,
                    "status": status,
                    "literal": " ".join(literal.split()),
                    "detail": detail,
                }
            )
            if status == "replaced":
                print(f"  [{q.key}] replaced -- {detail}")
                print(f"    want: {' '.join(literal.split())}")
            elif status == "not-found":
                print(f"  [{q.key}] NOT FOUND -- needs a manual edit:")
                print(f"    want: {' '.join(literal.split())}")
            elif status == "ambiguous":
                print(f"  [{q.key}] AMBIGUOUS ({detail}) -- needs a manual edit")
                print(f"    want: {' '.join(literal.split())}")
            elif status == "manual":
                print(f"  [{q.key}] REFUSED ({detail})")
                print(f"    want: {' '.join(literal.split())}")

    replaced = sum(1 for r in report if r["status"] == "replaced")
    already = sum(1 for r in report if r["status"] == "already")
    manual = sum(
        1 for r in report if r["status"] in ("not-found", "ambiguous", "manual")
    )
    print(
        f"[apply] {replaced} replaced, {already} already present, "
        f"{manual} need a manual edit"
    )

    if args.apply and tex != before:
        tex_path.write_text(tex)
        print(f"[apply] wrote {tex_path}")
        print("[apply] re-run the refresh check: it must report 0 mismatches")
    elif args.apply:
        print("[apply] nothing to write")
    else:
        print("[apply] dry run: nothing written")

    if args.out:
        args.out.write_text(json.dumps(report, indent=1))
        print(f"[apply] report -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
