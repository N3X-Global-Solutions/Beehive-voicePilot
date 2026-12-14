import { useState, type ReactNode } from 'react'
import type { Navigate } from '@/app/routes'
import { Icon, type IconName } from '@/components/Icon'
import { Badge, CopyField, Field, IconChip, PageHead, Spinner, Tabs, type TabItem } from '@/components/ui'
import { AgentConfigForm } from '@/features/agents/config/AgentConfigForm'
import { CONFIG_TABS, type ConfigTab } from '@/features/agents/config/tabs'
import { PhoneLineFields } from '@/features/clients/PhoneLineFields'
import { ExotelSetup } from '@/features/clients/PhoneLinesModal'
import { api, type AgentConfig, type Catalog, type Client, type ClientFields, type ClientLogin, type Health, type PhoneLine, type PhoneLineInput } from '@/lib/api'
import { LINE_STATUS, PROVIDER_NAME, emptyLineInput, lineInputValid } from '@/lib/phoneLines'
import { generatePassword } from '@/lib/passwords'
import { providerName } from '@/lib/providers'

type StepId = 'company' | 'login' | 'agent' | 'phone' | 'review'

const STEPS: { id: StepId; title: string; sub: string; icon: IconName }[] = [
  { id: 'company', title: 'Company', sub: 'Who the client is', icon: 'building' },
  { id: 'login', title: 'Portal login', sub: 'How they sign in', icon: 'lock' },
  { id: 'agent', title: 'First agent', sub: 'Prompt, providers, voice', icon: 'bot' },
  { id: 'phone', title: 'Phone number', sub: 'Their Exotel or Plivo line', icon: 'phone' },
  { id: 'review', title: 'Review', sub: 'Check and create', icon: 'check' },
]

// The onboarding agent tabs: the rest (transcription, behaviour) is tuned on the agent page; tools live on the client's Integrations page.
const AGENT_TABS: TabItem<ConfigTab>[] = CONFIG_TABS.filter((t) => t.id === 'prompt' || t.id === 'providers' || t.id === 'voice')
const NEW_AGENT = '__new_agent__'
const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/

type Done = { client: Client; login: ClientLogin | undefined; line: PhoneLine | null; lineError: string }

type Props = {
  clients: Client[]
  catalog: Catalog
  health: Health | null
  navigate: Navigate
  onCreated: () => Promise<void>
}

/** Admin: onboard a client in one guided flow. The client, its first agent and its portal login are
 *  created together (all or nothing); the phone number is added and checked right after. */
export function OnboardClientPage(props: Props) {
  const [round, setRound] = useState(0) // "Onboard another" starts a fresh wizard
  return <Wizard key={round} {...props} onAgain={() => setRound((r) => r + 1)} />
}

