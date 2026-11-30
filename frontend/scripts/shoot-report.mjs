/* Screenshot the report page (header facts, provenance, layer tabs, settlement).
 *
 * The API is stubbed at the network layer so the page can be inspected
 * without a running backend. Nothing here is app fixture data.
 */
import fs from 'node:fs';
import puppeteer from 'puppeteer-core';

const CHROME = '/home/user/.cache/puppeteer/chrome-headless-shell/linux-152.0.7977.82/chrome-headless-shell-linux64/chrome-headless-shell';
const BASE = 'http://127.0.0.1:4173';
const OUT = '/home/user/OpenBot/Shared/ui-productization/screenshots/stage1-report';
fs.mkdirSync(OUT, { recursive: true });

const RUN_ID = 'sample-run';

const SETTLEMENT = {
  building_settlements: {
    building_1: {
      net_settlement: 12.5,
      total_bought_kwh: 100,
      total_sold_kwh: 40,
      total_grid_import_kwh: 140,
      total_grid_export_kwh: 40,
      total_community_import_kwh: 100,
      total_community_export_kwh: 40,
      total_community_import_cost: 100,
      total_community_export_revenue: 112.5,
    },
    building_2: {
      net_settlement: -12.5,
      total_bought_kwh: 60,
      total_sold_kwh: 20,
      total_grid_import_kwh: 80,
      total_grid_export_kwh: 20,
      total_community_import_kwh: 60,
      total_community_export_kwh: 20,
      total_community_import_cost: 60,
      total_community_export_revenue: 47.5,
    },
  },
};

const REPORT = {
  run_id: RUN_ID,
  scenario_id: 'scenario_a',
  controller_type: 'multi_agent_rl',
  status: 'completed',
  generation_status: 'ready',
  markdown: '# Scenario A report\n\nThe run completed with 0 grid violations.\n\n## Outcome\n\nAll constraints were satisfied.',
  kpi_blocks: { settlement: SETTLEMENT },
  detail_sections: {},
  start_time: '2026-11-29T10:00:00Z',
  end_time: '2026-11-29T10:05:00Z',
};

const RUN = {
  run_id: RUN_ID,
  scenario_id: 'scenario_a',
  controller_type: 'multi_agent_rl',
  status: 'completed',
  start_time: '2026-11-29T10:00:00Z',
  end_time: '2026-11-29T10:05:00Z',
  random_seed: 42,
  config_hash: 'a619917e6f1b2c3d',
  scenario_config: { effective_timestep_minutes: 15 },
  citylearn_version: '3.8.1',
  agent_model: 'poolside/laguna-xs-2.1',
  dataset_id: 'weather_files/synthetic_winter',
  grid_model: 'pandapower-snapshot-42',
  app_version: 'v1.0.0 · a2a9763',
};

const browser = await puppeteer.launch({ executablePath: CHROME, args: ['--no-sandbox', '--disable-dev-shm-usage'] });

for (const theme of ['ge', 'dark']) {
  for (const width of [1180, 1440]) {
    const page = await browser.newPage();
    await page.setViewport({ width, height: 1000 });
    await page.setRequestInterception(true);
    page.on('request', (req) => {
      const path = new URL(req.url()).pathname;
      const json = (body) => req.respond({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
      if (path.startsWith(`/api/reports/${RUN_ID}/download`)) {
        return req.respond({ status: 200, contentType: 'text/markdown', body: REPORT.markdown });
      }
      if (path.startsWith(`/api/reports/${RUN_ID}`)) return json(REPORT);
      if (path.startsWith(`/api/simulations/${RUN_ID}`)) return json(RUN);
      if (path.startsWith('/api/')) return json([]);
      req.continue();
    });
    await page.goto(`${BASE}/runs/${RUN_ID}/report`, { waitUntil: 'networkidle2' });
    await page.evaluate((t) => localStorage.setItem('saea.theme', t), theme);
    await page.reload({ waitUntil: 'networkidle2' });
    await new Promise((r) => setTimeout(r, 1200));
    const file = `${OUT}/report-${theme}-${width}.png`;
    await page.screenshot({ path: file, fullPage: true });
    console.log('wrote', file);
    await page.close();
  }
}

await browser.close();
