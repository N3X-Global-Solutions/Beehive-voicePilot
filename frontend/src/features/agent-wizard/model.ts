/**
 * Create agent wizard model (after the VoicePilot wizard, frames 010–027): steps, jobs, languages,
 * hours, note-down presets, validation, and the agent's instructions written from the answers.
 * Pure TS, no React. The answers are stored with the agent as config.profile; the instructions,
 * greeting, language, voice and captured details are the real config the agent runs on.
 */
import type { Agent, AgentConfig, AgentProfile, Catalog, Client, KnowledgeDoc, Voice, WeekdayKey, WorkingHours } from '@/lib/api'
import { voicesFor } from '@/lib/providers'

/* ------------------------------------------------------------------ */
/* Steps                                                              */
/* ------------------------------------------------------------------ */

export type StepNo = 1 | 2 | 3 | 4
export const STEPS: ReadonlyArray<{ no: StepNo; title: string; heading: string; intro: string }> = [
  { no: 1, title: 'What it does', heading: 'Create a voice agent', intro: 'Four short steps. We handle the technical parts, and you can change most things later.' },
  { no: 2, title: 'About the business', heading: 'Teach it about the business', intro: 'The agent only answers from what you put here, so it won’t make things up.' },
  { no: 3, title: 'Voice & calls', heading: 'Give it a voice', intro: 'Pick its language and voice, and how it handles a call.' },
  { no: 4, title: 'Test & go live', heading: 'Try it, then go live', intro: 'Talk to the agent like a customer would. Change anything that sounds wrong, then go live.' },
]

/* ------------------------------------------------------------------ */
/* The draft the wizard edits                                          */
/* ------------------------------------------------------------------ */

export type Direction = 'inbound' | 'outbound'
export type Offer = { name: string; price: string; details: string }
export type Faq = { question: string; answer: string }

export type Draft = {
  name: string
  direction: Direction | null
  jobs: string[]
  customJob: string
  phoneLineId: string
  description: string
  address: string
  hours: WorkingHours | null
  offers: Offer[]
  faqs: Faq[]
  noteDown: string[]
  extraInstructions: string
  never: string
  knowledgeIds: string[]
  language: string // a catalog language code, e.g. "en-IN"
  otherLanguages: string[]
  switchToCaller: boolean
  voice: string // a voice id of the agent's voice provider
  pace: number
  greeting: string
  maxCallSeconds: number
  idleTimeoutSecs: number
  endCallEnabled: boolean
  goodbye: string
  nudge: string
  repeat: string
  visitedSteps: number[]
  tests: TestRecord
}

export type TestRecord = { count: number; last_at: string; last_seconds: number; last_lines: number }

/* ------------------------------------------------------------------ */
/* Jobs (010 / 016)                                                    */
/* ------------------------------------------------------------------ */

export type JobIcon = 'question' | 'calendar' | 'edit' | 'user-check' | 'rupee' | 'repeat'
export type JobDef = {
  key: string
  label: string
  description: string
  previewLine: string
  /** Word for the default name: "Nuke PC follow-up agent". Empty = "Nuke PC agent". */
  nameWord: string
  icon: JobIcon
  /** What the agent is told to do. */
  instruction: string
}

export const SOMETHING_ELSE = 'something_else'

