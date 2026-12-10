import { useEffect, useLayoutEffect, useRef, useState } from 'react'

export const reducedMotion = () =>
  window.matchMedia?.('(prefers-reduced-motion: reduce)').matches

/**
 * Measures the child marked data-active="true" inside a container so a
 * sliding indicator (nav pill, segmented thumb, tab underline) can follow it.
 * The first measurement is applied without a transition.
 */
export function useIndicator(dep) {
  const ref = useRef(null)
  const [box, setBox] = useState(null)

  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return undefined
    const measure = () => {
      const active = el.querySelector('[data-active="true"]')
      setBox(prev => {
        if (!active) return null
        const next = { x: active.offsetLeft, w: active.offsetWidth, animate: !!prev }
        return prev && prev.x === next.x && prev.w === next.w ? prev : next
      })
    }
    measure()
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    return () => ro.disconnect()
  }, [dep])

  const style = box
    ? { transform: `translateX(${box.x}px)`, width: box.w, transition: box.animate ? undefined : 'none' }
    : { opacity: 0 }
  return [ref, style]
}

/** Ticks once a second; for elapsed timers. */
export function useNow(active = true) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!active) return undefined
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [active])
  return now
}

/** Delays unmount so an exit animation can play. */
export function useExit(onDone, ms = 160) {
  const [closing, setClosing] = useState(false)
  const timer = useRef(null)
  useEffect(() => () => clearTimeout(timer.current), [])
  const close = () => {
    if (closing) return
    if (reducedMotion()) { onDone(); return }
    setClosing(true)
    timer.current = setTimeout(onDone, ms)
  }
  return [closing, close]
}

/** Is the user typing in a field (so single-key shortcuts should not fire)? */
export function isTyping(event) {
  const t = event.target
  return t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))
}

const FOCUSABLE = 'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea, [href], [tabindex]:not([tabindex="-1"])'

/** Traps focus inside `ref`, closes on Escape, restores focus on unmount. */
export function useDialog(ref, onClose) {
  const closeRef = useRef(onClose)
  useEffect(() => { closeRef.current = onClose })

  useEffect(() => {
    const previous = document.activeElement
    const node = ref.current
    const items = () => Array.from(node.querySelectorAll(FOCUSABLE))
    if (!node.contains(document.activeElement)) items()[0]?.focus()

    const onKey = e => {
      if (e.key === 'Escape') { e.preventDefault(); closeRef.current() }
      if (e.key === 'Tab') {
        const list = items()
        if (!list.length) return
        const first = list[0]
        const last = list[list.length - 1]
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus() }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus() }
      }
    }
    document.addEventListener('keydown', onKey)
    const overflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.removeEventListener('keydown', onKey)
      document.body.style.overflow = overflow
      previous?.focus?.()
    }
  }, [ref])
}
