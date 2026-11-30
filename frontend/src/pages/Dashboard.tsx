import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api/client';
import type { SimulationRun } from '../api/types';
import { KpiCard, type KpiDelta } from '../components/ui/KpiCard';
import { Button } from '../components/ui/Button';
import {
  AsyncRegion,
  CardSkeleton,
  TableSkeleton,
  type ErrorCopy,
} from '../components/ui/AsyncStates';
import { StaleDataBanner } from '../components/ui/StaleDataBanner';
import { ToastProvider } from '../components/ui/Toast';
import { useToast } from '../hooks';
import { useAsyncRegion } from '../hooks/useAsyncRegion';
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
 *
 * The page owns two independent data regions (Stage 1 content spec §1.1):
 *  - `summary` — the KPI strip and the grid-status card;
 *  - `queue`   — the run table and its operator filters.
 * Each region loads on its own, so a failure in one of them never blanks the
 * other one. The canonical Run Center error sentence is shown once: the queue
 * owns the page-level error state, the summary shows a compact notice when it
 * fails on its own.
 */

const STRATEGY_LABEL: Record<string, string> = {
  rule_based: 'Rule-based',
  mpc: 'MPC',
  centralized: 'Centralized',
  multi_agent: 'Multi-agent',
  llm_agent: 'LLM agent',
};

const RUN_CENTER_ERROR: ErrorCopy = {
  title: 'Could not load runs. The API is unreachable.',
  nextStep: 'Check that the simulation API is reachable, then retry.',
};

const RUN_CENTER_EMPTY = {
  title: 'No runs yet. Describe your energy community in natural language to create the first one.',
  description: 'Every run, cost and grid metric on this page comes from the simulation API.',
};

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

/** Progress as a percentage, or undefined when the record does not say. */
function progressPercent(run: SimulationRun): number | undefined {
  if (typeof run.progress === 'number' && Number.isFinite(run.progress)) {
    // The backend stores a 0..1 fraction; tolerate a 0..100 value too.
    const percent = run.progress <= 1 ? run.progress * 100 : run.progress;
    return Math.max(0, Math.min(100, percent));
  }
  if (run.total_steps && typeof run.current_step === 'number') {
    return Math.max(0, Math.min(100, (run.current_step / run.total_steps) * 100));
  }
  return undefined;
}

const STATUS_FILTERS: Array<{ value: string; label: string }> = [
  { value: 'all', label: 'All statuses' },
  { value: 'completed', label: 'Completed' },
  { value: 'running', label: 'Running' },
  { value: 'failed', label: 'Failed' },
  { value: 'pending', label: 'Queued' },
];

export default function Dashboard() {
  return (
    <ToastProvider>
      <RunCenter />
    </ToastProvider>
  );
}

