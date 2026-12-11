import { useEffect } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { ChevronLeft, ChevronRight, History, Play, RefreshCw } from 'lucide-react'
import { useData, usePortal } from '../context/PortalContext'
import { prefetchRoute, RUNS_PAGE_SIZE, runsQuery } from '../lib/routes'
import { formatDateTime, formatDuration, relativeTime } from '../lib/format'
import StatusBadge from '../components/StatusBadge'
import { Alert, Card, EmptyState, ResultBar, Segmented, SkeletonRows } from '../components/ui'

const FILTERS = [
  { value: '', label: 'All' },
  { value: 'passed', label: 'Passed' },
  { value: 'failed', label: 'Failed' },
  { value: 'error', label: 'Error' },
  { value: 'running', label: 'Running' },
]

const KINDS = {
  salesforce: [
    { value: '', label: 'All runs' },
    { value: 'pytest', label: 'API tests' },
    { value: 'apex', label: 'Apex tests' },
    { value: 'deploy', label: 'Deploy checks' },
    { value: 'ui', label: 'Screen tests' },
  ],
  servicenow: [
    { value: '', label: 'All runs' },
    { value: 'sn', label: 'Run on the website' },
    { value: 'sn_ui', label: 'Screen tests (CI)' },
  ],
}
const KIND_TAG = { apex: 'Apex', deploy: 'Deploy check', ui: 'Screens', sn_ui: 'Screens' }

export default function Runs() {
  const { openRunDialog, activeRun, live, health, platform, platformInfo } = usePortal()
  const kinds = KINDS[platform]
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const status = params.get('status') || ''
  const kindParam = params.get('kind') || ''
  const kind = kinds.some(k => k.value === kindParam) ? kindParam : ''
  const page = Math.max(1, Number(params.get('page')) || 1)

  const runs = useData(runsQuery(status, page, kind, platform))
  const { reload } = runs

  // Keep the list fresh while any run is in progress (here or elsewhere).
  const anyRunning = runs.data?.runs?.some(r => r.status === 'running')
  useEffect(() => {
    if (!anyRunning) return undefined
    const t = setInterval(() => reload(), 5000)
    return () => clearInterval(t)
  }, [anyRunning, reload])

  function update(changes) {
    const p = new URLSearchParams(params)
    Object.entries(changes).forEach(([k, v]) => (v ? p.set(k, v) : p.delete(k)))
    setParams(p, { replace: true })
  }

  const data = runs.data
  const total = data?.total || 0
  const pages = Math.max(1, Math.ceil(total / RUNS_PAGE_SIZE))

  return (
    <>
      <div className="page-head">
        <div>
          <div className="eyebrow">HISTORY · {platformInfo.label.toUpperCase()}</div>
          <h1>Test runs</h1>
          <p>Every execution of the suite, newest first. Select a run to see each test’s outcome and output.</p>
        </div>
        <div className="actions">
          <button className="btn" onClick={() => reload()} disabled={runs.fetching}>
            <RefreshCw size={14} className={runs.fetching ? 'spin' : undefined} /> Refresh
          </button>
          <button className="btn primary" onClick={() => openRunDialog({ platform })} disabled={!!(activeRun || live) || !health}>
            <Play size={14} /> Run tests
          </button>
        </div>
      </div>

      {data && data.database_enabled === false && (
        <Alert tone="info">Run history needs a database, and none is configured.</Alert>
      )}
      {runs.error && <Alert tone="danger">Could not load runs: {runs.error.message}</Alert>}

      <Card flush>
        <div className="toolbar">
          <Segmented label="Filter by status" options={FILTERS} value={status} onChange={v => update({ status: v, page: null })} />
          <select className="select" value={kind} onChange={e => update({ kind: e.target.value, page: null })} aria-label="Filter by kind of run">
            {kinds.map(k => <option key={k.value} value={k.value}>{k.label}</option>)}
          </select>
          <div className="grow" />
          <span className="muted" style={{ fontSize: 13 }}>{data ? `${total} run${total === 1 ? '' : 's'}` : ''}</span>
        </div>

        {runs.loading ? <SkeletonRows rows={6} />
          : !data?.runs?.length ? (
            <EmptyState icon={History} title={status || kind ? 'No runs match these filters' : 'No runs yet'}>
              {status || kind ? 'Try another filter.' : 'Start a run to see it here.'}
            </EmptyState>
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Run</th>
                    <th>Status</th>
                    <th>Scope</th>
                    <th>Started</th>
                    <th style={{ width: 170 }}>Results</th>
                    <th className="num">Passed</th>
                    <th className="num">Failed</th>
                    <th className="num">Skipped</th>
                    <th className="num">Duration</th>
                  </tr>
                </thead>
                <tbody>
                  {data.runs.map((r, i) => (
                    <tr
                      key={r.id}
                      className="clickable"
                      style={{ animationDelay: `${i * 25}ms` }}
                      onClick={() => navigate(`/runs/${r.id}`)}
                      onMouseEnter={() => prefetchRoute(`/runs/${r.id}`)}
                    >
                      <td><Link className="run-id" to={`/runs/${r.id}`} onClick={e => e.stopPropagation()}>#{r.id}</Link></td>
                      <td><StatusBadge status={r.status} /></td>
                      <td>
                        <div style={{ fontWeight: 500 }}>
                          {KIND_TAG[r.kind] && <span className="tag kind-tag" style={{ marginRight: 6 }}>{KIND_TAG[r.kind]}</span>}
                          {(r.scope_label || 'Full suite').replace(/^(Apex|Deploy check) · /, '')}
                          {(r.kind === 'apex' || r.kind === 'deploy') && r.coverage?.percent != null && <span className="muted" style={{ fontWeight: 400 }}> · {r.coverage.percent}% coverage</span>}
                        </div>
                        <div className="muted" style={{ fontSize: 12 }}>
                          {r.connection_name || '—'}{r.environment ? ` · ${r.environment.toUpperCase()}` : ''}
                          {r.started_by ? ` · ${r.started_by}` : r.trigger && r.trigger !== 'Portal' ? ` · ${r.trigger}` : ''}
                        </div>
                      </td>
                      <td className="nowrap" title={formatDateTime(r.started_at)}>
                        {relativeTime(r.started_at)}
                        <div className="muted" style={{ fontSize: 12 }}>{formatDateTime(r.started_at)}</div>
                      </td>
                      <td><ResultBar passed={r.passed} failed={r.failed} errors={r.errors_count} skipped={r.skipped} /></td>
                      <td className={`num ${r.passed ? 'cell-pass' : ''}`}>{r.passed}</td>
                      <td className={`num ${r.failed + r.errors_count ? 'cell-fail' : ''}`}>{r.failed + r.errors_count}</td>
                      <td className="num">{r.skipped}</td>
                      <td className="num">{r.status === 'running' ? '…' : formatDuration(r.duration_ms)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

        {total > RUNS_PAGE_SIZE && (
          <div className="pagination">
            <span>Page {page} of {pages}</span>
            <div style={{ display: 'flex', gap: 8 }}>
              <button className="btn sm" disabled={page <= 1} onClick={() => update({ page: page - 1 > 1 ? String(page - 1) : null })}>
                <ChevronLeft size={14} /> Previous
              </button>
              <button className="btn sm" disabled={page >= pages} onClick={() => update({ page: String(page + 1) })}>
                Next <ChevronRight size={14} />
              </button>
            </div>
          </div>
        )}
      </Card>
    </>
  )
}
