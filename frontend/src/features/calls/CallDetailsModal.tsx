import { useEffect, useState } from 'react'
import { useSession } from '@/app/session'
import { Icon } from '@/components/Icon'
import { Modal } from '@/components/Modal'
import { Loading, Skeleton } from '@/components/Skeleton'
import { Avatar, Badge, CopyField, Dot } from '@/components/ui'
import { api, type CallRow, type CallSession, type TranscriptLine } from '@/lib/api'
import { publicText } from '@/lib/colors'
import { duration, formatDate, inr, latencyTone, ms, parseDate } from '@/lib/format'
import { LANGUAGE_NAME, PROVIDER_NAME } from '@/lib/providers'
import { LatencyBars } from './LatencyBars'
import { CHANNEL_LABEL, STATUS_TONE, statusLabel, type AgentRef } from './useCalls'
import { OUTCOME } from '@/lib/leads'

// Full calls already fetched, keyed by their version (below): moving back and forth is instant.
const fetched = new Map<string, CallSession>()
const FETCHED_MAX = 100

/** What a row's full call depends on: a live update that changes any of it fetches the call again. */
const versionOf = (c: CallRow) => `${c.id}|${c.status}|${c.ended_at ?? ''}|${c.analysis?.outcome ?? ''}`
const isFull = (c: CallRow | CallSession): c is CallSession => 'transcript' in c

/** The full call behind a row of the call logs (rows leave out the transcript and usage). A full
 *  call passed in is used as it is. While a newer version loads, the older one stays on screen. */
function useFullCall(call: CallRow | CallSession) {
  const version = versionOf(call)
  const given = isFull(call) ? call : null
  const [loaded, setLoaded] = useState<{ version: string; call: CallSession } | null>(null)
  const [failed, setFailed] = useState<{ version: string; message: string } | null>(null)
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (given || fetched.has(version)) return
    let cancelled = false
    api
      .call(call.id)
      .then((full) => {
        if (cancelled) return
        fetched.set(version, full)
        if (fetched.size > FETCHED_MAX) fetched.delete(fetched.keys().next().value!)
        setLoaded({ version, call: full })
      })
      .catch((e: Error) => !cancelled && setFailed({ version, message: e.message }))
    return () => {
      cancelled = true
    }
  }, [call.id, version, given, attempt])
  const current = given ?? fetched.get(version) ?? (loaded?.call.id === call.id ? loaded.call : null)
  return {
    full: current,
    error: !current && failed?.version === version ? failed.message : '',
    retry: () => {
      setFailed(null)
      setAttempt((n) => n + 1)
    },
  }
}

/** Everything about one call in a dialog: summary, transcript, latency, usage and identifiers.
 *  call: a row of the call logs (the full call is fetched) or a full call. */
