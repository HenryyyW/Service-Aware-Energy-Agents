import { describe, it, expect } from 'vitest'
import { readFileSync } from 'fs'
import {
  DARK,
  LIGHT_GE,
  LIGHT_SCHNEIDER,
  PALETTES,
  type PaletteTokens,
  type ThemeId,
  type ScalarKey,
  contrast,
  relativeLuminance,
  tokenToCssVar,
} from './palette'

const css = readFileSync('src/index.css', 'utf8')

/** Extract the balanced-brace CSS declaration block starting at `marker` (search from `from`). */
function blockCss(marker: string, from = 0): string {
  const start = css.indexOf(marker, from)
  if (start === -1) throw new Error(`CSS block not found: ${marker}`)
  let i = css.indexOf('{', start)
  let depth = 0
  for (; i < css.length; i++) {
    if (css[i] === '{') depth++
    else if (css[i] === '}') {
      depth--
      if (depth === 0) return css.slice(start, i + 1)
    }
  }
  throw new Error(`Unbalanced braces in block: ${marker}`)
}

const darkTheme = blockCss('@theme')
const lightShared = blockCss(':root[data-theme="ge"],')
const geTheme = blockCss(':root[data-theme="ge"] {')
const schneiderTheme = blockCss(':root[data-theme="schneider"] {', css.indexOf('/* Schneider Electric — Schneider green primary */'))

function cssVar(key: string): string {
  // palette.ts keys are camelCase (sevCritical); CSS custom properties are kebab-case (--color-sev-critical)
  return `--color-${key.replace(/([a-z0-9])([A-Z])/g, '$1-$2').toLowerCase()}`
}

function tokenValue(blockCss: string, key: string): string | null {
  const m = blockCss.match(new RegExp(`${cssVar(key)}:\\s*([^;]+);`))
  return m ? m[1].trim() : null
}

/** Resolve a scalar token's CSS value for a theme: theme override → shared light → dark. */
function resolveCss(key: string, themeId: 'dark' | 'ge' | 'schneider'): string | null {
  const themeBlock =
    themeId === 'dark' ? darkTheme : themeId === 'ge' ? geTheme : schneiderTheme
  const direct = tokenValue(themeBlock, key)
  if (direct) return direct
  if (themeId !== 'dark') {
    const shared = tokenValue(lightShared, key)
    if (shared) return shared
  }
  return tokenValue(darkTheme, key)
}

function normalize(value: string): string {
  return value.replace(/\s+/g, '').toLowerCase()
}

/** Scalar palette tokens (ramps are arrays, handled separately). */
const SCALAR_KEYS: Array<keyof Omit<typeof DARK, 'rampVoltage' | 'rampLoading' | 'rampPrice'>> = [
  'sevCritical',
  'sevWarning',
  'sevSelected',
  'sevNormal',
  'textSubtle',
  'assetPv',
  'assetBattery',
  'assetEv',
  'assetGrid',
  'assetLoad',
  'assetFlex',
  'assetPricingLow',
  'assetPricingMid',
  'assetPricingHigh',
  'deltaUp',
  'deltaDown',
  'focusRing',
  'primary',
]

const PALETTE_BY_THEME: Record<ThemeId, PaletteTokens> = {
  dark: DARK,
  ge: LIGHT_GE,
  schneider: LIGHT_SCHNEIDER,
}

