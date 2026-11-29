import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, within, waitFor } from '@testing-library/react'
import { MemoryRouter, Routes, Route } from 'react-router-dom'
import { ReportPage } from './ReportPage'
import { api } from '@/api/client'
import type { ReportResponse } from '@/api/types'
import { useSimulationStore } from '@/store/simulationStore'
import { useAgentStore } from '@/store/agentStore'

vi.mock('../api/client', () => ({
  api: {
    getReport: vi.fn(),
    getSimulationRun: vi.fn(),
    getScenarios: vi.fn(),
    getScenario: vi.fn(),
    getRun: vi.fn(),
    getRuns: vi.fn(),
    getAgentTasks: vi.fn(),
    runSimulation: vi.fn(),
    createScenario: vi.fn(),
    updateScenario: vi.fn(),
    deleteScenario: vi.fn(),
    getNetworkGeometry: vi.fn(),
    getAssetMetadata: vi.fn(),
    getTrajectories: vi.fn(),
    getGridDiagnostics: vi.fn(),
    createAgentTask: vi.fn(),
    getAgentTask: vi.fn(),
    downloadReport: vi.fn(),
    compareRuns: vi.fn(),
  },
  wsManager: {
    connect: vi.fn().mockResolvedValue(undefined),
    disconnect: vi.fn(),
    reconnect: vi.fn(),
    onConnectionStateChange: vi.fn(() => () => {}),
    getConnectionState: vi.fn(() => ({
      isConnected: false,
      isReconnecting: false,
      lastMessageTime: null,
      stale: false,
      reconnectAttempts: 0,
      hasConnected: false,
    })),
  },
  STALE_BANNER_MS: 120_000,
  STALE_WARNING_MS: 60_000,
}))

const mockApi = vi.mocked(api)

/** Canonical error copy — Stage 1 content spec §1.2. */
const CANONICAL_ERROR = 'Could not load the report for this run.'

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  sessionStorage.clear()
  useSimulationStore.getState().setRuns([])
  useSimulationStore.getState().setCurrentRun(null)
  useAgentStore.getState().setCurrentTask(null)
})

const renderReport = (runId: string) =>
  render(
    <MemoryRouter initialEntries={[`/runs/${runId}/report`]}>
      <Routes>
        <Route path="/runs/:runId/report" element={<ReportPage />} />
      </Routes>
    </MemoryRouter>,
  )

const report = (overrides: Record<string, unknown> = {}): ReportResponse => ({
  run_id: 'run_123',
  scenario_id: 'scenario_test',
  controller_type: 'rule_based',
  status: 'completed',
  generation_status: 'ready',
  markdown: '# Report',
  kpi_blocks: {},
  detail_sections: {},
  start_time: new Date().toISOString(),
  ...overrides,
} as ReportResponse)

const run = (overrides: Record<string, unknown> = {}) => ({
  run_id: 'run_123',
  scenario_id: 'scenario_test',
  scenario_config: {},
  controller_type: 'rule_based',
  status: 'completed',
  start_time: new Date().toISOString(),
  ...overrides,
})

describe('ReportPage header facts', () => {
  it('shows a dash, never "Unknown", when the effective timestep is undefined', async () => {
    mockApi.getReport.mockResolvedValue(report() as unknown as never)
    mockApi.getSimulationRun.mockResolvedValue(run() as unknown as never)

    renderReport('run_123')
    expect(await screen.findByText('Simulation report')).toBeInTheDocument()
    expect(screen.getByText('Effective timestep')).toBeInTheDocument()
    expect(screen.queryByText(/unknown/i)).toBeNull()
  })

  it('shows a dash, never "Unknown", when the effective timestep is null', async () => {
    mockApi.getReport.mockResolvedValue(report() as unknown as never)
    mockApi.getSimulationRun.mockResolvedValue(
      run({ scenario_config: { effective_timestep_minutes: null } }) as unknown as never,
    )

    renderReport('run_123')
    expect(await screen.findByText('Simulation report')).toBeInTheDocument()
    expect(screen.queryByText(/unknown/i)).toBeNull()
  })

  it('shows the effective timestep in minutes when the record has one', async () => {
    mockApi.getReport.mockResolvedValue(report() as unknown as never)
    mockApi.getSimulationRun.mockResolvedValue(
      run({ scenario_config: { effective_timestep_minutes: 60 } }) as unknown as never,
    )

    renderReport('run_123')
    expect(await screen.findByText('60 min')).toBeInTheDocument()
  })

  it('shows the run id, scenario and controller from the record', async () => {
    mockApi.getReport.mockResolvedValue(report() as unknown as never)
    mockApi.getSimulationRun.mockResolvedValue(
      run({ scenario_config: { effective_timestep_minutes: 15 } }) as unknown as never,
    )

    renderReport('run_123')
    expect(await screen.findByText('Simulation report')).toBeInTheDocument()
    expect(screen.getAllByText('run_123').length).toBeGreaterThan(0)
    expect(screen.getAllByText('scenario_test').length).toBeGreaterThan(0)
    expect(screen.getAllByText('rule_based').length).toBeGreaterThan(0)
  })
})