export const JOBS: Record<Direction, JobDef[]> = {
  inbound: [
    {
      key: 'answer_questions',
      label: 'Answer questions',
      description: 'Answers questions about prices, timings and services.',
      previewLine: 'I answer questions about prices, timings and services.',
      nameWord: '',
      icon: 'question',
      instruction: 'Answer questions about prices, timings and services, using only the details below.',
    },
    {
      key: 'book_appointments',
      label: 'Book appointments',
      description: 'Finds a time, notes the caller’s details and books the visit.',
      previewLine: 'I find a time, note your details and book the visit.',
      nameWord: 'booking',
      icon: 'calendar',
      instruction:
        'Help callers book a visit: find a day and time inside the working hours, note their name and preferred date and time, and tell them the team will confirm the booking.',
    },
    {
      key: SOMETHING_ELSE,
      label: 'Something else',
      description: 'Describe the job in your own words.',
      previewLine: 'Tell me my job and I’ll learn it.',
      nameWord: '',
      icon: 'edit',
      instruction: '',
    },
  ],
  outbound: [
    {
      key: 'qualify_leads',
      label: 'Qualify new leads',
      description: 'Calls new enquiries, asks a few questions and marks who’s interested.',
      previewLine: 'I call new enquiries and find out who’s interested.',
      nameWord: 'lead',
      icon: 'user-check',
      instruction:
        'Call new enquiries: introduce yourself and the business, ask a few short questions to understand what they need and when, and find out whether they are interested.',
    },
    {
      key: 'payment_reminders',
      label: 'Payment reminders',
      description: 'Politely reminds customers about due payments and notes their reply.',
      previewLine: 'I remind customers about due payments and note their reply.',
      nameWord: 'reminder',
      icon: 'rupee',
      instruction: 'Politely remind the customer about their due payment and note when they say they will pay. Never threaten or pressure them.',
    },
    {
      key: 'follow_up_visit',
      label: 'Follow up after a visit',
      description: 'Asks how the visit went and offers the next service.',
      previewLine: 'I check in after a visit and offer the next service.',
      nameWord: 'follow-up',
      icon: 'repeat',
      instruction: 'Ask how their recent visit or purchase went, note any problem, and offer the next service that fits.',
    },
    {
      key: SOMETHING_ELSE,
      label: 'Something else',
      description: 'Describe the job in your own words.',
      previewLine: 'Tell me my job and I’ll learn it.',
      nameWord: '',
      icon: 'edit',
      instruction: '',
    },
  ],
}

export function jobDefs(direction: Direction | null, keys: readonly string[]): JobDef[] {
  if (!direction) return []
  return JOBS[direction].filter((j) => keys.includes(j.key))
}

export function directionLabel(direction: Direction | null): string {
  return direction === 'outbound' ? 'Makes calls' : direction === 'inbound' ? 'Answers calls' : ''
}

/** "Answers calls · Answer questions, Book appointments". */
export function jobLine(d: Pick<Draft, 'direction' | 'jobs'>): string {
  const jobs = jobDefs(d.direction, d.jobs)
    .map((j) => j.label)
    .join(', ')
  return [directionLabel(d.direction), jobs].filter(Boolean).join(' · ')
}

/** "<Business> <job> agent", with a number when that name is taken (016). */
export function defaultAgentName(businessName: string, direction: Direction | null, jobs: readonly string[], takenNames: readonly string[]): string {
  const word = jobDefs(direction, jobs).find((j) => j.nameWord)?.nameWord ?? ''
  const base = word ? `${businessName} ${word} agent` : `${businessName} agent`
  const taken = new Set(takenNames.map((n) => n.trim().toLowerCase()))
  if (!taken.has(base.toLowerCase())) return base
  for (let i = 2; i < 100; i++) if (!taken.has(`${base} ${i}`.toLowerCase())) return `${base} ${i}`
  return base
}

/* ------------------------------------------------------------------ */
/* Languages and voice (012 / 023)                                     */
/* ------------------------------------------------------------------ */

/** Each language in its own script, for the language tiles. */
export const NATIVE: Record<string, { native: string; lang: string }> = {
  'en-IN': { native: 'English', lang: 'en' },
  'hi-IN': { native: 'हिन्दी', lang: 'hi' },
  'ta-IN': { native: 'தமிழ்', lang: 'ta' },
  'te-IN': { native: 'తెలుగు', lang: 'te' },
  'kn-IN': { native: 'ಕನ್ನಡ', lang: 'kn' },
  'ml-IN': { native: 'മലയാളം', lang: 'ml' },
  'mr-IN': { native: 'मराठी', lang: 'mr' },
  'bn-IN': { native: 'বাংলা', lang: 'bn' },
  'gu-IN': { native: 'ગુજરાતી', lang: 'gu' },
  'pa-IN': { native: 'ਪੰਜਾਬੀ', lang: 'pa' },
  'or-IN': { native: 'ଓଡ଼ିଆ', lang: 'or' },
}

