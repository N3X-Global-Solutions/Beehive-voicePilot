import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { Icon, type IconName } from '@/components/Icon'
import { ThemeToggle } from '@/components/ThemeToggle'
import { PageSkeleton } from '@/components/Skeleton'
import { Avatar, EmptyState } from '@/components/ui'
import { AgentsPage } from '@/features/agents/AgentsPage'
import { AgentWorkspace } from '@/features/agents/AgentWorkspace'
import { NewAgentPage } from '@/features/agents/NewAgentPage'
import { CallLogsPage } from '@/features/calls/CallLogsPage'
import { CampaignsPage } from '@/features/campaigns/CampaignsPage'
import { ClientsPage } from '@/features/clients/ClientsPage'
import { IntegrationsPage } from '@/features/integrations/IntegrationsPage'
import { KnowledgePage } from '@/features/knowledge/KnowledgePage'
import { LeadsPage } from '@/features/leads/LeadsPage'
import { NumbersPage } from '@/features/numbers/NumbersPage'
import { OnboardClientPage } from '@/features/onboarding/OnboardClientPage'
import { AdminOverviewPage } from '@/features/overview/AdminOverviewPage'
import { OverviewPage } from '@/features/overview/OverviewPage'
import { SettingsPage } from '@/features/settings/SettingsPage'
import { UsagePage } from '@/features/usage/UsagePage'
import { WhatsAppPage } from '@/features/whatsapp/WhatsAppPage'
import { api, type Catalog, type Client, type Health } from '@/lib/api'
import { creditsTone } from '@/lib/providers'
import { allowedView, hashFor, viewFromHash, type Navigate, type View } from './routes'
import { useSession } from './session'

// Sidebar: pinned open, or a collapsed icon rail that expands while hovered. Remembered per browser.
const PIN_KEY = 'sidebar-pinned'

function readPinned() {
  try {
    return localStorage.getItem(PIN_KEY) !== 'false'
  } catch {
    return true
  }
}

type NavItem = { page: View['page']; label: string; icon: IconName }
type NavGroup = { label: string; items: NavItem[] }

// The administrator manages every client; a client login sees only its own workspace.
const ADMIN_NAV: NavGroup[] = [
  {
    label: 'Platform',
    items: [
      { page: 'overview', label: 'Overview', icon: 'grid' },
      { page: 'clients', label: 'Clients', icon: 'users' },
      { page: 'agents', label: 'Agents', icon: 'bot' },
    ],
  },
  {
    label: 'Monitoring',
    items: [
      { page: 'calls', label: 'Call logs', icon: 'history' },
      { page: 'usage', label: 'Usage & credits', icon: 'coins' },
    ],
  },
]

const CLIENT_NAV: NavGroup[] = [
  {
    label: 'Workspace',
    items: [
      { page: 'overview', label: 'Overview', icon: 'grid' },
      { page: 'agents', label: 'Agents', icon: 'bot' },
      { page: 'knowledge', label: 'Knowledge base', icon: 'book' },
    ],
  },
  {
    label: 'Outreach',
    items: [
      { page: 'leads', label: 'Leads', icon: 'idCard' },
      { page: 'campaigns', label: 'Campaigns', icon: 'megaphone' },
      { page: 'whatsapp', label: 'WhatsApp', icon: 'chat' },
    ],
  },
  {
    label: 'Calls',
    items: [
      { page: 'numbers', label: 'Phone numbers', icon: 'phone' },
      { page: 'calls', label: 'Call logs', icon: 'history' },
    ],
  },
  {
    label: 'Connect',
    items: [{ page: 'integrations', label: 'Integrations', icon: 'link' }],
  },
]

