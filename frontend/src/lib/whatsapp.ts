import type { CallbackAction, CallbackRequest, CallbackSettings, CallbackStatus, WhatsAppChoices, WhatsAppMessage, WhatsAppMessageStatus, WhatsAppTemplate, WhatsAppTrigger } from './api'
import type { Tone } from './colors'

// Mirrors TRIGGERS in backend/app/integrations/whatsapp.py (the server also sends them with the overview).
export const TRIGGER_LABEL: Record<WhatsAppTrigger | 'reply' | 'test', string> = {
  not_answered: 'Not answered',
  interested: 'Interested',
  callback: 'Call back',
  not_interested: 'Not interested',
  no_decision: 'No decision',
  reply: 'Button tapped',
  test: 'Test',
}

export const MESSAGE_STATUS: Record<WhatsAppMessageStatus, { label: string; tone: Tone }> = {
  pending: { label: 'Queued', tone: 'blue' },
  sent: { label: 'Sent', tone: 'green' },
  failed: { label: 'Failed', tone: 'red' },
}

// Meta's codes for a marketing message WhatsApp chose not to deliver (see docs/whatsapp-marketing-message-limits.md).
const HELD_BACK = new Set([131049, 130472])

/** A message's status as the log shows it: with delivery reports, "Sent" becomes Delivered or Read once Meta confirms it. */
export function messageStatus(m: Pick<WhatsAppMessage, 'status' | 'delivered_at' | 'read_at' | 'error_code'>): { label: string; tone: Tone } {
  if (m.status === 'sent' && m.read_at) return { label: 'Read', tone: 'green' }
  if (m.status === 'sent' && m.delivered_at) return { label: 'Delivered', tone: 'green' }
  if (m.status === 'failed' && m.error_code != null && HELD_BACK.has(m.error_code)) return { label: 'Held back', tone: 'amber' }
  return MESSAGE_STATUS[m.status]
}

export const TEMPLATE_STATUS_TONE: Record<string, Tone> = { APPROVED: 'green', PENDING: 'amber', IN_APPEAL: 'amber', REJECTED: 'red', PAUSED: 'amber', DISABLED: 'red' }

export function templateLabel(name: string, language: string) {
  return `${name} · ${language}`
}

// ---------------------------------------------------------------- call-me-back taps (backend: app/outreach/callbacks.py)

export const CALLBACK_ACTION: Record<CallbackAction, string> = {
  call: 'Call them back',
  not_interested: 'Mark not interested',
  stop: 'Stop: never call again',
  none: 'Do nothing',
}

export const CALLBACK_STATUS: Record<CallbackStatus, { label: string; tone: Tone }> = {
  queued: { label: 'Waiting', tone: 'blue' },
  calling: { label: 'Calling', tone: 'blue' },
  retry: { label: 'Retry pending', tone: 'amber' },
  done: { label: 'Answered', tone: 'green' },
  unreachable: { label: 'Unreachable', tone: 'red' },
  skipped: { label: 'Not called', tone: 'gray' },
  cancelled: { label: 'Cancelled', tone: 'gray' },
}

// Mirrors DEFAULTS in backend/app/outreach/callbacks.py.
export const CALLBACK_DEFAULTS: CallbackSettings = {
  enabled: false,
  buttons: {},
  after_hours: 'wait',
  valid_days: 7,
  max_attempts: 2,
  retry_gap_minutes: 15,
  greeting: '',
  reply_now: 'Thank you! Our team will call you shortly.',
  reply_later: 'Thank you! Our team will call you {{call_time}}.',
  reply_late: '',
}

/** A sensible first choice for a button, from its text. */
export function guessAction(text: string): CallbackAction {
  const t = text.trim().toLowerCase()
  if (/\b(stop|unsubscribe|opt.?out|don.?t (call|contact|message))\b/.test(t)) return 'stop'
  if (/\b(not interested|no thanks|not now|no)\b/.test(t)) return 'not_interested'
  if (/(interest|call|yes|contact|talk|demo|book|know more|details)/.test(t)) return 'call'
  return 'none'
}

/** First guesses for buttons that have no choice yet (a template was just picked, or taps were just turned on). */
export function withGuesses(value: CallbackSettings, buttons: string[]): CallbackSettings {
  const missing = buttons.filter((b) => !(b in value.buttons))
  if (missing.length === 0) return value
  return { ...value, buttons: { ...value.buttons, ...Object.fromEntries(missing.map((b) => [b, guessAction(b)])) } }
}

/** The quick-reply buttons of the templates a campaign sends, each once, in order. */
export function quickReplies(templates: WhatsAppTemplate[], choices: WhatsAppChoices): string[] {
  const out: string[] = []
  for (const choice of Object.values(choices)) {
    if (!choice) continue
    const t = templates.find((x) => x.name === choice.name && x.language === choice.language)
    for (const b of t?.buttons ?? []) if (b.type === 'QUICK_REPLY' && b.text && !out.includes(b.text)) out.push(b.text)
  }
  return out
}

/** What to show next to a callback: when it's tried next, why it wasn't called, or the call summary. */
export function callbackDetail(r: CallbackRequest): string {
  if ((r.status === 'queued' || r.status === 'retry') && r.next_attempt_at) {
    const at = new Date(r.next_attempt_at)
    const when = at.getTime() > Date.now() ? `Calls ${at.toLocaleString(undefined, { weekday: 'short', hour: 'numeric', minute: '2-digit' })}` : 'Calling soon'
    const why = r.status === 'retry' ? (r.last_call_status === 'busy' ? 'was busy' : r.detail || 'no answer') : r.detail
    return why ? `${when} · ${why}` : when
  }
  if (r.status === 'unreachable') return r.detail || `No answer after ${r.attempts} ${r.attempts === 1 ? 'try' : 'tries'}`
  return r.detail || r.lead.summary
}
