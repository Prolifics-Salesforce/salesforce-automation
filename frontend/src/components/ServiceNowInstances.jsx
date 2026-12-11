import { useState } from 'react'
import {
  CircleCheck, CircleX, Eraser, Eye, EyeOff, Loader, Moon, Pencil, Plug, Plus, ShieldAlert, Star, Trash2,
} from 'lucide-react'
import { useData, usePortal } from '../context/PortalContext'
import { api } from '../lib/api'
import { fetchQuery, Q } from '../lib/query'
import { relativeTime } from '../lib/format'
import { Alert, Card, EmptyState, Modal, SkeletonRows } from './ui'

const EMPTY = {
  name: '', instance_url: '', api_user: '', api_password: '', ui_user: '', ui_password: '',
  atf_suite_id: '', environment: '', is_default: false,
}

function CheckResult({ result }) {
  if (!result) return null
  return (
    <div className={`check-result ${result.ok ? 'ok' : 'bad'}`} role="status">
      {result.ok ? <CircleCheck size={15} aria-hidden="true" />
        : result.asleep ? <Moon size={15} aria-hidden="true" /> : <CircleX size={15} aria-hidden="true" />}
      <span>{result.message || result.error}</span>
    </div>
  )
}

function SecretInput({ value, onChange, placeholder, required, label }) {
  const [show, setShow] = useState(false)
  return (
    <span className="input-wrap">
      <input
        className="input mono"
        type={show ? 'text' : 'password'}
        required={required}
        value={value}
        onChange={onChange}
        placeholder={placeholder}
        autoComplete="new-password"
        spellCheck={false}
        aria-label={label}
      />
      <button type="button" className="btn ghost sm icon" onClick={() => setShow(v => !v)} aria-label={show ? 'Hide password' : 'Show password'}>
        {show ? <EyeOff size={14} /> : <Eye size={14} />}
      </button>
    </span>
  )
}

function InstanceForm({ initial, onClose, onSaved }) {
  const editing = !!initial
  const { notify } = usePortal()
  const [form, setForm] = useState(() => (editing
    ? {
      ...EMPTY, ...initial, api_password: '', ui_password: '',
      ui_user: initial.ui_user || '', atf_suite_id: initial.atf_suite_id || '', environment: initial.environment || '',
    }
    : EMPTY))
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
      name: form.name, instance_url: form.instance_url, api_user: form.api_user,
      ui_user: form.ui_user, atf_suite_id: form.atf_suite_id, environment: form.environment, is_default: form.is_default,
    }
    if (form.api_password) b.api_password = form.api_password
    if (form.ui_password) b.ui_password = form.ui_password
    return b
  }

  async function test() {
    setBusy('test'); setError(''); setCheck(null)
    try {
      setCheck(await api.checkInstanceDraft(body(), editing ? initial.id : undefined))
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
      const saved = editing ? await api.updateInstance(initial.id, body()) : await api.createInstance(body())
      notify({ tone: 'success', title: editing ? 'Instance updated' : 'Instance added', text: saved.name, duration: 3500 })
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
      title={editing ? `Edit ${initial.name}` : 'Add ServiceNow instance'}
      onClose={onClose}
      width={640}
      footer={(
        <>
          <button type="button" className="btn" onClick={test} disabled={!!busy}>
            {busy === 'test' ? <Loader size={14} className="spin" /> : <Plug size={14} />} Test connection
          </button>
          <div style={{ display: 'flex', gap: 8 }}>
            <button type="button" className="btn" onClick={onClose}>Cancel</button>
            <button type="submit" form="instance-form" className="btn primary" disabled={!!busy}>
              {busy === 'save' && <Loader size={14} className="spin" />} {editing ? 'Save changes' : 'Add instance'}
            </button>
          </div>
        </>
      )}
    >
      <form id="instance-form" className="form-grid" onSubmit={save}>
        <label className="field">
          Name
          <input className="input" required value={form.name} onChange={set('name')} placeholder="Dev instance" maxLength={60} autoFocus />
        </label>
        <label className="field">
          Environment label <span className="hint">Shown on runs, e.g. dev, qa</span>
          <input className="input" value={form.environment} onChange={set('environment')} placeholder="dev" maxLength={20} />
        </label>
        <label className="field span-2">
          Instance URL
          <input className="input mono" required value={form.instance_url} onChange={set('instance_url')} placeholder="https://dev12345.service-now.com" />
          <span className="hint">Must end in .service-now.com (or .servicenowservices.com).</span>
        </label>
        <label className="field">
          API user name <span className="hint">For API and ATF tests</span>
          <input className="input mono" required value={form.api_user} onChange={set('api_user')} placeholder="admin" autoComplete="off" spellCheck={false} />
        </label>
        <label className="field">
          API password
          <SecretInput
            label="API password"
            value={form.api_password}
            onChange={set('api_password')}
            required={!editing}
            placeholder={editing ? 'Leave blank to keep the saved password' : ''}
          />
        </label>
        <label className="field">
          Browser test user <span className="hint">Optional; blank: the API user</span>
          <input className="input mono" value={form.ui_user} onChange={set('ui_user')} placeholder="ui.tester" autoComplete="off" spellCheck={false} />
        </label>
        <label className="field">
          Browser test password
          <SecretInput
            label="Browser test password"
            value={form.ui_password}
            onChange={set('ui_password')}
            placeholder={editing && initial.has_ui_password ? 'Leave blank to keep the saved password' : 'Optional'}
          />
        </label>
        <label className="field span-2">
          ATF suite sys_id <span className="hint">Optional: the native ATF suite the “Native ATF Suites” test runs</span>
          <input className="input mono" value={form.atf_suite_id} onChange={set('atf_suite_id')} placeholder="32 letters and digits" maxLength={40} spellCheck={false} />
        </label>
        <span className="hint span-2">Passwords are stored encrypted on the server and never shown again.</span>
        <label className="checkline span-2">
          <input type="checkbox" checked={form.is_default} onChange={set('is_default')} />
          Use this instance by default for ServiceNow runs
        </label>
      </form>
      <CheckResult result={check} />
      {error && <Alert tone="danger">{error}</Alert>}
    </Modal>
  )
}