export const MAX_OTHER_LANGUAGES = 3

export function languageName(catalog: Catalog, code: string): string {
  return catalog.languages[code] ?? code
}

/** "Tamil (+ English, Hindi)". */
export function languageLabel(catalog: Catalog, d: Pick<Draft, 'language' | 'otherLanguages'>): string {
  const main = languageName(catalog, d.language)
  return d.otherLanguages.length ? `${main} (+ ${d.otherLanguages.map((c) => languageName(catalog, c)).join(', ')})` : main
}

/** The default greeting in the four languages we have one for; other languages are translated by the server. */
export function defaultGreeting(language: string, businessName: string, direction: Direction | null): string | null {
  if (direction === 'outbound') {
    switch (language) {
      case 'en-IN':
        return `Hello! This is ${businessName} calling. Is this a good time to talk?`
      case 'hi-IN':
        return `नमस्ते! मैं ${businessName} से बात कर रही हूँ। क्या अभी बात करने का सही समय है?`
      default:
        return null
    }
  }
  switch (language) {
    case 'en-IN':
      return `Hello! Thanks for calling ${businessName}. How can I help you?`
    case 'hi-IN':
      return `नमस्ते! ${businessName} को कॉल करने के लिए धन्यवाद। मैं आपकी क्या मदद कर सकती हूँ?`
    case 'ta-IN':
      return `வணக்கம்! ${businessName}-க்கு அழைத்ததற்கு நன்றி. நான் எப்படி உதவ முடியும்?`
    case 'te-IN':
      return `నమస్కారం! ${businessName}కి కాల్ చేసినందుకు ధన్యవాదాలు. నేను మీకు ఎలా సహాయం చేయగలను?`
    default:
      return null
  }
}

/** True when the greeting is still one we wrote (so changing language may replace it). */
export function isDefaultGreeting(text: string, businessName: string): boolean {
  const t = text.trim()
  if (!t) return true
  for (const code of Object.keys(NATIVE))
    for (const d of ['inbound', 'outbound'] as const) if (defaultGreeting(code, businessName, d) === t) return true
  return t === 'Hello! How can I help you today?'
}

/** "Normal · 1.00×". */
export function speedLabel(speed: number): string {
  const word = speed <= 0.8 ? 'Much slower' : speed < 0.95 ? 'Slower' : speed <= 1.05 ? 'Normal' : speed < 1.2 ? 'Faster' : 'Much faster'
  return `${word} · ${speed.toFixed(2)}×`
}

export function voiceName(catalog: Catalog, tts: string, id: string): string {
  return catalog.voices.find((v) => v.provider === tts && v.id === id)?.name ?? id
}

/** "English · Simran · Normal · 1.00×". */
export function speaksLine(catalog: Catalog, tts: string, d: Draft): string {
  return [languageLabel(catalog, d), voiceName(catalog, tts, d.voice), speedLabel(d.pace)].join(' · ')
}

/** "Warm, customer care" from a catalog voice style id like "customer_expressive". */
export function voiceStyle(v: Voice): string {
  const s = v.style.replace(/[_-]+/g, ' ').trim()
  return s ? s[0].toUpperCase() + s.slice(1) : 'Natural'
}

export function voicesForDraft(catalog: Catalog, tts: AgentConfig['tts_provider'], language: string): Voice[] {
  return voicesFor(catalog, tts, language)
}

/* ------------------------------------------------------------------ */
/* Hours (019)                                                         */
/* ------------------------------------------------------------------ */