function RunCenter() {
  const { addToast } = useToast();

  // Operator-console filters (Stage 1 content spec §2.1).
  const [statusFilter, setStatusFilter] = useState('all');
  const [strategyFilter, setStrategyFilter] = useState('all');
  const [scenarioFilter, setScenarioFilter] = useState('all');

  const onError = (copy: ErrorCopy) =>
    addToast({ type: 'error', title: copy.title, duration: 6000 });

  // Two independent regions, two independent requests: the summary must keep
  // working when the queue request fails, and the other way round.
  const summaryRegion = useAsyncRegion<SimulationRun[]>(() => api.getRuns(), {
    regionKey: 'run-center-summary',
    errorCopy: RUN_CENTER_ERROR,
    // The empty state belongs to the queue region, which owns the page-level
    // message; an empty list here simply means "no metrics to show".
    isEmpty: () => false,
    onError,
  });

  const queueRegion = useAsyncRegion<SimulationRun[]>(() => api.getRuns(), {
    regionKey: 'run-center-queue',
    errorCopy: RUN_CENTER_ERROR,
    isEmpty: (list) => list.length === 0,
    onError,
  });

  const sortedRuns = useMemo(
    () => [...(queueRegion.data ?? [])].sort((a, b) => runTimestamp(b) - runTimestamp(a)),
    [queueRegion.data],
  );
  const summaryRuns = useMemo(
    () => [...(summaryRegion.data ?? [])].sort((a, b) => runTimestamp(b) - runTimestamp(a)),
    [summaryRegion.data],
  );

  const completedRuns = useMemo(() => summaryRuns.filter(isComplete), [summaryRuns]);
  const latest = completedRuns[0];
  const previous = completedRuns[1];

  /** The strategy and scenario options come from the records themselves. */
  const strategyOptions = useMemo(() => {
    const values = new Map<string, string>();
    for (const run of sortedRuns) {
      if (run.controller_type && !values.has(run.controller_type)) {
        values.set(run.controller_type, strategyLabel(run.controller_type));
      }
    }
    return [...values.entries()];
  }, [sortedRuns]);

  const scenarioOptions = useMemo(() => {
    const values = new Set<string>();
    for (const run of sortedRuns) {
      if (run.scenario_id) values.add(run.scenario_id);
    }
    return [...values].sort();
  }, [sortedRuns]);

  const filteredRuns = useMemo(
    () =>
      sortedRuns.filter((run) => {
        if (statusFilter === 'pending') {
          if (run.status !== 'pending' && run.status !== 'running') return false;
        } else if (statusFilter !== 'all' && run.status !== statusFilter) {
          return false;
        }
        if (strategyFilter !== 'all' && run.controller_type !== strategyFilter) return false;
        if (scenarioFilter !== 'all' && run.scenario_id !== scenarioFilter) return false;
        return true;
      }),
    [sortedRuns, statusFilter, strategyFilter, scenarioFilter],
  );

  const filtersActive =
    statusFilter !== 'all' || strategyFilter !== 'all' || scenarioFilter !== 'all';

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

  /** The live feed follows the most recent run that is still running. */
  const liveRunId = useMemo(() => {
    const running = sortedRuns.find((run) => run.status === 'running');
    return running?.run_id;
  }, [sortedRuns]);

  const reloadAll = () => {
    summaryRegion.reload();
    queueRegion.reload();
  };

  // The page-level empty and error states belong to the queue region, so the
  // canonical sentence appears exactly once on the page.
  const pageState = queueRegion.status;
  const showPageState = pageState === 'empty' || pageState === 'error';

  return (
    <div className="page flex flex-col gap-6">
      <StaleDataBanner runId={liveRunId} enabled={Boolean(liveRunId)} />

      <div className="page-header">
        <div>
          <h1>Run Center</h1>
          <p>Live runs, cost and grid status from the simulation API</p>
        </div>
        <div className="flex gap-2">
          <Button variant="secondary" size="sm" onClick={reloadAll}>
            Refresh
          </Button>
          <Link to="/scenarios/generate" className="btn btn-primary px-4 py-2 text-body-sm">
            Generate a scenario
          </Link>
        </div>
      </div>

      {pageState === 'empty' && (
        <div className="glass-card p-8 flex flex-col items-center gap-3 text-center">
          <p className="text-body text-text max-w-md">{RUN_CENTER_EMPTY.title}</p>
          <p className="text-caption text-text-muted max-w-md">{RUN_CENTER_EMPTY.description}</p>
          <Link to="/scenarios/generate" className="btn btn-primary px-4 py-2 text-body-sm">
            Generate a scenario
          </Link>
        </div>
      )}

      {pageState === 'error' && (
        <div className="glass-card p-6 flex flex-col gap-3">
          <p className="text-body text-text">{RUN_CENTER_ERROR.title}</p>
          <p className="text-caption text-text-muted">{RUN_CENTER_ERROR.nextStep}</p>
          <div>
            <Button variant="primary" size="sm" onClick={reloadAll}>
              Retry
            </Button>
          </div>
        </div>
      )}

      {!showPageState && (
        <>
          {/* Region 1 — KPI strip and grid status. */}
          <AsyncRegion
            status={summaryRegion.status === 'slow' && pageState !== 'slow' ? 'slow' : summaryRegion.status}
            loadingLabel="Loading runs…"
            loading={<CardSkeleton count={4} />}
            error={RUN_CENTER_ERROR}
            compactError
            onRetry={summaryRegion.reload}
            className="flex flex-col gap-6"
          >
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
                            style={{
                              width: `${item.ratio !== undefined ? Math.max(0, Math.min(100, item.ratio)) : 0}%`,
                            }}
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                </section>
              </>
          </AsyncRegion>

          {/* Region 2 — the run queue with its operator filters. */}
          <section className="glass-card p-4" aria-label="Run queue">
            <div className="flex items-center justify-between mb-4 flex-wrap gap-3">
              <h2 className="text-body-lg font-display text-text">Runs</h2>
              <Link to="/experiments" className="text-caption text-sun hover:underline">
                View all
              </Link>
            </div>

            <AsyncRegion
              status={queueRegion.status}
              loadingLabel="Loading runs…"
              loading={<TableSkeleton rows={5} cols={9} />}
              error={RUN_CENTER_ERROR}
              onRetry={queueRegion.reload}
            >
              <>
                {/* Operator console: filter the queue by status, strategy and scenario. */}
                <div className="flex flex-wrap items-end gap-3 mb-4">
                  <div className="flex flex-col gap-1">
                    <label htmlFor="filter-status" className="text-caption text-text-muted">
                      Status
                    </label>
                    <select
                      id="filter-status"
                      value={statusFilter}
                      onChange={(event) => setStatusFilter(event.target.value)}
                      className="input w-auto py-1.5 text-body-sm"
                    >
                      {STATUS_FILTERS.map((option) => (
                        <option key={option.value} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="flex flex-col gap-1">
                    <label htmlFor="filter-strategy" className="text-caption text-text-muted">
                      Strategy
                    </label>
                    <select
                      id="filter-strategy"
                      value={strategyFilter}
                      onChange={(event) => setStrategyFilter(event.target.value)}
                      className="input w-auto py-1.5 text-body-sm"
                    >
                      <option value="all">All strategies</option>
                      {strategyOptions.map(([value, label]) => (
                        <option key={value} value={value}>
                          {label}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="flex flex-col gap-1">
                    <label htmlFor="filter-scenario" className="text-caption text-text-muted">
                      Scenario
                    </label>
                    <select
                      id="filter-scenario"
                      value={scenarioFilter}
                      onChange={(event) => setScenarioFilter(event.target.value)}
                      className="input w-auto py-1.5 text-body-sm"
                    >
                      <option value="all">All scenarios</option>
                      {scenarioOptions.map((value) => (
                        <option key={value} value={value}>
                          {value}
                        </option>
                      ))}
                    </select>
                  </div>
                  {filtersActive ? (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => {
                        setStatusFilter('all');
                        setStrategyFilter('all');
                        setScenarioFilter('all');
                      }}
                    >
                      Clear filters
                    </Button>
                  ) : null}
                  <p className="text-caption text-text-muted ml-auto" aria-live="polite">
                    Showing {filteredRuns.length} of {sortedRuns.length} runs
                  </p>
                </div>

                <div className="overflow-x-auto">
                  <table className="w-full text-left">
                    <caption className="sr-only">
                      Simulation runs, newest first, with status, progress and recorded metrics
                    </caption>
                    <thead>
                      <tr className="text-caption text-text-muted">
                        <th scope="col" className="py-2 pr-4">Run ID</th>
                        <th scope="col" className="py-2 pr-4">Scenario</th>
                        <th scope="col" className="py-2 pr-4">Strategy</th>
                        <th scope="col" className="py-2 pr-4">Status</th>
                        <th scope="col" className="py-2 pr-4">Progress</th>
                        <th scope="col" className="py-2 pr-4">Started</th>
                        <th scope="col" className="py-2 pr-4">Duration</th>
                        <th scope="col" className="py-2 pr-4 text-right">Cost</th>
                        <th scope="col" className="py-2 text-right">Violations</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredRuns.map((run) => {
                        const progress = progressPercent(run);
                        const violations = run.grid_metrics?.voltage_violations_count;
                        return (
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
                            <td className="py-2 pr-4">
                              <Link
                                to={`/comparison/strategy/${run.scenario_id}`}
                                className="badge badge-info hover:underline"
                              >
                                {strategyLabel(run.controller_type)}
                              </Link>
                            </td>
                            <td className="py-2 pr-4">
                              <span className={`badge ${statusTone(run.status)}`}>
                                {statusLabel(run.status)}
                              </span>
                            </td>
                            <td className="py-2 pr-4">
                              {progress === undefined ? (
                                <span className="text-text-muted">{NO_RECORD}</span>
                              ) : (
                                <span className="flex items-center gap-2">
                                  <span className="font-mono">{Math.round(progress)}%</span>
                                  <span
                                    role="progressbar"
                                    aria-valuenow={Math.round(progress)}
                                    aria-valuemin={0}
                                    aria-valuemax={100}
                                    aria-label={`Progress of run ${run.run_id}`}
                                    className="h-1.5 w-16 rounded bg-surface-2 overflow-hidden"
                                  >
                                    <span
                                      className="block h-full bg-sun"
                                      style={{ width: `${progress}%` }}
                                    />
                                  </span>
                                </span>
                              )}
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
                              {violations === undefined ? (
                                NO_RECORD
                              ) : violations > 0 ? (
                                <span className="text-violation">↯ {formatCount(violations)}</span>
                              ) : (
                                formatCount(violations)
                              )}
                            </td>
                          </tr>
                        );
                      })}
                      {filteredRuns.length === 0 ? (
                        <tr>
                          <td colSpan={9} className="py-6 text-center text-text-muted">
                            {filtersActive ? 'No runs match the current filters.' : 'No runs yet.'}
                          </td>
                        </tr>
                      ) : null}
                    </tbody>
                  </table>
                </div>
              </>
            </AsyncRegion>
          </section>
        </>
      )}
    </div>
  );
}
