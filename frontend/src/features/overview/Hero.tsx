import type { ReactNode } from 'react'

const HERO_WAVE = [30, 56, 84, 60, 100, 72, 46, 90, 64, 36, 70, 48, 24]

/** Greeting banner with an animated waveform, shared by the admin and client overviews. */
export function Hero({ kicker, title, children, actions }: { kicker?: ReactNode; title: ReactNode; children: ReactNode; actions: ReactNode }) {
  return (
    <div className="hero">
      <div>
        {kicker && <span className="hero-kicker">{kicker}</span>}
        <h1>{title}</h1>
        <p>{children}</p>
        <div className="actions">{actions}</div>
      </div>
      <div className="hero-art" aria-hidden="true">
        {HERO_WAVE.map((h, i) => (
          <span key={i} style={{ height: h, animationDelay: `${i * 0.11}s` }} />
        ))}
      </div>
    </div>
  )
}
