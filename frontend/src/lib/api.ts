// Types mirror the backend (app/agents/models.py, app/core/db.py). Same-origin calls: the Vite proxy in dev,
// the backend itself in production. The session cookie is HttpOnly, so it never touches JS.

export type ProviderId = 'sarvam' | 'navana' | 'gnani' | 'plivo' // Plivo: voice only
export type PartKind = 'stt' | 'llm' | 'tts'

export type AgentConfig = {
  stt_provider: ProviderId
  llm_provider: 'sarvam' | 'gnani'
  tts_provider: ProviderId
  greeting: string
  instructions: string
  language: string
  auto_detect_language: boolean
  // While following: also switch when the caller speaks another language (off: only when asked).
  follow_caller?: boolean
  // While following the caller: the voice for each other language. Unset = the closest match (matchingVoice).
  language_voices?: Record<string, string>
  voice: string
  pace: number
  speaking_style: 'professional' | 'friendly' // professional: calm, no over-apologising, no exclamation marks
  number_language: 'english' | 'reply' // english: numbers spoken in English in every language, phone numbers digit by digit
  language_style?: 'everyday' | 'pure' // everyday: spoken language with everyday English words mixed in (the default)
  address_caller?: 'sir_madam' | 'name' // sir_madam: sir or madam in the call's language (the default); name: by name
  temperature: number
  max_call_seconds: number
  idle_timeout_secs: number
  end_call_enabled: boolean
  goodbye_message: string
  nudge_message: string
  repeat_message: string
  turn_detection: 'sarvam' | 'fast' // stored value; shown as "Robust" / "Fast"
  end_of_speech_ms: number | null
  important_words: string[]
  capture_fields: CaptureField[] // details the after-call analysis captures
}

export type CaptureField = { name: string; description: string }

export type Agent = {
  id: string
  client_id: string
  name: string
  config: AgentConfig
  version: number
  created_at: string
  updated_at: string
  tool_names?: string[] // custom tools this agent may use (Integrations → Custom tools)
}

// ---------------------------------------------------------------- custom tools and webhooks (Integrations)

export type HttpMethod = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
export type ToolParamType = 'string' | 'number' | 'integer' | 'boolean'
export type ToolParam = { name: string; type: ToolParamType; description: string; required: boolean; enum: string[] }
/** A header sent with a request. A secret one's value never comes back from the server: has_value says it's saved. */
export type HeaderRow = { name: string; value: string; secret: boolean; has_value?: boolean }

export type CustomToolInput = {
  name: string
  description: string
  method: HttpMethod
  url: string
  headers: HeaderRow[]
  parameters: ToolParam[]
  timeout_secs: number
  wait_message: string
  enabled: boolean
  all_agents: boolean
  agent_ids: string[]
}

export type CustomTool = CustomToolInput & {
  id: string
  client_id: string
  last_used_at: string | null
  last_status: '' | 'ok' | 'error'
  last_error: string
  created_at: string
  updated_at: string
}

export type ToolTestResult = {
  ok: boolean
  error: string
  status_code: number | null
  duration_ms: number
  request: { method: string; url: string; params: Record<string, unknown> | null; body: Record<string, unknown> | null }
  content_type: string
  response_text: string
  result: Record<string, unknown> // what the agent gets back
}

export type WebhookRecent = { at: string; ok: boolean; created: number; updated: number; skipped: number; error: string }
export type MappableField = 'phone' | 'first_name' | 'last_name' | 'name' | 'email'

export type IncomingWebhookInput = { name: string; mapping: Partial<Record<MappableField, string>>; update_existing: boolean; enabled: boolean }
export type IncomingWebhook = IncomingWebhookInput & {
  id: string
  client_id: string
  url: string
  received: number
  leads_added: number
  last_received_at: string | null
  last_error: string
  recent: WebhookRecent[]
  last_payload: string
  created_at: string
  updated_at: string
}

export type OutgoingWebhookInput = {
  name: string
  url: string
  events: string[]
  all_agents: boolean
  agent_ids: string[]
  headers: HeaderRow[]
  include_transcript: boolean
  enabled: boolean
}
export type OutgoingWebhook = OutgoingWebhookInput & {
  id: string
  client_id: string
  last_delivery_at: string | null
  last_status: '' | 'ok' | 'error'
  last_error: string
  created_at: string
  updated_at: string
}

export type WebhookEvent = { id: string; label: string; description: string }
export type WebhookList = { incoming: IncomingWebhook[]; outgoing: OutgoingWebhook[]; events: WebhookEvent[]; default_events: string[]; public_base: string }

export type WebhookDelivery = {
  id: string
  client_id: string
  webhook_id: string
  event: string
  payload: Record<string, unknown>
  status: 'pending' | 'done' | 'failed'
  attempts: number
  next_at: string
  response_code: number | null
  response_body: string
  error: string
  duration_ms: number | null
  created_at: string
  delivered_at: string | null
}

export type Client = {
  id: string
  name: string
  industry: string
  contact_name: string
  contact_phone: string
  contact_email: string
  notes: string
  created_at: string
  agents: Agent[]
  phone_lines: PhoneLine[]
  logins?: ClientLogin[] // administrator only
}

export type ClientFields = Omit<Client, 'id' | 'created_at' | 'agents' | 'phone_lines' | 'logins'>

/** A sign-in to the client portal. temp_password: the one the admin generated or set, "" once the client changed it. */
export type ClientLogin = {
  id: string
  client_id: string
  email: string
  name: string
  active: boolean
  temp_password: string
  last_login_at: string | null
  created_at: string
}

export type LoginInput = { email: string; name: string; password: string }

export type Role = 'admin' | 'client'

