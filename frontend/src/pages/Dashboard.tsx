import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api/client';
import type { SimulationRun } from '../api/types';
import { KpiCard, type KpiDelta } from '../components/ui/KpiCard';
import { Button } from '../components/ui/Button';
import {
  NO_RECORD,
  formatCarbon,
  formatClockTime,
  formatCount,
  formatCost,
  formatDelta,
  formatDuration,
  formatMwh,
  formatPercent,
  formatPercentChange,
  formatPu,
  formatRelativeTime,
} from '../utils/format';

/**
 * Run Center (Stage 1 replacement for the old fixture Dashboard).
 *
 * Every number on this page comes from `GET /api/simulations`. There is no
 * hard-coded sample data: a missing metric reads `no record`, an empty
 * backend reads as the canonical empty state, and a failed request reads as
 * the canonical error state (Product Design Lead, Stage 1 content spec §1–§2).
 */

type LoadState = 'loading' | 'slow' | 'success' | 'empty' | 'error';

const STRATEGY_LABEL: Record<string, string> = {
  rule_based: 'Rule-based',
  mpc: 'MPC',
  centralized: 'Centralized',
  multi_agent: 'Multi-agent',
  llm_agent: 'LLM agent',
};

const SLOW_AFTER_MS = 10_000;

function strategyLabel(controllerType?: string): string {
  if (!controllerType) return NO_RECORD;
  return STRATEGY_LABEL[controllerType] ?? controllerType;
}

function runTimestamp(run: SimulationRun): number {
  const parsed = Date.parse(run.end_time || run.start_time || '');
  return Number.isNaN(parsed) ? 0 : parsed;
}

function isComplete(run: SimulationRun): boolean {
  return run.status === 'completed';
}

function statusTone(status?: string): string {
  switch (status) {
    case 'completed':
      return 'badge-energy';
    case 'running':
      return 'badge-sun';
    case 'failed':
    case 'cancelled':
      return 'badge-violation';
    default:
      return 'badge-info';
  }
}

function statusLabel(status?: string): string {
  switch (status) {
    case 'completed':
      return '✓ completed';
    case 'running':
      return '◐ running';
    case 'failed':
      return '↯ failed';
    case 'cancelled':
      return '— cancelled';
    case 'pending':
      return '— queued';
    default:
      return NO_RECORD;
  }
}

/** Δ against the previous completed run; direction follows business valence. */
function deltaAgainstPrevious(
  current: number | null | undefined,
  previous: number | null | undefined,
  options: { percent?: boolean; higherIsBetter: boolean; unit?: string },
): KpiDelta | null {
  if (current === null || current === undefined) return null;
  if (previous === null || previous === undefined) {
    return { value: null, display: undefined, valence: 'neutral', baselineLabel: 'previous run' };
  }
  const change = current - previous;
  const display = options.percent
    ? formatPercentChange(current, previous)
    : formatDelta(change, options.unit ?? '');
  const valence =
    change === 0 ? 'neutral' : change > 0 === options.higherIsBetter ? 'positive' : 'negative';
  return {
    value: change,
    display,
    valence,
    baselineLabel: 'previous run',
  };
}

