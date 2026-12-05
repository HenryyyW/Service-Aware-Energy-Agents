import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { Provenance } from './Provenance'

describe('Provenance', () => {
  it('renders a missing value as an em dash and never as "Unknown"', () => {
    render(
      <Provenance fields={[{ label: 'CityLearn version', value: undefined }]} />,
    )
    expect(screen.getByText('—')).toBeInTheDocument()
    expect(screen.queryByText(/unknown/i)).not.toBeInTheDocument()
  })

  it('renders a present value and omits the em dash', () => {
    render(
      <Provenance
        fields={[
          { label: 'grid model', value: 'ieee_13_bus' },
          { label: 'seed', value: 42 },
        ]}
      />,
    )
    expect(screen.getByText('ieee_13_bus')).toBeInTheDocument()
    expect(screen.getByText('42')).toBeInTheDocument()
    expect(screen.queryByText('—')).not.toBeInTheDocument()
  })
})
