import type { ReactNode } from 'react'
import { Button } from './Button'
import s from './EmptyState.module.css'
import { cx } from './cx'

export const STAFF_EMPTY_LINE = 'Ask an Owner to set this up.'

export interface FirstUseEmptyProps {
  variant: 'first-use'
  /** e.g. "No calls yet" */
  title: string
  /** One line, e.g. "Calls show here as soon as your agent answers or makes one." */
  message?: ReactNode
  /** One primary button that creates the first thing (opens the real create flow). */
  action?: ReactNode
  /** Small line under the button (e.g. "Test calls don’t show here. Find them under Type › Test calls."). */
  note?: ReactNode
  /** Staff: hides `action` and ends with "Ask an Owner to set this up." (181). */
  staff?: boolean
  icon?: ReactNode
  className?: string
}

export interface NoResultsEmptyProps {
  variant: 'no-results'
  /** "No <things> match these filters." / "No calls match “ravi”." */
  message: string
  onClear: () => void
  /** "Clear filters" (default) or "Clear search". */
  clearLabel?: 'Clear filters' | 'Clear search'
  className?: string
}

export type EmptyStateProps = FirstUseEmptyProps | NoResultsEmptyProps

function DefaultIcon() {
  return (
    <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M12 5v14M5 12h14" />
    </svg>
  )
}

/**
 * Empty first use vs no results (181). Never show it before the data has arrived — show a Skeleton.
 */
export function EmptyState(props: EmptyStateProps) {
  if (props.variant === 'no-results') {
    return (
      <div className={cx(s.es, s.noResults, props.className)}>
        <p className={s.text}>{props.message}</p>
        <div className={s.actions}>
          <Button variant="secondary" onClick={props.onClear}>
            {props.clearLabel ?? 'Clear filters'}
          </Button>
        </div>
      </div>
    )
  }
  const { title, message, action, note, staff, icon, className } = props
  return (
    <div className={cx(s.es, className)}>
      <span className={s.icon} aria-hidden="true">
        {icon ?? <DefaultIcon />}
      </span>
      <h2 className={s.title}>{title}</h2>
      {message != null && <p className={s.text}>{message}</p>}
      {staff ? <p className={s.staff}>{STAFF_EMPTY_LINE}</p> : action != null && <div className={s.actions}>{action}</div>}
      {note != null && <p className={s.note}>{note}</p>}
    </div>
  )
}
