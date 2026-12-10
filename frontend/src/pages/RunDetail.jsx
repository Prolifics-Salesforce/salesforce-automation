import { Fragment, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import {
  ChevronDown, ChevronLeft, ChevronRight, Copy, Download, FileCode, ListChecks,
  RotateCcw, Search, SearchX, Terminal,
} from 'lucide-react'
import { useApi, usePortal } from '../context/PortalContext'
import { api } from '../lib/api'
import {
  downloadFile, formatDateTime, formatDuration, formatSeconds, plural, toCsv,
} from '../lib/format'
import StatusBadge from '../components/StatusBadge'
import { Alert, Card, EmptyState, ResultBar, Segmented, SkeletonRows } from '../components/ui'

const OUTCOME_FILTERS = ['all', 'failed', 'error', 'skipped', 'passed']

export default function RunDetail() {
  const { id } = useParams()
  const navigate = useNavigate()
  const { openRunDialog, activeRun, notify } = usePortal()
  const run = useApi(() => api.run(id), [id])
  const catalog = useApi(() => api.tests(), [])
  const moduleName = key => catalog.data?.modules?.find(m => m.key === key)?.label || key
  const [tab, setTab] = useState('tests')
  const [filter, setFilter] = useState('all')
  const [query, setQuery] = useState('')
  const [expanded, setExpanded] = useState(() => new Set())

  const r = run.data
  const tests = useMemo(() => r?.tests || [], [r])

  // Poll while the run is still in progress.
  const stillRunning = r?.status === 'running'
  const { reload } = run
  useEffect(() => {
    if (!stillRunning) return
    const t = setInterval(() => reload(true), 5000)
    return () => clearInterval(t)
  }, [stillRunning, reload])

  const counts = useMemo(() => {
    const c = { all: tests.length, passed: 0, failed: 0, error: 0, skipped: 0 }
    tests.forEach(t => { c[t.outcome] = (c[t.outcome] || 0) + 1 })
    return c
  }, [tests])

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase()
    return tests.filter(t =>
      (filter === 'all' || t.outcome === filter)
      && (!q || t.nodeid.toLowerCase().includes(q) || (t.message || '').toLowerCase().includes(q)))
  }, [tests, filter, query])

  const failedIds = tests.filter(t => t.outcome === 'failed' || t.outcome === 'error').map(t => t.nodeid)

  function toggle(nodeid) {
    setExpanded(prev => {
      const next = new Set(prev)
      if (next.has(nodeid)) next.delete(nodeid); else next.add(nodeid)
      return next
    })
  }

  function rerun() {
    const sel = r.selection || {}
    if (sel.nodeids?.length) {
      openRunDialog({ mode: 'tests', nodeids: sel.nodeids, marker: sel.marker || '', label: r.scope_label })
    } else if (sel.modules?.length) {
      openRunDialog({ mode: 'modules', modules: sel.modules, marker: sel.marker || '' })
    } else {
      openRunDialog({ mode: 'all', marker: sel.marker || '' })
    }
  }

  function exportJson() {
    downloadFile(`run-${r.id}.json`, JSON.stringify(r, null, 2), 'application/json')
  }

  function exportCsv() {
    const csv = toCsv(tests, [
      { label: 'Test', value: t => t.nodeid },
      { label: 'Module', value: t => t.module },
      { label: 'Outcome', value: t => t.outcome },
      { label: 'Duration (s)', value: t => t.duration_s?.toFixed(3) },
      { label: 'Message', value: t => t.message },
    ])
    downloadFile(`run-${r.id}.csv`, csv, 'text/csv')
  }

  async function copyOutput() {
    try {
      await navigator.clipboard.writeText(`${r.output || ''}\n${r.errors || ''}`)
      notify({ tone: 'success', title: 'Console output copied' })
    } catch {
      notify({ tone: 'error', title: 'Could not copy to clipboard' })
    }
  }

  if (run.loading && !r) return <Card><SkeletonRows rows={8} /></Card>

  if (run.error) {
    return (
      <Card>
        <EmptyState
          icon={SearchX}
          title={run.error.status === 404 ? `Run #${id} not found` : 'Could not load run'}
          action={<Link className="btn" to="/runs">Back to runs</Link>}
        >
          {run.error.status === 404 ? 'It may have been removed.' : run.error.message}
        </EmptyState>
      </Card>
    )
  }

  const isRunning = r.status === 'running'

  return (
    <>
      <nav className="breadcrumbs" aria-label="Breadcrumb">
        <Link to="/runs">Test Runs</Link><ChevronRight size={13} /> <span>Run #{r.id}</span>
      </nav>

      <div className="page-head">
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            <h1>Run #{r.id}</h1>
            <StatusBadge status={r.status} size="lg" />
          </div>
          <p>{r.scope_label || 'Full suite'} · started {formatDateTime(r.started_at)}</p>
        </div>
        <div className="actions">
          <button className="btn icon" disabled={!r.previous_id} onClick={() => navigate(`/runs/${r.previous_id}`)} aria-label="Previous run" title="Previous run">
            <ChevronLeft size={16} />
          </button>
          <button className="btn icon" disabled={!r.next_id} onClick={() => navigate(`/runs/${r.next_id}`)} aria-label="Next run" title="Next run">
            <ChevronRight size={16} />
          </button>
          {failedIds.length > 0 && (
            <button
              className="btn"
              disabled={!!activeRun}
              onClick={() => openRunDialog({ mode: 'tests', nodeids: failedIds, label: `Re-run ${plural(failedIds.length, 'failed test')} of #${r.id}` })}
            >
              <RotateCcw size={15} /> Re-run failed
            </button>
          )}
          <button className="btn primary" disabled={!!activeRun || isRunning} onClick={rerun}>
            <RotateCcw size={15} /> Re-run
          </button>
        </div>
      </div>

      {isRunning && <Alert tone="info">This run is still in progress. Refresh in a moment to see results.</Alert>}
      {r.status === 'aborted' && <Alert tone="warning">{r.errors || 'This run did not finish.'}</Alert>}

      <Card className="mb" flush>
        <dl className="meta-list" style={{ margin: 0 }}>
          <div><dt>Total tests</dt><dd style={{ fontSize: 20 }}>{r.total}</dd></div>
          <div><dt>Passed</dt><dd className={r.passed ? 'cell-pass' : ''} style={{ fontSize: 20 }}>{r.passed}</dd></div>
          <div><dt>Failed / errors</dt><dd className={r.failed + r.errors_count ? 'cell-fail' : ''} style={{ fontSize: 20 }}>{r.failed} / {r.errors_count}</dd></div>
          <div><dt>Skipped</dt><dd style={{ fontSize: 20 }}>{r.skipped}</dd></div>
        </dl>
        <div style={{ padding: '0 18px 16px' }}>
          <ResultBar passed={r.passed} failed={r.failed} errors={r.errors_count} skipped={r.skipped} large />
        </div>
        <dl className="meta-list" style={{ margin: 0, borderTop: '1px solid var(--border)' }}>
          <div><dt>Duration</dt><dd>{isRunning ? '…' : formatDuration(r.duration_ms)}</dd></div>
          <div><dt>Finished</dt><dd>{formatDateTime(r.finished_at)}</dd></div>
          <div><dt>Environment</dt><dd style={{ textTransform: 'uppercase' }}>{r.environment || '—'}</dd></div>
          <div><dt>Trigger · exit code</dt><dd>{r.trigger || 'Portal'} · {r.return_code ?? '—'}</dd></div>
        </dl>
      </Card>

      <div style={{ height: 16 }} />

      <Card flush>
        <div className="tabs" role="tablist" aria-label="Run details">
          <button role="tab" aria-selected={tab === 'tests'} onClick={() => setTab('tests')}>
            <ListChecks size={14} style={{ verticalAlign: -2, marginRight: 6 }} />Test results ({tests.length})
          </button>
          <button role="tab" aria-selected={tab === 'console'} onClick={() => setTab('console')}>
            <Terminal size={14} style={{ verticalAlign: -2, marginRight: 6 }} />Console output
          </button>
          <div style={{ flex: 1 }} />
          <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
            <a className="btn sm ghost" href={api.junitUrl(r.id)} download><FileCode size={14} /> JUnit XML</a>
            <button className="btn sm ghost" onClick={exportCsv} disabled={!tests.length}><Download size={14} /> CSV</button>
            <button className="btn sm ghost" onClick={exportJson}><Download size={14} /> JSON</button>
          </div>
        </div>

        {tab === 'tests' && (
          <>
            <div className="toolbar">
              <Segmented
                label="Filter by outcome"
                value={filter}
                onChange={setFilter}
                options={OUTCOME_FILTERS.map(f => ({
                  value: f,
                  label: f === 'all' ? 'All' : f.charAt(0).toUpperCase() + f.slice(1),
                  count: counts[f] || 0,
                }))}
              />
              <div className="grow" />
              <div className="search">
                <Search size={15} aria-hidden="true" />
                <input
                  className="input"
                  placeholder="Search tests or messages"
                  value={query}
                  onChange={e => setQuery(e.target.value)}
                  aria-label="Search tests"
                />
              </div>
            </div>

            {!tests.length ? (
              <EmptyState icon={ListChecks} title={isRunning ? 'Waiting for results' : 'No test results'}>
                {r.status === 'no_tests' ? 'No tests matched this run’s selection.' : 'This run produced no per-test results. Check the console output.'}
              </EmptyState>
            ) : !visible.length ? (
              <EmptyState icon={SearchX} title="No matching tests" />
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th style={{ width: 36 }}><span className="sr-only">Expand</span></th>
                      <th>Test</th>
                      <th>Module</th>
                      <th>Outcome</th>
                      <th className="num">Duration</th>
                    </tr>
                  </thead>
                  <tbody>
                    {visible.map(t => {
                      const open = expanded.has(t.nodeid)
                      const hasDetail = t.message || t.details
                      return (
                        <Fragment key={t.nodeid}>
                          <tr className={hasDetail ? 'clickable' : ''} onClick={() => hasDetail && toggle(t.nodeid)}>
                            <td>
                              {hasDetail && (
                                <button
                                  className="btn ghost sm icon"
                                  aria-expanded={open}
                                  aria-label={open ? 'Hide details' : 'Show details'}
                                  onClick={e => { e.stopPropagation(); toggle(t.nodeid) }}
                                >
                                  {open ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
                                </button>
                              )}
                            </td>
                            <td>
                              <div className="test-name">{t.name}</div>
                              <div className="test-file">{t.file}</div>
                              {!open && t.message && t.outcome !== 'passed' && (
                                <div className="failure-message">{t.message}</div>
                              )}
                            </td>
                            <td className="nowrap">{moduleName(t.module)}</td>
                            <td><StatusBadge status={t.outcome} kind="test" /></td>
                            <td className="num">{formatSeconds(t.duration_s)}</td>
                          </tr>
                          {open && (
                            <tr className="expand-row">
                              <td />
                              <td colSpan={4}>
                                {t.message && <div className="failure-message" style={{ marginBottom: 10 }}>{t.message}</div>}
                                {t.details
                                  ? <pre className="code-block">{t.details}</pre>
                                  : <div style={{ color: 'var(--text-3)', fontSize: 12 }}>No traceback recorded.</div>}
                              </td>
                            </tr>
                          )}
                        </Fragment>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}

        {tab === 'console' && (
          <div className="card-body">
            <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: 10 }}>
              <button className="btn sm" onClick={copyOutput}><Copy size={14} /> Copy</button>
            </div>
            <pre className="code-block">{(r.output || '') + (r.errors ? `\n${r.errors}` : '') || 'No output captured.'}</pre>
          </div>
        )}
      </Card>
    </>
  )
}
