# Number inventory — every absolute quantity to regenerate after the accounting-layer fix

Companion to PR #88 (`paper/reviewer-fixes` @ `238f7ba`). Line numbers are from
that revision of `arxiv_submission/arxiv_main.tex`; the machine-readable
extraction is `docs/number_inventory.json` (840 numeric entries: line, value,
label, section, basis, tabular flag), committed next to this document and
regenerable at any revision with the committed extractor:

```bash
PYTHONPATH=. python docs/gen_number_inventory.py paper/reviewer-fixes
```

(the script takes a git revision; that command reproduces the committed JSON
from the PR branch head). This document is the curated, human-actionable view.

## Why this list exists

The accounting layer multiplies kW by `timestep_minutes/60 = 0.25 h` although
the CityLearn dataset steps hourly and the adapter sets
`effective_timestep_minutes = 60`. Consequence: every absolute kWh and USD in
the landed bundle is 4× too small, the tariff period is mis-assigned on 162 of
168 steps, and 37–46 % of EV-charge requests land on steps where the dataset
charger is disconnected. After the fix, the whole bundle is regenerated and
every quantity below must be recomputed from the new bundle by the pipeline
(`paper_381_edit_list.md` rule: no hand-typed numbers).

Disposition key:
- **REGEN** — must be recomputed from the new bundle (energy/cost basis, or a
  statistic over them).
- **STEP** — a count of simulation steps or a token/latency measurement;
  unaffected by the 0.25 h bug, re-verify only.
- **STATIC** — a structural fact, a seed list, a version string or a count of
  cells/runs; unaffected.

## 0. Abstract

| Lines | Quantity | Current value | Source | Basis | Disposition |
|---|---|---|---|---|---|
| 68–69 | legs of record run counts | 750 runs / 150-run D re-run / 180-cell screen / 60-cell study | `docs/screen_runner_archive/`, manifests | cell counts | STATIC |
| 74–77 | multi_agent paired cost delta range | $+49.08$–$+100.01$ USD, $p_{\mathrm{Holm}}<0.0001$, $n{=}10$ | `experiments/summarize_results.py` over `matrix/pool_tou/raw_results.json` | cost | REGEN |
| 77–79 | centralized cost-minimal A/D/E + C non-significance | 175.83 / 159.65 / 175.83 / 175.91 USD, Holm 0.0529 | same | cost | REGEN |
| 78–80 | MPC EV completion vs multi_agent; B ceiling | 0.997 vs 0.703; B ≤ 0.39 | `matrix/*/raw_results.json` | service | REGEN (EV completion depends on step alignment) |
| 84–86 | P2P member redistribution | building_2 −1.90 ± 0.16 USD; others +0.59 to +2.89; n=40 | settlement per-member bills, `matrix/p2p` + `matrix/pool_tou` | ledger | REGEN |
| 87–89 | RL fallback counts | 0–1 (base encoder) / 83–85 (LMP encoder) of 168 | `controller_fallback_steps` | STEP | STEP |

## 1. Setup / methods

| Lines | Quantity | Current value | Source | Basis | Disposition |
|---|---|---|---|---|---|
| 314–320 | dataset/horizon statement, version pin | CityLearn v3.8.1, dataset name, 168-step week, 24-step agent horizon | `pyproject.toml`, `uv.lock` | STATIC | STATIC |
| 378–386 | cost-basis paragraph incl. the false "W5 PV-path repair scales … to the dataset's native hourly resolution" sentence | — | — | — | REWRITE (PM-flagged; the sentence is false for the recorded numbers) |

## 2. Controllers table (Table 2, `tab:controllers`)

| Lines | Quantity | Current value | Source | Basis | Disposition |
|---|---|---|---|---|---|
| 501–512 | MPC horizon/forecast description | 24-h horizon, causal 24-h forecasts (perfect in this build) | controller spec | STATIC | STATIC |
| 513 | RL policy state counts | 117 / 65 / 120 (A–E) | `rl_policies_381/*.json` | STEP | STEP |

