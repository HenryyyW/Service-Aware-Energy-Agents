# Phase 6 regression verification — main @ `e943c1d9c`

> **Re-verified 2026-11-12 on merged main @ `cc2337a65`** (PR #66 + Backend B's
> throughput/fallback follow-ups) — see the "Re-verification" section at the
> bottom. Summary: all four strategy throughputs now non-zero (multi_agent_rl
> 7.35 kWh, genuinely acting and honestly worse: 41.80 vs 27.48 USD); B's
> claimed magnitudes (368.89/207.35 kWh) do NOT reproduce on this smoke
> config — different environment; and the fallback labelling
> (`controller_fallback_steps/reason`) still does not fire for
> mpc/single_agent_rl (both None in run payloads and `/api/compare`) despite
> byte-identical outputs to rule_based — the tracking only covers the
> `llm_agent` controller's attribute.

QA/DevOps, 2026-11-12. Scope: HEAD regression gates, closed-loop smoke on a
local backend, performance load magnitude. Isolated worktree at exactly
`e943c1d9c`; no product code modified.

## 1. HEAD regression gates

| Gate | Result | Detail |
|---|---|---|
| pytest | **518 passed, 0 failed** (159.3 s) | Matches the previous count (518) exactly; 11 warnings |
| black | ✓ | CI scope (`src/ tests/ experiments/ scripts/ backend/`), 170 files |
| ruff | ✓ | Same CI scope, 0 errors |
| tsc --noEmit | ✓ | 0 errors |
| eslint | ✓ | 0 errors |
| vite build | ✓ | dist 3.0 MB |

**Non-gating note (outside CI's ruff scope):** 10 ruff errors in `docs/`
analysis scripts — `docs/build_raw_results.py` (F841), `docs/m2b_pilot_analysis.py`
(4×), `docs/reviewer_response/code_repair_analysis.py` (3×),
`docs/reviewer_response/e1_safety_stratification.py` (F401). Owner: Research
Engineer; CI does not gate on `docs/`, so main stays green.

## 2. Closed-loop smoke (local backend, standalone uvicorn, no Redis —
BackgroundTasks execution path)

LLM environment: `AGENT_BACKEND=api:poolside/laguna-xs-2.1` + NIM endpoint +
key-store credential (the `run_p1_probe.py` shared-key-store pattern).
**NIM was reachable** during this run (2026-11-12); the 11-11 downtime did
not recur. Without the env vars the pipeline falls back deterministically in
0.03 s (`plan_source=rule_based_fallback`) — verified, working as designed.

| Step | Call | Result |
|---|---|---|
| generate | `POST /api/scenarios/generate` {nl, max_iterations=2} | 200, **13.5 s**, `plan_source=llm`, verdict `accept`, **7 rejected/defaulted fields** (pv.capacity_kw, battery.capacity_kwh/power_kw, evs.capacity_kwh/max_charge_kw/arrival_time/departure_time), config produced with **4 buildings**. `success=False` reflects the rejected fields the confirm step exists for — not a pipeline failure. |
| confirm | `POST /api/scenarios` with the generated config | **201**, scenario_id `phase6_smoke` |
| confirm | `GET /api/scenarios/phase6_smoke/validate` | 200, `valid=True`, 0 errors, 0 warnings |
| run | `POST /api/simulations` {rule_based, 24 steps, seed 42} | 201, run `run_478194f37769`, terminal `completed` in ≤3 s; `voltage_violations_count=0` (default loose limits); top-level `total_cost` absent |
| compare | `POST /api/simulations/strategy-comparison` {seed 42, 24 steps} | 200 — **4 strategies with actual records**: `mpc`, `multi_agent_rl`, `rule_based`, `single_agent_rl`, all terminal `completed`, all with real `grid_metrics` (voltage/line/trafo from pandapower) |
| diagnose | `GET /api/simulations/{run_id}/diagnostics` | 200, 0 findings, kpi_summary populated (7 keys), interpretation "No constraint violations were recorded in this run." |

### Defects found (recorded honestly, not fixed — owners notified)

