import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import { formatDateTime, formatDuration } from '../lib/format'
import { RUN_STATUS, SERIES } from '../lib/status'

function useWidth() {
  const ref = useRef(null)
  const [width, setWidth] = useState(0)
  useEffect(() => {
    if (!ref.current) return
    const ro = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width))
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

/** Bar path with the top end rounded (data end), flat on the baseline. */
function barPath(x, y, w, h, r) {
  if (h <= 0) return ''
  const rr = Math.min(r, w / 2, h)
  return `M${x},${y + h}V${y + rr}Q${x},${y} ${x + rr},${y}H${x + w - rr}Q${x + w},${y} ${x + w},${y + rr}V${y + h}Z`
}

const PAD = { top: 12, right: 8, bottom: 26, left: 36 }
const HEIGHT = 220
const MIN_SLOTS = 12

function Tooltip({ x, chartWidth, children }) {
  const left = Math.min(Math.max(x - 90, 0), Math.max(chartWidth - 200, 0))
  return <div className="tooltip" style={{ left, top: 4 }}>{children}</div>
}

export function Legend({ items }) {
  return (
    <div className="legend" aria-hidden="true">
      {items.map(i => (
        <span key={i.label}><i style={{ background: i.color }} />{i.label}</span>
      ))}
    </div>
  )
}

/** Stacked bars: per-run test outcomes (status palette). */
export function RunResultsChart({ runs }) {
  const [ref, width] = useWidth()
  const [hover, setHover] = useState(null)
  const navigate = useNavigate()

  const slots = Math.max(runs.length, MIN_SLOTS)
  const innerW = Math.max(width - PAD.left - PAD.right, 0)
  const innerH = HEIGHT - PAD.top - PAD.bottom
  const slotW = innerW / slots
  const barW = Math.max(Math.min(slotW * 0.6, 28), 3)
  const maxTotal = niceMax(Math.max(1, ...runs.map(r => SERIES.reduce((s, k) => s + (r[k.key] || 0), 0))))
  const y = v => PAD.top + innerH - (v / maxTotal) * innerH
  const ticks = [0, maxTotal / 2, maxTotal]
  const offset = slots - runs.length // right-align: newest run on the right

  return (
    <div className="chart" ref={ref}>
      {width > 0 && (
        <svg width={width} height={HEIGHT} role="img" aria-label="Test results per run, newest on the right">
          {ticks.map(t => (
            <g key={t}>
              <line className={t === 0 ? 'axis-line' : 'grid-line'} x1={PAD.left} x2={width - PAD.right} y1={y(t)} y2={y(t)} />
              <text className="tick" x={PAD.left - 8} y={y(t) + 4} textAnchor="end">{Number(t.toFixed(2))}</text>
            </g>
          ))}
          {runs.map((r, i) => {
            const cx = PAD.left + (i + offset) * slotW + slotW / 2
            const x = cx - barW / 2
            const segs = SERIES.map(s => ({ ...s, value: r[s.key] || 0 })).filter(s => s.value > 0)
            let acc = 0
            const showLabel = runs.length <= 12 || i % Math.ceil(runs.length / 12) === 0 || i === runs.length - 1
            return (
              <g key={r.id}>
                {hover?.index === i && (
                  <rect className="hover-bg" x={cx - slotW / 2} y={PAD.top} width={slotW} height={innerH} />
                )}
                {segs.map((s, si) => {
                  const y0 = y(acc)
                  acc += s.value
                  const y1 = y(acc)
                  const isTop = si === segs.length - 1
                  // 2px surface gap between stacked segments
                  const h = Math.max(y0 - y1 - (si > 0 ? 2 : 0), 0.5)
                  return isTop
                    ? <path key={s.key} d={barPath(x, y1, barW, h, 4)} fill={s.color} />
                    : <rect key={s.key} x={x} y={y1} width={barW} height={h} fill={s.color} />
                })}
                {!segs.length && (
                  <rect x={x} y={y(0) - 2} width={barW} height={2} fill="var(--axis)" />
                )}
                {showLabel && (
                  <text className="tick" x={cx} y={HEIGHT - 8} textAnchor="middle">#{r.id}</text>
                )}
                <rect
                  className="hit"
                  x={cx - slotW / 2} y={PAD.top} width={slotW} height={innerH + PAD.bottom}
                  onMouseEnter={() => setHover({ index: i, x: cx })}
                  onMouseLeave={() => setHover(null)}
                  onClick={() => navigate(`/runs/${r.id}`)}
                >
                  <title>{`Run #${r.id}`}</title>
                </rect>
              </g>
            )
          })}
        </svg>
      )}
      {hover && runs[hover.index] && (() => {
        const r = runs[hover.index]
        return (
          <Tooltip x={hover.x} chartWidth={width}>
            <div className="tt-title">Run #{r.id} · {RUN_STATUS[r.status]?.label || r.status}</div>
            <div className="tt-sub">{formatDateTime(r.started_at)} · {r.scope_label || 'Full suite'}</div>
            {SERIES.map(s => (
              <div className="tt-row" key={s.key}>
                <span><i style={{ background: s.color }} />{s.label}</span>
                <b>{r[s.key] || 0}</b>
              </div>
            ))}
          </Tooltip>
        )
      })()}
    </div>
  )
}

/** Single-series bars: run duration. */
export function DurationChart({ runs }) {
  const [ref, width] = useWidth()
  const [hover, setHover] = useState(null)
  const navigate = useNavigate()

  const slots = Math.max(runs.length, MIN_SLOTS)
  const innerW = Math.max(width - PAD.left - PAD.right, 0)
  const innerH = HEIGHT - PAD.top - PAD.bottom
  const slotW = innerW / slots
  const barW = Math.max(Math.min(slotW * 0.6, 28), 3)
  const maxS = niceMax(Math.max(1, ...runs.map(r => (r.duration_ms || 0) / 1000)))
  const y = v => PAD.top + innerH - (v / maxS) * innerH
  const ticks = [0, maxS / 2, maxS]
  const offset = slots - runs.length

  return (
    <div className="chart" ref={ref}>
      {width > 0 && (
        <svg width={width} height={HEIGHT} role="img" aria-label="Run duration in seconds, newest on the right">
          {ticks.map(t => (
            <g key={t}>
              <line className={t === 0 ? 'axis-line' : 'grid-line'} x1={PAD.left} x2={width - PAD.right} y1={y(t)} y2={y(t)} />
              <text className="tick" x={PAD.left - 8} y={y(t) + 4} textAnchor="end">{`${Number(t.toFixed(2))}s`}</text>
            </g>
          ))}
          {runs.map((r, i) => {
            const cx = PAD.left + (i + offset) * slotW + slotW / 2
            const v = (r.duration_ms || 0) / 1000
            const showLabel = runs.length <= 12 || i % Math.ceil(runs.length / 12) === 0 || i === runs.length - 1
            return (
              <g key={r.id}>
                {hover?.index === i && (
                  <rect className="hover-bg" x={cx - slotW / 2} y={PAD.top} width={slotW} height={innerH} />
                )}
                <path d={barPath(cx - barW / 2, y(v), barW, y(0) - y(v), 4)} fill="var(--mark-series)" />
                {showLabel && <text className="tick" x={cx} y={HEIGHT - 8} textAnchor="middle">#{r.id}</text>}
                <rect
                  className="hit"
                  x={cx - slotW / 2} y={PAD.top} width={slotW} height={innerH + PAD.bottom}
                  onMouseEnter={() => setHover({ index: i, x: cx })}
                  onMouseLeave={() => setHover(null)}
                  onClick={() => navigate(`/runs/${r.id}`)}
                >
                  <title>{`Run #${r.id}`}</title>
                </rect>
              </g>
            )
          })}
        </svg>
      )}
      {hover && runs[hover.index] && (() => {
        const r = runs[hover.index]
        return (
          <Tooltip x={hover.x} chartWidth={width}>
            <div className="tt-title">Run #{r.id}</div>
            <div className="tt-sub">{formatDateTime(r.started_at)}</div>
            <div className="tt-row">
              <span><i style={{ background: 'var(--mark-series)' }} />Duration</span>
              <b>{formatDuration(r.duration_ms)}</b>
            </div>
            <div className="tt-row"><span>Tests</span><b>{r.total}</b></div>
          </Tooltip>
        )
      })()}
    </div>
  )
}
