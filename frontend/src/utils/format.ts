/**
 * Run-metric formatting — Product Design Lead, Stage 1 content spec §2.
 *
 * Rules enforced here:
 *  - a missing metric renders as `no record`, never as 0, blank or "Unknown";
 *  - currency uses 0 decimals with thousands separators (`$12,450`);
 *  - energy uses MWh with 2 decimals, carbon uses kg CO₂ with 0 decimals;
 *  - deltas always carry an explicit sign (`+2.3%`, `−5`), never a bare number.
 */

export const NO_RECORD = 'no record';

/** The dash used where a delta cannot be computed (e.g. no baseline run). */
export const NO_DELTA = '—';

function isMissing(value: number | null | undefined): boolean {
  return value === null || value === undefined || Number.isNaN(value);
}

/** `$12,450` — 0 decimals, thousands separator. */
export function formatCost(value: number | null | undefined): string {
  if (isMissing(value)) return NO_RECORD;
  return `$${Math.round(value as number).toLocaleString('en-US')}`;
}

/** `1.24 MWh` — input in kWh, 2 decimals. */
export function formatMwh(kwh: number | null | undefined): string {
  if (isMissing(kwh)) return NO_RECORD;
  return `${((kwh as number) / 1000).toFixed(2)} MWh`;
}

/** `123 kg CO₂` — 0 decimals. */
export function formatCarbon(kg: number | null | undefined): string {
  if (isMissing(kg)) return NO_RECORD;
  return `${Math.round(kg as number).toLocaleString('en-US')} kg CO₂`;
}

/** Integer with thousands separator. */
export function formatCount(value: number | null | undefined): string {
  if (isMissing(value)) return NO_RECORD;
  return Math.round(value as number).toLocaleString('en-US');
}

/** `1.07 pu`. */
export function formatPu(value: number | null | undefined): string {
  if (isMissing(value)) return NO_RECORD;
  return `${(value as number).toFixed(2)} pu`;
}

/** `67.0%`. */
export function formatPercent(value: number | null | undefined, digits = 1): string {
  if (isMissing(value)) return NO_RECORD;
  return `${(value as number).toFixed(digits)}%`;
}

/**
 * Signed delta: always an explicit `+` or `−` (U+2212), never a bare number.
 * `formatDelta(2.3, '%')` → `+2.3%`; `formatDelta(-5)` → `−5`.
 */
export function formatDelta(value: number | null | undefined, suffix = ''): string {
  if (isMissing(value)) return NO_DELTA;
  const n = value as number;
  const sign = n > 0 ? '+' : n < 0 ? '−' : '';
  const magnitude = Math.abs(n).toLocaleString('en-US', { maximumFractionDigits: 2 });
  return `${sign}${magnitude}${suffix}`;
}

/**
 * Percent change between two values, or `—` when it cannot be computed
 * (missing baseline or a zero baseline).
 */
export function formatPercentChange(
  current: number | null | undefined,
  previous: number | null | undefined,
): string {
  if (isMissing(current) || isMissing(previous) || (previous as number) === 0) return NO_DELTA;
  const pct = (((current as number) - (previous as number)) / Math.abs(previous as number)) * 100;
  return formatDelta(pct, '%');
}

/** `mm:ss` or `h:mm:ss` between two timestamps. */
export function formatDuration(startIso?: string | null, endIso?: string | null): string {
  if (!startIso) return NO_RECORD;
  const start = Date.parse(startIso);
  const end = endIso ? Date.parse(endIso) : Date.now();
  if (Number.isNaN(start) || Number.isNaN(end)) return NO_RECORD;
  const totalSeconds = Math.max(0, Math.round((end - start) / 1000));
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  const pad = (v: number) => String(v).padStart(2, '0');
  return hours > 0 ? `${hours}:${pad(minutes)}:${pad(seconds)}` : `${pad(minutes)}:${pad(seconds)}`;
}

/** `just now`, `3 min ago`, `2 h ago`, `4 d ago`. */
export function formatRelativeTime(iso?: string | null, now: number = Date.now()): string {
  if (!iso) return NO_RECORD;
  const timestamp = Date.parse(iso);
  if (Number.isNaN(timestamp)) return NO_RECORD;
  const seconds = Math.round((now - timestamp) / 1000);
  if (seconds < 60) return 'just now';
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  return `${Math.floor(hours / 24)} d ago`;
}

/** Absolute timestamp shown next to a relative one: `14:02`. */
export function formatClockTime(iso?: string | null): string {
  if (!iso) return NO_RECORD;
  const timestamp = Date.parse(iso);
  if (Number.isNaN(timestamp)) return NO_RECORD;
  return new Date(timestamp).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
}
