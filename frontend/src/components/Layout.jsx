import { useEffect, useState } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router'
import {
  Check, FlaskConical, History, LayoutDashboard, Loader, LogOut, Menu, Moon,
  Play, Settings, Sun,
} from 'lucide-react'
import { usePortal } from '../context/PortalContext'
import { api } from '../lib/api'
import RunDialog from './RunDialog'
import Toasts from './Toasts'

const NAV = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard, end: true },
  { to: '/runs', label: 'Test Runs', icon: History },
  { to: '/tests', label: 'Test Cases', icon: FlaskConical },
  { to: '/settings', label: 'Environment', icon: Settings },
]

const TITLES = {
  '/': 'Dashboard',
  '/runs': 'Test Runs',
  '/tests': 'Test Cases',
  '/settings': 'Environment',
}

function Elapsed({ since }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [])
  const s = Math.max(0, Math.floor((now - since) / 1000))
  return <span className="elapsed">{Math.floor(s / 60)}:{String(s % 60).padStart(2, '0')}</span>
}

function StatusChip({ label, state, text }) {
  return (
    <span className="status-chip" title={`${label}: ${text}`}>
      <span className={`dot ${state}`} aria-hidden="true" />
      <span className="chip-label">{label}:</span> {text}
    </span>
  )
}

export default function Layout() {
  const {
    health, healthLoaded, activeRun, openRunDialog, runDialog, theme, toggleTheme,
    session, setSession, notify,
  } = usePortal()
  const [menuOpen, setMenuOpen] = useState(false)
  const location = useLocation()

  const base = '/' + (location.pathname.split('/')[1] || '')
  const title = TITLES[base] || 'SF TestHub'

  useEffect(() => {
    document.title = `${title} · SF TestHub`
  }, [title])

  const apiState = !healthLoaded ? ['idle', 'Checking'] : health ? ['ok', 'Online'] : ['bad', 'Offline']
  const dbState = !health ? ['idle', '—']
    : health.database === 'connected' ? ['ok', 'Connected']
    : health.database === 'not_configured' ? ['warn', 'Not set'] : ['bad', 'Error']
  const sfState = !health ? ['idle', '—']
    : health.salesforce_configured ? ['ok', 'Configured'] : ['warn', 'Not set']

  async function logout() {
    await api.logout().catch(() => {})
    setSession({ auth_enabled: true, authenticated: false })
    notify({ tone: 'info', title: 'Signed out' })
  }

  return (
    <div className="app-shell">
      <a className="skip-link" href="#main">Skip to content</a>

      {menuOpen && <div className="sidebar-scrim" onClick={() => setMenuOpen(false)} />}

      <aside className={`sidebar ${menuOpen ? 'open' : ''}`} aria-label="Main navigation">
        <NavLink to="/" className="brand" onClick={() => setMenuOpen(false)}>
          <span className="brand-mark"><Check size={18} color="#FFFFFF" strokeWidth={3} aria-hidden="true" /></span>
          <span>SF TestHub<small>Salesforce test portal</small></span>
        </NavLink>

        <div className="nav-label">Workspace</div>
        <nav className="nav">
          {NAV.map(item => (
            <NavLink key={item.to} to={item.to} end={item.end} onClick={() => setMenuOpen(false)}>
              <item.icon size={17} aria-hidden="true" />
              {item.label}
            </NavLink>
          ))}
        </nav>

        <div className="sidebar-footer">
          <div className="env-row"><span>API</span><strong>{health ? `v${health.version}` : '—'}</strong></div>
          <div className="env-row"><span>Database</span><strong>{dbState[1]}</strong></div>
          <div className="env-row"><span>Salesforce</span><strong>{sfState[1]}</strong></div>
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <button className="btn ghost icon menu-button" onClick={() => setMenuOpen(true)} aria-label="Open navigation">
            <Menu size={18} />
          </button>
          <div className="topbar-title">{title}</div>
          <div className="topbar-spacer" />
          <div className="status-chips" aria-label="System status">
            <StatusChip label="API" state={apiState[0]} text={apiState[1]} />
            <StatusChip label="Database" state={dbState[0]} text={dbState[1]} />
            <StatusChip label="Salesforce" state={sfState[0]} text={sfState[1]} />
          </div>
          <div className="topbar-actions">
            <button
              className="btn ghost icon"
              onClick={toggleTheme}
              aria-label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
              title={theme === 'dark' ? 'Light theme' : 'Dark theme'}
            >
              {theme === 'dark' ? <Sun size={17} /> : <Moon size={17} />}
            </button>
            {session?.auth_enabled && (
              <button className="btn ghost icon" onClick={logout} aria-label="Sign out" title="Sign out">
                <LogOut size={17} />
              </button>
            )}
            <button
              className="btn primary"
              onClick={() => openRunDialog()}
              disabled={!!activeRun || !health}
            >
              {activeRun ? <Loader size={15} className="spin" /> : <Play size={15} />}
              {activeRun ? 'Running…' : 'Run tests'}
            </button>
          </div>
        </header>

        {activeRun && (
          <div className="run-banner" role="status" aria-live="polite">
            <Loader size={16} className="spin" aria-hidden="true" />
            Running <strong>{activeRun.label || 'tests'}</strong> against Salesforce… results appear when the run finishes.
            <Elapsed since={activeRun.startedAt} />
          </div>
        )}

        <main className="content" id="main" tabIndex={-1}>
          <Outlet />
        </main>
      </div>

      {runDialog.open && <RunDialog preset={runDialog.preset} />}
      <Toasts />
    </div>
  )
}
