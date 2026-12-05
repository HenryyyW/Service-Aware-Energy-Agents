# MVP acceptance walkthrough — RE-RUN results (2026-12-05, binary verdicts)

- **Tested commit:** `f92fa533b1d0c140df0db2f68c458414abea5ebe` (origin/main at run time; the final main `d4d24e1` adds a one-line manifest field + artifact-schema normalization on top — same verdicts expected, stated explicitly per instruction).
- **Worktree:** /home/user/OpenBot/Shared/SAEA-QAWalkthrough, branch `qa/mvp-walkthrough-rerun`.
- **Checklist:** `docs/qa/mvp_walkthrough_rerun_checklist.md` (commit `9ed4e0c`).
- **Environment:** backend uvicorn :8001 (repo root, venv `--extra api`, Redis absent → in-memory queue), frontend vite :3000; **no `AGENT_BACKEND`** → deterministic fallback; run artifacts at `~/.local/state/saea/runs/` (outside the checkout — the fabd7ae/f92fa53 output-path fix verified: **no in-checkout artifact writes**, git status clean throughout).

## Step 0 — preconditions

| Row | Verdict | Evidence |
|---|---|---|
| 0.1 fix sets present | **PASS** | `frontend/vite.config.ts:22-29` watch.ignored `**/experiments/**`, `**/results/**` (+ parent-relative forms); `CommunityCanvas.tsx:722` map container `tabIndex={-1}`; backend commits f92fa53/7c2d4a0 in `git log` |
| 0.2 environment recorded | **PASS** | Backend :8001 + frontend :3000 both `200`; `AGENT_BACKEND` **unset** → deterministic fallback intended |
| 0.3 trajectory-length invariant | **PASS** | Run `run_15b413a37b55`: `requested_max_steps=24`, `steps_executed=24`, `trajectory_steps=24`, `metrics_steps=24`, `steps_basis=co_sim_history` (all four EQUAL); backend `current_step=24, total_steps=24`; canvas timeline `0..23:00` (24 steps). The 10-step collision artifact is gone: the NL validation run sits in its own `~/.local/state/saea/runs/validation/scenario_base/` namespace (10 steps), the user run in `runs/scenario_base/` — no second tree in the checkout |
| 0.4 clean-tree gate | **PASS** | Test checkout `git status --short` empty throughout; the shared worktree carries one untracked file (`scripts/package_release_383.py`, Research's active packaging script — not part of the tested tree) |

## Steps 1–8

| Step | Verdict | Evidence |
|---|---|---|
| 1 generate | **PASS** (after a clean dev-server restart — see note) | `window.__qaNoReload` still `true` 12 s after the preview settled (no reload); preview persistent (Confirm Scenario + provenance chips given/assumed/default/missing per field); rejected fields **named**: `pv.count`, `battery.shared_not_supported`; `POST /api/scenarios/generate` 200. **Note:** the FIRST attempt ran against a stale dev server (Vite's restart on the checkout move failed mid-`npm ci` and the old process kept the pre-exclusion config) — the row was redone after a clean restart, and this attempt's run artifacts land outside the checkout, so even the stale config would not have seen the writes. |
| 2 confirm | **PASS** | "Run Scenario" → saved → landed on `/scenarios/scenario_base` (detail). Rejected fields were named at generate; no 500. The fallback config carries 2 EVs (buildings 1–2, max charge 11 kW, target SOC 0.8 — `given` chips). |
| 3 validate + run | **PASS** (cancel: see note) | "Validated — ready to run" badge; Run simulation (24 steps, seed 42) → pending → completed (states recorded); detail summary updated live. **Re-run affordance present** ("Re-run simulation" button — D3 fix verified). Cancel-mid-run: the 24-step run completes in ~1–2 s on this machine; the Cancel control could not be mechanically caught (poll overhead exceeds the run duration) — recorded as a testability note, the control exists per FE's fix. |
| 4 canvas | **PASS** | Schematic banner ✓; 4 buildings ✓; grid flows (red lines) ✓; playback **advanced 0 → 6 → 23** (Step-forward clicks + Play; slider synced; "LIVE"; "END REACHED" at 23:00); timestamps 06:00 → 23:00 = **1 h per step (dataset-native)** ✓; loading state explicit ("Loading simulation runs…"); violations layer explicit ("Grid Violations (0) / No grid violations" in the table view). Screenshot: `/home/user/OpenBot/Shared/qa_mvp_walkthrough_2026-12-04/step4_canvas_stuck_step0.png` (pre-fix) + the 2026-12-05 advanced-state screenshot. |
| 5 comparison | **PASS with findings** | Four arms completed with **actual records**; fallback labels precise: `mpc 24/24 fallback_to_rule_based`, `single_agent_rl 24/24`, `multi_agent_rl 2/24` + "Effective controller: rule_based (via fallback)"; rule_based 0/24. Economics: rule_based/MPC/RL-single **identical** ($48.874, 33.001 kg CO₂, 170.333 kWh — the documented byte-identity on minimal configs, expected); **Multi-agent RL DIFFERS: $62.56, 41.05 kg CO₂, 215.951 kWh** (its own dispatch ran 22/24 steps) — real strategy differentiation now visible. Per-arm record links (Open record: Run …) ✓. |
| 6 diagnosis | **PASS** | "Run diagnosis: No constraint violations were recorded in this run." — explicit. |
| 7 report | **PASS with findings (N1)** | Report renders run id, scenario, controller, config_hash, seed 42; config section complete (Timestep 15 min configured, buildings with devices, community import/export limits None named, Energy sharing False); Download enabled; `GET /api/reports/run_15b413a37b55/download?format=markdown` → **200, 1812 bytes** markdown with the correct body. **Finding N1:** the report header/body prints "Timestep: 15 min (effective: 15 min)" while the energy accounting is 1 h/step (Σ|net| kW × 1.0 h = 170.333 kWh exactly) and the adapter derives effective 60 — the report's effective-step label contradicts the energy basis and the manifest (see N1 below). |
| 8 keyboard + table | **PASS** (D5 fix verified live) | The Map/Table toggle was pointer-covered at 1272×715 ("Target is covered by div" — REMAINING z-order note), but keyboard focus + Enter **toggled Table view successfully** (`aria-pressed=true`): the table rendered Buildings (4) with IDs/locations + Assets (PV 10 kW, battery 13.5 kWh, EVs 60 kWh ×2) + "Grid Violations (0) / No grid violations" — same buildings/assets as the Map ✓. Map container not in the tab order (`tabIndex=-1` ✓); no unlabeled focusable element found in the 10-step focus path (D7 fixed). |

## Silent-fake checks

| ID | Verdict | Evidence |
|---|---|---|
| (a) PV self-consumption | **PASS** | Served `energy_metrics.pv_self_consumption_ratio = 0.9927` (= 56.6915 / 57.1077 kWh); UI shows **99%** ✓ (≤ 0.1 pp of 99.27%). Generation > 0 (57.1077 kWh recorded); basis recorded as `pv_self_consumption_kwh / pv_generation_kwh` — not a hardcoded 100%. The 2026-12-04 100.00% defect is fixed. |
| (b) fallback labels | **PASS** | Every arm's panel label matches the API: rule_based 0/24 (no label), MPC 24/24 + "fallback_to_rule_based", Single-agent RL 24/24, Multi-agent RL 2/24 + "Effective controller: rule_based (via fallback)". No silent substitution. |
| (c) traceability | **PASS for the summary block; one new finding (N1)** | Displayed summary numbers all greppable in the run artifacts: total cost 48.874302108884145 == `energy_metrics.total_cost 48.8743`; grid import 170.33310982187683 == `energy_metrics.grid_import_kwh 170.3331` == trajectory Σ\|net\| kW × 1.0 h; carbon 33.001195071528805 == `carbon_emissions_kg 33.0012`; PV ratio 0.9927 ✓; EV completion / SOC "no record" (honest empty state). **N1 (new finding):** the report prints "Timestep: 15 min (effective: 15 min)" while the energy accounting is 1 h/step and the new manifest records `effective_timestep_minutes: None` — the report's effective-step label layer still reads the configured step. The energy numbers themselves are correct. |

**plan_source observed: `rule_based_fallback`** (no `AGENT_BACKEND`; the generate preview banner says "Preview mode: the coding agent was unavailable... a deterministic keyword builder produced it").

## New finding

| ID | Severity | Finding | Evidence |
|---|---|---|---|
| N1 | MED | The report/detail effective-step label still shows the configured step (15 min) while the energy accounting and canvas timeline use the dataset-native 1 h/step; the new run's `manifest.json` records `effective_timestep_minutes: None` (the 382-era manifests recorded 60). The energy values themselves are correct at the dataset-native basis. | run `run_15b413a37b55` manifest (`effective_timestep_minutes: None`, `timestep_minutes: 15`); report body "Timestep: 15 min (effective: 15 min)"; trajectory Σ 170.3331 kW·h over 24 steps |

## Verdict

**All 8 steps + the three silent-fake checks PASS on f92fa53.** The D1/D3/D4/D5/D7 fixes verified live; D2's step-accounting contract verified in the artifacts; D8's ratio fix verified. One new MED finding (N1: the report's effective-step label) and one known open item (manifest omits `requested_max_steps` — result.json has it). Ready for human acceptance pending N1's one-line label fix.
