/** Step 2 · About the business (VoicePilot 011). Website, PDF and text become knowledge docs this agent answers from. */
import { useState } from 'react'
import { api } from '@/lib/api'
import { Button, cx } from '@/vp/components'
import { useWizard } from '../context'
import { MAX_NOTE_DOWN, NOTE_DOWN_PRESETS, hoursSummary, type Faq, type Offer } from '../model'
import { Counter, FieldError, Ico, Note, Pill } from '../ui'
import s from '../wizard.module.css'

const MAX_FAQS = 30

export function StepBusiness() {
  const w = useWizard()
  const { draft, set } = w
  const e = draft.visitedSteps.includes(2) ? w.errors : {}

  const setOffer = (i: number, patch: Partial<Offer>) => set({ offers: draft.offers.map((o, j) => (j === i ? { ...o, ...patch } : o)) })
  const setFaq = (i: number, patch: Partial<Faq>) => set({ faqs: draft.faqs.map((f, j) => (j === i ? { ...f, ...patch } : f)) })

  const presets = draft.direction ? NOTE_DOWN_PRESETS[draft.direction] : NOTE_DOWN_PRESETS.inbound
  const custom = draft.noteDown.filter((l) => !presets.includes(l))
  const togglePreset = (p: string) => set({ noteDown: draft.noteDown.includes(p) ? draft.noteDown.filter((x) => x !== p) : [...draft.noteDown, p] })

  return (
    <>
      <WebsiteCard />

      <KnowledgeCard />

      <section className={s.card} aria-labelledby="w2-basics">
        <div className={s.cardHead}>
          <h2 className={s.h2} id="w2-basics">
            The basics
          </h2>
        </div>
        <div className={s.col}>
          <label className={s.lbl} htmlFor="w2-desc">
            What does the business do?
          </label>
          <textarea
            id="w2-desc"
            className={s.ta}
            rows={3}
            value={draft.description}
            aria-invalid={e.description ? true : undefined}
            aria-describedby={e.description ? 'w2-desc-err w2-desc-help' : 'w2-desc-help'}
            onChange={(ev) => set({ description: ev.target.value })}
          />
          <FieldError id="w2-desc-err" message={e.description} />
          <p className={s.helpSm} id="w2-desc-help">
            At least 20 characters.
          </p>
        </div>
        <div className={s.col}>
          <label className={s.lbl} htmlFor="w2-addr">
            Address or area
          </label>
          <input id="w2-addr" className={s.in} value={draft.address} onChange={(ev) => set({ address: ev.target.value })} />
        </div>
        <div className={s.col}>
          <span className={s.lbl} id="w2-hrs">
            Working hours
          </span>
          <div className={s.row} aria-labelledby="w2-hrs" style={{ minHeight: 44, padding: '10px 14px' }}>
            <span style={{ flex: '1 1 0', fontSize: 14, fontWeight: 600 }}>{draft.hours ? hoursSummary(draft.hours) : 'Not set yet'}</span>
          </div>
          <button type="button" className={s.lnk} onClick={() => w.open('hours')}>
            {draft.hours ? 'Change hours' : 'Set hours'}
          </button>
        </div>
      </section>

      <section className={s.card} aria-labelledby="w2-offers">
        <div className={s.cardHead}>
          <h2 className={s.h2} id="w2-offers">
            What you offer and prices
          </h2>
          <p className={s.help}>Anything callers ask the price of. Leave the price empty if your staff should confirm it.</p>
        </div>
        <div className={cx(s.g3, s.cap)} aria-hidden="true">
          <span>What you offer · details</span>
          <span>Price</span>
          <span />
        </div>
        {draft.offers.map((o, i) => (
          <div key={i} className={s.offer}>
            <div className={s.g3}>
              <label className={s.srOnly} htmlFor={`w2-on${i}`}>
                Offer {i + 1} name
              </label>
              <input id={`w2-on${i}`} className={cx(s.in, s.bold)} value={o.name} onChange={(ev) => setOffer(i, { name: ev.target.value })} />
              <label className={s.srOnly} htmlFor={`w2-op${i}`}>
                Offer {i + 1} price
              </label>
              <input id={`w2-op${i}`} className={s.in} placeholder="Staff confirms" value={o.price} onChange={(ev) => setOffer(i, { price: ev.target.value })} />
              <button type="button" className={s.xb} aria-label={`Remove ${o.name || `offer ${i + 1}`}`} onClick={() => set({ offers: draft.offers.filter((_, j) => j !== i) })}>
                <Ico name="close" size={16} />
              </button>
            </div>
            <div className={s.g3}>
              <label className={s.srOnly} htmlFor={`w2-od${i}`}>
                Offer {i + 1} details
              </label>
              <input
                id={`w2-od${i}`}
                className={cx(s.in, s.g3Wide)}
                placeholder="Details (optional)"
                value={o.details}
                onChange={(ev) => setOffer(i, { details: ev.target.value })}
              />
            </div>
          </div>
        ))}
        <button type="button" className={s.lnk} onClick={() => set({ offers: [...draft.offers, { name: '', price: '', details: '' }] })}>
          + Add another
        </button>
      </section>

      <section className={s.card} aria-labelledby="w2-faqs">
        <div className={s.cardHead}>
          <div className={s.cardHeadRow}>
            <h2 className={s.h2} id="w2-faqs">
              Questions callers often ask
            </h2>
            <span className={s.tip}>
              {draft.faqs.filter((f) => f.question.trim()).length} of {MAX_FAQS}
            </span>
          </div>
          <p className={s.help}>The answers you want the agent to give. Both question and answer are needed.</p>
        </div>
        {draft.faqs.map((f, i) => (
          <div key={i} className={s.faq}>
            <div className={s.col} style={{ flex: '1 1 0' }}>
              <label className={s.srOnly} htmlFor={`w2-fq${i}`}>
                Question {i + 1}
              </label>
              <input
                id={`w2-fq${i}`}
                className={cx(s.in, s.bold)}
                placeholder="Question"
                value={f.question}
                aria-invalid={e.faqs?.[i] ? true : undefined}
                onChange={(ev) => setFaq(i, { question: ev.target.value })}
              />
              <label className={s.srOnly} htmlFor={`w2-fa${i}`}>
                Answer {i + 1}
              </label>
              <textarea
                id={`w2-fa${i}`}
                className={cx(s.ta, s.taSm)}
                rows={2}
                placeholder="Answer"
                value={f.answer}
                aria-invalid={e.faqs?.[i] ? true : undefined}
                onChange={(ev) => setFaq(i, { answer: ev.target.value })}
              />
              <FieldError message={e.faqs?.[i]} />
            </div>
            <button type="button" className={s.xb} aria-label="Remove this question" onClick={() => set({ faqs: draft.faqs.filter((_, j) => j !== i) })}>
              <Ico name="close" size={16} />
            </button>
          </div>
        ))}
        {draft.faqs.length < MAX_FAQS && (
          <button type="button" className={s.lnk} onClick={() => set({ faqs: [...draft.faqs, { question: '', answer: '' }] })}>
            + Add a question
          </button>
        )}
      </section>

      <section className={s.card} aria-labelledby="w2-notes">
        <div className={s.cardHead}>
          <h2 className={s.h2} id="w2-notes">
            What should the agent note down?
          </h2>
          <p className={s.help}>These show in Call details after every call. Caller name and phone number are always noted.</p>
        </div>
        <div className={s.chips}>
          <span className={s.chipLock}>✓ Caller name</span>
          <span className={s.chipLock} title="Comes from caller ID">
            ✓ Phone number
          </span>
          {presets.map((p) => (
            <button key={p} type="button" className={s.chip} aria-pressed={draft.noteDown.includes(p)} onClick={() => togglePreset(p)}>
              {p}
            </button>
          ))}
          {custom.map((label) => (
            <button
              key={label}
              type="button"
              className={s.chip}
              aria-pressed="true"
              aria-label={`${label}. Remove`}
              onClick={() => set({ noteDown: draft.noteDown.filter((x) => x !== label) })}
            >
              {label}
            </button>
          ))}
          {custom.length < MAX_NOTE_DOWN && (
            <button type="button" className={s.chipAdd} onClick={() => w.open('noteDown')}>
              + Add something to note down
            </button>
          )}
        </div>
      </section>

      <section className={s.card} aria-labelledby="w2-behave">
        <div className={s.cardHead}>
          <h2 className={s.h2} id="w2-behave">
            How it should behave
          </h2>
          <p className={s.help}>Optional. Most agents need nothing here.</p>
        </div>
        <div className={s.col}>
          <label className={s.lbl} htmlFor="w2-extra">
            Extra instructions (optional)
          </label>
          <textarea
            id="w2-extra"
            className={s.ta}
            rows={3}
            maxLength={1500}
            placeholder="For example: Speak slowly with older callers."
            value={draft.extraInstructions}
            onChange={(ev) => set({ extraInstructions: ev.target.value })}
          />
          <Counter value={draft.extraInstructions.length} max={1500} />
          <p className={s.helpSm}>
            Anything else about how the agent should talk or behave. Put prices, hours and answers in the fields above so they stay in one place.
          </p>
        </div>
        <div className={s.col}>
          <label className={s.lbl} htmlFor="w2-never">
            Anything the agent must never say or promise? (optional)
          </label>
          <textarea id="w2-never" className={cx(s.ta, s.taSm)} rows={2} value={draft.never} onChange={(ev) => set({ never: ev.target.value })} />
        </div>
        <button type="button" className={s.lnk} onClick={() => w.open('agentReads')}>
          <Ico name="eye" size={16} /> See exactly what the agent reads
        </button>
      </section>

      <div className={s.navRow}>
        <Button variant="ghost" onClick={() => w.goStep(1)}>
          <Ico name="arrowLeft" size={16} /> Back
        </Button>
        <Button variant="primary" arrow onClick={() => w.goStep(3)}>
          Next: Voice &amp; calls
        </Button>
      </div>
    </>
  )
}

