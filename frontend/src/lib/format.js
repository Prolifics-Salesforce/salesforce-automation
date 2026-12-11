export function formatDuration(ms) {
  if (ms == null) return '—'
  if (ms < 1000) return `${Math.round(ms)} ms`
  const s = ms / 1000
  if (s < 60) return `${s.toFixed(s < 10 ? 1 : 0)} s`
  const m = Math.floor(s / 60)
  return `${m}m ${Math.round(s % 60)}s`
}

export function formatSeconds(s) {
  if (s == null) return '—'
  return formatDuration(s * 1000)
}

export function formatDateTime(iso) {
  if (!iso) return '—'
  return new Date(iso).toLocaleString(undefined, {
    year: 'numeric', month: 'short', day: 'numeric',
    hour: '2-digit', minute: '2-digit',
  })
}

export function formatTime(iso) {
  if (!iso) return '—'
  return new Date(iso).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })
}

export function relativeTime(iso) {
  if (!iso) return '—'
  const diff = (Date.now() - new Date(iso).getTime()) / 1000
  if (diff < -45) {
    // In the future (next scheduled run).
    const ahead = -diff
    if (ahead < 3600) return `in ${Math.round(ahead / 60)} min`
    if (ahead < 86400) return `in ${Math.round(ahead / 3600)} h`
    if (ahead < 86400 * 7) return `in ${Math.round(ahead / 86400)} d`
    return formatDateTime(iso)
  }
  if (diff < 45) return 'just now'
  if (diff < 3600) return `${Math.round(diff / 60)} min ago`
  if (diff < 86400) return `${Math.round(diff / 3600)} h ago`
  if (diff < 86400 * 7) return `${Math.round(diff / 86400)} d ago`
  return formatDateTime(iso)
}

export function formatPct(value) {
  if (value == null) return '—'
  return `${Number(value).toFixed(value % 1 === 0 ? 0 : 1)}%`
}

export function plural(n, word, pluralWord) {
  return `${n} ${n === 1 ? word : (pluralWord || `${word}s`)}`
}

export function moduleLabel(key, modules) {
  return modules?.find(m => m.key === key)?.label
    || (key ? key.charAt(0).toUpperCase() + key.slice(1) : '—')
}

export function downloadFile(filename, content, type) {
  const blob = new Blob([content], { type })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

export function toCsv(rows, columns) {
  const esc = v => {
    const s = v == null ? '' : String(v)
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
  }
  return [
    columns.map(c => esc(c.label)).join(','),
    ...rows.map(r => columns.map(c => esc(c.value(r))).join(',')),
  ].join('\n')
}
