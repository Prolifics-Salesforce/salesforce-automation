import { useState } from 'react'
import {
  CircleCheck, CircleX, Cloud, Database, Eye, EyeOff, KeyRound, Loader, LogIn, Workflow,
  Eraser, Lock, Pencil, Plug, Plus, Server, ShieldAlert, ShieldCheck, Star, Trash2, TriangleAlert,
} from 'lucide-react'
import { useData, usePortal } from '../context/PortalContext'
import { api } from '../lib/api'
import { fetchQuery, Q } from '../lib/query'
import { relativeTime } from '../lib/format'
import { Alert, Card, EmptyState, Modal, SkeletonRows } from '../components/ui'
import ServiceNowInstances from '../components/ServiceNowInstances'

function Check({ ok, okText, badText, warn }) {
  if (ok) return <span className="badge passed"><CircleCheck size={13} aria-hidden="true" />{okText}</span>
  return (
    <span className={`badge ${warn ? 'skipped' : 'failed'}`}>
      {warn ? <TriangleAlert size={13} aria-hidden="true" /> : <CircleX size={13} aria-hidden="true" />}{badText}
    </span>
  )
}

function Title({ icon: Icon, children }) {
  return <span style={{ display: 'inline-flex', gap: 8, alignItems: 'center' }}><Icon size={15} aria-hidden="true" />{children}</span>
}

const EMPTY_FORM = {
  name: '', login_url: '', api_version: 'v68.0', client_id: '', client_secret: '', environment: '', is_default: false,
}

function CheckResult({ result }) {
  if (!result) return null
  return (
    <div className={`check-result ${result.ok ? 'ok' : 'bad'}`} role="status">
      {result.ok ? <CircleCheck size={15} aria-hidden="true" /> : <CircleX size={15} aria-hidden="true" />}
      <span>{result.message || result.error}</span>
    </div>
  )
}

