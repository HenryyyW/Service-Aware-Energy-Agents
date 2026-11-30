import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { useSimulationStore } from '../store/simulationStore';
import { useAgentStore } from '../store/agentStore';
import { api } from '../api/client';
import { ReportView } from '../components/agent/ReportView';
import { ToastProvider } from '@/components/ui/Toast';
import { useToast } from '../hooks';
import { Button } from '../components/ui/Button';
import { Download, ChevronLeft, RotateCcw, FileText } from 'lucide-react';
import { Table, TableHeaderCell, TableCell } from '../components/ui/Table';
import type { ReportResponse } from '../api/types';
import {
  LayerSwitcher,
  ReportSectionTabs,
  CommunityLayer,
  AssetLayer,
  CopySummaryButton,
  type ReportLayer,
  type ReportSection,
} from '../components/report';
import { Provenance } from '../components/ui/Provenance';
import {
  AsyncRegion,
  ErrorState,
  Skeleton,
  type ErrorCopy,
} from '../components/ui/AsyncStates';
import { StaleDataBanner } from '../components/ui/StaleDataBanner';
import { useAsyncRegion } from '../hooks/useAsyncRegion';
import { NO_RECORD, formatClockTime, formatRelativeTime } from '../utils/format';

/** Canonical copy — Product Design Lead, Stage 1 content spec §1.2. */
const COPY = {
  loading: 'Loading report…',
  slow: 'Still loading — this is taking longer than expected.',
  error: 'Could not load the report for this run.',
  empty: 'No report for this run yet. Reports appear when a run completes.',
  viewRun: 'View run',
  retry: 'Retry',
};

const REPORT_ERROR: ErrorCopy = {
  title: COPY.error,
  reason: 'The report service did not answer for this run.',
  nextStep: 'Retry the request, or open the run itself to see its recorded metrics.',
};

const DASH = '—';

/** Per-member settlement record (backend `building_settlements`). */
interface SettlementMember {
  net_settlement?: number;
  total_bought_kwh?: number;
  total_sold_kwh?: number;
  total_grid_import_kwh?: number;
  total_grid_export_kwh?: number;
  total_community_import_kwh?: number;
  total_community_export_kwh?: number;
  total_community_import_cost?: number;
  total_community_export_revenue?: number;
}

function isNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

