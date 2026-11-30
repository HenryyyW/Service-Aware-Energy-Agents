# Benchmark matrix and statistical protocol

> **Current state (2026-11-30).** This document began as the Phase 1 protocol
> and its statistical protocol (sections 2 and 4) still applies. The paper's
> **legs of record** are now the CityLearn **v3.8.1** re-run; the Phase 1
> numbers further down are historical and superseded.

## 0. Legs of record (CityLearn v3.8.1, commit `f1434b2c`)

Pinned version: **`citylearn==3.8.1` is the default profile** (exact pin in
`pyproject.toml:15`, locked in `uv.lock:775`, and the default CI job "Python
tests (citylearn 3.8.1)"); **`citylearn==3.0.2` is retained as the gated
legacy-profile CI job** ("Python tests (citylearn 3.0.2 legacy profile)") so
the paper's v3.0.2 history stays reproducible. A paired 62-cell audit found a
maximum relative cost
difference of 1.58e-5% between the two versions, so the deterministic results
are version-stable within that bound.

| Leg | Composition | Runs |
|---|---|---|
| Deterministic matrix | 5 scenarios x 5 controllers (`rule_based`, `multi_agent`, `centralized`, `mpc`, `rl`) x 10 seeds (42, 123, 456, 789, 999, 1234, 2024, 3456, 5555, 8888) x 3 regimes (`pool_tou`, `lmp`, `p2p`) | 750 |
| Scenario-D fix re-run | scenario D x 5 controllers x 10 seeds x 3 regimes | 150 |
| Fallback-mode ablation | `llm_agent` vs `llm_agent_verified`, 5 scenarios x 2 arms x 5 seeds (42, 123, 456, 789, 999) | 50 |
| Paired real-LLM screen (m2a_paired) | 100 base LLM-arm cells + 30 repeat cells + 50 `multi_agent` 24-step reference cells (179 clean, 1 quarantined) | 180 |
| Hostile-proposer study (m2b) | 2 epochs (detection, recovery) x 5 scenarios x 2 arms x 3 seeds (42, 123, 456), 24 steps | 60 |

- Configs: base `configs/scenario_*.yaml` + `--regime {pool_tou,lmp,p2p}`
  (the `configs/m1/<regime>/` files are the older M1 price-formation layer and
  are **not** the legs of record).
- RL policies are retrained per scenario and encoder:
  `Shared/paper_artifacts_381/rl_policies_381/scenario_<s>.json` (base) and
  `lmp_scenario_<s>.json` (LMP encoder); visited states A/D/E 117, B 65, C 120.
  Runtime fallback disclosure: base-encoder policies hit 0--1 unseen steps per
  168-step episode (6 of 50 runs hit exactly one); the LMP-encoder policies hit
  83--85 unseen steps (49--51%) in all 50 LMP-leg runs.
- LLM arms: `llm_agent` / `llm_agent_verified` are implemented in
  `src/controllers/llm_agent.py` (hosted-API proposer with per-step
  verification and a bounded repair loop) and were screened in the m2a_paired
  and m2b studies above. The NIM free tier rate-limits the upstream provider
  (HTTP 429), so LLM screens must run serially and paced
  (`Shared/saea-381-fullepisode-storage/screen/run_screen_serial.py`); a cell
  with any backend error is quarantined and excluded.
- Artifacts: `Shared/paper_artifacts_381/` (matrix per regime, d_rerun
  subsets, ablation, m2a, m2b, rl_policies_381) with the regenerated analysis
  under `.../analysis/`; the retired v3.0.2 record is `Shared/paper_artifacts/`.
- Orchestration: `scripts/run_benchmark_supervisor.py` (protected mode; plan,
  phase, reviewed-HEAD and approval records; retries = 0).

## Phase 1 (historical record — superseded)

The sections below are the original Phase 1 protocol and pilot measurements.
They remain as the provenance of the statistical protocol; every number in them
is superseded by the v3.8.1 legs of record above.

## 1. Controllers under test

| Label | Implementation | Control interface | Notes |
|---|---|---|---|
| `rule_based` | `src/controllers/__init__.py::RuleBasedController` | requested kW per asset | Thresholds on excess PV, deficit, EV SOC and time of day |
| `centralized` | `src/controllers/centralized.py` | requested kW per asset | Heuristic joint dispatch; **not** an optimizer |
| `multi_agent` | `src/controllers/multi_agent.py` + `src/coordination/` | requested kW per asset | Planner/coder/executor/verifier/reporter scaffold with deterministic fallbacks |
| `mpc` | `src/controllers/mpc.py` | requested kW per asset | Deterministic receding-horizon LP (SciPy/HiGHS), 24 h horizon, causal diurnal forecasts |
| `rl` | `src/controllers/rl.py` + `experiments/train_rl.py` | requested kW per asset | Single centralized tabular Q-learning agent, 15 joint battery/EV levels (5 x 3), greedy evaluation from a saved policy (policy state counts under the v3.8.1 retraining: A/D/E 117, B 65, C 120; the Phase 1 scenario-A policy visited 153 states) |

The verified-vs-unverified agent baselines (`llm_agent`,
`llm_agent_verified`) are implemented in `src/controllers/llm_agent.py`
(hosted-API proposer, per-step verification, bounded repair loop) and are
screened in the m2a_paired and m2b studies listed in section 0.

## 2. Action interface contract

Controllers emit `Action(value_kw=<power in kW>, asset_id=<configured asset>)`
with ids `{building}_battery`, `{building}_ev_{i}`, `{building}_flex_{i}` (and
`{building}_electrical_storage` / `_electric_vehicle_storage` /
`_deferrable_appliance` for simulator-shaped ids). The CityLearn adapter owns
the translation to CityLearn's normalized device actions:

- battery: `value_kw / battery.nominal_power`
- EV charger: `value_kw / max_charging_power` (or `max_discharging_power` when negative)
- deferrable appliance: fraction of cycle energy, so any positive kW clamps to `1.0`

All values are clamped to `[-1, 1]` (deferrable to `[0, 1]`). Device ratings come
from the live simulator (`CityLearnAdapter.get_device_metadata()`), not the
scenario YAML.

Price observations are also aligned with the scenario tariff: the adapter
overrides `{building}_electricity_pricing` from the YAML time-of-use schedule
(the schedule the cost metrics bill) instead of leaving the CityLearn dataset's
own `pricing.csv` value in place. Before this override the two differed by about
2x on scenario A, so any price-aware controller optimised the wrong objective.

**Why this matters for the matrix:** before this change, the adapter looked up
actions by `asset_id` *and* `action_type` with `action_type=None`, so every
controller action was silently dropped, and the configured-asset ids
(`*_battery`, `*_ev_i`) never matched the simulator-shaped ids. Every archived
result produced before this fix is therefore a no-control simulation and is not
comparable with new results. The adapter now has regression tests for the
id/unit translation (`tests/test_baseline_controllers.py`).

## 3. Matrix

| Dimension | Values | Count |
|---|---|---|
| Scenarios | A baseline, B high EV penetration, C high PV + export cap, D energy sharing, E failures | 5 |
| Controllers | `rule_based`, `multi_agent`, `centralized`, `mpc`, `rl` | 5 |
| Regimes | (Phase 1 listed `pool_tou`, `p2p`; the legs of record add `lmp`) | 3 |
| Seeds | (Phase 1 used 5 seeds; the legs of record use 10 seeds) | 10 |
| **Total runs** | (superseded: the legs of record are 750 + 150 + 50 + 180 + 60, section 0) | — |

Seeds are shared across controllers within a scenario, so comparisons are
paired by seed. The pilot uses three seeds (42, 123, 456) for scenario A; the
brief's minimum is 3 runs per configuration and the full matrix uses 5
(the legs of record use 10: 42, 123, 456, 789, 999, 1234, 2024, 3456, 5555,
8888).

### Runtime budget

Measured on the development machine (Python 3.10, CityLearn 3.0.2, no GPU):
**~110 s per full one-week run** (~49 s CityLearn simulation plus pandapower
power flow and metric/plot generation). Plot generation and result I/O are a
material share of that, so a run is not dominated by the optimizers.

| Setup | Measured | Projection |
|---|---|---|
| Cold single run (first run, dataset bootstrap) | 109 s | — |
| Pilot: 1 scenario x 4 controllers x 3 seeds = 12 runs | **172 s wall clock at `--workers 3`**; per-run 32.7-50.1 s, mean 42.4 s | — |
| Full matrix: 125 runs | — | ~30 min at `--workers 3` (~2 h serial) |

MPC adds one small LP per step (169 steps, 24-step horizon, ~50 variables per
building); it did not materially change the measured per-run time. A 60-episode
RL training pass takes ~10 min and is a one-off per scenario, not part of the
matrix runtime.

Long-run orchestration (full matrix, retries, artifact collection) is handed to
QA/DevOps. The benchmark runner is resumable in the practical sense that run ids
are deterministic (`{scenario}_{controller}_{seed}`), so re-running only
attempts runs whose `result.json` is missing; failed runs are listed in
`failed_runs.json`.

## 4. Statistical protocol

- Per configuration: mean, sample standard deviation, min, max, n.
- 95% CI: Student-t half-width `t(0.975, n-1) * s / sqrt(n)`, not the 1.96
  normal approximation (the old harness used 1.96, which understates intervals
  at n = 3-5).
- Paired comparisons: `experiments/summarize_results.py` reports per-seed deltas
  against `rule_based` with the same t intervals. With 4 comparisons per
  scenario, apply Holm correction (or report the intervals as exploratory) before
  claiming significance.
- With n = 5, a paired difference is only distinguishable from zero if it is
  large relative to between-seed variation; the paper must report interval width,
  not only point estimates.
- Seeds change CityLearn's generated fallback data and therefore the simulated
  load/PV traces. They are not merely process-level randomness: repeated runs
  with different seeds produced different costs on scenario A (e.g. rule-based
  total cost 96.28 vs 100.37 USD for seeds 42 and 123 before the interface fix).
  Variance is small relative to controller effects, which makes 3-5 seeds workable
  but means CIs will be narrow and should not be over-interpreted.
- **Scenario E member-cost convention (failure injection):** a member whose
  cost data is interrupted by an injected failure gets per-member cost ``None``
  (JSON null) — service interrupted, cost undefined — never 0.0, which would
  score a failed member as free. Economic aggregates (gini, worst/best member)
  are computed over valid members only, and the interruption is reported
  explicitly via ``members_interrupted`` and ``member_cost_coverage`` in the
  service metrics. The Scenario E section must state this convention and
  report the interruption counts alongside every economic comparison.
  `experiments/run_benchmark.py` aggregates `member_cost_coverage` and the
  derived `members_interrupted_count` into `summary_statistics.json` /
  `summary.csv`, so both become T2/T3 columns with no post-processing.

## 5. Pilot: scenario A head-to-head

Pilot command: scenario A, controllers `rule_based`, `multi_agent`, `mpc`, `rl`, seeds 42/123/456, output `experiments/phase1_pilot`. 12/12 runs succeeded in 219.5 s at `--workers 3` (re-run after the determinism fixes; numbers below supersede any earlier pilot).

| Controller | Cost USD | Grid import kWh | Peak kW | PV self-consumption kWh | EV completion |
|---|---|---|---|---|---|
| `rule_based` | 104.29 +/- 1.90 | 1056.23 +/- 18.75 | 20.82 +/- 2.03 | 512.65 +/- 2.98 | 0.05 +/- 0.00 |
| `multi_agent` | 96.42 +/- 2.01 | 987.51 +/- 19.01 | 13.77 +/- 0.90 | 466.31 +/- 0.06 | 0.00 +/- 0.00 |
| `mpc` | 157.64 +/- 3.13 | 1609.70 +/- 26.26 | 50.82 +/- 2.60 | 507.05 +/- 7.43 | 1.00 +/- 0.00 |
| `rl` | 196.98 +/- 10.32 | 1879.22 +/- 69.51 | 52.93 +/- 15.44 | 315.93 +/- 28.32 | 0.86 +/- 0.00 |

Cells are mean +/- Student-t 95% confidence half-width over three seeds. Paired per-seed deltas are in `experiments/phase1_pilot/summary.md`.

### What the pilot shows

1. **Cost alone ranks the controllers backwards.** The two cheapest controllers
   (`multi_agent` 96 USD, `rule_based` 104 USD) meet 0% and 5% of EV departure
   requirements, while `mpc` meets 100% at 158 USD and `rl` meets 86% at 197 USD.
   The ~53 USD MPC premium buys the EV service level; any cost comparison that
   does not condition on the service constraint is not a valid controller
   comparison.
2. **The legacy controllers under-charge EVs because their bookkeeping uses the
    YAML EV parameters** (e.g. target SOC/capacity), while the simulator runs the
   dataset EV (60 kWh, required SOC 0.87). They therefore stop charging early and
   report low SOC at departure. This is a scenario-fidelity issue, not an EV
   charging strategy result.
3. **Peak demand needs reconciliation before publication.** `mpc` and `rl` charge
   EVs at charger maximum when they start, producing 51-53 kW community peaks;
   the heuristics spread charging over the day (14-21 kW). Scenario tariffs carry
   a 5 USD/kW demand charge, but the energy metrics do not bill it, so peak and
   cost currently measure different objectives. The MPC includes only a small
   0.1 USD/kW peak proxy.
4. **Seed variance is small relative to controller gaps** (most CIs are under 3%
   of the mean), so 3 seeds already separate these controllers. The paper still
   needs the full 5-seed matrix, and the scenario-fidelity fixes, before these
   numbers are claims.
5. **The EV metric itself was wrong and is now fixed for departure SOC.** Before
   this work every controller scored exactly 0.60 completion because the metric
   compared the (mis-sourced) `*_at_charger_soc` column against a fractional
   target. `compute_service_metrics` now prefers the adapter's explicit
   `{building}_ev_{i}_{soc,required_soc,connected}` keys and scores each observed
   connection-to-disconnection event against the simulator's required SOC.
   Departure SOC, worst departure SOC and completion therefore differ across
   controllers for the first time. Departed SOC is still only defined for
   observed departures (21 per week); configured-vs-simulated EV mismatches remain
   (see caveats).
6. **Distinctness checks (run by QA/DevOps):** on `main` (before the adapter
   action-translation fix landed) a 12-run matrix produced byte-identical
   `rule_based` and `multi_agent` metrics per seed, because every controller
   action was silently dropped there. On this branch the four pilot controllers
   produce distinct physics per seed (table above). Separately, scenario B's
   energy totals equal scenario A's at the same seed even on this branch: the
   synthetic building traces depend only on (seed, filename), and scenario YAML
   differences currently reach the simulation only as community limits and
   sharing flags (caveats 1 and 4). Scenario B/C/E rows in the full matrix
   therefore measure the same physics as A with different community limits until
   caveat 1 is resolved. **Update: caveat 1 is now fixed on
   `feature/scenario-aware-schemas`** — device mixes reach the simulation, and
   A vs B diverge at equal seed; the synthetic building *load* traces still
   depend only on (seed, filename) by design, so cross-scenario load-profile
   differences remain future work.


## 6. Caveats that block paper-level claims

1. **Scenario YAML device parameters are ignored.** The adapter builds the
   CityLearn schema from `citylearn_challenge_2022_phase_all_plus_evs`, so
   configured battery capacities, PV sizes and charger counts generally do not
   match the simulation (e.g. scenario A configures 13.5 kWh / 5 kW batteries,
   the dataset provides 6.4 kWh / 5 kW; some buildings have no EV or deferrable
   appliance in the dataset despite a configured one). Scenario B, C and E
   differences are therefore mostly community limits and sharing flags, not the
   device mixes their YAML describes.
   **Fixed on `feature/scenario-aware-schemas`:** the adapter now applies the
   scenario YAML's device parameters (battery capacity/power/efficiency, PV
   size or removal at zero capacity, one charger + synthesized connection
   schedule per EV, one deferrable appliance + synthesized cycle/flexibility
   CSVs per flexible load), with unconfigured devices keeping stock dataset
   defaults and explicit `[]`/zero-capacity removing them. Action vectors are
   per-device (one dimension per charger/appliance). Scenario A and B now
   produce different physics at the same seed. This changes simulation physics
   for every scenario, so matrix results produced on
   `feature/baselines-mpc-rl` must be re-run after this branch merges, and the
   RL policies must be retrained (they encode the old device ratings).
