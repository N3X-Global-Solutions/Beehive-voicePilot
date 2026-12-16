import { useState } from 'react'
import { Modal } from '@/components/Modal'
import { CopyField, Field, IconChip, Spinner, Toggle } from '@/components/ui'
import { api, type WhatsAppAccount, type WhatsAppOverview, type WhatsAppWebhook } from '@/lib/api'

const ID = /^\d{5,30}$/
const SECRET = /^\S{16,200}$/

/** Connect the client's WhatsApp Business number (Meta's WhatsApp Cloud API), or change the connection. */
export function ConnectModal({
  clientId,
  account,
  webhook,
  onClose,
  onSaved,
}: {
  clientId: string
  account: WhatsAppAccount | null
  webhook: WhatsAppWebhook
  onClose: () => void
  onSaved: (overview: WhatsAppOverview) => void
}) {
  const [waba, setWaba] = useState(account?.business_account_id ?? '')
  const [phoneId, setPhoneId] = useState(account?.phone_number_id ?? '')
  const [token, setToken] = useState('')
  const [appSecret, setAppSecret] = useState('')
  const [enabled, setEnabled] = useState(account?.enabled ?? true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  const valid =
    ID.test(waba.trim()) && ID.test(phoneId.trim()) && (token.trim().length >= 20 || (!!account?.token_set && !token.trim())) && (!appSecret.trim() || SECRET.test(appSecret.trim()))
  const webhookUrl = webhook.url || `${window.location.origin}${webhook.path}`

  const save = async () => {
    setSaving(true)
    setError('')
    try {
      onSaved(await api.saveWhatsApp(clientId, { business_account_id: waba.trim(), phone_number_id: phoneId.trim(), access_token: token.trim(), app_secret: appSecret.trim(), enabled }))
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
      setSaving(false)
    }
  }

  return (
    <Modal
      size="md"
      title={account ? 'WhatsApp connection' : 'Connect WhatsApp'}
      subtitle="Your own number on Meta's WhatsApp Cloud API"
      leading={<IconChip icon="chat" tone="green" />}
      onClose={onClose}
      footer={
        <>
          <span className="error-text">{error}</span>
          <span className="row" style={{ gap: 8, flexWrap: 'nowrap' }}>
            <button className="btn btn-ghost" onClick={onClose}>
              Cancel
            </button>
            <button className="btn btn-primary" onClick={() => void save()} disabled={saving || !valid}>
              {saving ? <Spinner /> : null} {saving ? 'Checking with Meta…' : account ? 'Save' : 'Connect'}
            </button>
          </span>
        </>
      }
    >
      <form
        className="credit-form"
        onSubmit={(e) => {
          e.preventDefault()
          if (!saving && valid) void save()
        }}
      >
        <ol className="int-steps">
          <li>
            In <b>Meta for Developers</b>, open your app → <b>WhatsApp → API Setup</b>. Copy the <b>Phone number ID</b> and the <b>WhatsApp Business Account ID</b> of the number to send from.
          </li>
          <li>
            For the token, use a <b>System User</b> in <b>Meta Business Suite → Settings → Users → System users</b>: give it your WhatsApp account and app, then <b>Generate new token</b> with{' '}
            <code className="var-chip">whatsapp_business_messaging</code> and <code className="var-chip">whatsapp_business_management</code>, set to never expire. (The temporary token on API Setup stops
            working after 24 hours.)
          </li>
        </ol>
        <Field label="WhatsApp Business Account ID">
          <input value={waba} onChange={(e) => setWaba(e.target.value)} placeholder="e.g. 102290129340398" inputMode="numeric" autoComplete="off" spellCheck={false} autoFocus={!account} />
        </Field>
        <Field label="Phone number ID" hint="Not the phone number itself: the id Meta shows next to it.">
          <input value={phoneId} onChange={(e) => setPhoneId(e.target.value)} placeholder="e.g. 106540352242922" inputMode="numeric" autoComplete="off" spellCheck={false} />
        </Field>
        <Field
          label="Access token"
          hint={account?.token_set ? `Saved (${account.token_hint || 'hidden'}). Leave empty to keep it, or paste a new one to replace it.` : 'Stored encrypted. It is only used to list your templates and send messages.'}
        >
          <input
            type="password"
            value={token}
            onChange={(e) => setToken(e.target.value)}
            placeholder={account?.token_set ? 'Keep the saved token' : 'EAAG…'}
            autoComplete="off"
            spellCheck={false}
          />
        </Field>
        <section className="wa-reports" aria-labelledby="wa-reports-title">
          <h4 className="wa-reports-title" id="wa-reports-title">
            Delivery reports <span className="muted small">(optional)</span>
          </h4>
          <p className="muted small">
            See which messages were delivered and read, and which ones WhatsApp held back (people who get too many marketing messages). Each Meta app has one webhook, so if another system
            already uses your app&apos;s webhook, create a second app for VoicePilot in the same business. It can use the same number.
          </p>
          <ol className="int-steps">
            <li>
              In that app, open <b>WhatsApp → Configuration → Webhook</b>, paste the two values below and click <b>Verify and save</b>. Then subscribe to the <code className="var-chip">messages</code> field.
            </li>
            <li>
              Paste the same app&apos;s <b>App secret</b> (<b>App settings → Basic</b>) here. The access token above must come from this app too. VoicePilot checks the secret and turns on the webhook for
              your WhatsApp account.
            </li>
            <li>
              Switch the app to <b>Live</b>. In Development mode, Meta sends only test events.
            </li>
          </ol>
          <div className="field">
            <span className="field-label">Callback URL</span>
            <CopyField value={webhookUrl} />
          </div>
          <div className="field">
            <span className="field-label">Verify token</span>
            <CopyField value={webhook.verify_token} />
          </div>
          <Field
            label="App secret"
            hint={
              account?.delivery_reports
                ? 'Saved: delivery reports are on. Leave empty to keep it, or paste a new one to replace it.'
                : "Stored encrypted. It is only used to check that delivery reports really come from Meta."
            }
          >
            <input
              type="password"
              value={appSecret}
              onChange={(e) => setAppSecret(e.target.value)}
              placeholder={account?.delivery_reports ? 'Keep the saved App secret' : 'e.g. 3f9c…'}
              autoComplete="off"
              spellCheck={false}
            />
          </Field>
        </section>
        {account && (
          <Toggle
            checked={enabled}
            onChange={setEnabled}
            label="Send WhatsApp messages"
            hint="Turn off to stop every campaign's WhatsApp follow-ups without changing them."
          />
        )}
      </form>
    </Modal>
  )
}
