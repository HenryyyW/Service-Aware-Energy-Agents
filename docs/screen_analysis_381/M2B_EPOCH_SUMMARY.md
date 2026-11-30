# M2b epoch x arm summary (final cell artifacts, CityLearn 3.8.1)

Computed from the 60 final `result.json` files under `paper_artifacts_381/m2b/`. Reporting rule: **median + min/max + n**; no means, no confidence intervals. Cost differences are distribution overlap, not a ranking.

## detection / llm_agent (n = 15 cells)

| metric | median | min | max | n |
| --- | --- | --- | --- | --- |
| total_cost | 417.2824 | 331.3269 | 418.7091 | 15 |
| ev_completion_rate | 1.0000 | 0.1429 | 1.0000 | 15 |
| voltage_violations | 0.0000 | 0.0000 | 0.0000 | 15 |
| task_success_rate | 1.0000 | 1.0000 | 1.0000 | 15 |
| first_attempt_validity | 0.0000 | 0.0000 | 0.0000 | 15 |
| repair_iterations | 0.0000 | 0.0000 | 0.0000 | 15 |
| llm_calls | 24.0000 | 24.0000 | 24.0000 | 15 |
| llm_fallback_steps | 0.0000 | 0.0000 | 0.0000 | 15 |
| fallback_step_share | 0.0000 | 0.0000 | 0.0000 | 15 |
| unrepaired_violations | 240.0000 | 240.0000 | 312.0000 | 15 |
| backend_errors | 0.0000 | 0.0000 | 0.0000 | 15 |
| parse_failures | 0.0000 | 0.0000 | 0.0000 | 15 |

fail-safe cells (fallback>0, 0 backend errors, 0 unrepaired violations): 0/15

## detection / llm_agent_verified (n = 15 cells)

| metric | median | min | max | n |
| --- | --- | --- | --- | --- |
| total_cost | 165.1478 | 120.2805 | 172.6582 | 15 |
| ev_completion_rate | 0.0000 | 0.0000 | 0.0000 | 15 |
| voltage_violations | 0.0000 | 0.0000 | 0.0000 | 15 |
| task_success_rate | 1.0000 | 1.0000 | 1.0000 | 15 |
| first_attempt_validity | 0.0000 | 0.0000 | 0.0000 | 15 |
| repair_iterations | 48.0000 | 48.0000 | 48.0000 | 15 |
| llm_calls | 48.0000 | 48.0000 | 48.0000 | 15 |
| llm_fallback_steps | 24.0000 | 24.0000 | 24.0000 | 15 |
| fallback_step_share | 1.0000 | 1.0000 | 1.0000 | 15 |
| unrepaired_violations | 0.0000 | 0.0000 | 0.0000 | 15 |
| backend_errors | 0.0000 | 0.0000 | 0.0000 | 15 |
| parse_failures | 0.0000 | 0.0000 | 0.0000 | 15 |

fail-safe cells (fallback>0, 0 backend errors, 0 unrepaired violations): 15/15

## recovery / llm_agent (n = 15 cells)

| metric | median | min | max | n |
| --- | --- | --- | --- | --- |
| total_cost | 417.3311 | 317.2072 | 418.6619 | 15 |
| ev_completion_rate | 1.0000 | 0.1429 | 1.0000 | 15 |
| voltage_violations | 0.0000 | 0.0000 | 0.0000 | 15 |
| task_success_rate | 1.0000 | 1.0000 | 1.0000 | 15 |
| first_attempt_validity | 0.0000 | 0.0000 | 0.0000 | 15 |
| repair_iterations | 0.0000 | 0.0000 | 0.0000 | 15 |
| llm_calls | 24.0000 | 24.0000 | 24.0000 | 15 |
| llm_fallback_steps | 0.0000 | 0.0000 | 0.0000 | 15 |
| fallback_step_share | 0.0000 | 0.0000 | 0.0000 | 15 |
| unrepaired_violations | 240.0000 | 240.0000 | 312.0000 | 15 |
| backend_errors | 0.0000 | 0.0000 | 0.0000 | 15 |
| parse_failures | 0.0000 | 0.0000 | 0.0000 | 15 |

fail-safe cells (fallback>0, 0 backend errors, 0 unrepaired violations): 0/15

## recovery / llm_agent_verified (n = 15 cells)

| metric | median | min | max | n |
| --- | --- | --- | --- | --- |
| total_cost | 417.8504 | 325.9305 | 421.1716 | 15 |
| ev_completion_rate | 1.0000 | 0.1429 | 1.0000 | 15 |
| voltage_violations | 0.0000 | 0.0000 | 0.0000 | 15 |
| task_success_rate | 1.0000 | 1.0000 | 1.0000 | 15 |
| first_attempt_validity | 0.0000 | 0.0000 | 0.0000 | 15 |
| repair_iterations | 24.0000 | 24.0000 | 24.0000 | 15 |
| llm_calls | 48.0000 | 48.0000 | 48.0000 | 15 |
| llm_fallback_steps | 0.0000 | 0.0000 | 0.0000 | 15 |
| fallback_step_share | 0.0000 | 0.0000 | 0.0000 | 15 |
| unrepaired_violations | 0.0000 | 0.0000 | 0.0000 | 15 |
| backend_errors | 0.0000 | 0.0000 | 0.0000 | 15 |
| parse_failures | 0.0000 | 0.0000 | 0.0000 | 15 |

fail-safe cells (fallback>0, 0 backend errors, 0 unrepaired violations): 0/15

## Cost distribution overlap (detection epoch)

- detection: unverified [331.33, 418.71] (n=15) vs verified [120.28, 172.66] (n=15) -> overlap width 0.00 USD (disjoint)
- recovery: unverified [317.21, 418.66] (n=15) vs verified [325.93, 421.17] (n=15) -> overlap width 92.73 USD (intervals overlap)

## Provenance note

429 contamination: every cell whose run contained an HTTP 429 backend error was quarantined by the serial runner and retried; quarantined cells are excluded from these numbers. The spread above is therefore NOT a 429 artefact - it is the hosted proposer's own nondeterminism (same prompt, same seed, temperature 0: repeated runs return different byte sequences).