2. **EV service metrics are partially repaired.** The dataset observation
   columns are mismatched (`*_at_charger_soc` carries battery capacity in some
   rows, `*_battery_capacity` carries hours-to-departure). The adapter now emits
   unambiguous `{building}_ev_{i}_*` keys and `compute_service_metrics` scores
   observed connection-to-disconnection events against the simulator's required
   SOC. That removes the old constant 0.60 artifact. Residual limits: only 21
   observed departures per week, departure SOC is the last connected-step value,
   and configured-vs-simulated EV parameters still differ (caveat 1).
3. **Timestep mismatch.** Scenarios declare 15-minute steps; the dataset is
   hourly and the adapter overrides the scenario timestep to 60 minutes (169
   steps/week). Metric code that assumes 15-minute steps mis-scales duration-based
   KPIs (comfort degree-hours, delays).
4. **Scenario D (sharing) and E (failures) are configuration-only.** Market
   clearing/settlement placeholders and failure injection are not implemented,
   so their rows in the matrix measure the same physics as A with different
   community limits.
   - **P2P market (sharing regime `p2p`) is now wireable-and-gated**: the bilateral
     matching engine (`src/coordination/p2p.py`) implements batch double auction
     with uniform price, price-time priority, min-spread enforcement, and
     invariant tests for money/energy/ledger conservation. The settlement-ledger
     gate (`src/simulation/settlement_gate.py`) validates P2P invariants before
     accepting results. End-to-end `--regime p2p` smoke test passes. Residual
     pool clearing after bilateral matching is implemented in `P2PClearing`.
     Integration tests in `tests/test_p2p_integration.py` cover edge cases
     (partial fills, price-time priority, min spread, uniform clearing price).
