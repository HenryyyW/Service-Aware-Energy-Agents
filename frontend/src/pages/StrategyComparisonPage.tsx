import { useEffect, useMemo, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { StrategyComparison } from '../components/comparison/StrategyComparison';
import { ComparisonMatrix, type ComparisonRow } from '../components/comparison/ComparisonMatrix';
import { Provenance } from '../components/ui/Provenance';
import { api } from '../api/client';
import type { ScenarioConfig } from '../api/types';
import {
  AsyncRegion,
  InlineErrorNotice,
  type ErrorCopy,
} from '../components/ui/AsyncStates';
import { StaleDataBanner } from '../components/ui/StaleDataBanner';
import { ToastProvider } from '../components/ui/Toast';
import { useToast } from '../hooks';
import { useAsyncRegion } from '../hooks/useAsyncRegion';

/** The four strategies of record (backend `STRATEGY_CONTROLLERS`). */
const STRATEGY_KEYS = ['rule_based', 'mpc', 'single_agent_rl', 'multi_agent_rl'] as const;
const STRATEGY_NAMES: Record<string, string> = {
  rule_based: 'Rule-based',
  mpc: 'MPC',
  single_agent_rl: 'Single-agent RL',
  multi_agent_rl: 'Multi-agent RL',
};

/** Canonical copy (Stage 1 content spec §1.2). */
const COMPARISON_ERROR: ErrorCopy = {
  title: 'Could not load this scenario. The scenario service is unreachable.',
  nextStep: 'Check that the scenario service is reachable, then retry.',
};

const COMPARISON_EMPTY = {
  title: 'No runs yet for this scenario. Run the four strategies to compare them.',
  description:
    'The four strategies share one community config and one seed, so their metrics can be compared directly.',
};

/**
 * Strategy Comparison Page
 *
 * Displays four strategy panels side by side on the same community config,
 * per spec docs/p2_strategy_comparison_design.md.
 *
 * Route: /comparison/strategy/:scenarioId
 *
 * Every number comes from the run records of the four strategies: a metric
 * that a run does not record reads `no record`, a failed strategy keeps its
 * row, and nothing is estimated.
 *
 * The page owns two data regions (Stage 1 content spec §1.1):
 *  - `scenario` — the community configuration;
 *  - `runs`     — the four strategy runs (kick-off + polling).
 * They load independently, so a failure in one of them never blanks the
 * other one. The canonical error sentence is shown once on the page.
 */
export function StrategyComparisonPage() {
  return (
    <ToastProvider>
      <StrategyComparisonContent />
    </ToastProvider>
  );
}

function StrategyComparisonContent() {
  const navigate = useNavigate();
  const { scenarioId } = useParams<{ scenarioId: string }>();
  const { addToast } = useToast();

  const [strategyData, setStrategyData] = useState<Record<string, any>>({});
  const [violations, setViolations] = useState<Array<{
    element: string;
    elementType: string;
    value: number;
    limit: number;
    type: 'voltage' | 'loading';
  }>>([]);
  const [runStatus, setRunStatus] = useState<Record<string, string>>({});
  const [pollError, setPollError] = useState<ErrorCopy | null>(null);
  const [pollNonce, setPollNonce] = useState(0);
  const [effectiveTimestepMinutes, setEffectiveTimestepMinutes] = useState<number | undefined>();

  const onError = (copy: ErrorCopy) =>
    addToast({ type: 'error', title: copy.title, duration: 6000 });

  const scenarioRegion = useAsyncRegion<ScenarioConfig>(
    () => api.getScenario(scenarioId as string),
    {
      regionKey: 'comparison-scenario',
      errorCopy: COMPARISON_ERROR,
      deps: [scenarioId],
      onError,
    },
  );

  const runsRegion = useAsyncRegion<{ runs: Record<string, string> }>(
    async () => {
      // Four strategies on THIS config, same seed: start/reuse the runs and
      // return their ids. Nothing is estimated — a run that has not finished
      // stays 'pending' and its failure reason is shown.
      const kickoff = await api.startStrategyComparison(scenarioId as string, { max_steps: 24 });
      return { runs: kickoff.runs || {} };
    },
    {
      regionKey: 'comparison-runs',
      errorCopy: COMPARISON_ERROR,
      isEmpty: (result) => Object.keys(result.runs).length === 0,
      deps: [scenarioId],
      onError,
    },
  );

  const config = scenarioRegion.data ?? null;
  const runIds = runsRegion.data?.runs;

  // Poll each run to a terminal state. The rows stay visible while they run,
  // and a failed poll keeps the rows and shows a compact notice.
  useEffect(() => {
    if (!runIds || !config) return;
    const entries = Object.entries(runIds);
    if (entries.length === 0) return;

    let active = true;
    setPollError(null);

    const poll = async () => {
      const deadline = Date.now() + 120_000;
      while (active && Date.now() < deadline) {
        try {
          const results = await Promise.all(
            entries.map(async ([controller, runId]) => {
              const run = await api.getSimulationRun(runId);
              return [controller, run] as [string, any];
            }),
          );
          if (!active) return;

          const data: Record<string, any> = {};
          const statuses: Record<string, string> = {};
          // Effective timestep (dataset resolution) may differ from the
          // configured timestep_minutes; all strategies share the same
          // scenario so it is identical across runs.
          let effective = config.timestep_minutes;
          for (const [, r] of results) {
            const rc = (r as any)?.scenario_config;
            if (rc?.effective_timestep_minutes) {
              effective = rc.effective_timestep_minutes;
              break;
            }
          }
          setEffectiveTimestepMinutes(effective);

          for (const [controller, run] of results) {
            statuses[controller] = run.status;
            const energy = run.energy_metrics || {};
            const grid = run.grid_metrics || {};
            data[controller] = {
              total_cost: energy.total_cost,
              carbon_emissions_kg: energy.carbon_emissions_kg,
              grid_import_kwh: energy.grid_import_kwh,
              grid_export_kwh: energy.grid_export_kwh,
              peak_demand_kw: energy.peak_demand_kw,
              import_limit_kw: config.community_import_limit_kw,
              export_limit_kw: config.community_export_limit_kw,
              voltage_violations_count: grid.voltage_violations_count,
              max_voltage_pu: grid.max_voltage_pu,
              power_flow_converged:
                (grid.power_flow_convergence_rate ?? 0) >= 1.0
                  ? true
                  : grid.power_flow_convergence_rate != null
                    ? false
                    : undefined,
              run_id: run.run_id,
              config_hash: run.config_hash,
              random_seed: run.random_seed,
              scenario_id: run.scenario_id,
              end_time: run.end_time,
              status:
                run.status === 'completed'
                  ? 'completed'
                  : run.status === 'failed'
                    ? 'failed'
                    : 'pending',
              fallback_steps: run.controller_fallback_steps,
              fallback_reason: run.controller_fallback_reason,
              effective_timestep_minutes: effective,
            };
          }
          setStrategyData(data);
          setRunStatus(statuses);

          const viol: Array<any> = [];
          for (const [controller, run] of results) {
            const grid = run.grid_metrics || {};
            if ((grid.voltage_violations_count || 0) > 0) {
              viol.push({
                element: `${controller} voltage excursion`,
                elementType: 'voltage',
                value: Math.round((grid.max_voltage_pu || 1) * 10000) / 10000,
                limit: 1.05,
                type: 'voltage',
              });
            }
          }
          setViolations(viol);

          if (results.every(([, run]) => ['completed', 'failed'].includes(run.status))) break;
        } catch (error) {
          console.error('Failed to poll strategy comparison runs:', error);
          if (active) setPollError(COMPARISON_ERROR);
          break;
        }
        await new Promise((r) => setTimeout(r, 2000));
      }
    };

    poll();
    return () => {
      active = false;
    };
  }, [runIds, config, pollNonce]);

  const comparisonRows = useMemo<ComparisonRow[]>(
    () =>
      STRATEGY_KEYS.map((key) => {
        const data = strategyData[key];
        return {
          key,
          name: STRATEGY_NAMES[key] ?? key,
          status: (data?.status ?? 'pending') as ComparisonRow['status'],
          total_cost: data?.total_cost,
          carbon_emissions_kg: data?.carbon_emissions_kg,
          grid_import_kwh: data?.grid_import_kwh,
          grid_export_kwh: data?.grid_export_kwh,
          peak_demand_kw: data?.peak_demand_kw,
          import_limit_kw: data?.import_limit_kw,
          export_limit_kw: data?.export_limit_kw,
          voltage_violations_count: data?.voltage_violations_count,
          max_voltage_pu: data?.max_voltage_pu,
          run_id: data?.run_id,
          failure_reason: data?.fallback_reason,
        };
      }),
    [strategyData],
  );

  /** Every strategy runs the same scenario config and seed; the per-strategy
   *  config_hash differs by design (it includes controller_type). */
  const sharedConfig = useMemo(() => {
    const seeds = new Set(
      STRATEGY_KEYS.map((key) => strategyData[key]?.random_seed).filter((seed) => seed !== undefined),
    );
    const scenarios = new Set(
      STRATEGY_KEYS.map((key) => strategyData[key]?.scenario_id).filter(Boolean),
    );
    const hashes = new Set(
      STRATEGY_KEYS.map((key) => strategyData[key]?.config_hash).filter(Boolean),
    );
    return {
      sameSeed: seeds.size <= 1,
      sameScenario: scenarios.size <= 1,
      hashCount: hashes.size,
    };
  }, [strategyData]);

  /** The live feed follows a strategy run that has not finished yet. */
  const liveRunId = useMemo(() => {
    for (const [controller, status] of Object.entries(runStatus)) {
      if (status === 'running' || status === 'pending') {
        return runIds?.[controller];
      }
    }
    return undefined;
  }, [runStatus, runIds]);

  const reloadAll = () => {
    scenarioRegion.reload();
    runsRegion.reload();
  };

  // The canonical error sentence appears once on the page: the scenario
  // region owns it, the runs region only takes over when the scenario loaded.
  const errorRegion =
    scenarioRegion.status === 'error'
      ? 'scenario'
      : runsRegion.status === 'error'
        ? 'runs'
        : null;

  const showEmpty = errorRegion === null && runsRegion.status === 'empty';

  return (
    <div className="h-full flex flex-col">
      <StaleDataBanner runId={liveRunId} enabled={Boolean(liveRunId)} />

      <div className="p-4 border-b border-border/30 bg-surface/50">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <button
              onClick={() => navigate('/scenarios')}
              className="btn-ghost p-2"
              aria-label="Back to scenarios"
            >
              <span className="text-text-muted" aria-hidden="true">←</span>
            </button>
            <div>
              <h1 className="font-display font-semibold text-heading-1 text-text">Strategy Comparison</h1>
              <p className="text-caption text-text-muted">
                Same community config, four strategies side by side
              </p>
              {effectiveTimestepMinutes !== undefined &&
              config &&
              effectiveTimestepMinutes !== (config.timestep_minutes ?? 15) ? (
                <p className="text-caption text-violation mt-1">
                  Dataset resolution {effectiveTimestepMinutes} min{' '}
                  {config.timestep_minutes !== undefined &&
                    config.timestep_minutes !== effectiveTimestepMinutes &&
                    `(configured ${config.timestep_minutes} min)`}
                </p>
              ) : null}
              {Object.keys(runStatus).length > 0 && (
                <p className="text-caption text-text-muted mt-1">
                  {Object.entries(runStatus)
                    .map(([c, st]) => `${STRATEGY_NAMES[c] ?? c}: ${st}`)
                    .join(' · ')}
                </p>
              )}
            </div>
          </div>
        </div>
      </div>

      <div className="flex-1 overflow-auto p-4 flex flex-col gap-4">
        {errorRegion && (
          <div className="glass-card p-6 flex flex-col gap-3">
            <p className="text-body text-text">{COMPARISON_ERROR.title}</p>
            <p className="text-caption text-text-muted">{COMPARISON_ERROR.nextStep}</p>
            <div>
              <button className="btn btn-primary px-4 py-2 text-body-sm" onClick={reloadAll}>
                Retry
              </button>
            </div>
          </div>
        )}

        {showEmpty && (
          <div className="glass-card p-8 flex flex-col items-center gap-3 text-center">
            <p className="text-body text-text max-w-md">{COMPARISON_EMPTY.title}</p>
            <p className="text-caption text-text-muted max-w-md">{COMPARISON_EMPTY.description}</p>
            <button
              className="btn btn-primary px-4 py-2 text-body-sm"
              onClick={() => runsRegion.reload()}
            >
              Run strategies
            </button>
          </div>
        )}

        {!errorRegion && !showEmpty && (
          <>
            <AsyncRegion
              status={scenarioRegion.status}
              loadingLabel="Loading scenario configuration…"
              error={COMPARISON_ERROR}
              compactError
              onRetry={scenarioRegion.reload}
            >
              {config ? (
                <>
                  {pollError && (
                    <InlineErrorNotice
                      copy={pollError}
                      onRetry={() => setPollNonce((n) => n + 1)}
                    />
                  )}
                  <ComparisonMatrix rows={comparisonRows} />

                  <Provenance
                    fields={[
                      {
                        label: 'scenario_id',
                        value: scenarioId,
                        copyable: true,
                        href: scenarioId ? `/scenarios/${scenarioId}` : undefined,
                      },
                      { label: 'seed', value: strategyData[STRATEGY_KEYS[0]]?.random_seed },
                      {
                        label: 'controller / strategy',
                        value: STRATEGY_KEYS.map((key) => STRATEGY_NAMES[key] ?? key).join(', '),
                      },
                      {
                        label: 'config_hash',
                        value:
                          sharedConfig.hashCount > 0
                            ? `${sharedConfig.hashCount} hashes (one per strategy, includes controller)`
                            : undefined,
                      },
                      { label: 'CityLearn version', value: undefined },
                      { label: 'provider · model', value: undefined },
                      { label: 'weather / dataset', value: undefined },
                      { label: 'grid model', value: undefined },
                      { label: 'generated_at', value: strategyData[STRATEGY_KEYS[0]]?.end_time },
                      { label: 'app version · commit', value: undefined },
                    ]}
                  />

                  {sharedConfig.sameScenario && sharedConfig.sameSeed ? (
                    <p className="text-caption text-text-muted">
                      All four strategies ran on the same scenario config and seed. The per-strategy
                      config_hash differs by design because it includes the controller type.
                    </p>
                  ) : null}

                  <StrategyComparison
                    config={config}
                    strategyData={strategyData}
                    violations={violations}
                    effectiveTimestepMinutes={effectiveTimestepMinutes}
                  />
                </>
              ) : null}
            </AsyncRegion>
          </>
        )}
      </div>
    </div>
  );
}
