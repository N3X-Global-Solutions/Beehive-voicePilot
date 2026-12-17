import { useState } from 'react'
import type { Navigate } from '@/app/routes'
import { Modal } from '@/components/Modal'
import { IconChip, Spinner } from '@/components/ui'
import { api, type Campaign } from '@/lib/api'
import { CALLBACK_DEFAULTS } from '@/lib/whatsapp'
import { WhatsAppFollowUps } from './WhatsAppFollowUps'

/** Change a campaign's WhatsApp follow-ups and what tapping their buttons does. Applies from now on. */
export function CampaignWhatsAppModal({ campaign, navigate, onClose, onSaved }: { campaign: Campaign; navigate: Navigate; onClose: () => void; onSaved: () => void }) {
  const [value, setValue] = useState(campaign.whatsapp ?? {})
  const [callback, setCallback] = useState(campaign.callback ?? CALLBACK_DEFAULTS)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  const save = async () => {
    setSaving(true)
    setError('')
    try {
      await api.updateCampaignWhatsApp(campaign.id, value, callback)
      onSaved()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
      setSaving(false)
    }
  }

  return (
    <Modal
      size="md"
      title="WhatsApp follow-ups"
      subtitle={campaign.name}
      leading={<IconChip icon="chat" tone="green" />}
      onClose={onClose}
      footer={
        <>
          <span className="error-text">{error}</span>
          <span className="row" style={{ gap: 8, flexWrap: 'nowrap' }}>
            <button className="btn btn-ghost" onClick={onClose}>
              Cancel
            </button>
            <button className="btn btn-primary" onClick={() => void save()} disabled={saving}>
              {saving ? <Spinner /> : null} Save
            </button>
          </span>
        </>
      }
    >
      <div className="credit-form">
        <p className="muted small" style={{ margin: 0 }}>
          The template each lead gets on WhatsApp after its call, by how the call ended. Changes apply to calls that end and buttons tapped from now on; leads already messaged aren’t messaged again for the same outcome, and callbacks already waiting keep their hours and tries.
        </p>
        <WhatsAppFollowUps clientId={campaign.client_id} value={value} onChange={setValue} callback={callback} onCallbackChange={setCallback} navigate={navigate} />
      </div>
    </Modal>
  )
}
