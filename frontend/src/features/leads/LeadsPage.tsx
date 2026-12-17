import { useCallback, useEffect, useRef, useState } from 'react'
import type { Navigate } from '@/app/routes'
import { Icon } from '@/components/Icon'
import { ListEnd } from '@/components/ListEnd'
import { Modal } from '@/components/Modal'
import { NewRowsButton } from '@/components/NewRowsButton'
import { Skeleton, TableSkeleton } from '@/components/Skeleton'
import { Avatar, Badge, EmptyState, Field, IconChip, PageHead, Spinner } from '@/components/ui'
import { api, type Client, type Lead, type LeadCounts, type LeadInput, type LeadSource, type LeadStatus } from '@/lib/api'
import { timeAgo } from '@/lib/format'
import { topInView, useDebounced } from '@/lib/hooks'
import { LEAD_STATUS, OUTCOME, SOURCE, leadName, sourceLabel } from '@/lib/leads'
import { useLiveReload } from '@/lib/live'
import { newestBy, useLiveList } from '@/lib/useLiveList'
import { ImportLeadsModal } from './ImportLeadsModal'
import { LeadModal } from './LeadModal'

type Filter = LeadStatus | 'do_not_call' | ''

const FILTERS: { id: Filter; label: string }[] = [
  { id: '', label: 'All' },
  { id: 'new', label: 'New' },
  { id: 'existing', label: 'Already in CRM' },
  { id: 'queued', label: 'Queued' },
  { id: 'calling', label: 'Calling' },
  { id: 'answered', label: 'Answered' },
  { id: 'no_answer', label: 'No answer' },
  { id: 'unreachable', label: 'Unreachable' },
  { id: 'do_not_call', label: 'Do not call' },
]

const newestLead = newestBy<Lead>((lead) => lead.created_at)

/** The people a client's agents call: CSV imports, hand-added leads and inbound callers (later: the CRM). */
export function LeadsPage({ clients, navigate }: { clients: Client[]; navigate: Navigate }) {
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
  return <Leads key={client.id} client={client} navigate={navigate} />
}

