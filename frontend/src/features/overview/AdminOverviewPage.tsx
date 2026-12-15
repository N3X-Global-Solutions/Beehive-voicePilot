import { useEffect, useMemo, useState } from 'react'
import type { Navigate } from '@/app/routes'
import { Icon, type IconName } from '@/components/Icon'
import { ChartSkeleton, KpiValueSkeleton, Skeleton } from '@/components/Skeleton'
import { Avatar, Badge, Dot, EmptyState, IconChip } from '@/components/ui'
import { CallTable } from '@/features/calls/CallTable'
import { PortalBadge } from '@/features/clients/PortalBadge'
import { agentIndex, useCalls } from '@/features/calls/useCalls'
import { api, type Catalog, type CallSession, type Client, type ClientLogin, type Health, type UsageReport } from '@/lib/api'
import type { Tone } from '@/lib/colors'
import { greeting, inr, latencyTone, parseDate, timeAgo } from '@/lib/format'
import { LINE_STATUS } from '@/lib/phoneLines'
import { providerName } from '@/lib/providers'
import { CallsByClientChart } from './CallsByClientChart'
import { Hero } from './Hero'

const DAYS = 14

// value / sub null = still loading (shown as a placeholder)
type Kpi = { label: string; value: string | null; unit?: string; sub: string | null; icon: IconName; status?: Tone }

type Attention = { key: string; tone: Tone; icon: IconName; title: string; detail: string; action?: { label: string; run: () => void } }

