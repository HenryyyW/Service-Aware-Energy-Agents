/**
 * SAEA single source of truth for semantic color tokens.
 *
 * Consumers:
 *  - `src/index.css`            CSS custom properties (@theme + [data-theme]) — kept in sync by `palette.test.ts` drift test
 *  - deck.gl canvas layers      `toRgba(token, alpha)` → [r,g,b,a] for getFillColor/getLineColor/getColor
 *  - charts / components        hex values read directly for strokes, fills, text
 *
 * Rule: no component may write a hard-coded hex/rgba semantic colour. Data ramps
 * (voltage / loading / price) are theme-independent per PDL §2.4; chrome/accent
 * colours vary by theme (dark = canvas, ge / schneider = light enterprise).
 *
 * Contrast values (WCAG 2.1 relative luminance) are asserted in palette.test.ts:
 * text pairs ≥ 4.5:1, graphic/UI pairs ≥ 3:1, on every theme background.
 */

export type ThemeId = 'dark' | 'ge' | 'schneider';

export type RampKey = 'rampVoltage' | 'rampLoading' | 'rampPrice';
export type ScalarKey = Exclude<keyof PaletteTokens, RampKey>;

export interface PaletteTokens {
  /* Severity (violation / warning / selected / normal) */
  sevCritical: string;
  sevWarning: string;
  sevSelected: string;
  sevNormal: string;
  /* Secondary / muted text */
  textSubtle: string;
  /* Surface (glass / panel cards) — theme-dependent opacity over page bg.
     Dark: translucent dark. Light: translucent white. Never hard-coded dark
     on light themes (that was the PDL "明暗混搭" contrast bug). */
  surface1: string;
  surface2: string;
  /* Assets (physics-meaningful, never merged with severity) */
  assetPv: string;
  assetBattery: string;
  assetEv: string;
  assetGrid: string;
  assetLoad: string;
  assetFlex: string;
  assetPricingLow: string;
  assetPricingMid: string;
  assetPricingHigh: string;
  /* Directional deltas (valence set by business semantics, not +/-) */
  deltaUp: string;
  deltaDown: string;
  /* Interaction */
  focusRing: string;
  primary: string;
  /* Data ramps (theme-independent) */
  rampVoltage: readonly string[];
  rampLoading: readonly string[];
  rampPrice: readonly string[];
}

/** Convert a `#RRGGBB` hex string to a deck.gl-friendly [r, g, b, a] array. */
export function toRgba(hex: string, alpha: number): [number, number, number, number] {
  const h = hex.replace('#', '');
  const bigint = parseInt(h, 16);
  const r = (bigint >> 16) & 255;
  const g = (bigint >> 8) & 255;
  const b = bigint & 255;
  return [r, g, b, Math.round(alpha * 255)];
}

/** Relative luminance per WCAG 2.1 (sRGB). */
export function relativeLuminance(hex: string): number {
  const s = (c: number) => {
    const v = c / 255;
    return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
  };
  const [r, g, b] = toRgba(hex, 1).slice(0, 3);
  return 0.2126 * s(r) + 0.7152 * s(g) + 0.0722 * s(b);
}

/** WCAG 2.1 contrast ratio between two colours. */
export function contrast(a: string, b: string): number {
  const L1 = relativeLuminance(a);
  const L2 = relativeLuminance(b);
  const lighter = Math.max(L1, L2);
  const darker = Math.min(L1, L2);
  return (lighter + 0.05) / (darker + 0.05);
}

const RAMPS = {
  rampVoltage: ['#1E40AF', '#10B981', '#22C55E', '#F59E0B', '#DC2626'],
  rampLoading: ['#075985', '#00C0EF'],
  rampPrice: ['#005d94', '#00C0EF'],
} as const;

/**
 * Dark (canvas) theme. All text pairs ≥ 4.5:1, graphic pairs ≥ 3:1 on #0A0F1A.
 */
export const DARK: PaletteTokens = {
  sevCritical: '#EF4444',     // 5.09 ✅ text
  sevWarning: '#F59E0B',      // 8.92 ✅ text
  sevSelected: '#3B82F6',     // 5.21 ✅ text
  sevNormal: '#10B981',       // 7.55 ✅ text
  textSubtle: '#7A8CA6',      // 5.59 ✅ text (was #64748B ❌ 4.03)
  surface1: 'rgba(17, 24, 39, 0.6)',   // glass card bg on dark
  surface2: 'rgba(17, 24, 39, 0.8)',   // panel bg on dark
  assetPv: '#00C0EF',         // 8.93 ✅
  assetBattery: '#8B5CF6',    // 4.52 ✅ text (barely)
  assetEv: '#06B6D4',         // 7.89 ✅
  assetGrid: '#4AC9E3',       // 9.81 ✅
  assetLoad: '#F43F5E',       // 5.22 ✅ text
  assetFlex: '#F97316',       // 6.83 ✅ (warm flex family, preserved)
  assetPricingLow: '#C99A6A', // 7.58 ✅
  assetPricingMid: '#B9A48C', // 7.98 ✅
  assetPricingHigh: '#D8BE9E',// 10.75 ✅
  deltaUp: '#10B981',         // 7.55 ✅
  deltaDown: '#F43F5E',       // 5.22 ✅ text
  focusRing: '#00C0EF',       // 8.93 ✅
  primary: '#00C0EF',         // 8.93 ✅
  ...RAMPS,
};