/** Newest first, 50 at a time as the reader scrolls, kept live: statuses change as campaigns call. */
function Leads({ client, navigate }: { client: Client; navigate: Navigate }) {
  const clientId = client.id
  const [status, setStatus] = useState<Filter>('')
  const [source, setSource] = useState<LeadSource | ''>('')
  const [query, setQuery] = useState('')
  const q = useDebounced(query.trim(), 300) // search as you type, without a request per keystroke
  const [adding, setAdding] = useState(false)
  const [importing, setImporting] = useState(false)
  const [openId, setOpenId] = useState<string | null>(null)
  const top = useRef<HTMLDivElement>(null)
  const filtered = Boolean(status || source || q)

  const list = useLiveList<Lead>({
    query: JSON.stringify([status, source, q]),
    kind: 'lead',
    fetchPage: (cursor) => api.leads(clientId, { status, source, q, cursor }),
    fetchIds: (ids) => api.leads(clientId, { status, source, q, ids }),
    compare: newestLead,
    relevant: (n) => n.client_id === clientId,
    atTop: () => topInView(top.current),
  })
  const leads = list.items

  // The chips' counts (search and source applied): again whenever a lead changes.
  const [counts, setCounts] = useState<LeadCounts | null>(null)
  const countLoads = useRef(0)
  const loadCounts = useCallback(() => {
    const n = ++countLoads.current
    return api.leadCounts(clientId, { source, q }).then((c) => n === countLoads.current && setCounts(c))
  }, [clientId, source, q])
  useEffect(() => {
    loadCounts().catch(() => {}) // the chips show "–" until a later load works
  }, [loadCounts])
  useLiveReload('lead', (n) => n.client_id === clientId, loadCounts)

  const changed = () => {
    list.refresh()
    void loadCounts().catch(() => {})
  }
  const all = counts ? Object.entries(counts).reduce((sum, [k, n]) => (k === 'do_not_call' ? sum : sum + n), 0) : null
  const clearFilters = () => {
    setStatus('')
    setSource('')
    setQuery('')
  }

  return (
    <>
      <PageHead
        eyebrow="Outreach"
        title="Leads"
        description="The people your agents call. Only new leads, never called before, go into campaigns, so nobody is called twice by mistake."
        actions={
          <>
            <button className="btn btn-secondary" onClick={() => setImporting(true)}>
              <Icon name="upload" /> Import CSV
            </button>
            <button className="btn btn-primary" onClick={() => setAdding(true)}>
              <Icon name="plus" /> Add lead
            </button>
          </>
        }
      />

      <div className="filter-chips" role="tablist" aria-label="Lead status">
        {FILTERS.map((f) => {
          const n = f.id === '' ? all : (counts?.[f.id] ?? null)
          return (
            <button key={f.id || 'all'} role="tab" aria-selected={status === f.id} className={`filter-chip${status === f.id ? ' active' : ''}`} onClick={() => setStatus(f.id)}>
              {f.id && f.id !== 'do_not_call' && <span className={`dot tone-${LEAD_STATUS[f.id].tone}`} aria-hidden="true" />}
              {f.label}
              <span className="n">{n != null ? n.toLocaleString() : '–'}</span>
            </button>
          )
        })}
      </div>

      <NewRowsButton count={list.fresh} one="lead" many="leads" onShow={list.showFresh} />
      <div className="card" ref={top}>
        <div className="table-toolbar">
          <div className="input-icon">
            <Icon name="search" size={15} />
            <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search name, phone or email" aria-label="Search leads" />
          </div>
          <select value={source} onChange={(e) => setSource(e.target.value as LeadSource | '')} aria-label="Source">
            <option value="">All sources</option>
            {(Object.keys(SOURCE) as LeadSource[]).map((s) => (
              <option key={s} value={s}>
                {SOURCE[s]}
              </option>
            ))}
          </select>
          <span className="muted small" style={{ marginLeft: 'auto' }} aria-live="polite">
            {list.total != null ? (
              `${list.total.toLocaleString()} ${filtered ? 'matching' : list.total === 1 ? 'lead' : 'leads'}`
            ) : list.error ? null : (
              <Skeleton w={56} h={10} />
            )}
          </span>
        </div>

        {list.error ? (
          <EmptyState
            icon="alert"
            tone="red"
            title="Couldn’t load the leads"
            action={
              <button className="btn btn-secondary btn-sm" onClick={list.retry}>
                Try again
              </button>
            }
          >
            {list.error}
          </EmptyState>
        ) : !leads ? (
          <TableSkeleton
            label="Loading leads"
            rows={10}
            columns={[
              { label: 'Lead', cell: 'avatar' },
              { label: 'Phone', cell: 'text' },
              { label: 'Status', cell: 'pill' },
              { label: 'Outcome', cell: 'pill' },
              { label: 'Source', cell: 'text' },
              { label: 'Calls', cell: 'num' },
              { label: 'Last call', cell: 'num' },
            ]}
          />
        ) : leads.length === 0 && !list.reloading && !list.fresh ? (
          filtered ? (
            <EmptyState
              icon="search"
              tone="gray"
              title="No matching leads"
              action={
                <button className="btn btn-secondary btn-sm" onClick={clearFilters}>
                  Clear search and filters
                </button>
              }
            >
              Nothing matches {q ? `“${q}”` : 'these filters'}. Search by name, any part of the phone number, or email.
            </EmptyState>
          ) : (
            <EmptyState
              icon="idCard"
              title="No leads yet"
              action={
                <span className="row" style={{ gap: 8, justifyContent: 'center' }}>
                  <button className="btn btn-primary" onClick={() => setImporting(true)}>
                    <Icon name="upload" /> Import CSV
                  </button>
                  <button className="btn btn-secondary" onClick={() => setAdding(true)}>
                    <Icon name="plus" /> Add lead
                  </button>
                </span>
              }
            >
              Import a spreadsheet of leads (phone number plus any other columns), or add one by hand. People who call your numbers are added too.
            </EmptyState>
          )
        ) : (
          <>
            <div className={`table-wrap${list.reloading ? ' is-reloading' : ''}`} aria-busy={list.reloading || undefined}>
              <table>
                <thead>
                  <tr>
                    <th>Lead</th>
                    <th>Phone</th>
                    <th>Status</th>
                    <th>Outcome</th>
                    <th>Source</th>
                    <th className="num">Calls</th>
                    <th className="num">Last call</th>
                  </tr>
                </thead>
                <tbody>
                  {leads.map((lead) => (
                    <LeadRow key={lead.id} lead={lead} onOpen={() => setOpenId(lead.id)} />
                  ))}
                </tbody>
              </table>
            </div>
            {!list.reloading && <ListEnd hasMore={list.hasMore} more={list.more} onMore={list.loadMore} onRetry={list.retryMore} count={leads.length} noun="leads" />}
          </>
        )}
      </div>

      {adding && (
        <AddLeadModal
          client={client}
          onClose={() => setAdding(false)}
          onAdded={() => {
            setAdding(false)
            changed()
          }}
        />
      )}
      {importing && <ImportLeadsModal client={client} onClose={() => setImporting(false)} onImported={changed} />}
      {openId && <LeadModal key={openId} leadId={openId} client={client} navigate={navigate} onClose={() => setOpenId(null)} onChanged={changed} />}
    </>
  )
}

