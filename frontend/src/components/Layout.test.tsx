import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import Layout from './Layout'

const mockedUseLocation = vi.fn(() => ({ pathname: '/scenarios/generate' }))

vi.mock('react-router-dom', async (importActual) => {
  const actual = await importActual<typeof import('react-router-dom')>()
  return {
    ...actual,
    useLocation: () => mockedUseLocation(),
  }
})

describe('Layout', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockedUseLocation.mockReturnValue({ pathname: '/scenarios/generate' })
  })

  it('renders the page title (h1) and the mobile hamburger button', () => {
    render(
      <MemoryRouter initialEntries={['/scenarios/generate']}>
        <Layout />
      </MemoryRouter>,
    )
    // Page name appears both in the sidebar nav AND the h1 heading — expected.
    const heading = screen.getByRole('heading', { level: 1, name: 'Generate' })
    expect(heading).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /toggle menu/i })).toBeInTheDocument()
  })

  it('does not render the removed /settings dead nav link', () => {
    render(
      <MemoryRouter initialEntries={['/scenarios/generate']}>
        <Layout />
      </MemoryRouter>,
    )
    expect(screen.queryByRole('link', { name: /settings/i })).not.toBeInTheDocument()
  })

  it('toggles the sidebar open/closed on hamburger click', () => {
    render(
      <MemoryRouter initialEntries={['/scenarios/generate']}>
        <Layout />
      </MemoryRouter>,
    )
    const sidebar = document.querySelector('.sidebar')!
    const btn = screen.getByRole('button', { name: /toggle menu/i })
    expect(sidebar.className).not.toContain('open')
    fireEvent.click(btn)
    expect(sidebar.className).toContain('open')
    fireEvent.click(btn)
    expect(sidebar.className).not.toContain('open')
  })

  it('moves the focus to the new page H1 and announces the page after a route change', () => {
    const { rerender } = render(
      <MemoryRouter initialEntries={['/scenarios/generate']}>
        <Layout />
      </MemoryRouter>,
    )

    // First paint is not a route change: the focus is left alone.
    expect(document.activeElement).not.toBe(
      screen.getByRole('heading', { level: 1, name: 'Generate' }),
    )

    mockedUseLocation.mockReturnValue({ pathname: '/comparison/strategy/scenario_a' })
    rerender(
      <MemoryRouter initialEntries={['/comparison/strategy/scenario_a']}>
        <Layout />
      </MemoryRouter>,
    )

    const heading = screen.getByRole('heading', { level: 1, name: 'Strategy Comparison' })
    expect(document.activeElement).toBe(heading)
    expect(heading).toHaveAttribute('tabindex', '-1')
    expect(screen.getByRole('status')).toHaveTextContent('Strategy Comparison page loaded')
  })
})
