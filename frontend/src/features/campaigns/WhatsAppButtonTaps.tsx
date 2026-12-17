import { Icon } from '@/components/Icon'
import { Field, Toggle } from '@/components/ui'
import type { CallbackAction, CallbackSettings, WhatsAppChoices, WhatsAppTemplate } from '@/lib/api'
import { CALLBACK_ACTION, quickReplies, withGuesses } from '@/lib/whatsapp'

const VALID_DAYS = [1, 2, 3, 7, 14, 30]
const GAPS = [
  { minutes: 5, label: '5 minutes' },
  { minutes: 10, label: '10 minutes' },
  { minutes: 15, label: '15 minutes' },
  { minutes: 30, label: '30 minutes' },
  { minutes: 60, label: '1 hour' },
  { minutes: 120, label: '2 hours' },
]

/**
 * What a tap on a quick-reply button of the campaign's WhatsApp messages does: call the lead back
 * (with a reply such as “Our team will call you shortly”), mark them not interested, or stop calling them.
 */
export function WhatsAppButtonTaps({
  templates,
  choices,
  value,
  onChange,
}: {
  templates: WhatsAppTemplate[]
  choices: WhatsAppChoices
  value: CallbackSettings
  onChange: (value: CallbackSettings) => void
}) {
  const buttons = quickReplies(templates, choices)
  const set = <K extends keyof CallbackSettings>(k: K, v: CallbackSettings[K]) => onChange({ ...value, [k]: v })
  const action = (b: string): CallbackAction => value.buttons[b] ?? 'none'
  const calls = buttons.some((b) => action(b) === 'call')

  if (buttons.length === 0) {
    return (
      <div className="wa-taps">
        {value.enabled && (
          <Toggle checked onChange={(v) => set('enabled', v)} label="Act on button taps" hint="None of the templates above has a quick-reply button any more: turn this off, or pick one that has." />
        )}
        <p className="muted small" style={{ margin: 0 }}>
          To call leads back from WhatsApp, pick a template above with a quick-reply button such as “Interested” (add one in WhatsApp Manager, then Refresh templates on the WhatsApp page).
        </p>
      </div>
    )
  }

  return (
    <div className="wa-taps">
      <Toggle
        checked={value.enabled}
        onChange={(v) => onChange(v ? withGuesses({ ...value, enabled: true }, buttons) : { ...value, enabled: false })}
        label="Act on button taps"
        hint="When a lead taps a button on one of these messages, such as “Interested”: reply on WhatsApp and call them back, even after the campaign has finished."
      />
      {value.enabled && (
        <>
          <div className="map-rows">
            {buttons.map((b) => (
              <div key={b} className="map-row">
                <span>“{b}”</span>
                <Icon name="arrowRight" size={14} />
                <select value={action(b)} onChange={(e) => set('buttons', { ...value.buttons, [b]: e.target.value as CallbackAction })} aria-label={`What tapping “${b}” does`}>
                  {(Object.keys(CALLBACK_ACTION) as CallbackAction[]).map((a) => (
                    <option key={a} value={a}>
                      {CALLBACK_ACTION[a]}
                    </option>
                  ))}
                </select>
              </div>
            ))}
          </div>

          {calls && (
            <div className="wa-taps-grid">
              <Field
                label="Tapped outside calling hours"
                wide
                hint={value.after_hours === 'wait' ? 'They’re called when your calling hours start, and the reply tells them when.' : 'They’re called within a minute, at any hour, even late at night.'}
              >
                <div className="segmented full">
                  <button type="button" className={value.after_hours === 'wait' ? 'active' : ''} onClick={() => set('after_hours', 'wait')}>
                    Wait for calling hours
                  </button>
                  <button type="button" className={value.after_hours === 'now' ? 'active' : ''} onClick={() => set('after_hours', 'now')}>
                    Call right away
                  </button>
                </div>
              </Field>
              <Field label="Call back if tapped within" hint="Of the message. Later taps aren’t called; Slack is told.">
                <select value={value.valid_days} onChange={(e) => set('valid_days', Number(e.target.value))}>
                  {VALID_DAYS.map((d) => (
                    <option key={d} value={d}>
                      {d} {d === 1 ? 'day' : 'days'}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Calls per tap" hint="If they don’t pick up, try again.">
                <select value={value.max_attempts} onChange={(e) => set('max_attempts', Number(e.target.value))}>
                  {[1, 2, 3].map((n) => (
                    <option key={n} value={n}>
                      {n === 1 ? '1 (no retries)' : n}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Wait between calls" wide>
                <select value={value.retry_gap_minutes} onChange={(e) => set('retry_gap_minutes', Number(e.target.value))} disabled={value.max_attempts === 1}>
                  {GAPS.map((g) => (
                    <option key={g.minutes} value={g.minutes}>
                      {g.label}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Reply when they tap" wide hint="Sent on WhatsApp right away. Lead details work, e.g. {{first_name|there}}. Empty: no reply.">
                <textarea rows={2} maxLength={1000} value={value.reply_now} onChange={(e) => set('reply_now', e.target.value)} />
              </Field>
              {value.after_hours === 'wait' && (
                <Field label="Reply outside calling hours" wide hint="{{call_time}} becomes when they’ll be called, e.g. “tomorrow at 9:00 AM”.">
                  <textarea rows={2} maxLength={1000} value={value.reply_later} onChange={(e) => set('reply_later', e.target.value)} />
                </Field>
              )}
              <Field label="Agent’s first words on the callback" wide hint="Optional. Empty: the agent’s usual greeting. Either way, the agent is told they asked for this call.">
                <input
                  maxLength={500}
                  value={value.greeting}
                  placeholder="Hi {{first_name|there}}, you asked us to call you back on WhatsApp. Is now a good time?"
                  onChange={(e) => set('greeting', e.target.value)}
                />
              </Field>
              <Field label="Reply to late taps" wide hint="Optional: sent instead of a call when they tap after the time above. Empty: no reply.">
                <textarea rows={2} maxLength={1000} value={value.reply_late} onChange={(e) => set('reply_late', e.target.value)} />
              </Field>
            </div>
          )}
          <p className="muted small" style={{ margin: 0 }}>
            Callbacks use this campaign’s agent and number and go before its other leads. While the campaign is paused they wait. Do-not-call leads are never called, and one tap gets one callback.
          </p>
        </>
      )}
    </div>
  )
}