function ConnectionForm({ initial, onClose, onSaved }) {
  const editing = !!initial
  const { notify } = usePortal()
  const [form, setForm] = useState(() => (editing
    ? { ...EMPTY_FORM, ...initial, client_secret: '', environment: initial.environment || '' }
    : EMPTY_FORM))
  const [showSecret, setShowSecret] = useState(false)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [check, setCheck] = useState(null)

  const set = key => e => {
    const value = e.target.type === 'checkbox' ? e.target.checked : e.target.value
    setForm(f => ({ ...f, [key]: value }))
    setCheck(null)
  }

  const body = () => {
    const b = {
      name: form.name, login_url: form.login_url, api_version: form.api_version,
      client_id: form.client_id, environment: form.environment, is_default: form.is_default,
    }
    if (form.client_secret) b.client_secret = form.client_secret
    return b
  }

  async function test() {
    setBusy('test'); setError(''); setCheck(null)
    try {
      setCheck(await api.checkDraft(body(), editing ? initial.id : undefined))
    } catch (e) {
      setCheck({ ok: false, message: e.message })
    } finally {
      setBusy('')
    }
  }

  async function save(e) {
    e.preventDefault()
    setBusy('save'); setError('')
    try {
      const saved = editing ? await api.updateConnection(initial.id, body()) : await api.createConnection(body())
      notify({ tone: 'success', title: editing ? 'Connection updated' : 'Connection added', text: saved.name, duration: 3500 })
      onSaved()
      onClose()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy('')
    }
  }

  return (
    <Modal
      title={editing ? `Edit ${initial.name}` : 'Add Salesforce org'}
      onClose={onClose}
      width={620}
      footer={(
        <>
          <button type="button" className="btn" onClick={test} disabled={!!busy}>
            {busy === 'test' ? <Loader size={14} className="spin" /> : <Plug size={14} />} Test connection
          </button>
          <div style={{ display: 'flex', gap: 8 }}>
            <button type="button" className="btn" onClick={onClose}>Cancel</button>
            <button type="submit" form="connection-form" className="btn primary" disabled={!!busy}>
              {busy === 'save' && <Loader size={14} className="spin" />} {editing ? 'Save changes' : 'Add org'}
            </button>
          </div>
        </>
      )}
    >
      <form id="connection-form" className="form-grid" onSubmit={save}>
        <label className="field">
          Name
          <input className="input" required value={form.name} onChange={set('name')} placeholder="QA sandbox" maxLength={60} autoFocus />
        </label>
        <label className="field">
          Environment label <span className="hint">Shown on runs, e.g. dev, qa, uat</span>
          <input className="input" value={form.environment} onChange={set('environment')} placeholder="qa" maxLength={20} />
        </label>
        <label className="field span-2">
          My Domain URL
          <input className="input mono" required value={form.login_url} onChange={set('login_url')} placeholder="https://yourcompany--qa.sandbox.my.salesforce.com" />
          <span className="hint">Setup → My Domain. Must end in .my.salesforce.com.</span>
        </label>
        <label className="field">
          API version
          <input className="input mono" required value={form.api_version} onChange={set('api_version')} placeholder="v68.0" maxLength={10} />
        </label>
        <label className="field">
          Consumer key (Client ID)
          <input className="input mono" required={!editing} value={form.client_id} onChange={set('client_id')} placeholder={editing ? initial.client_id_hint : '3MVG9…'} autoComplete="off" spellCheck={false} />
        </label>
        <label className="field span-2">
          Consumer secret (Client secret)
          <span className="input-wrap">
            <input
              className="input mono"
              type={showSecret ? 'text' : 'password'}
              required={!editing}
              value={form.client_secret}
              onChange={set('client_secret')}
              placeholder={editing ? 'Leave blank to keep the saved secret' : ''}
              autoComplete="new-password"
              spellCheck={false}
            />
            <button type="button" className="btn ghost sm icon" onClick={() => setShowSecret(v => !v)} aria-label={showSecret ? 'Hide secret' : 'Show secret'}>
              {showSecret ? <EyeOff size={14} /> : <Eye size={14} />}
            </button>
          </span>
          <span className="hint">Stored encrypted on the server and never shown again.</span>
        </label>
        <label className="checkline span-2">
          <input type="checkbox" checked={form.is_default} onChange={set('is_default')} />
          Use this org by default for new runs
        </label>
      </form>
      <CheckResult result={check} />
      {error && <Alert tone="danger">{error}</Alert>}
    </Modal>
  )
}

