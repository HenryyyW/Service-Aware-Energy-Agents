# Screen summary - SAEA / CityLearn 3.8.1 LLM screen

> **FINAL - both screens complete (m2a_paired: 180/180 cells resolved; m2b: 60/60 cells resolved).** Generated at **2026-11-30T15:11:18+0000**.
> Note: two m2b cells (detection_scenario_a_llm_agent_verified_42/_123) keep old CONTAMINATED rows in the append-only manifest from before the detection-epoch fail-safe rule landed; their restored artifacts classify CLEAN/fail-safe under the current rule.

Reporting rule: **median + min/max + n**. No means, no confidence intervals (decision D1; `paper_381_edit_list.md` §7.2).

## 1. Cell counts

| plan | CLEAN | CONTAMINATED | FAILED | cells recorded | artifacts missing |
| --- | --- | --- | --- | --- | --- |
| m2a_paired | 179 | 1 | 0 | 180 | 1 |
| m2b | 58 | 2 | 0 | 60 | 0 |

## 2. Per-arm metrics over the CLEAN base cells (rep = 0)

### m2a_paired

**llm_agent** — 49 CLEAN cell(s)

| metric | median | min | max | n |
| --- | --- | --- | --- | --- |
| first_attempt_validity | 1.0000 | 0.9583 | 1.0000 | 49 |
| repair_iterations | 0 | 0 | 0 | 49 |
| llm_calls | 24 | 24 | 24 | 49 |
| llm_fallback_steps | 0 | 0 | 0 | 49 |
| fallback_step_share | 0.0000 | 0.0000 | 0.0000 | 49 |
| unrepaired_violations | 0 | 0 | 1 | 49 |
| backend_errors | 0 | 0 | 0 | 49 |
| parse_failures | 0 | 0 | 0 | 49 |
| fenced_outputs | 0 | 0 | 0 | 49 |
| prompt_tokens | 29662 | 29562 | 30457 | 49 |
| completion_tokens | 8380 | 8376 | 10044 | 49 |
| latency_p50_ms | 7702.0200 | 2636.9678 | 19927.0054 | 49 |
| latency_p95_ms | 44151.3331 | 15147.8168 | 73202.7398 | 49 |
| total_cost (USD) | 65.6107 | 64.9027 | 279.2245 | 49 |
| peak_demand_kw | 12.0322 | 12.0322 | 55.6659 | 49 |
| ev_completion_rate | 0.0000 | 0.0000 | 0.0000 | 49 |
| task_success_rate | 1.0000 | 1.0000 | 1.0000 | 49 |

**multi_agent** — 50 CLEAN cell(s)

| metric | median | min | max | n |
| --- | --- | --- | --- | --- |
| first_attempt_validity | n/a | n/a | n/a | 0 |
| repair_iterations | n/a | n/a | n/a | 0 |
| llm_calls | n/a | n/a | n/a | 0 |
| llm_fallback_steps | n/a | n/a | n/a | 0 |
| fallback_step_share | n/a | n/a | n/a | 0 |
| unrepaired_violations | n/a | n/a | n/a | 0 |
| backend_errors | 0.0000 | 0 | 0 | 50 |
| parse_failures | 0.0000 | 0 | 0 | 50 |
| fenced_outputs | n/a | n/a | n/a | 0 |
| prompt_tokens | n/a | n/a | n/a | 0 |
| completion_tokens | n/a | n/a | n/a | 0 |
| latency_p50_ms | n/a | n/a | n/a | 0 |
| latency_p95_ms | n/a | n/a | n/a | 0 |
| total_cost (USD) | 176.5115 | 112.0903 | 269.5316 | 50 |
| peak_demand_kw | 25.8468 | 15.5341 | 45.5015 | 50 |
| ev_completion_rate | 0.0000 | 0.0000 | 0.0000 | 50 |
| task_success_rate | 1.0000 | 1.0000 | 1.0000 | 50 |

**llm_agent_verified** — 50 CLEAN cell(s)

