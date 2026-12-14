import { useEffect, useRef, useState, type ReactNode } from 'react'
import s from './Table.module.css'
import { cx } from './cx'

export interface TableColumn<T> {
  key: string
  header: ReactNode
  cell: (row: T) => ReactNode
  align?: 'left' | 'right'
  nowrap?: boolean
  /** CSS width, e.g. "120px". */
  width?: string
}

/**
 * Phone card (183): "one card per row with the name, its status badge, one line of detail
 * and the row's main action".
 */
export interface TableCardSpec<T> {
  title: (row: T) => ReactNode
  status?: (row: T) => ReactNode
  detail?: (row: T) => ReactNode
  action?: (row: T) => ReactNode
}

export interface TableProps<T> {
  columns: readonly TableColumn<T>[]
  rows: readonly T[]
  rowKey: (row: T) => string
  /** Accessible name of the table (visually hidden). */
  caption: string
  card: TableCardSpec<T>
  /** Optional row click (also give each row a real link/button for keyboard users). */
  onRowClick?: (row: T) => void
  className?: string
}

/** Desktop/tablet table that collapses to cards under 768 px. */
export function Table<T>({ columns, rows, rowKey, caption, card, onRowClick, className }: TableProps<T>) {
  // WCAG 2.1.1: when the table is wider than its box, the scroll area must be reachable by keyboard.
  const scrollRef = useRef<HTMLDivElement>(null)
  const [overflows, setOverflows] = useState(false)
  useEffect(() => {
    const el = scrollRef.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const check = () => setOverflows(el.scrollWidth > el.clientWidth + 1)
    check()
    const ro = new ResizeObserver(check)
    ro.observe(el)
    if (el.firstElementChild) ro.observe(el.firstElementChild)
    return () => ro.disconnect()
  }, [])
  return (
    <div className={cx(s.wrap, className)}>
      <div
        ref={scrollRef}
        className={s.scroll}
        {...(overflows ? { tabIndex: 0, role: 'region', 'aria-label': `${caption} (scrolls sideways)` } : {})}
      >
        <table className={s.tbl}>
          <caption className="sr-only">{caption}</caption>
          <thead>
            <tr>
              {columns.map((c) => (
                <th key={c.key} scope="col" className={cx(c.align === 'right' && s.right)} style={c.width ? { width: c.width } : undefined}>
                  {c.header}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={rowKey(row)} className={cx(onRowClick && s.clickable)} onClick={onRowClick ? () => onRowClick(row) : undefined}>
                {columns.map((c) => (
                  <td key={c.key} className={cx(c.align === 'right' && s.right, c.nowrap !== false && s.nowrap)}>
                    {c.cell(row)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ul className={s.cards} aria-label={caption}>
        {rows.map((row) => (
          <li key={rowKey(row)} className={s.card}>
            <div className={s.cardTop}>
              <span className={s.cardTitle}>{card.title(row)}</span>
              {card.status?.(row)}
            </div>
            {card.detail && <div className={s.cardDetail}>{card.detail(row)}</div>}
            {card.action && <div className={s.cardAction}>{card.action(row)}</div>}
          </li>
        ))}
      </ul>
    </div>
  )
}