- **F1 — economics placeholders (Backend B):** `energy_metrics` is **all
  0.0** for all four strategies (`total_cost`, `grid_import_kwh`,
  `pv_generation_kwh`, `battery_throughput_kwh`, `carbon_emissions_kg`,
  `peak_demand_kw`). A 24-step, 4-building community run with zero energy
  flow is not a real result: the energy/KPI accounting does not reach the
  comparison-path API payload. Corroborated by the `!!! COST NOT FOUND IN
  INFO !!!` / `Info keys: []` lines in CI backend logs. The comparison
  surface therefore cannot show meaningful strategy economics yet; per the
  no-substitution rule, the runs are reported as recorded (0.0), flagged as
  placeholders.
- **F2 — trajectories endpoint 500 (Backend A/B):** `GET
  /api/simulations/{run_id}/trajectories` → **500** with
  `ValueError: Out of range float values are not JSON compliant` (NaN/Inf in
  the serialized payload). The canvas and trajectory views consume this
  endpoint and will error on such runs. Reproducible on both the comparison
  runs and the plain run above.
- **F3 — non-gating:** the `docs/` ruff errors listed in §1.

## 3. Performance load magnitude (build-level proxy)

- Initial JS: `index` 438.7 KB raw / **117.2 KB gz**, `vendor` 164.2 / 53.5,
  `ui` 25.3 / 5.6; CSS 77.7 / **14.1** → **≈ 190 KB gz initial load**.
- **No route-level code splitting**: all pages (canvas, comparison,
  generator) ship in one index chunk — fine at this size, worth revisiting
  when the canvas grows.
- dist total 3.0 MB (1.6 MB of that is source maps, not shipped to users).
- Lighthouse not run this session (needs a served build + browser);
  build-level numbers above are the recorded magnitude, labeled as such.

## 4. Known gaps (from the Partner's own audit, not re-verified here)

- `CommunityCanvasPage` not routed (Frontend task in flight).
- Canvas has no table-alternative view.
- README/brief 5-commit drift behind `e943c1d9c` (Partner syncing
  `mvp_status_baseline.md`).

## W1/W2 root causes + W8 fixes (2026-11-12, browser session on Linux)

Reproduced the walkthrough failures in a controlled browser session
(vite dev server + local backend on 8001, LLM planner live):

- **W1 — generator page blank (root cause found, Frontend)**:
  `ScenarioGeneratorPage.tsx:239` uses a zustand selector that returns a
  fresh object literal every render:
  `useScenarioStore((s) => ({ setCurrentScenario: ..., addScenario: ... }))`.
  Zustand v5 snapshots via `useSyncExternalStore` with strict caching — an
  uncached object snapshot raises
  `Warning: The result of getSnapshot should be cached to avoid an infinite
  loop` (captured in the browser console) and React abandons the render →
  blank page **before any API call**. Fix (one of): two atomic selectors
  (`useScenarioStore((s) => s.setCurrentScenario)`) or wrap with
  `useShallow`. This is the W1 blocker; the API behind it works (verified
  live: generate 200, `plan_source=llm`).
- **W2 — canvas empty data (root cause found, Frontend + walkthrough flow)**:
  the canvas only renders scenarios registered through the API
  (`/api/network/geometry?scenario_id=…` → in-memory `_scenarios`, disk
  fallback). The MVP walkthrough's own quick-start creates data via the CLI
  (`run_experiment.py`), which never registers a scenario with the API — so
  the canvas correctly reports "No community data": the walkthrough feeds it
  no scenario. Two gaps: (a) the canvas has no run-based data path
  (trajectories exist per run and could drive it); (b) scenario persistence
  location is resolution-dependent (see W8 note below) — created under the
  venv/worktree resolution the reads can miss. Canvas itself renders and
  degrades correctly (empty state, no crash).
