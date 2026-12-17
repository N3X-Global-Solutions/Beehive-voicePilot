import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { Navigate } from '@/app/routes'
import { Icon } from '@/components/Icon'
import { Modal } from '@/components/Modal'
import { Avatar, Badge, EmptyState, Field, Spinner, Toggle } from '@/components/ui'
import { CallTable } from '@/features/calls/CallTable'
import { agentIndex } from '@/features/calls/useCalls'
import { api, type CallSession, type Client, type Lead } from '@/lib/api'
import { formatDate, timeAgo } from '@/lib/format'
import { useLiveReload } from '@/lib/live'
import { LEAD_STATUS, OUTCOME, crmLink, leadName, sourceLabel } from '@/lib/leads'

type Detail = Lead & { calls: CallSession[]; crm_url?: string }

/** One lead: what we know, what the agent learned on its calls, edit, call now, history. Kept
 *  current as its calls happen (live updates), so status and summary arrive by themselves. */
export function LeadModal({
  leadId,
  client,
  navigate,
  onClose,
  onChanged,
}: {
  leadId: string
  client: Client
  navigate: Navigate
  onClose: () => void
  /** After an edit, reset or call here: the page behind may want to refresh. */
  onChanged?: () => void
}) {
  const [lead, setLead] = useState<Detail | null>(null)
  const [form, setForm] = useState<Detail | null>(null)
  const [busy, setBusy] = useState('')
  const [notice, setNotice] = useState<{ text: string; error?: boolean } | null>(null)
  const [agentId, setAgentId] = useState(client.agents[0]?.id ?? '')
  const [lineId, setLineId] = useState(client.phone_lines.find((l) => l.status === 'ok')?.id ?? client.phone_lines[0]?.id ?? '')
  const agents = useMemo(() => agentIndex([client]), [client])

  // The latest load wins: an older response that arrives late is dropped.
  const loads = useRef(0)
  const load = useCallback(() => {
    const n = ++loads.current
    return api
      .lead(leadId)
      .then((d) => {
        if (n !== loads.current) return
        setLead(d)
        setForm((f) => f ?? d)
      })
      .catch((e) => n === loads.current && setNotice({ text: e instanceof Error ? e.message : String(e), error: true }))
  }, [leadId])

  useEffect(() => {
    void load()
    return () => {
      loads.current += 1 // closed: ignore what's still on its way
    }
  }, [load])

  // This lead changed, or one of its calls did (status as it rings, the summary after).
  useLiveReload(['lead', 'call'], (n) => (n.kind === 'lead' ? n.id === leadId : n.lead_id === leadId), load)

  const run = async (key: string, fn: () => Promise<unknown>, done?: string) => {
    setBusy(key)
    setNotice(null)
    try {
      await fn()
      void load()
      onChanged?.()
      if (done) setNotice({ text: done })
      return true
    } catch (e) {
      setNotice({ text: e instanceof Error ? e.message : String(e), error: true })
      return false
    } finally {
      setBusy('')
    }
  }

  if (!lead || !form) {
    return (
      <Modal title="Lead" onClose={onClose} size="md">
        <div className="splash" style={{ minHeight: 200 }}>
          {notice?.error ? <span className="error-text">{notice.text}</span> : <Spinner />}
        </div>
      </Modal>
    )
  }

  const name = leadName(lead)
  const st = LEAD_STATUS[lead.status] ?? LEAD_STATUS.new
  const dirty = ['phone', 'first_name', 'last_name', 'email', 'notes', 'do_not_call'].some((k) => form[k as keyof Lead] !== lead[k as keyof Lead]) || JSON.stringify(form.fields) !== JSON.stringify(lead.fields)
  const busyLead = lead.status === 'queued' || lead.status === 'calling'
  const fieldEntries = Object.entries(form.fields)
  const link = crmLink(lead)

  return (
    <Modal
      title={name || lead.phone}
      subtitle={`${name ? `${lead.phone} · ` : ''}${sourceLabel(lead)} · added ${formatDate(lead.created_at)}`}
      leading={<Avatar name={name || lead.phone.slice(-4)} seed={lead.id} />}
      onClose={onClose}
      actions={
        <span className="row" style={{ gap: 6, flexWrap: 'nowrap' }}>
          {link && (
            <a className="btn btn-ghost btn-sm" href={link.url} target="_blank" rel="noreferrer">
              <Icon name="arrowUpRight" size={14} /> {link.label}
            </a>
          )}
          <Badge tone={st.tone} dot title={st.hint}>
            {st.label}
          </Badge>
          {lead.outcome && <Badge tone={OUTCOME[lead.outcome].tone}>{OUTCOME[lead.outcome].label}</Badge>}
        </span>
      }
      footer={
        <>
          <span className={notice?.error ? 'error-text' : 'muted small'}>{notice?.text}</span>
          <span className="row" style={{ gap: 8, flexWrap: 'nowrap' }}>
            <button
              className="btn btn-danger btn-sm"
              disabled={!!busy || lead.status === 'calling'}
              onClick={() => {
                if (!confirm(`Delete ${name || lead.phone}? Their calls stay in the call logs.`)) return
                void run('delete', () => api.deleteLead(lead.id)).then((ok) => ok && onClose())
              }}
            >
              <Icon name="trash" size={14} /> Delete
            </button>
            <button className="btn btn-ghost btn-sm" disabled={!dirty || !!busy} onClick={() => setForm(lead)}>
              Discard
            </button>
            <button
              className="btn btn-primary btn-sm"
              disabled={!dirty || !!busy}
              onClick={() =>
                void run(
                  'save',
                  async () => {
                    const saved = await api.updateLead(lead.id, form)
                    setForm({ ...saved, calls: lead.calls })
                  },
                  'Saved.',
                )
              }
            >
              {busy === 'save' ? <Spinner /> : null} Save
            </button>
          </span>
        </>
      }
    >
      <div className="lead-grid">
        <section className="lead-main">
          {(lead.summary || lead.callback_time || lead.outcome) && (
            <div className="lead-insight">
              <div className="detail-section-title">From the last call</div>
              {lead.summary && <p>{lead.summary}</p>}
              <div className="row" style={{ gap: 6 }}>
                {lead.outcome && <Badge tone={OUTCOME[lead.outcome].tone}>{OUTCOME[lead.outcome].label}</Badge>}
                {lead.callback_time && (
                  <Badge tone="blue" icon="clock">
                    Call back: {lead.callback_time}
                  </Badge>
                )}
                {lead.last_called_at && <span className="muted small">{timeAgo(lead.last_called_at)}</span>}
              </div>
            </div>
          )}

          <div className="detail-section-title">Details</div>
          <div className="section-body lead-form">
            <Field label="Phone">
              <input value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} inputMode="tel" />
            </Field>
            <Field label="Email">
              <input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
            </Field>
            <Field label="First name">
              <input value={form.first_name} onChange={(e) => setForm({ ...form, first_name: e.target.value })} />
            </Field>
            <Field label="Last name">
              <input value={form.last_name} onChange={(e) => setForm({ ...form, last_name: e.target.value })} />
            </Field>
            {fieldEntries.map(([k, v]) => (
              <Field
                key={k}
                label={
                  <span className="row" style={{ gap: 6 }}>
                    <code className="var-chip">{`{{${k}}}`}</code>
                    <button
                      type="button"
                      className="row-link small"
                      onClick={() => {
                        const next = { ...form.fields }
                        delete next[k]
                        setForm({ ...form, fields: next })
                      }}
                    >
                      remove
                    </button>
                  </span>
                }
              >
                <input value={v} onChange={(e) => setForm({ ...form, fields: { ...form.fields, [k]: e.target.value } })} />
              </Field>
            ))}
            <Field label="Notes" wide hint="Only your team sees these.">
              <textarea rows={2} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} />
            </Field>
            <div className="wide">
              <Toggle
                checked={form.do_not_call}
                onChange={(v) => setForm({ ...form, do_not_call: v })}
                label="Do not call"
                hint="Never added to campaigns, and can't be called from here. Set automatically if they ask not to be called."
              />
            </div>
          </div>
        </section>

        <aside className="lead-side">
          <div className="detail-section-title">Call now</div>
          {client.phone_lines.length === 0 ? (
            <p className="muted small">
              Add a phone number first (
              <button className="row-link" style={{ display: 'inline' }} onClick={() => navigate({ page: 'numbers' })}>
                Phone numbers
              </button>
              ).
            </p>
          ) : (
            <div className="stack-sm">
              <select value={agentId} onChange={(e) => setAgentId(e.target.value)} aria-label="Agent">
                {client.agents.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name}
                  </option>
                ))}
              </select>
              <select value={lineId} onChange={(e) => setLineId(e.target.value)} aria-label="Call from">
                {client.phone_lines.map((l) => (
                  <option key={l.id} value={l.id}>
                    From {l.number}
                    {l.label ? ` · ${l.label}` : ''}
                  </option>
                ))}
              </select>
              <button
                className="btn btn-primary"
                disabled={!!busy || busyLead || lead.do_not_call || !agentId || !lineId}
                onClick={() => void run('call', () => api.callLead(lead.id, agentId, lineId), 'Calling… the result shows here when the call ends.')}
              >
                {busy === 'call' ? <Spinner /> : <Icon name="phone" size={15} />} Call {name.split(' ')[0] || 'now'}
              </button>
              {lead.do_not_call && <span className="muted small">Marked do not call.</span>}
              {busyLead && <span className="muted small">In a running campaign or on a call.</span>}
            </div>
          )}

          <div className="detail-section-title" style={{ marginTop: 22 }}>
            Status
          </div>
          <p className="muted small" style={{ marginBottom: 10 }}>
            {st.hint}. {lead.attempts} call{lead.attempts === 1 ? '' : 's'} so far.
          </p>
          {lead.status !== 'new' && (
            <button
              className="btn btn-secondary btn-sm"
              disabled={!!busy || busyLead}
              title="Old leads are left out of campaigns. Make this one new so the next campaign calls it."
              onClick={() => void run('reset', () => api.resetLead(lead.id), 'Marked as new: the next campaign will include it.')}
            >
              <Icon name="refresh" size={14} /> Mark as new
            </button>
          )}
        </aside>
      </div>

      <div className="lead-calls">
        <div className="detail-section-title" style={{ padding: '0 24px' }}>
          Calls ({lead.calls.length})
        </div>
        {lead.calls.length === 0 ? (
          <EmptyState icon="phone" tone="gray" title="No calls yet">
            Calls from campaigns, "Call now" and inbound calls show here.
          </EmptyState>
        ) : (
          <CallTable calls={lead.calls} agents={agents} compact />
        )}
      </div>
    </Modal>
  )
}
