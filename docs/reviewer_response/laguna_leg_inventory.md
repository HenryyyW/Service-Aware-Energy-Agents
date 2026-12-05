# Inventory of every laguna-named leg in the paper (for the user's scope decision)

Prepared 2026-12-05, Research. This is a scope inventory, not a proposal: it
says what each laguna-named leg measures, what it cost in cells and hosted
calls, what re-running it on lightning would cost, and which published numbers
would move. No leg has been re-run; every number below is the paper's or the
repository's own record, with estimates marked as estimates.

The paper names `poolside/laguna-xs-2.1` at `arxiv_submission/arxiv_main.tex`
L488, L1025, L1158, L1238 and L1328-1329, and names
`nvidia/nemotron-3.5-lightning-30b-a3b` at L311, L491, L937, L1155 and L1236
(all M2a screen). The code-repair arm's own model of record is now named in
the per-leg model-of-record passage (the approved note of 2026-12-05).

| Leg | Where it is named | What it measures | Cells / hosted calls it took | Cost to re-run on lightning | Which published numbers would move |
|---|---|---|---|---|---|
| **P1 scenario-authoring front door** | L488 (batch envelope records the model and endpoint) | configuration-generation acceptance on a 16-item natural-language corpus scored under five criteria | 1 full-16 batch + 1 adjacent re-run of one rejection item: ~17 agent plans (estimate: the paper records the item counts, not a call total) | Minutes: ~17 short planning calls; lightning's preflight showed 0.4-17k completion tokens per call and 4-129 s latency | the 14-of-16 item count, the 8-of-8 domain coverage, the 3-of-4-in-batch rejection count, and the c07/c09 failure narratives in Section "authoring" and the Limitations |
| **M2b hostile-proposer study (two 30-cell pilots)** | L1025, L1158, L1238 | proposal-layer verification under a deliberately out-of-bounds proposer: unsafe-acceptance rate, bound-violation detections, repair success, fallback steps, cost | 60 LLM cells (2 epochs x 5 scenarios x 2 arms x 3 seeds); a 24-step run makes one proposer call per step, so ~24 calls per LLM cell => ~1,440 hosted calls (inference from the run shape; the M2b table records costs and rates, not a call total) | Large: ~1,440 calls at lightning's measured latency (repair-path 73-129 s, probe-path 4-5 s) is roughly 6-24 h of wall-clock on the free tier (estimate), plus the 429 headroom the M2a screen needed | the whole of Table `tab:m2b` (unsafe acceptance 10-13/step, 0 verified acceptances, repair success 1.000, fallback 0/24, cost medians 165.15 / 417.85 / 417.28 / 417.33 / 183.03), and every sentence that cites them |
| **Recovery-pilot case study (one cell)** | L1328-1329 | one cell of the recovery pilot (scenario A, seed 42, 24 steps, pool TOU) used as the clearest single-cell view of the repair machinery | 1 cell x 24 steps = 24 hosted calls | Minutes: 24 calls | the case-study paragraph's narration and its cost figure (219.84 USD at L1336) |
| **Code-repair benchmark agent arm** | the per-leg model-of-record passage (2026-12-05 note) | whether the five-agent repair loop can repair seeded controller defects, driver-criteria scored | 2 runs on record: the recorded run 44 calls; the 2026-12-05 re-measurement 37 calls, 731 s | ~45-60 min: the same envelope (10 tasks x <= 5 iterations) at the preflight's measured latency (estimate from 2 cells) | the A2 clauses' number (6 of 9 today), the call accounting (37), the miss-mode sentence, and the comparator's 2-of-9 coverage statement (unchanged: the coverage is a property of the deterministic catalogue) |
| **M2a screen** (NOT laguna - already lightning) | L311, L491, L937, L1155, L1236 | proposal-layer verification of a hosted dispatcher, plus the determinism and contamination evidence | 180 cells, ~2,855 hosted requests, 1,810 of them rate-limit retries | n/a - already on lightning; re-running would move the M2a numbers but is outside this inventory's question | - |

## Notes for the decision

* The M2b leg is the only laguna leg whose re-run is a large spend; the other
  three are minutes-to-an-hour work. The M2a screen already runs on lightning,
  so lightning would then be the model of record for two legs and laguna for
  one (P1 authoring) - the paper's per-leg naming pattern already supports that.
* Which numbers would move is stated per leg above; nothing else in the paper
  (the 750-run cost/Pareto tables, the reconciliation tables, the release
  bundles) depends on any of these legs' model, because those legs are
  deterministic or snapshot-based.
* I have not re-run any leg, and nothing above is a recommendation.