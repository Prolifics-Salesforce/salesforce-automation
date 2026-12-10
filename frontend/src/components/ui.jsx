import { useEffect, useRef } from 'react'
import { X } from 'lucide-react'
import { TEST_OUTCOME } from '../lib/status'

export function Card({ title, sub, actions, children, flush, className = '', id }) {
  return (
    <section className={`card ${className}`} id={id} aria-label={typeof title === 'string' ? title : undefined}>
      {(title || actions) && (
        <header className="card-head">
          <div>
            {title && <h2>{title}</h2>}
            {sub && <div className="sub">{sub}</div>}
          </div>
          {actions && <div className="actions" style={{ display: 'flex', gap: 8 }}>{actions}</div>}
        </header>
      )}
      <div className={`card-body ${flush ? 'flush' : ''}`}>{children}</div>
    </section>
  )
}

export function Kpi({ icon: Icon, label, value, unit, foot, loading }) {
  return (
    <div className="card kpi">
      <div className="kpi-label">{Icon && <Icon size={15} aria-hidden="true" />}{label}</div>
      {loading
        ? <div className="skeleton" style={{ height: 34, width: '55%', marginTop: 8 }} />
        : <div className="kpi-value">{value}{unit && value !== '—' && <span className="unit">{unit}</span>}</div>}
      {foot && <div className="kpi-foot">{foot}</div>}
    </div>
  )
}

export function EmptyState({ icon: Icon, title, children, action }) {
  return (
    <div className="empty">
      {Icon && <Icon size={28} aria-hidden="true" />}
      {title && <h3>{title}</h3>}
      {children && <p>{children}</p>}
      {action}
    </div>
  )
}

export function SkeletonRows({ rows = 4, height = 18 }) {
  return (
    <div style={{ padding: 18, display: 'flex', flexDirection: 'column', gap: 12 }} aria-busy="true" aria-label="Loading">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="skeleton" style={{ height, width: `${90 - i * 8}%` }} />
      ))}
    </div>
  )
}

export function Alert({ tone = 'info', icon: Icon, children }) {
  return (
    <div className={`alert ${tone}`} role={tone === 'danger' ? 'alert' : 'status'}>
      {Icon && <Icon size={16} aria-hidden="true" />}
      <div>{children}</div>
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
      {parts.filter(([, n]) => n > 0).map(([k, n]) => (
        <span key={k} className={k} style={{ width: `${(n / total) * 100}%` }} />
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
  return (
    <div className="segmented" role="group" aria-label={label}>
      {options.map(o => (
        <button
          key={o.value}
          type="button"
          aria-pressed={value === o.value}
          onClick={() => onChange(o.value)}
        >
          {o.label}
          {o.count != null && <span className="count">{o.count}</span>}
        </button>
      ))}
    </div>
  )
}

export function Modal({ title, onClose, children, footer, width }) {
  const ref = useRef(null)

  useEffect(() => {
    const previous = document.activeElement
    const node = ref.current
    const focusable = () => node.querySelectorAll(
      'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea, [href], [tabindex]:not([tabindex="-1"])'
    )
    focusable()[0]?.focus()

    const onKey = e => {
      if (e.key === 'Escape') onClose()
      if (e.key === 'Tab') {
        const items = Array.from(focusable())
        if (!items.length) return
        const first = items[0]
        const last = items[items.length - 1]
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus() }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus() }
      }
    }
    document.addEventListener('keydown', onKey)
    document.body.style.overflow = 'hidden'
    return () => {
      document.removeEventListener('keydown', onKey)
      document.body.style.overflow = ''
      previous?.focus?.()
    }
  }, [onClose])

  return (
    <div className="modal-backdrop" onMouseDown={e => { if (e.target === e.currentTarget) onClose() }}>
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="modal-title" ref={ref} style={width ? { maxWidth: width } : undefined}>
        <div className="modal-head">
          <h2 id="modal-title">{title}</h2>
          <button className="btn ghost sm icon" onClick={onClose} aria-label="Close dialog"><X size={16} /></button>
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-foot">{footer}</div>}
      </div>
    </div>
  )
}