/** Signed-in console: sidebar, top bar, and the page for the current URL hash. */
export function AppShell({ onSignOut }: { onSignOut: () => void }) {
  const { me, isAdmin } = useSession()
  const email = me.email
  const NAV_GROUPS = isAdmin ? ADMIN_NAV : CLIENT_NAV
  const NAV = NAV_GROUPS.flatMap((g) => g.items)
  const [view, setViewState] = useState<View>(() => allowedView(viewFromHash(), me.role))
  const [catalog, setCatalog] = useState<Catalog | null>(null)
  const [health, setHealth] = useState<Health | null>(null)
  const [clients, setClients] = useState<Client[] | null>(null)
  const [error, setError] = useState('')
  const [navOpen, setNavOpen] = useState(false)
  const [pinned, setPinned] = useState(readPinned)
  const togglePinned = () =>
    setPinned((p) => {
      try {
        localStorage.setItem(PIN_KEY, String(!p))
      } catch {
        /* storage blocked: applies for this visit only */
      }
      return !p
    })
  const dirtyRef = useRef(false)
  const onDirtyChange = useCallback((d: boolean) => {
    dirtyRef.current = d
  }, [])

  const navigate: Navigate = useCallback((wanted, opts) => {
    const next = allowedView(wanted, me.role)
    const hash = hashFor(next)
    const sameAgent = next.page === 'agent' && window.location.hash.startsWith(`#/agents/${next.clientId}/${next.agentId}/`)
    if (dirtyRef.current && !sameAgent && !confirm('You have unsaved changes. Leave without saving?')) return
    if (window.location.hash !== hash) {
      if (opts?.replace) history.replaceState(null, '', hash)
      else window.location.hash = hash
    }
    setViewState(next)
    setNavOpen(false)
    if (!sameAgent) window.scrollTo({ top: 0 })
  }, [me.role])

  useEffect(() => {
    // A link this account can't open (e.g. a client following an admin URL) becomes the overview.
    const fromHash = () => {
      const wanted = viewFromHash()
      const next = allowedView(wanted, me.role)
      if (hashFor(next) !== hashFor(wanted)) history.replaceState(null, '', hashFor(next))
      return next
    }
    fromHash() // the first view was already set from the hash; this only tidies the URL
    const onHash = () => setViewState(fromHash())
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [me.role])

  const reload = useCallback(async () => {
    try {
      const [c, h] = await Promise.all([api.clients(), api.health()])
      setClients(c)
      setHealth(h)
      setError('')
    } catch (e) {
      setError(`Can't reach the server (${e instanceof Error ? e.message : e}).`)
    }
  }, [])

  useEffect(() => {
    void api
      .catalog()
      .then(setCatalog)
      .catch(() => {})
    void reload()
  }, [reload])

  const list = clients ?? []
  const agentCount = list.reduce((n, c) => n + c.agents.length, 0)
  const current =
    view.page === 'agent'
      ? (() => {
          const client = list.find((c) => c.id === view.clientId)
          const agent = client?.agents.find((a) => a.id === view.agentId)
          return client && agent ? { client, agent } : null
        })()
      : null
  const lowCredits = isAdmin ? creditsTone(health) : null
  const activeNav = view.page === 'agent' || view.page === 'new' ? 'agents' : view.page === 'onboard' ? 'clients' : view.page
  const workspaceName = me.client?.name ?? 'Your workspace'

  const crumbs: { label: string; to?: View }[] =
    view.page === 'agent'
      ? [
          { label: 'Agents', to: { page: 'agents' } },
          ...(isAdmin ? [{ label: current?.client.name ?? '…', to: { page: 'clients' } as View }] : []),
          { label: current?.agent.name ?? '…' },
        ]
      : view.page === 'new'
        ? [{ label: 'Agents', to: { page: 'agents' } }, { label: 'Create agent' }]
        : view.page === 'onboard'
          ? [{ label: 'Clients', to: { page: 'clients' } }, { label: 'Onboard client' }]
          : view.page === 'campaigns' && view.campaignId
            ? [{ label: 'Campaigns', to: { page: 'campaigns' } }, { label: 'Campaign' }]
          : [{ label: view.page === 'settings' ? 'Settings' : (NAV.find((n) => n.page === view.page)?.label ?? 'Overview') }]

  let content: ReactNode
  if (!clients || !catalog) {
    // Placeholders shaped like the page being opened, until the clients and catalogue arrive.
    const variant = ['overview', 'usage'].includes(view.page) ? 'overview' : ['agents', 'campaigns', 'integrations'].includes(view.page) && !('campaignId' in view && view.campaignId) ? 'cards' : 'table'
    content = error ? null : <PageSkeleton variant={variant} />
  } else if (view.page === 'overview') {
    content = isAdmin ? (
      <AdminOverviewPage clients={list} health={health} catalog={catalog} navigate={navigate} />
    ) : (
      <OverviewPage clients={list} catalog={catalog} health={health} navigate={navigate} />
    )
  } else if (view.page === 'onboard') {
    content = <OnboardClientPage clients={list} catalog={catalog} health={health} navigate={navigate} onCreated={reload} />
  } else if (view.page === 'leads') {
    content = <LeadsPage clients={list} navigate={navigate} />
  } else if (view.page === 'campaigns') {
    content = <CampaignsPage key={view.campaignId ?? 'list'} clients={list} navigate={navigate} campaignId={view.campaignId} />
  } else if (view.page === 'integrations') {
    content = <IntegrationsPage clients={list} notice={view.notice} navigate={navigate} onToolsChanged={reload} />
  } else if (view.page === 'whatsapp') {
    content = <WhatsAppPage clients={list} navigate={navigate} />
  } else if (view.page === 'knowledge') {
    content = <KnowledgePage clients={list} />
  } else if (view.page === 'numbers') {
    content = <NumbersPage client={list[0]} health={health} onChanged={reload} />
  } else if (view.page === 'agents') {
    content = <AgentsPage clients={list} catalog={catalog} health={health} navigate={navigate} />
  } else if (view.page === 'clients') {
    content = (
      <ClientsPage
        clients={list}
        health={health}
        navigate={navigate}
        onChanged={reload}
        onDelete={async (c) => {
          const numbers = c.phone_lines.length ? `, ${c.phone_lines.length} phone number(s)` : ''
          const logins = c.logins?.length ? `, ${c.logins.length} portal login(s)` : ''
          if (!confirm(`Delete ${c.name}? This also deletes its ${c.agents.length} agent(s)${numbers}${logins} and their call history. This can't be undone.`)) return
          try {
            await api.deleteClient(c.id)
          } catch (e) {
            alert(e instanceof Error ? e.message : String(e))
          }
          await reload()
        }}
      />
    )
  } else if (view.page === 'calls') {
    content = (
      <CallLogsPage
        clients={list}
        callId={view.callId}
        onCloseCall={() => navigate({ page: 'calls' }, { replace: true })}
        onOpenAgent={(r) => navigate({ page: 'agent', clientId: r.clientId, agentId: r.agentId, tab: 'logs' })}
      />
    )
  } else if (view.page === 'usage') {
    content = <UsagePage onCreditsChanged={() => void reload()} />
  } else if (view.page === 'settings') {
    content = <SettingsPage health={health} catalog={catalog} clients={list} navigate={navigate} onSignOut={onSignOut} />
  } else if (view.page === 'new') {
    content = (
      <NewAgentPage
        key={view.clientId ?? 'new'}
        clients={list}
        catalog={catalog}
        presetClientId={view.clientId}
        navigate={navigate}
        onCreated={async (clientId, agentId) => {
          await reload()
          navigate({ page: 'agent', clientId, agentId, tab: 'prompt' })
        }}
      />
    )
  } else if (current) {
    content = (
      <AgentWorkspace
        key={current.agent.id}
        client={current.client}
        agent={current.agent}
        catalog={catalog}
        health={health}
        tab={view.tab}
        navigate={navigate}
        onSaved={reload}
        onDirtyChange={onDirtyChange}
      />
    )
  } else {
    content = (
      <div className="card">
        <EmptyState
          icon="search"
          tone="gray"
          title="Agent not found"
          action={
            <button className="btn btn-secondary" onClick={() => navigate({ page: 'agents' })}>
              Back to agents
            </button>
          }
        >
          It may have been deleted along with its client.
        </EmptyState>
      </div>
    )
  }

  return (
    <div className={`shell ${pinned ? 'pinned' : 'collapsed'}${navOpen ? ' nav-open' : ''}`}>
      <div className="scrim" onClick={() => setNavOpen(false)} />
      <aside className="sidebar" aria-label="Main navigation">
        <div className="sidebar-top">
          <button className="brand" onClick={() => navigate({ page: 'overview' })} title="VoicePilot">
            <span className="brand-mark">
              <Icon name="wave" size={18} />
            </span>
            <span className="brand-name side-label">
              VoicePilot
              <small className="truncate">{isAdmin ? 'Admin console' : workspaceName}</small>
            </span>
          </button>
          <button
            className={`pin-btn rail-hide${pinned ? ' on' : ''}`}
            onClick={togglePinned}
            title={pinned ? 'Collapse sidebar (opens on hover)' : 'Keep sidebar open'}
            aria-label={pinned ? 'Collapse sidebar' : 'Keep sidebar open'}
            aria-pressed={pinned}
          >
            <Icon name={pinned ? 'panelClose' : 'panelOpen'} size={17} />
          </button>
        </div>

        {isAdmin ? (
          <button className="btn btn-primary create-btn" onClick={() => navigate({ page: 'onboard' })} title="Onboard a client">
            <Icon name="plus" size={16} />
            <span className="side-label">Onboard client</span>
          </button>
        ) : (
          <button className="btn btn-primary create-btn" onClick={() => navigate({ page: 'new' })} title="Create agent">
            <Icon name="plus" size={16} />
            <span className="side-label">Create agent</span>
          </button>
        )}

        <nav className="nav">
          {NAV_GROUPS.map((group) => [
            <span key={group.label} className="nav-label side-label">
              {group.label}
            </span>,
            ...group.items.map((n) => (
            <button
              key={n.page}
              className={`nav-item${activeNav === n.page ? ' active' : ''}`}
              onClick={() => navigate({ page: n.page } as View)}
              title={n.label}
              aria-current={activeNav === n.page ? 'page' : undefined}
            >
              <Icon name={n.icon} size={17} />
              <span className="side-label">{n.label}</span>
              {n.page === 'agents' && clients && <span className="count">{agentCount}</span>}
              {n.page === 'clients' && clients && <span className="count">{list.length}</span>}
              {n.page === 'numbers' && clients && <span className="count">{list[0]?.phone_lines.length ?? 0}</span>}
              {n.page === 'usage' && lowCredits && (
                <span className={`nav-alert tone-${lowCredits}`} title={lowCredits === 'red' ? 'A provider is out of credit' : 'A provider is low on credit'} />
              )}
            </button>
            )),
          ])}
          <span className="nav-label side-label">Account</span>
          <button
            className={`nav-item${view.page === 'settings' ? ' active' : ''}`}
            onClick={() => navigate({ page: 'settings' })}
            title="Settings"
            aria-current={view.page === 'settings' ? 'page' : undefined}
          >
            <Icon name="settings" size={17} />
            <span className="side-label">Settings</span>
          </button>
        </nav>

        <div className="sidebar-foot">
          <div className="rail-hide">
            <ThemeToggle />
          </div>
          <div className="user-card">
            <Avatar name={isAdmin ? email.split('@')[0].replace(/[._-]/g, ' ') : me.name || workspaceName} seed={isAdmin ? 'admin' : me.client?.id} size="sm" />
            <span className="grow side-label">
              <span className="email truncate" title={email}>
                {email}
              </span>
              <span className="role truncate">{isAdmin ? 'Administrator' : `Client · ${workspaceName}`}</span>
            </span>
            <button className="btn btn-ghost btn-sm btn-icon rail-hide" onClick={onSignOut} title="Sign out" aria-label="Sign out">
              <Icon name="logout" size={15} />
            </button>
          </div>
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <button className="btn btn-ghost btn-icon menu-btn" onClick={() => setNavOpen(true)} aria-label="Open menu">
            <Icon name="menu" />
          </button>
          <nav className="crumbs" aria-label="Breadcrumb">
            {crumbs.map((c, i) => (
              <span key={i}>
                {i > 0 && <span className="sep">/</span>}
                {c.to ? <button onClick={() => navigate(c.to!)}>{c.label}</button> : <span className="current truncate">{c.label}</span>}
              </span>
            ))}
          </nav>
        </header>

        <main className="page">
          {error && (
            <div className="banner tone-red">
              <Icon name="alert" /> <span className="grow">{error}</span>
              <button className="btn btn-secondary btn-sm" onClick={() => void reload()}>
                Retry
              </button>
            </div>
          )}
          {content}
        </main>
      </div>
    </div>
  )
}
