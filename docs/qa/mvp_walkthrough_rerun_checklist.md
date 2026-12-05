# MVP acceptance walkthrough — RE-RUN checklist (binary verdicts)

Companion to `docs/mvp_walkthrough_2026-12-04.md` (the 2026-12-04 mechanical
run that found defects D1–D8). This checklist is written for the re-run AFTER
the fixes land: Frontend Engineer 2's `fix/mvp-walkthrough-ui` (vite watch
exclusions; Re-run + Cancel controls; native Map/Table button in a topmost
overlay; provenance rows; map container `tabIndex=-1`), Backend/Sim A's
trajectory-length / step-accounting fix (D2 + backend half of D1), and
Backend/Sim B's PV self-consumption fix (D8).

Every row has a binary PASS/FAIL rule. A row FAILs unless its evidence is
captured — "looks fine" is not a verdict. Do not edit application code during
the re-run; a failed row is recorded, not fixed.

## Step 0 — preconditions (all must PASS before step 1)

| # | Assertion | Evidence to capture | PASS rule |
|---|---|---|---|
| 0.1 | The checkout contains BOTH fix sets: FE `fix/mvp-walkthrough-ui` changes (vite watch exclusions for `experiments/**`, `results/**`, `data/schemas/**`, `reports/**`; Re-run + Cancel controls; map container `tabIndex=-1`) AND the backend trajectory-length fix. | `git log --oneline -3`; `grep -n "experiments/\*\*" vite.config.ts`; `grep -rn "tabIndex" frontend/src/pages/CommunityCanvasPage.tsx` | Exclusions present in vite config; `tabIndex=-1` on the map container; backend fix commit in the log |
| 0.2 | Environment recorded: backend `python -m uvicorn backend.app.main:app --reload --port 8001` from the repo root; frontend `npm --prefix frontend run dev`; `AGENT_BACKEND` unset (deterministic fallback) unless the real planner is intended — record which. | command history; `printenv AGENT_BACKEND` (empty or value) | Both servers respond (frontend `200` on :3000; backend logs requests); plan_source intention recorded |
| 0.3 | **Trajectory-length invariant (D2)**: recorded trajectory length == backend-reported steps == UI timeline claimed steps. | `wc -l trajectories.jsonl(.gz)` for the run dir; `GET /api/simulations/<run_id>` → `current_step`, `total_steps`; canvas "Step N / M" text | All three numbers are EQUAL and > 0. Any mismatch = FAIL of step 0; do not proceed — re-run only after the backend fix lands |
| 0.4 | Clean-tree gate: `git status --short` empty in the test checkout (no stray artifact files — the 2026-12-04 run's reload was triggered by backend writes into the watched tree). | `git status --short` | Empty output (untracked packaging scripts in OTHER checkouts do not count here) |

## Steps 1–8 (one row each)

| Step | Exact assertion | Evidence to capture | PASS rule |
|---|---|---|---|
| 1 generate | Clicking **Generate config** must NOT reload the page: set `window.__qaNoReload = true` before clicking; after the preview settles (≥ 10 s), `window.__qaNoReload` must still be `true` and the textbox must still hold the typed description. The config preview must render in place with (i) provenance chips (given/assumed/default/missing), (ii) every rejected/defaulted field **named** (e.g. `pv.count`, `battery.shared_not_supported`). | Screenshot after 10 s; `window.__qaNoReload` value; the textarea value; the response of `POST /api/scenarios/generate` (status + `plan_source` + `rejected_fields`) captured via the network tab or curl replay | No reload happened; preview visible and persistent; `plan_source` recorded (expected `rule_based_fallback` without `AGENT_BACKEND`); rejected fields named |
| 2 confirm | Confirm must save the scenario and land on `/scenarios/<scenario_id>`; an invalid config returns a **named 422** naming the field (never a 500). | URL after confirm; the saved scenario's `GET /api/scenarios/<id>` response (buildings, EVs per building); screenshot of the detail page | Landed on the detail page; `GET` returns the config with the described buildings/EVs; (optional negative) an invalid description yields 422 with a field name |
| 3 validate + run | (a) validate reports `valid`; (b) the 24-step run (seed 42) completes; (c) **Re-run and Cancel controls exist** (FE fix) and Cancel mid-run stops the run with an explicit cancelled state; (d) a failure path shows reason + next step (never a blank screen). | Lifecycle states polled every 500 ms (pending → running → completed); screenshot of the Cancel control during a second run; the cancelled run's status via `GET /api/simulations/<id>` | (a) `valid`; (b) completed with `current_step == total_steps`; (c) Cancel visible during a run and the cancelled status recorded; (d) any failure text names a reason |
| 4 canvas | The canvas must (i) render buildings, assets, grid flows; (ii) show the schematic banner; (iii) advance the step on Play/Step-forward/slider (the 2026-12-04 run was stuck at `0 / 23:00` with a React setState-during-render error); (iv) show trajectory timestamps at the effective (dataset-native) step; (v) expose explicit loading/empty/failure states. | Screenshot at step 0 and after advancing ≥ 5 steps; the "Step N / M" text at each; console errors during interaction; the trajectory file length from step 0.3 | Step advances (N ≥ 5) after Play/Step-forward; no new console errors; timestamps advance by the effective step (60 min → 1 h per step) |
| 5 comparison | Four strategies each show either an **actual run record** (cost/import/carbon/peak) or an honest `no record`; falling-back arms carry the labeled reason (`24 steps / fallback_to_rule_based` style) — see silent-fake (b). The 2026-12-04 defect: identical economics across arms is EXPECTED on the minimal config (documented byte-identity), so do not fail identical numbers — fail a **missing or wrong fallback label**. | Screenshot of the completed comparison; per-arm `controller_fallback_steps` / `controller_fallback_reason` from `GET /api/simulations/<run_id>`; the record links (Open record: Run …) | Each arm: record OR labeled fallback, matching the API values; no arm shows metrics without a corresponding run record |
| 6 diagnosis | Diagnostics show findings with evidence and next steps, or the explicit "No constraint violations were recorded in this run." reading. | Screenshot; the diagnosis text | Explicit content present (findings or the no-violations sentence) — never an empty panel |
| 7 report | The report contains the scenario configuration (requested vs effective timestep, buildings with devices, community limits, energy sharing, grid network) + run id, seed, controller; the Download buttons are enabled and a download returns HTTP 200 with non-empty `text/markdown`. | `GET /api/reports/<run_id>/download?format=markdown` status + byte count; screenshot of the report page | Status 200, bytes > 0, content-type markdown, and the body contains the configuration section |
| 8 keyboard + table | Tab from the canvas top reaches every control with an accessible name; the map container is NOT focusable (`tabIndex=-1`, FE fix); the Table view activates by keyboard and shows the same numbers as the Map at the same step. | The recorded focus path (activeElement after each Tab, 10+ steps); the Table view numbers vs the Map at the same step | No unlabeled focusable element; Table reachable and numbers match the Map; the map container absent from the tab order |

## Silent-fake checks (explicit rows — each with its source-of-truth field)

| ID | Exact assertion | Source of truth | Evidence to capture | PASS rule |
|---|---|---|---|---|
| (a) PV self-consumption | The UI/report value must EQUAL the run artifact's value: `pv_self_consumption_kwh / pv_generation_kwh × 100` (rounded to the displayed precision). It must NOT be 100% when generation is zero, and must not be derived from a different step window than the recorded trajectory. | `result.json` → `energy.pv_self_consumption_kwh`, `energy.pv_generation_kwh`, `energy.pv_curtailment_kwh` | The displayed % ; the three artifact fields; the step-window used (from step 0.3) | Displayed % == artifact % within rounding (≤ 0.1 pp). If generation == 0: the UI must show an explicit "no PV generation" state, never 100%. The 2026-12-04 run showed 100.00% vs the artifact 95.9% → FAIL until Backend/Sim B's fix lands |
| (b) fallback labels | Every strategy arm whose run has `controller_fallback_steps > 0` must display a visible label with the step count AND the reason (e.g. `24 steps / fallback_to_rule_based`); arms with `0` show no fallback label; arms with no run show `no record`. | `GET /api/simulations/<run_id>` → `controller_fallback_steps`, `controller_fallback_reason`, `controller_type` | Per-arm: the API values + the panel label screenshot | Panel label == API values for all four arms. A silent substitution (different effective controller, no label) = FAIL |
| (c) traceability | EVERY number shown on the canvas/comparison/detail/report must be greppable out of the run artifacts: `result.json`, `kpis.json`, `market_results.jsonl`, `trajectories.jsonl(.gz)`. For each displayed number, run the grep against the run directory; the value (or its exact derivation from recorded fields, stated in one line) must be found. | The four artifact files of the run under test | For each displayed number: the grep command + the matching file:line (or the one-line derivation) | 100% of sampled numbers (≥ 10, including the summary block: total cost, grid import/export, PV figures, EV completion) found in the artifacts. Any number found only in a different step window (e.g. 168-step internal accounting vs the recorded 10/24 steps) = FAIL — this is the 2026-12-04 D2/D8 class |

## Post-run bookkeeping

- Record the tested commit, the plan_source seen, and the three silent-fake
  outcomes in the known-flags table of `docs/mvp_walkthrough.md` (replacing
  the placeholder row).
- Delete any venv / node_modules created for the re-run before reporting
  (disk quota); they are reproducible with
  `uv sync --frozen --extra api` + `npm ci`.
