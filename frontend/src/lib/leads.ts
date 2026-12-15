import type { CallOutcome, Campaign, CampaignEntry, CampaignStatus, EntryStatus, LeadSource, LeadStatus } from './api'
import type { Tone } from './colors'

export const LEAD_STATUS: Record<LeadStatus, { label: string; tone: Tone; hint: string }> = {
  new: { label: 'New', tone: 'brand', hint: 'Never called. Only new leads go into campaigns.' },
  existing: { label: 'Already in CRM', tone: 'gray', hint: 'Was in your CRM or sheet before it was connected, so it isn’t called automatically. Mark as new to call it.' },
  queued: { label: 'Queued', tone: 'blue', hint: 'Waiting in a running campaign' },
  calling: { label: 'Calling', tone: 'blue', hint: 'A call is ringing or in progress' },
  answered: { label: 'Answered', tone: 'green', hint: 'Spoke with an agent' },
  no_answer: { label: 'No answer', tone: 'amber', hint: "The last call wasn't answered" },
  unreachable: { label: 'Unreachable', tone: 'red', hint: 'Every campaign attempt went unanswered' },
}

export const OUTCOME: Record<CallOutcome, { label: string; tone: Tone }> = {
  interested: { label: 'Interested', tone: 'green' },
  callback: { label: 'Call back', tone: 'blue' },
  not_interested: { label: 'Not interested', tone: 'gray' },
  no_decision: { label: 'No decision', tone: 'gray' },
  wrong_number: { label: 'Wrong number', tone: 'amber' },
  do_not_call: { label: 'Do not call', tone: 'red' },
  voicemail: { label: 'Voicemail', tone: 'gray' },
}

export const SOURCE: Record<LeadSource, string> = {
  manual: 'Added by hand',
  csv: 'CSV import',
  inbound: 'Inbound call',
  crm: 'CRM',
  sheets: 'Google Sheets',
  webhook: 'Webhook',
}

/** Where the lead came from, naming its CRM (Zoho, HubSpot, Salesforce or Bitrix24) when it's from one. */
export function sourceLabel(lead: { source: LeadSource; external_id: string }) {
  if (lead.external_id.startsWith('hubspot:')) return lead.source === 'crm' ? 'HubSpot' : `${SOURCE[lead.source] ?? lead.source} · in HubSpot`
  if (lead.external_id.startsWith('salesforce:')) return lead.source === 'crm' ? 'Salesforce' : `${SOURCE[lead.source] ?? lead.source} · in Salesforce`
  if (lead.external_id.startsWith('bitrix24:')) return lead.source === 'crm' ? 'Bitrix24' : `${SOURCE[lead.source] ?? lead.source} · in Bitrix24`
  if (lead.external_id.startsWith('zoho:')) return 'Zoho CRM'
  return SOURCE[lead.source] ?? lead.source
}

/** The lead's record in its CRM, when we can link to it (Salesforce's comes from the server: it knows the org's address). */
export function crmLink(lead: { external_id: string; crm_url?: string }): { label: string; url: string } | null {
  if (lead.crm_url && lead.external_id.startsWith('salesforce:')) return { label: 'Open in Salesforce', url: lead.crm_url }
  if (lead.crm_url && lead.external_id.startsWith('bitrix24:')) return { label: 'Open in Bitrix24', url: lead.crm_url }
  const m = /^hubspot:(\d+):(\d+)$/.exec(lead.external_id)
  return m ? { label: 'Open in HubSpot', url: `https://app.hubspot.com/contacts/${m[1]}/record/0-1/${m[2]}` } : null
}

export const CAMPAIGN_STATUS: Record<CampaignStatus, { label: string; tone: Tone }> = {
  scheduled: { label: 'Scheduled', tone: 'blue' },
  running: { label: 'Running', tone: 'green' },
  paused: { label: 'Paused', tone: 'amber' },
  completed: { label: 'Completed', tone: 'gray' },
  cancelled: { label: 'Cancelled', tone: 'gray' },
}

export const ENTRY_STATUS: Record<EntryStatus, { label: string; tone: Tone }> = {
  queued: { label: 'Queued', tone: 'gray' },
  calling: { label: 'Calling', tone: 'blue' },
  retry: { label: 'Retry pending', tone: 'amber' },
  done: { label: 'Answered', tone: 'green' },
  unreachable: { label: 'Unreachable', tone: 'red' },
  skipped: { label: 'Skipped', tone: 'gray' },
  cancelled: { label: 'Cancelled', tone: 'gray' },
}

export const DAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

export function leadName(lead: { first_name: string; last_name: string }) {
  return [lead.first_name, lead.last_name].filter(Boolean).join(' ')
}

/** "09:00" from minutes after midnight. */
export function hhmm(minutes: number) {
  return `${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}`
}

/** "9 AM–9 PM" style label for a calling window. */
export function windowLabel(start: number, end: number) {
  const fmt = (m: number) => {
    const h = Math.floor(m / 60) % 24
    const mm = m % 60
    const suffix = h < 12 ? 'AM' : 'PM'
    const h12 = h % 12 || 12
    return mm ? `${h12}:${String(mm).padStart(2, '0')} ${suffix}` : `${h12} ${suffix}`
  }
  return `${fmt(start)}–${fmt(end)}`
}

/** "Mon–Sat" / "Every day" / "Mon, Wed, Fri". */
export function daysLabel(days: number[]) {
  if (days.length === 7) return 'Every day'
  const sorted = [...days].sort()
  const consecutive = sorted.every((d, i) => i === 0 || d === sorted[i - 1] + 1)
  if (consecutive && sorted.length > 2) return `${DAY_NAMES[sorted[0]]}–${DAY_NAMES[sorted[sorted.length - 1]]}`
  return sorted.map((d) => DAY_NAMES[d]).join(', ')
}

export function progressOf(c: Campaign) {
  const s = c.stats.by_status
  const finished = (s.done ?? 0) + (s.unreachable ?? 0) + (s.skipped ?? 0) + (s.cancelled ?? 0)
  return { finished, pct: c.total ? Math.round((finished / c.total) * 100) : 0 }
}

/** What to show next to a campaign entry: when it's retried and why, a dial error, or the call summary. */
export function entryDetail(e: CampaignEntry): string {
  if (e.status === 'retry') {
    const why = e.last_call_status === 'busy' ? 'was busy' : e.last_call_status === 'failed' ? e.last_call_error || 'call failed' : 'no answer'
    const at = e.next_attempt_at ? new Date(e.next_attempt_at) : null
    const when = at && at.getTime() > Date.now() ? `Retry at ${at.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })}` : 'Retrying soon'
    return `${when} · ${why}`
  }
  if (e.last_call_status === 'failed' && e.status !== 'done') return e.last_call_error
  if (e.status === 'unreachable') return `No answer after ${e.attempts} ${e.attempts === 1 ? 'try' : 'tries'}${e.last_call_status === 'busy' ? ' (last: busy)' : ''}`
  return e.lead.summary
}
