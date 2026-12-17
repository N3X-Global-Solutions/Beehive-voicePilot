import { useEffect, useRef, useState } from 'react'
import { Icon } from './Icon'
import { Spinner } from './ui'

/** The end of a list loaded a page at a time: loads the next page as the reader scrolls near it
 *  (no button to click), says so while it loads, offers Retry when it fails, and marks the end. */
export function ListEnd({
  hasMore,
  more,
  onMore,
  onRetry,
  count,
  noun,
}: {
  hasMore: boolean
  more: 'idle' | 'loading' | 'error'
  onMore: () => void
  onRetry: () => void
  /** Rows shown so far, for the end marker. */
  count: number
  /** Plural, e.g. "calls". */
  noun: string
}) {
  const ref = useRef<HTMLDivElement>(null)
  const [near, setNear] = useState(false)

  useEffect(() => {
    const el = ref.current
    if (!el || typeof IntersectionObserver === 'undefined') return
    // Start loading a screenful before the end, so the reader rarely waits.
    const observer = new IntersectionObserver(([entry]) => setNear(entry.isIntersecting), { root: scrollRoot(el), rootMargin: '0px 0px 600px 0px' })
    observer.observe(el)
    return () => observer.disconnect()
  }, [])

  // Also after each page: if the end is still in view (a tall screen), the next page loads too.
  useEffect(() => {
    if (near && hasMore && more === 'idle') onMore()
  }, [near, hasMore, more, count, onMore])

  return (
    <div ref={ref} className="list-end">
      {more === 'loading' ? (
        <span role="status" className="row">
          <Spinner /> Loading more {noun}…
        </span>
      ) : more === 'error' ? (
        <span role="alert" className="row">
          <Icon name="alert" size={15} /> Couldn’t load more {noun}.
          <button className="btn btn-secondary btn-sm" onClick={onRetry}>
            Retry
          </button>
        </span>
      ) : hasMore ? (
        // Without IntersectionObserver (very old browsers), or for keyboard users who'd rather not scroll.
        <button className="btn btn-ghost btn-sm" onClick={onMore}>
          Show more {noun}
        </button>
      ) : count > 10 ? (
        <span className="muted small">
          That’s all {count.toLocaleString()} {noun}.
        </span>
      ) : null}
    </div>
  )
}

/** The element that scrolls `el` (null: the page itself). */
function scrollRoot(el: HTMLElement): Element | null {
  for (let node = el.parentElement; node && node !== document.body; node = node.parentElement) {
    const { overflowY } = getComputedStyle(node)
    if ((overflowY === 'auto' || overflowY === 'scroll') && node.scrollHeight > node.clientHeight) return node
  }
  return null
}
