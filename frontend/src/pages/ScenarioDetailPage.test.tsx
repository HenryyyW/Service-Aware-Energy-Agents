import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter, Routes, Route } from 'react-router-dom'
import { ScenarioDetailPage } from '@/pages/ScenarioDetailPage'
import { api } from '@/api/client'

vi.mock('@/api/client', () => ({
  api: {
    getScenario: vi.fn(),
    validateScenario: vi.fn(),
    getRuns: vi.fn(),
    startSimulation: vi.fn(),
    getSimulationRun: vi.fn(),
    getRunDiagnostics: vi.fn(),
    cancelSimulation: vi.fn(),
  },
  wsManager: { on: vi.fn(), off: vi.fn(), send: vi.fn(), disconnect: vi.fn() },
}))

const mockApi = vi.mocked(api)

const completedRun = {
  run_id: 'run_1',
  scenario_id: 'scenario_a',
  controller_type: 'rule_based',
  status: 'completed',
} as never

const runningRun = {
  run_id: 'run_1',
  scenario_id: 'scenario_a',
  controller_type: 'rule_based',
  status: 'running',
} as never

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  sessionStorage.clear()
  mockApi.getScenario.mockResolvedValue({
    scenario_id: 'scenario_a',
    name: 'Scenario A',
    timestep_minutes: 15,
    random_seed: 42,
    control: { strategy: 'rule_based' },
    buildings: [{ building_id: 'building_1' }],
  } as never)
  mockApi.validateScenario.mockResolvedValue({ valid: true, errors: [] } as never)
  mockApi.getRuns.mockResolvedValue([] as never)
  mockApi.startSimulation.mockResolvedValue({
    run_id: 'run_1',
    status: 'pending',
    stage: 'queued',
    progress: 0,
    controller_type: 'rule_based',
  } as never)
})

const renderDetail = () =>
  render(
    <MemoryRouter initialEntries={['/scenarios/scenario_a']}>
      <Routes>
        <Route path="/scenarios/:scenarioId" element={<ScenarioDetailPage />} />
      </Routes>
    </MemoryRouter>,
  )

describe('ScenarioDetailPage keyboard flow', () => {
  it('moves the focus to the status region and announces "Run started"', async () => {
    renderDetail()
    await screen.findByRole('heading', { name: 'Scenario A' })

    fireEvent.click(screen.getByRole('button', { name: /run simulation/i }))

    // The "Run simulation" button is unmounted when the run exists, so the
    // focus is taken over by the status region.
    const statusRegion = await waitFor(() => {
      const node = document.querySelector('[role="status"][tabindex="-1"]')
      expect(node).not.toBeNull()
      return node as HTMLElement
    })
    expect(statusRegion).toHaveAttribute('aria-live', 'polite')
    await waitFor(() => expect(document.activeElement).toBe(statusRegion))

    // The focused status region itself carries the lifecycle sentence.
    expect(statusRegion.textContent).toContain('Run started')
  })

  it('shows a Re-run simulation button for a terminal run and re-runs on click', async () => {
    mockApi.getRuns.mockResolvedValue([completedRun])
    mockApi.getRunDiagnostics.mockResolvedValue({ findings: [], kpi_summary: {}, interpretation: 'ok' } as never)
    mockApi.getSimulationRun.mockResolvedValue({
      run_id: 'run_1',
      scenario_id: 'scenario_a',
      controller_type: 'rule_based',
      status: 'completed',
      stage: 'done',
      progress: 1,
      eta_seconds: 0,
      outcome_sentence: undefined,
      error: undefined,
      service_metrics: null,
    } as never)
    renderDetail()
    await screen.findByRole('button', { name: /re-run simulation/i })
    expect(screen.queryByRole('button', { name: /cancel/i })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: /re-run simulation/i }))
    expect(mockApi.startSimulation).toHaveBeenCalledWith(
      expect.objectContaining({ scenario_id: 'scenario_a' }),
    )
  })

  it('shows a Cancel button while a run is running', async () => {
    mockApi.getRuns.mockResolvedValue([runningRun])
    mockApi.getSimulationRun.mockResolvedValue({
      run_id: 'run_1',
      scenario_id: 'scenario_a',
      controller_type: 'rule_based',
      status: 'running',
      stage: 'running',
      progress: 0,
      eta_seconds: null,
      outcome_sentence: undefined,
      error: undefined,
      service_metrics: null,
    } as never)
    renderDetail()
    await screen.findByRole('button', { name: /cancel/i })
    expect(screen.queryByRole('button', { name: /re-run simulation/i })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: /cancel/i }))
    expect(mockApi.cancelSimulation).toHaveBeenCalledWith('run_1')
  })
})

describe('ScenarioDetailPage effective timestep header', () => {
  it('shows the run effective timestep when known', async () => {
    mockApi.getRuns.mockResolvedValue([
      { ...(completedRun as any), scenario_config: { effective_timestep_minutes: 60 } } as never,
    ])
    renderDetail()
    await screen.findByText(/60 min steps/)
  })

  it('shows an unknown step size when the run effective timestep is null', async () => {
    mockApi.getRuns.mockResolvedValue([
      { ...(completedRun as any), scenario_config: { effective_timestep_minutes: null } } as never,
    ])
    renderDetail()
    await screen.findByText(/step size unknown/)
    expect(screen.queryByText(/15 min steps/)).not.toBeInTheDocument()
  })

  it('shows the configured step when no run exists', async () => {
    mockApi.getRuns.mockResolvedValue([])
    renderDetail()
    await screen.findByText(/15 min steps/)
  })
})