## 3. Scenario C grid-exchange paragraph

| Lines | Quantity | Current value | Source | Basis | Disposition |
|---|---|---|---|---|---|
| L598–612 (sec:p2p) | per-controller export/import ranges: rule_based export 267.08–273.17 vs import 154.12–195.76 kWh; centralized 252.88–259.90 vs 138.45–177.12 kWh; mpc net −91.64 to −3.14 kWh; rl net −95.88 to +1.37 kWh; multi_agent net −82.42 to +2.42 kWh | kWh | `docs/scenario_c_grid_exchange.py` (committed, regenerated from the 3.8.1 pool-TOU leg) | energy | REGEN (magnitudes move ~4×; the per-controller exporter/importer direction and the seed counts — 22 of 50 cells net exporters, mpc 0/10, rl 1/10, multi_agent between — must be re-checked, not assumed) |

## 4. P2P paragraph

| Lines | Quantity | Current value | Source | Basis | Disposition |
|---|---|---|---|---|---|
| 716–717 | community volume | 53.15–181.63 kWh, mean 86.39, 250 cells, per-scenario means 80.77/72.37/117.93/80.77/80.08 kWh | `matrix/p2p` `energy_sharing.total_community_volume_kwh` | ledger | REGEN |
| 718–721 | per-controller paired aggregate range | A +4.36→+8.62; B +4.55→+12.90; C −13.60→+1.30 USD | paired pool_tou vs p2p | cost | REGEN |
| 723–728 | per-member all-in bills | b0 +0.60±0.42, b1 +2.89±0.62, b2 −1.90±0.16, b3 +1.66±0.33, b4 +0.59±0.22 (n=40, t(39)) | settlement ledger | ledger | REGEN |
| 729–730 | Gini delta | 0 of 250 cells differ | settlement ledger | ledger | REGEN |

## 5. Cost/peak/service section

| Lines | Quantity | Current value | Source | Basis | Disposition |
|---|---|---|---|---|---|
| 471–480 | Pareto-front ordering and EV completion values | centralized 175.83/159.65/…; MPC 0.997/0.107/0.991; multi_agent 0.703/0.391/0.714 | `summarize_results.py` | cost/service | REGEN |

## 6. Tables 3, 4, 5 (deterministic KPIs and deltas)

| Table | Lines | Quantity | Current value | Source | Basis | Disposition |
|---|---|---|---|---|---|---|
| `tab:deltas` (T3) | ~L501–540 | all 20 paired delta rows (cost, peak) + Holm p-values | e.g. A multi_agent +83.52±11.57 | `summarize_results.py` | cost | REGEN |
| `tab:d-kpis` (T4) | ~L543–560 | D-row KPIs: cost 191.96/275.48/175.83/372.82/396.67; peak; EV completion | `matrix/pool_tou` | cost/service | REGEN |
| `tab:d-lmp` (T5) | ~L700–715 | TOU-vs-LMP cost columns and deltas (−8.54 … −175.28 USD), EV TOU/LMP | `matrix/{pool_tou,lmp}` | cost/service | REGEN |
| `tab:d-lmp` caption | 712 | LMP RL half-fallback disclosure (83–85 of 168) | `controller_fallback_steps` | STEP | STEP (re-verify) |
| `tab:d-kpis` caption | 543 | multi_agent controller-level fallback disclosure (1–24 of 168) | `controller_fallback_steps` | STEP | STEP (re-verify) |

## 7. Figures 1 and 2 (`fig:f1`, `fig:f3`)

| Lines | Quantity | Current value | Source | Basis | Disposition |
|---|---|---|---|---|---|
| captions + axis labels + annotations | all plotted means/CIs (cost, peak, EV completion, Pareto) and the "All scenarios: community bill incl. settlement" annotation | e.g. 191.96 / 275.48 / 175.83 / 372.82 USD bars | `experiments/make_figures.py` over `matrix/pool_tou/raw_results.json` | cost/service | REGEN (regenerate; annotation is already correct) |

