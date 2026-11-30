/* Screenshot the new Run Center (Dashboard) in its three real states.
 *
 * The API response is stubbed at the network layer so the states can be
 * inspected without a running backend. Nothing here is app fixture data —
 * the page itself only ever renders what the API returns.
 */
import fs from 'node:fs';
import puppeteer from 'puppeteer-core';

const CHROME = '/home/user/.cache/puppeteer/chrome-headless-shell/linux-152.0.7977.82/chrome-headless-shell-linux64/chrome-headless-shell';
const BASE = 'http://127.0.0.1:4173';
const OUT = '/home/user/OpenBot/Shared/ui-productization/screenshots/stage1-dashboard';
fs.mkdirSync(OUT, { recursive: true });

const RUN = {
  run_id: 'scenario_a_rule_based_42',
  scenario_id: 'scenario_a',
  controller_type: 'rule_based',
  status: 'completed',
  start_time: '2026-11-29T10:00:00Z',
  end_time: '2026-11-29T10:05:00Z',
  energy_metrics: {
    total_cost: 12450.4,
    grid_import_kwh: 1000,
    grid_export_kwh: 240,
    carbon_emissions_kg: 1200,
  },
  grid_metrics: {
    voltage_violations_count: 2,
    max_voltage_pu: 1.07,
    max_line_loading_pct: 67,
    max_transformer_loading_pct: 45,
  },
};

const STATES = [
  { name: 'empty', mode: 'empty' },
  { name: 'error', mode: 'error' },
  { name: 'data', mode: 'data' },
];

const browser = await puppeteer.launch({ executablePath: CHROME, args: ['--no-sandbox', '--disable-dev-shm-usage'] });

for (const state of STATES) {
  for (const theme of ['ge', 'dark']) {
    for (const width of [1180, 1440]) {
      const page = await browser.newPage();
      await page.setViewport({ width, height: 900 });
      await page.setRequestInterception(true);
      page.on('request', (req) => {
        if (req.url().includes('/api/simulations')) {
          if (state.mode === 'error') return req.abort('failed');
          return req.respond({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify(state.mode === 'empty' ? [] : [RUN]),
          });
        }
        req.continue();
      });
      await page.goto(`${BASE}/`, { waitUntil: 'networkidle2' });
      await page.evaluate((t) => {
        localStorage.setItem('saea.theme', t);
        document.documentElement.setAttribute('data-theme', t);
      }, theme);
      await page.reload({ waitUntil: 'networkidle2' });
      await new Promise((r) => setTimeout(r, 700));
      const file = `${OUT}/${state.name}-${theme}-${width}.png`;
      await page.screenshot({ path: file, fullPage: true });
      console.log('wrote', file);
      await page.close();
    }
  }
}

await browser.close();