export const WEEKDAYS: ReadonlyArray<{ key: WeekdayKey; short: string; long: string }> = [
  { key: 'mon', short: 'Mon', long: 'Monday' },
  { key: 'tue', short: 'Tue', long: 'Tuesday' },
  { key: 'wed', short: 'Wed', long: 'Wednesday' },
  { key: 'thu', short: 'Thu', long: 'Thursday' },
  { key: 'fri', short: 'Fri', long: 'Friday' },
  { key: 'sat', short: 'Sat', long: 'Saturday' },
  { key: 'sun', short: 'Sun', long: 'Sunday' },
]

export function emptyHours(): WorkingHours {
  const day = { open: true, opens: '10:00', closes: '19:00' }
  return { mon: { ...day }, tue: { ...day }, wed: { ...day }, thu: { ...day }, fri: { ...day }, sat: { ...day }, sun: { ...day, open: false } }
}

/** "10 AM", "7:30 PM". */
export function timeText(hhmm: string): string {
  const [h, m] = hhmm.split(':').map(Number)
  const suffix = h >= 12 ? 'PM' : 'AM'
  const h12 = h % 12 === 0 ? 12 : h % 12
  return m ? `${h12}:${String(m).padStart(2, '0')} ${suffix}` : `${h12} ${suffix}`
}

/** "Mon–Sat 10 AM – 7 PM · Sun closed": days with the same hours are grouped. */
export function hoursSummary(hours: WorkingHours): string {
  const groups: Array<{ from: string; to: string; text: string }> = []
  for (const w of WEEKDAYS) {
    const d = hours[w.key]
    const text = d.open ? `${timeText(d.opens)} – ${timeText(d.closes)}` : 'closed'
    const last = groups[groups.length - 1]
    if (last && last.text === text) last.to = w.short
    else groups.push({ from: w.short, to: w.short, text })
  }
  if (groups.every((g) => g.text === 'closed')) return 'Closed every day'
  return groups.map((g) => `${g.from === g.to ? g.from : `${g.from}–${g.to}`} ${g.text}`).join(' · ') + ' IST'
}

/* ------------------------------------------------------------------ */
/* Note-down (011 / 020)                                               */
/* ------------------------------------------------------------------ */

export const MAX_NOTE_DOWN = 12
export const NOTE_DOWN_PRESETS: Record<Direction, string[]> = {
  inbound: ['Preferred date & time', 'Reason for visit', 'Email', 'Area / city', 'How they heard about us'],
  outbound: ['Interest', 'Next step', 'Email', 'Area / city', 'Best time to call back'],
}

/** "budget_in_rupees" from "Budget (in rupees)": a capture-field name the server accepts. */
export function fieldKey(label: string): string {
  const k = label
    .toLowerCase()
    .replace(/&/g, ' and ')
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .slice(0, 40)
  return /^[a-z]/.test(k) ? k : `field_${k}`.slice(0, 40)
}

/** "Name, phone, date & time, reason". */
export function notesSummary(d: Pick<Draft, 'noteDown'>): string {
  const short: Record<string, string> = {
    'Preferred date & time': 'date & time',
    'Reason for visit': 'reason',
    'Area / city': 'area',
    'How they heard about us': 'how they heard',
    'Best time to call back': 'time to call back',
  }
  return ['Name', 'phone', ...d.noteDown.map((l) => short[l] ?? l.toLowerCase())].join(', ')
}

