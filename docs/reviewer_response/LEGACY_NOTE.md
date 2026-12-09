# Legacy 3.0.2 provenance files (2026-11-08/09 screens)

The files `*_legacy_3.0.2.{md,csv}` in this directory are the per-cell provenance
records of the 2026-11-08/09 M2b/M2a screens, produced under CityLearn v3.0.2
(build commits 9588cb5e4 / 67d3e276b / 95b328d6e, release artifact
`dist/m2a-laguna-matrix-2026-11-08.zip`). They are retained unchanged for
historical traceability.

The paper's current (CityLearn v3.8.1) per-cell provenance is:
`e1_cells.csv` (60 M2b cells, both epochs), `m2b_reference_cells.csv`
(15 reference cells) and `count_audit/table7_rebuilt.md` (+ `.json`).
The 2026-11-08 screens are not directly comparable with the 3.8.1 screens
(different simulator version, different wall-clock regime) and no number in
the paper derives from the legacy files.

## The 381-era leg (lightning replacement, 2026-12-09)

The M2b leg of record was re-run on the lightning model; the 381-era leg's
own files are kept unchanged for historical traceability under the same
`*_legacy_paper_artifacts_381.*` suffix:

- `e1_cells_legacy_paper_artifacts_381.csv` (60 rows, the 381 leg's cells),
- `m2b_reference_cells_legacy_paper_artifacts_381.csv` (15 rows),
- `m2b_aggregation_decision_legacy_paper_artifacts_381.md` (the 381 leg's
  aggregation decision and its traceable values),
- `count_audit/table7_rebuilt_legacy_381.md` (the 381 leg's Table 7 rebuild).

No number in the paper derives from these files; they record what the
superseded leg said, so that the change of leg is auditable rather than
silent.
