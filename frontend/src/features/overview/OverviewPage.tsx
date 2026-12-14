/**
 * The client portal's dashboard, laid out like the VoicePilot business Overview (EverydayView):
 * hero, "At a glance" tiles, calls per day + leads, campaigns + agents, recent calls.
 * Every number comes from this client's own calls, leads and campaigns (useOverviewData).
 * The administrator's dashboard is AdminOverviewPage.
 */
import { useMemo, useState, type MouseEvent, type ReactNode } from 'react'
import { hashFor, type Navigate, type View } from '@/app/routes'
import { useSession } from '@/app/session'
import type { Agent, CallSession, Campaign, CampaignStatus, Catalog, Client, Health, Lead, LeadOutcome } from '@/lib/api'
import { greeting, parseDate } from '@/lib/format'
import { leadName, progressOf } from '@/lib/leads'
import { Badge, buttonClassName, Card, cx, ErrorBlock, Skeleton, SkeletonBlock, StatusBadge, Table } from '@/vp/components'
import { Icon } from '@/vp/icons'
import { initials } from '@/vp/initials'
import type { Tone } from '@/vp/statuses'
import { CallsChart } from './CallsChart'
import {
  agentDirection,
  callDay,
  callsPerDay,
  dayKey,
  formatCallLength,
  formatCount,
  formatLongDate,
  formatAgo,
  formatPhone,
  formatWhen,
  heroSentence,
  isAnswered,
  isDraft,
  isOutgoing,
  plural,
  startOfDay,
} from './derive'
import { Hero } from './Hero'
import { Tile, TileRow } from './Tiles'
import { useOverviewData, type OverviewData } from './useOverviewData'
import s from './overview.module.css'

const CHART_DAYS = 14
const RECENT_CALLS = 6

/* ------------------------------------------------------------------ */
/* Links: real anchors (open in a new tab works), plain clicks navigate */
/* ------------------------------------------------------------------ */

function Go({ to, navigate, className, label, children }: { to: View; navigate: Navigate; className?: string; label?: string; children: ReactNode }) {
  const onClick = (e: MouseEvent<HTMLAnchorElement>) => {
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
    e.preventDefault()
    navigate(to)
  }
  return (
    <a href={hashFor(to)} className={className} onClick={onClick} aria-label={label}>
      {children}
    </a>
  )
}

/* ------------------------------------------------------------------ */
/* Badges                                                              */
/* ------------------------------------------------------------------ */

const OUTCOME_BADGE: Record<LeadOutcome, { label: string; tone: Tone }> = {
  interested: { label: 'Interested', tone: 'hot' },
  callback: { label: 'Call back', tone: 'warm' },
  not_interested: { label: 'Not interested', tone: 'cold' },
  no_decision: { label: 'No decision', tone: 'off' },
  wrong_number: { label: 'Wrong number', tone: 'warn' },
  do_not_call: { label: 'Do not call', tone: 'off' },
}

function OutcomeBadge({ outcome }: { outcome: LeadOutcome | '' | undefined }) {
  const def = outcome ? OUTCOME_BADGE[outcome] : undefined
  if (!def) return <span className={s.dash}>—</span>
  return (
    <Badge tone={def.tone} srPrefix="Lead">
      {def.label}
    </Badge>
  )
}

function CampaignBadge({ status }: { status: CampaignStatus }) {
  if (status === 'running') return <StatusBadge kind="campaign" status="running" />
  if (status === 'paused') return <StatusBadge kind="campaign" status="paused_by_person" />
  if (status === 'completed') return <StatusBadge kind="campaign" status="completed" />
  return (
    <Badge tone={status === 'scheduled' ? 'info' : 'off'} srPrefix="Campaign status">
      {status === 'scheduled' ? 'Scheduled' : 'Cancelled'}
    </Badge>
  )
}

function ResultBadge({ call }: { call: CallSession }) {
  switch (call.status) {
    case 'completed':
      return <StatusBadge kind="call" status="answered" />
    case 'no_answer':
      return <StatusBadge kind="call" status="no_answer" />
    case 'busy':
      return <StatusBadge kind="call" status="busy" />
    case 'failed':
      return <StatusBadge kind="call" status="failed" />
    case 'active':
      return <StatusBadge kind="call" status="live" />
    case 'dialing':
      return <StatusBadge kind="call" status="ringing" />
    default:
      return (
        <Badge tone="off" srPrefix="Call result">
          {call.status.replace(/_/g, ' ')}
        </Badge>
      )
  }
}

