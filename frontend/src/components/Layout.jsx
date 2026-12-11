import { Suspense, useEffect, useRef, useState } from 'react'
import { Link, Outlet, useLocation, useNavigate } from 'react-router'
import {
  Braces, CalendarClock, Check, ChevronDown, FlaskConical, History, LayoutDashboard, LogOut, Moon, Play,
  Search, Server, Sun,
} from 'lucide-react'
import { PLATFORMS, usePortal } from '../context/PortalContext'
import { api } from '../lib/api'
import { clerkSignOut } from '../lib/clerkSession'
import { isTyping, useIndicator, useNow } from '../lib/hooks'
import { prefetchRoute, warmAllRoutes } from '../lib/routes'
import CommandPalette from './CommandPalette'
import RunDialog from './RunDialog'
import Toasts from './Toasts'
import { SkeletonRows } from './ui'

const IS_MAC = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent)

const NAV = [
  { to: '/', label: 'Overview', icon: LayoutDashboard, title: 'Overview' },
  { to: '/runs', label: 'Runs', icon: History, title: 'Test runs' },
  { to: '/tests', label: 'Tests', icon: FlaskConical, title: 'Test cases' },
  { to: '/apex', label: 'Apex', icon: Braces, title: 'Apex tests', only: 'salesforce' },
  { to: '/automation', label: 'Automation', icon: CalendarClock, title: 'Schedules, alerts and CI' },
  { to: '/settings', label: 'Settings', icon: Server, title: 'Settings' },
]

const GO_KEYS = { d: '/', r: '/runs', t: '/tests', a: '/apex', e: '/settings' }

function isActive(to, pathname) {
  return to === '/' ? pathname === '/' : pathname === to || pathname.startsWith(`${to}/`)
}

function Elapsed({ since }) {
  const now = useNow()
  const s = Math.max(0, Math.floor((now - since) / 1000))
  return <span className="elapsed">{Math.floor(s / 60)}:{String(s % 60).padStart(2, '0')}</span>
}

