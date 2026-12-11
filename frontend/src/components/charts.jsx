import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import { formatDateTime, formatDuration } from '../lib/format'
import { RUN_STATUS, SERIES } from '../lib/status'
import { prefetchRoute } from '../lib/routes'

function useWidth() {
  const ref = useRef(null)
  const [width, setWidth] = useState(0)
  useEffect(() => {
    if (!ref.current) return undefined
    const ro = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)))
    ro.observe(ref.current)
    return () => ro.disconnect()
  }, [])
  return [ref, width]
}

function niceMax(value) {
  if (value <= 0) return 1
  const pow = 10 ** Math.floor(Math.log10(value))
  for (const step of [1, 2, 2.5, 5, 10]) {
    if (step * pow >= value) return step * pow
  }
  return 10 * pow
}

/** Bar with the data end (top) rounded, flat on the baseline. */
function barPath(x, y, w, h, r) {
  if (h <= 0) return ''
  const rr = Math.min(r, w / 2, h)
  return `M${x},${y + h}V${y + rr}Q${x},${y} ${x + rr},${y}H${x + w - rr}Q${x + w},${y} ${x + w},${y + rr}V${y + h}Z`
}

const PAD = { top: 12, right: 4, bottom: 28, left: 40 }
const HEIGHT = 232
const MIN_SLOTS = 14

export function Legend({ items }) {
  return (
    <div className="legend" aria-hidden="true">
      {items.map(i => (
        <span key={i.label}><i style={{ background: i.color }} />{i.label}</span>
      ))}
    </div>
  )
}

/**
 * Shared bar-chart frame: gridlines, ticks, right-aligned slots (newest on
 * the right), hover column, dimming of other bars, gliding tooltip, click to
 * open the run.
 */
