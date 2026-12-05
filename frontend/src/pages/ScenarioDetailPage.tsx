import { useCallback, useEffect, useRef, useState } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { api } from '../api/client';
import type { ScenarioConfig } from '../api/types';
import { Button } from '../components/ui/Button';

type RunState = {
  run_id: string;
  status: 'pending' | 'running' | 'completed' | 'failed' | 'cancelled';
  stage?: string | null;
  progress?: number;
  eta_seconds?: number | null;
  outcome_sentence?: string | null;
  error?: string | null;
  controller_type?: string;
  evCompletionRate?: number | null;
  avgEvSocAtDeparture?: number | null;
  effective_timestep_minutes?: number | null;
};

const STATUS_COPY: Record<string, { glyph: string; label: string }> = {
  pending: { glyph: '…', label: 'Queued' },
  running: { glyph: '▶', label: 'Running' },
  completed: { glyph: '✓', label: 'Completed' },
  failed: { glyph: '✗', label: 'Failed' },
  cancelled: { glyph: '■', label: 'Cancelled' },
};

/** Scenario detail: the confirmed community, validated, then run - with the
 * lifecycle states the plan requires (queued / running / completed / failed /
 * cancelled), the reason and next step on failure, and the onward links to the
 * community canvas and the strategy comparison. */
