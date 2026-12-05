# Claim-free prose cuts for the 26-page budget (candidate, not applied)

Prepared 2026-12-05 on branch `chore/code-repair-lightning-run` (branch tex
unchanged; the candidate lives outside the repository). Purpose: the accepted
PDF is exactly 26 pages and the CI window is `--min-pages 20 --max-pages 26`,
so the branch's A2 wording (net +668 characters against main) overflows by
about a quarter of a page. The Partner measured: main's last page holds 3,451
of ~3,600 characters, and the branch's 27th page holds 987, so the body has to
give back roughly 750 characters.

This list returns **820 characters** (12 cuts) and the candidate tex measures
**-138 characters against main** - i.e. it is shorter than main, so the paper
returns to 26 pages with a small margin. Every cut is a restatement, a hedge
or a framing sentence: no claim, number, scope statement, caveat, denominator,
table, figure, citation or other leg's model literal is removed, and where a
statement is removed from one place it survives verbatim in another (noted per
cut). Anything borderline was NOT cut - it is listed at the end for the
Partner's decision.

Verified on the candidate: all five `external.code_repair` literals still
present (3 A2 clauses + the two approved sentences), braces balanced, 40/40
`\begin`/`\end`, model literals unchanged (lightning x6, laguna x6), the A2
numbers unchanged (repairs 6 of 9 x3, 37 backend calls, coverage 2 of 9,
measured-cells-only 9 of 9), and no spacing defects introduced (the branch's
8 pre-existing double-spaces are unchanged; the candidate has the same 8).

Candidate tex: `/home/user/OpenBot/Shared/p2_code_repair_2026-12-05/candidate_26page/arxiv_main.tex`
Apply with: `/home/user/OpenBot/Shared/p2_code_repair_2026-12-05/candidate_26page/candidate.diff`
(build from your own checkout so figures/references.bib resolve).

## The 12 cuts (before -> after, with the branch's line references)

| # | Line | Before | After | Chars | What survives |
|---|---|---|---|---|---|
| 1 | L192 | `We measure the chain and state our position on each step.` | (removed) | 57 | the three per-step statements that follow are the position |
| 2 | L1334 | `, which is the honest reading of the recovery pilot at cell granularity` | (removed) | 71 | the preceding sentence states the safety/KPI reading |
| 3 | L238-241 | `None of the four contributions is a ``verified code agent'' in the general sense: the repair capability is scoped to one seeded defect set, the verification layer checks dispatched actions at the proposal layer, and the authoring result is a 16-item configuration acceptance.` | (removed) | 275 | each of the three scope statements is stated in its own contribution paragraph (L216, L213-215, L234-236) |
| 4 | L216-217 | `, and the measured repair capability does not extend to autonomous strategy improvement.` | `.` | 87 | the identical clause survives in the repair-loop A2 sentence (L200: "and not autonomous strategy improvement") |
| 5 | L392-396 | `\textbf{Comfort is unmeasurable here.} The stock CityLearn 2022 dataset ships the indoor dry-bulb temperature series entirely NaN, so \texttt{comfort\_violation\_degree\_hours} is $0.0$ in every run of this study and measures data availability, not comfort satisfaction. We make no comfort claim; EV completion is reported in full (Section~\ref{sec:service}).` | `\textbf{Comfort is unmeasurable here} (Section~\ref{sec:repro}: the indoor dry-bulb series is entirely NaN, so the band check cannot accumulate a violation and \texttt{comfort\_violation\_degree\_hours} is $0.0$); we make no comfort claim, and EV completion is reported in full (Section~\ref{sec:service}).` | 53 | the full mechanism and the per-cell min=max range survive at L1076-1086 |
| 6 | L301 | ` on NVIDIA NIM (\texttt{https://integrate.api.nvidia.com/v1}; temperature 0,` | ` on NVIDIA NIM (temperature 0,` | 46 | the endpoint URL stays in the per-leg model-of-record passage (L1147) |
| 7 | L926-927 | ` on NVIDIA NIM), with provenance in Section~\ref{sec:repro}).` | ` on NVIDIA NIM).` | 45 | the section's provenance pointer stays at L307 |
| 8 | L1325-1326 | `, and the reporter wrote Markdown + JSON.` | `.` | 40 | the Reporter role is defined in the loop enumerate (L285) |
| 9 | L1293 | ` and is kept here as the reason the transport exists.` | `.` | 51 | the preceding clause still states the episode is the same provider behaviour without any transport |
| 10 | L224 | ` Our answer is an instrument and a measurement:` | (removed, sentence re-started) | 46 | framing only; the corpus and criteria follow unchanged |
| 11 | L115 | ` at a reported cost of recovery.` | `.` | 30 | the recovery cost is reported in Table `tab:m2b` and L1348 |
| 12 | L207 | `, reported as such:` | `:` | 18 | a hedge; the null and its numbers follow |

Total: **820 characters**.

## Borderline (NOT cut - the Partner's call)

1. **L187-188** `Injection itself is standard practice in power-systems and building-simulation benchmarks and` -> `Injection` (108 chars). Borderline because "standard practice" is a claim about prior work.
2. **L1319-1321** the case-study walkthrough's `the coder emits a JSON dispatch proposal; the executor applies it; ` (72). Borderline because the walkthrough's value is that a reader follows one cell step by step.
3. **L1348-1350** `an explicit EV service trade-off that we report rather than resolve` (69). Borderline because it is the paper's honesty stance about a real trade-off.
4. **L1244-1245** `as well as a safety null` (32). Borderline because it labels the M2a result, even though the label appears elsewhere.
5. **Abstract L132-134** `a component result we report at its measured level rather than as a platform claim` (82). Borderline because "not a platform claim" is a scope caveat.
6. **L1244-1245** `, and the arms' lower bills are partly a service difference` - NOT cut, it is a substantive claim about the cost difference.