describe('palette.ts → index.css drift', () => {
  it('every scalar palette token has a matching CSS custom property in every theme', () => {
    for (const themeId of ['dark', 'ge', 'schneider'] as const) {
      const tokens = PALETTE_BY_THEME[themeId]
      for (const key of SCALAR_KEYS) {
        const expected = tokens[key]
        const actual = resolveCss(key, themeId)
        expect(actual, `${themeId} ${key} (${tokenToCssVar(key)})`).not.toBeNull()
        expect(normalize(actual!), `${themeId} ${key} drift`).toBe(normalize(expected))
      }
    }
  })

  it('every ramp stop has a matching CSS custom property in every theme', () => {
    const ramps: Record<string, readonly string[]> = {
      'ramp-voltage': DARK.rampVoltage,
      'ramp-loading': DARK.rampLoading,
      'ramp-price': DARK.rampPrice,
    }
    for (const [rampName, stops] of Object.entries(ramps)) {
      stops.forEach((expected, index) => {
        const key = `${rampName}-${index}`
        const actual = resolveCss(key, 'dark')
        expect(actual, `${key} drift`).not.toBeNull()
        expect(normalize(actual!), `${key} drift`).toBe(normalize(expected))
        // light themes share ramps (theme-independent per PDL §2.4)
        expect(resolveCss(key, 'ge'), `${key} ge`).not.toBeNull()
        expect(resolveCss(key, 'schneider'), `${key} schneider`).not.toBeNull()
      })
    }
  })

  it('no palette-family CSS custom property is missing from palette.ts', () => {
    // Match full palette-family token names (kebab-case), e.g. --color-sev-critical
    const paletteFamily = /--color-(sev-[a-z0-9-]+|asset-[a-z0-9-]+|delta-[a-z0-9-]+|focus-ring|primary|text-subtle|ramp-[a-z0-9-]+)/g
    const declared = [...css.matchAll(paletteFamily)].map((m) => m[0])
    const paletteVars = new Set(SCALAR_KEYS.map((k) => tokenToCssVar(k)))
    ;['ramp-voltage-0', 'ramp-voltage-1', 'ramp-voltage-2', 'ramp-voltage-3', 'ramp-voltage-4', 'ramp-loading-0', 'ramp-loading-1', 'ramp-price-0', 'ramp-price-1'].forEach((k) => {
      paletteVars.add(`--color-${k}`)
    })
    for (const v of declared) {
      expect(paletteVars.has(v), `undeclared palette token ${v}`).toBe(true)
    }
  })
})

// Tokens asserted as TEXT (WCAG AA ≥ 4.5:1 on the theme background).
const TEXT_TOKENS: Array<ScalarKey> = [
  'sevCritical',
  'sevWarning',
  'sevSelected',
  'sevNormal',
  'textSubtle',
  'assetBattery',
  'assetLoad',
  'deltaUp',
  'deltaDown',
]
// Tokens asserted as GRAPHIC/UI (WCAG ≥ 3:1 on the theme background).
const GRAPHIC_TOKENS: Array<ScalarKey> = [
  'assetPv',
  'assetEv',
  'assetGrid',
  'assetFlex',
  'assetPricingLow',
  'assetPricingMid',
  'assetPricingHigh',
]

const BG_BY_THEME: Record<'dark' | 'ge' | 'schneider', string> = {
  dark: '#0A0F1A',
  ge: '#FFFFFF',
  schneider: '#FFFFFF',
}

describe('WCAG contrast (palette.test.ts)', () => {
  it('text tokens reach ≥ 4.5:1 on every theme background', () => {
    for (const themeId of ['dark', 'ge', 'schneider'] as const) {
      const bg = BG_BY_THEME[themeId]
      const palette = PALETTES[themeId] as unknown as Record<ScalarKey, string>
      for (const key of TEXT_TOKENS) {
        const ratio = contrast(palette[key], bg)
        expect(ratio).toBeGreaterThanOrEqual(4.5)
      }
    }
  })

  it('graphic tokens reach ≥ 3:1 on every theme background', () => {
    for (const themeId of ['dark', 'ge', 'schneider'] as const) {
      const bg = BG_BY_THEME[themeId]
      const palette = PALETTES[themeId] as unknown as Record<ScalarKey, string>
      for (const key of GRAPHIC_TOKENS) {
        const ratio = contrast(palette[key], bg)
        expect(ratio).toBeGreaterThanOrEqual(3)
      }
    }
  })

  it('primary: GE/dark ≥ 4.5 text, Schneider ≥ 3 graphic (brand, not body text)', () => {
    expect(contrast(DARK.primary, '#0A0F1A')).toBeGreaterThanOrEqual(4.5)
    expect(contrast(LIGHT_GE.primary, '#FFFFFF')).toBeGreaterThanOrEqual(4.5)
    expect(contrast(LIGHT_SCHNEIDER.primary, '#FFFFFF')).toBeGreaterThanOrEqual(3)
  })

  it('focusRing: dark/GE ≥ 4.5 text, Schneider ≥ 3 graphic (brand)', () => {
    expect(contrast(DARK.focusRing, '#0A0F1A')).toBeGreaterThanOrEqual(4.5)
    expect(contrast(LIGHT_GE.focusRing, '#FFFFFF')).toBeGreaterThanOrEqual(4.5)
    expect(contrast(LIGHT_SCHNEIDER.focusRing, '#FFFFFF')).toBeGreaterThanOrEqual(3)
  })

  it('relativeLuminance and contrast helpers are deterministic', () => {
    expect(relativeLuminance('#000000')).toBeCloseTo(0, 4)
    expect(relativeLuminance('#FFFFFF')).toBeCloseTo(1, 4)
    expect(contrast('#FFFFFF', '#000000')).toBeCloseTo(21, 4)
  })
})
