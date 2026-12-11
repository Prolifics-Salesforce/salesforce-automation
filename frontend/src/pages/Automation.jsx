import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import {
  BellRing, CalendarClock, ClipboardList, Copy, KeyRound, Loader, Pencil, Play, Plus, Send, Trash2, Undo2,
} from 'lucide-react'
import { useData, usePortal } from '../context/PortalContext'
import { api } from '../lib/api'
import { fetchQuery, Q } from '../lib/query'
import { formatDateTime, relativeTime } from '../lib/format'
import { Alert, Card, EmptyState, Modal, SkeletonRows, Tabs } from '../components/ui'
import StatusBadge from '../components/StatusBadge'

const KIND_LABEL = { pytest: 'API tests', apex: 'Apex tests', deploy: 'Deploy check', sn: 'ServiceNow tests' }
const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
const LOCAL_TZ = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'

function Locked({ session }) {
  if (session?.can_manage) return null
  if (session?.admin_locked) return <Alert tone="info">{session.locked_message}</Alert>
  // Members just see the setup read-only; only shared-password sign-in has
  // an admin sign-in to point to.
  if (session?.password_login) return <Alert tone="info">Sign in as admin (Settings) to change these.</Alert>
  return null
}

/* ------------------------------------------------------------ schedules */

function describeWhat(s) {
  const sel = s.selection || {}
  if (s.kind === 'pytest' || s.kind === 'sn') {
    if (sel.nodeids?.length) return `${sel.nodeids.length} chosen tests`
    const parts = [sel.modules?.length ? sel.modules.join(', ') : 'all modules']
    if (sel.marker) parts.push(`@${sel.marker}`)
    return parts.join(' · ')
  }
  if (s.kind === 'apex') {
    if (sel.run_all) return 'every test, including packages'
    if (sel.run_local_tests) return 'all local tests'
    if (sel.suite_ids?.length) return `${sel.suite_ids.length} suite(s)`
    return `${(sel.tests || []).length} class(es)`
  }
  return sel.test_level === 'RunAllTestsInOrg' ? 'all tests in the org' : 'local tests'
}

const EMPTY_SCHEDULE = {
  name: '', kind: 'pytest', connection_id: '', enabled: true, timezone: LOCAL_TZ,
  frequency: { type: 'daily', time: '02:00', days: [0, 1, 2, 3, 4, 5, 6] },
  selection: {},
}