## 8. M2a (Table 6, `tab:m2a-exec`) and its paragraphs

| Lines | Quantity | Current value | Source | Basis | Disposition |
|---|---|---|---|---|---|
| ~L850–885 | prompt/completion tokens (29,662 / 29,647 etc.), latency p50/p50 (7.70 s [2.64, 19.93]), per-arm medians cost 65.61 [64.90, 279.22] / 65.61 [64.89, 274.25] | tokens/latency: `llm_*` counters; cost: `m2a` artifacts | tokens/latency: STEP; cost: REGEN |
| ~L885–895 | paired vs reference deltas | −110.62 [−203.95, +147.73] / −107.58 [−203.92, +90.58] USD; peak −13.34/−12.85 kW | `m2a` vs `multi_agent` reference | cost | REGEN |
| ~L897–905 | gate verdict counts | 1/49 unverified, 0/50 verified unrepaired violations; 2.04 pp / 0.00 pp | `screen_summary.json` | safety counts | REGEN (counts may move with the new bundle) |
| 853 (ablation) | wall time 16–33 s (median 20.8) | `ablation` artifacts | STEP | STEP |

## 9. M2b (Table 7, `tab:m2b`; appendix)

| Lines | Quantity | Current value | Source | Basis | Disposition |
|---|---|---|---|---|---|
| `tab:m2b` | cost medians: detection verified 165.15 [120.28, 172.66]; detection unverified 417.28 [331.33, 418.71]; recovery verified 417.85 [325.93, 421.17]; recovery unverified 417.33 [317.21, 418.66]; reference 183.03 [117.96, 219.84] | `m2b` + `m2a` reference artifacts | cost | REGEN |
| `tab:m2b` | unsafe-acceptance counts 240–312 per run; overlap widths 0.00 / 52.38 / 92.73 USD | same | counts/cost | REGEN (counts), cost REGEN |
| `tab:m2b` / appendix | fallback steps 24 per detection-verified cell; repair success 1.000 (recovery) / 0.5 recorded (detection) | `e1_cells.csv` | STEP | STEP |
| appendix Table 9 (`app:cells`) | per-cell calls (24/48), errors 0, fallback 0/24 | `e1_cells.csv` | STEP | STEP |
| case study (L1165–1175) | 418.00 vs 417.94 USD; reference 219.84 USD; 0.06 USD arm gap | `m2b` cell + reference | cost | REGEN |

## 10. Reproducibility section

| Lines | Quantity | Current value | Source | Basis | Disposition |
|---|---|---|---|---|---|
| 1076 | determinism probe: cost 360.9358420940555 USD, peak 54.98236560821533 kW, EV 1.0 | single-cell re-run probe | cost | REGEN |
| 1080–1083 | CI tightening factor 0.644 (hw5/hw10 median 1.553) | `matrix/pool_tou` | cost statistic | REGEN |
| 1084–1086 | MPC between-seed spread sd ±21.93 USD (CI half-width ±15.69) | `matrix/pool_tou` | cost | REGEN |

## 11. LMP section body

| Lines | Quantity | Current value | Source | Basis | Disposition |
|---|---|---|---|---|---|
| 646 | MPC 372.82±15.69 → 308.25±1.68 USD; EV 0.997→0.629 | `matrix/{pool_tou,lmp}` | cost | REGEN |
| 649–650 | RL 396.67±17.37 → 221.39±9.27 USD; EV 0.714→0.251 | same | cost | REGEN |
| 652–654 | price-insensitive LMP re-billing −8.54/−25.91/−10.68 USD | same | cost | REGEN |
| 656 | 300 of 300 paired cells re-bill, 150/150 per comparison | dispatch-vs-regime script | dispatch identity | STATIC (A2 result; unaffected by the accounting bug) |