describe('ReportPage canonical states', () => {
  it('shows the canonical error copy with a retry and a link to the run', async () => {
    mockApi.getReport.mockRejectedValue(new Error('HTTP 500 Internal Server Error'))
    mockApi.getSimulationRun.mockResolvedValue(run() as unknown as never)

    renderReport('run_123')
    // The canonical copy appears in the alert panel and in the toast; the
    // panel is the one that carries the retry and the link.
    const alerts = await screen.findAllByRole('alert')
    expect(alerts.some((node) => node.textContent?.includes(CANONICAL_ERROR))).toBe(true)
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'View run' })).toHaveAttribute('href', '/runs/run_123')
    // The raw API message must not reach the screen.
    expect(screen.queryByText(/Internal Server Error/)).toBeNull()
  })

  it('shows the canonical empty copy when the run has no report yet', async () => {
    mockApi.getReport.mockResolvedValue(
      report({ markdown: '', kpi_blocks: {}, detail_sections: {} }) as unknown as never,
    )
    mockApi.getSimulationRun.mockResolvedValue(run() as unknown as never)

    renderReport('run_123')
    expect(
      await screen.findByText('No report for this run yet. Reports appear when a run completes.'),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'View run' })).toHaveAttribute('href', '/runs/run_123')
  })

  it('shows the loading copy while the report is in flight', async () => {
    let resolveReport: (value: ReportResponse) => void = () => {}
    mockApi.getReport.mockImplementation(
      () => new Promise((resolve) => { resolveReport = resolve }),
    )
    mockApi.getSimulationRun.mockResolvedValue(run() as unknown as never)

    renderReport('run_123')
    expect(await screen.findByText('Loading report…')).toBeInTheDocument()
    resolveReport(report())
    expect(await screen.findByText('Simulation report')).toBeInTheDocument()
  })
})

describe('ReportPage layer tabs', () => {
  it('uses real layer labels in a tablist', async () => {
    mockApi.getReport.mockResolvedValue(report() as unknown as never)
    mockApi.getSimulationRun.mockResolvedValue(run() as unknown as never)

    renderReport('run_123')
    const tablist = await screen.findByRole('tablist', { name: 'Report layers' })
    const tabs = within(tablist).getAllByRole('tab')
    expect(tabs.map((tab) => tab.textContent)).toEqual(['Run', 'Community', 'Asset'])
    expect(tabs[0]).toHaveAttribute('aria-selected', 'true')
  })

  it('switches layers with the arrow keys', async () => {
    mockApi.getReport.mockResolvedValue(report() as unknown as never)
    mockApi.getSimulationRun.mockResolvedValue(run() as unknown as never)

    renderReport('run_123')
    const tablist = await screen.findByRole('tablist', { name: 'Report layers' })
    const tabs = within(tablist).getAllByRole('tab')
    tabs[0].focus()
    tabs[0].dispatchEvent(
      new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }),
    )
    await screen.findByRole('tabpanel', { name: 'Community' })
    expect(within(tablist).getByRole('tab', { name: 'Community' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
  })

  it('moves the focus into the layer panel that was activated', async () => {
    mockApi.getReport.mockResolvedValue(report() as unknown as never)
    mockApi.getSimulationRun.mockResolvedValue(run() as unknown as never)

    renderReport('run_123')
    const tablist = await screen.findByRole('tablist', { name: 'Report layers' })
    const tabs = within(tablist).getAllByRole('tab')
    tabs[0].focus()
    tabs[0].dispatchEvent(
      new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }),
    )
    const panel = await screen.findByRole('tabpanel', { name: 'Community' })
    await waitFor(() => expect(document.activeElement).toBe(panel))
  })
})

