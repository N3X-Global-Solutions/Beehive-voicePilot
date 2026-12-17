import { useCallback, useEffect, useRef, useState } from 'react'
import type { Navigate } from '@/app/routes'
import { Icon } from '@/components/Icon'
import { ListEnd } from '@/components/ListEnd'
import { NewRowsButton } from '@/components/NewRowsButton'
import { ListSkeleton, Loading, Skeleton, TableSkeleton, type SkelColumn } from '@/components/Skeleton'
import { Badge, EmptyState, PageHead, Spinner } from '@/components/ui'
import { api, type Client, type WhatsAppMessage, type WhatsAppMessageStatus, type WhatsAppOverview, type WhatsAppTemplate } from '@/lib/api'
import { formatDate, timeAgo } from '@/lib/format'
import { topInView } from '@/lib/hooks'
import { useLiveReload } from '@/lib/live'
import { newestBy, useLiveList } from '@/lib/useLiveList'
import { MESSAGE_STATUS, TEMPLATE_STATUS_TONE, TRIGGER_LABEL, messageStatus } from '@/lib/whatsapp'
import { ConnectModal } from './ConnectModal'
import { TemplateModal } from './TemplateModal'

const FILTERS: { id: WhatsAppMessageStatus | ''; label: string }[] = [
  { id: '', label: 'All' },
  { id: 'sent', label: 'Sent' },
  { id: 'failed', label: 'Failed' },
  { id: 'pending', label: 'Queued' },
]

// The message log's columns, for its loading placeholder.
const MESSAGE_COLUMNS: SkelColumn[] = [
  { label: 'To', cell: 'two' },
  { label: 'After', cell: 'text' },
  { label: 'Template', cell: 'text' },
  { label: 'Status', cell: 'pill' },
  { label: 'When', cell: 'text' },
  { cell: 'none' },
]

const newestMessage = newestBy<WhatsAppMessage>((m) => m.created_at)

/** WhatsApp: the client's own WhatsApp Business number, its templates, and the messages sent after campaign calls. */
export function WhatsAppPage({ clients, navigate }: { clients: Client[]; navigate: Navigate }) {
  const client = clients[0] // client logins only: their own client
  if (!client) {
    return (
      <div className="card">
        <EmptyState icon="users" title="No clients yet">
          Your workspace isn't set up yet. Contact your administrator.
        </EmptyState>
      </div>
    )
  }
  return <WhatsApp key={client.id} client={client} navigate={navigate} />
}

/** The connection, templates, and the message log: newest first, 50 at a time as the reader
 *  scrolls, kept live (queued messages go out within seconds, delivery reports follow). */
