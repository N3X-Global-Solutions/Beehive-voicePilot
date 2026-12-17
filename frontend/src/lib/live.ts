import { useEffect, useLayoutEffect, useRef } from 'react'

/** Live updates from the server (GET /api/events, Server-Sent Events): small notices such as
 *  "call X changed". A notice carries no data: the page fetches what it shows through the API.
 *  A commit that changes many rows at once (a CSV import) sends a resync instead.
 *
 *  One stream per tab, opened while any page listens and closed a little after the last one
 *  stops. While the stream is down (network, server restart), listeners get a resync every
 *  FALLBACK_MS instead, so pages still refresh slowly; when it comes back they get one resync to
 *  catch up on what they missed. A tab hidden for HIDDEN_CLOSE_MS closes its stream; it reopens,
 *  with a resync, when the tab is shown again. */

export const KINDS = ['call', 'lead', 'campaign', 'entry', 'callback', 'whatsapp'] as const
export type Kind = (typeof KINDS)[number]
/** What changed: a row's kind and id, its status, and the ids it belongs to (the backend's
 *  app/core/events.py says which kind carries which). */
export type Notice = { kind: Kind; id: string; status?: string; client_id?: string; agent_id?: string; lead_id?: string; campaign_id?: string }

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
  for (const kind of KINDS) es.addEventListener(kind, (e) => dispatch(kind, e))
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

/** Runs `onNotice` for each live notice of the given kind(s), and `onResync` whenever the page
 *  should fetch everything again (after the stream was down, every 30 s while it is, or after a
 *  bulk change). Both always see the latest props: no need to memoize them. */
export function useLive(kinds: Kind | readonly Kind[], onNotice: (n: Notice) => void, onResyncFn: () => void) {
  const latest = useRef({ onNotice, onResyncFn })
  useLayoutEffect(() => {
    latest.current = { onNotice, onResyncFn }
  })
  const key = typeof kinds === 'string' ? kinds : kinds.join(',')
  useEffect(() => {
    const stops = (key.split(',') as Kind[]).map((kind) => listen(kind, (n) => latest.current.onNotice(n)))
    stops.push(onResync(() => latest.current.onResyncFn()))
    return () => stops.forEach((stop) => stop())
  }, [key])
}

const RELOAD_DELAY_MS = 500 // notices that come together cause one reload

/** Runs a reload soon, once for notices that come together, never two at a time (one asked for
 *  during another runs after it), and not while the tab is hidden (it runs when shown again). */
class Reloader {
  private timer: number | undefined
  private running = false
  private again = false
  private stale = false
  private stopped = false
  private readonly run: () => Promise<unknown> | void

  constructor(run: () => Promise<unknown> | void) {
    this.run = run
  }

  schedule = () => {
    if (this.stopped) return
    if (document.hidden) this.stale = true
    else if (this.running) this.again = true
    else if (this.timer === undefined) this.timer = window.setTimeout(this.fire, RELOAD_DELAY_MS)
  }

  shown = () => {
    if (document.hidden || !this.stale) return
    this.stale = false
    this.schedule()
  }

  stop() {
    this.stopped = true
    window.clearTimeout(this.timer)
  }

  private fire = async () => {
    this.timer = undefined
    this.running = true
    try {
      await this.run()
    } catch {
      // the page shows its own error; the next notice or resync tries again
    } finally {
      this.running = false
      if (this.again) {
        this.again = false
        this.schedule()
      }
    }
  }
}

/** Calls `reload` when a notice of the given kind(s) matches, and on every resync: for what isn't
 *  a paged list (counts, a header, a dialog). Notices that come together cause one reload, reloads
 *  never overlap, and a hidden tab reloads when it is shown again instead. `match` and `reload`
 *  always see the latest props. */
export function useLiveReload(kinds: Kind | readonly Kind[], match: (n: Notice) => boolean, reload: () => Promise<unknown> | void) {
  const latest = useRef({ match, reload })
  useLayoutEffect(() => {
    latest.current = { match, reload }
  })
  const reloader = useRef<Reloader | null>(null)
  useEffect(() => {
    const r = new Reloader(() => latest.current.reload())
    reloader.current = r
    document.addEventListener('visibilitychange', r.shown)
    return () => {
      document.removeEventListener('visibilitychange', r.shown)
      r.stop()
      reloader.current = null
    }
  }, [])
  useLive(
    kinds,
    (n) => latest.current.match(n) && reloader.current?.schedule(),
    () => reloader.current?.schedule(),
  )
}
