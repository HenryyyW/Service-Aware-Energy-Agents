# Cost-basis paragraph rewrite (arxiv_main.tex L378–386)

**Status:** drafted, held. The tex is not edited until the `paper_artifacts_382`
bundle lands (PM instruction, 2026-12-01). This is the only prose change that is
independent of the new numbers, so it is reviewed here in advance.

## Why the current sentence is false

Current text:

> The W5 PV-path repair scales the recorded PV and grid energies to the dataset's
> native hourly resolution (a per-step energy unit the earlier tables inflated),
> and the settlement rework made \texttt{total\_cost} the settlement engine's
> actual community bill; both changes move the absolute cost level, and
> within-scenario paired deltas are the comparison unit throughout.

Two claims fail on the artifacts:

1. **"scales the recorded ... energies"** — the repair does not rescale anything
   after the fact. The defect integrated instantaneous power with a
   quarter-hour step factor (`timestep_minutes = 15` in the landed
   `settlement_result.json` metadata) on a dataset that advances hourly. The
   repair integrates over the step length the run records. Recorded numbers are
   integrals of the recorded power series, never a post-hoc rescaling.
2. **"a per-step energy unit the earlier tables inflated"** — the direction is
   wrong. The earlier tables were *understated* fourfold (kW × 0.25 h instead of
   kW × 1 h), not inflated. The 381 bundle's own metadata records
   `timestep_minutes: 15`; the probe cell `scenario_a_rule_based_42` recorded
   cost 200.01 USD on that basis against 177.41 USD on the corrected basis.

## Proposed replacement (drop-in)

```latex
\textbf{Cost basis.} On the regime recipes every scenario runs with community
settlement active, so \texttt{total\_cost} is the community bill including
settlement in all five scenarios --- there is no grid-only/settlement-inclusive
split between scenarios. The earlier record integrated instantaneous power with
a quarter-hour step factor on a dataset that advances hourly, so every recorded
energy (PV, grid and battery alike) came out four times smaller than the power
series it integrated; the repair integrates over the step length the run itself
records (\texttt{timestep\_minutes} $= 60$ in the corrected runs), so the
recorded energies are integrals of the recorded power series and are never
rescaled after the fact. The settlement rework made \texttt{total\_cost} the
settlement engine's actual community bill. Both changes move the absolute cost
level, so every absolute value in this paper comes from the re-run legs produced
under the corrected basis, and within-scenario paired deltas remain the
comparison unit throughout.
```

Notes for the reviewer:

* Number-free by construction: the only quantities are the defect ratio (four
  times, already stated in `docs/number_inventory_381_refresh.md`) and the
  corrected step length (60 min, a configuration fact recorded in every
  corrected run's metadata, not a result number). Nothing here needs the 382
  bundle, and nothing here changes if the 382 numbers land differently.
* The claim "every absolute value ... comes from the re-run legs produced under
  the corrected basis" is what §4.5's provenance sentence and the artifacts
  section already assert; the rewrite only makes the cost-basis paragraph agree
  with them.
* Same paragraph keeps its first sentence untouched (the settlement-active
  basis statement), so the change is confined to the two defective sentences.