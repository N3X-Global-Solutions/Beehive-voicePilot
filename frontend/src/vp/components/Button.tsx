import type { ButtonHTMLAttributes, ReactNode, Ref } from 'react'
import s from './Button.module.css'
import { cx } from './cx'

export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'danger-secondary'
export type ButtonSize = 'md' | 'sm'

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant
  /** `sm` (36px) is for buttons inside table rows only. */
  size?: ButtonSize
  /** Primary only: the light-green arrow chip on the right. */
  arrow?: boolean
  /** Spinner + busyLabel, same width, disabled. */
  busy?: boolean
  /** e.g. "Saving…", "Starting…", "Stopping…". */
  busyLabel?: string
  fullWidth?: boolean
  ref?: Ref<HTMLButtonElement>
}

const variantClass: Record<ButtonVariant, string> = {
  primary: s.primary,
  secondary: s.secondary,
  ghost: s.ghost,
  danger: s.danger,
  'danger-secondary': s.dangerSecondary,
}

/** Class string for non-button elements (e.g. a router <Link>) that must look like a button. */
export function buttonClassName(
  variant: ButtonVariant = 'secondary',
  opts: { size?: ButtonSize; arrow?: boolean; fullWidth?: boolean } = {},
): string {
  return cx(
    s.btn,
    variantClass[variant],
    opts.size === 'sm' && s.sm,
    opts.arrow && variant === 'primary' && s.withArrow,
    opts.fullWidth && s.full,
  )
}

export function ArrowChip() {
  return (
    <span className={s.chip} aria-hidden="true">
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M5 12h14M13 6l6 6-6 6" />
      </svg>
    </span>
  )
}

export function Spinner({ dark = false }: { dark?: boolean }) {
  return <span className={cx(s.spin, dark && s.spinDark)} aria-hidden="true" />
}

export function Button({
  variant = 'secondary',
  size = 'md',
  arrow = false,
  busy = false,
  busyLabel,
  fullWidth = false,
  type = 'button',
  disabled,
  className,
  children,
  ref,
  ...rest
}: ButtonProps) {
  const showArrow = arrow && variant === 'primary'
  const darkSpinner = variant === 'secondary' || variant === 'ghost' || variant === 'danger-secondary'
  const idle: ReactNode = (
    <>
      {children}
      {showArrow && <ArrowChip />}
    </>
  )
  return (
    <button
      ref={ref}
      type={type}
      className={cx(buttonClassName(variant, { size, arrow: showArrow, fullWidth }), className)}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      {...rest}
    >
      <span className={s.labels}>
        <span className={cx(busy && s.hidden)} aria-hidden={busy || undefined}>
          {idle}
        </span>
        <span className={cx(!busy && s.hidden)} aria-hidden={!busy || undefined}>
          <Spinner dark={darkSpinner} />
          {busyLabel ?? children}
        </span>
      </span>
    </button>
  )
}
