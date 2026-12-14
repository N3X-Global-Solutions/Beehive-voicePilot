import type { ReactNode } from 'react'
import { Wave } from './Wave'
import s from './overview.module.css'

/**
 * The dark-green greeting card with the voice wave, shared by the client and admin overviews
 * (VoicePilot Overview hero). `kicker` is the small line above the title (the date, or "Admin console").
 * Action buttons: elements with the module's heroBtnSoft / heroBtnGhost classes, or the older
 * `btn btn-white` / `btn btn-glass` buttons, which get the same two looks here.
 */
export function Hero({ kicker, title, children, actions }: { kicker?: ReactNode; title: ReactNode; children: ReactNode; actions: ReactNode }) {
  return (
    <section className={s.hero} aria-label="Today">
      <div className={s.heroBody}>
        {kicker && <span className={s.heroDate}>{kicker}</span>}
        <h1 className={s.heroTitle}>{title}</h1>
        <p className={s.heroText}>{children}</p>
        <div className={s.heroActions}>{actions}</div>
      </div>
      <Wave />
    </section>
  )
}
