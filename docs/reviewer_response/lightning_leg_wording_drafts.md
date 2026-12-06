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

> The 16-item scenario-authoring front door's planner of record ran on
> \texttt{nvidia/nemotron-3.5-lightning-30b-a3b} on NVIDIA NIM at temperature
> 0.1 with a 32768-token completion budget.

(the item count is the corpus's real size: 16 items.)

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

### 2.4 The M2b numbers the refresh now derives by itself (2026-12-06)

Five new quantity groups read the leg's own manifests, so the paper's M2b
claims are checked against the shipped cells and never typed
(`docs/refresh_paper_numbers.py`, commit `fcd1f18`):

| Quantity | What it derives | The paper place it pins |
|---|---|---|
| `m2b.counts` | cells per epoch and arm (15/15/15/15), the 30/30 paired split, the 60-cell artifact-rule count, calls and completion tokens | the abstract, `sec:m2b`, the appendix |
| `m2b.detections` | bound-violation detections per verified cell (24/24 per cell) | `sec:m2b`, the table row |
| `m2b.repair` | `repair_success_rate` per epoch and the cells at 1.000 (15) | `sec:m2b`, the table row, the case study |
| `m2b.fallback` | fallback steps per verified cell (24/24 in the detection epoch, 0/24 in the recovery epoch) | the table row |
| `m2b.provenance` | model, temperature, prompt versions, hostile mode, time base, pricing regime, CityLearn version, scenarios, seeds | the reproducibility passage |

The one tex change these literals required is the repair-rate row's precision
(0.5 -> 0.500 beside the 1.000 of the recovery column).

### 2.5 The bundle and release wording for the swapped leg (decided 2026-12-06)

The 383 bundle's `m2b/` is the 381-era legacy leg on the pre-repair 15-minute
basis; the paper's M2b leg is the lightning re-run on the repaired 60-minute
effective basis. The bundle of record therefore becomes **384**:

* `scripts/build_bundle_384.py` builds it: the unchanged legs are hard-linked
  from the 383 bundle (byte-identical, no second copy of the 1.6 GB matrix),
  the 60 CLEAN cells of the new leg go into `m2b/`, the leg's quarantined
  evidence into `m2b_contaminated/`, the M2a screen's 15 deterministic
  `multi_agent` cells (the same repaired basis the new leg runs on) into
  `m2b/reference_basis/`, and `DIGESTS.json` + `BUNDLE_MANIFEST.json` are
  regenerated. Self-tested end to end: 3375 digest entries verified with 0
  mismatches, the structure check green, and the refresh reading the new leg
  out of the built bundle.
* the paper's artifacts paragraph cites the release `paper-artifacts-384` and
  the asset `paper-artifacts-384.zip`, states that its matrix and M2a legs are
  byte-identical to the published 383 bundle's (the 383 release stays
  published), and says that the 381-era M2b leg remains published as
  `paper-artifacts-381-m2b.zip` and is cited as legacy (superseded by the
  lightning re-run).
* the paper's other bundle paths (`paper_artifacts_383/matrix/...`,
  `paper_artifacts_383/m2b/reference_basis/`) move to 384, because the 384
  bundle carries the same cells.

**The Project Manager must stage the 384 asset set** (the bundle zip named
`paper-artifacts-384.zip` with `INDEX.json` and `SHA256SUMS.txt` beside it,
plus the reused 381/382-era assets the paper cites: the gate evidence, the
381-era M2a quarantine, the 381-era M2b leg, the completion record and the RL
policies). The 383 asset set stays published.

### 2.6 The M2b prose entries (placeholders only)

Each entry is a sentence whose numbers are placeholders filled from the
refresh output; none of them is typed.

