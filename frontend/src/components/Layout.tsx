import { Outlet, NavLink, useLocation } from 'react-router-dom'
import {
  LayoutDashboard,
  FileText,
  FlaskConical,
  Zap,
  SlidersHorizontal,
  Activity,
} from '../utils/lucide'
import { useState, useEffect, useRef } from 'react'
import './Layout.css'

const navigation = [
  { name: 'Run Center', href: '/', icon: LayoutDashboard },
  { name: 'Scenarios', href: '/scenarios', icon: FileText },
  { name: 'Generate', href: '/scenarios/generate', icon: Zap },
  { name: 'Studio', href: '/studio', icon: SlidersHorizontal },
  { name: 'Workspace', href: '/workspace', icon: Activity },
  { name: 'Experiments', href: '/experiments', icon: FlaskConical },
  { name: 'Network', href: '/network', icon: Zap },
  { name: 'Canvas', href: '/canvas', icon: Zap },
]

/** Map a route pathname to a human-readable page name (no raw paths in chrome). */
export function routeTitle(pathname: string): string {
  const titles: Record<string, string> = {
    '/': 'Run Center',
    '/scenarios': 'Scenarios',
    '/scenarios/generate': 'Generate',
    '/studio': 'Scenario Studio',
    '/workspace': 'Agent Workspace',
    '/experiments': 'Experiments',
    '/network': 'Network Monitor',
    '/canvas': 'Community Canvas',
  }
  if (titles[pathname]) return titles[pathname]
  if (pathname.startsWith('/scenarios/probe/')) return 'Scenario Probe'
  if (pathname.startsWith('/scenarios/')) return 'Scenario Detail'
  if (pathname.startsWith('/comparison/strategy/')) return 'Strategy Comparison'
  if (pathname.startsWith('/runs/') && pathname.endsWith('/report')) return 'Report'
  return pathname.slice(1) || 'Dashboard'
}

export default function Layout() {
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const location = useLocation()
  const headingRef = useRef<HTMLHeadingElement>(null)
  const firstRender = useRef(true)
  const [announcement, setAnnouncement] = useState('')

  // Keep <title> in sync with the current route (SEO / a11y).
  useEffect(() => {
    const title = routeTitle(location.pathname)
    document.title = `SAEA · ${title}`
    if (firstRender.current) {
      // The first paint is not a route change: the browser keeps its own
      // initial focus, and stealing it would surprise a keyboard user.
      firstRender.current = false
      return
    }
    // Stage 1 content spec §4.1: after a route change the focus moves to the
    // new page's H1 and the page name is announced, so a keyboard or screen
    // reader user starts the new page at the top instead of staying on the
    // navigation link they just activated.
    headingRef.current?.focus()
    setAnnouncement(`${title} page loaded`)
  }, [location.pathname])

  return (
    <div className="layout">
      {/* Sidebar */}
      <aside className={`sidebar ${sidebarOpen ? 'open' : ''}`}>
        <div className="sidebar-header">
          <h1>SAEA</h1>
          <p>Service-Aware Energy Agents</p>
        </div>
        <nav className="sidebar-nav">
          {navigation.map((item) => (
            <NavLink
              key={item.name}
              to={item.href}
              className={({ isActive }) =>
                `nav-link ${isActive ? 'active' : ''}`
              }
            >
              <item.icon size={20} />
              <span>{item.name}</span>
            </NavLink>
          ))}
        </nav>
      </aside>

      {/* Mobile menu button */}
      <button
        className="mobile-menu-btn"
        onClick={() => setSidebarOpen(!sidebarOpen)}
        aria-label="Toggle menu"
      >
        <svg width={24} height={24} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2}>
          {sidebarOpen ? (
            <path d="M6 18L18 6M6 6l12 12" />
          ) : (
            <path d="M3 12h18M3 6h18M3 18h18" />
          )}
        </svg>
      </button>

      {/* Overlay for mobile */}
      {sidebarOpen && (
        <div className="sidebar-overlay" onClick={() => setSidebarOpen(false)} />
      )}

      {/* Main content */}
      <main className="main-content">
        <header className="top-bar">
          <div className="top-bar-left">
            <h1 ref={headingRef} tabIndex={-1}>
              {routeTitle(location.pathname)}
            </h1>
          </div>
          <div className="top-bar-right">
            <div className="user-menu">
              <span>Admin</span>
            </div>
          </div>
        </header>
        {/* Route-change announcement (§4.1): the page name is read out without
            stealing the focus, which stays on the new page's H1. */}
        <div role="status" aria-live="polite" className="sr-only">
          {announcement}
        </div>
        <Outlet />
      </main>
    </div>
  )
}