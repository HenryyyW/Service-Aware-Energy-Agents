# Claim-free prose cuts for the 26-page budget — REVISED (v2, one cut rejected)

Prepared 2026-12-05 on branch `chore/code-repair-lightning-run` (branch tex
unchanged). Purpose: the accepted PDF is exactly 26 pages and the CI window is
`--min-pages 20 --max-pages 26`, so the branch's A2 wording (net +668 characters
against main) overflows by about a quarter of a page.

**v1 had one defect, found by the Project Partner's local build and reverted: the
"comfort-paragraph-pointer" cut removed the literal `$0.0$ in every run of this
study`, which the refresh checks as the `comfort.zero` quantity, and the scope
phrase `in every run of this study` with it. The refresh therefore reported
`quantities=109 ok=106 mismatched=1 (comfort.zero)`.** That cut is **REJECTED**
below and is not in v2.

## v2: 11 cuts, 770 characters

Every remaining cut is a restatement, a hedge or a framing sentence: no claim,
number, scope statement, caveat, denominator, table, figure, citation or other
leg's model literal is removed, and where a statement is removed from one place
it survives verbatim elsewhere (per cut). The original comfort paragraph is
restored verbatim.

| # | Line | Before | After | Chars | What survives |
|---|---|---|---|---|---|
| 1 | L192 | `We measure the chain and state our position on each step.` | (removed) | 58 | the three per-step statements that follow are the position |
| 2 | L1334 | `, which is the honest reading of the recovery pilot at cell granularity` | (removed) | 71 | the preceding sentence states the safety/KPI reading |
| 3 | L238-241 | `None of the four contributions is a ``verified code agent'' in the general sense: the repair capability is scoped to one seeded defect set, the verification layer checks dispatched actions at the proposal layer, and the authoring result is a 16-item configuration acceptance.` | (removed) | 275 | each of the three scope statements is stated in its own contribution paragraph (L213-217, L234-236) |
| 4 | L216-217 | `, and the measured repair capability does not extend to autonomous strategy improvement.` | `.` | 87 | the identical clause survives in the repair-loop A2 sentence (L200: "and not autonomous strategy improvement") |
| 5 | L301 | ` on NVIDIA NIM (\texttt{https://integrate.api.nvidia.com/v1}; temperature 0,` | ` on NVIDIA NIM (temperature 0,` | 46 | the endpoint URL stays in the per-leg model-of-record passage (L1147) |
| 6 | L926-927 | ` on NVIDIA NIM), with provenance in Section~\ref{sec:repro}).` | ` on NVIDIA NIM).` | 45 | the section's provenance pointer stays at L307 |
| 7 | L1325-1326 | `, and the reporter wrote Markdown + JSON.` | `.` | 40 | the Reporter role is defined in the loop enumerate (L285) |
| 8 | L1293 | ` and is kept here as the reason the transport exists.` | `.` | 52 | the preceding clause still states the episode is the same provider behaviour without any transport |
| 9 | L224 | ` Our answer is an instrument and a measurement:` | (removed, sentence re-started) | 47 | framing only; the corpus and criteria follow unchanged |
| 10 | L115 | ` at a reported cost of recovery.` | `.` | 31 | the recovery cost is reported in Table `tab:m2b` and L1348 |
| 11 | L207 | `, reported as such:` | `:` | 18 | a hedge; the null and its numbers follow |

Total: **770 characters**; the v2 candidate measures **-92 characters against
main**, i.e. shorter than main.

## REJECTED (v1 cut 5 — do not re-add)

`comfort-paragraph-pointer` replaced `\textbf{Comfort is unmeasurable here.} ...`
with a pointer version. It removed the refresh-checked literal `$0.0$ in every
run of this study` (the `comfort.zero` quantity) and the scope phrase `in every
run of this study`; the refresh then reported 1 mismatch. **Rejected because a
cut that removes a gate-checked literal is not claim-free — it trades a checked
statement for page space.** The paragraph is restored verbatim in v2.

## Verification of v2

* Reproduced independently and confirmed **byte-identical** to the Project
  Partner's verified v2 at
  `/home/user/OpenBot/Shared/p2_code_repair_2026-12-05/candidate_26page_v2/arxiv_main.tex`
  (reproduced copy + its diff in `candidate_26page_v2_reproduced/`).
* Partner's local build of that tex: **26 pages** (window [20, 26]), **0 undefined
  references**, **5 overfull hboxes wider than 20 pt** (budget 5),
  `scripts/check_figure_build`/paper-build check PASSES, figure-annotation gate
  OK (10 figure PDFs scanned), refresh 109 quantities / 107 reproduced /
  0 mismatched / both external OK.
* Local check on the reproduced copy: all five `external.code_repair` literals
  present, the `comfort.zero` literal restored, braces balanced, 40/40
  `\begin`/`\end`, model literals unchanged (lightning x6, laguna x6), A2
  numbers unchanged (6 of 9 x3, 37 backend calls, coverage 2 of 9, 9 of 9).

## Ceiling warning (measured, not estimated)

v2 sits **exactly** at both CI ceilings: 26/26 pages and 5/5 overfull boxes.
The new **24.7 pt** overfull box is created by the M2a screen model-description
paragraph after the endpoint-URL cut (#5). After the post-lightning wording
swap, rebuild and re-measure pages and overfull: if a **sixth** >20 pt box
appears, report it — do not widen the page window or the overfull budget
(project-level decisions). The candidate v2 tex is in
`/home/user/OpenBot/Shared/p2_code_repair_2026-12-05/candidate_26page_v2/`.

## Borderline (NOT cut — the Project Partner's call)

1. **L187-188** `Injection itself is standard practice in power-systems and building-simulation benchmarks and` -> `Injection` (108). Borderline: "standard practice" is a claim about prior work.
2. **L1319-1321** the case-study walkthrough's `the coder emits a JSON dispatch proposal; the executor applies it; ` (72). Borderline: the walkthrough's value is that a reader follows one cell step by step.
3. **L1348-1350** `an explicit EV service trade-off that we report rather than resolve` (69). Borderline: it is the paper's honesty stance about a real trade-off.
4. **L1244-1245** `as well as a safety null` (32). Borderline: it labels the M2a result, even though the label appears elsewhere.
5. **Abstract L132-134** `a component result we report at its measured level rather than as a platform claim` (82). Borderline: "not a platform claim" is a scope caveat.
---

## Miss-mode sentence: per-mode counts, derived (2026-12-05)

The approved miss-mode clause renders **per-mode counts** from the per-cell
records, never typed: for the lightning arm it reads "The three misses are
content failures, not parse failures: two moved it the wrong way and one moved
it too little." (task_6 and task_7 wrong direction, task_2 insufficient
magnitude). The renderer (`refresh_paper_numbers.py:render_miss_mode_sentence`)
fails loudly with a `RENDER-FAILED` literal that no tex can contain when the
per-cell modes do not decompose into the recorded taxonomy, so a future run can
never silently render fewer modes than misses. The template, the counts and the
loud failure are the Project Partner's 2026-12-05 requirement.

