import type { CSSProperties, ReactNode } from 'react'

// Loading placeholders shaped like the content they stand in for, so a page keeps its layout while
// data loads. The bars are hidden from screen readers; each loading region announces itself once
// through <Loading>. Reduced-motion users get still bars (base.css turns animations off).

type Size = number | string

/** One placeholder bar (or a circle). */
export function Skeleton({ w = '100%', h = 12, r, circle, style }: { w?: Size; h?: Size; r?: Size; circle?: boolean; style?: CSSProperties }) {
  return <span className={`skel${circle ? ' circle' : ''}`} style={{ width: w, height: h, borderRadius: r, ...style }} aria-hidden="true" />
}

/** A region that is loading: screen readers hear `label`, everyone else sees the placeholders.
 *  label="" inside another loading region, so it is announced once. */
export function Loading({ label = 'Loading', className, style, children }: { label?: string; className?: string; style?: CSSProperties; children: ReactNode }) {
  if (!label) {
    return (
      <div className={className} style={style} aria-hidden="true">
        {children}
      </div>
    )
  }
  return (
    <div className={className} style={style} role="status" aria-busy="true">
      <span className="sr-only">{label}…</span>
      {children}
    </div>
  )
}

// Fixed widths, varied by row and column so the placeholders look like real text, not stripes.
const TEXT = [112, 84, 136, 96, 120, 72, 104, 90]
const NUM = [34, 46, 28, 40, 52, 36]
const pick = (list: number[], row: number, col: number) => list[(row * 3 + col * 5) % list.length]

/** What a table cell holds, to draw the right placeholder: plain text, a number (right-aligned),
 *  a status pill, a title with a line under it, an avatar with two lines, an icon and a label,
 *  two short pieces on one line (date and time), or nothing. */
export type SkelCell = 'text' | 'num' | 'pill' | 'two' | 'avatar' | 'icon' | 'pair' | 'none'
export type SkelColumn = { label?: string; cell: SkelCell }

function Cell({ cell, row, col }: { cell: SkelCell; row: number; col: number }) {
  switch (cell) {
    case 'num':
      return <Skeleton w={pick(NUM, row, col)} />
    case 'pill':
      return <Skeleton w={pick([64, 78, 58, 70], row, col)} h={20} r={999} />
    case 'two':
      return (
        <span className="skel-stack">
          <Skeleton w={pick(TEXT, row, col)} />
          <Skeleton w={pick(TEXT, row + 2, col) * 0.6} h={10} />
        </span>
      )
    case 'avatar':
      return (
        <span className="skel-inline">
          <Skeleton w={28} h={28} r={8} />
          <span className="skel-stack">
            <Skeleton w={pick(TEXT, row, col)} />
            <Skeleton w={pick(TEXT, row + 1, col) * 0.6} h={10} />
          </span>
        </span>
      )
    case 'icon':
      return (
        <span className="skel-inline">
          <Skeleton w={14} h={14} r={4} />
          <Skeleton w={pick(TEXT, row, col) * 0.6} />
        </span>
      )
    case 'pair':
      return (
        <span className="skel-inline">
          <Skeleton w={44} />
          <Skeleton w={36} h={10} />
        </span>
      )
    case 'none':
      return null
    default:
      return <Skeleton w={pick(TEXT, row, col)} />
  }
}

/** Placeholder rows for a table whose header is already drawn. */
export function SkeletonRows({ columns, rows = 6 }: { columns: SkelColumn[]; rows?: number }) {
  return (
    <tbody className="skel-rows">
      {Array.from({ length: rows }, (_, row) => (
        <tr key={row}>
          {columns.map((c, col) => (
            <td key={col} className={c.cell === 'num' ? 'num' : undefined}>
              <Cell cell={c.cell} row={row} col={col} />
            </td>
          ))}
        </tr>
      ))}
    </tbody>
  )
}

