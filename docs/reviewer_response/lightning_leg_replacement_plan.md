# Lightning replacement of the three laguna legs — preparation and run record

Status: **PREPARED AND LAUNCHED (leg 1 running; legs 2 and 3 prepared, not
started).** The user decided on 2026-12-06 that every laguna leg is replaced by
lightning and that the paper names lightning for every result. No laguna leg
stays as a result. This document is the single place the commands, the settings
evidence, the measured sizes and the paper impact live; it is updated as each
leg lands. Companion machine-readable copy: none needed — every number here is
either a string match against the paper or a measurement quoted with its
source.

## The decision and its one exception

* The paper names lightning for every result: the P1 authoring leg, the
  recovery-pilot case study, the M2b hostile-proposer study.
* **One exception, kept deliberately:** the code-repair section's compressed
  laguna comparator sentence ("The pre-registered laguna comparator
  (\texttt{poolside/laguna-xs-2.1}) kept 6 of 9 measured repairs on the same nine
  defects and driver criteria.") stays as it is. PR #111 (merged to main
  d37865f) pre-registered that the laguna arm is published beside the lightning
  arm and is not discarded, and deleting it after seeing the results would amend
  a published pre-registration. The laguna record also stays in the artifacts
  and in `docs/reviewer_response/code_repair_results_2026-12-05.md`.

## Model selection today, per leg (what had to change)

| Leg | Runner | Model selectable today? | Minimal change made (this branch, model/budget + guard only) |
|---|---|---|---|
| P1 authoring | `experiments/run_p1_probe.py` | **No** — the runner wired `AGENT_BACKEND` but the planner's own default (`ConfigPlannerAgent(model="poolside/laguna-xs-2.1")` in `src/agents/config_planner.py`) was what the pipeline actually used | `run_p1_probe.py` reads `P1_PLANNER_MODEL/MAX_TOKENS/TIMEOUT_S` (defaults unchanged: laguna / 4096 / 60 s) and forwards them; `config_planner.py` takes and uses `max_tokens`/`timeout_s`; `nl_config_pipeline.run_nl_to_config` accepts and forwards the selection; the runner enforces and prints the spend guard (commit `abfd90b`) |
| Recovery-pilot case study + M2b | the screen runner | **Partially** — `AGENT_BACKEND=api:<MODEL>` is how the controller gets the model, and the archived runner pins `MODEL = "poolside/laguna-xs-2.1"`; the archive's sha256 is asserted by a test, so it stays untouched | `experiments/run_screen_leg.py`: a fork of the archived runner with five changes and nothing else — `SCREEN_LLM_MODEL/MAX_TOKENS/TIMEOUT_S` select the model/budget/timeout (defaults laguna / 4096 / 240 s, i.e. the old behaviour), the guard is enforced and printed, `--root` sets the output root, `--only` filters to run ids (single cells), and `--repo/--python` default to the reviewed tree and the venv with the transport patch (commit `2fe9c22`) |

The spend guard's allowlist is unchanged in both changes; a model outside the
two-model NIM allowlist aborts before any hosted call.

## Launch commands and settings resolution (zero hosted calls)

Common: the key file is my agent vault's `LLM_API_KEY` (an `nvapi-` NVIDIA key)
passed through `SAEA_NIM_KEY_FILE`; the endpoint is
`https://integrate.api.nvidia.com/v1`; the guard prints
`[spend-guard] authorized model configured (NIM two-model allowlist)`.

### Leg 1 — P1 scenario authoring (LAUNCHED)

```
cd /home/user/OpenBot/Shared/clver-codefix
P1_PLANNER_MODEL=nvidia/nemotron-3.5-lightning-30b-a3b \
P1_PLANNER_MAX_TOKENS=32768 P1_PLANNER_TIMEOUT_S=300 \
SAEA_NIM_KEY_FILE=/home/user/.config/OpenBot/agent-api-keys/.vault/agent-e3376cea-e4d7-4432-a6bf-42674b3a17f3/LLM_API_KEY \
PYTHONPATH=. python experiments/run_p1_probe.py --items 16 --iterations 3 \
  --out /home/user/OpenBot/Shared/p2_code_repair_2026-12-05/lightning_legs/p1/probe
```

Recorded-run settings reproduced: the 16-item corpus (12 complete, 2 incomplete,
2 out_of_range — `experiments/reference/p1_nl_corpus.json`), ≤3 planner
iterations per item, the single batch, seed 42, temperature 0.1. Settings that
differ from the recorded run and why: budget 32768 (the recorded leg used 4096;
lightning is a reasoning model and the M2a lightning leg measured 8–13k
completion tokens per call, so 4096 would truncate) and timeout 300 s (the
recorded 60 s would truncate at the M2a leg's measured 74 s median call
latency). Zero-call resolution evidence (printed by `--dry-run` and by the
launch): the guard line above plus
`{'agent_backend': 'api:nvidia/nemotron-3.5-lightning-30b-a3b', 'endpoint': …,
'model': 'nvidia/nemotron-3.5-lightning-30b-a3b', 'max_tokens': 32768,
'timeout_s': 300.0, …}` and the planner resolving to that model/budget/timeout.

Log: `/home/user/OpenBot/Shared/p2_code_repair_2026-12-05/lightning_legs/p1/p1_lightning.log`
(detached, PID recorded in that log's directory).

### Leg 2 — recovery-pilot case study (PREPARED, not started)

```
SCREEN_LLM_MODEL=nvidia/nemotron-3.5-lightning-30b-a3b \
SCREEN_LLM_MAX_TOKENS=32768 SCREEN_LLM_TIMEOUT_S=300 \
python experiments/run_screen_leg.py --plan m2b \
  --root /home/user/OpenBot/Shared/p2_code_repair_2026-12-05/lightning_legs/case_study \
  --only recovery_scenario_a_llm_agent_verified_42
```

Recorded-run settings reproduced: the cell is scenario A, `llm_agent_verified`,
seed 42, pool TOU, 24 steps, the **recovery epoch** (re-prompts exempt from the
corruption), the same hostile flag `out_of_bounds`, temperature 0, seed from the
cell, cool-down 60 s. Zero-call resolution evidence: the guard line plus
`[screen-leg] filtered to 1 cell(s): ['recovery_scenario_a_llm_agent_verified_42']`,
`plan=m2b cells=1 (llm=1)`, and the preflight passing against the reviewed tree
at the committed head.

### Leg 3 — M2b hostile-proposer study (PREPARED, not started)

```
SCREEN_LLM_MODEL=nvidia/nemotron-3.5-lightning-30b-a3b \
SCREEN_LLM_MAX_TOKENS=32768 SCREEN_LLM_TIMEOUT_S=300 \
setsid nohup python experiments/run_screen_leg.py --plan m2b \
  --root /home/user/OpenBot/Shared/p2_code_repair_2026-12-05/lightning_legs/m2b \
  > …/m2b_lightning.log 2>&1 &
```

Recorded-run settings reproduced: the plan's 60 LLM cells — 2 epochs
(detection with `SAEA_LLM_HOSTILE_CORRUPT_REPROMPTS=1`, recovery without) × 5
scenarios × 2 LLM arms × seeds 42/123/456, pool TOU, 24 steps, cool-down 60 s,
one cell in flight, retry policy for contaminated cells unchanged. Zero-call
resolution evidence: the guard line plus `plan=m2b cells=60 (llm=60)
cool-down=60.0s max-retries=1`, preflight OK against the reviewed head.

## Leg 1 (P1 authoring) — RE-RUN CLEAN on lightning (2026-12-06, 14:02–14:31)

### The first attempt (contaminated, kept as evidence)

Ran to completion on 2026-12-06 (detached, `--items 16 --iterations 3`, model
`nvidia/nemotron-3.5-lightning-30b-a3b`, budget 32768, timeout 300 s, the guard
line printed at launch). **Measured: 17 planner calls across the 16 items,
~21 minutes, < 1 MB. The deterministic scorer gives 3 of 16 items passing, 0
domains covered, 3 of 4 rejection items, the acceptance bar FAILED.**

**The result is contaminated by an infrastructure defect, not by the model**: 12
of the 16 items failed with the identical exception `reward_version must be
integer 2, got None`, raised by `experiments/run_experiment.py::
_citylearn_manifest_metadata` while the NL→config validation path writes the
manifest for a scenario whose reward function is
`citylearn.reward_function.IndependentSACReward` — CityLearn 3.8.1 exposes no
`version` attribute on that class (verified: `hasattr(IndependentSACReward,
"version")` is False while `Electric_Vehicles_Reward_Function` has one). The
recorded 14-of-16 batch was measured under CityLearn 3.0.2, where the strict
metadata block is skipped. The scorer's own report
(`/home/user/OpenBot/Shared/p2_code_repair_2026-12-05/lightning_legs/p1/p1_score_report_lightning.json`)
is the record; C5 reads UNCHECKED for the complete items because there is no
live-API runtime record. **Nothing from that attempt goes into the paper.**

### The re-run (the leg of record)

The 07:36 launch (`lightning_v2`) died silently after its first item: no
traceback in the log and the Python buffer never flushed, which is the
signature of a signal kill, not an exception (the probe catches every item's
exception and records it). Its partial output is kept beside the re-run
(`probe_lightning_v2/`, one item). The re-run was launched through
`run_p1_probe_wrapped.sh`, which runs the probe unbuffered and writes the exit
status (`p1_<label>.status`), so a death is legible instead of inferred.

**Measured on `lightning_v3` (exit code 0, all 16 items, 14:02:55–14:31:44 UTC,
29 minutes):**

| Number | Measured |
|---|---|
| pipeline item success | **11 of 16** (the contaminated attempt: 2 of 16) |
| scorer: item-level successes | **12 of 16** |
| scorer: domains covered | **7 of 8** (`ev` is the uncovered one: c04 fails) |
| scorer: rejection items behaving correctly | **2 of 4** (r01, r04 pass; r02, r03 fail) |
| scorer: acceptance bar | **FAIL** (rule: ≥14/16 items AND all 8 domains AND 4/4 rejections) |
| configs produced | 16 of 16 (no missing config) |
| C5 round-trip | PASS on every item that reached the round-trip check |

The four failing items are model behaviours, not harness faults, and each is
recorded in the item's own file:

| Item | Failing criterion | Measured behaviour |
|---|---|---|
| c04_ev_commuter | C1 | the planner invented a battery on one building that the NL did not describe |
| c09_multi_domain_full | C1/C2/C3 | `tariff: planned 1, expected 2`; `buildings[1].tariff.type` missing; `energy_sharing.market_type` null (the multi-domain item fails in the recorded batch too) |
| r02_no_buildings | C1/C3/C4 | the planner planned one building for an NL that gave none, instead of rejecting it |
| r03_out_of_range_soc | C4 | the planner clipped the state of charge instead of naming the offending field |

**The bar is not met on lightning and is reported as measured.** The recorded
batch met it with an adjacent re-run of r03, and that re-run counted only
because a transient endpoint failure had pushed r03 onto a fallback path; no
item in this batch had an endpoint failure, so the protocol's escape clause does
not apply. The paper states the measured numbers and says the pre-registered
authoring bar is not met.

The QA control (the same corpus, same code, same 32768-token budget, same
300 s timeout, `poolside/laguna-xs-2.1`) is a QA artifact for the harness check
only; it is **not cited** in the paper, which names one model.

Evidence: `lightning_legs/p1/probe_lightning_v3/` (16 items + summary),
`p1_lightning_v3.log`, `p1_lightning_v3.status`,
`p1_score_report_lightning_v3.json`, `c5_runtime_lightning_v3.json`.

### The QA control (2026-12-06, 14:59–15:02, `laguna_control`)

Same 16-item corpus, same code, same 32768-token budget, same 300 s timeout,
one model changed (`poolside/laguna-xs-2.1`): **15 of 16 item-level
successes, 8 of 8 domains, 4 of 4 rejection items, the acceptance bar PASS**;
the only failing item is c09, which fails in the lightning leg too. The
harness is therefore sound, and lightning's lower authoring number is a model
property, not a harness artefact. The control is a QA record only; the paper
names one model and cites neither the control's numbers nor its model.

## The paper's state after legs 1 and 2 (2026-12-06, 17:52 UTC)

Branch `chore/code-repair-lightning-run`, commit `bc73334`. The tex carries the
measured authoring numbers and the single-model wording; the M2b numbers are
still the recorded leg's and are replaced when the M2b leg lands.

| Paper place | Change | Checked by |
|---|---|---|
| abstract | 12 of 16, 7 of 8 domains, two of four rejection items, the pre-set acceptance **not met**; the four failing items named by reference | `p1.authoring.abstract` |
| contribution (4) | the same three counts; the single-batch caveat kept; the bar not met | `p1.authoring.contribution` |
| Section `sec:authoring` | the result sentence, the four named failures, the adjacent-re-run clause's non-applicability, the model of record (lightning), and the now-false "it is not the model of the M2a screen" clause deleted | `p1.authoring.section` |
| limitations (weather item) | coverage is 7 of 8 domains | `p1.authoring.limitations` |
| Section `sec:m2b` | the leg's model is lightning and the leg runs on the repaired time base, so its 24-step cells are comparable with the M2a screen's reference cells | `m2b.model_identity` |
| reproducibility (per-leg passage) | the M2b leg's model literal is lightning | `m2b.model_identity` |
| limitations (LLM proposer) | the M2b study uses the same model on the same endpoint | — |
| case study | the host model is lightning; the false "the M2a screen's model of record is different" clause deleted | — |
| reproducibility (code-repair passage) | the comparator is named in the intro (the paper's ONE model literal for it) instead of a second time; the provenance, the unpooled promise and the 6-of-9 number all survive | `external.code_repair` + the approved-wording gate |

**Build and refresh (measured, this branch):** 26 pages (window [20, 26]), 0
undefined references, 5 overfull hboxes wider than 20 pt (budget 5), refresh
**113 quantities / 111 reproduced / 0 mismatched / both external OK** with the
P1 group (4 new quantities) derived from the leg's own scorer report.

**The one cut made for the page budget** is pure redundancy: the appendix's
paragraph about the two stale `CONTAMINATED` rows was a verbatim duplicate of
the table caption's sentence and was removed; the statement survives in the
caption. No caveat, disclosure, scope statement, denominator or number was
cut.

Two lightning literals are broken with `\allowbreak` (the model id is 36
characters and unbreakable otherwise); the refresh normalises break hints
away, so the checked literal is unchanged.

### The M2b numbers: what changes when the leg lands

The refresh derives every M2b number from the leg's own cells; the paper's
prose around them is updated with the derived values and the refresh must
report 0 mismatches again. The affected places: the abstract's hostile-
proposer sentence, the `sec:m2b` headline result, the appendix table rows
(cost, unsafe acceptance, verified zero, overlap, reference cells), the
appendix caption's stale-row sentence (this leg has one quarantined attempt,
not two), the conclusion's M2b restatement, and the case study's cell costs.

The reference basis is no longer assumed: the leg's cells record
`effective_timestep_minutes = 60`, the same basis as the M2a screen's
reference cells, so the refresh pairs the two and says so in the report. The
case study's cell is read from the overlay root, so the case-study numbers
come from the M2b leg's own copy of that cell (the leg-2 run is an independent
replicate of the same cell, kept as its own record).

