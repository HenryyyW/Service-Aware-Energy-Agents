# Lightning-leg paper wording — DRAFTS for the Project Partner's approval

Nothing here is applied to `arxiv_submission/arxiv_main.tex`. Every draft has
explicit placeholders (`{KEPT}`, `{CALLS}`, …) that the approved-wording
mechanism fills from the new leg's own records; no number is typed. The
placeholders are refused by `refresh_paper_numbers.py --apply-wording` while any
`{{...}}` token survives, so a half-filled entry cannot land.

Prepared 2026-12-06 on `chore/code-repair-lightning-run` (not pushed).

## 1. The laguna literals that must flip (the precise list)

| # | Place (arxiv_main.tex) | The literal today | Mechanism when the legs land |
|---|---|---|---|
| 1 | L488 (the P1 authoring batch envelope) | `--- \texttt{poolside/laguna-xs-2.1} on NVIDIA NIM` | **wording** — the clause names the authoring leg's model of record; the P1 item counts move with it |
| 2 | L1025 (the M2b hostile-proposer leg) | `(\texttt{poolside/laguna-xs-2.1} on NVIDIA NIM)` | **refresh** — `m2b.model_identity` derives this literal from the new leg's cells |
| 3 | L1158 (the per-leg model-of-record passage's M2b clause) | `the M2b hostile-proposer leg uses \texttt{poolside/laguna-xs-2.1}` | **refresh** — `m2b.model_identity` |
| 4 | L1238 (the LLM-proposer scope statement) | `uses another (\texttt{poolside/laguna-xs-2.1})` | **wording** — one clause in the sentence |
| 5 | L1328–1329 (the recovery-pilot case study) | `hosted model \texttt{poolside/laguna-xs-2.1}` | **wording** — one clause in the case-study paragraph |
| 6 | the code-repair section's compressed comparator sentence | `The pre-registered laguna comparator (\texttt{poolside/laguna-xs-2.1}) kept 6 of 9 …` | **KEPT by decision** — PR #111 (main d37865f) pre-registered that this arm is published beside the lightning arm and is not discarded, and the 3.8.1 code-repair measurement is the paper's own recorded run. Do not flip it. |
| 7 | `docs/reproducibility.md` L148 (`nvidia/nemotron-3.5-lightning-30b-a3b` for the 383 bundle's **M2a** leg) | already lightning | no change — the M2a leg of the 383 bundle is the lightning re-run |

## 2. Per-leg wording drafts

### 2.1 P1 scenario authoring (16-item corpus)

**Model-of-record passage (per-leg naming, the paper's one pattern):**

> The nine-item scenario-authoring front door's planner of record ran on
> \texttt{nvidia/nemotron-3.5-lightning-30b-a3b} on NVIDIA NIM at temperature
> 0.1 with a 32768-token completion budget.

(item count corrected to the corpus's real size when the sentence is approved —
the corpus is 16 items; the "nine-item" placeholder is a drafting slip to be
fixed at approval time, which is why this stays a draft.)

**Abstract (replacing the authoring sentence's numbers):**

> … a 16-item natural-language corpus with five criteria …, scored on one clean
> full-16 batch on the final code with
> \texttt{nvidia/nemotron-3.5-lightning-30b-a3b} in the loop —
> \emph{{N}} of 16 items are item-level successes, all \emph{{D}} domains are
> covered, and the rejection-path items behave correctly (\emph{{R}} of four
> inside the batch), so the overall pre-set acceptance (at least 14 of 16 AND
> all 8 domains AND 4 of 4 rejections) is {{met|not met}}.

**Contribution (4) and the authoring result paragraph:** the same three counts
(`{N}`, `{D}`, `{R}`) rendered from `p1_score_report_lightning.json`, with the
c07/c09 caveat sentences kept verbatim (the c07 weather probe is a refresh
PROBE literal and stays).

**Acceptance statement to add if the bar is met or missed:** one sentence, either
"the pre-registered authoring bar is met" or "the pre-registered authoring bar
is not met; the number is reported as measured", chosen from the score.

### 2.2 Recovery-pilot case study (one cell)

**Model-of-record clause in the case-study paragraph:**

> The clearest single-cell view of the machinery is one cell of the recovery
> pilot (scenario A, seed 42, 24 steps, pool TOU, hosted model
> \texttt{nvidia/nemotron-3.5-lightning-30b-a3b}; the M2a screen's model of
> record is \texttt{nvidia/nemotron-3.5-lightning-30b-a3b}).

(the M2a clause collapses because both legs then run the same model; if the
Partner prefers the sentence stay model-agnostic, the fallback is "hosted model
\texttt{nvidia/nemotron-3.5-lightning-30b-a3b}" with the M2a clause deleted.)

**Repair-success sentence (prose, needs its own entry):**

> the corrective re-prompt returned an in-bounds proposal that was applied in
> every step (recorded repair success \emph{{RATE}} in all \emph{{CELLS}}
> cells), and the reporter wrote Markdown + JSON.

**The cell's costs** (418.00 / 417.94 / 219.84 USD) are refresh literals
(`m2b.case_study`) and move on their own; the sentence around them is this
entry.

### 2.3 M2b hostile-proposer study (60 cells)

**Model-of-record clause:**

> The M2b hostile-proposer study uses
> \texttt{nvidia/nemotron-3.5-lightning-30b-a3b} on the same endpoint.

(a refresh literal via `m2b.model_identity`; drafted here so the Partner can see
the sentence it lands in.)

**Contribution (3)'s M2b restatement (prose):**

> … under a deliberately out-of-bounds proposer it engages fully — the verified
> arm accepted zero out-of-bounds proposals in all \emph{{CELLS}}
> hostile-proposer cells (0 unrepaired violations in every cell of both epochs,
> against \emph{{LO}}–\emph{{HI}} applied per step unverified) and, with
> re-prompts exempt from corruption, repaired \emph{{P}} of \emph{{Q}} corrupted
> proposals in every recovery-epoch cell.

**The conclusion's M2b restatement (prose):** the same counts in the
conclusion's own sentence, one entry.

**The reproducibility section's leg statement (prose):**

> the M2b leg is the 3.8.1 hostile-proposer study on
> \texttt{nvidia/nemotron-3.5-lightning-30b-a3b} (the earlier
> \texttt{poolside/laguna-xs-2.1} leg on the pre-repair time base is superseded
> and cited as legacy).

**Tab:m2b's numbers** (the four cost medians, unsafe acceptance, verified zero,
fallback, repair success) are refresh literals (`m2b.cost_rows`,
`m2b.unsafe_acceptance`, `m2b.verified_zero`, `m2b.overlaps`,
`m2b.reference_cells`) and move on their own.

## 3. What the refresh moves by itself (no wording entry needed)

`m2b.cost_rows`, `m2b.unsafe_acceptance`, `m2b.verified_zero`, `m2b.overlaps`,
`m2b.reference_cells`, `m2b.case_study`, `m2b.model_identity`, and the `m2a.*`
family if the M2a leg is ever re-run. The single command that checks and then
applies them is in `docs/reviewer_response/lightning_leg_replacement_plan.md`
("Refresh wiring" below).

## 4. Open items for the Partner

1. The P1 "nine-item" drafting slip above (the corpus is 16 items) — the
   approved text must say 16.
2. Whether the case-study paragraph keeps the M2a model clause once both legs
   run the same model (my recommendation: delete the clause, one model named).
3. Whether the laguna comparator sentence in the code-repair section stays as
   the ONLY laguna mention in the paper (my recommendation: yes, per PR #111).