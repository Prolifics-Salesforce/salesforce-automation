import { Fragment, useMemo, useState } from 'react'
import { Link } from 'react-router'
import {
  Braces, ChevronRight, Info, PackageCheck, Play, PlayCircle, RefreshCw, Search, SearchX, ShieldAlert,
  TriangleAlert, Workflow,
} from 'lucide-react'
import { useData, usePortal } from '../context/PortalContext'
import { api } from '../lib/api'
import { Q } from '../lib/query'
import { prefetchRoute } from '../lib/routes'
import { formatPct, formatSeconds, plural } from '../lib/format'
import StatusBadge from '../components/StatusBadge'
import { CoverageBar, CoverageTable, THRESHOLD } from '../components/Coverage'
import { Alert, Card, EmptyState, HistoryDots, Segmented, SkeletonRows } from '../components/ui'

const COVERAGE_FILTERS = [
  { value: '', label: 'All' },
  { value: 'low', label: `Below ${THRESHOLD}%` },
  { value: 'ok', label: 'Meets it' },
]

function OrgPicker({ value, onChange, connections }) {
  if (!connections?.length) return null
  return (
    <select className="select" value={value} onChange={e => onChange(e.target.value)} aria-label="Salesforce org">
      {connections.map(c => (
        <option key={c.id} value={String(c.id)}>{c.name}{c.is_default ? ' (default)' : ''}</option>
      ))}
    </select>
  )
}

