import { BrowserRouter, Link, Route, Routes } from 'react-router'
import { Compass, Loader } from 'lucide-react'
import { PortalProvider, usePortal } from './context/PortalContext'
import Layout from './components/Layout'
import { EmptyState } from './components/ui'
import Dashboard from './pages/Dashboard'
import Login from './pages/Login'
import RunDetail from './pages/RunDetail'
import Runs from './pages/Runs'
import Settings from './pages/Settings'
import Tests from './pages/Tests'

function NotFound() {
  return (
    <div className="card">
      <EmptyState icon={Compass} title="Page not found" action={<Link className="btn" to="/">Go to dashboard</Link>}>
        The page you are looking for does not exist.
      </EmptyState>
    </div>
  )
}

function Gate() {
  const { session } = usePortal()

  if (!session) {
    return (
      <div className="login-page" aria-busy="true">
        <Loader size={22} className="spin" aria-label="Loading" />
      </div>
    )
  }

  if (session.auth_enabled && !session.authenticated) return <Login />

  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Dashboard />} />
        <Route path="runs" element={<Runs />} />
        <Route path="runs/:id" element={<RunDetail />} />
        <Route path="tests" element={<Tests />} />
        <Route path="settings" element={<Settings />} />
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
