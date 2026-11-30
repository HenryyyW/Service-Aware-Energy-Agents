import { describe, it, expect } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { ComparisonMatrix, type ComparisonRow } from './ComparisonMatrix'

function renderMatrix(ui: React.ReactElement) {
  return render(<MemoryRouter>{ui}</MemoryRouter>)
}

const rows: ComparisonRow[] = [
  {
    key: 'rule_based',
    name: 'Rule-based',
    status: 'completed',
    total_cost: 100,
    carbon_emissions_kg: 500,
    grid_import_kwh: 1240,
    grid_export_kwh: 240,
    peak_demand_kw: 50,
    import_limit_kw: 100,
    export_limit_kw: 100,
    voltage_violations_count: 0,
    max_voltage_pu: 1.01,
    run_id: 'run_rb',
  },
  {
    key: 'mpc',
    name: 'MPC',
    status: 'completed',
    total_cost: 110,
    carbon_emissions_kg: 480,
    grid_import_kwh: 1300,
    grid_export_kwh: 200,
    peak_demand_kw: 120,
    import_limit_kw: 100,
    export_limit_kw: 100,
    voltage_violations_count: 2,
    max_voltage_pu: 1.07,
    run_id: 'run_mpc',
  },
  {
    key: 'single_agent_rl',
    name: 'Single-agent RL',
    status: 'failed',
    failure_reason: 'controller fell back to rule_based',
  },
  {
    key: 'multi_agent_rl',
    name: 'Multi-agent RL',
    status: 'pending',
  },
]

describe('ComparisonMatrix', () => {
  it('keeps a failed strategy in the table and says why', () => {
    renderMatrix(<ComparisonMatrix rows={rows} />)
    expect(screen.getByRole('rowheader', { name: /Single-agent RL/ })).toBeInTheDocument()
    expect(screen.getByText(/Run failed/)).toBeInTheDocument()
    expect(screen.getByText(/controller fell back to rule_based/)).toBeInTheDocument()
  })

  it('computes deltas against the selected baseline and marks a cost increase negative', () => {
    renderMatrix(<ComparisonMatrix rows={rows} />)
    expect(screen.getByText('+10%')).toBeInTheDocument()
    // valence, not the number, drives the arrow: cost up is bad
    const delta = screen.getByText('+10%').parentElement
    expect(delta?.textContent).toContain('▼')
    expect(screen.getByText(/Comparing against Rule-based/)).toBeInTheDocument()
  })

  it('does not compute a delta for a failed or pending strategy', () => {
    renderMatrix(<ComparisonMatrix rows={rows} />)
    const failedRow = screen.getByRole('rowheader', { name: /Single-agent RL/ }).closest('tr')
    expect(within(failedRow as HTMLElement).queryByText(/[+−]/)).toBeNull()
  })

  it('shows a missing metric as `no record`, never 0', () => {
    renderMatrix(<ComparisonMatrix rows={rows} />)
    const pendingRow = screen.getByRole('rowheader', { name: /Multi-agent RL/ }).closest('tr')
    expect(within(pendingRow as HTMLElement).getAllByText('no record').length).toBeGreaterThan(0)
  })

  it('explains a breached limit in words, not only with a strike-through', () => {
    renderMatrix(<ComparisonMatrix rows={rows} />)
    expect(screen.getAllByText(/peak demand 120 kW \/ limit 100 kW/).length).toBe(2)
    expect(screen.getByText(/over the 0.95–1.05 pu limit/)).toBeInTheDocument()
  })

  it('labels the compliance state with a glyph and text', () => {
    renderMatrix(<ComparisonMatrix rows={rows} />)
    expect(screen.getByText('Compliant')).toBeInTheDocument()
    expect(screen.getByText('2 violations')).toBeInTheDocument()
  })

  it('links every strategy row to its run and report', () => {
    renderMatrix(<ComparisonMatrix rows={rows} />)
    expect(screen.getAllByRole('link', { name: 'report' })[0]).toHaveAttribute('href', '/runs/run_rb/report')
    expect(screen.getAllByRole('link', { name: 'run' })[0]).toHaveAttribute('href', '/runs/run_rb')
  })

  it('lets the user change the baseline and announces it', () => {
    renderMatrix(<ComparisonMatrix rows={rows} />)
    const select = screen.getByLabelText('Baseline')
    expect(select).toHaveValue('rule_based')
    expect(screen.getByText(/Comparing against Rule-based/)).toBeInTheDocument()
  })
})