function InstanceRow({ c, canManage, onEdit, onChanged }) {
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
  const production = result?.is_production ?? c.treated_as_production
  const asleep = result?.asleep || (!result && /asleep/i.test(c.last_check_message || '') && c.last_check_ok === false)

  function toggleWrites(on) {
    if (on && !window.confirm(
      `Allow tests that create, change and delete records in ${c.name}?\n\n`
      + 'This is treated as a production instance. The tests clean up after themselves, but they do write real '
      + 'incidents, problems and changes (and run the instance’s business rules and notifications on them).',
    )) return
    act('writes', () => api.updateInstance(c.id, { allow_writes: on }),
      on ? 'Tests that create records may now run on this instance' : 'Tests that create records are off for this instance')
  }

  return (
    <div className="conn-row">
      <div className="conn-main">
        <div className="conn-title">
          <span>{c.name}</span>
          {c.is_default && <span className="tag">Default</span>}
          {c.environment && <span className="tag">{c.environment.toUpperCase()}</span>}
          {c.source === 'env' && <span className="tag">from server env</span>}
          {production ? <span className="tag prod-tag"><ShieldAlert size={11} aria-hidden="true" /> Production</span>
            : c.developer_instance ? <span className="tag">Developer instance</span> : null}
        </div>
        <div className="conn-meta mono">
          {c.host || '—'} · API user {c.api_user || '—'} · browser user {c.ui_user || c.api_user || '—'}
          {c.atf_suite_id ? ' · ATF suite set' : ''}
        </div>
        {status && (
          <div className={`conn-status ${status.ok ? 'ok' : 'bad'}`}>
            <span className={`dot ${status.ok ? 'ok' : asleep ? 'warn' : 'bad'}`} aria-hidden="true" />
            {status.message}{!result && c.last_check_at ? ` · ${relativeTime(c.last_check_at)}` : ''}
          </div>
        )}
        {asleep && (
          <div className="conn-facts">
            <span>
              Wake it at{' '}
              <a className="link" href="https://developer.servicenow.com" target="_blank" rel="noreferrer">developer.servicenow.com</a>
              {' '}(sign in, then “Wake up instance”), wait until it opens, then press Test.
            </span>
          </div>
        )}
        <div className="conn-facts">
          {!c.atf_suite_id && <span className="muted">No ATF suite set: the native ATF test is skipped.</span>}
          {production && (
            c.editable && canManage ? (
              <label className="switch-row">
                <input type="checkbox" checked={!!c.allow_writes} disabled={!!busy} onChange={e => toggleWrites(e.target.checked)} />
                <span>Allow tests that create records{c.allow_writes ? '' : ' (off: those tests are skipped here)'}</span>
              </label>
            ) : (
              <span>
                Tests that create records: <b>{c.allow_writes ? 'allowed' : 'skipped'}</b>
                {c.source === 'env' ? ' (server setting SN_ALLOW_PRODUCTION_WRITES)' : ''}
              </span>
            )
          )}
        </div>
      </div>
      <div className="conn-actions">
        <button className="btn sm" onClick={() => act('check', () => api.checkInstance(c.id))} disabled={!!busy}>
          {busy === 'check' ? <Loader size={13} className="spin" /> : <Plug size={13} />} Test
        </button>
        {canManage && c.editable && (
          <>
            {!c.is_default && (
              <button className="btn sm ghost" onClick={() => act('default', () => api.defaultInstance(c.id), `${c.name} is now the default`)} disabled={!!busy} title="Make default">
                <Star size={13} /> Default
              </button>
            )}
            {(!production || c.allow_writes) && (
              <button
                className="btn sm ghost"
                disabled={!!busy}
                title="Delete incidents, problems and changes named 'ATF-PY: …' that the tests created over an hour ago and left behind. The portal also does this every hour."
                onClick={() => {
                  if (window.confirm(`Delete leftover test records in ${c.name}?\n\nOnly incidents, problems and changes whose short description starts with "ATF-PY:", created by the test users more than an hour ago.`)) {
                    act('sweep', async () => {
                      const out = await api.sweepInstance(c.id, 1)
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
              onClick={() => { if (window.confirm(`Delete the instance "${c.name}"? Runs that used it keep their history.`)) act('delete', () => api.deleteInstance(c.id), 'Instance deleted') }}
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

export default function ServiceNowInstances({ canManage, icon: Icon, onChanged }) {
  const q = useData(Q.snInstances())
  const [editing, setEditing] = useState(null) // null | 'new' | instance
  const list = q.data?.instances || []

  function refresh() {
    fetchQuery(...Q.snInstances())
    onChanged?.()
  }

  const addButton = canManage && (
    <button className="btn sm" onClick={() => setEditing('new')} disabled={q.data?.database_enabled === false}>
      <Plus size={13} /> Add instance
    </button>
  )

  return (
    <>
      <Card
        className="mb"
        title={<span style={{ display: 'inline-flex', gap: 8, alignItems: 'center' }}><Icon size={15} aria-hidden="true" />ServiceNow instances</span>}
        sub="ServiceNow runs use the instance picked in the run dialog, or the default."
        actions={list.length > 0 ? addButton : null}
        ruled
        flush
      >
        {q.loading ? <SkeletonRows rows={2} />
          : q.error ? <div className="card-body"><Alert tone="danger">{q.error.message}</Alert></div>
          : !list.length ? (
            <EmptyState
              icon={Icon}
              title="No ServiceNow instance added"
              action={canManage && <button className="btn primary" onClick={() => setEditing('new')}><Plus size={14} /> Add instance</button>}
            >
              Add an instance with its URL and a user name and password. Developer instances
              (devNNNN.service-now.com) are free from developer.servicenow.com.
            </EmptyState>
          ) : (
            <div className="row-list">
              {list.map(item => (
                <InstanceRow key={item.id} c={item} canManage={canManage} onEdit={setEditing} onChanged={refresh} />
              ))}
            </div>
          )}
      </Card>

      <details className="card help mb">
        <summary>How ServiceNow tests run here</summary>
        <ol>
          <li><strong>API tests</strong> (incidents through the Table API) and the <strong>native ATF suite</strong> run on this website, like the Salesforce tests.</li>
          <li><strong>Screen tests</strong> drive a real browser, which the website does not have. GitHub Actions runs them and sends the results here; they show on the Runs page as “Screen tests (CI)”.</li>
          <li>The API user needs the <strong>itil</strong> role (and <strong>sn_cicd</strong> to start ATF suites). The browser test user needs to sign in to the classic UI.</li>
          <li>Instances that are not developer instances count as production: tests that create records are skipped there until you allow them.</li>
          <li>Developer instances fall asleep when unused. If a test says the instance is asleep, wake it at developer.servicenow.com and run again.</li>
        </ol>
      </details>

      {editing && (
        <InstanceForm
          initial={editing === 'new' ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={refresh}
        />
      )}
    </>
  )
}
