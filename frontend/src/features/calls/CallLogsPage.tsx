import { useEffect, useMemo, useState } from 'react'
import { useSession } from '@/app/session'
import { Icon } from '@/components/Icon'
import { Skeleton } from '@/components/Skeleton'
import { EmptyState, PageHead } from '@/components/ui'
import { api, type CallSession, type Client } from '@/lib/api'
import { CallDetailsModal } from './CallDetailsModal'
import { CallTable } from './CallTable'
import { CHANNEL_LABEL, agentIndex, statusLabel, useCalls, type AgentRef } from './useCalls'

/** Workspace-wide call logs with search and filters. callId: a call to open straight away (a link from Slack). */
export function CallLogsPage({
  clients,
  callId,
  onCloseCall,
  onOpenAgent,
}: {
  clients: Client[]
  callId?: string
  onCloseCall?: () => void
  onOpenAgent: (ref: AgentRef) => void
}) {
  const { isAdmin } = useSession()
  const calls = useCalls(undefined, 0, 200, 10000)
  const agents = useMemo(() => agentIndex(clients), [clients])
  const [linked, setLinked] = useState<CallSession | null>(null)
  const [linkError, setLinkError] = useState('')

  useEffect(() => {
    if (!callId) return
    let cancelled = false
    api
      .call(callId)
      .then((c) => {
        if (cancelled) return
        setLinked(c)
        setLinkError('')
      })
      .catch(() => !cancelled && setLinkError('That call wasn’t found. It may belong to another account.'))
    return () => {
      cancelled = true
    }
  }, [callId])
  const [query, setQuery] = useState('')
  const [channel, setChannel] = useState('')
  const [status, setStatus] = useState('')

  const q = query.trim().toLowerCase()
  const shown = (calls ?? []).filter((c) => {
    if (channel && c.channel !== channel) return false
    if (status && c.status !== status) return false
    if (!q) return true
    const ref = agents.get(c.agent_id)
    return [ref?.agentName, ref?.clientName, c.phone_number, c.id].some((v) => v?.toLowerCase().includes(q))
  })
  const channels = [...new Set((calls ?? []).map((c) => c.channel))]
  const statuses = [...new Set((calls ?? []).map((c) => c.status))]

  return (
    <>
      <PageHead
        eyebrow="Monitoring"
        title="Call logs"
        description={isAdmin ? 'Every call across all agents, newest first (last 200), with transcripts, latency and cost.' : 'Every call with your agents, newest first, with transcripts and a summary of each conversation.'}
      />
      {linkError && callId && (
        <div className="banner tone-red">
          <Icon name="alert" /> <span className="grow">{linkError}</span>
        </div>
      )}
      {linked && linked.id === callId && (
        <CallDetailsModal
          call={linked}
          agent={agents.get(linked.agent_id)}
          onOpenAgent={onOpenAgent}
          onClose={() => {
            setLinked(null)
            onCloseCall?.()
          }}
        />
      )}
      <div className="card">
        <div className="table-toolbar">
          <div className="input-icon">
            <Icon name="search" size={15} />
            <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search agent, client or number" />
          </div>
          <select value={channel} onChange={(e) => setChannel(e.target.value)} aria-label="Channel">
            <option value="">All channels</option>
            {channels.map((c) => (
              <option key={c} value={c}>
                {CHANNEL_LABEL[c] ?? c}
              </option>
            ))}
          </select>
          <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">
            <option value="">All statuses</option>
            {statuses.map((s) => (
              <option key={s} value={s}>
                {statusLabel(s)}
              </option>
            ))}
          </select>
          <span className="muted small" style={{ marginLeft: 'auto' }}>
            {calls ? `${shown.length} of ${calls.length}` : <Skeleton w={56} h={10} />}
          </span>
        </div>
        {calls && calls.length === 0 ? (
          <EmptyState icon="headphones" title="No calls yet">
            Open an agent and start a test call. Every call is logged here with its transcript, latency and cost.
          </EmptyState>
        ) : calls && shown.length === 0 ? (
          <EmptyState icon="search" tone="gray" title="No matching calls">
            Try a different search or filter.
          </EmptyState>
        ) : (
          <CallTable calls={calls ? shown : null} agents={agents} onOpenAgent={onOpenAgent} loadingRows={10} />
        )}
      </div>
    </>
  )
}
