import { useMemo } from 'react'
import type { Navigate } from '@/app/routes'
import { useSession } from '@/app/session'
import { Icon, type IconName } from '@/components/Icon'
import { ChartSkeleton, KpiValueSkeleton, Skeleton } from '@/components/Skeleton'
import { Avatar, Badge, Dot, EmptyState, IconChip } from '@/components/ui'
import { CallTable } from '@/features/calls/CallTable'
import { agentIndex, useCalls } from '@/features/calls/useCalls'
import type { Catalog, Client, Health } from '@/lib/api'
import type { Tone } from '@/lib/colors'
import { greeting, latencyTone, parseDate, timeAgo } from '@/lib/format'
import { LINE_STATUS, PROVIDER_NAME } from '@/lib/phoneLines'
import { Hero } from './Hero'

const DAYS = 14

// value / sub null = still loading (shown as a placeholder)
type Kpi = { label: string; value: string | null; unit?: string; sub: string | null; icon: IconName; status?: Tone }

/** The client portal's dashboard (the client's own data only): KPIs, call volume + their setup,
 *  recent calls + recently edited agents. The administrator's overview is AdminOverviewPage. */
export function OverviewPage({
  clients,
  catalog,
  health,
  navigate,
}: {
  clients: Client[]
  catalog: Catalog | null
  health: Health | null
  navigate: Navigate
}) {
  const { me } = useSession()
  const client = clients[0]
  const calls = useCalls(undefined, 0, 200, 15000)
  const agents = useMemo(() => agentIndex(clients), [clients])

  const stats = useMemo(() => {
    const list = calls ?? []
    const voice = list.filter((c) => c.latency_avg_ms != null)
    const finished = list.filter((c) => c.status === 'completed' || c.status === 'failed')
    const now = new Date()
    const today = now.toDateString()
    const days = Array.from({ length: DAYS }, (_, i) => {
      const d = new Date(now)
      d.setHours(0, 0, 0, 0)
      d.setDate(d.getDate() - (DAYS - 1 - i))
      return { date: d, count: 0 }
    })
    for (const c of list) {
      const key = parseDate(c.started_at).toDateString()
      const day = days.find((x) => x.date.toDateString() === key)
      if (day) day.count++
    }
    return {
      total: list.length,
      today: list.filter((c) => parseDate(c.started_at).toDateString() === today).length,
      avgLatency: voice.length ? voice.reduce((s, c) => s + (c.latency_avg_ms ?? 0), 0) / voice.length : null,
      successRate: finished.length ? (finished.filter((c) => c.status === 'completed').length / finished.length) * 100 : null,
      minutes: list.reduce((s, c) => s + c.duration_secs, 0) / 60,
      days,
    }
  }, [calls])

  const workspace = client?.name ?? me.client?.name ?? 'your business'
  // Greet the person when the login has a person's name (not just the company's).
  const first = me.name && me.name !== workspace ? me.name.split(/\s+/)[0] : ''
  const head = (
    <Hero
      kicker={workspace}
      title={first ? `${greeting()}, ${first}` : greeting()}
      actions={
        <>
          <button className="btn btn-white" onClick={() => navigate({ page: 'new' })}>
            <Icon name="plus" /> Create agent
          </button>
          <button className="btn btn-glass" onClick={() => navigate({ page: 'calls' })}>
            <Icon name="history" /> View call logs
          </button>
        </>
      }
    >
      Here's how your voice agents are doing. Fine-tune an agent, test it live, or review recent conversations in the call logs.
    </Hero>
  )

  if (!client || client.agents.length === 0) {
    return (
      <>
        {head}
        <div className="card">
          <EmptyState
            icon="bot"
            title="Create your first voice agent"
            action={
              <button className="btn btn-primary" onClick={() => navigate({ page: 'new' })}>
                <Icon name="plus" /> Create agent
              </button>
            }
          >
            Each agent has its own prompt, language and voice. Test it in the browser in seconds.
          </EmptyState>
        </div>
      </>
    )
  }

  const lines = client.phone_lines
  const connected = lines.filter((l) => l.status === 'ok').length
  const kpis: Kpi[] = [
    { label: 'Active agents', value: String(agents.size), sub: `${client.agents.filter((a) => lines.some((l) => l.inbound_agent_id === a.id)).length} answering a number`, icon: 'bot' },
    { label: 'Calls', value: calls ? String(stats.total) : null, sub: calls ? `${stats.today} today` : null, icon: 'phone' },
    {
      label: 'Avg response time',
      value: !calls ? null : stats.avgLatency != null ? Math.round(stats.avgLatency).toLocaleString() : '–',
      unit: stats.avgLatency != null ? 'ms' : undefined,
      sub: 'Caller stops → agent speaks',
      icon: 'timer',
      status: latencyTone(stats.avgLatency, 1000, 1400),
    },
    {
      label: 'Success rate',
      value: !calls ? null : stats.successRate != null ? stats.successRate.toFixed(0) : '–',
      unit: stats.successRate != null ? '%' : undefined,
      sub: 'Calls completed without error',
      icon: 'check',
    },
    { label: 'Talk time', value: calls ? stats.minutes.toFixed(1) : null, unit: 'min', sub: 'Across all calls', icon: 'clock' },
  ]
  const maxDay = Math.max(1, ...stats.days.map((d) => d.count))
  const recentAgents = client.agents
    .map((a) => ({ client, agent: a }))
    .sort((x, y) => parseDate(y.agent.updated_at).getTime() - parseDate(x.agent.updated_at).getTime())
    .slice(0, 5)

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
              <h3>Call volume</h3>
              <p>Calls per day, last {DAYS} days</p>
            </div>
            {calls ? <Badge>{stats.days.reduce((s, d) => s + d.count, 0)} calls</Badge> : <Skeleton w={64} h={20} r={999} />}
          </div>
          {!calls ? (
            <ChartSkeleton bars={DAYS} label="Loading call volume" />
          ) : (
            <div className="chart">
              <div className="chart-grid" role="img" aria-label={`Calls per day over the last ${DAYS} days`}>
                {stats.days.map((d) => (
                  <div
                    key={d.date.toISOString()}
                    className={`daybar${d.count === 0 ? ' zero' : ''}`}
                    title={`${d.date.toLocaleDateString(undefined, { day: 'numeric', month: 'short' })}: ${d.count} call${d.count === 1 ? '' : 's'}`}
                  >
                    <span style={{ height: `${(d.count / maxDay) * 100}%` }} />
                  </div>
                ))}
              </div>
              <div className="daybar-labels">
                {stats.days.map((d, i) => (
                  <span key={i}>{i % 2 === 1 ? '' : d.date.toLocaleDateString(undefined, { day: 'numeric', month: 'short' })}</span>
                ))}
              </div>
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-head">
            <div className="grow">
              <h3>Your setup</h3>
              <p>
                {lines.length ? `${connected} of ${lines.length} number${lines.length === 1 ? '' : 's'} connected` : 'No phone numbers yet'}
              </p>
            </div>
            <button className="btn btn-ghost btn-sm" onClick={() => navigate({ page: 'numbers' })}>
              Numbers
            </button>
          </div>
          <ul className="status-list">
            <li>
              <Dot tone={health?.provider_key_set ? 'green' : 'red'} />
              <span className="label">Voice service</span>
              <Badge tone={health?.provider_key_set ? 'green' : 'red'}>{health?.provider_key_set ? 'Online' : 'Unavailable'}</Badge>
            </li>
            {lines.map((l) => {
              const answeredBy = client.agents.find((a) => a.id === l.inbound_agent_id)?.name
              return (
                <li key={l.id} className="clickable" onClick={() => navigate({ page: 'numbers' })}>
                  <Dot tone={LINE_STATUS[l.status].tone} />
                  <span className="label">
                    <span className="cell-title mono" style={{ display: 'block' }}>
                      {l.number}
                    </span>
                    <span className="cell-sub">
                      {PROVIDER_NAME[l.provider]} · {answeredBy ? `answered by ${answeredBy}` : 'no agent answers'}
                    </span>
                  </span>
                  <span className="value nowrap">{LINE_STATUS[l.status].label}</span>
                </li>
              )
            })}
            {lines.length === 0 && (
              <li className="clickable" onClick={() => navigate({ page: 'numbers' })}>
                <Dot tone="gray" />
                <span className="label">Phone numbers</span>
                <span className="value">Add your Exotel or Plivo number</span>
              </li>
            )}
          </ul>
        </div>
      </div>

      <div className="row-2-1">
        <div className="card">
          <div className="card-head">
            <div className="grow">
              <h3>Recent calls</h3>
              <p>Click a call to see its transcript and details</p>
            </div>
            <button className="btn btn-ghost btn-sm" onClick={() => navigate({ page: 'calls' })}>
              View all <Icon name="arrowRight" size={14} />
            </button>
          </div>
          {calls && calls.length === 0 ? (
            <EmptyState icon="headphones" title="No calls yet">
              Open an agent and start a browser test call.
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

        <div className="card">
          <div className="card-head">
            <h3 className="grow">Recently edited agents</h3>
            <button className="btn btn-ghost btn-sm" onClick={() => navigate({ page: 'agents' })}>
              All agents
            </button>
          </div>
          <ul className="status-list">
            {recentAgents.map(({ client, agent }) => (
              <li key={agent.id} className="clickable" onClick={() => navigate({ page: 'agent', clientId: client.id, agentId: agent.id, tab: 'prompt' })}>
                <Avatar name={agent.name} seed={agent.id} square />
                <span className="label">
                  <span className="cell-title truncate" style={{ display: 'block' }}>
                    {agent.name}
                  </span>
                  <span className="cell-sub">
                    {catalog?.languages[agent.config.language] ?? agent.config.language} · v{agent.version}
                  </span>
                </span>
                <span className="value nowrap">{timeAgo(agent.updated_at)}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </>
  )
}
