/**
 * #/agents/new — the 4-step Create agent wizard, after the VoicePilot wizard (010–027).
 * The draft is a real agent (config.profile.status "draft") saved as you go, so the step 4 test
 * call talks to exactly what you set up. Going live sets the status and connects the phone line.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { Navigate, WizardStep } from '@/app/routes'
import { useSession } from '@/app/session'
import { api, type Agent, type AgentConfig, type Catalog, type Client, type Health, type KnowledgeDoc } from '@/lib/api'
import { callLanguages, defaultVoice, voicesFor } from '@/lib/providers'
import { Button, ConfirmDialog, ErrorBlock, Notice, SkeletonBlock, ToastProvider, cx, useToast } from '@/vp/components'
import { WizardProvider, type DialogName, type SaveState, type WizardCtx } from './context'
import {
  STEPS,
  configFromDraft,
  defaultAgentName,
  defaultGreeting,
  draftFromConfig,
  fieldErrors,
  isDraft,
  startingConfig,
  stepIssues,
  stepState,
  stepSubLine,
  type Draft,
  type StepNo,
} from './model'
import { AddKnowledgeDialog, AgentReadsDrawer, AllVoicesDrawer, GoLiveDialog, HoursDrawer, NoteDownDialog, UseExistingDialog } from './panels'
import { Preview } from './Preview'
import { RadioGroup } from './RadioGroup'
import { StepBusiness } from './steps/StepBusiness'
import { StepTest } from './steps/StepTest'
import { StepVoice } from './steps/StepVoice'
import { StepWhat } from './steps/StepWhat'
import { RadioRow } from './ui'
import s from './wizard.module.css'

export type WizardPageProps = {
  clients: Client[]
  catalog: Catalog
  health: Health | null
  presetClientId?: string
  draftId?: string
  step: WizardStep
  navigate: Navigate
  reload: () => Promise<void>
}

export function WizardPage(props: WizardPageProps) {
  const { me, isAdmin } = useSession()
  const clientId = props.presetClientId ?? (isAdmin ? undefined : me.client?.id)
  const client = props.clients.find((c) => c.id === clientId)

  // Any other draft link (or a fresh "Create agent") starts the wizard afresh. The link the wizard
  // writes itself when it saves a new draft keeps the page as it is.
  const [session, setSession] = useState(0)
  const owned = useRef(props.draftId)
  useEffect(() => {
    if (props.draftId === owned.current) return
    owned.current = props.draftId
    setSession((n) => n + 1)
  }, [props.draftId])
  const onCreated = useCallback((id: string) => {
    owned.current = id
  }, [])

  return (
    <ToastProvider>
      {!clientId || !client ? (
        isAdmin ? (
          <PickClient clients={props.clients} onPick={(id) => props.navigate({ page: 'new', clientId: id })} />
        ) : (
          <div className={s.page}>
            <SkeletonBlock height={90} />
            <SkeletonBlock height={320} />
          </div>
        )
      ) : (
        <Wizard key={`${client.id}:${session}`} {...props} client={client} onCreated={onCreated} />
      )}
    </ToastProvider>
  )
}

/** The administrator makes agents for a client: pick which one first. */
function PickClient({ clients, onPick }: { clients: Client[]; onPick: (id: string) => void }) {
  return (
    <div className={s.page}>
      <div className={s.head}>
        <div className={s.headText}>
          <span className={s.cap}>Create agent</span>
          <h1 className={s.h1}>Create a voice agent</h1>
          <p className={s.intro}>Four short steps. Pick the business it works for first.</p>
        </div>
      </div>
      <section className={s.card} aria-labelledby="w0-client">
        <div className={s.cardHead}>
          <h2 className={s.h2} id="w0-client">
            Which business is this agent for?
          </h2>
          <p className={s.help}>It uses that business’s voice service, phone lines and knowledge.</p>
        </div>
        {clients.length === 0 ? (
          <p className={s.help}>No businesses yet. Onboard one from Clients first.</p>
        ) : (
          <RadioGroup aria-label="Business" className={s.list}>
            {clients.map((c) => (
              <RadioRow
                key={c.id}
                checked={false}
                onSelect={() => onPick(c.id)}
                title={c.name}
                description={[c.industry, `${c.agents.length} ${c.agents.length === 1 ? 'agent' : 'agents'}`].filter(Boolean).join(' · ')}
              />
            ))}
          </RadioGroup>
        )}
      </section>
    </div>
  )
}

