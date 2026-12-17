import { useEffect, useState } from 'react'
import type { Navigate } from '@/app/routes'
import { Icon } from '@/components/Icon'
import { Loading, Skeleton } from '@/components/Skeleton'
import { api, type CallbackSettings, type WhatsAppChoices, type WhatsAppOverview, type WhatsAppTrigger, type WhatsAppWhen } from '@/lib/api'
import { quickReplies, templateLabel, withGuesses } from '@/lib/whatsapp'
import { WhatsAppButtonTaps } from './WhatsAppButtonTaps'

/**
 * A campaign's WhatsApp follow-ups: which approved template a lead gets when its call ends a certain
 * way, and what tapping a quick-reply button on those messages does (call them back...).
 */
export function WhatsAppFollowUps({
  clientId,
  value,
  onChange,
  callback,
  onCallbackChange,
  navigate,
}: {
  clientId: string
  value: WhatsAppChoices
  onChange: (value: WhatsAppChoices) => void
  callback: CallbackSettings
  onCallbackChange: (value: CallbackSettings) => void
  navigate: Navigate
}) {
  const [data, setData] = useState<WhatsAppOverview | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let cancelled = false
    api
      .whatsapp(clientId)
      .then((d) => !cancelled && setData(d))
      .catch((e) => !cancelled && setError(e instanceof Error ? e.message : String(e)))
    return () => {
      cancelled = true
    }
  }, [clientId])

  if (error) return <p className="error-text small">{error}</p>
  if (!data) {
    return (
      <Loading label="Loading WhatsApp follow-ups" className="skel-stack" style={{ width: '100%', gap: 10 }}>
        <Skeleton w="45%" h={13} />
        <Skeleton h={36} r={8} />
        <Skeleton h={36} r={8} />
        <Skeleton w="70%" h={10} />
      </Loading>
    )
  }
  if (!data.account) {
    return (
      <div className="inline-alert">
        <Icon name="chat" />
        <span className="grow">Connect your WhatsApp Business number to message leads after their calls.</span>
        <button type="button" className="btn btn-secondary btn-sm" onClick={() => navigate({ page: 'whatsapp' })}>
          Set up WhatsApp
        </button>
      </div>
    )
  }

  const ready = data.templates.filter((t) => t.ready)
  const notReady = data.templates.length - ready.length
  const set = (trigger: WhatsAppTrigger, key: string) => {
    const next = { ...value }
    const t = data.templates.find((x) => x.key === key)
    if (t) next[trigger] = { name: t.name, language: t.language, ...(trigger === 'not_answered' ? { when: value.not_answered?.when ?? 'final' } : {}) }
    else delete next[trigger]
    onChange(next)
    // A newly picked template's buttons get a first guess, so what's shown is what's saved.
    if (callback.enabled) onCallbackChange(withGuesses(callback, quickReplies(data.templates, next)))
  }

  return (
    <div className="stack-sm">
      {!data.account.enabled && <p className="muted small">WhatsApp messages are turned off on the WhatsApp page: nothing is sent until you turn them on.</p>}
      <div className="map-rows">
        {data.triggers.map((tr) => {
          const choice = value[tr.id]
          const key = choice ? `${choice.name}:${choice.language}` : ''
          const missing = !!choice && !ready.some((t) => t.key === key)
          return (
            <div key={tr.id} className="map-row" title={tr.hint}>
              <span>{tr.label}</span>
              <Icon name="arrowRight" size={14} />
              <select value={key} onChange={(e) => set(tr.id, e.target.value)} aria-label={`WhatsApp template for ${tr.label}`}>
                <option value="">Don’t send</option>
                {missing && choice && <option value={key}>{templateLabel(choice.name, choice.language)} (not ready)</option>}
                {ready.map((t) => (
                  <option key={t.key} value={t.key}>
                    {templateLabel(t.name, t.language)}
                  </option>
                ))}
              </select>
            </div>
          )
        })}
        {value.not_answered && (
          <div className="map-row">
            <span className="muted">Send “Not answered”</span>
            <Icon name="clock" size={14} />
            <select
              value={value.not_answered.when ?? 'final'}
              onChange={(e) => onChange({ ...value, not_answered: { ...value.not_answered!, when: e.target.value as WhatsAppWhen } })}
              aria-label="When to send the not answered message"
            >
              <option value="final">Once every try is used</option>
              <option value="first">After the first missed call</option>
            </select>
          </div>
        )}
      </div>
      <p className="muted small" style={{ margin: 0 }}>
        One message per outcome per lead, never to do-not-call leads.{' '}
        {ready.length === 0
          ? 'None of your templates is ready yet: approve one in WhatsApp Manager, then fill in its variables on the WhatsApp page.'
          : notReady > 0
            ? `${notReady} more template${notReady === 1 ? '' : 's'} need setup on the WhatsApp page.`
            : ''}
      </p>
      <WhatsAppButtonTaps templates={data.templates} choices={value} value={callback} onChange={onCallbackChange} />
    </div>
  )
}
