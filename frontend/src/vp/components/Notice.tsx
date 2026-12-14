import type { ReactNode } from 'react'
import s from './Notice.module.css'
import { cx } from './cx'

export type NoticeTone = 'info' | 'warn' | 'fail' | 'ok'

export interface NoticeProps {
  tone: NoticeTone
  children: ReactNode
  /** Defaults: `alert` for fail, `status` otherwise. Pass `null` for a static note. */
  role?: 'alert' | 'status' | null
  className?: string
}

function NoticeIcon({ tone }: { tone: NoticeTone }) {
  const path =
    tone === 'ok' ? (
      <path d="M20 6 9 17l-5-5" />
    ) : tone === 'info' ? (
      <>
        <circle cx="12" cy="12" r="10" />
        <path d="M12 16v-4M12 8h.01" />
      </>
    ) : (
      <>
        <circle cx="12" cy="12" r="10" />
        <path d="M12 8v4M12 16h.01" />
      </>
    )
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {path}
    </svg>
  )
}

/** Inline notice line with an icon (partner `.nt`: info, warn, fail, ok). */
export function Notice({ tone, children, role, className }: NoticeProps) {
  const r = role === undefined ? (tone === 'fail' ? 'alert' : 'status') : role
  return (
    <div className={cx(s.notice, s[tone], className)} role={r ?? undefined}>
      <NoticeIcon tone={tone} />
      <span className={s.body}>{children}</span>
    </div>
  )
}