export function ScenarioDetailPage() {
  const { scenarioId } = useParams<{ scenarioId: string }>();
  const navigate = useNavigate();
  const [config, setConfig] = useState<ScenarioConfig | null>(null);
  const [validation, setValidation] = useState<{ valid: boolean; errors: string[] } | null>(null);
  const [run, setRun] = useState<RunState | null>(null);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [diagnostics, setDiagnostics] = useState<{
    findings: Array<any>;
    kpi_summary: Record<string, any>;
    interpretation: string;
  } | null>(null);
  const [maxSteps, setMaxSteps] = useState(24);
  const [seed, setSeed] = useState(42);

  // The status region is the focus target after a run is started (§4.3 step
  // 3): the "Run simulation" button is unmounted when the run exists, so
  // without this the focus would fall back to <body>.
  const statusRef = useRef<HTMLDivElement>(null);
  const runId = run?.run_id;

  useEffect(() => {
    if (!runId) return;
    statusRef.current?.focus();
  }, [runId]);

  /** The lifecycle sentence the status region announces (§4.3 step 3). */
  const announcement = !run
    ? ''
    : run.status === 'completed'
      ? 'Run completed'
      : run.status === 'failed'
        ? 'Run failed'
        : run.status === 'cancelled'
          ? 'Run cancelled'
          : 'Run started';

  const load = useCallback(async () => {
    if (!scenarioId) return;
    try {
      const scenario = await api.getScenario(scenarioId);
      setConfig(scenario);
      setSeed(scenario.random_seed ?? 42);
      const v = await api.validateScenario(scenarioId);
      setValidation({ valid: v.valid, errors: v.errors || [] });
      // Fetch latest run for this scenario so a completed run
      // (e.g. from a previous session) is shown on the detail page.
      try {
        const runs = await api.getRuns();
        const scenarioRuns = runs.filter((r: any) => r.scenario_id === scenarioId);
        const latestRun = scenarioRuns
          .sort((a: any, b: any) =>
            new Date(b.start_time || 0).getTime() -
              new Date(a.start_time || 0).getTime()
          )[0];
        if (latestRun) {
          setRun({
            run_id: latestRun.run_id,
            status: latestRun.status,
            stage: latestRun.stage,
            progress: latestRun.progress,
            eta_seconds: latestRun.eta_seconds,
            outcome_sentence: latestRun.outcome_sentence,
            error: (latestRun as any).error,
            controller_type: latestRun.controller_type,
            evCompletionRate: latestRun.service_metrics?.ev_completion_rate ?? null,
            avgEvSocAtDeparture: latestRun.service_metrics?.avg_ev_soc_at_departure ?? null,
            // Read the resolved effective timestep from the run record
            // (scenario_config.effective_timestep_minutes first, then the
            // flat effective_timestep_minutes field as a fallback, mirroring
            // ReportPage). Never silently fall back to the configured step.
            effective_timestep_minutes:
              (latestRun as any)?.scenario_config?.effective_timestep_minutes ??
              (latestRun as any).effective_timestep_minutes ??
              null,
          });
          if (latestRun.status === 'completed') {
            try {
              const diag = await api.getRunDiagnostics(latestRun.run_id);
              setDiagnostics(diag);
            } catch {
              /* diagnostics are best-effort */
            }
          }
        }
      } catch {
        /* runs fetch is best-effort for the detail page */
      }
    } catch (e: any) {
      setError(e.response?.data?.detail || e.message || 'Scenario not found');
    }
  }, [scenarioId]);

  useEffect(() => {
    load();
  }, [load]);

  // Poll the run to a terminal state: the lifecycle is real, never estimated.
  // Note: diagnostics are NOT fetched here. They are fetched in handleRun when
  // the run completes, to avoid setRun triggering effect re-render loops.
  useEffect(() => {
    if (!run || ['completed', 'failed', 'cancelled'].includes(run.status)) return;
    let active = true;
    const t = setInterval(async () => {
      try {
        const r = await api.getSimulationRun(run.run_id);
        if (r.status === 'completed') {
          try {
            const diag = await api.getRunDiagnostics(r.run_id);
            if (active) {
              setDiagnostics(diag);
              setRun({
                run_id: r.run_id,
                status: r.status,
                stage: r.stage,
                progress: r.progress,
                eta_seconds: r.eta_seconds,
                outcome_sentence: r.outcome_sentence,
                error: r.error,
                controller_type: r.controller_type,
                evCompletionRate: r.service_metrics?.ev_completion_rate ?? null,
                avgEvSocAtDeparture: r.service_metrics?.avg_ev_soc_at_departure ?? null,
              });
            }
          } catch {
            /* diagnostics are best-effort: the run itself already reported */
          }
        } else if (active) {
          setRun({
            run_id: r.run_id,
            status: r.status,
            stage: r.stage,
            progress: r.progress,
            eta_seconds: r.eta_seconds,
            outcome_sentence: r.outcome_sentence,
            error: r.error,
            controller_type: r.controller_type,
            evCompletionRate: r.service_metrics?.ev_completion_rate ?? null,
            avgEvSocAtDeparture: r.service_metrics?.avg_ev_soc_at_departure ?? null,
          });
        }
      } catch {
        /* transient: the next tick retries */
      }
    }, 2000);
    return () => {
      active = false;
      clearInterval(t);
    };
  }, [run]);

  const handleRun = useCallback(async () => {
    if (!scenarioId || starting) return;
    setError(null);
    setStarting(true);
    try {
      const created = await api.startSimulation({
        scenario_id: scenarioId,
        controller_type: config?.control?.strategy || 'rule_based',
        random_seed: seed,
        max_steps: maxSteps,
      });
      setRun({
        run_id: created.run_id,
        status: created.status || 'pending',
        stage: created.stage,
        progress: created.progress,
        controller_type: created.controller_type,
      });
      // Fetch diagnostics for the run (whether already completed or polling below)
      const active = true;
      (async () => {
        try {
          // If already completed, fetch diagnostics immediately
          if (created.status === 'completed') {
            const diag = await api.getRunDiagnostics(created.run_id);
            if (active) setDiagnostics(diag);
            return;
          }
          // Otherwise poll until completed
          while (active) {
            const r = await api.getSimulationRun(created.run_id);
            if (!active) return;
            if (r.status === 'completed') {
              if (active && run) setRun({ ...run, status: 'completed' });
              const diag = await api.getRunDiagnostics(created.run_id);
              if (active) setDiagnostics(diag);
              break;
            }
            await new Promise((resolve) => setTimeout(resolve, 2000));
          }
        } catch {
          /* transient: best-effort diagnostics */
        }
      })();
    } catch (e: any) {
      setError(e.response?.data?.detail || e.message || 'Could not start the simulation');
    } finally {
      setStarting(false);
    }
  }, [scenarioId, starting, config?.control?.strategy, maxSteps, seed]);

  const handleCancel = useCallback(async () => {
    if (!run) return;
    try {
      await api.cancelSimulation(run.run_id);
      setRun({ ...run, status: 'cancelled' });
    } catch (e: any) {
      setError(e.response?.data?.detail || e.message || 'Could not cancel');
    }
  }, [run]);

  if (!config) {
    return (
      <div className="h-full flex flex-col p-4">
        <h1 className="font-display font-semibold text-heading-1 text-text">Scenario</h1>
        <p className="text-caption text-text-muted mt-2">
          {error ? `Could not load this scenario: ${error}` : 'Loading scenario configuration…'}
        </p>
      </div>
    );
  }

  const status = run ? STATUS_COPY[run.status] || STATUS_COPY.pending : null;
  const buildings = config.buildings || [];

  return (
    <div className="h-full flex flex-col p-4 gap-4 overflow-y-auto">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="font-display font-semibold text-heading-1 text-text">
            {config.name || config.scenario_id}
          </h1>
          <p className="text-caption text-text-muted">
            {buildings.length} building{buildings.length === 1 ? '' : 's'} ·{' '}
            {run && run.effective_timestep_minutes != null
              ? `${run.effective_timestep_minutes} min steps`
              : run
                ? 'step size unknown'
                : `${config.timestep_minutes} min steps`}
            · seed {config.random_seed}
          </p>
        </div>
        <div className="flex items-center gap-2">
          {!run && (
            <div className="flex items-center gap-3">
              <label className="text-caption text-text-muted whitespace-nowrap">Steps</label>
              <input
                type="number"
                min={1}
                value={maxSteps}
                onChange={(e) => setMaxSteps(Math.max(1, Number(e.target.value) || 1))}
                className="input w-24 text-center"
              />
              <label className="text-caption text-text-muted whitespace-nowrap">Seed</label>
              <input
                type="number"
                min={0}
                value={seed}
                onChange={(e) => setSeed(Math.max(0, Number(e.target.value) || 0))}
                className="input w-24 text-center"
              />
              <Button variant="primary" onClick={handleRun} disabled={starting || (validation ? !validation.valid : false)}>
                {starting ? 'Starting…' : 'Run simulation'}
              </Button>
            </div>
          )}
          {run && run.status === 'running' && (
            <Button variant="ghost" onClick={handleCancel}>
              Cancel
            </Button>
          )}
          {run &&
            (run.status === 'completed' || run.status === 'failed' || run.status === 'cancelled') && (
            <Button variant="secondary" onClick={handleRun} disabled={starting}>
              {starting ? 'Starting…' : 'Re-run simulation'}
            </Button>
          )}
        </div>
      </div>

      {validation && !validation.valid && (
        <div className="p-3 bg-violation/10 border border-violation/30 text-violation rounded-lg">
          <p className="text-caption font-medium">
            This scenario cannot run yet — fix these fields first:
          </p>
          <ul className="text-caption mt-1 list-disc list-inside">
            {validation.errors.map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
        </div>
      )}
      {validation && validation.valid && !run && (
        <div className="p-3 bg-energy/10 border border-energy/30 text-energy rounded-lg">
          <p className="text-caption font-medium">
            <span aria-hidden="true">✓</span> Validated — ready to run.
          </p>
        </div>
      )}

      {run && status && (
        <div
          ref={statusRef}
          tabIndex={-1}
          role="status"
          aria-live="polite"
          className="p-3 bg-surface/30 border border-border/30 rounded-lg"
        >
          {/* The lifecycle sentence is read out with the visible status; the
              region itself is the focus target after the run starts. */}
          <span className="sr-only">{announcement}. </span>
          <p className="text-caption font-medium text-text flex items-center gap-1">
            <span aria-hidden="true">{status.glyph}</span>
            {status.label}
            {run.stage ? ` — ${run.stage}` : ''}
            {run.status === 'running' && typeof run.progress === 'number'
              ? ` (${Math.round(run.progress * 100)}%)`
              : ''}
          </p>
          {run.outcome_sentence ? (
            <p className="text-caption text-text-muted mt-1">{run.outcome_sentence}</p>
          ) : run.stage || run.status !== 'completed' ? (
            <p className="text-caption text-text-muted mt-1">
              {run.stage ? `Stage: ${run.stage}` : `Status: ${run.status}`}
            </p>
          ) : null}
          {run.status === 'failed' && run.error && (
            <p className="text-caption text-violation mt-1">
              {run.error} — check the scenario configuration and try again; the run is
              deduplicated by config and seed, so a retry reuses this run unless the config changed.
            </p>
          )}
        </div>
      )}

      {run && run.status === 'completed' && diagnostics && (
        <div className="p-3 bg-surface/30 border border-border/30 rounded-lg">
          <h2 className="font-body font-medium text-body text-text">Run diagnosis</h2>
          <p className="text-caption text-text-muted mt-1">{diagnostics.interpretation}</p>
          {diagnostics.kpi_summary && (
            <dl className="grid grid-cols-1 sm:grid-cols-2 gap-2 mt-2 text-caption">
              {Object.entries(diagnostics.kpi_summary).map(([k, v]) => (
                <div key={k} className="flex justify-between gap-2">
                  <dt className="text-text-muted">{k.replace(/_/g, ' ')}</dt>
                  <dd className="font-mono text-text">
                    {v == null ? 'no record' : String(v)}
                  </dd>
                </div>
              ))}
            </dl>
          )}
          {diagnostics.findings.length > 0 && (
            <ul className="mt-2 space-y-2">
              {diagnostics.findings.map((f, i) => (
                <li key={i} className="text-caption border border-violation/30 rounded p-2">
                  <p className="font-medium text-violation">
                    <span aria-hidden="true">✗</span> t{f.timestep}: {f.message} ({f.severity})
                  </p>
                  <p className="text-text-muted">{f.meaning}</p>
                  <p className="text-text">Next step: {f.recommended_action}</p>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {run && run.status === 'completed' && (
        <div className="mt-3 p-3 bg-surface/30 border border-border/30 rounded-lg">
          <h3 className="font-body font-medium text-body text-text text-sm mb-2">
            Service metrics
          </h3>
          <dl className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-caption">
            <div className="flex justify-between gap-2">
              <dt className="text-text-muted">EV completion rate</dt>
              <dd className="font-mono text-text">
                {run.evCompletionRate === null || run.evCompletionRate === undefined
                  ? 'no record'
                  : `${(run.evCompletionRate * 100).toFixed(1)}%`}
              </dd>
            </div>
            <div className="flex justify-between gap-2">
              <dt className="text-text-muted">Avg EV SOC at departure</dt>
              <dd className="font-mono text-text">
                {run.avgEvSocAtDeparture === null || run.avgEvSocAtDeparture === undefined
                  ? 'no record'
                  : `${(run.avgEvSocAtDeparture * 100).toFixed(1)}%`}
              </dd>
            </div>
          </dl>
        </div>
      )}

      {run && run.status === 'completed' && (
        <div className="flex items-center gap-3">
          <Button variant="secondary" onClick={() => navigate('/canvas')}>
            View the community
          </Button>
          <Button variant="secondary" onClick={() => navigate(`/comparison/strategy/${config.scenario_id}`)}>
            Compare strategies
          </Button>
        </div>
      )}
      {error && !run && (
        <p role="alert" tabIndex={-1} className="text-caption text-violation">
          {error}
        </p>
      )}
    </div>
  );
}