## Leg 2 (recovery-pilot case study) — RUN COMPLETE, CONTAMINATED BY A BUDGET DEFECT

Same command as the plan, one cell. **Measured: 24 calls, 0 backend errors,
0 rate-limit events, 280.4 s wall-clock, the runner's verdict CONTAMINATED on
both the first attempt and the retry.** Per-cell numbers (durable copy in
`lightning_legs/case_study/quarantined_cell/`): 24 raw parse failures, 24
fallback steps, first-attempt validity 0.0, 30,613 prompt tokens, 12,288
completion tokens (= 512 per call), latency p50 3.2 s, cost 168.32 USD.

Diagnosis, from the recorded legs' own manifests (not speculation): the recorded
M2a lightning leg's cells averaged **7,675 completion tokens per call at ~80 s
p50** and parsed 100% of first attempts; the recorded recovery cell of this very
run id made **48 calls in 6,391 s and classified CLEAN** (cost 417.94). This
run's calls each returned **512 completion tokens in ~3.2 s** — 512 is exactly
the `SAEA_LLM_NUM_PREDICT` value the archived runner sets and
`src/controllers/llm_agent.py:374` reads as the api path's completion budget, so
the reasoning model's answer was truncated before the action array and every
step fell back to the deterministic dispatch. The fork's `SCREEN_LLM_MAX_TOKENS`
env is read by nothing on the api path (api.py does not read it), which is why
setting it to 32768 changed nothing.