type LoadState = { kind: 'ready'; agent: Agent | null; draft: Draft; base: AgentConfig } | { kind: 'loading' } | { kind: 'missing' } | { kind: 'error' }

function initialState(props: WizardPageProps & { client: Client }): LoadState {
  const { client, catalog, draftId } = props
  if (draftId) {
    const found = client.agents.find((a) => a.id === draftId)
    return found ? { kind: 'ready', agent: found, draft: draftFromConfig(found.name, found.config), base: found.config } : { kind: 'loading' }
  }
  const base = startingConfig(catalog, client)
  const taken = client.agents.map((a) => a.name)
  const fresh = draftFromConfig(defaultAgentName(client.name, null, [], taken), base)
  fresh.greeting = defaultGreeting(base.language, client.name, null) ?? base.greeting
  if (!voicesFor(catalog, base.tts_provider, base.language).some((v) => v.id === fresh.voice))
    fresh.voice = defaultVoice(catalog, base.tts_provider, base.language) ?? fresh.voice
  return { kind: 'ready', agent: null, draft: fresh, base }
}

function Wizard(props: WizardPageProps & { client: Client; onCreated: (id: string) => void }) {
  const { client, catalog, health, navigate, reload } = props
  const [load, setLoad] = useState<LoadState>(() => initialState(props))

  // A draft link that isn't in the client list yet (just made in another tab): fetch it.
  useEffect(() => {
    if (load.kind !== 'loading' || !props.draftId) return
    let stale = false
    api
      .agent(props.draftId)
      .then((a) => !stale && setLoad({ kind: 'ready', agent: a, draft: draftFromConfig(a.name, a.config), base: a.config }))
      .catch((e: unknown) => !stale && setLoad({ kind: /not found|404/i.test(String(e)) ? 'missing' : 'error' }))
    return () => {
      stale = true
    }
  }, [load.kind, props.draftId])

  if (load.kind === 'loading')
    return (
      <div className={s.page} aria-busy="true">
        <SkeletonBlock height={90} />
        <SkeletonBlock height={72} />
        <SkeletonBlock height={320} />
      </div>
    )
  if (load.kind !== 'ready')
    return (
      <div className={s.page}>
        {load.kind === 'missing' ? (
          <ErrorBlock variant="section" title="We can’t find that draft." message="It may have been deleted or gone live." />
        ) : (
          <ErrorBlock variant="section" title="Couldn’t load the draft." message="Check your internet and try again." onRetry={() => setLoad({ kind: 'loading' })} />
        )}
        <Button variant="secondary" onClick={() => navigate({ page: 'agents' })}>
          Go to Agents
        </Button>
      </div>
    )
  if (load.agent && !isDraft(load.agent)) {
    // Already live: it's edited on its own page.
    return (
      <div className={s.page}>
        <ErrorBlock variant="section" title={`${load.agent.name} is already live.`} message="Change it from its agent page." />
        <Button variant="primary" onClick={() => navigate({ page: 'agent', clientId: client.id, agentId: load.agent!.id, tab: 'prompt' })}>
          Open {load.agent.name}
        </Button>
      </div>
    )
  }
  return <WizardBody {...props} initialAgent={load.agent} initialDraft={load.draft} initialBase={load.base} health={health} catalog={catalog} reload={reload} />
}

