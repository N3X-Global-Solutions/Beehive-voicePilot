/** Step 1 · What it does (VoicePilot 010 answers calls, 016 makes calls). */
import { Badge, Button, cx } from '@/vp/components'
import type { Tone } from '@/vp/statuses'
import { useWizard } from '../context'
import { JOBS, SOMETHING_ELSE, defaultAgentName, defaultGreeting, isDefaultGreeting, type Direction } from '../model'
import { RadioGroup } from '../RadioGroup'
import { Counter, FieldError, Ico } from '../ui'
import s from '../wizard.module.css'

export function StepWhat() {
  const w = useWizard()
  const { draft, takenNames, businessName, set } = w
  const showErrors = draft.visitedSteps.includes(1)
  const e = showErrors ? w.errors : {}
  const { direction, jobs, customJob } = draft

  /** The name follows the default until the owner types their own. */
  function namePatch(nextDirection: Direction | null, nextJobs: string[]) {
    const current = draft.name.trim()
    const before = defaultAgentName(businessName, direction, jobs, takenNames)
    return current === '' || current === before ? { name: defaultAgentName(businessName, nextDirection, nextJobs, takenNames) } : {}
  }

  function pickDirection(d: Direction) {
    if (d === direction) return
    const greeting = isDefaultGreeting(draft.greeting, businessName) ? (defaultGreeting(draft.language, businessName, d) ?? draft.greeting) : draft.greeting
    set({ ...namePatch(d, []), direction: d, jobs: [], noteDown: [], greeting })
  }

  function toggleJob(key: string) {
    const next = jobs.includes(key) ? jobs.filter((j) => j !== key) : [...jobs, key]
    set({ ...namePatch(direction, next), jobs: next })
  }

  const catalog = direction ? JOBS[direction] : []
  const outbound = direction === 'outbound'

  return (
    <>
      <section className={s.card} aria-labelledby="w1-how">
        <div className={s.cardHead}>
          <h2 className={s.h2} id="w1-how">
            How will this agent work?
          </h2>
          <p className={s.help}>Pick one. This can’t be changed later. To do both, create a second agent.</p>
        </div>
        <RadioGroup className={s.seg} aria-label="How the agent works">
          <button type="button" className={s.segb} role="radio" aria-checked={direction === 'inbound'} onClick={() => pickDirection('inbound')}>
            <span className={cx(s.ic, s.icOk)}>
              <Ico name="phoneIn" size={20} />
            </span>
            <span className={s.segText}>
              <span className={s.segTitle}>Answer calls from customers</span>
              <span className={s.helpSm}>It picks up when customers call your number.</span>
            </span>
          </button>
          <button type="button" className={s.segb} role="radio" aria-checked={direction === 'outbound'} onClick={() => pickDirection('outbound')}>
            <span className={cx(s.ic, s.icWarn)}>
              <Ico name="phoneOut" size={20} />
            </span>
            <span className={s.segText}>
              <span className={s.segTitle}>Call customers for you</span>
              <span className={s.helpSm}>It makes calls through the campaigns you start.</span>
            </span>
          </button>
        </RadioGroup>
        <FieldError message={e.direction} />
      </section>

      {direction && (
        <section className={s.card} aria-labelledby="w1-do">
          <div className={s.cardHead}>
            <h2 className={s.h2} id="w1-do">
              What should it do?
            </h2>
            <p className={s.help}>
              {outbound
                ? 'Pick one or more. An agent that makes calls only calls through campaigns you start.'
                : 'Pick one or more. We set up the call flow for them. Watch the preview change.'}
            </p>
          </div>
          <div className={s.jobs} role="group" aria-label="What it should do">
            {catalog.map((j) => {
              const on = jobs.includes(j.key)
              return (
                <button key={j.key} type="button" className={s.job} aria-pressed={on} onClick={() => toggleJob(j.key)}>
                  <span className={s.jobIc}>
                    <Ico name={j.icon} size={22} />
                  </span>
                  <span className={s.jobText}>
                    <span className={s.jobTitle}>{j.label}</span>
                    <span className={s.jobDesc}>{j.description}</span>
                  </span>
                  <span className={cx(s.chk, on && s.chkOn)} aria-hidden="true" />
                </button>
              )
            })}
          </div>
          <FieldError message={e.jobs} />
          {jobs.includes(SOMETHING_ELSE) && (
            <div className={s.col}>
              <label className={s.lbl} htmlFor="w1-custom">
                Describe the job in a sentence or two
              </label>
              <textarea
                id="w1-custom"
                className={cx(s.ta, s.taSm)}
                rows={2}
                maxLength={300}
                value={customJob}
                aria-invalid={e.customJob ? true : undefined}
                aria-describedby={e.customJob ? 'w1-custom-err' : undefined}
                onChange={(ev) => set({ customJob: ev.target.value })}
              />
              <FieldError id="w1-custom-err" message={e.customJob} />
              <Counter value={customJob.length} max={300} />
            </div>
          )}
        </section>
      )}

      {direction && <LineSection />}

      <section className={s.card}>
        <div className={s.col}>
          <label className={s.lbl} htmlFor="w1-name">
            Agent name
          </label>
          <input
            id="w1-name"
            className={s.in}
            maxLength={40}
            value={draft.name}
            aria-invalid={e.name ? true : undefined}
            aria-describedby={e.name ? 'w1-name-err w1-name-help' : 'w1-name-help'}
            onChange={(ev) => set({ name: ev.target.value })}
          />
          <FieldError id="w1-name-err" message={e.name ?? (draft.name.trim() && w.errors.name?.startsWith('You already') ? w.errors.name : undefined)} />
          <p className={s.helpSm} id="w1-name-help">
            Only your team sees this name. 2–40 characters, different from your other agents.
          </p>
        </div>
      </section>

      <div className={s.navRow}>
        <span />
        <Button variant="primary" arrow onClick={() => w.goStep(2)}>
          Next: About the business
        </Button>
      </div>
    </>
  )
}