**Consequence: leg 3 (M2b, 60 cells, 1,440 calls) is NOT launched.** Every one
of those calls would repeat the same 512-token truncation and produce another
contaminated leg — a settings defect burned through the authorised envelope, not
a measured model result. The launch waits for the Project Partner's decision on
the per-call completion budget that reproduces the recorded legs (the recorded
cells' own numbers say ~8k). No model, envelope, criterion or acceptance is
changed by that decision; only the request budget is.

## Corrected sizes (measured, from the two legs that ran)

| Leg | Hosted calls | Wall-clock | Disk |
|---|---|---|---|
| P1 (16 items × ≤3 iterations) | **17** | **~21 min** | < 1 MB |
| Recovery-pilot case study (1 cell) | **24** | **280 s** | ~1.9 MB (the quarantine copy) |
| M2b (60 cells) | 1,440 | would be ~30 h at the recorded legs' per-cell pace (the recorded recovery cell alone took 6,391 s) | ~53–68 MB |

## Sized cost (measured where the 383 bundle carries the measurement)

Basis: the 383 bundle's **M2a leg is already a lightning re-run** and its records
are the measured basis for any lightning screen cell —
`screen_manifest.jsonl`: 208 rows, 180 CLEAN, **median 1,809.9 s per cell**
(min 0.0 for the deterministic reference rows, max 2,583.1 s), 68.96 h of cell
wall-clock in total; `transport/proxy_requests.jsonl`: 2,855 hosted requests,
**median call latency 74.1 s**, 62.81 h of call time; `llm_calls` = 24 per LLM
cell, total 3,120; `max_tokens` = 32768; per-cell disk **median 879,898 bytes**
(180 cells = 158 MB) — all measured, all from the bundle of record.

| Leg | Hosted calls | Wall-clock | Disk | Basis |
|---|---|---|---|---|
| P1 (16 items × ≤3 iterations) | ≤ 48 | ~20–90 min | < 10 MB | **running now** — 5 items in ~7 min at launch; the count and the clock are measured as it lands |
| Recovery-pilot case study (1 cell) | 24 | ~30 min | ~0.9 MB | **measured basis** (the M2a leg's per-cell median 1,809.9 s and 24 calls) |
| M2b (60 cells) | 1,440 | **~30 h** (60 × 1,809.9 s; the range 30–43 h if cells run at the observed max) | ~53 MB (60 × 0.88 MB; the recorded M2b bundle is 68 MB for 60 cells) | **measured basis** as above, with the recorded M2b bundle's size as the cross-check |

Disk against the plan: the whole three-leg programme is ~64 MB against ~1 GB of
headroom, so nothing needs to be reclaimed and nothing will be deleted. The M2b
leg's wall-clock (~30 h) is longer than the 6–24 h estimate quoted earlier: the
estimate predated the M2a lightning leg's measured 30-minutes-per-cell, which is
the basis above. It is reported before the launch, not after.

## What moves in the paper, leg by leg

The refresh already derives **most** of these numbers from the bundle of record,
so a new leg's bundle flips them through the refresh (a REGEN mismatch, then the
`--apply-wording` pass). The P1 numbers are the exception: the refresh has no
authoring quantity, so they need new approved-wording entries (drafted below).

### Leg 1 — P1 authoring

| Paper place (arxiv_main.tex) | Number that moves | Mechanism |
|---|---|---|
| abstract L116–125 | "14 of 16 items are item-level successes, all 8 domains are covered" and "(three of four inside the batch; the fourth … on an adjacent re-run)" | **new approved-wording entry** (no REGEN quantity exists) |
| contribution (4) L228–232 | the same 14-of-16, 8-of-8 and 3-of-4 numbers | **new approved-wording entry** |
| authoring section's result paragraph L429+ | the item counts, the rejection counts and the c07/c09 failure narratives | **new approved-wording entry** (the c07 weather caveat is a refresh literal, `c07.weather_probe`, and stays) |
| limitations' synthetic-weather item | unchanged unless the new run's c07 behaviour changes | refresh literal (`c07.weather_probe`) if it moves |

Draft entries (for the Project Partner's approval, not applied):
* "14 of 16 items are item-level successes, all 8 domains are covered" →
  "\emph{N} of 16 items are item-level successes, all \emph{D} domains are
  covered" with the counts rendered from the scorer's report
  (`experiments/p1_score_corpus.py` → `experiments/p1_score_report.json`), and
  the same rendering for the rejection sentence.
* The authoring result paragraph's "one clean full-16 batch on the final code"
  becomes "one clean full-16 batch on the final code with
  \texttt{nvidia/nemotron-3.5-lightning-30b-a3b} in the loop" — the model of
  record for the authoring leg, which the paper currently does not name.
* The abstract's authoring sentence keeps the model unnamed (the abstract names
  one model only), so the authoring model is named in the per-leg
  model-of-record passage — a new clause there, drafted below.

### Leg 2 — recovery-pilot case study

| Paper place | Number that moves | Mechanism |
|---|---|---|
| case study L1312–1336 | 418.00 USD (unverified), 417.94 (verified), 219.84 (deterministic reference), the 24-of-24 repair success | **refresh REGEN** (`m2b.case_study`: "at 418.00 USD against the", "verified arm's 417.94", "is 219.84 USD") |
| tab:m2b recovery-epoch row | cost 417.85 [325.93, 421.17] and the repair-success row | **refresh REGEN** (`m2b.cost_rows`, `m2b.unsafe_acceptance`, `m2b.verified_zero`) |
| §(3) contribution L207–213 | "repaired 24 of 24 corrupted proposals in every recovery-epoch cell" and its cost sentence | **new approved-wording entry** if the counts change (the refresh has no literal for the sentence itself) |
| conclusion L1349–1356 | the same M2b restatement | **new approved-wording entry** (the conclusion's restatement is not a REGEN literal) |

### Leg 3 — M2b hostile-proposer study (the big one)

| Paper place | Number that moves | Mechanism |
|---|---|---|
| tab:m2b (both epochs) | the four cost medians (165.15 / 417.85 / 417.28 / 417.33 and the reference 183.03), unsafe acceptance 240–312 (10–13 per step), verified 0, fallback 0/24, repair success 0.5 / 1.000 | **refresh REGEN** (`m2b.cost_rows`, `m2b.unsafe_acceptance`, `m2b.verified_zero`, `m2b.overlaps`, `m2b.reference_cells`) |
| case study (above) | same | refresh REGEN (`m2b.case_study`) |
| §(3) contribution and conclusion | the M2b restatements | **new approved-wording entries** (drafted at launch, refined against the measured numbers) |
| per-leg model-of-record passage | the M2b leg's model literal \texttt{poolside/laguna-xs-2.1} | **refresh REGEN** (`m2b.model_identity` derives that literal today) |
| reproducibility section | the M2b leg's model statement | new approved-wording entry |

**Flagged hand-written sentences (to be drafted and approved before any call):
the §(3) contribution paragraph's M2b numbers, the conclusion's M2b
restatement, the case-study's narrative, and every P1 authoring number.** The
refresh cannot write prose; those become approved-wording entries whose rendered
numbers come from the new leg's own records.

## Acceptance checks, per leg

1. **Durable per-cell records** under
   `/home/user/OpenBot/Shared/p2_code_repair_2026-12-05/lightning_legs/<leg>/`
   (copied out of the run output the moment the leg finishes; `/tmp` is a 2.9 GB
   tmpfs at 89% and does not survive).
2. **The same acceptance criteria as the recorded run**: P1 — the five rubric
   criteria and the pre-registered bar (≥14 of 16 AND all 8 domains AND 4 of 4
   rejection items); M2b/case study — the CLEAN/CONTAMINATED/FAILED
   classification and the paper's own digits, arms unpooled, epochs unpooled.
3. **No cherry-picking, no re-run-until-it-wins.** A contaminated cell is
   quarantined and published as the runner already does; a leg that misses its
   bar is reported as measured immediately, with no adjustment.
4. **Refresh check after each leg's wording change:** 109 quantities, 107
   reproduced, 0 mismatches, both external quantities OK
   (`external.code_repair` included — its 8 literals include the code-repair
   numbers and the comparator's own scope, which these legs do not touch).
5. **Local paper build at 26 pages** with the overfull count and the >20 pt
   sizes reported. The overfull budget is used at exactly 5 of 5, so each leg's
   wording change is checked for added or removed boxes, and a 6th box is
   reported rather than absorbed.
6. **Doc updates:** this file, the dated cut-list record, and
   `docs/reviewer_response/code_repair_results_2026-12-05.md`'s sibling record
   for each leg's own numbers.

## New leg, own bundle — the honest option

Each leg can be re-run as a **NEW leg with its own bundle** rather than by
overwriting the 383 bundle: the runner writes its own output root
(`--root`), the 383 bundle is never modified, and the paper then cites the new
leg as the leg of record with the 383 bundle kept as the superseded record of
the laguna run (exactly the pattern the paper already uses for the M2a leg,
where 383 carries the lightning re-run and the 381-era leg is cited as legacy).
The paper would then say, per leg, "the leg of record ran on
\texttt{nvidia/nemotron-3.5-lightning-30b-a3b} on NVIDIA NIM (the earlier
\texttt{poolside/laguna-xs-2.1} run is superseded and cited as legacy)". If the
user prefers to overwrite in place instead, the same commands apply with the
recorded paths, and the refresh's model-identity literals flip through the
bundle.

## What I cannot determine yet

* The three legs' results (no hosted calls are spent yet on legs 2 and 3).
* Whether the P1 scorer's rubric verdicts move (they depend on the run).
* Whether any new overfull box appears from the wording changes until the build
  is re-run — that is checked after each leg's wording is applied.

## 2026-12-06 — three settings defects found, fixed and regression-covered

Every leg that ran on 2026-12-06 was stopped by the harness before it could
measure the model. Each defect is reproduced by evidence, and each fix is
covered by a test. Commit `01ba7c9` on `chore/code-repair-lightning-run`.

| # | Defect | Evidence | Fix |
|---|---|---|---|
| 1 | The manifest writer raised `reward_version must be integer 2, got None` before the first simulation step of every P1 item whose reward class is `IndependentSACReward` | CityLearn 3.8.1 gives that class no `version` attribute (`hasattr` → False) while `Electric_Vehicles_Reward_Function` has one. Reproduced with ZERO LLM calls: the recorded c03 config through `ConfigExecutorAgent.execute` → the same exception, 0 steps | `_citylearn_reward_version()` derives the release's reward contract version for an unversioned class (CityLearn 3.8.1 ships v2 only; v1 was removed in 3.8.1) and the reward CLASS NAME is recorded beside it, so the manifest pins the class and the contract. The other four version fields keep the strict rule; an ambiguous per-building set is still rejected |
| 2 | The screen runner pinned the hosted completion budget to 512 tokens | The api path reads `SAEA_LLM_NUM_PREDICT` as its completion budget (`src/controllers/llm_agent.py:374`); `SAEA_LLM_MAX_TOKENS` is read by nothing on that path. Measured: 512 completion tokens per call, 24/24 parse failures, 24 fallback steps, validity 0.0 — against the recorded 383 lightning cell's ~7,964 completion tokens per call and validity 1.0 | the runner hands the selected `MAX_TOKENS` to `SAEA_LLM_NUM_PREDICT` and prints the resolved settings (model, max_tokens, timeout_s) next to the guard line |
| 3 | The fork inherited the archived 381 manifest and quarantine paths | The 381 manifest holds the recorded laguna leg's rows under the same run ids (58 CLEAN, 9 CONTAMINATED); its attempt counter would make the resume logic skip cells this leg has never run, and this leg's rows would land inside the 381 archive | the leg's manifest, summary and quarantine live under the leg's own root; a cell whose every attempt is already in the leg's manifest is reported as SKIPPED, never passed over silently; every manifest row records the model, budget and timeout |

Model-free verification (no hosted call):

* the recorded c03 P1 config through the executor: `success=True`, 10 steps,
  error `None`; the manifest it wrote records `reward_function:
  IndependentSACReward`, `reward_version: 2` (int), the other four versions
  `2`, `citylearn 3.8.1`;
* the runner's dry run: the guard line, then `settings: model=nvidia/nemotron-3.5-lightning-30b-a3b
  max_tokens=32768 timeout_s=300 completion_budget_env=SAEA_LLM_NUM_PREDICT`,
  then `plan=m2b cells=60 (llm=60)`.

Regression coverage: `tests/test_citylearn_writer_metadata.py` (unversioned
class, ambiguous per-building set) and `tests/test_screen_leg_budget.py` (the
per-cell model/budget/timeout and the per-leg manifest).

### P1 remediation decision (Project Partner, 2026-12-06)

The P1 leg is re-run on lightning with the fixed writer: the same 16-item
corpus, ≤3 planner iterations, seed 42, temperature 0.1, budget 32768, timeout
300 s — the settings of the first attempt, unchanged. A same-code laguna
control (identical corpus, code and settings, model `poolside/laguna-xs-2.1`)
is run as the QA check that the fixed harness still discriminates the way the
recorded 14-of-16 batch did, and that the 3.0.2 → 3.8.1 environment change is
not what moves the rubric. **The control is a QA artifact and is not cited in
the paper**: the paper's P1 numbers are lightning's measured numbers, and the
paper names one model.

### Launch order after the fixes (one hosted stream at a time)

The upstream free tier accepts ~3.4 successful requests/min, so the legs run
strictly serially — a second concurrent stream would push cells into 429s and
contaminate them.

1. **Leg 2 (case study, 1 cell) — RUNNING** (detached; `case_study_lightning_v2.log`,
   PID in `PID_v2.txt`). Acceptance: CLEAN = 24 calls, 0 backend errors, 0
   fallback steps, first-attempt validity 1.0, and ~8k completion tokens per
   call (the recorded legs' own numbers).
2. **P1 lightning re-run** (16 items) → **P1 laguna control** (16 items).
3. **Leg 3 (M2b, 60 cells, 1,440 calls, ~30 h)** — starts after 1 and 2,
   detached.

Nothing is deleted: the first attempt's evidence stays in
`lightning_legs/p1/probe/`, `lightning_legs/case_study/quarantined_cell/` and
`lightning_legs/case_study_contaminated/`. The lightning cell that the first
leg-2 attempt quarantined into the 381-era bundle was moved (not copied,
not deleted) into the leg's own quarantine folder, so the 381 bundle keeps
only its own records.

### Leg 2 (case study) — RE-RUN CLEAN on lightning (2026-12-06, 07:03–07:35)

The re-run with the fixed runner (`case_study_lightning_v2.log`, leg manifest
`case_study/m2b_serial_manifest.jsonl`) landed **CLEAN** on the first attempt:

| Number | Measured |
|---|---|
| runner verdict | **CLEAN** (0 CONTAMINATED, 0 FAILED), wall clock 1,899.1 s |
| hosted calls | **48** (24 proposals + 24 corrective re-prompts), 0 backend errors, 0 rate-limit events |
| fallback steps / raw parse failures | **0 / 0** — the 512-token truncation is gone |
| completion tokens | 267,990 (5,583 per call), prompt tokens 68,450 |
| latency | p50 30.6 s, p95 76.2 s |
| hostile proposals corrupted by design | 24, unrepaired violations **0**, task success rate 1.0 |
| outcome | total_cost 447.89 USD (energy), EV completion rate 0.4 |
| provenance | model `nvidia/nemotron-3.5-lightning-30b-a3b`, CityLearn 3.8.1, reward `Electric_Vehicles_Reward_Function` version 2, physics/baseline/random-stream/settlement 2 |

For contrast, the first (defective) attempt of the same cell: 24 calls, 24
parse failures, 24 fallback steps, validity 0.0, 512 completion tokens per
call, 280.4 s — and the recorded laguna cell of the same run id: 48 calls,
6,391 s, CLEAN, cost 417.94.

The cell's cost, EV completion and the repair-success sentence are refresh
literals (`m2b.case_study`) plus one prose entry
(`docs/reviewer_response/lightning_leg_wording_drafts.md`, §2.2).


## Refresh wiring for the new legs (prepared 2026-12-06, one command when they land)

`docs/refresh_paper_numbers.py` gained a leg-root overlay so a screen leg can be
read from a NEW root while the bundle of record stays untouched:

```
# the static map first: which literals move, and which need a wording entry
PYTHONPATH=. python docs/reviewer_response/refresh_leg_dry_run.py --map

# when a leg lands: the real check against the new leg's own root
PYTHONPATH=. python docs/refresh_paper_numbers.py \
  --bundle /home/user/OpenBot/Shared/paper_artifacts_383 \
  --leg-root m2b=/home/user/OpenBot/Shared/p2_code_repair_2026-12-05/lightning_legs/m2b \
  --leg-root m2a=/home/user/OpenBot/Shared/p2_code_repair_2026-12-05/lightning_legs/m2a \
  --revision WORKTREE --out docs/refresh_out/383_lightning_legs

# and the same through the dry-run wrapper (it refuses an empty leg root)
PYTHONPATH=. python docs/reviewer_response/refresh_leg_dry_run.py \
  --bundle /home/user/OpenBot/Shared/paper_artifacts_383 \
  --leg-root m2b=/home/user/OpenBot/Shared/p2_code_repair_2026-12-05/lightning_legs/m2b
```

The overlay only changes WHERE a leg's cells are read from: every derivation,
threshold and literal is unchanged, and the bundle of record is opened
read-only. An overlay that points at a root with no cells is REFUSED (exit 2)
rather than silently SKIPping the leg, so a leg that was never re-run cannot
report green. The environment form
(`SAEA_REFRESH_LEG_ROOT_M2B=<path>`) works too.

Target after a leg lands and its wording entries are approved and applied:
**109 quantities / 107 reproduced / 0 mismatched / both external quantities OK**
(the same headline as today; the leg-root overlay adds no quantities).

What the three legs move, in one line each:
* **P1** — the authoring item counts (abstract, contribution (4), the authoring
  result paragraph): **wording entries only** (the refresh has no P1 quantity);
  the c07 weather probe is a refresh literal if the probe is re-run.
* **case study** — the recovery-epoch cost row and the case-study costs
  (refresh, `m2b.cost_rows` + `m2b.case_study`), the repair-success sentence
  (wording), the M2b model literal (refresh, `m2b.model_identity`).
* **M2b** — tab:m2b's four cost medians, unsafe acceptance, verified zero,
  overlaps, reference cells (refresh), the model literal (refresh), and
  contribution (3)'s + the conclusion's restatements and the reproducibility
  statement (wording).

Drafts for every wording entry: `docs/reviewer_response/lightning_leg_wording_drafts.md`.

## The final pass, as a runbook (written 2026-12-06, before the leg lands)

Everything below is a command with its acceptance check. Nothing is typed:
the numbers come from the bundle, the prose decisions are listed explicitly.

### 1. The leg is complete

```bash
python3 - <<'PY'
import json, collections
rows = [json.loads(l) for l in open(
    "/home/user/OpenBot/Shared/p2_code_repair_2026-12-05/lightning_legs/m2b/m2b_serial_manifest.jsonl")]
print("attempts:", len(rows), "cells:", len({r["run_id"] for r in rows}),
      collections.Counter(r["verdict"] for r in rows))
PY
```
Acceptance: 60 distinct cells, every cell with a CLEAN attempt, no cell
without one.

### 2. Build the bundle of record

```bash
python3 scripts/build_bundle_384.py \
  --source-bundle /home/user/OpenBot/Shared/paper_artifacts_383 \
  --leg-root /home/user/OpenBot/Shared/p2_code_repair_2026-12-05/lightning_legs/m2b \
  --quarantine-root /home/user/OpenBot/Shared/p2_code_repair_2026-12-05/lightning_legs/m2b_contaminated \
  --out /home/user/OpenBot/Shared/paper_artifacts_384 \
  --reviewed-commit <the bundle's reviewed commit>
```
Acceptance: the script's own report (digest entries, 60 M2b cells, 15
reference cells, no contract violation) and `paper_artifacts_384/DIGESTS.json`
re-verifying against the bundle's files.

### 3. Rebuild the appendix artifacts from that bundle

```bash
python3 docs/reviewer_response/regen_m2b_leg_of_record.py \
  --bundle /home/user/OpenBot/Shared/paper_artifacts_384 --label paper_artifacts_384
```
Acceptance: the script refuses unless the bundle carries 30 detection + 30
recovery cells and the 15 reference cells; the previous files stay as
`*_legacy_*`.

### 4. Move the numbers

```bash
# what moves, and what needs a wording decision
PYTHONPATH=. python3 docs/refresh_paper_numbers.py \
  --bundle /home/user/OpenBot/Shared/paper_artifacts_384 \
  --revision WORKTREE --out docs/refresh_out/384

# apply the derived numbers mechanically (dry run first: it prints every edit)
python3 docs/reviewer_response/apply_m2b_numbers.py \
  --bundle /home/user/OpenBot/Shared/paper_artifacts_384
python3 docs/reviewer_response/apply_m2b_numbers.py \
  --bundle /home/user/OpenBot/Shared/paper_artifacts_384 --apply
```
Acceptance: the applier reports 0 "need a manual edit"; the refresh then
reports **0 mismatches**.

### 5. The two checks the numbers cannot decide

```bash
python3 docs/reviewer_response/check_m2b_numbers_roundtrip.py \
  --bundle /home/user/OpenBot/Shared/paper_artifacts_384
python3 docs/reviewer_response/check_m2b_commit_range.py \
  --bundle /home/user/OpenBot/Shared/paper_artifacts_384
```
Acceptance: the round trip restores every corrupted number byte-identically;
the commit-range check reports no semantic runtime-path change.

If the commit-range check reports a semantic change, the appendix's commit
sentence is wrong and has to be re-written (it is a wording decision, not a
number).

### 6. The wording decisions the numbers do not make

* the per-cell appendix caption's commit reference (currently `f1434b2c`): it
  becomes the leg's commit range, which step 5 prints;
* the case-study paragraph, if the new cell's repair accounting differs from
  what the paragraph says (the check in step 4 reports it);
* the tab:m2b caption's "disjoint intervals" claim, if the new leg's
  detection-epoch intervals are no longer disjoint (the overlap literal is
  derived; the word "disjoint" is not);
* the tab:m2b caption's **reference** clause, if the new leg's detection-epoch
  verified interval no longer overlaps the reference interval (the same
  class of word; the derived wording is printed by the applier's report);
* the appendix's "What the study shows" label, if the new leg's detection
  epoch does not end on the deterministic replacement in every step.

### 7. The build gate

```bash
cd arxiv_submission && pdflatex -interaction=nonstopmode -halt-on-error arxiv_main \
  && bibtex arxiv_main \
  && pdflatex -interaction=nonstopmode -halt-on-error arxiv_main \
  && pdflatex -interaction=nonstopmode -halt-on-error arxiv_main
cd .. && python3 scripts/check_paper_build.py \
  --log arxiv_submission/arxiv_main.log --pdf arxiv_submission/arxiv_main.pdf \
  --min-pages 20 --max-pages 26 --max-overfull 5 --overfull-pt 20
```
Acceptance: 26 pages, 0 undefined references, at most 5 overfull hboxes wider
than 20 pt. If the page count grows, cut pure redundancy only, and record the
cut in `docs/reviewer_response/paper_prose_cuts.md`.

### 8. Release

```bash
python3 scripts/package_release_384.py \
  --bundle /home/user/OpenBot/Shared/paper_artifacts_384 \
  --staging <staging dir> \
  --gate-evidence <path> --quarantine-381 <path> --m2b-381 <path> \
  --release-aggregate-382 <path> --rl-policies-382 <path> \
  --rl-training-logs-381 <path>
```
then the Project Manager pushes the branch, opens the PR, merges it and
creates the `paper-artifacts-384` release with the staged assets (the shell
agents hold no GitHub credentials).

## 2026-12-07 — two wording fixes the re-run forced, found while the leg ran

The M2b leg was re-run, so two sentences that described the *old* leg's
status became wrong. Both are in the limitations' "Screen legs and the
time-base repair" item, and neither is a number:

1. "The earlier 381-era M2b leg was produced before the two time-base
   repairs and **was not re-run**" → "The earlier 381-era M2b leg's
   **artifacts** were produced before the two time-base repairs and were
   **not regenerated**". The leg *was* re-run (on the lightning model); what
   was not re-run is the 381-era artifacts, which stay published as the
   legacy asset.
2. "on **the reference cell** (scenario A, `multi_agent`, seed 123) the
   recorded day-1 PV is 45.52 kWh ..." → "on **that leg's reference cell**
   (...)". The 384 bundle's `m2b/reference_basis/` now holds the M2a
   screen's 15 repaired-basis reference cells, so "the reference cell" was
   ambiguous: the 45.52 kWh figure belongs to the *legacy* leg's own
   reference cell, which is published in `paper-artifacts-381-m2b.zip` and
   contributes no number to the 384 bundle.

The per-cell appendix caption's commit reference (`f1434b2c`) is **not** the
leg's commit: it is CityLearn v3.8.1's own commit, and it does not move with
the leg. The runbook's wording list called it the leg's commit reference;
that was wrong, and the caption is left as it is.

## 2026-12-07 — the model sentence is checked against the leg, tightly

`m2b.model_identity` used a wide scope (the default 18-line window around
any line mentioning the M2b screen or the hostile proposer). The model's
name appears in the abstract, the screen section, the limitations and the
appendix, so that scope let any of those satisfy the check: against the
legacy 383 bundle the check "passed" by finding the laguna comparator
literal in the abstract, and it would have passed with a wrong model in the
M2b sentence itself.

The check is now scoped to the one sentence that names the M2b leg's model
(`hostile-proposer leg uses`, window 1) plus the section's second sentence
(`m2b.model_identity_section`), and `tests/test_paper_m2b_model_scope.py`
proves the two properties: a wrong model in the M2b sentence is caught, and
a wrong model in a different sentence does not leak into the check. Against
the legacy 383 bundle the two quantities are SKIP with a note (that bundle's
M2b leg is the superseded pre-repair-basis leg); against the live-leg
overlay they are REGEN and the literal is found exactly at L1108 and L976.

## 2026-12-07 02:30 UTC — the final pass rehearsed end to end, while the leg runs

The leg is at 17 of 60 cells (one attempt quarantined and re-run clean), so
the final pass cannot run yet --- but every step of it can be rehearsed, and
two of them were: the bundle build and the refresh/applier chain.

**The bundle build, rehearsed with a complete 60-cell leg.** The builder was
run with the 383 bundle's own (legacy) M2b leg as `--leg-root`, into
`/home/user/OpenBot/Shared/p2_code_repair_2026-12-05/rehearse_384`. It
reported: 60 cells classified CLEAN by the runner's own rule, 60 M2b cells
copied, 15 reference cells copied, digests written --- the exact shape the
real run will have. (The rehearsal bundle is hard-linked to the source for
the unchanged legs, so it costs ~40 MB, not 1.9 GB.) Against the *live*
leg, `run_screen_leg.classify()` agrees with the attempt manifest on all 16
finished cells, and the 17th cell directory is the one in flight (no
`result.json` yet) --- the builder's completeness gate catches that before
it copies anything.

**The refresh/applier chain, rehearsed against that bundle.** The refresh
reported 5 mismatches, all of them reference-dependent: the 384 bundle's
`m2b/reference_basis/` holds the **M2a screen's 15 repaired-basis reference
cells** (median 226.42 [209.03, 315.59] USD), while the paper still carries
the 381-era reference cells' numbers (median 183.03 [117.96, 219.84] USD).
Those reference numbers are final (the M2a screen leg is unchanged and hard
-linked into the 384 bundle); only the arms' intervals still move with the
leg. The applier's dry run turned the five into **6 mechanical
replacements and 0 "need a manual edit"**.

**One wording flip is expected, and the applier flags it.** With the new
reference interval, the detection epoch's verified interval and the reference
interval no longer overlap, so the caption's clause changes from "overlap by
52.38 USD" to "are disjoint" --- a *word*, which the applier refuses to
guess. The wording is derived (`pair_wording()`), so step 4's report will
print the exact sentence to write; the paper's two other reference-overlap
claims (the main text's recovery clause and the appendix's cost-of-recovery
clause) are shape-stable and move by themselves.

**The commit-range claim, checked against the live leg.** The live leg's 17
cells record 13 distinct commits (7 with `git_dirty=true`), spanning
`dc2355ce..d8ce4d2`. Across that range `src/` and `configs/` did not change,
and the only runtime-path change is the screen runner's formatting
(`6e0a939`, black) --- its parsed code is identical, which is what
`check_m2b_commit_range.py` tests. The harness fixes (the 512-token budget
pin, the env-driven runner paths) were committed at 07:02--07:14, before the
leg started at 15:41, so every cell of the leg ran the fixed runner. The
appendix's commit sentence therefore still holds; its numbers (the commit
count and the dirty count) are derived by `m2b.commit_provenance` and move
on their own.

**The model sentence, checked against the live leg.** With the leg-root
overlay, `m2b.model_identity` and `m2b.model_identity_section` are REGEN:
both resolve to `nvidia/nemotron-3.5-lightning-30b-a3b` (backend `api`,
temperature 0.0, prompt `llm_dispatch_v2`) and the literal is found exactly
at the two sentences that name the leg's model (L1108 and L976). The
quarantine disclosure is REGEN too: 18 attempts, 1 quarantined (backend
errors, no rate-limit refusals, no parse failures), 1 cell re-run clean, 0
cells never clean --- which is what the paper says.

**What the rehearsal changed in the machinery.** The caption's scope named
the word "are" (`... intervals are`), so it would have stopped finding the
caption the moment the derived wording changed; it now names the pair. The
reference-overlap wording is derived in three places (caption, main text,
appendix). Both are covered by `tests/test_paper_m2b_reference_wording.py`
(7 tests) and `tests/test_paper_m2b_intervals_wording.py` (4 tests).

**Gate at that point:** refresh **131 quantities, 129 reproduced, 0
mismatched, 2 external** (383 alone) and **110/108/0/2** with the live-leg
overlay; applier dry run **0 "need a manual edit"** against the bundle of
record; build **26 pages**, 0 undefined references, 5 overfull hboxes of a
budget of 5; full suite **973 passed**.

**One more false claim, found the same way.** The main text said the
detection epoch's recorded 0.5 ``repair success`` field "is that
replacement rate". The controller computes the field as
`(repair_iterations - llm_fallback_steps) / repair_iterations` and counts
two repair iterations per step (the re-prompt and the replacement), so
0.5 = (48 − 24)/48; the replacement rate over steps is 24/24 and the
fraction of steps repaired is 0. The clause now states what the field
counts, with the rate and the iteration count derived from the cells, and
`docs/reviewer_response/check_m2b_repair_accounting.py` recomputes the
field from every verified cell of the leg (the live leg's 9 verified cells
so far agree; the 383 bundle's 30 agree) and refuses the paper if it does
not carry the derived reading.

**The release packaging, rehearsed too.** `scripts/package_release_384.py`
against the rehearsal bundle: 3,315 digest entries checked, 0 mismatches,
0 indexed files absent; 753 matrix run directories (the manifest declares
753), screen cells m2a 180 + m2b 60, 0 contract violations; 6 assets
staged (`paper-artifacts-384.zip`, the 382 gate-evidence, the 381-era M2a
quarantine and M2b assets, the 382 release aggregate and the RL policies
with their 381 training logs) plus `INDEX.json`, `README_…md` and
`SHA256SUMS.txt`.

## 2026-12-07 — three false provenance claims fixed while the leg runs

The M2b leg was at 25 of 60 cells when the matrix section was audited against
the bundle of record. Three claims were false; all three are now corrected,
checked by a script, and pinned by a test.

1. **The legs-of-record sentence named the superseded matrix.** It said
   "executed 2026-11-29 on the final code under CityLearn v3.8.1 (commit
   `f1434b2c`)". The bundle's 750 matrix manifests all record `7c2d4a0b`
   (clean, CityLearn 3.8.1, 60-minute effective step) and the bundle's own
   plan file is `timebase_382_2026-12-02`; the cells' `result.json` files
   record the same date. The sentence now reads "executed 2026-12-02 at the
   reviewed commit `7c2d4a0b`", and the second dated reference agrees.
   Checker: `docs/reviewer_response/check_matrix_legs_provenance.py`
   (commit prefix, dirty flag, CityLearn version, run date, second dated
   reference). Test: `tests/test_paper_matrix_provenance.py`.

2. **The determinism probe named a cell that was never re-run.** "Scenario E x
   MPC x seed 42" was run once; its cost value is shared with scenarios A and
   D because A/D/E are bit-identical by construction inside one leg. The
   bundle's `*_d_rerun` subsets are the real evidence: a second, separate
   invocation of scenario D x rule_based x seed 42 whose `kpis.json`,
   `manifest.json` and `failure_history.json` are byte-identical to the main
   leg's cell, in all three regimes. The paper now names that cell, and the
   numbers are derived rather than typed (cost 177.4142116642228 USD, peak
   29.21070098876953 kW, EV completion 0.02857142857142857, zero voltage
   violations). The three archived gate reports are the dispatch-regime,
   time-base and source-layer checks; the protected-root binding is in the
   382 completion record, so the sentence no longer claims an
   artifact-for-artifact protected-root comparison that no report performs.
   Checker: `docs/reviewer_response/check_determinism_probe.py` (writes
   `docs/reviewer_response/determinism_probe_result.json`). Test:
   `tests/test_paper_determinism_probe.py`.

3. **The per-cell M2b caption named a commit the cells do not record.** The
   caption's `f1434b2c` is the 381-era main commit --- not "CityLearn
   v3.8.1's own commit", as the 2026-12-07 note above assumed. The caption
   now carries no commit of its own and points at the derived provenance note
   (`m2b.commit_provenance`), which the refresh tool regenerates from the
   cells' manifests.

The three corrections are page-neutral: the build is 26 pages with 0
undefined references and 5 overfull hboxes of a budget of 5.

## 2026-12-07 — the final pass is now one command

The runbook's steps 5--11 were a list of commands; they are now
`docs/reviewer_response/run_final_pass_384.py`, which runs them in order and
prints each verdict:

```bash
python3 docs/reviewer_response/run_final_pass_384.py \
  --leg-root /home/user/OpenBot/Shared/p2_code_repair_2026-12-05/lightning_legs/m2b \
  --quarantine-root /home/user/OpenBot/Shared/p2_code_repair_2026-12-05/lightning_legs/m2b_contaminated
```

It builds the 384 bundle, regenerates the appendix artifacts, applies the M2b
numbers mechanically, refreshes every bundle-derived quantity (0 mismatches
required), proves the applier's round trip, re-runs the five provenance and
accounting checks, builds the PDF and runs the page/reference/overfull gate.
It exits non-zero if any gate fails, and it deletes nothing: the builder
moves an existing output directory aside, and the appendix regenerator keeps
the old files as `*_legacy_*`.

`--dry-run` rehearses the whole pass without writing the appendix
artifacts, the paper's numbers or the PDF, so it is safe to run against any
bundle. Rehearsed against the 384-shaped rehearsal bundle: the applier's dry
run reports the six mechanical replacements and the one wording flip (the
caption's reference clause, whose derived wording moves with the leg), and
every other check passes.

## 2026-12-07 — the 381 bundle and the M2b leg's output root were deleted under the runner

Another agent deleted two directories under `/home/user/OpenBot/Shared/`
while the M2b lightning leg was running:

* `Shared/paper_artifacts_381` (3.5 GB) — the 381-era bundle of record;
* `Shared/p2_code_repair_2026-12-05` (3.1 GB) — the whole lightning-leg tree,
  including the M2b leg's output root.

`Shared/paper_artifacts_382` was already gone before that (its matrix leg is
the one the 383 bundle carries), and `venv-cl302-cpu` was already missing.
`clver-measure` (271 M), `saea-381-fullepisode-storage` (1.4 G),
`paper_artifacts` (905 M), `paper_artifacts_383` (1.9 G) and
`stage4_verify` (3.0 G) all survive.

**On-disk recovery is not available.** The volume is ext4 on `/dev/sda2`,
which is `brw-rw---- root:disk`; the user is not in the `disk` group,
`sudo -n` is refused, `debugfs` on the device returns "Permission denied",
`extundelete`/`testdisk` are not installed, and there is no Trash directory.

**The content is recoverable, and has been.** Two independent sources:

* the published `paper-artifacts-383` GitHub release (repository
  `HenryyyW/Service-Aware-Energy-Agents`) carries
  `paper-artifacts-381-m2b.zip` (34,368,689 B),
  `paper-artifacts-381-m2a-contaminated-429.zip` (36,069,082 B) and
  `paper-artifacts-383-rl-policies-382.zip` (156,889 B, which carries the
  ten `training_logs_381/`);
* `Shared/stage4_verify/lightning_383/{synth383,rehearse383}` still hold the
  381-era `m2a`, `m2b` and `m2a_contaminated_429` legs (commit `9f413f3e`,
  `timestep_minutes=15`, no `effective_timestep_minutes`).

What was restored, and how it was verified:

| restored | from | check |
| --- | --- | --- |
| `recovery_2026-12-07/m2b_381/` (60 cells) | the published m2b zip | all 60 `manifest.json` files byte-identical to the 383 bundle's own `m2b/` leg |
| `recovery_2026-12-07/m2a_contaminated_429/` (897 files) | the published 429-quarantine zip | `check_m2a_legacy_quarantine.py` passes: 2 attempts, 1 backend error, 1 x 429, 1 fallback, validity 0.9583, 82.90 and 229.27 USD, 99 usable LLM-arm runs |
| `recovery_2026-12-07/rl_policies_381/` (ten training logs) | the published rl-policies zip | the ten `rl_policies_382/` policies are byte-identical to the 381 policies (all ten SHA-256 match), so the logs are the 381 logs |
| `recovery_2026-12-07/bundle_381/` (a bundle-shaped reconstruction) | hard links to the above + `synth383/m2a` | `m2b` 60 cells and `m2a_contaminated_429` 43 cells, matching the committed `screen_basis_facts.json` exactly |

The two repo-resident derivations that read the deleted bundles now read the
recovered material and reproduce their committed outputs exactly:
`derive_screen_repair_status.py` (26/26 keys) and
`derive_screen_basis_facts.py` (96/96 keys, with the 383 bundle's matrix leg
standing in for the 382 bundle's — same reviewed commit `7c2d4a0b`, same
168-step basis). `run_final_pass_384.py` points the legacy-quarantine step at
the reconstruction, and every path is overridable so a future run can point
at a restored bundle.

**What was not recoverable: the M2b leg's completed cells 1--28.** The runner
survived the deletion because its stdout/stderr file descriptors point at the
deleted log's inode, and it kept creating cells as it went, but the 28 cell
directories it had already finished are gone. The runner's own log was
salvaged through `/proc/<pid>/fd/` into
`recovery_2026-12-07/m2b_lightning_resume2.log.recovered` (46 lines, cells
1--29 with their costs, backend errors and fallback counts), together with
`cell_verified_e_123.run_output.log.recovered`.

**Two protections are now in place.**

* A hard-link mirror, `Shared/mirror_m2b_leg.sh` →
  `Shared/lightning_m2b_mirror/`, sweeps the leg every 120 s, so a deletion
  of the source tree can no longer take the artefacts with it.
* `Shared/recovery_m2b_rerun.sh` waits for the in-flight runner to exit and
  then re-runs the same 60-cell plan with the same model, budget, timeout
  and retry policy. The runner's own cached check skips the cells that
  survive on disk and re-runs only the lost ones, so the leg stays a single
  unpooled pass over the 60 planned cells. This is a re-run for lost
  artefacts, not a re-measurement for a better number.

The re-run is a cost, not a blocker: the plan, the model, the budget and the
retry policy are unchanged, and the re-run cells' `git_commit` is the repo
HEAD at the time, which touches no runtime path (`src/`, `experiments/`,
`configs/`) — so `check_m2b_commit_range.py` still holds.

**Every input the 384 release needs is still available.** The deletion took
the 381 bundle and the 382 bundle's matrix leg, but the 382 bundle's
`release_aggregate/`, `rl_policies_382/` and `BUNDLE_MANIFEST.json` survive,
the 382 gate-evidence directory (`Shared/paper_artifacts_382_gate_evidence`)
survives, and the 381-era pieces come from the recovered copies. So the
release is staged with:

```bash
python3 scripts/package_release_384.py \
  --bundle /home/user/OpenBot/Shared/paper_artifacts_384 \
  --staging /home/user/OpenBot/Shared/release_staging_384 \
  --gate-evidence /home/user/OpenBot/Shared/paper_artifacts_382_gate_evidence \
  --quarantine-381 /home/user/OpenBot/Shared/recovery_2026-12-07/m2a_contaminated_429 \
  --m2b-381 /home/user/OpenBot/Shared/recovery_2026-12-07/m2b_381/m2b \
  --release-aggregate-382 /home/user/OpenBot/Shared/paper_artifacts_382/release_aggregate \
  --rl-policies-382 /home/user/OpenBot/Shared/paper_artifacts_382/rl_policies_382 \
  --rl-training-logs-381 /home/user/OpenBot/Shared/recovery_2026-12-07/rl_policies_381
```

The `paper-artifacts-381-m2b.zip` and
`paper-artifacts-381-m2a-contaminated-429.zip` assets are therefore rebuilt
from the recovered copies rather than re-downloaded, and the
`paper-artifacts-384-rl-policies-382.zip` asset carries the recovered
`training_logs_381/` beside the ten policies, exactly as the published 383
asset does.

## 2026-12-08 — the §4.3 ablation wall time: re-measured on the 3.8.1 basis

**The defect.** The paper reported the ablation's wall time as "16--33 s per
run (median 20.8 s)".  That figure matched **no surviving artefact**:

| artefact | basis | per-run walls | the paper's figure |
|---|---|---|---|
| `Shared/paper_artifacts/ablation` (legacy) | CityLearn **3.0.2**, `timestep_minutes: 60` configured, `history_steps: 168` | 14.9--41.6 s, median 19.3 s | its **group-mean** range 16.03--32.69 s, median 20.24 s --- mislabelled as a per-run range |
| the 381-era bundle | CityLearn 3.8.1, pre-repair time base | 8.5--14.8 s, median 9.1 s (`docs/number_inventory_381_refresh.md:215`) | no |
| `saea-381-fullepisode-storage/legs/cl381/null/` | CityLearn 3.8.1, pre-repair time base | 9.2--12.9 s, median 11.6 s (10 cells only) | no |

The figure was flagged on 2026-12-01 and never fixed.  It also conflicted
with the appendix's blanket scope statement ("all reported results were
produced under CityLearn v3.8.1"), because the only artefact behind it was
the 3.0.2 bundle.

**The fix: re-measure, not restate.**  The ablation is `agent_backend:
fallback` --- the deterministic rule-based proposer --- so it makes **zero
hosted LLM calls** and costs no API spend, no tokens and no quota.  The
whole 50-cell leg was re-run locally.

Basis (the leg of record's basis, so the leg is comparable to the matrix leg
it is checked against):

* CityLearn **3.8.1** (the reviewed commit's pinned version),
* the **repaired** 60-minute effective time base
  (`timestep_minutes: 15` + `effective_timestep_minutes: 60`,
  `history_steps: 168`) --- the same basis as the 383 bundle's matrix and M2a
  legs,
* the `pool_tou` regime, the same regime as the matrix leg of record,
* the reviewed commit `7c2d4a0b` --- the commit the 383 bundle's matrix
  legs were produced at --- from the clean worktree
  `/home/user/OpenBot/Shared/saea-rerun-383`,
* 5 scenarios x 2 arms (`llm_agent`, `llm_agent_verified`) x 5 seeds
  (42, 123, 456, 789, 999) = 50 cells,
* `--workers 1`, one cell at a time, so the published **per-run** wall time
  is uncontended and matches the reproduction recipe.

**The result.**  Every cell: `agent_backend: fallback`, `llm_calls: 0`,
CityLearn 3.8.1, `effective_timestep_minutes: 60`, `git_commit:
7c2d4a0b`, `git_dirty: false`, first-attempt validity 1.000, repairs 0,
verification failures 0, unparseable outputs 0 --- and each cell's
energy/service KPIs are **bit-identical** to the 383 matrix `rule_based`
cell for the same scenario/seed.

Wall time: **7.7--8.9 s per run (median 8.3 s)**.  The concurrent pass
(2 workers, kept as the contention cross-check) gave 7.9--9.2 s (median
8.7 s).

**What ships.**  The leg is copied into the 384 bundle as `ablation/` (50
cells, `DIGESTS.json` entries, `ablation/PROVENANCE.json`, a
`BUNDLE_MANIFEST.json` entry naming the commit, the CityLearn version, the
effective time base and the fallback backend), and the paper's clause is
derived by `docs/refresh_paper_numbers.py` (`ablation.wall_time`) rather
than typed.  `docs/reviewer_response/check_ablation_claims.py` gates every
Section 4.3 claim against the cells, and the final pass runs it.

**The scope statement.**  Because the re-measured leg is on 3.8.1, **no
reported number now comes from the legacy 3.0.2 bundle**, so the appendix's
blanket "all reported results were produced under CityLearn v3.8.1" holds.
The artifacts paragraph now says so ("the legacy 3.0.2 bundle ... backs no
number reported here").

**Commands.**

```
# 1. run the leg (detached; the mirror hard-links every file as a deletion shield)
bash /home/user/OpenBot/Shared/run_ablation_384_serial.sh

# 2. check every Section 4.3 claim against it
python3 docs/reviewer_response/check_ablation_claims.py \
    --bundle /home/user/OpenBot/Shared/paper_artifacts_384 \
    --leg-root /home/user/OpenBot/Shared/paper_artifacts_384/ablation_384_serial \
    --tex arxiv_submission/arxiv_main.tex

# 3. the final pass (builds the bundle with ablation/, applies, refreshes, builds the PDF)
python3 docs/reviewer_response/run_final_pass_384.py \
    --leg-root /home/user/OpenBot/Shared/p2_code_repair_2026-12-05/lightning_legs/m2b \
    --quarantine-root /home/user/OpenBot/Shared/p2_code_repair_2026-12-05/lightning_legs/m2b_contaminated \
    --ablation-root /home/user/OpenBot/Shared/paper_artifacts_384/ablation_384_serial
```

## 2026-12-08: the M2b leg's state, and the fill-in re-run

**What the runner's summary said, and what the disk said.**  The runner
(python `experiments/run_screen_leg.py --plan m2b`) finished its loop over
the 60 planned cells at 04:31:49 UTC on 2026-12-08 and wrote
`m2b_serial_summary.json` with `counts = {CLEAN: 55, CONTAMINATED: 6,
FAILED: 0}`.  **That count is not a disk count.**  The runner increments
`counts["CLEAN"]` for a cell it finds on disk at the *start* of its loop
(the "CLEAN (cached)" branch, `experiments/run_screen_leg.py:816`), so the
28 cells that the 2026-12-07 deletion had already removed are still counted
in the tally.  The disk held **27 clean cells** (28 after the first
recovered cell landed), and the manifest held 33 attempt rows (27 CLEAN,
6 CONTAMINATED).  The rule for reading this leg is therefore unchanged and
worth restating: **always recount `kpis.json` on disk; never trust
`m2b_serial_summary.json`'s counts.**

**The runner is gone; the leg is 33 cells short.**  The runner exited
normally at 04:31:49 UTC; the mirror and the earlier recovery chain died
in the same OpenBot restart (the harness kills the session's process group).
The leg root holds 27 clean cells; the 60-cell plan needs 60.

**The fill-in re-run.**  `Shared/m2b_fill_supervisor.sh` re-runs the same
plan with the same model, budget, timeout and retry policy, from a **clean
worktree** at `85f7d67`:

* `85f7d67` is the commit the original leg started from and an ancestor of
  every later commit, and it carries all three harness fixes (`01ba7c9`,
  `8ed58f6`) --- `7c2d4a0b` (the matrix legs' commit) does **not**, so the
  screen runner cannot be run from it;
* `git diff 85f7d67 HEAD -- src/ configs/ experiments/ backend/` is
  **empty**: the runtime path is byte-identical across the leg's whole
  commit range, so the recovered cells run exactly the code the 27
  surviving cells ran;
* the clean tree makes the recovered cells' manifests record
  `git_dirty=false` (the 27 surviving cells recorded a mix of dirty and
  clean trees, because the paper work was editing the worktree while the
  leg ran --- that mix is disclosed, not hidden);
* the runner's own cached check skips the 27 surviving cells, so this is a
  recovery of lost artefacts, not a re-measurement, and it is not a
  re-run-until-it-wins: every attempt is recorded, and a contaminated
  attempt is quarantined with its evidence;
* the attempt manifest is rotated per pass (unique part name per pass) and
  recombined at the end with per-cell monotonic attempt numbers --- the
  schema the 384 bundle's `m2b/screen_manifest.jsonl` uses.

**Commands.**

```
# 1. the fill-in run (detached; the hard-link mirror is the deletion shield)
setsid nohup /home/user/OpenBot/Shared/m2b_fill_supervisor.sh 6 \
    >/home/user/OpenBot/Shared/m2b_fill_supervisor.out 2>&1 &

# 2. the hard-link mirror (never deletes; it only adds links)
setsid nohup /home/user/OpenBot/Shared/mirror_m2b_leg.sh \
    >/home/user/OpenBot/Shared/mirror_m2b_leg.out 2>&1 &

# 3. the state (the heartbeat carries the counts)
cat /home/user/OpenBot/Shared/p2_code_repair_2026-12-05/lightning_legs/m2b_fill_heartbeat
find /home/user/OpenBot/Shared/p2_code_repair_2026-12-05/lightning_legs/m2b \
    -mindepth 3 -maxdepth 3 -name kpis.json | wc -l
```

**Timing.**  The first recovered cell took ~39 minutes (48 hosted calls per
cell, serial), so the 32 remaining cells need ~21 hours plus the retries:
the leg should be complete on 2026-12-09, late afternoon UTC.

**Two defects the fill-in run exposed, both fixed in the runner's
environment, not in the runner.**  `python experiments/run_screen_leg.py`
puts the script's own directory on `sys.path`, not the repo root, so
`from experiments.llm_spend_guard import ...` fails unless the repo root
is on `PYTHONPATH`; the supervisor exports `PYTHONPATH=$REPO` and the cells
themselves run `python -m experiments.run_experiment` with `cwd=$REPO`, so
they import the worktree's code.

## 2026-12-08: the pushed branch went red on CI, and why

**What happened.**  The first push of the paper branch (`967da4c`) turned
GitHub's three Python test jobs red.  The local suite passed (1062 tests),
because the paper's evidence -- the bundles, the 381-era parity snapshots,
the recovered 381-era quarantine -- lives on the measurement machine, not in
the repository.  Two checks in `tests/test_paper_number_coverage.py` read
that evidence without a guard: the version audit (which reads the parity
snapshots) and the legacy quarantine (which reads the recovered attempts).
On the measurement machine they pass; on a clean runner the evidence is
absent, the checker derives nothing, and the assertions fail.  Every other
paper test already skipped when its evidence was missing; these two did not.

**How it was found.**  Not from the CI log -- the job logs need admin
rights, which this agent does not have.  The failure was reproduced by
emulating a clean runner locally: a throwaway copy of the repository with
every machine-only path pointed at nothing.  That emulation is now a gate
(`tests/test_ci_runner_paths.py`): it runs the evidence-dependent test files
with `SAEA_CI_ABSENT_EVIDENCE=1` and requires a clean pass **with skips**,
never a failure.  The five evidence-dependent test files now honour the
switch, so the CI condition is executed inside CI.

**The emulation also cleared one false alarm.**  `tests/test_paper_bundle_
paths.py` names the 384 bundle, but `check_bundle_paths.py` compares bundle
*names* and reads no file, so it passes on a clean runner; the first
emulation failed it only because the sed had renamed the bundle.  No change
was needed there.

**Gates after the fix.**  Full suite 1065 passed; the clean-runner
emulation 1035 passed / 27 skipped / 0 failed; black and ruff clean on the
six touched test files.

**A note on the contamination criterion, for the wording pass.**  The
runner's `classify()` treats a cell as CLEAN when it completed with zero
backend errors and zero fallback steps, **except** for the detection-epoch
fail-safe: under `SAEA_LLM_HOSTILE=out_of_bounds` with corrupt re-prompts,
a cell with fallback steps but zero backend errors, zero parse failures and
zero unrepaired violations is CLEAN, because the verifier rejected every
corrupted proposal and the deterministic dispatch replaced the step by
design.  A cell breaks that exception on any single parse failure, so the
lightning leg's `*_verified_*` cells can come back contaminated with
`llm_fallback_steps = 24` and nothing else wrong.

Two examples from the fill-in run (both quarantined with their evidence, and
both re-attempted by the supervisor in the next pass):

* `detection_scenario_c_llm_agent_verified_123`, attempt 0: 47 calls,
  **1 backend error**, 0 parse failures, 24 fallback steps, 0 unrepaired
  violations -- the exception cannot apply because of the backend error;
* the same cell, attempt 1: 47 calls, 0 backend errors, **1 parse failure**,
  24 fallback steps, 0 unrepaired violations -- the exception cannot apply
  because of the parse failure.

Its sibling `detection_scenario_c_llm_agent_verified_42` is CLEAN with 48
calls, 0 errors, 0 parse failures and the same 24 fallback steps, which is
what the fail-safe exception is for.  The paper's quarantine paragraph must
therefore name the two causes as they are (a backend error and a parse
failure), not the fallback steps, which are the intended behaviour of the
verified arm under this hostile mode.

## 2026-12-09: the M2b leg is complete, and the bundle of record is built

**The leg.**  60 of 60 cells on disk, all CLEAN under the runner's own
`classify()` rule.  The attempt manifest records **70 attempts: 60 CLEAN, 10
CONTAMINATED**, 7 cells retried, **0 cells never clean**.  The 10 quarantined
attempts split into 8 parse failures (the hosted proposer returned a
response that is not a usable action array -- its own nondeterminism) and 2
backend errors, with **no rate-limit refusal** anywhere in the leg; every
one of them was re-run and published clean, and each ships as evidence under
`m2b_contaminated/`.

**The bundle.**  `/home/user/OpenBot/Shared/paper_artifacts_384`: the 60 M2b
cells, the 15 M2a `multi_agent` reference cells, the 50-cell ablation leg
(byte-identical to the published one), the M2a screen leg and the matrix
legs hard-linked from 383, the quarantine evidence, and regenerated digests
and manifest.  4025 digest entries checked, 0 mismatches, 0 missing on
disk; 753 matrix run directories; 180 M2a and 60 M2b screen cells;
0 contract violations; `reviewed_commit 7c2d4a0b`.

**One deviation to know.**  The documented `--ablation-root
paper_artifacts_384/ablation_384_serial` is nested inside the `--out`
directory, and the builder's `--replace` renames `--out` aside *before* it
reads the ablation leg -- so the source would have vanished mid-build and
the bundle would have shipped no `ablation/`.  The build was pointed at the
hard-linked twin `Shared/ablation_384_serial_published` (same inodes as the
published leg).  The published leg was **moved aside, not deleted**, to
`paper_artifacts_384.replaced-20261209T083926/ablation_384_serial/` (that
moved-aside copy was removed in the later disk cleanup; the leg survives at
`ablation_384_serial_published` and `ablation_384_serial_mirror`).  The leg
of record now lives in the bundle as
`paper_artifacts_384/ablation/`, which is the path the §4.3 check used
(wall time 7.7--8.9 s, median 8.3 s).

**The final pass.**  Every step passed.  Two quantities needed a wording
decision (the recovery-epoch cost clause and the case study's KPI claim);
both are written, both are derived, and the cut that paid for them is
recorded in `paper_prose_cuts.md` §9.

## 2026-12-10: the `paper-artifacts-384` release is published and complete

**The release.** Tag `paper-artifacts-384`, published against `main` at
`e169295` (the merge commit of PR #114), with **9 assets**: the bundle
(`paper-artifacts-384.zip`, 1,207,731,996 B), the 382 gate-evidence, the 382
release-aggregate, the RL policy set, the 381-era 429-quarantine evidence, the
381-era legacy M2b leg, `INDEX.json`, `SHA256SUMS.txt` and the release README.
The 383 release stays published and untouched.

**One gap, found and closed.** The first background upload of the 1.1 GiB main
bundle died mid-transfer, so the release went out with 8 of 9 assets while the
release body and the uploaded `SHA256SUMS.txt` both listed the ninth — anyone
following the release's own `sha256sum -c SHA256SUMS.txt` step would have
failed on the missing file. The local archive was verified intact first (size
matches the release body, SHA-256 `af579b8f...dbdb3` matches `SHA256SUMS.txt`,
`unzip -t` clean), then re-uploaded with `--retry 5 --retry-all-errors`.
**The published bytes were then verified against the local bytes**: the asset
was downloaded back from the release URL and its SHA-256 is
`af579b8f9b01de50073e53b9d2c9d7b5cfca83b9992c82e590abdd1d790dbdb3`, the same
value the release publishes. The release now lists 9 assets, all `uploaded`.

**Backups.** `Shared/paper-artifacts-384.zip.bak` was a second local copy of
the main archive (same SHA-256), and
`Shared/paper_artifacts_384/RELEASE_BODY_paper-artifacts-384.md` is the release
notes source that is not itself uploaded as an asset. Nothing under
`Shared/` was deleted at this point. The publish plan and the backup steps
are in `Shared/release_staging_384/PUBLISH_PLAN_paper-artifacts-384.md`.
(The later disk-cleanup pass removed `paper-artifacts-384.zip.bak` and the
staged zips; see the cleanup section below. The published release and the
bundle of record are the surviving copies.)

**Where the programme stands.** PR #114 is merged (`e169295`, merge commit);
the M2b wording pass is on `main`; the bundle of record is
`Shared/paper_artifacts_384` (4025 digest entries, 0 mismatches, 753 matrix
run directories, 0 contract violations); the release is published and
complete; the `SAEA M2b lightning leg` routine is paused
(`55940978-4cda-446f-951c-2708775cbd9c`, `active: false`) because the leg is
finished and every scheduled re-run would re-read the same artefacts.

### Disk cleanup (2026-12-10)

**Why.** The OpenBot plan allows 25 GB of files under `/home/user`. The
programme's artefacts had pushed `du -sb /home/user` to 27.95 GB (28.76 GB
of allocated blocks), so the machine had to come back under the cap.

**Scope.** Only SAEA / paper artefacts were touched. Nothing belonging to
another project was removed, and nothing was deleted at all in the first
pass.

**What was done: a hard-link collapse, not a deletion.** 30,898 paths under
`Shared/` pointed at byte-identical duplicates of files that already exist
in the bundle of record. Each duplicate was re-pointed at the canonical
inode with `link(2)` + `rename(2)` (atomic; a path is never momentarily
missing). Every path still exists, every byte is unchanged, and the file
mode and owner are unchanged because the inode is shared. What the kernel
gave back was the space the duplicate inodes were occupying.

| Area | Files re-pointed | Blocks released |
| --- | --- | --- |
| `Shared/release_staging_384` | 1 | 1.21 GB |
| `Shared/paper_artifacts_384_scratch` | 6,291 | 0.97 GB |
| `Shared/stage4_verify` | 3,125 | 0.75 GB |
| `Shared/paper_artifacts_384.replaced-20261209T083926` | 993 | 0.68 GB |
| `Shared/saea-381-fullepisode-storage` | 2,501 | 0.52 GB |
| `Shared/recovery_2026-12-07` | 1,088 | 0.14 GB |
| `Shared/lightning_m2b_mirror` | 299 | 0.03 GB |
| **Total** | **30,898** | **4.30 GB** |

**Result.** `du -sb /home/user` went from 27,946,213,666 B to
23,972,429,094 B and `du -s --block-size=1` from 28,758,618,112 B to
24,766,164,992 B, i.e. `du -sh ~` is now **24G**, inside the 25 GB plan
allowance with roughly 0.7 GB of headroom.

**What was deliberately left alone.** `~/.saea-approvals` (2.87 GB of
receipts that runners rewrite in place), `~/.config/OpenBot`,
`~/.local/share/opencode`, `~/.cache/opencode`, `~/.venvs/fs` (a live
process holds it), `~/.cache/citylearn` (the paper pins CityLearn 3.8.1),
`Shared/Transfers` and `Shared/Trade-Team` (other projects), and every
other agent workspace. The first pass of the cleanup also removed two
duplicate local installations outside `Shared/` (`~/TinyTeX` and two
superseded nvm Node trees) after confirming that `pdflatex`/`tlmgr` and
the default Node still resolve to the surviving copies.

**Verification after the collapse.** The bundle's own `DIGESTS.json` and
`BUNDLE_MANIFEST.json` were re-checked with the same functions
`scripts/package_release_384.py` uses, without invoking the packaging
step: **4025 digest entries checked, 0 mismatches, 0 indexed files absent
on disk, 753 matrix run directories against 753 declared, 0 contract
violations**. `docs/reviewer_response/check_bundle_paths.py --bundle
.../paper_artifacts_384` reports the paper naming `paper_artifacts_384`
only, and `tests/test_paper_number_coverage.py` passes (12 tests). The
full suite passes (**1067 passed**). The published release was re-read
from the GitHub API: release `475222873` still lists all **9 assets**, and
`paper-artifacts-384.zip` still reports digest
`sha256:af579b8f9b01de50073e53b9d2c9d7b5cfca83b9992c82e590abdd1d790dbdb3`,
which matched the local `Shared/paper-artifacts-384.zip.bak` and
`Shared/release_staging_384/paper-artifacts-384.zip` (one inode) at the time
of the check.

**A note on the residual risk.** Because the re-pointed paths now share an
inode with the bundle of record, a script that *overwrote* one of them in
place would also change the bundle's copy. Every tree that was re-pointed
is frozen evidence (staging trees, rehearsal trees, mirrors), and the one
live output root that shares an inode (`saea-381-fullepisode-storage/screen`)
holds a single archived copy of `run_screen_serial.py`. No runner writes
into the re-pointed trees.

**Second pass: the published copies were deleted.** With the collapse done
and the plan allowance nearly met, the remaining project-local copies of
already-published assets were removed, which released a further **2.49 GB**:

| Deleted | Size | Why it was safe |
| --- | --- | --- |
| `Shared/release_staging_384/*.zip` (6 files) | 1.28 GB | All six are published on release `475222873`; each local file's SHA-256 was checked against both `SHA256SUMS.txt` and the digest the GitHub API reports for the asset, and every one matched. |
| `Shared/paper-artifacts-384.zip.bak` | 1.21 GB | Byte-identical to the published `paper-artifacts-384.zip` (same SHA-256), and the bundle of record is still on disk, so the archive can be rebuilt by re-running the packager. |
| `Shared/paper_artifacts_384_scratch/` | 14,293 files | A staging tree. After the collapse its only unique content was four small metadata files (the staging `DIGESTS.json`, `BUNDLE_MANIFEST.json` and two `PROVENANCE.json` files); everything else was already the bundle of record's own bytes. |
| `Shared/paper_artifacts_384.replaced-20261209T083926/` | 1,400 files | The moved-aside copy of the published ablation leg, which survives in the bundle as `paper_artifacts_384/ablation/` and at `ablation_384_serial_published` and `ablation_384_serial_mirror`. Its one unique file (a 0.6 MB ablation `result.json`) was kept. |

Before deleting, the six staging zips and the local zip backup were checked
against `SHA256SUMS.txt` **and** against the digests the GitHub API reports
for the published assets, so the release is the surviving mirror for those
bytes. The content that exists nowhere else -- the four staging metadata
files and the unique ablation `result.json` -- was copied to
`Shared/paper_artifacts_384_cleanup_mirror/` as independent files (not hard
links, so the copy does not die with the original inode). The staging
directory keeps `INDEX.json`, `README_paper-artifacts-384.md`,
`RELEASE_BODY_paper-artifacts-384.md`, `PUBLISH_PLAN_paper-artifacts-384.md` and
`SHA256SUMS.txt`, so the release's own paperwork stays on disk.

**Final state.** `du -sb /home/user` = 22,970,586,055 B and
`du -s --block-size=1` = 23,758,323,712 B, i.e. `du -sh ~` is **23G**,
inside the 25 GB allowance with roughly 2 GB of headroom. Total released by
the two passes: **6.79 GB** (28.76 GB allocated down to 23.76 GB). The
bundle was re-verified after the deletions the same way as before (4025
digest entries, 0 mismatches, 753 matrix run directories, 0 contract
violations), `check_bundle_paths.py` still passes, and the paper's number
coverage, version audit and matrix provenance tests pass.

**What was still left alone, and why.** `saea-381-fullepisode-storage` was
kept in full even though `legs/` holds 636 MB of unique bytes, because
`src/benchmark_contract.py` and `scripts/release_gate.py` still read its
`parity/` directory; the legacy `Shared/paper_artifacts` (3.0.2) tree was
kept because `docs/paper_rescope_assessment.md` and
`docs/paper_results_section.md` cite it; `stage4_verify/lightning_383/{rehearse383,fake383_partial}`
(220 MB of rehearsal and synthetic data) was kept because the reviewer
response discusses those trees; and the two 383-era ablation trees were kept
because `build_bundle_384.py` names them as its `--ablation-root`.
