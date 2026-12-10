/* eslint-disable react-refresh/only-export-components */
import {
  createContext, useCallback, useContext, useEffect, useMemo, useRef, useState,
} from 'react'
import { api } from '../lib/api'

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
    setToasts(list => list.filter(t => t.id !== id))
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

  const startRun = useCallback(async (selection, label) => {
    if (activeRunRef.current) return null
    const run = { selection, label, startedAt: Date.now() }
    activeRunRef.current = run
    setActiveRun(run)
    setRunDialog({ open: false, preset: null })
    bumpData()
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
      bumpData()
      refreshHealth()
    }
  }, [bumpData, notify, refreshHealth])

  const value = useMemo(() => ({
    health, healthLoaded, refreshHealth,
    session, refreshSession, setSession,
    activeRun, startRun,
    dataVersion, bumpData,
    toasts, notify, dismissToast,
    runDialog,
    openRunDialog: (preset = null) => setRunDialog({ open: true, preset }),
    closeRunDialog: () => setRunDialog({ open: false, preset: null }),
    theme, toggleTheme: () => setTheme(t => (t === 'dark' ? 'light' : 'dark')),
  }), [
    health, healthLoaded, refreshHealth, session, refreshSession, activeRun,
    startRun, dataVersion, bumpData, toasts, notify, dismissToast, runDialog, theme,
  ])

  return <PortalContext.Provider value={value}>{children}</PortalContext.Provider>
}

export function usePortal() {
  const ctx = useContext(PortalContext)
  if (!ctx) throw new Error('usePortal must be used inside PortalProvider')
  return ctx
}

/** Load data from an async function; reloads when deps or dataVersion change. */
export function useApi(fn, deps = []) {
  const { dataVersion } = usePortal()
  const [state, setState] = useState({ data: null, error: null, loading: true })

  const load = useCallback(async (silent = false) => {
    if (!silent) setState(s => ({ ...s, loading: true }))
    try {
      const data = await fn()
      setState({ data, error: null, loading: false })
    } catch (error) {
      setState(s => ({ data: s.data, error, loading: false }))
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)

  useEffect(() => {
    load(dataVersion > 0)
  }, [load, dataVersion])

  return { ...state, reload: load }
}
