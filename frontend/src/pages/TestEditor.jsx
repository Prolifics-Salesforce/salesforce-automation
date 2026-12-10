import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import {
  ChevronRight, CircleCheck, CircleX, FileUp, Loader, Lock, Play, Save, Trash2,
} from 'lucide-react'
import { useData, usePortal } from '../context/PortalContext'
import { api } from '../lib/api'
import { fetchQuery, Q } from '../lib/query'
import { Alert, Card, EmptyState, SkeletonRows } from '../components/ui'

const TEMPLATE = `"""What this file checks, in one line."""
import pytest

from framework.config.settings import settings

API = f"/services/data/{settings.api_version}"


@pytest.mark.smoke
def test_lead_object_is_available(sf_client):
    response = sf_client.get(f"{API}/sobjects/Lead/describe")
    assert response.status_code == 200
    assert response.json()["name"] == "Lead"
`

const SNIPPETS = [
  {
    label: 'Check a field',
    code: `
def test_lead_company_field(metadata_service):
    field = metadata_service.get_field("Lead", "Company")
    assert field["type"] == "string"
`,
  },
  {
    label: 'Check picklist values',
    code: `
def test_lead_status_values(metadata_service):
    values = metadata_service.get_picklist_values("Lead", "Status")
    assert {"Open - Not Contacted", "Working - Contacted"} <= set(values)
`,
  },
  {
    label: 'SOQL query',
    code: `
def test_query_accounts(sf_client):
    response = sf_client.get(f"{API}/query", params={"q": "SELECT Id, Name FROM Account LIMIT 5"})
    assert response.status_code == 200
    assert "records" in response.json()
`,
  },
  {
    label: 'Create, read, delete',
    code: `
def test_create_and_delete_lead(sf_client):
    created = sf_client.post(f"{API}/sobjects/Lead", {"LastName": "TestHub", "Company": "TestHub QA"})
    assert created.status_code == 201
    lead_id = created.json()["id"]
    try:
        fetched = sf_client.get(f"{API}/sobjects/Lead/{lead_id}")
        assert fetched.json()["Company"] == "TestHub QA"
    finally:
        assert sf_client.delete(f"{API}/sobjects/Lead/{lead_id}").status_code == 204
`,
  },
  {
    label: 'Negative case',
    code: `
@pytest.mark.negative
def test_lead_requires_last_name(sf_client):
    response = sf_client.post(f"{API}/sobjects/Lead", {"Company": "No Last Name"})
    assert response.status_code == 400
    assert response.json()[0]["errorCode"] == "REQUIRED_FIELD_MISSING"
`,
  },
]

function CodeEditor({ value, onChange, textareaRef }) {
  const gutterRef = useRef(null)
  const lines = value.split('\n').length

  function onKeyDown(e) {
    if (e.key === 'Tab') {
      e.preventDefault()
      const el = e.target
      const { selectionStart: start, selectionEnd: end } = el
      const next = `${value.slice(0, start)}    ${value.slice(end)}`
      onChange(next)
      requestAnimationFrame(() => { el.selectionStart = el.selectionEnd = start + 4 })
    }
  }

  return (
    <div className="editor">
      <div className="editor-gutter" ref={gutterRef} aria-hidden="true">
        {Array.from({ length: lines }, (_, i) => <div key={i}>{i + 1}</div>)}
      </div>
      <textarea
        ref={textareaRef}
        className="editor-text"
        value={value}
        onChange={e => onChange(e.target.value)}
        onKeyDown={onKeyDown}
        onScroll={e => { if (gutterRef.current) gutterRef.current.scrollTop = e.target.scrollTop }}
        spellCheck={false}
        autoCapitalize="off"
        autoComplete="off"
        aria-label="Test code"
      />
    </div>
  )
}

