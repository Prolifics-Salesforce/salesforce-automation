import { CircleCheck, CircleX, Cloud, Database, KeyRound, Server, ShieldAlert, ShieldCheck, TriangleAlert } from 'lucide-react'
import { useApi } from '../context/PortalContext'
import { api } from '../lib/api'
import { Alert, Card, SkeletonRows } from '../components/ui'

function Check({ ok, okText, badText, warn }) {
  if (ok) return <span className="badge passed"><CircleCheck size={13} aria-hidden="true" />{okText}</span>
  return (
    <span className={`badge ${warn ? 'skipped' : 'failed'}`}>
      {warn ? <TriangleAlert size={13} aria-hidden="true" /> : <CircleX size={13} aria-hidden="true" />}{badText}
    </span>
  )
}

export default function Settings() {
  const config = useApi(() => api.config(), [])
  const c = config.data

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Environment</h1>
          <p>Connection and runtime details for this portal. Secrets are never shown.</p>
        </div>
      </div>

      {config.error && <Alert tone="danger">Could not load configuration: {config.error.message}</Alert>}

      {config.loading && !c ? <Card><SkeletonRows rows={8} /></Card> : c && (
        <>
          {!c.salesforce.configured && (
            <Alert tone="warning" icon={TriangleAlert}>
              <strong>Salesforce credentials are missing.</strong> Fill in <code>SF_CLIENT_ID</code>,{' '}
              <code>SF_CLIENT_SECRET</code>, <code>SF_LOGIN_URL</code> and <code>SF_API_VERSION</code> in your
              local <code>.env</code>, then run <code>scripts\push-env-to-vercel.ps1</code> to copy them to Vercel and redeploy.
            </Alert>
          )}

          <div className="grid halves">
            <Card title={<span style={{ display: 'inline-flex', gap: 8, alignItems: 'center' }}><Cloud size={16} /> Salesforce</span>} flush>
              <dl className="kv">
                <dt>Status</dt>
                <dd><Check ok={c.salesforce.configured} okText="Configured" badText="Not configured" warn /></dd>
                <dt>Org host</dt><dd className="mono">{c.salesforce.login_host || '—'}</dd>
                <dt>Org type</dt><dd>{c.salesforce.org_type}</dd>
                <dt>API version</dt><dd className="mono">{c.salesforce.api_version}</dd>
                <dt>Request timeout</dt><dd>{c.salesforce.timeout_s} s</dd>
                <dt>Auth flow</dt><dd>OAuth 2.0 Client Credentials</dd>
              </dl>
            </Card>

            <Card title={<span style={{ display: 'inline-flex', gap: 8, alignItems: 'center' }}><Database size={16} /> Database</span>} flush>
              <dl className="kv">
                <dt>Status</dt>
                <dd>
                  <Check
                    ok={c.database.status === 'connected'}
                    okText="Connected"
                    badText={c.database.status === 'not_configured' ? 'Not configured' : 'Error'}
                    warn={c.database.status === 'not_configured'}
                  />
                </dd>
                <dt>Provider</dt><dd>{c.database.provider || '—'}</dd>
                <dt>Stores</dt><dd>Runs, per-test results, tracebacks, console output</dd>
              </dl>
            </Card>

            <Card title={<span style={{ display: 'inline-flex', gap: 8, alignItems: 'center' }}><Server size={16} /> Runtime</span>} flush>
              <dl className="kv">
                <dt>Platform</dt><dd>{c.runtime.platform}{c.runtime.region ? ` · ${c.runtime.region}` : ''}</dd>
                <dt>Python</dt><dd className="mono">{c.runtime.python}</dd>
                <dt>Run time limit</dt><dd>{c.runtime.run_timeout_s} s per run</dd>
                <dt>Environment label</dt><dd style={{ textTransform: 'uppercase' }}>{c.environment}</dd>
                <dt>Portal version</dt><dd className="mono">v{c.app_version}</dd>
                <dt>API docs</dt><dd><a href="/api/docs" target="_blank" rel="noreferrer">/api/docs</a></dd>
              </dl>
            </Card>

            <Card title={<span style={{ display: 'inline-flex', gap: 8, alignItems: 'center' }}><KeyRound size={16} /> Access</span>} flush>
              <dl className="kv">
                <dt>Portal sign-in</dt>
                <dd>
                  {c.auth_enabled
                    ? <span className="badge passed"><ShieldCheck size={13} aria-hidden="true" />Password protected</span>
                    : <span className="badge skipped"><ShieldAlert size={13} aria-hidden="true" />Open to anyone with the link</span>}
                </dd>
                <dt>How to enable</dt>
                <dd style={{ display: 'block', fontWeight: 400, color: 'var(--text-2)' }}>
                  Set a <code>PORTAL_PASSWORD</code> environment variable on Vercel and redeploy. Everyone then signs
                  in with that password; sessions last 12 hours.
                </dd>
              </dl>
            </Card>
          </div>
        </>
      )}
    </>
  )
}