/** `12.34` — money and energy keep two decimals; a missing value is `no record`. */
function amount(value: unknown, digits = 2): string {
  if (!isNumber(value)) return NO_RECORD;
  return value.toLocaleString('en-US', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

/** Unit price derived from the record itself; zero volume has no unit price. */
function unitPrice(cost: unknown, kwh: unknown): string {
  if (!isNumber(cost) || !isNumber(kwh) || kwh === 0) return NO_RECORD;
  return (cost / kwh).toLocaleString('en-US', {
    minimumFractionDigits: 4,
    maximumFractionDigits: 4,
  });
}

/**
 * Settlement table — Product Design Lead, Stage 1 content spec §2.3.
 *
 * Columns: member, traded kWh, price, settlement $. The footer states the
 * money- and energy-conservation checks against the backend's own contract
 * (`net_settlement = community export revenue − community import cost`,
 * `bought kWh = community import kWh`, `sold kWh = community export kWh`).
 * Nothing here judges whether a price is good or bad: a settlement is a
 * number, not a verdict.
 */
function SettlementView({ settlement }: { settlement: any }) {
  const settlementData =
    settlement?.building_contributions || settlement?.building_settlements || settlement;

  if (!settlementData || typeof settlementData !== 'object') {
    return (
      <div className="glass-card p-8 text-center text-text-muted">
        <FileText className="w-16 h-16 mx-auto mb-4 text-text-muted/30" aria-hidden="true" />
        <p className="text-body">No settlement data for this run.</p>
        <p className="text-caption mt-2">
          Settlement appears when a run completes with energy sharing enabled.
        </p>
      </div>
    );
  }

  const entries = Object.entries(settlementData as Record<string, SettlementMember>);
  if (entries.length === 0) {
    return (
      <div className="glass-card p-8 text-center text-text-muted">
        <FileText className="w-16 h-16 mx-auto mb-4 text-text-muted/30" aria-hidden="true" />
        <p className="text-body">No settlement data for this run.</p>
      </div>
    );
  }

  // --- conservation checks ------------------------------------------------
  let moneyResidual = 0;
  let moneyChecked = 0;
  let energyResidual = 0;
  let energyChecked = 0;
  let sumNetSettlement = 0;
  let sumRevenue = 0;
  let sumCost = 0;
  let sumBought = 0;
  let sumSold = 0;
  let sumCommunityImport = 0;
  let sumCommunityExport = 0;

  for (const [, data] of entries) {
    const member = (data ?? {}) as SettlementMember;
    if (isNumber(member.net_settlement)) sumNetSettlement += member.net_settlement;
    if (isNumber(member.total_community_export_revenue)) sumRevenue += member.total_community_export_revenue;
    if (isNumber(member.total_community_import_cost)) sumCost += member.total_community_import_cost;
    if (isNumber(member.total_bought_kwh)) sumBought += member.total_bought_kwh;
    if (isNumber(member.total_sold_kwh)) sumSold += member.total_sold_kwh;
    if (isNumber(member.total_community_import_kwh)) sumCommunityImport += member.total_community_import_kwh;
    if (isNumber(member.total_community_export_kwh)) sumCommunityExport += member.total_community_export_kwh;

    if (
      isNumber(member.net_settlement) &&
      isNumber(member.total_community_export_revenue) &&
      isNumber(member.total_community_import_cost)
    ) {
      moneyChecked += 1;
      moneyResidual = Math.max(
        moneyResidual,
        Math.abs(
          member.net_settlement -
            (member.total_community_export_revenue - member.total_community_import_cost),
        ),
      );
    }
    if (
      isNumber(member.total_bought_kwh) &&
      isNumber(member.total_community_import_kwh)
    ) {
      energyChecked += 1;
      energyResidual = Math.max(
        energyResidual,
        Math.abs(member.total_bought_kwh - member.total_community_import_kwh),
      );
    }
    if (
      isNumber(member.total_sold_kwh) &&
      isNumber(member.total_community_export_kwh)
    ) {
      energyChecked += 1;
      energyResidual = Math.max(
        energyResidual,
        Math.abs(member.total_sold_kwh - member.total_community_export_kwh),
      );
    }
  }

  const moneyBalances = moneyChecked > 0 && moneyResidual <= 0.01;
  const energyBalances = energyChecked > 0 && energyResidual <= 0.5;

  return (
    <div className="space-y-4">
      <div className="glass-card p-4">
        <h3 className="font-body font-medium text-body text-text mb-4">Per-member settlement</h3>
        <div className="overflow-x-auto">
          <Table>
            <caption className="sr-only">
              Settlement per member: traded energy, unit price and net settlement
            </caption>
            <thead>
              <tr>
                <TableHeaderCell>Member</TableHeaderCell>
                <TableHeaderCell className="text-right">Grid import (kWh)</TableHeaderCell>
                <TableHeaderCell className="text-right">Grid export (kWh)</TableHeaderCell>
                <TableHeaderCell className="text-right">Community import (kWh)</TableHeaderCell>
                <TableHeaderCell className="text-right">Community export (kWh)</TableHeaderCell>
                <TableHeaderCell className="text-right">Import price ($/kWh)</TableHeaderCell>
                <TableHeaderCell className="text-right">Export price ($/kWh)</TableHeaderCell>
                <TableHeaderCell className="text-right">Settlement ($)</TableHeaderCell>
              </tr>
            </thead>
            <tbody>
              {entries.map(([buildingId, raw]) => {
                const data = (raw ?? {}) as SettlementMember;
                return (
                  <tr key={buildingId}>
                    <TableCell className="font-mono">{buildingId}</TableCell>
                    <TableCell className="text-right font-mono">
                      {amount(data.total_grid_import_kwh)}
                    </TableCell>
                    <TableCell className="text-right font-mono">
                      {amount(data.total_grid_export_kwh)}
                    </TableCell>
                    <TableCell className="text-right font-mono">
                      {amount(data.total_community_import_kwh)}
                    </TableCell>
                    <TableCell className="text-right font-mono">
                      {amount(data.total_community_export_kwh)}
                    </TableCell>
                    <TableCell className="text-right font-mono">
                      {unitPrice(data.total_community_import_cost, data.total_community_import_kwh)}
                    </TableCell>
                    <TableCell className="text-right font-mono">
                      {unitPrice(data.total_community_export_revenue, data.total_community_export_kwh)}
                    </TableCell>
                    <TableCell className="text-right font-mono">
                      {amount(data.net_settlement)}
                    </TableCell>
                  </tr>
                );
              })}
            </tbody>
          </Table>
        </div>
      </div>

      <div className="glass-card p-4 text-caption text-text-muted" aria-label="Settlement conservation checks">
        <h3 className="font-body font-medium text-body text-text mb-2">Conservation checks</h3>
        <ul className="space-y-1">
          <li>
            Money: Σ settlement {amount(sumNetSettlement)} $ = Σ export revenue {amount(sumRevenue)} $ −
            Σ import cost {amount(sumCost)} $.{' '}
            {moneyChecked === 0
              ? 'No member record carried the full identity.'
              : `Largest per-member residual ${amount(moneyResidual)} $ — ${
                  moneyBalances ? 'balances' : 'does not balance'
                }.`}
          </li>
          <li>
            Energy: Σ bought {amount(sumBought)} kWh − Σ sold {amount(sumSold)} kWh ={' '}
            {amount(sumBought - sumSold)} kWh; Σ community import {amount(sumCommunityImport)} kWh −
            Σ community export {amount(sumCommunityExport)} kWh ={' '}
            {amount(sumCommunityImport - sumCommunityExport)} kWh.{' '}
            {energyChecked === 0
              ? 'No member record carried the full identity.'
              : `Largest per-member residual ${amount(energyResidual)} kWh — ${
                  energyBalances ? 'balances' : 'does not balance'
                }.`}
          </li>
        </ul>
      </div>
    </div>
  );
}

/** The five header facts of §2.3 — every value comes from the record. */
function HeaderFact({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <p className="text-caption text-text-muted">{label}</p>
      <p className="font-mono text-body text-text truncate" title={value}>
        {value}
      </p>
    </div>
  );
}

function ReportPageContent() {
  const { runId } = useParams<{ runId: string }>();
  const [searchParams, setSearchParams] = useSearchParams();
  const { runs, currentRun } = useSimulationStore();
  const { currentTask } = useAgentStore();
  const { addToast } = useToast();
  const [downloading, setDownloading] = useState(false);
  const [format, setFormat] = useState<'markdown' | 'json'>('markdown');
  const [selectedAsset, setSelectedAsset] = useState<string>('');
  const [layer, setLayer] = useState<ReportLayer>(
    (searchParams.get('layer') as ReportLayer) || 'run',
  );
  // The report has two sections (`Report` / `Settlement`) — Stage 1 content
  // spec §2.3 and the §4.3 step-5 walkthrough.
  const [section, setSection] = useState<ReportSection>('report');
  const headingRef = useRef<HTMLHeadingElement>(null);
  const errorRef = useRef<HTMLDivElement>(null);

  const assetIdFromUrl = searchParams.get('asset');
  useEffect(() => {
    if (assetIdFromUrl) setSelectedAsset(assetIdFromUrl);
  }, [assetIdFromUrl]);

  const handleLayerChange = useCallback(
    (newLayer: ReportLayer) => {
      setLayer(newLayer);
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          next.set('layer', newLayer);
          if (newLayer !== 'asset') next.delete('asset');
          return next;
        },
        { replace: true },
      );
      setSelectedAsset('');
    },
    [setSearchParams],
  );

  /**
   * The report is one data region with its own state machine: loading → slow
   * (10 s) → success / empty / error. The error toast is raised once per
   * distinct failure, never on every retry of the same failure.
   */
  const reportRegion = useAsyncRegion<{ report: ReportResponse; runDetail: any }>(
    async () => {
      let fetched: ReportResponse;
      if (currentTask?.report) {
        fetched = {
          markdown: currentTask.report,
          kpi_blocks: {},
          detail_sections: {},
          run_id: runId ?? '',
          scenario_id: '',
          controller_type: '',
          status: '',
          generation_status: 'ready',
          outcome_sentence: undefined,
          start_time: '',
          end_time: undefined,
        } as ReportResponse;
      } else {
        fetched = await api.getReport(runId as string);
      }
      let runDetail: any = null;
      try {
        runDetail = await api.getSimulationRun(runId as string);
      } catch {
        /* the run detail is best-effort: the report can stand on its own */
      }
      return { report: fetched, runDetail };
    },
    {
      regionKey: 'report',
      errorCopy: REPORT_ERROR,
      // The empty state is decided by the record itself: no content at all
      // means the run has no report yet (it may still be running).
      isEmpty: (result) =>
        !(
          Boolean(result.report.markdown?.trim()) ||
          Object.keys(result.report.kpi_blocks || {}).length > 0 ||
          Object.keys(result.report.detail_sections || {}).length > 0
        ),
      deps: [runId, currentTask?.report],
      onError: (copy) => addToast({ type: 'error', title: copy.title, duration: 6000 }),
    },
  );

  const report = reportRegion.data?.report ?? null;
  const runDetail = reportRegion.data?.runDetail ?? null;

  // Focus moves to the new page heading after a route change (§4.1).
  useEffect(() => {
    headingRef.current?.focus();
  }, [runId]);

  // When the report region fails, the focus is taken to the error card so a
  // keyboard user is read the canonical message instead of hunting for it
  // (§4.2: the error region is `role="alert"` **and** focusable).
  useEffect(() => {
    if (reportRegion.status === 'error') errorRef.current?.focus();
  }, [reportRegion.status]);

  const download = useCallback(
    (content: string, filename: string, mime: string) => {
      const blob = new Blob([content], { type: mime });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
    },
    [],
  );

  /** The download is built from the record the page is showing (§2.3). */
  const handleDownload = useCallback(
    async (fmt: 'markdown' | 'json') => {
      if (!report || downloading) return;
      setDownloading(true);
      try {
        if (fmt === 'json') {
          download(
            JSON.stringify(report, null, 2),
            `report_${runId}.json`,
            'application/json',
          );
        } else {
          download(report.markdown || '', `report_${runId}.md`, 'text/markdown');
        }
        addToast({ type: 'success', title: `Downloaded ${fmt.toUpperCase()}`, duration: 3000 });
      } catch (error) {
        console.error('Failed to download report:', error);
        addToast({
          type: 'error',
          title: 'The download could not be created. Try again.',
          duration: 6000,
        });
      } finally {
        setDownloading(false);
      }
    },
    [report, downloading, download, runId, addToast],
  );

  const run = useMemo(
    () => runs.find((r) => r.run_id === runId) || currentRun,
    [runs, currentRun, runId],
  );

  // The success branch is only reachable with a report in hand.
  const activeReport = report as ReportResponse;

  const effectiveTimestep =
    runDetail?.scenario_config?.effective_timestep_minutes ??
    runDetail?.effective_timestep_minutes;
  const generatedAt = runDetail?.end_time || report?.end_time || runDetail?.start_time || report?.start_time;
  const scenarioId = runDetail?.scenario_id || report?.scenario_id || run?.scenario_id;
  const controller = runDetail?.controller_type || report?.controller_type || run?.controller_type;

  const provenanceFields = [
    { label: 'run_id', value: runDetail?.run_id || report?.run_id || runId, copyable: true },
    {
      label: 'scenario_id',
      value: scenarioId,
      copyable: true,
      href: scenarioId ? `/scenarios/${scenarioId}` : undefined,
    },
    { label: 'config_hash', value: runDetail?.config_hash, copyable: true },
    { label: 'seed', value: runDetail?.random_seed },
    { label: 'CityLearn version', value: runDetail?.citylearn_version },
    { label: 'controller / strategy', value: controller },
    { label: 'provider · model', value: runDetail?.agent_model },
    { label: 'weather / dataset', value: runDetail?.dataset_id ?? runDetail?.weather_dataset },
    { label: 'grid model', value: runDetail?.grid_model ?? runDetail?.network_id },
    {
      label: 'generated_at',
      value: generatedAt
        ? `${formatClockTime(generatedAt)} (${formatRelativeTime(generatedAt)})`
        : undefined,
    },
    { label: 'app version · commit', value: runDetail?.app_version },
  ];

  const header = (
    <div className="p-4 border-b border-border/30 bg-surface/50">
      {/* The live feed only matters while the run is still running. */}
      <StaleDataBanner
        runId={runId ?? undefined}
        enabled={runDetail?.status === 'running' || runDetail?.status === 'pending'}
      />
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div className="flex items-center gap-3 min-w-0">
          <Link to="/" className="btn-ghost p-2" aria-label="Back to Run Center">
            <ChevronLeft className="w-5 h-5" aria-hidden="true" />
          </Link>
          <div className="min-w-0">
            <h1
              ref={headingRef}
              tabIndex={-1}
              className="font-display font-semibold text-heading-1 text-text"
            >
              Simulation report
            </h1>
            <p className="text-caption text-text-muted font-mono truncate">
              {runDetail?.run_id || report?.run_id || runId}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <label htmlFor="report-format" className="text-caption text-text-muted">
            Format
          </label>
          <select
            id="report-format"
            value={format}
            onChange={(event) => setFormat(event.target.value as 'markdown' | 'json')}
            className="input w-auto min-w-[140px] py-1.5 text-body-sm"
          >
            <option value="markdown">Markdown</option>
            <option value="json">JSON</option>
          </select>
          <Button onClick={() => handleDownload(format)} disabled={downloading || !report}>
            <Download className="w-4 h-4 mr-2" aria-hidden="true" />
            {downloading ? 'Downloading…' : 'Download'}
          </Button>
          <Button
            variant="ghost"
            size="icon"
            onClick={() => reportRegion.reload()}
            aria-label="Refresh report"
          >
            <RotateCcw className="w-4 h-4" aria-hidden="true" />
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-5 gap-4 mt-4">
        <HeaderFact label="Run" value={runDetail?.run_id || report?.run_id || runId || DASH} />
        <HeaderFact
          label="Scenario"
          value={scenarioId || runDetail?.scenario_name || DASH}
        />
        <HeaderFact label="Controller" value={controller || DASH} />
        <HeaderFact
          label="Effective timestep"
          value={isNumber(effectiveTimestep) ? `${effectiveTimestep} min` : DASH}
        />
        <HeaderFact
          label="Generated at"
          value={generatedAt ? `${formatClockTime(generatedAt)} (${formatRelativeTime(generatedAt)})` : DASH}
        />
      </div>
    </div>
  );

  if (reportRegion.status === 'loading' || reportRegion.status === 'slow') {
    return (
      <div className="h-full flex flex-col">
        {header}
        <div className="flex-1 overflow-auto p-4">
          <div className="max-w-4xl mx-auto space-y-4">
            <AsyncRegion
              status={reportRegion.status}
              loadingLabel={COPY.loading}
              loading={
                <div className="glass-card p-4 space-y-3">
                  <Skeleton rows={4} />
                </div>
              }
              onRetry={reportRegion.reload}
            >
              <span />
            </AsyncRegion>
          </div>
        </div>
      </div>
    );
  }

  if (reportRegion.status === 'error') {
    return (
      <div className="h-full flex flex-col">
        {header}
        <div className="flex-1 overflow-auto p-4">
          <div
            ref={errorRef}
            className="max-w-4xl mx-auto glass-card p-8 text-center"
            tabIndex={-1}
          >
            <ErrorState
              title={REPORT_ERROR.title}
              reason={REPORT_ERROR.reason}
              nextStep={REPORT_ERROR.nextStep}
              onRetry={reportRegion.reload}
              retryLabel={COPY.retry}
              className="p-0"
            />
            <div className="flex items-center justify-center gap-2 mt-4">
              <Link to={`/runs/${runId}`} className="btn-secondary text-body-sm">
                {COPY.viewRun}
              </Link>
            </div>
          </div>
        </div>
      </div>
    );
  }

  if (reportRegion.status === 'empty') {
    return (
      <div className="h-full flex flex-col">
        {header}
        <div className="flex-1 overflow-auto p-4">
          <div className="max-w-4xl mx-auto glass-card p-8 text-center">
            <FileText className="w-12 h-12 mx-auto mb-4 text-text-muted" aria-hidden="true" />
            <h2 className="font-body font-medium text-body text-text mb-2">{COPY.empty}</h2>
            <Link to={`/runs/${runId}`} className="btn-secondary text-body-sm mt-4 inline-flex">
              {COPY.viewRun}
            </Link>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="h-full flex flex-col">
      {header}

      <div className="flex-1 overflow-auto p-4">
        <div className="max-w-4xl mx-auto space-y-4">
          <Provenance fields={provenanceFields} />

          {/* One tablist for the two report sections (Stage 1 content spec
              §2.3): `Report` carries the layer switcher and the report body,
              `Settlement` carries the member settlement table. */}
          <ReportSectionTabs
            value={section}
            onValueChange={setSection}
            sections={[
              { value: 'report', label: 'Report' },
              { value: 'settlement', label: 'Settlement' },
            ]}
            panels={{
              report: (
                <div className="space-y-4">
                  <LayerSwitcher
                    currentLayer={layer}
                    onLayerChange={handleLayerChange}
                    disabled={!report}
                    className="mb-1"
                  />

                  <div
                    role="tabpanel"
                    id="report-layer-panel-run"
                    aria-labelledby="report-layer-tab-run"
                    tabIndex={0}
                    hidden={layer !== 'run'}
                  >
                    <div className="space-y-4">
                      <div className="flex items-center justify-between flex-wrap gap-2">
                        <h2 className="font-body font-medium text-body text-text">Report</h2>
                        <div className="flex items-center gap-2">
                          <CopySummaryButton report={activeReport} />
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => handleDownload('json')}
                            className="flex items-center gap-2"
                            disabled={downloading}
                          >
                            <FileText className="w-4 h-4" aria-hidden="true" />
                            <span>{downloading ? 'Downloading…' : 'Download JSON'}</span>
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => handleDownload('markdown')}
                            className="flex items-center gap-2"
                            disabled={downloading}
                          >
                            <Download className="w-4 h-4" aria-hidden="true" />
                            <span>{downloading ? 'Downloading…' : 'Download Markdown'}</span>
                          </Button>
                        </div>
                      </div>
                      <ReportView report={activeReport.markdown || ''} onDownload={handleDownload} />
                    </div>
                  </div>

                  <div
                    role="tabpanel"
                    id="report-layer-panel-community"
                    aria-labelledby="report-layer-tab-community"
                    tabIndex={0}
                    hidden={layer !== 'community'}
                  >
                    <CommunityLayer report={activeReport} />
                  </div>

                  <div
                    role="tabpanel"
                    id="report-layer-panel-asset"
                    aria-labelledby="report-layer-tab-asset"
                    tabIndex={0}
                    hidden={layer !== 'asset'}
                  >
                    <AssetLayer
                      report={activeReport}
                      selectedAsset={selectedAsset}
                      onAssetSelect={setSelectedAsset}
                    />
                  </div>
                </div>
              ),
              settlement: (
                <SettlementView
                  settlement={
                    activeReport.kpi_blocks?.settlement ||
                    activeReport.detail_sections?.settlement ||
                    null
                  }
                />
              ),
            }}
          />
        </div>
      </div>
    </div>
  );
}

export function ReportPage() {
  return (
    <ToastProvider>
      <ReportPageContent />
    </ToastProvider>
  );
}