/** The signed-in account. Client logins only see and manage their own client. */
export type Me = { email: string; role: Role; name: string; client: { id: string; name: string } | null }

export type PhoneProvider = 'exotel' | 'plivo'
export type LineStatus = 'unchecked' | 'ok' | 'warning' | 'error'

/** A client's own number on their own Exotel or Plivo account. Secrets come back masked (••••1234). */
export type PhoneLine = {
  id: string
  client_id: string
  provider: PhoneProvider
  label: string
  number: string
  inbound_agent_id: string
  settings: Record<string, string> // exotel: account_sid, subdomain, flow_app_id · plivo: auth_id, app_id
  secrets: Record<string, string>
  price_per_min: number | null
  pulse_secs: number | null
  status: LineStatus
  status_detail: string
  checked_at: string | null
  created_at: string
  urls: { voicebot?: string; answer?: string } // empty until PUBLIC_BASE_URL is https
}

/** Blank secrets keep the saved ones. */
export type PhoneLineInput = Pick<PhoneLine, 'provider' | 'label' | 'number' | 'inbound_agent_id' | 'settings' | 'secrets' | 'price_per_min' | 'pulse_secs'>

/** Where an outbound call is placed from: the workspace number in .env, or one of the client's numbers. */
export type CallRoute = { provider: 'twilio' | 'exotel' } | { line_id: string }

/** language "*" = the voice speaks every language its provider supports. */
export type Voice = {
  id: string
  name: string
  style: string
  language: string
  group: string
  provider: ProviderId
  gender?: 'female' | 'male' | null // Sarvam voices; others carry it in style
}

/** A rate the cost meter uses. source: published by the provider, quoted by you, or an estimate to confirm. */
export type Price = { rate: number; unit: 'min' | '1k_chars' | '1m_tokens'; source: 'published' | 'quoted' | 'estimate'; env: string; note: string }

export type ProviderPart = {
  model: string
  languages: string[]
  features: string[] // robust_turns | auto_language | keywords
  note: string
  billing: string // stt: "speech" (speech sent) | "connected" (whole call)
  prices: Record<string, Price> // stt: audio · tts: chars · llm: input, cached, output
}

export type Provider = {
  id: ProviderId
  name: string
  configured: boolean
  key_env: string
  stt: ProviderPart | null
  tts: ProviderPart | null
  llm: ProviderPart | null
}

export type Catalog = {
  languages: Record<string, string>
  voices: Voice[]
  providers: Provider[]
  defaults: AgentConfig
}

export type Health = {
  provider_key_set: boolean // at least one voice AI provider has a key
  providers: Record<ProviderId, boolean>
  public_base_url: string
  twilio_configured: boolean
  exotel_configured: boolean
  inbound_agent_id: string
  credits: Record<string, { remaining: number; status: CreditState }> // only providers with credit entries
  max_call_seconds_cap: number
  max_cost_per_call_inr: number
  rates: Rates
}

/** Phone-line rates (INR, ex-GST). Voice AI rates are per provider, in the catalog. */
export type Rates = {
  exotel_per_min: number
  exotel_pulse_secs: number
  twilio_per_min: number
  twilio_pulse_secs: number
  plivo_per_min: number
  plivo_pulse_secs: number
}

/** Per-part cost of a call in INR. Empty for calls made before the breakdown existed. */
export type CostBreakdown = Partial<{
  stt: number
  tts: number
  llm: number
  telephony: number
  telephony_billed_secs: number
  rates: { stt_per_min: number; stt_billing: string; tts_per_1k_chars: number; llm_input_per_1m: number; llm_output_per_1m: number }
}>

export type LatencyTurn = {
  turn: number
  total_ms: number
  transcript_ms: number | null
  llm_first_text_ms: number | null
  tts_first_audio_ms: number | null
  ttfb_ms: Partial<Record<'stt' | 'llm' | 'tts', number>>
  pause_ms: number | null
}

export type CallSession = {
  id: string
  agent_id: string
  agent_version: number
  channel: string
  direction: string
  phone_number: string
  status: string
  started_at: string
  ended_at: string | null
  provider_call_id: string
  duration_secs: number
  turns: number
  latency_avg_ms: number | null
  latency_p50_ms: number | null
  latency_p95_ms: number | null
  latency_max_ms: number | null
  stt_seconds: number
  tts_chars: number
  llm_prompt_tokens: number
  llm_cached_tokens: number
  llm_completion_tokens: number
  cost_inr: number | null // null for client logins (provider cost is administrator-only)
  cost_breakdown: CostBreakdown | null
  providers: Partial<Record<PartKind, ProviderId>> | null // empty for calls before provider choice (all Sarvam); null for clients
  transcript: TranscriptLine[]
  latency_turns: LatencyTurn[]
  error: string
  lead_id: string
  campaign_id: string
  analysis: CallAnalysis | null
}

/**
 * One line of a call's transcript. Calls that followed the caller's language also say, for a caller
 * line, what speech recognition labelled it, the language the turn was in, the reply language decided
 * and why; for an agent line, the language and voice it was spoken with.
 */
export type TranscriptLine = {
  role: 'user' | 'agent' | 'event'
  text: string
  language?: string
  heard?: string
  stt_language?: string
  reason?: string
  voice?: string | null
}

/** A row of the call logs (GET /api/calls): the table's columns. api.call(id) has everything else. */
export type CallRow = Pick<
  CallSession,
  | 'id'
  | 'agent_id'
  | 'channel'
  | 'direction'
  | 'phone_number'
  | 'status'
  | 'started_at'
  | 'ended_at'
  | 'duration_secs'
  | 'turns'
  | 'latency_avg_ms'
  | 'latency_p95_ms'
  | 'cost_inr'
  | 'lead_id'
  | 'campaign_id'
