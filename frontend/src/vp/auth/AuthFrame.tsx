/**
 * Signed-out page frame, after VoicePilot's design package (packages/design/auth/AuthFrame.tsx):
 * brand panel on the left, one narrow column on the right.
 */
import type { ReactNode } from 'react'
import { cx } from '../components'
import { Icon } from '../icons'
import s from './auth.module.css'

/** Bar heights of the sound wave; every third bar is the faded one. */
const WAVE = [10, 22, 36, 18, 48, 28, 60, 34, 16, 44, 26, 54, 30, 14, 38, 22, 46, 18, 30, 12, 24, 40, 20, 50, 28, 16]

export function Brand({ by }: { by: string }) {
  return (
    <span className={s.brand}>
      <span className={s.brandMark}>
        <Icon name="logo" size={20} strokeWidth={2.2} />
      </span>
      <span className={s.brandText}>
        <span className={s.brandName}>VoicePilot</span>
        <span className={s.brandBy}>{by}</span>
      </span>
    </span>
  )
}

export function Wave({ className, bars = WAVE }: { className?: string; bars?: number[] }) {
  return (
    <span className={cx(s.wave, className)} aria-hidden="true">
      {bars.map((h, i) => (
        <i key={i} className={i % 3 === 0 ? s.dim : undefined} style={{ height: h }} />
      ))}
    </span>
  )
}

export interface AuthFrameProps {
  /** Line under "VoicePilot" in the brand panel. */
  brandBy: string
  /** Pitch heading: first line, then the green second line. */
  pitchTitle: readonly [string, string]
  pitchText: string
  /** Small print at the foot of the brand panel (desktop only). */
  asideFoot?: ReactNode
  /** Space above the column on desktop. */
  padTop?: number
  children: ReactNode
}

export function AuthFrame({ brandBy, pitchTitle, pitchText, asideFoot, padTop = 96, children }: AuthFrameProps) {
  return (
    <div className={s.page}>
      <aside className={s.aside}>
        <Brand by={brandBy} />
        <div className={s.pitch}>
          <Wave />
          {/* The form's title is the page's h1; the pitch is decoration. */}
          <p className={s.pitchTitle}>
            {pitchTitle[0]}
            <br />
            <span>{pitchTitle[1]}</span>
          </p>
          <p className={s.pitchText}>{pitchText}</p>
        </div>
        {asideFoot && <p className={s.asideFoot}>{asideFoot}</p>}
      </aside>
      <div className={s.main}>
        <div className={s.topGap} />
        <main className={s.mainInner}>
          <div className={s.col} style={{ paddingTop: padTop }}>
            {children}
          </div>
        </main>
      </div>
    </div>
  )
}

export function AuthHead({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className={s.head}>
      <h1 className={s.title}>{title}</h1>
      {children && <p className={s.lead}>{children}</p>}
    </div>
  )
}
