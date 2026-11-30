# arXiv Submission Package

## Contents
```
arxiv_submission/
├── arxiv_main.tex      # Main LaTeX (article class, single column)
├── arxiv_main.pdf      # compiled output (23 pages)
├── references.bib      # bibliography (plainnat style)
└── figures/            # see "Figures" below
```

Only six figures are actually included by `arxiv_main.tex`:
`f1_total_cost.pdf`, `f1_peak_demand_kw.pdf`, `f1_ev_completion_rate.pdf`,
`f3_cost_vs_ev_completion.pdf`, `fig_architecture.pdf` and
`fig_agent_workflow.pdf`. The `f2_*` seed-strip figures and
`f7_cost_vs_service.pdf` remain in the directory as **legacy artifacts** of the
CityLearn v3.0.2 build: the current paper does not reference them (f2 was
superseded by f1; the regime scatter f7 was never included), and the 3.8.1
figure bundle does not regenerate f7.

## Compile
```bash
cd arxiv_submission
pdflatex arxiv_main
bibtex arxiv_main
pdflatex arxiv_main
pdflatex arxiv_main
```
Output: `arxiv_main.pdf` — **23 pages**, single column (TinyTeX/Linux;
`pdflatex -> bibtex -> pdflatex x2`; 0 undefined references/citations).

## Provenance of the reported results (CityLearn v3.8.1)

All paper numbers come from the CityLearn **v3.8.1** legs of record
(`packages.citylearn=3.8.1` in every manifest, commit `f1434b2c`,
`git_dirty: false`; the v3.0.2 profile is retained as a gated CI job):

| Leg | Runs |
|---|---|
| Deterministic matrix: 5 scenarios x 5 controllers x 10 seeds x 3 regimes (pool TOU, LMP, P2P) | 750 |
| Scenario-D fix re-run (scenario D x 5 controllers x 10 seeds x 3 regimes) | 150 |
| Fallback-mode ablation (`llm_agent` vs `llm_agent_verified`, 5 scenarios x 2 arms x 5 seeds) | 50 |
| Paired real-LLM screen (m2a_paired: 100 base LLM-arm + 30 repeat + 50 reference cells; 179 clean, 1 quarantined) | 180 |
| Hostile-proposer study (m2b: 2 epochs x 5 scenarios x 2 arms x 3 seeds; all 60 canonical CLEAN) | 60 |

Raw artifacts live under `Shared/paper_artifacts_381/` (matrix per regime,
d_rerun subsets, ablation, m2a, m2b, rl_policies_381) with the regenerated
analysis tables and figures under `Shared/paper_artifacts_381/analysis/`. The
retired CityLearn v3.0.2 record (125-run matrix + 50-run ablation, the
2026-11-08/09 LLM screens) stays under `Shared/paper_artifacts/`; see
`docs/reviewer_response/LEGACY_NOTE.md`.

## Paper Stats
- Runs of record: 750 deterministic (3 regimes x 250) + 150 scenario-D re-run + 50 fallback-mode ablation + 180-cell paired screen + 60 hostile-proposer cells, on commit `f1434b2c`, `git_dirty: false`, 0 failed runs
- Seeded reproducibility: same-seed deterministic repeats are bit-identical (probe: scenario E x MPC x seed 42)
- Tests: **825 passed** (`pytest tests`, Python 3.11.17, CityLearn 3.8.1, verified by test collection from this branch's tree) + **118 passed** (`vitest run`, 20 files, frontend)
- Sections: Intro, Method, Setup, Results (5 subsections), Discussion, Conclusion
- Tables: **9** tabular environments (scenarios, controllers, deltas, D-KPI, deltas-vs-reference, service, D-LMP, M2a execution, M2b)
- Figures: **6** included (f1: 3-panel KPI bars, f3: cost-vs-EV Pareto, architecture, agent workflow; f2/f7 legacy, not included)
- CityLearn version: **v3.8.1** (pinned in `pyproject.toml`/`uv.lock`, enforced in CI; v3.0.2 gated)

## Differences from ACM Version
- **Class**: `article` (not `acmart`)
- **Columns**: Single column (not two-column sigconf)
- **Bibliography**: `plainnat` + `natbib` (not ACM-Reference-Format)
- **Authors**: Simple format (not ACM affiliation blocks)
- **No**: `\shortauthors`, `\begin{acks}`, ACM-specific metadata
- **Figures**: as listed above; the ACM package's f4/f5/f6/f8 remain camera-ready work