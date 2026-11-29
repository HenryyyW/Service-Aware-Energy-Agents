import { useEffect, useState, useCallback } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';
import { useSimulationStore } from '../store/simulationStore';
import { useAgentStore } from '../store/agentStore';
import { api } from '../api/client';
import { ReportView } from '../components/agent/ReportView';
import { ToastProvider } from '@/components/ui/Toast'
import { useToast } from '@/hooks';
import { Button } from '../components/ui/Button';
import { Tabs, TabList, Tab, TabPanel } from '../components/ui/Tabs';
import { Download, ChevronLeft, RotateCcw, FileText } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Table, TableHeaderCell, TableCell } from '../components/ui/Table';
import type { ReportResponse } from '../api/types';
import { LayerSwitcher, CommunityLayer, AssetLayer, CopySummaryButton } from '../components/report';

function SettlementView({ settlement, run }: { settlement: any; run: any }) {
  if (!settlement) {
    return (
      <div className="glass-card p-8 text-center text-text-muted">
        <FileText className="w-16 h-16 mx-auto mb-4 text-text-muted/30" />
        <p className="text-body">No settlement data available</p>
        <p className="text-caption mt-2">Run a simulation with energy sharing enabled to see settlement data</p>
      </div>
    );
  }

  const settlementData = settlement.building_contributions || settlement.building_settlements || settlement;
  const entries = Object.entries(settlementData);

  if (entries.length === 0) {
    return (
      <div className="glass-card p-8 text-center text-text-muted">
        <FileText className="w-16 h-16 mx-auto mb-4 text-text-muted/30" />
        <p className="text-body">No settlement data available</p>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="glass-card p-4">
        <h3 className="font-body font-medium text-body text-text mb-4">Per-Member Settlement</h3>
        <div className="overflow-x-auto">
          <Table>
            <thead>
              <tr>
                <TableHeaderCell>Building</TableHeaderCell>
                <TableHeaderCell className="text-right">Net Settlement ($)</TableHeaderCell>
                <TableHeaderCell className="text-right">Grid Import (kWh)</TableHeaderCell>
                <TableHeaderCell className="text-right">Grid Export (kWh)</TableHeaderCell>
                <TableHeaderCell className="text-right">Community Import (kWh)</TableHeaderCell>
                <TableHeaderCell className="text-right">Community Export (kWh)</TableHeaderCell>
                <TableHeaderCell className="text-right">Total Bought (kWh)</TableHeaderCell>
                <TableHeaderCell className="text-right">Total Sold (kWh)</TableHeaderCell>
                <TableHeaderCell className="text-right">Baseline Grid Import (kWh)</TableHeaderCell>
                <TableHeaderCell className="text-right">Baseline Grid Export (kWh)</TableHeaderCell>
                <TableHeaderCell className="text-right">Self-Sufficiency (%)</TableHeaderCell>
                <TableHeaderCell className="text-right">Savings vs Baseline ($)</TableHeaderCell>
              </tr>
            </thead>
            <tbody>
              {entries.map(([buildingId, data]) => (
                <tr key={buildingId}>
                  <TableCell className="font-mono">{buildingId}</TableCell>
                  <TableCell className="text-right text-energy">
                    {typeof data === 'object' && data !== null && 'net_settlement' in data
                      ? (data.net_settlement as number).toFixed(2)
                      : typeof data === 'number' ? data.toFixed(2) : 'N/A'}
                  </TableCell>
                  <TableCell className="text-right">
                    {typeof data === 'object' && data !== null && 'total_grid_import_kwh' in data
                      ? (data.total_grid_import_kwh as number).toFixed(2)
                      : 'N/A'}
                  </TableCell>
                  <TableCell className="text-right">
                    {typeof data === 'object' && data !== null && 'total_grid_export_kwh' in data
                      ? (data.total_grid_export_kwh as number).toFixed(2)
                      : 'N/A'}
                  </TableCell>
                  <TableCell className="text-right">
                    {typeof data === 'object' && data !== null && 'total_community_import_kwh' in data
                      ? (data.total_community_import_kwh as number).toFixed(2)
                      : 'N/A'}
                  </TableCell>
                  <TableCell className="text-right">
                    {typeof data === 'object' && data !== null && 'total_community_export_kwh' in data
                      ? (data.total_community_export_kwh as number).toFixed(2)
                      : 'N/A'}
                  </TableCell>
                  <TableCell className="text-right">
                    {typeof data === 'object' && data !== null && 'total_bought_kwh' in data
                      ? (data.total_bought_kwh as number).toFixed(2)
                      : 'N/A'}
                  </TableCell>
                  <TableCell className="text-right">
                    {typeof data === 'object' && data !== null && 'total_sold_kwh' in data
                      ? (data.total_sold_kwh as number).toFixed(2)
                      : 'N/A'}
                  </TableCell>
                  <TableCell className="text-right">
                    {typeof data === 'object' && data !== null && 'baseline_grid_import_kwh' in data
                      ? (data.baseline_grid_import_kwh as number).toFixed(2)
                      : 'N/A'}
                  </TableCell>
                  <TableCell className="text-right">
                    {typeof data === 'object' && data !== null && 'baseline_grid_export_kwh' in data
                      ? (data.baseline_grid_export_kwh as number).toFixed(2)
                      : 'N/A'}
                  </TableCell>
                  <TableCell className="text-right">
                    {typeof data === 'object' && data !== null && 'self_sufficiency' in data
                      ? `${(data.self_sufficiency as number * 100).toFixed(1)}%`
                      : 'N/A'}
                  </TableCell>
                  <TableCell className="text-right">
                    {typeof data === 'object' && data !== null && 'savings_vs_baseline' in data
                      ? (data.savings_vs_baseline as number).toFixed(2)
                      : typeof data === 'object' && data !== null && 'net_settlement' in data
                        ? (data.net_settlement as number).toFixed(2)
                        : 'N/A'}
                  </TableCell>
                </tr>
              ))}
            </tbody>
          </Table>
        </div>
      </div>

      {run && (
        <div className="glass-card p-4">
          <h3 className="font-body font-medium text-body text-text mb-4">Run Summary</h3>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <div>
              <p className="text-caption text-text-muted">Scenario</p>
              <p className="font-mono text-body">{run.scenario_id}</p>
            </div>
            <div>
              <p className="text-caption text-text-muted">Controller</p>
              <p className="font-mono text-body">{run.controller_type}</p>
            </div>
            <div>
              <p className="text-caption text-text-muted">Start Time</p>
              <p className="font-mono text-body">{run.start_time ? new Date(run.start_time).toLocaleString() : 'N/A'}</p>
            </div>
            <div>
              <p className="text-caption text-text-muted">Status</p>
              <p className="font-mono text-body capitalize">{run.status}</p>
            </div>
          </div>
          {/* Pricing Regime Info (Phase 2) */}
          {(run.pricing_regime || run.energy_metrics?.pricing_regime || run.energy_metrics?.cost_basis || run.energy_metrics?.lmp_price_spread_pct) && (
            <div className="mt-4 grid grid-cols-2 md:grid-cols-4 gap-4 pt-4 border-t border-border/30">
              <div>
                <p className="text-caption text-text-muted">Pricing Regime</p>
                <p className="font-mono text-body text-sun">
                  {run.pricing_regime || run.energy_metrics?.pricing_regime || '—'}
                </p>
              </div>
              <div>
                <p className="text-caption text-text-muted">Cost Basis</p>
                <p className="font-mono text-body text-energy">
                  {run.cost_basis || run.energy_metrics?.cost_basis || '—'}
                </p>
              </div>
              <div>
                <p className="text-caption text-text-muted">LMP Spread %</p>
                <p className="font-mono text-body text-ev">
                  {run.energy_metrics?.lmp_price_spread_pct !== undefined
                    ? `${run.energy_metrics.lmp_price_spread_pct.toFixed(1)}%`
                    : '—'}
                </p>
              </div>
              <div>
                <p className="text-caption text-text-muted">OPF Fallback Steps</p>
                <p className="font-mono text-body text-violation">
                  {run.energy_metrics?.lmp_opf_fallback_steps ?? '—'}
                </p>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function ReportPageContent() {
  const { runId } = useParams<{ runId: string }>();
  const [searchParams, setSearchParams] = useSearchParams();
  const { runs, currentRun } = useSimulationStore();
  const { currentTask } = useAgentStore();
  const { addToast } = useToast();
  const [report, setReport] = useState<ReportResponse | null>(null);
  const [runDetail, setRunDetail] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [downloading, setDownloading] = useState(false);
  const [format] = useState<'markdown' | 'json'>('markdown');
  const [selectedAsset, setSelectedAsset] = useState<string>('');
  const [layer, setLayer] = useState<'run' | 'community' | 'asset'>(
    (searchParams.get('layer') as 'run' | 'community' | 'asset') || 'run'
  );

  const assetIdFromUrl = searchParams.get('asset');
  if (assetIdFromUrl) {
    setSelectedAsset(assetIdFromUrl);
  }

  const handleLayerChange = (newLayer: 'run' | 'community' | 'asset') => {
    setLayer(newLayer);
    setSearchParams(prev => {
      const next = new URLSearchParams(prev);
      next.set('layer', newLayer);
      if (newLayer !== 'asset') {
        next.delete('asset');
      }
      return next;
    });
    setSelectedAsset('');
  };

  const loadReport = useCallback(async () => {
    setLoading(true);
    try {
      // Try to get report from agent task first
      if (currentTask?.report) {
        setReport({
          markdown: currentTask.report,
          kpi_blocks: {},
          detail_sections: {},
          run_id: '',
          scenario_id: '',
          controller_type: '',
          status: '',
          generation_status: 'ready',
          outcome_sentence: undefined,
          start_time: '',
          end_time: undefined,
        } as ReportResponse);
      } else {
        // Fallback to API
        const reportResponse = await api.getReport(runId!);
        setReport(reportResponse);
      }
      // Fetch the full run so the footer can surface scenario/controller and
      // effective timestep (run.scenario_config.effective_timestep_minutes).
      try {
        const runDetailData = await api.getSimulationRun(runId!);
        setRunDetail(runDetailData);
      } catch {
        /* run detail is best-effort for the footer */
      }
    } catch (error) {
      console.error('Failed to load report:', error);
      addToast({ type: 'error', title: 'Failed to load report' });
      setReport({
        markdown: '# Report Not Available\n\nCould not load the report for this run.',
        kpi_blocks: {},
        detail_sections: {},
        run_id: '',
        scenario_id: '',
        controller_type: '',
        status: 'failed',
        generation_status: 'failed',
        outcome_sentence: undefined,
        start_time: '',
        end_time: undefined,
      } as ReportResponse);
    } finally {
      setLoading(false);
    }
  }, [runId, currentTask?.report, setReport, addToast]);

  useEffect(() => {
    if (runId) {
      loadReport();
    }
  }, [runId, loadReport]);

  const handleDownload = async (fmt: 'markdown' | 'json') => {
    if (downloading) return;
    setDownloading(true);
    try {
      addToast({ type: 'info', title: `Generating ${fmt.toUpperCase()}...`, duration: 2000 });
      const blob = await api.downloadReport(runId!, fmt);
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `report_${runId}.${fmt === 'markdown' ? 'md' : fmt}`;
      a.click();
      URL.revokeObjectURL(url);
      addToast({ type: 'success', title: 'Report downloaded' });
    } catch (error) {
      console.error('Failed to download report:', error);
      addToast({ type: 'error', title: 'Download failed' });
    } finally {
      setDownloading(false);
    }
  };

  const run = runs.find(r => r.run_id === runId) || currentRun;

  return (
    <div className="h-full flex flex-col">
      {/* Header */}
      <div className="p-4 border-b border-border/30 bg-surface/50">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-4">
            <Link to="/" className="btn-ghost p-2" aria-label="Back to canvas">
              <ChevronLeft className="w-5 h-5" />
            </Link>
            <div>
              <h1 className="font-display font-semibold text-heading-1 text-text">Simulation Report</h1>
              <p className="text-caption text-text-muted">{runId}</p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <select
              value={format}
              aria-label="Report format"
              className="input w-auto min-w-[140px] py-1.5 text-body-sm"
            >
              <option value="markdown">Markdown</option>
              <option value="json">JSON</option>
            </select>
            <Button onClick={() => handleDownload(format)} disabled={downloading}>
              <Download className="w-4 h-4 mr-2" />
              {downloading ? 'Downloading…' : 'Download'}
            </Button>
            <Button variant="ghost" size="icon" onClick={loadReport} aria-label="Refresh">
              <RotateCcw className="w-4 h-4" />
            </Button>
          </div>
        </div>
      </div>

      {/* Report Content */}
      <div className="flex-1 overflow-auto p-4">
        {loading ? (
          <div className="flex items-center justify-center h-full">
            <div className="animate-spin w-8 h-8 border-2 border-sun/30 border-t-sun rounded-full" />
          </div>
        ) : (
          <div className="max-w-4xl mx-auto">
            {/* Layer Switcher */}
            <LayerSwitcher
              currentLayer={layer}
              onLayerChange={handleLayerChange}
              disabled={!report}
              className="mb-4"
            />

            {/* Report Layers */}
            <Tabs defaultValue="report">
              <TabList className="mb-4">
                <Tab value="report">Report</Tab>
                <Tab value="settlement">Settlement</Tab>
              </TabList>

              <TabPanel value="report">
                <div className="space-y-4">
                  {/* Header Actions */}
                  <div className="flex items-center justify-between flex-wrap gap-2">
                    <h2 className="font-body font-medium text-body text-text">Report</h2>
                    <div className="flex items-center gap-2">
                      <CopySummaryButton report={report} />
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => handleDownload('json')}
                        className="flex items-center gap-2"
                        disabled={downloading}
                      >
                        <FileText className="w-4 h-4" />
                        <span>{downloading ? 'Downloading…' : 'Download JSON'}</span>
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => handleDownload('markdown')}
                        className="flex items-center gap-2"
                        disabled={downloading}
                      >
                        <Download className="w-4 h-4 mr-2" />
                        <span>{downloading ? 'Downloading…' : 'Download Markdown'}</span>
                      </Button>
                    </div>
                  </div>

                  {/* Layer Content */}
                  {layer === 'run' && report && (
                    <ReportView
                      report={report?.markdown || ''}
                      onDownload={handleDownload}
                    />
                  )}
                  {layer === 'community' && report && (
                    <CommunityLayer report={report} />
                  )}
                  {layer === 'asset' && report && (
                    <AssetLayer
                      report={report}
                      selectedAsset={selectedAsset}
                      onAssetSelect={setSelectedAsset}
                    />
                  )}
                  {!report && (
                    <div className="glass-card p-8 text-center text-text-muted">
                      <FileText className="w-16 h-16 mx-auto mb-4 text-text-muted/30" />
                      <p className="text-body">No report data available</p>
                    </div>
                  )}
                </div>
              </TabPanel>

              <TabPanel value="settlement">
                <SettlementView
                  settlement={report?.kpi_blocks?.settlement || report?.detail_sections?.settlement || null}
                  run={run}
                />
              </TabPanel>
            </Tabs>
          </div>
        )}
      </div>

      {/* Footer */}
      <div className="p-4 border-t border-border/30 bg-surface/50">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-4 text-caption text-text-muted">
            <span>Run: {runDetail?.run_id || run?.run_id || runId}</span>
            <span>
              Scenario: {runDetail?.scenario_id || report?.scenario_id || run?.scenario_id || 'Unknown'}
            </span>
            <span>
              Controller: {runDetail?.controller_type || report?.controller_type || run?.controller_type || 'Unknown'}
              {runDetail?.controller_fallback_steps !== undefined && runDetail.controller_fallback_steps > 0 ? (
                <>
                  {' '}
                  <span className="text-violation">{runDetail.controller_fallback_steps}/{runDetail?.total_steps ?? '?'}</span>
                  <span className="text-caption text-text-muted">{runDetail.controller_fallback_reason}</span>
                  <span className="text-caption text-violation">Effective controller: rule_based (via fallback)</span>
                </>
              ) : null}
            </span>
            <span>
              {runDetail?.scenario_config?.effective_timestep_minutes != null
                ? `Dataset resolution ${runDetail.scenario_config.effective_timestep_minutes} min`
                : 'Unknown effective timestep'}
            </span>
            <span>{runDetail?.start_time || run?.start_time ? new Date(runDetail?.start_time || run?.start_time).toLocaleString() : ''}</span>
          </div>
          <Link to="/" className="btn-secondary">
            <ChevronLeft className="w-4 h-4 mr-2" />
            Back to Canvas
          </Link>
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