function WizardBody({
  client,
  catalog,
  health,
  navigate,
  reload,
  step: urlStep,
  initialAgent,
  initialDraft,
  initialBase,
  onCreated,
}: WizardPageProps & { client: Client; onCreated: (id: string) => void; initialAgent: Agent | null; initialDraft: Draft; initialBase: AgentConfig }) {
  const { isAdmin } = useSession()
  const toast = useToast()
  const [draft, setDraft] = useState<Draft>(initialDraft)
  const [agent, setAgent] = useState<Agent | null>(initialAgent)
  const [step, setStep] = useState<StepNo>(urlStep)
  const [saveState, setSaveState] = useState<SaveState>(initialAgent ? 'saved' : 'idle')
  const [saveError, setSaveError] = useState('')
  const [dialog, setDialog] = useState<DialogName | null>(null)
  const [knowledge, setKnowledge] = useState<KnowledgeDoc[]>([])
  const [live, setLive] = useState<Agent | null>(null)

  const draftRef = useRef(draft)
  const agentRef = useRef(agent)
  const baseRef = useRef(initialBase)
  const stepRef = useRef(step)
  const dirty = useRef(false)
  const timer = useRef<number | undefined>(undefined)
  const queue = useRef<Promise<unknown>>(Promise.resolve())

  // Back / forward in the browser moves between steps.
  useEffect(() => {
    if (urlStep !== stepRef.current) {
      stepRef.current = urlStep
      setStep(urlStep)
    }
  }, [urlStep])

  const loadKnowledge = useCallback(async () => {
    try {
      setKnowledge((await api.knowledge(client.id)).items)
    } catch {
      /* the knowledge card shows none */
    }
  }, [client.id])
  useEffect(() => {
    void loadKnowledge()
  }, [loadKnowledge])

  const tts = baseRef.current.tts_provider
  const voices = useMemo(() => voicesFor(catalog, tts, draft.language), [catalog, tts, draft.language])
  const languages = useMemo(() => callLanguages(catalog, baseRef.current.stt_provider, tts), [catalog, tts])
  const agents = useMemo(() => client.agents.filter((a) => a.id !== agent?.id), [client.agents, agent?.id])
  const takenNames = useMemo(() => agents.map((a) => a.name), [agents])
  const usedKnowledge = useMemo(() => knowledge.filter((k) => k.all_agents || (agent && k.agent_ids.includes(agent.id))), [knowledge, agent])
  const view = useMemo(() => ({ ...draft, knowledgeIds: usedKnowledge.map((k) => k.id) }), [draft, usedKnowledge])
  const errors = useMemo(() => fieldErrors(view, { takenNames, voices }), [view, takenNames, voices])
  const issues = useMemo(() => stepIssues(errors, draft.tests.count > 0), [errors, draft.tests.count])

  const buildCtx = { businessName: client.name, catalog, knowledge }
  const buildCtxRef = useRef(buildCtx)
  buildCtxRef.current = buildCtx

  /** Save the draft now: create it on the first save, update it after. Saves run one at a time. */
  const flush = useCallback((): Promise<Agent> => {
    window.clearTimeout(timer.current)
    const job = queue.current
      .catch(() => undefined)
      .then(async () => {
        if (!dirty.current && agentRef.current) return agentRef.current
        dirty.current = false
        setSaveState('saving')
        const d = draftRef.current
        const usedIds = agentRef.current ? knowledgeIdsFor(buildCtxRef.current.knowledge, agentRef.current.id) : []
        const config = configFromDraft({ ...d, knowledgeIds: usedIds }, baseRef.current, 'draft', buildCtxRef.current)
        const name = (d.name.trim() || agentRef.current?.name || `${client.name} agent`).slice(0, 120)
        try {
          let a: Agent
          if (!agentRef.current) {
            a = await api.addAgent(client.id, name, config)
            onCreated(a.id)
            navigate({ page: 'new', clientId: client.id, draftId: a.id, step: stepRef.current }, { replace: true })
            void reload()
          } else {
            a = await api.updateAgent(agentRef.current.id, name, config)
          }
          agentRef.current = a
          baseRef.current = { ...baseRef.current, stt_provider: a.config.stt_provider, llm_provider: a.config.llm_provider, tts_provider: a.config.tts_provider }
          setAgent(a)
          setSaveState('saved')
          setSaveError('')
          return a
        } catch (e) {
          dirty.current = true
          setSaveState('failed')
          setSaveError(e instanceof Error ? e.message : String(e))
          throw e
        }
      })
    queue.current = job
    return job
  }, [client.id, client.name, navigate, onCreated, reload])

  const set = useCallback(
    (patch: Partial<Draft>) => {
      const next = { ...draftRef.current, ...patch }
      draftRef.current = next
      setDraft(next)
      dirty.current = true
      window.clearTimeout(timer.current)
      timer.current = window.setTimeout(() => void flush().catch(() => undefined), 700)
    },
    [flush],
  )

  // Save what's pending when leaving the page.
  useEffect(
    () => () => {
      if (dirty.current) void flush().catch(() => undefined)
    },
    [flush],
  )

  const goStep = useCallback(
    (n: StepNo) => {
      const cur = draftRef.current
      if (!cur.visitedSteps.includes(stepRef.current)) set({ visitedSteps: [...cur.visitedSteps, stepRef.current].sort() })
      stepRef.current = n
      setStep(n)
      window.scrollTo?.({ top: 0 })
      const a = agentRef.current
      if (a) navigate({ page: 'new', clientId: client.id, draftId: a.id, step: n })
      else void flush().catch(() => undefined) // creating the draft puts it and the step in the URL
    },
    [client.id, flush, navigate, set],
  )

  // A new step replaces the page: move focus to its heading.
  const headingRef = useRef<HTMLHeadingElement>(null)
  const shownStep = useRef(step)
  useEffect(() => {
    if (shownStep.current === step) return
    shownStep.current = step
    headingRef.current?.focus()
  }, [step])

  const goLive = useCallback(async () => {
    const a = await flush()
    const d = draftRef.current
    const config = configFromDraft({ ...d, knowledgeIds: knowledgeIdsFor(buildCtxRef.current.knowledge, a.id) }, baseRef.current, 'live', buildCtxRef.current)
    const done = await api.updateAgent(a.id, d.name.trim(), config)
    if (d.direction === 'inbound' && d.phoneLineId) await api.setLineAgent(d.phoneLineId, a.id)
    agentRef.current = done
    setAgent(done)
    await reload()
    setLive(done)
  }, [flush, reload])

  const ctx: WizardCtx = {
    draft: view,
    set,
    agent,
    ensureSaved: flush,
    client,
    businessName: client.name,
    catalog,
    health,
    isAdmin,
    tts,
    voices,
    languages,
    lines: client.phone_lines,
    agents,
    knowledge,
    usedKnowledge,
    reloadKnowledge: loadKnowledge,
    takenNames,
    errors,
    issues,
    step,
    goStep,
    open: setDialog,
    goLive,
    goToAgents: () => navigate({ page: 'agents' }),
    navigate,
    openAgent: () => agentRef.current && navigate({ page: 'agent', clientId: client.id, agentId: agentRef.current.id, tab: 'prompt' }),
  }
  const meta = STEPS[step - 1]
  const close = () => setDialog(null)

  return (
    <WizardProvider value={ctx}>
      <div className={s.page}>
        <div className={s.head}>
          <div className={s.headText}>
            <span className={s.cap}>
              Create agent · {draft.name.trim() || 'New agent'}
              {isAdmin && ` · for ${client.name}`}
            </span>
            <h1 className={s.h1} ref={headingRef} tabIndex={-1}>
              {meta.heading}
            </h1>
            <p className={s.intro}>{meta.intro}</p>
          </div>
          <div className={s.headActions}>
            <div className={s.headButtons}>
              <SaveTag state={saveState} />
              <button type="button" className={cx(s.lnk, s.lnkD)} onClick={() => setDialog('deleteDraft')}>
                Delete draft
              </button>
              <Button
                variant="secondary"
                onClick={async () => {
                  if (dirty.current || agentRef.current) await flush().catch(() => undefined)
                  navigate({ page: 'agents' })
                }}
              >
                Save and exit
              </Button>
            </div>
            <span className={s.tip}>Your progress saves as you go.</span>
          </div>
        </div>
        {saveState === 'failed' && saveError && (
          <Notice tone="fail">
            <b>Couldn’t save the draft.</b> {saveError}
          </Notice>
        )}

        <nav aria-label="Steps" className={s.stepsNav}>
          <ol className={s.steps}>
            {STEPS.map((st) => {
              const state = stepState(st.no, step, draft.visitedSteps, issues)
              return (
                <li key={st.no}>
                  <button
                    type="button"
                    className={cx(s.step, state === 'current' && s.stepOn)}
                    aria-current={state === 'current' ? 'step' : undefined}
                    onClick={() => st.no !== step && goStep(st.no)}
                  >
                    <span className={s.stepNo}>{String(st.no).padStart(2, '0')}</span>
                    <span className={s.stepText}>
                      <span className={s.stepTitle}>{st.title}</span>
                      <span className={cx(s.stepSub, state === 'missing' && s.stepSubMissing, state === 'done' && s.stepSubDone)}>
                        {state === 'missing' && '● '}
                        {stepSubLine(state, st.no, draft.visitedSteps, issues)}
                      </span>
                    </span>
                  </button>
                </li>
              )
            })}
          </ol>
          <p className={s.srOnly} role="status">
            Step {step} of {STEPS.length}: {meta.title}
          </p>
          <span className={s.helpSm} style={{ paddingLeft: 4 }}>
            Open any step, in any order. A step marked ● still needs something before you can go live.
          </span>
        </nav>

        <div className={s.layout}>
          <div className={s.main} key={step}>
            {step === 1 && <StepWhat />}
            {step === 2 && <StepBusiness />}
            {step === 3 && <StepVoice />}
            {step === 4 && <StepTest />}
          </div>
          <Preview />
        </div>
      </div>

      <HoursDrawer open={dialog === 'hours'} onClose={close} />
      <NoteDownDialog open={dialog === 'noteDown'} onClose={close} />
      <AgentReadsDrawer open={dialog === 'agentReads'} onClose={close} />
      <AllVoicesDrawer open={dialog === 'allVoices'} onClose={close} />
      <AddKnowledgeDialog open={dialog === 'addKnowledge'} onClose={close} />
      <UseExistingDialog open={dialog === 'useExisting'} onClose={close} />
      <ConfirmDialog
        open={dialog === 'deleteDraft'}
        title="Delete this draft?"
        bullets={[
          `${draft.name.trim() || 'This agent'} and everything you’ve set up in it will be deleted.`,
          'Knowledge you added stays, so other agents can still use it.',
          'Phone lines stay as they are.',
        ]}
        confirmLabel="Delete draft"
        busyLabel="Deleting…"
        failedMessage="Couldn’t delete the draft. Check your internet and try again."
        cancelLabel="Keep draft"
        onConfirm={async () => {
          window.clearTimeout(timer.current)
          dirty.current = false
          await queue.current.catch(() => undefined)
          if (agentRef.current) await api.deleteAgent(agentRef.current.id)
        }}
        onCancel={close}
        onDone={() => {
          close()
          agentRef.current = null
          void reload()
          navigate({ page: 'agents' })
          toast.success('Draft deleted.')
        }}
      />
      {live && <GoLiveDialog agent={live} />}
    </WizardProvider>
  )
}

function knowledgeIdsFor(docs: KnowledgeDoc[], agentId: string): string[] {
  return docs.filter((k) => k.all_agents || k.agent_ids.includes(agentId)).map((k) => k.id)
}

function SaveTag({ state }: { state: SaveState }) {
  return (
    <span className={s.tag} role="status">
      <span className={state === 'failed' ? s.dotFail : s.dotIdle} />
      {state === 'saving' ? 'Draft · saving…' : state === 'failed' ? 'Draft · not saved' : state === 'idle' ? 'New draft' : 'Draft · saved'}
    </span>
  )
}

