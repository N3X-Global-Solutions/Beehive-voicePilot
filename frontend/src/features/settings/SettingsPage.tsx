import { useState, type FormEvent } from 'react'
import type { Navigate } from '@/app/routes'
import { useSession } from '@/app/session'
import { Icon } from '@/components/Icon'
import { ThemeToggle } from '@/components/ThemeToggle'
import { Loading, Skeleton } from '@/components/Skeleton'
import { Avatar, Badge, CopyField, Dot, Field, IconChip, PageHead, Section, Spinner } from '@/components/ui'
import { agentIndex } from '@/features/calls/useCalls'
import { api, type Catalog, type Client, type Health, type PartKind, type Price } from '@/lib/api'
import { PART_LABEL_LOWER, SOURCE_LABEL, priceText } from '@/lib/providers'

/** Admin: account, appearance, integrations status, webhook URLs and credit guards.
 *  Client logins get their own account page (ClientSettings). */
export function SettingsPage(props: {
  health: Health | null
  catalog: Catalog
  clients: Client[]
  navigate: Navigate
  onSignOut: () => void
}) {
  const { isAdmin } = useSession()
  return isAdmin ? <AdminSettings {...props} /> : <ClientSettings client={props.clients[0]} onSignOut={props.onSignOut} />
}

function AdminSettings({
  health,
  catalog,
  clients,
  navigate,
  onSignOut,
}: {
  health: Health | null
  catalog: Catalog
  clients: Client[]
  navigate: Navigate
  onSignOut: () => void
}) {
  const { me } = useSession()
  const email = me.email
  // Telephony providers must reach the server over the internet, so prefer the configured public URL.
  const base = (health?.public_base_url || window.location.origin).replace(/\/$/, '')
  const wsBase = base.replace(/^http/, 'ws')
  const inbound = health?.inbound_agent_id ? agentIndex(clients).get(health.inbound_agent_id) : undefined

  const checks: [boolean | undefined, string, string][] = [
    ...catalog.providers.map((p): [boolean | undefined, string, string] => {
      const ok = health?.providers?.[p.id] ?? p.configured
      const parts = (['stt', 'llm', 'tts'] as PartKind[]).filter((k) => p[k]).map((k) => PART_LABEL_LOWER[k])
      return [ok, `Voice AI: ${p.name}`, ok ? `API key configured · ${parts.join(', ')}` : `Not configured: set ${p.key_env} in .env`]
    }),
    [health?.public_base_url?.startsWith('https://'), 'Public URL', health?.public_base_url || 'Set PUBLIC_BASE_URL (needed for phone calls)'],
    [health?.twilio_configured, 'Twilio', health?.twilio_configured ? 'Account and number configured' : 'Not configured'],
    [health?.exotel_configured, 'Exotel', health?.exotel_configured ? 'Account, ExoPhone and flow configured' : 'Not configured'],
  ]

  return (
    <div style={{ maxWidth: 900 }}>
      <PageHead eyebrow="Account" title="Settings" description="Your account, appearance and the server's configuration." />

      <div className="stack">
        <div className="card">
          <Section icon="user" title="Account" description="You are signed in as the workspace administrator.">
            <div className="wide row" style={{ gap: 14 }}>
              <Avatar name={email.split('@')[0].replace(/[._-]/g, ' ')} seed="admin" size="lg" />
              <div className="grow">
                <div className="cell-title">{email}</div>
                <Badge icon="shield">
                  Administrator
                </Badge>
              </div>
              <button className="btn btn-secondary" onClick={onSignOut}>
                <Icon name="logout" /> Sign out
              </button>
            </div>
            <p className="wide muted small">
              Credentials are set on the server with <code>ADMIN_EMAIL</code> and <code>ADMIN_PASSWORD</code>. Changing the password signs every session out, including
              clients'. Client logins are managed on the{' '}
              <button className="row-link" style={{ display: 'inline' }} onClick={() => navigate({ page: 'clients' })}>
                Clients page
              </button>
              .
            </p>
          </Section>
          <Section icon="sun" title="Appearance" description="Light, dark, or follow your system setting." single>
            <div style={{ maxWidth: 320 }}>
              <ThemeToggle labels />
            </div>
          </Section>
        </div>

        <div className="card">
          <div className="card-head">
            <IconChip icon="server" />
            <div className="grow">
              <h3>Integrations</h3>
              <p>Read from the server's environment. Edit .env on the server and restart to change them.</p>
            </div>
          </div>
          <ul className="status-list">
            {checks.map(([ok, label, value]) => (
              <li key={label}>
                <Dot tone={ok ? 'green' : 'gray'} />
                <span className="label">{label}</span>
                <span className="value truncate" style={{ maxWidth: 380 }}>
                  {value}
                </span>
              </li>
            ))}
            <li>
              <Dot tone={inbound ? 'brand' : 'gray'} />
              <span className="label">Inbound agent</span>
              {inbound ? (
                <button className="btn btn-soft btn-sm" onClick={() => navigate({ page: 'agent', clientId: inbound.clientId, agentId: inbound.agentId, tab: 'prompt' })}>
                  {inbound.agentName} · {inbound.clientName} <Icon name="chevronRight" size={14} />
                </button>
              ) : (
                <span className="value">None. Pick one in an agent's Phone playground.</span>
              )}
            </li>
          </ul>
        </div>

        <div className="card">
          <Section icon="link" title="Telephony webhooks" description="Paste these into your phone provider so calls reach your agents." single>
            <Field label="Twilio: Voice webhook for inbound calls (HTTP POST)">
              <CopyField value={`${base}/telephony/twilio/incoming`} />
            </Field>
            <Field label="Exotel: Voicebot applet URL" hint="Outbound calls are matched to the agent that placed them; inbound calls go to the inbound agent.">
              <CopyField value={`${wsBase}/ws/telephony`} />
            </Field>
            <p className="muted small">
              These are for the workspace number in .env. Clients' own Exotel and Plivo numbers are added during onboarding or on the{' '}
              <button className="row-link" style={{ display: 'inline' }} onClick={() => navigate({ page: 'clients' })}>
                Clients page
              </button>
              : each Exotel number gets its own Voicebot URL, and Plivo numbers are connected automatically.
            </p>
          </Section>
        </div>

        <div className="card">
          <Section
            icon="coins"
            title="Cost rates"
            description="Each call is billed at the rates of the providers its agent uses (INR, before GST). Set these in the server's .env to match your invoices."
          >
            {health ? (
              <div className="wide">
                <dl className="kv rates">
                  {catalog.providers.flatMap((p) =>
                    (['stt', 'llm', 'tts'] as PartKind[]).flatMap((kind) => {
                      const part = p[kind]
                      if (!part) return []
                      const entries = Object.entries(part.prices)
                      const pr = part.prices
                      const value = pr.input
                        ? `₹${pr.input.rate} in · ₹${pr.cached.rate} cached · ₹${pr.output.rate} out / 1M tokens`
                        : entries.map(([, x]) => priceText(x)).join(' · ')
                      const flagged = entries.find(([, x]) => x.source !== 'published')?.[1]
                      const note = entries.map(([, pr]) => pr.note).filter(Boolean)[0]
                      return [
                        <RateRow
                          key={`${p.id}-${kind}`}
                          label={`${p.name}: ${PART_LABEL_LOWER[kind]}`}
                          value={value}
                          env={entries.map(([, pr]) => pr.env).join(', ')}
                          flag={flagged?.source}
                          note={note || (kind === 'stt' ? (part.billing === 'connected' ? 'billed for the whole call' : 'billed per second of speech') : undefined)}
                        />,
                      ]
                    }),
                  )}
                  <RateRow
                    label="Phone line: Exotel"
                    value={`₹${health.rates.exotel_per_min} per minute, billed per ${health.rates.exotel_pulse_secs}s`}
                    env="PRICE_EXOTEL_PER_MIN, EXOTEL_PULSE_SECS"
                  />
                  <RateRow
                    label="Phone line: Twilio"
                    value={health.rates.twilio_per_min ? `₹${health.rates.twilio_per_min} per minute, billed per ${health.rates.twilio_pulse_secs}s` : 'Not set'}
                    env="PRICE_TWILIO_PER_MIN, TWILIO_PULSE_SECS"
                  />
                  <RateRow
                    label="Phone line: Plivo"
                    value={health.rates.plivo_per_min ? `₹${health.rates.plivo_per_min} per minute, billed per ${health.rates.plivo_pulse_secs}s` : 'Not set'}
                    env="PRICE_PLIVO_PER_MIN, PLIVO_PULSE_SECS"
                    note="default for clients' Plivo numbers; each number can set its own"
                  />
                </dl>
              </div>
            ) : (
              <Loading label="Loading cost rates" className="skel-stack wide" style={{ width: '100%', gap: 14 }}>
                {[180, 220, 160, 240, 200, 170].map((w, i) => (
                  <span key={i} className="skel-inline" style={{ justifyContent: 'space-between', width: '100%' }}>
                    <Skeleton w={w * 0.7} />
                    <Skeleton w={w} />
                  </span>
                ))}
              </Loading>
            )}
          </Section>
          <Section icon="shield" title="Limits" description="Server-wide limits applied to every call, whatever an agent's own settings say.">
            <Field label="Maximum call length" hint="MAX_CALL_SECONDS_CAP">
              <input value={health ? `${health.max_call_seconds_cap} seconds` : '–'} readOnly />
            </Field>
            <Field label="Maximum voice AI cost per call" hint="MAX_COST_PER_CALL_INR · phone-line cost not included">
              <input value={health ? `₹${health.max_cost_per_call_inr}` : '–'} readOnly />
            </Field>
          </Section>
        </div>
      </div>
    </div>
  )
}

