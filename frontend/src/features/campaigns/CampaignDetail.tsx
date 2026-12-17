import { useEffect, useState } from 'react'
import type { Navigate } from '@/app/routes'
import { Icon } from '@/components/Icon'
import { Loading, Skeleton, TableSkeleton } from '@/components/Skeleton'
import { Badge, EmptyState, IconChip, Spinner } from '@/components/ui'
import { LeadModal } from '@/features/leads/LeadModal'
import { api, type CallbackRequest, type Campaign, type CampaignEntry, type Client, type EntryStatus, type WhatsAppTrigger } from '@/lib/api'
import { formatDate, timeAgo } from '@/lib/format'
import { CAMPAIGN_STATUS, ENTRY_STATUS, OUTCOME, daysLabel, entryDetail, progressOf, windowLabel } from '@/lib/leads'
import { CALLBACK_ACTION, CALLBACK_STATUS, MESSAGE_STATUS, TRIGGER_LABEL, callbackDetail, templateLabel } from '@/lib/whatsapp'
import { CampaignWhatsAppModal } from './CampaignWhatsAppModal'

type Detail = Campaign & { entries: CampaignEntry[]; callbacks: CallbackRequest[] }

const ENTRY_FILTERS: { id: EntryStatus | ''; label: string }[] = [
  { id: '', label: 'All' },
  { id: 'queued', label: 'Queued' },
  { id: 'calling', label: 'Calling' },
  { id: 'retry', label: 'Retry pending' },
  { id: 'done', label: 'Answered' },
  { id: 'unreachable', label: 'Unreachable' },
]

