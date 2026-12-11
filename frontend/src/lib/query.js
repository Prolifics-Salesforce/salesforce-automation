/*
 * Tiny stale-while-revalidate cache. Every query has a string key; data is
 * kept for the session so returning to a page renders instantly while a
 * fresh copy loads in the background. Prefetching (on hover) fills the
 * same cache before navigation.
 */
import { useCallback, useEffect, useRef, useSyncExternalStore } from 'react'
import { api } from './api'

const EMPTY = Object.freeze({ data: null, error: null, fetching: false, at: 0 })
const store = new Map()
const inflight = new Map()
const listeners = new Set()

function setEntry(key, patch) {
  store.set(key, { ...(store.get(key) || EMPTY), ...patch })
  listeners.forEach(l => l())
}

function subscribe(listener) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

/** Put known data in the cache (e.g. a record the server just returned). */
export function setQueryData(key, data) {
  setEntry(key, { data, error: null, fetching: false, at: Date.now() })
}

export function fetchQuery(key, fn) {
  if (inflight.has(key)) return inflight.get(key)
  setEntry(key, { fetching: true })
  const promise = Promise.resolve()
    .then(fn)
    .then(data => setEntry(key, { data, error: null, fetching: false, at: Date.now() }))
    .catch(error => setEntry(key, { error, fetching: false }))
    .finally(() => inflight.delete(key))
  inflight.set(key, promise)
  return promise
}

/** Warm the cache unless the entry is fresh. */
export function prefetchQuery([key, fn], maxAgeMs = 15000) {
  const entry = store.get(key)
  if (entry && Date.now() - entry.at < maxAgeMs) return
  fetchQuery(key, fn)
}

export function peekQuery(key) {
  return store.get(key)?.data ?? null
}

/** Query definitions: [key, fetcher]. */
export const Q = {
  stats: (window = 30, kind = 'pytest') => [`stats:${kind}:${window}`, () => api.stats(window, kind)],
  apex: connectionId => [`apex:${connectionId || ''}`, () => api.apex({ connectionId })],
  tests: (platform = 'salesforce') => [`tests:${platform}`, () => api.tests({ platform })],
  runs: params => [`runs:${JSON.stringify(params)}`, () => api.runs(params)],
  run: id => [`run:${id}`, () => api.run(id)],
  config: () => ['config', () => api.config()],
  connections: () => ['connections', () => api.connections()],
  snInstances: () => ['sn-instances', () => api.snInstances()],
  schedules: () => ['schedules', () => api.schedules()],
  tokens: () => ['tokens', () => api.tokens()],
  alerts: () => ['alerts', () => api.alerts()],
  activity: (page = 1) => [`activity:${page}`, () => api.activity({ limit: 50, offset: (page - 1) * 50 })],
  knownIssues: () => ['known-issues', () => api.knownIssues()],
  customTest: id => [`custom-test:${id}`, () => api.customTest(id)],
}

/**
 * Subscribe to a query. Refetches on mount, when the key changes, and when
 * `version` changes (bumped after a run finishes).
 */
export function useQuery([key, fn], version = 0) {
  const entry = useSyncExternalStore(subscribe, () => store.get(key) || EMPTY)
  const fnRef = useRef(fn)

  useEffect(() => { fnRef.current = fn })

  useEffect(() => {
    fetchQuery(key, () => fnRef.current())
  }, [key, version])

  const reload = useCallback(
    (override) => fetchQuery(key, override || (() => fnRef.current())),
    [key],
  )

  return {
    data: entry.data,
    error: entry.data ? null : entry.error,
    staleError: entry.error,
    loading: !entry.data && !entry.error,
    fetching: entry.fetching,
    reload,
  }
}
