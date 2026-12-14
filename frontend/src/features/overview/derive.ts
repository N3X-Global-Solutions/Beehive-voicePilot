/**
 * Pure Overview logic (ported from the VoicePilot app's overview/derive.ts): dates, counts,
 * chart numbers and the small sentences. Everything works in the browser's local time.
 */
import type { Agent, CallSession, Client } from '@/lib/api'
import { parseDate } from '@/lib/format'

/* ------------------------------------------------------------------ */
/* Numbers and words                                                   */
/* ------------------------------------------------------------------ */

export const formatCount = (n: number) => n.toLocaleString('en-IN')

export const plural = (n: number, one: string, many: string) => `${formatCount(n)} ${n === 1 ? one : many}`

/** "2m 07s" · "45s" · "—" for nothing. */
export function formatCallLength(seconds: number): string {
  const s = Math.max(0, Math.round(seconds))
  if (s === 0) return '—'
  if (s < 60) return `${s}s`
  if (s < 3600) return `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, '0')}s`
  return `${Math.floor(s / 3600)}h ${String(Math.floor((s % 3600) / 60)).padStart(2, '0')}m`
}

/** "+91 98746 28898" for Indian mobiles; anything else as stored. */
export function formatPhone(raw: string): string {
  const m = /^\+91(\d{5})(\d{5})$/.exec(raw)
  return m ? `+91 ${m[1]} ${m[2]}` : raw
}

/* ------------------------------------------------------------------ */
/* Dates (local time)                                                  */
/* ------------------------------------------------------------------ */

const WEEKDAYS_LONG = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']
const WEEKDAYS_SHORT = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
const MONTHS_LONG = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
const MONTHS_SHORT = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** Local calendar day, "2026-12-09". */
export function dayKey(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

export function startOfDay(d: Date, offsetDays = 0): Date {
  const x = new Date(d)
  x.setHours(0, 0, 0, 0)
  x.setDate(x.getDate() + offsetDays)
  return x
}

/** "Wednesday, 9 December" (the year only when it isn't this year). */
export function formatLongDate(d: Date, now = new Date()): string {
  const base = `${WEEKDAYS_LONG[d.getDay()]}, ${d.getDate()} ${MONTHS_LONG[d.getMonth()]}`
  return d.getFullYear() === now.getFullYear() ? base : `${base} ${d.getFullYear()}`
}

/** "5:19 PM" · "10 AM". */
export function formatClock(d: Date): string {
  const h = d.getHours()
  const m = d.getMinutes()
  const h12 = h % 12 || 12
  return `${h12}${m ? `:${String(m).padStart(2, '0')}` : ''} ${h < 12 ? 'AM' : 'PM'}`
}

/** "Today" · "Yesterday" · "Tue, 1 Dec" (· year when not this year). */
export function formatDay(d: Date, now = new Date()): string {
  const key = dayKey(d)
  if (key === dayKey(now)) return 'Today'
  if (key === dayKey(startOfDay(now, -1))) return 'Yesterday'
  const base = `${WEEKDAYS_SHORT[d.getDay()]}, ${d.getDate()} ${MONTHS_SHORT[d.getMonth()]}`
  return d.getFullYear() === now.getFullYear() ? base : `${base} ${d.getFullYear()}`
}

/** "Today, 5:19 PM" · "Tue, 1 Dec, 5:19 PM". */
export function formatWhen(iso: string, now = new Date()): string {
  const d = parseDate(iso)
  return `${formatDay(d, now)}, ${formatClock(d)}`
}

/** "just now" · "25 min ago" · "3 h ago", then the date and time. */
export function formatRelative(iso: string, now = new Date()): string {
  const diff = Math.floor((now.getTime() - parseDate(iso).getTime()) / 1000)
  if (diff < -60 || diff >= 86_400) return formatWhen(iso, now)
  if (diff < 60) return 'just now'
  if (diff < 3600) return `${Math.floor(diff / 60)} min ago`
  return `${Math.floor(diff / 3600)} h ago`
}

/** "just now" · "25 min ago" · "3 h ago", then just the day ("Yesterday", "Mon, 7 Dec"). For short list lines. */
export function formatAgo(iso: string, now = new Date()): string {
  const diff = Math.floor((now.getTime() - parseDate(iso).getTime()) / 1000)
  if (diff < -60 || diff >= 86_400) return formatDay(parseDate(iso), now)
  return formatRelative(iso, now)
}

/* ------------------------------------------------------------------ */
/* Calls                                                               */
/* ------------------------------------------------------------------ */

/** Calls the dashboard counts: answered (completed) calls, browser tests included. */
export const isAnswered = (c: CallSession) => c.status === 'completed'

/** A call the agent made: campaign calls and one-off calls to a lead. */
export const isOutgoing = (c: CallSession) => !!c.campaign_id || c.direction === 'outbound'

export const callDay = (c: CallSession) => dayKey(parseDate(c.started_at))

/** Inbound = answers calls, outbound = makes calls, null = not on a number yet. */
export function agentDirection(agent: Agent, client: Client): 'inbound' | 'outbound' | null {
  const set = agent.config.profile?.direction
  if (set) return set
  if (client.phone_lines.some((l) => l.inbound_agent_id === agent.id)) return 'inbound'
  return null
}

export const isDraft = (agent: Agent) => agent.config.profile?.status === 'draft'

/* ------------------------------------------------------------------ */
/* Chart                                                               */
/* ------------------------------------------------------------------ */

export type DayBar = { key: string; date: Date; incoming: number; campaign: number }

export const barTotal = (d: DayBar) => d.incoming + d.campaign

/** The last `n` local days (oldest first) with answered calls split into incoming and outgoing. */
export function callsPerDay(calls: readonly CallSession[], n: number, now = new Date()): DayBar[] {
  const days: DayBar[] = Array.from({ length: n }, (_, i) => {
    const date = startOfDay(now, i - (n - 1))
    return { key: dayKey(date), date, incoming: 0, campaign: 0 }
  })
  const byKey = new Map(days.map((d) => [d.key, d]))
  for (const c of calls) {
    if (!isAnswered(c)) continue
    const day = byKey.get(callDay(c))
    if (!day) continue
    if (isOutgoing(c)) day.campaign++
    else day.incoming++
  }
  return days
}

/** The 7 newest bars, summed. Equals the "Last 7 days" tile. */
export function last7Total(days: readonly DayBar[]): number {
  return days.slice(-7).reduce((n, d) => n + barTotal(d), 0)
}

/** Axis top: 3 round steps above the busiest day (24 → 30, 10 → 15, 4 → 6), so the ticks are whole numbers. */
export function axisMax(days: readonly DayBar[]): number {
  const top = Math.max(0, ...days.map(barTotal))
  const raw = Math.max(1, (top + 1) / 3)
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 5, 10].map((m) => m * mag).find((x) => x >= raw) ?? raw
  return Math.max(3, step * 3)
}