function SystemStatus({ health, healthLoaded }) {
  const [open, setOpen] = useState(false)
  const ref = useRef(null)

  useEffect(() => {
    if (!open) return undefined
    const onDown = e => { if (!ref.current?.contains(e.target)) setOpen(false) }
    const onKey = e => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  const rows = [
    ['API', !healthLoaded ? ['', 'Checking'] : health ? ['ok', 'Online'] : ['bad', 'Offline']],
    ['Database', !health ? ['', '—'] : health.database === 'connected' ? ['ok', 'Connected']
      : health.database === 'not_configured' ? ['warn', 'Not configured'] : ['bad', 'Error']],
    ['Salesforce', !health ? ['', '—'] : health.salesforce_configured ? ['ok', 'Configured'] : ['warn', 'Not configured']],
    ['ServiceNow', !health ? ['', '—'] : health.servicenow_configured ? ['ok', 'Configured'] : ['', 'Not added']],
  ]
  const states = rows.map(r => r[1][0])
  const worst = states.includes('bad') ? 'bad' : states.includes('warn') ? 'warn'
    : healthLoaded && health ? 'ok' : states.every(s => s === 'ok') ? 'ok' : ''
  const summary = { ok: 'All systems normal', warn: 'Setup needed', bad: 'Degraded', '': 'Checking' }[worst]

  return (
    <div className="sys" ref={ref}>
      <button className="sys-button" aria-expanded={open} aria-haspopup="dialog" aria-label={`System status: ${summary}`} title={summary} onClick={() => setOpen(o => !o)}>
        <span className={`dot ${worst} ${worst === 'ok' ? 'live' : ''}`} aria-hidden="true" />
        <span className="sys-text">{summary}</span>
      </button>
      {open && (
        <div className="sys-pop" role="dialog" aria-label="System status">
          {rows.map(([label, [state, text]]) => (
            <div className="sys-row" key={label}>
              <span className={`dot ${state}`} aria-hidden="true" />
              <span className="label">{label}</span>
              <span className="value">{text}</span>
            </div>
          ))}
          <div className="sys-foot">
            API {health ? `v${health.version}` : '—'} · <Link className="link" to="/settings" onClick={() => setOpen(false)}>Settings</Link>
          </div>
        </div>
      )}
    </div>
  )
}

const PLATFORM_HINT = {
  salesforce: 'API tests, Apex and screen tests for your Salesforce orgs',
  servicenow: 'API, ATF and screen tests for your ServiceNow instances',
}

function PlatformSwitch() {
  const { platform, setPlatform } = usePortal()
  const [open, setOpen] = useState(false)
  const ref = useRef(null)
  const location = useLocation()
  const navigate = useNavigate()

  useEffect(() => {
    if (!open) return undefined
    const onDown = e => { if (!ref.current?.contains(e.target)) setOpen(false) }
    const onKey = e => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  function choose(key) {
    setOpen(false)
    if (key === platform) return
    setPlatform(key)
    // Apex and run details belong to one platform; go somewhere that fits.
    if (key === 'servicenow' && location.pathname.startsWith('/apex')) navigate('/')
    if (location.pathname.startsWith('/runs/')) navigate('/runs')
  }

  const current = PLATFORMS[platform]
  return (
    <div className="platform" ref={ref}>
      <button
        className="platform-button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Platform: ${current.label}. Switch platform`}
        title="Switch between Salesforce and ServiceNow"
        onClick={() => setOpen(o => !o)}
      >
        <span className={`platform-dot ${platform}`} aria-hidden="true" />
        <span className="platform-long">{current.label}</span>
        <span className="platform-short">{current.short}</span>
        <ChevronDown size={14} aria-hidden="true" />
      </button>
      {open && (
        <div className="sys-pop platform-pop" role="menu" aria-label="Platform">
          {Object.values(PLATFORMS).map(p => (
            <button
              key={p.key}
              role="menuitemradio"
              aria-checked={p.key === platform}
              className={`platform-item ${p.key === platform ? 'on' : ''}`}
              onClick={() => choose(p.key)}
            >
              <span className={`platform-dot ${p.key}`} aria-hidden="true" />
              <span style={{ minWidth: 0 }}>
                <span className="name">{p.label}</span>
                <span className="hint">{PLATFORM_HINT[p.key]}</span>
              </span>
              {p.key === platform && <Check size={15} aria-hidden="true" />}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

export default function Layout() {
  const {
    health, healthLoaded, activeRun, live, openRunDialog, runDialog, theme, toggleTheme,
    session, setSession, notify, platform,
  } = usePortal()
  const nav = NAV.filter(n => !n.only || n.only === platform)
  // Busy when this browser started a run, or one is live on the server.
  const busy = !!(activeRun || live)
  const prog = live?.progress
  const pct = prog?.total ? Math.min(100, Math.round((prog.done / prog.total) * 100)) : null
  const since = activeRun?.startedAt || Date.parse(live?.started_at)
  const location = useLocation()
  const navigate = useNavigate()
  const [paletteOpen, setPaletteOpen] = useState(false)
  const [navRef, pill] = useIndicator(`${location.pathname}|${platform}`)
  const pendingG = useRef(0)

  const current = NAV.find(n => isActive(n.to, location.pathname))

  useEffect(() => {
    const name = location.pathname.startsWith('/runs/') ? 'Run detail' : current?.title || 'Not found'
    document.title = `${name} · SF TestHub`
  }, [current, location.pathname])

  useEffect(() => { warmAllRoutes() }, [])

  useEffect(() => { window.scrollTo({ top: 0 }) }, [location.pathname])

  // Global keyboard shortcuts.
  useEffect(() => {
    const onKey = e => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setPaletteOpen(o => !o)
        return
      }
      if (e.metaKey || e.ctrlKey || e.altKey || isTyping(e) || paletteOpen || runDialog.open) return
      const key = e.key.toLowerCase()
      if (key === '/') { e.preventDefault(); setPaletteOpen(true); return }
      if (Date.now() - pendingG.current < 1200 && GO_KEYS[key]) {
        pendingG.current = 0
        navigate(GO_KEYS[key])
        return
      }
      if (key === 'g') { pendingG.current = Date.now(); return }
      if (key === 'r' && !busy && health) { e.preventDefault(); openRunDialog() }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [paletteOpen, runDialog.open, busy, health, navigate, openRunDialog])

  async function logout() {
    await api.logout().catch(() => {})
    await clerkSignOut()
    setSession(s => ({ ...s, authenticated: !s?.auth_enabled, is_admin: false, role: null }))
    notify({ tone: 'info', title: 'Signed out' })
  }

  return (
    <div className="app">
      <a className="skip-link" href="#main">Skip to content</a>

      <header className="topbar">
        <div className="topbar-inner">
          <Link to="/" className="brand" onMouseEnter={() => prefetchRoute('/')} aria-label="SF TestHub home">
            <span className="brand-mark"><Check size={15} strokeWidth={3} aria-hidden="true" /></span>
            <span>TestHub</span>
          </Link>
          <PlatformSwitch />

          <nav className="nav" aria-label="Main" ref={navRef}>
            <span className="nav-indicator" style={pill} aria-hidden="true" />
            {nav.map(item => {
              const active = isActive(item.to, location.pathname)
              return (
                <Link
                  key={item.to}
                  to={item.to}
                  className={active ? 'active' : ''}
                  data-active={active}
                  aria-current={active ? 'page' : undefined}
                  onMouseEnter={() => prefetchRoute(item.to)}
                  onFocus={() => prefetchRoute(item.to)}
                  title={item.title}
                >
                  <item.icon size={15} aria-hidden="true" />
                  <span className="nav-text">{item.label}</span>
                </Link>
              )
            })}
          </nav>

          <div className="topbar-right">
            <button className="search-trigger" onClick={() => setPaletteOpen(true)} aria-label="Search tests, runs and pages" title="Search tests, runs and pages">
              <Search size={15} className="search-icon" aria-hidden="true" />
              <span className="grow">Search…</span>
              <span className="keys" aria-hidden="true">
                <kbd>{IS_MAC ? '⌘' : 'Ctrl'}</kbd><kbd>K</kbd>
              </span>
            </button>
            <SystemStatus health={health} healthLoaded={healthLoaded} />
            <button
              className="btn ghost icon"
              onClick={toggleTheme}
              aria-label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
              title={theme === 'dark' ? 'Light theme' : 'Dark theme'}
            >
              {theme === 'dark' ? <Sun size={16} /> : <Moon size={16} />}
            </button>
            {(session?.auth_enabled || session?.is_admin) && (
              <button className="btn ghost icon" onClick={logout} aria-label="Sign out" title={session?.is_admin ? 'Sign out (admin)' : 'Sign out'}>
                <LogOut size={16} />
              </button>
            )}
            <span className="topbar-run">
              {busy ? (
                <Link className="btn live-btn" to={live?.id ? `/runs/${live.id}` : '/'} title="Open the live run">
                  <span className="btn-text">{prog?.total ? `${prog.done}/${prog.total}` : activeRun?.apex ? 'Queuing' : 'Starting'}</span>
                </Link>
              ) : (
                <button className="btn primary" onClick={() => openRunDialog()} disabled={!health}>
                  <Play size={14} />
                  <span className="btn-text">Run tests</span>
                  <kbd>R</kbd>
                </button>
              )}
            </span>
          </div>
        </div>

        {busy && (
          <>
            <div className={`run-progress ${pct != null ? 'determinate' : ''}`} aria-hidden="true">
              {pct != null && <span style={{ width: `${pct}%` }} />}
            </div>
            <div className="run-banner" role="status" aria-live="polite">
              <span className="dot live" style={{ background: 'var(--run)' }} aria-hidden="true" />
              <span>
                {live?.id ? <Link className="link" to={`/runs/${live.id}`}>Run #{live.id}</Link> : 'Run'} · <strong>{activeRun?.label || live?.scope_label || 'tests'}</strong>
                <span className="run-label">
                  {prog?.total
                    ? ` · ${prog.done} of ${prog.total} done${prog.counts ? ` · ${(prog.counts.failed || 0) + (prog.counts.error || 0)} failed` : ''}`
                    : ' · starting'}
                </span>
              </span>
              <Elapsed since={since} />
            </div>
          </>
        )}
      </header>

      <main className="content" id="main" tabIndex={-1}>
        <Suspense fallback={<div className="card"><SkeletonRows rows={6} /></div>}>
          <div className="page" key={`${location.pathname}|${platform}`}>
            <Outlet />
          </div>
        </Suspense>
      </main>

      <footer className="footer">
        <span>SF TestHub {health ? `v${health.version}` : ''} · Salesforce and ServiceNow test portal</span>
        <span className="keys" aria-label="Keyboard shortcuts">
          <span><kbd>Ctrl</kbd><kbd>K</kbd> search</span>
          <span><kbd>R</kbd> run tests</span>
          <span><kbd>G</kbd> then <kbd>D</kbd><kbd>R</kbd><kbd>T</kbd><kbd>A</kbd><kbd>E</kbd> go to page</span>
        </span>
      </footer>

      {runDialog.open && <RunDialog preset={runDialog.preset} />}
      {paletteOpen && <CommandPalette onClose={() => setPaletteOpen(false)} />}
      <Toasts />
    </div>
  )
}
