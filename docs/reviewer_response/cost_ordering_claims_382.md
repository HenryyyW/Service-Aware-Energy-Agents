# Cost-ordering / cost-minimal assertions in `arxiv_main.tex` — 382 pool-TOU cross-check

Source of truth for the 382 column: the sealed pool-TOU leg
(`baxis_rerun_pooltou_contract60_9672d89_2026-12-01_primary/raw_results.json`,
250 runs, controller key `rl`), read through `docs/refresh_paper_numbers.py`
under the PM ruling of 2026-12-01: **per-arm cost = median [min, max] with n**
(`--per-arm median`, the default), **paired deltas keep mean ± 95% CI
half-width + Holm** (`--reporting mean-ci`, the default) because they are a
comparative statistic, not a per-arm point estimate. Peak and EV service keep
their current mean ± CI treatment, with the D1 median form carried alongside in
the report values so a rewrite can adopt it column by column. All values below
are reproduced by the script; none is hand-typed.

**New ordering on the pool-TOU leg (per-arm cost = median [min, max], n=10):**

| Scenario | 1st | 2nd | 3rd | 4th | 5th |
|---|---|---|---|---|---|
| A / D | rule_based 177.45 [177.37, 177.51] | centralized 193.14 [192.37, 193.38] | multi_agent 319.05 [288.60, 334.14] | mpc 430.78 [373.54, 464.86] | rl 514.42 [474.70, 544.04] |
| B | mpc 274.66 [267.57, 281.21] | centralized 293.00 [274.94, 293.96] | rule_based 351.87 [345.48, 352.27] | rl 406.24 [366.91, 448.39] | multi_agent 456.76 [439.22, 477.17] |
| C | rule_based 127.41 [127.35, 127.63] | centralized 172.89 [172.25, 173.18] | multi_agent 264.17 [232.23, 281.91] | mpc 385.08 [327.88, 412.97] | rl 483.16 [440.09, 502.45] |
| E | rule_based 177.55 [177.48, 177.60] | centralized 193.02 [192.24, 193.25] | multi_agent 320.68 [289.38, 333.95] | mpc 430.78 [373.54, 464.86] | rl 514.42 [474.70, 544.04] |

Paired deltas vs `rule_based` (comparative statistic — mean ± 95% CI half-width,
Holm p; every row is 10/10 seeds dearer except B centralized, and all Holm
p < 1e-5; the D1 median form is carried in the refresh report values):

| Scenario | centralized | multi_agent | mpc | rl |
|---|---|---|---|---|
| A / D | +15.61 ± 0.23 | +139.56 ± 10.94 | +255.22 ± 20.30 | +338.21 ± 17.76 |
| B | **−60.27 ± 2.69** (cheaper) | +105.60 ± 9.34 | −76.41 ± 3.44 (cheaper) | +63.13 ± 18.81 |
| C | +45.36 ± 0.16 | +135.99 ± 11.35 | +255.01 ± 19.22 | +353.73 ± 13.65 |
| E | +15.38 ± 0.23 | +139.98 ± 10.74 | +255.12 ± 20.30 | +338.10 ± 17.76 |

**Distribution overlap, not ranking (PM ruling):** the arm-by-arm cost
comparison is framed as interval overlap. On this leg the adjacent-arm
[min, max] intervals are disjoint in A/C/D/E (overlap 0.00 USD at every
adjacent pair), so the ordering statement in those scenarios is a distribution
statement; in B the two adjacent pairs that touch are mpc|centralized (6.27 USD)
and rl|multi_agent (9.17 USD) — the B 4th/5th swap sits inside an overlapping
pair and must be reported as overlap, not as a reordering. Values:
`refresh_report_bundle382.md` → `cost_overlap.<scenario>`.

**Service (EV completion, median [min, max]):** A/C/D/E rule_based 0.1143,
centralized 0.1143 (A: paired difference vs rule_based not significant), multi_agent
0.4000, mpc 1.0000 (C: 0.6571), rl 0.7143 (C: 0.6571); B: rule_based 0.1091,
centralized 0.1182, mpc 0.1091, multi_agent 0.2000, rl 0.0909.

**New Pareto fronts (write these from the bundle, not from this note):**
A/C/D/E {rule_based, multi_agent, mpc} — centralized is dominated by rule_based
(equal service, higher cost) and rl is dominated by mpc. B {mpc, centralized,
multi_agent}.

## The sentences to rewrite (every cost-ordering / cost-minimal assertion in the paper)

*Value forms quoted in the rows below are the D1 median form; the mean ± 95% CI
form (the statistic the paper keeps for paired deltas) is in the table above.
Both come from `paper_numbers_bundle382.json`.*

