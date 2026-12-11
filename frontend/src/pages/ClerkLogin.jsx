import { useState } from 'react'
import { KeyRound, LogOut } from 'lucide-react'
import { SignIn, useAuth, useClerk, useUser } from '@clerk/react'
import { usePortal } from '../context/PortalContext'
import { Brand } from './Login'

// Each person signs in with their own Clerk account.
export default function ClerkLogin({ PasswordLogin }) {
  const { session } = usePortal()
  const { isSignedIn } = useAuth()
  const { user } = useUser()
  const clerk = useClerk()
  const [usePassword, setUsePassword] = useState(false)

  if (usePassword) return <PasswordLogin onBack={() => setUsePassword(false)} />

  if (isSignedIn) {
    // Signed in to Clerk, but the portal did not accept the account.
    const email = user?.primaryEmailAddress?.emailAddress
    return (
      <div className="login-page">
        <div className="card login-card">
          <Brand />
          <h1>No access yet</h1>
          <p>
            You are signed in{email ? <> as <strong>{email}</strong></> : ''}, but this account
            does not have access to TestHub. Ask a TestHub admin to give you access, or sign in
            with another account.
          </p>
          <button className="btn" onClick={() => clerk.signOut()}>
            <LogOut size={14} /> Sign out
          </button>
        </div>
      </div>
    )
  }

  return (
    <div className="login-page">
      <div className="login-clerk">
        <Brand />
        <SignIn routing="hash" />
        {session?.password_login && (
          <button className="btn ghost sm" onClick={() => setUsePassword(true)}>
            <KeyRound size={13} /> Sign in with the portal password instead
          </button>
        )}
      </div>
    </div>
  )
}
