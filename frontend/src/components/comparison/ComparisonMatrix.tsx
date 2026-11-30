import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { clsx } from 'clsx';
import { DeltaValue } from '../ui/KpiCard';
import {
  NO_RECORD,
  formatCarbon,
  formatCount,
  formatCost,
  formatDelta,
  formatPercentChange,
  formatPu,
} from '../../utils/format';

/**
 * Strategy comparison matrix — Product Design Lead, Stage 1 content spec §2.2.
 *
 * One row per strategy, so four strategies can be read at a glance. The
 * honest-failure rule applies: a failed strategy keeps its row, its limits
 * are struck through with a written explanation, and no delta is computed
 * for a failed row. Deltas are measured against a selectable baseline
 * (rule-based by default) and the change of baseline is announced.
 */

export type StrategyStatus = 'completed' | 'failed' | 'pending';

export interface ComparisonRow {
  /** Controller key, e.g. `rule_based`. */
  key: string;
  /** Display name, e.g. `Rule-based`. */
  name: string;
  status: StrategyStatus;
  total_cost?: number;
  carbon_emissions_kg?: number;
  grid_import_kwh?: number;
  grid_export_kwh?: number;
  /** Peak demand in kW — compared with the kW grid limits. */
  peak_demand_kw?: number;
  import_limit_kw?: number;
  export_limit_kw?: number;
  voltage_violations_count?: number;
  max_voltage_pu?: number;
  /** Comfort index 0–1; only shown when the backend records one. */
  comfort_index?: number;
  run_id?: string;
  /** Reason the strategy failed, shown in the row. */
  failure_reason?: string;
}

export interface ComparisonMatrixProps {
  rows: ComparisonRow[];
  /** Controller key used as the default baseline. */
  defaultBaseline?: string;
}

const VOLTAGE_LIMIT = '0.95–1.05 pu';

function complianceOf(row: ComparisonRow): 'compliant' | 'warning' | 'failed' {
  if (row.status !== 'completed') return 'failed';
  const breach =
    (row.peak_demand_kw !== undefined &&
      row.import_limit_kw !== undefined &&
      row.peak_demand_kw > row.import_limit_kw) ||
    (row.peak_demand_kw !== undefined &&
      row.export_limit_kw !== undefined &&
      row.peak_demand_kw > row.export_limit_kw) ||
    (row.voltage_violations_count !== undefined && row.voltage_violations_count > 0);
  if (breach) return 'failed';
  const near =
    (row.peak_demand_kw !== undefined &&
      row.import_limit_kw !== undefined &&
      row.peak_demand_kw > row.import_limit_kw * 0.95) ||
    (row.peak_demand_kw !== undefined &&
      row.export_limit_kw !== undefined &&
      row.peak_demand_kw > row.export_limit_kw * 0.95);
  return near ? 'warning' : 'compliant';
}

function complianceLabel(row: ComparisonRow): { glyph: string; text: string; tone: string } {
  const status = complianceOf(row);
  if (status === 'failed') {
    const violations =
      row.voltage_violations_count !== undefined && row.voltage_violations_count > 0
        ? `${row.voltage_violations_count} violations`
        : row.status === 'failed'
          ? 'Failed'
          : 'Limit breached';
    return { glyph: '↯', text: violations, tone: 'text-violation border-violation/30' };
  }
  if (status === 'warning') return { glyph: '⚠', text: 'Near limit', tone: 'text-sun border-sun/30' };
  return { glyph: '✓', text: 'Compliant', tone: 'text-energy border-energy/30' };
}