/* ------------------------------------------------------------------ */
/* Summaries for the preview and step 4                                */
/* ------------------------------------------------------------------ */

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`
}

/** "4 offers, hours, address, 2 FAQs, 2 knowledge docs". */
export function knowsSummary(d: Draft): string {
  const parts: string[] = []
  const offers = d.offers.filter((o) => o.name.trim()).length
  if (offers) parts.push(plural(offers, 'offer', 'offers'))
  if (d.hours) parts.push('hours')
  if (d.address.trim()) parts.push('address')
  const faqs = d.faqs.filter((f) => f.question.trim() && f.answer.trim()).length
  if (faqs) parts.push(plural(faqs, 'FAQ', 'FAQs'))
  if (d.knowledgeIds.length) parts.push(plural(d.knowledgeIds.length, 'knowledge doc', 'knowledge docs'))
  if (!parts.length && d.description.trim()) parts.push('what the business does')
  return parts.join(', ') || 'Nothing yet'
}

/* ------------------------------------------------------------------ */
/* Validation: what each step still needs before going live            */
/* ------------------------------------------------------------------ */

export const MSG = {
  direction: 'Pick how this agent works.',
  jobs: 'Pick at least one job.',
  customJob: 'Describe the job in at least 10 characters.',
  nameLength: 'Use 2–40 characters.',
  nameTaken: (name: string) => `You already have an agent called ${name}. Pick a different name.`,
  description: 'Describe the business in at least 20 characters.',
  faq: 'Add both a question and an answer.',
  voice: 'Pick a voice that speaks this language.',
  greeting: 'Write the first thing the agent says.',
  tested: 'Tested at least once',
} as const

export type Issues = Record<StepNo, string[]>
export type FieldErrors = Partial<Record<'direction' | 'jobs' | 'customJob' | 'name' | 'description' | 'voice' | 'greeting', string>> & {
  faqs?: Record<number, string>
}

export function fieldErrors(d: Draft, ctx: { takenNames: readonly string[]; voices: readonly Voice[] }): FieldErrors {
  const e: FieldErrors = {}
  if (!d.direction) e.direction = MSG.direction
  if (d.jobs.length === 0) e.jobs = MSG.jobs
  if (d.jobs.includes(SOMETHING_ELSE) && d.customJob.trim().length < 10) e.customJob = MSG.customJob
  const name = d.name.trim()
  const taken = new Set(ctx.takenNames.map((n) => n.trim().toLowerCase()))
  if (name.length < 2 || name.length > 40) e.name = MSG.nameLength
  else if (taken.has(name.toLowerCase())) e.name = MSG.nameTaken(name)
  if (d.description.trim().length < 20) e.description = MSG.description
  d.faqs.forEach((f, i) => {
    if (!!f.question.trim() !== !!f.answer.trim()) (e.faqs ??= {})[i] = MSG.faq
  })
  if (ctx.voices.length && !ctx.voices.some((v) => v.id === d.voice)) e.voice = MSG.voice
  if (!d.greeting.trim()) e.greeting = MSG.greeting
  return e
}

export function stepIssues(e: FieldErrors, tested: boolean): Issues {
  return {
    1: [e.direction, e.jobs, e.customJob, e.name].filter((x): x is string => !!x),
    2: [e.description, ...Object.values(e.faqs ?? {})].filter((x): x is string => !!x),
    3: [e.voice, e.greeting].filter((x): x is string => !!x),
    4: tested ? [] : [MSG.tested],
  }
}

export type StepState = 'current' | 'done' | 'missing' | 'not_started'

export function stepState(no: StepNo, current: StepNo, visited: readonly number[], issues: Issues): StepState {
  if (no === current) return 'current'
  if (!visited.includes(no)) return 'not_started'
  return issues[no].length ? 'missing' : 'done'
}

/** Stepper sub-line: "You’re here", "You’re here · Missing 2", "✓ Done", "Missing 1", "Not started". */
export function stepSubLine(state: StepState, no: StepNo, visited: readonly number[], issues: Issues): string {
  const n = issues[no].length
  switch (state) {
    case 'current':
      return n && no !== 4 && visited.includes(no) ? `You’re here · Missing ${n}` : 'You’re here'
    case 'done':
      return '✓ Done'
    case 'missing':
      return `Missing ${n}`
    case 'not_started':
      return 'Not started'
  }
}

/* ------------------------------------------------------------------ */
/* The agent's instructions, written from the answers (021)            */
/* ------------------------------------------------------------------ */

export function buildInstructions(d: Draft, ctx: { businessName: string; catalog: Catalog; knowledge: KnowledgeDoc[] }): string {
  const lines: string[] = []
  const where = d.address.trim() ? `, ${d.address.trim()}` : ''
  const outbound = d.direction === 'outbound'
  lines.push('## Who you are')
  lines.push(
    `You are the voice agent for ${ctx.businessName}${where}. ${
      outbound ? 'You call customers on behalf of the business.' : 'You answer phone calls from customers.'
    } Be warm, polite and brief, like a helpful member of staff.`,
  )
  if (d.switchToCaller && d.otherLanguages.length)
    lines.push(`Callers may also speak ${d.otherLanguages.map((c) => languageName(ctx.catalog, c)).join(' or ')}: if they do, reply in that language for the rest of the call.`)
  lines.push('', '## Your jobs')
  for (const j of jobDefs(d.direction, d.jobs)) lines.push(`- ${j.key === SOMETHING_ELSE ? d.customJob.trim() || '(not described yet)' : j.instruction}`)
  if (d.description.trim()) lines.push('', '## About the business', d.description.trim())
  if (d.hours) {
    lines.push('', '## Working hours (India time)', hoursSummary(d.hours).replace(/ IST$/, ''))
    if (!outbound) lines.push('Outside these hours, offer to take a message and say the team will call back.')
  }
  const offers = d.offers.filter((o) => o.name.trim())
  if (offers.length) {
    lines.push('', '## What we offer and prices')
    for (const o of offers)
      lines.push(`- ${o.name.trim()}: ${o.price.trim() || 'a staff member confirms the price'}.${o.details.trim() ? ` ${o.details.trim().replace(/\.?$/, '.')}` : ''}`)
    lines.push('Only quote these prices. If a price isn’t listed, say a staff member will confirm it.')
  }
  const faqs = d.faqs.filter((f) => f.question.trim() && f.answer.trim())
  if (faqs.length) {
    lines.push('', '## Questions callers often ask')
    for (const f of faqs) lines.push(`- Q: ${f.question.trim()}\n  A: ${f.answer.trim()}`)
  }
  const docs = ctx.knowledge.filter((k) => d.knowledgeIds.includes(k.id))
  if (docs.length) lines.push('', '## Knowledge', `Also answer from these documents: ${docs.map((k) => k.title).join(', ')}.`)
  lines.push('', '## Note down')
  lines.push(`During the call, politely find out the caller’s name${d.noteDown.length ? `, and ${d.noteDown.map((l) => l.toLowerCase()).join(', ')}` : ''}. Don’t ask for everything at once.`)
  lines.push('', '## Never')
  lines.push('- Never make up prices, offers, timings or policies that aren’t written here. If you don’t know, say you’ll have someone call back.')
  for (const n of d.never.split('\n').map((x) => x.trim()).filter(Boolean)) lines.push(`- ${n.replace(/^[-•]\s*/, '')}`)
  if (d.extraInstructions.trim()) lines.push('', '## Extra instructions', d.extraInstructions.trim())
  return lines.join('\n')
}

/* ------------------------------------------------------------------ */
/* Draft <-> agent                                                     */
/* ------------------------------------------------------------------ */

/** The config a new agent starts from: the defaults, on the providers, language and voice of the client's first agent. */
export function startingConfig(catalog: Catalog, client: Client | undefined): AgentConfig {
  const first = client?.agents.find((a) => a.config.profile?.status !== 'draft')?.config ?? client?.agents[0]?.config
  if (!first) return { ...catalog.defaults, profile: {} }
  return {
    ...catalog.defaults,
    stt_provider: first.stt_provider,
    llm_provider: first.llm_provider,
    tts_provider: first.tts_provider,
    language: first.language,
    voice: first.voice,
    turn_detection: first.turn_detection,
    profile: {},
  }
}

export function draftFromConfig(name: string, c: AgentConfig): Draft {
  const p: AgentProfile = c.profile ?? {}
  const custom = c.capture_fields.map((f) => f.description || f.name).filter((l) => l && l !== 'The caller’s name')
  return {
    name,
    direction: p.direction ?? null,
    jobs: p.jobs ?? [],
    customJob: p.custom_job ?? '',
    phoneLineId: p.phone_line_id ?? '',
    description: p.description ?? '',
    address: p.address ?? '',
    hours: p.hours ?? null,
    offers: p.offers?.length ? p.offers : [{ name: '', price: '', details: '' }],
    faqs: p.faqs?.length ? p.faqs : [{ question: '', answer: '' }],
    noteDown: p.note_down ?? custom,
    extraInstructions: p.extra_instructions ?? '',
    never: p.never ?? '',
    knowledgeIds: p.knowledge_ids ?? [],
    language: c.language,
    otherLanguages: p.other_languages ?? [],
    switchToCaller: c.auto_detect_language,
    voice: c.voice,
    pace: Math.min(1.25, Math.max(0.75, c.pace)),
    greeting: c.greeting,
    maxCallSeconds: c.max_call_seconds,
    idleTimeoutSecs: c.idle_timeout_secs,
    endCallEnabled: c.end_call_enabled,
    goodbye: c.goodbye_message,
    nudge: c.nudge_message,
    repeat: c.repeat_message,
    visitedSteps: p.visited_steps ?? [],
    tests: p.tests ?? { count: 0, last_at: '', last_seconds: 0, last_lines: 0 },
  }
}

export function configFromDraft(
  d: Draft,
  base: AgentConfig,
  status: 'draft' | 'live',
  ctx: { businessName: string; catalog: Catalog; knowledge: KnowledgeDoc[] },
): AgentConfig {
  const profile: AgentProfile = {
    ...(base.profile ?? {}),
    status,
    direction: d.direction ?? undefined,
    jobs: d.jobs,
    custom_job: d.customJob,
    phone_line_id: d.phoneLineId,
    description: d.description,
    address: d.address,
    hours: d.hours,
    offers: d.offers.filter((o) => o.name.trim() || o.price.trim() || o.details.trim()),
    faqs: d.faqs.filter((f) => f.question.trim() || f.answer.trim()),
    note_down: d.noteDown,
    extra_instructions: d.extraInstructions,
    never: d.never,
    knowledge_ids: d.knowledgeIds,
    other_languages: d.otherLanguages,
    visited_steps: d.visitedSteps,
    tests: d.tests,
  }
  if (status === 'live' && !profile.went_live_at) profile.went_live_at = new Date().toISOString()
  const seen = new Set<string>(['caller_name'])
  const capture = [{ name: 'caller_name', description: 'The caller’s name' }]
  for (const label of d.noteDown) {
    const name = fieldKey(label)
    if (!name || seen.has(name) || capture.length >= 15) continue
    seen.add(name)
    capture.push({ name, description: label })
  }
  return {
    ...base,
    greeting: d.greeting.trim() || base.greeting,
    instructions: buildInstructions(d, ctx),
    language: d.language,
    auto_detect_language: d.switchToCaller,
    voice: d.voice,
    pace: d.pace,
    max_call_seconds: d.maxCallSeconds,
    idle_timeout_secs: d.idleTimeoutSecs,
    end_call_enabled: d.endCallEnabled,
    goodbye_message: d.goodbye.trim() || base.goodbye_message,
    nudge_message: d.nudge.trim() || base.nudge_message,
    repeat_message: d.repeat.trim() || base.repeat_message,
    capture_fields: capture,
    profile,
  }
}

export function isDraft(a: Agent): boolean {
  return a.config.profile?.status === 'draft'
}

/** True when the text has letters but none from an Indic script, i.e. it is still English. */
export function looksEnglish(text: string): boolean {
  return /[A-Za-z]/.test(text) && !/[\u0900-\u0DFF]/.test(text)
}
