# Reproducibility and artifact policy

This repository treats experiment output as a build product: it is generated from
a scenario config plus a seed, and it is published as a release artifact rather
than committed. CI enforces both rules.

## What CI runs

`.github/workflows/ci.yml` runs on every pull request and on pushes to `main`:

| Job | Command | Gate |
|---|---|---|
| Python tests | `pytest -q tests` | any failure blocks merge |
| Frontend build | `npm ci && npm run build` (in `frontend/`) | any failure blocks merge |
| Seed reproducibility | `python -m experiments.check_reproducibility ... --max-steps 8` | non-identical repeated runs block merge |
| Artifact hygiene | `python scripts/check_artifacts.py` | generated/oversized tracked files block merge |

Enable branch protection on `main` with these four checks required.

## Seed reproducibility

Run the same scenario/controller/seed twice (or more) and compare both the
normalized `result.json` and the raw `trajectories.jsonl`:

```powershell
python -m experiments.check_reproducibility `
  --config configs/scenario_a.yaml `
  --controller rule_based `
  --seeds 42 123 `
  --replicates 2 `
  --max-steps 8
```

Exit code 0 means every replicate matched exactly. `--report path.json` writes
a machine-readable report with the config hash, library versions, per-seed
hashes and the list of differing metric blocks.

Volatile fields (`run_id`, timestamps, output paths, wall-clock time) are
excluded from the comparison; every scientific field is included.

### Determinism contract

Two sources of nondeterminism were removed so the gate can pass:

1. `CityLearnAdapter.reset()` seeds Python's `random` and `numpy.random` in
   addition to `env.reset(seed=...)`, because CityLearn samples device state
   through the process-wide RNGs.
2. `_create_dummy_energy_file()` uses `numpy.random.default_rng` keyed on the
   scenario seed and the building filename, so regenerated CSVs are identical
   across runs and stable per building.

Each run also writes `manifest.json` with the semantic scenario-config SHA-256,
seed, git commit and dirty flag, Python and library versions, and step count. A
published number can therefore be traced to its exact inputs.

## Artifact hygiene

Generated run output is ignored by git:

- `results/` — saved run browser data (the Vite dev middleware scans it at runtime)
- `experiments/*/` — benchmark/experiment run directories
- `data/schemas/` — CityLearn schema and CSV copies, rebuilt on adapter init
- `*.jsonl`, `*.log`, `__pycache__/`, `reports/`

`python scripts/check_artifacts.py` fails when a tracked file matches a
generated pattern, lives under a generated directory, or exceeds 2 MB. Curated
fixtures belong under `experiments/reference/` and must stay small.

If a paper needs the raw trajectories, publish them as a GitHub release asset or
an archive with a DOI, and reference the release in the paper's artifact section.

## Long benchmark runs

Use the supervisor for multi-hour sweeps. It runs one experiment per
subprocess, writes a log per run, retries failures, and resumes after a crash
by skipping combinations that already have `result.json` and `manifest.json`.

```powershell
python scripts/run_benchmark_supervisor.py `
  --scenarios configs/scenario_a.yaml configs/scenario_b.yaml `
  --controllers rule_based multi_agent `
  --seeds 42 123 456 `
  --output-dir experiments/benchmark_phase1 `
  --max-steps 672 `
  --retries 1
```

`<output-dir>/status.json` is rewritten atomically on every state change, so an
external watcher can poll it; `<output-dir>/summary.json` is the final record
with per-run duration, attempts, exit code and headline metrics. Exit code is
non-zero when any run exhausted its retries. Use `--dry-run` to inspect the
matrix, `--fail-fast` to stop at the first exhausted run, and `--force` to
re-run completed combinations.

## Packaging a release artifact

```powershell
python scripts/package_results.py `
  --runs experiments/benchmark/seed_42 `
  --runs experiments/benchmark/seed_123 `
  --output dist/benchmark-2026-10.zip
```

The archive contains each run's `result.json`, `manifest.json` and
`trajectories.jsonl`, plus `SHA256SUMS` and a small `INDEX.json` with run
metadata. The generated zip is ignored by git (`dist/`).

## Release `paper-artifacts-383` (the paper's legs of record)

The bundle the paper cites as its legs of record is published as a GitHub
release rather than as a machine-local directory:

- **Tag:** `paper-artifacts-383`
- **URL:** <https://github.com/HenryyyW/Service-Aware-Energy-Agents/releases/tag/paper-artifacts-383>
- **Assets:**
  - `paper-artifacts-383.zip` — the full bundle: `matrix/{pool_tou,lmp,p2p}`
    (250 runs per leg) plus the three `*_d_rerun` audit subsets, the `m2a`
    lightning screen leg (180 published-clean cells), `m2a_contaminated/`
    quarantine evidence, `m2b/` (60 hostile-proposer cells) with
    `m2b/reference_basis/` (15 reference cells), `probe/`, `transport/`,
    `screen_manifest.jsonl`, `BUNDLE_MANIFEST.json` and `DIGESTS.json`.
    1.9 GiB uncompressed, 13,568 files, 1.1 GiB as a single zip — under
    GitHub's 2 GiB per-asset limit, so no split parts.
  - `paper-artifacts-383-gate-evidence-382.zip` — the 382 release-gate reports
    (dispatch-regime, time-base, release completeness).
  - `paper-artifacts-381-m2a-contaminated-429.zip` — the 381-era HTTP 429
    quarantine evidence that motivated the transport layer (the same cells also
    ship inside the main bundle as `m2a_contaminated/`).
  - `paper-artifacts-381-m2b.zip` — the machine-local 381 layout of the M2b
    hostile-proposer leg. The released `m2b/` leg is that same legacy leg; the
    file-level comparison run at packaging time found the two layouts
    byte-identical in every file both carry (the 381 layout stores trajectories
    uncompressed where the released leg ships `trajectories.jsonl.gz`).
  - `paper-artifacts-383-release-aggregate-382.zip` — the 382 release
    completion record (`release_aggregate/`: `merge_status.json`,
    `merge_summary.json`).
  - `paper-artifacts-383-rl-policies-382.zip` — the ten 3.8.1-trained RL policy
    files (`rl_policies_382/`, byte-identical to the 381 policies) plus the ten
    381 training logs (`training_logs_381/train_base_*.log`,
    `train_lmp_*.log`), which are the policies' training provenance.
  - `INDEX.json` and `SHA256SUMS.txt` — the asset index and the SHA-256 of
    every asset above.
- **Provenance:** bundle manifest built 2026-12-04T02:01:49Z, reviewed commit
  `7c2d4a0bd498c8d3d18a4dd90e9e842b02afd517`, CityLearn 3.8.1. The matrix legs
  are copied unchanged from the 382 bundle; the M2b leg is the 381 legacy
  hostile-proposer leg on the pre-repair time base (disclosed in the paper);
  the M2a leg is the P2 lightning re-run on the repaired basis
  (`nvidia/nemotron-3.5-lightning-30b-a3b`).
- **Staging:** the assets are staged locally under
  `/home/user/OpenBot/Shared/release_staging/paper-artifacts-383/` by
  `scripts/package_release_383.py`; the Project Manager creates the release
  and uploads them.

Rebuild and verify the asset set with:

```bash
python scripts/package_release_383.py \
  --bundle /home/user/OpenBot/Shared/paper_artifacts_383 \
  --staging /home/user/OpenBot/Shared/release_staging/paper-artifacts-383 \
  --gate-evidence /home/user/OpenBot/Shared/paper_artifacts_382_gate_evidence \
  --quarantine-381 /home/user/OpenBot/Shared/paper_artifacts_381/m2a_contaminated_429 \
  --m2b-381 /home/user/OpenBot/Shared/paper_artifacts_381/m2b \
  --release-aggregate-382 /home/user/OpenBot/Shared/paper_artifacts_382/release_aggregate \
  --rl-policies-382 /home/user/OpenBot/Shared/paper_artifacts_382/rl_policies_382 \
  --rl-training-logs-381 /home/user/OpenBot/Shared/paper_artifacts_381/rl_policies_381 \
  --keep-existing   # reuse already-staged zips: rebuilding changes their sha256
```

The script verifies every shipped file against the bundle's own `DIGESTS.json`
(3,315 digest entries at the time of packaging, 0 mismatches) and against the
`BUNDLE_MANIFEST.json` structure (753 matrix run directories, 180 M2a cells,
60 M2b + 15 reference cells), writes the per-file `SHA256SUMS` and `INDEX.json`
inside the main archive, and reports the 381-M2b provenance comparison. To
verify an uploaded asset set:

```bash
sha256sum -c SHA256SUMS.txt                      # the assets
unzip -p paper-artifacts-383.zip SHA256SUMS > b   # the bundle's own checksums
unzip -o -q paper-artifacts-383.zip -d bundle_check
(cd bundle_check && sha256sum -c SHA256SUMS)      # every shipped file
```
