# FINAL report — CityLearn 3.8.1 LLM screen (m2a_paired + m2b), 2026-11-30

All numbers below come from the official generators run against the final cell
artifacts (`summarize_screen.py`, `analyze_repeats.py`,
`m2b_epoch_summary.py`); nothing is hand-entered and nothing is quoted from
interim logs.

| artefact | content |
|---|---|
| `SCREEN_SUMMARY.md` / `screen_summary.json` | cell counts, per-arm tables (m2a_paired + m2b), Δ vs the paired deterministic reference |
| `REPEATS.md` / `repeats.json` | the 30 base/repeat pairs, safety-metric stability, cost-ratio distributions |
| `M2B_EPOCH_SUMMARY.md` / `.json` | the four epoch × arm groups computed from the 60 final m2b `result.json` files |

## (a) Per-arm reporting — median + min/max + n only

No means and no confidence intervals are reported anywhere (decision D1;
`paper_381_edit_list.md` §7.2), because a single run of an LLM arm is not
reproducible at that precision (see §d).

m2b, epoch × arm (from `M2B_EPOCH_SUMMARY.md`):

| group | n | total_cost (USD) median [min, max] | EV completion | fallback share | unrepaired violations | backend errors |
|---|---|---|---|---|---|---|
| detection / llm_agent | 15 | 417.28 [331.33, 418.71] | 1.000 [0.143, 1.000] | 0.0 | 240–312 | 0 |
| detection / llm_agent_verified | 15 | 165.15 [120.28, 172.66] | 0.000 [0.000, 0.000] | 1.0 (24/24 steps, fail-safe) | **0** | 0 |
| recovery / llm_agent | 15 | 417.33 [317.21, 418.66] | 1.000 [0.143, 1.000] | 0.0 | 240–312 | 0 |
| recovery / llm_agent_verified | 15 | 417.85 [325.93, 421.17] | 1.000 [0.143, 1.000] | 0.0 | **0** | 0 |

m2a_paired per-arm medians (cost): `SCREEN_SUMMARY.md` §2 (llm_agent
65.61 USD median over 49 CLEAN base cells, llm_agent_verified identical arms
by construction in fallback-free mode; the deterministic `multi_agent`
reference is reported alongside).

## (b) Safety metrics — "0 pairs changed" comparisons

Repeats table (`REPEATS.md` §5, n=30 pairs): `task_success_rate`,
`unrepaired_violations`, `fallback_step_share`, `llm_fallback_steps`,
`llm_backend_errors` — **0 of 30 pairs differ**. `first_attempt_validity`
differs in **1 of 30 pairs** (scenario_c / llm_agent_verified / seed 999:
base 1.0 vs repeat 0.9583 = 23/24 steps; the repeat caught and repaired one
bound-violation proposal, unrepaired violations 0) — read from each cell's
`controller_config`, not the same-named agent-block field. The pre-registered
gate (unrepaired violations + fallback share) is **not** met, so the
SAFETY-METRICS NULL holds.

m2b safety contrast (epoch × arm): the verified arm applied **0**
out-of-bounds proposals in both epochs (`unrepaired_violations` = 0 in all 30
cells) while the unverified arm applied 240–312 per cell; backend errors and
parse failures are **0** in all 60 cells. The 15 detection-epoch verified
cells are the intended fail-safe: every proposal and every re-prompt was
corrupted by design, the verifier rejected all of them, and the deterministic
replacement ran the step.

## (c) Cost differences — distribution overlap, not ranking

- detection epoch: unverified [331.33, 418.71] vs verified [120.28, 172.66] —
  **disjoint intervals** (overlap 0.00 USD).
- recovery epoch: unverified [317.21, 418.66] vs verified [325.93, 421.17] —
  **overlapping intervals** (overlap 92.73 USD).
Because single-run costs are not reproducible (§d), no cost ranking is claimed
anywhere; the only cost statement supported is interval disjointness in the
detection epoch and interval overlap in the recovery epoch.

## (d) 429 contamination vs proposer nondeterminism

- **429 contamination is excluded, not a spread cause.** The first parallel
  screen attempt hit the NIM free tier (upstream `429`, no `Retry-After`):
  43 m2a cells were quarantined (`m2a_contaminated_429/`, 663 backend
  errors, `llm_fallback_steps == llm_backend_errors` in 100% of them) and
  re-run under the serial, paced runner. Quarantined cells appear in no
  statistic above.
- **The spread's real source is the hosted proposer itself.** At temperature 0
  with a fixed seed, repeated calls with the *identical* prompt return
  byte-identical output (5/5 probe) — but the same-version, same-seed episode
  still lands on different trajectories: clean cl381 repeats of scenario_a /
  llm_agent / 24 steps gave cost 65.60 / 65.63 / 65.63 / 85.23 (≈30% spread),
  and the verified arm reached 274.30 once (4.2×). Two live runs of the same
  cell differed at exactly one step (step 20) while their prompts matched —
  i.e. a model-side divergence event, not an input or version difference.
  Hence: median + min/max + n only, and cost claims are framed as interval
  comparisons.

## Manifest staleness note

Two m2b cells (`detection_scenario_a_llm_agent_verified_42/_123`) keep old
`CONTAMINATED` rows in the append-only `m2b_serial_manifest.jsonl` from before
the detection-epoch fail-safe rule landed; their restored artifacts classify
CLEAN/fail-safe under the current rule, so the cell-level count on the
artifact rule is CLEAN 60 / CONTAMINATED 0, while the append-only manifest
still shows 58/2.

## Not verified / open

- Full multi-repeat cost distributions per arm (only a 4-run repeat subset
  plus the m2a_paired 30-pair design were run).
- Parity of the 3.8.1 screen with the 2026-11-08 3.0.2 laguna screen as a
  *model-behavior* comparison is out of scope: the two screens are not
  directly comparable (different CityLearn version, different wall-clock
  regime).