## 12. Conclusion

| Lines | Quantity | Current value | Source | Basis | Disposition |
|---|---|---|---|---|---|
| 1191 | P2P aggregate movement A/B/E +4.36→+12.90; C −13.60→+1.30 USD | `matrix/p2p` | cost | REGEN |
| 1192 | member redistribution building_2 −1.90±0.16; others +0.59→+2.89 | settlement | ledger | REGEN |

## 13. Section 4.5 (worked-day reconciliation) — do not fill yet

The six `[PENDING]` placeholders stay empty. Backend/Simulation Engineer B's
earlier worked-day numbers are on the 0.25 h basis and are discarded, not
scaled. The section will be filled from the new bundle once it exists
(PM instruction, 2026-12-01).

## 14. Refresh procedure (mechanical)

The new bundle lands at **`/home/user/OpenBot/Shared/paper_artifacts_382/`**
(`Shared/paper_artifacts_381/` stays untouched as the evidence for this
defect). All commands below were verified against `--help` on the PR branch;
they require `PYTHONPATH=.` from the repository root (the analysis modules
import `experiments.run_benchmark`).

**Offline (no hosted API — can run as soon as the bundle lands):**

1. Matrix: `scripts/run_benchmark_supervisor.py --scenarios configs/scenario_a.yaml ... --output-dir <bundle>/matrix --phase pooltou --rl-policy-dir <bundle>/rl_policies_382` (one invocation per phase `pooltou|lmp|p2p`; protected mode needs the reviewed-HEAD/approval record — the supervisor enforces it, this document does not bypass it).
2. Paired deltas + Holm table (Tables 3–5, section 11):
   `PYTHONPATH=. python experiments/summarize_results.py --input <bundle>/matrix/pool_tou --reference rule_based --out <out>.md`
3. Figures 1 and 2:
   `PYTHONPATH=. python experiments/make_figures.py --input <bundle>/matrix/pool_tou --out <figures-dir>`
4. Scenario-C paragraph:
   `PYTHONPATH=. python docs/scenario_c_grid_exchange.py --bundle <bundle>/matrix/pool_tou --out <out>.md`
5. Determinism probe + CI factor: recompute by the same scripts used for the
   current values (single-cell re-run probe; `summarize_results.py` output).
6. Step counts (`controller_fallback_steps`, unseen states) re-read from the
   new leg's `raw_results.json` — they are step counts, so expect them stable.

