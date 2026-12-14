/** Decorative voice wave on the Overview hero (ported from the VoicePilot app). Hidden from screen readers. */
import s from './overview.module.css'

const HEIGHTS = [5, 35, 54, 56, 42, 19, 9, 19, 16, 7, 10, 9, 13, 31, 47, 50, 36, 9, 31, 55, 62, 50, 26, 8, 25, 29, 21, 10]

export function Wave() {
  return (
    <span className={s.wave} aria-hidden="true">
      {HEIGHTS.map((h, i) => (
        <i key={i} style={{ height: Math.max(6, h), animationDelay: `${(i % 9) * 0.13}s` }} />
      ))}
    </span>
  )
}
