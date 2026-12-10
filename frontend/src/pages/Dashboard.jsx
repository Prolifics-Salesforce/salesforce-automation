import { Link, useNavigate } from 'react-router'
import {
  Activity, ArrowRight, CircleCheck, Database, FlaskConical, Gauge, Play,
  Timer, TriangleAlert,
} from 'lucide-react'
import { useApi, usePortal } from '../context/PortalContext'
import { api } from '../lib/api'
import { formatDateTime, formatDuration, formatPct, formatSeconds, plural, relativeTime } from '../lib/format'
import { SERIES } from '../lib/status'
import StatusBadge from '../components/StatusBadge'
import { DurationChart, Legend, RunResultsChart } from '../components/charts'
import { Alert, Card, EmptyState, HistoryDots, Kpi, ResultBar, SkeletonRows } from '../components/ui'

const WINDOW = 30

export default function Dashboard() {
  const { health, openRunDialog, activeRun } = usePortal()
  const navigate = useNavigate()
  const stats = useApi(() => api.stats(WINDOW), [])
  const catalog = useApi(() => api.tests(), [])

  const s = stats.data
  const tests = catalog.data?.tests || []
  const modules = catalog.data?.modules || []
  const dbOff = s && s.database_enabled === false
  const flaky = tests.filter(t => t.flaky)
  const failing = tests
    .filter(t => t.last_outcome === 'failed' || t.last_outcome === 'error')
    .slice(0, 6)
  const slowest = [...tests]
    .filter(t => t.avg_duration_s != null)
    .sort((a, b) => b.avg_duration_s - a.avg_duration_s)
    .slice(0, 5)
  const recent = s?.trend ? [...s.trend].reverse().slice(0, 6) : []
  const last = s?.last_run

  function moduleHealth(key) {
    const list = tests.filter(t => t.module === key)
    const ran = list.filter(t => t.last_outcome)
    const counts = { passed: 0, failed: 0, errors: 0, skipped: 0 }
    ran.forEach(t => {
      if (t.last_outcome === 'passed') counts.passed++
      else if (t.last_outcome === 'failed') counts.failed++
      else if (t.last_outcome === 'error') counts.errors++
      else counts.skipped++
    })
    return { total: list.length, ran: ran.length, ...counts }
  }

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Dashboard</h1>
          <p>Health of the Salesforce API test suite across the last {WINDOW} runs.</p>
        </div>
        <div className="actions">
          <button className="btn" onClick={() => navigate('/runs')}>View all runs</button>
          <button className="btn primary" onClick={() => openRunDialog()} disabled={!!activeRun || !health}>
            <Play size={15} /> Run tests
          </button>
        </div>
      </div>

      {health && !health.salesforce_configured && (
        <Alert tone="warning" icon={TriangleAlert}>
          <strong>Salesforce is not connected.</strong> Add the Salesforce credentials to the server
          (see <Link to="/settings">Environment</Link>) — until then every test that calls Salesforce reports an error.
        </Alert>
      )}
      {dbOff && (
        <Alert tone="info" icon={Database}>
          No database is configured, so run history and trends are unavailable. Tests can still be run.
        </Alert>
      )}
      {stats.error && <Alert tone="danger">Could not load statistics: {stats.error.message}</Alert>}

      <div className="grid kpis">
        <Kpi
          icon={Gauge}
          label="Pass rate"
          loading={stats.loading && !s}
          value={formatPct(s?.pass_rate)}
          foot={s?.runs_in_window ? `Tests executed in last ${plural(s.runs_in_window, 'run')}` : 'No completed runs yet'}
        />
        <Kpi
          icon={CircleCheck}
          label="Successful runs"
          loading={stats.loading && !s}
          value={formatPct(s?.run_success_rate)}
          foot={s?.total_runs != null ? `${plural(s.total_runs, 'run')} total · ${s.runs_7d} this week` : '—'}
        />
        <Kpi
          icon={Timer}
          label="Avg run time"
          loading={stats.loading && !s}
          value={s?.avg_duration_ms != null ? formatDuration(s.avg_duration_ms) : '—'}
          foot="Average over the same runs"
        />
        <Kpi
          icon={FlaskConical}
          label="Test cases"
          loading={catalog.loading && !catalog.data}
          value={catalog.data ? tests.length : '—'}
          foot={catalog.data
            ? `${modules.filter(m => m.test_count).length} of ${modules.length} modules covered${flaky.length ? ` · ${flaky.length} flaky` : ''}`
            : '—'}
        />
      </div>

      <div className="grid two">
        <Card
          title="Results per run"
          sub={`Last ${WINDOW} completed runs · click a bar to open the run`}
          actions={<Legend items={SERIES} />}
        >
          {stats.loading && !s ? <SkeletonRows rows={5} />
            : s?.trend?.length ? <RunResultsChart runs={s.trend} />
            : <EmptyState icon={Activity} title="No runs yet">Run the suite to start building history.</EmptyState>}
        </Card>

        <Card title="Latest run" actions={last && <Link to={`/runs/${last.id}`}>Details <ArrowRight size={13} style={{ verticalAlign: -2 }} /></Link>}>
          {stats.loading && !s ? <SkeletonRows rows={4} />
            : !last ? <EmptyState icon={Activity} title="No runs yet" />
            : (
              <div className="stack" style={{ gap: 14 }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10 }}>
                  <div>
                    <div style={{ fontWeight: 700, fontSize: 18 }}>Run #{last.id}</div>
                    <div style={{ color: 'var(--text-3)', fontSize: 12 }}>
                      {formatDateTime(last.started_at)} · {relativeTime(last.started_at)}
                    </div>
                  </div>
                  <StatusBadge status={last.status} size="lg" />
                </div>
                <ResultBar passed={last.passed} failed={last.failed} errors={last.errors_count} skipped={last.skipped} large />
                <dl className="kv" style={{ margin: '0 -18px -18px', borderTop: '1px solid var(--border)' }}>
                  <dt>Scope</dt><dd>{last.scope_label || 'Full suite'}</dd>
                  <dt>Results</dt>
                  <dd>
                    <span className="cell-pass">{last.passed} passed</span>·
                    <span className="cell-fail">{last.failed + last.errors_count} failed</span>·
                    <span>{last.skipped} skipped</span>
                  </dd>
                  <dt>Duration</dt><dd>{formatDuration(last.duration_ms)}</dd>
                  <dt>Environment</dt><dd style={{ textTransform: 'uppercase' }}>{last.environment || '—'}</dd>
                </dl>
              </div>
            )}
        </Card>
      </div>

      <div className="grid two">
        <Card title="Module health" sub="Latest result of every test, grouped by functional area" flush>
          {catalog.loading && !catalog.data ? <SkeletonRows rows={5} />
            : catalog.error ? <div className="card-body"><Alert tone="danger">{catalog.error.message}</Alert></div>
            : modules.map(m => {
              const h = moduleHealth(m.key)
              return (
                <div className="module-row" key={m.key}>
                  <div>
                    <div className="name">{m.label}</div>
                    <div className="sub">
                      {h.total === 0 ? 'No tests yet'
                        : h.ran === 0 ? `${plural(h.total, 'test')} · not run yet`
                        : `${plural(h.total, 'test')} · ${h.passed} passing · ${h.failed + h.errors} failing`}
                    </div>
                  </div>
                  <div style={{ width: 140 }}>
                    {h.total > 0 && <ResultBar passed={h.passed} failed={h.failed} errors={h.errors} skipped={h.skipped + (h.total - h.ran)} />}
                  </div>
                  <button
                    className="btn sm"
                    disabled={!h.total || !!activeRun}
                    onClick={() => openRunDialog({ mode: 'modules', modules: [m.key] })}
                    aria-label={`Run ${m.label}`}
                  >
                    <Play size={13} /> Run
                  </button>
                </div>
              )
            })}
        </Card>

        <Card title="Run duration" sub="Seconds per run · click a bar to open the run">
          {stats.loading && !s ? <SkeletonRows rows={5} />
            : s?.trend?.length ? <DurationChart runs={s.trend} />
            : <EmptyState icon={Timer} title="No data yet" />}
        </Card>
      </div>

      <div className="grid halves">
        <Card
          title="Needs attention"
          sub="Tests whose latest result is failed or error"
          actions={<Link to="/tests?status=failing">All failing</Link>}
          flush
        >
          {catalog.loading && !catalog.data ? <SkeletonRows rows={3} />
            : failing.length === 0 && flaky.length === 0
              ? <EmptyState icon={CircleCheck} title="Nothing failing">Every test passed on its latest run.</EmptyState>
              : (
                <>
                  {failing.map(t => (
                    <div className="list-row" key={t.nodeid}>
                      <div style={{ minWidth: 0 }}>
                        <div className="test-name">{t.name}</div>
                        <div className="failure-message">{t.last_message || '—'}</div>
                      </div>
                      <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexShrink: 0 }}>
                        <HistoryDots history={t.history} size={6} />
                        <StatusBadge status={t.last_outcome} kind="test" />
                      </div>
                    </div>
                  ))}
                  {flaky.filter(t => !failing.includes(t)).map(t => (
                    <div className="list-row" key={t.nodeid}>
                      <div className="test-name">{t.name}</div>
                      <span className="tag flaky">Flaky</span>
                    </div>
                  ))}
                </>
              )}
        </Card>

        <Card title="Recent runs" actions={<Link to="/runs">View all</Link>} flush>
          {stats.loading && !s ? <SkeletonRows rows={4} />
            : recent.length === 0 ? <EmptyState icon={Activity} title="No runs yet" />
            : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr><th>Run</th><th>Status</th><th>Results</th><th className="num">Duration</th></tr>
                  </thead>
                  <tbody>
                    {recent.map(r => (
                      <tr key={r.id} className="clickable" onClick={() => navigate(`/runs/${r.id}`)}>
                        <td>
                          <Link to={`/runs/${r.id}`} onClick={e => e.stopPropagation()}><strong>#{r.id}</strong></Link>
                          <div className="muted" style={{ fontSize: 12 }}>{relativeTime(r.started_at)}</div>
                        </td>
                        <td><StatusBadge status={r.status} /></td>
                        <td style={{ minWidth: 120 }}>
                          <ResultBar passed={r.passed} failed={r.failed} errors={r.errors_count} skipped={r.skipped} />
                        </td>
                        <td className="num">{formatDuration(r.duration_ms)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
        </Card>
      </div>

      {slowest.length > 0 && (
        <Card title="Slowest tests" sub={`Average duration over the last ${WINDOW} runs`} flush>
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Test</th><th>Module</th><th className="num">Avg duration</th><th className="num">Pass rate</th></tr></thead>
              <tbody>
                {slowest.map(t => (
                  <tr key={t.nodeid}>
                    <td><div className="test-name">{t.name}</div></td>
                    <td>{modules.find(m => m.key === t.module)?.label || t.module}</td>
                    <td className="num">{formatSeconds(t.avg_duration_s)}</td>
                    <td className="num">{formatPct(t.pass_rate)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </>
  )
}
