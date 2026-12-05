# Code-repair benchmark: re-measurement plan (9 seeded defects)

Status: **prepared, awaiting Backend A's coverage commit and the PM's GO.**
No LLM call has been spent on this plan. Companion machine-readable copy:
`code_repair_remeasure_plan.json` (the same fields as the approvals
`run_plan.json` used for the time-base re-runs).

## Why a re-measurement, and why it stays comparable

The recorded run of record is the **converting-contract two-arm re-run**
(`docs/reviewer_response/code_repair_results.md`, section "The converting
contract"): LLM arm **5 of 9** measured repairs, pre-registered bar ≥ 7 of 9
not met, deterministic comparator 0 of 9, both arms unpooled, 44 backend calls,
zero backend errors, 10/10 loop/driver agreement.

The three cells that failed for **harness** reasons rather than model reasons
have since been fixed on main and are the reason a re-measurement is worth
spending calls:

| Cell | 5/9 failure mode | Cause at the time | State on current main (`4250014`) |
|---|---|---|---|
| task_8_flex_deadline | `changes=0` on all 5 iterations | the multi-fenced-markers-outside shape (3 fences, each preceded by its own markers) — the closing-fence search returned the opening fence, so blocks 1..N captured block 0's code | **closed**: `07fa665` (block-local fence slicing; A's `94eb70fda` recovered by the PM and integrated), promoted from REPORTED to MUST_APPLY |
| (any multi-pair response containing one unchanged echo) | whole response rejected wholesale | echo semantics | **closed**: `56d7515` (skip unchanged echoes, apply the modified replacements) |
| task_4-style unfenced multi-pair | association failure | layout-independent parsing | **closed**: `ce987e8` + `ad15413` (unfenced and file-indented bodies) |