/* ------------------------------------------------------------------ */
/* Everything the page shows, worked out once per load                 */
/* ------------------------------------------------------------------ */

const CAMPAIGN_ORDER: Record<CampaignStatus, number> = { running: 0, paused: 1, scheduled: 2, completed: 3, cancelled: 4 }

function summarize(client: Client, data: OverviewData, now: Date) {
  const { calls, leads: leadList, campaigns } = data
  const todayKey = dayKey(now)
  const weekStart = startOfDay(now, -6)
  const inWeek = (c: CallSession) => parseDate(c.started_at) >= weekStart

  const answered = calls.filter(isAnswered)
  const answeredToday = answered.filter((c) => callDay(c) === todayKey)
  const finishedWeek = calls.filter((c) => (c.status === 'completed' || c.status === 'failed') && inWeek(c))
  const completedWeek = finishedWeek.filter((c) => c.status === 'completed').length
  const interestedToday = new Set(answeredToday.filter((c) => c.analysis?.outcome === 'interested').map((c) => c.lead_id || c.id)).size

  const leads = leadList.items
  const leadById = new Map(leads.map((l) => [l.id, l]))
  const outcome = (o: LeadOutcome) => leads.filter((l) => l.outcome === o).length
  // The newest call we have for each lead (calls arrive newest first, but don't rely on it).
  const lastCall = new Map<string, string>()
  for (const c of calls) {
    if (!c.lead_id) continue
    const prev = lastCall.get(c.lead_id)
    if (!prev || parseDate(c.started_at) > parseDate(prev)) lastCall.set(c.lead_id, c.started_at)
  }
  const leadLastAt = (l: Lead) => {
    const fromCalls = lastCall.get(l.id)
    const stored = l.last_called_at
    if (fromCalls && stored) return parseDate(fromCalls) > parseDate(stored) ? fromCalls : stored
    return fromCalls ?? stored ?? null
  }
  const callBackFirst = leads
    .filter((l) => l.outcome === 'interested' || l.outcome === 'callback')
    .map((l) => ({ lead: l, at: leadLastAt(l) }))
    .sort((a, b) => (b.at ? parseDate(b.at).getTime() : 0) - (a.at ? parseDate(a.at).getTime() : 0))
    .slice(0, 3)

  const running = campaigns.filter((c) => c.status === 'running')
  const paused = campaigns.filter((c) => c.status === 'paused')
  const active = [...running, ...paused]
  const biggest = [...active].sort((a, b) => b.total - a.total || CAMPAIGN_ORDER[a.status] - CAMPAIGN_ORDER[b.status])[0]
  const campaignRows = [...campaigns]
    .sort((a, b) => CAMPAIGN_ORDER[a.status] - CAMPAIGN_ORDER[b.status] || parseDate(b.created_at).getTime() - parseDate(a.created_at).getTime())
    .slice(0, 3)
  const campaignById = new Map(campaigns.map((c) => [c.id, c]))
  const outgoing = answered.filter(isOutgoing)
  const outgoingLabel = outgoing.every((c) => !!c.campaign_id) ? 'Campaign' : 'Outgoing'

  const liveAgents = client.agents.filter((a) => !isDraft(a)).length

  return {
    now,
    answeredToday,
    answeredWeek: answered.filter(inWeek).length,
    successPct: finishedWeek.length ? Math.round((completedWeek / finishedWeek.length) * 100) : null,
    interestedToday,
    days: callsPerDay(calls, CHART_DAYS, now),
    outgoingLabel,
    leads: {
      total: leadList.total,
      interested: outcome('interested'),
      callback: outcome('callback'),
      notInterested: outcome('not_interested'),
      notReached: (leadList.counts.no_answer ?? 0) + (leadList.counts.unreachable ?? 0),
      fresh: leadList.counts.new ?? 0,
      newToday: leads.filter((l) => dayKey(parseDate(l.created_at)) === todayKey).length,
      callBackFirst,
      byId: leadById,
    },
    campaigns: { all: campaigns, running, paused, active, biggest, rows: campaignRows, byId: campaignById },
    liveAgents,
    recent: calls.slice(0, RECENT_CALLS),
  }
}

