import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { Page } from './api'
import { parseDate } from './format'
import { useLive, type Kind, type Notice } from './live'

/** A list loaded a page at a time (cursor pagination) that stays current with live notices.
 *
 *  - The first page loads when `query` changes; loadMore() appends the next (wire it to the end
 *    of the list with <ListEnd>, so pages load as the reader scrolls).
 *  - A live notice fetches just the rows it names (fetchIds) and merges them: rows update in
 *    place, rows that stop matching the filters leave, and new rows go to the top. When the reader
 *    has scrolled down, new rows wait in `fresh` (a "N new" button) so the list doesn't jump.
 *  - After the stream was down, or while it is, the first page is fetched again and merged.
 *  - Notices that come while the tab is hidden are skipped; the list catches up when it is shown. */

export type LiveListOptions<T> = {
  /** The filters, serialized: a new value starts the list over. */
  query: string
  /** The notices to listen to: the rows' own kind, and any whose change shows in a row. */
  kind: Kind | readonly Kind[]
  fetchPage: (cursor?: string) => Promise<Page<T>>
  fetchIds: (ids: string[]) => Promise<Page<T>>
  /** List order: negative when a comes before b (newer first). */
  compare: (a: T, b: T) => number
  /** false for notices that can't concern this list (another agent's call): no fetch. */
  relevant?: (n: Notice) => boolean
  /** The rows a notice changes, given the rows loaded: by default the notice's own id. */
  idsOf?: (n: Notice, rows: T[]) => string[]
  /** Whether the top of the list is on screen, so new rows can go straight in. */
  atTop: () => boolean
}

type State<T> = {
  query: string // the query these rows are for
  items: T[] | null // null until the first page of this query
  next: string | null
  total: number | null
  error: string // the first page failed
  more: 'idle' | 'loading' | 'error'
  fresh: T[] // new rows waiting above, while the reader is scrolled down
}

const MAX_IDS = 100 // the API's limit; more notices than that at once fetch the first page instead
const NOTICE_DELAY_MS = 400 // notices that come together are fetched together

const empty = <T,>(query: string): State<T> => ({ query, items: null, next: null, total: null, error: '', more: 'idle', fresh: [] })

const fromPage = <T,>(query: string, page: Page<T>): State<T> => ({ ...empty<T>(query), items: page.items, next: page.next_cursor, total: page.total ?? null })

/** Rows fetched for notices (or a fresh first page) merged in. requested: ids whose absence means
 *  the row no longer matches the filters (or is gone), so it leaves the list. */
function mergeRows<T extends { id: string }>(s: State<T>, rows: T[], requested: Set<string>, compare: (a: T, b: T) => number, atTop: boolean): State<T> {
  const incoming = new Map(rows.map((r) => [r.id, r]))
  let total = s.total
  const keep = (list: T[]) =>
    list.flatMap((row) => {
      const update = incoming.get(row.id)
      if (update) {
        incoming.delete(row.id)
        return [update]
      }
      if (requested.has(row.id)) {
        if (total != null) total -= 1
        return []
      }
      return [row]
    })
  const items = keep(s.items ?? [])
  const fresh = keep(s.fresh)
  const top = items[0]
  const bottom = items[items.length - 1]
  for (const row of incoming.values()) {
    const above = !top || compare(row, top) < 0
    if (!above && s.next && compare(row, bottom) > 0) continue // past the loaded pages: it comes with paging
    if (total != null) total += 1
    if (above && top && !atTop) fresh.push(row)
    else items.push(row)
  }
  return { ...s, items: items.sort(compare), fresh: fresh.sort(compare), total }
}

