import { useEffect, useState, type ReactNode } from 'react'
import type { Navigate } from '@/app/routes'
import { Icon } from '@/components/Icon'
import { CardGridSkeleton, Loading, Skeleton } from '@/components/Skeleton'
import { Badge, EmptyState, PageHead, Spinner } from '@/components/ui'
import {
  api,
  type Client,
  type CustomTool,
  type IncomingWebhook,
  type Integration,
  type IntegrationCard,
  type IntegrationProvider,
  type OutgoingWebhook,
  type WebhookList,
} from '@/lib/api'
import { timeAgo } from '@/lib/format'
import { ActivityModal } from './ActivityModal'
import { BitrixConnectModal } from './BitrixConnectModal'
import { BitrixSettingsModal } from './BitrixSettingsModal'
import { CalendarSettingsModal } from './CalendarSettingsModal'
import { CalendlySettingsModal } from './CalendlySettingsModal'
import { HubSpotSettingsModal } from './HubSpotSettingsModal'
import { HubSpotTokenModal } from './HubSpotTokenModal'
import { SalesforceSettingsModal } from './SalesforceSettingsModal'
import { SheetsSettingsModal } from './SheetsSettingsModal'
import { SlackSettingsModal } from './SlackSettingsModal'
import { ZohoSettingsModal } from './ZohoSettingsModal'
import { IncomingModal } from './custom/IncomingModal'
import { OutgoingModal } from './custom/OutgoingModal'
import { ToolModal } from './custom/ToolModal'
import { ToolsModal } from './custom/ToolsModal'
import { WebhooksModal, type WebhookTab } from './custom/WebhooksModal'

type Key = IntegrationProvider

// Logos in frontend/public/brands: official Google, Zoho, Calendly, HubSpot, Salesforce and Slack marks; a simple Bitrix24-blue "24" mark.
const BRAND: Record<Key, { name: string; logo: string; wide?: boolean; kind: string; what: string; does: [string, string] }> = {
  zoho_crm: {
    name: 'Zoho CRM',
    logo: '/brands/zoho.svg',
    wide: true,
    kind: 'CRM',
    what: 'Bring in leads from Zoho CRM and update them after every call.',
    does: ['New Zoho leads arrive on your Leads page within minutes', 'Lead status, a call summary and captured details go back to Zoho'],
  },
  hubspot: {
    name: 'HubSpot',
    logo: '/brands/hubspot.svg',
    kind: 'CRM',
    what: 'Bring in HubSpot contacts and log every call on their timeline.',
    does: ['New contacts, or one list, arrive on your Leads page within minutes', 'Calls, Lead status, tasks and deals go back to HubSpot'],
  },
  salesforce: {
    name: 'Salesforce',
    logo: '/brands/salesforce.svg',
    kind: 'CRM',
    what: 'Bring in Salesforce leads and log every call as an activity.',
    does: ['New leads, or one campaign’s members, arrive on your Leads page within minutes', 'Calls, Lead Status and follow-up tasks go back to Salesforce'],
  },
  bitrix24: {
    name: 'Bitrix24',
    logo: '/brands/bitrix24.svg',
    kind: 'CRM',
    what: 'Bring in Bitrix24 leads or deals and log every call on the record.',
    does: ['New leads, or deals in one pipeline, arrive on your Leads page within minutes', 'Status or stage, a timeline comment, the call log and follow-ups go back to Bitrix24'],
  },
  google_sheets: {
    name: 'Google Sheets',
    logo: '/brands/google-sheets.svg',
    kind: 'Spreadsheet',
    what: 'Use a Google Sheet as your lead list.',
    does: ['Rows added to the sheet arrive as new leads', 'Each row gets the call status and summary written back'],
  },
  google_calendar: {
    name: 'Google Calendar',
    logo: '/brands/google-calendar.svg',
    kind: 'Calendar',
    what: 'Let your agents book appointments during calls.',
    does: ['Agents check your free times on the call', 'Bookings land in your calendar with the caller’s details'],
  },
  calendly: {
    name: 'Calendly',
    logo: '/brands/calendly.svg',
    kind: 'Scheduling',
    what: 'Let your agents book callers into your Calendly.',
    does: ['Agents offer your free Calendly times on the call', 'Calendly sends the caller the invite and reminders'],
  },
  slack: {
    name: 'Slack',
    logo: '/brands/slack.svg',
    kind: 'Team chat',
    what: 'Get every call’s summary in Slack, and act on hot leads from there.',
    does: ['Call summaries, hot-lead alerts, campaign updates and a daily summary in your channels', 'Call back or mark do not call from Slack, and use /voicepilot for stats and lookups'],
  },
}

