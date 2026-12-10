import { Link } from 'react-router'
import { X } from 'lucide-react'
import { usePortal } from '../context/PortalContext'

export default function Toasts() {
  const { toasts, dismissToast } = usePortal()
  return (
    <div className="toasts" aria-live="polite" aria-relevant="additions">
      {toasts.map(t => (
        <div key={t.id} className={`toast ${t.tone} ${t.leaving ? 'leaving' : ''}`} role={t.tone === 'error' ? 'alert' : 'status'}>
          <span className="toast-mark" aria-hidden="true" />
          <div className="toast-body">
            <div className="toast-title">{t.title}</div>
            {t.text && <div className="toast-text">{t.text}</div>}
            {t.runId && (
              <Link to={`/runs/${t.runId}`} onClick={() => dismissToast(t.id)}>Open run #{t.runId}</Link>
            )}
          </div>
          <button className="close" onClick={() => dismissToast(t.id)} aria-label="Dismiss notification">
            <X size={15} />
          </button>
        </div>
      ))}
    </div>
  )
}