describe('ReportPage section tabs', () => {
  it('exposes one Report / Settlement tablist', async () => {
    mockApi.getReport.mockResolvedValue(report() as unknown as never)
    mockApi.getSimulationRun.mockResolvedValue(run() as unknown as never)

    renderReport('run_123')
    const tablist = await screen.findByRole('tablist', { name: 'Report sections' })
    const tabs = within(tablist).getAllByRole('tab')
    expect(tabs.map((tab) => tab.textContent)).toEqual(['Report', 'Settlement'])
    expect(tabs[0]).toHaveAttribute('aria-selected', 'true')
    // The layer tablist is nested inside the Report section.
    expect(
      within(screen.getByRole('tabpanel', { name: 'Report' })).getByRole('tablist', {
        name: 'Report layers',
      }),
    ).toBeInTheDocument()
  })

  it('switches from Report to Settlement with the arrow key and lands on the panel', async () => {
    mockApi.getReport.mockResolvedValue(report() as unknown as never)
    mockApi.getSimulationRun.mockResolvedValue(run() as unknown as never)

    renderReport('run_123')
    const tablist = await screen.findByRole('tablist', { name: 'Report sections' })
    const tabs = within(tablist).getAllByRole('tab')
    tabs[0].focus()
    tabs[0].dispatchEvent(
      new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }),
    )

    const panel = await screen.findByRole('tabpanel', { name: 'Settlement' })
    expect(within(tablist).getByRole('tab', { name: 'Settlement' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    await waitFor(() => expect(document.activeElement).toBe(panel))
  })
})

describe('ReportPage actions', () => {
  it('gives the format dropdown an accessible name', async () => {
    mockApi.getReport.mockResolvedValue(report() as unknown as never)
    mockApi.getSimulationRun.mockResolvedValue(run() as unknown as never)

    renderReport('run_123')
    expect(await screen.findByLabelText('Format')).toBeInTheDocument()
  })

  it('downloads exactly what the page is showing', async () => {
    mockApi.getReport.mockResolvedValue(report({ markdown: '# Report body' }) as unknown as never)
    mockApi.getSimulationRun.mockResolvedValue(run() as unknown as never)

    const createObjectURL = vi.fn((_blob: Blob) => 'blob:report')
    vi.stubGlobal('URL', {
      ...URL,
      createObjectURL,
      revokeObjectURL: vi.fn(),
    })
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})

    renderReport('run_123')
    const buttons = await screen.findAllByRole('button', { name: /Download Markdown/ })
    buttons[0].click()

    expect(click).toHaveBeenCalled()
    const blob = createObjectURL.mock.calls[0][0] as Blob
    expect(await blob.text()).toBe('# Report body')
    click.mockRestore()
  })
})

describe('ReportPage settlement', () => {
  const settlement = {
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
  }

  /** The settlement table lives in the `Settlement` section (§2.3). */
  const openSettlement = async () => {
    const tablist = await screen.findByRole('tablist', { name: 'Report sections' })
    within(tablist).getByRole('tab', { name: 'Settlement' }).click()
  }

  it('shows member, traded kWh, price and settlement', async () => {
    mockApi.getReport.mockResolvedValue(
      report({ kpi_blocks: { settlement } }) as unknown as never,
    )
    mockApi.getSimulationRun.mockResolvedValue(run() as unknown as never)

    renderReport('run_123')
    await screen.findByText('Simulation report')
    await openSettlement()
    const table = await screen.findByRole('table')
    const headers = within(table)
      .getAllByRole('columnheader')
      .map((cell) => cell.textContent)
    expect(headers).toEqual([
      'Member',
      'Grid import (kWh)',
      'Grid export (kWh)',
      'Community import (kWh)',
      'Community export (kWh)',
      'Import price ($/kWh)',
      'Export price ($/kWh)',
      'Settlement ($)',
    ])
    expect(within(table).getAllByText('1.0000').length).toBe(2)
    expect(within(table).getByText('12.50')).toBeInTheDocument()
  })

  it('states the money and energy conservation checks', async () => {
    mockApi.getReport.mockResolvedValue(
      report({ kpi_blocks: { settlement } }) as unknown as never,
    )
    mockApi.getSimulationRun.mockResolvedValue(run() as unknown as never)

    renderReport('run_123')
    await screen.findByText('Simulation report')
    await openSettlement()
    const checks = await screen.findByLabelText('Settlement conservation checks')
    expect(checks).toHaveTextContent('Money:')
    expect(checks).toHaveTextContent('balances')
    expect(checks).toHaveTextContent('Energy:')
  })

  it('never fills a missing member metric with 0', async () => {
    mockApi.getReport.mockResolvedValue(
      report({
        kpi_blocks: {
          settlement: { building_settlements: { building_1: { net_settlement: 1 } } },
        },
      }) as unknown as never,
    )
    mockApi.getSimulationRun.mockResolvedValue(run() as unknown as never)

    renderReport('run_123')
    await screen.findByText('Simulation report')
    await openSettlement()
    const table = await screen.findByRole('table')
    const row = within(table).getByText('building_1').closest('tr')
    expect(within(row as HTMLElement).getAllByText('no record').length).toBeGreaterThan(0)
  })
})