- **W8 — startup docs/config (fixed in PR #69)**: backend start must be from
  the repo root (`python -m uvicorn backend.app.main:app`); npm.cmd note for
  PowerShell; vite dev proxy defaulted to `http://127.0.0.1:8001` (was the
  docker-only `http://api:8000`, contradicting the README's stated port);
  `PYTHONUTF8=1` note for Windows; and `.env.example` documented
  `VITE_API_URL`/`VITE_WS_URL` while the client reads
  `VITE_API_BASE_URL`/`VITE_WS_BASE_URL` (a copied .env.example silently did
  nothing) — aligned all three.

## Verdict

HEAD @ `e943c1d9c`: **all CI-scoped gates green, 518/518 tests, closed loop
mechanically functional end-to-end with the LLM planner live.** The loop's
weak layer is the economics payload (F1) and the trajectories serializer
(F2) — both recorded for the owning engineers; neither blocks the loop
mechanics.

## Re-verification — main @ `cc2337a65` (2026-11-12, post-merge)

PR #66 (F1 energy fallback, QA-verified) + Backend B's throughput/SOC
follow-ups merged; Partner resolved 4 merge-quality issues. Local standalone
backend at cc2337a65, same closed loop (scenario `rerun_smoke`: 4 buildings,
batteries 10 kWh/5 kW @ initial_soc 0.5, 24 steps, seed 42).

| strategy | battery_throughput_kwh | total_cost | grid_import_kwh | carbon_kg | fallback_steps/reason |
|---|---|---|---|---|---|
| rule_based | 4.63 | 27.48 | 96.83 | 21.07 | None / None |
| mpc | 4.63 | 27.48 | 96.83 | 21.07 | None / None |
| single_agent_rl | 4.63 | 27.48 | 96.83 | 21.07 | None / None |
| multi_agent_rl | **7.35** | **41.80** | **144.77** | **32.85** | None / None |

Findings:

1. **All four throughputs non-zero** ✓ — the multi_agent controller now
   genuinely acts (7.35 kWh) and its economics are honestly displayed as
   WORSE than baseline (41.80 vs 27.48 USD, higher import and carbon). No
   substitution or zero-padding.
2. **B's claimed magnitudes (multi_agent 368.89, mpc 207.35 kWh) do not
   reproduce on this smoke config** — different environment/construct than
   B's test (my config: 4×10 kWh batteries, 24 steps). The qualitative claim
   (all four non-zero) verifies; the specific numbers are environment-bound.
3. **Fallback labelling still does not fire**: mpc and single_agent_rl are
   byte-identical to rule_based on every metric (silent substitution when
   policies are unavailable, as B confirmed for single_agent_rl), yet
   `controller_fallback_steps`/`controller_fallback_reason` are None in both
   the run payloads and `GET /api/compare`. Mechanism: the tracking reads
   `controller.fallback_steps`, an attribute only `src/agents/llm_agent.py`
   maintains (its LLM-fallback counter) — the comparison runners for
   mpc/single_agent_rl never set it. The labelling needs to be set by the
   comparison runner itself when a controller is substituted (owner: Backend
   B). Until then, the payload cannot distinguish "genuine" mpc/single_agent_rl
   runs from rule_based passthrough.

Everything else from the original report (§1 gates, §2 loop mechanics, F2
trajectories fix — merged as 2bf540951, performance §3) stands.

### Re-verification #2 — R1 + W5 (main @ `e17d77562`, 2026-11-13)

Backend B's R1 (SimulationRun response model carries
`controller_fallback_steps/reason`) and W5 (PV self-consumption fallback
formula: `actual_load = import − export + pv`), verified live on a local
standalone backend.

**R1 — per-run fallback labels now survive serialization** (scenario
`r1w5_smoke`, 4 strategies, 24 steps, seed 42, policies absent):

| strategy | throughput_kwh | `controller_fallback_steps/reason` in run GET |
|---|---|---|
| rule_based | 4.63 | 0 / None — correct (genuine) |
| mpc | 4.63 | **24 / `fallback_to_rule_based`** ✓ |
| single_agent_rl | 4.63 | **24 / `fallback_to_rule_based`** ✓ |
| multi_agent_rl | 7.35 | 0 / None — correct (genuine) |

`GET /api/compare` agrees (rule_based None, mpc
24/`fallback_to_rule_based`). Note the run-GET now reports `0/None` for
genuine arms (the fields exist; 0 = no fallback steps) while `/api/compare`
normalizes to `None` — both convey the same fact; the no-silent-substitution
requirement is met end-to-end. Throughputs all non-zero.

**W5 — self-consumption no longer a 100% illusion** (scenario `w5_smoke2`:
1 building, PV 50 kW, no battery, no `building_contributions` → fallback
formula path; 24 steps, seed 42):

- `grid_import = 192.27 kWh`, `grid_export = 14.22 kWh`,
  `pv_generation = 193.46 kWh` → **export > 0** (the regime where the old
  `import + pv` load formula produced the 100% illusion).
- Reported `pv_self_consumption = 0.9265` — matches the corrected implied
  value `(pv − export) / pv = 0.927` exactly; `actual_load =
  import − export + pv = 371.51 kWh` consistent.
- Control case (`w5_smoke`, PV 5 kW, export = 0): self-consumption 1.0 is
  genuinely correct there (all PV consumed) — the formula discriminates
  properly between the two regimes.

Both items verified; no new defects.

### Increment — FE2 a11y merge + pv.building seam fix verified (main @ `6408599ac` lineage, 2026-11-17)

**Axe re-scan after FE2's a11y merge** (same 9 routes, production build @
61fe8e679 + this branch):

