import { Fragment, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import {
  Braces, ChevronLeft, ChevronRight, Copy, Download, FileCode, ListChecks, RotateCcw,
  Search, SearchX, ShieldAlert, Square, Terminal,
} from 'lucide-react'
import { platformOfKind, useData, usePortal } from '../context/PortalContext'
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
import { CoverageBar, CoverageTable, CoverageVerdict } from '../components/Coverage'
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
  const { openRunDialog, activeRun, live, notify, startApexRun, startDeployCheck, abortRun, session } = usePortal()
  const canManage = !!session?.can_manage
  const [stopping, setStopping] = useState(false)
  const run = useData(Q.run(id))
  const runPlatform = platformOfKind(run.data?.kind)
  const sn = runPlatform === 'servicenow'
  const catalog = useData(Q.tests(runPlatform))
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

  // Deploy checks report Apex tests and coverage the same way as Apex runs.
  const isApex = r?.kind === 'apex' || r?.kind === 'deploy'
  const isDeploy = r?.kind === 'deploy'
  const imported = !!r?.selection?.imported
  const known = r?.known_issues || {}

  async function markKnown(t) {
    const note = window.prompt(
      `Why does ${t.name} fail? The note is shown with this test in every run, and its failures no longer send alerts on their own.`,
      known[t.nodeid]?.note || '',
    )
    if (!note || note.trim().length < 3) return
    const link = window.prompt('Link to a ticket (optional, https://…)', known[t.nodeid]?.link || '') || null
    try {
      await api.markKnown({ nodeid: t.nodeid, note: note.trim(), link: link?.trim() || null })
      notify({ tone: 'success', title: 'Marked as a known issue', duration: 3000 })
      reload()
    } catch (e) {
      notify({ tone: 'error', title: 'Could not mark it', text: e.message })
    }
  }

  async function clearKnown(t) {
    try {
      await api.clearKnown(t.nodeid)
      reload()
    } catch (e) {
      notify({ tone: 'error', title: 'Could not clear it', text: e.message })
    }
  }

  // Apex: the classes chosen for the run, by name, to re-run some of them.
  function apexRerun(failedOnly) {
    const sel = r.selection || {}
    const body = { connection_id: sel.connection_id || null }
    if (isDeploy) return startDeployCheck({ ...body, test_level: sel.test_level || 'RunLocalTests' })
    if (!failedOnly) {
      if (sel.run_all) return startApexRun({ ...body, run_all: true })
      if (sel.suite_ids?.length) return startApexRun({ ...body, suite_ids: sel.suite_ids })
      if (sel.run_local_tests) return startApexRun({ ...body, run_local_tests: true })
      return startApexRun({ ...body, tests: (sel.tests || []).map(t => ({ class_id: t.class_id, methods: t.methods || [] })) })
    }
    const ids = Object.fromEntries((sel.tests || []).map(t => [t.class_name, t.class_id]))
    const byClass = {}
    failedTests.forEach(t => {
      if (!ids[t.file]) return
      const whole = t.name === '(class)' || t.name.endsWith('(test setup)')
      const entry = byClass[t.file] || (byClass[t.file] = { class_id: ids[t.file], methods: [] })
      if (whole) entry.whole = true; else entry.methods.push(t.name)
    })
    const tests = Object.values(byClass).map(e => ({ class_id: e.class_id, methods: e.whole ? [] : e.methods }))
    return startApexRun({ ...body, tests })
  }

  async function stop() {
    setStopping(true)
    await abortRun(r.id)
    setStopping(false)
    reload()
  }

  function rerun() {
    if (isApex) return apexRerun(false)
    const sel = r.selection || {}
    const base = { marker: sel.marker || '', connectionId: sel.connection_id, platform: runPlatform }
    if (sel.nodeids?.length) {
      openRunDialog({ ...base, mode: 'tests', nodeids: sel.nodeids, label: r.scope_label })
    } else if (sel.modules?.length) {
      openRunDialog({ ...base, mode: 'modules', modules: sel.modules })
    } else {
      openRunDialog({ ...base, mode: 'all' })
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
  const busy = !!(activeRun || live)
  const productionSkips = tests.filter(t => t.outcome === 'skipped'
    && /Production (org|instance)/.test(t.message || '')).length
  const asleep = sn && tests.some(t => (t.message || '').includes('instance is asleep'))
  const noBrowser = sn && tests.filter(t => t.outcome === 'skipped' && (t.message || '').includes('Browser tests cannot run on this server')).length
  const target = sn ? 'instance' : 'org'
  const cov = r.coverage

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
          <p>
            {sn && <span className="tag kind-tag" style={{ marginRight: 8 }}>ServiceNow</span>}
            {r.scope_label || 'Full suite'}{r.connection_name ? ` · ${target}: ${r.connection_name}` : ''} · started {formatDateTime(r.started_at)}
          </p>
        </div>
        <div className="actions">
          <button className="btn icon" disabled={!prevId} onClick={() => navigate(`/runs/${prevId}`)} aria-label="Previous run" title="Previous run (←)">
            <ChevronLeft size={16} />
          </button>
          <button className="btn icon" disabled={!nextId} onClick={() => navigate(`/runs/${nextId}`)} aria-label="Next run" title="Next run (→)">
            <ChevronRight size={16} />
          </button>
          {isRunning && (
            <button
              className="btn danger"
              onClick={stop}
              disabled={stopping}
              title={isDeploy ? 'Cancel the deploy check in Salesforce'
                : isApex ? 'Stop the Apex classes that have not started; a class already running finishes first'
                : 'Stop the tests now; results so far are kept'}
            >
              <Square size={13} /> {stopping ? 'Stopping…' : 'Abort'}
            </button>
          )}
          {imported && r.selection?.ci_url && (
            <a className="btn" href={r.selection.ci_url} target="_blank" rel="noreferrer">Open CI run</a>
          )}
          {failedIds.length > 0 && !isRunning && !isDeploy && !imported && (
            <button
              className="btn"
              disabled={busy}
              onClick={() => (isApex
                ? apexRerun(true)
                : openRunDialog({ mode: 'tests', nodeids: failedIds, label: `Re-run ${plural(failedIds.length, 'failed test')} of #${r.id}`, connectionId: r.selection?.connection_id, platform: runPlatform }))}
            >
              <RotateCcw size={14} /> Re-run failed
            </button>
          )}
          {!imported && (
            <button className="btn primary" disabled={busy || isRunning} onClick={rerun}>
              <RotateCcw size={14} /> Re-run
            </button>
          )}
        </div>
      </div>

      {isRunning && (
        <section className="deck compact" aria-label="Live progress">
          <div className="deck-top"><div className="deck-side"><LivePanel run={r} /></div></div>
        </section>
      )}
      {r.status === 'aborted' && <Alert tone="warning">{r.errors || 'This run did not finish.'}</Alert>}
      {(r.notes || []).length > 0 && (
        <div className="notes">
          {r.notes.map((n, i) => <Alert key={i} tone={n.level === 'warning' ? 'warning' : 'info'}>{n.text}</Alert>)}
        </div>
      )}
      {r.status === 'error' && r.errors && <Alert tone="danger">{r.errors}</Alert>}
      {asleep && (
        <Alert tone="danger" icon={ShieldAlert}>
          <strong>The ServiceNow instance is asleep.</strong> Developer instances hibernate when nobody uses them.
          Sign in at developer.servicenow.com, choose “Wake up instance”, wait until it opens in a browser, then run again.
        </Alert>
      )}
      {productionSkips > 0 && (
        <Alert tone="warning" icon={ShieldAlert}>
          <strong>{plural(productionSkips, 'test')} skipped because {r.connection_name || `the ${target}`} is a production {target}.</strong>{' '}
          Tests that create or change records only run there when “Allow tests that create records” is on for the {target}
          in <Link className="link" to="/settings">Settings</Link>.
        </Alert>
      )}
      {noBrowser > 0 && (
        <Alert tone="info">
          {plural(noBrowser, 'screen test')} skipped: the website has no browser. GitHub Actions runs the ServiceNow
          screen tests and sends their results here as separate runs (“Screen tests (CI)” on the Runs page).
        </Alert>
      )}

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
          <div><dt>{sn ? 'Instance' : 'Org'} · environment</dt><dd>{r.connection_name || 'Default'} · <span style={{ textTransform: 'uppercase' }}>{r.environment || '—'}</span></dd></div>
          <div>
            <dt>{isDeploy ? 'Started by · deployment' : isApex ? 'Started by · Salesforce job' : 'Started by · exit code'}</dt>
            <dd>
              {r.started_by || r.trigger || 'Portal'}{r.trigger && r.trigger !== 'Portal' && r.trigger !== r.started_by ? ` (${r.trigger})` : ''}
              {' · '}<span className="mono">{isApex ? (r.external_id || '—') : (r.return_code ?? '—')}</span>
            </dd>
          </div>
        </dl>
      </Card>

      {isApex && !isRunning && (
        <Card
          className="mb"
          flush
          title="Code coverage"
          sub={cov?.total
            ? `Lines of Apex run by this run’s test classes · org-wide coverage now ${cov.org_wide ?? '—'}%`
            : 'Coverage for the classes and triggers these tests ran'}
          actions={cov?.percent != null ? <CoverageVerdict percent={cov.percent} threshold={cov.threshold} /> : null}
        >
          {!r.coverage_classes?.length ? (
            <EmptyState icon={Braces} title="No coverage recorded">
              {r.status === 'aborted' ? 'The run was stopped before Salesforce recorded coverage.' : 'These tests did not run any of the org’s own Apex classes or triggers.'}
            </EmptyState>
          ) : (
            <>
              <div className="cov-summary">
                <div>
                  <div className="k">Covered by this run</div>
                  <div className="v">{cov.percent}%<small> · {cov.covered} of {cov.total} lines</small></div>
                </div>
                <CoverageBar percent={cov.percent} threshold={cov.threshold} label="Coverage of this run" large />
                <div className="muted" style={{ fontSize: 12.5 }}>
                  {cov.below_threshold
                    ? `${plural(cov.below_threshold, 'class or trigger', 'classes or triggers')} below ${cov.threshold}%. Open a row to see its uncovered lines.`
                    : `Every class and trigger these tests reached is at ${cov.threshold}% or more.`}
                </div>
              </div>
              <CoverageTable classes={r.coverage_classes} threshold={cov.threshold} />
            </>
          )}
        </Card>
      )}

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
                      <th style={{ minWidth: 220 }}>Test</th>
                      <th>{isApex ? 'Apex class' : 'Module'}</th>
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
                              <div className="test-name">
                                {t.name}
                                {known[t.nodeid] && t.outcome !== 'passed' && (
                                  <span className="tag flaky" style={{ marginLeft: 6 }} title={known[t.nodeid].note}>Known issue</span>
                                )}
                              </div>
                              {!isApex && <div className="test-file">{t.file}</div>}
                              {!open && t.message && t.outcome !== 'passed' && <div className="failure-message">{t.message}</div>}
                            </td>
                            <td className="nowrap">{isApex ? t.file : moduleName(t.module)}</td>
                            <td><StatusBadge status={t.outcome} kind="test" /></td>
                            <td className="num">{formatSeconds(t.duration_s)}</td>
                          </tr>
                          {open && (
                            <tr className="expand-row">
                              <td />
                              <td colSpan={4}>
                                <div className="expand-inner">
                                  {known[t.nodeid] && (
                                    <Alert tone="info">
                                      <b>Known issue:</b> {known[t.nodeid].note}
                                      {known[t.nodeid].link && <> · <a className="link" href={known[t.nodeid].link} target="_blank" rel="noreferrer">ticket</a></>}
                                      {known[t.nodeid].created_by && <span className="muted"> (marked by {known[t.nodeid].created_by})</span>}
                                    </Alert>
                                  )}
                                  {t.message && <div className="failure-message" style={{ marginBottom: 10 }}>{t.message}</div>}
                                  {canManage && t.outcome !== 'passed' && t.outcome !== 'skipped' && (
                                    <div style={{ display: 'flex', gap: 8, marginBottom: 10 }}>
                                      <button className="btn sm" onClick={() => markKnown(t)}>{known[t.nodeid] ? 'Edit known-issue note' : 'Mark as known issue'}</button>
                                      {known[t.nodeid] && <button className="btn sm ghost" onClick={() => clearKnown(t)}>Clear</button>}
                                    </div>
                                  )}
                                  {t.details
                                    ? <pre className="code-block">{t.details}</pre>
                                    : <div className="muted" style={{ fontSize: 12 }}>{isApex ? 'No stack trace recorded.' : 'No traceback recorded.'}</div>}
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
