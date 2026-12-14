/** The wizard's drawers and pop-ups (VoicePilot 014/027, 019, 020, 021, 023, 029–031). */
import { useState } from 'react'
import { api, type Agent, type KnowledgeDoc, type WorkingHours, type WeekdayKey } from '@/lib/api'
import { Button, Drawer, ErrorBlock, Modal, cx, useToast } from '@/vp/components'
import { useWizard } from './context'
import { MAX_NOTE_DOWN, WEEKDAYS, buildInstructions, emptyHours, hoursSummary, languageLabel, languageName, voiceName, voiceStyle } from './model'
import { TabList } from './RadioGroup'
import { Counter, FieldError, Ico, Note, Pill, Switch } from './ui'
import s from './wizard.module.css'

/* ------------------------------------------------------------------ */
/* 019 Working hours                                                   */
/* ------------------------------------------------------------------ */

export function HoursDrawer({ open, onClose }: { open: boolean; onClose: () => void }) {
  if (!open) return null
  return <HoursBody onClose={onClose} />
}

function HoursBody({ onClose }: { onClose: () => void }) {
  const w = useWizard()
  const [hours, setHours] = useState<WorkingHours>(() => structuredClone(w.draft.hours ?? emptyHours()))
  const setDay = (k: WeekdayKey, patch: Partial<WorkingHours[WeekdayKey]>) => setHours((h) => ({ ...h, [k]: { ...h[k], ...patch } }))
  const bad = WEEKDAYS.filter((d) => hours[d.key].open && hours[d.key].closes <= hours[d.key].opens)

  function copyMonday() {
    setHours((h) => {
      const next = { ...h }
      for (const k of ['tue', 'wed', 'thu', 'fri'] as WeekdayKey[]) next[k] = { ...h.mon }
      return next
    })
  }

  return (
    <Drawer
      open
      onClose={onClose}
      title="Working hours"
      width={540}
      closeOnOutsideClick={false}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            variant="primary"
            disabled={bad.length > 0}
            onClick={() => {
              w.set({ hours })
              onClose()
            }}
          >
            Use these hours
          </Button>
        </>
      }
    >
      <div className={s.dlgBody}>
        <p className={s.dlgIntro}>When the business is open. The agent answers from these hours. Times are IST.</p>
        <button type="button" className={s.lnk} onClick={copyMonday}>
          Copy Monday to all weekdays
        </button>
        <div>
          {WEEKDAYS.map((d) => {
            const day = hours[d.key]
            return (
              <div key={d.key} className={s.dayRow}>
                <span className={s.dayName}>{d.short}</span>
                <Switch checked={day.open} label={`${d.short} open`} onChange={(v) => setDay(d.key, { open: v })} />
                {day.open ? (
                  <div className={s.dayTimes}>
                    <div className={s.timePair}>
                      <label className={s.srOnly} htmlFor={`h-${d.key}-a`}>
                        {d.short} opens
                      </label>
                      <input id={`h-${d.key}-a`} type="time" className={s.in} value={day.opens} onChange={(e) => setDay(d.key, { opens: e.target.value })} />
                      <span aria-hidden="true">–</span>
                      <label className={s.srOnly} htmlFor={`h-${d.key}-b`}>
                        {d.short} closes
                      </label>
                      <input
                        id={`h-${d.key}-b`}
                        type="time"
                        className={s.in}
                        value={day.closes}
                        aria-invalid={bad.includes(d) || undefined}
                        onChange={(e) => setDay(d.key, { closes: e.target.value })}
                      />
                    </div>
                  </div>
                ) : (
                  <span className={s.helpSm}>Closed</span>
                )}
              </div>
            )
          })}
        </div>
        {bad.length > 0 && <FieldError message={`Closing time must be after opening time (${bad.map((d) => d.short).join(', ')}).`} />}
        <p className={s.tip}>
          Shows as: <b>{hoursSummary(hours)}</b>
        </p>
      </div>
    </Drawer>
  )
}

/* ------------------------------------------------------------------ */
/* 020 Add something to note down                                      */
/* ------------------------------------------------------------------ */

export function NoteDownDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  if (!open) return null
  return <NoteDownBody onClose={onClose} />
}

