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