import type { ReactNode } from 'react'
import {
  DERIVED_CHIPS,
  KIND_SR_LABEL,
  fillLabel,
  getStatus,
  type DerivedChipKey,
  type StatusKind,
  type StatusOf,
  type Tone,
} from '../statuses'
import s from './Badge.module.css'
import { cx } from './cx'

export interface BadgeProps {
  tone: Tone | 'tag'
  children: ReactNode
  /** Dot before the text. Default true (184: "a dot always comes with text"). */
  dot?: boolean
  /** Dashed derived chip style. */
  derived?: boolean
  /** Hidden text read before the label. */
  srPrefix?: string
  className?: string
}

/** Low-level pill. Screens should use StatusBadge / DerivedChip / LeadGroupBadge. */
export function Badge({ tone, children, dot = true, derived = false, srPrefix, className }: BadgeProps) {
  const toneClass = (s as Record<string, string>)[tone]
  return (
    <span className={cx(s.badge, toneClass, derived && s.derived, className)}>
      {dot && !derived && tone !== 'tag' && <i className={s.dot} aria-hidden="true" />}
      {srPrefix && <span className="sr-only">{srPrefix}: </span>}
      {children}
    </span>
  )
}

export type StatusBadgeProps<K extends StatusKind> = {
  kind: K
  status: StatusOf<K>
  /** Appended after " · " — e.g. call timer "1m 12s", ending "Dropped", "Agent paused". */
  suffix?: string
  /** Fills `{crm}` style placeholders, e.g. `{ crm: 'Zoho CRM' }`. */
  vars?: Readonly<Record<string, string>>
  className?: string
}

/** The only status badge screens may use (184). */
export function StatusBadge<K extends StatusKind>({ kind, status, suffix, vars, className }: StatusBadgeProps<K>) {
  const def = getStatus(kind, status)
  const label = fillLabel(def.label, vars)
  return (
    <Badge tone={def.tone} srPrefix={KIND_SR_LABEL[kind]} className={className}>
      {suffix ? `${label} · ${suffix}` : label}
    </Badge>
  )
}

/** Dashed chip for derived conditions (Waiting for number, …). Not a status. */
export function DerivedChip({ chip, className }: { chip: DerivedChipKey; className?: string }) {
  const def = DERIVED_CHIPS[chip]
  return (
    <Badge tone={def.tone} derived className={className}>
      {def.label}
    </Badge>
  )
}
