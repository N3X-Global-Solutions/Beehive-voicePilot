import type { Client } from './api'

/** The client's agents that are live: Create agent wizard drafts can't run campaigns or call leads yet. */
export function liveAgents(client: Client) {
  return client.agents.filter((a) => a.config.profile?.status !== 'draft')
}