/** X labels: "26 Nov", then day numbers, a month name when the month changes, "Today". */
export function axisLabels(days: readonly DayBar[], now = new Date()): string[] {
  const today = dayKey(now)
  return days.map((d, i) => {
    if (d.key === today) return 'Today'
    const monthChanged = i === 0 || days[i - 1].date.getMonth() !== d.date.getMonth()
    return monthChanged ? `${d.date.getDate()} ${MONTHS_SHORT[d.date.getMonth()]}` : String(d.date.getDate())
  })
}

/** "today" · "yesterday" · "Mon, 30 Nov" for the chart's sub-line. */
function dayName(d: Date, now: Date): string {
  const word = formatDay(d, now)
  return word === 'Today' || word === 'Yesterday' ? word.toLowerCase() : word
}

/** "Last 14 days · busiest day: today, 24 calls" (ties go to the newest day). */
export function chartSubtitle(days: readonly DayBar[], now = new Date()): string {
  const base = `Last ${formatCount(days.length)} days`
  let best: DayBar | null = null
  for (const d of days) if (!best || barTotal(d) >= barTotal(best)) best = d
  if (!best || barTotal(best) === 0) return base
  return `${base} · busiest day: ${dayName(best.date, now)}, ${plural(barTotal(best), 'call', 'calls')}`
}

/** Screen-reader / hover name for a day: "Wed, 18 Nov" / "Today". */
export function dayLabelLong(d: DayBar, now = new Date()): string {
  return formatDay(d.date, now)
}

export function chartSummary(days: readonly DayBar[]): string {
  const today = days.at(-1)
  const todayText = today ? ` Today: ${formatCount(barTotal(today))}.` : ''
  return `Answered calls per day for the last ${formatCount(days.length)} days. Last 7 days: ${formatCount(last7Total(days))} calls.${todayText}`
}

/* ------------------------------------------------------------------ */
/* Hero                                                                */
/* ------------------------------------------------------------------ */

/** "Today your agents talked to 24 callers and found 5 interested leads. 2 campaigns are running." */
export function heroSentence(d: { talkedToday: number; interestedToday: number; running: number; liveAgents: number }): string {
  const who = d.liveAgents === 1 ? 'your agent' : 'your agents'
  const first =
    d.talkedToday === 0
      ? `No calls yet today. ${who === 'your agent' ? 'Your agent is' : 'Your agents are'} ready when your customers call.`
      : `Today ${who} talked to ${plural(d.talkedToday, 'caller', 'callers')}${
          d.interestedToday > 0 ? ` and found ${plural(d.interestedToday, 'interested lead', 'interested leads')}` : ''
        }.`
  if (d.running === 0) return first
  return `${first} ${d.running === 1 ? '1 campaign is running.' : `${formatCount(d.running)} campaigns are running.`}`
}