type Summary = ReturnType<typeof summarize>

/* ------------------------------------------------------------------ */
/* Tiles                                                               */
/* ------------------------------------------------------------------ */

function Tiles({ sum, navigate }: { sum: Summary; navigate: Navigate }) {
  const big = sum.campaigns.biggest
  const bigProgress = big ? progressOf(big) : null
  const running = sum.campaigns.running.length
  return (
    <TileRow>
      <Tile
        testId="tile-calls"
        icon={<Icon name="phone" size={14} strokeWidth={2} />}
        label="Calls today"
        info="Answered calls today: incoming calls, campaign calls and browser test calls."
        value={formatCount(sum.answeredToday.length)}
        sub={`Last 7 days: ${formatCount(sum.answeredWeek)}`}
      />
      <Tile
        testId="tile-interested"
        icon={<Icon name="flame" size={14} strokeWidth={2} />}
        label="Interested leads"
        info="Leads whose last answered call ended with them interested."
        value={formatCount(sum.leads.interested)}
        sub={`${formatCount(sum.leads.newToday)} new today`}
      />
      <Tile
        testId="tile-campaigns"
        icon={<Icon name="campaigns" size={14} strokeWidth={2} />}
        label="Campaigns"
        info="Campaigns that are calling now, and how far the biggest one has got."
        value={running > 0 ? `${formatCount(running)} running` : '0'}
        sub={
          big && bigProgress ? (
            `${big.name}${big.status === 'paused' ? ' (paused)' : ''} · ${formatCount(bigProgress.finished)} of ${formatCount(big.total)} done`
          ) : (
            <>
              No campaign running ·{' '}
              <Go to={{ page: 'campaigns' }} navigate={navigate} className={s.link}>
                Start one
              </Go>
            </>
          )
        }
      />
      <Tile
        testId="tile-success"
        icon={<Icon name="checkSquare" size={14} strokeWidth={2} />}
        label="Successfully completed calls"
        info="Calls in the last 7 days that connected and finished without an error."
        value={sum.successPct == null ? '—' : `${formatCount(sum.successPct)}%`}
        sub="Of answered calls, last 7 days"
      />
    </TileRow>
  )
}

/* ------------------------------------------------------------------ */
/* Leads card                                                          */
/* ------------------------------------------------------------------ */

type LeadRowKey = 'interested' | 'callback' | 'notInterested' | 'notReached' | 'fresh'

const LEAD_ROWS: Array<{ key: LeadRowKey; label: string; cls: string }> = [
  { key: 'interested', label: 'Interested', cls: s['c-hot'] },
  { key: 'callback', label: 'Call back', cls: s['c-warm'] },
  { key: 'notInterested', label: 'Not interested', cls: s['c-cold'] },
  { key: 'notReached', label: 'Not reached', cls: s['c-notReached'] },
  { key: 'fresh', label: 'New', cls: s['c-new'] },
]

