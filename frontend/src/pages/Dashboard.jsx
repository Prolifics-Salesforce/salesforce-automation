import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { Activity, ArrowRight, Braces, CircleCheck, Database, Play, Timer, TriangleAlert } from 'lucide-react'
import { useData, usePortal } from '../context/PortalContext'
import { Q } from '../lib/query'
import { prefetchRoute } from '../lib/routes'
import { formatDuration, formatPct, formatSeconds, plural, relativeTime } from '../lib/format'
import { groupFailures } from '../lib/failures'
import { SERIES } from '../lib/status'
import StatusBadge from '../components/StatusBadge'
import { LivePanel } from '../components/LiveRun'
import { CoverageChart, DurationChart, Legend, RunResultsChart } from '../components/charts'
import { CoverageBar, CoverageVerdict } from '../components/Coverage'
import { Alert, Card, CountUp, EmptyState, HistoryDots, ResultBar, SkeletonRows } from '../components/ui'

const WINDOW = 30

const STRIP_LEGEND = [
  { label: 'Passed', color: 'var(--pass)' },
  { label: 'Failed', color: 'var(--fail)' },
  { label: 'Error', color: 'var(--error)' },
  { label: 'No tests', color: 'var(--deck-idle)' },
]

const MAP_LEGEND = [
  { label: 'Passed', color: 'var(--pass)' },
  { label: 'Failed', color: 'var(--fail)' },
  { label: 'Error', color: 'var(--error)' },
  { label: 'Skipped', color: 'var(--skip)' },
  { label: 'Not run', color: 'var(--idle)' },
]

function Headline({ last, tests, failing }) {
  if (!last) return <>No runs yet. <em>Start the suite to build a history.</em></>
  const when = relativeTime(last.started_at)
  if (!failing.length && last.status === 'passed') {
    return <>All {plural(tests.length, 'test')} passing. <em>Latest run #{last.id} finished {when}.</em></>
  }
  if (failing.length) {
    return <>{failing.length} of {plural(tests.length, 'test')} failing. <em>Latest run #{last.id}, {when}.</em></>
  }
  return <>Latest run #{last.id} {last.status === 'no_tests' ? 'found no tests' : 'did not pass'}. <em>{when}.</em></>
}

function Section({ no, title, sub, right, children }) {
  return (
    <section className="section" aria-label={title}>
      <header className="section-head">
        <span className="section-no">{no}</span>
        <h2>{title}</h2>
        {right && <div className="section-right">{right}</div>}
        {sub && <p>{sub}</p>}
      </header>
      {children}
    </section>
  )
}

/* ------------------------------------------------------------------ deck */

