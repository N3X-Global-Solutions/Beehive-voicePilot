import type { ReactNode } from 'react'
import { Button } from './Button'
import s from './ErrorBlock.module.css'
import { cx } from './cx'

export function AlertIcon({ size = 18 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M12 8v4M12 16h.01M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z" />
    </svg>
  )
}

/** One block failed to load (180): "Couldn’t load calls." + "Check your internet and try again." + Try again + Ref. */
export interface SectionErrorProps {
  variant: 'section'
  title: string
  message?: string
  onRetry?: () => void
  /** Short ref id from the error response, shown as "Ref: 7F3K2". */
  errorRef?: string
  className?: string
}

/** The save failed (180): red box at the top of the form. Also for another service failing ("We couldn’t reach Zoho CRM."). */
export interface FormErrorProps {
  variant: 'form'
  /** Bold first sentence, e.g. "Couldn’t add Ravi Kumar." */
  title?: string
  /** e.g. "Check your internet and try again. Your details are still here." */
  message?: string
  className?: string
}

/** Validation message under a field. Give it the id the input references with aria-describedby. */
export interface FieldErrorProps {
  variant: 'field'
  id: string
  message: string
  className?: string
}

/** Someone saved first (180): "<Name> just saved this." + Reload to see the latest. */
export interface ConflictErrorProps {
  variant: 'conflict'
  /** Display name of who saved, e.g. "Karthik R". */
  savedBy: string
  onReload: () => void
  className?: string
}

/** Grey strip (180): "You’re offline. We’ll reconnect automatically." */
export interface OfflineErrorProps {
  variant: 'offline'
  className?: string
}

export type ErrorBlockProps = SectionErrorProps | FormErrorProps | FieldErrorProps | ConflictErrorProps | OfflineErrorProps

export function ErrorBlock(props: ErrorBlockProps): ReactNode {
  switch (props.variant) {
    case 'section':
      return (
        <div className={cx(s.section, props.className)} role="alert">
          <span className={s.sectionIcon}>
            <AlertIcon size={24} />
          </span>
          <p className={s.sectionTitle}>{props.title}</p>
          {props.message && <p className={s.sectionText}>{props.message}</p>}
          {props.onRetry && (
            <Button variant="secondary" size="sm" onClick={props.onRetry}>
              Try again
            </Button>
          )}
          {props.errorRef && <span className={s.ref}>Ref: {props.errorRef}</span>}
        </div>
      )
    case 'form':
      return (
        <div className={cx(s.banner, s.err, props.className)} role="alert">
          <AlertIcon />
          <span className={s.bannerText}>
            {props.title && <b>{props.title}</b>}
            {props.title && props.message ? ' ' : null}
            {props.message}
          </span>
        </div>
      )
    case 'field':
      return (
        <span className={cx(s.field, props.className)} id={props.id}>
          <AlertIcon size={14} />
          {props.message}
        </span>
      )
    case 'conflict':
      return (
        <div className={cx(s.banner, s.warn, props.className)} role="status">
          <AlertIcon />
          <span className={s.bannerText}>
            <b>{props.savedBy} just saved this.</b>
          </span>
          <Button variant="secondary" size="sm" onClick={props.onReload}>
            Reload to see the latest
          </Button>
        </div>
      )
    case 'offline':
      return (
        <div className={cx(s.offline, props.className)} role="status">
          <span>You’re offline. We’ll reconnect automatically.</span>
        </div>
      )
  }
}
