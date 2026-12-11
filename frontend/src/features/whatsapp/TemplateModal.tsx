import { Fragment, useState } from 'react'
import { Icon } from '@/components/Icon'
import { Modal } from '@/components/Modal'
import { Badge, Field, IconChip, Section, Spinner } from '@/components/ui'
import { api, type WhatsAppMessage, type WhatsAppOverview, type WhatsAppTemplate } from '@/lib/api'
import { MESSAGE_STATUS, TEMPLATE_STATUS_TONE } from '@/lib/whatsapp'

const PART_HINT: Record<string, string> = {
  media: 'A public https link to the file. Meta downloads it for each message.',
  url: 'Added to the end of the button’s link, e.g. a booking id or {{phone}}.',
  coupon: 'Up to 15 characters.',
}

/** One template: how it looks, what fills its variables, and a test send. */
export function TemplateModal({
  clientId,
  template,
  variables,
  onClose,
  onSaved,
  onSent,
}: {
  clientId: string
  template: WhatsAppTemplate
  variables: string[]
  onClose: () => void
  onSaved: (overview: WhatsAppOverview) => void
  onSent: () => void
}) {
  const t = template
  const [params, setParams] = useState<Record<string, string>>(() => Object.fromEntries(t.slots.map((s) => [s.id, s.value])))
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [phone, setPhone] = useState('')
  const [sending, setSending] = useState(false)
  const [sent, setSent] = useState<WhatsAppMessage | null>(null)
  const dirty = t.slots.some((s) => (params[s.id] ?? '') !== s.value)
  const sendable = !t.problem && t.status === 'APPROVED'

  const save = async () => {
    const overview = await api.saveWhatsAppTemplateParams(clientId, t.name, t.language, params)
    onSaved(overview)
    return overview
  }

  const onSave = async () => {
    setSaving(true)
    setError('')
    try {
      await save()
      onClose()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
      setSaving(false)
    }
  }

  const test = async () => {
    setSending(true)
    setError('')
    setSent(null)
    try {
      if (dirty) await save() // the test uses the saved variables
      setSent(await api.testWhatsApp(clientId, t.name, t.language, phone))
      onSent()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setSending(false)
    }
  }

  // The body with the current mapping shown in place of each variable.
  const shown = t.body.split(/(\{\{\s*[A-Za-z0-9_]+\s*\}\})/g).map((part, i) => {
    const m = /^\{\{\s*([A-Za-z0-9_]+)\s*\}\}$/.exec(part)
    if (!m) return <Fragment key={i}>{part}</Fragment>
    const v = params[`body:${m[1]}`]
    return (
      <mark key={i} className={`wa-var${v ? '' : ' empty'}`} title={`{{${m[1]}}}`}>
        {v || `{{${m[1]}}}`}
      </mark>
    )
  })

  return (
    <Modal
      size="md"
      title={t.name}
      subtitle={`${t.language} · ${t.category.toLowerCase()}`}
      leading={<IconChip icon="chat" tone="green" />}
      onClose={onClose}
      actions={<Badge tone={TEMPLATE_STATUS_TONE[t.status] ?? 'gray'}>{t.status.toLowerCase().replace('_', ' ')}</Badge>}
      footer={
        <>
          <span className="error-text">{error}</span>
          <span className="row" style={{ gap: 8, flexWrap: 'nowrap' }}>
            <button className="btn btn-ghost" onClick={onClose}>
              {t.slots.length ? 'Cancel' : 'Close'}
            </button>
            {t.slots.length > 0 && (
              <button className="btn btn-primary" onClick={() => void onSave()} disabled={saving || !dirty}>
                {saving ? <Spinner /> : null} Save
              </button>
            )}
          </span>
        </>
      }
    >
      {t.problem && (
        <div className="banner tone-amber" style={{ margin: '16px 24px 0' }}>
          <Icon name="alert" /> <span className="grow">{t.problem}</span>
        </div>
      )}
      {!t.problem && t.status !== 'APPROVED' && (
        <div className="banner tone-amber" style={{ margin: '16px 24px 0' }}>
          <Icon name="clock" /> <span className="grow">Meta hasn’t approved this template yet ({t.status.toLowerCase()}). Refresh templates once it has.</span>
        </div>
      )}

      <Section icon="eye" title="Preview" single>
        <div className="wa-bubble">
          {t.header.format && t.header.format !== 'TEXT' && (
            <div className="wa-media">
              <Icon name="fileText" size={15} /> {t.header.format.toLowerCase()}
            </div>
          )}
          {t.header.text && <strong className="wa-head">{t.header.text}</strong>}
          <p>{shown}</p>
          {t.footer && <small className="muted">{t.footer}</small>}
          {t.buttons.length > 0 && (
            <div className="wa-buttons">
              {t.buttons.map((b, i) => (
                <span key={i}>{b.text}</span>
              ))}
            </div>
          )}
        </div>
      </Section>

      {t.slots.length > 0 && (
        <Section
          icon="sliders"
          title="Fill in from the lead"
          description={
            <>
              Text with variables: {variables.map((v) => `{{${v}}}`).join(' ')} or any column you imported. Add a fallback for leads without one, e.g. {'{{first_name|there}}'}.
            </>
          }
        >
          {t.slots.map((s) => (
            <Field
              key={s.id}
              label={s.label}
              wide={s.part === 'media'}
              hint={[PART_HINT[s.part], s.example ? `Meta's example: ${s.example}` : ''].filter(Boolean).join(' ') || undefined}
            >
              <input
                value={params[s.id] ?? ''}
                onChange={(e) => setParams((p) => ({ ...p, [s.id]: e.target.value }))}
                placeholder={s.part === 'media' ? 'https://…' : 'Fixed text, or a {{variable}}'}
                spellCheck={false}
              />
            </Field>
          ))}
        </Section>
      )}

      {sendable && (
        <Section icon="send" title="Send a test" description="To any WhatsApp number. Variables come from the lead with that number, if there is one." single>
          <div className="wa-test">
            <input value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="+91 98765 43210" inputMode="tel" autoComplete="off" />
            <button className="btn btn-secondary" onClick={() => void test()} disabled={sending || phone.replace(/\D/g, '').length < 10}>
              {sending ? <Spinner /> : <Icon name="send" size={14} />} {dirty ? 'Save and send' : 'Send test'}
            </button>
          </div>
          {sent && (
            <div className={`inline-alert${sent.status === 'sent' ? ' ok' : ''}`}>
              <Icon name={sent.status === 'sent' ? 'check' : 'alert'} />
              <span className="grow">
                <Badge tone={MESSAGE_STATUS[sent.status].tone}>{MESSAGE_STATUS[sent.status].label}</Badge>{' '}
                {sent.status === 'sent' ? `Meta accepted it for ${sent.to_phone}. It should arrive in a few seconds.` : sent.error}
              </span>
            </div>
          )}
        </Section>
      )}
    </Modal>
  )
}
