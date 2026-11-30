import { describe, test, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

/**
 * Design-token guard tests (QA gate).
 *
 * The semantic palette must not alias channel/infrastructure colors:
 * warning must be visually distinct from grid, success from energy, and
 * info from ev — otherwise warnings are unreadable next to grid elements
 * on the canvas and in badges. The canvas layer (ViolationLayer.tsx)
 * hardcodes its own IEEE RGB arrays, so these CSS tokens are the single
 * place a UI test can enforce.
 *
 * HISTORY: the aliasing bug was found on 2026-11-28 (originally owned by
 * FE W0 "color single source"). It was fixed in FE W0 on
 * `feature/ui-product-v2` (`--color-warning` now follows
 * `--color-sev-warning` instead of `--color-grid`), so the tripwire has
 * been flipped from "pin the current bug" to "guard against regression".
 */

const cssPath = resolve(__dirname, '..', 'index.css')
const css = readFileSync(cssPath, 'utf-8')

function tokenValue(name: string): string | null {
  const match = css.match(new RegExp(`^\\s*--${name}:\\s*([^;]+);`, 'm'))
  return match ? match[1].trim() : null
}

function isAliasOf(token: string, target: string): boolean {
  return tokenValue(token) === `var(--${target})`
}

describe('semantic design tokens vs channel colors', () => {
  test('guards against regression: warning token is not an alias of the grid color', () => {
    expect(isAliasOf('color-warning', 'color-grid')).toBe(false)
  })

  test('guards against regression: success token is not an alias of the energy color', () => {
    expect(isAliasOf('color-success', 'color-energy')).toBe(false)
  })

  test('guards against regression: info token is not an alias of the ev color', () => {
    expect(isAliasOf('color-info', 'color-ev')).toBe(false)
  })

  test('every semantic token resolves to a concrete value or an existing alias', () => {
    for (const name of ['color-warning', 'color-success', 'color-info']) {
      const value = tokenValue(name)
      expect(value, `${name} must be defined in index.css`).not.toBeNull()
      const aliasMatch = value?.match(/^var\(--([a-z-]+)\)$/)
      if (aliasMatch) {
        expect(
          css.includes(`--${aliasMatch[1]}:`),
          `${name} aliases undefined token --${aliasMatch[1]}`,
        ).toBe(true)
      }
    }
  })
})
