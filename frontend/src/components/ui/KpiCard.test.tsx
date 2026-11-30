import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { KpiCard, DeltaValue } from './KpiCard'

describe('KpiCard', () => {
  it('shows `no record` when the metric is missing', () => {
    render(<KpiCard label="Total cost" value={null} />)
    expect(screen.getByText('no record')).toBeInTheDocument()
  })

  it('renders a delta as sign + arrow + text, never colour alone', () => {
    const { container } = render(
      <DeltaValue
        delta={{ value: 2.3, display: '2.3%', valence: 'negative', baselineLabel: 'previous run' }}
      />,
    )
    expect(screen.getByText('+2.3%')).toBeInTheDocument()
    // valence, not the number, drives the arrow: a cost increase points down
    expect(container.querySelector('span[aria-hidden="true"]:nth-of-type(2)')?.textContent).toBe('▼')
    expect(screen.getByText(/versus previous run/)).toBeInTheDocument()
  })

  it('points the arrow up when the change is good', () => {
    const { container } = render(
      <DeltaValue delta={{ value: 5, display: '5', valence: 'positive', baselineLabel: 'previous run' }} />,
    )
    expect(container.querySelector('span[aria-hidden="true"]:nth-of-type(2)')?.textContent).toBe('▲')
  })

  it('shows a dash when the delta cannot be computed', () => {
    render(<DeltaValue delta={{ value: null, valence: 'neutral', baselineLabel: 'previous run' }} />)
    expect(screen.getByText('—')).toBeInTheDocument()
  })

  it('links to the owning record when a href is given', () => {
    render(<KpiCard label="Total cost" value="$12,450" href="/runs/abc/report" />)
    expect(screen.getByRole('link', { name: /Total cost/ })).toHaveAttribute('href', '/runs/abc/report')
  })
})
