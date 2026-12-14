/** Step 3 · Voice & calls (VoicePilot 012, 022 more call settings). */
import { useMemo, useState } from 'react'
import { api } from '@/lib/api'
import { defaultVoice, voicesFor } from '@/lib/providers'
import { Button, cx } from '@/vp/components'
import { useWizard } from '../context'
import {
  MAX_OTHER_LANGUAGES,
  NATIVE,
  defaultGreeting,
  isDefaultGreeting,
  languageLabel,
  languageName,
  looksEnglish,
  speedLabel,
  voiceStyle,
  type Draft,
} from '../model'
import { RadioGroup } from '../RadioGroup'
import { Counter, FieldError, Ico, Note, Switch } from '../ui'
import s from '../wizard.module.css'

const SHORT_LIST = 4
const MAX_CALL_MIN = [1, 2, 3, 5, 10]
const NUDGE_WAIT = [6, 8, 10, 12, 15, 20, 30]

export function StepVoice() {
  const w = useWizard()
  const { draft, set, catalog, businessName } = w
  const e = draft.visitedSteps.includes(3) ? w.errors : {}
  const [moreOpen, setMoreOpen] = useState(false)
  const [translating, setTranslating] = useState<{ busy: boolean; ok?: boolean; text: string } | null>(null)
  const ttsFor = (lang: string) => voicesFor(catalog, w.tts, lang)
  const voices = w.voices
  const shortList = useMemo(() => {
    const sel = voices.find((v) => v.id === draft.voice)
    const rest = voices.filter((v) => v.id !== draft.voice)
    return (sel ? [sel, ...rest] : rest).slice(0, SHORT_LIST).sort((a, b) => voices.indexOf(a) - voices.indexOf(b))
  }, [voices, draft.voice])
  const primaryName = languageName(catalog, draft.language)

  async function translateMessages(code: string, d: Draft) {
    const texts = { greeting: d.greeting, goodbye: d.goodbye, nudge: d.nudge, repeat: d.repeat }
    if (code === 'en-IN' || !Object.values(texts).some(looksEnglish)) return
    const name = languageName(catalog, code)
    setTranslating({ busy: true, text: `Translating the greeting and call messages to ${name}…` })
    try {
      const res = await api.translate(code, texts)
      set({ greeting: res.texts.greeting ?? d.greeting, goodbye: res.texts.goodbye ?? d.goodbye, nudge: res.texts.nudge ?? d.nudge, repeat: res.texts.repeat ?? d.repeat })
      setTranslating({ busy: false, ok: true, text: `Translated to ${name}. Check the first thing it says below.` })
    } catch {
      setTranslating({ busy: false, text: `Couldn’t translate to ${name}. The agent will say these messages as written.` })
    }
  }

  function setPrimary(code: string) {
    if (code === draft.language) return
    const fits = ttsFor(code)
    const voice = fits.some((v) => v.id === draft.voice) ? draft.voice : (defaultVoice(catalog, w.tts, code) ?? draft.voice)
    const greeting = isDefaultGreeting(draft.greeting, businessName) ? (defaultGreeting(code, businessName, draft.direction) ?? defaultGreeting('en-IN', businessName, draft.direction)!) : draft.greeting
    const next: Partial<Draft> = { language: code, otherLanguages: draft.otherLanguages.filter((o) => o !== code), voice, greeting }
    set(next)
    setTranslating(null)
    void translateMessages(code, { ...draft, ...next })
  }

  function toggleOther(code: string) {
    const on = draft.otherLanguages.includes(code)
    if (!on && draft.otherLanguages.length >= MAX_OTHER_LANGUAGES) return
    const others = on ? draft.otherLanguages.filter((o) => o !== code) : [...draft.otherLanguages, code]
    set({ otherLanguages: others, switchToCaller: others.length > 0 ? draft.switchToCaller || !on : draft.switchToCaller })
  }

  const maxMin = Math.round(draft.maxCallSeconds / 60)
  const capMin = w.health?.max_call_seconds_cap && !w.isAdmin ? Math.max(1, Math.floor(w.health.max_call_seconds_cap / 60)) : 30

  return (
    <>
      <section className={s.card} aria-labelledby="w3-lang">
        <div className={s.cardHead}>
          <h2 className={s.h2} id="w3-lang">
            Which language should it start in?
          </h2>
          <p className={s.help}>Most of your callers speak it. The greeting is in this language.</p>
        </div>
        <RadioGroup aria-label="Starting language" className={s.lgrid}>
          {w.languages.map((code) => (
            <button key={code} type="button" className={s.ltile} role="radio" aria-checked={draft.language === code} onClick={() => setPrimary(code)}>
              <b lang={NATIVE[code]?.lang}>{NATIVE[code]?.native ?? languageName(catalog, code)}</b>
              <span>{languageName(catalog, code)}</span>
            </button>
          ))}
        </RadioGroup>
        {translating && (
          <Note tone={translating.busy ? 'info' : translating.ok ? 'ok' : 'warn'} role="status">
            {translating.text}
          </Note>
        )}
        <div className={s.sub}>
          <div className={s.srowFirst}>
            <div className={s.srowText}>
              <span className={s.srowTitle}>Switch to the caller’s language</span>
              <span className={s.helpSm}>If a caller speaks one of these, the agent replies in it for the rest of the call.</span>
            </div>
            <Switch checked={draft.switchToCaller} label="Switch to the caller’s language" onChange={(v) => set({ switchToCaller: v })} />
          </div>
          <div className={s.col}>
            <div className={s.cardHeadRow}>
              <span className={s.lbl}>It can also speak (up to {MAX_OTHER_LANGUAGES})</span>
              <span className={s.tip}>
                {draft.otherLanguages.length} of {MAX_OTHER_LANGUAGES} picked
              </span>
            </div>
            <div className={s.chips} role="group" aria-label={`It can also speak, up to ${MAX_OTHER_LANGUAGES}`}>
              {w.languages
                .filter((c) => c !== draft.language)
                .map((code) => {
                  const on = draft.otherLanguages.includes(code)
                  const blocked = !on && draft.otherLanguages.length >= MAX_OTHER_LANGUAGES
                  const native = NATIVE[code]?.native
                  const name = languageName(catalog, code)
                  return (
                    <button key={code} type="button" className={s.chip} aria-pressed={on} aria-disabled={blocked} onClick={() => toggleOther(code)}>
                      <span className={s.nat} lang={NATIVE[code]?.lang}>
                        {native ?? name}
                      </span>
                      {native && native !== name && <span>{name}</span>}
                    </button>
                  )
                })}
            </div>
          </div>
        </div>
        <p className={s.tip}>
          Shows as: <b>{languageLabel(catalog, draft)}</b>
        </p>
      </section>

      <section className={s.card} aria-labelledby="w3-voice">
        <div className={s.cardHead}>
          <h2 className={s.h2} id="w3-voice">
            Choose a voice
          </h2>
          <p className={s.help}>These voices all speak {primaryName}. You hear the one you pick in the test call in step 4.</p>
        </div>
        <FieldError id="w3-voice-err" message={e.voice} />
        {voices.length === 0 ? (
          <Note tone="warn">No voice speaks {primaryName} yet. Pick another starting language.</Note>
        ) : (
          <RadioGroup aria-label="Voice" className={s.list}>
            {shortList.map((v) => (
              <div key={v.id} className={cx(s.row, draft.voice === v.id && s.rowOn)}>
                <button type="button" role="radio" aria-checked={draft.voice === v.id} className={s.rowPick} onClick={() => set({ voice: v.id })}>
                  <span className={cx(s.rad, draft.voice === v.id && s.radOn)} aria-hidden="true" />
                  <span className={s.rowMain}>
                    <span className={s.rowTitle}>{v.name}</span>
                    <span className={s.optDesc}>{voiceStyle(v)}</span>
                    <span className={s.tip}>{v.language === '*' ? 'Speaks every language' : v.group || languageName(catalog, v.language)}</span>
                  </span>
                </button>
              </div>
            ))}
          </RadioGroup>
        )}
        {voices.length > SHORT_LIST && (
          <button type="button" className={s.lnk} onClick={() => w.open('allVoices')}>
            See all voices ({voices.length})
          </button>
        )}
        <div className={s.col}>
          <div className={s.cardHeadRow}>
            <label className={s.lbl} htmlFor="w3-speed">
              Speaking speed
            </label>
            <span className={s.pill}>{speedLabel(draft.pace)}</span>
          </div>
          <input
            id="w3-speed"
            className={s.range}
            type="range"
            min={0.75}
            max={1.25}
            step={0.05}
            aria-valuetext={speedLabel(draft.pace)}
            value={draft.pace}
            onChange={(ev) => set({ pace: Number(ev.target.value) })}
          />
          <div className={s.rangeScale}>
            <span>0.75× Much slower</span>
            <span>1.00× Normal</span>
            <span>1.25× Much faster</span>
          </div>
        </div>
      </section>

      <section className={s.card} aria-labelledby="w3-first">
        <div className={s.cardHead}>
          <h2 className={s.h2} id="w3-first">
            First thing the agent says
          </h2>
          <p className={s.help}>Spoken exactly as written, before the caller says anything.</p>
        </div>
        <div className={s.col}>
          <label className={s.lbl} htmlFor="w3-greet">
            First thing the agent says (in {primaryName})
          </label>
          <textarea
            id="w3-greet"
            className={cx(s.ta, s.taSm)}
            rows={2}
            maxLength={300}
            lang={NATIVE[draft.language]?.lang}
            value={draft.greeting}
            aria-invalid={e.greeting ? true : undefined}
            aria-describedby={e.greeting ? 'w3-greet-err' : undefined}
            onChange={(ev) => set({ greeting: ev.target.value })}
          />
          <FieldError id="w3-greet-err" message={e.greeting} />
          <Counter value={draft.greeting.length} max={300} />
        </div>
        {draft.language !== 'en-IN' && looksEnglish(draft.greeting) && !translating?.busy && (
          <button type="button" className={s.lnk} onClick={() => void translateMessages(draft.language, draft)}>
            <Ico name="globe" size={16} /> Translate to {primaryName}
          </button>
        )}
      </section>

      <section className={s.card}>
        <button type="button" className={s.collapseBtn} aria-expanded={moreOpen} onClick={() => setMoreOpen(!moreOpen)}>
          <span className={s.col} style={{ gap: 4 }}>
            <span className={s.h2}>More call settings</span>
            <span className={s.help}>Most businesses never change these.</span>
            <span className={s.tip}>
              Max {maxMin} min · nudges after {Math.round(draft.idleTimeoutSecs)} s · {draft.endCallEnabled ? 'ends the call politely' : 'caller ends the call'}
            </span>
          </span>
          <span className={s.pill} aria-hidden="true">
            {moreOpen ? 'Hide' : 'Show'}
          </span>
        </button>
        {moreOpen && (
          <div>
            <div className={s.srowBlock}>
              <div className={s.cardHeadRow}>
                <div className={s.srowText}>
                  <span className={s.srowTitle}>Nudge quiet callers</span>
                  <span className={s.helpSm}>If the caller goes quiet, the agent checks they’re still there.</span>
                </div>
              </div>
              <div className={s.sub}>
                <div className={s.twoCol}>
                  <div className={s.col}>
                    <label className={s.lbl} htmlFor="w3-nw">
                      Wait before nudging
                    </label>
                    <select id="w3-nw" className={s.in} value={Math.round(draft.idleTimeoutSecs)} onChange={(ev) => set({ idleTimeoutSecs: Number(ev.target.value) })}>
                      {[...new Set([...NUDGE_WAIT, Math.round(draft.idleTimeoutSecs)])]
                        .sort((a, b) => a - b)
                        .map((n) => (
                          <option key={n} value={n}>
                            {n} s
                          </option>
                        ))}
                    </select>
                    <p className={s.helpSm}>Counted from when the agent stops talking.</p>
                  </div>
                  <div className={s.col}>
                    <label className={s.lbl} htmlFor="w3-nm">
                      Nudge message
                    </label>
                    <input id="w3-nm" className={s.in} value={draft.nudge} onChange={(ev) => set({ nudge: ev.target.value })} />
                  </div>
                </div>
              </div>
            </div>
            <div className={s.srow}>
              <div className={s.srowText}>
                <span className={s.srowTitle}>Let the agent end the call</span>
                <span className={s.helpSm}>When the conversation is done, it says goodbye and hangs up.</span>
              </div>
              <Switch checked={draft.endCallEnabled} label="Let the agent end the call" onChange={(v) => set({ endCallEnabled: v })} />
            </div>
            {draft.endCallEnabled && (
              <div className={s.col} style={{ paddingBottom: 12 }}>
                <label className={s.lbl} htmlFor="w3-gb">
                  Goodbye message
                </label>
                <input id="w3-gb" className={s.in} value={draft.goodbye} onChange={(ev) => set({ goodbye: ev.target.value })} />
              </div>
            )}
            <div className={s.srow}>
              <div className={s.srowText}>
                <span className={s.srowTitle}>Max call length</span>
                <span className={s.helpSm}>The agent wraps up politely and ends the call at this length.</span>
              </div>
              <label className={s.srOnly} htmlFor="w3-mx">
                Max call length
              </label>
              <select id="w3-mx" className={s.in} style={{ width: 120 }} value={maxMin} onChange={(ev) => set({ maxCallSeconds: Number(ev.target.value) * 60 })}>
                {[...new Set([...MAX_CALL_MIN.filter((m) => m <= capMin), maxMin])]
                  .sort((a, b) => a - b)
                  .map((n) => (
                    <option key={n} value={n}>
                      {n} min
                    </option>
                  ))}
              </select>
            </div>
          </div>
        )}
      </section>

      <div className={s.navRow}>
        <Button variant="ghost" onClick={() => w.goStep(2)}>
          <Ico name="arrowLeft" size={16} /> Back
        </Button>
        <Button variant="primary" arrow onClick={() => w.goStep(4)}>
          Next: Test &amp; go live
        </Button>
      </div>
    </>
  )
}