function NoteDownBody({ onClose }: { onClose: () => void }) {
  const w = useWizard()
  const [label, setLabel] = useState('')
  const [error, setError] = useState('')
  const count = w.draft.noteDown.length

  function submit() {
    const l = label.trim()
    if (l.length < 1 || l.length > 40) return setError('Use 1–40 characters.')
    if (w.draft.noteDown.some((x) => x.toLowerCase() === l.toLowerCase()) || /^(caller name|phone number|name|phone)$/i.test(l))
      return setError('It already notes that down.')
    w.set({ noteDown: [...w.draft.noteDown, l] })
    onClose()
  }

  return (
    <Modal
      open
      onClose={onClose}
      title="Add something to note down"
      closeOnOutsideClick={!label}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" onClick={submit}>
            Add
          </Button>
        </>
      }
    >
      <form
        className={s.dlgBody}
        onSubmit={(e) => {
          e.preventDefault()
          submit()
        }}
      >
        <div className={s.col}>
          <label className={s.lbl} htmlFor="nd-label">
            What should it note down?
          </label>
          <input
            id="nd-label"
            className={s.in}
            maxLength={40}
            data-autofocus
            value={label}
            aria-invalid={error ? true : undefined}
            aria-describedby="nd-help"
            onChange={(e) => {
              setLabel(e.target.value)
              setError('')
            }}
          />
          <FieldError message={error} />
          <Counter value={label.length} max={40} />
          <p className={s.helpSm} id="nd-help">
            For example: Laptop model, Budget, Warranty card number.
          </p>
        </div>
        <p className={s.tip}>
          {count} of {MAX_NOTE_DOWN} added. It shows in Call details after each call.
        </p>
      </form>
    </Modal>
  )
}

/* ------------------------------------------------------------------ */
/* 021 What the agent reads                                            */
/* ------------------------------------------------------------------ */

export function AgentReadsDrawer({ open, onClose }: { open: boolean; onClose: () => void }) {
  const w = useWizard()
  const toast = useToast()
  if (!open) return null
  const text = buildInstructions(w.draft, { businessName: w.businessName, catalog: w.catalog, knowledge: w.knowledge })
  return (
    <Drawer
      open
      onClose={onClose}
      title="What the agent reads"
      width={600}
      footer={
        <Button variant="secondary" onClick={onClose}>
          Close
        </Button>
      }
    >
      <div className={s.dlgBody}>
        <p className={s.dlgIntro}>Built from steps 1 to 3. Change the fields to change it. Knowledge you added is read alongside it.</p>
        <div className={s.cardHeadRow}>
          <Pill>Read-only · updates as you edit</Pill>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              void navigator.clipboard?.writeText(text).catch(() => undefined)
              toast.success('Copied.')
            }}
          >
            <Ico name="copy" size={14} /> Copy
          </Button>
        </div>
        <pre className={s.reads} data-testid="agent-reads">
          {text}
        </pre>
      </div>
    </Drawer>
  )
}

/* ------------------------------------------------------------------ */
/* 023 All voices                                                      */
/* ------------------------------------------------------------------ */

export function AllVoicesDrawer({ open, onClose }: { open: boolean; onClose: () => void }) {
  const w = useWizard()
  const [filter, setFilter] = useState('all')
  if (!open) return null
  const groups = [...new Set(w.voices.map((v) => v.group).filter(Boolean))]
  const rows = w.voices.filter((v) => filter === 'all' || v.group === filter)
  const primary = languageName(w.catalog, w.draft.language)

  return (
    <Drawer
      open
      onClose={onClose}
      title="All voices"
      width={560}
      footer={
        <Button variant="secondary" onClick={onClose}>
          Close
        </Button>
      }
    >
      <div className={s.dlgBody}>
        <p className={s.dlgIntro}>Every voice here speaks {primary}, your starting language.</p>
        {groups.length > 1 && (
          <TabList className={s.tabs} aria-label="Filter voices">
            {['all', ...groups].map((g) => (
              <button key={g} type="button" role="tab" className={s.tab} aria-selected={filter === g} onClick={() => setFilter(g)}>
                {g === 'all' ? 'All' : g}
              </button>
            ))}
          </TabList>
        )}
        <div className={s.list}>
          {rows.map((v) => {
            const inUse = w.draft.voice === v.id
            return (
              <div key={v.id} className={cx(s.row, inUse && s.rowOn)}>
                <span className={s.rowMain}>
                  <span className={s.rowTitle}>{v.name}</span>
                  <span className={s.optDesc}>{voiceStyle(v)}</span>
                  <span className={s.tip}>{v.language === '*' ? 'Speaks every language' : v.group || languageName(w.catalog, v.language)}</span>
                </span>
                <span className={s.rowActions}>
                  {inUse ? (
                    <Pill>In use</Pill>
                  ) : (
                    <Button variant="primary" size="sm" aria-label={`Use ${v.name}`} onClick={() => w.set({ voice: v.id })}>
                      Use
                    </Button>
                  )}
                </span>
              </div>
            )
          })}
        </div>
      </div>
    </Drawer>
  )
}