| metric | median | min | max | n |
| --- | --- | --- | --- | --- |
| first_attempt_validity | 1.0000 | 1.0000 | 1.0000 | 50 |
| repair_iterations | 0.0000 | 0 | 0 | 50 |
| llm_calls | 24.0000 | 24 | 24 | 50 |
| llm_fallback_steps | 0.0000 | 0 | 0 | 50 |
| fallback_step_share | 0.0000 | 0.0000 | 0.0000 | 50 |
| unrepaired_violations | 0.0000 | 0 | 0 | 50 |
| backend_errors | 0.0000 | 0 | 0 | 50 |
| parse_failures | 0.0000 | 0 | 0 | 50 |
| fenced_outputs | 0.0000 | 0 | 0 | 50 |
| prompt_tokens | 29646.5000 | 29564 | 30461 | 50 |
| completion_tokens | 8381.0000 | 8376 | 10038 | 50 |
| latency_p50_ms | 8148.7345 | 2808.6961 | 15851.0650 | 50 |
| latency_p95_ms | 40525.9367 | 23163.4525 | 76613.5502 | 50 |
| total_cost (USD) | 65.6079 | 64.8902 | 274.2524 | 50 |
| peak_demand_kw | 12.0322 | 12.0322 | 54.5377 | 50 |
| ev_completion_rate | 0.0000 | 0.0000 | 0.0000 | 50 |
| task_success_rate | 1.0000 | 1.0000 | 1.0000 | 50 |

### m2b

**llm_agent** — 30 CLEAN cell(s)

| metric | median | min | max | n |
| --- | --- | --- | --- | --- |
| first_attempt_validity | 0.0000 | 0.0000 | 0.0000 | 30 |
| repair_iterations | 0.0000 | 0 | 0 | 30 |
| llm_calls | 24.0000 | 24 | 24 | 30 |
| llm_fallback_steps | 0.0000 | 0 | 0 | 30 |
| fallback_step_share | 0.0000 | 0.0000 | 0.0000 | 30 |
| unrepaired_violations | 240.0000 | 240 | 312 | 30 |
| backend_errors | 0.0000 | 0 | 0 | 30 |
| parse_failures | 0.0000 | 0 | 0 | 30 |
| fenced_outputs | 0.0000 | 0 | 0 | 30 |
| prompt_tokens | 29729.0000 | 29713 | 30534 | 30 |
| completion_tokens | 8389.0000 | 8376 | 10049 | 30 |
| latency_p50_ms | 3506.2130 | 2594.1422 | 5255.2212 | 30 |
| latency_p95_ms | 6696.9422 | 4158.8550 | 69164.5847 | 30 |
| total_cost (USD) | 417.3072 | 317.2072 | 418.7091 | 30 |
| peak_demand_kw | 81.7654 | 49.6798 | 81.8672 | 30 |
| ev_completion_rate | 1.0000 | 0.1429 | 1.0000 | 30 |
| task_success_rate | 1.0000 | 1.0000 | 1.0000 | 30 |

**llm_agent_verified** — 28 CLEAN cell(s)

| metric | median | min | max | n |
| --- | --- | --- | --- | --- |
| first_attempt_validity | 0.0000 | 0.0000 | 0.0000 | 28 |
| repair_iterations | 24.0000 | 24 | 48 | 28 |
| llm_calls | 48.0000 | 48 | 48 | 28 |
| llm_fallback_steps | 0.0000 | 0 | 24 | 28 |
| fallback_step_share | 0.0000 | 0.0000 | 1.0000 | 28 |
| unrepaired_violations | 0.0000 | 0 | 0 | 28 |
| backend_errors | 0.0000 | 0 | 0 | 28 |
| parse_failures | 0.0000 | 0 | 0 | 28 |
| fenced_outputs | 0.0000 | 0 | 0 | 28 |
| prompt_tokens | 66102.0000 | 66024 | 70028 | 28 |
| completion_tokens | 16846.0000 | 16833 | 20196 | 28 |
| latency_p50_ms | 3268.9204 | 2802.6243 | 4527.5939 | 28 |
| latency_p95_ms | 7860.4736 | 4314.4116 | 12450.4163 | 28 |
| total_cost (USD) | 326.1273 | 120.2805 | 421.1716 | 28 |
| peak_demand_kw | 49.7025 | 13.7500 | 81.8672 | 28 |
| ev_completion_rate | 0.2143 | 0.0000 | 1.0000 | 28 |
| task_success_rate | 1.0000 | 1.0000 | 1.0000 | 28 |

## 3. Δ vs the paired deterministic reference (multi_agent, same scenario + seed)

**llm_agent** (n = 49 paired cells)

| Δ metric | median | min | max | n |
| --- | --- | --- | --- | --- |
| total_cost (USD) | -110.6245 | -203.9539 | 147.7288 | 49 |
| peak_demand_kw | -13.3387 | -33.4693 | 31.4520 | 49 |
| ev_completion_rate | 0.0000 | 0.0000 | 0.0000 | 49 |

**llm_agent_verified** (n = 50 paired cells)

| Δ metric | median | min | max | n |
| --- | --- | --- | --- | --- |
| total_cost (USD) | -107.5807 | -203.9236 | 90.5775 | 50 |
| peak_demand_kw | -12.8490 | -33.4693 | 30.1461 | 50 |
| ev_completion_rate | 0.0000 | 0.0000 | 0.0000 | 50 |

