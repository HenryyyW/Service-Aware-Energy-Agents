# arXiv Submission Package

## Contents
```
arxiv_submission/
├── arxiv_main.tex      # Main LaTeX (article class, single column)
├── arxiv_main.pdf      # compiled output (27 pages)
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
Output: `arxiv_main.pdf` — **27 pages**, single column (TinyTeX/Linux;
`pdflatex -> bibtex -> pdflatex x2`; 0 undefined references/citations).

### CI paper-build check

The `Paper build (LaTeX)` job in `.github/workflows/ci.yml` compiles this
directory on every pull request and every push to `main`, then runs
`scripts/check_paper_build.py` against the build log and the PDF. It fails on:

- any unresolved `\ref` / `\cite` (0 required),
- a page count outside the accepted window (20–27; the accepted PDF sits
  inside it),
- more than 5 overfull hboxes wider than 20pt (the accepted paper has 4:
  131.86pt, 165.63pt, 158.24pt and 73.14pt),
- a hard LaTeX error (a `! ` line in the log),
- a missing or malformed PDF.

TeX Live is pinned to the monthly TinyTeX release **v2026.11** (the release the
accepted PDF was built with) so the overfull-box baseline does not drift with
upstream TeX Live changes. The job uploads both the check report and the
compiled PDF as workflow artifacts.

The job's package step installs the paper's LaTeX packages one at a time and
then checks that every `.sty` the paper loads resolves, plus that the
`cm-super` Type 1 fonts microtype needs are present (without them microtype
falls back to bitmap fonts and the layout shifts). Package names drift between
TeX Live releases — `amssymb` now ships inside `amsfonts` and `subcaption`
inside `caption` — so a name the current repository does not carry is reported
as a warning rather than failing the step; the compile itself is the
authority on whether the toolchain is complete.

To reproduce the check locally:
```bash
cd arxiv_submission
pdflatex -interaction=nonstopmode -halt-on-error arxiv_main
bibtex arxiv_main
pdflatex -interaction=nonstopmode -halt-on-error arxiv_main
pdflatex -interaction=nonstopmode -halt-on-error arxiv_main
cd ..
python scripts/check_paper_build.py \
  --log arxiv_submission/arxiv_main.log \
  --pdf arxiv_submission/arxiv_main.pdf \
  --min-pages 20 --max-pages 27 --max-overfull 5 --overfull-pt 20
```

## Provenance of the reported results (CityLearn v3.8.1)

The deterministic matrix results come from the released **382** legs of record
(`packages.citylearn=3.8.1` in every manifest, reviewed commit `7c2d4a0`,
`git_dirty: false`; the v3.0.2 profile is retained as a gated CI job):

| Leg | Runs |
|---|---|
| Deterministic matrix: 5 scenarios x 5 controllers x 10 seeds x 3 regimes (pool TOU, LMP, P2P) | 750 |
| Scenario-D fix re-run (scenario D x 5 controllers x 10 seeds x 3 regimes) | 150 |
| Fallback-mode ablation (`llm_agent` vs `llm_agent_verified`, 5 scenarios x 2 arms x 5 seeds) | 50 |
| Paired real-LLM screen (m2a_paired: 100 base LLM-arm + 30 repeat + 50 reference cells; 179 clean, 1 quarantined) | 180 |
| Hostile-proposer study (m2b: 2 epochs x 5 scenarios x 2 arms x 3 seeds; all 60 canonical CLEAN) | 60 |

The matrix legs of record live under `Shared/paper_artifacts_382/matrix/`
(`pool_tou`, `lmp`, `p2p`, the three `*_d_rerun` audit subsets,
`release_aggregate/`, `rl_policies_382/`), with the completion record in
`BUNDLE_MANIFEST.json`. The ablation, the LLM screen (M2a/M2b) and the
analysis outputs remain in `Shared/paper_artifacts_381/` and
`Shared/saea-381-fullepisode-storage/screen/`, because the screen legs
predate the time-base repair and were not re-run (see the limitations list in
the paper). The retired CityLearn v3.0.2 record (125-run matrix + 50-run
ablation, the 2026-11-08/09 LLM screens) stays under
`Shared/paper_artifacts/`; see `docs/reviewer_response/LEGACY_NOTE.md`.

The four included quantitative figures are regenerated from the 382
pool-TOU leg with the repository's own generator:

```bash
PYTHONPATH=. python experiments/make_figures.py \
  --input /home/user/OpenBot/Shared/paper_artifacts_382/matrix/pool_tou \
  --out arxiv_submission/figures
```

Per-arm cost is drawn as the median with a [min, max] range (the PM ruling
of 2026-12-01); peak demand and EV completion keep the mean +/- 95% CI
half-width. The `f2_*` seed-strip files are legacy artifacts and are not
regenerated.

## Paper Stats
- Runs of record: 750 deterministic (3 regimes x 250) + 150 scenario-D re-run + 50 fallback-mode ablation + 180-cell paired screen + 60 hostile-proposer cells; the matrix legs are bound to reviewed commit `7c2d4a0` (release plan `timebase_382_2026-12-02`, `plan_complete=True`), the screen legs to commits `9f413f3e`/`30efd45`, all `git_dirty: false`, 0 failed runs
- Seeded reproducibility: same-seed deterministic repeats are bit-identical (probe: scenario E x MPC x seed 42)
- Tests: **873 passed** (`pytest tests`, Python 3.11.17, CityLearn 3.8.1) + **118 passed** (`vitest run`, 20 files, frontend)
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