* **abstract** (hostile-proposer clause): "... and the hostile-proposer study
  shows the verified arm accepting zero out-of-bounds proposals in every kept
  cell against {PER_STEP} per step unverified ({PER_RUN} per 24-step run),
  with the recovery epoch's corrective re-prompt recovering {STEPS} of
  {STEPS} corrupted proposals in all {RECOVERY_CELLS} verified cells (repair
  success {REPAIR_RATE})."
* **contribution (3)**: the same counts in the contribution's own sentence.
* **`sec:m2b` headline result**: the two cost medians, the two overlaps, the
  reference median and the "all 60 cells are CLEAN" sentence.
* **appendix `tab:m2b`**: the caption's reference-basis sentence (the M2a
  screen's 15 cells on the repaired basis), the four cost rows, the unsafe
  acceptance row, the detections row, the repair row, the fallback row, and
  the "What the study shows" paragraph.
* **case study**: the cell's costs (the unverified arm, the verified arm, the
  deterministic reference and the gap) and the repair-success clause.
* **conclusion**: the M2b restatement in the conclusion's own sentence.
* **artifacts**: the 384 release wording in 2.5 above.


## 2.7 Applied while the M2b leg was still running (2026-12-06, commit `19cdf1b`)

Everything below is in the tex now and needs no further decision; the M2b
numbers still move on their own when the leg lands.
* **the bundle paths** (`paper_artifacts_383/...` -> `paper_artifacts_384/...`,
  six occurrences: the three matrix paths, the Scenario-D caption, the re-run
  leg pointer and `m2b/reference_basis/`) and the appendix caption's provenance
  (`paper_artifacts_381/m2b/` -> `paper_artifacts_384/m2b/`).
* **the artifacts paragraph**: the bundle's M2b leg is now "the lightning
  re-run on the repaired basis" with its quarantined attempts under
  `m2b_contaminated/`; the 381-era leg is "the legacy 381-era M2b leg
  (`paper-artifacts-381-m2b.zip`; the superseded pre-repair-basis leg the
  paper's M2b numbers no longer come from)"; the release, asset and companion
  assets are all 384; and the sentence "The bundle's matrix and M2a legs are
  byte-identical to the published 383 bundle's, which stays published".
* **the time-base limitation**: rewritten for the new leg (repaired
  60-minute effective basis), keeping the legacy leg's disclosure (the 0.25 h
  integration factor, the 23/24 applied-action divergence, its
  non-comparability with the repaired basis, and that it stays published as
  the legacy asset and contributes no number).
* **the determinism-evidence claim**: scoped from "every run of a leg" to "every
  run of the three matrix legs", because the M2b leg's cells record the
  documentation commits made while it ran (see 2.8).
* **the abstract's model clause**: "a 60-cell hostile-proposer study on a second
  hosted model" -> "on the same hosted model". The old clause was true of the
  381-era pair (laguna M2b, lightning M2a) and is false now that both legs are
  lightning.
* **the appendix's "What the study shows"**: its opening sentence duplicated
  the main text's headline (the 10-13/step unsafe acceptance, the 30/30
  verified cells, the 24/24 detections and the paired split) and now points at
  `sec:m2b`; every refresh-checked literal it carried survives in the main text
  and in `tab:m2b`. This is the one pure-redundancy cut of this pass.

## 2.8 The M2b leg's commit/dirty provenance (measured, not assumed)

The leg ran from the working tree while the documentation, the tooling and the
paper text were being committed, so its cells do **not** all record the same
commit: the manifests record `dc2355ce`, `bc733346`, `63b8c8a7`, `fcd1f18e`,
`e1eb62d0`, `fe7ea912` (and later ones for the cells still to run), with
`git_dirty=true` on the cells that ran while edits were in flight.

Checked with `git diff --stat dc2355ce~1 fe7ea912 -- src experiments configs`:
**no runtime code changed across that range** — the commits are the paper's
text, the refresh tool, the bundle/release scripts and the reviewer-response
docs. The per-cell prompt hashes, prompt versions, model and endpoint settings
are recorded in every manifest, so the cells are re-runnable from them.