function LeadsCard({ sum, navigate }: { sum: Summary; navigate: Navigate }) {
  const c = sum.leads
  const max = Math.max(1, ...LEAD_ROWS.map((r) => c[r.key]))
  const toLeads: View = { page: 'leads' }
  return (
    <Card aria-label="Leads" className={s.leadsCard}>
      <div className={s.cardHead}>
        <div>
          <h2 className={s.h2}>Leads</h2>
          <p>Sorted from every answered call</p>
        </div>
        <Go to={toLeads} navigate={navigate} className={s.link}>
          All leads
        </Go>
      </div>
      <div className={s.leadRows}>
        {LEAD_ROWS.map((r) => (
          <div key={r.key} className={s.leadRow}>
            <span className={s.leadName}>
              <i className={r.cls} aria-hidden="true" />
              {r.label}
            </span>
            <span className={s.leadTrack} aria-hidden="true">
              <i className={r.cls} style={{ width: `${Math.round((c[r.key] / max) * 100)}%` }} />
            </span>
            <span className={s.leadCount}>{formatCount(c[r.key])}</span>
          </div>
        ))}
        <span className={s.muted} style={{ fontSize: 12 }} data-testid="leads-total">
          {plural(c.total, 'lead', 'leads')} in total · see them all on Leads
        </span>
      </div>
      {c.callBackFirst.length > 0 && (
        <>
          <span className={s.eyebrow}>Call back first</span>
          <div>
            {c.callBackFirst.map(({ lead, at }) => {
              const name = leadName(lead) || formatPhone(lead.phone)
              return (
                <Go key={lead.id} to={toLeads} navigate={navigate} className={s.personRow}>
                  <span className={lead.outcome === 'interested' ? s.avatarHot : s.avatarWarm} aria-hidden="true">
                    {initials(name) || '?'}
                  </span>
                  <span className={s.rowText}>
                    <span className={s.rowTitle}>{name}</span>
                    <span className={s.rowSub}>
                      {[lead.summary || formatPhone(lead.phone), at ? formatAgo(at, sum.now) : null].filter(Boolean).join(' · ')}
                    </span>
                  </span>
                  <OutcomeBadge outcome={lead.outcome} />
                </Go>
              )
            })}
          </div>
        </>
      )}
    </Card>
  )
}

/* ------------------------------------------------------------------ */
/* Campaigns card                                                      */
/* ------------------------------------------------------------------ */

function campaignsSubLine(sum: Summary): string {
  const { running, paused, active, all } = sum.campaigns
  if (active.length === 0) {
    const finished = all.filter((c) => c.status === 'completed').length
    return `No campaign running${finished ? ` · ${plural(finished, 'campaign', 'campaigns')} finished` : ''}`
  }
  const done = active.reduce((n, c) => n + progressOf(c).finished, 0)
  const total = active.reduce((n, c) => n + c.total, 0)
  const parts = [`${formatCount(running.length)} running`]
  if (paused.length) parts.push(`${formatCount(paused.length)} paused`)
  parts.push(`${formatCount(done)} of ${formatCount(total)} done`)
  return parts.join(' · ')
}

function campaignSub(c: Campaign, now: Date): string {
  const parts = [c.agent_name, c.line_number ? `from ${formatPhone(c.line_number)}` : '']
  if (c.always_on) parts.push('calls new leads as they arrive')
  if (c.status === 'running' && c.next_window_at) parts.push(`next calls ${formatWhen(c.next_window_at, now)}`)
  if (c.status === 'scheduled' && c.start_at) parts.push(`starts ${formatWhen(c.start_at, now)}`)
  return parts.filter(Boolean).join(' · ')
}

function CampaignsCard({ sum, navigate }: { sum: Summary; navigate: Navigate }) {
  if (sum.campaigns.all.length === 0) {
    return (
      <Card aria-label="Campaigns" className={cx(s.span2, s.leadsCard)}>
        <div className={s.cardHead}>
          <div>
            <h2 className={s.h2}>Campaigns</h2>
            <p>Calls your agent makes for you</p>
          </div>
        </div>
        <div className={s.emptyBox} data-testid="campaigns-empty">
          <span className={s.emptyIcon} aria-hidden="true">
            <Icon name="campaigns" size={20} />
          </span>
          <h3>No campaigns yet</h3>
          <p>A campaign is a list of people your agent calls for you. You pick who to call, when, and which agent calls.</p>
          <Go to={{ page: 'campaigns' }} navigate={navigate} className={buttonClassName('primary')}>
            <Icon name="plus" size={16} strokeWidth={2.2} />
            Create a campaign
          </Go>
        </div>
      </Card>
    )
  }
  return (
    <Card aria-label="Campaigns" className={cx(s.span2, s.listCard)}>
      <div className={s.cardHead}>
        <div>
          <h2 className={s.h2}>Campaigns</h2>
          <p>{campaignsSubLine(sum)}</p>
        </div>
        <Go to={{ page: 'campaigns' }} navigate={navigate} className={s.link}>
          All campaigns
        </Go>
      </div>
      {sum.campaigns.rows.map((c) => {
        const { finished, pct } = progressOf(c)
        const interested = c.stats.outcomes.interested ?? 0
        return (
          <Go key={c.id} to={{ page: 'campaigns', campaignId: c.id }} navigate={navigate} className={s.campaignRow}>
            <span className={s.rowText} style={{ gap: 3 }}>
              <span className={s.nameLine}>
                <span className={s.rowTitle}>{c.name}</span>
                <CampaignBadge status={c.status} />
              </span>
              <span className={s.rowSub}>{campaignSub(c, sum.now)}</span>
            </span>
            <span
              className={cx(s.progress, c.status === 'paused' && s.progressPaused, (c.status === 'completed' || c.status === 'cancelled') && s.progressDone)}
            >
              <span className={s.progressTrack} aria-hidden="true">
                <i style={{ width: `${pct}%` }} />
              </span>
              <span className={s.rowSub}>
                {formatCount(finished)} of {formatCount(c.total)} done
              </span>
            </span>
            <span className={cx(s.hot, interested === 0 && s.hotNone)}>{formatCount(interested)} interested</span>
          </Go>
        )
      })}
    </Card>
  )
}