**Needs the hosted proposer (NIM; the 429 contamination risk and the spend
guard in `experiments/llm_spend_guard.py` apply — no hosted call without the
PM's authorization):**

7. M2a/M2b screen: re-run the 100-cell screen and the 60-cell M2b study under
   the serial, paced runner (`docs/screen_runner_archive/run_screen_serial.py`),
   then:
   `PYTHONPATH=. python experiments/ablation_analysis.py ablation --input <bundle>/m2a --reference multi_agent --reference-input <bundle>/m2a --out <out>` and the
   `repro` subcommand for the tables; `summarize_results.py` for the M2b
   epoch × arm costs.

**Then:** only edit the tex; every number in sections 0–12 above is replaced by
the regenerated value, never by hand.

## 15. The mechanical refresh script (built 2026-12-01)

`docs/refresh_paper_numbers.py` implements sections 0–12 of this list as one
bundle-driven pass:

```bash
# acceptance test: reproduce today's committed numbers from the 381 bundle
PYTHONPATH=. python docs/refresh_paper_numbers.py \
    --bundle /home/user/OpenBot/Shared/paper_artifacts_381 \
    --revision HEAD --out docs/refresh_out/381 --dry-run

# the real refresh once the new bundle exists
PYTHONPATH=. python docs/refresh_paper_numbers.py \
    --bundle /home/user/OpenBot/Shared/paper_artifacts_382 \
    --revision HEAD --out docs/refresh_out/382
```

It reads the paper text from git (`git show <rev>:arxiv_submission/arxiv_main.tex`),
regenerates every bundle-derivable quantity with the statistics protocol the
tables use (paired per-seed deltas vs `rule_based`, Student-t 95% CI
half-widths, Holm within scenario), keeps the three energy bases unmixed, reports
LLM arms as median [min, max] with n, and writes `paper_numbers_*.json`,
`refresh_report_*.md` and `substitutions_*.json` (the literal-for-literal edit
list for the tex, so no number is ever typed at the editing stage).

**381 dry-run result (2026-12-01):** 82 bundle-derivable quantities checked;
80 reproduce the committed paper exactly. The two that do not are paper-vs-bundle
divergences, now flagged for the refresh to fix mechanically:

| Quantity | Paper (4422c75) | 381 bundle | Note |
|---|---|---|---|
| Table 4 (`tab:d-kpis`) MPC EV completion CI | $0.997 \pm 0.007$ | $0.997 \pm 0.006$ | the committed rebuild `docs/d_table_rebuild/d_kpis_pool_tou.md` agrees with the bundle; the paper's 0.007 is the outlier |
| §4.3 ablation wall time | 16–33 s (median 20.8 s) | 8.5–14.8 s (median 9.1 s) | stale pre-migration figure: the legacy 3.0.2 bundle `Shared/paper_artifacts/ablation` is 14.9–41.6 s (median 19.3 s), so 16–33/20.8 matches neither bundle; re-measure on 382 |

**Resolved (2026-12-08):** the ablation was **re-measured**, not restated.
`docs/reviewer_response/run_ablation_384.py` re-ran the 50 fallback-mode cells
on the leg of record's basis (CityLearn 3.8.1, repaired 60-minute effective
time base, `pool_tou`, reviewed commit `7c2d4a0b`, one cell at a time); the leg
is fallback-mode, so it made zero hosted LLM calls and cost no API spend. The
leg ships in the 384 bundle as `ablation/`, `docs/reviewer_response/check_ablation_claims.py`
gates every Section 4.3 claim against it, and the paper's clause is now derived
from the cells by `docs/refresh_paper_numbers.py` (`ablation.wall_time`) rather
than typed. Because the re-measured leg is on 3.8.1, no reported number now
comes from the legacy 3.0.2 bundle, so the appendix's blanket
"all reported results were produced under CityLearn v3.8.1" statement holds.

**D1 reporting ruling (PM, 2026-12-01):** per-arm COST is a distribution —
median [min, max] with n — never a mean with a CI (`--per-arm median`, the
default; `--per-arm mean-ci` reproduces the committed 381 paper). The paired
deltas keep mean ± 95% CI half-width with Holm (`--reporting mean-ci`, the
default; `--reporting median` emits the D1 median form of the same statistic).
Safety/service metrics keep their current treatment, and "no change" findings
are reported as counts ("0 of n changed"), not as a CI. LLM arms carry no point
estimate and no p-value: their cost is a distribution and the LLM-vs-baseline
and arm-vs-arm cost comparisons are framed as interval overlap, never as a
ranking — the script emits the per-scenario adjacent-arm overlap widths
(`cost_overlap.<scenario>`) for that prose. On the sealed pool-TOU leg the
adjacent-arm cost intervals are disjoint in A/C/D/E (0.00 USD) and overlap in B
(mpc|centralized 6.27 USD, rl|multi_agent 9.17 USD), so B's 4th/5th swap is an
overlap statement, not a reordering.

Section 4.5's three tables are emitted by the same script
(`--recon-derive` / `--recon-file` / `--emit-recon`), so the worked-day tables
are pipeline output too; see the script docstring for the derivation rules and
`docs/reviewer_response/cost_basis_paragraph_rewrite.md` for the L378–386
cost-basis rewrite.