> & { analysis: Pick<CallAnalysis, 'outcome'> | null }

/** A page of a list, newest first. Pass next_cursor back for the next page; null on the last one.
 *  total (rows matching the filters) comes with the first page only. */
export type Page<T> = { items: T[]; next_cursor: string | null; total?: number }

/** Paging for any list: cursor for the next page, or ids for just those rows (a live refresh). */
export type ListQuery = { cursor?: string; ids?: string[]; limit?: number }
export type CallQuery = ListQuery & { agent_id?: string; q?: string; channel?: string; status?: string }
export type LeadQuery = ListQuery & { status?: string; source?: string; q?: string }

/** Query string for a list: empty values left out, ids joined. */
function listParams({ ids, ...query }: ListQuery & Record<string, string | number | string[] | undefined>) {
  const params = new URLSearchParams()
  for (const [k, v] of Object.entries(query)) if (v !== undefined && v !== '') params.set(k, String(v))
  if (ids) params.set('ids', ids.join(','))
  return params
}

export type LeadOutcome = 'interested' | 'not_interested' | 'callback' | 'do_not_call' | 'wrong_number' | 'no_decision'
/** A call's outcome: a lead's, or voicemail (a machine answered, so the call counts as not answered). */
export type CallOutcome = LeadOutcome | 'voicemail'

/** After-call analysis: filled in a few seconds after an answered call ends. */
export type CallAnalysis = Partial<{ summary: string; outcome: CallOutcome; callback_time: string; fields: Record<string, string>; at: string; error: string }>

export type LeadStatus = 'new' | 'existing' | 'queued' | 'calling' | 'answered' | 'no_answer' | 'unreachable'
export type LeadSource = 'manual' | 'csv' | 'inbound' | 'crm' | 'sheets' | 'webhook'

export type Lead = {
  id: string
  client_id: string
  phone: string
  first_name: string
  last_name: string
  email: string
  source: LeadSource
  external_id: string
  fields: Record<string, string>
  status: LeadStatus
  outcome: LeadOutcome | ''
  summary: string
  callback_time: string
  do_not_call: boolean
  notes: string
  attempts: number
  last_call_id: string
  last_called_at: string | null
  created_at: string
  updated_at: string
}

export type LeadInput = Pick<Lead, 'phone' | 'first_name' | 'last_name' | 'email' | 'notes' | 'fields'>

/** Leads per status, plus how many are marked do-not-call, with the search and source applied. */
export type LeadCounts = Record<LeadStatus | 'do_not_call', number>

export type ImportResult = { added: number; updated: number; skipped: number; errors: { row: number; reason: string }[] }

export type CampaignStatus = 'scheduled' | 'running' | 'paused' | 'completed' | 'cancelled'
export type EntryStatus = 'queued' | 'calling' | 'retry' | 'done' | 'unreachable' | 'skipped' | 'cancelled'

export type Campaign = {
  id: string
  client_id: string
  name: string
  agent_id: string
  line_id: string
  agent_name: string
  line_number: string
  status: CampaignStatus
  start_at: string | null
  window_start: number // minutes after midnight, India time
  window_end: number
  days: number[] // 0 = Monday
  always_on: boolean // keeps adding new leads as they arrive
  max_concurrent: number
  max_attempts: number
  retry_gap_minutes: number
  filters: { sources?: string[]; created_after?: string | null }
  total: number
  last_error: string
  created_at: string
  started_at: string | null
  finished_at: string | null
  next_window_at: string | null // running but outside calling hours: when calls resume
  stats: { by_status: Partial<Record<EntryStatus, number>>; outcomes: Partial<Record<CallOutcome, number>> }
  whatsapp: WhatsAppChoices // which template goes out after which call ending
  whatsapp_stats: WhatsAppCounts
  callback: CallbackSettings // what tapping a quick-reply button on those messages does
  callback_stats: { by_status: Partial<Record<CallbackStatus, number>>; interested: number }
}

export type CampaignEntry = {
  id: string
  lead_id: string
  status: EntryStatus
  attempts: number
  next_attempt_at: string | null
  last_call_id: string
  last_call_status: string
  last_call_error: string
  outcome: CallOutcome | ''
  updated_at: string
  lead: { id: string; name: string; phone: string; summary: string }
  whatsapp: { status: WhatsAppMessageStatus; trigger: WhatsAppTrigger; template: string; error: string } | null // its latest WhatsApp message
  tapped: string // the quick-reply button the lead last tapped on it ("" if none)
}

// ---------------------------------------------------------------- WhatsApp call-me-back taps (backend: app/outreach/callbacks.py)

/** What a quick-reply button does when a lead taps it. */
export type CallbackAction = 'call' | 'not_interested' | 'stop' | 'none'

/** A campaign's settings for taps on the quick-reply buttons of its WhatsApp messages. */
export type CallbackSettings = {
  enabled: boolean
  buttons: Record<string, CallbackAction> // button text -> action
  after_hours: 'wait' | 'now' // tapped outside calling hours: wait for them, or call right away
  valid_days: number // a later tap isn't called back
  max_attempts: number // calls per tap, including the first
  retry_gap_minutes: number
  greeting: string // what the agent says first on a callback ("" = its usual greeting)
  reply_now: string // reply when the call goes out now
  reply_later: string // reply when it waits for calling hours; {{call_time}} says when
  reply_late: string // reply to a tap after valid_days ("" = none)
}

export type CallbackStatus = 'queued' | 'calling' | 'retry' | 'done' | 'unreachable' | 'skipped' | 'cancelled'