/* ------------------------------------------------------------------ */
/* Agents card                                                         */
/* ------------------------------------------------------------------ */

function agentView(client: Client, agent: Agent): View {
  return isDraft(agent)
    ? { page: 'new', clientId: client.id, draftId: agent.id, step: 1 }
    : { page: 'agent', clientId: client.id, agentId: agent.id, tab: 'prompt' }
}

function AgentsCard({ client, sum, navigate }: { client: Client; sum: Summary; navigate: Navigate }) {
  return (
    <Card aria-label="Your agents" className={s.listCard}>
      <div className={s.cardHead}>
        <div>
          <h2 className={s.h2}>Your agents</h2>
        </div>
        <Go to={{ page: 'agents' }} navigate={navigate} className={s.link}>
          All agents
        </Go>
      </div>
      {client.agents.map((a) => {
        const draft = isDraft(a)
        const dir = agentDirection(a, client)
        const today = sum.answeredToday.filter((c) => c.agent_id === a.id).length
        return (
          <Go key={a.id} to={agentView(client, a)} navigate={navigate} className={s.agentRow}>
            <span className={cx(s.agentIcon, draft && s.agentIconDraft)} aria-hidden="true">
              <Icon name="agents" size={18} />
            </span>
            <span className={s.rowText}>
              <span className={s.rowTitle}>{a.name}</span>
              <span className={s.rowSub}>
                {dir === 'inbound' ? 'Answers calls' : dir === 'outbound' ? 'Makes calls' : 'Ready to test'} · {plural(today, 'call', 'calls')} today
              </span>
            </span>
            <StatusBadge kind="agent" status={draft ? 'draft' : 'live'} />
          </Go>
        )
      })}
      <div className={s.agentsFoot}>
        <Go to={{ page: 'new' }} navigate={navigate} className={buttonClassName('secondary', { fullWidth: true })}>
          <Icon name="plus" size={16} strokeWidth={2.2} />
          Create agent
        </Go>
      </div>
    </Card>
  )
}

/* ------------------------------------------------------------------ */
/* Recent calls                                                        */
/* ------------------------------------------------------------------ */

