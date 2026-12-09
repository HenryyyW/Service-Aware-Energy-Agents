# M2b Table 7 rebuild (CityLearn v3.8.1): aggregation decision + traceable values

Supersedes `m2b_aggregation_decision_legacy_3.0.2.md` (kept for history; see
`LEGACY_NOTE.md`) and `m2b_aggregation_decision_legacy_paper_artifacts_381.md`
(the 381-era leg's decision, kept for history). Recomputed 2026-12-09 from the
60 final M2b cell artifacts of the **lightning** leg of record
(`paper_artifacts_384/m2b/`, CityLearn v3.8.1, commits `51997f10 .. 50b9e987`,
20 of the 60 cells with `git_dirty=true` — the provenance is disclosed in the
paper's appendix); per-cell values in `e1_cells.csv`, epoch x arm medians in
`m2b_epoch_summary_384.md`.

## Aggregation decision (binding for the paper)

- **Cell basis = the artifact rule, per epoch and per arm, never pooled.** A
  cell counts as CLEAN when its own `result.json` shows
  `status=completed`, zero `llm_backend_errors`, zero
  `llm_raw_parse_failures`, and (detection epoch) zero
  `llm_unrepaired_violations` with the deterministic replacement recorded —
  the intended fail-safe. All 60 cells satisfy it (CLEAN 60 / CONTAMINATED 0).
  The leg's attempt manifest records 70 attempts in total: 60 CLEAN, **10
  quarantined** (8 parse failures, 2 backend errors, no rate-limit refusal),
  7 cells retried, **0 cells never clean**; every quarantined attempt is
  re-run and shipped as evidence under `paper_artifacts_384/m2b_contaminated/`
  and contributes no number to this table.
- **Costs are medians [min, max] with n, never means.** A single hosted-proposer
  run is not reproducible: the M2a screen's 30 base/repeat pairs (the same cell
  re-run later in the leg) have a cost ratio of median 0.9948 with a range of
  [0.3363, 5.3895] (`docs/screen_analysis_383/REPEATS.md`, reported in the
  paper as `m2a.repeat_pairs`), so run-level confidence intervals on LLM-arm
  costs are not defensible. The same rule applies to the M2a screen and to the
  reference comparison.
- **Cost differences are distribution overlap, never rankings.** Detection
  epoch: verified [160.33, 307.84] vs unverified [357.15, 456.29] — disjoint
  (overlap 0.00 USD). Recovery epoch: verified [302.66, 450.99] vs unverified
  [349.46, 455.61] — overlap 101.53 USD. Reference [209.03, 315.59]; the
  recovery epoch's verified arm overlaps it by 12.94 USD, the detection
  epoch's verified arm by 98.81 USD.
- **Unsafe acceptance** = summed `llm_unrepaired_violations` over the set:
  unverified 240–312 per cell (10–13 per step) in all 30 unverified cells;
  verified 0 in all 30 cells.
- **Repair success rate** is derived only for the recovery epoch (1.000 in all
  15 verified cells). In the detection epoch re-prompts are corrupted by
  design, so no repair rate is derived; the epoch is reported as
  detection-plus-replacement (24/24 steps).
- **Reference** = the 15 deterministic `multi_agent` 24-step pool-TOU cells at
  seeds 42/123/456 across scenarios A–E (`m2b_reference_cells.csv`; median
  226.42 [209.03, 315.59] USD, per-scenario means 224.53/310.62/213.59/224.53/
  224.53). The retired 3.0.2 reference (65.52 USD basis) is not comparable.

## Traceable values (all recomputable from `e1_cells.csv`)

| quantity | value | trace |
|---|---|---|
| detection / unverified cost | median 448.47 [357.15, 456.29] | `e1_cells.csv` total_cost, 15 rows |
| detection / verified cost | median 168.32 [160.33, 307.84] | `e1_cells.csv` total_cost, 15 rows |
| recovery / unverified cost | median 441.50 [349.46, 455.61] | `e1_cells.csv` total_cost, 15 rows |
| recovery / verified cost | median 429.94 [302.66, 450.99] | `e1_cells.csv` total_cost, 15 rows |
| reference cost | median 226.42 [209.03, 315.59] | `m2b_reference_cells.csv`, 15 rows |
| unsafe acceptance, unverified | 240–312 per cell (10–13/step) | `e1_cells.csv` llm_unrepaired_violations |
| unsafe acceptance, verified | 0 in all 30 cells | `e1_cells.csv` llm_unrepaired_violations |
| backend errors / parse failures | 0 in all 60 published cells | `e1_cells.csv` llm_backend_errors / llm_raw_parse_failures |
| quarantined attempts | 10 (8 parse failures, 2 backend errors, 0 rate-limit) | `paper_artifacts_384/m2b/screen_manifest.jsonl` |
| corrupted proposals, detection verified | 48 per cell (24 first + 24 re-prompts) | `e1_cells.csv` hostile_corrupted_proposals, hostile_corrupt_reprompts |
| fallback steps, detection verified | 24/24 per cell | `e1_cells.csv` llm_fallback_steps |
| repair success, recovery verified | 1.000 in all 15 cells | `e1_cells.csv` repair_success_rate |
