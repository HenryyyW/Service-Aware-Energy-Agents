import { describe, it, expect } from 'vitest'
import {
  NO_DELTA,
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
} from './format'

describe('metric formatting (Stage 1 content spec §2)', () => {
  it('renders a missing metric as `no record`, never 0 or blank', () => {
    expect(formatCost(null)).toBe(NO_RECORD)
    expect(formatCost(undefined)).toBe(NO_RECORD)
    expect(formatCost(Number.NaN)).toBe(NO_RECORD)
    expect(formatMwh(null)).toBe(NO_RECORD)
    expect(formatCarbon(null)).toBe(NO_RECORD)
    expect(formatCount(null)).toBe(NO_RECORD)
    expect(formatPu(null)).toBe(NO_RECORD)
    expect(formatPercent(null)).toBe(NO_RECORD)
  })

  it('formats cost with 0 decimals and a thousands separator', () => {
    expect(formatCost(12450)).toBe('$12,450')
    expect(formatCost(1245.5)).toBe('$1,246')
    expect(formatCost(0)).toBe('$0')
  })

  it('formats energy as MWh with 2 decimals and carbon as kg CO₂', () => {
    expect(formatMwh(1240)).toBe('1.24 MWh')
    expect(formatCarbon(1234)).toBe('1,234 kg CO₂')
    expect(formatPu(1.07)).toBe('1.07 pu')
  })

  it('always gives a delta an explicit sign', () => {
    expect(formatDelta(2.3, '%')).toBe('+2.3%')
    expect(formatDelta(-5)).toBe('−5')
    expect(formatDelta(0)).toBe('0')
    expect(formatDelta(null)).toBe(NO_DELTA)
  })

  it('cannot compute a percent change without a usable baseline', () => {
    expect(formatPercentChange(120, 100)).toBe('+20%')
    expect(formatPercentChange(120, null)).toBe(NO_DELTA)
    expect(formatPercentChange(120, 0)).toBe(NO_DELTA)
  })

  it('formats durations as mm:ss or h:mm:ss', () => {
    const start = '2026-11-29T10:00:00Z'
    expect(formatDuration(start, '2026-11-29T10:02:03Z')).toBe('02:03')
    expect(formatDuration(start, '2026-11-29T11:30:00Z')).toBe('1:30:00')
    expect(formatDuration(null)).toBe(NO_RECORD)
  })

  it('formats relative time with a readable unit', () => {
    const now = Date.parse('2026-11-29T12:00:00Z')
    expect(formatRelativeTime('2026-11-29T11:57:00Z', now)).toBe('3 min ago')
    expect(formatRelativeTime('2026-11-29T11:59:30Z', now)).toBe('just now')
    expect(formatRelativeTime('2026-11-29T09:00:00Z', now)).toBe('3 h ago')
    expect(formatRelativeTime(null, now)).toBe(NO_RECORD)
  })

  it('formats the clock time that accompanies a relative time', () => {
    expect(formatClockTime('2026-11-29T14:02:00Z')).toMatch(/\d{2}:\d{2}/)
    expect(formatClockTime(null)).toBe(NO_RECORD)
  })
})