function RecentCalls({ client, sum, navigate }: { client: Client; sum: Summary; navigate: Navigate }) {
  const agentName = (c: CallSession) => client.agents.find((a) => a.id === c.agent_id)?.name ?? 'Agent removed'
  const callerName = (c: CallSession) => {
    const lead = c.lead_id ? sum.leads.byId.get(c.lead_id) : undefined
    if (lead) return leadName(lead) || formatPhone(lead.phone)
    return c.phone_number ? formatPhone(c.phone_number) : 'Browser test'
  }
  const callType = (c: CallSession) => {
    if (c.channel === 'browser') return callerName(c) === 'Browser test' ? 'In your browser' : 'Browser test'
    if (c.campaign_id) {
      const name = sum.campaigns.byId.get(c.campaign_id)?.name
      return name ? `Campaign · ${name}` : 'Campaign'
    }
    return c.direction === 'outbound' ? 'Outgoing' : 'Incoming'
  }
  const whatHappened = (c: CallSession) => {
    const summary = c.analysis?.summary?.trim()
    if (summary) return summary
    switch (c.status) {
      case 'completed':
        return c.duration_secs > 0 ? `Talked for ${formatCallLength(c.duration_secs)}.` : 'The call ended.'
      case 'no_answer':
        return 'Didn’t pick up.'
      case 'busy':
        return 'The line was busy.'
      case 'failed':
        return c.error ? (c.error.length > 120 ? `${c.error.slice(0, 117)}…` : c.error) : 'The call didn’t connect.'
      case 'active':
        return 'On the call now.'
      case 'dialing':
        return 'Ringing…'
      default:
        return '—'
    }
  }
  const open = (c: CallSession, withLabel: boolean) => (
    <Go
      to={{ page: 'calls', callId: c.id }}
      navigate={navigate}
      className={s.open}
      label={withLabel ? `Open call with ${callerName(c)}, ${formatWhen(c.started_at, sum.now)}` : undefined}
    >
      Open
    </Go>
  )

  return (
    <Card flush aria-label="Recent calls" className={s.callsCard}>
      <div className={s.callsHead}>
        <div className={s.cardHead}>
          <div>
            <h2 className={s.h2}>Recent calls</h2>
            <p>Incoming calls, campaign calls and browser test calls, newest first.</p>
          </div>
          <Go to={{ page: 'calls' }} navigate={navigate} className={s.link}>
            See all calls
          </Go>
        </div>
      </div>
      {sum.recent.length === 0 ? (
        <p className={cx(s.muted, s.callsEmpty)}>No calls yet. Calls show here as soon as your agent answers or makes one, including browser tests.</p>
      ) : (
        <Table
          caption="Recent calls"
          rows={sum.recent}
          rowKey={(c) => c.id}
          columns={[
            { key: 'when', header: 'When', width: '128px', cell: (c) => formatWhen(c.started_at, sum.now) },
            {
              key: 'caller',
              header: 'Caller',
              nowrap: false,
              cell: (c) => (
                <span className={s.callCell}>
                  <b>{callerName(c)}</b>
                  <span className={s.callerSub}>{callType(c)}</span>
                </span>
              ),
            },
            {
              key: 'what',
              header: 'What happened',
              nowrap: false,
              cell: (c) => (
                <span className={s.callCell}>
                  <span className={s.callText}>{whatHappened(c)}</span>
                  <span className={s.callMeta}>
                    <span className={s.callAgent}>{agentName(c)}</span>
                  </span>
                </span>
              ),
            },
            { key: 'result', header: 'Result', width: '124px', cell: (c) => <ResultBadge call={c} /> },
            { key: 'lead', header: 'Lead', width: '132px', cell: (c) => <OutcomeBadge outcome={c.analysis?.outcome} /> },
            { key: 'length', header: 'Length', align: 'right', width: '72px', cell: (c) => formatCallLength(c.duration_secs) },
            { key: 'open', header: <span className="sr-only">Open</span>, align: 'right', width: '48px', cell: (c) => open(c, true) },
          ]}
          card={{
            title: (c) => callerName(c),
            status: (c) => <ResultBadge call={c} />,
            detail: (c) => `${formatWhen(c.started_at, sum.now)} · ${whatHappened(c)}`,
            action: (c) => open(c, false),
          }}
        />
      )}
    </Card>
  )
}

/* ------------------------------------------------------------------ */
/* Page                                                                */
/* ------------------------------------------------------------------ */

function HeroButtons({ navigate, first }: { navigate: Navigate; first?: boolean }) {
  return first ? (
    <Go to={{ page: 'new' }} navigate={navigate} className={s.heroBtnSoft}>
      <Icon name="plus" size={16} strokeWidth={2.2} />
      Create agent
    </Go>
  ) : (
    <>
      <Go to={{ page: 'campaigns' }} navigate={navigate} className={s.heroBtnSoft}>
        <Icon name="plus" size={16} strokeWidth={2.2} />
        New campaign
      </Go>
      <Go to={{ page: 'calls' }} navigate={navigate} className={s.heroBtnGhost}>
        View call logs
      </Go>
    </>
  )
}

