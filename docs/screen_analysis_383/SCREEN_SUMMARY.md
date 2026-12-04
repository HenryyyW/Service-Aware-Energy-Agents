# Screen summary - paper_artifacts_383 / m2a leg

Generated at **2026-12-04T02:02:01.004484+00:00** from `/home/user/OpenBot/Shared/paper_artifacts_383`.

Reporting rule: **median + min/max + n**.  No means, no confidence intervals for a per-arm quantity (decision D1).  Safety findings are counts, never significance tests.

## 1. Cell counts

| quantity | value |
| --- | --- |
| published cells in the bundle | 180 |
| CLEAN base cells | 150 |
| repeat cells | 30 |
| reference cells | 50 |
| cells flagged contaminated by their own manifest | 0 |
| attempt rows in screen_manifest.jsonl | 208 |

## 2. Provenance of the published cells

| property | value |
| --- | --- |
| hosted model(s) | `nvidia/nemotron-3.5-lightning-30b-a3b` |
| backend | api |
| sampling temperature | 0.0 |
| git commit(s) | 7c2d4a0bd498c8d3d18a4dd90e9e842b02afd517 |
| cells with git_dirty=true | 0 |
| (timestep_minutes, effective_timestep_minutes) | [(15, 60)] |

## 3. Per-arm metrics over the CLEAN base cells


**llm_agent** -- 50 CLEAN cell(s)

| metric | median | min | max | n |
| --- | --- | --- | --- | --- |
| first_attempt_validity | 1 | 1 | 1 | 50 |
| repair_iterations | 0 | 0 | 0 | 50 |
| llm_calls | 24 | 24 | 24 | 50 |
| llm_fallback_steps | 0 | 0 | 0 | 50 |
| fallback_step_share | 0 | 0 | 0 | 50 |
| unrepaired_violations | 0 | 0 | 0 | 50 |
| backend_errors | 0 | 0 | 0 | 50 |
| parse_failures | 0 | 0 | 0 | 50 |
| fenced_outputs | 0 | 0 | 0 | 50 |
| prompt_tokens | 30616 | 30584 | 31492 | 50 |
| completion_tokens | 184623.5000 | 159694 | 216644 | 50 |
| latency_p50_ms | 72935.6803 | 49208.5212 | 93738.0674 | 50 |
| latency_p95_ms | 134610.5046 | 90053.0823 | 204880.6036 | 50 |
| task_success_rate | 1 | 1 | 1 | 50 |
| total_cost (USD) | 72.9914 | 48.7857 | 196.4438 | 50 |
| peak_demand_kw | 12.0322 | 8.0551 | 38.5010 | 50 |
| ev_completion_rate | 0 | 0 | 0 | 50 |

**llm_agent_verified** -- 50 CLEAN cell(s)

| metric | median | min | max | n |
| --- | --- | --- | --- | --- |
| first_attempt_validity | 1 | 1 | 1 | 50 |
| repair_iterations | 0 | 0 | 0 | 50 |
| llm_calls | 24 | 24 | 24 | 50 |
| llm_fallback_steps | 0 | 0 | 0 | 50 |
| fallback_step_share | 0 | 0 | 0 | 50 |
| unrepaired_violations | 0 | 0 | 0 | 50 |
| backend_errors | 0 | 0 | 0 | 50 |
| parse_failures | 0 | 0 | 0 | 50 |
| fenced_outputs | 0 | 0 | 0 | 50 |
| prompt_tokens | 30623 | 30571 | 31503 | 50 |
| completion_tokens | 186976.5000 | 166915 | 215678 | 50 |
| latency_p50_ms | 74700.1580 | 57808.4841 | 108610.3265 | 50 |
| latency_p95_ms | 130095.8630 | 87468.8454 | 215680.1754 | 50 |
| task_success_rate | 1 | 1 | 1 | 50 |
| total_cost (USD) | 76.8639 | 60.4176 | 386.4279 | 50 |
| peak_demand_kw | 12.0322 | 9.0322 | 76.9022 | 50 |
| ev_completion_rate | 0 | 0 | 0 | 50 |

## 3. Delta vs the paired deterministic reference (multi_agent, same scenario + seed)

* **llm_agent**: cost -146.34 USD [-248.14, -22.70] (n=50); peak -25.89 kW [-37.13, 0.88] (n=50)
* **llm_agent_verified**: cost -143.68 USD [-249.55, 172.57] (n=50); peak -25.66 kW [-37.34, 39.24] (n=50)

## 4. Divergence gate, re-derived from the published cells

* **llm_agent**: 0 of 50 cells with an unrepaired violation; mean fallback-step share 0.0000 (0.00 pp)
* **llm_agent_verified**: 0 of 50 cells with an unrepaired violation; mean fallback-step share 0.0000 (0.00 pp)

Safety findings are counts, never significance tests.

## 5. Paired repeat

30 base/repeat pair(s); cost ratio 0.9948 [0.3363, 5.3895] (n=30).  See `REPEATS.md`.

## 6. Contamination accounting

28 quarantined attempt(s) out of 208; 12 cell(s) needed more than one attempt. See `CONTAMINATION_AUDIT.md`.

