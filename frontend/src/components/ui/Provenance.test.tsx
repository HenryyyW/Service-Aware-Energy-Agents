import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { Provenance } from './Provenance'

function renderProvenance(ui: React.ReactElement) {
  return render(<MemoryRouter>{ui}</MemoryRouter>)
}

describe('Provenance', () => {
  it('lists the standard fields with their values', () => {
    renderProvenance(
      <Provenance
        fields={[
          { label: 'run_id', value: 'scenario_e_multi_agent_42', copyable: true },
          { label: 'seed', value: 42 },
        ]}
      />,
    )
    expect(screen.getByText('run_id')).toBeInTheDocument()
    expect(screen.getByText('scenario_e_multi_agent_42')).toBeInTheDocument()
    expect(screen.getByText('42')).toBeInTheDocument()
  })

  it('renders a missing value as a dash, never `Unknown`', () => {
    renderProvenance(<Provenance fields={[{ label: 'CityLearn version', value: undefined }]} />)
    expect(screen.getByText('—')).toBeInTheDocument()
    expect(screen.queryByText(/unknown/i)).toBeNull()
  })

  it('gives every copy button an accessible name', () => {
    renderProvenance(<Provenance fields={[{ label: 'config_hash', value: 'a619917e6', copyable: true }]} />)
    expect(screen.getByRole('button', { name: 'Copy config_hash' })).toBeInTheDocument()
  })

  it('links a value to its owning record when a href is given', () => {
    renderProvenance(
      <Provenance fields={[{ label: 'scenario_id', value: 'scn_8f3k2', href: '/scenarios/scn_8f3k2' }]} />,
    )
    expect(screen.getByRole('link', { name: 'scn_8f3k2' })).toHaveAttribute('href', '/scenarios/scn_8f3k2')
  })

  it('copies the value when the copy button is used', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.assign(navigator, { clipboard: { writeText } })
    renderProvenance(<Provenance fields={[{ label: 'run_id', value: 'run_1', copyable: true }]} />)
    screen.getByRole('button', { name: 'Copy run_id' }).click()
    expect(writeText).toHaveBeenCalledWith('run_1')
  })
})
