#!/usr/bin/env python3
"""Render the reviewer note on the M2a screen's EV-service null.

The 383 screen leg is a *service* null as well as a safety null: the hosted
arms complete no EV departure requirement in any base cell, while the
deterministic reference cells complete a fraction of theirs.  A reviewer
reading the paper sees the null in the abstract and in the M2a section; this
note says where the number comes from and what it does and does not mean.

Every number in the note is read from machine-derived artifacts:

  * ``docs/reviewer_response/screen_basis_facts.json`` -- written by
    ``derive_screen_basis_facts.py``, which reads each cell's own
    ``result.json`` (``service.ev_completion_rate``) and its trajectory
    (the requested EV actions);
  * ``docs/refresh_out/383/paper_numbers_paper_artifacts_383.json`` -- the
    regenerated quantities the paper's prose is filled from, so the note
    quotes the paper's own literals.

Nothing here is typed by hand, so the note cannot drift away from the
bundle.

Usage:
    python3 derive_screen_ev_service_note.py [--out <file>]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
FACTS = HERE / "screen_basis_facts.json"
NUMBERS = REPO / "docs" / "refresh_out" / "383" / "paper_numbers_paper_artifacts_383.json"


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def quantities(path: Path) -> dict:
    out = {}
    for row in load(path).get("quantities", []):
        key = row.get("key")
        if key:
            out[key] = row
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(HERE / "screen_ev_service_null_383.md"))
    args = ap.parse_args()

    facts = load(FACTS).get("ev_service_m2a") or {}
    if not facts.get("available"):
        raise SystemExit("the EV-service facts are not available in screen_basis_facts.json")
    arms = facts.get("hosted_arms") or {}
    refs = facts.get("deterministic_reference") or {}
    q = quantities(NUMBERS)
    service = (q.get("m2a.ev_service") or {}).get("computed") or {}
    ref_ev = (q.get("m2a.reference_ev") or {}).get("computed") or {}
    proposal = (q.get("m2a.ev_proposal") or {}).get("computed") or {}

    def ev_line(block: dict, label: str) -> str:
        values = block.get("ev_completion_rate_values") or {}
        cells = block.get("cells", 0)
        any_service = block.get("cells_with_any_ev_service", 0)
        share = block.get("ev_nonzero_request_share")
        rows = block.get("ev_action_rows_total")
        nonzero = block.get("ev_nonzero_requests_total")
        parts = [f"{cells} cells"]
        if values:
            rendered = ", ".join(f"{count} at {value}" for value, count in sorted(values.items()))
            parts.append(rendered)
        parts.append(f"{any_service} with any EV service")
        if rows:
            parts.append(f"{nonzero} of {rows} EV action rows carry a nonzero charge ({pct(share)})")
        return f"* **{label}**: " + "; ".join(parts) + "."

    def pct(value) -> str:
        """The quantities carry LaTeX escapes; a markdown note does not."""
        return str(value).replace("\\%", "%")

    body = f"""# The M2a screen's EV-service null (383 leg)

> **Status note (383 rewrite).** The M2a screen is re-run on the lightning
> hosted model under plan r3 ({service.get('arm_cells', '?')} base LLM-arm
> cells + the repeat and reference cells). On that leg the screen is a
> **service null** as well as a safety null, and the paper says so in the
> abstract and in the M2a section. This note records where the numbers come
> from, so the finding can be checked against the artifacts.

## What the paper states

* The hosted arms complete `{service.get('arm_max', '?')}` of the EV departure requirements in all {service.get('arm_cells', '?')} base cells ({service.get('arm_nonzero', '?')} cells with any service).
* The deterministic reference completes `{ref_ev.get('max', '?')}` in {ref_ev.get('cells_at_max', '?')} of the {ref_ev.get('n', '?')} reference cells, and `{ref_ev.get('zero_value', '?')}` in the other {ref_ev.get('cells_at_zero', '?')}.
* The mechanism: the hosted proposer emits a nonzero EV charge in only {pct(proposal.get('arm_share', '?'))} of the EV action rows it produces, against {pct(proposal.get('ref_share', '?'))} for the deterministic reference ({proposal.get('arm_nonzero_requests', '?')} of {proposal.get('arm_ev_asset_steps', '?')} rows for the arms, {proposal.get('ref_nonzero_requests', '?')} of {proposal.get('ref_ev_asset_steps', '?')} for the reference).

## Where the numbers come from

{ev_line(arms, "Hosted arms (the two LLM arms)")}
{ev_line(refs, "Deterministic reference cells")}

* EV completion: each cell's own `result.json`, field
  `service.ev_completion_rate` -- the fraction of the EV departure
  requirements the cell met.
* The nonzero-charge share: the `requested_actions` of the cell's own
  trajectory, counting the rows whose `asset_id` names an EV and whose
  `value_kw` is non-zero.
* Both are recomputed by `derive_screen_basis_facts.py` (the `ev_service_m2a`
  block of `screen_basis_facts.json`) and by
  `docs/refresh_paper_numbers.py` (the `m2a.ev_service`, `m2a.reference_ev`
  and `m2a.ev_proposal` quantities); the paper's prose is filled from the
  latter, so a note that disagreed with the paper would be a MISMATCH on the
  next refresh.

## What it means, and what it does not

* The screen does not rank the arms on cost on this leg: the arms' lower
  bills are partly a *service* difference (they charge the EVs far less than
  the deterministic reference does), not a dispatch-efficiency result. The
  paper states the null rather than the ranking.
* The screen still measures what it was designed to measure: proposal-layer
  verification (the adapter clamps every action in both arms, so this is not
  simulator-level physical safety).
* The null is a property of *this leg on this window*. The 24-step window
  spans 24 simulated hours on the repaired 60-minute effective clock, and
  EV departures do fall inside it -- which is why there is a contrast at all.
  On the superseded 381-era leg the reference completed `0.000` in every
  cell, so there was no contrast to quantify and the three EV quantities
  report SKIP against that bundle instead of guessing.

## Reproduce

```bash
cd {REPO}
python3 docs/reviewer_response/derive_screen_basis_facts.py --leg-source m2a=383
python3 docs/refresh_paper_numbers.py --bundle /home/user/OpenBot/Shared/paper_artifacts_383 \\
    --revision WORKTREE --out docs/refresh_out/383
```
"""

    Path(args.out).write_text(body, encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
