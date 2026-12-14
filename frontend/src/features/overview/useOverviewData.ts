import { useCallback, useEffect, useState } from 'react'
import { api, type CallSession, type Campaign, type LeadList } from '@/lib/api'

/** `at`: when this data arrived; the page's "now" (today, last 7 days, "25 min ago"). */
export type OverviewData = { calls: CallSession[]; leads: LeadList; campaigns: Campaign[]; at: Date }

/**
 * Everything the client Overview shows: the latest calls (the API's maximum of 500, newest first),
 * the leads with their per-status counts, and the campaigns. Polls so the page stays live;
 * a failed poll keeps the last good data, only a failed first load shows the error.
 */
export function useOverviewData(clientId: string | undefined, intervalMs = 15000) {
  const [data, setData] = useState<OverviewData | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    if (!clientId) return
    let cancelled = false
    const load = (first: boolean) =>
      Promise.all([api.calls(undefined, 500), api.leads(clientId, { limit: 500 }), api.campaigns(clientId)])
        .then(([calls, leads, campaigns]) => {
          if (cancelled) return
          setData({ calls, leads, campaigns, at: new Date() })
          setError(null)
        })
        .catch((e: unknown) => {
          if (!cancelled && first) setError(e instanceof Error ? e.message : 'Something went wrong')
        })
    void load(true)
    const id = setInterval(() => void load(false), intervalMs)
    return () => {
      cancelled = true
      clearInterval(id)
    }
  }, [clientId, intervalMs, attempt])

  const retry = useCallback(() => {
    setError(null)
    setAttempt((n) => n + 1)
  }, [])

  return { data, error, retry }
}
