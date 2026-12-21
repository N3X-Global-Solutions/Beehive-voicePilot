import { api, type CallRow, type Client } from '@/lib/api'
import type { Tone } from '@/lib/colors'
import { parseDate } from '@/lib/format'
import { useLiveList } from '@/lib/useLiveList'

/** Every call status, in the order the status filter lists them. */
export const CALL_STATUSES = ['dialing', 'active', 'completed', 'no_answer', 'busy', 'failed'] as const

export const STATUS_TONE: Record<string, Tone> = {
  completed: 'green',
  failed: 'red',
  active: 'blue',
  dialing: 'amber',
  no_answer: 'amber',
  busy: 'amber',
}

/** Call status as shown in tables: "no_answer" -> "no answer". */
export function statusLabel(status: string) {
  return status.replace('_', ' ')
}

export const CHANNEL_LABEL: Record<string, string> = {
  browser: 'Browser',
  twilio: 'Twilio',
  exotel: 'Exotel',
  plivo: 'Plivo',
  telnyx: 'Telnyx',
  chat: 'Chat',
}

export type AgentRef = { agentId: string; agentName: string; clientId: string; clientName: string }

/** agent id → agent + client names, for labelling calls. */
export function agentIndex(clients: Client[]) {
  const map = new Map<string, AgentRef>()
  for (const c of clients) for (const a of c.agents) map.set(a.id, { agentId: a.id, agentName: a.name, clientId: c.id, clientName: c.name })
  return map
}

export type CallFilters = { agent_id?: string; q?: string; channel?: string; status?: string }

/** Newest first, as the API lists them: start time, then id. */
export function newestFirst(a: CallRow, b: CallRow) {
  const byTime = parseDate(b.started_at).getTime() - parseDate(a.started_at).getTime()
  if (byTime) return byTime
  if (a.started_at !== b.started_at) return a.started_at < b.started_at ? 1 : -1 // same millisecond
  return a.id < b.id ? 1 : a.id > b.id ? -1 : 0
}

/** The call logs, a page at a time (see useLiveList), kept live: rows change as calls do.
 *  atTop: whether the top of the table is on screen, so new calls can go straight in. */
export function useCallList(filters: CallFilters, atTop: () => boolean, pageSize?: number) {
  return useLiveList<CallRow>({
    query: JSON.stringify([filters, pageSize]),
    kind: 'call',
    fetchPage: (cursor) => api.calls({ ...filters, cursor, limit: pageSize }),
    fetchIds: (ids) => api.calls({ ...filters, ids }),
    compare: newestFirst,
    relevant: (n) => !filters.agent_id || n.agent_id === filters.agent_id,
    atTop,
  })
}

const always = () => true

/** The latest `limit` calls (and any that start while the page is open), for the overview pages'
 *  figures. null until loaded. Updates live instead of polling. */
export function useRecentCalls(limit: number) {
  return useCallList({}, always, limit).items
}
