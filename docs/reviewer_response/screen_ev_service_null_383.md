# The M2a screen's EV-service null (383 leg)

> **Status note (383 rewrite).** The M2a screen is re-run on the lightning
> hosted model under plan r3 (100 base LLM-arm
> cells + the repeat and reference cells). On that leg the screen is a
> **service null** as well as a safety null, and the paper says so in the
> abstract and in the M2a section. This note records where the numbers come
> from, so the finding can be checked against the artifacts.

## What the paper states

* The hosted arms complete `0.000` of the EV departure requirements in all 100 base cells (0 cells with any service).
* The deterministic reference completes `0.200` in 40 of the 50 reference cells, and `0.000` in the other 10.
* The mechanism: the hosted proposer emits a nonzero EV charge in only 2.6% of the EV action rows it produces, against 100% for the deterministic reference (343 of 13433 rows for the arms, 2413 of 2413 for the reference).

## Where the numbers come from

* **Hosted arms (the two LLM arms)**: 100 cells; 100 at 0.0; 0 with any EV service; 343 of 13433 EV action rows carry a nonzero charge (2.6%).
* **Deterministic reference cells**: 50 cells; 10 at 0.0, 40 at 0.2; 40 with any EV service; 2413 of 2413 EV action rows carry a nonzero charge (100.0%).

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
cd /home/user/OpenBot/Shared/Service-Aware-Energy-Agents
python3 docs/reviewer_response/derive_screen_basis_facts.py --leg-source m2a=383
python3 docs/refresh_paper_numbers.py --bundle /home/user/OpenBot/Shared/paper_artifacts_383 \
    --revision WORKTREE --out docs/refresh_out/383
```
