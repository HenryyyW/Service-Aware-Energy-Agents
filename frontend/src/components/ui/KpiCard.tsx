/**
 * KPI tile for run metrics — Product Design Lead, Stage 1 content spec §2.
 *
 * Delta rules (canonical):
 *  - always sign + arrow + text; colour is only a secondary cue, never the
 *    sole carrier of meaning;
 *  - the arrow follows the business valence (a cost increase is negative even
 *    when the number went up); the sign follows the number itself;
 *  - the baseline is announced to assistive technology, not left to colour;
 *  - a missing metric reads `no record`, never 0.
 */
import { clsx } from 'clsx';
import { NO_RECORD } from '../../utils/format';

export type DeltaValence = 'positive' | 'negative' | 'neutral';

export interface KpiDelta {
  /** Signed change; the sign is always rendered explicitly. */
  value: number | null | undefined;
  /** Pre-formatted magnitude, e.g. `2.3%` or `5`. */
  display?: string;
  /** Business valence of the change (cost increase = negative). */
  valence?: DeltaValence;
  /** What the delta is measured against, announced to assistive tech. */
  baselineLabel: string;
}

export interface KpiCardProps {
  label: string;
  /** Pre-formatted value, or a raw number. `null`/`undefined` → `no record`. */
  value: string | number | null | undefined;
  /** Rendered next to the value, e.g. `MWh`. */
  unit?: string;
  delta?: KpiDelta | null;
  href?: string;
  icon?: React.ReactNode;
  className?: string;
}

export function DeltaValue({ delta, className }: { delta: KpiDelta; className?: string }) {
  const valence = delta.valence ?? 'neutral';
  const value = delta.value;

  if (value === null || value === undefined || Number.isNaN(value)) {
    return (
      <span className={clsx('text-caption text-text-muted', className)} title={delta.baselineLabel}>
        —
      </span>
    );
  }

  const magnitude =
    delta.display ?? Math.abs(value).toLocaleString('en-US', { maximumFractionDigits: 2 });
  // A pre-formatted magnitude may already carry its sign (`+10%`, `−5`).
  const sign =
    magnitude.startsWith('+') || magnitude.startsWith('−')
      ? ''
      : value > 0
        ? '+'
        : value < 0
          ? '−'
          : '';
  const arrow = valence === 'positive' ? '▲' : valence === 'negative' ? '▼' : '→';
  const tone =
    valence === 'positive'
      ? 'text-delta-up'
      : valence === 'negative'
        ? 'text-delta-down'
        : 'text-text-muted';

  return (
    <span className={clsx('text-caption inline-flex items-center gap-1', tone, className)}>
      <span aria-hidden="true">
        {sign}
        {magnitude}
      </span>
      <span aria-hidden="true">{arrow}</span>
      <span className="sr-only"> versus {delta.baselineLabel}</span>
    </span>
  );
}

export function KpiCard({ label, value, unit, delta, href, icon, className }: KpiCardProps) {
  const missing = value === null || value === undefined || value === '';
  const display = missing ? NO_RECORD : value;

  const body = (
    <>
      <div className="flex items-start justify-between gap-2">
        <span className="text-caption text-text-muted">{label}</span>
        {icon ? <span className="text-text-muted" aria-hidden="true">{icon}</span> : null}
      </div>
      <div className={clsx('font-display text-display-m', missing ? 'text-text-muted' : 'text-text')}>
        {display}
        {!missing && unit ? (
          <span className="text-body-sm text-text-muted ml-1">{unit}</span>
        ) : null}
      </div>
      {delta ? <DeltaValue delta={delta} /> : null}
    </>
  );

  if (href) {
    return (
      <a
        href={href}
        className={clsx('glass-card p-4 flex flex-col gap-1 hover:border-border-strong', className)}
      >
        {body}
      </a>
    );
  }

  return <div className={clsx('glass-card p-4 flex flex-col gap-1', className)}>{body}</div>;
}

export default KpiCard;
