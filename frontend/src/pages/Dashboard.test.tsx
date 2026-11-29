import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import Dashboard from './Dashboard'
import { api } from '../api/client'
import type { SimulationRun } from '../api/types'

vi.mock('../api/client', () => ({
  api: {
    getRuns: vi.fn(),
  },
}))

const mockApi = vi.mocked(api)

function run(overrides: Partial<SimulationRun> = {}): SimulationRun {
  return {
    run_id: 'scenario_a_rule_based_42',
    scenario_id: 'scenario_a',
    controller_type: 'rule_based',
    status: 'completed',
    start_time: '2026-11-29T10:00:00Z',
    end_time: '2026-11-29T10:05:00Z',
    ...overrides,
  } as SimulationRun
}

beforeEach(() => {
  vi.clearAllMocks()
})

describe('Dashboard (Run Center)', () => {
  it('shows the canonical empty state when no runs exist', async () => {
    mockApi.getRuns.mockResolvedValue([])
    render(
      <MemoryRouter>
        <Dashboard />
      </MemoryRouter>,
    )
    await waitFor(() => {
      expect(
        screen.getByText(/No runs yet\. Describe your energy community in natural language/i),
      ).toBeInTheDocument()
    })
    expect(screen.getAllByRole('link', { name: /Generate a scenario/ }).length).toBeGreaterThan(0)
  })

  it('shows the canonical error state and offers a retry', async () => {
    mockApi.getRuns.mockRejectedValue(new Error('boom'))
    render(
      <MemoryRouter>
        <Dashboard />
      </MemoryRouter>,
    )
    await waitFor(() => {
      expect(screen.getByText('Could not load runs. The API is unreachable.')).toBeInTheDocument()
    })
    expect(screen.getByRole('button', { name: /Retry/ })).toBeInTheDocument()
  })

  it('renders KPIs from the API response, not from fixtures', async () => {
    mockApi.getRuns.mockResolvedValue([
      run({
        energy_metrics: {
          total_cost: 12450,
          grid_import_kwh: 1000,
          grid_export_kwh: 240,
          carbon_emissions_kg: 1200,
        } as SimulationRun['energy_metrics'],
        grid_metrics: {
          voltage_violations_count: 2,
          max_voltage_pu: 1.07,
          max_line_loading_pct: 67,
          max_transformer_loading_pct: 45,
        } as SimulationRun['grid_metrics'],
      }),
    ])
    const { container } = render(
      <MemoryRouter>
        <Dashboard />
      </MemoryRouter>,
    )
    await waitFor(() => {
      expect(screen.getAllByText('$12,450').length).toBeGreaterThan(0)
    })
    const kpis = within(screen.getByLabelText('Key metrics'))
    expect(kpis.getByText('$12,450')).toBeInTheDocument()
    expect(kpis.getByText('1.24 MWh')).toBeInTheDocument()
    expect(kpis.getByText('1,200 kg CO₂')).toBeInTheDocument()
    expect(kpis.getByText(/2 · max 1.07 pu/)).toBeInTheDocument()
    // the old fixture numbers must be gone
    expect(container.textContent).not.toContain('exp_001')
  })

  it('reads missing metrics as `no record` rather than 0', async () => {
    mockApi.getRuns.mockResolvedValue([run()])
    render(
      <MemoryRouter>
        <Dashboard />
      </MemoryRouter>,
    )
    await waitFor(() => {
      expect(screen.getAllByText('no record').length).toBeGreaterThan(0)
    })
    const kpis = within(screen.getByLabelText('Key metrics'))
    expect(kpis.getAllByText('no record').length).toBe(4)
  })

  it('marks a cost increase as a negative change against the previous run', async () => {
    mockApi.getRuns.mockResolvedValue([
      run({
        run_id: 'newest',
        end_time: '2026-11-29T12:00:00Z',
        energy_metrics: { total_cost: 110 } as SimulationRun['energy_metrics'],
      }),
      run({
        run_id: 'previous',
        end_time: '2026-11-29T11:00:00Z',
        energy_metrics: { total_cost: 100 } as SimulationRun['energy_metrics'],
      }),
    ])
    const { container: _unused } = render(
      <MemoryRouter>
        <Dashboard />
      </MemoryRouter>,
    )
    await waitFor(() => {
      expect(screen.getAllByText('$110').length).toBeGreaterThan(0)
    })
    const kpiRegion = screen.getByLabelText('Key metrics')
    expect(within(kpiRegion).getByText('+10%')).toBeInTheDocument()
    const arrow = kpiRegion.querySelector('span[aria-hidden="true"]:nth-of-type(2)')
    expect(arrow?.textContent).toBe('▼')
  })
})