## What the branch carries: v8 (verified against the tex, 2026-12-06)

The branch (`chore/code-repair-lightning-run`, head `67b6ce9`, PR #112) carries
**v8**: the single-arm lightning text with the two laguna disclosures
compressed, the conclusion's stale count fixed, the four whole-paper redundancy
cuts applied, and the window at 26. It is the 26-page set. Verified against the
tex on the branch (each item re-checked by string match, not from the cut list):

**Applied (13 cuts + 2 compressions + 1 count fix):** the three first-round
compression cuts (`repair_loop_agent_list` - the five agents are enumerated with
their roles in the conclusion's loop description; `detection_restatement` -
"detection is configuration-oracle only" already says no controller observes the
failures; `commissioned` - a descriptor); nine of the eleven candidate cuts
(`framing-summary-chain`, `meta-hedge-case-study`, `repair-scope-duplicate`,
`provenance-pointer-duplicate`, `transport-reason-tail`, `framing-answer`,
`hedge-reported-cost`, `hedge-reported-as-such`); the four whole-paper
redundancy cuts of the 26-page set (`m2a-settings-duplicate`,
`m2a-screen-composition-duplicate`, `m2b-definitions-pointer`,
`m2b-clamp-restatement`, all restated verbatim in Section `sec:m2a`, the
limitations' contamination item, the M2b table's own caption, and contribution
(3)/the conclusion respectively); the two laguna compressions of
1) below (51 and 107 characters); and the conclusion count fix ("five of nine"
-> "six of nine", a number correction, not a cut).

**NOT applied by choice (1):** `endpoint-url-duplicate`. Two reasons: it is the
cut that created the 24.7 pt overfull box (keeping the URL removes it, and the
branch now measures 4 overfull of a budget of 5 instead of 5 of 5), and the
endpoint URL is also named in the reproducibility section, so nothing is lost by
keeping it in the M2a screen paragraph.

**RESTORED verbatim (2):** (i) the umbrella scope disclaimer "None of the four
contributions is a 'verified code agent' in the general sense: the repair
capability is scoped to one seeded defect set, the verification layer checks
dispatched actions at the proposal layer, and the authoring result is a 16-item
configuration acceptance." - it is the paper's ONLY umbrella scope disclaimer,
and removing it is not claim-free; (ii) "and the reporter wrote Markdown + JSON"
in the recovery-pilot walkthrough - the paper's only statement of the reporter's
output format.

**Rejected earlier and not in the applied set:** the comfort-paragraph cut (it
removed the refresh-checked `$0.0$ in every run of this study` literal), and the
swap's laguna-beside and outcome sentences as "restatements" (both are
refresh-checked literals).

**Measurements of the applied set (the Project Partner's build on the final
head, TinyTeX 2026.11, four pdflatex passes, then `scripts/check_paper_build.py`
--min-pages 20 --max-pages 26 --max-overfull 5 --overfull-pt 20):**
**26 pages** (window [20, 26]), 0 undefined references, **5 overfull hboxes wider
than 20 pt of a budget of 5** (165.63, 158.24, 79.71, 73.14, 50.26 pt), figure
annotations OK, refresh 109 quantities / 107 reproduced / 0 mismatched / both
external quantities OK with **8 code-repair literals** found and 0 missing.

**One tidy applied on top (the Project Partner, 2026-12-06):** the M2a paragraph
carried the pointer "Section~\ref{sec:m2a} carries the screen's composition, its
quarantine rule and the rate-limit transport that ran it (up to 5 attempts per
cell, 6 cells in flight)" and then, 3 lines later, the sentence "the leg is
described in Section~\ref{sec:m2a}." - a restatement of the pointer it follows.
That trailing sentence was removed (about 45 characters; no claim, number or
cross-reference lost, the pointer it duplicated stays). Before: "... (910 of
them needed at least one retry); the leg is described in
Section~\ref{sec:m2a}." After: "... (910 of them needed at least one retry)."

## Candidate inventory (v5d rejected by the user's decision on 2026-12-06)

