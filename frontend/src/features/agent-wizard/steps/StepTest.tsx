/** Step 4 · Test & go live (VoicePilot 013 not tested, 024 tested, 025 makes calls). */
import { useRef, useState, type ReactNode } from 'react'
import { api, type CallRoute } from '@/lib/api'
import { Button, ErrorBlock, cx } from '@/vp/components'
import { BrowserTest, lastTestLine } from '../BrowserTest'
import { useWizard } from '../context'
import { STEPS, type StepNo } from '../model'
import { TabList } from '../RadioGroup'
import { Ico, Note } from '../ui'
import s from '../wizard.module.css'

export function StepTest() {
  const w = useWizard()
  const { draft, set } = w
  const outbound = draft.direction === 'outbound'
  const [tab, setTab] = useState<'browser' | 'phone'>('browser')
  const [busy, setBusy] = useState(false)
  const [goLiveError, setGoLiveError] = useState('')
  const testRef = useRef<HTMLElement>(null)

  const stepsMissing = ([1, 2, 3] as StepNo[]).filter((n) => w.issues[n].length > 0)
  const tested = draft.tests.count > 0
  const ready = stepsMissing.length === 0 && tested
  const line = w.lines.find((l) => l.id === draft.phoneLineId)
  const cap = Math.min(draft.maxCallSeconds, w.health?.max_call_seconds_cap ?? draft.maxCallSeconds)
  const voiceReady = !w.health || w.health.provider_key_set

  function onFinished(r: { seconds: number; lines: number }) {
    set({ tests: { count: draft.tests.count + 1, last_at: new Date().toISOString(), last_seconds: r.seconds, last_lines: r.lines } })
  }

  function focusTest() {
    testRef.current?.scrollIntoView({ block: 'start' })
    testRef.current?.querySelector<HTMLElement>('button')?.focus()
  }

  async function goLive() {
    if (!ready) return
    setBusy(true)
    setGoLiveError('')
    try {
      await w.goLive()
    } catch (e) {
      setGoLiveError(`Couldn’t go live. ${e instanceof Error ? e.message : 'Check your internet and try again.'}`)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <section className={s.card} id="test" ref={testRef} aria-labelledby="w4-test">
        <div className={s.cardHeadRow}>
          <div className={s.col} style={{ gap: 4 }}>
            <h2 className={s.h2} id="w4-test">
              {outbound ? 'Pretend to be a lead' : 'Test the agent'}
            </h2>
            {outbound && <p className={s.help}>The agent talks to you as if it had called you.</p>}
          </div>
          <TabList className={s.tabs} aria-label="How to test">
            <button type="button" role="tab" className={s.tab} aria-selected={tab === 'browser'} onClick={() => setTab('browser')}>
              In this browser
            </button>
            <button type="button" role="tab" className={s.tab} aria-selected={tab === 'phone'} onClick={() => setTab('phone')}>
              Call my phone
            </button>
          </TabList>
        </div>
        {!voiceReady && <Note tone="warn">The voice service isn’t set up on this server yet, so test calls can’t start.</Note>}
        {tab === 'browser' ? (
          <BrowserTest prepare={w.ensureSaved} last={tested ? draft.tests : null} onFinished={onFinished} startLabel={outbound ? 'Start in browser' : 'Start call'} capSeconds={cap} />
        ) : (
          <PhoneTest onPlaced={() => onFinished({ seconds: 0, lines: 0 })} />
        )}
        <p className={s.tip}>Test calls run on your real voice service. Nothing is added to Leads or sent to your apps.</p>
        <Note tone="info">
          <b>Listen for:</b> the right language, correct prices, it notes the caller’s details, it ends politely.
        </Note>
      </section>

      <section className={s.card} id="golive" aria-labelledby="w4-golive">
        <div className={s.cardHead}>
          <h2 className={s.h2} id="w4-golive">
            Before going live
          </h2>
          <p className={s.help}>Items marked ✕ must be done. Heads-ups don’t stop you going live.</p>
        </div>
        {goLiveError && <ErrorBlock variant="form" message={goLiveError} />}
        <div>
          <span className={s.cap}>Must be done</span>
          <CheckItem
            ok={stepsMissing.length === 0}
            title="All steps done"
            sub={stepsMissing.length === 0 ? 'What it does, About the business, Voice & calls' : `Still needed: ${stepsMissing.map((n) => STEPS[n - 1].title).join(', ')}`}
            action={
              stepsMissing.length > 0 ? (
                <button type="button" className={s.lnk} onClick={() => w.goStep(stepsMissing[0])}>
                  Open {STEPS[stepsMissing[0] - 1].title}
                </button>
              ) : null
            }
          />
          <CheckItem
            ok={tested}
            title="Tested at least once"
            sub={tested ? lastTestLine(draft.tests) : 'Needed before the first go-live.'}
            action={
              !tested ? (
                <button type="button" className={s.lnk} onClick={focusTest}>
                  Start a test
                </button>
              ) : null
            }
          />
        </div>
        <div>
          <span className={s.cap}>Heads-ups</span>
          {line ? (
            <CheckItem
              ok={line.status === 'ok'}
              warn={line.status !== 'ok'}
              title="Phone number"
              sub={
                outbound
                  ? `Calls show ${line.number} · needed only when you launch a campaign.`
                  : line.status === 'ok'
                    ? `${line.number} is ready. Callers reach the agent on it once it goes live.`
                    : `${line.number} hasn’t passed its check yet. ${line.status_detail || 'Check it on Phone line.'}`
              }
            />
          ) : (
            <CheckItem
              warn
              title="Phone number"
              sub={outbound ? 'No number picked. You need one before you launch a campaign.' : 'No number picked. Callers can’t reach the agent until it has one.'}
              action={
                w.lines.length > 0 ? (
                  <button type="button" className={s.lnk} onClick={() => w.goStep(1)}>
                    Pick a number
                  </button>
                ) : null
              }
            />
          )}
          {outbound && <CheckItem ok title="Campaigns" sub="It only calls people through campaigns you start." />}
        </div>
        <div className={s.goLiveRow}>
          <Button
            variant="primary"
            className={cx(!ready && s.goLiveBlocked)}
            aria-disabled={!ready || undefined}
            aria-describedby="w4-gl-tip"
            busy={busy}
            busyLabel="Going live…"
            onClick={() => void goLive()}
          >
            Go live
          </Button>
          <span id="w4-gl-tip" className={s.tip}>
            {ready ? 'You can change it any time from Agents.' : 'Fix the items marked ✕ first.'}
          </span>
        </div>
      </section>

      <div className={s.navRow}>
        <Button variant="ghost" onClick={() => w.goStep(3)}>
          <Ico name="arrowLeft" size={16} /> Back
        </Button>
      </div>
    </>
  )
}

type From = { key: string; label: string; route: CallRoute; ready: boolean }

/** "Call my phone": a real call from one of the business's lines (or, for the administrator, the workspace number). */
function PhoneTest({ onPlaced }: { onPlaced: () => void }) {
  const w = useWizard()
  const options: From[] = [
    ...w.lines.map((l) => ({
      key: `line:${l.id}`,
      label: `${l.number} · ${l.provider === 'plivo' ? 'Plivo' : 'Exotel'}${l.label ? ` · ${l.label}` : ''}`,
      route: { line_id: l.id } as CallRoute,
      ready: l.status === 'ok' || l.status === 'warning',
    })),
    ...(w.isAdmin
      ? [
          { key: 'twilio', label: 'Workspace number · Twilio', route: { provider: 'twilio' } as CallRoute, ready: !!w.health?.twilio_configured },
          { key: 'exotel', label: 'Workspace number · Exotel', route: { provider: 'exotel' } as CallRoute, ready: !!w.health?.exotel_configured },
        ]
      : []),
  ]
  const [fromKey, setFromKey] = useState(() => (options.find((o) => o.ready) ?? options[0])?.key ?? '')
  const from = options.find((o) => o.key === fromKey)
  const [to, setTo] = useState('+91')
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const publicUrl = !!w.health?.public_base_url?.startsWith('https://')

  async function call() {
    if (!from) return
    setBusy(true)
    setError('')
    setStatus('')
    try {
      const agent = await w.ensureSaved()
      await api.phoneCall(agent.id, to.replace(/\s/g, ''), from.route)
      setStatus('Calling you now. Your phone should ring in a few seconds.')
      onPlaced()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  if (options.length === 0)
    return <p className={s.help}>No phone line yet. {w.isAdmin ? 'Add one to this business on Clients' : 'Add one on Phone line'} to test by phone, or test in this browser.</p>

  return (
    <div className={s.col12}>
      <div className={s.twoCol}>
        <div className={s.col}>
          <label className={s.lbl} htmlFor="w4-phone">
            Call this number
          </label>
          <input id="w4-phone" className={cx(s.in, s.mono)} inputMode="tel" value={to} onChange={(e) => setTo(e.target.value)} />
        </div>
        <div className={s.col}>
          <label className={s.lbl} htmlFor="w4-from">
            Call from
          </label>
          <select id="w4-from" className={s.in} value={fromKey} onChange={(e) => setFromKey(e.target.value)}>
            {options.map((o) => (
              <option key={o.key} value={o.key}>
                {o.label}
                {o.ready ? '' : ' (not set up)'}
              </option>
            ))}
          </select>
        </div>
      </div>
      {!publicUrl && <Note tone="warn">Phone calls need this server’s public https address. Test in the browser instead.</Note>}
      {error && <ErrorBlock variant="form" message={error} />}
      {status && (
        <Note tone="ok" role="status">
          {status}
        </Note>
      )}
      <Button variant="primary" busy={busy} busyLabel="Calling…" disabled={!from?.ready || !publicUrl || to.replace(/\D/g, '').length < 10} onClick={() => void call()} style={{ alignSelf: 'flex-start' }}>
        <Ico name="phone" size={16} /> Call me now
      </Button>
    </div>
  )
}

function CheckItem({ ok, warn, title, sub, action }: { ok?: boolean; warn?: boolean; title: string; sub: string; action?: ReactNode }) {
  const kind = warn ? 'warn' : ok ? 'ok' : 'no'
  return (
    <div className={s.cl}>
      <span className={kind === 'ok' ? s.clOk : kind === 'warn' ? s.clWarn : s.clNo} aria-hidden="true">
        {kind === 'ok' ? '✓' : kind === 'warn' ? '!' : '✕'}
      </span>
      <span className={s.srOnly}>{kind === 'ok' ? 'Done:' : kind === 'warn' ? 'Heads-up:' : 'Not done:'}</span>
      <span className={s.clText}>
        <span className={s.clTitle}>{title}</span>
        <span className={s.helpSm}>{sub}</span>
      </span>
      {action}
    </div>
  )
}