function LeadRow({ lead, onOpen }: { lead: Lead; onOpen: () => void }) {
  const name = leadName(lead)
  const st = LEAD_STATUS[lead.status] ?? LEAD_STATUS.new
  return (
    <tr
      className="clickable"
      tabIndex={0}
      onClick={onOpen}
      onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && (e.preventDefault(), onOpen())}
      aria-label={`Open ${name || lead.phone}`}
    >
      <td>
        <span className="row" style={{ flexWrap: 'nowrap', gap: 10 }}>
          <Avatar name={name || lead.phone.slice(-4)} seed={lead.id} size="sm" />
          <span style={{ minWidth: 0 }}>
            <span className="cell-title truncate" style={{ display: 'block', maxWidth: 240 }}>
              {name || <span className="faint">No name</span>}
            </span>
            {lead.email && <span className="cell-sub truncate">{lead.email}</span>}
          </span>
        </span>
      </td>
      <td className="mono nowrap">{lead.phone}</td>
      <td>
        <span className="row nowrap" style={{ gap: 6, flexWrap: 'nowrap' }}>
          <Badge tone={st.tone} dot title={st.hint}>
            {st.label}
          </Badge>
          {lead.do_not_call && (
            <Badge tone="red" title="Never called by campaigns">
              DNC
            </Badge>
          )}
        </span>
      </td>
      <td>{lead.outcome ? <Badge tone={OUTCOME[lead.outcome].tone}>{OUTCOME[lead.outcome].label}</Badge> : <span className="faint">–</span>}</td>
      <td className="muted nowrap">{sourceLabel(lead)}</td>
      <td className="num">{lead.attempts}</td>
      <td className="num muted nowrap">{lead.last_called_at ? timeAgo(lead.last_called_at) : '–'}</td>
    </tr>
  )
}

function AddLeadModal({ client, onClose, onAdded }: { client: Client; onClose: () => void; onAdded: () => void }) {
  const [value, setValue] = useState<LeadInput>({ phone: '', first_name: '', last_name: '', email: '', notes: '', fields: {} })
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const save = async () => {
    setSaving(true)
    setError('')
    try {
      await api.addLead(client.id, value)
      onAdded()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
      setSaving(false)
    }
  }
  return (
    <Modal
      size="md"
      title="Add a lead"
      subtitle={client.name}
      leading={<IconChip icon="idCard" tone="brand" />}
      onClose={onClose}
      footer={
        <>
          <span className="error-text">{error}</span>
          <span className="row" style={{ gap: 8, flexWrap: 'nowrap' }}>
            <button className="btn btn-ghost" onClick={onClose}>
              Cancel
            </button>
            <button className="btn btn-primary" onClick={save} disabled={saving || value.phone.replace(/\D/g, '').length < 8}>
              {saving ? <Spinner /> : <Icon name="plus" size={15} />} Add lead
            </button>
          </span>
        </>
      }
    >
      <div className="section-body line-form">
        <Field label="Phone number *" hint="Indian numbers can skip +91." wide>
          <input value={value.phone} onChange={(e) => setValue({ ...value, phone: e.target.value })} inputMode="tel" placeholder="98765 43210" autoFocus />
        </Field>
        <Field label="First name">
          <input value={value.first_name} onChange={(e) => setValue({ ...value, first_name: e.target.value })} />
        </Field>
        <Field label="Last name">
          <input value={value.last_name} onChange={(e) => setValue({ ...value, last_name: e.target.value })} />
        </Field>
        <Field label="Email" wide>
          <input type="email" value={value.email} onChange={(e) => setValue({ ...value, email: e.target.value })} />
        </Field>
        <Field label="Notes" wide hint="Only your team sees these; the agent doesn't.">
          <textarea rows={2} value={value.notes} onChange={(e) => setValue({ ...value, notes: e.target.value })} />
        </Field>
      </div>
    </Modal>
  )
}
