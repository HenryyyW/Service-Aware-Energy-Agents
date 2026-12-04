# Paired-repeat analysis

A repeat cell is the SAME scenario/arm/seed as a base cell, run again later in the same leg.  The cost ratio (repeat / base) is the screen's own measure of how reproducible one hosted-proposer cell is.

## 1. Counts

| quantity | value |
| --- | --- |
| pairs included | 30 |
| pairs with a cost ratio | 30 |

## 2. Cost ratio (repeat cost / base cost)

| slice | median | min | max | n |
| --- | --- | --- | --- | --- |
| overall | 0.9948 | 0.3363 | 5.3895 | 30 |
| a | 0.9650 | 0.6652 | 1.9263 | 10 |
| c | 1.1290 | 0.5729 | 1.5508 | 10 |
| e | 0.9539 | 0.3363 | 5.3895 | 10 |
| llm_agent | 1.0019 | 0.5729 | 5.3895 | 15 |
| llm_agent_verified | 0.9472 | 0.3363 | 2.3512 | 15 |

## 3. Safety-metric stability (base vs repeat)

| field | pairs compared | pairs that differ |
| --- | --- | --- |
| task_success_rate | 30 | 0 |
| unrepaired_violations | 30 | 0 |
| fallback_step_share | 30 | 0 |
| first_attempt_validity | 30 | 0 |
| llm_fallback_steps | 30 | 0 |
| llm_backend_errors | 30 | 0 |

## 4. Per-pair detail

| scenario | arm | seed | base cost | repeat cost | cost ratio |
| --- | --- | --- | --- | --- | --- |
| a | llm_agent | 42 | 73.27 | 72.01 | 0.9828 |
| a | llm_agent | 123 | 69.06 | 69.18 | 1.0019 |
| a | llm_agent | 456 | 98.92 | 190.54 | 1.9263 |
| a | llm_agent | 789 | 72.47 | 67.09 | 0.9257 |
| a | llm_agent | 999 | 65.67 | 77.70 | 1.1832 |
| a | llm_agent_verified | 42 | 81.44 | 77.14 | 0.9472 |
| a | llm_agent_verified | 123 | 77.44 | 81.65 | 1.0544 |
| a | llm_agent_verified | 456 | 85.26 | 72.75 | 0.8533 |
| a | llm_agent_verified | 789 | 131.18 | 90.06 | 0.6866 |
| a | llm_agent_verified | 999 | 122.88 | 81.74 | 0.6652 |
| c | llm_agent | 42 | 75.51 | 86.54 | 1.1460 |
| c | llm_agent | 123 | 66.65 | 76.77 | 1.1518 |
| c | llm_agent | 456 | 122.87 | 70.40 | 0.5729 |
| c | llm_agent | 789 | 76.75 | 79.67 | 1.0380 |
| c | llm_agent | 999 | 57.45 | 89.09 | 1.5508 |
| c | llm_agent_verified | 42 | 79.37 | 122.43 | 1.5425 |
| c | llm_agent_verified | 123 | 76.75 | 69.80 | 0.9094 |
| c | llm_agent_verified | 456 | 76.01 | 108.79 | 1.4312 |
| c | llm_agent_verified | 789 | 62.05 | 68.99 | 1.1120 |
| c | llm_agent_verified | 999 | 75.70 | 56.07 | 0.7407 |
| e | llm_agent | 42 | 72.71 | 71.83 | 0.9879 |
| e | llm_agent | 123 | 196.44 | 150.48 | 0.7660 |
| e | llm_agent | 456 | 95.23 | 87.59 | 0.9198 |
| e | llm_agent | 789 | 87.13 | 69.62 | 0.7990 |
| e | llm_agent | 999 | 75.89 | 409.00 | 5.3895 |
| e | llm_agent_verified | 42 | 90.87 | 126.97 | 1.3973 |
| e | llm_agent_verified | 123 | 82.91 | 83.05 | 1.0017 |
| e | llm_agent_verified | 456 | 222.46 | 74.81 | 0.3363 |
| e | llm_agent_verified | 789 | 78.23 | 70.71 | 0.9039 |
| e | llm_agent_verified | 999 | 69.29 | 162.92 | 2.3512 |

