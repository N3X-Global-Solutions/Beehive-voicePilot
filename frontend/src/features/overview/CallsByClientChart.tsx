import { useMemo, useState } from 'react'
import type { AgentRef } from '@/features/calls/useCalls'
import type { CallSession, Client } from '@/lib/api'
import { parseDate } from '@/lib/format'

// Up to five clients get their own colour (the --series tokens, validated for colour-blind
// separation in light and dark); the rest fold into "Other". Colours go in a fixed order, by
// when the client was onboarded, so a client keeps its colour as volumes shift.
const MAX_SERIES = 5
const OTHER = 'other'

type Series = { id: string; name: string; color: string; total: number }

function niceStep(max: number) {
  const raw = Math.max(1, max / 4)
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw
  return Math.max(1, Math.ceil(step))
}

/** Calls per day, stacked by client, with a legend and a per-day tooltip. */
export function CallsByClientChart({ calls, agents, clients, days }: { calls: CallSession[]; agents: Map<string, AgentRef>; clients: Client[]; days: number }) {
  const [hover, setHover] = useState<number | null>(null)
  // Fixed when the page opens, like the overview's own 14-day window.
  const [now] = useState(() => new Date())

  const { series, buckets, top } = useMemo(() => {
    const buckets = Array.from({ length: days }, (_, i) => {
      const d = new Date(now)
      d.setHours(0, 0, 0, 0)
      d.setDate(d.getDate() - (days - 1 - i))
      return { date: d, counts: new Map<string, number>(), total: 0 }
    })
    const byKey = new Map(buckets.map((b) => [b.date.toDateString(), b]))
    const totals = new Map<string, number>()
    for (const c of calls) {
      const bucket = byKey.get(parseDate(c.started_at).toDateString())
      const clientId = agents.get(c.agent_id)?.clientId
      if (!bucket || !clientId) continue
      bucket.counts.set(clientId, (bucket.counts.get(clientId) ?? 0) + 1)
      bucket.total++
      totals.set(clientId, (totals.get(clientId) ?? 0) + 1)
    }
    const busiest = [...totals.entries()].sort((a, b) => b[1] - a[1]).slice(0, MAX_SERIES).map(([id]) => id)
    const onboarded = [...clients].sort((a, b) => parseDate(a.created_at).getTime() - parseDate(b.created_at).getTime())
    const series: Series[] = onboarded
      .filter((c) => busiest.includes(c.id))
      .map((c, i) => ({ id: c.id, name: c.name, color: `var(--series-${i + 1})`, total: totals.get(c.id) ?? 0 }))
    const shown = new Set(series.map((s) => s.id))
    const otherTotal = [...totals.entries()].filter(([id]) => !shown.has(id)).reduce((s, [, n]) => s + n, 0)
    if (otherTotal) series.push({ id: OTHER, name: 'Other clients', color: 'var(--faint)', total: otherTotal })
    // Fold the non-series clients of each day into "other".
    for (const b of buckets) {
      let other = 0
      for (const [id, n] of b.counts) if (!shown.has(id)) other += n
      if (other) b.counts.set(OTHER, other)
    }
    const step = niceStep(Math.max(0, ...buckets.map((b) => b.total)))
    return { series, buckets, top: step * 4 }
  }, [calls, agents, clients, days, now])

  const total = buckets.reduce((s, b) => s + b.total, 0)
  const ticks = [4, 3, 2, 1, 0].map((i) => (top / 4) * i)
  const label = (d: Date) => d.toLocaleDateString(undefined, { day: 'numeric', month: 'short' })
  const hovered = hover != null ? buckets[hover] : null

  return (
    <div className="chart stacked-chart">
      {series.length > 0 && (
        <div className="chart-legend" aria-label="Clients">
          {series.map((s) => (
            <span key={s.id} className="legend-item">
              <i style={{ background: s.color }} aria-hidden="true" />
              <span className="truncate">{s.name}</span>
              <b>{s.total}</b>
            </span>
          ))}
        </div>
      )}
      <div className="chart-body">
        <div className="chart-y" aria-hidden="true">
          {ticks.map((t) => (
            <span key={t}>{t.toLocaleString()}</span>
          ))}
        </div>
        <div className="chart-plot">
          <div className="chart-grid" role="img" aria-label={`${total} calls over the last ${days} days, stacked by client`} onMouseLeave={() => setHover(null)}>
            {buckets.map((b, i) => (
              <div
                key={b.date.toISOString()}
                className={`daybar${b.total === 0 ? ' zero' : ''}${hover === i ? ' active' : ''}`}
                tabIndex={0}
                aria-label={`${label(b.date)}: ${b.total} call${b.total === 1 ? '' : 's'}`}
                onMouseEnter={() => setHover(i)}
                onFocus={() => setHover(i)}
                onBlur={() => setHover(null)}
              >
                <div className="stack-col" style={{ height: `${(b.total / top) * 100}%` }}>
                  {series.map((s) =>
                    b.counts.get(s.id) ? <span key={s.id} style={{ flexGrow: b.counts.get(s.id), background: s.color }} /> : null,
                  )}
                </div>
              </div>
            ))}
          </div>
          {hovered && hover != null && (
            <div
              className="chart-tip"
              style={{
                left: `${((hover + 0.5) / buckets.length) * 100}%`,
                transform: hover < 2 ? 'translateX(-12%)' : hover > buckets.length - 3 ? 'translateX(-88%)' : 'translateX(-50%)',
              }}
              role="status"
            >
              <div className="chart-tip-head">
                <span>{hovered.date.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' })}</span>
                <b>
                  {hovered.total} call{hovered.total === 1 ? '' : 's'}
                </b>
              </div>
              {series
                .filter((s) => hovered.counts.get(s.id))
                .reverse()
                .map((s) => (
                  <div key={s.id} className="chart-tip-row">
                    <i style={{ background: s.color }} aria-hidden="true" />
                    <span className="truncate">{s.name}</span>
                    <b>{hovered.counts.get(s.id)}</b>
                  </div>
                ))}
            </div>
          )}
          <div className="daybar-labels">
            {buckets.map((b, i) => (
              <span key={i}>{i % 2 === 1 ? '' : label(b.date)}</span>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}
