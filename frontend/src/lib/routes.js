import { lazy } from 'react'
import { prefetchQuery, Q } from './query'

// Each page is its own chunk; hovering a link loads the chunk and its data
// before the click, so navigation feels instant.
const loaders = {
  dashboard: () => import('../pages/Dashboard'),
  runs: () => import('../pages/Runs'),
  runDetail: () => import('../pages/RunDetail'),
  tests: () => import('../pages/Tests'),
  settings: () => import('../pages/Settings'),
  testEditor: () => import('../pages/TestEditor'),
  apex: () => import('../pages/Apex'),
  automation: () => import('../pages/Automation'),
}

export const Pages = {
  Dashboard: lazy(loaders.dashboard),
  Runs: lazy(loaders.runs),
  RunDetail: lazy(loaders.runDetail),
  Tests: lazy(loaders.tests),
  Settings: lazy(loaders.settings),
  TestEditor: lazy(loaders.testEditor),
  Apex: lazy(loaders.apex),
  Automation: lazy(loaders.automation),
}

export const RUNS_PAGE_SIZE = 20

/** The platform chosen in the header (kept in the browser). */
export const savedPlatform = () => (localStorage.getItem('testhub-platform') === 'servicenow' ? 'servicenow' : 'salesforce')

export function runsQuery(status, page = 1, kind = '', platform = savedPlatform()) {
  const params = { limit: RUNS_PAGE_SIZE, offset: (page - 1) * RUNS_PAGE_SIZE, platform }
  if (status) params.status = status
  if (kind) params.kind = kind
  return Q.runs(params)
}

export function prefetchRoute(href) {
  const path = String(href).split('?')[0]
  const run = path.match(/^\/runs\/(\d+)$/)
  if (run) {
    loaders.runDetail()
    prefetchQuery(Q.run(run[1]))
    prefetchQuery(Q.tests(savedPlatform()), 60000)
    return
  }
  switch (path) {
    case '/':
      loaders.dashboard()
      prefetchQuery(Q.stats(30, savedPlatform() === 'servicenow' ? 'sn' : 'pytest'))
      prefetchQuery(Q.tests(savedPlatform()), 60000)
      break
    case '/runs':
      loaders.runs()
      prefetchQuery(runsQuery(''))
      break
    case '/tests':
      loaders.tests()
      prefetchQuery(Q.tests(savedPlatform()), 60000)
      break
    case '/apex':
      loaders.apex()
      prefetchQuery(Q.connections())
      break
    case '/automation':
      loaders.automation()
      prefetchQuery(Q.schedules())
      break
    case '/settings':
      loaders.settings()
      prefetchQuery(Q.config(), 60000)
      prefetchQuery(Q.connections())
      prefetchQuery(Q.snInstances())
      break
    default:
  }
}

/** Load every page chunk once the browser is idle. */
export function warmAllRoutes() {
  const idle = window.requestIdleCallback || (cb => setTimeout(cb, 1500))
  idle(() => Object.values(loaders).forEach(load => load()))
}
