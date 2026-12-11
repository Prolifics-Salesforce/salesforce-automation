import { lazy, Suspense, useState } from 'react'
import { Check, Loader, LogIn } from 'lucide-react'
import { usePortal } from '../context/PortalContext'
import { api } from '../lib/api'
import { Alert } from '../components/ui'

const ClerkLogin = lazy(() => import('./ClerkLogin'))

export function Brand() {
  return (
    <div className="brand">
      <span className="brand-mark"><Check size={15} strokeWidth={3} aria-hidden="true" /></span>
      <span>TestHub <span className="brand-sub">/ Salesforce</span></span>
    </div>
  )
}

export default function Login() {
  const { session } = usePortal()
  if (!session?.clerk_publishable_key) return <PasswordLogin />
  return (
    <Suspense fallback={<div className="login-page" aria-busy="true"><Loader size={20} className="spin" aria-label="Loading" /></div>}>
      <ClerkLogin PasswordLogin={PasswordLogin} />
    </Suspense>
  )
}

export function PasswordLogin({ onBack, notice, passwordAllowed = true }) {
  const { refreshSession, refreshHealth, bumpData } = usePortal()
  const [password, setPassword] = useState('')
  const [name, setName] = useState(() => localStorage.getItem('testhub-name') || '')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(e) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      await api.login(password, name.trim())
      localStorage.setItem('testhub-name', name.trim())
      await refreshSession()
      refreshHealth()
      bumpData()
    } catch (err) {
      setError(err.status === 401 ? 'Incorrect password.' : err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="login-page">
      <div className="card login-card">
        <Brand />
        <h1>Sign in</h1>
        <p>Enter the portal password to continue. Your name is shown on the runs you start and the changes you make.</p>
        {notice && <Alert tone="warning">{notice}</Alert>}
        {error && <Alert tone="danger">{error}</Alert>}
        {passwordAllowed && <form onSubmit={submit}>
          <label className="field">
            Your name
            <input
              className="input"
              autoComplete="name"
              maxLength={60}
              placeholder="e.g. Priya"
              value={name}
              onChange={e => setName(e.target.value)}
            />
          </label>
          <label className="field">
            Password
            <input
              className="input"
              type="password"
              autoComplete="current-password"
              autoFocus={!!name}
              required
              value={password}
              onChange={e => setPassword(e.target.value)}
            />
          </label>
          <button className="btn primary" type="submit" disabled={busy || !password}>
            {busy ? <Loader size={15} className="spin" /> : <LogIn size={14} />} Sign in
          </button>
        </form>}
        {onBack && (
          <button className="btn ghost sm" style={{ marginTop: 14 }} onClick={onBack}>
            Back to sign-in with your account
          </button>
        )}
      </div>
    </div>
  )
}