export function CallDetailsModal({
  call: c,
  agent,
  position,
  onPrev,
  onNext,
  onOpenAgent,
  onClose,
}: {
  call: CallRow | CallSession
  agent?: AgentRef
  position?: { index: number; total: number }
  onPrev?: () => void
  onNext?: () => void
  onOpenAgent?: (ref: AgentRef) => void
  onClose: () => void
}) {
  const { isAdmin } = useSession() // cost, usage and providers are administrator-only
  const { full, error, retry } = useFullCall(c)
  const started = parseDate(c.started_at)
  const tone = latencyTone(c.latency_avg_ms, 1000, 1400)
  const channel = CHANNEL_LABEL[c.channel] ?? c.channel
  const isPhone = c.channel !== 'browser' && c.channel !== 'chat'
  const messages = full ? String(full.transcript.filter((l) => l.role !== 'event').length) : '…'

  const stats: [string, string, ReturnType<typeof latencyTone>?][] = [
    ['Duration', duration(c.duration_secs)],
    ['Turns', String(c.turns)],
    ['Avg response', ms(c.latency_avg_ms), tone],
    ['p95 response', ms(c.latency_p95_ms), latencyTone(c.latency_p95_ms, 1200, 1700)],
    ...(isAdmin ? ([['Cost', inr(c.cost_inr ?? 0, 3)]] as [string, string][]) : ([['Messages', messages]] as [string, string][])),
  ]

  return (
    <Modal
      title={agent ? agent.agentName : 'Call details'}
      subtitle={`${agent && isAdmin ? `${agent.clientName} · ` : ''}${started.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' })}, ${started.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })}`}
      leading={agent ? <Avatar name={agent.agentName} seed={agent.agentId} square /> : undefined}
      onClose={onClose}
      onKeyDown={(e) => {
        if (e.key === 'ArrowLeft' && onPrev) onPrev()
        if (e.key === 'ArrowRight' && onNext) onNext()
      }}
      actions={
        <div className="row" style={{ flexWrap: 'nowrap' }}>
          <Badge tone="gray" icon={isPhone ? 'phone' : c.channel === 'chat' ? 'chat' : 'mic'}>
            {channel}
          </Badge>
          <Badge tone={STATUS_TONE[c.status] ?? 'gray'} dot>
            {statusLabel(c.status)}
          </Badge>
        </div>
      }
      footer={
        <>
          <span className="row modal-hint">
            {position && (
              <>
                Call {position.index + 1} of {position.total} · <span className="kbd">←</span>
                <span className="kbd">→</span> to move · <span className="kbd">Esc</span> to close
              </>
            )}
          </span>
          <span className="row" style={{ flexWrap: 'nowrap' }}>
            {agent && onOpenAgent && (
              <button className="btn btn-ghost btn-sm" onClick={() => onOpenAgent(agent)}>
                Open agent <Icon name="arrowRight" size={14} />
              </button>
            )}
            <button className="btn btn-secondary btn-sm" onClick={onPrev} disabled={!onPrev}>
              <Icon name="back" size={14} /> Newer
            </button>
            <button className="btn btn-secondary btn-sm" onClick={onNext} disabled={!onNext}>
              Older <Icon name="arrowRight" size={14} />
            </button>
          </span>
        </>
      }
    >
      <div className="detail-stats">
        {stats.map(([label, value, t]) => (
          <div className="detail-stat" key={label}>
            <span className="label">{label}</span>
            <span className="value">
              {t && <Dot tone={t} />}
              {value}
            </span>
          </div>
        ))}
      </div>

      {full ? (
        <CallBody c={full} isAdmin={isAdmin} channel={channel} isPhone={isPhone} />
      ) : error ? (
        <div className="banner tone-red" role="alert">
          <Icon name="alert" /> <span className="grow">Couldn’t load this call’s transcript and details: {error}</span>
          <button className="btn btn-secondary btn-sm" onClick={retry}>
            Retry
          </button>
        </div>
      ) : (
        <Loading label="Loading the transcript" className="detail-grid">
          <section className="detail-main">
            <Skeleton w={110} h={11} />
            {[72, 54, 80, 46, 64].map((w, i) => (
              <Skeleton key={i} w={`${w}%`} h={34} r={14} style={{ display: 'block', marginTop: 10, marginLeft: i % 2 ? 'auto' : 0 }} />
            ))}
          </section>
          <aside className="detail-side">
            <Skeleton w={140} h={11} />
            <Skeleton h={90} r={10} style={{ display: 'block', marginTop: 12 }} />
            <Skeleton w={90} h={11} style={{ display: 'block', marginTop: 24 }} />
            <Skeleton h={60} r={10} style={{ display: 'block', marginTop: 12 }} />
          </aside>
        </Loading>
      )}
    </Modal>
  )
}

/**
 * The language label under a transcript line, for calls that followed the caller's language: the
 * caller line's language (and what speech recognition heard, when it differs), the agent line's voice
 * language. Administrators also see why the turn was decided as it was.
 */
function lineLanguage(l: TranscriptLine, isAdmin: boolean) {
  const name = (code?: string | null) => (code ? (LANGUAGE_NAME[code] ?? code) : '')
  if (l.role === 'agent') return l.language ? `${name(l.language)} voice` : ''
  if (!l.language) return ''
  const parts = [`Reply in ${name(l.language)}`]
  if (l.stt_language && l.heard && l.stt_language !== l.heard) parts.push(`speech recognition heard ${name(l.stt_language)}`)
  if (isAdmin && l.reason) parts.push(l.reason)
  return parts.join(' · ')
}