const GROUPS: { title: string; text: string; items: Key[] }[] = [
  { title: 'CRM', text: 'Bring your leads in and keep your CRM up to date after every call.', items: ['zoho_crm', 'hubspot', 'salesforce', 'bitrix24'] },
  { title: 'Sheets and scheduling', text: 'Use a sheet as your lead list, and let agents book meetings during calls.', items: ['google_sheets', 'google_calendar', 'calendly'] },
  { title: 'Team chat', text: 'Keep your team in the loop on every call, and follow up without leaving Slack.', items: ['slack'] },
]

const SOON: Key[] = [] // cards for integrations that are announced but not built yet
const BOOKING: IntegrationProvider[] = ['google_calendar', 'calendly'] // nothing to import
const NO_IMPORT: IntegrationProvider[] = [...BOOKING, 'slack']

/** What a connected integration is doing right now, as label/value rows (and whether it needs setup). */
function facts(i: Integration): { rows: [string, string][]; setup?: string } {
  const s = i.settings as Record<string, unknown>
  const rows: [string, string][] = [['Account', i.account || '–']]
  if (i.provider === 'google_calendar') {
    const cal = String(s.calendar_id ?? 'primary')
    rows.push(['Books into', `${cal === 'primary' ? 'Main calendar' : cal} · ${s.duration_minutes ?? 30} min`])
    return { rows }
  }
  if (i.provider === 'calendly') {
    if (!s.event_type) return { rows, setup: 'Open Settings and choose the event type agents book callers into.' }
    rows.push(['Books', `${String(s.event_type_name ?? 'Event')} · ${s.duration ?? '–'} min`])
    return { rows }
  }
  if (i.provider === 'slack') {
    if (!s.channel) return { rows, setup: 'Open Settings and choose the channel VoicePilot posts to.' }
    rows.push(['Posts to', `#${String(s.channel_name || s.channel)}`])
    const extras = [s.post_answered !== false && 'call summaries', s.campaign_updates !== false && 'campaigns', s.digest === true && `daily at ${String(s.digest_time ?? '19:00')}`].filter(Boolean)
    rows.push(['Sends', extras.join(', ') || 'Nothing (turned off in Settings)'])
    return { rows }
  }
  if (i.provider === 'google_sheets' && !s.spreadsheet_id) {
    return { rows, setup: 'Choose your sheet in Settings to start importing leads.' }
  }
  if (i.provider === 'google_sheets') rows.push(['Tab', String(s.tab ?? '–')])
  if (i.provider === 'hubspot') {
    rows.push(['Connection', s.auth === 'token' ? 'Private app token' : 'HubSpot sign-in'])
    if (s.source === 'list' && !s.list_id) return { rows, setup: 'Choose the HubSpot list to import in Settings.' }
    rows.push(['Imports', s.source === 'list' ? `List: ${String(s.list_name || s.list_id)}` : 'All contacts'])
  }
  if (i.provider === 'bitrix24') {
    rows.push(['Connection', `Inbound webhook${s.user_name ? ` · ${String(s.user_name)}` : ''}`])
    rows.push(['Imports', s.source === 'deals' ? `Deals: ${String(s.category_name || 'General')}` : 'Leads'])
  }
  if (i.provider === 'salesforce') {
    if (s.source === 'campaign' && !s.campaign_id) return { rows, setup: 'Choose the Salesforce campaign to import in Settings.' }
    rows.push(['Imports', s.source === 'campaign' ? `Campaign: ${String(s.campaign_name || s.campaign_id)}` : 'All open leads'])
  }
  if (!i.last_sync_at) {
    rows.push(['Leads', 'First import in progress…'])
  } else {
    const r = i.last_sync_result
    rows.push(['Last check', `${timeAgo(i.last_sync_at)}${r.added ? ` · ${r.added} added${r.new ? `, ${r.new} to call` : ''}` : ''}`])
  }
  return { rows }
}

