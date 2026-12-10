/**
 * Failure grouping: tests that fail for the same reason share a signature,
 * so one root cause shows up as one group instead of N separate rows.
 * Record ids, quoted values and numbers are masked before comparing.
 */
// eslint-disable-next-line no-control-regex
const ANSI = /\u001b\[[0-9;]*[A-Za-z]/g

/** Terminal colour codes out of messages recorded before they were stripped. */
export function plain(text) {
  return text ? text.replace(ANSI, '') : text
}

/**
 * Error type plus its first few words, with ids, quoted values and numbers
 * masked: "AssertionError: Stage history should be New > ..." groups the
 * same failure across parametrized cases.
 */
export function signature(message) {
  if (!message) return 'No error message'
  const line = plain(message).split('\n')[0]
    .replace(/\b(?=[a-zA-Z0-9]*\d)[a-zA-Z0-9]{15}(?:[a-zA-Z0-9]{3})?\b/g, '‹id›')
    .replace(/'[^']*'|"[^"]*"/g, '‹…›')
    .replace(/\b\d+(?:\.\d+)?\b/g, '‹n›')
    .replace(/\s+/g, ' ')
    .trim()
  const colon = line.indexOf(': ')
  const type = colon > 0 && colon < 60 ? line.slice(0, colon) : ''
  const words = (type ? line.slice(colon + 2) : line).split(' ').slice(0, 6).join(' ')
  return `${type}|${words}`
}

/** [{ key, message, items }] sorted by size, largest first. */
export function groupFailures(items, getMessage) {
  const groups = new Map()
  items.forEach(item => {
    const message = plain(getMessage(item))
    const key = signature(message)
    if (!groups.has(key)) groups.set(key, { key, message: message || 'No error message', items: [] })
    groups.get(key).items.push(item)
  })
  return [...groups.values()].sort((a, b) => b.items.length - a.items.length)
}