/** The phone line it answers (inbound) or that its calls show (outbound). */
function LineSection() {
  const w = useWizard()
  const { draft, set } = w
  const outbound = draft.direction === 'outbound'
  const agentName = (id: string) => w.agents.find((a) => a.id === id)?.name
  const picked = w.lines.find((l) => l.id === draft.phoneLineId)
  const takenFrom = !outbound && picked?.inbound_agent_id && picked.inbound_agent_id !== w.agent?.id ? agentName(picked.inbound_agent_id) : undefined

  return (
    <section className={s.card} aria-labelledby="w1-num">
      <div className={s.cardHead}>
        <h2 className={s.h2} id="w1-num">
          {outbound ? 'Which number should its calls show?' : 'Which number should it answer?'}
        </h2>
        <p className={s.help}>
          {outbound
            ? 'Calls show this number. If someone calls it back, the agent that answers it picks up.'
            : 'Callers reach the agent on this number once it goes live.'}
        </p>
      </div>
      {w.lines.length === 0 ? (
        <p className={s.help}>
          No phone line yet. {w.isAdmin ? 'Add one to this business on Clients.' : 'Add one on Phone line.'} You can still create and test the agent in the browser.
        </p>
      ) : (
        <>
          <RadioGroup className={s.list} aria-label={outbound ? 'Number its calls show' : 'Number it answers'}>
            {w.lines.map((l) => {
              const answeredBy = l.inbound_agent_id ? agentName(l.inbound_agent_id) : undefined
              const sub = [
                l.provider === 'plivo' ? 'Plivo' : 'Exotel',
                l.label,
                answeredBy ? `answered by ${answeredBy}` : l.inbound_agent_id === w.agent?.id && w.agent ? 'answered by this agent' : 'not answered by any agent yet',
              ]
                .filter(Boolean)
                .join(' · ')
              return (
                <button
                  key={l.id}
                  type="button"
                  role="radio"
                  aria-checked={draft.phoneLineId === l.id}
                  className={s.row}
                  onClick={() => set({ phoneLineId: draft.phoneLineId === l.id ? '' : l.id })}
                >
                  <span className={cx(s.rad, draft.phoneLineId === l.id && s.radOn)} aria-hidden="true" />
                  <span className={s.rowMain}>
                    <span className={s.rowTitleLine}>
                      <span className={cx(s.rowTitle, s.mono)}>{l.number}</span>
                    </span>
                    <span className={s.tip}>{sub}</span>
                  </span>
                  <LineBadge status={l.status} />
                </button>
              )
            })}
          </RadioGroup>
          {takenFrom && <p className={s.tip}>{takenFrom} stops answering this number when this agent goes live.</p>}
        </>
      )}
    </section>
  )
}

function LineBadge({ status }: { status: string }) {
  const map: Record<string, [string, Tone]> = {
    ok: ['Active', 'ok'],
    warning: ['Check settings', 'warn'],
    error: ['Not working', 'fail'],
    unchecked: ['Not checked', 'off'],
  }
  const hit = map[status]
  return hit ? <Badge tone={hit[1]}>{hit[0]}</Badge> : null
}
