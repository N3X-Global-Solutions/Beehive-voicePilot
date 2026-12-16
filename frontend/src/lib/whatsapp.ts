import type { WhatsAppMessage, WhatsAppMessageStatus, WhatsAppTrigger } from './api'
import type { Tone } from './colors'

// Mirrors TRIGGERS in backend/app/integrations/whatsapp.py (the server also sends them with the overview).
export const TRIGGER_LABEL: Record<WhatsAppTrigger | 'test', string> = {
  not_answered: 'Not answered',
  interested: 'Interested',
  callback: 'Call back',
  not_interested: 'Not interested',
  no_decision: 'No decision',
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
