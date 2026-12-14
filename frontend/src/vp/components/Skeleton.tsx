import { useEffect, useState, type CSSProperties, type ReactNode } from 'react'
import s from './Skeleton.module.css'

/** Skeletons only appear for waits longer than this (180). */
export const SKELETON_DELAY_MS = 300

/** True once `active` has stayed true for `delay` ms. */
export function useDelayedFlag(active: boolean, delay = SKELETON_DELAY_MS): boolean {
  const [shown, setShown] = useState(false)
  useEffect(() => {
    if (!active) {
      setShown(false)
      return
    }
    const t = setTimeout(() => setShown(true), delay)
    return () => clearTimeout(t)
  }, [active, delay])
  return active && shown
}

export interface SkeletonBlockProps {
  width?: CSSProperties['width']
  height?: CSSProperties['height']
  radius?: CSSProperties['borderRadius']
  style?: CSSProperties
}

/** One shimmer bar. Use inside <Skeleton> so it only shows after 300 ms. */
export function SkeletonBlock({ width = '100%', height = 12, radius, style }: SkeletonBlockProps) {
  return <span className={s.block} style={{ width, height, borderRadius: radius, ...style }} aria-hidden="true" />
}

export interface SkeletonProps {
  /** Screen-reader text, e.g. "Loading calls". Default "Loading". */
  label?: string
  /** Default 300 ms. */
  delay?: number
  /** Skeleton layout following the real layout. Defaults to 3 bars. */
  children?: ReactNode
  className?: string
}

/**
 * Loading placeholder that renders nothing for the first 300 ms (180).
 * Mount it while the data is loading; unmount when it arrives. Never show an empty state before the data has arrived.
 */
export function Skeleton({ label = 'Loading', delay = SKELETON_DELAY_MS, children, className }: SkeletonProps) {
  const shown = useDelayedFlag(true, delay)
  if (!shown) return null
  return (
    <div aria-busy="true" className={className} data-testid="skeleton">
      <span className="sr-only">{label}</span>
      {children ?? (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          <SkeletonBlock width="40%" height={16} />
          <SkeletonBlock width="90%" />
          <SkeletonBlock width="70%" />
        </div>
      )}
    </div>
  )
}

/** Overview-style tiles (180 "Overview tiles"). */
export function SkeletonTiles({ count = 5, label = 'Loading' }: { count?: number; label?: string }) {
  return (
    <Skeleton label={label}>
      <div className={s.tiles}>
        {Array.from({ length: count }, (_, i) => (
          <div className={s.tile} key={i}>
            <SkeletonBlock width="55%" height={12} />
            <SkeletonBlock width="40%" height={28} />
            <SkeletonBlock width="75%" height={10} />
          </div>
        ))}
      </div>
    </Skeleton>
  )
}

/** Table rows in the real columns (180 "Call logs · 6 rows"). `columns` are CSS grid track sizes. */
export function SkeletonRows({
  rows = 6,
  columns = ['2fr', '1fr', '1fr', '1fr', '1fr'],
  label = 'Loading',
}: {
  rows?: number
  columns?: readonly string[]
  label?: string
}) {
  const grid = { gridTemplateColumns: columns.join(' ') }
  return (
    <Skeleton label={label}>
      <div className={s.rows}>
        <div className={`${s.row} ${s.head}`} style={grid}>
          {columns.map((_, c) => (
            <SkeletonBlock key={c} width="50%" height={10} />
          ))}
        </div>
        {Array.from({ length: rows }, (_, r) => (
          <div className={s.row} style={grid} key={r}>
            {columns.map((_, c) => (
              <SkeletonBlock key={c} width={c === 0 ? '80%' : '60%'} height={12} />
            ))}
          </div>
        ))}
      </div>
    </Skeleton>
  )
}
