/** Small building blocks the wizard frames repeat: switch, radio row, pill, note, field error, icons. */
import type { ReactNode } from 'react'
import { AlertIcon, cx } from '@/vp/components'
import s from './wizard.module.css'

const PATHS = {
  phoneIn: 'M15 3v6h6M21 3l-6 6M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1.9.4 1.8.7 2.7a2 2 0 0 1-.5 2.1L8 9.8a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.7.7a2 2 0 0 1 1.7 2z',
  phoneOut: 'M21 9V3h-6M15 9l6-6M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1.9.4 1.8.7 2.7a2 2 0 0 1-.5 2.1L8 9.8a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.7.7a2 2 0 0 1 1.7 2z',
  phone: 'M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1.9.4 1.8.7 2.7a2 2 0 0 1-.5 2.1L8 9.8a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.7.7a2 2 0 0 1 1.7 2z',
  question: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3M12 17h.01',
  calendar: 'M5 4h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zM16 2v4M8 2v4M3 10h18M9 15l2 2 4-4',
  edit: 'M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z',
  'user-check': 'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM16 11l2 2 4-4',
  rupee: 'M6 3h12M6 8h12M6 13l8.5 8M6 13h3a5 5 0 0 0 0-10',
  repeat: 'M17 1l4 4-4 4M3 11V9a4 4 0 0 1 4-4h14M7 23l-4-4 4-4M21 13v2a4 4 0 0 1-4 4H3',
  arrowLeft: 'M19 12H5M12 19l-7-7 7-7',
  plus: 'M12 5v14M5 12h14',
  close: 'M6 6l12 12M18 6L6 18',
  check: 'M20 6L9 17l-5-5',
  mic: 'M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3zM19 10v2a7 7 0 0 1-14 0v-2M12 19v3',
  play: 'M6 4l14 8-14 8z',
  stop: 'M6 6h12v12H6z',
  info: 'M12 16v-4M12 8h.01M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z',
  file: 'M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zM14 2v6h6',
  globe: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18',
  book: 'M4 19.5A2.5 2.5 0 0 1 6.5 17H20V3H6.5A2.5 2.5 0 0 0 4 5.5zM4 19.5A2.5 2.5 0 0 0 6.5 22H20v-5',
  eye: 'M1 12s4-8 11-8 11 8 11 8-4 8-11 8S1 12 1 12zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z',
  copy: 'M9 9h11v11H9zM5 15H4V4h11v1',
  alert: 'M12 8v4M12 16h.01M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z',
  sparkle: 'M12 3l1.9 5.8L20 10l-6.1 1.2L12 17l-1.9-5.8L4 10l6.1-1.2z',
  link: 'M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7',
  trash: 'M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6',
} as const

export type IconName = keyof typeof PATHS

export function Ico({ name, size = 18, stroke = 1.9, className }: { name: IconName; size?: number; stroke?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={stroke} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className={className}>
      <path d={PATHS[name]} />
    </svg>
  )
}

export function Switch({ checked, onChange, label, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean }) {
  return (
    <button
      type="button"
      role="switch"
      className={s.sw}
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
    />
  )
}

/** A radio drawn as a row (011 booking, 012 handover "When", 029 "Where should it go?"). */
export function RadioRow({
  checked,
  onSelect,
  title,
  description,
  children,
}: {
  checked: boolean
  onSelect: () => void
  title: ReactNode
  description?: ReactNode
  children?: ReactNode
}) {
  return (
    <button type="button" role="radio" aria-checked={checked} className={s.row} onClick={onSelect}>
      <span className={cx(s.rad, checked && s.radOn)} aria-hidden="true" />
      <span className={s.rowMain}>
        <span className={s.optTitle}>{title}</span>
        {description && <span className={s.optDesc}>{description}</span>}
      </span>
      {children}
    </button>
  )
}

export function Pill({ children, className }: { children: ReactNode; className?: string }) {
  return <span className={cx(s.pill, className)}>{children}</span>
}

export function Note({ tone, children, role }: { tone: 'ok' | 'warn' | 'info' | 'fail'; children: ReactNode; role?: 'status' | 'alert' }) {
  const cls = { ok: s.noteOk, warn: s.noteWarn, info: s.noteInfo, fail: s.noteFail }[tone]
  return (
    <div className={cls} role={role}>
      {tone !== 'info' && <Ico name={tone === 'ok' ? 'check' : 'alert'} size={16} />}
      <span>{children}</span>
    </div>
  )
}

/** Inline field error in the 180 style. */
export function FieldError({ id, message }: { id?: string; message?: string }) {
  if (!message) return null
  return (
    <p className={s.err} id={id} role="alert">
      <AlertIcon size={14} />
      {message}
    </p>
  )
}

export function SrOnly({ children }: { children: ReactNode }) {
  return <span className={s.srOnly}>{children}</span>
}

export function Counter({ value, max }: { value: number; max: number }) {
  return (
    <span className={s.cnt}>
      {value.toLocaleString('en-IN')} / {max.toLocaleString('en-IN')}
    </span>
  )
}

export function Orb({ speaking = false, large = false }: { speaking?: boolean; large?: boolean }) {
  return (
    <div className={s.orbWrap}>
      <span aria-hidden="true" className={large ? s.orbBoxLg : s.orbBox}>
        <span className={cx(s.orb, speaking && s.orbSpeak)} />
      </span>
    </div>
  )
}
