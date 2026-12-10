import { Link } from 'react-router'
import { CircleAlert, CircleCheck, Info, TriangleAlert, X } from 'lucide-react'
import { usePortal } from '../context/PortalContext'

const ICONS = {
  success: [CircleCheck, 'var(--mark-passed)'],
  error: [CircleAlert, 'var(--mark-failed)'],
  warning: [TriangleAlert, 'var(--skipped-text)'],
  info: [Info, 'var(--primary)'],
}

export default function Toasts() {
  const { toasts, dismissToast } = usePortal()
  return (
    <div className="toasts" aria-live="polite" aria-relevant="additions">
      {toasts.map(t => {
        const [Icon, color] = ICONS[t.tone] || ICONS.info
        return (
          <div key={t.id} className={`toast ${t.tone}`} role={t.tone === 'error' ? 'alert' : 'status'}>
            <Icon size={18} color={color} aria-hidden="true" />
            <div className="toast-body">
              <div className="toast-title">{t.title}</div>
              {t.text && <div className="toast-text">{t.text}</div>}
              {t.runId && (
                <Link to={`/runs/${t.runId}`} onClick={() => dismissToast(t.id)}>View run #{t.runId} →</Link>
              )}
            </div>
            <button className="close" onClick={() => dismissToast(t.id)} aria-label="Dismiss notification">
              <X size={15} />
            </button>
          </div>
        )
      })}
    </div>
  )
}
