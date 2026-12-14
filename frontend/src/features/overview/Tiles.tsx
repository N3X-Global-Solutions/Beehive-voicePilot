/** "At a glance" tiles (VoicePilot Overview): one bordered strip, small icon, label, "i", big number, sub-line. */
import type { ReactNode } from 'react'
import { cx } from '@/vp/components'
import s from './overview.module.css'

export function Tile({
  icon,
  label,
  info,
  value,
  unit,
  status,
  sub,
  testId,
}: {
  icon: ReactNode
  label: string
  /** Shown on hover of the "i" and read by screen readers. */
  info?: string
  value: ReactNode
  /** Small unit after the number ("ms", "%"). */
  unit?: string
  /** A coloured dot after the number (CSS colour). */
  status?: string
  sub: ReactNode
  testId?: string
}) {
  return (
    <div className={s.tile} data-testid={testId}>
      <span className={s.tileHead}>
        <span className={s.tileIcon} aria-hidden="true">
          {icon}
        </span>
        <span className={s.tileLabel}>{label}</span>
        {info && (
          <button type="button" className={s.info} aria-label={`About ${label}: ${info}`} title={info}>
            i
          </button>
        )}
      </span>
      <span className={s.tileValue}>
        {value}
        {unit && <small>{unit}</small>}
        {status && <i className={s.tileStatus} style={{ background: status }} aria-hidden="true" />}
      </span>
      <span className={s.tileSub}>{sub}</span>
    </div>
  )
}

export function TileRow({ children, label = 'Key numbers', count = 4, className }: { children: ReactNode; label?: string; count?: 4 | 5; className?: string }) {
  return (
    <section className={cx(s.tiles, count === 5 && s.tiles5, className)} aria-label={label}>
      {children}
    </section>
  )
}
