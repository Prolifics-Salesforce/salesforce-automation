import { useEffect, useMemo, useState } from 'react'
import { Info, Play, TriangleAlert } from 'lucide-react'
import { Link } from 'react-router'
import { usePortal } from '../context/PortalContext'
import { api } from '../lib/api'
import { plural } from '../lib/format'
import { Alert, Modal, SkeletonRows } from './ui'

/**
 * preset: { mode: 'all' | 'modules' | 'tests', modules?: [], nodeids?: [], marker?, label?, platform? }
 */
function instanceHint(inst) {
  if (!inst) return ''
  const guard = inst.treated_as_production && !inst.allow_writes
    ? ' · production: tests that create records are skipped'
    : ''
  return `${inst.host || ''}${guard}`
}

export default function RunDialog({ preset }) {
  const { closeRunDialog, startRun, platform: currentPlatform } = usePortal()
  const platform = preset?.platform || currentPlatform
  const sn = platform === 'servicenow'
  const [catalog, setCatalog] = useState(null)
  const [error, setError] = useState(null)
  const [mode, setMode] = useState(preset?.mode || 'all')
  const [modules, setModules] = useState(preset?.modules || [])
  const [marker, setMarker] = useState(preset?.marker || '')
  const [connections, setConnections] = useState(null)
  const [connectionId, setConnectionId] = useState('')
  const nodeids = useMemo(() => preset?.nodeids || [], [preset])

  useEffect(() => {
    api.tests({ platform }).then(setCatalog).catch(setError)
    const targets = sn ? api.snInstances().then(d => d.instances || []) : api.connections().then(d => d.connections || [])
    targets.then(list => {
      setConnections(list)
      const preferred = list.find(c => String(c.id) === String(preset?.connectionId)) || list.find(c => c.is_default) || list[0]
      if (preferred) setConnectionId(String(preferred.id))
    }).catch(() => setConnections([]))
  }, [preset, platform, sn])

  const matching = useMemo(() => {
    if (!catalog) return []
    let list = catalog.tests
    if (mode === 'modules') list = list.filter(t => modules.includes(t.module))
    if (mode === 'tests') list = list.filter(t => nodeids.includes(t.nodeid))
    if (marker) list = list.filter(t => t.markers.includes(marker))
    return list
  }, [catalog, mode, modules, nodeids, marker])

  function toggleModule(key) {
    setModules(m => (m.includes(key) ? m.filter(k => k !== key) : [...m, key]))
  }

  function submit() {
    const selection = { modules: [], nodeids: [], marker: marker || null, connection_id: connectionId || null, platform }
    let label = sn ? 'ServiceNow full suite' : 'Full suite'
    if (mode === 'modules') {
      selection.modules = modules
      label = catalog.modules.filter(m => modules.includes(m.key)).map(m => m.label).join(', ')
    }
    if (mode === 'tests') {
      selection.nodeids = nodeids
      label = preset?.label || plural(nodeids.length, 'selected test')
    }
    if (marker) label += ` · @${marker}`
    const org = connections?.find(c => String(c.id) === connectionId)
    if (org) label += ` → ${org.name}`
    startRun(selection, label)
  }

  const screenTests = sn ? matching.filter(t => t.markers.includes('ui')).length : 0
  const canRun = catalog && matching.length > 0 && (mode !== 'modules' || modules.length > 0)
    && (!sn || (connections && connections.length > 0))

  useEffect(() => {
    const onKey = e => {
      if (e.key === 'Enter' && !e.shiftKey && e.target.tagName !== 'BUTTON' && e.target.tagName !== 'SELECT' && canRun) {
        e.preventDefault()
        submit()
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  })

  return (
    <Modal
      title={sn ? 'Run ServiceNow tests' : 'Run tests'}
      onClose={closeRunDialog}
      footer={(
        <>
          <span style={{ color: 'var(--ink-2)', fontSize: 13 }} aria-live="polite">
            {catalog ? <>Will run <strong style={{ color: 'var(--ink)' }}>{plural(matching.length, 'test')}</strong></> : 'Loading…'}
          </span>
          <div style={{ display: 'flex', gap: 8 }}>
            <button className="btn" onClick={closeRunDialog}>Cancel</button>
            <button className="btn primary" onClick={submit} disabled={!canRun}>
              <Play size={14} /> Start run <kbd>↵</kbd>
            </button>
          </div>
        </>
      )}
    >
      {connections && !connections.length && (sn ? (
        <Alert tone="warning" icon={TriangleAlert}>
          No ServiceNow instance is added yet.{' '}
          <Link to="/settings" onClick={closeRunDialog}>Add one in Settings</Link> to run these tests.
        </Alert>
      ) : (
        <Alert tone="warning" icon={TriangleAlert}>
          No Salesforce org is connected, so tests that call Salesforce will error.{' '}
          <Link to="/settings" onClick={closeRunDialog}>Add an org in Settings</Link>.
        </Alert>
      ))}
      {error && <Alert tone="danger">Could not load the test catalog: {error.message}</Alert>}
      {!catalog && !error && <SkeletonRows rows={3} />}

      {catalog && (
        <>
          <fieldset style={{ border: 0, padding: 0, margin: 0 }}>
            <legend className="sr-only">Scope</legend>
            <div className="choice-list">
              <label className={`choice ${mode === 'all' ? 'checked' : ''}`}>
                <input type="radio" name="scope" checked={mode === 'all'} onChange={() => setMode('all')} />
                <div>
                  <div className="title">Full suite</div>
                  <div className="desc">Every test in the repository ({plural(catalog.tests.length, 'test')}).</div>
                </div>
              </label>

              <div className={`choice ${mode === 'modules' ? 'checked' : ''}`} onClick={() => setMode('modules')}>
                <input id="scope-modules" type="radio" name="scope" checked={mode === 'modules'} onChange={() => setMode('modules')} />
                <div style={{ flex: 1 }}>
                  <label htmlFor="scope-modules" className="title" style={{ cursor: 'pointer', display: 'block' }}>Selected modules</label>
                  <div className="desc">Run one or more functional areas.</div>
                  {mode === 'modules' && (
                    <div className="module-picks">
                      {catalog.modules.map(m => (
                        <label key={m.key} className={m.test_count ? '' : 'disabled'}>
                          <input
                            type="checkbox"
                            disabled={!m.test_count}
                            aria-label={`${m.label} (${m.test_count || 'no'} tests)`}
                            checked={modules.includes(m.key)}
                            onChange={() => toggleModule(m.key)}
                          />
                          {m.label}
                          <span className="count">{m.test_count || 'none'}</span>
                        </label>
                      ))}
                    </div>
                  )}
                </div>
              </div>

              {nodeids.length > 0 && (
                <label className={`choice ${mode === 'tests' ? 'checked' : ''}`}>
                  <input type="radio" name="scope" checked={mode === 'tests'} onChange={() => setMode('tests')} />
                  <div>
                    <div className="title">{preset?.label || 'Selected tests'}</div>
                    <div className="desc">{plural(nodeids.length, 'test')} chosen.</div>
                  </div>
                </label>
              )}
            </div>
          </fieldset>

          {connections?.length > 0 && (
            <label className="field">
              {sn ? 'ServiceNow instance' : 'Salesforce org'}
              <select className="select" value={connectionId} onChange={e => setConnectionId(e.target.value)}>
                {connections.map(c => (
                  <option key={c.id} value={String(c.id)}>
                    {c.name}{c.environment ? ` (${c.environment.toUpperCase()})` : ''}{c.is_default ? ' · default' : ''}
                  </option>
                ))}
              </select>
              <span className="hint">{sn ? instanceHint(connections.find(c => String(c.id) === connectionId))
                : connections.find(c => String(c.id) === connectionId)?.login_host}</span>
            </label>
          )}

          <label className="field">
            Tag filter
            <select className="select" value={marker} onChange={e => setMarker(e.target.value)}>
              <option value="">All tests (no tag filter)</option>
              {catalog.markers.map(m => (
                <option key={m.name} value={m.name}>@{m.name} — {m.description}</option>
              ))}
            </select>
            <span className="hint">Only tests tagged with this pytest marker will run.</span>
          </label>

          {screenTests > 0 && (
            <Alert tone="info" icon={Info}>
              {plural(screenTests, 'screen test')} in this selection {screenTests === 1 ? 'needs' : 'need'} a browser.
              The website has none, so {screenTests === 1 ? 'it is' : 'they are'} reported as skipped here;
              GitHub Actions runs them and sends the results to this portal.
            </Alert>
          )}

          {catalog && matching.length === 0 && (mode !== 'modules' || modules.length > 0) && (
            <Alert tone="warning" icon={TriangleAlert}>No tests match this selection.</Alert>
          )}
        </>
      )}
    </Modal>
  )
}
