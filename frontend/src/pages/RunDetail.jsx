import { Fragment, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import {
  ChevronLeft, ChevronRight, Copy, Download, FileCode, ListChecks, RotateCcw,
  Search, SearchX, Terminal,
} from 'lucide-react'
import { useData, usePortal } from '../context/PortalContext'
import { api } from '../lib/api'
import { Q } from '../lib/query'
import { isTyping } from '../lib/hooks'
import { prefetchRoute } from '../lib/routes'
import {
  downloadFile, formatDateTime, formatDuration, formatSeconds, plural, toCsv,
} from '../lib/format'
import { groupFailures } from '../lib/failures'
import StatusBadge from '../components/StatusBadge'
import { LivePanel } from '../components/LiveRun'
import { Alert, Card, CountUp, EmptyState, ResultBar, Segmented, SkeletonRows, Tabs } from '../components/ui'

const OUTCOME_FILTERS = ['all', 'failed', 'error', 'skipped', 'passed']

const short = id => id.split('::').slice(-1)[0]

function ChangeColumn({ label, items, tone, onPick }) {
  return (
    <div className={`change ${items.length ? tone : ''}`}>
      <div className="k">{label}</div>
      <div className="v">{items.length}</div>
      {items.length ? (
        <ul>
          {items.slice(0, 6).map(id => (
            <li key={id}><button className="link" style={{ background: 'none', border: 0, padding: 0, cursor: 'pointer', font: 'inherit', textAlign: 'left' }} onClick={() => onPick(id)}>{short(id)}</button></li>
          ))}
          {items.length > 6 && <li className="muted">+{items.length - 6} more</li>}
        </ul>
      ) : <div className="none">None</div>}
    </div>
  )
}

export default function RunDetail() {
  const { id } = useParams()
  const navigate = useNavigate()
  const { openRunDialog, activeRun, notify } = usePortal()
  const run = useData(Q.run(id))
  const catalog = useData(Q.tests())
  const moduleName = key => catalog.data?.modules?.find(m => m.key === key)?.label || key
  const [tab, setTab] = useState('tests')
  const [filter, setFilter] = useState('all')
  const [query, setQuery] = useState('')
  const [expanded, setExpanded] = useState(() => new Set())

  const r = run.data
  const tests = useMemo(() => r?.tests || [], [r])
  const { reload } = run

  // Poll while the run is still in progress.
  const stillRunning = r?.status === 'running'
  useEffect(() => {
    if (!stillRunning) return undefined
    const t = setInterval(() => reload(), 1500)
    return () => clearInterval(t)
  }, [stillRunning, reload])

  // Prefetch neighbours; ← and → move between runs.
  const prevId = r?.previous_id
  const nextId = r?.next_id
  useEffect(() => {
    if (prevId) prefetchRoute(`/runs/${prevId}`)
    if (nextId) prefetchRoute(`/runs/${nextId}`)
    const onKey = e => {
      if (isTyping(e) || e.metaKey || e.ctrlKey || e.altKey || document.querySelector('.overlay')) return
      if (e.key === 'ArrowLeft' && prevId) navigate(`/runs/${prevId}`)
      if (e.key === 'ArrowRight' && nextId) navigate(`/runs/${nextId}`)
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [prevId, nextId, navigate])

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

  const failedTests = useMemo(() => tests.filter(t => t.outcome === 'failed' || t.outcome === 'error'), [tests])
  const failedIds = failedTests.map(t => t.nodeid)
  const groups = useMemo(() => groupFailures(failedTests, t => t.message), [failedTests])

  // Jump to one test in the results table and open its details.
  function focusTest(nodeid) {
    setTab('tests')
    setFilter('all')
    setQuery(short(nodeid))
    setExpanded(new Set([nodeid]))
    requestAnimationFrame(() => document.getElementById('results')?.scrollIntoView({ behavior: 'smooth', block: 'start' }))
  }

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
      openRunDialog({ mode: 'tests', nodeids: sel.nodeids, marker: sel.marker || '', label: r.scope_label, connectionId: sel.connection_id })
    } else if (sel.modules?.length) {
      openRunDialog({ mode: 'modules', modules: sel.modules, marker: sel.marker || '', connectionId: sel.connection_id })
    } else {
      openRunDialog({ mode: 'all', marker: sel.marker || '', connectionId: sel.connection_id })
    }
  }

  function exportJson() {
    downloadFile(`run-${r.id}.json`, JSON.stringify(r, null, 2), 'application/json')
  }

  function exportCsv() {
    const csv = toCsv(tests, [
      { label: 'Test', value: t => t.nodeid },
      { label: 'Module', value: t => moduleName(t.module) },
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

  if (run.loading) return <Card><SkeletonRows rows={8} /></Card>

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
  const failures = r.failed + r.errors_count

  return (
    <>
      <nav className="breadcrumbs" aria-label="Breadcrumb">
        <Link to="/runs">Test runs</Link><ChevronRight size={13} aria-hidden="true" /><span aria-current="page">Run #{r.id}</span>
      </nav>

      <div className="page-head">
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 14, flexWrap: 'wrap' }}>
            <h1>Run #{r.id}</h1>
            <StatusBadge status={r.status} size="lg" />
          </div>
          <p>{r.scope_label || 'Full suite'}{r.connection_name ? ` · org: ${r.connection_name}` : ''} · started {formatDateTime(r.started_at)}</p>
        </div>
        <div className="actions">
          <button className="btn icon" disabled={!prevId} onClick={() => navigate(`/runs/${prevId}`)} aria-label="Previous run" title="Previous run (←)">
            <ChevronLeft size={16} />
          </button>
          <button className="btn icon" disabled={!nextId} onClick={() => navigate(`/runs/${nextId}`)} aria-label="Next run" title="Next run (→)">
            <ChevronRight size={16} />
          </button>
          {failedIds.length > 0 && (
            <button
              className="btn"
              disabled={!!activeRun}
              onClick={() => openRunDialog({ mode: 'tests', nodeids: failedIds, label: `Re-run ${plural(failedIds.length, 'failed test')} of #${r.id}`, connectionId: r.selection?.connection_id })}
            >
              <RotateCcw size={14} /> Re-run failed
            </button>
          )}
          <button className="btn primary" disabled={!!activeRun || isRunning} onClick={rerun}>
            <RotateCcw size={14} /> Re-run
          </button>
        </div>
      </div>

      {isRunning && (
        <section className="deck compact" aria-label="Live progress">
          <div className="deck-top"><div className="deck-side"><LivePanel run={r} /></div></div>
        </section>
      )}
      {r.status === 'aborted' && <Alert tone="warning">{r.errors || 'This run did not finish.'}</Alert>}

      <Card className="mb" flush>
        <dl className="meta-list">
          <div><dt>Total tests</dt><dd className="big"><CountUp value={r.total} /></dd></div>
          <div><dt>Passed</dt><dd className={`big ${r.passed ? 'cell-pass' : ''}`}><CountUp value={r.passed} /></dd></div>
          <div><dt>Failed / errors</dt><dd className={`big ${failures ? 'cell-fail' : ''}`}>{r.failed} / {r.errors_count}</dd></div>
          <div><dt>Skipped</dt><dd className="big"><CountUp value={r.skipped} /></dd></div>
        </dl>
        <div style={{ padding: '0 20px 18px' }}>
          <ResultBar passed={r.passed} failed={r.failed} errors={r.errors_count} skipped={r.skipped} large />
        </div>
        <dl className="meta-list" style={{ borderTop: '1px solid var(--line)' }}>
          <div><dt>Duration</dt><dd>{isRunning ? '…' : formatDuration(r.duration_ms)}</dd></div>
          <div><dt>Finished</dt><dd>{formatDateTime(r.finished_at)}</dd></div>
          <div><dt>Org · environment</dt><dd>{r.connection_name || 'Default'} · <span style={{ textTransform: 'uppercase' }}>{r.environment || '—'}</span></dd></div>
          <div><dt>Trigger · exit code</dt><dd>{r.trigger || 'Portal'} · <span className="mono">{r.return_code ?? '—'}</span></dd></div>
        </dl>
      </Card>

      {r.changes && (
        <Card
          className="mb"
          title={`What changed since run #${r.changes.base_id}`}
          sub={`Compared on ${plural(r.changes.shared ?? 0, 'shared test')}${r.changes.new_tests?.length ? ` · ${r.changes.new_tests.length} not in run #${r.changes.base_id}` : ''}`}
          actions={<Link className="link" to={`/runs/${r.changes.base_id}`} onMouseEnter={() => prefetchRoute(`/runs/${r.changes.base_id}`)}>Open #{r.changes.base_id}</Link>}
          flush
        >
          <div className="changes">
            <ChangeColumn label="New failures" items={r.changes.new_failures} tone="bad" onPick={focusTest} />
            <ChangeColumn label="Fixed" items={r.changes.fixed} tone="good" onPick={focusTest} />
            <ChangeColumn label="Still failing" items={r.changes.still_failing} tone="bad" onPick={focusTest} />
          </div>
        </Card>
      )}

      {groups.length > 0 && (
        <Card className="mb" title="Failure groups" sub={`${plural(failedTests.length, 'failing test')} · ${plural(groups.length, 'distinct cause')}`} flush>
          <div>
            {groups.map(g => (
              <div className="cluster" key={g.key}>
                <div className="cluster-count">{g.items.length}<small>{g.items.length === 1 ? 'test' : 'tests'}</small></div>
                <div style={{ minWidth: 0 }}>
                  <div className="failure-message">{g.message}</div>
                  <div className="cluster-tests">
                    {g.items.map(t => (
                      <button key={t.nodeid} className="tag" style={{ cursor: 'pointer' }} onClick={() => focusTest(t.nodeid)}>{t.name}</button>
                    ))}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}

      <Card flush>
        <div id="results" style={{ scrollMarginTop: 80 }} />
        <Tabs
          label="Run details"
          value={tab}
          onChange={setTab}
          items={[
            { value: 'tests', label: `Test results (${tests.length})`, icon: ListChecks },
            { value: 'console', label: 'Console output', icon: Terminal },
          ]}
        >
          <div style={{ flex: 1 }} />
          <div style={{ display: 'flex', gap: 4, alignItems: 'center' }}>
            <a className="btn sm ghost" href={api.junitUrl(r.id)} download><FileCode size={14} /> JUnit</a>
            <button className="btn sm ghost" onClick={exportCsv} disabled={!tests.length}><Download size={14} /> CSV</button>
            <button className="btn sm ghost" onClick={exportJson}><Download size={14} /> JSON</button>
          </div>
        </Tabs>

        {tab === 'tests' && (
          <div key="tests" style={{ animation: 'fade 200ms ease both' }}>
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
                <input className="input" placeholder="Search tests or messages" value={query} onChange={e => setQuery(e.target.value)} aria-label="Search tests" />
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
                      <th style={{ width: 44 }}><span className="sr-only">Expand</span></th>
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
                                  <ChevronRight size={15} className={`chev ${open ? 'open' : ''}`} />
                                </button>
                              )}
                            </td>
                            <td>
                              <div className="test-name">{t.name}</div>
                              <div className="test-file">{t.file}</div>
                              {!open && t.message && t.outcome !== 'passed' && <div className="failure-message">{t.message}</div>}
                            </td>
                            <td className="nowrap">{moduleName(t.module)}</td>
                            <td><StatusBadge status={t.outcome} kind="test" /></td>
                            <td className="num">{formatSeconds(t.duration_s)}</td>
                          </tr>
                          {open && (
                            <tr className="expand-row">
                              <td />
                              <td colSpan={4}>
                                <div className="expand-inner">
                                  {t.message && <div className="failure-message" style={{ marginBottom: 10 }}>{t.message}</div>}
                                  {t.details
                                    ? <pre className="code-block">{t.details}</pre>
                                    : <div className="muted" style={{ fontSize: 12 }}>No traceback recorded.</div>}
                                </div>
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
          </div>
        )}

        {tab === 'console' && (
          <div className="card-body" key="console" style={{ animation: 'fade 200ms ease both' }}>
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
