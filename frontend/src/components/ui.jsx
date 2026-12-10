import { useEffect, useRef, useState } from 'react'
import { X } from 'lucide-react'
import { TEST_OUTCOME } from '../lib/status'
import { reducedMotion, useDialog, useExit, useIndicator } from '../lib/hooks'

export function Card({ title, sub, actions, children, flush, ruled, className = '', id }) {
  return (
    <section className={`card ${className}`} id={id} aria-label={typeof title === 'string' ? title : undefined}>
      {(title || actions) && (
        <header className={`card-head ${ruled ? 'ruled' : ''}`}>
          <div style={{ minWidth: 0 }}>
            {title && <h2>{title}</h2>}
            {sub && <div className="sub">{sub}</div>}
          </div>
          {actions && <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexShrink: 0 }}>{actions}</div>}
        </header>
      )}
      <div className={`card-body ${flush ? 'flush' : ''}`}>{children}</div>
    </section>
  )
}

/** Animates a number from its previous value (0 on first mount). */
export function CountUp({ value, decimals = 0, suffix, duration = 800 }) {
  const [shown, setShown] = useState(0)
  const from = useRef(0)

  useEffect(() => {
    if (value == null || Number.isNaN(value)) return undefined
    const start = performance.now()
    const a = from.current
    let raf
    const tick = now => {
      const p = reducedMotion() ? 1 : Math.min(1, (now - start) / duration)
      const eased = 1 - (1 - p) ** 4
      setShown(a + (value - a) * eased)
      if (p < 1) raf = requestAnimationFrame(tick)
      else from.current = value
    }
    raf = requestAnimationFrame(tick)
    return () => { cancelAnimationFrame(raf); from.current = value }
  }, [value, duration])

  if (value == null || Number.isNaN(value)) return '—'
  return (
    <span aria-label={`${value.toFixed(decimals)}${suffix || ''}`}>
      <span aria-hidden="true">{shown.toFixed(decimals)}</span>
      {suffix && <small aria-hidden="true">{suffix}</small>}
    </span>
  )
}

export function EmptyState({ icon: Icon, title, children, action }) {
  return (
    <div className="empty">
      {Icon && <div className="empty-icon"><Icon size={20} aria-hidden="true" /></div>}
      {title && <h3>{title}</h3>}
      {children && <p>{children}</p>}
      {action}
    </div>
  )
}

export function SkeletonRows({ rows = 4, height = 14 }) {
  return (
    <div style={{ padding: 20, display: 'flex', flexDirection: 'column', gap: 14 }} aria-busy="true" aria-label="Loading">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="skeleton" style={{ height, width: `${92 - i * 9}%`, animationDelay: `${i * 90}ms` }} />
      ))}
    </div>
  )
}

export function Alert({ tone = 'info', icon: Icon, children }) {
  return (
    <div className={`alert ${tone}`} role={tone === 'danger' ? 'alert' : 'status'}>
      {Icon && <span className="alert-icon"><Icon size={14} aria-hidden="true" /></span>}
      <div className="alert-body">{children}</div>
    </div>
  )
}

export function ResultBar({ passed = 0, failed = 0, errors = 0, skipped = 0, large }) {
  const total = passed + failed + errors + skipped
  const label = `${passed} passed, ${failed} failed, ${errors} errors, ${skipped} skipped`
  if (!total) return <div className={`result-bar ${large ? 'lg' : ''}`} role="img" aria-label="No results" />
  const parts = [['passed', passed], ['failed', failed], ['error', errors], ['skipped', skipped]]
  return (
    <div className={`result-bar ${large ? 'lg' : ''}`} role="img" aria-label={label} title={label}>
      {parts.filter(([, n]) => n > 0).map(([k, n], i) => (
        <span key={k} className={k} style={{ width: `${(n / total) * 100}%`, animationDelay: `${i * 80}ms` }} />
      ))}
    </div>
  )
}

export function HistoryDots({ history = [], size = 10 }) {
  const slots = [...Array(Math.max(0, size - history.length)).fill(null), ...history.slice(-size)]
  const label = history.length
    ? `Last ${history.length} results, oldest first: ${history.map(h => TEST_OUTCOME[h]?.label || h).join(', ')}`
    : 'No history yet'
  return (
    <span className="history-dots" role="img" aria-label={label} title={label}>
      {slots.map((h, i) => <span key={i} className={h || ''} />)}
    </span>
  )
}

export function Segmented({ options, value, onChange, label }) {
  const [ref, thumb] = useIndicator(value + options.map(o => o.count).join())
  return (
    <div className="segmented" role="group" aria-label={label} ref={ref}>
      <span className="seg-thumb" style={thumb} aria-hidden="true" />
      {options.map(o => (
        <button
          key={o.value}
          type="button"
          aria-pressed={value === o.value}
          data-active={value === o.value}
          onClick={() => onChange(o.value)}
        >
          {o.label}
          {o.count != null && <span className="count">{o.count}</span>}
        </button>
      ))}
    </div>
  )
}

export function Tabs({ items, value, onChange, label, children }) {
  const [ref, line] = useIndicator(value)
  return (
    <div className="tabs" role="tablist" aria-label={label} ref={ref}>
      {items.map(t => (
        <button
          key={t.value}
          role="tab"
          aria-selected={value === t.value}
          data-active={value === t.value}
          onClick={() => onChange(t.value)}
        >
          {t.icon && <t.icon size={14} aria-hidden="true" />}{t.label}
        </button>
      ))}
      <span className="tab-line" style={line} aria-hidden="true" />
      {children}
    </div>
  )
}

export function Modal({ title, onClose, children, footer, width }) {
  const ref = useRef(null)
  const [closing, close] = useExit(onClose)
  useDialog(ref, close)

  return (
    <div className={`overlay ${closing ? 'closing' : ''}`} onMouseDown={e => { if (e.target === e.currentTarget) close() }}>
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="modal-title" ref={ref} style={width ? { maxWidth: width } : undefined}>
        <div className="modal-head">
          <h2 id="modal-title">{title}</h2>
          <button className="btn ghost sm icon" onClick={close} aria-label="Close dialog"><X size={16} /></button>
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-foot">{footer}</div>}
      </div>
    </div>
  )
}