/** A lead who tapped a call-me-back button, and how calling them back went. */
export type CallbackRequest = {
  id: string
  campaign_id: string
  lead_id: string
  button: string
  tapped_at: string
  status: CallbackStatus
  detail: string // why it was skipped or cancelled, or the last dial error
  any_time: boolean
  attempts: number
  max_attempts: number
  next_attempt_at: string | null
  last_call_id: string
  last_call_status: string
  outcome: CallOutcome | ''
  reply_status: '' | 'pending' | 'sent' | 'delivered' | 'read' | 'failed' // of the "we'll call you" reply
  lead: { id: string; name: string; phone: string; summary: string }
}

export type CampaignInput = {
  name: string
  agent_id: string
  line_id: string
  sources: LeadSource[]
  created_after: string | null
  start_at: string | null
  window_start: string
  window_end: string
  days: number[]
  always_on: boolean
  max_concurrent: number
  max_attempts: number
  retry_gap_minutes: number
  whatsapp: WhatsAppChoices
  callback: CallbackSettings
}

export type CampaignPreview = {
  matching: number
  eligible: number
  excluded: { already_called: number; existing: number; in_campaign: number; do_not_call: number }
  sample: { id: string; name: string; phone: string }[]
}

// ---------------------------------------------------------------- WhatsApp follow-ups (backend: app/integrations/whatsapp.py)

/** When a campaign sends a template: the call wasn't answered, or the after-call outcome. */
export type WhatsAppTrigger = 'not_answered' | 'interested' | 'callback' | 'not_interested' | 'no_decision'
/** not_answered only: once the campaign has used every try (final), or after the first missed call. */
export type WhatsAppWhen = 'final' | 'first'
export type WhatsAppChoice = { name: string; language: string; when?: WhatsAppWhen }
export type WhatsAppChoices = Partial<Record<WhatsAppTrigger, WhatsAppChoice>>

export type WhatsAppAccount = {
  id: string
  client_id: string
  business_account_id: string
  phone_number_id: string
  enabled: boolean
  display_phone: string
  verified_name: string
  quality_rating: string
  status: 'ok' | 'error'
  status_detail: string
  checked_at: string | null
  templates_synced_at: string | null
  token_set: boolean
  token_hint: string // the token's last characters, e.g. "…a1b2"
  delivery_reports: boolean // the Meta app's App secret is saved, so its webhook (delivered / read / failed) is trusted
  created_at: string
  updated_at: string
}

/** Something to fill when sending a template: a variable, a media header's link, a link button's ending or a coupon code. */
export type WhatsAppSlot = {
  id: string // e.g. "body:1", "header:media", "button:0"
  part: 'header' | 'body' | 'media' | 'url' | 'coupon'
  var: string
  label: string
  example: string // Meta's example value, if any
  value: string // what fills it: text with {{variables}}
}

export type WhatsAppTemplate = {
  key: string // "<name>:<language>"
  name: string
  language: string
  status: string // APPROVED | PENDING | REJECTED | PAUSED | DISABLED…
  category: string // MARKETING | UTILITY | AUTHENTICATION
  header: { format?: string; text?: string }
  body: string
  footer: string
  buttons: { type: string; text: string }[]
  slots: WhatsAppSlot[]
  problem: string // why it can never be sent from here
  ready: boolean
  not_ready: string // what to do before it can be sent
}

export type WhatsAppMessageStatus = 'pending' | 'sent' | 'failed'
/** Messages by status, plus how many of the sent ones Meta's webhook confirmed delivered and read. */
export type WhatsAppCounts = Record<WhatsAppMessageStatus, number> & { delivered?: number; read?: number }
/** What the client pastes into its Meta app (WhatsApp → Configuration) for delivery reports. */
export type WhatsAppWebhook = { url: string; path: string; verify_token: string }

export type WhatsAppOverview = {
  account: WhatsAppAccount | null
  templates: WhatsAppTemplate[]
  triggers: { id: WhatsAppTrigger; label: string; hint: string }[]
  variables: string[]
  counts: WhatsAppCounts
  webhook: WhatsAppWebhook
}

export type WhatsAppAccountInput = { business_account_id: string; phone_number_id: string; access_token: string; app_secret: string; enabled: boolean }

export type WhatsAppMessage = {
  id: string
  client_id: string
  campaign_id: string
  campaign_name: string
  lead_id: string
  lead_name: string
  call_id: string
  trigger: WhatsAppTrigger | 'reply' | 'test' // reply: the text sent back when a lead tapped a button
  kind: 'template' | 'text'
  to_phone: string
  template: string
  language: string
  preview: string
  status: WhatsAppMessageStatus
  attempts: number
  next_at: string
  wa_message_id: string
  error: string
  error_code: number | null // e.g. 131049: WhatsApp held it back (per-user marketing limit)
  created_at: string
  sent_at: string | null
  delivered_at: string | null // from Meta's webhook (delivery reports)
  read_at: string | null
  failed_at: string | null
  reply: string // the quick-reply button the lead last tapped on this message
  replied_at: string | null
}

export type KnowledgeDoc = {
  id: string
  client_id: string
  title: string
  kind: 'text' | 'file' | 'url'
  source: string
  content: string // a preview in lists; the full text from knowledgeDoc()
  chars: number
  all_agents: boolean
  agent_ids: string[]
  created_at: string
  updated_at: string
}

export type KnowledgeList = {
  items: KnowledgeDoc[]
  agents: { agent_id: string; chars: number; mode: 'none' | 'prompt' | 'search' }[]
  limits: { prompt_chars: number; doc_chars: number; client_chars: number }
}

