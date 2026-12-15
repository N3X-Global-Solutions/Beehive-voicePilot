import { useEffect, useState } from 'react'
import { Icon, type IconName } from '@/components/Icon'
import { ListSkeleton, Loading, Skeleton } from '@/components/Skeleton'
import { Avatar, Badge, EmptyState, PageHead } from '@/components/ui'
import { api, type Client, type KnowledgeDoc, type KnowledgeList } from '@/lib/api'
import { timeAgo, words } from '@/lib/format'
import { DocModal } from './DocModal'

const KIND: Record<KnowledgeDoc['kind'], { icon: IconName; label: string }> = {
  text: { icon: 'fileText', label: 'Written' },
  file: { icon: 'upload', label: 'File' },
  url: { icon: 'globe', label: 'Web page' },
}

/** Knowledge base: documents the client's agents answer from (FAQs, prices, policies, brochures). */
export function KnowledgePage({ clients }: { clients: Client[] }) {
  const client = clients[0] // client logins only: their own client
  const [data, setData] = useState<KnowledgeList | null>(null)
  const [error, setError] = useState('')
  const [open, setOpen] = useState<string | 'new' | null>(null)
  const [refresh, setRefresh] = useState(0)
  const clientId = client?.id

  useEffect(() => {
    if (!clientId) return
    let cancelled = false
    api
      .knowledge(clientId)
      .then((d) => {
        if (!cancelled) {
          setData(d)
          setError('')
        }
      })
      .catch((e) => !cancelled && setError(e instanceof Error ? e.message : String(e)))
    return () => {
      cancelled = true
    }
  }, [clientId, refresh])

  if (!client) {
    return (
      <div className="card">
        <EmptyState icon="users" title="No clients yet">
          Your workspace isn't set up yet. Contact your administrator.
        </EmptyState>
      </div>
    )
  }

  const agentName = (id: string) => client.agents.find((a) => a.id === id)?.name ?? 'Deleted agent'
  const usedBy = (d: KnowledgeDoc) => (d.all_agents ? 'All agents' : d.agent_ids.map(agentName).join(', '))

  return (
    <>
      <PageHead
        eyebrow="Workspace"
        title="Knowledge base"
        description="Facts your agents answer from: FAQs, prices, policies, brochures, your website. Add text, upload a PDF or Word file, or import a web page."
        actions={
          <>
            <button className="btn btn-primary" onClick={() => setOpen('new')}>
              <Icon name="plus" /> Add document
            </button>
          </>
        }
      />
      {error && (
        <div className="banner tone-red">
          <Icon name="alert" /> <span className="grow">{error}</span>
        </div>
      )}
      {!data ? (
        <Loading label="Loading documents" className="row-2-1 kb-layout">
          <div className="card">
            <ListSkeleton rows={5} label="" />
          </div>
          <div className="card">
            <div className="card-head">
              <Skeleton w={150} h={13} />
            </div>
            <ListSkeleton rows={3} icon={false} label="" />
          </div>
        </Loading>
      ) : (
        <div className="row-2-1 kb-layout">
          <div className="card">
            {data.items.length === 0 ? (
              <EmptyState
                icon="book"
                title="No documents yet"
                action={
                  <button className="btn btn-primary" onClick={() => setOpen('new')}>
                    <Icon name="plus" /> Add document
                  </button>
                }
              >
                Give your agents the facts they need: opening hours, prices, offers, FAQs. They answer from it on every call, in the caller's language.
              </EmptyState>
            ) : (
              <ul className="doc-list">
                {data.items.map((d) => (
                  <li key={d.id}>
                    <button className="doc-item" onClick={() => setOpen(d.id)}>
                      <span className="doc-icon">
                        <Icon name={KIND[d.kind].icon} size={17} />
                      </span>
                      <span className="grow" style={{ minWidth: 0 }}>
                        <span className="cell-title truncate" style={{ display: 'block' }}>
                          {d.title}
                        </span>
                        <span className="cell-sub truncate" style={{ display: 'block' }}>
                          {d.content.replace(/\s+/g, ' ').slice(0, 140)}
                        </span>
                        <span className="doc-meta">
                          <Badge tone="gray">{KIND[d.kind].label}</Badge>
                          <span>~{words(d.chars)} words</span>
                          <span>· {usedBy(d)}</span>
                          <span>· updated {timeAgo(d.updated_at)}</span>
                        </span>
                      </span>
                      <Icon name="chevronRight" size={16} />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="card">
            <div className="card-head">
              <div className="grow">
                <h3>How agents use it</h3>
                <p>Per agent, from the documents it can see</p>
              </div>
            </div>
            <ul className="status-list">
              {client.agents.map((a) => {
                const usage = data.agents.find((x) => x.agent_id === a.id)
                const mode = usage?.mode ?? 'none'
                return (
                  <li key={a.id}>
                    <Avatar name={a.name} seed={a.id} size="sm" square />
                    <span className="label">
                      <span className="cell-title truncate" style={{ display: 'block' }}>
                        {a.name}
                      </span>
                      <span className="cell-sub">{usage?.chars ? `~${words(usage.chars)} words` : 'No documents'}</span>
                    </span>
                    {mode === 'prompt' && (
                      <Badge tone="green" title="Small enough to include in full on every call: no delay">
                        Always in mind
                      </Badge>
                    )}
                    {mode === 'search' && (
                      <Badge tone="blue" title="Too large to include in full: the agent searches it when asked">
                        Searched
                      </Badge>
                    )}
                    {mode === 'none' && <Badge tone="gray">None</Badge>}
                  </li>
                )
              })}
            </ul>
            <p className="muted small kb-note">
              Up to ~{words(data.limits.prompt_chars)} words per agent are included in full on every call (no delay). Beyond that, the agent searches the documents when a caller asks
              something, which adds a moment to that answer.
            </p>
          </div>
        </div>
      )}
      {open && (
        <DocModal
          key={open}
          client={client}
          docId={open === 'new' ? null : open}
          onClose={() => setOpen(null)}
          onChanged={() => setRefresh((n) => n + 1)}
        />
      )}
    </>
  )
}