5. **MPC is myopic at the horizon end.** It has no terminal battery value and a
   soft EV shortfall penalty, so it can end a horizon with an empty battery and
   it does not plan beyond 24 h.
6. **RL is deliberately small.** One tabular agent over a coarse SOC/price/time discretization
   trained on one scenario; it cannot generalize across scenarios, and `rl` policy
   files must be trained per scenario (`experiments/rl_policy/<scenario>.json`).
7. **`multi_agent` is not an LLM run.** The controller uses the coordination
   scaffold with deterministic fallbacks; no token consumption or agent repair is
   exercised, so it does not test the paper's agent claim.

## 7. Reproduce

```powershell
# One run (smoke)
python -m experiments.run_experiment --config configs/scenario_a.yaml `
  --controller mpc --seed 42 --max-steps 24 --output-dir experiments/_smoke

# Train the RL baseline for a scenario
python -m experiments.train_rl --config configs/scenario_a.yaml `
  --out experiments/rl_policy/scenario_a.json --episodes 60

# Pilot (scenario A, 4 controllers, 3 seeds)
python -m experiments.run_benchmark --scenarios configs/scenario_a.yaml `
  --controllers rule_based multi_agent mpc rl `
  --seeds 42 123 456 --workers 3 `
  --output experiments/phase1_pilot --rl-policy-dir experiments/rl_policy