function AdminSignIn() {
  const { refreshSession, notify } = usePortal()
  const [password, setPassword] = useState('')
  const [name, setName] = useState(() => localStorage.getItem('testhub-name') || '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(e) {
    e.preventDefault()
    setBusy(true); setError('')
    try {
      const s = await api.login(password, name.trim())
      localStorage.setItem('testhub-name', name.trim())
      if (!s.is_admin) { setError('That password does not give admin access.'); return }
      await refreshSession()
      notify({ tone: 'success', title: 'Signed in as admin', duration: 3000 })
    } catch (err) {
      setError(err.status === 401 ? 'Incorrect admin password.' : err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="admin-signin" onSubmit={submit}>
      <div>
        <strong>Sign in as admin to add or change orgs and tests.</strong>
        <div className="muted" style={{ fontSize: 12.5 }}>Anyone can run tests; only admins can change setup.</div>
      </div>
      <input className="input" placeholder="Your name" value={name} onChange={e => setName(e.target.value)} autoComplete="name" maxLength={60} aria-label="Your name" />
      <input className="input" type="password" placeholder="Admin password" value={password} onChange={e => setPassword(e.target.value)} autoComplete="current-password" aria-label="Admin password" />
      <button className="btn primary" disabled={busy || !password}>{busy ? <Loader size={14} className="spin" /> : <LogIn size={14} />} Sign in</button>
      {error && <span className="cell-fail" style={{ fontSize: 13, flexBasis: '100%' }}>{error}</span>}
    </form>
  )
}

function ConnectionRow({ c, canManage, onEdit, onChanged }) {
  const { notify } = usePortal()
  const [busy, setBusy] = useState('')
  const [result, setResult] = useState(null)

  async function act(kind, fn, success) {
    setBusy(kind)
    try {
      const r = await fn()
      if (kind === 'check') setResult(r)
      if (success) notify({ tone: 'success', title: success, duration: 3000 })
      onChanged()
    } catch (e) {
      notify({ tone: 'error', title: 'Action failed', text: e.message })
    } finally {
      setBusy('')
    }
  }

  const status = result || (c.last_check_at ? { ok: c.last_check_ok, message: c.last_check_message } : null)
  const production = result?.is_production ?? c.is_production
  const orgType = result?.org_type ?? c.org_type
  const apex = result?.can_run_apex ?? c.can_run_apex

  function toggleWrites(on) {
    if (on && !window.confirm(
      `Allow tests that create, change and delete records in ${c.name}?

`
      + 'This is a production org. The tests clean up after themselves, but they do write real records '
      + '(and run the org’s automation, e.g. emails or integrations, on them).',
    )) return
    act('writes', () => api.updateConnection(c.id, { allow_writes: on }),
      on ? 'Tests that create records may now run on this org' : 'Tests that create records are off for this org')
  }

  return (
    <div className="conn-row">
      <div className="conn-main">
        <div className="conn-title">
          <span>{c.name}</span>
          {c.is_default && <span className="tag">Default</span>}
          {c.environment && <span className="tag">{c.environment.toUpperCase()}</span>}
          {c.source === 'env' && <span className="tag">from server env</span>}
          {production === true && <span className="tag prod-tag"><ShieldAlert size={11} aria-hidden="true" /> Production</span>}
          {production === false && orgType && <span className="tag">{orgType}</span>}
        </div>
        <div className="conn-meta mono">{c.login_host || '—'} · {c.api_version || '—'} · key {c.client_id_hint || '—'}</div>
        {status && (
          <div className={`conn-status ${status.ok ? 'ok' : 'bad'}`}>
            <span className={`dot ${status.ok ? 'ok' : 'bad'}`} aria-hidden="true" />
            {status.message}{!result && c.last_check_at ? ` · ${relativeTime(c.last_check_at)}` : ''}
          </div>
        )}
        <div className="conn-facts">
          <span>
            Apex tests:{' '}
            {apex === true ? <b className="ok-text">can run</b>
              : apex === false ? <b className="bad-text">user needs the Author Apex permission</b>
              : <span className="muted">unknown, press Test</span>}
          </span>
          {production === true && (
            c.editable && canManage ? (
              <label className="switch-row">
                <input type="checkbox" checked={!!c.allow_writes} disabled={!!busy} onChange={e => toggleWrites(e.target.checked)} />
                <span>Allow tests that create records{c.allow_writes ? '' : ' (off: those tests are skipped here)'}</span>
              </label>
            ) : (
              <span>
                Tests that create records: <b>{c.allow_writes ? 'allowed' : 'skipped'}</b>
                {c.source === 'env' ? ' (server setting SF_ALLOW_PRODUCTION_WRITES)' : ''}
              </span>
            )
          )}
        </div>
      </div>
      <div className="conn-actions">
        <button className="btn sm" onClick={() => act('check', () => api.checkConnection(c.id))} disabled={!!busy}>
          {busy === 'check' ? <Loader size={13} className="spin" /> : <Plug size={13} />} Test
        </button>
        {canManage && c.editable && (
          <>
            {!c.is_default && (
              <button className="btn sm ghost" onClick={() => act('default', () => api.defaultConnection(c.id), `${c.name} is now the default`)} disabled={!!busy} title="Make default">
                <Star size={13} /> Default
              </button>
            )}
            {(production !== true || c.allow_writes) && (
              <button
                className="btn sm ghost"
                disabled={!!busy}
                title="Delete records named 'TestHub …' that the tests created over an hour ago and left behind (for example when a run was stopped). The portal also does this every hour."
                onClick={() => {
                  if (window.confirm(`Delete leftover test records in ${c.name}?\n\nOnly records named "TestHub …", created by this org's integration user more than an hour ago.`)) {
                    act('sweep', async () => {
                      const out = await api.sweepConnection(c.id, 1)
                      notify({ tone: 'success', title: out.total ? `Deleted ${out.total} leftover test record${out.total === 1 ? '' : 's'}` : 'No leftover test records', duration: 4000 })
                      return out
                    })
                  }
                }}
              >
                {busy === 'sweep' ? <Loader size={13} className="spin" /> : <Eraser size={13} />} Clean up
              </button>
            )}
            <button className="btn sm ghost icon" onClick={() => onEdit(c)} aria-label={`Edit ${c.name}`} title="Edit"><Pencil size={13} /></button>
            <button
              className="btn sm ghost icon"
              onClick={() => { if (window.confirm(`Delete the connection "${c.name}"? Runs that used it keep their history.`)) act('delete', () => api.deleteConnection(c.id), 'Connection deleted') }}
              disabled={!!busy}
              aria-label={`Delete ${c.name}`}
              title="Delete"
            >
              <Trash2 size={13} />
            </button>
          </>
        )}
      </div>
    </div>
  )
}

export default function Settings() {
  const { session, refreshHealth } = usePortal()
  const config = useData(Q.config())
  const conns = useData(Q.connections())
  const [editing, setEditing] = useState(null) // null | 'new' | connection
  const c = config.data
  const canManage = !!session?.can_manage
  const list = conns.data?.connections || []

  function refresh() {
    fetchQuery(...Q.connections())
    fetchQuery(...Q.config())
    refreshHealth()
  }

  return (
    <>
      <div className="page-head">
        <div>
          <div className="eyebrow">CONFIGURATION</div>
          <h1>Settings</h1>
          <p>Salesforce orgs and ServiceNow instances the tests run against, plus server status. Secrets and passwords are encrypted and never shown again.</p>
        </div>
        {canManage && (
          <div className="actions">
            <button className="btn primary" onClick={() => setEditing('new')} disabled={conns.data?.database_enabled === false}>
              <Plus size={14} /> Add org
            </button>
          </div>
        )}
      </div>

      {session?.admin_locked && (
        <Alert tone="warning" icon={Lock}>{session.locked_message}</Alert>
      )}

      <Card
        className="mb"
        title={<Title icon={Cloud}>Salesforce orgs</Title>}
        sub="Each run uses the org picked in the run dialog, or the default."
        ruled
        flush
      >
        {/* Only with shared-password sign-in; with Clerk, admins are set in Clerk. */}
        {session?.password_login && session?.admin_enabled && !canManage && <AdminSignIn />}
        {conns.loading ? <SkeletonRows rows={3} />
          : conns.error ? <div className="card-body"><Alert tone="danger">{conns.error.message}</Alert></div>
          : !list.length ? (
            <EmptyState
              icon={Cloud}
              title="No Salesforce org connected"
              action={canManage && <button className="btn primary" onClick={() => setEditing('new')}><Plus size={14} /> Add org</button>}
            >
              Add an org with its My Domain URL and Connected App credentials. Until then, tests that call Salesforce report an error.
            </EmptyState>
          ) : (
            <div className="row-list">
              {list.map(item => (
                <ConnectionRow key={item.id} c={item} canManage={canManage} onEdit={setEditing} onChanged={refresh} />
              ))}
            </div>
          )}
      </Card>

      <details className="card help mb">
        <summary>How to get these values from Salesforce</summary>
        <ol>
          <li>In Salesforce <strong>Setup</strong>, search <strong>App Manager</strong> → <strong>New Connected App</strong> (or an External Client App).</li>
          <li>Enable <strong>OAuth Settings</strong>, add any callback URL (e.g. <code>https://localhost</code>) and the scope <strong>Manage user data via APIs (api)</strong>.</li>
          <li>Tick <strong>Enable Client Credentials Flow</strong> and save.</li>
          <li><strong>Manage → Edit Policies</strong>: under Client Credentials Flow, set <strong>Run As</strong> to an API user with access to the objects you test.</li>
          <li><strong>Manage Consumer Details</strong>: copy the <strong>Consumer Key</strong> (Client ID) and <strong>Consumer Secret</strong>.</li>
          <li><strong>Setup → My Domain</strong>: copy the URL ending in <code>.my.salesforce.com</code>.</li>
          <li>Paste them into <em>Add org</em> here and press <strong>Test connection</strong>.</li>
        </ol>
      </details>

      <ServiceNowInstances canManage={canManage} icon={Workflow} onChanged={refresh} />

      {config.error && <Alert tone="danger">Could not load configuration: {config.error.message}</Alert>}

      {config.loading ? <Card><SkeletonRows rows={6} /></Card> : c && (
        <div className="grid halves">
          <Card title={<Title icon={KeyRound}>Access</Title>} ruled flush>
            <dl className="kv">
              <dt>Portal sign-in</dt>
              <dd>
                {c.sign_in === 'Clerk'
                  ? <span className="badge passed"><ShieldCheck size={13} aria-hidden="true" />Personal accounts (Clerk)</span>
                  : c.auth_enabled
                    ? <span className="badge passed"><ShieldCheck size={13} aria-hidden="true" />Password protected</span>
                    : <span className="badge skipped"><ShieldAlert size={13} aria-hidden="true" />Open to anyone with the link</span>}
              </dd>
              <dt>Changing setup</dt>
              <dd>
                {c.sign_in === 'Clerk'
                  ? 'Admins only: Clerk users with role "admin"'
                  : c.admin_enabled
                    ? 'Admins only'
                    : <span className="badge skipped"><Lock size={13} aria-hidden="true" />Locked until Clerk or ADMIN_PASSWORD is set</span>}
              </dd>
              <dt>Who did what</dt>
              <dd><a className="link" href="/automation?tab=activity">Activity log</a></dd>
              <dt>Browser test editor</dt>
              <dd>
                {c.browser_tests
                  ? <span className="badge">On</span>
                  : <Check ok okText="Off — no custom code runs on the server" />}
              </dd>
              <dt>Secret encryption</dt>
              <dd>
                {c.settings_key
                  ? <Check ok okText="Dedicated key (SETTINGS_KEY)" />
                  : <Check ok={false} badText="Fallback key — set SETTINGS_KEY" warn />}
              </dd>
              <dt>Secrets</dt>
              <dd style={{ display: 'block', fontWeight: 400, color: 'var(--ink-2)' }}>
                Client secrets are write-only: they are never shown again, not even here.
              </dd>
            </dl>
          </Card>

          <Card title={<Title icon={Database}>Database</Title>} ruled flush>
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
              <dt>Stores</dt><dd>Runs, results, tracebacks, orgs (encrypted secrets)</dd>
            </dl>
          </Card>

          <Card title={<Title icon={Server}>Runtime</Title>} ruled flush>
            <dl className="kv">
              <dt>Platform</dt><dd>{c.runtime.platform}{c.runtime.region ? ` · ${c.runtime.region}` : ''}</dd>
              <dt>Python</dt><dd className="mono">{c.runtime.python}</dd>
              <dt>Long runs</dt><dd>Split into batches of about {c.runtime.batch_budget_s} s; no limit on the whole run</dd>
              <dt>Background work</dt><dd>{c.runtime.background}</dd>
              <dt>Portal version</dt><dd className="mono">v{c.app_version}</dd>
              <dt>API docs</dt><dd><a className="link" href="/api/docs" target="_blank" rel="noreferrer">/api/docs</a></dd>
            </dl>
          </Card>

          <Card title={<Title icon={Cloud}>Server environment org</Title>} ruled flush>
            <dl className="kv">
              <dt>SF_* variables</dt>
              <dd><Check ok={list.some(x => x.source === 'env')} okText="Set" badText="Not set (optional)" warn /></dd>
              <dt>Used when</dt>
              <dd style={{ display: 'block', fontWeight: 400, color: 'var(--ink-2)' }}>
                No org is saved here. Orgs added on this page take priority.
              </dd>
            </dl>
          </Card>
        </div>
      )}

      {editing && (
        <ConnectionForm
          initial={editing === 'new' ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={refresh}
        />
      )}
    </>
  )
}
