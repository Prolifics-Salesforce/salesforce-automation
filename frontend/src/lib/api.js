import { plain } from './failures'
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
  try {
    response = await fetch(`${BASE}${path}`, {
      method,
      signal,
      credentials: 'include',
      headers: body ? { 'Content-Type': 'application/json' } : undefined,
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
  login: password => request('/auth/login', { method: 'POST', body: { password } }),
  logout: () => request('/auth/logout', { method: 'POST' }),
  config: () => request('/config'),
  stats: (window = 30) => request(`/stats?window=${window}`),
  tests: ({ refresh = false } = {}) => request(`/tests${refresh ? '?refresh=true' : ''}`).then(cleanCatalog),
  runs: ({ limit = 20, offset = 0, status } = {}) => {
    const q = new URLSearchParams({ limit, offset })
    if (status) q.set('status', status)
    return request(`/runs?${q}`)
  },
  run: id => request(`/runs/${id}`).then(cleanRun),
  createRun: selection => request('/runs', { method: 'POST', body: selection }),
  activeRun: () => request('/runs/active'),
  junitUrl: id => `${BASE}/runs/${id}/junit.xml`,

  connections: () => request('/connections'),
  createConnection: body => request('/connections', { method: 'POST', body }),
  updateConnection: (id, body) => request(`/connections/${id}`, { method: 'PUT', body }),
  deleteConnection: id => request(`/connections/${id}`, { method: 'DELETE' }),
  defaultConnection: id => request(`/connections/${id}/default`, { method: 'POST' }),
  checkConnection: id => request(`/connections/${id}/check`, { method: 'POST' }),
  checkDraft: (body, id) => request(`/connections/check${id ? `?id=${id}` : ''}`, { method: 'POST', body }),

  customTests: () => request('/custom-tests'),
  customTest: id => request(`/custom-tests/${id}`),
  analyseTest: content => request('/custom-tests/analyse', { method: 'POST', body: { content } }),
  createTest: body => request('/custom-tests', { method: 'POST', body }),
  updateTest: (id, body) => request(`/custom-tests/${id}`, { method: 'PUT', body }),
  deleteTest: id => request(`/custom-tests/${id}`, { method: 'DELETE' }),
}
