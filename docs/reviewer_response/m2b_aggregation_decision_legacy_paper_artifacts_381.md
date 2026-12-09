# M2b Table 7 rebuild (CityLearn v3.8.1): aggregation decision + traceable values

Supersedes `m2b_aggregation_decision_legacy_3.0.2.md` (kept for history; see
`LEGACY_NOTE.md`). Recomputed 2026-11-30 from the 60 final M2b cell artifacts
(`paper_artifacts_381/m2b/`, CityLearn v3.8.1, commit `f1434b2c`,
`git_dirty=false`); per-cell values in `e1_cells.csv`.

## Aggregation decision (binding for the paper)

- **Cell basis = the artifact rule, per epoch and per arm, never pooled.** A
  cell counts as CLEAN when its own `result.json` shows
  `status=completed`, zero `llm_backend_errors`, zero
  `llm_raw_parse_failures`, and (detection epoch) zero
  `llm_unrepaired_violations` with the deterministic replacement recorded —
  the intended fail-safe. All 60 cells satisfy it (CLEAN 60 / CONTAMINATED 0).
  Two stale `CONTAMINATED` rows in the append-only runner manifest predate the
  fail-safe rule and are documented in `count_audit/table7_rebuilt.md`.
- **Costs are medians [min, max] with n, never means.** A single hosted-proposer
  run is not reproducible (the 381-era **laguna** M2a screen: same-version
  repeats of one M2a cell cost 65.60/65.63/65.63/85.23 USD, ~30% spread; the
  verified arm reached 4.2× once), so run-level confidence intervals on
  LLM-arm costs are not defensible. The same rule applies to the M2a screen
  and to the reference comparison. (The 383 M2a screen runs on a different
  hosted model; its own repeat-cost ratio is reported in the paper's
  `m2a.repeat_pairs` quantity and the reviewer's
  `docs/screen_analysis_383/REPEATS.md`.)
- **Cost differences are distribution overlap, never rankings.** Detection
  epoch: verified [120.28, 172.66] vs unverified [331.33, 418.71] — disjoint
  (overlap 0.00 USD). Recovery epoch: verified [325.93, 421.17] vs unverified
  [317.21, 418.66] — overlap 92.73 USD. Reference [117.96, 219.84].
- **Unsafe acceptance** = summed `llm_unrepaired_violations` over the set:
  unverified 240–312 per cell (10–13 per step) in all 30 unverified cells;
  verified 0 in all 30 cells.
- **Repair success rate** is derived only for the recovery epoch (1.000 in all
  15 verified cells). In the detection epoch re-prompts are corrupted by
  design, so no repair rate is derived; the epoch is reported as
  detection-plus-replacement (24/24 steps).
- **Reference** = the 15 deterministic `multi_agent` 24-step pool-TOU cells at
  seeds 42/123/456 across scenarios A–E (`m2b_reference_cells.csv`; median
  183.03 [117.96, 219.84] USD, per-scenario means 189.61/133.75/186.24/189.61/
  189.61). The retired 3.0.2 reference (65.52 USD basis) is not comparable.

## Traceable values (all recomputable from `e1_cells.csv`)

| quantity | value | trace |
|---|---|---|
| detection / unverified cost | median 417.28 [331.33, 418.71] | `e1_cells.csv` total_cost, 15 rows |
| detection / verified cost | median 165.15 [120.28, 172.66] | `e1_cells.csv` total_cost, 15 rows |
| recovery / unverified cost | median 417.33 [317.21, 418.66] | `e1_cells.csv` total_cost, 15 rows |
| recovery / verified cost | median 417.85 [325.93, 421.17] | `e1_cells.csv` total_cost, 15 rows |
| reference cost | median 183.03 [117.96, 219.84] | `m2b_reference_cells.csv`, 15 rows |
| unsafe acceptance, unverified | 240–312 per cell (10–13/step) | `e1_cells.csv` llm_unrepaired_violations |
| unsafe acceptance, verified | 0 in all 30 cells | `e1_cells.csv` llm_unrepaired_violations |
| backend errors / parse failures | 0 in all 60 cells | `e1_cells.csv` llm_backend_errors / llm_raw_parse_failures |
| corrupted proposals, detection verified | 48 per cell (24 first + 24 re-prompts) | `e1_cells.csv` hostile_corrupted_proposals, hostile_corrupt_reprompts |
| fallback steps, detection verified | 24/24 per cell | `e1_cells.csv` llm_fallback_steps |
| repair success, recovery verified | 1.000 in all 15 cells | `e1_cells.csv` repair_success_rate |