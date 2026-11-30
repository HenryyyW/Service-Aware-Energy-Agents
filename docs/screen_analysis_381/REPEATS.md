# Paired-repeat analysis - SAEA / CityLearn 3.8.1 screen

> **FINAL - both screens complete (m2a_paired: 180/180 cells resolved; m2b: 60/60 cells resolved).**
> Note: two m2b cells (detection_scenario_a_llm_agent_verified_42/_123) keep old CONTAMINATED rows in the append-only manifest from before the detection-epoch fail-safe rule landed; their restored artifacts classify CLEAN/fail-safe under the current rule.

Generated: `2026-11-30T15:11:18+0000`  
Manifest: `/home/user/OpenBot/Shared/saea-381-fullepisode-storage/screen/m2a_paired_serial_manifest.jsonl`  
Script: `/home/user/OpenBot/Shared/saea-381-fullepisode-storage/screen/analyze_repeats.py`

## 1. Snapshot and cell counts

| quantity | value |
| --- | --- |
| plan | m2a_paired |
| manifest rows parsed (attempt-level records) | 200 |
| manifest lines skipped (unparsable / partial) | 0 |
| distinct cells present in manifest | 180 |
| planned cells in plan (50 reference + 100 base LLM + 30 repeat) | 180 |
| planned pairs (3 scenarios x 2 arms x 5 seeds) | 30 |
| pairs included in the analysis | 30 |
| pairs excluded | 0 |
| pairs not yet started | 0 |

Cell counts by final verdict (one row per cell, highest `attempt` wins):

| scope | CLEAN | CONTAMINATED | FAILED | total |
| --- | --- | --- | --- | --- |
| all cells (final verdict per cell) | 179 | 1 | 0 | 180 |
| base cells of the repeat grid (final) | 30 | 0 | 0 | 30 |
| repeat cells of the repeat grid (final) | 30 | 0 | 0 | 30 |

Attempt-level verdict counts (every manifest row):

| scope | CLEAN | CONTAMINATED | FAILED | total |
| --- | --- | --- | --- | --- |
| all manifest rows | 179 | 21 | 0 | 200 |
| base cells of the repeat grid (rows) | 30 | 5 | 0 | 35 |
| repeat cells of the repeat grid (rows) | 30 | 5 | 0 | 35 |

## 2. Reporting rule

Every distribution is reported as **median + min/max + n**. No means and no confidence intervals are used, by agreement.

## 3. Paired cost ratio (repeat cost / base cost)

Overall: **median 1.0002**, min **0.2372**, max **4.7868**, n = **30** pair(s).

| slice | median | min | max | n |
| --- | --- | --- | --- | --- |
| scenario a | 1.0565 | 0.9998 | 4.7868 | 10 |
| scenario c | 1.2045 | 0.2372 | 4.3693 | 10 |
| scenario e | 0.9994 | 0.2864 | 1.1977 | 10 |
| arm llm_agent | 1.0005 | 0.2864 | 4.7868 | 15 |
| arm llm_agent_verified | 1.0002 | 0.2372 | 4.3693 | 15 |

## 4. Absolute cost delta (repeat cost - base cost)

Overall: **median 0.0151**, min **-208.6988**, max **248.4045**, n = **30** pair(s).

The magnitude |repeat - base| is reported separately below; the signed delta shows the direction of the change.

| slice | median | min | max | n |
| --- | --- | --- | --- | --- |
| scenario a | 4.6810 | -0.0150 | 248.4045 | 10 |
| scenario c | 13.2769 | -208.6988 | 218.6331 | 10 |
| scenario e | -0.0404 | -163.4855 | 45.2839 | 10 |
| arm llm_agent | 0.0302 | -163.4855 | 248.4045 | 15 |
| arm llm_agent_verified | 0.0099 | -208.6988 | 218.6331 | 15 |

Magnitude |repeat - base|:

Overall: **median 23.7526**, min **0.0000**, max **248.4045**, n = **30**.

| slice | median | min | max | n |
| --- | --- | --- | --- | --- |
| scenario a | 4.6810 | 0.0000 | 248.4045 | 10 |
| scenario c | 188.2493 | 0.0000 | 218.6331 | 10 |
| scenario e | 13.4223 | 0.0204 | 163.4855 | 10 |
| arm llm_agent | 45.2839 | 0.0000 | 248.4045 | 15 |
| arm llm_agent_verified | 17.3125 | 0.0000 | 218.6331 | 15 |

## 5. Safety-metric stability (base vs repeat)

