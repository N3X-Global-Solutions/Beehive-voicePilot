import { useState } from 'react'
import type { Navigate } from '@/app/routes'
import { useSession } from '@/app/session'
import { Icon } from '@/components/Icon'
import { EmptyState, Field, PageHead, Section, Spinner, Tabs } from '@/components/ui'
import { api, type AgentConfig, type Catalog, type Client } from '@/lib/api'
import { AgentConfigForm } from './config/AgentConfigForm'
import { CONFIG_TABS, type ConfigTab } from './config/tabs'

/** Create an agent. The administrator picks the client (new clients go through onboarding); a client
 *  login creates it for itself, on the same providers as its other agents (the server enforces that). */
export function NewAgentPage({
  clients,
  catalog,
  presetClientId,
  navigate,
  onCreated,
}: {
  clients: Client[]
  catalog: Catalog
  presetClientId?: string
  navigate: Navigate
  onCreated: (clientId: string, agentId: string) => Promise<void>
}) {
  const { isAdmin } = useSession()
  // App keys this page by presetClientId, so a different preset remounts it with fresh state.
  const [clientId, setClientId] = useState(presetClientId ?? clients[0]?.id ?? '')
  const [agentName, setAgentName] = useState('Voice agent')
  const [config, setConfig] = useState<AgentConfig>(() => startingConfig(catalog, clients.find((c) => c.id === (presetClientId ?? clients[0]?.id))))
  const [tab, setTab] = useState<ConfigTab>('prompt')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const tabs = isAdmin ? CONFIG_TABS : CONFIG_TABS.filter((t) => t.id !== 'providers')

  const valid = Boolean(agentName.trim() && clientId)

  const submit = async () => {
    setSaving(true)
    setError('')
    try {
      const agent = await api.addAgent(clientId, agentName.trim(), config)
      await onCreated(clientId, agent.id)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
      setSaving(false)
    }
  }

  if (isAdmin && clients.length === 0) {
    return (
      <div className="card">
        <EmptyState
          icon="users"
          title="Onboard a client first"
          action={
            <button className="btn btn-primary" onClick={() => navigate({ page: 'onboard' })}>
              <Icon name="plus" /> Onboard client
            </button>
          }
        >
          Every agent belongs to a client. Onboarding creates the client, its portal login and its first agent together.
        </EmptyState>
      </div>
    )
  }

  return (
    <div style={{ maxWidth: 940 }}>
      <PageHead
        eyebrow="Build"
        title="Create agent"
        description={isAdmin ? 'Choose the client, then configure how the agent talks. You can change everything later.' : 'Configure how your new agent talks. You can change everything later.'}
      />

      <div className="card" style={{ marginBottom: 20 }}>
        {isAdmin && (
          <Section icon="building" title="Client" description="The business this agent answers calls for.">
            <Field label="Client" wide hint={<>New client? <button type="button" className="row-link" style={{ display: 'inline' }} onClick={() => navigate({ page: 'onboard' })}>Onboard them</button> to set up their login and first agent together.</>}>
              <select
                value={clientId}
                onChange={(e) => {
                  setClientId(e.target.value)
                  setConfig(startingConfig(catalog, clients.find((c) => c.id === e.target.value)))
                }}
              >
                {clients.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                    {c.industry ? ` · ${c.industry}` : ''}
                  </option>
                ))}
              </select>
            </Field>
          </Section>
        )}
        <Section icon="bot" title="Agent" description="A name your team will recognise, e.g. “Sales & support” or “Payment reminders”." single>
          <Field label="Agent name *">
            <input value={agentName} onChange={(e) => setAgentName(e.target.value)} autoFocus={!isAdmin} />
          </Field>
        </Section>
      </div>

      <Tabs items={tabs} value={tab} onChange={setTab} />
      <div className="card">
        <AgentConfigForm catalog={catalog} value={config} onChange={setConfig} tab={tab} />
      </div>

      <div className="save-bar">
        <span className="pulse-dot brand" />
        <span className="grow">{error ? <span className="error">{error}</span> : 'New agent: review each tab, then create it.'}</span>
        <button className="btn btn-ghost btn-sm" onClick={() => navigate({ page: 'agents' })}>
          Cancel
        </button>
        <button className="btn btn-primary btn-sm" onClick={submit} disabled={saving || !valid}>
          {saving ? (
            <>
              <Spinner /> Creating…
            </>
          ) : (
            'Create agent'
          )}
        </button>
      </div>
    </div>
  )
}

/** A new agent starts from the defaults, on the providers, language and voice of the client's first agent. */
function startingConfig(catalog: Catalog, client: Client | undefined): AgentConfig {
  const first = client?.agents[0]?.config
  if (!first) return catalog.defaults
  return {
    ...catalog.defaults,
    stt_provider: first.stt_provider,
    llm_provider: first.llm_provider,
    tts_provider: first.tts_provider,
    language: first.language,
    auto_detect_language: first.auto_detect_language,
    language_switching: first.language_switching ?? 'follow',
    language_voices: first.language_voices ?? {},
    voice: first.voice,
    turn_detection: first.turn_detection,
  }
}
