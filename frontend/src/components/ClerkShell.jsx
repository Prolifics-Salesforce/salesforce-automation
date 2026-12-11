import { ClerkProvider } from '@clerk/react'
import ClerkBridge from './ClerkBridge'

// Loaded only when the portal uses Clerk sign-in.
export default function ClerkShell({ publishableKey, children }) {
  return (
    <ClerkProvider publishableKey={publishableKey} afterSignOutUrl="/">
      <ClerkBridge>{children}</ClerkBridge>
    </ClerkProvider>
  )
}
