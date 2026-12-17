import { useEffect, useState } from 'react'
import type { Navigate } from '@/app/routes'
import { Icon } from '@/components/Icon'
import { Modal } from '@/components/Modal'
import { Field, IconChip, Section, Spinner, Toggle } from '@/components/ui'
import { api, type Campaign, type CampaignInput, type CampaignPreview, type Client, type LeadSource } from '@/lib/api'
import { DAY_NAMES, SOURCE } from '@/lib/leads'
import { CALLBACK_DEFAULTS } from '@/lib/whatsapp'
import { WhatsAppFollowUps } from './WhatsAppFollowUps'

const GAPS = [
  { minutes: 15, label: '15 minutes' },
  { minutes: 30, label: '30 minutes' },
  { minutes: 60, label: '1 hour' },
  { minutes: 120, label: '2 hours' },
  { minutes: 240, label: '4 hours' },
  { minutes: 1440, label: 'Next day' },
]

/** Create a campaign: who calls (agent + number), which new leads, when, and how hard to try. */
export function NewCampaignModal({
  client,
  navigate,
  onClose,
  onCreated,
}: {
  client: Client
  navigate: Navigate
  onClose: () => void
  onCreated: (campaign: Campaign) => void
}) {
  const lines = client.phone_lines
  const [value, setValue] = useState<CampaignInput>(() => ({
    name: `Campaign ${new Date().toLocaleDateString(undefined, { day: 'numeric', month: 'short' })}`,
    agent_id: client.agents[0]?.id ?? '',
    line_id: (lines.find((l) => l.status === 'ok') ?? lines[0])?.id ?? '',
    sources: [],
    created_after: null,
    start_at: null,
    window_start: '09:00',
    window_end: '21:00',
    days: [0, 1, 2, 3, 4, 5],
    always_on: false,
    max_concurrent: 2,
    max_attempts: 3,
    retry_gap_minutes: 120,
    whatsapp: {},
    callback: CALLBACK_DEFAULTS,
  }))
  const [later, setLater] = useState(false)
  const [startLocal, setStartLocal] = useState('')
  const [afterDate, setAfterDate] = useState('')
  const [preview, setPreview] = useState<CampaignPreview | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const set = <K extends keyof CampaignInput>(k: K, v: CampaignInput[K]) => setValue((x) => ({ ...x, [k]: v }))

  const createdAfter = afterDate ? new Date(`${afterDate}T00:00:00`).toISOString() : null
  const sourcesKey = value.sources.join(',')

  useEffect(() => {
    let cancelled = false
    const t = setTimeout(() => {
      api
        .previewCampaign(client.id, { sources: sourcesKey ? (sourcesKey.split(',') as LeadSource[]) : [], created_after: createdAfter })
        .then((p) => !cancelled && setPreview(p))
        .catch(() => {})
    }, 250)
    return () => {
      cancelled = true
      clearTimeout(t)
    }
  }, [client.id, sourcesKey, createdAfter])

  const ready = value.name.trim() && value.agent_id && value.line_id && value.days.length > 0 && ((preview?.eligible ?? 0) > 0 || value.always_on) && (!later || startLocal)

  const create = async () => {
    setSaving(true)
    setError('')
    try {
      const created = await api.createCampaign(client.id, {
        ...value,
        name: value.name.trim(),
        created_after: createdAfter,
        start_at: later && startLocal ? new Date(startLocal).toISOString() : null,
      })
      onCreated(created)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
      setSaving(false)
    }
  }

  if (lines.length === 0 || client.agents.length === 0) {
    return (
      <Modal size="md" title="New campaign" subtitle={client.name} leading={<IconChip icon="megaphone" tone="brand" />} onClose={onClose}>
        <div className="credit-form">
          <div className="banner tone-amber" style={{ margin: 0 }}>
            <Icon name="alert" />
            <span className="grow">
              {client.agents.length === 0 ? 'Create an agent first.' : 'Campaigns call from your own phone number. Add your Exotel or Plivo number first.'}
            </span>
          </div>
          {lines.length === 0 && (
            <button className="btn btn-primary" style={{ alignSelf: 'flex-start' }} onClick={() => navigate({ page: 'numbers' })}>
              <Icon name="phone" size={15} /> Go to phone numbers
            </button>
          )}
        </div>
      </Modal>
    )
  }

  const ex = preview?.excluded
  const excludedTotal = ex ? ex.already_called + ex.existing + ex.in_campaign + ex.do_not_call : 0

  return (
    <Modal
      size="md"
      title="New campaign"
      subtitle={client.name}
      leading={<IconChip icon="megaphone" tone="brand" />}
      onClose={onClose}
      footer={
        <>
          <span className="error-text">{error}</span>
          <span className="row" style={{ gap: 8, flexWrap: 'nowrap' }}>
            <button className="btn btn-ghost" onClick={onClose}>
              Cancel
            </button>
            <button className="btn btn-primary" onClick={create} disabled={saving || !ready}>
              {saving ? <Spinner /> : <Icon name="play" size={14} />} {later ? 'Schedule campaign' : value.always_on ? 'Start campaign' : `Start calling ${preview?.eligible ?? ''} leads`}
            </button>
          </span>
        </>
      }
    >
      <Section icon="megaphone" title="Basics">
        <Field label="Name" wide>
          <input value={value.name} onChange={(e) => set('name', e.target.value)} />
        </Field>
        <Field label="Agent" hint="Its greeting and prompt can use {{first_name}} and the lead's other details.">
          <select value={value.agent_id} onChange={(e) => set('agent_id', e.target.value)}>
            {client.agents.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Call from">
          <select value={value.line_id} onChange={(e) => set('line_id', e.target.value)}>
            {lines.map((l) => (
              <option key={l.id} value={l.id}>
                {l.number}
                {l.label ? ` · ${l.label}` : ''}
                {l.status === 'ok' ? '' : ' (check setup)'}
              </option>
            ))}
          </select>
        </Field>
      </Section>

      <Section icon="idCard" title="Who to call" description="Only new leads (never called before) are included. Old leads are left out automatically.">
        <Field label="Lead source" wide>
          <div className="chips">
            <label className={`chip-toggle${value.sources.length === 0 ? ' on' : ''}`}>
              <input type="checkbox" checked={value.sources.length === 0} onChange={() => set('sources', [])} />
              All sources
            </label>
            {(Object.keys(SOURCE) as LeadSource[]).map((s) => (
              <label key={s} className={`chip-toggle${value.sources.includes(s) ? ' on' : ''}`}>
                <input
                  type="checkbox"
                  checked={value.sources.includes(s)}
                  onChange={(e) => set('sources', e.target.checked ? [...value.sources, s] : value.sources.filter((x) => x !== s))}
                />
                {SOURCE[s]}
              </label>
            ))}
          </div>
        </Field>
        <div className="wide">
          <Toggle
            checked={value.always_on}
            onChange={(v) => set('always_on', v)}
            label="Keep running: call new leads as they arrive"
            hint="Leads from your CRM, Google Sheet, imports and inbound calls are called within minutes, inside your calling hours, until you pause the campaign."
          />
        </div>
        <Field label="Added on or after" hint="Optional: only leads added since this date.">
          <input type="date" value={afterDate} onChange={(e) => setAfterDate(e.target.value)} />
        </Field>
        <div className="campaign-preview">
          {preview ? (
            <>
              <strong>
                {preview.eligible.toLocaleString()} new lead{preview.eligible === 1 ? '' : 's'} will be called
              </strong>
              {excludedTotal > 0 && ex && (
                <span className="muted small">
                  Left out: {[ex.already_called && `${ex.already_called} already called`, ex.existing && `${ex.existing} already in your CRM or sheet`, ex.in_campaign && `${ex.in_campaign} in another campaign`, ex.do_not_call && `${ex.do_not_call} do not call`].filter(Boolean).join(' · ')}
                </span>
              )}
              {preview.eligible === 0 && !value.always_on && <span className="error-text small">No new leads match. Import leads, or mark old ones as new on the Leads page.</span>}
              {preview.eligible === 0 && value.always_on && <span className="muted small">None yet: new leads are called as they arrive.</span>}
            </>
          ) : (
            <Spinner />
          )}
        </div>
      </Section>

      <Section icon="clock" title="When" description="Calls go out only inside these hours, in India time.">
        <Field label="Start" wide>
          <div className="segmented full">
            <button type="button" className={!later ? 'active' : ''} onClick={() => setLater(false)}>
              Now
            </button>
            <button type="button" className={later ? 'active' : ''} onClick={() => setLater(true)}>
              Later
            </button>
          </div>
        </Field>
        {later && (
          <Field label="Start at" wide>
            <input type="datetime-local" value={startLocal} onChange={(e) => setStartLocal(e.target.value)} />
          </Field>
        )}
        <Field label="Calling hours from">
          <input type="time" value={value.window_start} onChange={(e) => set('window_start', e.target.value)} />
        </Field>
        <Field label="Until">
          <input type="time" value={value.window_end} onChange={(e) => set('window_end', e.target.value)} />
        </Field>
        <Field label="Days" wide>
          <div className="chips">
            {DAY_NAMES.map((d, i) => (
              <label key={d} className={`chip-toggle${value.days.includes(i) ? ' on' : ''}`}>
                <input
                  type="checkbox"
                  checked={value.days.includes(i)}
                  onChange={(e) => set('days', e.target.checked ? [...value.days, i].sort() : value.days.filter((x) => x !== i))}
                />
                {d}
              </label>
            ))}
          </div>
        </Field>
      </Section>

      <Section icon="refresh" title="Pace and retries">
        <Field label="Calls at the same time" hint="More finishes sooner; each live call uses the server.">
          <select value={value.max_concurrent} onChange={(e) => set('max_concurrent', Number(e.target.value))}>
            {[1, 2, 3, 4, 5].map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Tries per lead" hint="Including the first call. Busy and unanswered calls are retried.">
          <select value={value.max_attempts} onChange={(e) => set('max_attempts', Number(e.target.value))}>
            {[1, 2, 3, 4, 5].map((n) => (
              <option key={n} value={n}>
                {n === 1 ? '1 (no retries)' : n}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Wait before retrying" wide>
          <select value={value.retry_gap_minutes} onChange={(e) => set('retry_gap_minutes', Number(e.target.value))} disabled={value.max_attempts === 1}>
            {GAPS.map((g) => (
              <option key={g.minutes} value={g.minutes}>
                {g.label}
              </option>
            ))}
          </select>
        </Field>
      </Section>

      <Section
        icon="chat"
        title="WhatsApp follow-up"
        description="Optional: send an approved WhatsApp template after the call, depending on how it ended, and call back leads who tap a button such as “Interested”."
        single
      >
        <WhatsAppFollowUps
          clientId={client.id}
          value={value.whatsapp}
          onChange={(v) => set('whatsapp', v)}
          callback={value.callback}
          onCallbackChange={(v) => set('callback', v)}
          navigate={navigate}
        />
      </Section>
    </Modal>
  )
}