export type IntegrationProvider = 'zoho_crm' | 'hubspot' | 'salesforce' | 'bitrix24' | 'google_sheets' | 'google_calendar' | 'calendly' | 'slack'

/** A client's connection to Zoho CRM, HubSpot, Salesforce, Bitrix24, Google Sheets, Google Calendar, Calendly or Slack. Tokens never reach the browser. */
export type Integration = {
  id: string
  client_id: string
  provider: IntegrationProvider
  name: string
  status: 'connected' | 'error'
  account: string
  settings: Record<string, unknown>
  sync_cursor: string
  last_sync_at: string | null
  last_sync_result: Partial<{ fetched: number; added: number; new: number; updated: number; no_phone: number; skipped: string }>
  last_error: string
  created_at: string
  updated_at: string
  event_url?: string // Bitrix24: where its outbound webhook sends lead/deal changes
}

/** available: sign-in is set up on this server. token: can also connect by pasting an access token (HubSpot). webhook: connects with the client's own inbound webhook URL (Bitrix24). */
export type IntegrationCard = { provider: IntegrationProvider; name: string; available: boolean; token?: boolean; webhook?: boolean; integration: Integration | null }

export type SyncActivity = {
  id: string
  lead_id: string
  lead_name: string
  call_id: string
  kind: 'call_result' | 'unreachable' | 'call' | 'missed' | 'campaign' | 'alert' | 'digest'
  status: 'pending' | 'done' | 'failed'
  attempts: number
  message: string
  created_at: string
  updated_at: string
}

export type ZohoOptions = { statuses: string[]; fields: { api_name: string; label: string; type: string }[] }
/** What the HubSpot settings screen offers. `problems`: lookups HubSpot refused (lists or pipelines). */
export type HubSpotOptions = {
  statuses: { value: string; label: string }[]
  fields: { name: string; label: string; type: string }[]
  properties: { name: string; label: string }[]
  lists: { id: string; name: string; type: string; size: number | null }[]
  pipelines: { id: string; label: string; stages: { id: string; label: string }[] }[]
  problems: string[]
  hub_id: string
}
/** A Lead field in the client's Salesforce org (`length`: most characters a text field takes). */
export type SalesforceField = { name: string; label: string; type: string; length: number }
/** What the Salesforce settings screen offers. `problems`: lookups Salesforce refused (campaigns). */
export type SalesforceOptions = {
  statuses: { value: string; label: string; default: boolean }[]
  fields: SalesforceField[]
  properties: { name: string; label: string }[]
  campaigns: { id: string; name: string; active: boolean; size: number; statuses: { label: string; responded: boolean }[] }[]
  has_hot: boolean
  problems: string[]
  org_id: string
}
export type SheetOptions = { spreadsheet_id?: string; title: string; tabs: string[]; tab: string; headers: string[] }
export type CalendarOptions = { calendars: { id: string; name: string; primary: boolean }[] }
/** A Calendly event type; `problem` says why agents can't book it on a call (paid, required questions…). */
export type CalendlyEventType = { uri: string; name: string; duration: number; scheduling_url: string; location: string; problem: string }
export type CalendlyOptions = { event_types: CalendlyEventType[] }
/** A Bitrix24 status or deal stage. */
export type BitrixStatus = { value: string; label: string; semantics: string }
/** A Bitrix24 lead or deal field (`writable`: captured details can be written into it). */
export type BitrixField = { name: string; label: string; type: string; writable: boolean; multiple: boolean }
/** What the Bitrix24 settings screen offers. `problems`: lookups Bitrix24 refused (users). */
export type BitrixOptions = {
  lead_statuses: BitrixStatus[]
  pipelines: { id: string; name: string; stages: BitrixStatus[] }[]
  lead_fields: BitrixField[]
  deal_fields: BitrixField[]
  users: { id: string; name: string }[]
  portal: string
  scopes: string[]
  problems: string[]
}
/** What the Slack settings screen offers. `problems`: lookups Slack refused (people, user groups). */
export type SlackOptions = {
  channels: { id: string; name: string; private: boolean; member: boolean }[]
  people: { id: string; name: string; handle: string }[]
  groups: { id: string; name: string; handle: string }[]
  problems: string[]
  team_url: string
}

export type KnowledgeInput = {
  kind: KnowledgeDoc['kind']
  title: string
  content?: string
  filename?: string
  data_base64?: string
  url?: string
  all_agents: boolean
  agent_ids: string[]
}

export type CreditState = 'ok' | 'low' | 'empty'
export type UsagePart = 'stt' | 'tts' | 'llm' | 'telephony' | 'other'

export type CreditEntry = { id: string; kind: 'balance' | 'topup'; amount_inr: number; note: string; at: string }

/** Credits left with a provider: the last balance entered + later top-ups - spend since then. */
export type CreditStatus = {
  since: string
  balance_at_since: number
  topups: number
  funded: number
  used: number
  remaining: number
  per_day: number // average daily spend over the last 7 days
  days_left: number | null
  alert_below: number | null
  alert_threshold: number
  status: CreditState
}

export type ProviderUsage = {
  id: string
  name: string
  kind: 'voice_ai' | 'phone'
  configured: boolean
  spent: number
  by_part: Partial<Record<UsagePart, number>>
  units: { stt_secs: number; tts_chars: number; input_tokens: number; output_tokens: number; phone_secs: number }
  calls: number
  tests: number // text chat tests and translations
  credit: CreditStatus | null
  entries: CreditEntry[]
}

export type UsageReport = {
  since: string | null
  days: number
  total: number
  prev_total: number | null // the period before this one, same length (null for all time)
  calls: number
  call_minutes: number
  providers: ProviderUsage[]
  daily: { date: string; by_provider: Record<string, number> }[]
}

