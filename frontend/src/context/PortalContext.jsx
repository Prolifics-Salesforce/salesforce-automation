/* eslint-disable react-refresh/only-export-components */
import {
  createContext, useCallback, useContext, useEffect, useMemo, useRef, useState,
} from 'react'
import { api } from '../lib/api'
import { useQuery } from '../lib/query'

const PortalContext = createContext(null)

let toastSeq = 0

export const PLATFORMS = {
  salesforce: { key: 'salesforce', label: 'Salesforce', short: 'SF', runKinds: ['pytest', 'apex', 'deploy', 'ui'] },
  servicenow: { key: 'servicenow', label: 'ServiceNow', short: 'SN', runKinds: ['sn', 'sn_ui'] },
}

/** Which platform a run belongs to, from its kind. */
export const platformOfKind = kind => (kind === 'sn' || kind === 'sn_ui' ? 'servicenow' : 'salesforce')

function initialPlatform() {
  const saved = localStorage.getItem('testhub-platform')
  return PLATFORMS[saved] ? saved : 'salesforce'
}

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
  const liveKindRef = useRef(null)
  const [dataVersion, setDataVersion] = useState(0)
  const [toasts, setToasts] = useState([])
  const [runDialog, setRunDialog] = useState({ open: false, preset: null })
  const [theme, setTheme] = useState(initialTheme)
  const [platform, setPlatformState] = useState(initialPlatform)
  const activeRunRef = useRef(null)

  const setPlatform = useCallback(next => {
    if (!PLATFORMS[next]) return
    localStorage.setItem('testhub-platform', next)
    setPlatformState(next)
  }, [])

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

  const announceRun = useCallback((result) => {
    const s = result.status
    const failing = (result.failed || 0) + (result.errors_count || 0)
    const title = s === 'no_tests' ? 'found no tests'
      : s === 'passed' ? 'passed'
      : s === 'aborted' ? 'was stopped'
      : s === 'error' ? 'could not run'
      : 'finished with failures'
    const cov = result.coverage?.percent
    notify({
      tone: s === 'passed' ? 'success' : s === 'no_tests' || s === 'aborted' ? 'warning' : 'error',
      title: `${result.id ? `Run #${result.id}` : 'Run'} ${title}`,
      text: s === 'error' && result.errors
        ? result.errors
        : `${result.passed} passed · ${failing} failed · ${result.skipped} skipped${cov != null ? ` · ${cov}% coverage` : ''}`,
      runId: result.id,
      duration: 9000,
    })
  }, [notify])

  const pollLive = useCallback(async () => {
    try {
      const { run } = await api.activeRun()
      const previous = liveIdRef.current
      const previousKind = liveKindRef.current
      liveIdRef.current = run?.id ?? null
      liveKindRef.current = run?.kind ?? null
      setLive(run)
      // The run we were following finished on the server: refresh every
      // view and say how it went.
      if (previous && previous !== run?.id && !activeRunRef.current) {
        setDataVersion(v => v + 1)
        if (previousKind) api.run(previous).then(announceRun).catch(() => {})
      }
    } catch {
      // Keep the last known state; the next poll retries.
    }
  }, [announceRun])

  /** Start a run that continues on the server; progress arrives through pollLive. */
  const follow = useCallback(async (start, { label, queued, failed }) => {
    if (activeRunRef.current || liveIdRef.current) return null
    const pending = { label, startedAt: Date.now() }
    activeRunRef.current = pending
    setActiveRun(pending)
    try {
      const run = await start()
      if (run.status !== 'running') {   // no database: the run finished in the request
        announceRun(run)
        if (run.db_error) notify({ tone: 'warning', title: 'Run not saved', text: run.db_error })
        return run
      }
      liveIdRef.current = run.id
      liveKindRef.current = run.kind
      setLive(run)
      notify({ tone: 'info', title: `Run #${run.id} ${queued.title}`, text: queued.text, runId: run.id })
      setTimeout(pollLive, 1500)
      return run
    } catch (error) {
      notify({ tone: 'error', title: failed, text: error.message, duration: 9000 })
      return null
    } finally {
      activeRunRef.current = null
      setActiveRun(null)
      bumpData()
    }
  }, [announceRun, bumpData, notify, pollLive])

  const startApexRun = useCallback(body => follow(() => api.startApexRun(body), {
    label: 'Queuing Apex tests in Salesforce',
    queued: { title: 'queued in Salesforce', text: 'Salesforce runs the Apex tests; progress shows here, and the run keeps going if you leave.' },
    failed: 'Could not start Apex tests',
  }), [follow])

  const startDeployCheck = useCallback(body => follow(() => api.startDeployCheck(body), {
    label: 'Sending the deploy check to Salesforce',
    queued: { title: 'sent to Salesforce', text: 'A check-only deployment: Salesforce compiles and tests the Apex, then rolls it back. Nothing in the org changes.' },
    failed: 'Could not start the deploy check',
  }), [follow])

  const startScheduleNow = useCallback(id => follow(() => api.runSchedule(id), {
    label: 'Starting the scheduled run',
    queued: { title: 'started', text: 'The run continues on the server; you can leave this page.' },
    failed: 'Could not start the run',
  }), [follow])

  const abortRun = useCallback(async (id) => {
    try {
      const out = await api.abortRun(id)
      if (out.status !== 'aborted') {
        notify({ tone: 'info', title: `Run #${id} finished before it could be stopped`, runId: id })
      }
    } catch (error) {
      notify({ tone: 'error', title: 'Could not stop the run', text: error.message, duration: 9000 })
    } finally {
      await pollLive()
      bumpData()
    }
  }, [bumpData, notify, pollLive])

  const watching = !!(activeRun || live)
  useEffect(() => {
    // Initial check, then fast polling while a run is live, slow otherwise.
    // eslint-disable-next-line react/set-state-in-effect
    pollLive()
    const timer = setInterval(pollLive, watching ? 1500 : 15000)
    return () => clearInterval(timer)
  }, [pollLive, watching])

  const startRun = useCallback((selection, label) => {
    setRunDialog({ open: false, preset: null })
    const sn = selection.platform === 'servicenow'
    return follow(() => api.createRun(selection), {
      label: label || (sn ? 'Starting ServiceNow tests' : 'Starting tests'),
      queued: {
        title: 'started',
        text: sn
          ? 'The ServiceNow tests run on the server in batches; the run keeps going if you leave.'
          : 'The tests run on the server in batches; the run keeps going if you leave.',
      },
      failed: 'Could not run tests',
    })
  }, [follow])

  const value = useMemo(() => ({
    health, healthLoaded, refreshHealth,
    session, refreshSession, setSession,
    activeRun, startRun, live, startApexRun, startDeployCheck, startScheduleNow, abortRun,
    dataVersion, bumpData,
    toasts, notify, dismissToast,
    runDialog,
    openRunDialog: (preset = null) => setRunDialog({ open: true, preset }),
    closeRunDialog: () => setRunDialog({ open: false, preset: null }),
    theme, toggleTheme: () => setTheme(t => (t === 'dark' ? 'light' : 'dark')),
    platform, setPlatform, platformInfo: PLATFORMS[platform],
  }), [
    health, healthLoaded, refreshHealth, session, refreshSession, activeRun, live,
    startRun, startApexRun, startDeployCheck, startScheduleNow, abortRun, dataVersion, bumpData, toasts, notify, dismissToast, runDialog, theme,
    platform, setPlatform,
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
