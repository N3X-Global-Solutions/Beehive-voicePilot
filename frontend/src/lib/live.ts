import { useEffect, useLayoutEffect, useRef } from 'react'

/** Live updates from the server (GET /api/events, Server-Sent Events): small notices such as
 *  "call X changed". A notice carries no data: the page fetches what it shows through the API.
 *
 *  One stream per tab, opened while any page listens and closed a little after the last one
 *  stops. While the stream is down (network, server restart), listeners get a resync every
 *  FALLBACK_MS instead, so pages still refresh slowly; when it comes back they get one resync to
 *  catch up on what they missed. A tab hidden for HIDDEN_CLOSE_MS closes its stream; it reopens,
 *  with a resync, when the tab is shown again. */

export type CallNotice = { kind: 'call'; id: string; agent_id: string; status: string }
export type Notice = CallNotice
type Kind = Notice['kind']

const FALLBACK_MS = 30_000
const HIDDEN_CLOSE_MS = 60_000
const IDLE_CLOSE_MS = 5_000 // between pages, so moving from one page to the next keeps the stream
const RETRY_MAX_MS = 120_000

const listeners = new Map<Kind, Set<(n: Notice) => void>>()
const resyncers = new Set<() => void>()
let source: EventSource | null = null
let everOpen = false // the stream was open before, so its next open is a reconnect (resync)
let down = false
let retryMs = FALLBACK_MS
let retryTimer: number | undefined
let fallbackTimer: number | undefined
let closeTimer: number | undefined

const listening = () => resyncers.size > 0 || [...listeners.values()].some((set) => set.size > 0)

function resyncAll() {
  for (const fn of [...resyncers]) fn()
}

function setDown(isDown: boolean) {
  if (isDown === down) return // the browser retries every few seconds: keep the one fallback timer
  down = isDown
  window.clearInterval(fallbackTimer)
  fallbackTimer = isDown ? window.setInterval(() => !document.hidden && resyncAll(), FALLBACK_MS) : undefined
}

function open() {
  window.clearTimeout(closeTimer)
  window.clearTimeout(retryTimer)
  if (source || !listening() || typeof EventSource === 'undefined') return
  const es = new EventSource('/api/events')
  source = es
  es.onopen = () => {
    retryMs = FALLBACK_MS
    const reconnect = everOpen || down
    everOpen = true
    setDown(false)
    if (reconnect) resyncAll()
  }
  es.onerror = () => {
    if (source !== es) return
    setDown(true)
    if (es.readyState === EventSource.CLOSED) {
      // The browser gave up (an error status such as 401, or a proxy refusing): try again later.
      source = null
      retryTimer = window.setTimeout(open, retryMs)
      retryMs = Math.min(retryMs * 2, RETRY_MAX_MS)
    } // else the browser is reconnecting by itself
  }
  es.addEventListener('call', (e) => dispatch('call', e))
  es.addEventListener('resync', resyncAll) // this tab fell behind: everything again
}

/** forget: no page listens any more, so the next open is a fresh start (the page that opens it
 *  has just loaded), not a reconnect to resync after. */
function close(forget: boolean) {
  window.clearTimeout(retryTimer)
  source?.close()
  source = null
  setDown(false)
  if (forget) everOpen = false
}

function dispatch(kind: Kind, e: MessageEvent) {
  let notice: Notice
  try {
    notice = JSON.parse(e.data)
  } catch {
    return
  }
  for (const fn of [...(listeners.get(kind) ?? [])]) fn(notice)
}

function scheduleClose(ms: number) {
  window.clearTimeout(closeTimer)
  closeTimer = window.setTimeout(() => {
    if (!listening()) close(true)
    else if (document.hidden) close(false)
  }, ms)
}

if (typeof document !== 'undefined') {
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) scheduleClose(HIDDEN_CLOSE_MS)
    else if (listening()) {
      if (source) window.clearTimeout(closeTimer)
      else open() // its onopen resyncs: the tab missed notices while closed
    }
  })
}

function listen(kind: Kind, fn: (n: Notice) => void) {
  if (!listeners.has(kind)) listeners.set(kind, new Set())
  listeners.get(kind)!.add(fn)
  open()
  return () => {
    listeners.get(kind)!.delete(fn)
    if (!listening()) scheduleClose(IDLE_CLOSE_MS)
  }
}

function onResync(fn: () => void) {
  resyncers.add(fn)
  open()
  return () => {
    resyncers.delete(fn)
    if (!listening()) scheduleClose(IDLE_CLOSE_MS)
  }
}

/** Runs `onNotice` for each live notice of `kind`, and `onResync` whenever the page should fetch
 *  everything again (after the stream was down, or every 30 s while it is). Both always see the
 *  latest props: no need to memoize them. */
export function useLive(kind: Kind, onNotice: (n: Notice) => void, onResyncFn: () => void) {
  const latest = useRef({ onNotice, onResyncFn })
  useLayoutEffect(() => {
    latest.current = { onNotice, onResyncFn }
  })
  useEffect(() => {
    const stopNotices = listen(kind, (n) => latest.current.onNotice(n))
    const stopResync = onResync(() => latest.current.onResyncFn())
    return () => {
      stopNotices()
      stopResync()
    }
  }, [kind])
}