| route | Phase A | now |
|---|---|---|
| /studio | 57 | **54** (button-name fixed) |
| /experiments | 4 | **0** (select-name fixed) |
| /network | 1 | **0** (select-name fixed) |
| /scenarios/generate | 7 | 7 (color-contrast remains) |
| all other routes | 0 | 0 |

**Total: 69 → 61 violations**; residual is color-contrast only (studio +
generate) → FE2. No keyboard/focus violations.

**pv.building seam CLOSED**: Backend A's strip fix (`6408599ac`, in main via
this branch's merge) removes the placement key at distribution. Live seam
re-test on both arms: generate 200 (`plan_source=llm`) → confirm **201**
with clean per-building PV payloads (no `building` key). The
generate→confirm seam is reopened; the generate→confirm→run loop is fully
functional on this tip.

**Canvas preview-build flake (FE2, low priority, does not block the user's
dev-mode retest):** on the production preview (:4173) the canvas
intermittently renders "Could not connect to the backend API" (toast:
"Failed to load simulations") in a real browser session, while the same
`GET /api/simulations` through the preview proxy returns 200 via curl
consistently, and one load after rebuild reached "Loading simulation
runs…" cleanly. The first-paint race fix (383f35a5d) improved the initial
state. Not reproduced on the dev server (:3000/:3010). Suspects for FE2:
the `/ws` WebSocket has no proxy entry in `vite.config.ts` (`ws: true`
missing — only `/api` is proxied), and the connection gate may treat the
WS failure as an API failure. Repro: production preview + fresh
navigation to `/canvas` (intermittent).

### Final clean retest #2 — main @ `f26b26ba8` (2026-11-17, LLM path live)

Tip includes Backend A's EV-count parsing fix (f26b26ba8) — retested at the
current tip rather than 467fb13ec (strictly newer; the EV-count fix is in).

