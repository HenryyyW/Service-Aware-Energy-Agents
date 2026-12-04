# MVP acceptance walkthrough — mechanical QA run (2026-12-04)

- **Commit under test:** `0f190284c70259711ce63f4b1931cb657dd594b5` (origin/main, PRs #101/#102 merged)
- **Environment:** Linux; Chrome via OpenBot browser tooling; backend `python -m uvicorn backend.app.main:app --reload --port 8001` from the repo root (venv, `--extra api`; Redis absent → in-memory queue); frontend `npm --prefix frontend run dev` (vite, port 3000, proxy 127.0.0.1:8001). No `AGENT_BACKEND` configured → the LLM path ran the deterministic fallback.
- **Runner:** QA/DevOps agent (mechanical browser drive: trusted clicks/keys + DOM reads; no product code edited).

## Commands used

```bash
python -m uvicorn backend.app.main:app --reload --port 8001   # repo root
npm --prefix frontend run dev                                 # port 3000
# NL generate replay (evidence for plan_source):
curl -s -X POST http://127.0.0.1:8001/api/scenarios/generate \
  -H "Content-Type: application/json" \
  -d '{"description": "a 4-building neighborhood with rooftop PV, one shared battery, and two EVs"}'
```

## Per-step results

| Step | Verdict | What I actually saw |
|---|---|---|
| 1 Generate | **FAIL (D1)** | Page renders and stays responsive; typing works; `POST /api/scenarios/generate` → 200; the preview **did** render transiently (provenance chips + named rejected fields `pv.count`, `battery.shared_not_supported`), then the page **full-reloaded** ([vite] reconnect 16:44:52) and the preview + typed text were lost. Reproduced twice; second attempt reloaded within 3 polls. |
| 2 Confirm | **FAIL (blocked by D1)** | The confirm step could not be reached through the UI: the preview is destroyed at the moment it renders. The scenario WAS auto-registered server-side (`scenario_base` in Run Center + a working detail page). No 500/422 path exercisable (confirm UI unreachable). Direct API evidence: `plan_source=rule_based_fallback`, `rejected_fields=[pv.count, battery.shared_not_supported]`, 4 buildings, 2 EVs (buildings 1–2). |
| 3 Validate + run | **PASS with findings (D2, D3)** | Detail page: "Validated — ready to run", 4 buildings · **60 min steps** · seed 42; Run simulation → completed. BUT the backend reports `current_step 24/24 completed` while the run's recorded trajectory has **10 steps** (result.json energy over 10 steps; manifest `max_steps: None`) — the 24-step request was not honored end-to-end. Cancel-mid-run **not verifiable**: the Run simulation control disappears once a run exists (fresh reload too) — no re-run affordance, so there was no second run to cancel. |
| 4 Canvas | **FAIL (D4, D5)** | Schematic banner visible ✓, 4 buildings render ✓, grid flow line ✓, loading state explicit ✓. BUT the playback toolbar is inert and greyed: Play does not start, 6× "Step forward" left the step at `0 / 23:00`, the slider does not move; the Map/Table toggle is **pointer-covered by the canvas layer** ("Target is covered by div") and a keyboard Enter toggle did not register; a React `setState-during-render` console error fires on interaction. The timeline claims 24 steps while the recorded trajectory holds 10. Screenshot: `/home/user/OpenBot/Shared/qa_mvp_walkthrough_2026-12-04/step4_canvas_stuck_step0.png`. |
| 5 Strategy comparison | **PASS with findings (D6)** | The page auto-started the other three strategies (MPC running → completed; RL arms pending → completed) and shows **honest per-arm fallback labels**: `mpc 24/24 fallback_to_rule_based`, `single_agent_rl 24/24`, `multi_agent_rl 1/24`, each with "Effective controller: rule_based (via fallback)"; rule_based shows 0/24 (no fallback). All four arms' economics are **identical** ($218.279, 399.713 kg CO₂, 727.597 kWh, 0 export) — consistent with the project's documented byte-identity property on minimal configs (grid exchange nets out), but the doc's expectation "cost/import/carbon/peak differ across strategies" is **not met** in this environment (it cannot differ when every arm effectively runs rule_based). Provenance gaps: CityLearn version / provider·model / weather·dataset / grid model / app version·commit all "—" although the 383 manifest records them. Compliance badge on the pending/no-record arms showed "✗ failed / Limit breached" before completion — misleading display state. |
| 6 Diagnosis | **PASS** | "Run diagnosis: No constraint violations were recorded in this run." — explicit reading, not an empty panel. |
| 7 Report | **PASS with findings (D8)** | Report page renders run id, scenario, controller, config_hash, seed 42; config section complete (Timestep 60 min (effective: 60 min), 4 buildings with devices, community import/export limit None named, Energy sharing False, Grid network N/A); Download/Download JSON/Download Markdown all enabled; download endpoint verified `200, 1653 bytes, text/markdown`, content correct. Findings: header "Effective timestep —" empty while the body carries 60 min; the report's Energy Metrics use the 168-step internal accounting (PV gen 38.69, import 727.60, cost $218.28) vs the run artifacts' 10-step accounting (14.62 / 95.74 / 28.69) — see (c). |
| 8 Keyboard + table | **PASS with findings (D5, D7)** | Tab order on canvas: Map → building_1..4 → **an unlabeled focusable DIV** (a11y defect) → Map view → Table view → timestep slider → Reset. Playback controls reachable. Table view could not be activated (pointer-covered; keyboard toggle did not register) — the "same numbers in table view" check is therefore **not verified**. Violations readable as text: no violations in this run; no explicit violations empty-state text observed on the canvas. |

## The three silent-fake checks

**(a) PV self-consumption.** Screen shows **100.00%**; the run's `result.json` has `pv_self_consumption_kwh=14.0233` / `pv_generation_kwh=14.6248` = **95.9%**. The displayed 100% is only derivable as `1 − curtailment/generation` (curtailment recorded 0.0). This is **not** the empty-data 100% (PV generation is nonzero and recorded), but the displayed figure does not match the conventional `self_consumed/generated` formula — a definition/traceability discrepancy to flag.

**(b) Fallback labels.** Present and precise: MPC `24/24 fallback_to_rule_based`, Single-agent RL `24/24`, Multi-agent RL `1/24`, each card with "Effective controller: rule_based (via fallback)"; the rule_based arm shows `0/24` (no fallback). **No silent substitution observed.**

**(c) Untraceable numbers.** The scenario-detail summary "Total cost: $218.2791859924793 / Grid import: 727.5972866415977 kWh / carbon 398.71323485127914 kg" appear in **no artifact of the run** (grep over result.json / kpis.json / market_results.jsonl / trajectories: not found; result.json says 28.6928 / 95.743 / 47.87 over its 10 recorded steps). They appear to be computed over the 168-step internal simulation while the recorded trajectory holds 10 steps and the backend claims `current_step 24/24` — **three different step counts for one run**. The report page's Energy Metrics use the same 168-step accounting (PV generation 38.69 vs artifact 14.62).

**plan_source observed: `rule_based_fallback`** (verified in the generate API response; no `AGENT_BACKEND` configured).

## Defect list

| ID | Step | Severity | Defect | Evidence |
|---|---|---|---|---|
| D1 | 1 | HIGH | Generate preview destroyed by a Vite full-page reload triggered by backend artifact writes into the watched repo root (`experiments/results/…` created 16:42:25; browser reload 16:44:52). Reproduced twice. | backend log POST 200; `/tmp/opencode/qa_frontend.log` reconnect; post-reload DOM empty |
| D2 | 3 | HIGH | Requested 24 steps → backend `current_step 24/24 completed`, recorded trajectory **10 steps** (result.json energy over 10 steps; manifest `max_steps: None`). Step accounting inconsistent. | run `scenario_base_42_20261204_165840/trajectories.jsonl` (10 lines), result.json |
| D3 | 3 | MED | No re-run affordance: the Run simulation control disappears once a run exists; cancel-mid-run unverifiable. | detail page after completion (fresh reload), no Run button |
| D4 | 4 | HIGH | Canvas timeline inert: Play/Step forward/slider do not move (stuck `0 / 23:00`, controls greyed); likely no trajectory data attached to the player; React setState-during-render console error on interaction. | 6× Step forward + Play test; screenshot below |
| D5 | 4/8 | MED | Map/Table toggle pointer-covered by the canvas layer; keyboard toggle not registering → table-view "same numbers" check unverified. | "Target is covered by div" click error; keyboard attempt |
| D6 | 5/7 | MED | Provenance chips incomplete: CityLearn version / provider·model / weather·dataset / grid model / app version·commit all "—" although the 383 manifest records them. | comparison + report provenance blocks |
| D7 | 4 | LOW | Unlabeled focusable DIV in the canvas tab order. | keyboard focus path (4th stop = "DIV") |
| D8 | 3/7 | MED | PV self-consumption displayed 100% vs artifacts' 95.9% (curtailment-based vs conventional formula) — see (a). | result.json energy vs detail/report |

## Verdict

**Not ready for human acceptance as-is.** D1 blocks the documented UI flow at the first step in dev mode; D2/D8 are exactly the traceability class this walkthrough exists to catch. Steps 5/6/7 demonstrate honest fallback labeling and an explicit no-violations reading.

## Screenshots

- `/home/user/OpenBot/Shared/qa_mvp_walkthrough_2026-12-04/step4_canvas_stuck_step0.png` (canvas stuck at step 0)
- `/home/user/OpenBot/Shared/qa_mvp_walkthrough_2026-12-04/step5_comparison_complete.png` (four arms completed, identical economics, fallback labels)
