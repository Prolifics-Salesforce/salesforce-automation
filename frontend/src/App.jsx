import { BrowserRouter, Link, Route, Routes } from 'react-router'
import { Compass, Loader } from 'lucide-react'
import { lazy, Suspense } from 'react'
import { PortalProvider, usePortal } from './context/PortalContext'
import Layout from './components/Layout'
import { EmptyState } from './components/ui'
import Login from './pages/Login'
import { Pages } from './lib/routes'

const ClerkShell = lazy(() => import('./components/ClerkShell'))

function NotFound() {
  return (
    <div className="card">
      <EmptyState icon={Compass} title="Page not found" action={<Link className="btn" to="/">Back to overview</Link>}>
        The page you are looking for does not exist.
      </EmptyState>
    </div>
  )
}

function Loading() {
  return (
    <div className="login-page" aria-busy="true">
      <Loader size={20} className="spin" aria-label="Loading" style={{ color: 'var(--ink-3)' }} />
    </div>
  )
}

function Gate() {
  const { session } = usePortal()

  if (!session) return <Loading />

  const content = session.auth_enabled && !session.authenticated ? <Login /> : <Portal />
  if (!session.clerk_publishable_key) return content

  // Clerk sign-in: each person has their own account.
  return (
    <Suspense fallback={<Loading />}>
      <ClerkShell publishableKey={session.clerk_publishable_key}>{content}</ClerkShell>
    </Suspense>
  )
}

function Portal() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Pages.Dashboard />} />
        <Route path="runs" element={<Pages.Runs />} />
        <Route path="runs/:id" element={<Pages.RunDetail />} />
        <Route path="tests" element={<Pages.Tests />} />
        <Route path="tests/new" element={<Pages.TestEditor />} />
        <Route path="tests/edit/:id" element={<Pages.TestEditor />} />
        <Route path="apex" element={<Pages.Apex />} />
        <Route path="automation" element={<Pages.Automation />} />
        <Route path="settings" element={<Pages.Settings />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  )
}

export default function App() {
  return (
    <BrowserRouter>
      <PortalProvider>
        <Gate />
      </PortalProvider>
    </BrowserRouter>
  )
}