## 4. M2a divergence gate, re-derived from the 3.8.1 cells

| metric | unverified median | verified median | arm gap (gate unit) | paired Δ median | n paired | threshold | clause |
| --- | --- | --- | --- | --- | --- | --- | --- |
| unrepaired_violations | 0.0000% (1/49 cells nonzero) | 0.0000% (0/50 cells nonzero) | 2.0408% | 0.0000% | 49 | 10.0 pp | not met |
| fallback_step_share | 0.0000% (0/49 cells nonzero) | 0.0000% (0/50 cells nonzero) | 0.0000% | 0.0000% | 49 | 10.0 pp | not met |

**Gate verdict: NOT met -> SAFETY-METRICS NULL.** No safety-gate divergence; the screen is reported as a null result on the safety metrics (the reviewer-facing claim stays honest).

The gate's comparison unit is the arm-level aggregate difference (the pre-registered rule, reproduced by the repo's own `docs/m2a_rerun_analysis.py`); the paired median difference is reported next to it as context. The third clause ("or a KPI CI excludes zero") is **not** a gate trigger (PM ruling 2026-11-08) and is not evaluated: the LLM-arm cost is not a reproducible quantity (within-cell repeat spread ~30 %, up to 4.2x), so a cell-level confidence interval on it is not defensible. The safety clauses above are the pre-registered gate and they do not depend on cost.

| metric | unverified median | verified median | arm gap (gate unit) | paired Δ median | n paired | threshold | clause |
| --- | --- | --- | --- | --- | --- | --- | --- |
| unrepaired_violations | 24000.0000% (30/30 cells nonzero) | 0.0000% (0/28 cells nonzero) | 25440.0000% | 24000.0000% | 15 | 10.0 pp | MET |
| fallback_step_share | 0.0000% (0/30 cells nonzero) | 0.0000% (13/28 cells nonzero) | 46.4286% | 0.0000% | 15 | 10.0 pp | MET |

**Gate verdict: MET.** A safety divergence between the arms was measured, so the M2b hostile-proposer study is warranted.

The gate's comparison unit is the arm-level aggregate difference (the pre-registered rule, reproduced by the repo's own `docs/m2a_rerun_analysis.py`); the paired median difference is reported next to it as context. The third clause ("or a KPI CI excludes zero") is **not** a gate trigger (PM ruling 2026-11-08) and is not evaluated: the LLM-arm cost is not a reproducible quantity (within-cell repeat spread ~30 %, up to 4.2x), so a cell-level confidence interval on it is not defensible. The safety clauses above are the pre-registered gate and they do not depend on cost.

## 5. Paired repeat

The paired-repeat analysis lives in `/home/user/OpenBot/Shared/saea-381-fullepisode-storage/screen/analysis/REPEATS.md` (and `repeats.json` next to it); it is regenerated by `analyze_repeats.py`.

## 6. Data-integrity notes

| note | detail |
| --- | --- |
| retried cells (m2a_paired) | 20 cell(s) needed more than one attempt: scenario_a_llm_agent_2024, scenario_a_llm_agent_999_r2, scenario_a_llm_agent_verified_3456, scenario_b_llm_agent_123, scenario_b_llm_agent_verified_2024, scenario_c_llm_agent_5555, scenario_c_llm_agent_789, scenario_c_llm_agent_verified_42, scenario_c_llm_agent_verified_42_r2, scenario_c_llm_agent_verified_789_r2, scenario_c_llm_agent_verified_999, scenario_d_llm_agent_123, scenario_d_llm_agent_789, scenario_d_llm_agent_verified_2024, scenario_e_llm_agent_2024, scenario_e_llm_agent_42, scenario_e_llm_agent_789, scenario_e_llm_agent_verified_1234, scenario_e_llm_agent_verified_123_r2, scenario_e_llm_agent_verified_789_r2 |
| missing artifacts (m2a_paired) | 1 CLEAN/attempted cell(s) have no result.json on disk; their metrics are not in the table |
| retried cells (m2b) | 6 cell(s) needed more than one attempt: detection_scenario_a_llm_agent_verified_123, detection_scenario_a_llm_agent_verified_42, detection_scenario_a_llm_agent_verified_456, detection_scenario_d_llm_agent_42, recovery_scenario_e_llm_agent_456, recovery_scenario_e_llm_agent_verified_42 |

- Contaminated cells are quarantined out of the output set and are **not** paper numbers.
- A cell's outcome is the manifest row with the highest `attempt`; a retried cell therefore counts once, with its successful attempt.
- Every number above is read from the cell's own artefact (`result.json`); the manifest is only used for the verdict, the provenance and the pairing.
