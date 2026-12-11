import { formatSeconds, plural } from '../lib/format'

const short = id => (id || '').split('::').slice(-1)[0]

/**
 * Live view of a run in progress: a tick per test that fills in as each
 * one finishes, the test running right now, and the latest results.
 * `run` is { id, scope_label, progress: { total, done, counts, current, results } }.
 */
export function LivePanel({ run }) {
  const p = run?.progress || {}
  const total = p.total ?? null
  const results = p.results || []
  const done = results.length
  const c = p.counts || {}
  const failed = (c.failed || 0) + (c.error || 0)
  const recent = results.slice(-5).reverse()
  const apex = run?.kind === 'apex' || run?.kind === 'deploy'
  const batches = p.batches > 1 ? ` · batch ${Math.min(p.batch || 1, p.batches)} of ${p.batches}` : ''
  const classes = Object.entries(p.classes || {})
  const ticks = total
    ? Array.from({ length: Math.max(total, done) }, (_, i) => (results[i] ? results[i][1] : i === done ? 'current' : ''))
    : ['current']

  return (
    <div className="live" role="status" aria-live="polite" aria-label={`Run ${run.id}: ${done} of ${total ?? 'unknown'} tests done`}>
      <div className="live-row">
        <span className="live-pill">LIVE</span>
        <span className="deck-label">Run #{run.id} · {run.scope_label || 'tests'}{batches}</span>
      </div>
      <div className="live-row">
        <div className="live-count">{done}<span>/{total ?? '—'}</span></div>
        <div className="live-tallies">
          <span><i style={{ background: 'var(--pass)' }} />{c.passed || 0} passed</span>
          <span><i style={{ background: 'var(--fail)' }} />{failed} failed</span>
          <span><i style={{ background: 'var(--skip)' }} />{c.skipped || 0} skipped</span>
        </div>
      </div>
      <div className="ticks" aria-hidden="true">
        {ticks.map((t, i) => <span key={i} className={t} />)}
      </div>
      <div className="live-current">
        {p.current ? <>running <b>{short(p.current)}</b></>
          : total == null ? 'collecting tests'
          : done >= total ? `saving ${plural(done, 'result')}`
          : run?.kind === 'deploy' ? (p.deploy_status === 'Pending' ? 'queued in Salesforce' : 'compiling and testing in Salesforce')
          : apex ? 'queued in Salesforce'
          : 'starting next test'}
      </div>
      {apex && classes.length > 0 && (
        <div className="live-feed">
          {classes.slice(0, 6).map(([name, state]) => (
            <div key={name}><i className={state === 'Completed' ? 'passed' : state === 'Failed' ? 'failed' : state === 'Aborted' ? 'skipped' : ''} /><span>{name}</span>{state}</div>
          ))}
        </div>
      )}
      {recent.length > 0 && (
        <div className="live-feed">
          {recent.map(([id, outcome, d]) => (
            <div key={id}><i className={outcome} /><span>{short(id)}</span>{formatSeconds(d)}</div>
          ))}
        </div>
      )}
    </div>
  )
}