function ScheduleForm({ initial, onClose, onSaved }) {
  const { notify } = usePortal()
  const [form, setForm] = useState(() => (initial
    ? { ...initial, connection_id: initial.connection_id || '' }
    : EMPTY_SCHEDULE))
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const sn = form.kind === 'sn'
  const catalog = useData(Q.tests(sn ? 'servicenow' : 'salesforce'))
  const conns = useData(Q.connections())
  const instances = useData(Q.snInstances())
  const [suites, setSuites] = useState(null)
  const sel = form.selection || {}
  const freq = form.frequency

  const set = patch => setForm(f => ({ ...f, ...patch }))
  const setSel = patch => setForm(f => ({ ...f, selection: { ...f.selection, ...patch } }))
  const setFreq = patch => setForm(f => ({ ...f, frequency: { ...f.frequency, ...patch } }))

  const apexMode = sel.run_all ? 'all' : sel.suite_ids?.length ? 'suite' : 'local'

  useEffect(() => {
    if (form.kind !== 'apex' || suites) return
    api.apex({ connectionId: form.connection_id || undefined })
      .then(d => setSuites(d.suites || []))
      .catch(() => setSuites([]))
  }, [form.kind, form.connection_id, suites])

  function changeKind(kind) {
    const switchesPlatform = (kind === 'sn') !== (form.kind === 'sn')
    set({
      kind,
      ...(switchesPlatform ? { connection_id: '' } : {}),
      selection: kind === 'apex' ? { run_local_tests: true } : kind === 'deploy' ? { test_level: 'RunLocalTests' } : {},
    })
  }

  async function save(e) {
    e.preventDefault()
    setBusy(true); setError('')
    const body = {
      name: form.name, kind: form.kind, selection: form.selection, frequency: form.frequency,
      timezone: form.timezone, enabled: form.enabled, connection_id: form.connection_id || null,
    }
    try {
      if (initial) await api.updateSchedule(initial.id, body)
      else await api.createSchedule(body)
      notify({ tone: 'success', title: initial ? 'Schedule saved' : 'Schedule created', text: form.name, duration: 3500 })
      onSaved()
      onClose()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const modules = catalog.data?.modules || []
  const markers = catalog.data?.markers || []

  return (
    <Modal
      title={initial ? `Edit ${initial.name}` : 'New schedule'}
      onClose={onClose}
      width={640}
      footer={(
        <>
          <span />
          <div style={{ display: 'flex', gap: 8 }}>
            <button type="button" className="btn" onClick={onClose}>Cancel</button>
            <button type="submit" form="schedule-form" className="btn primary" disabled={busy}>
              {busy && <Loader size={14} className="spin" />} {initial ? 'Save' : 'Create schedule'}
            </button>
          </div>
        </>
      )}
    >
      {error && <Alert tone="danger">{error}</Alert>}
      <form id="schedule-form" className="form-grid" onSubmit={save}>
        <label className="field span-2">
          Name
          <input className="input" required maxLength={80} value={form.name} onChange={e => set({ name: e.target.value })} placeholder="Nightly regression" autoFocus />
        </label>
        <label className="field">
          What to run
          <select className="select input" value={form.kind} onChange={e => changeKind(e.target.value)}>
            <option value="pytest">API tests</option>
            <option value="apex">Apex tests</option>
            <option value="deploy">Deploy check (would it deploy?)</option>
            <option value="sn">ServiceNow tests</option>
          </select>
        </label>
        {sn ? (
          <label className="field">
            ServiceNow instance
            <select className="select input" value={form.connection_id} onChange={e => set({ connection_id: e.target.value })}>
              <option value="">The default instance at run time</option>
              {(instances.data?.instances || []).map(c => <option key={c.id} value={String(c.id)}>{c.name}</option>)}
            </select>
          </label>
        ) : (
          <label className="field">
            Salesforce org
            <select className="select input" value={form.connection_id} onChange={e => { set({ connection_id: e.target.value }); setSuites(null) }}>
              <option value="">The default org at run time</option>
              {(conns.data?.connections || []).map(c => <option key={c.id} value={String(c.id)}>{c.name}</option>)}
            </select>
          </label>
        )}

        {(form.kind === 'pytest' || sn) && (
          <>
            <label className="field">
              Modules <span className="hint">None chosen: all</span>
              <select
                className="input"
                multiple
                size={Math.min(6, Math.max(3, modules.length))}
                value={sel.modules || []}
                onChange={e => setSel({ modules: [...e.target.selectedOptions].map(o => o.value) })}
              >
                {modules.map(m => <option key={m.key} value={m.key}>{m.label} ({m.test_count})</option>)}
              </select>
            </label>
            <label className="field">
              Only tests marked
              <select className="select input" value={sel.marker || ''} onChange={e => setSel({ marker: e.target.value || undefined })}>
                <option value="">Any</option>
                {markers.map(m => <option key={m.name} value={m.name}>@{m.name}</option>)}
              </select>
            </label>
          </>
        )}

        {form.kind === 'apex' && (
          <label className="field span-2">
            Apex tests
            <select
              className="select input"
              value={apexMode}
              onChange={e => {
                const v = e.target.value
                setForm(f => ({
                  ...f,
                  selection: v === 'all' ? { run_all: true } : v === 'local' ? { run_local_tests: true }
                    : { suite_ids: suites?.[0] ? [suites[0].id] : [] },
                }))
              }}
            >
              <option value="local">All local tests (the org&apos;s own)</option>
              <option value="all">Every test, including installed packages</option>
              <option value="suite" disabled={!suites?.length}>A test suite{suites && !suites.length ? ' (this org has none)' : ''}</option>
            </select>
            {apexMode === 'suite' && suites?.length > 0 && (
              <select
                className="input"
                multiple
                size={Math.min(5, suites.length)}
                value={sel.suite_ids || []}
                onChange={e => setSel({ suite_ids: [...e.target.selectedOptions].map(o => o.value) })}
                aria-label="Suites"
              >
                {suites.map(s => <option key={s.id} value={s.id}>{s.name} ({s.class_ids.length} classes)</option>)}
              </select>
            )}
          </label>
        )}

        {form.kind === 'deploy' && (
          <label className="field span-2">
            Tests to run in the check
            <select className="select input" value={sel.test_level || 'RunLocalTests'} onChange={e => setSel({ test_level: e.target.value })}>
              <option value="RunLocalTests">Local tests (what production deployments require)</option>
              <option value="RunAllTestsInOrg">All tests, including packages</option>
            </select>
            <span className="hint">A check-only deployment: Salesforce compiles and tests the org&apos;s Apex, then rolls it back. Nothing changes.</span>
          </label>
        )}

        <label className="field">
          How often
          <select
            className="select input"
            value={freq.type}
            onChange={e => setForm(f => ({
              ...f,
              frequency: e.target.value === 'hourly'
                ? { type: 'hourly', every: 1, minute: 0 }
                : { type: 'daily', time: '02:00', days: [0, 1, 2, 3, 4, 5, 6] },
            }))}
          >
            <option value="daily">Daily (choose days)</option>
            <option value="hourly">Every few hours</option>
          </select>
        </label>
        {freq.type === 'hourly' ? (
          <div className="field" style={{ display: 'flex', gap: 8, alignItems: 'end' }}>
            <label className="field" style={{ flex: 1 }}>
              Every
              <select className="select input" value={freq.every} onChange={e => setFreq({ every: Number(e.target.value) })}>
                {[1, 2, 3, 4, 6, 8, 12].map(n => <option key={n} value={n}>{n === 1 ? 'hour' : `${n} hours`}</option>)}
              </select>
            </label>
            <label className="field" style={{ flex: 1 }}>
              At minute
              <input className="input" type="number" min={0} max={59} value={freq.minute} onChange={e => setFreq({ minute: Number(e.target.value) })} />
            </label>
          </div>
        ) : (
          <label className="field">
            At
            <input className="input" type="time" required value={freq.time} onChange={e => setFreq({ time: e.target.value })} />
          </label>
        )}
        {freq.type === 'daily' && (
          <fieldset className="field span-2 day-picker">
            <legend>On</legend>
            {DAYS.map((d, i) => (
              <label key={d} className="switch-row">
                <input
                  type="checkbox"
                  checked={freq.days.includes(i)}
                  onChange={e => setFreq({ days: e.target.checked ? [...freq.days, i].sort() : freq.days.filter(x => x !== i) })}
                />
                {d}
              </label>
            ))}
          </fieldset>
        )}
        <label className="field">
          Time zone
          <input className="input" value={form.timezone} onChange={e => set({ timezone: e.target.value })} placeholder="Asia/Kolkata" maxLength={60} />
        </label>
        <label className="field switch-row" style={{ alignSelf: 'end' }}>
          <input type="checkbox" checked={form.enabled} onChange={e => set({ enabled: e.target.checked })} /> Enabled
        </label>
      </form>
    </Modal>
  )
}

function Schedules({ canManage }) {
  const { notify, startScheduleNow, live, activeRun } = usePortal()
  const q = useData(Q.schedules())
  const [editing, setEditing] = useState(null)
  const list = q.data?.schedules || []
  const refresh = () => fetchQuery(...Q.schedules())

  async function act(fn, done) {
    try {
      await fn()
      if (done) notify({ tone: 'success', title: done, duration: 3000 })
      refresh()
    } catch (e) {
      notify({ tone: 'error', title: 'Action failed', text: e.message })
    }
  }

  return (
    <Card
      title="Schedules"
      sub="Runs start on time with nobody signed in. Results and alerts work the same as for runs started by hand."
      actions={canManage && <button className="btn primary sm" onClick={() => setEditing('new')}><Plus size={14} /> New schedule</button>}
      flush
      ruled
    >
      {q.loading ? <SkeletonRows rows={3} />
        : q.error ? <div className="card-body"><Alert tone="danger">{q.error.message}</Alert></div>
        : !list.length ? (
          <EmptyState icon={CalendarClock} title="No schedules yet">
            Run the regression suite every night, Apex tests every morning, or a deploy check before each release window.
          </EmptyState>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr><th>Schedule</th><th>When</th><th>Next run</th><th>Last run</th><th /></tr>
              </thead>
              <tbody>
                {list.map(s => (
                  <tr key={s.id} className={s.enabled ? '' : 'muted-row'}>
                    <td>
                      <div style={{ fontWeight: 600 }}>{s.name} {!s.enabled && <span className="tag">Paused</span>}</div>
                      <div className="muted" style={{ fontSize: 12 }}>{KIND_LABEL[s.kind]} · {describeWhat(s)}</div>
                    </td>
                    <td>{s.description}<div className="muted" style={{ fontSize: 12 }}>{s.timezone}</div></td>
                    <td className="nowrap">{s.enabled && s.next_run_at ? <>{relativeTime(s.next_run_at)}<div className="muted" style={{ fontSize: 12 }}>{formatDateTime(s.next_run_at)}</div></> : '—'}</td>
                    <td className="nowrap">
                      {s.last_run_id
                        ? <Link className="link" to={`/runs/${s.last_run_id}`}>#{s.last_run_id}</Link>
                        : <span className="muted">never</span>}
                      {s.last_status && <> <StatusBadge status={s.last_status} /></>}
                    </td>
                    <td className="num nowrap">
                      <button className="btn sm" disabled={!!(live || activeRun)} onClick={() => startScheduleNow(s.id).then(refresh)} title="Run it now; its regular times stay the same">
                        <Play size={13} /> Run now
                      </button>
                      {canManage && (
                        <>
                          <button className="btn sm ghost" onClick={() => act(() => api.updateSchedule(s.id, { enabled: !s.enabled }), s.enabled ? 'Schedule paused' : 'Schedule resumed')}>
                            {s.enabled ? 'Pause' : 'Resume'}
                          </button>
                          <button className="btn sm ghost icon" onClick={() => setEditing(s)} aria-label={`Edit ${s.name}`}><Pencil size={13} /></button>
                          <button className="btn sm ghost icon" aria-label={`Delete ${s.name}`} onClick={() => { if (window.confirm(`Delete the schedule "${s.name}"? Its past runs stay in the history.`)) act(() => api.deleteSchedule(s.id), 'Schedule deleted') }}>
                            <Trash2 size={13} />
                          </button>
                        </>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      {editing && <ScheduleForm initial={editing === 'new' ? null : editing} onClose={() => setEditing(null)} onSaved={refresh} />}
    </Card>
  )
}

/* --------------------------------------------------------------- alerts */

function Alerts({ canManage }) {
  const { notify } = usePortal()
  const q = useData(Q.alerts())
  const [webhook, setWebhook] = useState('')
  const [busy, setBusy] = useState('')
  const c = q.data

  async function save(patch, done = 'Alert settings saved') {
    setBusy('save')
    try {
      await api.saveAlerts(patch)
      notify({ tone: 'success', title: done, duration: 3000 })
      setWebhook('')
      fetchQuery(...Q.alerts())
    } catch (e) {
      notify({ tone: 'error', title: 'Could not save', text: e.message, duration: 9000 })
    } finally {
      setBusy('')
    }
  }

  async function test() {
    setBusy('test')
    try {
      await api.testAlert()
      notify({ tone: 'success', title: 'Test alert sent', text: 'Check the channel.', duration: 4000 })
    } catch (e) {
      notify({ tone: 'error', title: 'Test alert failed', text: e.message, duration: 9000 })
    } finally {
      setBusy('')
    }
  }

  if (q.loading) return <Card><SkeletonRows rows={4} /></Card>
  if (q.error) return <Alert tone="danger">{q.error.message}</Alert>

  return (
    <Card title="Alerts" sub="A message in Slack or Microsoft Teams when a run fails, and when it passes again." ruled>
      <dl className="kv">
        <dt>Sends to</dt>
        <dd>
          {c.configured
            ? <><span className="badge passed">{c.channel === 'slack' ? 'Slack' : 'Microsoft Teams'}</span> <span className="mono muted">{c.address_hint}</span>{c.from_env && <span className="muted"> (server setting ALERT_WEBHOOK_URL)</span>}</>
            : <span className="badge skipped">Not set up</span>}
        </dd>
        <dt>For</dt>
        <dd>
          <select className="select" disabled={!canManage || !!busy} value={c.scope} onChange={e => save({ scope: e.target.value })}>
            <option value="automated">Scheduled runs and CI runs (API tokens)</option>
            <option value="all">Every run, also ones started by hand</option>
          </select>
        </dd>
        <dt>When</dt>
        <dd style={{ display: 'flex', gap: 14, flexWrap: 'wrap' }}>
          {[['on_failure', 'a run fails'], ['on_recovery', 'it passes again'], ['on_success', 'every passing run']].map(([key, label]) => (
            <label key={key} className="switch-row">
              <input type="checkbox" disabled={!canManage || !!busy} checked={!!c[key]} onChange={e => save({ [key]: e.target.checked })} /> {label}
            </label>
          ))}
        </dd>
        <dt>Known issues</dt>
        <dd style={{ display: 'block', fontWeight: 400, color: 'var(--ink-2)' }}>
          Failures already marked as known issues do not alert on their own.
        </dd>
      </dl>
      {canManage && (
        <form className="inline-form" onSubmit={e => { e.preventDefault(); save({ webhook }, 'Alert address saved') }}>
          <input
            className="input"
            type="url"
            required
            placeholder="https://hooks.slack.com/services/… or a Teams workflow / webhook address"
            value={webhook}
            onChange={e => setWebhook(e.target.value)}
            aria-label="Slack or Teams webhook address"
          />
          <button className="btn primary" disabled={!webhook || !!busy}>{busy === 'save' && <Loader size={14} className="spin" />} Save address</button>
          {c.configured && <button type="button" className="btn" onClick={test} disabled={!!busy}>{busy === 'test' ? <Loader size={14} className="spin" /> : <Send size={14} />} Send test</button>}
          {c.configured && !c.from_env && (
            <button type="button" className="btn ghost" disabled={!!busy} onClick={() => { if (window.confirm('Stop sending alerts?')) save({ clear_webhook: true }, 'Alerts turned off') }}>Remove</button>
          )}
        </form>
      )}
      <details className="help-inline">
        <summary>Where to get the address</summary>
        <p><b>Slack:</b> create an app at api.slack.com/apps, turn on <i>Incoming Webhooks</i>, add one to the channel and copy its URL.</p>
        <p><b>Teams:</b> in the channel, <i>Workflows</i> → <i>Post to a channel when a webhook request is received</i>, then copy the URL it shows.</p>
        <p>The address is stored encrypted and never shown again.</p>
      </details>
    </Card>
  )
}

/* ---------------------------------------------------------- API tokens */

function Tokens() {
  const { notify } = usePortal()
  const q = useData(Q.tokens())
  const [name, setName] = useState('')
  const [created, setCreated] = useState(null)
  const [busy, setBusy] = useState(false)
  const list = q.data?.tokens || []
  const origin = window.location.origin

  async function create(e) {
    e.preventDefault()
    setBusy(true)
    try {
      setCreated(await api.createToken(name))
      setName('')
      fetchQuery(...Q.tokens())
    } catch (err) {
      notify({ tone: 'error', title: 'Could not create the token', text: err.message })
    } finally {
      setBusy(false)
    }
  }

  async function revoke(t) {
    if (!window.confirm(`Revoke "${t.name}"? Anything using it stops working at once.`)) return
    try {
      await api.revokeToken(t.id)
      fetchQuery(...Q.tokens())
    } catch (err) {
      notify({ tone: 'error', title: 'Could not revoke', text: err.message })
    }
  }

  const example = `curl -sf -X POST ${origin}/api/runs \\
  -H "Authorization: Bearer $TESTHUB_TOKEN" \\
  -H "Content-Type: application/json" -d '{"modules": []}'`

  return (
    <Card
      title="CI and API tokens"
      sub="Let a pipeline (GitHub Actions, Azure DevOps, Jenkins…) start runs and read results. A token can run tests; it cannot change setup."
      ruled
    >
      <form className="inline-form" onSubmit={create}>
        <input className="input" required maxLength={60} value={name} onChange={e => setName(e.target.value)} placeholder="Token name, e.g. GitHub Actions" aria-label="Token name" />
        <button className="btn primary" disabled={!name || busy}>{busy ? <Loader size={14} className="spin" /> : <KeyRound size={14} />} Create token</button>
      </form>

      {created && (
        <Alert tone="success">
          <div><b>Copy this token now. It is not shown again.</b></div>
          <div className="token-box">
            <code>{created.token}</code>
            <button className="btn sm" onClick={() => navigator.clipboard?.writeText(created.token).then(() => notify({ tone: 'success', title: 'Copied', duration: 2000 }))}>
              <Copy size={13} /> Copy
            </button>
          </div>
          <div className="muted" style={{ fontSize: 12.5 }}>Store it as a secret in your CI (for example <code>TESTHUB_TOKEN</code>).</div>
        </Alert>
      )}

      {q.loading ? <SkeletonRows rows={2} /> : list.length > 0 && (
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>Name</th><th>Token</th><th>Created</th><th>Last used</th><th /></tr></thead>
            <tbody>
              {list.map(t => (
                <tr key={t.id} className={t.revoked_at ? 'muted-row' : ''}>
                  <td style={{ fontWeight: 600 }}>{t.name}{t.revoked_at && <span className="tag" style={{ marginLeft: 6 }}>Revoked</span>}</td>
                  <td className="mono">{t.prefix}…</td>
                  <td className="nowrap">{relativeTime(t.created_at)}{t.created_by && <div className="muted" style={{ fontSize: 12 }}>by {t.created_by}</div>}</td>
                  <td className="nowrap">{t.last_used_at ? relativeTime(t.last_used_at) : <span className="muted">never</span>}</td>
                  <td className="num">{!t.revoked_at && <button className="btn sm ghost" onClick={() => revoke(t)}><Undo2 size={13} /> Revoke</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <details className="help-inline" open={!list.length}>
        <summary>Using a token from CI</summary>
        <p>Start a run (it returns at once with the run id, then continues on the server):</p>
        <pre className="code-block">{example}</pre>
        <p>
          Then poll <code>GET /api/runs/&lt;id&gt;</code> until <code>status</code> is not <code>running</code>, or use the ready-made
          script <code>scripts/ci_run.py</code> in the repository, which waits and exits non-zero when tests fail.
          Apex runs: <code>POST /api/apex/runs</code> with <code>{'{"run_local_tests": true}'}</code>; deploy check: <code>POST /api/apex/deploy-check</code>.
          ServiceNow tests: the same <code>POST /api/runs</code> with <code>{'"platform": "servicenow"'}</code> (and an instance id as <code>connection_id</code>).
        </p>
      </details>
    </Card>
  )
}

/* ------------------------------------------------------------- activity */

const ACTION_LABEL = {
  'auth.login': 'signed in',
  'auth.login_failed': 'failed to sign in',
  'auth.logout': 'signed out',
  'run.started': 'started',
  'run.aborted': 'stopped',
  'run.imported': 'sent results as',
  'org.created': 'added org',
  'org.updated': 'changed org',
  'org.deleted': 'deleted org',
  'org.default': 'made default',
  'org.swept': 'cleaned up test records in',
  'instance.created': 'added ServiceNow instance',
  'instance.updated': 'changed ServiceNow instance',
  'instance.deleted': 'deleted ServiceNow instance',
  'instance.default': 'made default',
  'instance.swept': 'cleaned up test records in',
  'test.created': 'added test',
  'test.updated': 'changed test',
  'test.deleted': 'deleted test',
  'schedule.created': 'created schedule',
  'schedule.updated': 'changed schedule',
  'schedule.deleted': 'deleted schedule',
  'schedule.started': 'started schedule',
  'token.created': 'created API token',
  'token.revoked': 'revoked API token',
  'alerts.updated': 'changed alerts',
  'alerts.test': 'sent a test alert',
  'known_issue.marked': 'marked as known issue',
  'known_issue.cleared': 'cleared known issue',
  'sweeper.cleaned': 'removed leftover test records',
}

function ActivityTarget({ target }) {
  const run = /^run #(\d+)$/.exec(target || '')
  if (run) return <Link className="link" to={`/runs/${run[1]}`}>{target}</Link>
  return <span className="mono" style={{ overflowWrap: 'anywhere' }}>{target}</span>
}

function Activity() {
  const [page, setPage] = useState(1)
  const q = useData(Q.activity(page))
  const items = q.data?.items || []
  const pages = Math.max(1, Math.ceil((q.data?.total || 0) / 50))

  return (
    <Card title="Activity" sub="Who did what: sign-ins, runs, and every change to setup. Kept for 180 days." flush ruled>
      {q.loading ? <SkeletonRows rows={6} />
        : q.error ? <div className="card-body"><Alert tone="danger">{q.error.message}</Alert></div>
        : !items.length ? <EmptyState icon={ClipboardList} title="Nothing recorded yet" />
        : (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>When</th><th>Who</th><th>What</th></tr></thead>
              <tbody>
                {items.map(a => (
                  <tr key={a.id}>
                    <td className="nowrap" title={formatDateTime(a.at)}>{relativeTime(a.at)}</td>
                    <td>
                      {a.actor}
                      {a.role && <span className="tag" style={{ marginLeft: 6 }}>{a.role}</span>}
                      {a.ip && <div className="muted mono" style={{ fontSize: 11.5 }}>{a.ip}</div>}
                    </td>
                    <td>
                      <span className={a.action === 'auth.login_failed' ? 'cell-fail' : undefined}>{ACTION_LABEL[a.action] || a.action}</span>
                      {a.target && <> <ActivityTarget target={a.target} /></>}
                      {a.detail && Object.keys(a.detail).length > 0 && (
                        <div className="muted" style={{ fontSize: 12 }}>
                          {Object.entries(a.detail).filter(([, v]) => v != null && v !== '').map(([k, v]) => `${k}: ${typeof v === 'object' ? JSON.stringify(v) : v}`).join(' · ')}
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      {pages > 1 && (
        <div className="pagination">
          <span>Page {page} of {pages}</span>
          <div style={{ display: 'flex', gap: 8 }}>
            <button className="btn sm" disabled={page <= 1} onClick={() => setPage(p => p - 1)}>Previous</button>
            <button className="btn sm" disabled={page >= pages} onClick={() => setPage(p => p + 1)}>Next</button>
          </div>
        </div>
      )}
    </Card>
  )
}

/* --------------------------------------------------------- known issues */

function KnownIssues({ canManage }) {
  const { notify } = usePortal()
  const q = useData(Q.knownIssues())
  const items = q.data?.items || []

  async function clear(nodeid) {
    try {
      await api.clearKnown(nodeid)
      fetchQuery(...Q.knownIssues())
    } catch (e) {
      notify({ tone: 'error', title: 'Could not clear', text: e.message })
    }
  }

  return (
    <Card
      title="Known issues"
      sub="Failures someone has looked at and explained. They still show as failed, with the note, but do not send alerts. Mark one from a run's failed test."
      flush
      ruled
    >
      {q.loading ? <SkeletonRows rows={3} />
        : !items.length ? <EmptyState icon={BellRing} title="No known issues">Open a failed test in a run and choose “Mark as known issue”.</EmptyState>
        : (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Test</th><th>Note</th><th>Marked</th><th /></tr></thead>
              <tbody>
                {items.map(k => (
                  <tr key={k.nodeid}>
                    <td className="mono" style={{ overflowWrap: 'anywhere', maxWidth: 360 }}>{k.nodeid}</td>
                    <td>{k.note}{k.link && <div><a className="link" href={k.link} target="_blank" rel="noreferrer">{k.link}</a></div>}</td>
                    <td className="nowrap">{relativeTime(k.created_at)}{k.created_by && <div className="muted" style={{ fontSize: 12 }}>by {k.created_by}</div>}</td>
                    <td className="num">{canManage && <button className="btn sm ghost" onClick={() => clear(k.nodeid)}>Clear</button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
    </Card>
  )
}

/* ----------------------------------------------------------------- page */

const TABS = [
  { value: 'schedules', label: 'Schedules' },
  { value: 'alerts', label: 'Alerts' },
  { value: 'tokens', label: 'CI & API tokens', admin: true },
  { value: 'known', label: 'Known issues' },
  { value: 'activity', label: 'Activity' },
]

export default function Automation() {
  const { session } = usePortal()
  const canManage = !!session?.can_manage
  const [params, setParams] = useSearchParams()
  const tabs = useMemo(() => TABS.filter(t => !t.admin || canManage), [canManage])
  const tab = tabs.some(t => t.value === params.get('tab')) ? params.get('tab') : 'schedules'

  return (
    <>
      <div className="page-head">
        <div>
          <div className="eyebrow">AUTOMATION</div>
          <h1>Schedules, alerts and CI</h1>
          <p>Runs that start on their own, who hears about failures, and the log of who did what.</p>
        </div>
      </div>
      <Locked session={session} />
      <div className="mb">
        <Tabs items={tabs} value={tab} onChange={v => setParams(v === 'schedules' ? {} : { tab: v }, { replace: true })} label="Automation sections" />
      </div>
      <div role="tabpanel">
        {tab === 'schedules' && <Schedules canManage={canManage} />}
        {tab === 'alerts' && <Alerts canManage={canManage} />}
        {tab === 'tokens' && <Tokens />}
        {tab === 'known' && <KnownIssues canManage={canManage} />}
        {tab === 'activity' && <Activity />}
      </div>
    </>
  )
}