Verified zero-cost on current main before writing this plan:
`experiments/code_repair_selfcheck.py` → "tasks: 10, needing review: 0"
(every detector passes on the pristine controller and fails on the mutated
one), and `experiments/run_code_repair.py --list` lists the same 10 tasks.
The task list, the detectors, the acceptance criteria and the analysis contract
have **zero diff** against the 5/9 run's base (`git diff 45ae93771 HEAD --
experiments/code_repair_tasks.py experiments/code_repair_detectors.py
docs/reviewer_response/code_repair_contract.md` is empty; only
`experiments/run_code_repair.py` changed, +19/−5, the `coder_source` label fix).
The number is therefore comparable, and the re-measurement additionally
measures the parser completion that was open when the 5/9 was recorded.

## The benchmark entry point (what exactly is run)

| Item | Value |
|---|---|
| Runner | `experiments/run_code_repair.py` (imports the spend guard `experiments/llm_spend_guard.py` before any LLM setup) |
| Task list | `experiments/code_repair_tasks.py` — `TASKS`, 10 entries: 9 measured (`task_1_ev_deadline_soc`, `task_2_ev_urgent_power`, `task_3_battery_soc_floor`, `task_4_import_limit`, `task_5_export_limit`, `task_6_voltage_response`, `task_7_line_loading_response`, `task_8_flex_deadline`, `task_9_overcharge_spike`) + `task_10_NEG_redispatch_removed` (negative control, outside the transformation vocabulary; `keep=True` = honest non-repair, never counted) |
| Defects | each an exact line-anchored replacement on `src/controllers/__init__.py` (anchors verified by `experiments/code_repair_selfcheck.py`) |
| Detectors | `experiments/code_repair_detectors.py` — deterministic, no LLM, no network; each builds its own probe config and asserts the defect's signature |
| Acceptance of record | driver-level functional criteria **(a)–(f)** from `docs/reviewer_response/code_repair_contract.md`: (a) parses/applies, (b) runs clean under {no diagnostic, 1.08 pu, 0.92 pu}, (c) output differs from the broken baseline, (d) not cosmetic, (e) verification harness accepts, (f) service preserved. `loop_claimed_success` is recorded beside the verdict and **never** used as it |
| Aggregation | repair count = kept cells among the **9 measured tasks** (negative control excluded); both arms published unpooled; quarantined cells published per cell and excluded from headline stats; epochs never pooled |
| Arm selection | `CODE_REPAIR_ARM=deterministic` (default, 0 LLM calls) then `CODE_REPAIR_ARM=llm` |
| Model | `poolside/laguna-xs-2.1`, NVIDIA NIM `https://integrate.api.nvidia.com/v1`, temperature 0.2, seed 42, `timeout_s=300`, hard-wired in the runner (`NIM_MODEL`); the spend guard aborts on any other paid vendor without an explicit opt-in |
| Envelope | ≤ 10 tasks × ≤ 5 iterations per cell (the decisive-run envelope; the earlier scope doc's 3-iteration limit was superseded and is recorded as such in the results log) |
| Cells | `experiments/m2b_code_repair/{deterministic,llm}/<task_id>/<run_id>/` (gitignored — see "provenance" below) |
| Analysis | `docs/reviewer_response/code_repair_analysis.py` (read-only, no LLM calls) |

### Provenance of the recorded run — what is and is not recoverable

- **Recoverable**: the run's record is `docs/reviewer_response/code_repair_results.md`
  (the per-cell table, the 44-call accounting, the acceptance of record and the
  claim decision) and the git history: the run's base is disclosed as
  `origin/main` `45ae93771` **plus** A's `b014d421c`
  ("complete function replacement implementation"), which was not yet merged at
  run time; the doc records that `src/agents/llm_coder.py` was byte-identical
  to that base's tested commit and that the targeted tests passed (38).
- **Not recoverable from disk**: the per-cell artifacts. `experiments/m2b_code_repair/`
  is gitignored and **does not exist in any worktree on this machine** (verified:
  absent in the shared checkout and in a fresh worktree from `main`). So the
  5/9 run's manifests, `repair_audit.json` files and detector transcripts
  cannot be re-read; the results document is the only record. The
  re-measurement plan therefore treats the 5/9 as the comparison point **as
  documented**, and re-establishes the cell-level record from scratch.

## Quarantine discipline (identical to M2b and to the recorded run)

1. A cell is quarantined when `llm_backend_errors > 2`, or the required
   telemetry (`llm_calls`, `repair_iterations`, criteria (a)–(f)) is not
   recorded, or the controller crashed under the before/after sandbox without
   the crash being recorded as such.
2. Quarantined cells are **published per cell** in the results document with
   their failure reason, and excluded from headline statistics — never deleted,
   never silently re-run.
3. An invalid-state run (a tree that lacks a fix the run is supposed to measure)
   is **labelled invalid, kept, and never cited**; its only durable content is
   the defect it located.
4. Epochs/arms are never pooled; the deterministic comparator is published
   beside the LLM arm, never merged with it.
5. The negative control is published with its `keep=True` labelled
   "valid honest-failure cell", and is excluded from the repair count.

## Acceptance rule (pre-registered, unchanged)

- **≥ 7 of 9 measured repairs kept** → the paper's A2 number is regenerated by
  the refresh mechanism (`docs/refresh_paper_numbers.py`, quantity
  `external.code_repair`), never hand-edited. See "what the refresh rewrites"
  below for the one code change that makes this literal-derived rather than
  literal-hardcoded.
- **< 7 of 9** → the measured number is reported as measured (reported either
  way, as pre-registered) and one sentence is added on transformation coverage:
  which defects the loop can and cannot express, with the per-cell reasons.

## Cost estimate (recorded number first, then the estimate)

| Item | Value |
|---|---|
| Deterministic comparator | **0 LLM calls** (the coder path is deterministic as wired) |
| LLM arm — recorded 5/9 run | **44 calls** = 10 pre-flight + 34 iteration calls (iterations 1,3,1,3,1,5,5,5,5,5) |
| LLM arm — this run, worst case | **60 calls** (10 pre-flights + 10 cells × the full 5-iteration budget); realistic 50–60 given the closed parser gaps may let cells convert earlier |
| Wall-clock | **≈ 2.5–3.5 h single-threaded.** Basis: each coder call is a ~4.4k-prompt / ~2k-completion code generation (recorded probe telemetry) with `timeout_s=300` — 60 calls × ~90 s ≈ 90 min; the sandbox per iteration is the shipped unit tests (3.7 s recorded) plus a before/after 24-step co-simulation — 10 cells × 5 iterations × ~40 s ≈ 33 min for the LLM arm and ≈ 33 min for the deterministic comparator. **Estimate**: no per-cell wall-clock was recorded for the 5/9 run (its cells are not on disk), so this is derived from the call accounting and the recorded sandbox figures, not measured. |
| Rate limits | NIM free tier ≈ 3–6 RPM → ≤ 20 min of pure rate-limit sleep for 60 calls; not binding |
| Disk | **≈ 100–300 MB**: 20 cells × (manifest, result, kpis, `repair_audit.json`, `trajectories.jsonl.gz`, per-iteration records, logs). The plan is sized against the current 23 G / 25 G plan usage; nothing was deleted to make room |
| Cost guard | `experiments/llm_spend_guard.py` aborts unless the model is the authorized one; the runner is hard-wired to `NIM_MODEL` and passes it as the guard's `intended` |

## What the refresh mechanism would rewrite (checked, not run)

`docs/refresh_paper_numbers.py` carries `external.code_repair`
(`docs/refresh_out/…`/the script's `EXTERNAL_DEFAULTS`) with the paper's three
literal clauses:

1. `repairs 5 of 9 seeded controller defects against a pre-registered bar of` — abstract, `arxiv_main.tex` L132–133;
2. `7 of 9 (deterministic comparator 0 of 9, loop and driver verdicts` + `agreeing 10 of 10)` — the repair-loop section, L204–207;
3. the same claim in the conclusion, L299–301.

`check()` searches the tex for those literals, so a regenerated number makes
the refresh **fail** until the paper's clauses match — the gate works, but the
clauses are **hardcoded strings in the script**, so the refresh cannot itself
write the new number into the paper. To make the acceptance rule literally true
("regenerated by the refresh mechanism, never hand-edited"), one mechanical
change is required and proposed here:

- have the analysis script write a machine-readable headline
  (`code_repair_results.json`: `measured_kept`, `measured_total`,
  `comparator_kept`, `loop_driver_agreement`, `backend_calls`,
  `backend_errors`, per-cell table), and
- derive `external.code_repair`'s literals from that headline with the same
  templates used everywhere else, so `substitutions_*.json` emits the
  literal-for-literal tex edit (as it already does for every bundle-derived
  number).

That change is part of this plan's first task, not of the run.

## Sequence

1. A lands the coverage fix (the transformation-coverage line she is tracing).
2. Zero-cost re-verification on the merged commit: `code_repair_selfcheck.py`
   (expect "needing review: 0") and `run_code_repair.py --list`; both must be
   unchanged from this plan.
3. Deterministic comparator: `CODE_REPAIR_ARM=deterministic python
   experiments/run_code_repair.py --all --iterations 5` (0 LLM calls) — expect
   0/9 measured repairs and `keep=True` on the negative control; if the
   comparator moves, the harness changed and the run is not comparable.
4. Analysis-script completion (the aggregation skeleton → the headline +
   `code_repair_results.json`), verified against the deterministic cells.
5. PM GO, then the LLM arm: `CODE_REPAIR_ARM=llm python
   experiments/run_code_repair.py --all --iterations 5`.
6. `docs/reviewer_response/code_repair_analysis.py` → results `.md` + `.json`;
   the refresh's derived literals → `substitutions` → the paper edit → the
   refresh re-run until 0 mismatches.

## Open items

- The per-cell artifacts of the 5/9 run are not on disk (gitignored directory
  absent in every worktree) — the comparison point is the documented one.
- No wall-clock was recorded for the 5/9 run, so the wall-clock estimate is
  derived, not measured.
- The envelope (≤ 5 iterations) is the one the decisive runs used; the scope
  document's ≤ 3 iterations is superseded and the results log records it. If
  the PM prefers the tighter envelope, the call ceiling drops to ~34
  (10 + 10×3) but the recorded 5/9 is then not strictly comparable.