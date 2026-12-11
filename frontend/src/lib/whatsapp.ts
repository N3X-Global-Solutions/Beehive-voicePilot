import type { WhatsAppMessageStatus, WhatsAppTrigger } from './api'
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

export const TEMPLATE_STATUS_TONE: Record<string, Tone> = { APPROVED: 'green', PENDING: 'amber', IN_APPEAL: 'amber', REJECTED: 'red', PAUSED: 'amber', DISABLED: 'red' }

export function templateLabel(name: string, language: string) {
  return `${name} · ${language}`
}