function RunBars({ runs, max, tickFormat, ariaLabel, renderBar, renderTooltip, reference }) {
  const [ref, width] = useWidth()
  const [hover, setHover] = useState(null)
  const navigate = useNavigate()

  const slots = Math.max(runs.length, MIN_SLOTS)
  const innerW = Math.max(width - PAD.left - PAD.right, 0)
  const innerH = HEIGHT - PAD.top - PAD.bottom
  const slotW = innerW / slots
  const barW = Math.max(Math.min(slotW * 0.56, 26), 3)
  const top = niceMax(max)
  const y = v => PAD.top + innerH - (v / top) * innerH
  const ticks = [0, top / 2, top]
  const offset = slots - runs.length
  const labelEvery = Math.ceil(runs.length / 10)

  const hovered = hover != null ? runs[hover] : null
  const hoverX = hover != null ? PAD.left + (hover + offset) * slotW + slotW / 2 : 0
  // Tooltip sits right of the hovered bar, or left of it near the edge.
  const tipLeft = hoverX + 214 > width ? Math.max(hoverX - 214, 0) : hoverX + 14

  return (
    <div className="chart" ref={ref} onMouseLeave={() => setHover(null)}>
      {width > 0 && (
        <svg width={width} height={HEIGHT} role="img" aria-label={ariaLabel}>
          {ticks.map(t => (
            <g key={t}>
              <line className={t === 0 ? 'axis-line' : 'grid-line'} x1={PAD.left} x2={width - PAD.right} y1={y(t)} y2={y(t)} />
              <text className="tick" x={PAD.left - 10} y={y(t) + 4} textAnchor="end">{tickFormat(Number(t.toFixed(2)))}</text>
            </g>
          ))}
          {reference && (
            <g aria-hidden="true">
              <line className="ref-line" x1={PAD.left} x2={width - PAD.right} y1={y(reference.value)} y2={y(reference.value)} />
              <text className="ref-label" x={PAD.left - 10} y={y(reference.value) + 4} textAnchor="end">{reference.label}</text>
            </g>
          )}
          {runs.map((r, i) => {
            const cx = PAD.left + (i + offset) * slotW + slotW / 2
            const showLabel = i % labelEvery === 0 || i === runs.length - 1
            return (
              <g key={r.id} style={{ opacity: hover != null && hover !== i ? 0.4 : 1, transition: 'opacity 180ms ease' }}>
                {hover === i && (
                  <rect className="hover-bg" x={cx - slotW / 2} y={PAD.top} width={slotW} height={innerH} rx={4} />
                )}
                <g className="bar" style={{ animationDelay: `${i * 22}ms` }}>
                  {renderBar(r, cx - barW / 2, barW, y)}
                </g>
                {showLabel && <text className="tick" x={cx} y={HEIGHT - 8} textAnchor="middle">#{r.id}</text>}
                <rect
                  className="hit"
                  x={cx - slotW / 2} y={PAD.top} width={slotW} height={innerH + PAD.bottom}
                  onMouseEnter={() => { setHover(i); prefetchRoute(`/runs/${r.id}`) }}
                  onClick={() => navigate(`/runs/${r.id}`)}
                >
                  <title>{`Open run #${r.id}`}</title>
                </rect>
              </g>
            )
          })}
        </svg>
      )}
      {hovered && (
        <div className="tooltip" style={{ left: tipLeft, top: 8 }}>
          {renderTooltip(hovered)}
        </div>
      )}
    </div>
  )
}

/** Stacked bars: per-run test outcomes in the status palette. */
export function RunResultsChart({ runs }) {
  const max = Math.max(1, ...runs.map(r => SERIES.reduce((s, k) => s + (r[k.key] || 0), 0)))
  return (
    <RunBars
      runs={runs}
      max={max}
      tickFormat={t => t}
      ariaLabel="Test results per run, newest on the right"
      renderBar={(r, x, w, y) => {
        const segs = SERIES.map(s => ({ ...s, value: r[s.key] || 0 })).filter(s => s.value > 0)
        if (!segs.length) return <rect x={x} y={y(0) - 2} width={w} height={2} fill="var(--axis)" />
        let acc = 0
        return segs.map((s, si) => {
          const y0 = y(acc)
          acc += s.value
          const y1 = y(acc)
          const h = Math.max(y0 - y1 - (si > 0 ? 2 : 0), 0.5) // 2px gap between segments
          return si === segs.length - 1
            ? <path key={s.key} d={barPath(x, y1, w, h, 4)} fill={s.color} />
            : <rect key={s.key} x={x} y={y1} width={w} height={h} fill={s.color} />
        })
      }}
      renderTooltip={r => (
        <>
          <div className="tt-title">Run #{r.id} · {RUN_STATUS[r.status]?.label || r.status}</div>
          <div className="tt-sub">{formatDateTime(r.started_at)} · {r.scope_label || 'Full suite'}</div>
          {SERIES.map(s => (
            <div className="tt-row" key={s.key}>
              <span><i style={{ background: s.color }} />{s.label}</span>
              <b>{r[s.key] || 0}</b>
            </div>
          ))}
        </>
      )}
    />
  )
}

/** Single-series bars: run duration in seconds. */
export function DurationChart({ runs }) {
  const max = Math.max(0.5, ...runs.map(r => (r.duration_ms || 0) / 1000))
  return (
    <RunBars
      runs={runs}
      max={max}
      tickFormat={t => `${t}s`}
      ariaLabel="Run duration in seconds, newest on the right"
      renderBar={(r, x, w, y) => {
        const v = (r.duration_ms || 0) / 1000
        return <path d={barPath(x, y(v), w, y(0) - y(v), 4)} fill="var(--accent)" />
      }}
      renderTooltip={r => (
        <>
          <div className="tt-title">Run #{r.id}</div>
          <div className="tt-sub">{formatDateTime(r.started_at)}</div>
          <div className="tt-row">
            <span><i style={{ background: 'var(--accent)' }} />Duration</span>
            <b>{formatDuration(r.duration_ms)}</b>
          </div>
          <div className="tt-row"><span>Tests</span><b>{r.total}</b></div>
        </>
      )}
    />
  )
}

/** Single-series bars: Apex code coverage reached by each run, with the 75% deployment line. */
export function CoverageChart({ runs, threshold = 75 }) {
  return (
    <RunBars
      runs={runs}
      max={100}
      tickFormat={t => `${t}%`}
      ariaLabel={`Apex code coverage per run, newest on the right; ${threshold}% is needed to deploy`}
      reference={{ value: threshold, label: `${threshold}%` }}
      renderBar={(r, x, w, y) => {
        const v = r.coverage?.percent
        if (v == null) return <rect x={x} y={y(0) - 2} width={w} height={2} fill="var(--axis)" />
        return <path d={barPath(x, y(v), w, y(0) - y(v), 4)} fill="var(--accent)" />
      }}
      renderTooltip={r => (
        <>
          <div className="tt-title">Run #{r.id} · {RUN_STATUS[r.status]?.label || r.status}</div>
          <div className="tt-sub">{formatDateTime(r.started_at)} · {(r.scope_label || '').replace(/^Apex · /, '')}</div>
          <div className="tt-row">
            <span><i style={{ background: 'var(--accent)' }} />Coverage of the run</span>
            <b>{r.coverage?.percent != null ? `${r.coverage.percent}%` : '—'}</b>
          </div>
          <div className="tt-row"><span>Org-wide after it</span><b>{r.coverage?.org_wide != null ? `${r.coverage.org_wide}%` : '—'}</b></div>
          <div className="tt-row"><span>Tests passed</span><b>{r.passed} / {r.total}</b></div>
        </>
      )}
    />
  )
}
