import { Fragment, useState } from 'react'
import { ChevronRight, CircleAlert, CircleCheck } from 'lucide-react'
import { plural } from '../lib/format'

export const THRESHOLD = 75

/** Coverage as a bar with Salesforce's 75% deployment line. Text always
 * states the number and whether it meets the line, so colour is never alone. */
export function CoverageBar({ percent, threshold = THRESHOLD, label, large }) {
  const known = percent != null
  const ok = known && percent >= threshold
  const text = known ? `${percent}%` : 'No coverage'
  return (
    <div className={`cov ${large ? 'lg' : ''}`}>
      <div
        className="cov-track"
        role="img"
        aria-label={`${label ? `${label}: ` : ''}${text}${known ? (ok ? `, meets the ${threshold}% minimum` : `, below the ${threshold}% minimum`) : ''}`}
      >
        {known && <span className={`cov-fill ${ok ? 'ok' : 'low'}`} style={{ width: `${Math.min(100, percent)}%` }} />}
        <span className="cov-mark" style={{ left: `${threshold}%` }} title={`${threshold}% needed to deploy to production`} />
      </div>
      <span className={`cov-num ${known ? (ok ? 'ok' : 'low') : 'none'}`}>{text}</span>
    </div>
  )
}

export function CoverageVerdict({ percent, threshold = THRESHOLD }) {
  if (percent == null) return <span className="badge">No coverage yet</span>
  return percent >= threshold
    ? <span className="badge passed"><CircleCheck size={13} aria-hidden="true" />Meets {threshold}%</span>
    : <span className="badge failed"><CircleAlert size={13} aria-hidden="true" />Below {threshold}%</span>
}

/** Per class / trigger coverage; rows with uncovered lines expand to list them. */
export function CoverageTable({ classes, threshold = THRESHOLD, showLines = true }) {
  const [open, setOpen] = useState(() => new Set())
  const toggle = name => setOpen(prev => {
    const next = new Set(prev)
    if (next.has(name)) next.delete(name); else next.add(name)
    return next
  })
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            {showLines && <th style={{ width: 44 }}><span className="sr-only">Expand</span></th>}
            <th>Class or trigger</th>
            <th style={{ width: '38%' }}>Coverage</th>
            <th className="num">Lines covered</th>
          </tr>
        </thead>
        <tbody>
          {classes.map(c => {
            const lines = c.uncovered_lines || []
            const by = c.covered_by || []
            const expandable = showLines && (lines.length > 0 || by.length > 0)
            const isOpen = open.has(c.name)
            const total = (c.covered ?? 0) + (c.uncovered ?? 0)
            return (
              <Fragment key={c.name}>
                <tr className={expandable ? 'clickable' : ''} onClick={() => expandable && toggle(c.name)}>
                  {showLines && (
                    <td>
                      {expandable && (
                        <button
                          className="btn ghost sm icon"
                          aria-expanded={isOpen}
                          aria-label={isOpen ? `Hide uncovered lines of ${c.name}` : `Show uncovered lines of ${c.name}`}
                          onClick={e => { e.stopPropagation(); toggle(c.name) }}
                        >
                          <ChevronRight size={15} className={`chev ${isOpen ? 'open' : ''}`} />
                        </button>
                      )}
                    </td>
                  )}
                  <td className="cov-name">
                    <div className="test-name">{c.name}</div>
                    <span className="tag">{c.type === 'trigger' ? 'Trigger' : 'Class'}</span>
                  </td>
                  <td><CoverageBar percent={c.percent} threshold={threshold} label={c.name} /></td>
                  <td className="num nowrap">{c.covered == null ? '—' : `${c.covered} / ${total}`}</td>
                </tr>
                {expandable && isOpen && (
                  <tr className="expand-row">
                    <td />
                    <td colSpan={3}>
                      <div className="expand-inner">
                        {lines.length > 0 && (
                          <>
                            <div className="muted" style={{ fontSize: 12.5, marginBottom: 8 }}>
                              {plural(lines.length, 'line')} not run by these tests:
                            </div>
                            <div className="line-chips">
                              {lines.map(n => <span key={n} className="line-chip">{n}</span>)}
                            </div>
                          </>
                        )}
                        {by.length > 0 && (
                          <div className="covered-by" style={{ marginTop: lines.length ? 12 : 0 }}>
                            <div className="muted" style={{ fontSize: 12.5, marginBottom: 6 }}>Covered by:</div>
                            {by.slice(0, 12).map(b => (
                              <div key={b.test}><span className="mono">{b.test}</span> · {plural(b.lines, 'line')}</div>
                            ))}
                            {by.length > 12 && <div>… and {by.length - 12} more test methods</div>}
                          </div>
                        )}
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
  )
}
