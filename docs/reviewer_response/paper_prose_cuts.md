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

## After the lightning swap: measured candidates (2026-12-05, built here)

The post-lightning wording is applied to the branch tex through the refresh
only. It measures **+1,277 characters against main** (the model named in the
repair-loop clause, the call accounting 37 -> 39, the miss-mode sentence for
this run's modes, the laguna-beside sentence, the outcome sentence, and the
per-leg model-of-record sentence). Three candidates were built here with the
CI's four pdflatex passes (TinyTeX 2026.11 in `~/.local/bin/pdflatex`, all
packages and cm-super present) and `scripts/check_paper_build.py` with
`--min-pages 20 --max-pages 26 --max-overfull 5 --overfull-pt 20`:

| Candidate | Contents | vs main | Pages | Undefined refs | Overfull >20pt | Build check | Refresh gate |
|---|---|---|---|---|---|---|---|
| v6_strict | swap + the 11 claim-free cuts (no borderline, no other cut) | +520 chars | **27** | 0 | 5: 165.6, 158.2, 73.1, 50.3, 24.7 | PASS at window 20-27 | 0 missing |
| v5c | v6_strict + the 4 borderline cuts | +162 chars | **26** | 0 | 5: 165.6, 158.2, 73.1, 50.3, 24.7 | PASS at window 20-26 | 0 missing |
| v5d | v5c with the endpoint-URL cut DROPPED (the URL stays in the M2a screen paragraph) | +206 chars | **26** | 0 | **4**: 165.6, 158.2, 73.1, 50.3 - the 24.7 pt box is gone | PASS at window 20-26 | 0 missing |

(The first v5/v5b/v6 attempts also removed the swap's laguna-beside and outcome
sentences as "restatements"; those two sentences are refresh-checked literals,
so removing them broke the refresh gate exactly as the comfort cut did. They are
REJECTED for the same reason and the candidates above were rebuilt without them.)

Candidates and their patches are in
`/home/user/OpenBot/Shared/p2_code_repair_2026-12-05/candidate_26page_v3|v4|v5/`
(each with its `arxiv_main.tex`, its diff and, for v3, its build; v5's build
evidence is `paper_build_v5.json`). The refresh gate passes on all three (the
`comfort.zero` literal is intact).

**Decision the Project Partner / the user owns**: v5 is the only measured
candidate that fits 26 pages, and it needs four borderline cuts, each of which
removes a claim-adjacent phrase (see the borderline list above). v4 needs none
of them but measures 27 pages. The page window and the overfull budget are
project-level decisions and were not widened here.

---

## DATED DECISION — the paper-build page window widened 26 → 27 (2026-12-05)

Decision of record, taken by the user through the Project Partner on
2026-12-05: the CI paper-build window's upper bound moves from 26 to 27 pages.

* Change: `.github/workflows/ci.yml` `--max-pages 26` → `--max-pages 27`;
  `arxiv_submission/README.md`'s "compiled output (26 pages)", its "Output:
  … 26 pages" line, its `check_paper_build.py` invocation and its "accepted
  window (20–26)" text all restate 27. No other place in the repository states
  the window (README.md and README.zh-CN.md were checked; neither restates it).
* Reason: the accepted PDF now sits at 27 pages because the published claim set
  grew with the second code-repair arm and its pre-registered bar outcome. The
  band is a self-imposed regression guard, not a venue limit.
* The overfull budget was NOT changed: still `--max-overfull 5 --overfull-pt 20`.
* The min-pages bound is unchanged (20), so the window is now [20, 27].
* Both variants were measured before this entry was written: the swap plus the
  11 claim-free cuts builds to 27 pages / 5 overfull of 5; the same swap with
  the four borderline cuts builds to 26 pages / 5 overfull of 5; and with the
  endpoint-URL cut also dropped, 26 pages / 4 overfull of 5. The 27-page window
  is what lets the claim set be published without cutting the scope
  disclosures.
