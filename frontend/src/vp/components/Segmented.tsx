import { useRef, type KeyboardEvent } from 'react'
import s from './Segmented.module.css'
import { cx } from './cx'

export interface SegmentedOption<T extends string> {
  value: T
  label: string
}

export interface SegmentedProps<T extends string> {
  /** Accessible name, or pass `labelledBy`. */
  label?: string
  labelledBy?: string
  options: readonly SegmentedOption<T>[]
  value: T
  onChange: (value: T) => void
  /** `pills`: rounded options that wrap (009 "Payment not found" reasons). Default `boxed` (`.seg`). */
  variant?: 'boxed' | 'pills'
  className?: string
}

/**
 * One-of-a-few choice drawn as joined buttons (partner `.seg`: 009 Paid by, 010 Add or remove).
 * A radio group: Tab reaches the picked option, arrow keys move and pick.
 */
export function Segmented<T extends string>({ label, labelledBy, options, value, onChange, variant = 'boxed', className }: SegmentedProps<T>) {
  const refs = useRef<Array<HTMLButtonElement | null>>([])
  function onKey(e: KeyboardEvent, i: number) {
    const step = e.key === 'ArrowRight' || e.key === 'ArrowDown' ? 1 : e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? -1 : 0
    if (!step) return
    e.preventDefault()
    const next = (i + step + options.length) % options.length
    onChange(options[next]!.value)
    refs.current[next]?.focus()
  }
  return (
    <div role="radiogroup" aria-label={label} aria-labelledby={labelledBy} className={cx(s.seg, variant === 'pills' && s.pills, className)}>
      {options.map((o, i) => {
        const on = o.value === value
        return (
          <button
            key={o.value}
            ref={(el) => {
              refs.current[i] = el
            }}
            type="button"
            role="radio"
            aria-checked={on}
            tabIndex={on ? 0 : -1}
            className={s.opt}
            onClick={() => onChange(o.value)}
            onKeyDown={(e) => onKey(e, i)}
          >
            {o.label}
          </button>
        )
      })}
    </div>
  )
}
