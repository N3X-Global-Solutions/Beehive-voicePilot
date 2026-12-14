/**
 * The one status table. Source: AOB-V2-GL-StatusReference (184).
 * "One status per thing, one label, one tone. Screens never invent words."
 *
 * Keys are snake_case values a backend would store. Labels are the exact
 * frame copy. `{crm}` in a label is filled from StatusBadge's `vars`.
 * `reason` is the second line a screen shows under/after the badge
 * ("Paused · Low on minutes"); the badge itself only shows the status.
 */

export type StatusTone = 'ok' | 'info' | 'warn' | 'fail' | 'off' | 'done'
export type GroupTone = 'hot' | 'warm' | 'cold'
export type Tone = StatusTone | GroupTone

export interface StatusDef {
  readonly label: string
  readonly tone: Tone
  /** Second line shown next to the badge, when the status has a fixed one. */
  readonly reason?: string
  /** True when the reference marks it final (no way back). */
  readonly final?: boolean
}

export const STATUSES = {
  agent: {
    draft: { label: 'Draft', tone: 'off' },
    live: { label: 'Live', tone: 'ok' },
    paused: { label: 'Paused', tone: 'warn' },
  },
  /** PD10: a number switches on by itself once KYC is Approved and its month is Paid. */
  number: {
    held: { label: 'Held for you', tone: 'info' },
    getting_ready: { label: 'Getting ready', tone: 'info', reason: 'Switching on by itself, usually within a day' },
    active: { label: 'Active', tone: 'ok' },
    payment_due: { label: 'Payment due', tone: 'warn' },
    suspended: { label: 'Suspended', tone: 'fail' },
    released: { label: 'Released', tone: 'off', final: true },
  },
  /** PD10 (9 Dec): VoicePilot checks KYC, not AOB. TODO(design): 184 still says "In review · Fields locked. AOB decides." (slip). */
  kyc: {
    not_started: { label: 'Not started', tone: 'off' },
    in_review: { label: 'In review', tone: 'info' },
    /** "Permanent unless VoicePilot reopens it". */
    approved: { label: 'Approved', tone: 'ok' },
    /** "Shows VoicePilot’s reason. Resubmit → In review". */
    needs_changes: { label: 'Needs changes', tone: 'fail' },
  },
  call: {
    ringing: { label: 'Ringing', tone: 'info' },
    /** Pass the timer as StatusBadge `suffix`: "Live now · 1m 12s". */
    live: { label: 'Live now', tone: 'info' },
    wrapping_up: { label: 'Wrapping up', tone: 'off', reason: 'Summary being written' },
    /** Abnormal endings add a suffix: "Answered · Dropped". */
    answered: { label: 'Answered', tone: 'ok', final: true },
    no_answer: { label: 'No answer', tone: 'warn', final: true },
    busy: { label: 'Busy', tone: 'warn', final: true },
    not_reachable: { label: 'Not reachable', tone: 'warn', final: true },
    voicemail: { label: 'Voicemail', tone: 'warn', final: true },
    /** "Missed · Agent paused" — reason via suffix. */
    missed: { label: 'Missed', tone: 'fail', final: true },
    failed: { label: 'Failed', tone: 'fail', final: true },
  },
  needs_you: {
    // Frame draws it as a red tag (.ny: fail colours).
    open: { label: 'Needs you', tone: 'fail' },
    done: { label: 'Done', tone: 'ok' },
  },
  lead_stage: {
    hot: { label: 'Hot', tone: 'hot', reason: 'Ready to buy' },
    warm: { label: 'Warm', tone: 'warm', reason: 'Interested, later' },
    cold: { label: 'Cold', tone: 'cold', reason: 'Not interested' },
    not_reached: { label: 'Not reached', tone: 'off' },
    new: { label: 'New', tone: 'off' },
    do_not_call: { label: 'Do not call', tone: 'off' },
  },
  campaign: {
    draft: { label: 'Draft', tone: 'off' },
    running: { label: 'Running', tone: 'ok' },
    /** A person's pause stays until a person resumes. */
    paused_by_person: { label: 'Paused', tone: 'warn' },
    /** System pauses resume by themselves when the cause clears ("Minute budget used" needs a person). */
    paused_low_minutes: { label: 'Paused', tone: 'warn', reason: 'Low on minutes' },
    paused_budget_used: { label: 'Paused', tone: 'warn', reason: 'Minute budget used' },
    paused_agent_paused: { label: 'Paused', tone: 'warn', reason: 'Agent paused' },
    paused_number_not_active: { label: 'Paused', tone: 'warn', reason: 'Number not active' },
    paused_crm_problem: { label: 'Paused', tone: 'warn', reason: 'CRM problem' },
    completed: { label: 'Completed', tone: 'done', final: true },
    stopped: { label: 'Stopped', tone: 'off', final: true },
  },
  campaign_member: {
    still_to_call: { label: 'Still to call', tone: 'off', reason: 'Never dialled yet' },
    // 184 draws these three with st-fail/st-dial/st-info; we use the lead-group
    // tones so Hot/Warm/Cold look the same everywhere. TODO(design): confirm (184).
    hot: { label: 'Hot', tone: 'hot' },
    warm: { label: 'Warm', tone: 'warm' },
    cold: { label: 'Cold', tone: 'cold' },
    not_reached: { label: 'Not reached so far', tone: 'off' },
    skipped: { label: 'Skipped while calling', tone: 'off' },
    not_called: { label: 'Not called', tone: 'off', final: true },
  },
  crm_connection: {
    /** 184 shows no badge here ("—"); Connections shows "Pick your CRM". */
    not_connected: { label: 'Not connected', tone: 'off' },
    connected: { label: 'Connected', tone: 'ok' },
    unreachable: { label: 'Can’t reach {crm}', tone: 'warn', reason: 'Retries every 5 min. Calls go on; results wait.' },
    needs_sign_in: { label: 'Sign in again', tone: 'fail', reason: 'CRM campaigns pause at once.' },
  },
  // TODO(design): 184 lists the per-call CRM save labels as text with no tone; tones are ours.
  crm_save: {
    saved: { label: 'Saved to {crm}', tone: 'ok' },
    waiting: { label: 'Waiting to save', tone: 'info' },
    not_saved: { label: 'Not saved to CRM', tone: 'fail' },
  },
  topup_request: {
    waiting_for_payment: { label: 'Waiting for payment', tone: 'warn' },
    checking_payment: { label: 'Checking payment', tone: 'info' },
    paid: { label: 'Paid', tone: 'ok', final: true, reason: 'Minutes added, invoice ready' },
    cancelled: { label: 'Cancelled', tone: 'off', final: true },
    expired: { label: 'Expired', tone: 'off', final: true, reason: 'No payment within 7 days' },
  },
  invite: {
    invited: { label: 'Invited', tone: 'info' },
    expired: { label: 'Expired', tone: 'off' },
  },
  booking: {
    booked: { label: 'Booked', tone: 'info' },
    visited: { label: 'Visited', tone: 'ok' },
    didnt_come: { label: 'Didn’t come', tone: 'warn' },
    cancelled: { label: 'Cancelled', tone: 'off' },
  },
  knowledge_item: {
    reading: { label: 'Reading', tone: 'info' },
    ready: { label: 'Ready', tone: 'ok' },
    couldnt_read: { label: 'Couldn’t read', tone: 'fail' },
  },
  lead_import: {
    reading_file: { label: 'Reading the file', tone: 'info', reason: 'Checking columns and numbers' },
    importing: { label: 'Importing', tone: 'info' },
    done: { label: 'Done', tone: 'ok' },
    stopped_part_way: { label: 'Stopped part-way', tone: 'warn', reason: 'Retry never adds anyone twice' },
  },
  app_connection: {
    working: { label: 'Working', tone: 'ok' },
    needs_sign_in: { label: 'Needs sign-in', tone: 'warn', reason: 'The app stopped letting us in. Reconnect.' },
  },
  /** Derived chips drawn as badges in 184 (not stored statuses). */
  minutes: {
    ok: { label: 'OK', tone: 'ok' },
    low: { label: 'Low', tone: 'warn' },
    out: { label: 'Out', tone: 'fail' },
  },
} as const satisfies Record<string, Record<string, StatusDef>>