export function useLiveList<T extends { id: string }>({ query, kind, fetchPage, fetchIds, compare, relevant, idsOf, atTop }: LiveListOptions<T>) {
  const [state, setState] = useState<State<T>>(() => empty(query))
  // The latest options and state for callbacks that outlive a render (timers, notices, the list
  // end asking for more). A layout effect: it runs before any child's effect can call loadMore().
  const latest = useRef({ query, fetchPage, fetchIds, compare, relevant, idsOf, atTop, state })
  useLayoutEffect(() => {
    latest.current = { query, fetchPage, fetchIds, compare, relevant, idsOf, atTop, state }
  })
  const pending = useRef(new Set<string>())
  const timer = useRef<number | undefined>(undefined)
  const stale = useRef(false) // notices were skipped while the tab was hidden
  const refreshing = useRef(false)
  const lastRefresh = useRef(0)
  const loadingCursor = useRef<string | null>(null)

  // The first page of each query. Until it arrives the previous query's rows stay, dimmed.
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let cancelled = false
    latest.current
      .fetchPage()
      .then((page) => !cancelled && setState(fromPage(query, page)))
      .catch((e: Error) => !cancelled && setState({ ...empty<T>(query), error: e.message }))
    return () => {
      cancelled = true
    }
  }, [query, attempt])

  const loadMore = useCallback(() => {
    const { state: s, fetchPage: fetchNext, query: q } = latest.current
    if (!s.next || s.query !== q || loadingCursor.current === s.next) return
    const cursor = s.next
    loadingCursor.current = cursor
    setState((cur) => ({ ...cur, more: 'loading' }))
    fetchNext(cursor)
      .then((page) =>
        setState((cur) => {
          // The list started over meanwhile (or this page came already): don't leave it "loading".
          if (cur.query !== q || cur.next !== cursor) return loadingCursor.current === cursor ? { ...cur, more: 'idle' } : cur
          const have = new Set([...(cur.items ?? []), ...cur.fresh].map((r) => r.id))
          return { ...cur, items: [...(cur.items ?? []), ...page.items.filter((r) => !have.has(r.id))], next: page.next_cursor, more: 'idle' }
        }),
      )
      .catch(() => setState((cur) => (cur.query === q ? { ...cur, more: 'error' } : cur)))
      .finally(() => {
        if (loadingCursor.current === cursor) loadingCursor.current = null
      })
  }, [])

  // The first page again, merged in: after the stream was down, while it is, or after the tab was hidden.
  const refresh = useCallback(() => {
    const { fetchPage: fetchFirst, query: q, state: s } = latest.current
    // One at a time, and not twice in a row (a tab shown again also reconnects the stream).
    if (refreshing.current || s.items === null || s.query !== q || Date.now() - lastRefresh.current < 1000) return
    refreshing.current = true
    stale.current = false
    fetchFirst()
      .then((page) =>
        setState((cur) => {
          if (cur.query !== q || cur.items === null) return cur
          const { compare: cmp, atTop: top } = latest.current
          const last = page.items[page.items.length - 1]
          const top0 = cur.fresh[0] ?? cur.items[0]
          if (page.next_cursor && last && top0 && cmp(last, top0) < 0) {
            // More than a page arrived meanwhile: start over from the fresh page.
            return fromPage(q, page)
          }
          // Rows the fresh page covers but left out no longer match (or are gone).
          const covered = new Set([...cur.items, ...cur.fresh].filter((r) => !page.next_cursor || !last || cmp(r, last) <= 0).map((r) => r.id))
          const merged = mergeRows(cur, page.items, covered, cmp, top())
          return { ...merged, total: page.total ?? merged.total }
        }),
      )
      .catch(() => {}) // a failed catch-up is retried by the next notice or resync
      .finally(() => {
        refreshing.current = false
        lastRefresh.current = Date.now()
      })
  }, [])

  const flush = useCallback(() => {
    timer.current = undefined
    const ids = [...pending.current]
    pending.current.clear()
    if (!ids.length) return
    if (ids.length > MAX_IDS) return refresh()
    const { fetchIds: fetchSome, query: q } = latest.current
    fetchSome(ids)
      .then((page) => setState((cur) => (cur.query !== q || cur.items === null ? cur : mergeRows(cur, page.items, new Set(ids), latest.current.compare, latest.current.atTop()))))
      .catch(() => {}) // the next notice or resync catches up
  }, [refresh])

  useLive(
    kind,
    (n) => {
      const { relevant: isRelevant, idsOf: rowsOf, state: s } = latest.current
      if (isRelevant && !isRelevant(n)) return
      if (document.hidden) {
        stale.current = true
        return
      }
      const ids = rowsOf ? rowsOf(n, [...(s.items ?? []), ...s.fresh]) : [n.id]
      if (!ids.length) return
      for (const id of ids) pending.current.add(id)
      if (timer.current === undefined) timer.current = window.setTimeout(flush, NOTICE_DELAY_MS)
    },
    refresh,
  )

  useEffect(() => {
    const onVisible = () => !document.hidden && stale.current && refresh()
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      document.removeEventListener('visibilitychange', onVisible)
      window.clearTimeout(timer.current)
    }
  }, [refresh])

  /** Shows the new rows waiting above. */
  const showFresh = useCallback(() => setState((cur) => (cur.fresh.length ? { ...cur, items: [...cur.fresh, ...(cur.items ?? [])].sort(latest.current.compare), fresh: [] } : cur)), [])

  // Scrolled back to the top: the waiting rows go in by themselves.
  const hasFresh = state.fresh.length > 0
  useEffect(() => {
    if (!hasFresh) return
    const onScroll = () => latest.current.atTop() && showFresh()
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [hasFresh, showFresh])

  const current = state.query === query
  return {
    /** null until the first page. While a new query loads, the previous query's rows (`reloading`). */
    items: state.items,
    total: current ? state.total : null,
    error: current ? state.error : '',
    reloading: !current,
    hasMore: current && state.next !== null,
    more: state.more,
    fresh: state.fresh.length,
    loadMore,
    showFresh,
    /** The first page again, merged in (after an action whose notices might not come). */
    refresh,
    retry: () => {
      setState((cur) => ({ ...cur, error: '' })) // loading again
      setAttempt((n) => n + 1)
    },
    retryMore: () => setState((cur) => ({ ...cur, more: 'idle' })),
  }
}

/** Newest first by a timestamp, then by id (descending), as the API's keyset pages are sorted. */
export function newestBy<T extends { id: string }>(time: (row: T) => string) {
  return (a: T, b: T) => {
    const ta = time(a)
    const tb = time(b)
    const byTime = parseDate(tb).getTime() - parseDate(ta).getTime()
    if (byTime) return byTime
    if (ta !== tb) return ta < tb ? 1 : -1 // same millisecond
    return a.id < b.id ? 1 : a.id > b.id ? -1 : 0
  }
}

/** By id, ascending: lists in a fixed order rather than by time (a campaign's leads). */
export function byId<T extends { id: string }>(a: T, b: T) {
  return a.id < b.id ? -1 : a.id > b.id ? 1 : 0
}
