/* Screenshot the Strategy Comparison page (matrix + provenance + panels).
 *
 * The API is stubbed at the network layer so the page can be inspected
 * without a running backend. Nothing here is app fixture data.
 */
import fs from 'node:fs';
import puppeteer from 'puppeteer-core';

const CHROME = '/home/user/.cache/puppeteer/chrome-headless-shell/linux-152.0.7977.82/chrome-headless-shell-linux64/chrome-headless-shell';
const BASE = 'http://127.0.0.1:4173';
const OUT = '/home/user/OpenBot/Shared/ui-productization/screenshots/stage1-comparison';
fs.mkdirSync(OUT, { recursive: true });

const SCENARIO = {
  scenario_id: 'scenario_a',
  name: 'Scenario A',
  timestep_minutes: 15,
  community_import_limit_kw: 100,
  community_export_limit_kw: 100,
  buildings: [],
};

function runFor(controller, overrides = {}) {
  return {
    run_id: `run_${controller}`,
    scenario_id: 'scenario_a',
    controller_type: controller,
    status: 'completed',
    start_time: '2026-11-29T10:00:00Z',
    end_time: '2026-11-29T10:05:00Z',
    random_seed: 42,
    config_hash: `hash_${controller}`,
    energy_metrics: {
      total_cost: 100,
      carbon_emissions_kg: 500,
      grid_import_kwh: 1240,
      grid_export_kwh: 240,
      peak_demand_kw: 50,
    },
    grid_metrics: {
      voltage_violations_count: 0,
      max_voltage_pu: 1.01,
      max_line_loading_pct: 67,
      power_flow_convergence_rate: 1,
    },
    ...overrides,
  };
}

const RUNS = {
  rule_based: runFor('rule_based'),
  mpc: runFor('mpc', {
    energy_metrics: {
      total_cost: 110,
      carbon_emissions_kg: 480,
      grid_import_kwh: 1300,
      grid_export_kwh: 200,
      peak_demand_kw: 120,
    },
    grid_metrics: {
      voltage_violations_count: 2,
      max_voltage_pu: 1.07,
      max_line_loading_pct: 88,
      power_flow_convergence_rate: 1,
    },
  }),
  single_agent_rl: runFor('single_agent_rl', {
    status: 'failed',
    energy_metrics: null,
    grid_metrics: null,
  }),
  multi_agent_rl: runFor('multi_agent_rl'),
};

const browser = await puppeteer.launch({ executablePath: CHROME, args: ['--no-sandbox', '--disable-dev-shm-usage'] });

for (const theme of ['ge', 'dark']) {
  for (const width of [1180, 1440]) {
    const page = await browser.newPage();
    await page.setViewport({ width, height: 900 });
    await page.setRequestInterception(true);
    page.on('request', (req) => {
      const url = req.url();
  const path = new URL(url).pathname;
      const json = (body) => req.respond({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
      if (path.startsWith('/api/scenarios/scenario_a')) return json(SCENARIO);
      if (path.startsWith('/api/simulations/strategy-comparison')) {
        return json({
          scenario_id: 'scenario_a',
          runs: Object.fromEntries(Object.keys(RUNS).map((key) => [key, RUNS[key].run_id])),
          strategy_data: Object.fromEntries(Object.entries(RUNS).map(([key, run]) => [key, { status: run.status }])),
        });
      }
      if (path.endsWith('/trajectories')) return json([]);
  if (path.startsWith('/api/simulations/run_')) {
        const controller = path.split('/api/simulations/run_')[1].split('?')[0];
        return json(RUNS[controller] ?? RUNS.rule_based);
      }
      if (url.includes('/api/scenarios')) return json([SCENARIO]);
      if (url.includes('/api/')) return json([]);
      req.continue();
    });
    await page.goto(`${BASE}/comparison/strategy/scenario_a`, { waitUntil: 'networkidle2' });
    await page.evaluate((t) => localStorage.setItem('saea.theme', t), theme);
    await page.reload({ waitUntil: 'networkidle2' });
    await new Promise((r) => setTimeout(r, 1200));
    const file = `${OUT}/comparison-${theme}-${width}.png`;
    await page.screenshot({ path: file, fullPage: true });
    console.log('wrote', file);
    await page.close();
  }
}

await browser.close();
