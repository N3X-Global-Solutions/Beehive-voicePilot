import { useEffect, useRef, type RefObject } from 'react'

export type DismissReason = 'escape' | 'close-button' | 'outside'

const FOCUSABLE =
  'a[href], area[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), iframe, [tabindex]:not([tabindex="-1"]), [contenteditable="true"]'

/** Open dialogs, top last. Only the top one reacts to Esc / Tab. */
const stack: symbol[] = []

export function isTopDialog(id: symbol): boolean {
  return stack[stack.length - 1] === id
}

export function focusableIn(root: HTMLElement): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
    (el) => !el.hasAttribute('inert') && el.getAttribute('aria-hidden') !== 'true',
  )
}

interface Options {
  open: boolean
  panelRef: RefObject<HTMLElement | null>
  /** Called for Esc. The caller decides whether it may close. */
  onEscape: () => void
  initialFocusRef?: RefObject<HTMLElement | null>
}

/**
 * Focus trap, Esc, return focus on close, body scroll lock, dialog stacking.
 * Rules from 177/179: focus is trapped inside and returned on close.
 */
export function useDialogBehavior({ open, panelRef, onEscape, initialFocusRef }: Options): RefObject<symbol | null> {
  const onEscapeRef = useRef(onEscape)
  onEscapeRef.current = onEscape
  const idRef = useRef<symbol | null>(null)

  useEffect(() => {
    if (!open) return
    const id = Symbol('dialog')
    idRef.current = id
    stack.push(id)
    const previouslyFocused = document.activeElement as HTMLElement | null
    const panel = panelRef.current

    if (panel) {
      const auto = panel.querySelector<HTMLElement>('[data-autofocus]')
      const body = panel.querySelector<HTMLElement>('[data-dialog-body]')
      const target =
        initialFocusRef?.current ??
        auto ??
        (body ? focusableIn(body)[0] : undefined) ??
        focusableIn(panel)[0] ??
        panel
      target.focus()
    }

    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'

    const onKeyDown = (e: KeyboardEvent) => {
      if (!isTopDialog(id)) return
      if (e.key === 'Escape') {
        e.preventDefault()
        e.stopPropagation()
        onEscapeRef.current()
        return
      }
      if (e.key === 'Tab' && panelRef.current) {
        const items = focusableIn(panelRef.current)
        if (items.length === 0) {
          e.preventDefault()
          panelRef.current.focus()
          return
        }
        const first = items[0]
        const last = items[items.length - 1]
        const active = document.activeElement
        if (e.shiftKey && (active === first || !panelRef.current.contains(active))) {
          e.preventDefault()
          last.focus()
        } else if (!e.shiftKey && (active === last || !panelRef.current.contains(active))) {
          e.preventDefault()
          first.focus()
        }
      }
    }
    document.addEventListener('keydown', onKeyDown, true)

    return () => {
      document.removeEventListener('keydown', onKeyDown, true)
      const i = stack.indexOf(id)
      if (i >= 0) stack.splice(i, 1)
      if (stack.length === 0) document.body.style.overflow = prevOverflow
      if (previouslyFocused && document.contains(previouslyFocused)) previouslyFocused.focus()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  return idRef
}