/** The administrator's dashboard: every client at a glance, what needs attention, and the platform. */
export function AdminOverviewPage({
  clients,
  health,
  catalog,
  navigate,
}: {
  clients: Client[]
  health: Health | null
  catalog: Catalog
  navigate: Navigate
}) {
  const calls = useCalls(undefined, 0, 500, 20000)
  const agents = useMemo(() => agentIndex(clients), [clients])
  const [usage, setUsage] = useState<UsageReport | null>(null)
  const [usageLoading, setUsageLoading] = useState(true)
  const [copied, setCopied] = useState('')

  useEffect(() => {
    api
      .usage(30)
      .then(setUsage)
      .catch(() => {})
      .finally(() => setUsageLoading(false))
  }, [])

  const since = useMemo(() => {
    const d = new Date()
    d.setHours(0, 0, 0, 0)
    d.setDate(d.getDate() - (DAYS - 1))
    return d
  }, [])

  const perClient = useMemo(() => {
    const map = new Map<string, { calls: number; last: CallSession | null }>()
    for (const c of calls ?? []) {
      const clientId = agents.get(c.agent_id)?.clientId
      if (!clientId) continue
      const row = map.get(clientId) ?? { calls: 0, last: null }
      if (parseDate(c.started_at) >= since) row.calls++
      if (!row.last || parseDate(c.started_at) > parseDate(row.last.started_at)) row.last = c
      map.set(clientId, row)
    }
    return map
  }, [calls, agents, since])

  const copyCredentials = (client: Client, login: ClientLogin) => {
    const text = `VoicePilot sign-in for ${client.name}\n${window.location.origin}\nEmail: ${login.email}\nPassword: ${login.temp_password}`
    void navigator.clipboard?.writeText(text).then(() => {
      setCopied(login.id)
      setTimeout(() => setCopied(''), 1600)
    })
  }

  const head = (
    <Hero
      kicker="Admin console"
      title={`${greeting()}, Admin`}
      actions={
        <>
          <button className="btn btn-white" onClick={() => navigate({ page: 'onboard' })}>
            <Icon name="plus" /> Onboard client
          </button>
          <button className="btn btn-glass" onClick={() => navigate({ page: 'clients' })}>
            <Icon name="users" /> Manage clients
          </button>
        </>
      }
    >
      {clients.length
        ? `${clients.length} client${clients.length === 1 ? '' : 's'} and ${agents.size} agent${agents.size === 1 ? '' : 's'} on the platform. Onboard a new business, or check on the ones that need you below.`
        : 'Onboard your first client: their company details, portal login, first agent and phone number, in one guided flow.'}
    </Hero>
  )

  if (clients.length === 0) {
    return (
      <>
        {head}
        <div className="card">
          <EmptyState
            icon="users"
            title="Onboard your first client"
            action={
              <button className="btn btn-primary" onClick={() => navigate({ page: 'onboard' })}>
                <Icon name="plus" /> Onboard client
              </button>
            }
          >
            Each client gets its own portal login, voice agents and phone numbers. They only ever see their own.
          </EmptyState>
        </div>
      </>
    )
  }

  const logins = clients.flatMap((c) => (c.logins ?? []).map((l) => ({ client: c, login: l })))
  const signedIn = logins.filter((x) => x.login.last_login_at).length
  const voiceCalls = (calls ?? []).filter((c) => c.latency_avg_ms != null && parseDate(c.started_at) >= since)
  const avgLatency = voiceCalls.length ? voiceCalls.reduce((s, c) => s + (c.latency_avg_ms ?? 0), 0) / voiceCalls.length : null
  const allLines = clients.flatMap((c) => c.phone_lines)

  const kpis: Kpi[] = [
    { label: 'Clients', value: String(clients.length), sub: `${signedIn} of ${logins.length} portal logins used`, icon: 'users' },
    { label: 'Agents', value: String(agents.size), sub: `${allLines.filter((l) => l.status === 'ok').length} of ${allLines.length} client numbers connected`, icon: 'bot' },
    {
      label: 'Calls',
      value: usage ? usage.calls.toLocaleString() : usageLoading ? null : '–',
      sub: usage ? `Last 30 days · ${usage.call_minutes.toFixed(0)} min` : usageLoading ? null : 'Last 30 days',
      icon: 'phone',
    },
    {
      label: 'Avg response time',
      value: !calls ? null : avgLatency != null ? Math.round(avgLatency).toLocaleString() : '–',
      unit: avgLatency != null ? 'ms' : undefined,
      sub: `Voice calls, last ${DAYS} days`,
      icon: 'timer',
      status: latencyTone(avgLatency, 1000, 1400),
    },
    { label: 'Spend', value: usage ? inr(usage.total) : usageLoading ? null : '–', sub: 'Last 30 days · ex-GST', icon: 'coins' },
  ]

  // ---------------------------------------------------------------- needs attention
  const attention: Attention[] = []
  if (health && !health.provider_key_set) {
    attention.push({ key: 'keys', tone: 'red', icon: 'server', title: 'No voice AI provider key', detail: 'Calls fail until a provider key is set in the server’s .env.', action: { label: 'Settings', run: () => navigate({ page: 'settings' }) } })
  }
  for (const [id, credit] of Object.entries(health?.credits ?? {})) {
    if (credit.status === 'ok') continue
    attention.push({
      key: `credit-${id}`,
      tone: credit.status === 'empty' ? 'red' : 'amber',
      icon: 'coins',
      title: `${providerName(catalog, id)} ${credit.status === 'empty' ? 'is out of credit' : 'is low on credit'}`,
      detail: `₹${credit.remaining.toFixed(2)} left by our count.`,
      action: { label: 'Top up', run: () => navigate({ page: 'usage' }) },
    })
  }
  for (const c of clients) {
    for (const l of c.phone_lines) {
      if (l.status === 'error' || l.status === 'warning') {
        attention.push({
          key: `line-${l.id}`,
          tone: LINE_STATUS[l.status].tone,
          icon: 'phone',
          title: `${l.number} · ${LINE_STATUS[l.status].label.toLowerCase()}`,
          detail: `${c.name}${l.status_detail ? `: ${l.status_detail}` : ''}`,
          action: { label: 'Open', run: () => navigate({ page: 'clients' }) },
        })
      } else if (!l.inbound_agent_id) {
        attention.push({ key: `idle-${l.id}`, tone: 'amber', icon: 'inbound', title: `${l.number} has no answering agent`, detail: `${c.name}: inbound calls are declined.`, action: { label: 'Open', run: () => navigate({ page: 'clients' }) } })
      }
    }
    if (!c.logins?.length) {
      attention.push({ key: `nologin-${c.id}`, tone: 'amber', icon: 'lock', title: `${c.name} has no portal login`, detail: 'They can’t sign in to manage their agents.', action: { label: 'Add login', run: () => navigate({ page: 'clients' }) } })
    }
    for (const login of c.logins ?? []) {
      if (login.active && !login.last_login_at && login.temp_password) {
        attention.push({
          key: `invite-${login.id}`,
          tone: 'blue',
          icon: 'mail',
          title: `${c.name} hasn’t signed in yet`,
          detail: `Share their sign-in: ${login.email}`,
          action: { label: copied === login.id ? 'Copied' : 'Copy sign-in', run: () => copyCredentials(c, login) },
        })
      }
    }
  }

  const clientRows = [...clients]
    .sort((a, b) => {
      const la = perClient.get(a.id)?.last?.started_at
      const lb = perClient.get(b.id)?.last?.started_at
      return (lb ? parseDate(lb).getTime() : 0) - (la ? parseDate(la).getTime() : 0) || parseDate(b.created_at).getTime() - parseDate(a.created_at).getTime()
    })
    .slice(0, 8)
  const telephony = [health?.twilio_configured && 'Twilio', health?.exotel_configured && 'Exotel'].filter(Boolean).join(' · ')
  const inbound = health?.inbound_agent_id ? agents.get(health.inbound_agent_id) : undefined
  const providersOn = health?.providers ? Object.values(health.providers).filter(Boolean).length : 0
  const credits = Object.values(health?.credits ?? {})
  const creditTone: Tone = !credits.length ? 'gray' : credits.some((c) => c.status === 'empty') ? 'red' : credits.some((c) => c.status === 'low') ? 'amber' : 'green'

  return (
    <>
      {head}

      <div className="kpis">
        {kpis.map((k) => (
          <div key={k.label} className="kpi">
            <div className="kpi-top">
              <span className="kpi-label row" style={{ gap: 7 }}>
                {k.label}
                {k.status && <Dot tone={k.status} />}
              </span>
              <IconChip icon={k.icon} size="sm" />
            </div>
            <div className="kpi-value">
              {k.value ?? <KpiValueSkeleton />}
              {k.value != null && k.unit && <small>{k.unit}</small>}
            </div>
            <div className="kpi-sub">{k.sub ?? <Skeleton w={110} h={10} />}</div>
          </div>
        ))}
      </div>

      <div className="row-2-1">
        <div className="card">
          <div className="card-head">
            <div className="grow">
              <h3>Calls by client</h3>
              <p>Calls per day, last {DAYS} days</p>
            </div>
            {calls ? <Badge>{[...perClient.values()].reduce((s, r) => s + r.calls, 0)} calls</Badge> : <Skeleton w={64} h={20} r={999} />}
          </div>
          {calls ? <CallsByClientChart calls={calls} agents={agents} clients={clients} days={DAYS} /> : <ChartSkeleton bars={DAYS} label="Loading calls by client" />}
        </div>

        <div className="card">
          <div className="card-head">
            <div className="grow">
              <h3>Needs attention</h3>
              <p>{attention.length ? `${attention.length} item${attention.length === 1 ? '' : 's'}` : 'Nothing waiting on you'}</p>
            </div>
          </div>
          {attention.length === 0 ? (
            <div className="all-clear">
              <IconChip icon="check" tone="green" size="lg" />
              <strong>All clear</strong>
              <span className="muted small">Numbers connected, logins in use, credits healthy.</span>
            </div>
          ) : (
            <ul className="attention-list">
              {attention.slice(0, 7).map((a) => (
                <li key={a.key}>
                  <IconChip icon={a.icon} tone={a.tone} size="sm" />
                  <span className="grow" style={{ minWidth: 0 }}>
                    <span className="cell-title" style={{ display: 'block' }}>
                      {a.title}
                    </span>
                    <span className="cell-sub truncate" style={{ display: 'block' }} title={a.detail}>
                      {a.detail}
                    </span>
                  </span>
                  {a.action && (
                    <button className="btn btn-ghost btn-sm nowrap" onClick={a.action.run}>
                      {a.action.label}
                    </button>
                  )}
                </li>
              ))}
              {attention.length > 7 && <li className="muted small">+{attention.length - 7} more on the Clients page</li>}
            </ul>
          )}
        </div>
      </div>

      <div className="row-2-1">
        <div className="card">
          <div className="card-head">
            <div className="grow">
              <h3>Clients</h3>
              <p>Most recently active first</p>
            </div>
            <button className="btn btn-ghost btn-sm" onClick={() => navigate({ page: 'clients' })}>
              All clients <Icon name="arrowRight" size={14} />
            </button>
          </div>
          <div className="table-wrap">
            <table className="compact">
              <thead>
                <tr>
                  <th>Client</th>
                  <th>Portal</th>
                  <th>Numbers</th>
                  <th className="num">Calls ({DAYS}d)</th>
                  <th className="num">Last call</th>
                </tr>
              </thead>
              <tbody>
                {clientRows.map((c) => {
                  const stats = perClient.get(c.id)
                  return (
                    <tr key={c.id} className="clickable" onClick={() => navigate({ page: 'clients' })}>
                      <td>
                        <span className="row" style={{ flexWrap: 'nowrap', gap: 10 }}>
                          <Avatar name={c.name} seed={c.id} size="sm" square />
                          <span style={{ minWidth: 0 }}>
                            <span className="cell-title truncate" style={{ display: 'block', maxWidth: 220 }}>
                              {c.name}
                            </span>
                            <span className="cell-sub">
                              {c.agents.length} agent{c.agents.length === 1 ? '' : 's'}
                              {c.industry ? ` · ${c.industry}` : ''}
                            </span>
                          </span>
                        </span>
                      </td>
                      <td>
                        <PortalBadge logins={c.logins ?? []} />
                      </td>
                      <td>
                        {c.phone_lines.length ? (
                          <span className="row nowrap" style={{ gap: 6, flexWrap: 'nowrap' }}>
                            {c.phone_lines.map((l) => (
                              <span key={l.id} title={`${l.number} · ${LINE_STATUS[l.status].label}`}>
                                <Dot tone={LINE_STATUS[l.status].tone} />
                              </span>
                            ))}
                            <span className="muted small">{c.phone_lines.length}</span>
                          </span>
                        ) : (
                          <span className="faint">–</span>
                        )}
                      </td>
                      <td className="num cell-title">{calls ? (stats?.calls ?? 0) : <Skeleton w={24} />}</td>
                      <td className="num muted nowrap">{!calls ? <Skeleton w={52} /> : stats?.last ? timeAgo(stats.last.started_at) : '–'}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </div>

        <div className="card">
          <div className="card-head">
            <h3 className="grow">Platform status</h3>
            <button className="btn btn-ghost btn-sm" onClick={() => navigate({ page: 'settings' })}>
              Settings
            </button>
          </div>
          <ul className="status-list">
            <li>
              <Dot tone={health?.provider_key_set ? 'green' : 'red'} />
              <span className="label">Voice AI engine</span>
              <Badge tone={health?.provider_key_set ? 'green' : 'red'}>
                {health?.providers ? `${providersOn} of ${Object.keys(health.providers).length} providers` : health?.provider_key_set ? 'Connected' : 'Not configured'}
              </Badge>
            </li>
            <li>
              <Dot tone={health?.public_base_url?.startsWith('https://') ? 'green' : 'gray'} />
              <span className="label">Public URL</span>
              <span className="value truncate" style={{ maxWidth: 200 }}>
                {health?.public_base_url?.replace(/^https?:\/\//, '') || 'Not set'}
              </span>
            </li>
            <li>
              <Dot tone={telephony ? 'green' : 'gray'} />
              <span className="label">Workspace number</span>
              <span className="value">{telephony || 'Not configured'}</span>
            </li>
            <li>
              <Dot tone={inbound ? 'brand' : 'gray'} />
              <span className="label">Workspace inbound agent</span>
              <span className="value truncate" style={{ maxWidth: 180 }}>
                {inbound ? `${inbound.agentName} · ${inbound.clientName}` : 'None'}
              </span>
            </li>
            <li className="clickable" onClick={() => navigate({ page: 'usage' })}>
              <Dot tone={creditTone} />
              <span className="label">Provider credits</span>
              <span className="value">{credits.length === 0 ? 'Not tracked' : creditTone === 'green' ? `${credits.length} tracked, all healthy` : creditTone === 'red' ? 'A provider is out' : 'A provider is low'}</span>
            </li>
          </ul>
        </div>
      </div>

      <div className="card">
        <div className="card-head">
          <div className="grow">
            <h3>Recent calls</h3>
            <p>Across every client. Click a call for its transcript, latency and cost.</p>
          </div>
          <button className="btn btn-ghost btn-sm" onClick={() => navigate({ page: 'calls' })}>
            Call logs <Icon name="arrowRight" size={14} />
          </button>
        </div>
        {calls && calls.length === 0 ? (
          <EmptyState icon="headphones" title="No calls yet">
            Calls from every client's agents show up here.
          </EmptyState>
        ) : (
          <CallTable
            calls={calls ? calls.slice(0, 6) : null}
            loadingRows={6}
            agents={agents}
            compact
            onOpenAgent={(r) => navigate({ page: 'agent', clientId: r.clientId, agentId: r.agentId, tab: 'logs' })}
          />
        )}
      </div>
    </>
  )
}
