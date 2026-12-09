"""Which of the paper's numeric literals does NO quantity claim?

The refresh tool checks each quantity's derived literals against the paper.
A number in the paper that no quantity's literal contains is a number that
nothing verifies -- it could be stale and the gate would still be green.

This builds the quantity list from the bundle and asks, for every number in
the paper, whether any quantity's literal contains it.

    python3 docs/reviewer_response/audit_uncovered_numbers.py \\
        --bundle /home/user/OpenBot/Shared/paper_artifacts_383
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Set

ROOT = Path(__file__).resolve().parents[2]
TEX = ROOT / "arxiv_submission" / "arxiv_main.tex"
CHECKER_DIR = ROOT / "docs" / "reviewer_response"

_spec = importlib.util.spec_from_file_location(
    "refresh_paper_numbers", ROOT / "docs" / "refresh_paper_numbers.py"
)
refresh = importlib.util.module_from_spec(_spec)
sys.modules["refresh_paper_numbers"] = refresh
_spec.loader.exec_module(refresh)

# a number: a decimal, or a decimal with a +/- sign, or an integer in a
# numeric context.  The audit only asks about DECIMALS -- integers are mostly
# counts (n=10, 250 cells, 168 steps) that the quantities carry inside
# their literals as bare integers.
NUM = re.compile(r"(?<![\w.])(\d{1,4}\.\d{1,4})(?![\w.])")

# LaTeX layout commands carry decimals that are page geometry, not
# measurements: \includegraphics[width=0.7\textwidth] and
# \begin{subfigure}[b]{0.48\textwidth}.  The paper does not claim those
# numbers, so they are not audited.
LAYOUT = re.compile(
    r"\\(?:includegraphics)\s*(?:\[[^\]]*\])?\s*\{[^{}]*\}"
    r"|\\begin\{subfigure\}\s*(?:\[[^\]]*\])?\s*\{[^{}]*\}"
)

# the recovered 381-era evidence, for the legacy-quarantine paragraph
RECOVERY_381 = Path(
    os.environ.get(
        "SAEA_RECOVERY_381", "/home/user/OpenBot/Shared/recovery_2026-12-07"
    )
)


def checker_claims() -> Dict[str, Set[str]]:
    """The decimals each dedicated checker names.

    Some of the paper's numbers are not quantities but are gated by a
    dedicated checker (the reconciliation tables, the version audit, the
    screen-repair status, the pool-TOU trade-off, the legacy quarantine).
    Their expected clauses are string literals in the checker's source, so
    the audit scans the checkers for the numbers they name.

    The scan is coarse: it says "this number appears in a checker", not
    "this checker proves this number", so the numbers it names are printed
    with the checker that names them.
    """
    claims: Dict[str, Set[str]] = {}
    for path in sorted(CHECKER_DIR.glob("check_*.py")):
        try:
            tree = ast.parse(path.read_text())
        except (OSError, SyntaxError):
            continue
        strings = [
            n.value
            for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
        ]
        nums = set(NUM.findall(" ".join(strings)))
        if nums:
            claims[path.name] = nums
    return claims


def numbers_in(value, digits=(2, 3, 4)) -> Set[str]:
    """The decimals a derived structure carries, at display precision.

    The paper prints medians, costs and shares to 2 or 3 decimal places, so
    a derived float is matched at each of those precisions (and at its full
    repr).  Trailing zeros are kept: the paper writes ``0.30``, not
    ``0.3``.
    """
    out: Set[str] = set()
    if isinstance(value, dict):
        for v in value.values():
            out |= numbers_in(v, digits)
    elif isinstance(value, (list, tuple)):
        for v in value:
            out |= numbers_in(v, digits)
    elif isinstance(value, bool):
        return out
    elif isinstance(value, float):
        for d in digits:
            out.add(f"{value:.{d}f}")
            out.add(f"{abs(value):.{d}f}")
        out |= set(NUM.findall(repr(value)))
        out |= set(NUM.findall(repr(abs(value))))
    elif isinstance(value, str):
        out |= set(NUM.findall(value))
    elif isinstance(value, int):
        out.add(str(value))
    return out


def _import(name: str):
    """Load a checker module by file name, or None when it cannot be loaded."""
    path = CHECKER_DIR / name
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location(path.stem, path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    sys.modules[path.stem] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        return None
    return module


def computed_claims(bundle: Path) -> Dict[str, Set[str]]:
    """The decimals the checkers that COMPUTE their literals derive.

    Two checkers derive their expected clauses from the bundle at run time --
    the ranking and trade-off claims, and the three worked-day reconciliation
    tables -- so their numbers are not in their source and a source scan
    cannot see them.
    """
    claims: Dict[str, Set[str]] = {}

    ranking = _import("check_matrix_ranking_claims.py")
    if ranking is not None:
        try:
            claims["check_matrix_ranking_claims.py"] = numbers_in(
                ranking.derived(bundle)
            )
        except Exception as exc:  # pragma: no cover - diagnostics only
            print(f"[audit] the ranking claims could not be derived: {exc}")

    recon = _import("check_reconciliation_tables.py")
    if recon is not None:
        try:
            values = refresh.derive_recon(
                refresh.Bundle(bundle), "scenario_a:rule_based:42", 0
            )
            claims["check_reconciliation_tables.py"] = numbers_in(values)
        except Exception as exc:  # pragma: no cover - diagnostics only
            print(f"[audit] the reconciliation tables could not be derived: {exc}")

    version = _import("check_version_audit.py")
    if version is not None and version.DEFAULT_PARITY.is_dir():
        try:
            audit = version.audit(version.load_snapshots(version.DEFAULT_PARITY))
            claims["check_version_audit.py"] = set(
                NUM.findall(" ".join(version.derived_literals(audit)))
            )
        except Exception as exc:  # pragma: no cover - diagnostics only
            print(f"[audit] the version audit could not be derived: {exc}")

    ablation = _import("check_ablation_claims.py")
    if ablation is not None:
        try:
            leg = ablation.find_leg_root(bundle, None)
            walls = []
            for cell_dir in sorted(p for p in leg.glob("scenario_*/*") if p.is_dir()):
                if not (cell_dir / "result.json").is_file():
                    continue
                _, result = ablation.load_cell(cell_dir)
                value = (result.get("agent") or {}).get("wall_clock_seconds")
                if value is not None:
                    walls.append(float(value))
            if walls:
                claims["check_ablation_claims.py"] = set(
                    NUM.findall(ablation.wall_literal(walls))
                )
        except Exception as exc:  # pragma: no cover - diagnostics only
            print(f"[audit] the ablation wall time could not be derived: {exc}")

    m2a = _import("check_m2a_legacy_quarantine.py")
    if m2a is not None:
        quarantine = RECOVERY_381 / "m2a_contaminated_429"
        if quarantine.is_dir():
            try:
                att = m2a.attempts(Path("/nonexistent"), quarantine)
                costs = sorted(float(a["cost"]) for a in att)
                if costs and costs[0]:
                    spread = costs[-1] / costs[0]
                    claims["check_m2a_legacy_quarantine.py"] = {
                        f"{spread:.1f}",
                        f"{costs[0]:.2f}",
                        f"{costs[-1]:.2f}",
                    }
            except Exception as exc:  # pragma: no cover - diagnostics only
                print(f"[audit] the legacy quarantine could not be derived: {exc}")

    return claims


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True, type=Path)
    ap.add_argument("--tex", type=Path, default=TEX)
    args = ap.parse_args()
    bundle = args.bundle.resolve()
    if not bundle.is_dir():
        print(f"[audit] bundle not found: {bundle}", file=sys.stderr)
        return 2

    # the probe-backed quantities live behind module globals, exactly as the
    # refresh tool's own main() sets them; without them the audit would report
    # the probe numbers as uncovered.
    probe = ROOT / "docs" / "reviewer_response" / "determinism_probe_result.json"
    if probe.is_file():
        refresh.probe_values = json.loads(probe.read_text())
    weather = ROOT / "docs" / "reviewer_response" / "weather_probe_result.json"
    if weather.is_file():
        refresh.weather_probe_values = json.loads(weather.read_text())
    p1 = ROOT / "docs" / "reviewer_response" / "p1_authoring_score_lightning.json"
    if p1.is_file():
        refresh.p1_report_values = json.loads(p1.read_text())
    qs = refresh.build_quantities(refresh.Bundle(bundle))
    qs += refresh.check_external({})
    # the literal set the gate actually looks for, normalized the same way
    covered_text = " ".join(refresh.norm(lit) for q in qs for lit in q.literals)
    covered_nums = set(NUM.findall(covered_text))

    lines = args.tex.read_text().splitlines()
    uncovered = {}
    for i, line in enumerate(lines, 1):
        if line.lstrip().startswith("%"):
            continue
        # page geometry is not a claim
        scan = LAYOUT.sub(" ", line)
        for n in NUM.findall(scan):
            if n in covered_nums:
                continue
            uncovered.setdefault(n, []).append(i)

    claims = checker_claims()
    for checker, nums in computed_claims(bundle).items():
        claims.setdefault(checker, set()).update(nums)
    by_number: Dict[str, List[str]] = {}
    for checker, nums in claims.items():
        for n in nums:
            by_number.setdefault(n, []).append(checker)

    unverified = {
        n: lines_ for n, lines_ in uncovered.items() if n not in by_number
    }

    print(f"{len(qs)} quantities, {len(covered_nums)} distinct decimal(s) they claim")
    print(f"{len(uncovered)} distinct decimal(s) in the paper are claimed by NO quantity")
    print(f"({len(by_number)} of them are named by a dedicated checker; "
          f"{len(unverified)} are named by neither)")
    for n in sorted(uncovered, key=lambda x: (len(x), x)):
        where = ", ".join(str(i) for i in uncovered[n][:8])
        more = "" if len(uncovered[n]) <= 8 else f" (+{len(uncovered[n]) - 8} more)"
        who = ", ".join(sorted(by_number.get(n, []))) or "NOTHING"
        print(f"  {n:>10}  lines {where}{more}  [{who}]")
    if unverified:
        print()
        print("Numbers that no quantity and no dedicated checker names:")
        for n in sorted(unverified, key=lambda x: (len(x), x)):
            where = ", ".join(str(i) for i in unverified[n][:8])
            print(f"  {n:>10}  lines {where}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
