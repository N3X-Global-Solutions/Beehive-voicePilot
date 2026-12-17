import { useRef } from 'react'
import { ListEnd } from '@/components/ListEnd'
import { NewRowsButton } from '@/components/NewRowsButton'
import { Skeleton } from '@/components/Skeleton'
import { Badge, EmptyState, IconChip } from '@/components/ui'
import { topInView } from '@/lib/hooks'
import { CallTable } from './CallTable'
import { useCallList, type AgentRef } from './useCalls'

/** Call logs for one agent: the "Call logs" tab of the agent workspace. Loads as the reader
 *  scrolls; a test call shows up as it starts and updates as it ends. */
export function AgentCallLogs({ agent }: { agent: AgentRef }) {
  const top = useRef<HTMLDivElement>(null)
  const list = useCallList({ agent_id: agent.agentId }, () => topInView(top.current))
  const calls = list.items
  return (
    <>
      <NewRowsButton count={list.fresh} one="call" many="calls" onShow={list.showFresh} />
      <div className="card" ref={top}>
        <div className="card-head">
          <IconChip icon="history" />
          <div className="grow">
            <h3>Call logs</h3>
            <p>Every test and phone call for this agent. Click a row for the transcript and usage.</p>
          </div>
          {list.total != null ? (
            <Badge>{`${list.total.toLocaleString()} call${list.total === 1 ? '' : 's'}`}</Badge>
          ) : list.error ? null : (
            <Skeleton w={64} h={20} r={999} />
          )}
        </div>
        {list.error ? (
          <EmptyState
            icon="alert"
            tone="red"
            title="Couldn’t load this agent’s calls"
            action={
              <button className="btn btn-secondary btn-sm" onClick={list.retry}>
                Try again
              </button>
            }
          >
            {list.error}
          </EmptyState>
        ) : calls && calls.length === 0 && !list.reloading && !list.fresh ? (
          <EmptyState icon="headphones" title="No calls yet">
            Start a voice test in the playground. Each call's transcript, response times and cost appear here.
          </EmptyState>
        ) : (
          <>
            <CallTable calls={calls} agent={agent} compact loadingRows={6} reloading={list.reloading} total={list.total} onNearEnd={list.loadMore} />
            {calls && !list.reloading && (
              <ListEnd hasMore={list.hasMore} more={list.more} onMore={list.loadMore} onRetry={list.retryMore} count={calls.length} noun="calls" />
            )}
          </>
        )}
      </div>
    </>
  )
}
