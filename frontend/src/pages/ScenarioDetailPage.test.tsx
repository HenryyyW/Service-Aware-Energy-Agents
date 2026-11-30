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
})
