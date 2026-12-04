# Contamination audit (attempt level)

| quantity | value |
| --- | --- |
| attempts recorded | 208 |
| attempts quarantined | 28 |
| cells | 180 |
| cells published CLEAN | 180 |
| cells needing more than one attempt | 12 |
| cells that never produced a clean attempt | 0 |

## Quarantine signatures

| parse failures | fallback steps | backend errors | HTTP 429 | attempts |
| --- | --- | --- | --- | --- |
| 0 | 2 | 2 | 2 | 7 |
| 1 | 1 | 0 | 0 | 6 |
| 0 | 1 | 1 | 1 | 6 |
| 0 | 3 | 3 | 3 | 6 |
| 1 | 2 | 1 | 1 | 2 |
| 0 | 4 | 4 | 4 | 1 |

## Quarantined attempts

| run_id | attempt | verdict | parse failures | fallback steps | backend errors | HTTP 429 |
| --- | --- | --- | --- | --- | --- | --- |
| scenario_a_llm_agent_1234 | 1 | CONTAMINATED | 1 | 1 | 0 | 0 |
| scenario_b_llm_agent_123 | 1 | CONTAMINATED | 0 | 1 | 1 | 1 |
| scenario_a_llm_agent_verified_5555 | 1 | CONTAMINATED | 1 | 2 | 1 | 1 |
| scenario_b_llm_agent_789 | 1 | CONTAMINATED | 0 | 1 | 1 | 1 |
| scenario_b_llm_agent_456 | 1 | CONTAMINATED | 1 | 2 | 1 | 1 |
| scenario_b_llm_agent_999 | 1 | CONTAMINATED | 0 | 2 | 2 | 2 |
| scenario_b_llm_agent_123 | 2 | CONTAMINATED | 0 | 1 | 1 | 1 |
| scenario_a_llm_agent_verified_5555 | 2 | CONTAMINATED | 0 | 3 | 3 | 3 |
| scenario_b_llm_agent_1234 | 1 | CONTAMINATED | 0 | 2 | 2 | 2 |
| scenario_b_llm_agent_789 | 2 | CONTAMINATED | 0 | 3 | 3 | 3 |
| scenario_b_llm_agent_456 | 2 | CONTAMINATED | 0 | 2 | 2 | 2 |
| scenario_b_llm_agent_999 | 2 | CONTAMINATED | 0 | 2 | 2 | 2 |
| scenario_b_llm_agent_123 | 3 | CONTAMINATED | 0 | 3 | 3 | 3 |
| scenario_a_llm_agent_verified_5555 | 3 | CONTAMINATED | 0 | 1 | 1 | 1 |
| scenario_b_llm_agent_456 | 3 | CONTAMINATED | 0 | 3 | 3 | 3 |
| scenario_b_llm_agent_1234 | 2 | CONTAMINATED | 0 | 2 | 2 | 2 |
| scenario_b_llm_agent_789 | 3 | CONTAMINATED | 0 | 3 | 3 | 3 |
| scenario_b_llm_agent_123 | 1 | CONTAMINATED | 0 | 2 | 2 | 2 |
| scenario_a_llm_agent_verified_5555 | 1 | CONTAMINATED | 0 | 3 | 3 | 3 |
| scenario_b_llm_agent_456 | 1 | CONTAMINATED | 0 | 1 | 1 | 1 |
| scenario_b_llm_agent_999 | 1 | CONTAMINATED | 0 | 4 | 4 | 4 |
| scenario_b_llm_agent_789 | 1 | CONTAMINATED | 0 | 2 | 2 | 2 |
| scenario_b_llm_agent_1234 | 1 | CONTAMINATED | 0 | 1 | 1 | 1 |
| scenario_c_llm_agent_verified_456 | 1 | CONTAMINATED | 1 | 1 | 0 | 0 |
| scenario_d_llm_agent_verified_999 | 1 | CONTAMINATED | 1 | 1 | 0 | 0 |
| scenario_d_llm_agent_verified_3456 | 1 | CONTAMINATED | 1 | 1 | 0 | 0 |
| scenario_e_llm_agent_1234 | 1 | CONTAMINATED | 1 | 1 | 0 | 0 |
| scenario_e_llm_agent_999_r2 | 1 | CONTAMINATED | 1 | 1 | 0 | 0 |

