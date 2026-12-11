import { plain } from './failures'
import { clerkToken } from './clerkSession'
// The API is served from the same site at /api (Vercel function in
// production, Vite proxy to FastAPI in local dev). Set VITE_API_BASE_URL
// only to use an API hosted elsewhere.
const BASE = (import.meta.env.VITE_API_BASE_URL || '') + '/api'

export class ApiError extends Error {
  constructor(message, status) {
    super(message)
    this.status = status
  }
}

async function request(path, { method = 'GET', body, signal } = {}) {
  let response
  const headers = {}
  if (body) headers['Content-Type'] = 'application/json'
  const token = await clerkToken()
  if (token) headers['X-Clerk-Token'] = token
  try {
    response = await fetch(`${BASE}${path}`, {
      method,
      signal,
      credentials: 'include',
      headers,
      body: body ? JSON.stringify(body) : undefined,
    })
  } catch (error) {
    if (error.name === 'AbortError') throw error
    throw new ApiError('Cannot reach the API. Check your connection.', 0)
  }

  if (response.status === 401 && !path.startsWith('/auth/')) {
    window.dispatchEvent(new Event('portal:unauthorized'))
  }

  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`
    try {
      const data = await response.json()
      if (data?.detail) {
        detail = typeof data.detail === 'string'
          ? data.detail
          : data.detail.map(d => d.msg).join('; ')
      }
    } catch {
      // not JSON
    }
    throw new ApiError(detail, response.status)
  }

  return response.json()
}

// Runs saved before colour codes were stripped at the source still carry them.
const cleanRun = run => ({
  ...run,
  output: plain(run.output),
  errors: plain(run.errors),
  tests: (run.tests || []).map(t => ({ ...t, message: plain(t.message), details: plain(t.details) })),
})
const cleanCatalog = data => ({
  ...data,
  tests: (data.tests || []).map(t => ({ ...t, last_message: plain(t.last_message) })),
})

export const api = {
  health: () => request('/health'),
  session: () => request('/auth/session'),
  login: (password, name) => request('/auth/login', { method: 'POST', body: { password, name: name || undefined } }),
  logout: () => request('/auth/logout', { method: 'POST' }),
  clerkSignedIn: () => request('/auth/signed-in', { method: 'POST' }),
  config: () => request('/config'),
  stats: (window = 30, kind = 'pytest') => request(`/stats?window=${window}&kind=${kind}`),
  tests: ({ refresh = false, platform = 'salesforce' } = {}) => {
    const q = new URLSearchParams({ platform })
    if (refresh) q.set('refresh', 'true')
    return request(`/tests?${q}`).then(cleanCatalog)
  },
  runs: ({ limit = 20, offset = 0, status, kind, platform } = {}) => {
    const q = new URLSearchParams({ limit, offset })
    if (status) q.set('status', status)
    if (kind) q.set('kind', kind)
    if (platform) q.set('platform', platform)
    return request(`/runs?${q}`)
  },
  run: id => request(`/runs/${id}`).then(cleanRun),
  createRun: selection => request('/runs', { method: 'POST', body: selection }),
  activeRun: () => request('/runs/active'),
  junitUrl: id => `${BASE}/runs/${id}/junit.xml`,
  abortRun: id => request(`/runs/${id}/abort`, { method: 'POST' }),

  apex: ({ connectionId, refresh = false } = {}) => {
    const q = new URLSearchParams()
    if (connectionId) q.set('connection_id', connectionId)
    if (refresh) q.set('refresh', 'true')
    return request(`/apex?${q}`)
  },
  startApexRun: body => request('/apex/runs', { method: 'POST', body }),
  startDeployCheck: body => request('/apex/deploy-check', { method: 'POST', body }),
  sweepConnection: (id, hours = 1) => request(`/connections/${id}/sweep?older_than_hours=${hours}`, { method: 'POST' }),

  schedules: () => request('/schedules'),
  createSchedule: body => request('/schedules', { method: 'POST', body }),
  updateSchedule: (id, body) => request(`/schedules/${id}`, { method: 'PUT', body }),
  deleteSchedule: id => request(`/schedules/${id}`, { method: 'DELETE' }),
  runSchedule: id => request(`/schedules/${id}/run`, { method: 'POST' }),

  tokens: () => request('/tokens'),
  createToken: name => request('/tokens', { method: 'POST', body: { name } }),
  revokeToken: id => request(`/tokens/${id}`, { method: 'DELETE' }),

  alerts: () => request('/alerts'),
  saveAlerts: body => request('/alerts', { method: 'PUT', body }),
  testAlert: () => request('/alerts/test', { method: 'POST' }),

  activity: ({ limit = 50, offset = 0, action } = {}) => {
    const q = new URLSearchParams({ limit, offset })
    if (action) q.set('action', action)
    return request(`/activity?${q}`)
  },

  knownIssues: () => request('/known-issues'),
  markKnown: body => request('/known-issues', { method: 'POST', body }),
  clearKnown: nodeid => request(`/known-issues?nodeid=${encodeURIComponent(nodeid)}`, { method: 'DELETE' }),

  connections: () => request('/connections'),
  createConnection: body => request('/connections', { method: 'POST', body }),
  updateConnection: (id, body) => request(`/connections/${id}`, { method: 'PUT', body }),
  deleteConnection: id => request(`/connections/${id}`, { method: 'DELETE' }),
  defaultConnection: id => request(`/connections/${id}/default`, { method: 'POST' }),
  checkConnection: id => request(`/connections/${id}/check`, { method: 'POST' }),
  checkDraft: (body, id) => request(`/connections/check${id ? `?id=${id}` : ''}`, { method: 'POST', body }),

  snInstances: () => request('/sn-instances'),
  createInstance: body => request('/sn-instances', { method: 'POST', body }),
  updateInstance: (id, body) => request(`/sn-instances/${id}`, { method: 'PUT', body }),
  deleteInstance: id => request(`/sn-instances/${id}`, { method: 'DELETE' }),
  defaultInstance: id => request(`/sn-instances/${id}/default`, { method: 'POST' }),
  checkInstance: id => request(`/sn-instances/${id}/check`, { method: 'POST' }),
  checkInstanceDraft: (body, id) => request(`/sn-instances/check${id ? `?id=${id}` : ''}`, { method: 'POST', body }),
  sweepInstance: (id, hours = 1) => request(`/sn-instances/${id}/sweep?older_than_hours=${hours}`, { method: 'POST' }),

  customTests: () => request('/custom-tests'),
  customTest: id => request(`/custom-tests/${id}`),
  testSource: file => request(`/tests/source?file=${encodeURIComponent(file)}`),
  analyseTest: content => request('/custom-tests/analyse', { method: 'POST', body: { content } }),
  createTest: body => request('/custom-tests', { method: 'POST', body }),
  updateTest: (id, body) => request(`/custom-tests/${id}`, { method: 'PUT', body }),
  deleteTest: id => request(`/custom-tests/${id}`, { method: 'DELETE' }),
}
