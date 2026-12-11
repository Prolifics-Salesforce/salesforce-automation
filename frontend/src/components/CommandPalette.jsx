import { useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import {
  ArrowRight, FlaskConical, History, LayoutDashboard, Moon, Play, Search,
  Server, Sun, Boxes, CircleDot, FilePlus, Repeat,
} from 'lucide-react'
import { usePortal } from '../context/PortalContext'
import { peekQuery } from '../lib/query'
import { prefetchRoute } from '../lib/routes'
import { useDialog, useExit } from '../lib/hooks'
import { RUN_STATUS } from '../lib/status'
import { relativeTime } from '../lib/format'

function matches(text, query) {
  const hay = text.toLowerCase()
  return query.toLowerCase().split(/\s+/).filter(Boolean).every(w => hay.includes(w))
}

export default function CommandPalette({ onClose }) {
  const navigate = useNavigate()
  const { openRunDialog, theme, toggleTheme, activeRun, health, session, platform, setPlatform } = usePortal()
  const [query, setQuery] = useState('')
  const [index, setIndex] = useState(0)
  const ref = useRef(null)
  const listRef = useRef(null)
  const [closing, close] = useExit(onClose, 140)
  useDialog(ref, close)

  const items = useMemo(() => {
    const sn = platform === 'servicenow'
    const catalog = peekQuery(`tests:${platform}`)
    const stats = peekQuery(`stats:${sn ? 'sn' : 'pytest'}:30`)
    const canRun = !activeRun && !!health
    const go = to => () => navigate(to)
    const canWrite = !sn && !!(session?.browser_tests && session?.can_manage)
    const other = sn ? 'Salesforce' : 'ServiceNow'

    const all = [
      { group: 'Go to', icon: LayoutDashboard, label: 'Dashboard', hint: 'G D', href: '/', run: go('/') },
      { group: 'Go to', icon: History, label: 'Test runs', hint: 'G R', href: '/runs', run: go('/runs') },
      { group: 'Go to', icon: FlaskConical, label: 'Test cases', hint: 'G T', href: '/tests', run: go('/tests') },
      { group: 'Go to', icon: Server, label: 'Settings · orgs and instances', hint: 'G E', href: '/settings', run: go('/settings') },
      { group: 'Actions', icon: Repeat, label: `Switch to ${other}`, run: () => setPlatform(sn ? 'salesforce' : 'servicenow') },
      canRun && { group: 'Actions', icon: Play, label: `Run ${sn ? 'ServiceNow' : ''} full suite…`.replace('  ', ' '), hint: 'R', run: () => openRunDialog({ mode: 'all', platform }) },
      canWrite && { group: 'Actions', icon: FilePlus, label: 'Write a new test…', href: '/tests/new', run: go('/tests/new') },
      { group: 'Actions', icon: theme === 'dark' ? Sun : Moon, label: `Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`, run: toggleTheme },
      ...(canRun ? (catalog?.modules || []).filter(m => m.test_count).map(m => ({
        group: 'Actions', icon: Boxes, label: `Run ${m.label}…`, hint: `${m.test_count}`,
        run: () => openRunDialog({ mode: 'modules', modules: [m.key], platform }),
      })) : []),
      ...(stats?.trend || []).slice(-6).reverse().map(r => ({
        group: 'Recent runs', icon: CircleDot, label: `Run #${r.id} · ${RUN_STATUS[r.status]?.label || r.status} · ${r.scope_label || 'Full suite'}`,
        hint: relativeTime(r.started_at), href: `/runs/${r.id}`, run: go(`/runs/${r.id}`),
      })),
      ...(catalog?.tests || []).map(t => ({
        group: 'Tests', icon: FlaskConical, label: t.name, hint: t.module,
        href: '/tests', run: go(`/tests?q=${encodeURIComponent(t.name)}`), search: `${t.name} ${t.nodeid} ${t.doc || ''}`,
      })),
    ].filter(Boolean)

    const q = query.trim()
    if (!q) return all.filter(i => i.group !== 'Tests')
    return all.filter(i => matches(i.search || `${i.label} ${i.group}`, q)).slice(0, 40)
  }, [query, navigate, openRunDialog, theme, toggleTheme, activeRun, health, session, platform, setPlatform])

  const active = Math.min(index, Math.max(items.length - 1, 0))

  function choose(item) {
    if (!item) return
    onClose()
    item.run()
  }

  function onKeyDown(e) {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      const next = (active + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % Math.max(items.length, 1)
      setIndex(next)
      listRef.current?.querySelector(`[data-index="${next}"]`)?.scrollIntoView({ block: 'nearest' })
    } else if (e.key === 'Enter') {
      e.preventDefault()
      choose(items[active])
    }
  }

  let lastGroup = null

  return (
    <div className={`overlay top ${closing ? 'closing' : ''}`} onMouseDown={e => { if (e.target === e.currentTarget) close() }}>
      <div className="palette" role="dialog" aria-modal="true" aria-label="Command menu" ref={ref}>
        <div className="palette-input">
          <Search size={18} aria-hidden="true" />
          <input
            autoFocus
            placeholder="Search pages, actions, runs and tests…"
            value={query}
            onChange={e => { setQuery(e.target.value); setIndex(0) }}
            onKeyDown={onKeyDown}
            role="combobox"
            aria-expanded="true"
            aria-controls="palette-list"
            aria-activedescendant={items[active] ? `palette-item-${active}` : undefined}
            aria-label="Command"
          />
          <kbd>Esc</kbd>
        </div>
        <div className="palette-list" id="palette-list" role="listbox" ref={listRef}>
          {!items.length && <div className="empty" style={{ padding: 32 }}><p>No results for “{query}”.</p></div>}
          {items.map((item, i) => {
            const header = item.group !== lastGroup ? item.group : null
            lastGroup = item.group
            return (
              <div key={`${item.group}-${item.label}-${i}`}>
                {header && <div className="palette-group" role="presentation">{header}</div>}
                <button
                  type="button"
                  id={`palette-item-${i}`}
                  role="option"
                  data-index={i}
                  aria-selected={i === active}
                  className="palette-item"
                  onMouseMove={() => { if (i !== active) setIndex(i) }}
                  onMouseEnter={() => item.href && prefetchRoute(item.href)}
                  onClick={() => choose(item)}
                  tabIndex={-1}
                >
                  <span className="pi-icon"><item.icon size={14} aria-hidden="true" /></span>
                  <span className="pi-text">{item.label}</span>
                  {item.hint && <span className="pi-hint">{item.hint}</span>}
                  {i === active && <ArrowRight size={14} aria-hidden="true" style={{ color: 'var(--ink-3)' }} />}
                </button>
              </div>
            )
          })}
        </div>
        <div className="palette-foot">
          <span><kbd>↑</kbd><kbd>↓</kbd> navigate</span>
          <span><kbd>↵</kbd> open</span>
          <span><kbd>Esc</kbd> close</span>
        </div>
      </div>
    </div>
  )
}