export default function Dashboard() {
  const [runs, setRuns] = useState<SimulationRun[]>([]);
  const [state, setState] = useState<LoadState>('loading');
  const [reloadToken, setReloadToken] = useState(0);

  const loadToken = reloadToken;

  useEffect(() => {
    let cancelled = false;
    setState('loading');
    const slowTimer = setTimeout(
      () => setState((current) => (current === 'loading' ? 'slow' : current)),
      SLOW_AFTER_MS,
    );
    api
      .getRuns()
      .then((list) => {
        if (cancelled) return;
        const safeList = Array.isArray(list) ? list : [];
        setRuns(safeList);
        setState(safeList.length > 0 ? 'success' : 'empty');
      })
      .catch(() => {
        if (!cancelled) setState('error');
      })
      .finally(() => clearTimeout(slowTimer));
    return () => {
      cancelled = true;
      clearTimeout(slowTimer);
    };
  }, [loadToken]);

  const sortedRuns = useMemo(
    () => [...runs].sort((a, b) => runTimestamp(b) - runTimestamp(a)),
    [runs],
  );
  const completedRuns = useMemo(() => sortedRuns.filter(isComplete), [sortedRuns]);
  const latest = completedRuns[0];
  const previous = completedRuns[1];

  const latestEnergy = latest?.energy_metrics;
  const previousEnergy = previous?.energy_metrics;

  const costDelta = useMemo(
    () =>
      deltaAgainstPrevious(latestEnergy?.total_cost, previousEnergy?.total_cost, {
        percent: true,
        higherIsBetter: false,
      }),
    [latestEnergy?.total_cost, previousEnergy?.total_cost],
  );

  const energyTraded = (m?: SimulationRun['energy_metrics']) =>
    m ? m.grid_import_kwh + m.grid_export_kwh : undefined;

  const energyDelta = useMemo(
    () =>
      deltaAgainstPrevious(energyTraded(latestEnergy), energyTraded(previousEnergy), {
        percent: true,
        higherIsBetter: true,
      }),
    [latestEnergy, previousEnergy],
  );

  const carbonDelta = useMemo(
    () =>
      deltaAgainstPrevious(latestEnergy?.carbon_emissions_kg, previousEnergy?.carbon_emissions_kg, {
        higherIsBetter: false,
        unit: ' kg CO₂',
      }),
    [latestEnergy?.carbon_emissions_kg, previousEnergy?.carbon_emissions_kg],
  );

  const violationDelta = useMemo(
    () =>
      deltaAgainstPrevious(
        latest?.grid_metrics?.voltage_violations_count,
        previous?.grid_metrics?.voltage_violations_count,
        { higherIsBetter: false },
      ),
    [latest?.grid_metrics?.voltage_violations_count, previous?.grid_metrics?.voltage_violations_count],
  );

  const grid = latest?.grid_metrics;

  return (
    <div className="page flex flex-col gap-6">
      <div className="page-header">
        <div>
          <h1>Run Center</h1>
          <p>Live runs, cost and grid status from the simulation API</p>
        </div>
        <div className="flex gap-2">
          <Button variant="secondary" size="sm" onClick={() => setReloadToken((n) => n + 1)}>
            Refresh
          </Button>
          <Link to="/scenarios/generate" className="btn btn-primary px-4 py-2 text-body-sm">
            Generate a scenario
          </Link>
        </div>
      </div>

      {(state === 'loading' || state === 'slow') && (
        <div className="glass-card p-6 flex items-center gap-3" role="status" aria-live="polite">
          <span className="w-2 h-2 rounded-full bg-sun animate-pulse" aria-hidden="true" />
          <p className="text-body">
            {state === 'slow'
              ? 'Still loading — this is taking longer than expected.'
              : 'Loading runs…'}
          </p>
          {state === 'slow' && (
            <Button variant="secondary" size="sm" onClick={() => setReloadToken((n) => n + 1)}>
              Retry
            </Button>
          )}
        </div>
      )}

      {state === 'error' && (
        <div className="glass-card p-6 flex flex-col gap-3" role="alert">
          <p className="text-body text-text">Could not load runs. The API is unreachable.</p>
          <div>
            <Button variant="primary" size="sm" onClick={() => setReloadToken((n) => n + 1)}>
              Retry
            </Button>
          </div>
        </div>
      )}

      {state === 'empty' && (
        <div className="glass-card p-8 flex flex-col items-center gap-3 text-center">
          <p className="text-body text-text max-w-md">
            No runs yet. Describe your energy community in natural language to create the first one.
          </p>
          <Link to="/scenarios/generate" className="btn btn-primary px-4 py-2 text-body-sm">
            Generate a scenario
          </Link>
        </div>
      )}

      {state === 'success' && (
        <>
          <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4" aria-label="Key metrics">
            <KpiCard
              label="Total cost"
              value={formatCost(latestEnergy?.total_cost)}
              delta={costDelta}
              href={latest ? `/runs/${latest.run_id}/report` : undefined}
            />
            <KpiCard
              label="Energy traded"
              value={formatMwh(energyTraded(latestEnergy))}
              delta={energyDelta}
              href={latest ? `/runs/${latest.run_id}/report` : undefined}
            />
            <KpiCard
              label="Carbon"
              value={formatCarbon(latestEnergy?.carbon_emissions_kg)}
              delta={carbonDelta}
              href={latest ? `/runs/${latest.run_id}/report` : undefined}
            />
            <KpiCard
              label="Grid violations"
              value={
                latest?.grid_metrics
                  ? `${formatCount(latest.grid_metrics.voltage_violations_count)} · max ${formatPu(
                      latest.grid_metrics.max_voltage_pu,
                    )}`
                  : NO_RECORD
              }
              delta={violationDelta}
              href="/network"
            />
          </section>

          <section className="glass-card p-4" aria-label="Grid status">
            <div className="flex items-center justify-between mb-4">
              <h2 className="text-body-lg font-display text-text">Grid status</h2>
              <span className="text-caption text-text-muted">
                {latest ? `Latest completed run · ${latest.run_id}` : NO_RECORD}
              </span>
            </div>
            <div className="grid gap-4 sm:grid-cols-3">
              {[
                {
                  label: 'Voltage',
                  value: formatPu(grid?.max_voltage_pu),
                  ratio:
                    grid?.max_voltage_pu !== undefined
                      ? Math.min(100, (grid.max_voltage_pu / 1.1) * 100)
                      : undefined,
                },
                {
                  label: 'Line loading',
                  value: formatPercent(grid?.max_line_loading_pct),
                  ratio: grid?.max_line_loading_pct,
                },
                {
                  label: 'Transformer',
                  value: formatPercent(grid?.max_transformer_loading_pct),
                  ratio: grid?.max_transformer_loading_pct,
                },
              ].map((item) => (
                <div key={item.label} className="flex flex-col gap-1">
                  <span className="text-caption text-text-muted">{item.label}</span>
                  <span className="font-display text-display-m text-text">{item.value}</span>
                  <div className="h-1.5 rounded bg-surface-2 overflow-hidden" aria-hidden="true">
                    <div
                      className="h-full bg-sun"
                      style={{ width: `${item.ratio !== undefined ? Math.max(0, Math.min(100, item.ratio)) : 0}%` }}
                    />
                  </div>
                </div>
              ))}
            </div>
          </section>

          <section className="glass-card p-4" aria-label="Run queue">
            <div className="flex items-center justify-between mb-4">
              <h2 className="text-body-lg font-display text-text">Runs</h2>
              <Link to="/experiments" className="text-caption text-sun hover:underline">
                View all
              </Link>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left">
                <thead>
                  <tr className="text-caption text-text-muted">
                    <th scope="col" className="py-2 pr-4">Run ID</th>
                    <th scope="col" className="py-2 pr-4">Scenario</th>
                    <th scope="col" className="py-2 pr-4">Strategy</th>
                    <th scope="col" className="py-2 pr-4">Status</th>
                    <th scope="col" className="py-2 pr-4">Started</th>
                    <th scope="col" className="py-2 pr-4">Duration</th>
                    <th scope="col" className="py-2 pr-4 text-right">Cost</th>
                    <th scope="col" className="py-2 text-right">Violations</th>
                  </tr>
                </thead>
                <tbody>
                  {sortedRuns.map((run) => (
                    <tr key={run.run_id} className="border-t border-border-subtle text-body-sm">
                      <td className="py-2 pr-4">
                        <Link to={`/runs/${run.run_id}/report`} className="font-mono text-sun hover:underline">
                          {run.run_id}
                        </Link>
                      </td>
                      <td className="py-2 pr-4">
                        <Link to={`/scenarios/${run.scenario_id}`} className="hover:underline">
                          {run.scenario_id}
                        </Link>
                      </td>
                      <td className="py-2 pr-4">{strategyLabel(run.controller_type)}</td>
                      <td className="py-2 pr-4">
                        <span className={`badge ${statusTone(run.status)}`}>{statusLabel(run.status)}</span>
                      </td>
                      <td className="py-2 pr-4" title={formatClockTime(run.start_time)}>
                        {formatRelativeTime(run.start_time)}
                      </td>
                      <td className="py-2 pr-4 font-mono">
                        {formatDuration(run.start_time, run.end_time)}
                      </td>
                      <td className="py-2 pr-4 text-right font-mono">
                        {run.energy_metrics ? formatCost(run.energy_metrics.total_cost) : NO_RECORD}
                      </td>
                      <td className="py-2 text-right font-mono">
                        {run.grid_metrics
                          ? formatCount(run.grid_metrics.voltage_violations_count)
                          : NO_RECORD}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </div>
  );
}