export default function TestEditor() {
  const { id } = useParams()
  const editing = !!id
  const navigate = useNavigate()
  const { session, notify, openRunDialog, activeRun, health } = usePortal()
  const isAdmin = !!session?.is_admin
  const catalog = useData(Q.tests())
  const existing = useData(editing ? Q.customTest(id) : ['custom-test:new', async () => null])

  const [form, setForm] = useState(null)
  const [analysis, setAnalysis] = useState(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [newModule, setNewModule] = useState(false)
  const textareaRef = useRef(null)
  const fileRef = useRef(null)

  // Initialise the form once the data is available.
  const loaded = editing ? existing.data : true
  if (!form && loaded) {
    setForm(editing
      ? { module: existing.data.module, filename: existing.data.filename, description: existing.data.description || '', content: existing.data.content }
      : { module: 'lead', filename: 'test_', description: '', content: TEMPLATE })
  }

  const currentModule = form?.module
  const modules = useMemo(() => {
    const keys = new Set((catalog.data?.modules || []).map(m => m.key))
    if (currentModule) keys.add(currentModule)
    return [...keys].sort()
  }, [catalog.data, currentModule])

  // Live syntax check (debounced).
  const content = form?.content
  useEffect(() => {
    if (!isAdmin || content == null) return undefined
    const t = setTimeout(() => {
      api.analyseTest(content).then(setAnalysis).catch(() => {})
    }, 500)
    return () => clearTimeout(t)
  }, [content, isAdmin])

  const set = key => value => setForm(f => ({ ...f, [key]: value }))

  function insertSnippet(code) {
    const el = textareaRef.current
    const pos = el ? el.selectionEnd : form.content.length
    const before = form.content.slice(0, pos).replace(/\s*$/, '\n\n')
    const next = `${before}${code.trim()}\n${form.content.slice(pos)}`
    set('content')(next)
    requestAnimationFrame(() => el?.focus())
  }

  function upload(e) {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    if (file.size > 100_000) { notify({ tone: 'error', title: 'File is larger than 100 KB' }); return }
    file.text().then(text => {
      setForm(f => ({
        ...f,
        content: text.replace(/\r\n/g, '\n'),
        filename: /^test_[a-z0-9_]+\.py$/.test(file.name.toLowerCase()) ? file.name.toLowerCase() : f.filename,
      }))
      notify({ tone: 'info', title: `Loaded ${file.name}`, duration: 2500 })
    })
  }

  async function save(andRun) {
    setBusy(andRun ? 'run' : 'save'); setError('')
    const body = {
      module: form.module.trim().toLowerCase(),
      filename: form.filename.trim().toLowerCase().replace(/(\.py)?$/, '.py'),
      description: form.description,
      content: form.content,
    }
    try {
      const saved = editing ? await api.updateTest(id, body) : await api.createTest(body)
      notify({ tone: 'success', title: editing ? 'Test saved' : 'Test created', text: saved.path, duration: 3500 })
      await fetchQuery('tests', () => api.tests())
      fetchQuery(`custom-test:${saved.id}`, () => api.customTest(saved.id))
      if (andRun) {
        const names = analysis?.tests || []
        openRunDialog({
          mode: 'tests',
          nodeids: names.map(n => `${saved.path}::${n}`),
          label: saved.filename,
        })
      }
      if (!editing) navigate(`/tests/edit/${saved.id}`, { replace: true })
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy('')
    }
  }

  async function remove() {
    if (!window.confirm(`Delete ${existing.data.path}? Its run history is kept.`)) return
    try {
      await api.deleteTest(id)
      await fetchQuery('tests', () => api.tests())
      notify({ tone: 'success', title: 'Test deleted', duration: 3000 })
      navigate('/tests')
    } catch (e) {
      notify({ tone: 'error', title: 'Could not delete', text: e.message })
    }
  }

  const crumbs = (
    <nav className="breadcrumbs" aria-label="Breadcrumb">
      <Link to="/tests">Test cases</Link><ChevronRight size={13} aria-hidden="true" />
      <span aria-current="page">{editing ? existing.data?.filename || 'Edit test' : 'New test'}</span>
    </nav>
  )

  if (session && !isAdmin) {
    return (
      <>
        {crumbs}
        <Card>
          <EmptyState icon={Lock} title="Admin access required" action={<Link className="btn" to="/settings">Go to Settings to sign in</Link>}>
            Tests run as code on the server, so only admins can write or change them.
          </EmptyState>
        </Card>
      </>
    )
  }

  if (editing && existing.error) {
    return <>{crumbs}<Card><EmptyState icon={CircleX} title="Test file not found" action={<Link className="btn" to="/tests">Back to tests</Link>} /></Card></>
  }

  if (!form) return <>{crumbs}<Card><SkeletonRows rows={10} /></Card></>

  const path = `tests/api/${form.module || '…'}/${form.filename || '…'}`
  const canSave = analysis?.ok && analysis.tests.length > 0 && !busy

  return (
    <>
      {crumbs}
      <div className="page-head">
        <div>
          <div className="eyebrow">{editing ? 'EDIT TEST' : 'NEW TEST'}</div>
          <h1 className="mono" style={{ fontSize: 24, letterSpacing: '-0.02em' }}>{path}</h1>
          <p>Write pytest code or upload a .py file. It runs with the same fixtures as the repository tests.</p>
        </div>
        <div className="actions">
          {editing && <button className="btn ghost" onClick={remove}><Trash2 size={14} /> Delete</button>}
          <button className="btn" onClick={() => save(false)} disabled={!canSave}>
            {busy === 'save' ? <Loader size={14} className="spin" /> : <Save size={14} />} Save
          </button>
          <button className="btn primary" onClick={() => save(true)} disabled={!canSave || !!activeRun || !health}>
            {busy === 'run' ? <Loader size={14} className="spin" /> : <Play size={14} />} Save &amp; run
          </button>
        </div>
      </div>

      {error && <Alert tone="danger">{error}</Alert>}

      <div className="editor-layout">
        <Card flush>
          <div className="toolbar">
            <label className="field inline">
              Module
              {newModule ? (
                <input className="input mono" value={form.module} onChange={e => set('module')(e.target.value)} placeholder="case" style={{ width: 140 }} autoFocus />
              ) : (
                <select
                  className="select"
                  value={form.module}
                  onChange={e => (e.target.value === '__new' ? (setNewModule(true), set('module')('')) : set('module')(e.target.value))}
                >
                  {modules.map(m => <option key={m} value={m}>{m}</option>)}
                  <option value="__new">+ New module…</option>
                </select>
              )}
            </label>
            <label className="field inline">
              File
              <input className="input mono" value={form.filename} onChange={e => set('filename')(e.target.value)} placeholder="test_lead_rules.py" style={{ width: 230 }} />
            </label>
            <div className="grow" />
            <input ref={fileRef} type="file" accept=".py,text/x-python" hidden onChange={upload} />
            <button className="btn sm" onClick={() => fileRef.current?.click()}><FileUp size={13} /> Upload .py</button>
          </div>
          <CodeEditor value={form.content} onChange={set('content')} textareaRef={textareaRef} />
          <div className={`editor-status ${analysis ? (analysis.ok ? 'ok' : 'bad') : ''}`} role="status" aria-live="polite">
            {!analysis ? 'Checking…'
              : !analysis.ok ? <><CircleX size={14} aria-hidden="true" /> {analysis.error}</>
              : analysis.tests.length ? <><CircleCheck size={14} aria-hidden="true" /> Valid Python · {analysis.tests.length} test{analysis.tests.length === 1 ? '' : 's'}: <span className="mono">{analysis.tests.join(', ')}</span></>
              : <><CircleX size={14} aria-hidden="true" /> No tests found: name functions test_…</>}
          </div>
        </Card>

        <div className="stack">
          <Card title="Description" sub="Optional, shown in the catalog">
            <input className="input" style={{ width: '100%' }} value={form.description} onChange={e => set('description')(e.target.value)} maxLength={200} placeholder="Lead validation rules" />
          </Card>
          <Card title="Insert snippet" sub="Added at the cursor" flush>
            <div className="row-list">
              {SNIPPETS.map(s => (
                <button key={s.label} className="snippet" onClick={() => insertSnippet(s.code)}>{s.label}</button>
              ))}
            </div>
          </Card>
          <Card title="Available fixtures">
            <dl className="fixtures">
              <dt><code>sf_client</code></dt>
              <dd>Signed-in client for the selected org: <code>get</code>, <code>post</code>, <code>patch</code>, <code>delete</code> with paths like <code>/services/data/…</code>. Returns <code>requests</code> responses.</dd>
              <dt><code>metadata_service</code></dt>
              <dd><code>get_field(obj, field)</code>, <code>get_picklist_values(obj, field)</code>, <code>get_object_metadata(obj)</code>.</dd>
              <dt>Tags</dt>
              <dd><code>@pytest.mark.smoke</code>, <code>regression</code>, <code>negative</code>, <code>metadata</code>… filter runs by tag.</dd>
            </dl>
          </Card>
        </div>
      </div>
    </>
  )
}
