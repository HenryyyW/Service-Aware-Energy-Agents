# Code-repair benchmark: analysis contract

Owner: Research (analysis). Producer: Backend A (execution). Status: **waiting
for the matrix** — `experiments/m2b_code_repair/` does not exist yet, so there
is nothing to analyse. This doc fixes what the analysis will consume so the
harness records it on the first run (the E1 lesson: an unrecorded level cannot
be analysed afterwards).

The task list and pre-registered criteria are on origin/main at
`experiments/m2b_code_repair_tasks.md` (amended: tasks 1-9 + 7b; LLM tasks
4/5/8 with seeds 42/123 and ≤3 iterations × 24 steps = 432-call ceiling;
deterministic tasks 1/2/3/6/7/9 = 1296 deterministic runs; functional criteria
(a)-(f); the deterministic_safety comparator runs on every task with 5-level
stratification).

## What each cell must record (analysis contract)

Per cell (one directory per task × seed × arm), the run already writes
`manifest.json`, `result.json`, `kpis.json`, `trajectories.jsonl`. For this
benchmark the harness must additionally emit `repair_audit.json` (or the same
fields under a `code_repair` key inside `manifest.json`):

| Field | Meaning |
|---|---|
| `task_id`, `arm`, `seed`, `diagnostic` | cell identity |
| `parses` | criterion (a) |
| `ran_clean_under_three_diagnostics` | (b): no NameError/AttributeError under {no diag, 1.08 pu, 0.92 pu} |
| `baseline_patch_differs` | (c): patched output ≠ baseline under the violating diagnostic |
| `diff_classifier_cosmetic` | (d): True = rejected as cosmetic |
| `verification_harness_accepts` | (e): no masking |
| `service_preserved` | (f): EV completion ≥ baseline and flex-load completion ≥ baseline where applicable (per-metric values welcome) |
| `llm_calls`, `llm_backend_errors`, `repair_iterations`, `repair_success_rate` | M2b-style agent telemetry for the keep rule |
| `stratification` (L1..L5 counts) | for the deterministic_safety comparator cells |
| `git_commit`, `git_dirty`, `scenario_config_sha256` | provenance (already standard) |

## Acceptance of record

`manifest.json` records, per cell: `keep` and `verdict` computed from the
driver-level criteria (a)-(f) only, plus `loop_claimed_success` (the pipeline's
own success flag) beside them as a **recorded claim, never the verdict** - the
first two runs proved the loop's flag untrustworthy (it claims success on
patches that crash), so no analysis or paper number may use it as acceptance.

## Analysis script

`docs/reviewer_response/code_repair_analysis.py` (read-only, no LLM calls):

- locates `experiments/m2b_code_repair/`; if absent, exits 0 printing
  "matrix not found — nothing to analyse" (no fabricated numbers);
- enumerates cells by run-id directory name (never `controller_type` — the
  standing counting trap);
- applies the M2b keep rule to LLM cells (`llm_backend_errors <= 2` AND
  `llm_calls >= iterations` AND telemetry recorded);
- reads criteria (a)-(f) from the recorded fields and reports any criterion
  that is **not recorded** as such rather than assuming it;
- aggregates per task and per arm: pass rate vs the pre-registered threshold
  (≥7/9 measured tasks), LLM call accounting vs the 432 ceiling, per-cell
  error/fallback shares, quarantine list;
- writes `docs/reviewer_response/code_repair_results.md` + `.json` with the
  per-task table and the five-level stratification summary for the
  deterministic_safety comparator.

Until cells exist the script only prints the not-found line; it has been run
against the current tree and exits 0.

---

## Dated clarification (2026-12-05, Research; appended, nothing above rewritten)

**Operative criteria set.** For the code-repair benchmark the operative
acceptance of record is **(a) parses, (b) ran clean, (d) not cosmetic,
(e) harness accepts, (f) detector/service preserved**. ``c_output_differs`` is
recorded and published per cell but is **not** a requirement: it is computed on
one fixed comparison probe that is not the defect's violating diagnostic, so it
cannot separate "the repair acts only under the defect scenario" from "nothing
changed" (``experiments/run_code_repair.py`` sets ``f_service_preserved`` from
the defect's own detector on the patched controller, and its ``keep`` already
required (a),(b),(d),(f)). The recorded 5-of-9 run used the same operative set:
its own text states that 4 of its 5 repairs had ``c_output_differs=False``
while all of them passed (e) and (f). Under a reading that requires (c) both
the recorded run and the 2026-12-05 re-measurement score 1 of 9; this
clarification changes no verdict in either run (the recomputed verdicts equal
the runner's own ``keep``/``verdict`` on all 20 cells of both arms, checked by
``code_repair_analysis.py``).

**Which pre-registration text is operative, and why.** The pre-registration is
split between two documents: this contract lists six criteria (a)-(f), while
``experiments/m2b_code_repair_tasks.md`` (line 7) lists five, with
``(d) = harness`` and ``(e) = service``. The two describe the same gate at
different levels: this contract's (e) "no masking" is the harness-acceptance
level the tasks doc calls (d), and its (f) "service preserved" is the tasks
doc's (e), which the runner implements as the defect's own detector passing on
the patched controller. For the code-repair benchmark the **operative set is
the one in this clarification** - (a),(b),(d),(e),(f) as named in
``run_code_repair.py``'s recorded criteria block - because that is what the
runner records per cell, so an analysis can recompute it. ``c_output_differs``
is published beside every verdict in the results document.

**Publishing rule that follows.** Any published repair count must state the
operative definition and the strict-reading count beside it, and the
deterministic comparator's 0 of 9 must be published with its executable atomic
transformation coverage (``experiments/code_repair_transformation_coverage.py``:
2 of 9 measured tasks admit a detector-flipping atom), so the comparator's
score is never read as a full-scope attempt.