/** "Teach it from your website or a PDF": the page is read into a knowledge doc this agent answers from. */
function WebsiteCard() {
  const w = useWizard()
  const [url, setUrl] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [done, setDone] = useState('')

  async function read() {
    setBusy(true)
    setError('')
    setDone('')
    try {
      const agent = await w.ensureSaved()
      const raw = url.trim()
      const doc = await api.addKnowledge(w.client.id, {
        kind: 'url',
        title: '',
        url: /^https?:\/\//i.test(raw) ? raw : `https://${raw}`,
        all_agents: false,
        agent_ids: [agent.id],
      })
      await w.reloadKnowledge()
      setDone(`Read ${doc.chars.toLocaleString('en-IN')} characters from ${hostOf(raw)}. The agent now answers from “${doc.title}”.`)
      setUrl('')
    } catch (e) {
      setError(`We couldn’t read ${hostOf(url) || 'that website'}. ${e instanceof Error ? e.message : ''}`.trim())
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className={s.card} aria-labelledby="w2-site">
      <div className={s.cardHead}>
        <h2 className={s.h2} id="w2-site">
          Teach it from your website or a PDF
        </h2>
        <p className={s.help}>We read it and the agent answers from it. Nothing you typed below is changed.</p>
      </div>
      <div className={s.rowWrap}>
        <label className={s.srOnly} htmlFor="w2-src">
          Website link
        </label>
        <input
          id="w2-src"
          className={s.in}
          style={{ flex: '1 1 240px', width: 'auto' }}
          value={url}
          placeholder="yourshop.in"
          onChange={(ev) => setUrl(ev.target.value)}
          onKeyDown={(ev) => ev.key === 'Enter' && url.trim() && !busy && void read()}
          aria-invalid={error ? true : undefined}
        />
        <Button variant="secondary" onClick={() => w.open('addKnowledge')}>
          Upload PDF
        </Button>
        <Button variant="primary" busy={busy} busyLabel="Reading…" onClick={() => void read()} disabled={!url.trim()}>
          Read the website
        </Button>
      </div>
      <FieldError message={error} />
      {done && (
        <Note tone="ok" role="status">
          {done}
        </Note>
      )}
    </section>
  )
}

function hostOf(url: string): string {
  try {
    return new URL(/^https?:\/\//i.test(url) ? url : `https://${url}`).host
  } catch {
    return url
  }
}

/** "Knowledge this agent uses" (011). */
function KnowledgeCard() {
  const w = useWizard()
  const [busyId, setBusyId] = useState('')
  const used = w.usedKnowledge
  const more = w.knowledge.filter((k) => !used.includes(k)).length

  async function remove(id: string) {
    if (!w.agent) return
    setBusyId(id)
    try {
      const full = await api.knowledgeDoc(id)
      await api.updateKnowledge(id, { title: full.title, content: full.content, all_agents: false, agent_ids: full.agent_ids.filter((a) => a !== w.agent!.id) })
      await w.reloadKnowledge()
    } finally {
      setBusyId('')
    }
  }

  return (
    <section className={s.card} aria-labelledby="w2-kb">
      <div className={s.cardHead}>
        <div className={s.cardHeadRow}>
          <h2 className={s.h2} id="w2-kb">
            Knowledge this agent uses
          </h2>
          <Pill>{used.length} in use</Pill>
        </div>
        <p className={s.help}>Price lists, product pages and policies the agent answers from. Add, edit or remove them here.</p>
      </div>
      {used.length > 0 && (
        <div className={s.list}>
          {used.map((kb) => {
            const others = kb.all_agents ? ['every agent'] : kb.agent_ids.filter((id) => id !== w.agent?.id).map((id) => w.agents.find((a) => a.id === id)?.name).filter(Boolean)
            return (
              <div key={kb.id} className={s.row}>
                <span className={cx(s.ic, s.icInfo, s.icSm)}>
                  <Ico name={kb.kind === 'url' ? 'globe' : kb.kind === 'file' ? 'file' : 'book'} size={18} />
                </span>
                <span className={s.rowMain}>
                  <span className={s.rowTitleLine}>
                    <span className={s.rowTitle}>{kb.title}</span>
                    <Pill>{kb.chars.toLocaleString('en-IN')} characters</Pill>
                  </span>
                  <span className={s.tip}>{kb.all_agents ? 'Used by every agent of this business' : others.length ? `Used by this agent, ${others.join(', ')}` : 'Used by this agent'}</span>
                </span>
                {!kb.all_agents && (
                  <span className={s.rowActions}>
                    <button
                      type="button"
                      className={cx(s.lnk, s.lnkD, s.lnkSm)}
                      aria-label={`Remove from this agent: ${kb.title}`}
                      disabled={busyId === kb.id}
                      onClick={() => void remove(kb.id)}
                    >
                      {busyId === kb.id ? 'Removing…' : 'Remove from this agent'}
                    </button>
                  </span>
                )}
              </div>
            )
          })}
        </div>
      )}
      <div className={s.links}>
        <Button variant="secondary" onClick={() => w.open('addKnowledge')}>
          <Ico name="plus" size={16} /> Add knowledge
        </Button>
        {more > 0 && (
          <button type="button" className={s.lnk} onClick={() => w.open('useExisting')}>
            Use one you already have ({more} more)
          </button>
        )}
      </div>
      <p className={s.tip}>Editing shared knowledge updates it for every agent using it. Remove from this agent takes it off this agent only.</p>
    </section>
  )
}
