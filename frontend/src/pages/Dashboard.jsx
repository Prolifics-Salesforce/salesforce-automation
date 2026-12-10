import { Link, useNavigate } from 'react-router'
import { Activity, ArrowRight, CircleCheck, Database, Play, Timer, TriangleAlert } from 'lucide-react'
import { useData, usePortal } from '../context/PortalContext'
import { Q } from '../lib/query'
import { prefetchRoute } from '../lib/routes'
import { formatDuration, formatPct, formatSeconds, plural, relativeTime } from '../lib/format'
import { SERIES } from '../lib/status'
import StatusBadge from '../components/StatusBadge'
import { DurationChart, Legend, RunResultsChart } from '../components/charts'
import { Alert, Card, CountUp, EmptyState, HistoryDots, ResultBar, SkeletonRows } from '../components/ui'

const WINDOW = 30

const STRIP_LEGEND = [
  { label: 'Passed', color: 'var(--pass)' },
  { label: 'Failed', color: 'var(--fail)' },
  { label: 'Error', color: 'var(--error)' },
  { label: 'No tests', color: 'var(--idle)' },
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

function Hero({ s, tests, failing, flaky, modules, loading }) {
  const last = s?.last_run
  const trend = s?.trend || []
  const maxTotal = Math.max(1, ...trend.map(r => r.total || 0))
  const avgMs = s?.avg_duration_ms
  const covered = modules.filter(m => m.test_count).length

  return (
    <section className="hero" aria-label="Suite health">
      <div className="hero-main">
        <div className="hero-state">
          {loading ? <span className="skeleton" style={{ width: 120, height: 22 }} /> : (
            <>
              {last ? <StatusBadge status={last.status} /> : <span className="badge">No runs</span>}
              <span className="muted" style={{ fontWeight: 500 }}>Latest run</span>
            </>
          )}
        </div>
        <h1 className="hero-headline">
          {loading ? <span className="skeleton" style={{ display: 'block', height: 28, width: '80%' }} />
            : <Headline last={last} tests={tests} failing={failing} />}
        </h1>
        <div className="hero-big">
          <span className="value">
            <CountUp value={s?.pass_rate ?? null} decimals={s?.pass_rate % 1 ? 1 : 0} suffix="%" />
          </span>
          {!loading && <span className="caption">pass rate across the last {plural(s?.runs_in_window || 0, 'run')}</span>}
        </div>
      </div>

      <div className="hero-side">
        <div className="hero-side-head">
          <h2>{trend.length ? `Last ${plural(trend.length, 'run')}` : 'Recent runs'}</h2>
          <span>oldest → newest · bar height = tests run</span>
        </div>
        {loading ? <div className="skeleton" style={{ height: 76 }} />
          : trend.length ? (
            <>
              <div className="strip" role="list" aria-label="Recent runs, oldest first">
                {trend.map((r, i) => (
                  <Link
                    key={r.id}
                    to={`/runs/${r.id}`}
                    role="listitem"
                    className={r.status}
                    style={{ height: `${Math.max(14, ((r.total || 0) / maxTotal) * 100)}%`, animationDelay: `${i * 28}ms` }}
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
          <div style={{ marginTop: 'auto', display: 'flex', flexDirection: 'column', gap: 10 }}>
            <ResultBar passed={last.passed} failed={last.failed} errors={last.errors_count} skipped={last.skipped} large />
            <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap', fontSize: 13 }}>
              <span className="muted">
                <span className={last.passed ? 'cell-pass' : ''}>{last.passed} passed</span>
                {' · '}<span className={last.failed + last.errors_count ? 'cell-fail' : ''}>{last.failed + last.errors_count} failed</span>
                {' · '}{last.skipped} skipped · {formatDuration(last.duration_ms)}
              </span>
              <Link className="link" to={`/runs/${last.id}`} onMouseEnter={() => prefetchRoute(`/runs/${last.id}`)}>
                Open run #{last.id} <ArrowRight size={13} style={{ verticalAlign: -2 }} />
              </Link>
            </div>
          </div>
        )}
      </div>

      <div className="metrics">
        <div className="metric">
          <div className="metric-label">Successful runs</div>
          <div className="metric-value"><CountUp value={s?.run_success_rate ?? null} decimals={s?.run_success_rate % 1 ? 1 : 0} suffix="%" /></div>
          <div className="metric-foot">{s ? `${plural(s.total_runs, 'run')} total · ${s.runs_7d} this week` : '—'}</div>
        </div>
        <div className="metric">
          <div className="metric-label">Average run time</div>
          <div className="metric-value">
            {avgMs == null ? '—' : avgMs < 1000
              ? <CountUp value={Math.round(avgMs)} suffix=" ms" />
              : <CountUp value={avgMs / 1000} decimals={1} suffix=" s" />}
          </div>
          <div className="metric-foot">Same window of runs</div>
        </div>
        <div className="metric">
          <div className="metric-label">Test cases</div>
          <div className="metric-value"><CountUp value={modules.length ? tests.length : null} /></div>
          <div className="metric-foot">{modules.length ? `${covered} of ${modules.length} modules covered` : '—'}</div>
        </div>
        <div className="metric">
          <div className="metric-label">Flaky tests</div>
          <div className="metric-value"><CountUp value={modules.length ? flaky.length : null} /></div>
          <div className="metric-foot">Flipped pass ↔ fail twice or more</div>
        </div>
      </div>
    </section>
  )
}

export default function Dashboard() {
  const { health, openRunDialog, activeRun } = usePortal()
  const navigate = useNavigate()
  const stats = useData(Q.stats(WINDOW))
  const catalog = useData(Q.tests())

  const s = stats.data
  const tests = catalog.data?.tests || []
  const modules = catalog.data?.modules || []
  const moduleName = key => modules.find(m => m.key === key)?.label || key
  const flaky = tests.filter(t => t.flaky)
  const failing = tests.filter(t => t.last_outcome === 'failed' || t.last_outcome === 'error')
  const slowest = [...tests]
    .filter(t => t.avg_duration_s != null)
    .sort((a, b) => b.avg_duration_s - a.avg_duration_s)
    .slice(0, 5)
  const recent = s?.trend ? [...s.trend].reverse().slice(0, 6) : []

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
      <div className="page-head">
        <div>
          <div className="eyebrow">OVERVIEW</div>
          <h1>Salesforce API suite</h1>
        </div>
        <div className="actions">
          <Link className="btn" to="/runs" onMouseEnter={() => prefetchRoute('/runs')}>All runs</Link>
          <button className="btn primary" onClick={() => openRunDialog()} disabled={!!activeRun || !health}>
            <Play size={14} /> Run tests
          </button>
        </div>
      </div>

      {health && !health.salesforce_configured && (
        <Alert tone="warning" icon={TriangleAlert}>
          <strong>No Salesforce org is connected.</strong> An admin can add one under{' '}
          <Link to="/settings">Settings → Salesforce orgs</Link>. Until then, tests that call Salesforce report an error.
        </Alert>
      )}
      {s && s.database_enabled === false && (
        <Alert tone="info" icon={Database}>
          No database is configured, so run history and trends are unavailable. Tests can still be run.
        </Alert>
      )}
      {stats.error && <Alert tone="danger">Could not load statistics: {stats.error.message}</Alert>}

      <Hero s={s} tests={tests} failing={failing} flaky={flaky} modules={modules} loading={stats.loading} />

      <div className="grid two">
        <Card title="Results per run" sub="Click a bar to open the run" actions={<Legend items={SERIES} />}>
          {stats.loading ? <SkeletonRows rows={5} />
            : s?.trend?.length ? <RunResultsChart runs={s.trend} />
            : <EmptyState icon={Activity} title="No runs yet">Run the suite to start building history.</EmptyState>}
        </Card>

        <Card
          title="Needs attention"
          sub="Latest result failed, errored, or flaky"
          actions={failing.length > 0 && <Link className="link" to="/tests?status=failing">View all</Link>}
          flush
        >
          {catalog.loading ? <SkeletonRows rows={3} />
            : !failing.length && !flaky.length
              ? <EmptyState icon={CircleCheck} title="Nothing needs attention">Every test passed on its latest run.</EmptyState>
              : (
                <div className="row-list">
                  {failing.slice(0, 6).map(t => (
                    <Link className="list-row" key={t.nodeid} to={`/runs/${t.last_run_id}`} onMouseEnter={() => prefetchRoute(`/runs/${t.last_run_id}`)}>
                      <div style={{ minWidth: 0 }}>
                        <div className="test-name">{t.name}</div>
                        <div className="failure-message">{t.last_message || '—'}</div>
                      </div>
                      <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexShrink: 0 }}>
                        <HistoryDots history={t.history} size={6} />
                        <StatusBadge status={t.last_outcome} kind="test" />
                      </div>
                    </Link>
                  ))}
                  {flaky.filter(t => !failing.includes(t)).map(t => (
                    <div className="list-row" key={t.nodeid}>
                      <div className="test-name">{t.name}</div>
                      <span className="tag flaky">Flaky</span>
                    </div>
                  ))}
                </div>
              )}
        </Card>
      </div>

      <div className="grid two">
        <Card title="Module health" sub="Latest result of each test, by functional area" flush>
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
                        disabled={!h.total || !!activeRun || !health}
                        onClick={() => openRunDialog({ mode: 'modules', modules: [m.key] })}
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

        <Card title="Run duration" sub="Seconds per run">
          {stats.loading ? <SkeletonRows rows={5} />
            : s?.trend?.length ? <DurationChart runs={s.trend} />
            : <EmptyState icon={Timer} title="No data yet" />}
        </Card>
      </div>

      <div className="grid halves">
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
      </div>
    </>
  )
}
