/* eslint-disable react-refresh/only-export-components */
import {
  createContext, useCallback, useContext, useEffect, useMemo, useRef, useState,
} from 'react'
import { api } from '../lib/api'
import { useQuery } from '../lib/query'

const PortalContext = createContext(null)

let toastSeq = 0

function initialTheme() {
  const saved = localStorage.getItem('testhub-theme')
  if (saved === 'light' || saved === 'dark') return saved
  return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

export function PortalProvider({ children }) {
  const [health, setHealth] = useState(null)
  const [healthLoaded, setHealthLoaded] = useState(false)
  const [session, setSession] = useState(null)
  const [activeRun, setActiveRun] = useState(null)
  // The run in progress on the server (started here or in any other
  // browser), with live per-test progress.
  const [live, setLive] = useState(null)
  const liveIdRef = useRef(null)
  const [dataVersion, setDataVersion] = useState(0)
  const [toasts, setToasts] = useState([])
  const [runDialog, setRunDialog] = useState({ open: false, preset: null })
  const [theme, setTheme] = useState(initialTheme)
  const activeRunRef = useRef(null)

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    localStorage.setItem('testhub-theme', theme)
  }, [theme])

  const dismissToast = useCallback(id => {
    // Mark as leaving so the exit animation plays, then remove.
    setToasts(list => list.map(t => (t.id === id ? { ...t, leaving: true } : t)))
    setTimeout(() => setToasts(list => list.filter(t => t.id !== id)), 220)
  }, [])

  const notify = useCallback((toast) => {
    const id = ++toastSeq
    setToasts(list => [...list.slice(-3), { id, tone: 'info', ...toast }])
    setTimeout(() => dismissToast(id), toast.duration || 6000)
  }, [dismissToast])

  const refreshHealth = useCallback(async () => {
    try {
      setHealth(await api.health())
    } catch {
      setHealth(null)
    } finally {
      setHealthLoaded(true)
    }
  }, [])

  const refreshSession = useCallback(async () => {
    try {
      setSession(await api.session())
    } catch {
      setSession({ auth_enabled: false, authenticated: true, unreachable: true })
    }
  }, [])

  useEffect(() => {
    // Initial load from the API (state updates happen after the awaits).
    // eslint-disable-next-line react/set-state-in-effect
    refreshHealth()
    refreshSession()
    const onUnauthorized = () => setSession(s => ({ ...(s || {}), auth_enabled: true, authenticated: false }))
    window.addEventListener('portal:unauthorized', onUnauthorized)
    const timer = setInterval(refreshHealth, 60000)
    return () => {
      window.removeEventListener('portal:unauthorized', onUnauthorized)
      clearInterval(timer)
    }
  }, [refreshHealth, refreshSession])

  const bumpData = useCallback(() => setDataVersion(v => v + 1), [])

  const pollLive = useCallback(async () => {
    try {
      const { run } = await api.activeRun()
      const previous = liveIdRef.current
      liveIdRef.current = run?.id ?? null
      setLive(run)
      // A run started elsewhere just finished: refresh every view.
      if (previous && previous !== run?.id && !activeRunRef.current) setDataVersion(v => v + 1)
    } catch {
      // Keep the last known state; the next poll retries.
    }
  }, [])

  const watching = !!(activeRun || live)
  useEffect(() => {
    // Initial check, then fast polling while a run is live, slow otherwise.
    // eslint-disable-next-line react/set-state-in-effect
    pollLive()
    const timer = setInterval(pollLive, watching ? 1500 : 15000)
    return () => clearInterval(timer)
  }, [pollLive, watching])

  const startRun = useCallback(async (selection, label) => {
    if (activeRunRef.current) return null
    const run = { selection, label, startedAt: Date.now() }
    activeRunRef.current = run
    setActiveRun(run)
    setRunDialog({ open: false, preset: null })
    bumpData()
    setTimeout(pollLive, 700)
    try {
      const result = await api.createRun(selection)
      const s = result.status
      notify({
        tone: s === 'passed' ? 'success' : s === 'no_tests' ? 'warning' : 'error',
        title: `${result.id ? `Run #${result.id}` : 'Run'} ${s === 'no_tests' ? 'found no tests' : s === 'passed' ? 'passed' : 'finished with failures'}`,
        text: `${result.passed} passed · ${result.failed + result.errors_count} failed · ${result.skipped} skipped`,
        runId: result.id,
        duration: 9000,
      })
      if (result.db_error) {
        notify({ tone: 'warning', title: 'Run not saved', text: result.db_error })
      }
      return result
    } catch (error) {
      notify({ tone: 'error', title: 'Could not run tests', text: error.message, duration: 9000 })
      return null
    } finally {
      activeRunRef.current = null
      setActiveRun(null)
      liveIdRef.current = null
      setLive(null)
      bumpData()
      refreshHealth()
    }
  }, [bumpData, notify, refreshHealth, pollLive])

  const value = useMemo(() => ({
    health, healthLoaded, refreshHealth,
    session, refreshSession, setSession,
    activeRun, startRun, live,
    dataVersion, bumpData,
    toasts, notify, dismissToast,
    runDialog,
    openRunDialog: (preset = null) => setRunDialog({ open: true, preset }),
    closeRunDialog: () => setRunDialog({ open: false, preset: null }),
    theme, toggleTheme: () => setTheme(t => (t === 'dark' ? 'light' : 'dark')),
  }), [
    health, healthLoaded, refreshHealth, session, refreshSession, activeRun, live,
    startRun, dataVersion, bumpData, toasts, notify, dismissToast, runDialog, theme,
  ])

  return <PortalContext.Provider value={value}>{children}</PortalContext.Provider>
}

export function usePortal() {
  const ctx = useContext(PortalContext)
  if (!ctx) throw new Error('usePortal must be used inside PortalProvider')
  return ctx
}

/** Subscribe to a cached query; refetches after every finished run. */
export function useData(def) {
  const { dataVersion } = usePortal()
  return useQuery(def, dataVersion)
}
