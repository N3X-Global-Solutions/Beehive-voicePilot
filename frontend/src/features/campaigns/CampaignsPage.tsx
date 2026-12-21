import { useEffect, useState } from 'react'
import type { Navigate } from '@/app/routes'
import { Icon } from '@/components/Icon'
import { CardGridSkeleton } from '@/components/Skeleton'
import { Badge, EmptyState, PageHead } from '@/components/ui'
import { api, type Campaign, type Client } from '@/lib/api'
import { formatDate } from '@/lib/format'
import { CAMPAIGN_STATUS, daysLabel, progressOf, windowLabel } from '@/lib/leads'
import { CampaignDetail } from './CampaignDetail'
import { NewCampaignModal } from './NewCampaignModal'

/** Campaigns: call a client's new leads with an agent, inside calling hours, with retries. */
export function CampaignsPage({ clients, navigate, campaignId }: { clients: Client[]; navigate: Navigate; campaignId?: string }) {
  const client = clients[0] // client logins only: their own client
  const [list, setList] = useState<Campaign[] | null>(null)
  const [creating, setCreating] = useState(false)
  const [error, setError] = useState('')
  const clientId = client?.id

  useEffect(() => {
    if (!clientId || campaignId) return
    let cancelled = false
    const load = () =>
      api
        .campaigns(clientId)
        .then((r) => {
          if (!cancelled) {
            setList(r)
            setError('')
          }
        })
        .catch((e) => !cancelled && setError(e instanceof Error ? e.message : String(e)))
    void load()
    const id = setInterval(load, 8000)
    return () => {
      cancelled = true
      clearInterval(id)
    }
  }, [clientId, campaignId])

  if (campaignId) return <CampaignDetail id={campaignId} clients={clients} navigate={navigate} />
  if (!client) {
    return (
      <div className="card">
        <EmptyState icon="users" title="No clients yet">
          Your workspace isn't set up yet. Contact your administrator.
        </EmptyState>
      </div>
    )
  }

  return (
    <>
      <PageHead
        eyebrow="Outreach"
        title="Campaigns"
        description="Call your new leads automatically with an agent, a few at a time, inside your calling hours. Leads who don't answer are retried."
        actions={
          <>
            <button className="btn btn-primary" onClick={() => setCreating(true)}>
              <Icon name="plus" /> New campaign
            </button>
          </>
        }
      />
      {error && (
        <div className="banner tone-red">
          <Icon name="alert" /> <span className="grow">{error}</span>
        </div>
      )}
      {!list ? (
        <CardGridSkeleton count={4} label="Loading campaigns" />
      ) : list.length === 0 ? (
        <div className="card">
          <EmptyState
            icon="megaphone"
            title="No campaigns yet"
            action={
              <button className="btn btn-primary" onClick={() => setCreating(true)}>
                <Icon name="plus" /> New campaign
              </button>
            }
          >
            A campaign calls every new lead (never called before) with the agent you choose, from your own number. Import leads first on the Leads page.
          </EmptyState>
        </div>
      ) : (
        <div className="campaign-grid">
          {list.map((c) => {
            const st = CAMPAIGN_STATUS[c.status]
            const { finished, pct } = progressOf(c)
            const s = c.stats.by_status
            return (
              <button key={c.id} className="campaign-card" onClick={() => navigate({ page: 'campaigns', campaignId: c.id })}>
                <div className="top">
                  <div className="grow" style={{ minWidth: 0 }}>
                    <h3 className="truncate">{c.name}</h3>
                    <span className="muted small truncate" style={{ display: 'block' }}>
                      {c.agent_name} · from {c.line_number}
                    </span>
                  </div>
                  <span className="row" style={{ gap: 6, flexWrap: 'nowrap' }}>
                    {c.always_on && (
                      <Badge tone="brand" icon="refresh" title="Calls new leads as they arrive">
                        Always on
                      </Badge>
                    )}
                    <Badge tone={st.tone} dot>
                      {st.label}
                    </Badge>
                  </span>
                </div>
                <div className="progress" aria-label={`${pct}% done`}>
                  <span style={{ width: `${pct}%` }} />
                </div>
                <div className="campaign-nums">
                  <span>
                    <b>{finished}</b>/{c.total} done
                  </span>
                  <span>
                    <b>{s.done ?? 0}</b> answered
                  </span>
                  <span>
                    <b>{c.stats.outcomes.interested ?? 0}</b> interested
                  </span>
                  {(s.retry ?? 0) > 0 && (
                    <span>
                      <b>{s.retry}</b> to retry
                    </span>
                  )}
                </div>
                {c.status === 'paused' && c.last_error && <p className="line-detail tone-amber">{c.last_error}</p>}
                <div className="foot">
                  <span>
                    {daysLabel(c.days)} · {windowLabel(c.window_start, c.window_end)} IST
                  </span>
                  <span>{formatDate(c.created_at)}</span>
                </div>
              </button>
            )
          })}
        </div>
      )}
      {creating && (
        <NewCampaignModal
          client={client}
          navigate={navigate}
          onClose={() => setCreating(false)}
          onCreated={(c) => {
            setCreating(false)
            navigate({ page: 'campaigns', campaignId: c.id })
          }}
        />
      )}
    </>
  )
}
