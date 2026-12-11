import { useEffect, useState } from 'react'
import { useAuth, useClerk } from '@clerk/react'
import { Loader } from 'lucide-react'
import { usePortal } from '../context/PortalContext'
import { connectClerk } from '../lib/clerkSession'
import { PasswordLogin } from '../pages/Login'

const LOAD_TIMEOUT_MS = 12000

// Lets the API client use the Clerk session, and re-reads the portal session
// whenever someone signs in or out with Clerk.
export default function ClerkBridge({ children }) {
  const { isLoaded, isSignedIn, userId, getToken } = useAuth()
  const clerk = useClerk()
  const { session, refreshSession, refreshHealth, bumpData } = usePortal()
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
    Promise.resolve(refreshSession()).finally(() => {
      if (cancelled) return
      setReady(true)
      if (isSignedIn) { refreshHealth(); bumpData() }
    })
    return () => { cancelled = true }
    // Only when the signed-in user changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isLoaded, isSignedIn, userId])

  if (!ready && timedOut) {
    if (session?.authenticated) return children
    return (
      <PasswordLogin
        notice={`Sign-in with your account could not load. Check your connection and reload the page; if it keeps happening, a TestHub admin should check the Clerk settings.${session?.password_login ? ' You can sign in with the portal password meanwhile.' : ''}`}
        passwordAllowed={!!session?.password_login}
      />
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