| # | Line(s) | Current assertion | 382 status |
|---|---|---|---|
| 1 | L76–81 (abstract) | "multi-agent controller is not cost-minimal on the re-run legs: its paired cost delta vs. rule-based is positive in all five scenarios ($+49.08$ to $+100.01$ USD, all pHolm < 0.0001, n=10 …) while the centralized heuristic is cost-minimal in A/D/E and MPC in B — in scenario C the centralized heuristic is numerically lowest but the paired difference is not significant at 95% (Holm 0.0529)" | multi_agent dearer everywhere still TRUE (new range $+105.70$ to $+143.15$ USD, all p < 1e-5). "centralized cost-minimal in A/C/D/E" FALSE — rule_based is cost-minimal in A/C/D/E, mpc in B. "C … not significant" FALSE — C's centralized delta is +45.46 USD, 10/10 dearer, significant. Rewrite the reversal framing: the cost-minimal arm flips to the simplest heuristic, not away from multi_agent. |
| 2 | L471 (sec:costpeak, Pareto sentence) | "The cost-versus-service Pareto front (Figure 3) places centralized at the cost-minimal end in scenarios A/C/D/E and mpc at the cost-minimal end in scenario B, while mpc is service-maximal in A/C/D/E (EV completion 0.997 in A); in scenario B no controller exceeds 0.39 completion." | First clause FALSE (rule_based is the cost-minimal end in A/C/D/E; mpc in B). "mpc service-maximal in A/C/D/E" TRUE in A/D/E (1.0000); in C mpc and rl tie at 0.6571 — state the tie. "B no controller exceeds 0.39" → 0.20. |
| 3 | L471–472 (same paragraph, second sentence) | "On the re-run legs the earlier 'multi_agent is cost-minimal in every scenario' claim does not hold: its paired cost delta vs. rule_based is positive in all five scenarios ($+49.08$ to $+100.01$ USD, all pHolm < 0.0001), a reversal of the pre-repair record whose root cause (its actions never reaching the assets before the action-delivery fix) is documented below." | Still TRUE in direction; numbers change; the root-cause sentence must become the two-cause account (demand-charge-dominated bill + clock fix moved the heuristic arms' dispatch timing; see #10). |
| 4 | L481–484 | "(scenario A: 372.82 vs. 191.96 USD) … multi_agent meets 0.703 of departure requirements against rule_based's 0.309 and mpc's 0.997: it is dominated by centralized on cost (−16.14 USD paired) and by mpc on service, so we mark controllers below a full-EV-completion threshold as service-infeasible…" | Numbers all change (430.78 vs 177.45; 0.400 vs 0.1143 and 1.0000). "dominated by centralized on cost" FALSE — centralized is +15.69 USD dearer than rule_based; the dominance that exists is centralized dominated by rule_based (equal service, higher cost) and rl dominated by mpc (higher cost, lower service). |
| 5 | L585–590 | "centralized is cheapest in A/C/D/E ($175.83$, $159.65$, $175.83$, $175.91$ USD mean; paired deltas −16.14, −9.12, −16.14, −16.03 vs. rule_based, Holm 0.0010/0.0529/0.0010/0.0011 — C's is not significant at 95%) and mpc cheapest in B ($221.84$ USD, paired −36.41 ± 2.32)." | FALSE throughout; replace with the new ordering table + deltas (rule_based cheapest in A/C/D/E, mpc in B; no non-significance left on cost). |
| 6 | L589 | "multi_agent is third in A/C/D/E and fourth in B" | Still third in A/C/D/E, still fourth in B (B's 4th/5th swap with rl is #7). |
| 7 | L585–590 (B ordering) | "mpc cheapest in B … multi_agent … fourth in B" | B's 4th/5th swap: rl 406.24 now 4th, multi_agent 456.76 now 5th (last). State the swap explicitly — it is a real reordering, not a renumbering. |
| 8 | L592–594 | "neither cost-minimal nor service-maximal, reported at that measured level. The RL arm is the most expensive controller in every scenario ($396.67$, $341.92$, $443.79$, $396.67$, $396.67$ USD)" | "RL most expensive in every scenario" still TRUE (514.42, 406.24, 483.16, 514.42, 514.42). multi_agent's "neither" claim now needs the new service numbers (A 0.4000 vs mpc 1.0000). |
| 9 | L652–653 (sec:lmp) | "centralized stays cost-minimal in A/D/E and mpc in B (in C the centralized heuristic is numerically lowest, but the paired difference is not significant at 95%: Holm 0.0529)" | TO BE RE-CHECKED on the lmp leg (lands ~22:15 UTC); the pool-TOU leg says the sentence's premise is already false there, so do not carry the old wording over. |
| 10 | L471 / L585 area (mechanism prose) | "a reversal of the pre-repair record whose root cause (its actions never reaching the assets before the action-delivery fix) is documented below" | Add the measured mechanism: the bill is demand-charge dominated; the clock fix moved the heuristic arms' peak kW (A: rule_based 25.599 → 29.211, centralized 21.848 → 31.051, multi_agent 31.732 → 37.928) while mpc (54.982) and rl (54.911) peaks are unchanged, so their cost change (+58.90 / +117.64 USD in A) is the pure corrected energy/tariff level shift. |
| 11 | L1201 (conclusion) | "On the deterministic legs the centralized heuristic is cost-minimal in scenarios A/C/D/E and MPC in B, with the multi-agent controller third or fourth everywhere" | FALSE; rewrite to rule_based A/C/D/E + mpc B, multi_agent third in A/C/D/E and last in B. |
| 12 | Tables 3/4/5 (`tab:deltas` L518–534, `tab:d-kpis` L549–553, `tab:d-lmp` L694–700) | 20 delta rows + 5 KPI rows + 5 LMP rows | All regenerate mechanically (signs flip on centralized/mpc rows); Table 5's TOU column is the new pool-TOU numbers, its LMP column waits for the lmp leg. |
| 13 | Figures `fig:f1`, `fig:f3` captions/annotations | KPI bars with 95% CI; "All scenarios: community bill incl. settlement" annotation | Bars regenerate from the new leg via `experiments/make_figures.py`; the CI annotation must become the D1 median annotation (median [min, max]) — the script's `--reporting median` emits the same values. |
| 14 | L82–85 (abstract, service split — not a cost ordering but in the same sentence cluster) | "MPC completes 0.997 of EV departure requirements in scenario A against multi-agent's 0.703; in scenario B no controller exceeds 0.39" | 1.0000 vs 0.4000; B ceiling 0.2000. |
| 15 | L1191–1192 (conclusion, P2P) | "A/B/E +4.36 → +12.90; C −13.60 → +1.30 USD; building_2 −1.90 ± 0.16" | Regenerates from the 382 p2p/pool_tou legs when they land (lmp/p2p legs land ~22:15 UTC). |

Also cost-adjacent and regenerated in the same pass (not ordering claims): the
Scenario-C grid-exchange ranges (L601–612), the B1 multi_agent fallback
disclosure (per-scenario fallback-step sums 36/10/36/36/35, rl 2/0/0/2/2 —
matches the Partner's list), scenario-E cost_coverage 0.972619 (23 invalid cost
steps, unchanged), and the reproducibility numbers (CI-tightening factor becomes
0.545 under the mean-CI convention; the D1 median-protocol companion — ten-seed
min-max width over the five-seed one — is emitted alongside it in the refresh
report so the rewrite picks one convention and states it).

## Claims REMOVED (not renumbered) by the 382 rewrite

These are neither stale numbers nor reviewer misreadings: the bundle kills the
claim, so the sentence is gone rather than recomputed. Listed explicitly so the
change set is auditable.

1. **"in scenario C the centralized heuristic is numerically lowest but the paired
   difference is not significant at 95% (Holm 0.0529)"** — abstract + §4.1. On
   382, C's centralized delta is **+45.36 ± 0.16 USD, dearer in 10/10 seeds,
   Holm p < 0.0001**: the non-significance is gone (and the ordering flipped), so
   the clause is deleted rather than updated.
2. **"the centralized heuristic is cost-minimal in A/C/D/E (and MPC in B)"** —
   abstract, §4.1, §4.2, §4.4 (LMP) and the conclusion. Replaced by
   "the rule-based heuristic is cost-minimal in A/C/D/E (and MPC in B)"; the
   mechanism sentence now names the accounting-layer repair (the clock fix moved
   the heuristic arms' demand-charge-dominated bills) instead of the
   action-delivery repair.
3. **"the community aggregate moves in every cell (A/B/E +4.36 to +12.90 USD,
   C −13.60 to +1.30 USD)"** — abstract, §4.4 and the conclusion. Replaced by
   "the aggregate does not move (250/250 cells equal at display precision), the
   allocation does"; the surviving redistribution claim is the per-member ledger
   shift (building_2 −1.52 ± 0.22 USD; building_0 +2.31 ± 0.12; building_1
   +0.26 ± 0.05; building_4 −1.06 ± 0.13; building_3 +0.01 ± 0.06 **not
   significant**, p = 0.663).
4. **"dominance: multi_agent is dominated by centralized on cost (−16.14 USD
   paired)"** — §4.1. On 382 centralized is +15.61 USD dearer than rule_based,
   so the dominance that exists is centralized dominated by rule_based (equal
   service, higher bill) and rl dominated by mpc (higher cost, lower service).

## Also new (not in the 381 paper)

- The gross/net identity: market gross bilateral volume equals the settlement
  community volume in **250/250 cells of both legs** (max |difference| 0.0 kWh);
  the 381 p2p leg disagreed in 250/250 cells (max 163.7 kWh, the phantom
  self-match volume).
- The overlap framing: adjacent-arm cost-interval overlaps (A/C/D/E disjoint;
  B mpc|centralized 6.27 USD and rl|multi_agent 9.17 USD), so B's 4th/5th swap
  is reported as overlap, not as a reordering.
