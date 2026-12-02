#!/usr/bin/env python3
"""Number inventory for the SAEA paper (citylearn 3.8.1 refresh).

Extracts every absolute quantity (numbers carrying a unit, and every numeric
cell of every tabular) from a given tex revision, with its file:line, the
enclosing label/caption/section, and a nearby keyword hint, so the post-fix
refresh can be mechanical. Output: JSON + a markdown table skeleton.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path("/home/user/OpenBot/Shared/Service-Aware-Energy-Agents")
TEX = "arxiv_submission/arxiv_main.tex"
REV = sys.argv[1] if len(sys.argv) > 1 else "paper/reviewer-fixes"

UNIT = re.compile(r"(USD|kWh|kW|\\%|%|pp|s\\,|\\,s|hours|degree-hours)")
NUM = re.compile(r"(?<![\w.])\d[\d,]*\.?\d*")


def enclosing(lines, i):
    """Nearest preceding label/caption/section marker."""
    for j in range(i, -1, -1):
        m = re.search(r"\\label\{([^}]+)\}", lines[j])
        if m:
            return m.group(1)
    return "?"


def section_of(lines, i):
    sec = "?"
    for j in range(i, -1, -1):
        m = re.match(r"\\(sub)?section\{([^}]+)\}", lines[j].strip())
        if m:
            return m.group(2)[:50]
        m = re.match(r"\\caption\{", lines[j].strip())
        if m:
            return "caption"
    return sec


def basis_hint(text):
    t = text.lower()
    if any(k in t for k in ("settlement", "community bill", "p2p", "clearing", "redistribut")):
        return "ledger/community"
    if any(k in t for k in ("import", "export", "volume", "self-consumption", "throughput")):
        return "energy-kWh"
    if "cost" in t or "usd" in t or "$" in text:
        return "cost-USD"
    if "ev" in t:
        return "service-EV"
    return "other"


def main():
    rev = REV
    text = subprocess.run(["git", "-C", str(REPO), "show", f"{rev}:{TEX}"],
                          capture_output=True, text=True, check=True).stdout
    lines = text.split("\n")
    entries = []
    in_tabular = False
    tab_label = "?"
    for i, line in enumerate(lines, 1):
        if "\\begin{tabular}" in line:
            in_tabular = True
            tab_label = enclosing(lines, i - 1)
        if "\\end{tabular}" in line:
            in_tabular = False
            tab_label = "?"
        if line.lstrip().startswith("%"):
            continue
        if not (UNIT.search(line) or in_tabular):
            continue
        # strip label/ref lines but keep numbers with units
        if re.match(r"\s*\\(label|ref|cite)\{", line):
            continue
        for m in NUM.finditer(line):
            tok = m.group(0)
            ctx = line.strip()
            if len(ctx) > 150:
                ctx = ctx[:150] + "..."
            entries.append({
                "line": i,
                "value": tok,
                "tabular": in_tabular,
                "label": enclosing(lines, i - 1),
                "section": section_of(lines, i - 1),
                "basis": basis_hint(ctx),
                "context": ctx,
            })
    out = Path(__file__).resolve().parent / "number_inventory.json"
    out.write_text(json.dumps({"revision": rev, "tex": TEX, "entries": entries}, indent=1))
    print(f"{len(entries)} numeric entries from {rev}:{TEX} -> {out}")


if __name__ == "__main__":
    main()