/** One campaign: live progress, outcomes, controls, and every lead in it. */
export function CampaignDetail({ id, clients, navigate }: { id: string; clients: Client[]; navigate: Navigate }) {
  const [c, setC] = useState<Detail | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')
  const [filter, setFilter] = useState<EntryStatus | ''>('')
  const [openLead, setOpenLead] = useState<string | null>(null)
  const [editWhatsApp, setEditWhatsApp] = useState(false)
  const [tick, setTick] = useState(0)

  useEffect(() => {
    let cancelled = false
    const load = () =>
      api
        .campaign(id)
        .then((d) => {
          if (!cancelled) {
            setC(d)
            setError('')
          }
        })
        .catch((e) => !cancelled && setError(e instanceof Error ? e.message : String(e)))
    void load()
    const t = setInterval(load, 4000)
    return () => {
      cancelled = true
      clearInterval(t)
    }
  }, [id, tick])

  const cancelCallback = async (r: CallbackRequest) => {
    if (!confirm(`Don’t call ${r.lead.name || r.lead.phone} back?`)) return
    setBusy(r.id)
    try {
      await api.cancelCallback(r.id)
      setTick((n) => n + 1)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy('')
    }
  }

  const act = async (action: 'pause' | 'resume' | 'cancel') => {
    if (action === 'cancel' && !confirm('Cancel this campaign? Calls in progress finish; leads not called yet go back to new.')) return
    setBusy(action)
    try {
      await api.campaignAction(id, action)
      setTick((n) => n + 1)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy('')
    }
  }

  if (!c) {
    return error ? (
      <div className="card">
        <EmptyState
          icon="megaphone"
          tone="gray"
          title="Campaign not found"
          action={
            <button className="btn btn-secondary" onClick={() => navigate({ page: 'campaigns' })}>
              Back to campaigns
            </button>
          }
        >
          {error}
        </EmptyState>
      </div>
    ) : (
      <Loading label="Loading the campaign">
        <div className="card campaign-head">
          <Skeleton w={44} h={44} r={12} />
          <span className="skel-stack grow">
            <Skeleton w={90} h={10} />
            <Skeleton w={260} h={20} r={6} />
            <span className="skel-inline" style={{ gap: 6 }}>
              {[64, 90, 110, 140].map((w) => (
                <Skeleton key={w} w={w} h={20} r={999} />
              ))}
            </span>
          </span>
        </div>
        <div className="card campaign-progress">
          <span className="skel-inline" style={{ justifyContent: 'space-between', width: '100%' }}>
            <Skeleton w={160} h={13} />
            <Skeleton w={32} h={10} />
          </span>
          <Skeleton h={10} r={999} />
          <div className="campaign-tiles">
            {[0, 1, 2, 3, 4].map((i) => (
              <div key={i} className="campaign-tile">
                <Skeleton w={70} h={10} />
                <Skeleton w={36} h={20} r={6} />
              </div>
            ))}
          </div>
        </div>
        <div className="card">
          <TableSkeleton
            label=""
            columns={[
              { label: 'Lead', cell: 'two' },
              { label: 'Status', cell: 'pill' },
              { label: 'Tries', cell: 'num' },
              { label: 'Outcome', cell: 'pill' },
              { label: 'Details', cell: 'text' },
            ]}
          />
        </div>
      </Loading>
    )
  }

  const st = CAMPAIGN_STATUS[c.status]
  const s = c.stats.by_status
  const o = c.stats.outcomes
  const { finished, pct } = progressOf(c)
  const client = clients.find((x) => x.id === c.client_id)
  const shown = filter ? c.entries.filter((e) => e.status === filter) : c.entries
  const waChoices = Object.entries(c.whatsapp ?? {}) as [WhatsAppTrigger, NonNullable<Campaign['whatsapp'][WhatsAppTrigger]>][]
  const waTotal = c.whatsapp_stats.sent + c.whatsapp_stats.failed + c.whatsapp_stats.pending
  const showWhatsApp = waChoices.length > 0 || waTotal > 0
  const cb = c.callback
  const cbs = c.callback_stats.by_status
  const cbWaiting = (cbs.queued ?? 0) + (cbs.retry ?? 0) + (cbs.calling ?? 0)
  const cbButtons = Object.entries(cb.buttons).filter(([, a]) => a !== 'none')
  const cbCalls = cbButtons.some(([, a]) => a === 'call')
  const tiles: { label: string; value: number; tone?: string }[] = [
    { label: 'Leads', value: c.total },
    { label: 'Answered', value: s.done ?? 0, tone: 'green' },
    { label: 'Interested', value: o.interested ?? 0, tone: 'green' },
    { label: 'Call back', value: o.callback ?? 0, tone: 'blue' },
    { label: 'Retry pending', value: s.retry ?? 0, tone: 'amber' },
    { label: 'Unreachable', value: s.unreachable ?? 0, tone: 'red' },
    { label: 'Still to call', value: (s.queued ?? 0) + (s.calling ?? 0) },
  ]

  return (
    <>
      <div className="card campaign-head">
        <IconChip icon="megaphone" tone="brand" size="lg" />
        <div className="grow" style={{ minWidth: 0 }}>
          <div className="eyebrow">
            <button className="row-link" onClick={() => navigate({ page: 'campaigns' })}>
              <Icon name="back" size={13} /> Campaigns
            </button>
          </div>
          <h1 className="truncate">{c.name}</h1>
          <div className="meta">
            <Badge tone={st.tone} dot>
              {st.label}
            </Badge>
            {c.always_on && (
              <Badge tone="brand" icon="refresh" title="Calls new leads as they arrive">
                Always on
              </Badge>
            )}
            <Badge icon="bot">{c.agent_name}</Badge>
            <Badge icon="phone">{c.line_number}</Badge>
            <Badge icon="clock">
              {daysLabel(c.days)} · {windowLabel(c.window_start, c.window_end)} IST
            </Badge>
            <Badge icon="refresh">
              {c.max_attempts} {c.max_attempts === 1 ? 'try' : 'tries'} · {c.max_concurrent} at a time
            </Badge>
            <span className="faint small">Created {formatDate(c.created_at, true)}</span>
          </div>
        </div>
        <div className="row" style={{ gap: 8, flexWrap: 'nowrap' }}>
          {(c.status === 'running' || c.status === 'scheduled') && (
            <button className="btn btn-secondary" onClick={() => void act('pause')} disabled={!!busy}>
              {busy === 'pause' ? <Spinner /> : <Icon name="pause" size={14} />} Pause
            </button>
          )}
          {c.status === 'paused' && (
            <button className="btn btn-primary" onClick={() => void act('resume')} disabled={!!busy}>
              {busy === 'resume' ? <Spinner /> : <Icon name="play" size={14} />} Resume
            </button>
          )}
          {(c.status === 'running' || c.status === 'scheduled' || c.status === 'paused') && (
            <button className="btn btn-danger" onClick={() => void act('cancel')} disabled={!!busy}>
              Cancel
            </button>
          )}
        </div>
      </div>

      {c.status === 'paused' && cbWaiting > 0 && (
        <div className="banner tone-amber">
          <Icon name="phone" />
          <span className="grow">
            {cbWaiting} lead{cbWaiting === 1 ? '' : 's'} asked on WhatsApp to be called back. Callbacks wait while the campaign is paused: resume it to call them.
          </span>
        </div>
      )}
      {c.status === 'paused' && c.last_error && (
        <div className="banner tone-amber">
          <Icon name="alert" /> <span className="grow">{c.last_error}</span>
        </div>
      )}
      {c.status === 'scheduled' && c.start_at && (
        <div className="banner tone-blue">
          <Icon name="calendar" /> <span className="grow">Starts {formatDate(c.start_at, true)}.</span>
        </div>
      )}
      {c.next_window_at && (
        <div className="banner tone-blue">
          <Icon name="clock" /> <span className="grow">Outside calling hours. Calls resume {formatDate(c.next_window_at, true)}.</span>
        </div>
      )}
      {error && (
        <div className="banner tone-red">
          <Icon name="alert" /> <span className="grow">{error}</span>
        </div>
      )}

      <div className="card campaign-progress">
        <div className="row between">
          <strong>
            {finished} of {c.total} leads done
          </strong>
          <span className="muted small">{pct}%</span>
        </div>
        <div className="progress lg">
          <span style={{ width: `${pct}%` }} />
        </div>
        <div className="campaign-tiles">
          {tiles.map((t) => (
            <div key={t.label} className="campaign-tile">
              <span className="label">
                {t.tone && <span className={`dot tone-${t.tone}`} aria-hidden="true" />}
                {t.label}
              </span>
              <span className="value">{t.value.toLocaleString()}</span>
            </div>
          ))}
        </div>
      </div>

      <div className="card wa-campaign">
        <div className="card-head">
          <div className="grow">
            <h3>WhatsApp follow-ups</h3>
            <p>
              {waChoices.length === 0
                ? 'No WhatsApp messages after calls.'
                : `${c.whatsapp_stats.sent} sent${c.whatsapp_stats.delivered ? ` (${c.whatsapp_stats.delivered} delivered)` : ''} · ${c.whatsapp_stats.failed} failed${c.whatsapp_stats.pending ? ` · ${c.whatsapp_stats.pending} queued` : ''}`}
            </p>
          </div>
          {waTotal > 0 && (
            <button className="btn btn-ghost btn-sm" onClick={() => navigate({ page: 'whatsapp' })}>
              Messages
            </button>
          )}
          <button className="btn btn-secondary btn-sm" onClick={() => setEditWhatsApp(true)}>
            <Icon name="chat" size={14} /> {waChoices.length ? 'Edit' : 'Add'}
          </button>
        </div>
        {waChoices.length > 0 && (
          <div className="wa-choices">
            {waChoices.map(([trigger, choice]) => (
              <span key={trigger} className="wa-choice">
                <span className="muted">{TRIGGER_LABEL[trigger]}</span>
                <Icon name="arrowRight" size={13} />
                <span className="mono small">{templateLabel(choice.name, choice.language)}</span>
                {trigger === 'not_answered' && <span className="faint small">({choice.when === 'first' ? 'after the first missed call' : 'once every try is used'})</span>}
              </span>
            ))}
          </div>
        )}
        {cb.enabled && cbButtons.length > 0 && (
          <div className="wa-choices wa-taps-summary">
            {cbButtons.map(([button, a]) => (
              <span key={button} className="wa-choice">
                <span className="muted">Tap “{button}”</span>
                <Icon name="arrowRight" size={13} />
                <span>{CALLBACK_ACTION[a]}</span>
              </span>
            ))}
            {cbCalls && (
              <span className="faint small">
                {cb.after_hours === 'now' ? 'Any hour' : 'In calling hours'} · within {cb.valid_days} day{cb.valid_days === 1 ? '' : 's'} · {cb.max_attempts} call{cb.max_attempts === 1 ? '' : 's'} per tap
              </span>
            )}
          </div>
        )}
      </div>

      {(c.callbacks.length > 0 || (cb.enabled && cbCalls)) && (
        <div className="card">
          <div className="card-head">
            <div className="grow">
              <h3>Call-me-back taps</h3>
              <p>
                {c.callbacks.length === 0
                  ? 'Leads who tap a call-me-back button on WhatsApp show up here and are called first, even after the campaign finishes.'
                  : [
                      `${c.callbacks.length} tap${c.callbacks.length === 1 ? '' : 's'}`,
                      cbWaiting && `${cbWaiting} to call`,
                      cbs.done && `${cbs.done} answered`,
                      c.callback_stats.interested && `${c.callback_stats.interested} interested`,
                      cbs.unreachable && `${cbs.unreachable} unreachable`,
                    ]
                      .filter(Boolean)
                      .join(' · ')}
              </p>
            </div>
          </div>
          {c.callbacks.length > 0 && (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Lead</th>
                    <th>Tapped</th>
                    <th>Status</th>
                    <th className="num">Calls</th>
                    <th>Outcome</th>
                    <th>Details</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {c.callbacks.map((r) => {
                    const rs = CALLBACK_STATUS[r.status]
                    const detail = callbackDetail(r)
                    return (
                      <tr key={r.id} className="clickable" onClick={() => client && setOpenLead(r.lead_id)}>
                        <td>
                          <span className="cell-title" style={{ display: 'block' }}>
                            {r.lead.name || r.lead.phone}
                          </span>
                          {r.lead.name && <span className="cell-sub mono">{r.lead.phone}</span>}
                        </td>
                        <td>
                          <span style={{ display: 'block' }}>“{r.button}”</span>
                          <span className="cell-sub" title={formatDate(r.tapped_at, true)}>
                            {timeAgo(r.tapped_at)}
                            {r.reply_status && ` · reply ${r.reply_status === 'pending' ? 'queued' : r.reply_status}`}
                          </span>
                        </td>
                        <td>
                          <Badge tone={rs.tone} dot>
                            {rs.label}
                          </Badge>
                        </td>
                        <td className="num">
                          {r.attempts}/{r.max_attempts}
                        </td>
                        <td>{r.outcome ? <Badge tone={OUTCOME[r.outcome].tone}>{OUTCOME[r.outcome].label}</Badge> : <span className="faint">–</span>}</td>
                        <td className="muted small entry-detail" title={detail}>
                          {detail || <span className="faint">–</span>}
                        </td>
                        <td className="num">
                          {(r.status === 'queued' || r.status === 'retry') && (
                            <button
                              className="btn btn-ghost btn-sm"
                              onClick={(ev) => {
                                ev.stopPropagation()
                                void cancelCallback(r)
                              }}
                              disabled={busy === r.id}
                            >
                              {busy === r.id ? <Spinner /> : null} Cancel
                            </button>
                          )}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      <div className="card">
        <div className="table-toolbar">
          <div className="segmented">
            {ENTRY_FILTERS.map((f) => (
              <button key={f.id || 'all'} className={filter === f.id ? 'active' : ''} onClick={() => setFilter(f.id)}>
                {f.label}
                {f.id && s[f.id] ? <span className="seg-count">{s[f.id]}</span> : null}
              </button>
            ))}
          </div>
          <span className="muted small" style={{ marginLeft: 'auto' }}>
            {shown.length} of {c.entries.length}
          </span>
        </div>
        {shown.length === 0 ? (
          <EmptyState icon="search" tone="gray" title="No leads here">
            Try another filter.
          </EmptyState>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Lead</th>
                  <th>Status</th>
                  <th className="num">Tries</th>
                  <th>Outcome</th>
                  {showWhatsApp && <th>WhatsApp</th>}
                  <th>Details</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((e) => {
                  const es = ENTRY_STATUS[e.status]
                  const detail = entryDetail(e)
                  return (
                    <tr key={e.id} className="clickable" onClick={() => client && setOpenLead(e.lead_id)}>
                      <td>
                        <span className="cell-title" style={{ display: 'block' }}>
                          {e.lead.name || e.lead.phone}
                        </span>
                        {e.lead.name && <span className="cell-sub mono">{e.lead.phone}</span>}
                      </td>
                      <td>
                        <Badge tone={es.tone} dot>
                          {es.label}
                        </Badge>
                      </td>
                      <td className="num">
                        {e.attempts}/{c.max_attempts}
                      </td>
                      <td>{e.outcome ? <Badge tone={OUTCOME[e.outcome].tone}>{OUTCOME[e.outcome].label}</Badge> : <span className="faint">–</span>}</td>
                      {showWhatsApp && (
                        <td>
                          {e.whatsapp ? (
                            <Badge tone={MESSAGE_STATUS[e.whatsapp.status].tone} title={[e.whatsapp.template, e.whatsapp.error].filter(Boolean).join(': ')}>
                              {MESSAGE_STATUS[e.whatsapp.status].label}
                            </Badge>
                          ) : (
                            <span className="faint">–</span>
                          )}
                          {e.tapped && <span className="cell-sub">Tapped “{e.tapped}”</span>}
                        </td>
                      )}
                      <td className="muted small entry-detail" title={detail}>
                        {detail || <span className="faint">–</span>}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {editWhatsApp && (
        <CampaignWhatsAppModal
          campaign={c}
          navigate={navigate}
          onClose={() => setEditWhatsApp(false)}
          onSaved={() => {
            setEditWhatsApp(false)
            setTick((n) => n + 1)
          }}
        />
      )}
      {openLead && client && <LeadModal key={openLead} leadId={openLead} client={client} navigate={navigate} onClose={() => setOpenLead(null)} onChanged={() => setTick((n) => n + 1)} />}
    </>
  )
}
