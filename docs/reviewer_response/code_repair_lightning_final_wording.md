# FINAL post-lightning wording (ready to apply; not applied, not approved)

Prepared 2026-12-05 on branch `chore/code-repair-lightning-run` (branch tex
unchanged). Nothing here is in `arxiv_submission/arxiv_main.tex`. This is the
COMPLETE replacement set for the three A2 clauses and the per-leg
model-of-record passage, written on top of the compressed text so that after
the lightning arm runs the swap is one `refresh_paper_numbers.py
--apply-wording` pass plus one refresh check.

Placeholders `{KEPT}`, `{CALLS}`, `{ERRORS}`, `{MISSES}` are filled by the
refresh from the regenerated headline (`code_repair_results.json`, which then
carries the lightning arm as `paper_claim_arm` with the laguna arm's per-arm
block beside it). No number is typed.

## 1. The three A2 clauses (derived literals)

**Abstract** (replaces the single derived clause at L130-134):
> repairs {KEPT} of 9 seeded controller defects against a pre-registered bar of
> 7 of 9 (deterministic comparator 0 of 9, loop and driver verdicts agreeing
> 10 of 10)

**Repair-loop section** (replaces the compressed clause at L199-200):
> repairs {KEPT} of 9 seeded controller defects with
> \texttt{nvidia/nemotron-3.5-lightning-30b-a3b} in the loop, against a
> pre-registered bar of 7 of 9 (deterministic comparator 0 of 9 measured
> repairs; executable atomic coverage 2 of 9; {CALLS} backend calls,
> {ERRORS} backend errors, loop and driver verdicts agreeing 10 of 10 (9 of 9
> over the measured cells)), which supports repair capability on that
> specified defect set and not autonomous strategy improvement.

**Conclusion** (replaces the compressed clause at L288-290):
> nine seeded controller defects repairs {KEPT} of 9 defects with the agent arm
> against a pre-registered bar of 7 of 9 (deterministic comparator 0 of 9;
> loop and driver verdicts agreeing 10 of 10, both arms unpooled).

## 2. The two sentences after the repair-loop clause

**Miss modes (kept as one sentence, counts from the per-cell records):**
> The {MISSES} misses are content failures, not parse failures: {mode list}.

**The laguna arm beside it (new sentence):**
> The earlier arm on \texttt{poolside/laguna-xs-2.1} kept 6 of 9 measured
> repairs (37 backend calls, zero backend errors) under the same nine defects,
> the same driver criteria and the same envelope.

**Outcome sentence - exactly one of the two, chosen by the measured number:**
> bar met: The pre-registered bar of 7 of 9 is met.
> bar not met: The pre-registered bar of 7 of 9 is not met; the sub-bar result
> is reported rather than resolved.

(The existing conclusion sentence "The sub-bar result is reported rather than
resolved" is the not-met variant's second clause, so the not-met path changes
nothing in the conclusion.)

## 3. The per-leg model-of-record passage (replaces the current (d) sentence)

> The code-repair benchmark's agent arm of record is
> \texttt{nvidia/nemotron-3.5-lightning-30b-a3b} on the same endpoint at
> temperature 0.2 with a 32768-token budget (the 383 bundle remains the laguna
> arm's provenance), a separate leg from the M2a screen and the M2b
> hostile-proposer leg; the laguna arm on \texttt{poolside/laguna-xs-2.1} kept
> 6 of 9 measured repairs (37 backend calls, zero backend errors) under the
> same defects, criteria and envelope, and the arm choice was fixed before
> either arm ran, so the two arms are published side by side and never pooled.

## 4. The operative-acceptance clause (unchanged from the approved compressed text)

> A repair scores when the patched controller parses, runs clean, is not
> cosmetic, passes the verification harness and flips the defect's detector;
> the fixed-scenario output difference is published per cell but not scored, as
> that scenario is not the defect's diagnostic.

## Mechanism (so the swap is one refresh pass)

1. `code_repair_analysis.py --matrix experiments/m2b_code_repair` regenerates
   the headline with both arms unpooled; the lightning arm becomes
   `paper_claim_arm`.
2. `docs/reviewer_response/paper_wording_approved.json` gains the four final
   entries: three clause entries with the templates above (asserted equal to
   their approved text after the numbers are rendered) and one sentence block
   for the per-leg passage (old = the current compressed (d) text, new = the
   sentence above). The templates are stored with `{{KEPT}}`-style placeholders
   and the apply refuses while any placeholder remains.
3. `refresh_paper_numbers.py --apply-wording`, then the refresh check must
   report 109 quantities, 107 reproduced, 0 mismatched, both external OK
   (`external.code_repair`: 6 literals found, 0 missing).
4. The laguna arm stays published at its own numbers whatever lightning
   scores; the arms are never pooled and the choice was fixed before the run.

## Answers of record (Project Partner, 2026-12-05)

1. **Abstract**: lightning's number only. One model of record in the abstract;
   laguna's 6 of 9 sits beside it in the repair-loop section and in the per-leg
   model-of-record passage; the conclusion carries lightning's number plus the
   outcome sentence.
2. **383 bundle**: keep it as the record of the laguna code-repair run and do
   not re-label it. Lightning's provenance is its own run manifest (model
   digest, max_tokens, endpoint, timeout 300 s, prompt hashes).
3. **Below the bar**: the not-met path keeps the conclusion's existing "The
   sub-bar result is reported rather than resolved" exactly as it is. The
   bar-met path must NOT keep it, so the wording set carries one more entry
   (below) that replaces that stale sentence with the bar-met variant, so the
   conclusion never says "sub-bar" after the bar is met. The repair-loop
   section keeps exactly one of the two outcome sentences.

## The bar-met-only entry (applies only when the bar is met)

Conclusion, replaces the existing sentence:
> old: `The sub-bar result is reported rather than resolved;`
> new: `The pre-registered bar of 7 of 9 is met.`

The apply therefore selects the outcome sentence pair from the measured number:
`bar >= 7` -> the not-met stale sentence is replaced; `bar < 7` -> it stays and
nothing is written there.