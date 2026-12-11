import { useState } from 'react'
import type { Navigate } from '@/app/routes'
import { Modal } from '@/components/Modal'
import { IconChip, Spinner } from '@/components/ui'
import { api, type Campaign } from '@/lib/api'
import { WhatsAppFollowUps } from './WhatsAppFollowUps'

/** Change a campaign's WhatsApp follow-ups. Applies to calls that end from now on. */
export function CampaignWhatsAppModal({ campaign, navigate, onClose, onSaved }: { campaign: Campaign; navigate: Navigate; onClose: () => void; onSaved: () => void }) {
  const [value, setValue] = useState(campaign.whatsapp ?? {})
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  const save = async () => {
    setSaving(true)
    setError('')
    try {
      await api.updateCampaignWhatsApp(campaign.id, value)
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
          The template each lead gets on WhatsApp after its call, by how the call ended. Changes apply to calls that end from now on; leads already messaged aren’t messaged again for the same outcome.
        </p>
        <WhatsAppFollowUps clientId={campaign.client_id} value={value} onChange={setValue} navigate={navigate} />
      </div>
    </Modal>
  )
}