/** Scopes a HubSpot private app token lacks (deals): connected, but that part won't work. */
const missingScopes = (i: Integration): string[] => {
  const m = (i.settings as Record<string, unknown>).missing_scopes
  return Array.isArray(m) ? m.map(String) : []
}

const scopeEffects = (scopes: string[]): string => {
  const parts = [
    scopes.some((x) => x.includes('deals')) && 'creating deals',
    scopes.includes('crm.lists.read') && 'importing a list',
    scopes.includes('crm.schemas.contacts.write') && 'the VoicePilot contact properties',
  ].filter(Boolean)
  return parts.join(', ') || 'some features'
}

const latest = (dates: (string | null)[]) => dates.filter((d): d is string => !!d).sort().at(-1) ?? null
const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`

type Editing = { kind: 'tool'; tool: CustomTool | null } | { kind: 'incoming'; hook: IncomingWebhook | null } | { kind: 'outgoing'; hook: OutgoingWebhook | null }

/** The Custom tools card: the client's own APIs that agents call during calls. */
function ToolsCard({ client, tools, onManage, onAdd }: { client: Client; tools: CustomTool[] | null; onManage: () => void; onAdd: () => void }) {
  const on = tools?.filter((t) => t.enabled) ?? []
  const failing = on.filter((t) => t.last_status === 'error')
  const agents = client.agents.filter((a) => on.some((t) => t.all_agents || t.agent_ids.includes(a.id))).length
  const used = latest(on.map((t) => t.last_used_at))
  const state = !tools?.length ? 'off' : failing.length ? 'attention' : 'connected'
  return (
    <article className={`int-card ${state}`}>
      <header className="int-head">
        <span className="int-logo icon">
          <Icon name="wrench" size={24} />
        </span>
        <div className="int-title">
          <h3>Custom tools</h3>
          <span>Your own APIs</span>
        </div>
        {state === 'connected' && (
          <Badge tone="green" dot>
            {on.length} on
          </Badge>
        )}
        {state === 'attention' && (
          <Badge tone="red" dot>
            Needs attention
          </Badge>
        )}
      </header>
      <p className="int-desc">Let agents look things up or make changes in your systems during a call, like an order’s status or a booking.</p>
      <div className="int-body">
        {tools?.length ? (
          <>
            <dl className="int-facts">
              <div>
                <dt>Tools</dt>
                <dd>
                  {plural(on.length, 'tool')} on{tools.length > on.length ? `, ${tools.length - on.length} off` : ''}
                </dd>
              </div>
              <div>
                <dt>Used by</dt>
                <dd>{on.some((t) => t.all_agents) ? 'All agents' : plural(agents, 'agent')}</dd>
              </div>
              <div>
                <dt>Last used</dt>
                <dd>{used ? timeAgo(used) : 'Not used on a call yet'}</dd>
              </div>
            </dl>
            {failing.length > 0 && (
              <p className="int-note tone-red">
                {failing.length === 1 ? (
                  <>
                    <code>{failing[0].name}</code> didn’t work last time: {failing[0].last_error || 'open it to see why.'}
                  </>
                ) : (
                  `${failing.length} tools didn’t work last time. Open Manage to see why.`
                )}
              </p>
            )}
          </>
        ) : (
          <ul className="int-does">
            <li>
              <Icon name="check" size={14} />
              Point a tool at any web API, with the details the agent should collect
            </li>
            <li>
              <Icon name="check" size={14} />
              Choose which agents can use it, and try it before a call does
            </li>
          </ul>
        )}
      </div>
      <footer className="int-foot">
        {tools?.length ? (
          <>
            <button className="btn btn-secondary btn-sm" onClick={onManage}>
              <Icon name="settings" size={14} /> Manage
            </button>
            <button className="btn btn-ghost btn-sm" onClick={onAdd}>
              <Icon name="plus" size={14} /> Add a tool
            </button>
          </>
        ) : (
          <button className="btn btn-primary" disabled={!tools} onClick={onAdd}>
            <Icon name="plus" size={15} /> Add a tool
          </button>
        )}
      </footer>
    </article>
  )
}

/** The Webhooks card: URLs that bring leads in, and URLs VoicePilot sends call events to. */
function WebhooksCard({ list, onManage, onAdd }: { list: WebhookList | null; onManage: (tab: WebhookTab) => void; onAdd: (tab: WebhookTab) => void }) {
  const incoming = list?.incoming ?? []
  const outgoing = list?.outgoing ?? []
  const any = incoming.length + outgoing.length > 0
  const failingOut = outgoing.filter((h) => h.enabled && h.last_status === 'error')
  const failingIn = incoming.filter((h) => h.enabled && !!h.last_error)
  const state = !any ? 'off' : failingOut.length || failingIn.length ? 'attention' : 'connected'
  const sent = latest(outgoing.map((h) => h.last_delivery_at))
  const leads = incoming.reduce((n, h) => n + h.leads_added, 0)
  return (
    <article className={`int-card ${state}`}>
      <header className="int-head">
        <span className="int-logo icon">
          <Icon name="zap" size={24} />
        </span>
        <div className="int-title">
          <h3>Webhooks</h3>
          <span>Zapier, Make, n8n or your server</span>
        </div>
        {state === 'connected' && (
          <Badge tone="green" dot>
            Connected
          </Badge>
        )}
        {state === 'attention' && (
          <Badge tone="red" dot>
            Needs attention
          </Badge>
        )}
      </header>
      <p className="int-desc">Bring leads in from any form or app, and send every call’s result to any app.</p>
      <div className="int-body">
        {any ? (
          <>
            <dl className="int-facts">
              <div>
                <dt>Leads in</dt>
                <dd>{incoming.length ? `${plural(incoming.length, 'URL')} · ${plural(leads, 'lead')} added` : 'Not set up'}</dd>
              </div>
              <div>
                <dt>Events out</dt>
                <dd>{outgoing.length ? `${plural(outgoing.length, 'URL')}${sent ? ` · sent ${timeAgo(sent)}` : ' · nothing sent yet'}` : 'Not set up'}</dd>
              </div>
            </dl>
            {failingOut.length > 0 && (
              <p className="int-note tone-red">
                {failingOut[0].name}: {failingOut[0].last_error || 'events aren’t being delivered.'} We keep retrying for about 10 hours.
              </p>
            )}
            {failingOut.length === 0 && failingIn.length > 0 && (
              <p className="int-note tone-amber">
                {failingIn[0].name}: the last request was refused. {failingIn[0].last_error}
              </p>
            )}
          </>
        ) : (
          <ul className="int-does">
            <li>
              <Icon name="check" size={14} />
              Leads in: a private URL your forms or apps post new leads to
            </li>
            <li>
              <Icon name="check" size={14} />
              Events out: finished calls, missed calls and bookings sent to your URL, signed
            </li>
          </ul>
        )}
      </div>
      <footer className="int-foot">
        {any ? (
          <button className="btn btn-secondary btn-sm" onClick={() => onManage(failingOut.length || !incoming.length ? 'outgoing' : 'incoming')}>
            <Icon name="settings" size={14} /> Manage
          </button>
        ) : (
          <>
            <button className="btn btn-primary btn-sm" disabled={!list} onClick={() => onAdd('incoming')}>
              <Icon name="inbound" size={14} /> Leads in
            </button>
            <button className="btn btn-secondary btn-sm" disabled={!list} onClick={() => onAdd('outgoing')}>
              <Icon name="outbound" size={14} /> Events out
            </button>
          </>
        )}
      </footer>
    </article>
  )
}

/** Client portal: connect Zoho CRM, HubSpot, Salesforce, Bitrix24, Google Sheets, Google Calendar, Calendly and Slack, or any app with custom tools and webhooks. */
export function IntegrationsPage({
  clients,
  notice,
  navigate,
  onToolsChanged,
}: {
  clients: Client[]
  notice?: { ok: boolean; text: string }
  navigate: Navigate
  onToolsChanged?: () => void // the agents' tool badges come with the client list
}) {
  const client = clients[0] // client logins only: their own client
  const [cards, setCards] = useState<IntegrationCard[] | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')
  const [open, setOpen] = useState<{ kind: 'settings' | 'activity'; integration: Integration } | null>(null)
  const [pasting, setPasting] = useState<'new' | 'renew' | null>(null) // HubSpot access token modal
  const [bitrix, setBitrix] = useState<'new' | 'renew' | null>(null) // Bitrix24 webhook URL modal
  const [banner, setBanner] = useState(notice)
  const [tools, setTools] = useState<CustomTool[] | null>(null)
  const [hooks, setHooks] = useState<WebhookList | null>(null)
  const [list, setList] = useState<'tools' | 'webhooks' | null>(null) // the Manage list behind an editor
  const [hookTab, setHookTab] = useState<WebhookTab>('incoming')
  const [editing, setEditing] = useState<Editing | null>(null)
  const [tick, setTick] = useState(0)
  const reload = () => setTick((n) => n + 1)
  const clientId = client?.id

  useEffect(() => {
    if (!clientId) return
    let cancelled = false
    const fail = (e: unknown) => !cancelled && setError(e instanceof Error ? e.message : String(e))
    const load = () => {
      api
        .integrations(clientId)
        .then((r) => {
          if (cancelled) return
          setCards(r)
          setError('')
        })
        .catch(fail)
      api
        .customTools(clientId)
        .then((r) => !cancelled && setTools(r))
        .catch(fail)
      api
        .webhooks(clientId)
        .then((r) => !cancelled && setHooks(r))
        .catch(fail)
    }
    load()
    const t = setInterval(load, 15000) // first import after connecting, sync status
    return () => {
      cancelled = true
      clearInterval(t)
    }
  }, [clientId, tick])

  useEffect(() => {
    // Back from a sign-in: show the result once, and tidy the address bar.
    if (notice) navigate({ page: 'integrations' }, { replace: true })
  }, [notice, navigate])

  const run = async (key: string, fn: () => Promise<unknown>) => {
    setBusy(key)
    setError('')
    try {
      await fn()
      reload()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy('')
    }
  }

  const connect = (provider: IntegrationProvider) =>
    run(`connect-${provider}`, async () => {
      const { url } = await api.connectIntegration(provider, client!.id)
      window.location.assign(url)
    })

  const disconnect = (i: Integration) => {
    const token = i.provider === 'hubspot' && (i.settings as Record<string, unknown>).auth === 'token'
    const extra = token ? '\n\nThe access token keeps working until you also delete the VoicePilot private app in HubSpot.' : ''
    const what =
      i.provider === 'slack'
        ? 'Disconnect Slack? VoicePilot is removed from your Slack workspace and stops posting there.'
        : i.provider === 'bitrix24'
          ? 'Disconnect Bitrix24? Leads already imported stay; nothing more is imported or written back.\n\nThe webhook keeps working until you also delete it in Bitrix24 (Developer resources → Integrations).'
          : `Disconnect ${BRAND[i.provider].name}? Leads already imported stay; nothing more is imported or written back.${extra}`
    if (!confirm(what)) return
    setOpen(null)
    void run(`off-${i.id}`, () => api.disconnectIntegration(i.id))
  }

  if (!client) return null

  const connected = (p: IntegrationProvider) => cards?.some((c) => c.provider === p && c.integration?.status === 'connected') ?? false

  const card = (key: Key): ReactNode => {
    const brand = BRAND[key]
    const soon = SOON.includes(key)
    const data = soon ? undefined : cards?.find((c) => c.provider === key)
    const i = data?.integration ?? null
    const broken = i?.status === 'error'
    const info = i && !broken ? facts(i) : null
    const state = soon ? 'soon' : broken ? 'attention' : i ? (info?.setup ? 'setup' : 'connected') : 'off'

    return (
      <article key={key} className={`int-card ${state}`}>
        <header className="int-head">
          <span className={`int-logo${brand.wide ? ' wide' : ''}`}>
            <img src={brand.logo} alt="" />
          </span>
          <div className="int-title">
            <h3>{brand.name}</h3>
            <span>{brand.kind}</span>
          </div>
          {state === 'connected' && (
            <Badge tone="green" dot>
              Connected
            </Badge>
          )}
          {state === 'setup' && (
            <Badge tone="amber" dot>
              Finish setup
            </Badge>
          )}
          {state === 'attention' && (
            <Badge tone="red" dot>
              Needs attention
            </Badge>
          )}
          {state === 'soon' && <Badge tone="gray">Coming soon</Badge>}
        </header>

        <p className="int-desc">{brand.what}</p>

        <div className="int-body">
          {info ? (
            <>
              <dl className="int-facts">
                {info.rows.map(([k, v]) => (
                  <div key={k}>
                    <dt>{k}</dt>
                    <dd title={v}>{v}</dd>
                  </div>
                ))}
              </dl>
              {info.setup && <p className="int-note tone-amber">{info.setup}</p>}
              {i?.provider === 'bitrix24' && missingScopes(i).includes('telephony') && (
                <p className="int-note tone-amber">
                  The webhook has no Telephony permission, so calls aren't added to the Bitrix24 call log. Tick it on the webhook in Bitrix24, then{' '}
                  <button type="button" className="link-button" onClick={() => setBitrix('renew')}>
                    paste the webhook again
                  </button>
                  .
                </p>
              )}
              {i?.provider === 'hubspot' && missingScopes(i).length > 0 && (
                <p className="int-note tone-amber">
                  The private app is missing {missingScopes(i).join(', ')}, so {scopeEffects(missingScopes(i))} won't work. Tick them on its Scopes tab in HubSpot, then{' '}
                  <button type="button" className="link-button" onClick={() => setPasting('renew')}>
                    paste the token again
                  </button>
                  .
                </p>
              )}
              {i?.last_error && <p className="int-note tone-red">{i.last_error}</p>}
            </>
          ) : broken ? (
            <p className="int-note tone-red">{i?.last_error || 'The connection stopped working. Connect again.'}</p>
          ) : (
            <ul className="int-does">
              {brand.does.map((d) => (
                <li key={d}>
                  <Icon name="check" size={14} />
                  {d}
                </li>
              ))}
            </ul>
          )}
        </div>

        <footer className={`int-foot${!soon && !i && data?.token ? ' stack' : ''}`}>
          {soon ? (
            <span className="muted small">We're adding this next.</span>
          ) : !i && data?.webhook ? (
            <button className="btn btn-primary" disabled={!!busy} onClick={() => setBitrix('new')}>
              <Icon name="link" size={15} /> Connect with a webhook URL
            </button>
          ) : !i && data?.token ? (
            <>
              {data.available && (
                <button className="btn btn-primary" disabled={!!busy} onClick={() => void connect(key as IntegrationProvider)}>
                  {busy === `connect-${key}` ? <Spinner /> : <Icon name="link" size={15} />} Connect {brand.name}
                </button>
              )}
              <button className={`btn ${data.available ? 'btn-ghost btn-sm' : 'btn-primary'}`} disabled={!!busy} onClick={() => setPasting('new')}>
                <Icon name="lock" size={data.available ? 14 : 15} /> {data.available ? 'Or use a private app access token' : `Connect ${brand.name} with an access token`}
              </button>
            </>
          ) : !i ? (
            data?.available ? (
              <button className="btn btn-primary" disabled={!!busy} onClick={() => void connect(key as IntegrationProvider)}>
                {busy === `connect-${key}` ? <Spinner /> : <Icon name="link" size={15} />} Connect {brand.name}
              </button>
            ) : (
              <span className="muted small">Not set up on this server yet. Ask your administrator.</span>
            )
          ) : broken ? (
            <>
              {data?.webhook ? (
                <button className="btn btn-primary btn-sm" disabled={!!busy} onClick={() => setBitrix('renew')}>
                  <Icon name="link" size={14} /> Paste a new webhook URL
                </button>
              ) : data?.token && ((i.settings as Record<string, unknown>).auth === 'token' || !data.available) ? (
                <button className="btn btn-primary btn-sm" disabled={!!busy} onClick={() => setPasting('renew')}>
                  <Icon name="lock" size={14} /> Paste a new token
                </button>
              ) : (
                <button className="btn btn-primary btn-sm" disabled={!!busy || !data?.available} onClick={() => void connect(i.provider)}>
                  <Icon name="link" size={14} /> Connect again
                </button>
              )}
              <button className="btn btn-ghost btn-sm" onClick={() => disconnect(i)}>
                Disconnect
              </button>
            </>
          ) : (
            <>
              <button className={`btn btn-sm ${info?.setup ? 'btn-primary' : 'btn-secondary'}`} onClick={() => setOpen({ kind: 'settings', integration: i })}>
                <Icon name="settings" size={14} /> Settings
              </button>
              {!NO_IMPORT.includes(i.provider) && (
                <button className="btn btn-ghost btn-sm" disabled={!!busy || !!info?.setup} onClick={() => void run(`sync-${i.id}`, () => api.syncIntegration(i.id))}>
                  {busy === `sync-${i.id}` ? <Spinner /> : <Icon name="refresh" size={14} />} Sync now
                </button>
              )}
              {!BOOKING.includes(i.provider) && (
                <button className="btn btn-ghost btn-sm" onClick={() => setOpen({ kind: 'activity', integration: i })}>
                  <Icon name="history" size={14} /> Activity
                </button>
              )}
            </>
          )}
        </footer>
      </article>
    )
  }

  return (
    <>
      <PageHead
        eyebrow="Connect"
        title="Integrations"
        description="Connect the tools you already use. Leads flow in from your CRM or sheet, results flow back after every call, and agents can book into your calendar. For any other app, use custom tools and webhooks."
      />

      {banner && (
        <div className={`banner ${banner.ok ? 'tone-green' : 'tone-red'}`}>
          <Icon name={banner.ok ? 'check' : 'alert'} />
          <span className="grow">
            {banner.ok ? `${BRAND[banner.text as Key]?.name ?? banner.text} is connected. Open Settings to choose how it works.` : banner.text}
          </span>
          <button className="btn btn-ghost btn-sm btn-icon" onClick={() => setBanner(undefined)} aria-label="Dismiss">
            <Icon name="x" size={14} />
          </button>
        </div>
      )}
      {error && (
        <div className="banner tone-red">
          <Icon name="alert" /> <span className="grow">{error}</span>
        </div>
      )}

      {!cards ? (
        <Loading label="Loading integrations">
          {[3, 3].map((count, i) => (
            <section key={i} className="int-group">
              <div className="int-group-head">
                <Skeleton w={130} h={15} />
                <Skeleton w={280} h={11} />
              </div>
              <CardGridSkeleton count={count} gridClass="int-grid" cardClass="int-card" lines={3} label="" />
            </section>
          ))}
        </Loading>
      ) : (
        GROUPS.map((g) => (
          <section key={g.title} className="int-group">
            <div className="int-group-head">
              <h2>{g.title}</h2>
              <p>{g.text}</p>
            </div>
            <div className="int-grid">{g.items.map(card)}</div>
          </section>
        ))
      )}

      {cards && (
        <section className="int-group">
          <div className="int-group-head">
            <h2>Any other app</h2>
            <p>Connect your own systems: give agents tools that call your APIs, and move leads and call results with webhooks.</p>
          </div>
          <div className="int-grid">
            <ToolsCard client={client} tools={tools} onManage={() => setList('tools')} onAdd={() => setEditing({ kind: 'tool', tool: null })} />
            <WebhooksCard
              list={hooks}
              onManage={(tab) => {
                setHookTab(tab)
                setList('webhooks')
              }}
              onAdd={(tab) => {
                setHookTab(tab)
                setEditing(tab === 'incoming' ? { kind: 'incoming', hook: null } : { kind: 'outgoing', hook: null })
              }}
            />
          </div>
        </section>
      )}

      {cards && cards.every((c) => !c.available && !c.token && !c.webhook) && (
        <div className="card">
          <EmptyState icon="link" tone="gray" title="App sign-ins aren't set up on this server yet">
            Your administrator needs to add the Zoho, HubSpot, Salesforce, Google, Calendly and Slack app keys to the server first. Custom tools and webhooks work without them.
          </EmptyState>
        </div>
      )}

      {pasting && (
        <HubSpotTokenModal
          clientId={client.id}
          renewing={pasting === 'renew'}
          onClose={() => setPasting(null)}
          onConnected={() => {
            setPasting(null)
            setBanner({ ok: true, text: 'hubspot' })
            reload()
          }}
        />
      )}
      {bitrix && (
        <BitrixConnectModal
          clientId={client.id}
          renewing={bitrix === 'renew'}
          onClose={() => setBitrix(null)}
          onConnected={() => {
            setBitrix(null)
            setOpen(null)
            setBanner({ ok: true, text: 'bitrix24' })
            reload()
          }}
        />
      )}
      {open?.kind === 'settings' && open.integration.provider === 'bitrix24' && (
        <BitrixSettingsModal
          integration={open.integration}
          client={client}
          onClose={() => setOpen(null)}
          onSaved={reload}
          onDisconnect={() => disconnect(open.integration)}
          onNewWebhook={() => setBitrix('renew')}
        />
      )}
      {list === 'tools' && tools && <ToolsModal client={client} tools={tools} onClose={() => setList(null)} onOpen={(tool) => setEditing({ kind: 'tool', tool })} />}
      {list === 'webhooks' && hooks && (
        <WebhooksModal
          client={client}
          list={hooks}
          tab={hookTab}
          onTab={setHookTab}
          onClose={() => setList(null)}
          onOpenIncoming={(hook) => setEditing({ kind: 'incoming', hook })}
          onOpenOutgoing={(hook) => setEditing({ kind: 'outgoing', hook })}
        />
      )}
      {editing?.kind === 'tool' && (
        <ToolModal
          client={client}
          tool={editing.tool}
          onClose={() => setEditing(null)}
          onSaved={() => {
            reload()
            onToolsChanged?.()
          }}
        />
      )}
      {editing?.kind === 'incoming' && <IncomingModal clientId={client.id} hook={editing.hook} onClose={() => setEditing(null)} onSaved={reload} />}
      {editing?.kind === 'outgoing' && hooks && (
        <OutgoingModal
          client={client}
          hook={editing.hook}
          events={hooks.events}
          defaultEvents={hooks.default_events}
          onClose={() => setEditing(null)}
          onSaved={reload}
        />
      )}
      {open?.kind === 'activity' && <ActivityModal integration={open.integration} onClose={() => setOpen(null)} />}
      {open?.kind === 'settings' && open.integration.provider === 'zoho_crm' && (
        <ZohoSettingsModal integration={open.integration} client={client} onClose={() => setOpen(null)} onSaved={reload} onDisconnect={() => disconnect(open.integration)} />
      )}
      {open?.kind === 'settings' && open.integration.provider === 'hubspot' && (
        <HubSpotSettingsModal integration={open.integration} client={client} onClose={() => setOpen(null)} onSaved={reload} onDisconnect={() => disconnect(open.integration)} />
      )}
      {open?.kind === 'settings' && open.integration.provider === 'salesforce' && (
        <SalesforceSettingsModal integration={open.integration} client={client} onClose={() => setOpen(null)} onSaved={reload} onDisconnect={() => disconnect(open.integration)} />
      )}
      {open?.kind === 'settings' && open.integration.provider === 'slack' && (
        <SlackSettingsModal integration={open.integration} client={client} onClose={() => setOpen(null)} onSaved={reload} onDisconnect={() => disconnect(open.integration)} />
      )}
      {open?.kind === 'settings' && open.integration.provider === 'google_sheets' && (
        <SheetsSettingsModal integration={open.integration} onClose={() => setOpen(null)} onSaved={reload} onDisconnect={() => disconnect(open.integration)} />
      )}
      {open?.kind === 'settings' && open.integration.provider === 'google_calendar' && (
        <CalendarSettingsModal
          integration={open.integration}
          client={client}
          calendlyToo={connected('calendly')}
          onClose={() => setOpen(null)}
          onSaved={reload}
          onDisconnect={() => disconnect(open.integration)}
        />
      )}
      {open?.kind === 'settings' && open.integration.provider === 'calendly' && (
        <CalendlySettingsModal
          integration={open.integration}
          client={client}
          googleToo={connected('google_calendar')}
          onClose={() => setOpen(null)}
          onSaved={reload}
          onDisconnect={() => disconnect(open.integration)}
        />
      )}
    </>
  )
}