# Full matrix (hand to QA/DevOps)
python -m experiments.run_benchmark --scenarios configs/scenario_a.yaml `
  configs/scenario_b.yaml configs/scenario_c.yaml configs/scenario_d.yaml `
  configs/scenario_e.yaml `
  --controllers rule_based multi_agent centralized mpc rl `
  --seeds 42 123 456 789 999 --workers 3 `
  --output experiments/matrix_full --rl-policy-dir experiments/rl_policy

# Summary table
python -m experiments.summarize_results --input experiments/phase1_pilot `
  --reference rule_based --out experiments/phase1_pilot/summary.md
```

The RL policies for all five scenarios are checked in as curated fixtures under
`experiments/reference/rl_policy/<scenario>.json` (trained with `--seed 0`, 60
episodes, on this branch's adapter; `experiments/rl_policy/` itself stays
untracked — the artifact-hygiene gate forbids generated output under
`experiments/`, so regenerated or newly trained policies are published as
release artifacts, or copied into `experiments/reference/rl_policy/` only after
a deliberate review). Point the runner at them with
`--rl-policy-dir experiments/reference/rl_policy`. If a policy file is missing,
the runner skips `rl` runs for that scenario and lists them in
`failed_runs.json` rather than substituting a different controller.

## 8. Phase 6 expansion (B-axis) — DESIGNED, PENDING APPROVAL

Full design, commands, wall-time estimates and pre-launch checklist:
**`docs/benchmark_expansion_plan.md`** (authoritative for this section). No
runs scheduled until the Project Partner approves.

| Expansion | Grid | Runs | Output dir | Est. wall @ `--workers 3` |
|---|---|---:|---|---:|
| B1 P2P official matrix | 5 scenarios × 5 controllers × 5 seeds, `--regime p2p` | 125 | `experiments/matrix_p2p/` (new; never mix regimes in one dir) | ~45 min |
| B2 LMP+RL arm | 5 scenarios × `rl` × 5 seeds, `--regime lmp`, `--rl-policy experiments/reference/rl_policy/lmp_scenario_<s>.json` (tracked 138-state fixtures) | 25 | `experiments/m52_benchmark/` (append; completes LMP to 5×5×5) | ~10 min |
| B3 Seed expansion 5→10 | +5 seeds {1234, 2024, 3456, 5555, 8888} × (TOU + LMP + P2P matrices, deterministic controllers) | 375 | append to each matrix dir | ~2.2 h |

Protocol additions:

- **P2P pairing:** each p2p run pairs with the pool_tou run at the same
  (scenario, controller, seed) in `experiments/matrix_full`; RQ3 claims use
  paired per-seed deltas (p2p − pool) with Student-t 95% CIs, Holm-corrected
  across the 4 controller comparisons per scenario.
- **P2P acceptance:** exit 0 AND settlement-gate (`src/simulation/
  settlement_gate.py`) ledger validation passes per run.
- **Derived p2p metrics** (`p2p_volume_kwh`, `p2p_value_usd`, `p2p_trades`,
  `p2p_participation_share`, savings Gini) are computed at analysis time from
  per-step market history; the runner does not aggregate them.
- **Seeds:** deterministic-controller matrices move to 10 seeds; LLM ablation
  arms (fallback + real-LLM) stay at 5 (latency-dominated; null result is not
  CI-limited). CI half-width factor 1.241 (n=5) → 0.715 (n=10), ≈ 42% tighter.
- **Runtime basis:** executed history (~310+ runs): per-controller medians
  53.4–61.8 s (overall ≈ 55.5 s, max 138.7 s); supersedes the §3 ~110 s
  early estimate. Expansion total: 527 runs ≈ 3 h wall (budget 4 h).
- **Regime driving:** `run_benchmark.py` cannot pass `--regime`; regime
  matrices run per-run via `experiments.run_experiment --regime ...` under
  the QA supervisor loop (same pattern as `experiments/m52_benchmark`).
