import { useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { FlaskConical, Play, RefreshCw, Search, SearchX, TriangleAlert } from 'lucide-react'
import { useApi, usePortal } from '../context/PortalContext'
import { api } from '../lib/api'
import { formatPct, formatSeconds, plural } from '../lib/format'
import StatusBadge from '../components/StatusBadge'
import { Alert, Card, EmptyState, HistoryDots, Segmented, SkeletonRows } from '../components/ui'

const STATUS_FILTERS = [
  { value: '', label: 'All' },
  { value: 'failing', label: 'Failing' },
  { value: 'passed', label: 'Passing' },
  { value: 'flaky', label: 'Flaky' },
  { value: 'never', label: 'Not run' },
]

function matchesStatus(t, status) {
  switch (status) {
    case 'failing': return t.last_outcome === 'failed' || t.last_outcome === 'error'
    case 'passed': return t.last_outcome === 'passed'
    case 'flaky': return t.flaky
    case 'never': return !t.last_outcome
    default: return true
  }
}

export default function Tests() {
  const { openRunDialog, activeRun, health } = usePortal()
  const [params, setParams] = useSearchParams()
  const [refreshKey, setRefreshKey] = useState(0)
  const catalog = useApi(() => api.tests({ refresh: refreshKey > 0 }), [refreshKey])
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState(() => new Set())

  const status = params.get('status') || ''
  const moduleFilter = params.get('module') || ''
  const marker = params.get('marker') || ''

  const data = catalog.data
  const tests = useMemo(() => data?.tests || [], [data])
  const modules = useMemo(() => data?.modules || [], [data])

  function setParam(key, value) {
    const p = new URLSearchParams(params)
    if (value) p.set(key, value); else p.delete(key)
    setParams(p)
  }

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase()
    return tests.filter(t =>
      matchesStatus(t, status)
      && (!moduleFilter || t.module === moduleFilter)
      && (!marker || t.markers.includes(marker))
      && (!q || t.nodeid.toLowerCase().includes(q) || (t.doc || '').toLowerCase().includes(q)))
  }, [tests, status, moduleFilter, marker, query])

  const counts = useMemo(() => {
    const c = {}
    STATUS_FILTERS.forEach(f => { c[f.value] = tests.filter(t => matchesStatus(t, f.value)).length })
    return c
  }, [tests])

  const allVisibleSelected = visible.length > 0 && visible.every(t => selected.has(t.nodeid))

  function toggle(nodeid) {
    setSelected(prev => {
      const next = new Set(prev)
      if (next.has(nodeid)) next.delete(nodeid); else next.add(nodeid)
      return next
    })
  }

  function toggleAll() {
    setSelected(prev => {
      const next = new Set(prev)
      if (allVisibleSelected) visible.forEach(t => next.delete(t.nodeid))
      else visible.forEach(t => next.add(t.nodeid))
      return next
    })
  }

  function runSelected() {
    const ids = tests.filter(t => selected.has(t.nodeid)).map(t => t.nodeid)
    openRunDialog({ mode: 'tests', nodeids: ids, label: plural(ids.length, 'selected test') })
  }

  // Group visible tests by module, in module order.
  const groups = modules
    .map(m => ({ ...m, tests: visible.filter(t => t.module === m.key) }))
    .filter(g => g.tests.length)

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Test Cases</h1>
          <p>The test catalog discovered from the repository, with each test’s recent history.</p>
        </div>
        <div className="actions">
          <button className="btn" onClick={() => setRefreshKey(k => k + 1)} disabled={catalog.loading}>
            <RefreshCw size={15} className={catalog.loading && data ? 'spin' : undefined} /> Rescan
          </button>
          <button
            className="btn primary"
            onClick={runSelected}
            disabled={!selected.size || !!activeRun || !health}
          >
            <Play size={15} /> Run selected{selected.size ? ` (${selected.size})` : ''}
          </button>
        </div>
      </div>

      {data?.collection_error && (
        <Alert tone="danger" icon={TriangleAlert}>
          <strong>Some test files could not be loaded.</strong>
          <pre className="code-block" style={{ marginTop: 8, maxHeight: 200 }}>{data.collection_error}</pre>
        </Alert>
      )}
      {catalog.error && <Alert tone="danger">Could not load tests: {catalog.error.message}</Alert>}

      <Card flush>
        <div className="toolbar">
          <Segmented
            label="Filter by latest result"
            value={status}
            onChange={v => setParam('status', v)}
            options={STATUS_FILTERS.map(f => ({ ...f, count: data ? counts[f.value] : undefined }))}
          />
          <select className="select" value={moduleFilter} onChange={e => setParam('module', e.target.value)} aria-label="Filter by module">
            <option value="">All modules</option>
            {modules.map(m => <option key={m.key} value={m.key}>{m.label} ({m.test_count})</option>)}
          </select>
          <select className="select" value={marker} onChange={e => setParam('marker', e.target.value)} aria-label="Filter by tag">
            <option value="">All tags</option>
            {(data?.markers || []).map(m => <option key={m.name} value={m.name}>@{m.name}</option>)}
          </select>
          <div className="grow" />
          <div className="search">
            <Search size={15} aria-hidden="true" />
            <input className="input" placeholder="Search tests" value={query} onChange={e => setQuery(e.target.value)} aria-label="Search tests" />
          </div>
        </div>

        {catalog.loading && !data ? <SkeletonRows rows={6} />
          : !tests.length ? (
            <EmptyState icon={FlaskConical} title="No tests found">
              Add test files named <code>test_*.py</code> under <code>tests/</code>, then rescan.
            </EmptyState>
          ) : !visible.length ? (
            <EmptyState icon={SearchX} title="No tests match these filters" />
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th className="check">
                      <input type="checkbox" checked={allVisibleSelected} onChange={toggleAll} aria-label="Select all visible tests" />
                    </th>
                    <th>Test</th>
                    <th>Tags</th>
                    <th>Last result</th>
                    <th>History</th>
                    <th className="num">Pass rate</th>
                    <th className="num">Avg time</th>
                    <th><span className="sr-only">Actions</span></th>
                  </tr>
                </thead>
                {groups.map(g => (
                  <tbody key={g.key}>
                    <tr>
                      <td colSpan={8} style={{ background: 'var(--surface-2)', fontWeight: 700, fontSize: 12, color: 'var(--text-2)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                        {g.label} · {plural(g.tests.length, 'test')}
                      </td>
                    </tr>
                    {g.tests.map(t => (
                      <tr key={t.nodeid} className={selected.has(t.nodeid) ? 'selected' : ''}>
                        <td className="check">
                          <input type="checkbox" checked={selected.has(t.nodeid)} onChange={() => toggle(t.nodeid)} aria-label={`Select ${t.name}`} />
                        </td>
                        <td>
                          <div className="test-name">{t.name}</div>
                          {t.doc && <div style={{ fontSize: 12, color: 'var(--text-2)', marginTop: 2 }}>{t.doc}</div>}
                          <div className="test-file">{t.file}{t.line ? `:${t.line}` : ''}</div>
                        </td>
                        <td>
                          <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
                            {t.markers.length ? t.markers.map(m => <span key={m} className="tag">@{m}</span>) : <span className="muted">—</span>}
                            {t.flaky && <span className="tag flaky">Flaky</span>}
                          </div>
                        </td>
                        <td>
                          {t.last_outcome
                            ? <Link to={`/runs/${t.last_run_id}`} title={`Open run #${t.last_run_id}`}><StatusBadge status={t.last_outcome} kind="test" /></Link>
                            : <span className="badge">Not run</span>}
                        </td>
                        <td><HistoryDots history={t.history} /></td>
                        <td className="num">{formatPct(t.pass_rate)}</td>
                        <td className="num">{formatSeconds(t.avg_duration_s)}</td>
                        <td className="num">
                          <button
                            className="btn sm"
                            disabled={!!activeRun || !health}
                            onClick={() => openRunDialog({ mode: 'tests', nodeids: [t.nodeid], label: t.name })}
                            aria-label={`Run ${t.name}`}
                          >
                            <Play size={13} /> Run
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                ))}
              </table>
            </div>
          )}
      </Card>

      {data && (
        <div style={{ height: 16 }} />
      )}

      {data && (
        <Card title="Modules" sub="Functional areas found under tests/ — folders without tests are listed so coverage gaps are visible" flush>
          {modules.map(m => (
            <div className="module-row" key={m.key}>
              <div>
                <div className="name">{m.label}</div>
                <div className="sub">{m.test_count ? plural(m.test_count, 'test') : 'No tests yet — coverage gap'}</div>
              </div>
              <button className="btn sm ghost" onClick={() => setParam('module', m.key)} disabled={!m.test_count}>View</button>
              <button
                className="btn sm"
                disabled={!m.test_count || !!activeRun || !health}
                onClick={() => openRunDialog({ mode: 'modules', modules: [m.key] })}
              >
                <Play size={13} /> Run
              </button>
            </div>
          ))}
        </Card>
      )}
    </>
  )
}