/** The transcript, summary, latency, cost, usage and identifiers of a full call. */
function CallBody({ c, isAdmin, channel, isPhone }: { c: CallSession; isAdmin: boolean; channel: string; isPhone: boolean }) {
  const b = c.cost_breakdown ?? {}
  const hasBreakdown = b.tts != null
  const billedMin = b.telephony_billed_secs ? b.telephony_billed_secs / 60 : 0
  // Calls from before provider choice ran entirely on Sarvam.
  const via = (kind: 'stt' | 'llm' | 'tts') => PROVIDER_NAME[c.providers?.[kind] ?? 'sarvam'] ?? c.providers?.[kind]
  const sttUnit = b.rates?.stt_billing === 'connected' ? 's connected' : 's of speech'
  const costRows: [string, string, number][] = hasBreakdown
    ? [
        [`Voice · ${via('tts')}`, `${c.tts_chars.toLocaleString()} characters`, b.tts ?? 0],
        [`Speech recognition · ${via('stt')}`, `${c.stt_seconds.toLocaleString()} ${sttUnit}`, b.stt ?? 0],
        [`AI model · ${via('llm')}`, `${(c.llm_prompt_tokens + c.llm_completion_tokens).toLocaleString()} tokens`, b.llm ?? 0],
        ...(isPhone
          ? ([[`Phone line (${channel})`, `${billedMin.toLocaleString()} min billed`, b.telephony ?? 0]] as [string, string, number][])
          : []),
      ]
    : []

  const usage: [string, string][] = [
    ['Speech recognition billed', `${c.stt_seconds.toLocaleString()} s`],
    ['Voice characters', c.tts_chars.toLocaleString()],
    ['AI tokens in', c.llm_prompt_tokens.toLocaleString()],
    ...(c.llm_cached_tokens ? ([['  of which cached', c.llm_cached_tokens.toLocaleString()]] as [string, string][]) : []),
    ['AI tokens out', c.llm_completion_tokens.toLocaleString()],
  ]

  const info: [string, string][] = [
    ['Channel', channel],
    ['Direction', c.direction === 'outbound' ? 'Outbound' : 'Inbound'],
    ...(c.phone_number ? ([['Phone number', c.phone_number]] as [string, string][]) : []),
    ['Started', formatDate(c.started_at, true)],
    ...(c.ended_at ? ([['Ended', formatDate(c.ended_at, true)]] as [string, string][]) : []),
    ['Agent version', `v${c.agent_version}`],
    ...(isAdmin ? ([['Providers', `${via('stt')} → ${via('llm')} → ${via('tts')}`]] as [string, string][]) : []),
  ]

  return (
    <div className="detail-grid">
      <section className="detail-main">
        {c.error && (
          <div className="banner tone-red">
            <Icon name="alert" /> <span className="grow">{publicText(c.error)}</span>
          </div>
        )}
        {c.analysis?.summary && (
          <div className="call-insight">
            <div className="detail-section-title">
              <span>Summary</span>
              {c.analysis.outcome && <Badge tone={OUTCOME[c.analysis.outcome].tone}>{OUTCOME[c.analysis.outcome].label}</Badge>}
            </div>
            <p>{c.analysis.summary}</p>
            {(c.analysis.callback_time || Object.keys(c.analysis.fields ?? {}).length > 0) && (
              <dl className="kv insight-kv">
                {c.analysis.callback_time && <Row k="Call back" v={c.analysis.callback_time} />}
                {Object.entries(c.analysis.fields ?? {}).map(([k, v]) => (
                  <Row key={k} k={k.replace(/_/g, ' ')} v={v} />
                ))}
              </dl>
            )}
          </div>
        )}
        <div className="detail-section-title">
          <span>Transcript</span>
          <span className="small" style={{ textTransform: 'none', letterSpacing: 0, fontWeight: 500 }}>
            {c.transcript.filter((l) => l.role !== 'event').length} messages
          </span>
        </div>
        <div className="bubbles compact">
          {c.transcript.length === 0 && <p className="muted small">No transcript was recorded for this call.</p>}
          {c.transcript.map((l, i) => {
            const meta = l.role === 'event' ? '' : lineLanguage(l, isAdmin)
            return (
              <div key={i} className={`bubble ${l.role}`}>
                {l.role === 'event' ? publicText(l.text) : l.text}
                {meta && <span className="meta">{meta}</span>}
              </div>
            )
          })}
        </div>
      </section>

      <aside className="detail-side">
        <section>
          <div className="detail-section-title">Response time per turn</div>
          <LatencyBars turns={c.latency_turns} emptyText="No voice turns were measured for this call." />
        </section>
        {isAdmin && (
          <section>
            <div className="detail-section-title">Cost</div>
            {hasBreakdown ? (
              <dl className="kv cost-kv">
                {costRows.map(([label, detail, value]) => (
                  <CostRow key={label} label={label} detail={detail} value={value} />
                ))}
                <dt className="total">Total</dt>
                <dd className="total">{inr(c.cost_inr ?? 0, 2)}</dd>
              </dl>
            ) : (
              <p className="muted small">
                {inr(c.cost_inr ?? 0, 2)} estimated. A per-part breakdown is recorded for calls made after the pricing update.
              </p>
            )}
          </section>
        )}
        {isAdmin && (
          <section>
            <div className="detail-section-title">Usage</div>
            <dl className="kv">
              {usage.map(([k, v]) => (
                <Row key={k} k={k} v={v} />
              ))}
            </dl>
          </section>
        )}
        <section>
          <div className="detail-section-title">Call info</div>
          <dl className="kv">
            {info.map(([k, v]) => (
              <Row key={k} k={k} v={v} />
            ))}
          </dl>
        </section>
        <section>
          <div className="detail-section-title">Call ID</div>
          <CopyField value={c.id} />
        </section>
      </aside>
    </div>
  )
}

function CostRow({ label, detail, value }: { label: string; detail: string; value: number }) {
  return (
    <>
      <dt>
        {label}
        <span className="kv-detail">{detail}</span>
      </dt>
      <dd>{inr(value, 2)}</dd>
    </>
  )
}

function Row({ k, v }: { k: string; v: string }) {
  return (
    <>
      <dt>{k.trim()}</dt>
      <dd>{v}</dd>
    </>
  )
}
