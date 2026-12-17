import { useEffect, useState } from 'react'

/** `value`, once it has stopped changing for `ms` (a search box: fetch when typing pauses). */
export function useDebounced<T>(value: T, ms: number) {
  const [settled, setSettled] = useState(value)
  useEffect(() => {
    const id = window.setTimeout(() => setSettled(value), ms)
    return () => window.clearTimeout(id)
  }, [value, ms])
  return settled
}

/** Whether the top of `el` is on screen, below the sticky top bar: new rows can go in above
 *  without pushing what the reader is looking at. */
export function topInView(el: HTMLElement | null) {
  if (!el) return true
  const bar = document.querySelector('.topbar')?.getBoundingClientRect().bottom ?? 0
  return el.getBoundingClientRect().top >= bar - 1
}