function Wizard({ clients, catalog, health, navigate, onCreated, onAgain }: Props & { onAgain: () => void }) {
  const [step, setStep] = useState<StepId>('company')
  const [company, setCompany] = useState<ClientFields>({ name: '', industry: '', contact_name: '', contact_phone: '', contact_email: '', notes: '' })
  const [loginEmail, setLoginEmail] = useState<string | null>(null) // null = follow the contact email
  const [loginName, setLoginName] = useState<string | null>(null) // null = follow the contact name
  const [pwMode, setPwMode] = useState<'generate' | 'custom'>('generate')
  const [generated, setGenerated] = useState(generatePassword)
  const [customPw, setCustomPw] = useState('')
  const [showPw, setShowPw] = useState(false)
  const [agentName, setAgentName] = useState('')
  const [config, setConfig] = useState<AgentConfig>(catalog.defaults)
  const [agentTab, setAgentTab] = useState<ConfigTab>('prompt')
  const [withPhone, setWithPhone] = useState(false)
  const [line, setLine] = useState<PhoneLineInput>(() => emptyLineInput(NEW_AGENT))
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [done, setDone] = useState<Done | null>(null)

  const email = (loginEmail ?? company.contact_email).trim()
  const name = (loginName ?? company.contact_name).trim()
  const password = pwMode === 'generate' ? generated : customPw
  const agent = agentName.trim() || `${company.name.trim() || 'Client'} assistant`
  const duplicate = clients.some((c) => c.name.trim().toLowerCase() === company.name.trim().toLowerCase())

  const valid: Record<StepId, boolean> = {
    company: Boolean(company.name.trim()) && (!company.contact_email.trim() || EMAIL_RE.test(company.contact_email.trim())),
    login: (!email || EMAIL_RE.test(email)) && password.length >= 8,
    agent: Boolean(agent),
    phone: !withPhone || lineInputValid(line, null),
    review: true,
  }
  const index = STEPS.findIndex((s) => s.id === step)
  const reachable = (i: number) => STEPS.slice(0, i).every((s) => valid[s.id])

  const create = async () => {
    setSaving(true)
    setError('')
    try {
      const client = await api.createClient(company, { name: agent, config }, { email, name, password })
      const agentId = client.agents[0]?.id ?? ''
      let saved: PhoneLine | null = null
      let lineError = ''
      if (withPhone) {
        try {
          saved = await api.addPhoneLine(client.id, { ...line, inbound_agent_id: line.inbound_agent_id === NEW_AGENT ? agentId : '' })
        } catch (e) {
          lineError = e instanceof Error ? e.message : String(e)
        }
      }
      await onCreated()
      setDone({ client, login: client.logins?.[0], line: saved, lineError })
      window.scrollTo({ top: 0 })
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setSaving(false)
    }
  }

  if (done) {
    return (
      <Success
        done={done}
        onAgain={() => {
          onAgain()
          window.scrollTo({ top: 0 })
        }}
        onOpenAgent={() => navigate({ page: 'agent', clientId: done.client.id, agentId: done.client.agents[0].id, tab: 'prompt' })}
        onClients={() => navigate({ page: 'clients' })}
      />
    )
  }

  let body: ReactNode
  if (step === 'company') {
    body = (
      <StepCard icon="building" title="Company details" description="The business this client is. Only the name is required; the contact details help your team.">
        <Field label="Company name *">
          <input value={company.name} autoFocus onChange={(e) => setCompany({ ...company, name: e.target.value })} placeholder="Acme Realty" />
        </Field>
        <Field label="Industry">
          <input value={company.industry} onChange={(e) => setCompany({ ...company, industry: e.target.value })} placeholder="Real estate" />
        </Field>
        <Field label="Contact person">
          <input value={company.contact_name} onChange={(e) => setCompany({ ...company, contact_name: e.target.value })} placeholder="Priya Sharma" />
        </Field>
        <Field label="Contact phone">
          <input value={company.contact_phone} onChange={(e) => setCompany({ ...company, contact_phone: e.target.value })} inputMode="tel" placeholder="+91 98765 43210" />
        </Field>
        <Field label="Contact email" wide hint="Also used as their portal login, unless you choose another on the next step.">
          <input type="email" value={company.contact_email} onChange={(e) => setCompany({ ...company, contact_email: e.target.value })} placeholder="priya@acmerealty.in" />
        </Field>
        <Field label="Notes" wide hint="Only you see these.">
          <textarea rows={3} value={company.notes} onChange={(e) => setCompany({ ...company, notes: e.target.value })} placeholder="Plan, go-live date, anything your team should know." />
        </Field>
        {duplicate && (
          <div className="inline-alert wide" style={{ background: 'var(--amber-soft)', color: 'var(--amber-text)' }}>
            <Icon name="alert" size={15} /> A client called “{company.name.trim()}” already exists. You can still continue.
          </div>
        )}
      </StepCard>
    )
  } else if (step === 'login') {
    body = (
      <StepCard
        icon="lock"
        title="Portal login"
        description="The client signs in with this to manage their own agents, phone numbers and call logs. They never see other clients, costs or providers."
      >
        <Field label="Login email" hint={email ? 'They sign in with this email.' : 'Blank: a placeholder like acme-realty@voicepilot.local is created. Change it any time on the Clients page.'}>
          <input type="email" value={email} onChange={(e) => setLoginEmail(e.target.value)} placeholder="owner@company.com" autoComplete="off" />
        </Field>
        <Field label="Name" hint="Shown in their portal greeting.">
          <input value={name} onChange={(e) => setLoginName(e.target.value)} placeholder={company.name || 'Their name'} />
        </Field>
        <Field label="Password" wide>
          <div className="segmented full">
            <button type="button" className={pwMode === 'generate' ? 'active' : ''} onClick={() => setPwMode('generate')}>
              <Icon name="sparkle" size={14} /> Generate one
            </button>
            <button type="button" className={pwMode === 'custom' ? 'active' : ''} onClick={() => setPwMode('custom')}>
              <Icon name="lock" size={14} /> Set my own
            </button>
          </div>
        </Field>
        {pwMode === 'generate' ? (
          <div className="wide password-preview">
            <code>{generated}</code>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setGenerated(generatePassword())}>
              <Icon name="zap" size={14} /> New one
            </button>
          </div>
        ) : (
          <Field label="Choose a password" wide hint="At least 8 characters.">
            <div className="input-icon input-action">
              <Icon name="lock" size={16} />
              <input type={showPw ? 'text' : 'password'} value={customPw} onChange={(e) => setCustomPw(e.target.value)} autoComplete="new-password" autoFocus />
              <button type="button" className="btn btn-ghost btn-sm btn-icon" onClick={() => setShowPw((v) => !v)} aria-label={showPw ? 'Hide password' : 'Show password'}>
                <Icon name={showPw ? 'eyeOff' : 'eye'} size={16} />
              </button>
            </div>
          </Field>
        )}
        <div className="inline-alert wide" style={{ background: 'var(--brand-soft-2)', color: 'var(--brand-text)' }}>
          <Icon name="shield" size={15} />
          <span style={{ flex: 1, minWidth: 0 }}>
            You'll see this password on the Clients page until the client changes it in their Settings. Reset it there any time; resetting signs them out.
          </span>
        </div>
      </StepCard>
    )
  } else if (step === 'agent') {
    body = (
      <>
        <div className="card" style={{ marginBottom: 'var(--gap)' }}>
          <div className="section">
            <header className="section-head">
              <IconChip icon="bot" tone="brand" />
              <div className="grow">
                <h3>First agent</h3>
                <p>What the agent says and how it sounds. Transcription and behaviour can be tuned later on the agent's page, by you or the client. The client adds tools on their Integrations page.</p>
              </div>
            </header>
            <div className="section-body single">
              <Field label="Agent name" hint="A name the client will recognise, e.g. “Sales & support”.">
                <input value={agentName} onChange={(e) => setAgentName(e.target.value)} placeholder={agent} />
              </Field>
            </div>
          </div>
        </div>
        <Tabs<ConfigTab> items={AGENT_TABS} value={agentTab} onChange={setAgentTab} />
        <div className="card">
          <AgentConfigForm catalog={catalog} health={health} value={config} onChange={setConfig} tab={agentTab} />
        </div>
        <p className="muted small" style={{ marginTop: 12 }}>
          <Icon name="shield" size={13} /> The client can edit this agent but not change its providers. Agents they add use the same providers.
        </p>
      </>
    )
  } else if (step === 'phone') {
    body = (
      <StepCard
        icon="phone"
        title="Phone number"
        description="The client's own Exotel or Plivo number, on their own account: calls are billed to them. You can also add it later, or the client can."
        aside={
          <div className="segmented">
            <button type="button" className={!withPhone ? 'active' : ''} onClick={() => setWithPhone(false)}>
              Skip for now
            </button>
            <button type="button" className={withPhone ? 'active' : ''} onClick={() => setWithPhone(true)}>
              Add a number
            </button>
          </div>
        }
      >
        {withPhone ? (
          <PhoneLineFields value={line} onChange={setLine} agents={[{ id: NEW_AGENT, name: agent }]} existing={null} health={health} showRates />
        ) : (
          <div className="wide skip-note">
            <IconChip icon="phone" tone="gray" />
            <span>
              No number yet. The client can still test their agent in the browser and by chat. Add their number later from <b>Clients → Manage</b>, or the client adds it
              under <b>Phone numbers</b>.
            </span>
          </div>
        )}
      </StepCard>
    )
  } else {
    const p = config
    body = (
      <div className="stack">
        <ReviewCard title="Company" icon="building" onEdit={() => setStep('company')}>
          <ReviewRow k="Name" v={company.name} />
          <ReviewRow k="Industry" v={company.industry} />
          <ReviewRow k="Contact" v={[company.contact_name, company.contact_phone, company.contact_email].filter(Boolean).join(' · ')} />
        </ReviewCard>
        <ReviewCard title="Portal login" icon="lock" onEdit={() => setStep('login')}>
          <ReviewRow k="Email" v={email || 'A generated placeholder (…@voicepilot.local)'} />
          <ReviewRow k="Name" v={name || company.name} />
          <ReviewRow k="Password" v={pwMode === 'generate' ? generated : '•'.repeat(Math.min(customPw.length, 12))} mono={pwMode === 'generate'} />
        </ReviewCard>
        <ReviewCard title="First agent" icon="bot" onEdit={() => setStep('agent')}>
          <ReviewRow k="Name" v={agent} />
          <ReviewRow k="Language" v={catalog.languages[p.language] ?? p.language} />
          <ReviewRow k="Providers" v={[p.stt_provider, p.llm_provider, p.tts_provider].map((id) => providerName(catalog, id)).join(' → ')} />
          <ReviewRow k="Voice" v={catalog.voices.find((v) => v.provider === p.tts_provider && v.id === p.voice)?.name ?? p.voice} />
          <ReviewRow k="Greeting" v={`“${p.greeting}”`} />
        </ReviewCard>
        <ReviewCard title="Phone number" icon="phone" onEdit={() => setStep('phone')}>
          {withPhone ? (
            <>
              <ReviewRow k="Number" v={`${line.number} · ${PROVIDER_NAME[line.provider]}`} mono />
              <ReviewRow k="Answered by" v={line.inbound_agent_id ? agent : 'No agent (calls declined)'} />
              <ReviewRow k="Account" v={line.provider === 'exotel' ? line.settings.account_sid : line.settings.auth_id} mono />
            </>
          ) : (
            <ReviewRow k="Number" v="Skipped: add it later" />
          )}
        </ReviewCard>
      </div>
    )
  }

  return (
    <div className="onboard">
      <PageHead eyebrow="Clients" title="Onboard a client" description="Set up a new client end to end: company, portal login, first agent and phone number." />

      <div className="wizard">
        <ol className="wizard-steps" aria-label="Onboarding steps">
          {STEPS.map((s, i) => {
            const state = i < index ? 'done' : i === index ? 'current' : 'todo'
            return (
              <li key={s.id}>
                <button
                  type="button"
                  className={`wizard-step ${state}`}
                  onClick={() => reachable(i) && setStep(s.id)}
                  disabled={!reachable(i)}
                  aria-current={state === 'current' ? 'step' : undefined}
                >
                  <span className="wizard-dot">{state === 'done' ? <Icon name="check" size={13} strokeWidth={3} /> : i + 1}</span>
                  <span className="wizard-text">
                    <strong>{s.title}</strong>
                    <span>{s.sub}</span>
                  </span>
                </button>
              </li>
            )
          })}
        </ol>

        <div className="wizard-body">
          {body}
          <div className="wizard-foot">
            <span className="grow">{error && <span className="error-text">{error}</span>}</span>
            {index > 0 ? (
              <button className="btn btn-ghost" onClick={() => setStep(STEPS[index - 1].id)} disabled={saving}>
                <Icon name="back" size={15} /> Back
              </button>
            ) : (
              <button className="btn btn-ghost" onClick={() => navigate({ page: 'clients' })}>
                Cancel
              </button>
            )}
            {step === 'review' ? (
              <button className="btn btn-primary" onClick={create} disabled={saving || !STEPS.every((s) => valid[s.id])}>
                {saving ? (
                  <>
                    <Spinner /> Creating…
                  </>
                ) : (
                  <>
                    <Icon name="check" size={15} /> Create client
                  </>
                )}
              </button>
            ) : (
              <button className="btn btn-primary" onClick={() => setStep(STEPS[index + 1].id)} disabled={!valid[step]}>
                Continue <Icon name="arrowRight" size={15} />
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}

function StepCard({ icon, title, description, aside, children }: { icon: IconName; title: string; description: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <div className="card">
      <section className="section">
        <header className="section-head">
          <IconChip icon={icon} tone="brand" />
          <div className="grow">
            <h3>{title}</h3>
            <p>{description}</p>
          </div>
          {aside}
        </header>
        <div className="section-body">{children}</div>
      </section>
    </div>
  )
}

function ReviewCard({ title, icon, onEdit, children }: { title: string; icon: IconName; onEdit: () => void; children: ReactNode }) {
  return (
    <div className="card review-card">
      <div className="card-head">
        <IconChip icon={icon} size="sm" />
        <h3 className="grow">{title}</h3>
        <button className="btn btn-ghost btn-sm" onClick={onEdit}>
          Edit
        </button>
      </div>
      <dl className="kv review-kv">{children}</dl>
    </div>
  )
}

function ReviewRow({ k, v, mono }: { k: string; v: string | undefined; mono?: boolean }) {
  return (
    <>
      <dt>{k}</dt>
      <dd className={mono ? 'mono' : undefined}>{v?.trim() ? v : <span className="faint">–</span>}</dd>
    </>
  )
}

/** After creating: the sign-in details to hand over, the phone number's status, and what next. */
function Success({ done, onAgain, onOpenAgent, onClients }: { done: Done; onAgain: () => void; onOpenAgent: () => void; onClients: () => void }) {
  const { client, login, line, lineError } = done
  const portal = window.location.origin
  const [copied, setCopied] = useState(false)
  const share = login ? `VoicePilot sign-in for ${client.name}\n${portal}\nEmail: ${login.email}\nPassword: ${login.temp_password}` : ''

  return (
    <div className="onboard-done">
      <div className="card done-head">
        <IconChip icon="check" tone="green" size="lg" />
        <div className="grow">
          <h1>{client.name} is onboarded</h1>
          <p className="muted">Their portal login{line ? ', first agent and phone number are' : ' and first agent are'} ready. Share the sign-in details below with the client.</p>
        </div>
      </div>

      <div className="done-grid">
        <div className="card">
          <div className="card-head">
            <IconChip icon="lock" tone="brand" />
            <div className="grow">
              <h3>Client sign-in</h3>
              <p>Also on the Clients page, until they change the password.</p>
            </div>
          </div>
          {login ? (
            <div className="cred-list">
              <Field label="Portal address">
                <CopyField value={portal} />
              </Field>
              <Field label="Email">
                <CopyField value={login.email} />
              </Field>
              <Field label="Password">
                <CopyField value={login.temp_password} />
              </Field>
              <button
                className="btn btn-primary"
                onClick={() =>
                  void navigator.clipboard?.writeText(share).then(() => {
                    setCopied(true)
                    setTimeout(() => setCopied(false), 1600)
                  })
                }
              >
                <Icon name={copied ? 'check' : 'copy'} size={15} /> {copied ? 'Copied' : 'Copy all sign-in details'}
              </button>
            </div>
          ) : (
            <p className="muted" style={{ padding: 20 }}>
              No login was created.
            </p>
          )}
        </div>

        <div className="stack">
          <div className="card">
            <div className="card-head">
              <IconChip icon="phone" tone={line ? LINE_STATUS[line.status].tone : 'gray'} />
              <div className="grow">
                <h3>Phone number</h3>
                <p>{line ? `${line.number} · ${PROVIDER_NAME[line.provider]}` : lineError ? 'Not added' : 'Skipped'}</p>
              </div>
              {line && (
                <Badge tone={LINE_STATUS[line.status].tone} dot>
                  {LINE_STATUS[line.status].label}
                </Badge>
              )}
            </div>
            <div className="done-line">
              {lineError && <div className="banner tone-red">{lineError}</div>}
              {line && line.status !== 'ok' && line.status_detail && <p className={`line-detail tone-${LINE_STATUS[line.status].tone}`}>{line.status_detail}</p>}
              {line?.provider === 'exotel' && <ExotelSetup line={line} />}
              {!line && !lineError && <p className="muted small">Add it any time from Clients → Manage numbers.</p>}
              {line?.status === 'ok' && <p className="muted small">Connected. Calls to this number are answered by {client.agents[0]?.name}.</p>}
            </div>
          </div>

          <div className="card">
            <div className="card-head">
              <h3 className="grow">Next steps</h3>
            </div>
            <div className="next-steps">
              <button className="btn btn-secondary" onClick={onOpenAgent}>
                <Icon name="headphones" size={15} /> Test the agent
              </button>
              <button className="btn btn-secondary" onClick={onClients}>
                <Icon name="users" size={15} /> Go to clients
              </button>
              <button className="btn btn-ghost" onClick={onAgain}>
                <Icon name="plus" size={15} /> Onboard another
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