Two consequences, both applied or planned:

1. the determinism-evidence sentence is scoped to the three matrix legs
   (applied, 2.7);
2. the M2b appendix states the commit range and the unchanged runtime paths
   (to be written with the final range, when the leg's last cell lands).

## 3. What the refresh moves by itself (no wording entry needed)

`m2b.cost_rows`, `m2b.unsafe_acceptance`, `m2b.verified_zero`, `m2b.overlaps`,
`m2b.reference_cells`, `m2b.case_study`, `m2b.model_identity`,
`m2b.quarantine`, the eight `m2b.prose_*` groups (every prose repetition of
the leg's numbers: abstract, contribution (3), `sec:m2b`'s headline, the
conclusion, the appendix's cost and provenance paragraphs, the appendix's
per-cell table), and the `m2a.*` family if the M2a leg is ever re-run.

The single command that checks and then applies them is in
`docs/reviewer_response/lightning_leg_replacement_plan.md` ("Refresh wiring"
below); the applier itself is `docs/reviewer_response/apply_m2b_numbers.py`
and its proof is `docs/reviewer_response/check_m2b_numbers_roundtrip.py`.

## 4. Open items for the Partner

1. ~~The P1 "nine-item" drafting slip~~ **fixed** (2026-12-06): the corpus is
   16 items and the draft says 16.
2. ~~Whether the case-study paragraph keeps the M2a model clause once both
   legs run the same model~~ **decided**: the clause is deleted, so the paper
   names one model (applied in commit `bc73334`).
3. ~~Whether the laguna comparator sentence in the code-repair section stays
   as the ONLY laguna mention in the paper~~ **decided**: yes, per PR #111
   (applied; the paper carries exactly one laguna literal).

**The M2b leg's quarantine disclosure is now applied** (2026-12-06): the
appendix's provenance paragraph states the leg's own attempt accounting as a
numbered sentence, derived from the leg's attempt manifest (`m2b.quarantine`),
and the clause it replaced (the M2a screen's 429 story, already told in full
in the limitations section and in the abstract) was dropped as a pure
duplication. If the final leg's attempt mix differs from the live leg's, the
cause phrase changes and the sentence has to be re-decided — the check fails
rather than letting a stale cause survive.

**Still open when the M2b leg lands** (the numbers decide the wording, not the
other way round): whether the M2b leg's quarantine evidence is described in the
appendix caption as a numbered sentence (as it is for the M2a screen) or only
in the bundle's `m2b_contaminated/` directory. The default is the numbered
sentence: the paper's own rule is that a quarantined attempt is shipped as
evidence and contributes no number. The count is not fixed at one — it is
read from the leg's own attempt manifest (`m2b/screen_manifest.jsonl`) at the
end, because every quarantined attempt is re-run and the cells that needed a
second attempt are recorded.

**Resolved on that default** (2026-12-06): the numbered sentence is in the
appendix's provenance paragraph and is derived (`m2b.quarantine`), and the
bundle's `m2b_contaminated/` directory carries the evidence; the artifacts
paragraph already points at it. What is left is only the sentence's cause
phrase, which the leg's own attempt manifest decides (it names the causes
that occurred and the ones that did not), and the per-cell appendix caption's
commit reference (the leg's commit range, written when the last cell lands).

The appendix's per-cell list, reference-cell list and Table-7 audit trail are
**no longer hand-built**: `docs/reviewer_response/regen_m2b_leg_of_record.py`
rebuilds all three (plus the epoch x arm summary) from the bundle of record,
with the 381-era schema, rounding and reporting rule, and keeps the previous
files as `*_legacy_<label>.*`. It refuses to write unless the bundle carries a
complete leg (30 detection + 30 recovery cells) and its 15 reference cells.
Regression-checked against the 383 bundle: both CSVs reproduce the committed
381-era files field-for-field and the rebuilt headline table matches the
381 audit's numbers exactly.