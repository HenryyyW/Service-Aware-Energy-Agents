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
 * KNOWN BUG (found 2026-11-28, fix owned by FE W0 "color single source"):
 *   index.css currently has --color-warning: var(--color-grid),
 *   --color-success: var(--color-energy), --color-info: var(--color-ev).
 *
 * TRIPWIRE: the first three tests pin the CURRENT (buggy) aliasing so the
 * state is explicit and reviewed. When W0 gives the semantic tokens their
 * own values, these tests FAIL — flip each assertion to `.not` to be
 * (`toBe(false)` → expect(isAliasOf(...)).toBe(false)) and rename the
 * tests from "pins the known bug" to "guards against regression".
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
  test('KNOWN BUG (W0 to fix): warning token is an alias of the grid color', () => {
    expect(isAliasOf('color-warning', 'color-grid')).toBe(true)
  })

  test('KNOWN BUG (W0 to fix): success token is an alias of the energy color', () => {
    expect(isAliasOf('color-success', 'color-energy')).toBe(true)
  })

  test('KNOWN BUG (W0 to fix): info token is an alias of the ev color', () => {
    expect(isAliasOf('color-info', 'color-ev')).toBe(true)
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
