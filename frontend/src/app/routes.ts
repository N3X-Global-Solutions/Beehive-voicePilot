import type { ConfigTab } from '@/features/agents/config/tabs'
import type { Role } from '@/lib/api'

// The current page lives in the URL hash, so refresh, deep links and the back button work.

export type AgentTab = ConfigTab | 'logs'
export type WizardStep = 1 | 2 | 3 | 4

export type View =
  | { page: 'overview' }
  | { page: 'agents' }
  | { page: 'clients' }
  | { page: 'onboard' }
  | { page: 'numbers' }
  | { page: 'leads' }
  | { page: 'campaigns'; campaignId?: string }
  | { page: 'knowledge' }
  | { page: 'whatsapp' }
  | { page: 'integrations'; notice?: { ok: boolean; text: string } }
  | { page: 'calls'; callId?: string }
  | { page: 'usage' }
  | { page: 'settings' }
  | { page: 'new'; clientId?: string; draftId?: string; step?: WizardStep }
  | { page: 'agent'; clientId: string; agentId: string; tab: AgentTab }

// Old links to the removed Tools tab (#/agents/<client>/<agent>/tools) open the Prompt tab.
const AGENT_TABS: AgentTab[] = ['prompt', 'providers', 'voice', 'speech', 'call', 'logs']

// Pages only one kind of account has. The server enforces the same split on every request.
const ADMIN_ONLY: View['page'][] = ['clients', 'onboard', 'usage']
// Leads, campaigns and the knowledge base are the client's own to run; the admin doesn't manage them.
const CLIENT_ONLY: View['page'][] = ['numbers', 'leads', 'campaigns', 'whatsapp', 'knowledge', 'integrations']

/** The view, or the overview when this account can't open it (e.g. a client following an admin link). */
export function allowedView(view: View, role: Role): View {
  const blocked = role === 'admin' ? CLIENT_ONLY : ADMIN_ONLY
  if (blocked.includes(view.page)) return { page: 'overview' }
  if (role === 'client' && view.page === 'agent' && view.tab === 'providers') return { ...view, tab: 'prompt' }
  return view
}

export function viewFromHash(hash = window.location.hash): View {
  const [page, a, b, c, d] = hash.replace(/^#\/?/, '').split('/')
  switch (page) {
    case 'agents':
      if (a === 'new') return { page: 'new', clientId: b || undefined, draftId: c || undefined, step: ([1, 2, 3, 4] as const).find((n) => String(n) === d) }
      if (a && b) return { page: 'agent', clientId: a, agentId: b, tab: AGENT_TABS.includes(c as AgentTab) ? (c as AgentTab) : 'prompt' }
      return { page: 'agents' }
    case 'agent': // links from before the redesign
      return a && b ? { page: 'agent', clientId: a, agentId: b, tab: 'prompt' } : { page: 'agents' }
    case 'new':
      return { page: 'new' }
    case 'clients':
      return a === 'onboard' ? { page: 'onboard' } : { page: 'clients' }
    case 'numbers':
      return { page: 'numbers' }
    case 'leads':
      return { page: 'leads' }
    case 'campaigns':
      return a ? { page: 'campaigns', campaignId: a } : { page: 'campaigns' }
    case 'knowledge':
      return { page: 'knowledge' }
    case 'whatsapp':
      return { page: 'whatsapp' }
    case 'integrations':
      // Back from a sign-in: #/integrations/connected/<provider> or #/integrations/failed/<message>
      return a === 'connected' || a === 'failed' ? { page: 'integrations', notice: { ok: a === 'connected', text: decodeURIComponent(b ?? '') } } : { page: 'integrations' }
    case 'calls':
      // #/calls/<id>: open that call (links in Slack messages)
      return a ? { page: 'calls', callId: a } : { page: 'calls' }
    case 'usage':
      return { page: 'usage' }
    case 'settings':
      return { page: 'settings' }
    default:
      return { page: 'overview' }
  }
}

export function hashFor(view: View): string {
  switch (view.page) {
    case 'overview':
      return '#/'
    case 'onboard':
      return '#/clients/onboard'
    case 'campaigns':
      return view.campaignId ? `#/campaigns/${view.campaignId}` : '#/campaigns'
    case 'integrations':
      return '#/integrations'
    case 'calls':
      return view.callId ? `#/calls/${view.callId}` : '#/calls'
    case 'new':
      if (view.clientId && view.draftId) return `#/agents/new/${view.clientId}/${view.draftId}/${view.step ?? 1}`
      return view.clientId ? `#/agents/new/${view.clientId}` : '#/agents/new'
    case 'agent':
      return `#/agents/${view.clientId}/${view.agentId}/${view.tab}`
    default:
      return `#/${view.page}`
  }
}

export type Navigate = (view: View, opts?: { replace?: boolean }) => void
