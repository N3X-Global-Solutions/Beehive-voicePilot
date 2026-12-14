/** The dark-green "Live preview" beside every step (VoicePilot 010–013, 024, 025). */
import type { ReactNode } from 'react'
import { useWizard } from './context'
import { NATIVE, SOMETHING_ELSE, jobDefs, jobLine, knowsSummary, notesSummary, speaksLine, timeText } from './model'
import { Orb } from './ui'
import s from './wizard.module.css'

export function Preview() {
  const w = useWizard()
  const { draft, step, businessName, catalog } = w
  const name = draft.name.trim() || 'Your agent'
  const outbound = draft.direction === 'outbound'
  const line = w.lines.find((l) => l.id === draft.phoneLineId)
  const stepsDone = ([1, 2, 3] as const).every((n) => w.issues[n].length === 0)

  let tag = 'Idle'
  let speaking = false
  let body: ReactNode
  let subline = jobLine(draft)

  if (step === 1) {
    const jobs = jobDefs(draft.direction, draft.jobs)
    const lines = jobs.map((j) => (j.key === SOMETHING_ELSE ? (draft.customJob.trim().length >= 10 ? null : j.previewLine) : j.previewLine)).filter(Boolean)
    body = (
      <p className={s.ans}>
        Hi! I’m the voice agent for {businessName}. {lines.join(' ')}
      </p>
    )
  } else if (step === 2) {
    const sat = draft.hours?.sat
    if (sat?.open && !outbound) {
      tag = 'Speaking'
      speaking = true
      body = (
        <div className={s.previewSay}>
          <span className={s.bubbleQ}>What time do you close on Saturday?</span>
          <span className={s.bubbleA}>
            We’re open till {timeText(sat.closes)} on Saturday.{draft.jobs.includes('book_appointments') ? ' Shall I book a slot for you?' : ''}
          </span>
        </div>
      )
      subline = 'Answers from the hours on this page'
    } else {
      body = <p className={s.ansMuted}>I only answer from what you put on this page, so I won’t make things up.</p>
      subline = `Knows ${knowsSummary(draft).toLowerCase()}`
    }
  } else if (step === 3) {
    body = (
      <div className={s.previewSay}>
        <span className={s.previewCap}>First thing I’ll say</span>
        <p className={s.ans} lang={NATIVE[draft.language]?.lang}>
          {draft.greeting}
        </p>
      </div>
    )
    subline = speaksLine(catalog, w.tts, draft)
  } else {
    tag = 'Ready'
    const tested = draft.tests.count > 0
    body = (
      <>
        <p className={s.ansMuted}>
          {outbound ? (
            <>
              I call people through <b>campaigns you start</b>.
            </>
          ) : (
            <>
              I’m ready to take calls for <b>{businessName}</b>.
            </>
          )}{' '}
          {tested ? 'Go live when you are.' : 'Test me first!'}
        </p>
        <div>
          <Kv label="Job" value={jobLine(draft) || 'Not picked yet'} onEdit={() => w.goStep(1)} />
          <Kv label={outbound ? 'Calls show' : 'Number'} value={line ? line.number : 'None yet'} onEdit={() => w.goStep(1)} />
          <Kv label="Knows" value={knowsSummary(draft)} onEdit={() => w.goStep(2)} />
          <Kv label="Notes down" value={notesSummary(draft)} onEdit={() => w.goStep(2)} />
          <Kv label="Speaks" value={speaksLine(catalog, w.tts, draft)} onEdit={() => w.goStep(3)} />
        </div>
      </>
    )
    subline = tested ? (stepsDone ? 'Tested · ready to go live' : 'Tested') : 'Waiting for your test'
  }

  return (
    <aside aria-label="Live preview of your agent" className={s.preview}>
      <div className={s.previewTop}>
        <span className={s.previewCap}>Live preview</span>
        <span className={s.previewTag}>
          <span className={speaking ? s.dotLive : s.dotIdle} />
          {tag}
        </span>
      </div>
      <Orb speaking={speaking} />
      {body}
      <div className={s.previewFoot}>
        <span className={s.previewName}>{name}</span>
        {subline && <span className={s.previewSubline}>{subline}</span>}
      </div>
    </aside>
  )
}

function Kv({ label, value, onEdit }: { label: string; value: string; onEdit: () => void }) {
  return (
    <div className={s.kv}>
      <span>{label}</span>
      <b>{value}</b>
      <button type="button" className={s.kvEdit} onClick={onEdit} aria-label={`Edit ${label.toLowerCase()}`}>
        Edit
      </button>
    </div>
  )
}