// Fired when the session expires mid-use, so the app can show the sign-in page.
export const UNAUTHORIZED_EVENT = 'vas:unauthorized'

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
  })
  if (res.status === 401 && !path.startsWith('/api/auth/')) {
    window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
  }
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`
    try {
      const body = await res.json()
      if (typeof body.detail === 'string') message = body.detail
      // FastAPI validation errors: [{msg: "Value error, …"}] -> readable sentences.
      else if (Array.isArray(body.detail)) message = body.detail.map((d: { msg?: string }) => String(d.msg ?? '').replace(/^Value error, /, '')).join(' ')
      else message = JSON.stringify(body.detail ?? body)
    } catch {
      /* keep status text */
    }
    throw new ApiError(res.status, message)
  }
  return res.status === 204 ? (undefined as T) : res.json()
}

export const api = {
  me: () => request<Me>('/api/auth/me'),
  login: (email: string, password: string) => request<Me>('/api/auth/login', { method: 'POST', body: JSON.stringify({ email, password }) }),
  logout: () => request<{ ok: boolean }>('/api/auth/logout', { method: 'POST' }),
  changePassword: (current_password: string, new_password: string) =>
    request<{ ok: boolean }>('/api/auth/password', { method: 'POST', body: JSON.stringify({ current_password, new_password }) }),
  health: () => request<Health>('/api/health'),
  catalog: () => request<Catalog>('/api/catalog'),
  clients: () => request<Client[]>('/api/clients'),
  createClient: (client: ClientFields, agent: { name: string; config: AgentConfig }, login?: LoginInput) =>
    request<Client>('/api/clients', { method: 'POST', body: JSON.stringify({ client, agent, login }) }),
  updateClient: (id: string, client: ClientFields) => request<Client>(`/api/clients/${id}`, { method: 'PUT', body: JSON.stringify(client) }),
  deleteClient: (id: string) => request<void>(`/api/clients/${id}`, { method: 'DELETE' }),
  addLogin: (clientId: string, login: LoginInput) =>
    request<ClientLogin>(`/api/clients/${clientId}/logins`, { method: 'POST', body: JSON.stringify(login) }),
  updateLogin: (id: string, login: { email: string; name: string; active: boolean }) =>
    request<ClientLogin>(`/api/client-logins/${id}`, { method: 'PUT', body: JSON.stringify(login) }),
  resetLoginPassword: (id: string, password = '') =>
    request<ClientLogin>(`/api/client-logins/${id}/password`, { method: 'POST', body: JSON.stringify({ password }) }),
  deleteLogin: (id: string) => request<void>(`/api/client-logins/${id}`, { method: 'DELETE' }),
  addAgent: (clientId: string, name: string, config: AgentConfig) =>
    request<Agent>(`/api/clients/${clientId}/agents`, { method: 'POST', body: JSON.stringify({ name, config }) }),
  updateAgent: (id: string, name: string, config: AgentConfig) =>
    request<Agent>(`/api/agents/${id}`, { method: 'PUT', body: JSON.stringify({ name, config }) }),
  setInbound: (id: string) => request<{ inbound_agent_id: string }>(`/api/agents/${id}/inbound`, { method: 'PUT' }),
  chat: (id: string, messages: Record<string, unknown>[]) =>
    request<{
      reply: string
      messages: Record<string, unknown>[] // this turn's tool calls, results and reply, to send back next turn
      latency_ms: number
      cost_inr: number | null
      ended: boolean
      tool_calls: { name: string; arguments: Record<string, unknown>; result: unknown }[]
    }>(`/api/agents/${id}/chat`, {
      method: 'POST',
      body: JSON.stringify({ messages }),
    }),
  phoneCall: (id: string, to: string, route: CallRoute) =>
    request<{ call_session_id: string }>(`/api/agents/${id}/phone-call`, {
      method: 'POST',
      body: JSON.stringify({ to, ...route }),
    }),
  addPhoneLine: (clientId: string, line: PhoneLineInput) =>
    request<PhoneLine>(`/api/clients/${clientId}/phone-lines`, { method: 'POST', body: JSON.stringify(line) }),
  updatePhoneLine: (id: string, line: PhoneLineInput) => request<PhoneLine>(`/api/phone-lines/${id}`, { method: 'PUT', body: JSON.stringify(line) }),
  checkPhoneLine: (id: string) => request<PhoneLine>(`/api/phone-lines/${id}/check`, { method: 'POST' }),
  deletePhoneLine: (id: string) => request<{ warning: string }>(`/api/phone-lines/${id}`, { method: 'DELETE' }),
  translate: (language: string, texts: Record<string, string>, style: AgentConfig['language_style'] = 'everyday') =>
    request<{ texts: Record<string, string> }>('/api/translate', {
      method: 'POST',
      body: JSON.stringify({ language, texts, style }),
    }),
  usage: (days: number) => request<UsageReport>(`/api/usage?days=${days}&tz=${new Date().getTimezoneOffset()}`),
  addCredit: (provider: string, kind: CreditEntry['kind'], amount_inr: number, note: string) =>
    request<CreditEntry>('/api/usage/credits', { method: 'POST', body: JSON.stringify({ provider, kind, amount_inr, note }) }),
  deleteCredit: (id: string) => request<void>(`/api/usage/credits/${id}`, { method: 'DELETE' }),
  setCreditAlert: (provider: string, below_inr: number | null) =>
    request<{ below_inr: number | null }>(`/api/usage/alerts/${provider}`, { method: 'PUT', body: JSON.stringify({ below_inr }) }),
  /** A client's leads newest first, a page at a time; with ids, just those leads (if they still match). */
  leads: (clientId: string, query: LeadQuery = {}) => request<Page<Lead>>(`/api/leads?${listParams({ client_id: clientId, ...query })}`),
  leadCounts: (clientId: string, query: { source?: string; q?: string } = {}) =>
    request<LeadCounts>(`/api/leads/counts?${listParams({ client_id: clientId, ...query })}`),
  lead: (id: string) => request<Lead & { calls: CallSession[]; crm_url?: string }>(`/api/leads/${id}`),
  addLead: (clientId: string, lead: LeadInput) => request<Lead>(`/api/clients/${clientId}/leads`, { method: 'POST', body: JSON.stringify(lead) }),
  importLeads: (clientId: string, rows: LeadInput[]) =>
    request<ImportResult>(`/api/clients/${clientId}/leads/import`, { method: 'POST', body: JSON.stringify({ rows, update_existing: true }) }),
  updateLead: (id: string, lead: LeadInput & { do_not_call: boolean }) => request<Lead>(`/api/leads/${id}`, { method: 'PUT', body: JSON.stringify(lead) }),
  resetLead: (id: string) => request<Lead>(`/api/leads/${id}/reset`, { method: 'POST' }),
  deleteLead: (id: string) => request<void>(`/api/leads/${id}`, { method: 'DELETE' }),
  callLead: (id: string, agent_id: string, line_id: string) =>
    request<{ call_session_id: string }>(`/api/leads/${id}/call`, { method: 'POST', body: JSON.stringify({ agent_id, line_id }) }),
  /** A client's campaigns newest first, a page at a time; with ids, just those campaigns. */
  campaigns: (clientId: string, query: ListQuery = {}) => request<Page<Campaign>>(`/api/campaigns?${listParams({ client_id: clientId, ...query })}`),
  campaign: (id: string) => request<Campaign & { callbacks: CallbackRequest[] }>(`/api/campaigns/${id}`),
  /** A campaign's leads a page at a time, in a fixed order; with ids, just those entries. */
  campaignEntries: (id: string, query: ListQuery & { status?: string } = {}) =>
    request<Page<CampaignEntry>>(`/api/campaigns/${id}/entries?${listParams(query)}`),
  previewCampaign: (clientId: string, filters: { sources: LeadSource[]; created_after: string | null }) =>
    request<CampaignPreview>(`/api/clients/${clientId}/campaigns/preview`, { method: 'POST', body: JSON.stringify(filters) }),
  createCampaign: (clientId: string, campaign: CampaignInput) =>
    request<Campaign>(`/api/clients/${clientId}/campaigns`, { method: 'POST', body: JSON.stringify(campaign) }),
  campaignAction: (id: string, action: 'pause' | 'resume' | 'cancel') => request<Campaign>(`/api/campaigns/${id}/${action}`, { method: 'POST' }),
  updateCampaignWhatsApp: (id: string, whatsapp: WhatsAppChoices, callback: CallbackSettings) =>
    request<Campaign>(`/api/campaigns/${id}/whatsapp`, { method: 'PUT', body: JSON.stringify({ whatsapp, callback }) }),
  cancelCallback: (id: string) => request<CallbackRequest>(`/api/callbacks/${id}/cancel`, { method: 'POST' }),
  whatsapp: (clientId: string) => request<WhatsAppOverview>(`/api/clients/${clientId}/whatsapp`),
  saveWhatsApp: (clientId: string, account: WhatsAppAccountInput) =>
    request<WhatsAppOverview>(`/api/clients/${clientId}/whatsapp`, { method: 'PUT', body: JSON.stringify(account) }),
  disconnectWhatsApp: (clientId: string) => request<void>(`/api/clients/${clientId}/whatsapp`, { method: 'DELETE' }),
  syncWhatsAppTemplates: (clientId: string) => request<WhatsAppOverview>(`/api/clients/${clientId}/whatsapp/sync`, { method: 'POST' }),
  saveWhatsAppTemplateParams: (clientId: string, name: string, language: string, params: Record<string, string>) =>
    request<WhatsAppOverview>(`/api/clients/${clientId}/whatsapp/template-params`, { method: 'PUT', body: JSON.stringify({ name, language, params }) }),
  testWhatsApp: (clientId: string, name: string, language: string, phone: string) =>
    request<WhatsAppMessage>(`/api/clients/${clientId}/whatsapp/test`, { method: 'POST', body: JSON.stringify({ name, language, phone }) }),
  /** The message log newest first, a page at a time; with ids, just those messages. */
  whatsappMessages: (clientId: string, query: ListQuery & { status?: WhatsAppMessageStatus | '' } = {}) =>
    request<Page<WhatsAppMessage>>(`/api/clients/${clientId}/whatsapp/messages?${listParams(query)}`),
  whatsappCounts: (clientId: string) => request<WhatsAppCounts>(`/api/clients/${clientId}/whatsapp/counts`),
  resendWhatsApp: (id: string) => request<WhatsAppMessage>(`/api/whatsapp-messages/${id}/resend`, { method: 'POST' }),
  knowledge: (clientId: string) => request<KnowledgeList>(`/api/knowledge?client_id=${encodeURIComponent(clientId)}`),
  knowledgeDoc: (id: string) => request<KnowledgeDoc>(`/api/knowledge/${id}`),
  addKnowledge: (clientId: string, doc: KnowledgeInput) => request<KnowledgeDoc>(`/api/clients/${clientId}/knowledge`, { method: 'POST', body: JSON.stringify(doc) }),
  updateKnowledge: (id: string, doc: { title: string; content: string; all_agents: boolean; agent_ids: string[] }) =>
    request<KnowledgeDoc>(`/api/knowledge/${id}`, { method: 'PUT', body: JSON.stringify(doc) }),
  deleteKnowledge: (id: string) => request<void>(`/api/knowledge/${id}`, { method: 'DELETE' }),
  integrations: (clientId: string) => request<IntegrationCard[]>(`/api/integrations?client_id=${encodeURIComponent(clientId)}`),
  connectIntegration: (provider: IntegrationProvider, clientId: string) =>
    request<{ url: string }>(`/api/integrations/${provider}/connect`, { method: 'POST', body: JSON.stringify({ client_id: clientId }) }),
  connectHubSpotToken: (clientId: string, token: string) =>
    request<Integration>('/api/integrations/hubspot/token', { method: 'POST', body: JSON.stringify({ client_id: clientId, token }) }),
  connectBitrix24: (clientId: string, url: string) =>
    request<Integration>('/api/integrations/bitrix24/webhook', { method: 'POST', body: JSON.stringify({ client_id: clientId, url }) }),
  integrationOptions: <T,>(id: string, params: { spreadsheet?: string; tab?: string } = {}) =>
    request<T>(`/api/integrations/${id}/options?${new URLSearchParams(Object.entries(params).filter(([, v]) => v) as [string, string][])}`),
  updateIntegration: (id: string, settings: Record<string, unknown>) => request<Integration>(`/api/integrations/${id}`, { method: 'PUT', body: JSON.stringify(settings) }),
  syncIntegration: (id: string) => request<{ result: Integration['last_sync_result']; integration: Integration }>(`/api/integrations/${id}/sync`, { method: 'POST' }),
  integrationActivity: (id: string) => request<SyncActivity[]>(`/api/integrations/${id}/activity`),
  disconnectIntegration: (id: string) => request<void>(`/api/integrations/${id}`, { method: 'DELETE' }),
  testIntegration: (id: string) => request<{ message: string; integration: Integration }>(`/api/integrations/${id}/test`, { method: 'POST' }),
  customTools: (clientId: string) => request<CustomTool[]>(`/api/clients/${clientId}/tools`),
  addCustomTool: (clientId: string, tool: CustomToolInput) => request<CustomTool>(`/api/clients/${clientId}/tools`, { method: 'POST', body: JSON.stringify(tool) }),
  updateCustomTool: (id: string, tool: CustomToolInput) => request<CustomTool>(`/api/tools/${id}`, { method: 'PUT', body: JSON.stringify(tool) }),
  deleteCustomTool: (id: string) => request<void>(`/api/tools/${id}`, { method: 'DELETE' }),
  testCustomTool: (clientId: string, tool: CustomToolInput, toolId: string, args: Record<string, unknown>) =>
    request<ToolTestResult>(`/api/clients/${clientId}/tools/test`, { method: 'POST', body: JSON.stringify({ tool, tool_id: toolId, arguments: args }) }),
  webhooks: (clientId: string) => request<WebhookList>(`/api/clients/${clientId}/webhooks`),
  addIncomingWebhook: (clientId: string, hook: IncomingWebhookInput) =>
    request<IncomingWebhook>(`/api/clients/${clientId}/webhooks/incoming`, { method: 'POST', body: JSON.stringify(hook) }),
  updateIncomingWebhook: (id: string, hook: IncomingWebhookInput) => request<IncomingWebhook>(`/api/webhooks/incoming/${id}`, { method: 'PUT', body: JSON.stringify(hook) }),
  rotateIncomingWebhook: (id: string) => request<IncomingWebhook>(`/api/webhooks/incoming/${id}/rotate`, { method: 'POST' }),
  deleteIncomingWebhook: (id: string) => request<void>(`/api/webhooks/incoming/${id}`, { method: 'DELETE' }),
  addOutgoingWebhook: (clientId: string, hook: OutgoingWebhookInput) =>
    request<OutgoingWebhook & { signing_secret: string }>(`/api/clients/${clientId}/webhooks/outgoing`, { method: 'POST', body: JSON.stringify(hook) }),
  updateOutgoingWebhook: (id: string, hook: OutgoingWebhookInput) => request<OutgoingWebhook>(`/api/webhooks/outgoing/${id}`, { method: 'PUT', body: JSON.stringify(hook) }),
  deleteOutgoingWebhook: (id: string) => request<void>(`/api/webhooks/outgoing/${id}`, { method: 'DELETE' }),
  webhookSecret: (id: string) => request<{ signing_secret: string }>(`/api/webhooks/outgoing/${id}/secret`, { method: 'POST' }),
  rotateWebhookSecret: (id: string) => request<{ signing_secret: string }>(`/api/webhooks/outgoing/${id}/rotate`, { method: 'POST' }),
  testOutgoingWebhook: (id: string, event: string) =>
    request<{ delivery: WebhookDelivery; webhook: OutgoingWebhook }>(`/api/webhooks/outgoing/${id}/test`, { method: 'POST', body: JSON.stringify({ event }) }),
  webhookDeliveries: (id: string, status = '') =>
    request<{ items: WebhookDelivery[]; counts: Record<'pending' | 'done' | 'failed', number> }>(`/api/webhooks/outgoing/${id}/deliveries${status ? `?status=${status}` : ''}`),
  resendDelivery: (id: string) => request<WebhookDelivery>(`/api/webhook-deliveries/${id}/resend`, { method: 'POST' }),
  call: (id: string) => request<CallSession>(`/api/calls/${encodeURIComponent(id)}`),
  /** Calls newest first, a page at a time; with ids, just those calls (if they still match the filters). */
  calls: (query: CallQuery = {}) => request<Page<CallRow>>(`/api/calls?${listParams(query)}`),
}
