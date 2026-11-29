import { Outlet, NavLink, useLocation } from 'react-router-dom'
import {
  LayoutDashboard,
  FileText,
  FlaskConical,
  Zap,
  SlidersHorizontal,
  Activity,
} from '../utils/lucide'
import { useState, useEffect } from 'react'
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

  // Keep <title> in sync with the current route (SEO / a11y).
  useEffect(() => {
    document.title = `SAEA · ${routeTitle(location.pathname)}`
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
            <h1>{routeTitle(location.pathname)}</h1>
          </div>
          <div className="top-bar-right">
            <div className="user-menu">
              <span>Admin</span>
            </div>
          </div>
        </header>
        <Outlet />
      </main>
    </div>
  )
}