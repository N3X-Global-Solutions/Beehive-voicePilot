import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { CloseIcon } from './Modal'
import s from './Toast.module.css'
import { cx } from './cx'

export type ToastKind = 'success' | 'error'

export interface ToastAction {
  label: string
  onClick: () => void
}

export interface ToastOptions {
  /** Bold first part: "<Thing> <past verb>." e.g. "Changes saved." */
  title: ReactNode
  /** Optional consequence: "Calls start in a few minutes." */
  body?: ReactNode
  kind?: ToastKind
  /** At most one action ("View", "Try again", "Pick one"). */
  action?: ToastAction
  /** Makes it an Undo toast: 8 s with a countdown ring. */
  onUndo?: () => void
  /** Override in ms; `null` = stays until closed. Defaults: 5 s; 8 s with action/Undo; errors stay. */
  duration?: number | null
}

export interface ToastApi {
  show: (opts: ToastOptions) => number
  success: (title: ReactNode, opts?: Omit<ToastOptions, 'title' | 'kind'>) => number
  error: (title: ReactNode, opts?: Omit<ToastOptions, 'title' | 'kind'>) => number
  undo: (title: ReactNode, onUndo: () => void, opts?: Omit<ToastOptions, 'title' | 'kind' | 'onUndo'>) => number
  /** Hide the current toast (or only if it has this id). */
  dismiss: (id?: number) => void
}

export const TOAST_MS = { success: 5000, withAction: 8000, undo: 8000 } as const

export function toastDuration(o: ToastOptions): number | null {
  if (o.duration !== undefined) return o.duration
  if ((o.kind ?? 'success') === 'error') return null
  if (o.onUndo) return TOAST_MS.undo
  if (o.action) return TOAST_MS.withAction
  return TOAST_MS.success
}

const ToastContext = createContext<ToastApi | null>(null)

interface Current extends ToastOptions {
  id: number
}

/** Mount once near the app root. One toast at a time; a new toast replaces the old one (178). */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [current, setCurrent] = useState<Current | null>(null)
  const nextId = useRef(1)

  const dismiss = useCallback((id?: number) => {
    setCurrent((c) => (c && (id === undefined || c.id === id) ? null : c))
  }, [])

  const api = useMemo<ToastApi>(() => {
    const show = (opts: ToastOptions) => {
      const id = nextId.current++
      setCurrent({ ...opts, id })
      return id
    }
    return {
      show,
      success: (title, opts) => show({ ...opts, title, kind: 'success' }),
      error: (title, opts) => show({ ...opts, title, kind: 'error' }),
      undo: (title, onUndo, opts) => show({ ...opts, title, kind: 'success', onUndo }),
      dismiss,
    }
  }, [dismiss])

  const isError = current?.kind === 'error'

  return (
    <ToastContext.Provider value={api}>
      {children}
      <div className={s.viewport}>
        {/* Live regions stay mounted so screen readers announce what is inserted. */}
        <div className={s.region} role="status" aria-live="polite" aria-atomic="true">
          {current && !isError && <ToastView key={current.id} toast={current} onDismiss={() => dismiss(current.id)} />}
        </div>
        <div className={s.region} role="alert" aria-live="assertive" aria-atomic="true">
          {current && isError && <ToastView key={current.id} toast={current} onDismiss={() => dismiss(current.id)} />}
        </div>
      </div>
    </ToastContext.Provider>
  )
}

export function useToast(): ToastApi {
  const ctx = useContext(ToastContext)
  if (!ctx) throw new Error('useToast must be used inside <ToastProvider>')
  return ctx
}

function ToastView({ toast, onDismiss }: { toast: Current; onDismiss: () => void }) {
  const duration = toastDuration(toast)
  const remaining = useRef(duration ?? 0)
  const startedAt = useRef(0)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const hovered = useRef(false)
  const focused = useRef(false)
  const [secondsLeft, setSecondsLeft] = useState(duration ? Math.ceil(duration / 1000) : 0)
  const [paused, setPaused] = useState(false)
  const onDismissRef = useRef(onDismiss)
  onDismissRef.current = onDismiss

  const stop = () => {
    if (timer.current) {
      clearTimeout(timer.current)
      timer.current = null
      remaining.current -= Date.now() - startedAt.current
    }
  }
  const start = () => {
    if (duration == null || timer.current) return
    startedAt.current = Date.now()
    timer.current = setTimeout(() => onDismissRef.current(), Math.max(0, remaining.current))
  }

  useEffect(() => {
    start()
    return () => {
      if (timer.current) clearTimeout(timer.current)
      timer.current = null
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Countdown ring for Undo toasts.
  useEffect(() => {
    if (!toast.onUndo || duration == null || paused) return
    const iv = setInterval(() => {
      const left = remaining.current - (Date.now() - startedAt.current)
      setSecondsLeft(Math.max(0, Math.ceil(left / 1000)))
    }, 250)
    return () => clearInterval(iv)
  }, [toast.onUndo, duration, paused])

  const syncPause = () => {
    const shouldPause = hovered.current || focused.current
    if (shouldPause) stop()
    else start()
    setPaused(shouldPause)
  }

  const isError = toast.kind === 'error'

  return (
    <div
      className={cx(s.toast, isError && s.error)}
      onMouseEnter={() => {
        hovered.current = true
        syncPause()
      }}
      onMouseLeave={() => {
        hovered.current = false
        syncPause()
      }}
      onFocus={() => {
        focused.current = true
        syncPause()
      }}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
          focused.current = false
          syncPause()
        }
      }}
    >
      <span className={s.icon}>
        {isError ? (
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M12 8v4M12 16h.01M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z" />
          </svg>
        ) : (
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M20 6L9 17l-5-5" />
          </svg>
        )}
      </span>
      <span className={s.text}>
        <b>{toast.title}</b>
        {toast.body != null && <> {toast.body}</>}
      </span>
      {toast.onUndo ? (
        <>
          <button
            type="button"
            className={s.action}
            onClick={() => {
              toast.onUndo?.()
              onDismiss()
            }}
          >
            Undo
          </button>
          {duration != null && (
            <span className={s.ring} aria-hidden="true" data-testid="toast-ring">
              {secondsLeft}
            </span>
          )}
        </>
      ) : (
        toast.action && (
          <button
            type="button"
            className={s.action}
            onClick={() => {
              toast.action?.onClick()
              onDismiss()
            }}
          >
            {toast.action.label}
          </button>
        )
      )}
      <button type="button" className={s.close} aria-label="Close" onClick={onDismiss}>
        <CloseIcon size={16} />
      </button>
    </div>
  )
}
