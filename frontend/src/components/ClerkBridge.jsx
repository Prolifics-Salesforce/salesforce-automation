import { useEffect, useState } from 'react'
import { useAuth, useClerk } from '@clerk/react'
import { Loader, RotateCw } from 'lucide-react'
import { usePortal } from '../context/PortalContext'
import { api } from '../lib/api'
import { connectClerk } from '../lib/clerkSession'
import { Alert } from './ui'
import { Brand } from '../pages/Login'

const LOAD_TIMEOUT_MS = 12000
const ROLE_CHECK_MS = 60000

// Keep the session object when nothing that matters changed (no re-render).
const sameSession = (a, b) => a && b && a.authenticated === b.authenticated
  && a.role === b.role && a.can_manage === b.can_manage && a.name === b.name

// Lets the API client use the Clerk session, re-reads the portal session
// whenever someone signs in or out, and keeps the role current while they
// stay signed in (an admin removed in Clerk loses admin buttons within a minute).
export default function ClerkBridge({ children }) {
  const { isLoaded, isSignedIn, userId, getToken } = useAuth()
  const clerk = useClerk()
  const { refreshSession, setSession, refreshHealth, bumpData } = usePortal()
  const [ready, setReady] = useState(false)
  const [timedOut, setTimedOut] = useState(false)

  // Clerk's script comes from Clerk's servers; don't wait forever for it.
  useEffect(() => {
    if (isLoaded) return undefined
    const timer = setTimeout(() => setTimedOut(true), LOAD_TIMEOUT_MS)
    return () => clearTimeout(timer)
  }, [isLoaded])

  useEffect(() => {
    if (!isLoaded) return undefined
    let cancelled = false
    connectClerk({
      getToken: isSignedIn ? () => getToken() : async () => null,
      signOut: () => clerk.signOut(),
    })
    // Signing in is recorded in the activity log by /auth/signed-in.
    const load = isSignedIn
      ? api.clerkSignedIn().then(setSession).catch(() => refreshSession())
      : refreshSession()
    Promise.resolve(load).finally(() => {
      if (cancelled) return
      setReady(true)
      if (isSignedIn) { refreshHealth(); bumpData() }
    })
    return () => { cancelled = true }
    // Only when the signed-in user changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isLoaded, isSignedIn, userId])

  // Follow role changes made in Clerk while the page stays open.
  useEffect(() => {
    if (!isLoaded || !isSignedIn) return undefined
    const check = () => api.session()
      .then(next => setSession(prev => (sameSession(prev, next) ? prev : next)))
      .catch(() => {})
    const timer = setInterval(check, ROLE_CHECK_MS)
    const onFocus = () => { if (document.visibilityState === 'visible') check() }
    document.addEventListener('visibilitychange', onFocus)
    return () => {
      clearInterval(timer)
      document.removeEventListener('visibilitychange', onFocus)
    }
  }, [isLoaded, isSignedIn, setSession])

  if (!ready && timedOut) {
    return (
      <div className="login-page">
        <div className="card login-card">
          <Brand />
          <h1>Sign-in could not load</h1>
          <Alert tone="warning">
            The sign-in service did not respond. Check your connection and try again. If it keeps
            happening, a TestHub admin should check the Clerk settings.
          </Alert>
          <button className="btn primary" style={{ marginTop: 16 }} onClick={() => window.location.reload()}>
            <RotateCw size={14} /> Try again
          </button>
        </div>
      </div>
    )
  }
  if (!ready) {
    return (
      <div className="login-page" aria-busy="true">
        <Loader size={20} className="spin" aria-label="Loading" style={{ color: 'var(--ink-3)' }} />
      </div>
    )
  }
  return children
}
