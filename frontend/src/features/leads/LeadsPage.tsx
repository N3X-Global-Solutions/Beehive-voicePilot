import { useEffect, useState } from 'react'
import type { Navigate } from '@/app/routes'
import { Icon } from '@/components/Icon'
import { Modal } from '@/components/Modal'
import { TableSkeleton } from '@/components/Skeleton'
import { Avatar, Badge, EmptyState, Field, IconChip, PageHead, Spinner } from '@/components/ui'
import { api, type Client, type LeadInput, type LeadList, type LeadSource, type LeadStatus } from '@/lib/api'
import { timeAgo } from '@/lib/format'
import { LEAD_STATUS, OUTCOME, SOURCE, leadName, sourceLabel } from '@/lib/leads'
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

/** The people a client's agents call: CSV imports, hand-added leads and inbound callers (later: the CRM). */
export function LeadsPage({ clients, navigate }: { clients: Client[]; navigate: Navigate }) {
  const client = clients[0] // client logins only: their own client
  const [status, setStatus] = useState<Filter>('')
  const [source, setSource] = useState<LeadSource | ''>('')
  const [query, setQuery] = useState('')
  const [q, setQ] = useState('')
  const [list, setList] = useState<LeadList | null>(null)
  const [error, setError] = useState('')
  const [refresh, setRefresh] = useState(0)
  const [adding, setAdding] = useState(false)
  const [importing, setImporting] = useState(false)
  const [openId, setOpenId] = useState<string | null>(null)
  const clientId = client?.id

  // Search as you type, without a request per keystroke.
  useEffect(() => {
    const t = setTimeout(() => setQ(query.trim()), 300)
    return () => clearTimeout(t)
  }, [query])

  useEffect(() => {
    if (!clientId) return
    let cancelled = false
    const load = () =>
      api
        .leads(clientId, { status, source, q, limit: 500 })
        .then((r) => {
          if (!cancelled) {
            setList(r)
            setError('')
          }
        })
        .catch((e) => !cancelled && setError(e instanceof Error ? e.message : String(e)))
    void load()
    const id = setInterval(load, 10000) // statuses change while campaigns run
    return () => {
      cancelled = true
      clearInterval(id)
    }
  }, [clientId, status, source, q, refresh])

  const reload = () => setRefresh((n) => n + 1)
  const counts = list?.counts
  const total = counts ? Object.entries(counts).reduce((s, [k, n]) => (k === 'do_not_call' ? s : s + n), 0) : 0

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
          const n = f.id === '' ? total : (counts?.[f.id] ?? 0)
          return (
            <button key={f.id || 'all'} role="tab" aria-selected={status === f.id} className={`filter-chip${status === f.id ? ' active' : ''}`} onClick={() => setStatus(f.id)}>
              {f.id && f.id !== 'do_not_call' && <span className={`dot tone-${LEAD_STATUS[f.id].tone}`} aria-hidden="true" />}
              {f.label}
              <span className="n">{counts ? n.toLocaleString() : '–'}</span>
            </button>
          )
        })}
      </div>

      <div className="card">
        <div className="table-toolbar">
          <div className="input-icon">
            <Icon name="search" size={15} />
            <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search name, phone or email" />
          </div>
          <select value={source} onChange={(e) => setSource(e.target.value as LeadSource | '')} aria-label="Source">
            <option value="">All sources</option>
            {(Object.keys(SOURCE) as LeadSource[]).map((s) => (
              <option key={s} value={s}>
                {SOURCE[s]}
              </option>
            ))}
          </select>
          <span className="muted small" style={{ marginLeft: 'auto' }}>
            {list ? `${Math.min(list.items.length, list.total).toLocaleString()} of ${list.total.toLocaleString()}` : ''}
          </span>
        </div>

        {error && (
          <div className="banner tone-red" style={{ margin: 16 }}>
            <Icon name="alert" /> <span className="grow">{error}</span>
          </div>
        )}

        {!list ? (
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
        ) : total === 0 && !q && !source ? (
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
        ) : list.items.length === 0 ? (
          <EmptyState icon="search" tone="gray" title="No matching leads">
            Try a different filter or search.
          </EmptyState>
        ) : (
          <div className="table-wrap">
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
                {list.items.map((lead) => {
                  const name = leadName(lead)
                  const st = LEAD_STATUS[lead.status] ?? LEAD_STATUS.new
                  return (
                    <tr key={lead.id} className="clickable" tabIndex={0} onClick={() => setOpenId(lead.id)} onKeyDown={(e) => e.key === 'Enter' && setOpenId(lead.id)}>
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
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {adding && (
        <AddLeadModal
          client={client}
          onClose={() => setAdding(false)}
          onAdded={() => {
            setAdding(false)
            reload()
          }}
        />
      )}
      {importing && <ImportLeadsModal client={client} onClose={() => setImporting(false)} onImported={reload} />}
      {openId && <LeadModal key={openId} leadId={openId} client={client} navigate={navigate} onClose={() => setOpenId(null)} onChanged={reload} />}
    </>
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
