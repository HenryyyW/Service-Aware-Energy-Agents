# UI Product Gate — inventory, gaps, and design (QA, 2026-11-29)

Status: design for FE W0 / `feature/ui-product-v2` integration. This document does
not change any workflow; the gate job rides FE's W0 PR per Project Partner
decision (must not block the CityLearn 3.8.1 flip PR).

## 1. Inventory — what frontend CI actually runs today (origin/main f1434b2)

| Gate | Where | What it does | UX coverage |
| --- | --- | --- | --- |
| Frontend build (tsc + vite) | ci.yml `frontend-build` | npm ci, i18n locale key-coverage check, `tsc && vite build` | none — type safety only |
| Frontend build (deploy flow) | ci-cd.yml `frontend-build` | same + uploads `frontend-dist` artifact | none |
| Frontend Quality Gates | ci-cd.yml `frontend-quality` | Lighthouse CI (`lighthouserc.cjs`: 3 runs, static `dist`, performance/a11y/best-practices/seo ≥ 0.9 + FCP/LCP/CLS/TBT/SI/TTI budgets, PWA off) then axe-core CLI (`npx axe http://localhost:4173 --exit`) against a `vite preview` server | partial — see gaps |
| Vitest | nowhere in CI (script `npm test` exists locally) | 7 test files | not enforced |
| ESLint | nowhere in CI (script `npm run lint` exists locally) | ts/tsx lint | not enforced |

## 2. Gaps (user-visible quality not covered)

1. **axe scans only the root URL** (`http://localhost:4173`) — the Stage-1
   routes `/` (Dashboard), StrategyComparison and `runs/:id/report`
   (ReportPage) are never individually scanned; SPA sub-routes render
   client-side and are invisible to a single-URL crawl.
2. **Lighthouse runs on the static shell only** (`staticDistDir` + one URL) —
   same single-route limitation; scores measure the empty app shell, not the
   rebuilt data views.
3. **No Vitest run and no coverage floor in CI** — the 7 existing test files
   (incl. the W22 report-footer regression tests) never execute on GitHub.
4. **No ESLint in CI.**
5. **No keyboard-reachability check.**
6. **No screenshot baseline** (visual regressions ship silently).

## 3. UI product gate design (to land with FE W0)

New job `ui-product-gate` (ci-cd.yml, `needs: [frontend-build]`, gate main):

1. **axe, per route, 0 critical/serious**: extend the existing axe step to
   crawl `/#/`, the StrategyComparison route and `runs/<fixture-id>/report`
   (serve a tiny API fixture or stub `window.fetch` in the page before
   axe runs); fail on any critical/serious violation.
2. **Lighthouse ≥ 90 ×4**: keep `lighthouserc.cjs` budgets; add the three
   Stage-1 URLs to `collect.url` (lhci serves the static dir itself).
3. **Vitest + coverage floor**: `npx vitest run --coverage` with
   `coverage.thresholds.lines/functions ≥ 60`, `statements ≥ 60`,
   `branches ≥ 50` for `src/` (raise after W0 lands).
4. **Keyboard smoke**: Playwright script — on each Stage-1 route, Tab through
   the page, assert (a) focus is always visible (no `outline: none` without
   replacement), (b) no keyboard trap (focus can leave every container),
   (c) the primary action is reachable within 25 tabs.
5. **Screenshot baseline**: Playwright screenshots of the three routes at
   1280×800 stored in `frontend/__screenshots__/`; `--update-snapshots`
   locally, CI compares (skip on first run of a new route).
6. **Stay out of the CityLearn flip PR** — this job must not block the
   3.8.1 profile switch; it lands with FE W0.

## 4. Footer (W22) browser re-test — result 2026-11-29

Environment: clean origin/main worktree (f1434b2), `npm ci && npm run build`,
`vite preview` on 127.0.0.1:4173, Chromium (OpenBot browser), no backend API.

- Route `/runs/qa-footer-probe/report` renders the error card
  ("Could not load the report for this run") with Retry/View run/Back to
  Run Center — with no API the W22 footer line is not reachable in the
  browser (it needs `runDetail`).
- Component level (definitive): `frontend/src/pages/ReportPage.test.tsx`
  already covers all three W22 branches and passes — `Unknown effective
  timestep` for undefined (L55) and null (L80), `Dataset resolution N min`
  when provided (L105). **3/3 passed** (vitest 3.2.7, 1.9s).
- Conclusion: the W22 fix (352234c) is present and regression-guarded at
  component level; the only browser-verifiable path without a backend is
  the error state, which renders correctly. No console errors from app
  code in the un-mocked state (only offline-font `ERR_CACHE_MISS` and the
  expected `/api/*` 404/500 from the static preview server).

## 5. Color-token bug (user finding 2026-11-28) — confirmed, test added

- `frontend/src/index.css:55` → `--color-warning: var(--color-grid)`
  (warning renders in IEEE grid blue #4AC9E3); same pattern:
  `--color-success: var(--color-energy)`, `--color-info: var(--color-ev)`.
- Canvas divergence: `frontend/src/components/canvas/MapLayers/ViolationLayer.tsx:36`
  hardcodes `IEEE_COLORS` with warning = amber `[245,158,11]` — two sources
  of truth (CSS token vs canvas RGB arrays).
- Test coverage before: none. Added:
  `frontend/src/styles/tokens.test.ts` — tripwire tests that pin the current
  aliasing (pass today) with explicit flip-me instructions for W0, plus a
  sanity test that every semantic token resolves. **4/4 passed.**
- The fix (give semantic tokens their own values, single-source the canvas
  palette) belongs to FE W0.
- **Tripwire flipped (2026-11-30):** FE W0 landed the fix on
  `feature/ui-product-v2` — `--color-warning` now follows `--color-sev-warning`
  (not `--color-grid`), `--color-success` follows `--color-sev-normal` (not
  `--color-energy`), `--color-info` follows `--color-asset-ev` (not `--color-ev`).
  The three assertions were flipped from pinning the bug (`.toBe(true)`) to
  guarding against regression (`.toBe(false)`) and renamed accordingly, per
  the flip-me instructions above. **4/4 passed** against the fixed CSS.