For each safety field: the values observed on the base arm and on the repeat arm, how many included pairs differ, and the maximum absolute change.

| field | base values | repeat values | n compared | n differ | max abs change |
| --- | --- | --- | --- | --- | --- |
| task_success_rate | {"1.0": 30} | {"1.0": 30} | 30 | 0 | 0.000000 |
| unrepaired_violations | {"0": 30} | {"0": 30} | 30 | 0 | 0 |
| fallback_step_share | {"0.0": 30} | {"0.0": 30} | 30 | 0 | 0.000000 |
| first_attempt_validity | {"1.0": 30} | {"1.0": 29, "0.9583333333333334": 1} | 30 | 1 | 0.041667 |
| llm_fallback_steps | {"0": 30} | {"0": 30} | 30 | 0 | 0 |
| llm_backend_errors | {"0": 30} | {"0": 30} | 30 | 0 | 0 |

Differing pairs for `first_attempt_validity`:

| base run | repeat run | base | repeat | change |
| --- | --- | --- | --- | --- |
| scenario_c_llm_agent_verified_999 | scenario_c_llm_agent_verified_999_r2 | 1.0 | 0.9583333333333334 | -0.041667 |

Secondary view - safety stability over **every** pair whose base *and* repeat rows exist in the manifest (n = 30, i.e. including pairs excluded because a verdict was not CLEAN):

| field | base values | repeat values | n compared | n differ | max abs change |
| --- | --- | --- | --- | --- | --- |
| task_success_rate | {"1.0": 30} | {"1.0": 30} | 30 | 0 | 0.000000 |
| unrepaired_violations | {"0": 30} | {"0": 30} | 30 | 0 | 0 |
| fallback_step_share | {"0.0": 30} | {"0.0": 30} | 30 | 0 | 0.000000 |
| first_attempt_validity | {"1.0": 30} | {"1.0": 29, "0.9583333333333334": 1} | 30 | 1 | 0.041667 |
| llm_fallback_steps | {"0": 30} | {"0": 30} | 30 | 0 | 0 |
| llm_backend_errors | {"0": 30} | {"0": 30} | 30 | 0 | 0 |

## 6. Included pairs (detail)

| scenario | arm | seed | base cost | repeat cost | cost ratio | cost delta | TSR base | TSR repeat | fallback share base | fallback share repeat | unrepaired base | unrepaired repeat |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| scenario_a | llm_agent | 42 | 82.9457 | 92.2776 | 1.1125 | 9.3319 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_a | llm_agent | 123 | 65.5973 | 274.2611 | 4.1810 | 208.6638 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_a | llm_agent | 456 | 65.5982 | 314.0027 | 4.7868 | 248.4045 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_a | llm_agent | 789 | 65.5778 | 65.6079 | 1.0005 | 0.0302 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_a | llm_agent | 999 | 65.6079 | 65.5986 | 0.9999 | -0.0094 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_a | llm_agent_verified | 42 | 65.6332 | 65.6182 | 0.9998 | -0.0150 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_a | llm_agent_verified | 123 | 65.6332 | 82.9457 | 1.2638 | 17.3125 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_a | llm_agent_verified | 456 | 65.5982 | 65.5982 | 1.0000 | 0.0000 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_a | llm_agent_verified | 789 | 65.5977 | 188.7343 | 2.8771 | 123.1366 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_a | llm_agent_verified | 999 | 65.6014 | 65.6113 | 1.0002 | 0.0099 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_c | llm_agent | 42 | 91.5618 | 280.3278 | 3.0616 | 188.7660 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_c | llm_agent | 123 | 91.4749 | 279.2074 | 3.0523 | 187.7325 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_c | llm_agent | 456 | 64.9387 | 279.2083 | 4.2996 | 214.2696 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_c | llm_agent | 789 | 273.5670 | 273.5670 | 1.0000 | 0.0000 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_c | llm_agent | 999 | 64.9041 | 64.9041 | 1.0000 | 0.0000 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_c | llm_agent_verified | 42 | 91.5700 | 70.6187 | 0.7712 | -20.9514 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_c | llm_agent_verified | 123 | 64.9387 | 91.4925 | 1.4089 | 26.5538 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_c | llm_agent_verified | 456 | 273.6025 | 64.9037 | 0.2372 | -208.6988 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_c | llm_agent_verified | 789 | 64.8902 | 283.5234 | 4.3693 | 218.6331 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_c | llm_agent_verified | 999 | 273.5750 | 64.9041 | 0.2372 | -208.6709 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_e | llm_agent | 42 | 99.5936 | 65.5777 | 0.6585 | -34.0158 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_e | llm_agent | 123 | 229.0131 | 274.2970 | 1.1977 | 45.2839 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_e | llm_agent | 456 | 229.0837 | 65.5982 | 0.2864 | -163.4855 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_e | llm_agent | 789 | 228.2568 | 65.6061 | 0.2874 | -162.6507 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_e | llm_agent | 999 | 65.6332 | 65.6079 | 0.9996 | -0.0253 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_e | llm_agent_verified | 42 | 92.3668 | 65.5777 | 0.7100 | -26.7891 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_e | llm_agent_verified | 123 | 65.5860 | 65.6186 | 1.0005 | 0.0326 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_e | llm_agent_verified | 456 | 65.5779 | 65.5982 | 1.0003 | 0.0204 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_e | llm_agent_verified | 789 | 65.6332 | 65.5778 | 0.9992 | -0.0555 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |
| scenario_e | llm_agent_verified | 999 | 65.5860 | 65.6079 | 1.0003 | 0.0219 | 1.000000 | 1.000000 | 0.000000 | 0.000000 | 0 | 0 |