export type StatusKind = keyof typeof STATUSES
export type StatusOf<K extends StatusKind> = keyof (typeof STATUSES)[K] & string

/** Hidden prefix read by screen readers before the label ("every badge has hidden text"). */
export const KIND_SR_LABEL: Record<StatusKind, string> = {
  agent: 'Agent status',
  number: 'Number status',
  kyc: 'KYC status',
  call: 'Call result',
  needs_you: 'Needs you',
  lead_stage: 'Lead stage',
  campaign: 'Campaign status',
  campaign_member: 'Status in this campaign',
  crm_connection: 'CRM connection',
  crm_save: 'CRM',
  topup_request: 'Request status',
  invite: 'Invite status',
  booking: 'Booking status',
  knowledge_item: 'Knowledge status',
  lead_import: 'Import status',
  app_connection: 'App connection',
  minutes: 'Call minutes',
}

/**
 * Derived chips (dashed, 184): conditions shown next to an agent, never statuses.
 */
export const DERIVED_CHIPS = {
  waiting_for_number: { label: 'Waiting for number', tone: 'warn' },
  number_not_active: { label: 'Number not active', tone: 'fail' },
  no_number: { label: 'No number', tone: 'warn' },
  not_answering_no_minutes: { label: 'Not answering · no minutes', tone: 'fail' },
} as const satisfies Record<string, { label: string; tone: StatusTone }>

export type DerivedChipKey = keyof typeof DERIVED_CHIPS

export function getStatus<K extends StatusKind>(kind: K, status: StatusOf<K>): StatusDef {
  const table = STATUSES[kind] as Record<string, StatusDef>
  const def = table[status]
  if (!def) throw new Error(`Unknown status "${String(status)}" for kind "${kind}"`)
  return def
}

export function fillLabel(label: string, vars?: Readonly<Record<string, string>>): string {
  return label.replace(/\{(\w+)\}/g, (m, key: string) => vars?.[key] ?? m)
}

/** Fixed second line for a status, if the reference gives one. */
export function statusReason<K extends StatusKind>(kind: K, status: StatusOf<K>): string | undefined {
  return getStatus(kind, status).reason
}