function FirstRun({ navigate }: { navigate: Navigate }) {
  return (
    <Card aria-label="Get started" className={s.firstRun}>
      <div className={s.emptyBox}>
        <span className={s.emptyIcon} aria-hidden="true">
          <Icon name="agents" size={20} />
        </span>
        <h3>Create your first agent</h3>
        <p>Your agent answers your customers’ calls, calls your leads back and writes down what every caller wanted.</p>
        <Go to={{ page: 'new' }} navigate={navigate} className={buttonClassName('primary')}>
          <Icon name="plus" size={16} strokeWidth={2.2} />
          Create your first agent
        </Go>
      </div>
      <div>
        <h2 className={s.h2}>How it works</h2>
        <ol className={s.steps}>
          {[
            ['Tell it about your business', 'What you sell, your hours, and what it should note down on every call.'],
            ['Test it in your browser', 'Talk to it before any customer does, and change what it says.'],
            ['Put it on your number', 'It answers your phone line, or calls your leads in a campaign.'],
          ].map(([title, text], i) => (
            <li key={title} className={s.step}>
              <span className={s.stepNum} aria-hidden="true">
                {i + 1}
              </span>
              <span className={s.rowText}>
                <span className={s.rowTitle}>{title}</span>
                <span className={s.rowSub}>{text}</span>
              </span>
            </li>
          ))}
        </ol>
      </div>
    </Card>
  )
}

export function OverviewPage({ clients, navigate }: { clients: Client[]; catalog: Catalog | null; health: Health | null; navigate: Navigate }) {
  const { me } = useSession()
  const client = clients[0] as Client | undefined
  const firstRun = !client || client.agents.length === 0
  const { data, error, retry } = useOverviewData(firstRun ? undefined : client.id)
  const [openedAt] = useState(() => new Date())
  const now = data?.at ?? openedAt
  const sum = useMemo(() => (client && data ? summarize(client, data, data.at) : null), [client, data])
  const businessName = client?.name ?? me.client?.name ?? 'your business'
  const title = (
    <>
      {greeting(now)}, <span>{businessName}</span>
    </>
  )

  if (firstRun) {
    return (
      <div className={s.page} data-testid="overview-first-run">
        <Hero kicker={formatLongDate(now)} title={title} actions={<HeroButtons navigate={navigate} first />}>
          Let’s set up your first voice agent. Once it’s live, this page shows your calls, leads and campaigns.
        </Hero>
        <FirstRun navigate={navigate} />
      </div>
    )
  }

  if (error && !data) {
    return (
      <div className={s.page}>
        <Card>
          <ErrorBlock variant="section" title="Couldn’t load your Overview." message="Check your internet and try again." onRetry={retry} />
        </Card>
      </div>
    )
  }

  if (!sum) {
    return (
      <div className={s.page}>
        <Skeleton label="Loading Overview">
          <div style={{ display: 'flex', flexDirection: 'column', gap: 22 }}>
            <SkeletonBlock height={190} radius={22} />
            <SkeletonBlock width={120} height={18} />
            <SkeletonBlock height={110} radius={14} />
            <div className={s.grid3}>
              <div className={s.span2}>
                <SkeletonBlock height={320} radius={14} />
              </div>
              <SkeletonBlock height={320} radius={14} />
            </div>
          </div>
        </Skeleton>
      </div>
    )
  }

  return (
    <div className={s.page} data-testid="overview-everyday">
      <Hero kicker={formatLongDate(now)} title={title} actions={<HeroButtons navigate={navigate} />}>
        {heroSentence({
          talkedToday: sum.answeredToday.length,
          interestedToday: sum.interestedToday,
          running: sum.campaigns.running.length,
          liveAgents: sum.liveAgents,
        })}
      </Hero>

      <div className={s.section}>
        <h2 className={s.h2}>At a glance</h2>
        <Tiles sum={sum} navigate={navigate} />
      </div>

      <div className={s.grid3}>
        <div className={cx(s.span2, s.column)}>
          <CallsChart days={sum.days} outgoingLabel={sum.outgoingLabel} now={sum.now} />
        </div>
        <LeadsCard sum={sum} navigate={navigate} />
      </div>

      <div className={s.grid3}>
        <CampaignsCard sum={sum} navigate={navigate} />
        <AgentsCard client={client} sum={sum} navigate={navigate} />
      </div>

      <RecentCalls client={client} sum={sum} navigate={navigate} />
    </div>
  )
}