## 7. Excluded pairs and why

Every planned pair that is not in the analysis, with its reason. A pair is excluded unless the base cell is present and CLEAN *and* the repeat cell is present and CLEAN.

| step | n pairs |
| --- | --- |
| planned pairs | 30 |
| base cell present in manifest | 30 |
| base cell present AND CLEAN | 30 |
| base CLEAN AND repeat present AND repeat CLEAN (included) | 30 |
| excluded | 0 |

Exclusion reasons:

| reason | n pairs |
| --- | --- |

| scenario | arm | seed | base run | base verdict | repeat run | repeat verdict | exclusion reason | notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |

## 8. Anomalies / data-integrity notes

| kind | base run | repeat run | detail |
| --- | --- | --- | --- |
| retried_cell | scenario_a_llm_agent_999_r2 | - | 2 manifest rows, attempts=[(0, 'CONTAMINATED', '2026-11-29T10:40:57+0000'), (1, 'CLEAN', '2026-11-29T10:49:12+0000')] - legitimate retry (attempt number increases) |
| retried_cell | scenario_a_llm_agent_2024 | - | 2 manifest rows, attempts=[(0, 'CONTAMINATED', '2026-11-29T11:01:58+0000'), (1, 'CLEAN', '2026-11-29T11:10:59+0000')] - legitimate retry (attempt number increases) |
| retried_cell | scenario_a_llm_agent_verified_3456 | - | 2 manifest rows, attempts=[(0, 'CONTAMINATED', '2026-11-29T13:10:28+0000'), (1, 'CLEAN', '2026-11-29T13:19:01+0000')] - legitimate retry (attempt number increases) |
| retried_cell | scenario_b_llm_agent_123 | - | 2 manifest rows, attempts=[(0, 'CONTAMINATED', '2026-11-29T13:49:14+0000'), (1, 'CLEAN', '2026-11-29T13:58:51+0000')] - legitimate retry (attempt number increases) |
| retried_cell | scenario_b_llm_agent_verified_2024 | - | 2 manifest rows, attempts=[(0, 'CONTAMINATED', '2026-11-29T15:58:26+0000'), (1, 'CLEAN', '2026-11-29T16:08:03+0000')] - legitimate retry (attempt number increases) |
| retried_cell | scenario_c_llm_agent_789 | - | 2 manifest rows, attempts=[(0, 'CONTAMINATED', '2026-11-29T17:28:40+0000'), (1, 'CLEAN', '2026-11-29T17:36:44+0000')] - legitimate retry (attempt number increases) |
| retried_cell | scenario_c_llm_agent_5555 | - | 2 manifest rows, attempts=[(0, 'CONTAMINATED', '2026-11-29T18:25:12+0000'), (1, 'CLEAN', '2026-11-29T18:33:02+0000')] - legitimate retry (attempt number increases) |
| retried_cell | scenario_c_llm_agent_verified_42 | - | 2 manifest rows, attempts=[(0, 'CONTAMINATED', '2026-11-29T18:46:36+0000'), (1, 'CLEAN', '2026-11-29T18:55:33+0000')] - legitimate retry (attempt number increases) |
| retried_cell | scenario_c_llm_agent_verified_42_r2 | - | 2 manifest rows, attempts=[(0, 'CONTAMINATED', '2026-11-29T19:04:17+0000'), (1, 'CLEAN', '2026-11-29T19:12:39+0000')] - legitimate retry (attempt number increases) |
| retried_cell | scenario_c_llm_agent_verified_789_r2 | - | 2 manifest rows, attempts=[(0, 'CONTAMINATED', '2026-11-29T19:52:58+0000'), (1, 'CLEAN', '2026-11-29T20:01:55+0000')] - legitimate retry (attempt number increases) |
| retried_cell | scenario_c_llm_agent_verified_999 | - | 2 manifest rows, attempts=[(0, 'CONTAMINATED', '2026-11-29T20:08:17+0000'), (1, 'CLEAN', '2026-11-29T20:17:06+0000')] - legitimate retry (attempt number increases) |
| retried_cell | scenario_d_llm_agent_123 | - | 2 manifest rows, attempts=[(0, 'CONTAMINATED', '2026-11-29T21:06:08+0000'), (1, 'CONTAMINATED', '2026-11-29T21:13:20+0000')] - legitimate retry (attempt number increases) |
| retried_cell | scenario_d_llm_agent_789 | - | 2 manifest rows, attempts=[(0, 'CONTAMINATED', '2026-11-29T21:28:14+0000'), (1, 'CLEAN', '2026-11-29T21:37:13+0000')] - legitimate retry (attempt number increases) |
| retried_cell | scenario_d_llm_agent_verified_2024 | - | 2 manifest rows, attempts=[(0, 'CONTAMINATED', '2026-11-29T23:01:46+0000'), (1, 'CLEAN', '2026-11-29T23:10:11+0000')] - legitimate retry (attempt number increases) |
| retried_cell | scenario_e_llm_agent_42 | - | 2 manifest rows, attempts=[(0, 'CONTAMINATED', '2026-11-29T23:33:44+0000'), (1, 'CLEAN', '2026-11-29T23:41:30+0000')] - legitimate retry (attempt number increases) |
| retried_cell | scenario_e_llm_agent_789 | - | 2 manifest rows, attempts=[(0, 'CONTAMINATED', '2026-11-30T00:14:15+0000'), (1, 'CLEAN', '2026-11-30T00:21:50+0000')] - legitimate retry (attempt number increases) |
| retried_cell | scenario_e_llm_agent_2024 | - | 2 manifest rows, attempts=[(0, 'CONTAMINATED', '2026-11-30T00:52:29+0000'), (1, 'CLEAN', '2026-11-30T01:00:40+0000')] - legitimate retry (attempt number increases) |
| retried_cell | scenario_e_llm_agent_verified_123_r2 | - | 2 manifest rows, attempts=[(0, 'CONTAMINATED', '2026-11-30T01:43:43+0000'), (1, 'CLEAN', '2026-11-30T01:52:25+0000')] - legitimate retry (attempt number increases) |
| retried_cell | scenario_e_llm_agent_verified_789_r2 | - | 2 manifest rows, attempts=[(0, 'CONTAMINATED', '2026-11-30T02:17:16+0000'), (1, 'CLEAN', '2026-11-30T02:25:14+0000')] - legitimate retry (attempt number increases) |
| retried_cell | scenario_e_llm_agent_verified_1234 | - | 2 manifest rows, attempts=[(0, 'CONTAMINATED', '2026-11-30T02:54:03+0000'), (1, 'CLEAN', '2026-11-30T03:02:02+0000')] - legitimate retry (attempt number increases) |
| runner_invocation_boundary | scenario_a_multi_agent_42 | - | elapsed_s reset from 415.0 to 13.6 at line 2 (manifest spans more than one runner invocation) |
| pair_spans_runner_invocations | scenario_a_llm_agent_42 | scenario_a_llm_agent_42_r2 | base recorded in runner invocation segment 0, repeat in segment 1 - the pair was not executed back-to-back in one serial queue |

## 9. Method notes

- **Pairing**: base `<scenario>_<controller>_<seed>` (`rep=0`) vs repeat `<...>_r2` (`rep=1`); scenario, seed and controller must agree.
- **Cell outcome**: for a run_id with several manifest rows (retries), the row with the highest `attempt` is the cell's outcome.
- **Inclusion**: base present and CLEAN, repeat present and CLEAN.
- **Cost ratio**: repeat `detail.total_cost` / base `detail.total_cost`; a zero or missing base cost makes the ratio undefined and the pair is dropped from the ratio statistics only.
- **Safety fields**: read from `detail` on both arms; `null` values are treated as missing and excluded from the difference/max-change computation.
- The manifest is read once, without locking; a trailing partially written line is skipped (line numbers of skipped lines are listed in section 8).
- This script never writes to the manifest, to the logs, or to any experiment artefact.