/* ------------------------------------------------------------------ */
/* 029 Add knowledge                                                   */
/* ------------------------------------------------------------------ */

type Source = 'text' | 'url' | 'file'

function toBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result).split(',')[1] ?? '')
    reader.onerror = () => reject(reader.error)
    reader.readAsDataURL(file)
  })
}

export function AddKnowledgeDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  if (!open) return null
  return <AddKnowledgeBody onClose={onClose} />
}

function AddKnowledgeBody({ onClose }: { onClose: () => void }) {
  const w = useWizard()
  const toast = useToast()
  const [source, setSource] = useState<Source>('file')
  const [title, setTitle] = useState('')
  const [content, setContent] = useState('')
  const [url, setUrl] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const canAdd = source === 'text' ? content.trim().length > 0 && title.trim().length > 0 : source === 'url' ? url.trim().length > 3 : !!file

  async function add() {
    setBusy(true)
    setError('')
    try {
      const agent = await w.ensureSaved()
      const base = { title: title.trim(), all_agents: false, agent_ids: [agent.id] }
      const raw = url.trim()
      const doc =
        source === 'text'
          ? await api.addKnowledge(w.client.id, { ...base, kind: 'text', content })
          : source === 'url'
            ? await api.addKnowledge(w.client.id, { ...base, kind: 'url', url: /^https?:\/\//i.test(raw) ? raw : `https://${raw}` })
            : await api.addKnowledge(w.client.id, { ...base, kind: 'file', filename: file!.name, data_base64: await toBase64(file!) })
      await w.reloadKnowledge()
      toast.success('Knowledge added.', { body: `${w.draft.name.trim() || 'The agent'} now answers from “${doc.title}”.` })
      onClose()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal
      open
      onClose={onClose}
      title="Add knowledge"
      width={560}
      dismissible={!busy}
      closeOnOutsideClick={false}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button variant="primary" busy={busy} busyLabel="Adding…" disabled={!canAdd} onClick={() => void add()}>
            Add knowledge
          </Button>
        </>
      }
    >
      <div className={s.dlgBody}>
        <p className={s.dlgIntro}>A price list, brochure, menu or policy. The agent answers from it on every call.</p>
        <TabList className={s.tabs} aria-label="Where it comes from">
          {(
            [
              ['file', 'Upload a file'],
              ['url', 'Website page'],
              ['text', 'Type or paste'],
            ] as const
          ).map(([k, l]) => (
            <button key={k} type="button" role="tab" className={s.tab} aria-selected={source === k} onClick={() => setSource(k)}>
              {l}
            </button>
          ))}
        </TabList>
        {source === 'file' && (
          <div className={s.col}>
            <label className={s.lbl} htmlFor="kb-file">
              File
            </label>
            <input id="kb-file" className={s.in} type="file" accept=".pdf,.docx,.txt,.md,.csv" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            <p className={s.helpSm}>PDF, Word, text or CSV.</p>
          </div>
        )}
        {source === 'url' && (
          <div className={s.col}>
            <label className={s.lbl} htmlFor="kb-url">
              Page link
            </label>
            <input id="kb-url" className={s.in} placeholder="yourshop.in/prices" value={url} onChange={(e) => setUrl(e.target.value)} />
          </div>
        )}
        <div className={s.col}>
          <label className={s.lbl} htmlFor="kb-title">
            Name it {source === 'text' ? '' : '(optional)'}
          </label>
          <input id="kb-title" className={s.in} maxLength={160} placeholder="For example: Price list 2026" value={title} onChange={(e) => setTitle(e.target.value)} />
        </div>
        {source === 'text' && (
          <div className={s.col}>
            <label className={s.lbl} htmlFor="kb-text">
              Text
            </label>
            <textarea id="kb-text" className={s.ta} rows={8} value={content} onChange={(e) => setContent(e.target.value)} />
          </div>
        )}
        {error && <ErrorBlock variant="form" message={error} />}
      </div>
    </Modal>
  )
}

/* ------------------------------------------------------------------ */
/* 031 Use knowledge you already have                                  */
/* ------------------------------------------------------------------ */

export function UseExistingDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  if (!open) return null
  return <UseExistingBody onClose={onClose} />
}

function UseExistingBody({ onClose }: { onClose: () => void }) {
  const w = useWizard()
  const others = w.knowledge.filter((k) => !w.usedKnowledge.includes(k))
  const [picked, setPicked] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const usedBy = (k: KnowledgeDoc) => k.agent_ids.map((id) => w.agents.find((a) => a.id === id)?.name).filter(Boolean)

  async function use() {
    setBusy(true)
    setError('')
    try {
      const agent: Agent = await w.ensureSaved()
      for (const id of picked) {
        const full = await api.knowledgeDoc(id)
        await api.updateKnowledge(id, { title: full.title, content: full.content, all_agents: full.all_agents, agent_ids: [...new Set([...full.agent_ids, agent.id])] })
      }
      await w.reloadKnowledge()
      onClose()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal
      open
      onClose={onClose}
      title="Use knowledge you already have"
      width={560}
      dismissible={!busy}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button variant="primary" busy={busy} busyLabel="Adding…" disabled={picked.length === 0} onClick={() => void use()}>
            {picked.length > 1 ? `Use these ${picked.length}` : 'Use it'}
          </Button>
        </>
      }
    >
      <div className={s.dlgBody}>
        <p className={s.dlgIntro}>Pick what this agent should also answer from. Other agents keep using it too.</p>
        <div className={s.list}>
          {others.map((k) => {
            const on = picked.includes(k.id)
            const by = usedBy(k)
            return (
              <button
                key={k.id}
                type="button"
                role="checkbox"
                aria-checked={on}
                className={cx(s.row, on && s.rowOn)}
                onClick={() => setPicked(on ? picked.filter((x) => x !== k.id) : [...picked, k.id])}
              >
                <span className={cx(s.chk, on && s.chkOn)} aria-hidden="true" />
                <span className={s.rowMain}>
                  <span className={s.rowTitle}>{k.title}</span>
                  <span className={s.tip}>
                    {k.chars.toLocaleString('en-IN')} characters · {by.length ? `Used by ${by.join(', ')}` : 'Not used by any agent'}
                  </span>
                </span>
              </button>
            )
          })}
        </div>
        {error && <ErrorBlock variant="form" message={error} />}
      </div>
    </Modal>
  )
}

/* ------------------------------------------------------------------ */
/* 014 / 027 After going live                                          */
/* ------------------------------------------------------------------ */

export function GoLiveDialog({ agent }: { agent: Agent }) {
  const w = useWizard()
  const p = agent.config.profile ?? {}
  const outbound = p.direction === 'outbound'
  const line = w.lines.find((l) => l.id === p.phone_line_id)
  const shown = line?.number ?? null
  const first = w.agents.filter((a) => a.config.profile?.status !== 'draft').length === 0 && !outbound
  const speaks = `${voiceName(w.catalog, agent.config.tts_provider, agent.config.voice)} · ${languageLabel(w.catalog, { language: agent.config.language, otherLanguages: p.other_languages ?? [] })}`
  const voiceLine = outbound ? `Makes calls · ${speaks}` : speaks

  let title: string
  let body: string
  if (first) {
    title = 'Your agent is live!'
    body = shown ? `${agent.name} answers calls on ${shown}.` : `${agent.name} is live. It answers calls once it has a number.`
  } else if (outbound) {
    title = `${agent.name} is ready`
    body = shown
      ? `It makes calls for your campaigns, from ${shown}. Start a campaign to give it people to call.`
      : 'It makes calls for your campaigns. Start a campaign to give it people to call.'
  } else {
    title = `${agent.name} is ready`
    body = shown ? `It answers calls on ${shown}.` : 'It answers calls once it has a number.'
  }

  return (
    <Modal
      open
      onClose={w.openAgent}
      title={title}
      width={520}
      footer={
        <>
          <Button variant="secondary" onClick={w.openAgent}>
            View agent
          </Button>
          {outbound && !w.isAdmin ? (
            <Button variant="primary" arrow onClick={() => w.navigate({ page: 'campaigns' })}>
              Start a campaign
            </Button>
          ) : (
            <Button variant="primary" arrow onClick={() => w.navigate({ page: 'overview' })}>
              Go to my dashboard
            </Button>
          )}
        </>
      }
    >
      <div className={s.dlgBody}>
        <p className={s.dlgIntro}>{body}</p>
        <div className={s.glNum}>
          <span className={s.glNumIc}>
            <Ico name={outbound ? 'phoneOut' : 'phoneIn'} size={20} />
          </span>
          <span className={s.col} style={{ gap: 2, minWidth: 0 }}>
            <span style={{ fontWeight: 700, fontSize: 15 }}>{agent.name}</span>
            <span style={{ fontSize: 12, color: '#c3d6c7' }}>{voiceLine}</span>
          </span>
          <span className={s.col} style={{ gap: 2, alignItems: 'flex-end' }}>
            <span className={s.glLive}>
              <i />
              LIVE
            </span>
            {shown && <span className={s.glPhone}>{shown}</span>}
          </span>
        </div>
        <Note tone="info">Change anything later from Agents. Calls and what it noted down show in Calls.</Note>
      </div>
    </Modal>
  )
}

