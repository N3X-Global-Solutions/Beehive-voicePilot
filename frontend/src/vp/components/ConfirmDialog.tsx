import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { Button } from './Button'
import s from './ConfirmDialog.module.css'
import { ErrorBlock } from './ErrorBlock'
import { Field, TextInput } from './Field'
import { Modal } from './Modal'

export interface ConfirmDialogProps {
  open: boolean
  /** "<Verb> <object name>?" — e.g. "Stop Diwali offer follow-up?". Never "Are you sure?". */
  title: string
  /** Up to 3 short bullets naming what is affected. */
  bullets: readonly ReactNode[]
  /** Red button: repeats the verb and object ("Stop campaign"), never "Yes"/"OK". */
  confirmLabel: string
  /** Busy label: "<Verb>ing…" ("Stopping…"). */
  busyLabel: string
  /** Failed line: "Couldn’t <action>. <What to do>." e.g. "Couldn’t stop the campaign. Check your internet and try again." */
  failedMessage: string
  /**
   * Runs the action. If it returns a promise the dialog shows the busy state until it settles;
   * on reject it shows `failedMessage` and stays open; on resolve it calls `onDone`.
   */
  onConfirm: () => unknown
  /** Esc, X, Cancel, or a click outside (not while busy). */
  onCancel: () => void
  /** After the action worked. Close the dialog here and show the toast. Focus returns to the opener. */
  onDone: () => void
  /** Only "Delete agent" with calls: the exact text to type ("Nuke PC agent"). */
  typeToConfirm?: string
  /** Help line under the type-to-confirm box (041: "This agent has 58 calls, so we ask you to type its name."). */
  typeToConfirmHelp?: ReactNode
  /** Cancel button text. Defaults to "Cancel" (177); 018 "Keep draft", 065 "Keep editing". */
  cancelLabel?: string
  /**
   * Extra content shown above the bullets: a help line or a control the action needs
   * (040's "Pause until" picker, 177 "Optional until time").
   */
  children?: ReactNode
  /** Max width in px (Modal default 500). */
  width?: number
  /** Controlled overrides (optional). */
  busy?: boolean
  failed?: boolean
}

const BAD_LABELS = /^(yes|ok|okay|confirm)$/i

/**
 * The one confirm dialog (177). Four states: default (Cancel has focus), busy
 * (nothing can close it), failed (red line at the top, stays open), type-to-confirm.
 */
export function ConfirmDialog({
  open,
  title,
  bullets,
  confirmLabel,
  busyLabel,
  failedMessage,
  onConfirm,
  onCancel,
  onDone,
  typeToConfirm,
  typeToConfirmHelp,
  cancelLabel = 'Cancel',
  children,
  width,
  busy: busyProp,
  failed: failedProp,
}: ConfirmDialogProps) {
  const [busyState, setBusy] = useState(false)
  const [failedState, setFailed] = useState(false)
  const [typed, setTyped] = useState('')
  const cancelRef = useRef<HTMLButtonElement>(null)
  const bulletsId = useId()
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])

  useEffect(() => {
    if (open) {
      setBusy(false)
      setFailed(false)
      setTyped('')
    }
  }, [open])

  if (import.meta.env.DEV) {
    if (!title.endsWith('?') || /are you sure/i.test(title)) {
      console.warn(`ConfirmDialog: title must be "<Verb> <object>?" (177). Got "${title}"`)
    }
    if (BAD_LABELS.test(confirmLabel.trim())) {
      console.warn(`ConfirmDialog: the red button must repeat the verb and object, not "${confirmLabel}" (177)`)
    }
    if (bullets.length > 3) console.warn('ConfirmDialog: up to 3 bullets (177)')
  }

  const busy = busyProp ?? busyState
  const failed = failedProp ?? failedState
  const typedOk = typeToConfirm == null || typed.trim() === typeToConfirm

  const run = async () => {
    if (busy || !typedOk) return
    setFailed(false)
    let result: unknown
    try {
      result = onConfirm()
    } catch {
      setFailed(true)
      return
    }
    if (result instanceof Promise) {
      setBusy(true)
      try {
        await result
      } catch {
        if (mounted.current) {
          setBusy(false)
          setFailed(true)
        }
        return
      }
      if (mounted.current) setBusy(false)
    }
    onDone()
  }

  return (
    <Modal
      open={open}
      onClose={onCancel}
      title={title}
      role="alertdialog"
      describedBy={bulletsId}
      dismissible={!busy}
      initialFocusRef={cancelRef}
      width={width}
      footer={
        <>
          <Button ref={cancelRef} variant="secondary" onClick={onCancel} disabled={busy}>
            {cancelLabel}
          </Button>
          <Button
            variant="danger"
            className={s.confirmBtn}
            busy={busy}
            busyLabel={busyLabel}
            // TODO(design): 177 doesn't draw the type-to-confirm button before the text matches; we disable it.
            disabled={!typedOk}
            onClick={run}
          >
            {confirmLabel}
          </Button>
        </>
      }
    >
      {failed && <ErrorBlock variant="form" message={failedMessage} />}
      {children}
      <ul className={s.bullets} id={bulletsId}>
        {bullets.map((b, i) => (
          <li key={i}>{b}</li>
        ))}
      </ul>
      {typeToConfirm != null && (
        <Field
          label={
            <>
              Type <b>{typeToConfirm}</b> to confirm
            </>
          }
          help={typeToConfirmHelp}
        >
          <TextInput
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
            autoComplete="off"
            spellCheck={false}
            disabled={busy}
            onKeyDown={(e) => {
              if (e.key === 'Enter') void run()
            }}
          />
        </Field>
      )}
    </Modal>
  )
}
