# M2b epoch x arm summary (final cell artifacts, CityLearn 3.8.1)

Computed from the 60 final `result.json` files under `paper_artifacts_384/m2b/`. Reporting rule: **median + min/max + n**; no means, no confidence intervals. Cost differences are distribution overlap, not a ranking.

## detection / llm_agent (n = 15 cells)

| metric | median | min | max | n |
| --- | --- | --- | --- | --- |
| total_cost | 448.4693 | 357.1496 | 456.2929 | 15 |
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
| total_cost | 168.3172 | 160.3310 | 307.8367 | 15 |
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
| total_cost | 441.5027 | 349.4590 | 455.6082 | 15 |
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
| total_cost | 429.9418 | 302.6575 | 450.9936 | 15 |
| ev_completion_rate | 0.8000 | 0.0000 | 1.0000 | 15 |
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

- detection: unverified [357.15, 456.29] (n=15) vs verified [160.33, 307.84] (n=15) -> overlap width 0.00 USD (disjoint)
- recovery: unverified [349.46, 455.61] (n=15) vs verified [302.66, 450.99] (n=15) -> overlap width 101.53 USD (intervals overlap)

## Provenance note

Quarantined attempts (backend errors, parse failures, or a fallback step outside the detection epoch's fail-safe rule) are excluded from these numbers by the serial runner and shipped separately as evidence. The spread above is therefore NOT a transport artefact - it is the hosted proposer's own nondeterminism (same prompt, same seed, temperature 0: repeated runs return different byte sequences).