export default function Apex() {
  const { activeRun, live, health, startApexRun, startDeployCheck, notify } = usePortal()
  const [suite, setSuite] = useState('')
  const conns = useData(Q.connections())
  const connections = useMemo(() => conns.data?.connections || [], [conns.data])
  const [picked, setPicked] = useState('')
  const orgId = picked || String(connections.find(c => c.is_default)?.id ?? connections[0]?.id ?? '')
  // Wait for the org list, so the first request already names the org.
  const catalog = useData(conns.data ? Q.apex(orgId) : ['apex:pending', () => new Promise(() => {})])
  const [selected, setSelected] = useState(() => new Set())
  const [openClasses, setOpenClasses] = useState(() => new Set())
  const [query, setQuery] = useState('')
  const [covFilter, setCovFilter] = useState('')
  const [refreshing, setRefreshing] = useState(false)
  const [starting, setStarting] = useState(false)

  const data = catalog.data
  const classes = useMemo(() => data?.test_classes || [], [data])
  const busy = !!(activeRun || live)
  const canRun = !busy && !!health && data?.can_run !== false && !starting

  // A different org has different classes.
  function pickOrg(id) {
    setPicked(id)
    setSelected(new Set())
    setOpenClasses(new Set())
  }

  async function refresh() {
    setRefreshing(true)
    await catalog.reload(() => api.apex({ connectionId: orgId, refresh: true }))
    setRefreshing(false)
  }

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return classes
    return classes
      .map(c => c.name.toLowerCase().includes(q) ? c : { ...c, methods: c.methods.filter(m => m.name.toLowerCase().includes(q)) })
      .filter(c => c.methods.length)
  }, [classes, query])

  const code = useMemo(() => (data?.code || []).filter(c =>
    !covFilter || (covFilter === 'low' ? c.percent == null || c.percent < THRESHOLD : c.percent >= THRESHOLD)), [data, covFilter])

  const classState = c => {
    const n = c.methods.filter(m => selected.has(m.nodeid)).length
    return n === 0 ? 'none' : n === c.methods.length ? 'all' : 'some'
  }

  function toggleMethod(nodeid) {
    setSelected(prev => {
      const next = new Set(prev)
      if (next.has(nodeid)) next.delete(nodeid); else next.add(nodeid)
      return next
    })
  }

  function toggleClass(c) {
    const all = classState(c) === 'all'
    setSelected(prev => {
      const next = new Set(prev)
      c.methods.forEach(m => (all ? next.delete(m.nodeid) : next.add(m.nodeid)))
      return next
    })
  }

  function toggleOpen(name) {
    setOpenClasses(prev => {
      const next = new Set(prev)
      if (next.has(name)) next.delete(name); else next.add(name)
      return next
    })
  }

  async function start(body) {
    setStarting(true)
    const run = await startApexRun({ connection_id: orgId || null, ...body })
    setStarting(false)
    if (run) setSelected(new Set())
  }

  function runSelected() {
    const tests = classes
      .map(c => ({ c, methods: c.methods.filter(m => selected.has(m.nodeid)).map(m => m.name) }))
      .filter(x => x.methods.length)
      .map(({ c, methods }) => ({ class_id: c.id, methods: methods.length === c.methods.length ? [] : methods }))
    if (!tests.length) {
      notify({ tone: 'warning', title: 'Choose Apex tests to run first' })
      return
    }
    start({ tests })
  }

  const org = data?.org
  const s = data?.summary
  const suites = data?.suites || []
  const flows = data?.flows
  const settings = data?.settings || {}
  const toCompile = classes.filter(c => c.needs_compile)

  function deployCheck() {
    if (!window.confirm(
      `Check whether ${org?.name || 'this org'}'s Apex would deploy to production?\n\n`
      + 'Salesforce compiles every Apex class and trigger, runs the local tests and applies the production '
      + 'rules (75% coverage, every trigger covered), then rolls everything back. Nothing in the org changes; '
      + 'the check is listed in Setup > Deployment Status.',
    )) return
    startDeployCheck({ connection_id: orgId || null })
  }

  return (
    <>
      <div className="page-head">
        <div>
          <div className="eyebrow">APEX</div>
          <h1>Apex tests</h1>
          <p>The org’s own Apex test classes, run by Salesforce. Results and code coverage are saved with every run.</p>
        </div>
        <div className="actions">
          <OrgPicker value={orgId} onChange={pickOrg} connections={connections} />
          <button className="btn" onClick={refresh} disabled={refreshing || catalog.loading} title="Read the classes from Salesforce again">
            <RefreshCw size={14} className={refreshing ? 'spin' : undefined} /> Refresh
          </button>
          <button className="btn" onClick={runSelected} disabled={!selected.size || !canRun}>
            <Play size={14} /> Run selected{selected.size ? ` (${selected.size})` : ''}
          </button>
          <button className="btn primary" onClick={() => start({ run_local_tests: true })} disabled={!classes.length || !canRun}>
            <PlayCircle size={14} /> Run all local tests
          </button>
        </div>
      </div>

      {data && (
        <div className="toolbar-row mb">
          {suites.length > 0 && (
            <span className="inline-pick">
              <select className="select" value={suite} onChange={e => setSuite(e.target.value)} aria-label="Apex test suite">
                <option value="">Choose a test suite…</option>
                {suites.map(x => <option key={x.id} value={x.id}>{x.name} ({plural(x.class_ids.length, 'class', 'classes')})</option>)}
              </select>
              <button className="btn" disabled={!suite || !canRun} onClick={() => start({ suite_ids: [suite] })}><Play size={14} /> Run suite</button>
            </span>
          )}
          <button
            className="btn"
            disabled={!canRun}
            onClick={() => { if (window.confirm('Run every Apex test in the org, including those of installed packages? This can take much longer.')) start({ run_all: true }) }}
            title="RunAllTestsInOrg: also the tests of installed managed packages"
          >
            <PlayCircle size={14} /> Run every test (incl. packages)
          </button>
          <button className="btn" disabled={!canRun} onClick={deployCheck} title="Check-only deployment with tests; nothing is changed">
            <PackageCheck size={14} /> Would it deploy? (deploy check)
          </button>
        </div>
      )}

      {catalog.error && (
        <Alert tone="danger" icon={TriangleAlert}>
          <strong>Could not read Apex from Salesforce.</strong> {catalog.error.message}
          {' '}<Link className="link" to="/settings">Check the org in Settings</Link>
        </Alert>
      )}
      {data?.can_run === false && (
        <Alert tone="danger" icon={ShieldAlert}>
          <strong>This org’s integration user cannot run Apex tests.</strong> Give it the <b>Author Apex</b> permission
          (for example through a permission set), then refresh.
        </Alert>
      )}
      {busy && (
        <Alert tone="info" icon={Info}>
          {live?.id ? <Link className="link" to={`/runs/${live.id}`}>Run #{live.id}</Link> : 'A run'} is in progress.
          One run at a time: new Apex runs can start when it finishes.
        </Alert>
      )}
      {settings.aggregate_only && (
        <Alert tone="warning" icon={TriangleAlert}>
          <strong>This org stores only combined code coverage</strong> (Setup › Apex Test Execution › Options ›
          “Store Only Aggregated Code Coverage”). A run’s own coverage cannot be told apart, so runs show the org’s
          current coverage instead and say so. Turn the option off for per-run coverage.
        </Alert>
      )}
      {settings.parallel_disabled && (
        <Alert tone="info" icon={Info}>
          “Disable Parallel Apex Testing” is on in this org: Salesforce runs one test class at a time, so runs take longer.
        </Alert>
      )}
      {toCompile.length > 0 && (
        <Alert tone="warning" icon={TriangleAlert}>
          <strong>{plural(toCompile.length, 'test class', 'test classes')} need{toCompile.length === 1 ? 's' : ''} compiling</strong>
          {' '}({toCompile.map(c => c.name).join(', ')}): something they use changed. Their methods were read from the source;
          running them compiles them, or shows the compile error as the result.
        </Alert>
      )}
      {org?.is_production && (
        <Alert tone="info" icon={Info}>
          <strong>{org.name}</strong> is a production org ({org.type}). Running Apex tests is safe there: Salesforce rolls back
          everything a test does.
        </Alert>
      )}

      {catalog.loading ? <Card className="mb"><SkeletonRows rows={4} /></Card> : data && (
        <Card className="mb" flush>
          <dl className="meta-list">
            <div>
              <dt>Org-wide coverage</dt>
              <dd className="big">{formatPct(data.org_wide_coverage)}</dd>
              <CoverageBar percent={data.org_wide_coverage} threshold={data.threshold} label="Org-wide coverage" />
            </div>
            <div><dt>Test classes</dt><dd className="big">{s.test_classes}</dd></div>
            <div><dt>Test methods</dt><dd className="big">{s.test_methods}</dd></div>
            <div>
              <dt>Classes &amp; triggers below {data.threshold}%</dt>
              <dd className={`big ${s.below_threshold ? 'cell-fail' : ''}`}>{s.below_threshold}<small className="muted"> / {s.code_units}</small></dd>
            </div>
          </dl>
          <div className="meta-foot">
            <span>{org?.name} · {org?.type}{org?.is_sandbox ? ' · sandbox' : ''}{org?.is_production ? ' · production' : ''}</span>
            <span>Salesforce needs {data.threshold}% org-wide coverage, and every trigger covered, to deploy Apex to production.</span>
          </div>
        </Card>
      )}

      {data && (
        <Card
          flush
          className="mb"
          title="Test classes"
          sub={`${plural(s.test_classes, 'class', 'classes')} · ${plural(s.test_methods, 'method')} · choose classes or single methods`}
          actions={(
            <div className="search">
              <Search size={15} aria-hidden="true" />
              <input className="input" placeholder="Search classes or methods" value={query} onChange={e => setQuery(e.target.value)} aria-label="Search Apex tests" />
            </div>
          )}
        >
          {!classes.length ? (
            <EmptyState icon={Braces} title="No Apex test classes">
              This org has no test classes of its own (classes from installed packages are not listed).
            </EmptyState>
          ) : !visible.length ? (
            <EmptyState icon={SearchX} title="No classes or methods match" />
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th className="check"><span className="sr-only">Select</span></th>
                    <th>Class / method</th>
                    <th>Last result</th>
                    <th>History</th>
                    <th className="num">Pass rate</th>
                    <th className="num">Avg time</th>
                    <th><span className="sr-only">Actions</span></th>
                  </tr>
                </thead>
                {visible.map(c => {
                  const full = classes.find(x => x.id === c.id) || c
                  const state = classState(full)
                  const open = openClasses.has(c.name) || !!query.trim()
                  const failing = full.methods.filter(m => m.last_outcome === 'failed' || m.last_outcome === 'error').length
                  return (
                    <tbody key={c.id}>
                      <tr className={`class-row ${state !== 'none' ? 'selected' : ''}`}>
                        <td className="check">
                          <input
                            type="checkbox"
                            checked={state === 'all'}
                            ref={el => { if (el) el.indeterminate = state === 'some' }}
                            onChange={() => toggleClass(full)}
                            aria-label={`Select every method of ${c.name}`}
                          />
                        </td>
                        <td colSpan={5}>
                          <button className="class-toggle" aria-expanded={open} onClick={() => toggleOpen(c.name)}>
                            <ChevronRight size={15} className={`chev ${open ? 'open' : ''}`} aria-hidden="true" />
                            <span className="test-name">{c.name}</span>
                            <span className="muted">{plural(full.methods.length, 'method')}</span>
                            {failing > 0 && <span className="badge failed">{failing} failing</span>}
                            {(c.needs_compile || !c.valid) && <span className="tag flaky" title="Salesforce has no compiled version of this class; its methods were read from the source">Needs compiling</span>}
                          </button>
                        </td>
                        <td className="num nowrap">
                          <button className="btn sm" disabled={!canRun} onClick={() => start({ tests: [{ class_id: c.id }] })} aria-label={`Run ${c.name}`}>
                            <Play size={12} /> Run class
                          </button>
                        </td>
                      </tr>
                      {open && c.methods.map(m => (
                        <tr key={m.nodeid} className={`method-row ${selected.has(m.nodeid) ? 'selected' : ''}`}>
                          <td className="check">
                            <input type="checkbox" checked={selected.has(m.nodeid)} onChange={() => toggleMethod(m.nodeid)} aria-label={`Select ${m.name}`} />
                          </td>
                          <td>
                            <div className="test-name">{m.name}</div>
                            {m.last_message && (m.last_outcome === 'failed' || m.last_outcome === 'error') && (
                              <div className="failure-message">{m.last_message}</div>
                            )}
                          </td>
                          <td>
                            {m.last_outcome ? (
                              <Link to={`/runs/${m.last_run_id}`} title={`Open run #${m.last_run_id}`} onMouseEnter={() => prefetchRoute(`/runs/${m.last_run_id}`)}>
                                <StatusBadge status={m.last_outcome} kind="test" />
                              </Link>
                            ) : <span className="badge">Not run</span>}
                            {m.flaky && <span className="tag flaky" style={{ marginLeft: 6 }}>Flaky</span>}
                          </td>
                          <td><HistoryDots history={m.history} /></td>
                          <td className="num">{formatPct(m.pass_rate)}</td>
                          <td className="num">{formatSeconds(m.avg_duration_s)}</td>
                          <td className="num nowrap">
                            <button
                              className="btn sm ghost"
                              disabled={!canRun}
                              onClick={() => start({ tests: [{ class_id: c.id, methods: [m.name] }] })}
                              aria-label={`Run ${c.name}.${m.name}`}
                            >
                              <Play size={12} /> Run
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  )
                })}
              </table>
            </div>
          )}
        </Card>
      )}

      {flows && flows.flows.length > 0 && (
        <Card
          flush
          className="mb"
          title={<span style={{ display: 'inline-flex', gap: 8, alignItems: 'center' }}><Workflow size={15} aria-hidden="true" />Flow coverage</span>}
          sub={flows.testable
            ? `${flows.covered} of ${flows.testable} testable active flows were run by Apex tests${flows.percent != null ? ` (${flows.percent}%)` : ''}. Salesforce counts this for flow deployment rules.`
            : 'Active flows in the org. Screen flows cannot be covered by Apex tests.'}
        >
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Flow</th><th>Type</th><th className="num">Elements covered</th><th>Covered by Apex tests</th></tr></thead>
              <tbody>
                {flows.flows.map(f => (
                  <tr key={`${f.api_name}-${f.version}`}>
                    <td><div style={{ fontWeight: 500 }}>{f.name}</div><div className="muted mono" style={{ fontSize: 12 }}>{f.api_name} · v{f.version}</div></td>
                    <td>{f.type}</td>
                    <td className="num">{f.elements_total != null ? `${f.elements_covered} / ${f.elements_total}` : '—'}</td>
                    <td>
                      {!f.testable ? <span className="muted">Not testable by Apex</span>
                        : f.covered ? <span className="badge passed">Yes{f.percent != null ? ` · ${f.percent}%` : ''}</span>
                        : <span className="badge failed">No</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {data && (
        <Card
          flush
          title="Code coverage"
          sub="Each class and trigger, from the org’s latest Apex test runs. Lowest first."
          actions={(
            <Segmented
              label="Filter by coverage"
              value={covFilter}
              onChange={setCovFilter}
              options={COVERAGE_FILTERS.map(f => ({
                ...f,
                count: f.value === '' ? data.code.length
                  : f.value === 'low' ? data.code.filter(c => c.percent == null || c.percent < THRESHOLD).length
                  : data.code.filter(c => c.percent >= THRESHOLD).length,
              }))}
            />
          )}
        >
          {!data.code.length ? (
            <EmptyState icon={Braces} title="No Apex code">This org has no Apex classes or triggers of its own.</EmptyState>
          ) : !code.length ? (
            <EmptyState icon={SearchX} title="Nothing in this group" />
          ) : (
            <Fragment>
              <CoverageTable classes={code} threshold={data.threshold} showLines={false} />
              <div className="meta-foot">
                <span>Run tests to see which lines are not covered: each Apex run lists them per class.</span>
              </div>
            </Fragment>
          )}
        </Card>
      )}
    </>
  )
}