export function ComparisonMatrix({ rows, defaultBaseline = 'rule_based' }: ComparisonMatrixProps) {
  const [baselineKey, setBaselineKey] = useState(
    rows.some((row) => row.key === defaultBaseline) ? defaultBaseline : (rows[0]?.key ?? ''),
  );

  const baseline = useMemo(() => rows.find((row) => row.key === baselineKey), [rows, baselineKey]);

  return (
    <section className="glass-card p-4" aria-label="Strategy comparison matrix">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
        <h2 className="text-body-lg font-display text-text">Metric matrix</h2>
        <div className="flex items-center gap-2">
          <label htmlFor="baseline-strategy" className="text-caption text-text-muted">
            Baseline
          </label>
          <select
            id="baseline-strategy"
            className="bg-surface text-body-sm text-text border border-border rounded px-2 py-1"
            value={baselineKey}
            onChange={(event) => setBaselineKey(event.target.value)}
          >
            {rows.map((row) => (
              <option key={row.key} value={row.key}>
                {row.name}
              </option>
            ))}
          </select>
        </div>
      </div>

      <p className="text-caption text-text-muted mb-3" aria-live="polite">
        Comparing against {baseline?.name ?? 'no baseline'}. Deltas are shown for completed strategies only.
      </p>

      <div className="overflow-x-auto">
        <table className="w-full text-left">
          <caption className="sr-only">
            Strategy comparison metrics with deltas against the selected baseline
          </caption>
          <thead>
            <tr className="text-caption text-text-muted">
              <th scope="col" className="py-2 pr-4">Strategy</th>
              <th scope="col" className="py-2 pr-4">Total cost</th>
              <th scope="col" className="py-2 pr-4">Δ cost</th>
              <th scope="col" className="py-2 pr-4">Carbon</th>
              <th scope="col" className="py-2 pr-4">Δ carbon</th>
              <th scope="col" className="py-2 pr-4">Grid import</th>
              <th scope="col" className="py-2 pr-4">Grid export</th>
              <th scope="col" className="py-2 pr-4">Voltage violations</th>
              <th scope="col" className="py-2 pr-4">Compliance</th>
              <th scope="col" className="py-2">Records</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const failed = row.status !== 'completed';
              const isBaseline = baselineKey === row.key;
              const costDelta =
                !failed && !isBaseline && baseline
                  ? {
                      value:
                        row.total_cost !== undefined && baseline.total_cost !== undefined
                          ? row.total_cost - baseline.total_cost
                          : null,
                      display: formatPercentChange(row.total_cost, baseline?.total_cost),
                      valence:
                        row.total_cost !== undefined && baseline?.total_cost !== undefined
                          ? row.total_cost > baseline.total_cost
                            ? ('negative' as const)
                            : row.total_cost < baseline.total_cost
                              ? ('positive' as const)
                              : ('neutral' as const)
                          : ('neutral' as const),
                      baselineLabel: `${baseline?.name ?? 'baseline'} baseline`,
                    }
                  : null;
              const carbonDelta =
                !failed && !isBaseline && baseline
                  ? {
                      value:
                        row.carbon_emissions_kg !== undefined && baseline.carbon_emissions_kg !== undefined
                          ? row.carbon_emissions_kg - baseline.carbon_emissions_kg
                          : null,
                      display:
                        row.carbon_emissions_kg !== undefined && baseline.carbon_emissions_kg !== undefined
                          ? formatDelta(
                              row.carbon_emissions_kg - baseline.carbon_emissions_kg,
                              ' kg CO₂',
                            )
                          : '—',
                      valence:
                        row.carbon_emissions_kg !== undefined && baseline.carbon_emissions_kg !== undefined
                          ? row.carbon_emissions_kg > baseline.carbon_emissions_kg
                            ? ('negative' as const)
                            : row.carbon_emissions_kg < baseline.carbon_emissions_kg
                              ? ('positive' as const)
                              : ('neutral' as const)
                          : ('neutral' as const),
                      baselineLabel: `${baseline?.name ?? 'baseline'} baseline`,
                    }
                  : null;

              const chip = complianceLabel(row);
              const importBreach =
                row.peak_demand_kw !== undefined &&
                row.import_limit_kw !== undefined &&
                row.peak_demand_kw > row.import_limit_kw;
              const exportBreach =
                row.peak_demand_kw !== undefined &&
                row.export_limit_kw !== undefined &&
                row.peak_demand_kw > row.export_limit_kw;
              const voltageBreach =
                row.max_voltage_pu !== undefined && row.max_voltage_pu > 1.05;

              return (
                <tr key={row.key} className="border-t border-border-subtle text-body-sm align-top">
                  <th scope="row" className="py-2 pr-4 font-body font-medium text-text text-left">
                    <span className="block">{row.name}</span>
                    {failed ? (
                      <span className="text-caption text-violation">
                        {row.status === 'failed' ? 'Run failed' : 'Run pending'}
                        {row.failure_reason ? ` · ${row.failure_reason}` : ''}
                      </span>
                    ) : null}
                    {isBaseline ? (
                      <span className="text-caption text-text-muted">baseline</span>
                    ) : null}
                  </th>
                  <td className="py-2 pr-4 font-mono whitespace-nowrap">
                    {row.total_cost !== undefined ? formatCost(row.total_cost) : NO_RECORD}
                  </td>
                  <td className="py-2 pr-4 whitespace-nowrap">
                    {costDelta ? (
                      <DeltaValue delta={costDelta} />
                    ) : (
                      <span className="text-text-muted">—</span>
                    )}
                  </td>
                  <td className="py-2 pr-4 font-mono whitespace-nowrap">
                    {row.carbon_emissions_kg !== undefined
                      ? formatCarbon(row.carbon_emissions_kg)
                      : NO_RECORD}
                  </td>
                  <td className="py-2 pr-4 whitespace-nowrap">
                    {carbonDelta ? (
                      <DeltaValue delta={carbonDelta} />
                    ) : (
                      <span className="text-text-muted">—</span>
                    )}
                  </td>
                  <td className="py-2 pr-4 font-mono whitespace-nowrap">
                    {row.grid_import_kwh !== undefined
                      ? `${formatCount(row.grid_import_kwh)} kWh`
                      : NO_RECORD}
                    {importBreach ? (
                      <span className="block text-caption text-violation whitespace-normal">
                        peak demand {row.peak_demand_kw} kW / limit {row.import_limit_kw} kW
                      </span>
                    ) : null}
                  </td>
                  <td className="py-2 pr-4 font-mono whitespace-nowrap">
                    {row.grid_export_kwh !== undefined
                      ? `${formatCount(row.grid_export_kwh)} kWh`
                      : NO_RECORD}
                    {exportBreach ? (
                      <span className="block text-caption text-violation whitespace-normal">
                        peak demand {row.peak_demand_kw} kW / limit {row.export_limit_kw} kW
                      </span>
                    ) : null}
                  </td>
                  <td className="py-2 pr-4 font-mono whitespace-nowrap">
                    {row.voltage_violations_count !== undefined
                      ? `${formatCount(row.voltage_violations_count)} · max ${formatPu(row.max_voltage_pu)}`
                      : NO_RECORD}
                    {voltageBreach ? (
                      <span className="block text-caption text-violation whitespace-normal">
                        over the {VOLTAGE_LIMIT} limit
                      </span>
                    ) : null}
                  </td>
                  <td className="py-2 pr-4">
                    <span
                      className={clsx(
                        'inline-flex items-center gap-1 px-2 py-0.5 rounded border text-caption font-medium',
                        chip.tone,
                      )}
                    >
                      <span aria-hidden="true">{chip.glyph}</span>
                      <span>{chip.text}</span>
                    </span>
                  </td>
                  <td className="py-2">
                    {row.run_id ? (
                      <div className="flex flex-col gap-1">
                        <Link
                          to={`/runs/${row.run_id}/report`}
                          className="underline underline-offset-4 hover:no-underline"
                        >
                          report
                        </Link>
                        <Link
                          to={`/runs/${row.run_id}`}
                          className="underline underline-offset-4 hover:no-underline"
                        >
                          run
                        </Link>
                      </div>
                    ) : (
                      <span className="text-text-muted">—</span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export default ComparisonMatrix;
