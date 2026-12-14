/** What every wizard step, panel and the preview share. WizardPage provides it. */
import { createContext, useContext } from 'react'
import type { Navigate } from '@/app/routes'
import type { Agent, Catalog, Client, Health, KnowledgeDoc, PhoneLine, ProviderId, Voice } from '@/lib/api'
import type { Draft, FieldErrors, Issues, StepNo } from './model'

export type DialogName = 'hours' | 'noteDown' | 'agentReads' | 'allVoices' | 'addKnowledge' | 'useExisting' | 'deleteDraft'
export type SaveState = 'idle' | 'saving' | 'saved' | 'failed'

export type WizardCtx = {
  draft: Draft
  /** Change the draft; it saves itself a moment later. */
  set: (patch: Partial<Draft>) => void
  /** The saved agent behind the draft (null until the first change creates it). */
  agent: Agent | null
  /** Create the draft on the server now if it isn't yet, and save pending changes. */
  ensureSaved: () => Promise<Agent>
  client: Client
  businessName: string
  catalog: Catalog
  health: Health | null
  isAdmin: boolean
  /** This agent's voice provider. */
  tts: ProviderId
  /** Voices of this agent's voice provider that speak the starting language. */
  voices: Voice[]
  /** Languages this agent's speech providers support. */
  languages: string[]
  lines: PhoneLine[]
  agents: Agent[]
  /** Knowledge docs of this client; `used` = the ones this agent answers from. */
  knowledge: KnowledgeDoc[]
  usedKnowledge: KnowledgeDoc[]
  reloadKnowledge: () => Promise<void>
  takenNames: string[]
  errors: FieldErrors
  issues: Issues
  step: StepNo
  goStep: (n: StepNo) => void
  open: (d: DialogName) => void
  goLive: () => Promise<void>
  goToAgents: () => void
  navigate: Navigate
  openAgent: () => void
}

const Ctx = createContext<WizardCtx | null>(null)
export const WizardProvider = Ctx.Provider

export function useWizard(): WizardCtx {
  const w = useContext(Ctx)
  if (!w) throw new Error('useWizard outside WizardProvider')
  return w
}