function Deck({ s, tests, failing, flaky, modules, loading, live, onRun, canRun }) {
  const last = s?.last_run
  const trend = s?.trend || []
  const maxTotal = Math.max(1, ...trend.map(r => r.total || 0))
  const avgMs = s?.avg_duration_ms
  const covered = modules.filter(m => m.test_count).length
  const rate = s?.pass_rate

  return (
    <section className="deck" aria-label="Suite status">
      <div className="deck-top">
        <div className="deck-main">
          <div className="deck-label">
            <span>Suite status</span>
            {last && <><span>·</span><b>Run #{last.id}</b><StatusBadge status={last.status} /></>}
          </div>
          <h1 className="deck-headline">
            {loading ? <span className="skeleton" style={{ display: 'block', height: 30, width: '80%' }} />
              : <Headline last={last} tests={tests} failing={failing} />}
          </h1>
          <div className="deck-big">
            <span className="value">
              {rate == null ? '—' : <><CountUp value={rate} decimals={rate % 1 ? 1 : 0} /><span className="unit">%</span></>}
            </span>
            {!loading && <span className="caption">pass rate across the last {plural(s?.runs_in_window || 0, 'run')}</span>}
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button className="btn signal" onClick={onRun} disabled={!canRun}>
              <Play size={14} /> {live ? 'Run in progress' : 'Run tests'}
            </button>
            <Link className="btn" to="/runs" onMouseEnter={() => prefetchRoute('/runs')}>History</Link>
          </div>
        </div>

        <div className="deck-side">
          {live ? <LivePanel run={live} /> : (
            <>
              <div className="deck-label" style={{ justifyContent: 'space-between' }}>
                <span>{trend.length ? `Last ${plural(trend.length, 'run')}` : 'Recent runs'}</span>
                <span>oldest → newest · height = tests</span>
              </div>
              {loading ? <div className="skeleton" style={{ height: 96 }} />
                : trend.length ? (
                  <>
                    <div className="strip" style={{ height: 96 }} role="list" aria-label="Recent runs, oldest first">
                      {trend.map((r, i) => (
                        <Link
                          key={r.id}
                          to={`/runs/${r.id}`}
                          role="listitem"
                          className={r.status}
                          style={{ height: `${Math.max(12, ((r.total || 0) / maxTotal) * 100)}%`, animationDelay: `${i * 26}ms` }}
                          onMouseEnter={() => prefetchRoute(`/runs/${r.id}`)}
                          title={`Run #${r.id} · ${r.status} · ${r.passed}/${r.total} passed`}
                          aria-label={`Run ${r.id}, ${r.status}, ${r.passed} of ${r.total} passed`}
                        />
                      ))}
                    </div>
                    <div className="strip-axis"><span>#{trend[0].id}</span><span>#{trend[trend.length - 1].id}</span></div>
                  </>
                ) : <EmptyState icon={Activity} title="No runs yet" />}
              <Legend items={STRIP_LEGEND} />
              {last && (
                <div className="deck-runline">
                  <span>
                    {last.passed} passed · {last.failed + last.errors_count} failed · {last.skipped} skipped · {formatDuration(last.duration_ms)}
                  </span>
                  <Link className="go" to={`/runs/${last.id}`} onMouseEnter={() => prefetchRoute(`/runs/${last.id}`)}>
                    Open run #{last.id} <ArrowRight size={13} />
                  </Link>
                </div>
              )}
              {last && <ResultBar passed={last.passed} failed={last.failed} errors={last.errors_count} skipped={last.skipped} large />}
            </>
          )}
        </div>
      </div>

      <div className="deck-metrics">
        <div className="deck-metric">
          <div className="k">Successful runs</div>
          <div className="v"><CountUp value={s?.run_success_rate ?? null} decimals={s?.run_success_rate % 1 ? 1 : 0} suffix="%" /></div>
          <div className="f">{s ? `${plural(s.total_runs, 'run')} total · ${s.runs_7d} this week` : '—'}</div>
        </div>
        <div className="deck-metric">
          <div className="k">Average run</div>
          <div className="v">
            {avgMs == null ? '—' : avgMs < 1000
              ? <CountUp value={Math.round(avgMs)} suffix=" ms" />
              : <CountUp value={avgMs / 1000} decimals={1} suffix=" s" />}
          </div>
          <div className="f">Same window of runs</div>
        </div>
        <div className="deck-metric">
          <div className="k">Test cases</div>
          <div className="v"><CountUp value={modules.length ? tests.length : null} /></div>
          <div className="f">{modules.length ? `${covered} of ${modules.length} modules covered` : '—'}</div>
        </div>
        <div className="deck-metric">
          <div className="k">Flaky</div>
          <div className="v"><CountUp value={modules.length ? flaky.length : null} /></div>
          <div className="f">Flipped pass ↔ fail twice or more</div>
        </div>
      </div>
    </section>
  )
}

/* ------------------------------------------------------------- suite map */

function SuiteMap({ tests, modules, live, loading }) {
  const navigate = useNavigate()
  const [hover, setHover] = useState(null)
  const liveOutcome = useMemo(
    () => new Map((live?.progress?.results || []).map(([id, outcome]) => [id, outcome])),
    [live],
  )
  const current = live?.progress?.current

  if (loading) return <SkeletonRows rows={4} />
  if (!tests.length) return <EmptyState icon={Activity} title="No tests found">Add test files under tests/ or write one in the portal.</EmptyState>

  const open = t => (t.last_run_id
    ? navigate(`/runs/${t.last_run_id}`)
    : navigate(`/tests?q=${encodeURIComponent(t.name)}`))

  return (
    <>
      <div className="suite-map">
        {modules.filter(m => m.test_count).map(m => {
          const list = tests.filter(t => t.module === m.key)
          const passing = list.filter(t => (liveOutcome.get(t.nodeid) || t.last_outcome) === 'passed').length
          return (
            <div className="sm-module" key={m.key}>
              <div className="sm-label">{m.label}<span title={`${passing} of ${list.length} passing`}>{passing}/{list.length}</span></div>
              <div className="sm-cells">
                {list.map(t => {
                  const fresh = liveOutcome.get(t.nodeid)
                  const state = t.nodeid === current ? 'current' : fresh || t.last_outcome || ''
                  return (
                    <button
                      key={t.nodeid}
                      type="button"
                      className={`sm-cell ${state} ${t.flaky ? 'flaky' : ''} ${fresh ? 'fresh' : ''} ${hover?.nodeid === t.nodeid ? 'hovered' : ''}`}
                      onMouseEnter={() => setHover(t)}
                      onFocus={() => setHover(t)}
                      onClick={() => open(t)}
                      aria-label={`${t.name}: ${state || 'not run'}`}
                    />
                  )
                })}
              </div>
            </div>
          )
        })}
      </div>
      {hover ? (
        <div className="sm-readout" aria-live="polite">
          <div className="name">{hover.name}</div>
          <div className="stats">
            <span><b>Latest</b>{liveOutcome.get(hover.nodeid) || hover.last_outcome || 'not run'}</span>
            <span><b>Pass rate</b>{formatPct(hover.pass_rate)}</span>
            <span><b>Avg</b>{formatSeconds(hover.avg_duration_s)}</span>
          </div>
          <div className="doc">{hover.doc || hover.file}</div>
        </div>
      ) : (
        <div className="sm-readout empty-readout">Point at a tile to inspect a test; click it to open its latest run.</div>
      )}
    </>
  )
}

/* ------------------------------------------------------------------ page */

export default function Dashboard() {
  const { health, openRunDialog, activeRun, live: liveRun, platform } = usePortal()
  const sn = platform === 'servicenow'
  // Live tiles only for a run of the platform on screen.
  const live = liveRun && (liveRun.kind === 'sn' || liveRun.kind === 'sn_ui') === sn ? liveRun : null
  const navigate = useNavigate()
  const stats = useData(Q.stats(WINDOW, sn ? 'sn' : 'pytest'))
  const apexStats = useData(Q.stats(WINDOW, 'apex'))
  const a = apexStats.data
  const apexLast = a?.last_run
  const apexTrend = a?.trend || []
  const catalog = useData(Q.tests(platform))

  const s = stats.data
  const tests = useMemo(() => catalog.data?.tests || [], [catalog.data])
  const modules = catalog.data?.modules || []
  const moduleName = key => modules.find(m => m.key === key)?.label || key
  const flaky = tests.filter(t => t.flaky)
  const failing = useMemo(() => tests.filter(t => t.last_outcome === 'failed' || t.last_outcome === 'error'), [tests])
  const groups = useMemo(() => groupFailures(failing, t => t.last_message), [failing])
  const slowest = [...tests]
    .filter(t => t.avg_duration_s != null)
    .sort((a, b) => b.avg_duration_s - a.avg_duration_s)
    .slice(0, 5)
  const recent = s?.trend ? [...s.trend].reverse().slice(0, 6) : []
  const busy = !!(activeRun || liveRun)

  function moduleHealth(key) {
    const list = tests.filter(t => t.module === key)
    const c = { total: list.length, ran: 0, passed: 0, failed: 0, errors: 0, skipped: 0 }
    list.forEach(t => {
      if (!t.last_outcome) return
      c.ran++
      if (t.last_outcome === 'passed') c.passed++
      else if (t.last_outcome === 'failed') c.failed++
      else if (t.last_outcome === 'error') c.errors++
      else c.skipped++
    })
    return c
  }

  return (
    <>
      {sn && health && !health.servicenow_configured && (
        <Alert tone="warning" icon={TriangleAlert}>
          <strong>No ServiceNow instance is added.</strong> Add one under{' '}
          <Link to="/settings">Settings → ServiceNow instances</Link> to run these tests.
        </Alert>
      )}
      {!sn && health && !health.salesforce_configured && (
        <Alert tone="warning" icon={TriangleAlert}>
          <strong>No Salesforce org is connected.</strong> Add one under{' '}
          <Link to="/settings">Settings → Salesforce orgs</Link>. Until then, tests that call Salesforce report an error.
        </Alert>
      )}
      {s && s.database_enabled === false && (
        <Alert tone="info" icon={Database}>
          No database is configured, so run history and trends are unavailable. Tests can still be run.
        </Alert>
      )}
      {stats.error && <Alert tone="danger">Could not load statistics: {stats.error.message}</Alert>}

      <Deck
        s={s} tests={tests} failing={failing} flaky={flaky} modules={modules}
        loading={stats.loading} live={live}
        onRun={() => openRunDialog({ platform })} canRun={!busy && !!health}
      />

      <Section
        no="01"
        title="Suite map"
        sub="Every test as one tile, coloured by its latest result. During a run, tiles update as each test finishes."
        right={<Legend items={MAP_LEGEND} />}
      >
        <SuiteMap tests={tests} modules={modules} live={live} loading={catalog.loading} />
      </Section>

      <Section
        no="02"
        title="Needs attention"
        sub="Failing tests, grouped by the error they share, so one root cause reads as one problem."
        right={failing.length > 0 && <Link className="link" to="/tests?status=failing">All failing tests</Link>}
      >
        <div className="section-grid">
          <Card title="Failure groups" sub={failing.length ? `${plural(failing.length, 'failing test')} · ${plural(groups.length, 'distinct cause')}` : 'Latest result of each test'} flush>
            {catalog.loading ? <SkeletonRows rows={3} />
              : !groups.length
                ? <EmptyState icon={CircleCheck} title="Nothing is failing">Every test passed on its latest run.</EmptyState>
                : (
                  <div>
                    {groups.slice(0, 5).map(g => (
                      <div className="cluster" key={g.key}>
                        <div className="cluster-count">{g.items.length}<small>{g.items.length === 1 ? 'test' : 'tests'}</small></div>
                        <div style={{ minWidth: 0 }}>
                          <div className="failure-message">{g.message}</div>
                          <div className="cluster-tests">
                            {g.items.map(t => (
                              <Link key={t.nodeid} className="tag" to={`/runs/${t.last_run_id}`} onMouseEnter={() => prefetchRoute(`/runs/${t.last_run_id}`)}>
                                {t.name}
                              </Link>
                            ))}
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
          </Card>

          <Card title="Flaky and recently failing" sub="Latest outcome with recent history" flush>
            {catalog.loading ? <SkeletonRows rows={3} />
              : !failing.length && !flaky.length
                ? <EmptyState icon={CircleCheck} title="All stable">No failing or flaky tests.</EmptyState>
                : (
                  <div className="row-list">
                    {[...failing, ...flaky.filter(t => !failing.includes(t))].slice(0, 7).map(t => (
                      <Link className="list-row" key={t.nodeid} to={`/runs/${t.last_run_id}`} onMouseEnter={() => prefetchRoute(`/runs/${t.last_run_id}`)}>
                        <div style={{ minWidth: 0 }}>
                          <div className="test-name">{t.name}</div>
                          <div className="muted" style={{ fontSize: 12 }}>{moduleName(t.module)}</div>
                        </div>
                        <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexShrink: 0 }}>
                          {t.flaky && <span className="tag flaky">Flaky</span>}
                          <HistoryDots history={t.history} size={6} />
                          <StatusBadge status={t.last_outcome} kind="test" />
                        </div>
                      </Link>
                    ))}
                  </div>
                )}
          </Card>
        </div>
      </Section>

      <Section no="03" title="Trends" sub={`Results and run time over the last ${plural(s?.trend?.length || 0, 'run')}. Click a bar to open the run.`} right={<Legend items={SERIES} />}>
        <div className="section-grid">
          <Card title="Results per run">
            {stats.loading ? <SkeletonRows rows={5} />
              : s?.trend?.length ? <RunResultsChart runs={s.trend} />
              : <EmptyState icon={Activity} title="No runs yet">Run the suite to start building history.</EmptyState>}
          </Card>
          <Card title="Run duration" sub="Seconds per run">
            {stats.loading ? <SkeletonRows rows={5} />
              : s?.trend?.length ? <DurationChart runs={s.trend} />
              : <EmptyState icon={Timer} title="No data yet" />}
          </Card>
        </div>
      </Section>

      <Section no="04" title="Modules and runs" sub="Latest result per functional area, recent runs, and where the time goes.">
        <div className="section-grid" style={{ marginBottom: 16 }}>
          <Card title="Module health" flush>
            {catalog.loading ? <SkeletonRows rows={5} />
              : catalog.error ? <div className="card-body"><Alert tone="danger">{catalog.error.message}</Alert></div>
              : (
                <div className="row-list">
                  {modules.map(m => {
                    const h = moduleHealth(m.key)
                    return (
                      <div className="module-row" key={m.key}>
                        <div style={{ minWidth: 0 }}>
                          <div className="name">{m.label}</div>
                          <div className="sub">
                            {h.total === 0 ? 'No tests yet'
                              : h.ran === 0 ? `${plural(h.total, 'test')} · not run yet`
                              : `${plural(h.total, 'test')} · ${h.passed} passing · ${h.failed + h.errors} failing`}
                          </div>
                        </div>
                        <div className="module-bar">
                          {h.total > 0 && <ResultBar passed={h.passed} failed={h.failed} errors={h.errors} skipped={h.skipped + (h.total - h.ran)} />}
                        </div>
                        <button
                          className="btn sm"
                          disabled={!h.total || busy || !health}
                          onClick={() => openRunDialog({ mode: 'modules', modules: [m.key], platform })}
                          aria-label={`Run ${m.label}`}
                        >
                          <Play size={12} /> Run
                        </button>
                      </div>
                    )
                  })}
                </div>
              )}
          </Card>

          <Card title="Recent runs" actions={<Link className="link" to="/runs">View all</Link>} flush>
            {stats.loading ? <SkeletonRows rows={4} />
              : !recent.length ? <EmptyState icon={Activity} title="No runs yet" />
              : (
                <div className="table-wrap">
                  <table className="table">
                    <thead><tr><th>Run</th><th>Status</th><th style={{ width: '34%' }}>Results</th><th className="num">Duration</th></tr></thead>
                    <tbody>
                      {recent.map(r => (
                        <tr key={r.id} className="clickable" onClick={() => navigate(`/runs/${r.id}`)} onMouseEnter={() => prefetchRoute(`/runs/${r.id}`)}>
                          <td>
                            <Link className="run-id" to={`/runs/${r.id}`} onClick={e => e.stopPropagation()}>#{r.id}</Link>
                            <div className="muted" style={{ fontSize: 12 }}>{relativeTime(r.started_at)}</div>
                          </td>
                          <td><StatusBadge status={r.status} /></td>
                          <td><ResultBar passed={r.passed} failed={r.failed} errors={r.errors_count} skipped={r.skipped} /></td>
                          <td className="num">{formatDuration(r.duration_ms)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
          </Card>
        </div>

        <Card title="Slowest tests" sub={`Average duration, last ${WINDOW} runs`} flush>
          {catalog.loading ? <SkeletonRows rows={4} />
            : !slowest.length ? <EmptyState icon={Timer} title="No timings yet" />
            : (
              <div className="table-wrap">
                <table className="table">
                  <thead><tr><th>Test</th><th>Module</th><th className="num">Avg</th><th className="num">Pass rate</th></tr></thead>
                  <tbody>
                    {slowest.map(t => (
                      <tr key={t.nodeid}>
                        <td><div className="test-name">{t.name}</div></td>
                        <td className="nowrap">{moduleName(t.module)}</td>
                        <td className="num">{formatSeconds(t.avg_duration_s)}</td>
                        <td className="num">{formatPct(t.pass_rate)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
        </Card>
      </Section>

      {!sn && <Section
        no="05"
        title="Apex"
        sub="The org’s own Apex tests, run by Salesforce: results and code coverage per run."
        right={<Link className="link" to="/apex" onMouseEnter={() => prefetchRoute('/apex')}>Open Apex tests</Link>}
      >
        {apexStats.loading ? <Card><SkeletonRows rows={4} /></Card>
          : !apexLast ? (
            <Card>
              <EmptyState icon={Braces} title="No Apex runs yet" action={<Link className="btn" to="/apex">Choose Apex tests</Link>}>
                Run the org’s Apex test classes to track their results and code coverage here.
              </EmptyState>
            </Card>
          ) : (
            <div className="section-grid">
              <Card title="Coverage per run" sub={`Lines of Apex each run’s tests covered · dashed line: ${apexLast.coverage?.threshold || 75}% needed to deploy`} actions={<Legend items={[{ label: 'Coverage', color: 'var(--accent)' }]} />}>
                <CoverageChart runs={apexTrend} threshold={apexLast.coverage?.threshold || 75} />
              </Card>
              <Card
                title="Latest Apex run"
                actions={<Link className="link" to={`/runs/${apexLast.id}`}>Run #{apexLast.id}</Link>}
                flush
              >
                <dl className="meta-list two">
                  <div>
                    <dt>Org-wide coverage</dt>
                    <dd className="big">{formatPct(apexLast.coverage?.org_wide)}</dd>
                    <CoverageBar percent={apexLast.coverage?.org_wide ?? null} threshold={apexLast.coverage?.threshold || 75} label="Org-wide coverage" />
                  </div>
                  <div>
                    <dt>This run’s coverage</dt>
                    <dd className="big">{formatPct(apexLast.coverage?.percent)}</dd>
                    <div style={{ marginTop: 10 }}><CoverageVerdict percent={apexLast.coverage?.percent ?? null} threshold={apexLast.coverage?.threshold || 75} /></div>
                  </div>
                  <div>
                    <dt>Result</dt>
                    <dd style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                      <StatusBadge status={apexLast.status} />
                      <span className="muted">{apexLast.passed} of {apexLast.total} passed</span>
                    </dd>
                  </div>
                  <div>
                    <dt>Pass rate · runs</dt>
                    <dd>{formatPct(a.pass_rate)} · {plural(a.runs_in_window || 0, 'run')}</dd>
                  </div>
                </dl>
                <div className="meta-foot">
                  <span>{apexLast.connection_name} · {relativeTime(apexLast.started_at)}</span>
                  <span>{(apexLast.scope_label || '').replace(/^Apex · /, '')}</span>
                </div>
              </Card>
            </div>
          )}
      </Section>}
    </>
  )
}