| Candidate | Contents | vs main | Pages | Overfull >20pt | Status |
|---|---|---|---|---|---|
| **v8** | what the branch holds: the single-arm swaps and compressions, the fixed conclusion count and the four whole-paper redundancy cuts, window 26 | −440 chars vs main | **26** | 5 of 5 (165.63, 158.24, 79.71, 73.14, 50.26) | **the applied set (head 67b6ce9, CI-green on PR #112)** |
| v6f | swap + the applied claim-free set + window 27 (superseded) | +881 chars | 27 | 4 of 5 | the 27-page variant, **rejected by the user** |
| v6_strict | swap + the 11 candidate cuts, before the restorations and the URL decision | +520 chars | 27 | 5 of 5 | superseded |
| v5d | 26 pages reached by cutting the four borderline phrases | +206 chars | 26 | 4 of 5 | **rejected on 2026-12-06** (the user keeps the four borderline phrases) |
| v5c / v5 / v5b / v3 / v4 | earlier 26- and 27-page attempts | — | 26-27 | — | superseded; v5/v5b rejected (they cut refresh-checked literals) |

v8's build (CI toolchain, four passes, `check_paper_build.py --min-pages 20
--max-pages 26 --max-overfull 5 --overfull-pt 20`): **26 pages, 0 undefined
references, 5 overfull of a budget of 5**, refresh 109 quantities / 107
reproduced / 0 mismatched / both external OK with 8 literals found,
`scripts/check_figure_annotations.py` OK, 48 tests pass, black and ruff clean on
the CI scope. The overfull budget is used at exactly 5 of 5, so any further text
addition needs another pass.

## DATED DECISION — the page window stays at 26 (2026-12-06, superseding the 27-page line of 2026-12-05)

Decision of record, taken by the user through the Project Partner on 2026-12-06:
**the CI paper-build window's upper bound stays at 26 pages and the overfull
budget stays at `--max-overfull 5 --overfull-pt 20`.**

* The 27-page variant is **rejected**: the user chose to keep the four
  borderline phrases (which v5d/others removed) and to find claim-free
  redundancy instead, and the paper is single-arm, so the page budget has to be
  met by removing repeated text rather than disclosures.
* Reverted to 26: `.github/workflows/ci.yml` `--max-pages 27` →
  `--max-pages 26`; `arxiv_submission/README.md`'s "compiled output", its
  "Output: … pages" line, its `check_paper_build.py` invocation and its
  "accepted window" text restate 26. No other file in the repository states the
  window.
* The user's basis, recorded for the file: the band is a self-imposed regression
  guard, and the claim set is published at 26 pages by redundancy removal, not by
  cutting disclosures and not by widening the band.
* v5d (26 pages via four borderline cuts) is **rejected by the user's decision on
  2026-12-06** and is kept in the inventory only as the rejected alternative.
* The overfull budget is unchanged in both directions of this decision.

## The 26-page set: compressions + whole-paper redundancy (v8)

Delivered 2026-12-06. Two mechanisms, both refresh-checked, no protected item
touched:

**A. Two laguna disclosures compressed through the approved-wording mechanism**
(the paper is single-arm; the laguna arm stays as ONE compressed
pre-registered-comparator disclosure in the main text, because PR #111 on main
d37865f pre-registered that it is published beside the lightning arm and not
discarded; its full per-cell record stays in the artifacts and in
`docs/reviewer_response/code_repair_results_2026-12-05.md`):

| # | Where | Before | After | Saving |
|---|---|---|---|---|
| 1 | repair-loop section | "The earlier arm on \texttt{poolside/laguna-xs-2.1} kept 6 of 9 measured repairs (37 backend calls, zero backend errors) under the same nine defects, the same driver criteria and the same envelope." (196 ch) | "The pre-registered laguna comparator (\texttt{poolside/laguna-xs-2.1}) kept 6 of 9 measured repairs on the same nine defects and driver criteria." (145 ch) | **51** |
| 2 | per-leg model-of-record passage | "…; the laguna arm on \texttt{poolside/laguna-xs-2.1} kept 6 of 9 measured repairs (37 backend calls, zero backend errors) under the same defects, criteria and envelope, and the arm choice was fixed before either arm ran, so the two arms are published side by side and never pooled." (565 ch for the sentence) | "…; the laguna arm on \texttt{poolside/laguna-xs-2.1} kept 6 of 9 on the same defects and criteria and stays published beside it unpooled, the arm choice fixed before the run." (458 ch) | **107** |

A third refresh-mechanism edit in the same pass is a **number correction, not a
cut**: the conclusion's closing code-repair sentence still carried the recorded
run's "five of nine seeded defects repaired" while the arm of record measures
six. The refresh now checks that clause too (it is the 8th literal of
`external.code_repair`), and the mechanism rewrote it to "six of nine";
character saving 1.

**B. Four whole-paper redundancy cuts (each restated verbatim elsewhere):**

| Cut | Section | What survives it | Saving |
|---|---|---|---|
| `m2a-settings-duplicate` | the real-LLM screen sentence in the repair-loop section | temperature 0, the 420 s timeout, the 32768-token budget and both prompt ids are stated in Section `sec:m2a` (L913-915) | 144 |
| `m2a-screen-composition-duplicate` | the same paragraph | the screen's composition, the quarantine rule, the re-run rule and the whole rate-limit transport are stated in Section `sec:m2a` (L917-923) and in the limitations' contamination item; the pointer keeps the two unique details (up to 5 attempts per cell, 6 cells in flight) | 767 |
| `m2b-definitions-pointer` | the M2b appendix opening | the table's own caption states "Definitions and denominators, stated once: …", so the navigation sentence added nothing; the appendix's CONTAMINATED-rows note is untouched | 174 |
| `m2b-clamp-restatement` | the M2b study section | "the simulation adapter clamps every action in both arms, so these are not simulator-level physical-safety results" is carried by contribution (3) and by the conclusion | 101 |

**Total: 1,345 characters** (51 + 107 + 1 + 1,186), plus the Project Partner's
duplicated-pointer tidy (about 45 characters) applied on top of the M2a paragraph
after the cuts landed (recorded under "What the branch carries: v8" above).

**Considered and NOT cut:** the synthetic-traces limitation item (its fuller
mechanism statement survives in the scenario section, but it is a caveat entry
and the saving was 37 characters against the layout risk), the abstract's
restatement of contribution (3)'s numbers (the abstract is the summary of record
for reviewers), and the conclusion's M2b restatement (the conclusion is the
paper's summary of record). Both remain available if the budget ever needs more.

## The M2b-swap pass: one pure-redundancy cut (2026-12-06, commit `19cdf1b`)

The M2b swap adds prose (the bundle's lightning leg, its quarantined evidence,
the legacy leg's status, the rewritten time-base limitation), so the pass
needed a compensating cut. Only one was taken, and it is a duplication between
the main text and the appendix:

| Cut | Section | What survives it | Saving |
|---|---|---|---|
| `m2b-appendix-headline-duplicate` | the appendix's "What the study shows" | the main text's `sec:m2b` headline states the same directional split verbatim (the 10--13/step unsafe acceptance, the 30/30 verified cells, the 24/24 bound-violation detections, the paired split and the "no significance test is needed or reported" clause); `tab:m2b` keeps the per-cell numbers | ~600 characters, about 5 lines |

The appendix paragraph now opens "The directional split and its denominators
are stated in Section~\ref{sec:m2b}." and keeps what it alone carries: the
repair-success literal in its un-spaced form (`recorded
\texttt{repair\_success\_rate} = 1.000 in all 15 cells`), the 360/360
detection-epoch replacement count and the "detection-plus-replacement, not
recovery" label.

Checked against the refresh after the cut: **118 quantities, 116 reproduced, 0
mismatched, 2 external** — every literal the cut removed still resolves
elsewhere (`m2b.counts`, `m2b.detections`, `m2b.repair`, `m2b.fallback`).

Build after the cut and the bundle-path edits: **26 pages** (window [20, 26]),
0 undefined references, **5 overfull hboxes wider than 20 pt of a budget of 5**
(165.63, 158.24, 79.71, 73.14, 50.26 pt). The overfull budget is still used at
exactly 5 of 5, so the M2b numbers landing may need a second redundancy cut.

## The M2b numbers are now mechanically movable (2026-12-06)

The M2b leg of record will change (the lightning re-run), and with it every
number the paper states about the M2b study. Two gaps in the gate were closed
before the leg landed, so no stale number can reach the paper:

1. **Coverage.** The refresh tool checked the M2b numbers only where they
   appeared in `tab:m2b` and in the case-study paragraph. The same numbers are
   also stated in the abstract, in contribution (3), in `sec:m2b`'s headline,
   in the conclusion and in three appendix paragraphs — and none of those
   repetitions was checked. Eight new quantity groups
   (`m2b.prose_abstract`, `m2b.prose_contribution`, `m2b.prose_headline`,
   `m2b.prose_appendix_costs`, `m2b.prose_conclusion`,
   `m2b.prose_appendix_study`, `m2b.prose_appendix_provenance`,
   `m2b.prose_appendix_cells`) now derive and check every one of them, each
   with its own scope regex (number-agnostic, so the scope survives the very
   change it guards). The count moved from **118 quantities / 116 reproduced**
   to **126 quantities / 124 reproduced / 0 mismatched / 2 external**.
2. **A mechanical applier.** `docs/reviewer_response/apply_m2b_numbers.py`
   takes the derived literals, builds a *shape* from each (every number
   replaced by a slot), finds that shape inside the quantity's scope and
   writes the derived numbers into it. The paper's wording, its line breaks
   and its surrounding sentences are untouched; only the digits move. It is a
   dry run by default and refuses (rather than guesses) when a shape matches
   nothing or the matched text carries a different number of digits.

   `docs/reviewer_response/check_m2b_numbers_roundtrip.py` is the proof that
   the path is complete: it corrupts **every** number of every `m2b.*` literal
   in the tex, runs the applier against the bundle and requires the restored
   file to be byte-identical to the original. Current result: **55 corrupted
   numbers restored byte-identically** from `paper_artifacts_383`.

Three defects were found by that round trip and fixed:

* the shape builder swallowed the first dash of a LaTeX en-dash (`10--13`),
  so no prose literal with a dash could ever match;
* the scope's character offsets went stale after the first replacement changed
  the text's length — the scope is now recomputed for every literal;
* the appendix caption's two "overlap by … USD" figures had identical shapes,
  so one overwrote the other; each now carries the pair it compares
  ("detection-epoch verified vs the reference" / "recovery-epoch verified vs
  unverified").

One tex change came out of it: the appendix's per-cell table wrote the
detection epoch's repair rate as `0.5` while the shipped CSV writes `0.5000`;
the tex now matches the CSV. No page, reference or overfull-box change
(26 pages, 0 undefined references, 5 overfull hboxes).

## The M2b quarantine disclosure (2026-12-06)

The M2b leg of record quarantines an attempt and re-runs it, so the
appendix's sentence "the final M2b run experienced none" became false. It is
replaced by a disclosure whose numbers are derived, not typed:

> the final M2b run quarantined 1 attempt(s) (backend errors; no rate-limit
> refusals or parse failures), each re-run and published clean
> (Section~\ref{sec:limitations}).

The new quantity `m2b.quarantine` reads the leg's attempt manifest
(`m2b/screen_manifest.jsonl` in the bundle; the live leg's
`m2b_serial_manifest.jsonl` under the leg-root overlay) and derives the
attempt count, the quarantined count, the cells that needed more than one
attempt, the cells that never produced a clean attempt and the causes. The
cause phrase names what happened *and* what did not (a rate-limit refusal or
a parse failure would change the sentence, and the check would then fail
rather than let a stale cause survive).

The rewrite also removed one duplicated clause: the same paragraph repeated
the M2a screen's 429 story ("the NIM free tier's 429s contaminated an earlier
screen generation and those cells were quarantined and re-run"), which the
limitations section already states in full (the 208-attempt accounting, the
22 rate-limit and 6 parse-failure causes, the transport) and which the
abstract repeats as well. The paragraph keeps its framing sentence and now
states the M2b leg's own accounting.

Page-neutral: the build is still **26 pages**, 0 undefined references, 5
overfull hboxes of a budget of 5.

## The M2b commit provenance, and three pure-redundancy cuts that paid for it
(2026-12-06)

The M2b leg ran while this paper's text and its tooling were being committed,
so its cells do not all record the same commit. The appendix now says so, and
the sentence's numbers are derived (`m2b.commit_provenance`: the distinct
commits and the dirty-cell count, read from the cells' own manifests in the
leg's attempt order).

The sentence also claims that the commits touch no runtime path. That claim
is checked, not asserted: `docs/reviewer_response/check_m2b_commit_range.py`
reads the commit range from the bundle's manifests and asks git. **The first
version of the sentence was false and the checker caught it**: the range does
touch `experiments/run_screen_leg.py` (the lint commit `6e0a939` reformatted
it). The checker now compares the file's *parsed* code across the range: the
AST is identical, so the change is formatting only. The paper says exactly
that --- "no library code (`src/`) and no configuration (`configs/`) changed
across that range --- the only runtime-path change is the screen runner's
formatting, which leaves its parsed code unchanged".

Paying for the new prose took three pure-redundancy cuts, all in the
appendix's M2b paragraphs, and all of them restatements of text that survives
elsewhere:

| Cut | Section | What survives it | Saving |
|---|---|---|---|
| `m2b-appendix-repair-duplicate` | the appendix's "What the study shows" | the main text's `sec:m2b` states the recovery epoch's repair verbatim ("the corrective re-prompt returns an in-bounds proposal in every step of every cell ... so the loop demonstrably repairs rather than only rejects"); the appendix keeps the detection epoch's 360/360 replacement count and the "detection-plus-replacement, not recovery" label | ~210 characters |
| `m2b-appendix-detection-duplicate` | the same paragraph | the main text explains the detection epoch ("no proposal is repaired by construction ... every step ends on the deterministic replacement"); the appendix keeps the epoch total and the label | ~45 characters |
| `m2b-appendix-cost-duplicate` | the appendix's "The cost of recovery" | the four cost medians and the two overlap widths are in the main text's `sec:m2b` headline and in `tab:m2b`'s own rows and caption; the appendix keeps the interpretation (the verified arm tracks the unverified arm, the detection epoch runs on the cheap deterministic replacement, the cost of recovery is the finding a longer-horizon confirmation should test) and points at the table | ~230 characters |

Consequence for the gate: the refresh no longer checks the appendix's cost
numbers (the quantity `m2b.prose_appendix_costs` is gone) and no longer
checks the appendix's repair-success literal (`m2b.repair` keeps the main
text's and the table row's forms). Every number those two paragraphs used to
carry is still checked where it now lives.

Build after the cuts and the new disclosure: **26 pages** (window [20, 26]),
0 undefined references, **5 overfull hboxes wider than 20 pt of a budget of
5**. Refresh: **127 quantities, 125 reproduced, 0 mismatched, 2 external**;
the round trip restores 49 corrupted numbers byte-identically.

## A stale manifest claim in the `tab:m2b` caption (2026-12-06)

The caption said: "the append-only runner manifest additionally shows **two
stale CONTAMINATED rows** for detection-epoch verified cells from before the
detection-epoch fail-safe rule landed". That describes the **381-era** leg's
manifest. The 384 bundle ships the new leg's attempt manifest, whose only
quarantined attempt is a current one (a hosted backend error), and the
appendix's provenance paragraph now states that attempt explicitly.

The caption therefore reads:

> Every published cell of both pilots carries zero backend errors and zero
> parse failures; the cell-level artifact count is CLEAN 60 / CONTAMINATED 0,
> and the leg's quarantined attempts are shipped as evidence and accounted for
> below.

The artifact count is now a derived literal (`m2b.counts`), and the
main text's "the recorded 0.5 ``repair success'' field" (the detection epoch's
replacement rate) is checked too (`m2b.prose_headline`) --- it was the last
number in `sec:m2b` that no quantity covered.

Build: **26 pages**, 0 undefined references, 5 overfull hboxes. Refresh: 128
quantities, 0 mismatched; the round trip restores 53 corrupted numbers
byte-identically.

## The M2b model sentence is now checked against the leg, tightly (2026-12-07)

The paper's central claim is that it names **one** hosted model and that the
M2b hostile-proposer leg ran on it. The gate checked the model's name, but
with a wide scope: `line_re="The M2b screen|hostile-proposer|hostile proposer"`
and the default 18-line window. The model's name appears in the abstract, the
screen section, the limitations and the appendix, so that scope let any of
those satisfy the check --- the check would have passed **even if the M2b
sentence named the wrong model**. The wide scope also hid a real mismatch:
against the legacy 383 bundle the check "passed" by finding the laguna
comparator literal in the abstract, not because the M2b sentence was right.

The check is now scoped to the one sentence that names the M2b leg's model
(`hostile-proposer leg uses`, window 1) and to the section's second sentence
("The M2b leg is a separate leg on the same hosted model as the M2a screen:
<model>"), a new quantity `m2b.model_identity_section`. Two properties are
now proven rather than asserted, by
`tests/test_paper_m2b_model_scope.py` (5 tests):

* a wrong model in the M2b sentence is **caught**;
* a wrong model in a *different* sentence (the M2a one) does **not** leak
  into the check.

Against the **legacy** 383 bundle the two quantities are now SKIP with a
note, not silently green: that bundle's M2b leg is the superseded
pre-repair-basis leg (its manifests carry no `effective_timestep_minutes`),
and the model sentence describes the leg of record. Checked against the
live-leg overlay the quantities are REGEN and the literal is found exactly at
the M2b sentence (L1108) and at the section sentence (L976).

Gate after the change: **26 pages**, 0 undefined references, 5 overfull
hboxes; refresh **128 quantities, 126 reproduced, 0 mismatched, 2 external**
(383 alone) and **110 / 108 / 0 / 2** (383 with the live-leg overlay); the
round trip restores 53 corrupted numbers byte-identically (the model literal
is skipped against the legacy bundle and is covered against the 384 bundle).

The same rule now covers the appendix's commit sentence: the legacy bundle's
M2b leg is the superseded pre-repair-basis leg, so `m2b.commit_provenance` is
SKIP with a note there instead of "SKIP: the M2b cells record no git_commit"
(which was the wrong reason --- the cells do record a commit; the bundle
ships no attempt manifest to order them by). When no attempt manifest is
shipped at all, the quantity now falls back to the cells' own order rather
than giving up.

## The applier sees through the paper's `\allowbreak` (2026-12-07)

The applier's dry run against the live leg reported **"needs a manual edit"**
for the two model-identity quantities --- for a literal that was already
correct. The cause: the paper breaks its long literals with LaTeX's
`\allowbreak` hint (which typesets as nothing), the refresh check's `norm()`
strips it, and the applier matched its shape against the **raw** text. The
model literal in the tex is `\texttt{nvidia/nemotron-3.5-\allowbreak
lightning-30b-a3b}`; the literal the applier was looking for was the
unbroken form.

The applier now matches the shape against the normalized text and rewrites
the **original** text, so the hint and the line breaks survive. The refresh
module gained `norm_map()` (the normalized text plus, for each character,
the index it came from), and `norm()` is now that function's first half, so
the two cannot drift apart.

Gate after the change: the applier's dry run reports **0 "need a manual
edit"** against both the legacy bundle (23 quantity groups, 53 literals
already present) and the live-leg overlay; the round trip still restores 53
corrupted numbers byte-identically; the refresh is unchanged at **128
quantities, 126 reproduced, 0 mismatched, 2 external** (383 alone) and
**110 / 108 / 0 / 2** (live-leg overlay). `tests/test_paper_m2b_applier.py`
(5 tests) pins the behaviour.

## The word "disjoint" is derived from the overlap (2026-12-07)

The paper calls the detection epoch's verified and unverified cost intervals
**disjoint** in two places: the main text's headline ("against unverified
417.28 [331.33, 418.71] (disjoint intervals)") and the appendix caption's
cost sentence ("detection-epoch verified vs unverified intervals are
disjoint (overlap 0.00 USD)"). The overlap *number* was checked; the *word*
was not, and a word cannot be moved by the applier --- it can only be false.

The wording is now derived from the overlap width
(`intervals_wording()` in the refresh tool, with the two quantities
`m2b.intervals_wording` and `m2b.intervals_wording_main`): a zero width
means the intervals may be called disjoint, and any positive width means the
paper has to say by how much they overlap
("...intervals overlap by 12.34 USD"). If the new leg's detection-epoch
intervals are no longer disjoint, the refresh reports the mismatch and the
wording is re-decided by hand --- the gate fails loudly instead of letting a
stale word survive. `tests/test_paper_m2b_intervals_wording.py` (4 tests)
pins the derivation.

Gate after the change: refresh **130 quantities, 128 reproduced, 0
mismatched, 2 external** (383 alone); the round trip restores 55 corrupted
numbers byte-identically; the applier's dry run reports **0 "need a manual
edit"**.

## The appendix's M2a quarantine paragraph named the wrong leg (2026-12-07)

The per-cell appendix ends with a disclosure about a cell the M2a screen
quarantined: "`scenario_d_llm_agent_123` (the *unverified* arm at seed 123;
both attempts hit one HTTP 429 in 24 steps ... validity 0.9583), left out of
the **99** usable LLM-arm runs", with the two attempts costing 82.90 and
229.27 USD.

Every number in that paragraph is right, but it describes the **381-era**
M2a screen, not the screen this paper measures. The current screen's cell
`scenario_d_llm_agent_123` published clean on its first attempt (0 backend
errors, validity 1.000, 103.15 USD), the current screen yielded **100**
usable base LLM-arm runs (the main text says so), and the current screen's
own quarantined attempts (12 cells, 28 attempts, all re-run and published
clean) are accounted for in the conclusion and the limitations. The
paragraph was also mislabelling the metric: 0.9583 is the
*controller-config* (LLM per-step) validity --- the agent-block field of the
same name in `result.json` is the generic binary constraint flag, which is
what the main text's parenthetical at the provenance list warns about.

The paragraph now reads "The **381-era** M2a screen quarantined one cell on
the same rule ... left out of **that leg's** 99 usable LLM-arm runs; its
evidence ships as `paper-artifacts-381-m2a-contaminated-429.zip`", and the
metric is the controller-config one.

Every number in it is now checked, by
`docs/reviewer_response/check_m2a_legacy_quarantine.py`, which reads the
381-era bundle's `m2a_contaminated_429/` evidence and the leg's published
base cells (99 usable runs = 100 published base cells minus the one left
out). It refuses a wrong cost, the wrong leg, the wrong usable-run count
and the wrong metric label.

Build after the correction: **26 pages** (window [20, 26]), 0 undefined
references, 5 overfull hboxes of a budget of 5 --- the correction is
page-neutral.

## The paper claimed a partial overlap with the reference that the intervals contradict (2026-12-07)

The main text's cost sentence ended "and the deterministic reference 183.03
[117.96, 219.84] **partially**", and the appendix's "The cost of recovery"
paragraph said the two epochs' verified arms "both overlap the reference
**only partially**".

Both are words, not numbers, so the mechanical applier could not move them
--- and both are false. The recovery epoch's verified interval is
[325.93, 421.17] and the bundle of record's reference interval is
[117.96, 219.84]: the two do not overlap at all (width 0.00 USD), because
the reference lies entirely below the arm. Only the *detection* epoch's
verified interval [120.28, 172.66] overlaps the reference, and only partly
(52.38 USD). The same word class was already handled for the
verified-vs-unverified comparison (`m2b.intervals_wording`, which derives
"disjoint" from the overlap width); the reference comparison had no such
derivation, so the stale word would have survived a leg swap.

The wording is now derived from the overlap widths, in three places:

* the appendix caption's "detection-epoch verified vs the reference
  intervals ... " and "recovery-epoch verified vs unverified intervals ..."
  clauses (`m2b.overlaps`, via `pair_wording()`): a zero width yields "are
  disjoint", a positive one "overlap by N USD";
* the main text's recovery-epoch clause (`m2b.prose_headline`, via
  `recovery_cost_clause()`): it states the relation against the unverified
  arm and against the reference, and both are derived;
* the appendix's "cost of recovery" paragraph (new quantity
  `m2b.prose_appendix_cost`, via `appendix_cost_clause()`): it states the
  widths instead of claiming a partial overlap.

The quantities' scopes were also tightened: the caption's scope named the
word "are", so it would have stopped finding the caption the moment the
derived wording changed; it now names the pair ("detection-epoch verified
vs unverified intervals"), which is stable across both variants and still
matches the M2b caption and not the M2a screen's caption.

New test `tests/test_paper_m2b_reference_wording.py` (7 tests) pins the
derivation and the paper's state, and asserts that the word "partially" is
gone from the paper.

Gate after the change: refresh **131 quantities, 129 reproduced, 0
mismatched, 2 external** (383 alone); the applier's dry run reports **0
"need a manual edit"** against the bundle of record and, against a
384-shaped rehearsal bundle, **6 mechanical replacements and exactly one
flagged wording flip** (the caption's reference clause, which the leg's
new numbers make disjoint) --- the applier refuses to guess a word, which
is the point. Build: **26 pages**, 0 undefined references, 5 overfull
hboxes of a budget of 5 --- page-neutral. Full suite: **973 passed**.

## The paper read the recorded repair-success field backwards (2026-12-07)

The main text's detection-epoch clause said: "every step ends on the
deterministic replacement (24 of 24 steps per cell; the recorded 0.5
``repair success'' field **is that replacement rate**, not a recovery-style
repair rate)".

It is not. The controller computes the field as
`(repair_iterations - llm_fallback_steps) / repair_iterations`
(`src/controllers/llm_agent.py`), and the detection epoch counts **two**
repair iterations per step --- the corrective re-prompt and the
deterministic replacement that follows it --- so the field reads
(48 - 24) / 48 = 0.5. The replacement rate over *steps* is 24/24 = 1.0,
and the fraction of steps actually repaired is 0. The 0.5 counts the 24
re-prompt iterations, which the corruption made unusable as well. The
appendix's table row was already right ("0.500 recorded (24/24 steps end in
deterministic replacement; re-prompts corrupted by design, so no
recovery-style repair rate is derived)"), so the paper contradicted itself
in two places.

The clause now reads: "the recorded 0.5 ``repair success'' field is not a
repair rate but the share of repair iterations that did not take the
replacement --- 2 per step, the re-prompt and the replacement". The rate
and the iteration count are **derived** (`m2b.prose_headline` reads them
from the cells' manifests), so a leg with a different accounting cannot
leave the sentence stale.

New checker `docs/reviewer_response/check_m2b_repair_accounting.py`
recomputes the field from every verified cell of the leg
(383 bundle: 30 cells, all consistent) and refuses the paper if it does
not carry the derived reading; it also refuses the old wording outright.
New test `tests/test_paper_m2b_repair_accounting.py` (3 tests).

Gate after the change: refresh **131 quantities, 129 reproduced, 0
mismatched, 2 external**; build **26 pages**, 0 undefined references, 5
overfull hboxes of a budget of 5 --- page-neutral (the correction is
slightly longer than the wording it replaces and the page count does not
move).

## Three false provenance claims in the matrix section (2026-12-07)

The final pass audited the matrix legs-of-record wording against the bundle
the paper cites, and found three claims that were false. All three are
provenance/evidence claims, not numbers, so the mechanical applier cannot
move them and they had to be rewritten.

### 1. The legs-of-record sentence named the superseded matrix

The main text said: "The legs of record are the complete three-regime re-run
executed **2026-11-29** on **the final code** under CityLearn v3.8.1 (commit
**f1434b2c**, every manifest git_dirty=false and packages.citylearn=3.8.1)".

The bundle's 750 matrix manifests all record commit
`7c2d4a0bd498c8d3d18a4dd90e9e842b02afd517` (`git_dirty=false`,
`packages.citylearn=3.8.1`, `effective_timestep_minutes=60`), and the bundle
manifest's matrix leg names the plan
`/home/user/.saea-approvals/timebase_382_2026-12-02/run_plan.json` --- the
2026-12-02 time-base/P2P-order repair re-run. The cells' own `result.json`
files record the same date. `f1434b2c` is the 381-era main commit
("ci: invoke gated pytest through Python"), and the paper's own appendix
(L1116, L1219, L1230) already named `7c2d4a0b`, so the sentence contradicted
the paper. "on the final code" was also dropped: 23 runtime-path files
differ between `7c2d4a0b` and the paper's HEAD.

The sentence now reads "executed 2026-12-02 at the reviewed commit
`7c2d4a0b`", and the second place that names the legs by date ("superseded by
the 2026-11-29 v3.8.1 legs of record above") agrees with it.

`docs/reviewer_response/check_matrix_legs_provenance.py` now checks the
sentence against the bundle: the named commit must be a prefix of the commit
every matrix manifest records, the dirty flag and CityLearn version must
match, the named date must match both the cells' own run dates and the
bundle's plan date, and the second dated reference must agree. It passes
against the 383 bundle. New test
`tests/test_paper_matrix_provenance.py` (7 tests).

### 2. The determinism probe named a cell that was never re-run

The appendix's determinism evidence said "a deterministic cell re-run under
the same seed reproduces the recorded KPIs byte-for-byte (probe cell: scenario
E x MPC x seed 42 ... cost 426.3486692551061878 USD ...); the release gates
verify the re-run legs artifact-for-artifact against the protected roots".

No second invocation of scenario E x MPC x seed 42 exists. The byte-for-byte
agreement found for its cost value comes from scenarios A, D and E being
bit-identical by construction inside one leg (three separate cells, one
value), and the bundle's copy is byte-identical to the protected root's
original because it is the same invocation. The three archived gate reports
are the dispatch-regime, time-base and source-layer checks; they do not
compare artifacts against the protected roots (the protected-root binding is
in the 382 completion record, shipped as the release-aggregate asset).

The bundle's own `*_d_rerun` audit subsets are the real evidence: a second,
separate invocation of scenario D x rule_based x seed 42 (a different
`start_time` and a different output directory) whose `kpis.json`,
`manifest.json` and `failure_history.json` are byte-identical to the main
leg's cell, in all three regimes. The paper now names that cell, and the
numbers are derived: cost 177.4142116642228 USD, peak 29.21070098876953 kW,
EV completion 0.02857142857142857, zero voltage violations.

New checker `docs/reviewer_response/check_determinism_probe.py` proves the
byte-identity, proves the two invocations are separate, derives the numbers
and refuses the paper if its sentence does not carry them; the derived
artifact is `docs/reviewer_response/determinism_probe_result.json` (written
by `--write`). New test `tests/test_paper_determinism_probe.py` (6 tests).

### 3. The per-cell M2b caption named a commit the cells do not record

The appendix caption said "CityLearn v3.8.1, commit `f1434b2c`". The M2b
cells record their own commit range (17 commits so far in the live leg, 9 in
the 383 bundle's superseded leg), and the runbook's note that `f1434b2c` is
"CityLearn v3.8.1's own commit" was itself wrong: it is the 381-era main
commit. The caption now carries no commit of its own and points at the
derived provenance note above it, which the refresh tool regenerates from the
cells' manifests (`m2b.commit_provenance`).

Gate after the three corrections: build **26 pages**, 0 undefined references,
5 overfull hboxes of a budget of 5 --- page-neutral.

### 4. The older matrices' names collided with the bundle's cited subsets

The same paragraph said the earlier B-axis matrices (`matrix_full`,
`matrix_p2p`, `m52_benchmark`) and "the scenario-D re-run matrices
(`matrix_d_rerun*`)" predate the 2026-11-12 economics/settlement rework, that
their KPI tables are "cited nowhere as numbers (they remain in the artifacts
for provenance)".

The old `matrix_d_rerun*` experiment directories are not in the published
bundle (the bundle ships the 2026-12-02 `*_d_rerun` audit subsets instead),
so "they remain in the artifacts for provenance" did not hold for the
artifacts the paper cites --- and the name collided with the bundle's
subsets, whose numbers the paper now quotes as the determinism probe. The
clause now reads "(they are not in the published bundle)" and the parenthetical
says "the older scenario-D re-run matrices (`matrix_d_rerun*`, not the bundle's
`*_d_rerun` audit subsets)".

For the record, the paper's *old* probe cell came from the 2026-11-13/14
B-axis re-run: `docs/baxis_rerun_note.md` names "scenario_e x mpc x 42" among
that run's determinism probes, on commits `9763bd7b0`/`05a925219` and the
3.0.2-era code. The sentence was citing an older run's probe as evidence for
the current legs.

Page-neutral: build **26 pages**, 0 undefined references, 5 overfull hboxes
of a budget of 5.

### 5. The §4.3 ablation wall time: re-measured, not restated (2026-12-08)

The paper reported the ablation's wall time as "16--33 s per run (median
20.8 s)".  That figure matched **no surviving artefact**: the legacy 3.0.2
bundle's per-run walls are 14.9--41.6 s (median 19.3 s) --- the paper's
range was that bundle's *group-mean* range (16.03--32.69 s) mislabelled as a
per-run range --- and the surviving 3.8.1 parity leg runs on the pre-repair
time base.  The stale figure had been flagged on 2026-12-01
(`docs/number_inventory_381_refresh.md`) and never fixed.

The fix chosen is **re-measure**, not restate: the ablation is
`agent_backend: fallback` (the deterministic rule-based proposer), so it
makes **zero hosted LLM calls** and costs no API spend.  The 50 cells were
re-run on the leg of record's basis (CityLearn 3.8.1, repaired 60-minute
effective time base, `pool_tou`, reviewed commit `7c2d4a0b`) by
`docs/reviewer_response/run_ablation_384.py`, one cell at a time
(`--workers 1`), so the published per-run wall time is uncontended.  The
concurrent pass (2 workers) is kept as the contention cross-check: it gives
7.9--9.2 s (median 8.7 s) against the serial pass's **7.7--8.9 s (median
8.3 s)**.

The leg ships inside the 384 bundle as `ablation/` (50 cells, digests, a
PROVENANCE.json and a `BUNDLE_MANIFEST.json` entry),
`docs/reviewer_response/check_ablation_claims.py` gates every Section 4.3
claim against it (the basis, the fallback backend, the zero hosted calls, the
KPI-identity with `rule_based`, the four null counters and the wall-time
figure), and the paper's clause is now **derived** by
`docs/refresh_paper_numbers.py` (`ablation.wall_time`) instead of typed.

Because the re-measured leg is on 3.8.1, no reported number comes from the
legacy 3.0.2 bundle any more, so the appendix's blanket "all reported
results were produced under CityLearn v3.8.1" statement holds.  The paper
now says so explicitly ("the legacy 3.0.2 bundle ... backs no number
reported here").

### 6. Three appendix-vs-main-text duplicates that paid for the change

The re-measure cost the paper ~5 lines, so three **verbatim-duplicate**
passages were compressed.  No caveat, disclosure or scope statement was cut;
each one survives in the main text.

| # | Where | What was cut | What survives it |
|---|---|---|---|
| 1 | the appendix's M2a screen item | the restatement of the 30 base/repeat pairs, the cost-ratio median [min, max] and the per-arm reporting rule | the main text's `sec:m2a` "Repeat pairs and the attempt-level accounting" paragraph (the gated literal `(cost-ratio median 0.9948 [0.3363, 5.3895])` is there) |
| 2 | the same item | the restatement of the service null ("the screen is a service null as well as a safety null and the arms' lower bills are partly a service difference") and of the `$0.000$` EV completion in all 100 base cells | the main text's `sec:m2a` paragraph (lines 905--917) states both, with the same numbers |
| 3 | the appendix's "Synthetic weather file" item | the restatement of the c07 pass, the file path, the 8,760-row count and the CityLearn-format note | the main text's authoring paragraph (lines 427--440) states all of it; the appendix keeps the *unique* facts (no measured Singapore weather ships with the datasets, the 7 of 8 domain coverage and the paired-probe pointer) |

The appendix's **attempt-level accounting** (208 attempts, 28 quarantined,
12 cells retried, the two-cause split) was NOT compressed: it is a
refresh-gated literal (`m2a.contamination_accounting`), so it is the copy
that has to stay.

Gate after the change: build **26 pages**, 0 undefined references, 5
overfull hboxes of a budget of 5 --- the budget is unchanged and the page
count is unchanged.

### 7. The retired "+4.21 %" version shift had no evidence behind it

The appendix disclosed an earlier measurement of "a +4.21 % cost shift
between the versions" and called it an unpatched-adapter artefact.  The
number itself is not backed by anything in the repository or in the parity
evidence (`saea-381-fullepisode-storage/parity/`): the audit's own rejected
set is the ~29.6 % one, and it is rejected.  The paper now states the
retirement without the number ("An earlier measurement that reported a cost
shift between the versions was taken with an unpatched adapter ... and is
retired").  The caveat is unchanged; only the unsupported figure is gone.

The surviving version-audit numbers are now **gated**:
`docs/reviewer_response/check_version_audit.py` derives the cell count (28 +
34 = 62), the bound (1.582516e-05 % -> `1.58 x 10^-5 %`), the
EV-completion identity and the failure-history identity from the audit's own
machine-readable snapshots, and checks the paper carries them (and the
setup section's rounded `1.6 x 10^-5 %`).

### 8. Every remaining paper number is now claimed (2026-12-08)

The audit tool (`docs/reviewer_response/audit_uncovered_numbers.py`) asked
which of the paper's decimals **no** quantity claims.  It used to report
68, because it only knew about the refresh tool's quantities: the dedicated
checkers' numbers were invisible to it, and the LaTeX layout commands
(`\includegraphics[width=0.7\textwidth]`, `\begin{subfigure}[b]{0.48
\textwidth}`) were read as claims.  The tool now (a) strips the layout
commands, (b) asks the checkers that **compute** their literals (the
ranking claims, the three reconciliation tables, the version audit, the
ablation wall time and the legacy quarantine) for their numbers, and (c)
prints, for every remaining decimal, the checker that names it.

**One wording change fell out of it.**  The RL fallback disclosure said
"6 of 50 runs hit exactly one".  That count is *per leg*: each base-encoder
leg (pool TOU, P2P) has 6 of 50 runs with one unseen step, and they are the
**same six scenario--seed pairs** in both legs --- 12 of 100 runs overall.
Read as the combined set, the old sentence was wrong, so it now says "6 of
50 runs in each leg hit exactly one".  The count is derived by
`fallback.rl_base` (`exactly_one_per_leg`, `n_per_leg`), which now claims
the percentage and the per-leg count as literals.

**Three more numbers became derived rather than typed.**

* the float-summation bound: the measured maximum is 1.1369e-13 USD, so
  the paper's `1.2 x 10^-13` is the two-significant-figure **ceiling** of
  the measurement; `p2p.aggregate_identical` now claims it as a derived
  literal (and the value dict carries the ceiling);
* the member-bill paragraph's `p = 0.663` for `building_3` --- the one
  member whose bill does not move significantly --- is now claimed by
  `p2p.member_bills`;
* the scenario-E configuration (the injected severity 1.0 and the
  grid-service limit reduction to 95 %) is now gated by
  `check_scenario_e_coverage.py`, which reads `configs/scenario_e.yaml`
  (unchanged since `b152037`, i.e. unchanged across the matrix legs).

**What is left.**  Against the bundle that carries the ablation leg, the
only decimals no quantity and no checker names are the **M2b reference
basis** numbers (183.03, 117.96, 219.84, 133.75, 186.24, 189.61, 52.38) ---
the 381-era figures that the finished lightning M2b leg replaces.

Gate after the change: refresh **132 quantities, 130 reproduced, 0
mismatched, 2 external**; build **26 pages**, 0 undefined references, 5
overfull hboxes of a budget of 5 --- the page count and the budget are
unchanged.

### 9. The M2b wording pass on the finished lightning leg (2026-12-09)

The leg finished at 60/60 cells (70 attempts: 60 CLEAN, 10 quarantined, 7
cells retried, 0 cells never clean), the bundle of record was built at
`/home/user/OpenBot/Shared/paper_artifacts_384`, and the final pass found
**two** quantities whose wording the numbers did not decide.  Both are now
written, and both are derived rather than typed.

**1. The recovery epoch's cost clause (§4).**  The leg's numbers moved the
recovery-epoch verified interval to 429.94 [302.66, 450.99] against the
unverified 441.50 [349.46, 455.61], and the deterministic reference to
226.42 [209.03, 315.59].  The old clause called the reference interval
"disjoint from it"; the derived overlap is 12.94 USD, so the word flips to
"overlapping it by 12.94 USD".  The wording comes from the refresh tool's
`recovery_cost_clause()`, which derives all three relations (disjoint or
overlapping, against each arm) from the overlap widths, so it cannot be
stale.

**2. The case study's KPI claim (§4.6).**  The old sentence read "the two
LLM arms cost the same to within 0.06 USD here" -- true while the cell's two
arms cost the same.  On the repaired leg the verified arm is **66.27 USD
cheaper** than the unverified arm in that cell, so the old sentence was
false twice over: it named a relation the data no longer had, and it rested
the "the safety gain is not a KPI gain" claim on it.  The claim is now
scoped to what the leg supports: the safety gain is real and measurable at
the proposal layer, the KPI difference in that one cell is not a pattern
(the epoch's cost intervals overlap by 101.53 USD), and §4 says "not a
**consistent** KPI gain".  The relation itself is derived: the refresh tool
computes the sign of the gap and emits "cheaper", "dearer" or "cost the
same", so a future leg cannot leave the old wording behind.

**The cut that paid for it.**  The old case-study sentence ended "and both
sit above the deterministic reference".  That clause was dropped: the three
numbers it refers to are in the same sentence (455.61, 389.34 and the
reference 226.42 USD), §4 states that the accepted dispatch remains the
LLM's proposal, and the paper had no page budget left (26 pages, 5 of 5
overfull hboxes).  No caveat, disclosure or scope statement was cut.

**Gates after the pass.**  Refresh: 135 quantities, 133 reproduced, 0
mismatched, 2 external.  Final pass: **every step passed** (the
commit-range, legacy-quarantine, matrix-provenance, determinism-probe,
repair-accounting, artifact-pointer, reconciliation, ablation, version-audit,
screen-repair and scenario-E checks, plus the applier's round trip).
Build: 26 pages, 0 undefined references, 5 overfull hboxes of a budget of 5.

**A checker defect found on the way.**  The round-trip check matched its
literals against the raw tex, so it never found the model literal the paper
breaks with LaTeX's zero-width `\allowbreak` hint, and it reported a false
failure ("2 literal(s) not found in their scope") on a paper whose numbers
were all correct.  It now matches the way the applier matches -- normalized
text, mapped back to the original -- and restores 59 corrupted numbers
byte-identically.  A regression test pins it.
