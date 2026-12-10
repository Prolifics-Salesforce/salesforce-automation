import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { ChevronLeft, ChevronRight, History, Play, RefreshCw } from 'lucide-react'
import { useApi, usePortal } from '../context/PortalContext'
import { api } from '../lib/api'
import { formatDateTime, formatDuration, relativeTime } from '../lib/format'
import StatusBadge from '../components/StatusBadge'
import { Alert, Card, EmptyState, ResultBar, Segmented, SkeletonRows } from '../components/ui'

const PAGE_SIZE = 20

const FILTERS = [
  { value: '', label: 'All' },
  { value: 'passed', label: 'Passed' },
  { value: 'failed', label: 'Failed' },
  { value: 'error', label: 'Error' },
  { value: 'running', label: 'Running' },
]

export default function Runs() {
  const { openRunDialog, activeRun, health } = usePortal()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const status = params.get('status') || ''
  const page = Math.max(1, Number(params.get('page')) || 1)

  const runs = useApi(
    () => api.runs({ limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE, status: status || undefined }),
    [status, page],
  )

  // Keep the list fresh while any run is in progress (here or elsewhere).
  const anyRunning = runs.data?.runs?.some(r => r.status === 'running')
  const { reload } = runs
  useEffect(() => {
    if (!anyRunning) return
    const t = setInterval(() => reload(true), 5000)
    return () => clearInterval(t)
  }, [anyRunning, reload])

  const [refreshing, setRefreshing] = useState(false)
  async function refresh() {
    setRefreshing(true)
    await reload(true)
    setRefreshing(false)
  }

  function setFilter(next) {
    const p = new URLSearchParams(params)
    if (next) p.set('status', next); else p.delete('status')
    p.delete('page')
    setParams(p)
  }

  function goPage(n) {
    const p = new URLSearchParams(params)
    if (n > 1) p.set('page', n); else p.delete('page')
    setParams(p)
  }

  const data = runs.data
  const total = data?.total || 0
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE))

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Test Runs</h1>
          <p>Every execution of the suite, newest first.</p>
        </div>
        <div className="actions">
          <button className="btn" onClick={refresh} disabled={refreshing}>
            <RefreshCw size={15} className={refreshing ? 'spin' : undefined} /> Refresh
          </button>
          <button className="btn primary" onClick={() => openRunDialog()} disabled={!!activeRun || !health}>
            <Play size={15} /> Run tests
          </button>
        </div>
      </div>

      {data && data.database_enabled === false && (
        <Alert tone="info">Run history needs a database, and none is configured.</Alert>
      )}
      {runs.error && <Alert tone="danger">Could not load runs: {runs.error.message}</Alert>}

      <Card flush>
        <div className="toolbar">
          <Segmented label="Filter by status" options={FILTERS} value={status} onChange={setFilter} />
          <div className="grow" />
          <span style={{ color: 'var(--text-3)', fontSize: 13 }}>
            {data ? `${total} run${total === 1 ? '' : 's'}` : ''}
          </span>
        </div>

        {runs.loading && !data ? <SkeletonRows rows={6} />
          : !data?.runs?.length ? (
            <EmptyState icon={History} title={status ? 'No runs with this status' : 'No runs yet'}>
              {status ? 'Try another filter.' : 'Start a run to see it here.'}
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
                    <th style={{ width: 180 }}>Results</th>
                    <th className="num">Passed</th>
                    <th className="num">Failed</th>
                    <th className="num">Skipped</th>
                    <th className="num">Duration</th>
                  </tr>
                </thead>
                <tbody>
                  {data.runs.map(r => (
                    <tr key={r.id} className="clickable" onClick={() => navigate(`/runs/${r.id}`)}>
                      <td><Link to={`/runs/${r.id}`} onClick={e => e.stopPropagation()}><strong>#{r.id}</strong></Link></td>
                      <td><StatusBadge status={r.status} /></td>
                      <td>
                        <div>{r.scope_label || 'Full suite'}</div>
                        <div className="muted" style={{ fontSize: 12 }}>{r.trigger || '—'}{r.environment ? ` · ${r.environment.toUpperCase()}` : ''}</div>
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

        {total > PAGE_SIZE && (
          <div className="pagination">
            <span>Page {page} of {pages}</span>
            <div style={{ display: 'flex', gap: 8 }}>
              <button className="btn sm" disabled={page <= 1} onClick={() => goPage(page - 1)}>
                <ChevronLeft size={14} /> Previous
              </button>
              <button className="btn sm" disabled={page >= pages} onClick={() => goPage(page + 1)}>
                Next <ChevronRight size={14} />
              </button>
            </div>
          </div>
        )}
      </Card>
    </>
  )
}
