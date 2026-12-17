import { useEffect, useMemo, useRef, useState } from 'react'
import { useSession } from '@/app/session'
import { Icon } from '@/components/Icon'
import { ListEnd } from '@/components/ListEnd'
import { NewRowsButton } from '@/components/NewRowsButton'
import { Skeleton } from '@/components/Skeleton'
import { EmptyState, PageHead } from '@/components/ui'
import { api, type CallSession, type Client } from '@/lib/api'
import { topInView, useDebounced } from '@/lib/hooks'
import { CallDetailsModal } from './CallDetailsModal'
import { CallTable } from './CallTable'
import { CALL_STATUSES, CHANNEL_LABEL, agentIndex, statusLabel, useCallList, type AgentRef } from './useCalls'

/** Workspace-wide call logs: newest first, 50 at a time as the reader scrolls, kept live.
 *  Search and filters run on the server. callId: a call to open straight away (a link from Slack). */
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
  const q = useDebounced(query.trim(), 300)
  const filtered = Boolean(q || channel || status)
  const top = useRef<HTMLDivElement>(null)
  const list = useCallList({ q, channel, status }, () => topInView(top.current))
  const calls = list.items

  const clearFilters = () => {
    setQuery('')
    setChannel('')
    setStatus('')
  }

  return (
    <>
      <PageHead
        eyebrow="Monitoring"
        title="Call logs"
        description={
          isAdmin
            ? 'Every call across all agents, newest first, with transcripts, latency and cost. New calls appear as they happen.'
            : 'Every call with your agents, newest first, with transcripts and a summary of each conversation. New calls appear as they happen.'
        }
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
      <NewRowsButton count={list.fresh} one="call" many="calls" onShow={list.showFresh} />
      <div className="card" ref={top}>
        <div className="table-toolbar">
          <div className="input-icon">
            <Icon name="search" size={15} />
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search agent, client or number"
              aria-label="Search calls"
            />
          </div>
          <select value={channel} onChange={(e) => setChannel(e.target.value)} aria-label="Channel">
            <option value="">All channels</option>
            {Object.entries(CHANNEL_LABEL).map(([id, label]) => (
              <option key={id} value={id}>
                {label}
              </option>
            ))}
          </select>
          <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">
            <option value="">All statuses</option>
            {CALL_STATUSES.map((s) => (
              <option key={s} value={s}>
                {statusLabel(s)}
              </option>
            ))}
          </select>
          <span className="muted small" style={{ marginLeft: 'auto' }} aria-live="polite">
            {list.total != null ? (
              `${list.total.toLocaleString()} ${filtered ? 'matching' : list.total === 1 ? 'call' : 'calls'}`
            ) : list.error ? null : (
              <Skeleton w={56} h={10} />
            )}
          </span>
        </div>
        {list.error ? (
          <EmptyState
            icon="alert"
            tone="red"
            title="Couldn’t load the call logs"
            action={
              <button className="btn btn-secondary btn-sm" onClick={list.retry}>
                Try again
              </button>
            }
          >
            {list.error}
          </EmptyState>
        ) : calls && calls.length === 0 && !list.reloading && !list.fresh ? (
          filtered ? (
            <EmptyState
              icon="search"
              tone="gray"
              title="No matching calls"
              action={
                <button className="btn btn-secondary btn-sm" onClick={clearFilters}>
                  Clear search and filters
                </button>
              }
            >
              Nothing matches {q ? `“${q}”` : 'these filters'}. Search by agent, client, any part of the number or a call ID.
            </EmptyState>
          ) : (
            <EmptyState icon="headphones" title="No calls yet">
              Open an agent and start a test call. Every call is logged here with its transcript, latency and cost.
            </EmptyState>
          )
        ) : (
          <>
            <CallTable
              calls={calls}
              agents={agents}
              onOpenAgent={onOpenAgent}
              loadingRows={10}
              reloading={list.reloading}
              total={list.total}
              onNearEnd={list.loadMore}
            />
            {calls && !list.reloading && (
              <ListEnd hasMore={list.hasMore} more={list.more} onMore={list.loadMore} onRetry={list.retryMore} count={calls.length} noun="calls" />
            )}
          </>
        )}
      </div>
    </>
  )
}
