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
  // Last declaration wins inside a rule, exactly like the CSS cascade.
  const matches = [...blockCss.matchAll(new RegExp(`${cssVar(key)}:\\s*([^;]+);`, 'g'))]
  return matches.length ? matches[matches.length - 1][1].trim() : null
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

  it('the semantic warning alias is the severity warning, never the grid colour', () => {
    // Regression: `--color-warning` was re-declared as `var(--color-grid)` in
    // the dark theme, so every warning was painted in the IEEE grid blue
    // while the canvas layer painted the same severity in amber — two
    // sources of truth for one meaning. The alias must follow
    // `--color-sev-warning` in every theme.
    const deref = (value: string | null, themeId: 'dark' | 'ge' | 'schneider') => {
      if (!value) return null
      const ref = value.match(/^var\((--[a-z0-9-]+)\)$/i)
      if (!ref) return value
      return resolveCss(ref[1].replace(/^--color-/, ''), themeId)
    }

    for (const themeId of ['dark', 'ge', 'schneider'] as const) {
      const alias = deref(resolveCss('warning', themeId), themeId)
      const severity = resolveCss('sevWarning', themeId)
      const grid = resolveCss('grid', themeId)
      expect(alias, `${themeId} --color-warning`).not.toBeNull()
      expect(normalize(alias!), `${themeId} --color-warning`).toBe(normalize(severity!))
      expect(normalize(alias!), `${themeId} --color-warning is the grid colour`).not.toBe(
        normalize(grid!),
      )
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

/** Look up a raw custom-property declaration for one theme (theme → shared light → dark). */
function rawVar(varName: string, themeId: ThemeId): string | null {
  const re = new RegExp(`${varName}\\s*:\\s*([^;]+);`, 'g')
  const blocks =
    themeId === 'dark' ? [darkTheme] : [themeId === 'ge' ? geTheme : schneiderTheme, lightShared, darkTheme]
  for (const block of blocks) {
    // Last declaration wins inside a rule, exactly like the CSS cascade.
    const matches = [...block.matchAll(re)]
    if (matches.length) return matches[matches.length - 1][1].trim()
  }
  return null
}

/**
 * Resolve a custom property to its literal value for one theme, expanding
 * `var()` chains. Throws when the chain is circular — a CSS custom-property
 * cycle makes every property in it invalid at computed-value time, which is
 * how `--color-primary: var(--color-sun)` + `--color-sun: var(--color-primary)`
 * left the dark theme with a transparent `.btn-primary` (1.03:1 label).
 */
function resolveVar(key: string, themeId: ThemeId): string {
  const start = `--color-${key.replace(/([a-z0-9])([A-Z])/g, '$1-$2').toLowerCase()}`
  const seen: string[] = []
  let current = start
  for (let hop = 0; hop < 20; hop++) {
    if (seen.includes(current)) {
      throw new Error(
        `circular custom property reference in ${themeId}: ${[...seen, current].join(' -> ')}`,
      )
    }
    seen.push(current)
    const raw = rawVar(current, themeId)
    if (raw === null) return ''
    const ref = raw.match(/var\((--[a-z0-9-]+)/)
    if (!ref) return raw
    current = ref[1]
  }
  throw new Error(`custom property chain too deep for ${themeId}:${key}`)
}

/** Every custom property declared anywhere in index.css. */
const ALL_CSS_VARS = [
  ...new Set([...css.matchAll(/(--[a-z0-9-]+)\s*:/g)].map((m) => m[1])),
]

describe('derived colour pairs (label on filled surface)', () => {
  it('primary fill is an opaque literal in every theme (never an empty/cyclic value)', () => {
    for (const themeId of ['dark', 'ge', 'schneider'] as const) {
      const fill = resolveVar('primary', themeId)
      expect(fill, `${themeId} primary fill`).toMatch(/^#[0-9a-f]{3,8}$/i)
    }
  })

  it('on-primary label reaches ≥ 4.5:1 on the primary fill of every theme', () => {
    for (const themeId of ['dark', 'ge', 'schneider'] as const) {
      const label = resolveVar('on-primary', themeId)
      const fill = resolveVar('primary', themeId)
      expect(contrast(label, fill), `${themeId} on-primary`).toBeGreaterThanOrEqual(4.5)
    }
  })

  it('accent text tokens (sun, energy) reach ≥ 4.5:1 on the theme background', () => {
    for (const themeId of ['dark', 'ge', 'schneider'] as const) {
      const bg = resolveVar('bg', themeId)
      for (const key of ['sun', 'energy']) {
        const ratio = contrast(resolveVar(key, themeId), bg)
        expect(ratio, `${themeId} ${key}`).toBeGreaterThanOrEqual(4.5)
      }
    }
  })

  it('body text reaches ≥ 4.5:1 on the theme background (badge / table rows)', () => {
    for (const themeId of ['dark', 'ge', 'schneider'] as const) {
      const ratio = contrast(resolveVar('text', themeId), resolveVar('bg', themeId))
      expect(ratio, `${themeId} text`).toBeGreaterThanOrEqual(4.5)
    }
  })
})

describe('custom property graph (regression guard)', () => {
  it('no custom property is circular in any theme', () => {
    for (const themeId of ['dark', 'ge', 'schneider'] as const) {
      for (const varName of ALL_CSS_VARS) {
        expect(() => resolveVar(varName.replace(/^--color-/, ''), themeId), `${themeId} ${varName}`).not.toThrow()
      }
    }
  })
})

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