/** A whole table that is loading: the real column headings, placeholder rows. */
export function TableSkeleton({ columns, rows = 6, label, compact }: { columns: SkelColumn[]; rows?: number; label?: string; compact?: boolean }) {
  return (
    <Loading label={label} className="table-wrap">
      <table className={compact ? 'compact' : undefined}>
        <thead>
          <tr>
            {columns.map((c, i) => (
              <th key={i} className={c.cell === 'num' ? 'num' : undefined}>
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <SkeletonRows columns={columns} rows={rows} />
      </table>
    </Loading>
  )
}

/** A KPI value that is still loading (inside .kpi-value). */
export function KpiValueSkeleton() {
  return <Skeleton w={72} h={26} r={6} />
}

/** A row of KPI tiles (.kpis) that are loading. */
export function KpisSkeleton({ count = 5, label, className = 'kpis' }: { count?: number; label?: string; className?: string }) {
  return (
    <Loading label={label} className={className}>
      {Array.from({ length: count }, (_, i) => (
        <div key={i} className="kpi">
          <div className="kpi-top">
            <Skeleton w={pick(TEXT, i, 1) * 0.8} />
            <Skeleton w={28} h={28} r={8} />
          </div>
          <div className="kpi-value">
            <KpiValueSkeleton />
          </div>
          <div className="kpi-sub">
            <Skeleton w={pick(TEXT, i, 2)} h={10} />
          </div>
        </div>
      ))}
    </Loading>
  )
}

/** A bar chart that is loading (same footprint as .chart). */
export function ChartSkeleton({ bars = 14, label }: { bars?: number; label?: string }) {
  return (
    <Loading label={label} className="chart">
      <div className="skel-chart">
        {Array.from({ length: bars }, (_, i) => (
          <Skeleton key={i} w="auto" h={`${28 + ((i * 37) % 60)}%`} />
        ))}
      </div>
    </Loading>
  )
}

/** List rows with an icon tile and two lines (.doc-list / .status-list style). */
export function ListSkeleton({ rows = 4, label, icon = true }: { rows?: number; label?: string; icon?: boolean }) {
  return (
    <Loading label={label}>
      <ul className="doc-list">
        {Array.from({ length: rows }, (_, i) => (
          <li key={i} className="skel-list-item">
            {icon && <Skeleton w={38} h={38} r={10} />}
            <span className="skel-stack grow">
              <Skeleton w={pick(TEXT, i, 0) * 1.4} />
              <Skeleton w={pick(TEXT, i, 1)} h={10} />
            </span>
          </li>
        ))}
      </ul>
    </Loading>
  )
}

/** A card (campaign card, integration card…) that is loading: title, a line, a block of text. */
export function CardSkeleton({ className = 'campaign-card', lines = 2 }: { className?: string; lines?: number }) {
  return (
    <div className={`${className} skel-card`}>
      <span className="skel-inline" style={{ justifyContent: 'space-between' }}>
        <span className="skel-stack">
          <Skeleton w={150} h={14} />
          <Skeleton w={110} h={10} />
        </span>
        <Skeleton w={64} h={20} r={999} />
      </span>
      {Array.from({ length: lines }, (_, i) => (
        <Skeleton key={i} w={i === lines - 1 ? '60%' : '100%'} h={10} />
      ))}
    </div>
  )
}

/** A grid of loading cards. */
export function CardGridSkeleton({ count = 3, gridClass = 'campaign-grid', cardClass = 'campaign-card', lines, label }: { count?: number; gridClass?: string; cardClass?: string; lines?: number; label?: string }) {
  return (
    <Loading label={label} className={gridClass}>
      {Array.from({ length: count }, (_, i) => (
        <CardSkeleton key={i} className={cardClass} lines={lines} />
      ))}
    </Loading>
  )
}

/** The head of a page that is loading (in place of <PageHead>). */
export function PageHeadSkeleton() {
  return (
    <div className="page-head" aria-hidden="true">
      <span className="skel-stack" style={{ gap: 10 }}>
        <Skeleton w={80} h={10} />
        <Skeleton w={220} h={24} r={6} />
        <Skeleton w={360} h={11} />
      </span>
    </div>
  )
}

/** A card with a heading and placeholder rows: a page's main table while it loads. */
export function CardTableSkeleton({ columns, rows = 8, label }: { columns: SkelColumn[]; rows?: number; label?: string }) {
  return (
    <div className="card">
      <div className="card-head">
        <span className="skel-stack grow">
          <Skeleton w={140} h={13} />
          <Skeleton w={240} h={10} />
        </span>
      </div>
      <TableSkeleton columns={columns} rows={rows} label={label} />
    </div>
  )
}

/** Generic columns for a page whose own table isn't known yet. */
const GENERIC_COLUMNS: SkelColumn[] = [{ cell: 'avatar' }, { cell: 'text' }, { cell: 'pill' }, { cell: 'num' }, { cell: 'num' }]

/** A whole page that is loading, before the app knows what's on it: shaped like an overview
 *  (KPIs and cards), a card grid, or a table. */
export function PageSkeleton({ variant = 'table' }: { variant?: 'overview' | 'cards' | 'table' }) {
  return (
    <Loading label="Loading the page">
      <PageHeadSkeleton />
      {variant === 'overview' ? (
        <>
          <KpisSkeleton label="" />
          <div className="row-2-1">
            <div className="card">
              <ChartSkeleton label="" />
            </div>
            <div className="card">
              <ListSkeleton rows={4} icon={false} label="" />
            </div>
          </div>
        </>
      ) : variant === 'cards' ? (
        <CardGridSkeleton count={6} label="" />
      ) : (
        <CardTableSkeleton columns={GENERIC_COLUMNS} label="" />
      )}
    </Loading>
  )
}
