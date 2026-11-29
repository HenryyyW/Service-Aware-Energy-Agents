/* Independent axe verification for the SAEA frontend.
 *
 * Purpose: the W0 acceptance bar is "axe 0 color-contrast violations on all
 * 12 routes". The numbers reported by the frontend engineer were produced on
 * the default theme only, so this script re-runs axe over all 12 routes in
 * ALL THREE themes (ge, schneider, dark) and reports color-contrast
 * violations per route per theme.
 *
 * It also records the fill colour of every `.btn-primary` so a filled
 * surface whose label fails AA is visible even if axe does not reach it
 * (axe needs the element to be in the viewport to measure contrast).
 *
 * Usage: node scripts/verify-axe-themes.mjs [baseUrl] [outJson]
 */
import fs from 'node:fs';
import puppeteer from 'puppeteer-core';

const BASE = process.argv[2] || 'http://localhost:4173';
const OUT = process.argv[3] ||
  '/home/user/OpenBot/Shared/ui-productization/axe_themes_verification.json';

const ROUTES = [
  '/', '/scenarios', '/scenarios/generate', '/studio', '/workspace',
  '/experiments', '/network', '/canvas', '/report', '/comparison',
  '/comparison/strategy/scenario_a',
  '/runs/sample-run/report', '/settings',
];
const THEMES = ['ge', 'schneider', 'dark'];

const AXE_SOURCE = fs.readFileSync(
  new URL('../node_modules/axe-core/axe.min.js', import.meta.url), 'utf8');

const CHROME = process.env.CHROME_PATH ||
  '/home/user/.cache/puppeteer/chrome-headless-shell/linux-152.0.7977.82/' +
  'chrome-headless-shell-linux64/chrome-headless-shell';

const browser = await puppeteer.launch({
  executablePath: CHROME,
  args: ['--no-sandbox', '--disable-dev-shm-usage'],
});

const results = [];

// The app owns `data-theme` (src/config/theme.ts reads localStorage `saea.theme`
// and re-applies it on mount). Setting the attribute after load therefore races
// with the app, which produced different violation counts between runs.
// Persist the theme in localStorage BEFORE each navigation, then wait until the
// app has actually applied it, and record what was measured.
async function applyTheme(page, theme) {
  await page.evaluate((t) => window.localStorage.setItem('saea.theme', t), theme);
}

for (const theme of THEMES) {
  for (const route of ROUTES) {
    const page = await browser.newPage();
    await page.setViewport({ width: 1180, height: 900 });
    let entry = { theme, route, contrastViolations: 0, nodes: [], error: null };
    try {
      await page.goto(`${BASE}/`, { waitUntil: 'domcontentloaded', timeout: 30000 });
      await applyTheme(page, theme);
      await page.goto(`${BASE}${route}`, { waitUntil: 'networkidle2', timeout: 30000 });
      await page.waitForFunction(
        (t) => document.documentElement.dataset.theme === t,
        { timeout: 10000 },
        theme,
      );
      await new Promise((r) => setTimeout(r, 400));
      entry.appliedTheme = await page.evaluate(() => document.documentElement.dataset.theme);
      await page.evaluate(AXE_SOURCE);
      const axeResult = await page.evaluate(async () => {
        const res = await window.axe.run(document, {
          runOnly: { type: 'rule', values: ['color-contrast'] },
        });
        return res.violations.map((v) => ({
          id: v.id,
          impact: v.impact,
          help: v.help,
          nodes: v.nodes.map((n) => ({
            target: n.target,
            html: (n.html || '').slice(0, 220),
            failureSummary: (n.failureSummary || '').slice(0, 260),
          })),
        }));
      });
      entry.contrastViolations = axeResult.reduce((a, v) => a + v.nodes.length, 0);
      entry.violations = axeResult;
      entry.nodes = axeResult.flatMap((v) => v.nodes.map((n) => n.target.join(' ')));

      // Filled primary buttons: measure the label against the fill directly.
      entry.primaryButtons = await page.evaluate(() => {
        const out = [];
        document.querySelectorAll('.btn-primary, button.primary, [class*="btn-primary"]')
          .forEach((el) => {
            const cs = getComputedStyle(el);
            out.push({
              text: (el.textContent || '').trim().slice(0, 40),
              color: cs.color,
              backgroundColor: cs.backgroundColor,
              fontSize: cs.fontSize,
              fontWeight: cs.fontWeight,
            });
          });
        return out;
      });
    } catch (err) {
      entry.error = String(err).slice(0, 200);
    }
    results.push(entry);
    console.log(
      `${theme.padEnd(10)} ${route.padEnd(26)} contrast=${String(entry.contrastViolations).padStart(3)}` +
      `${entry.appliedTheme && entry.appliedTheme !== theme ? `  THEME=${entry.appliedTheme}` : ''}` +
      `${entry.error ? '  ERROR ' + entry.error : ''}`);
    await page.close();
  }
}

await browser.close();

const summary = {};
for (const r of results) {
  const key = `${r.theme}`;
  summary[key] = summary[key] || { routes: 0, cleanRoutes: 0, violations: 0 };
  summary[key].routes += 1;
  if (r.contrastViolations === 0 && !r.error) summary[key].cleanRoutes += 1;
  summary[key].violations += r.contrastViolations;
}

fs.writeFileSync(OUT, JSON.stringify({ base: BASE, generatedAt: new Date().toISOString(), summary, results }, null, 1));
console.log('\nsummary:', JSON.stringify(summary, null, 1));
console.log('wrote', OUT);