/**
 * GE Vernova light theme (evergreen #005e60 + lime #c8ff08 accent).
 * All text pairs ≥ 4.5:1, graphic pairs ≥ 3:1 on #FFFFFF.
 */
export const LIGHT_GE: PaletteTokens = {
  sevCritical: '#B3261E',     // 6.54 ✅ text
  sevWarning: '#B45309',      // 5.02 ✅ text
  sevSelected: '#1D4ED8',     // 6.70 ✅ text
  sevNormal: '#15803D',       // 5.02 ✅ text
  textSubtle: '#4B5563',      // 7.56 ✅ text on page bg (card 4.83 ✅)
  surface1: 'rgba(255, 255, 255, 0.75)',   // glass card bg on light
  surface2: 'rgba(255, 255, 255, 0.6)',    // panel bg on light
  assetPv: '#0369A1',         // 5.93 ✅
  assetBattery: '#6D28D9',    // 7.10 ✅
  assetEv: '#0E7490',         // 5.36 ✅
  assetGrid: '#075985',       // 7.56 ✅
  assetLoad: '#B3261E',       // 6.54 ✅ text
  assetFlex: '#C2410C',       // 5.18 ✅
  assetPricingLow: '#7C5A36', // 6.23 ✅
  assetPricingMid: '#8A6D3F', // 4.84 ✅
  assetPricingHigh: '#9A5A1E',// third deep value (baseline)
  deltaUp: '#15803D',         // 5.02 ✅
  deltaDown: '#B3261E',       // 6.54 ✅ text
  focusRing: '#005E60',       // 7.58 ✅
  primary: '#005E60',         // GE brand
  ...RAMPS,
};

/**
 * Schneider Electric light theme (green #2e9e45 primary).
 * Semantic (non-brand) tokens shared with GE; brand tokens differ.
 */
export const LIGHT_SCHNEIDER: PaletteTokens = {
  ...LIGHT_GE,
  primary: '#1E6B2A',   // white text 6.58:1 on white (contrast-safe)
  focusRing: '#2E9E45', // brand green, graphic-only (≥ 3:1 on white)
};

export const PALETTES: Record<ThemeId, PaletteTokens> = {
  dark: DARK,
  ge: LIGHT_GE,
  schneider: LIGHT_SCHNEIDER,
};

/** Resolve a scalar token for a theme, falling back to dark. */
export function getToken(theme: ThemeId, key: ScalarKey): string {
  return PALETTES[theme][key];
}

/** CSS custom-property name for a scalar palette key. */
export function tokenToCssVar(key: ScalarKey): string {
  const map: Record<ScalarKey, string> = {
    sevCritical: '--color-sev-critical',
    sevWarning: '--color-sev-warning',
    sevSelected: '--color-sev-selected',
    sevNormal: '--color-sev-normal',
    textSubtle: '--color-text-subtle',
    surface1: '--color-surface-1',
    surface2: '--color-surface-2',
    assetPv: '--color-asset-pv',
    assetBattery: '--color-asset-battery',
    assetEv: '--color-asset-ev',
    assetGrid: '--color-asset-grid',
    assetLoad: '--color-asset-load',
    assetFlex: '--color-asset-flex',
    assetPricingLow: '--color-asset-pricing-low',
    assetPricingMid: '--color-asset-pricing-mid',
    assetPricingHigh: '--color-asset-pricing-high',
    deltaUp: '--color-delta-up',
    deltaDown: '--color-delta-down',
    focusRing: '--color-focus-ring',
    primary: '--color-primary',
  };
  return map[key];
}

/** Read a scalar palette token from the live `<html>` CSS custom properties and convert to deck.gl RGBA. */
export function cssVarRgba(key: ScalarKey, alpha: number): [number, number, number, number] {
  if (typeof document === 'undefined') {
    return toRgba(DARK[key], alpha);
  }
  const value = getComputedStyle(document.documentElement)
    .getPropertyValue(tokenToCssVar(key))
    .trim();
  return value ? toRgba(value, alpha) : toRgba(DARK[key], alpha);
}
