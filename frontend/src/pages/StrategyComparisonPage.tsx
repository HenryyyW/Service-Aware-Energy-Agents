import { useEffect, useMemo, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { StrategyComparison } from '../components/comparison/StrategyComparison';
import { ComparisonMatrix, type ComparisonRow } from '../components/comparison/ComparisonMatrix';
import { Provenance } from '../components/ui/Provenance';
import { api } from '../api/client';
import type { ScenarioConfig } from '../api/types';

/** The four strategies of record (backend `STRATEGY_CONTROLLERS`). */
const STRATEGY_KEYS = ['rule_based', 'mpc', 'single_agent_rl', 'multi_agent_rl'] as const;
const STRATEGY_NAMES: Record<string, string> = {
  rule_based: 'Rule-based',
  mpc: 'MPC',
  single_agent_rl: 'Single-agent RL',
  multi_agent_rl: 'Multi-agent RL',
};

/**
 * Strategy Comparison Page
 *
 * Displays four strategy panels side by side on the same community config,
 * per spec docs/p2_strategy_comparison_design.md.
 *
 * Route: /comparison/strategy/:scenarioId
 *
 * Data source: probe corpus (probe_out_full16c) provides real scenario configs
 * and execution results. The frozen matrix record (83/67/0) provides comparison
 * numbers. Where a metric is not available, "no record" is shown per spec §6.
 */
export function StrategyComparisonPage() {
  const navigate = useNavigate();
  const { scenarioId } = useParams<{ scenarioId: string }>();
  const [config, setConfig] = useState<ScenarioConfig | null>(null);
  const [strategyData, setStrategyData] = useState<Record<string, any>>({});
  const [violations, setViolations] = useState<Array<{
    element: string;
    elementType: string;
    value: number;
    limit: number;
    type: 'voltage' | 'loading';
  }>>([]);

  const [runStatus, setRunStatus] = useState<Record<string, string>>({});
  const [runError, setRunError] = useState<string | null>(null);
  const [effectiveTimestepMinutes, setEffectiveTimestepMinutes] = useState<number | undefined>();

  useEffect(() => {
    if (!scenarioId) return;

    let active = true;
    const load = async () => {
      try {
        const scenario = await api.getScenario(scenarioId);
        if (active) setConfig(scenario);
        // Four strategies on THIS config, same seed: start/reuse the runs,
        // then poll each run to a terminal state (the lifecycle states the
        // panel shows). Nothing is estimated - a run that has not finished
        // stays 'pending' and the failure reason is shown.
        const kickoff = await api.startStrategyComparison(scenarioId, { max_steps: 24 });
        if (!active) return;
        const runs: Record<string, string> = kickoff.runs || {};
        setRunStatus(
          Object.fromEntries(
            Object.entries(kickoff.strategy_data || {}).map(([k, v]: [string, any]) => [
              k,
              v?.status || 'pending',
            ])
          )
        );
        const deadline = Date.now() + 120_000;
        while (active && Date.now() < deadline) {
          const entries = await Promise.all(
            Object.entries(runs).map(async ([controller, runId]) => {
              const run = await api.getSimulationRun(runId);
              return [controller, run] as [string, any];
            })
          );
          if (!active) return;
          const data: Record<string, any> = {};
          const statuses: Record<string, string> = {};
          // Effective timestep (dataset resolution) may differ from the
          // configured timestep_minutes; all strategies share the same scenario
          // so it is identical across runs.
          let effectiveTimestepMinutes = scenario.timestep_minutes;
          for (const [, r] of entries) {
            const rc = (r as any)?.scenario_config;
            if (rc?.effective_timestep_minutes) {
              effectiveTimestepMinutes = rc.effective_timestep_minutes;
              break;
            }
          }
          setEffectiveTimestepMinutes(effectiveTimestepMinutes);
          for (const [controller, run] of entries) {
            statuses[controller] = run.status;
            const energy = run.energy_metrics || {};
            const grid = run.grid_metrics || {};
            data[controller] = {
              total_cost: energy.total_cost,
              carbon_emissions_kg: energy.carbon_emissions_kg,
              grid_import_kwh: energy.grid_import_kwh,
              grid_export_kwh: energy.grid_export_kwh,
              peak_demand_kw: energy.peak_demand_kw,
              import_limit_kw: scenario.community_import_limit_kw,
              export_limit_kw: scenario.community_export_limit_kw,
              voltage_violations_count: grid.voltage_violations_count,
              max_voltage_pu: grid.max_voltage_pu,
              power_flow_converged:
                (grid.power_flow_convergence_rate ?? 0) >= 1.0 ? true : grid.power_flow_convergence_rate != null ? false : undefined,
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
              effective_timestep_minutes: effectiveTimestepMinutes,
            };
          }
          setStrategyData(data);
          setRunStatus(statuses);
          const viol: Array<any> = [];
          for (const [controller, run] of entries) {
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
          if (entries.every(([, run]) => ['completed', 'failed'].includes(run.status))) break;
          await new Promise((r) => setTimeout(r, 2000));
        }
      } catch (error: any) {
        // Canonical error copy (Stage 1 content spec §1.2): what happened, why,
        // and the next step. The raw API message stays in the console.
        console.error('Failed to load strategy comparison data:', error);
        if (active) setRunError('Could not load this scenario. The scenario service is unreachable.');
      }
    };

    load();
    return () => { active = false; };
  }, [scenarioId]);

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

  if (!config) {
    return (
      <div className="h-full flex flex-col p-4">
        <h1 className="font-display font-semibold text-heading-1 text-text">Strategy Comparison</h1>
        <p className="text-caption text-text-muted mt-2">Loading scenario configuration…</p>
      </div>
    );
  }

  return (
    <div className="h-full flex flex-col">
      <div className="p-4 border-b border-border/30 bg-surface/50">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <button
              onClick={() => navigate('/scenarios')}
              className="btn-ghost p-2"
              aria-label="Back to scenarios"
            >
              <span className="text-text-muted/60">←</span>
            </button>
            <div>
              <h1 className="font-display font-semibold text-heading-1 text-text">Strategy Comparison</h1>
              <p className="text-caption text-text-muted">
                Same community config, four strategies side by side
              </p>
              {effectiveTimestepMinutes !== undefined &&
              effectiveTimestepMinutes !== (config.timestep_minutes ?? 15) ? (
                <p className="text-caption text-violation mt-1">
                  Dataset resolution {effectiveTimestepMinutes} min{' '}
                  {config.timestep_minutes !== undefined &&
                    config.timestep_minutes !== effectiveTimestepMinutes &&
                    `(configured ${config.timestep_minutes} min)`}
                </p>
              ) : null}
              {runError && (
                <p className="text-caption text-violation mt-1" role="alert">
                  {runError} Retry the page — the runs are deduplicated by config and seed.
                </p>
              )}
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
      </div>
    </div>
  );
}