function WhatsApp({ client, navigate }: { client: Client; navigate: Navigate }) {
  const clientId = client.id
  const [data, setData] = useState<WhatsAppOverview | null>(null)
  const [filter, setFilter] = useState<WhatsAppMessageStatus | ''>('')
  const [error, setError] = useState('')
  const [connecting, setConnecting] = useState(false)
  const [openTemplate, setOpenTemplate] = useState<string | null>(null)
  const [syncing, setSyncing] = useState(false)
  const [busyId, setBusyId] = useState('')

  useEffect(() => {
    let cancelled = false
    api
      .whatsapp(clientId)
      .then((d) => !cancelled && setData(d))
      .catch((e) => !cancelled && setError(e instanceof Error ? e.message : String(e)))
    return () => {
      cancelled = true
    }
  }, [clientId])

  const top = useRef<HTMLDivElement>(null)
  const list = useLiveList<WhatsAppMessage>({
    query: filter,
    kind: 'whatsapp',
    fetchPage: (cursor) => api.whatsappMessages(clientId, { status: filter, cursor }),
    fetchIds: (ids) => api.whatsappMessages(clientId, { status: filter, ids }),
    compare: newestMessage,
    relevant: (n) => n.client_id === clientId,
    atTop: () => topInView(top.current),
  })
  const messages = list.items

  // The tiles' and filters' counts: again whenever a message changes.
  const countLoads = useRef(0)
  const loadCounts = useCallback(() => {
    const n = ++countLoads.current
    return api.whatsappCounts(clientId).then((counts) => n === countLoads.current && setData((d) => (d ? { ...d, counts } : d)))
  }, [clientId])
  useLiveReload('whatsapp', (n) => n.client_id === clientId, loadCounts)
  const messagesChanged = () => {
    list.refresh()
    void loadCounts().catch(() => {})
  }

  const account = data?.account ?? null

  const sync = async () => {
    setSyncing(true)
    setError('')
    try {
      setData(await api.syncWhatsAppTemplates(client.id))
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setSyncing(false)
    }
  }

  const disconnect = async () => {
    if (!confirm('Disconnect WhatsApp? Campaigns stop sending WhatsApp messages and the saved token is deleted. The message log stays.')) return
    try {
      await api.disconnectWhatsApp(client.id)
      setData(await api.whatsapp(client.id))
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  const resend = async (m: WhatsAppMessage) => {
    setBusyId(m.id)
    try {
      await api.resendWhatsApp(m.id)
      messagesChanged()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusyId('')
    }
  }

  const templates = data?.templates ?? []
  const ready = templates.filter((t) => t.ready).length
  const current = templates.find((t) => t.key === openTemplate) ?? null

  return (
    <>
      <PageHead
        eyebrow="Outreach"
        title="WhatsApp"
        description="Send an approved WhatsApp template from your own business number after campaign calls: when a lead doesn't pick up, or depending on how the call went. Each campaign chooses which template goes out for which outcome."
        actions={
          account && (
            <>
              <button className="btn btn-secondary" onClick={() => void sync()} disabled={syncing}>
                {syncing ? <Spinner /> : <Icon name="refresh" size={15} />} Refresh templates
              </button>
              <button className="btn btn-secondary" onClick={() => setConnecting(true)}>
                <Icon name="settings" size={15} /> Connection
              </button>
            </>
          )
        }
      />
      {error && (
        <div className="banner tone-red">
          <Icon name="alert" /> <span className="grow">{error}</span>
          <button className="btn btn-ghost btn-sm" onClick={() => setError('')}>
            Dismiss
          </button>
        </div>
      )}

      {!data ? (
        <Loading label="Loading WhatsApp">
          <div className="row-2-1 kb-layout">
            <div className="card">
              <div className="card-head">
                <span className="skel-stack grow">
                  <Skeleton w={150} h={13} />
                  <Skeleton w={200} h={10} />
                </span>
              </div>
              <ListSkeleton rows={4} label="" />
            </div>
            <div className="card">
              <div className="card-head">
                <Skeleton w={120} h={13} />
              </div>
              <ListSkeleton rows={3} icon={false} label="" />
            </div>
          </div>
          <div className="card">
            <TableSkeleton label="" columns={MESSAGE_COLUMNS} />
          </div>
        </Loading>
      ) : !account ? (
        <div className="card">
          <EmptyState
            icon="chat"
            title="Connect your WhatsApp Business number"
            action={
              <button className="btn btn-primary" onClick={() => setConnecting(true)}>
                <Icon name="link" size={15} /> Connect WhatsApp
              </button>
            }
          >
            Use your own number on Meta's WhatsApp Cloud API. You'll need its WhatsApp Business Account id, phone number id and an access token. Then pick, per campaign, which approved template goes to
            leads who don't answer, who are interested, who ask for a call back…
          </EmptyState>
        </div>
      ) : (
        <>
          {account.status === 'error' && (
            <div className="banner tone-red">
              <Icon name="alert" /> <span className="grow">{account.status_detail || 'Meta refused the connection.'}</span>
              <button className="btn btn-secondary btn-sm" onClick={() => setConnecting(true)}>
                Update token
              </button>
            </div>
          )}
          {!account.enabled && (
            <div className="banner tone-amber">
              <Icon name="pause" /> <span className="grow">WhatsApp messages are turned off: campaigns don't send any until you turn them back on.</span>
              <button className="btn btn-secondary btn-sm" onClick={() => setConnecting(true)}>
                Turn on
              </button>
            </div>
          )}

          <div className="row-2-1 kb-layout">
            <div className="card">
              <div className="card-head">
                <div className="grow">
                  <h3>Message templates</h3>
                  <p>
                    {ready} of {templates.length} ready to send
                    {account.templates_synced_at ? ` · refreshed ${timeAgo(account.templates_synced_at)}` : ''}
                  </p>
                </div>
              </div>
              {templates.length === 0 ? (
                <EmptyState icon="fileText" tone="gray" title="No templates yet">
                  Create a template in WhatsApp Manager and wait for Meta to approve it (usually minutes), then click Refresh templates.
                </EmptyState>
              ) : (
                <ul className="doc-list">
                  {templates.map((t) => (
                    <li key={t.key}>
                      <button className="doc-item" onClick={() => setOpenTemplate(t.key)}>
                        <span className="doc-icon">
                          <Icon name="chat" size={17} />
                        </span>
                        <span className="grow" style={{ minWidth: 0 }}>
                          <span className="cell-title truncate" style={{ display: 'block' }}>
                            {t.name}
                          </span>
                          <span className="cell-sub truncate" style={{ display: 'block' }}>
                            {t.body.replace(/\s+/g, ' ').slice(0, 160) || '(no text)'}
                          </span>
                          <span className="doc-meta">
                            <TemplateBadge t={t} />
                            <Badge tone="gray">{t.language}</Badge>
                            <span>{t.category.toLowerCase()}</span>
                            {t.slots.length > 0 && <span>· {t.slots.length === 1 ? '1 variable' : `${t.slots.length} variables`}</span>}
                          </span>
                        </span>
                        <Icon name="chevronRight" size={16} />
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="card">
              <div className="card-head">
                <div className="grow">
                  <h3>Your number</h3>
                  <p>Messages go out from it</p>
                </div>
                <Badge tone={account.status === 'ok' ? (account.enabled ? 'green' : 'amber') : 'red'} dot>
                  {account.status !== 'ok' ? 'Needs attention' : account.enabled ? 'On' : 'Off'}
                </Badge>
              </div>
              <div className="card-body">
                <div className="kv-rows wa-facts">
                  <Fact label="Name" value={account.verified_name || '–'} />
                  <Fact label="Number" value={account.display_phone || '–'} mono />
                  <Fact label="Quality" value={account.quality_rating ? account.quality_rating.toLowerCase() : '–'} />
                  <Fact label="Business Account id" value={account.business_account_id} mono />
                  <Fact label="Phone number id" value={account.phone_number_id} mono />
                  <Fact label="Access token" value={account.token_set ? `Saved ${account.token_hint}` : 'Missing'} mono />
                  <Fact label="Delivery reports" value={account.delivery_reports ? 'On' : 'Off: add the App secret in Connection'} />
                </div>
                <div className={`campaign-tiles wa-counts${account.delivery_reports ? ' four' : ''}`}>
                  {[
                    { key: 'sent', ...MESSAGE_STATUS.sent, value: data.counts.sent },
                    ...(account.delivery_reports ? [{ key: 'delivered', label: 'Delivered', tone: 'green' as const, value: data.counts.delivered }] : []),
                    { key: 'failed', ...MESSAGE_STATUS.failed, value: data.counts.failed },
                    { key: 'pending', ...MESSAGE_STATUS.pending, value: data.counts.pending },
                  ].map((t) => (
                    <div key={t.key} className="campaign-tile">
                      <span className="label">
                        <span className={`dot tone-${t.tone}`} aria-hidden="true" />
                        {t.label}
                      </span>
                      <span className="value">{(t.value ?? 0).toLocaleString()}</span>
                    </div>
                  ))}
                </div>
                <p className="muted small" style={{ margin: '14px 0 0' }}>
                  Choose templates per campaign: Campaigns → a campaign → WhatsApp follow-ups, or when you create one.
                </p>
                <div className="row" style={{ gap: 8, marginTop: 14 }}>
                  <button className="btn btn-secondary btn-sm" onClick={() => navigate({ page: 'campaigns' })}>
                    <Icon name="megaphone" size={14} /> Campaigns
                  </button>
                  <button className="btn btn-ghost btn-sm" onClick={() => void disconnect()}>
                    Disconnect
                  </button>
                </div>
              </div>
            </div>
          </div>

          <NewRowsButton count={list.fresh} one="message" many="messages" onShow={list.showFresh} />
          <div className="card" style={{ marginTop: 'var(--gap)' }} ref={top}>
            <div className="card-head">
              <div className="grow">
                <h3>Messages</h3>
                <p>
                  Sent after campaign calls, newest first.{' '}
                  {account.delivery_reports
                    ? '“Sent” means Meta accepted it; Delivered, Read and Held back come from its delivery reports.'
                    : '“Sent” means Meta accepted it, not that it was delivered: turn on delivery reports in Connection to see that.'}
                </p>
              </div>
            </div>
            <div className="table-toolbar">
              <div className="segmented" role="group" aria-label="Message status">
                {FILTERS.map((f) => (
                  <button key={f.id || 'all'} className={filter === f.id ? 'active' : ''} aria-pressed={filter === f.id} onClick={() => setFilter(f.id)}>
                    {f.label}
                    {f.id && data.counts[f.id] ? <span className="seg-count">{data.counts[f.id]}</span> : null}
                  </button>
                ))}
              </div>
              <span className="muted small" style={{ marginLeft: 'auto' }} aria-live="polite">
                {list.total != null ? (
                  `${list.total.toLocaleString()} ${filter ? 'matching' : list.total === 1 ? 'message' : 'messages'}`
                ) : list.error ? null : (
                  <Skeleton w={56} h={10} />
                )}
              </span>
            </div>
            {list.error ? (
              <EmptyState
                icon="alert"
                tone="red"
                title="Couldn’t load the messages"
                action={
                  <button className="btn btn-secondary btn-sm" onClick={list.retry}>
                    Try again
                  </button>
                }
              >
                {list.error}
              </EmptyState>
            ) : !messages ? (
              <TableSkeleton label="Loading messages" columns={MESSAGE_COLUMNS} rows={5} />
            ) : messages.length === 0 && !list.reloading && !list.fresh ? (
              filter ? (
                <EmptyState
                  icon="chat"
                  tone="gray"
                  title="No messages here"
                  action={
                    <button className="btn btn-secondary btn-sm" onClick={() => setFilter('')}>
                      Show all messages
                    </button>
                  }
                >
                  No message is “{FILTERS.find((f) => f.id === filter)?.label}” right now.
                </EmptyState>
              ) : (
                <EmptyState icon="chat" tone="gray" title="No messages yet">
                  Messages appear here once a campaign with WhatsApp follow-ups finishes calls.
                </EmptyState>
              )
            ) : (
              <>
              <div className={`table-wrap${list.reloading ? ' is-reloading' : ''}`} aria-busy={list.reloading || undefined}>
                <table>
                  <thead>
                    <tr>
                      <th>To</th>
                      <th>After</th>
                      <th>Template</th>
                      <th>Status</th>
                      <th>When</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {messages.map((m) => {
                      const st = messageStatus(m)
                      return (
                        <tr key={m.id}>
                          <td>
                            <span className="cell-title" style={{ display: 'block' }}>
                              {m.lead_name || m.to_phone}
                            </span>
                            {m.lead_name && <span className="cell-sub mono">{m.to_phone}</span>}
                          </td>
                          <td>
                            <span style={{ display: 'block' }}>{TRIGGER_LABEL[m.trigger] ?? m.trigger}</span>
                            {m.campaign_name && <span className="cell-sub truncate">{m.campaign_name}</span>}
                          </td>
                          <td className="wa-msg-cell">
                            {m.kind === 'text' ? (
                              <span className="small" style={{ display: 'block' }}>
                                Text reply
                              </span>
                            ) : (
                              <span className="mono small" style={{ display: 'block' }}>
                                {m.template}
                              </span>
                            )}
                            {m.preview && (
                              <span className="cell-sub wa-preview" title={m.preview}>
                                {m.preview}
                              </span>
                            )}
                          </td>
                          <td>
                            <Badge tone={st.tone} dot title={m.error || undefined}>
                              {st.label}
                            </Badge>
                            {m.error && <span className="cell-sub wa-error">{m.status === 'pending' ? `Retrying: ${m.error}` : m.error}</span>}
                            {m.reply && <span className="cell-sub">Tapped “{m.reply}”</span>}
                          </td>
                          <td className="muted small nowrap" title={formatDate(m.created_at, true)}>
                            {timeAgo(m.sent_at ?? m.created_at)}
                          </td>
                          <td className="num">
                            {m.status === 'failed' && (
                              <button
                                className="btn btn-ghost btn-sm"
                                onClick={() => void resend(m)}
                                disabled={busyId === m.id}
                                aria-label={`Send the message to ${m.lead_name || m.to_phone} again`}
                              >
                                {busyId === m.id ? <Spinner /> : <Icon name="refresh" size={13} />} Retry
                              </button>
                            )}
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
              {!list.reloading && (
                <ListEnd hasMore={list.hasMore} more={list.more} onMore={list.loadMore} onRetry={list.retryMore} count={messages.length} noun="messages" />
              )}
              </>
            )}
          </div>
        </>
      )}

      {connecting && data && (
        <ConnectModal
          clientId={client.id}
          account={account}
          webhook={data.webhook}
          onClose={() => setConnecting(false)}
          onSaved={(d) => {
            setData(d)
            setConnecting(false)
          }}
        />
      )}
      {current && data && (
        <TemplateModal
          clientId={client.id}
          template={current}
          variables={data.variables}
          onClose={() => setOpenTemplate(null)}
          onSaved={setData}
          onSent={messagesChanged}
        />
      )}
    </>
  )
}

function TemplateBadge({ t }: { t: WhatsAppTemplate }) {
  if (t.status !== 'APPROVED') return <Badge tone={TEMPLATE_STATUS_TONE[t.status] ?? 'gray'}>{t.status.toLowerCase().replace('_', ' ')}</Badge>
  if (t.problem) return <Badge tone="gray" title={t.problem}>Can’t send</Badge>
  if (!t.ready) return <Badge tone="amber" title={t.not_ready}>Needs variables</Badge>
  return (
    <Badge tone="green" dot>
      Ready
    </Badge>
  )
}

function Fact({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="wa-fact">
      <span className="muted small">{label}</span>
      <span className={`truncate${mono ? ' mono small' : ''}`} title={value}>
        {value}
      </span>
    </div>
  )
}
