import { useId, useRef, type ReactNode, type RefObject } from 'react'
import { createPortal } from 'react-dom'
import s from './Modal.module.css'
import { cx } from './cx'
import { useDialogBehavior, type DismissReason } from './useDialogBehavior'

export type { DismissReason }

export interface ModalProps {
  open: boolean
  /** Esc, the X, or a click outside. Not called while `dismissible` is false. */
  onClose: (reason: DismissReason) => void
  title: ReactNode
  children: ReactNode
  /** Buttons row. Main action last (rightmost on desktop, bottom on phone). */
  footer?: ReactNode
  /** `alertdialog` for confirmations (177). */
  role?: 'dialog' | 'alertdialog'
  /** id of the element that describes the dialog (aria-describedby). */
  describedBy?: string
  /** False while busy: Esc, X and outside clicks do nothing and X is disabled. Default true. */
  dismissible?: boolean
  /** Default true. Set false for a dirty form pop-up (179: a dirty pop-up never closes by clicking outside). */
  closeOnOutsideClick?: boolean
  /** Max width in px. Default 500. */
  width?: number
  hideCloseButton?: boolean
  /** Element to focus first. Otherwise `[data-autofocus]`, then the first focusable in the body. */
  initialFocusRef?: RefObject<HTMLElement | null>
  className?: string
}

export function CloseIcon({ size = 18 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M6 6l12 12M18 6L6 18" />
    </svg>
  )
}

interface ShellProps extends ModalProps {
  variant: 'modal' | 'drawer'
}

export function DialogShell({
  open,
  onClose,
  title,
  children,
  footer,
  role = 'dialog',
  describedBy,
  dismissible = true,
  closeOnOutsideClick = true,
  width,
  hideCloseButton = false,
  initialFocusRef,
  className,
  variant,
}: ShellProps) {
  const panelRef = useRef<HTMLDivElement>(null)
  const titleId = useId()
  const pointerDownOnScrim = useRef(false)

  useDialogBehavior({
    open,
    panelRef,
    initialFocusRef,
    onEscape: () => {
      if (dismissible) onClose('escape')
    },
  })

  if (!open) return null

  const isDrawer = variant === 'drawer'
  const maxWidth = width ?? (isDrawer ? 480 : 500)

  return createPortal(
    <div
      className={cx(s.scrim, isDrawer && s.drawerScrim)}
      onPointerDown={(e) => {
        pointerDownOnScrim.current = e.target === e.currentTarget
      }}
      onClick={(e) => {
        if (e.target !== e.currentTarget || !pointerDownOnScrim.current) return
        if (dismissible && closeOnOutsideClick) onClose('outside')
      }}
      data-testid={isDrawer ? 'drawer-scrim' : 'modal-scrim'}
    >
      <div
        ref={panelRef}
        className={cx(s.panel, isDrawer && s.drawer, className)}
        style={{ maxWidth }}
        role={role}
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={describedBy}
        tabIndex={-1}
      >
        <div className={s.head}>
          {isDrawer && (
            <button type="button" className={s.back} onClick={() => dismissible && onClose('close-button')} disabled={!dismissible}>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M15 18l-6-6 6-6" />
              </svg>
              Back
            </button>
          )}
          <h2 id={titleId} className={s.title}>
            {title}
          </h2>
          {!hideCloseButton && (
            <button
              type="button"
              className={s.x}
              aria-label="Close"
              disabled={!dismissible}
              onClick={() => dismissible && onClose('close-button')}
            >
              <CloseIcon />
            </button>
          )}
        </div>
        <div className={s.body} data-dialog-body="">
          {children}
        </div>
        {footer != null && <div className={s.foot}>{footer}</div>}
      </div>
    </div>,
    document.body,
  )
}

/** Centered pop-up. On phone it opens as a bottom sheet (183). */
export function Modal(props: ModalProps) {
  return <DialogShell {...props} variant="modal" />
}