function RateRow({ label, value, env, flag, note }: { label: string; value: string; env: string; flag?: Price['source']; note?: string }) {
  return (
    <>
      <dt>
        {label}
        <span className="kv-detail mono">{env}</span>
      </dt>
      <dd>
        {value}
        {(note || flag) && (
          <span className="kv-detail">
            {flag && (
              <span className={`price-flag ${flag}`} title={SOURCE_LABEL[flag]}>
                {flag}
              </span>
            )}{' '}
            {note}
          </span>
        )}
      </dd>
    </>
  )
}

/** Client portal: their own account (password, sign out), appearance, and their company details. */
function ClientSettings({ client, onSignOut }: { client: Client | undefined; onSignOut: () => void }) {
  const { me } = useSession()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [confirmPw, setConfirmPw] = useState('')
  const [show, setShow] = useState(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<{ text: string; error?: boolean } | null>(null)
  const mismatch = confirmPw.length > 0 && next !== confirmPw
  const valid = current.length > 0 && next.length >= 8 && next === confirmPw

  const changePassword = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setMessage(null)
    try {
      await api.changePassword(current, next)
      setCurrent('')
      setNext('')
      setConfirmPw('')
      setMessage({ text: 'Password changed. Other devices signed in with your old password are signed out.' })
    } catch (err) {
      setMessage({ text: err instanceof Error ? err.message : String(err), error: true })
    } finally {
      setBusy(false)
    }
  }

  return (
    <div style={{ maxWidth: 900 }}>
      <PageHead eyebrow="Account" title="Settings" description="Your sign-in, password and appearance." />
      <div className="stack">
        <div className="card">
          <Section icon="user" title="Account" description="The login your administrator created for you.">
            <div className="wide row" style={{ gap: 14 }}>
              <Avatar name={me.name || me.email} seed={me.client?.id} size="lg" />
              <div className="grow" style={{ minWidth: 0 }}>
                <div className="cell-title truncate">{me.email}</div>
                <div className="row" style={{ gap: 6, marginTop: 4 }}>
                  {me.name && <span className="muted small">{me.name}</span>}
                  <Badge icon="building">{me.client?.name ?? 'Client'}</Badge>
                </div>
              </div>
              <button className="btn btn-secondary" onClick={onSignOut}>
                <Icon name="logout" /> Sign out
              </button>
            </div>
            <p className="wide muted small">To change your login email, ask your administrator.</p>
          </Section>
          <Section icon="lock" title="Change password" description="Use at least 8 characters. Changing it signs out your other devices." single>
            <form className="pw-form" onSubmit={changePassword}>
              <Field label="Current password">
                <input type={show ? 'text' : 'password'} value={current} onChange={(e) => setCurrent(e.target.value)} autoComplete="current-password" />
              </Field>
              <Field label="New password" hint={next && next.length < 8 ? 'At least 8 characters.' : undefined}>
                <input type={show ? 'text' : 'password'} value={next} onChange={(e) => setNext(e.target.value)} autoComplete="new-password" />
              </Field>
              <Field label="Confirm new password" hint={mismatch ? "Doesn't match the new password." : undefined}>
                <input type={show ? 'text' : 'password'} value={confirmPw} onChange={(e) => setConfirmPw(e.target.value)} autoComplete="new-password" />
              </Field>
              <div className="row" style={{ gap: 10, justifyContent: 'space-between' }}>
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => setShow((v) => !v)} aria-pressed={show}>
                  <Icon name={show ? 'eyeOff' : 'eye'} size={14} /> {show ? 'Hide passwords' : 'Show passwords'}
                </button>
                <button className="btn btn-primary" type="submit" disabled={!valid || busy}>
                  {busy ? <Spinner /> : <Icon name="check" size={15} />} Change password
                </button>
              </div>
              {message && (
                <div className={`banner ${message.error ? 'tone-red' : 'tone-green'}`} style={{ margin: 0 }}>
                  <Icon name={message.error ? 'alert' : 'check'} size={15} /> <span className="grow">{message.text}</span>
                </div>
              )}
            </form>
          </Section>
          <Section icon="sun" title="Appearance" description="Light, dark, or follow your system setting." single>
            <div style={{ maxWidth: 320 }}>
              <ThemeToggle labels />
            </div>
          </Section>
        </div>

        {client && (
          <div className="card">
            <Section icon="building" title="Company" description="Your details on file. Ask your administrator to change them.">
              <Field label="Company name">
                <input value={client.name} readOnly />
              </Field>
              <Field label="Industry">
                <input value={client.industry || '–'} readOnly />
              </Field>
              <Field label="Contact person">
                <input value={client.contact_name || '–'} readOnly />
              </Field>
              <Field label="Contact phone">
                <input value={client.contact_phone || '–'} readOnly />
              </Field>
            </Section>
          </div>
        )}
      </div>
    </div>
  )
}
