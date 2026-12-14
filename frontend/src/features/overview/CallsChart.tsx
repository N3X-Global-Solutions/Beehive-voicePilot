/**
 * "Calls per day" (ported from the VoicePilot app): 14 stacked bars, Incoming (dark) under
 * Campaign (light), drawn in SVG. The last 7 bars add up to the "Last 7 days" tile.
 *
 * Accessibility: the SVG is one image with a summary label; the same numbers are in a
 * visually hidden table. Each bar also has a hover title.
 */
import { useEffect, useId, useRef, useState } from 'react'
import { Card } from '@/vp/components'
import { axisLabels, axisMax, barTotal, chartSubtitle, chartSummary, dayLabelLong, formatCount, last7Total, type DayBar } from './derive'
import s from './overview.module.css'

const PLOT_H = 180
const LABEL_SPACE = 18
const MAX_BAR_W = 24
const GAP = 2 // surface gap between the two segments

function topRounded(x: number, y: number, w: number, h: number, r: number): string {
  const rr = Math.min(r, h, w / 2)
  return `M${x},${y + h}V${y + rr}Q${x},${y} ${x + rr},${y}H${x + w - rr}Q${x + w},${y} ${x + w},${y + rr}V${y + h}Z`
}

export function CallsChart({ days, outgoingLabel, now }: { days: readonly DayBar[]; outgoingLabel: string; now: Date }) {
  const titleId = useId()
  const svgRef = useRef<SVGSVGElement>(null)
  const [plotWidth, setPlotWidth] = useState<number | null>(null)
  useEffect(() => {
    const el = svgRef.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(([entry]) => setPlotWidth(entry.contentRect.width))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  const max = axisMax(days)
  const ticks = [0, 1, 2, 3].map((i) => Math.round((max / 3) * i))
  const y = (v: number) => LABEL_SPACE + PLOT_H - (v / max) * PLOT_H
  const slot = 100 / Math.max(1, days.length)
  const labels = axisLabels(days, now)
  const hasCampaign = days.some((d) => d.campaign > 0)
  const last7 = last7Total(days)
  // 24 px bars, narrower when the slots get tight on small screens.
  const BAR_W = plotWidth ? Math.max(6, Math.min(MAX_BAR_W, (plotWidth / Math.max(1, days.length)) * 0.7)) : MAX_BAR_W
  const out = outgoingLabel.toLowerCase()

  return (
    <Card
      className={s.chartCard}
      aria-label="Calls per day"
      title="Calls per day"
      description={chartSubtitle(days, now)}
      actions={
        <span className={s.chartMeta}>
          <span className={s.tag} data-testid="chart-last7">
            {formatCount(last7)} {last7 === 1 ? 'call' : 'calls'} · last 7 days
          </span>
          <span className={s.legend}>
            <span className={s.legendItem}>
              <i className={s.swIncoming} aria-hidden="true" />
              Incoming
            </span>
            {hasCampaign && (
              <span className={s.legendItem}>
                <i className={s.swCampaign} aria-hidden="true" />
                {outgoingLabel}
              </span>
            )}
          </span>
        </span>
      }
    >
      <div className={s.plot}>
        <svg ref={svgRef} className={s.svg} width="100%" height={LABEL_SPACE + PLOT_H + 1} role="img" aria-labelledby={titleId} data-testid="calls-chart">
          <title id={titleId}>{chartSummary(days)}</title>
          {ticks.map((t) => (
            <g key={t}>
              <line x1="0" x2="100%" y1={y(t) + 0.5} y2={y(t) + 0.5} className={t === 0 ? s.axisLine : s.gridLine} />
              <text x={-8} y={y(t) + 4} textAnchor="end" className={s.tick}>
                {formatCount(t)}
              </text>
            </g>
          ))}
          {days.map((d, i) => {
            const total = barTotal(d)
            const isToday = labels[i] === 'Today'
            const hIn = (d.incoming / max) * PLOT_H
            const hCa = (d.campaign / max) * PLOT_H
            const base = LABEL_SPACE + PLOT_H
            const x = -BAR_W / 2
            const inTop = base - hIn
            const caTop = inTop - hCa - (hIn > 0 && hCa > 0 ? GAP : 0)
            const hover = `${dayLabelLong(d, now)}: ${formatCount(total)} ${total === 1 ? 'call' : 'calls'}${
              hasCampaign ? ` (${formatCount(d.incoming)} incoming, ${formatCount(d.campaign)} ${out})` : ''
            }`
            return (
              <svg key={d.key} x={`${i * slot}%`} width={`${slot}%`} overflow="visible" data-bar={d.key}>
                <title>{hover}</title>
                <rect x="0" y="0" width="100%" height={base} fill="transparent" />
                <svg x="50%" overflow="visible">
                  {hIn > 0 && (
                    <path className={s.barIncoming} d={hCa > 0 ? `M${x},${base}V${inTop}H${x + BAR_W}V${base}Z` : topRounded(x, inTop, BAR_W, hIn, 4)} />
                  )}
                  {hCa > 0 && <path className={s.barCampaign} d={topRounded(x, caTop, BAR_W, hCa, 4)} />}
                  {total > 0 && (
                    <text x={0} y={caTop - 5} textAnchor="middle" className={isToday ? s.valueToday : s.value}>
                      {formatCount(total)}
                    </text>
                  )}
                </svg>
              </svg>
            )
          })}
        </svg>
        <div className={s.xLabels} aria-hidden="true">
          {labels.map((l, i) => (
            <span key={days[i].key} className={l === 'Today' ? s.xToday : undefined}>
              {l}
            </span>
          ))}
        </div>
      </div>
      {/* The div clips: a table ignores its own sr-only width and would widen the page on phones. */}
      <div className="sr-only">
        <table>
          <caption>Answered calls per day, last {formatCount(days.length)} days</caption>
          <thead>
            <tr>
              <th scope="col">Day</th>
              <th scope="col">Incoming</th>
              {hasCampaign && <th scope="col">{outgoingLabel}</th>}
              <th scope="col">Total</th>
            </tr>
          </thead>
          <tbody>
            {days.map((d) => (
              <tr key={d.key}>
                <th scope="row">{dayLabelLong(d, now)}</th>
                <td>{formatCount(d.incoming)}</td>
                {hasCampaign && <td>{formatCount(d.campaign)}</td>}
                <td>{formatCount(barTotal(d))}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className={s.footnote}>Answered calls only. Browser test calls are included.</p>
    </Card>
  )
}
