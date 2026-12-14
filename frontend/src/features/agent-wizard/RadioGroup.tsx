/**
 * A radio group (or tab list) made of `role="radio"` buttons, with the keyboard model of a native one
 * (WAI-ARIA radio group): Tab reaches only the picked radio (or the first one), the arrow keys
 * move and pick, Home/End jump. Other controls inside the group (a voice's Play button) keep
 * their own tab stop.
 */
import { forwardRef, useCallback, useImperativeHandle, useLayoutEffect, useRef, type HTMLAttributes, type KeyboardEvent } from 'react'

type Kind = { item: string; group: string; on: string }
const RADIO: Kind = { item: 'radio', group: 'radiogroup', on: 'aria-checked' }
const TAB: Kind = { item: 'tab', group: 'tablist', on: 'aria-selected' }

function itemsOf(group: HTMLElement, k: Kind): HTMLElement[] {
  return Array.from(group.querySelectorAll<HTMLElement>(`[role="${k.item}"]`)).filter(
    (r) => r.closest(`[role="${k.group}"]`) === group && !(r as HTMLButtonElement).disabled,
  )
}

const usable = (r: HTMLElement) => r.getAttribute('aria-disabled') !== 'true'

function syncTabStops(group: HTMLElement, k: Kind) {
  const all = itemsOf(group, k)
  const on = all.find((r) => r.getAttribute(k.on) === 'true') ?? all.find(usable)
  for (const r of all) r.tabIndex = r === on ? 0 : -1
}

const NEXT = new Set(['ArrowDown', 'ArrowRight'])
const PREV = new Set(['ArrowUp', 'ArrowLeft'])

function useRoving<T extends HTMLElement>(k: Kind) {
  const ref = useRef<T>(null)
  // After every render of the owner: the picked item is the group's one tab stop.
  useLayoutEffect(() => {
    if (ref.current) syncTabStops(ref.current, k)
  })
  const onKeyDown = useCallback((e: KeyboardEvent<T>) => {
    const group = e.currentTarget
    const all = itemsOf(group, k).filter(usable)
    const at = all.indexOf(e.target as HTMLElement)
    if (at < 0 || !all.length) return
    let to = -1
    if (NEXT.has(e.key)) to = (at + 1) % all.length
    else if (PREV.has(e.key)) to = (at - 1 + all.length) % all.length
    else if (e.key === 'Home') to = 0
    else if (e.key === 'End') to = all.length - 1
    if (to < 0) return
    e.preventDefault()
    const next = all[to]
    next.focus()
    if (next.getAttribute(k.on) !== 'true') next.click()
    syncTabStops(group, k)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  return { ref, onKeyDown }
}

/** Keyboard handling for any element with `role="radiogroup"`. */
export function useRadioGroup<T extends HTMLElement = HTMLDivElement>() {
  return useRoving<T>(RADIO)
}

/** The same model for a `role="tablist"` of `role="tab"` buttons (selection follows focus). */
export function useTabList<T extends HTMLElement = HTMLDivElement>() {
  return useRoving<T>(TAB)
}

export type RadioGroupProps = HTMLAttributes<HTMLDivElement>

/** `<div role="radiogroup">` with the radio-group keyboard model. */
export const RadioGroup = forwardRef<HTMLDivElement | null, RadioGroupProps>(function RadioGroup({ onKeyDown, children, ...rest }, outer) {
  const { ref, onKeyDown: keys } = useRadioGroup<HTMLDivElement>()
  useImperativeHandle(outer, () => ref.current as HTMLDivElement)
  return (
    <div
      {...rest}
      ref={ref}
      role="radiogroup"
      onKeyDown={(e) => {
        onKeyDown?.(e)
        if (!e.defaultPrevented) keys(e)
      }}
    >
      {children}
    </div>
  )
})

/** `<div role="tablist">` with arrow-key movement between its tabs. */
export const TabList = forwardRef<HTMLDivElement | null, HTMLAttributes<HTMLDivElement>>(function TabList({ onKeyDown, children, ...rest }, outer) {
  const { ref, onKeyDown: keys } = useTabList<HTMLDivElement>()
  useImperativeHandle(outer, () => ref.current as HTMLDivElement)
  return (
    <div
      {...rest}
      ref={ref}
      role="tablist"
      onKeyDown={(e) => {
        onKeyDown?.(e)
        if (!e.defaultPrevented) keys(e)
      }}
    >
      {children}
    </div>
  )
})
