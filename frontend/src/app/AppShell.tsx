import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { Icon } from '@/components/Icon'
import { EmptyState, Spinner } from '@/components/ui'
import { WizardPage } from '@/features/agent-wizard/WizardPage'
import { AgentsPage } from '@/features/agents/AgentsPage'
import { AgentWorkspace } from '@/features/agents/AgentWorkspace'
import { Icon as VpIcon, type IconName } from '@/vp/icons'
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
import s from './shell.module.css'

type NavItem = { page: View['page']; label: string; icon: IconName }
type NavGroup = { label: string; items: NavItem[] }

// The administrator manages every client; a client login sees only its own workspace.
const ADMIN_NAV: NavGroup[] = [
  {
    label: 'Platform',
    items: [
      { page: 'overview', label: 'Overview', icon: 'overview' },
      { page: 'clients', label: 'Clients', icon: 'building' },
      { page: 'agents', label: 'Agents', icon: 'agents' },
      { page: 'calls', label: 'Call logs', icon: 'clock' },
    ],
  },
  {
    label: 'Account',
    items: [
      { page: 'usage', label: 'Usage & credits', icon: 'coin' },
      { page: 'settings', label: 'Settings', icon: 'settings' },
    ],
  },
]

// The VoicePilot business sidebar: "Your business" then "Account".
const CLIENT_NAV: NavGroup[] = [
  {
    label: 'Your business',
    items: [
      { page: 'overview', label: 'Overview', icon: 'overview' },
      { page: 'agents', label: 'Agents', icon: 'agents' },
      { page: 'numbers', label: 'Phone line', icon: 'phone' },
      { page: 'leads', label: 'Leads', icon: 'leads' },
      { page: 'campaigns', label: 'Campaigns', icon: 'campaigns' },
      { page: 'whatsapp', label: 'WhatsApp', icon: 'chat' },
      { page: 'calls', label: 'Call logs', icon: 'clock' },
    ],
  },
  {
    label: 'Account',
    items: [
      { page: 'knowledge', label: 'Knowledge base', icon: 'book' },
      { page: 'integrations', label: 'Connections', icon: 'connections' },
      { page: 'settings', label: 'Settings', icon: 'settings' },
    ],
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
        ? [{ label: 'Create agent' }] // the wizard has its own heading
        : view.page === 'onboard'
          ? [{ label: 'Clients', to: { page: 'clients' } }, { label: 'Onboard client' }]
          : view.page === 'campaigns' && view.campaignId
            ? [{ label: 'Campaigns', to: { page: 'campaigns' } }, { label: 'Campaign' }]
          : [{ label: view.page === 'settings' ? 'Settings' : (NAV.find((n) => n.page === view.page)?.label ?? 'Overview') }]

  let content: ReactNode
  if (!clients || !catalog) {
    content = error ? null : (
      <div className="splash" style={{ minHeight: 320 }}>
        <Spinner />
      </div>
    )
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
      <WizardPage
        key="wizard"
        clients={list}
        catalog={catalog}
        health={health}
        presetClientId={view.clientId}
        draftId={view.draftId}
        step={view.step ?? 1}
        navigate={navigate}
        reload={reload}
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

  const initialsOf = (name: string) =>
    name
      .split(/[\s._@-]+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((w) => w[0]!.toUpperCase())
      .join('') || 'VP'
  const personName = isAdmin ? 'Administrator' : me.name || workspaceName
  const navCount = (page: View['page']) =>
    !clients ? null : page === 'agents' ? agentCount : page === 'clients' ? list.length : page === 'numbers' ? (list[0]?.phone_lines.length ?? 0) : null

  const sidebar = (
    <div className={s.sidebarInner}>
      <button type="button" className={s.brandRow} style={{ background: 'none', border: 0, cursor: 'pointer', textAlign: 'left' }} onClick={() => navigate({ page: 'overview' })}>
        <span className={s.brandMark}>
          <VpIcon name="logo" size={18} strokeWidth={2.4} />
        </span>
        <span className={s.brandText}>
          <span className={s.brandName}>VoicePilot</span>
          <span className={s.brandBiz}>{isAdmin ? 'Admin console' : workspaceName}</span>
        </span>
      </button>
      <button type="button" className={s.createAgent} style={{ border: 0, cursor: 'pointer' }} onClick={() => navigate(isAdmin ? { page: 'onboard' } : { page: 'new' })}>
        <VpIcon name="plus" size={16} strokeWidth={2.4} />
        <span className={s.navLabel}>{isAdmin ? 'Onboard client' : 'Create agent'}</span>
      </button>
      <nav aria-label="Main" className={s.nav}>
        {NAV_GROUPS.map((group, gi) => [
          <span key={group.label} className={`${s.navHeading}${gi > 0 ? ` ${s.navHeadingAccount}` : ''}`}>
            {group.label}
          </span>,
          ...group.items.map((n) => {
            const count = navCount(n.page)
            return (
              <a
                key={n.page}
                href={hashFor({ page: n.page } as View)}
                className={s.navItem}
                aria-current={activeNav === n.page ? 'page' : undefined}
                onClick={(e) => {
                  e.preventDefault()
                  navigate({ page: n.page } as View)
                }}
              >
                <span className={s.navIcon}>
                  <VpIcon name={n.icon} size={18} />
                </span>
                <span className={s.navLabel}>{n.label}</span>
                {count != null && count > 0 && (
                  <span className={s.navCount} aria-hidden="true">
                    {count}
                  </span>
                )}
                {n.page === 'usage' && lowCredits && (
                  <span className={s.navCount} style={{ background: lowCredits === 'red' ? '#fecaca' : '#fde68a', color: '#3b2a05' }} title={lowCredits === 'red' ? 'A provider is out of credit' : 'A provider is low on credit'}>
                    {lowCredits === 'red' ? 'Out' : 'Low'}
                  </span>
                )}
              </a>
            )
          }),
        ])}
      </nav>
      <div className={s.widget}>
        <div className={s.widgetHead}>
          <span>Voice service</span>
          <span className={`${s.widgetState} ${health?.provider_key_set === false ? s['st-out'] : s['st-ok']}`}>
            <span className={s.widgetDot} />
            {health ? (health.provider_key_set ? 'Online' : 'Offline') : '…'}
          </span>
        </div>
        <span className={s.widgetBalance}>
          {agentCount} {agentCount === 1 ? 'agent' : 'agents'}
        </span>
        <span className={s.widgetSub}>
          {isAdmin
            ? `${list.length} ${list.length === 1 ? 'client' : 'clients'} on this workspace`
            : `${list[0]?.phone_lines.length ?? 0} phone ${(list[0]?.phone_lines.length ?? 0) === 1 ? 'number' : 'numbers'} connected`}
        </span>
        <button type="button" className={s.widgetButton} style={{ border: 0, cursor: 'pointer' }} onClick={() => navigate({ page: 'calls' })}>
          View call logs
        </button>
      </div>
    </div>
  )

  return (
    <div className={s.root}>
      <a href="#main" className={s.skip}>
        Skip to main content
      </a>
      <div className={s.frame}>
        <aside className={s.sidebar} data-shell="v2" aria-label="Main navigation">
          {sidebar}
        </aside>
        <div className={s.main}>
          <header className={s.topbar} data-topbar="v2">
            <button type="button" className={s.menuButton} aria-label="Open menu" aria-expanded={navOpen} onClick={() => setNavOpen(true)}>
              <VpIcon name="menu" size={20} strokeWidth={2} />
            </button>
            {crumbs.length > 1 && (
              <nav className="crumbs vp-crumbs" aria-label="Breadcrumb">
                {crumbs.map((c, i) => (
                  <span key={i}>
                    {i > 0 && <span className="sep">/</span>}
                    {c.to ? <button onClick={() => navigate(c.to!)}>{c.label}</button> : <span className="current truncate">{c.label}</span>}
                  </span>
                ))}
              </nav>
            )}
            <AccountMenu
              initials={initialsOf(personName)}
              name={personName}
              email={email}
              role={isAdmin ? 'Administrator' : `Client · ${workspaceName}`}
              onSettings={() => navigate({ page: 'settings' })}
              onSignOut={onSignOut}
            />
          </header>
          <main className="page" id="main" tabIndex={-1}>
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
      {navOpen && (
        <>
          <div className={s.phoneScrim} onClick={() => setNavOpen(false)} aria-hidden="true" />
          <div className={s.phoneMenu} role="dialog" aria-modal="true" aria-label="Menu">
            <button type="button" className={`${s.x} ${s.phoneClose}`} aria-label="Close menu" onClick={() => setNavOpen(false)}>
              <VpIcon name="close" size={18} strokeWidth={2} />
            </button>
            {sidebar}
          </div>
        </>
      )}
    </div>
  )
}

/** The avatar menu at the top right (VoicePilot 173): who is signed in, Settings and Sign out. */
function AccountMenu({
  initials,
  name,
  email,
  role,
  onSettings,
  onSignOut,
}: {
  initials: string
  name: string
  email: string
  role: string
  onSettings: () => void
  onSignOut: () => void
}) {
  const [open, setOpen] = useState(false)
  const buttonRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const close = (focus = true) => {
    setOpen(false)
    if (focus) buttonRef.current?.focus()
  }
  useEffect(() => {
    if (open) menuRef.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus()
  }, [open])
  return (
    <>
      <button ref={buttonRef} type="button" className={s.account} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <span className={s.avatar} aria-hidden="true">
          {initials}
        </span>
        <span className="sr-only">Account menu, {name}</span>
        <VpIcon name="chevronDown" size={14} strokeWidth={2.2} />
      </button>
      {open && (
        <>
          <div className={s.backdrop} onClick={() => close()} aria-hidden="true" />
          <div ref={menuRef} className={`${s.pane} ${s.menuPane}`} role="menu" aria-label="Account menu" onKeyDown={(e) => e.key === 'Escape' && close()}>
            <div className={s.menuHead}>
              <span className={`${s.avatar} ${s.menuAvatar}`} aria-hidden="true">
                {initials}
              </span>
              <div className={s.menuWho}>
                <span className={s.menuName}>{name}</span>
                <span className={`${s.muted} ${s.menuEmail}`}>{email}</span>
                <span className={`${s.muted} ${s.menuEmail}`}>{role}</span>
              </div>
            </div>
            <div role="group" className={s.menuGroup}>
              <button
                type="button"
                role="menuitem"
                className={s.menuItem}
                onClick={() => {
                  close(false)
                  onSettings()
                }}
              >
                <span className={s.menuItemIcon}>
                  <VpIcon name="settings" size={18} strokeWidth={2} />
                </span>
                <span className={s.menuItemText}>
                  Settings
                  <span className={s.menuItemSub}>Password and workspace settings</span>
                </span>
              </button>
            </div>
            <div role="separator" className={s.menuSeparator} />
            <div className={s.menuGroup}>
              <button
                type="button"
                role="menuitem"
                className={`${s.menuItem} ${s.menuDanger}`}
                onClick={() => {
                  close(false)
                  onSignOut()
                }}
              >
                <span className={s.menuItemIcon}>
                  <VpIcon name="signOut" size={18} strokeWidth={2} />
                </span>
                <span className={s.menuItemText}>Sign out</span>
              </button>
            </div>
          </div>
        </>
      )}
    </>
  )
}