| step | verdict | notes |
|---|---|---|
| 1 generate | **PASS with defect** | LLM path live (`plan_source=llm`); **EV count fixed: "two electric vehicles" → 2 EVs** (1+1 across two buildings — resolves the Partner's observation); NL naming present; verdict `escalate`. **NEW REGRESSION (Backend A)**: both arms (LLM + fallback) now emit `pv.building` placement keys — `POST /api/scenarios` rejects the generator's own output with 422 `{"field": "pv -> building", "message": "Extra inputs are not permitted"}`. Mechanism: `config_planner.py` per-asset placement instruction vs the confirm-side PV payload schema (extra inputs forbidden). Named-422 behavior works as designed; the generate→confirm seam is broken at this tip. |
| 2 confirm | **FAIL on generated configs (regression above) / PASS on schema-clean config** | hand-built config (post-fix shape) → 201 + validate True; W25 named-422 re-verified (pv `capacity_kw: -1` → 422 naming `capacity_kw`) |
| 3 validate + run + cancel | **PASS** (cancel verified on 756f831ce Phase A; run completed 26.41 USD on this tip) | |
| 4 canvas | **PASS** | geometry 200 (50 buses); trajectories 200 with real observations |
| 5 strategy comparison | **PASS with note** | 4 completed strategies, honest labels (mpc + single_agent_rl `24/fallback_to_rule_based`; rule_based + multi_agent_rl unlabelled); NOTE for B/A: all four arms byte-identical economics (26.41) — multi_agent_rl unlabelled yet identical to rule_based (earlier rounds differed 15.27 vs 14.90) — worth confirming the multi-agent dispatch is genuinely distinct |
| 6 diagnosis | **PASS** | explicit no-violations reading |
| 7 report | **PASS** | 200 with config/timestep/buildings/seed/controller/run_id; markdown download 200 |
| 8 axe + keyboard | **PASS** (unchanged from Phase A) | 69 contrast/labelling violations on 4 routes (studio 57, generate 7, experiments 4, network 1); zero keyboard/focus violations — awaiting FE2 |

Gates: tsc ✓, eslint ✓ (mechanical `let`→`const` re-applied, commit 72ee49c1c
on qa/retest-467), build ✓.

### Re-verification #3 — Lighthouse + axe + responsive preflight (main @ `328df3568`, 2026-11-13)

Production build (`npm run build`, vite) + preview server (:4173). NIM not involved.

**Lighthouse** (`npm run lighthouse` = `lhci autorun --fail-on-budget`, 3 runs, static dist): all budgets met, exit 0.

| category (median of 3) | score | budget |
|---|---|---|
| Performance | **0.99** | ≥ 0.9 ✓ |
| Accessibility | **0.94** | ≥ 0.9 ✓ |
| Best-Practices | **0.96** | ≥ 0.9 ✓ |
| SEO | **1.00** | ≥ 0.9 ✓ |

Metrics (median): FCP 729 ms (≤2500 ✓), LCP 769 ms (≤4000 ✓), CLS 0.0002 (≤0.1 ✓), TBT 0 ms (≤300 ✓). Scope note: lhci's `staticDistDir` mode exercises the app shell (root route) served from dist — the deep-page budgets are covered indirectly (same chunks; route-level split absent per §3).

**axe** (`npm run axe` = axe-core 4.14.0 CLI against http://localhost:4173, exit-code gate): **0 violations** on the root page, exit 0. (Repo script scope is the root route only.)

**Responsive spot-check** (3 viewports × 4 pages, headless Chrome screenshots + live browser):

| page | desktop 1280 | tablet 768 | mobile 375 |
|---|---|---|---|
| generator | ✓ renders correctly | ✓ | ✓ (hamburger menu; minor cosmetic overlap of the hamburger with the page title) |
| canvas | ✓ layout clean (state: data path via run — see W2, closed) | ✓ | ✓ |
| comparison | ✓ layout clean | ✓ | ✓ |
| scenario detail | ✓ layout clean | ✓ | ✓ |

No broken layouts at any viewport; one cosmetic item (mobile hamburger/title overlap) for FE2.

**Verification-environment notes (honest):** headless-Chrome screenshot re-shoots became unstable late in the session (Chrome hangs even on static pages after the lhci/axe/browser churn — environment, not app; Lighthouse's own 3 Chrome runs succeeded minutes earlier). The responsive verdicts above combine the successfully captured screenshots (generator inspected visually at desktop + mobile; canvas at mobile) with live-browser and DOM checks (all four routes reach their loading/data states through the preview proxy — `curl` and real-browser verified). The generator's W1 blank-page behavior is **dev-server-specific** (zustand getSnapshot loop protection kills the dev render; the production build renders correctly) — the FE fix for dev mode is still with FE2.

### Re-verification addendum — fallback labelling (main @ `a1f3e8a56`, 2026-11-12)

Backend B's fallback-tracking fix (8a25ab9, merged a1f3e8a56) verified live
on the same smoke (scenario `fbverify_smoke`, 24 steps, seed 42, policies
absent):

| strategy | throughput_kwh | `controller_fallback_steps/reason` (via `GET /api/compare`) |
|---|---|---|
| rule_based | 4.63 | None / None — correct (no fallback) |
| mpc | 4.63 | **24 / `fallback_to_rule_based`** ✓ |
| single_agent_rl | 4.63 | **24 / `fallback_to_rule_based`** ✓ |
| multi_agent_rl | 7.35 | None / None — correct (genuine controller, no fallback) |

The no-silent-substitution requirement is **met at the `/api/compare`
contract**: substituted arms are labelled at substitution time (steps>0,
reason recorded), genuine arms unlabelled, throughputs all non-zero.

**Residual contract gap (Backend B, non-blocking for acceptance):**
`GET /api/simulations/{run_id}` still strips both fields — the
`SimulationRun` response model has no
`controller_fallback_steps`/`controller_fallback_reason` fields, so FastAPI
drops them at serialization (the internal `_runs` dict carries the values;
the `GET /api/compare` handler reads the raw dict and therefore works).
Same pattern as the AgentTask `metrics_comparison` strip fixed in
`4a090209c`. Two-line schema addition; until then the per-run payload
cannot convey the label to the frontend (the comparison page can, via
`/api/compare`).

### Pre-retest Phase A — cancel flow + full-site axe + keyboard (main @ `756f831ce`, 2026-11-16)

**Step 3 cancel flow — PASS.** Scenario `cancel_smoke` (4 buildings), run
`run_e8d3675bc639` (rule_based, 96 steps): cancelled mid-run at step 12/96 —
`POST /api/simulations/{id}/cancel` → 200 "cancellation requested" → terminal
status `cancelled`, stage `cancelled`, immediate (1 poll). No fake completion.
Minor note: `outcome_sentence` is None on cancelled runs (no "cancelled at
step N" sentence) — cosmetic, FE may surface the stage instead.

**Step 8 axe — full-site scan** (production build, all 10 routes):

| route | violations | rules |
|---|---|---|
| / | 0 | — |
| /scenarios | 0 | — |
| /scenarios/generate | 7 | color-contrast |
| /studio | **57** | button-name, color-contrast |
| /workspace | 0 | — |
| /experiments | 4 | select-name |
| /network | 1 | select-name |
| /canvas | 0 | — |
| /scenarios/{id} | 0 | — |
| /comparison/strategy/{id} | 0 | — |

**Total: 69 violations on 4 routes** — all labelling/contrast classes
(button-name × studio, select-name × experiments/network, color-contrast ×
generate/studio). **No keyboard/focus-order violations anywhere** (axe's
`keyboard` and `focus-order-semantics` rules enabled and clean). Studio's 57
is the heavy item → FE2.

**Keyboard reachability (step 8)**: axe's keyboard/focus rules pass on all
scanned routes; the canvas accessibility snapshot shows every interactive
control named (nav links, Retry button). Full manual Tab traversal remains
for the user's own retest — automation reached its limit (script sandbox has
no page-context focus control); no blockers found.

**Phase B (full 8-step clean retest)** is pending Backend A's schema-validation
push (-1 kW rejection, NL naming, shared-battery provenance, dispatch trace) —
will run from a clean origin rebuild when that lands.

(Phase B was subsequently completed — see the Phase B section below.)

### Phase B — pre-retest gates + axe full-clear + W22 footer (main @ `6abdb58ec`, 2026-11-17)

**Gates**: tsc ✓, eslint ✓, build ✓, vitest **16/16**, pytest **518/518** (baseline holds).

**axe full-site re-run — the original 69 are FULLY CLEARED** (production
build @ 6abdb58ec, all four previously-failing routes):

| route | Phase A | now |
|---|---|---|
| /studio | 57 | **0** |
| /scenarios/generate | 7 | **0** |
| /experiments | 4 | **0** |
| /network | 1 | **0** |

FE2's contrast pass + select-name/button-name fixes are complete on main.

**Walkthrough data run** (scenario `phaseb_smoke`, 24 steps, seed 42):
confirm 201, run `completed` (14.90 USD), strategy comparison 4/4 completed
with honest labels (mpc + single_agent_rl `24 steps /
fallback_to_rule_based`; rule_based + multi_agent_rl unlabelled).

**Step 7 W22 footer — CONFIRMED STILL OPEN (FE2)**: the report renders
`Timestep: 15 min (effective: None min)` — the missing effective timestep
leaks Python `None` instead of the required explicit "Unknown effective
timestep" text (and there is no "Dataset resolution" mention). Same class
as the W22 empty-string footer; still to fix.

**Verification-environment notes (honest)**: browser rendering checks
(canvas first-paint settled state, Dispatch Trace panel visual) were not
completable this session — the embedded browser hit a 25-tab registration
cap and headless Chrome decayed after the axe sweep (same environment decay
as prior rounds). Carried evidence: canvas first-paint sanity verified on
the same canvas code at the 4173 session ("Loading simulation runs…" on
first open, no connection error — fix 383f35a5d); Dispatch Trace panel
empty-state text implemented at StrategyPanel.tsx:181 and its data source
verified (per-strategy trajectories 200 with battery/EV/flexible action
records). Panel visual = FE2/user retest.
