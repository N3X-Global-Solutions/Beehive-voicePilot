/**
 * Test in this browser (VoicePilot 013 → 024), for real: tap Start call and talk to the draft agent
 * over WebRTC (the same Pipecat pipeline phone calls use), with a live transcript.
 */
import { PipecatClient, type TransportState } from '@pipecat-ai/client-js'
import { SmallWebRTCTransport } from '@pipecat-ai/small-webrtc-transport'
import { useEffect, useRef, useState } from 'react'
import type { Agent } from '@/lib/api'
import { Button, ErrorBlock } from '@/vp/components'
import type { TestRecord } from './model'
import { Ico, Orb } from './ui'
import s from './wizard.module.css'

type Line = { speaker: 'agent' | 'you'; text: string; seg?: Array<{ id: number | undefined; text: string }> }
type Phase = 'idle' | 'asking' | 'live' | 'ending'

const clock = (sec: number) => `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, '0')}`

export function BrowserTest({
  prepare,
  last,
  onFinished,
  startLabel = 'Start call',
  capSeconds,
}: {
  /** Saves the draft and returns the agent to call. */
  prepare: () => Promise<Agent>
  last: TestRecord | null
  onFinished: (r: { seconds: number; lines: number }) => void
  startLabel?: string
  capSeconds: number
}) {
  const clientRef = useRef<PipecatClient | null>(null)
  const audioRef = useRef<HTMLAudioElement>(null)
  const trRef = useRef<HTMLDivElement>(null)
  const [phase, setPhase] = useState<Phase>('idle')
  const [lines, setLines] = useState<Line[]>([])
  const [error, setError] = useState('')
  const [seconds, setSeconds] = useState(0)
  const secondsRef = useRef(0)
  const linesRef = useRef(0)
  const wasLive = useRef(false)

  useEffect(() => {
    if (phase !== 'live') return
    const started = Date.now() - secondsRef.current * 1000
    const id = window.setInterval(() => {
      secondsRef.current = Math.round((Date.now() - started) / 1000)
      setSeconds(secondsRef.current)
    }, 1000)
    return () => window.clearInterval(id)
  }, [phase])

  useEffect(() => {
    linesRef.current = lines.length
    trRef.current?.scrollTo?.({ top: trRef.current.scrollHeight })
  }, [lines])

  useEffect(() => () => void clientRef.current?.disconnect(), [])

  async function start() {
    setError('')
    setLines([])
    setSeconds(0)
    secondsRef.current = 0
    wasLive.current = false
    setPhase('asking')
    let agent: Agent
    try {
      agent = await prepare()
    } catch (e) {
      setPhase('idle')
      setError(`Couldn’t save the draft before the call. ${e instanceof Error ? e.message : ''}`)
      return
    }
    const client = new PipecatClient({
      transport: new SmallWebRTCTransport({ iceServers: [{ urls: 'stun:stun.l.google.com:19302' }] }),
      enableMic: true,
      enableCam: false,
      callbacks: {
        onTransportStateChanged: (st: TransportState) => {
          if (st === 'connected' || st === 'ready') {
            wasLive.current = true
            setPhase('live')
          }
        },
        onTrackStarted: (track, participant) => {
          if (track.kind !== 'audio' || participant?.local || !audioRef.current) return
          audioRef.current.srcObject = new MediaStream([track])
          void audioRef.current.play()
        },
        onUserTranscript: (data) => {
          if (data.final && data.text.trim()) setLines((l) => [...l, { speaker: 'you', text: data.text }])
        },
        onBotOutput: (data) => {
          if (!data.text?.trim()) return
          if (data.segment_id === undefined && data.spoken_status && data.spoken_status !== 'new') return
          const seg = { id: data.segment_id, text: data.text }
          setLines((l) => {
            const lastLine = l[l.length - 1]
            const base = lastLine?.speaker === 'agent' ? lastLine : { speaker: 'agent' as const, text: '', seg: [] }
            const segs = [...(base.seg ?? [])]
            const i = seg.id === undefined ? -1 : segs.findIndex((x) => x.id === seg.id)
            if (i >= 0) segs[i] = seg
            else segs.push(seg)
            const next = { speaker: 'agent' as const, seg: segs, text: segs.map((x) => x.text.trim()).join(' ') }
            return lastLine?.speaker === 'agent' ? [...l.slice(0, -1), next] : [...l, next]
          })
        },
        onServerMessage: (msg: { type: string } & Record<string, unknown>) => {
          if (msg.type === 'error') setError(String(msg.message))
        },
        onError: (m) => setError(typeof m.data === 'string' ? m.data : 'The call stopped with an error.'),
        onDisconnected: () => {
          setPhase('idle')
          if (wasLive.current) onFinished({ seconds: Math.max(1, secondsRef.current), lines: linesRef.current })
          wasLive.current = false
        },
      },
    })
    clientRef.current = client
    try {
      await client.connect({ webrtcRequestParams: { endpoint: `/api/agents/${agent.id}/offer` } })
    } catch (e) {
      setPhase('idle')
      const text = e instanceof Error ? e.message : String(e)
      setError(/permission|notallowed|denied/i.test(text) ? 'Allow the microphone to test here, then try again.' : `Couldn’t start the test call. ${text}`)
    }
  }

  async function end() {
    setPhase('ending')
    await clientRef.current?.disconnect()
  }

  const live = phase === 'live' || phase === 'ending'

  return (
    <div className={s.testBox}>
      <p className={s.srOnly} role="status">
        {phase === 'asking' ? 'Starting the test call…' : live ? 'Test call live. Talk like a customer would.' : ''}
      </p>
      <Orb large speaking={live} />
      {live ? (
        <p className={s.testPrompt}>
          Live now · {clock(seconds)} <span className={s.tip}>· up to {clock(capSeconds)}</span>
        </p>
      ) : (
        <p className={s.testPrompt}>{lines.length || last?.count ? 'Tap the mic to test again.' : 'Tap the mic and talk like a customer would. Use headphones.'}</p>
      )}
      {error && <ErrorBlock variant="form" message={error} />}
      <div className={s.tr} aria-live="polite" ref={trRef} style={{ maxHeight: 260, overflowY: 'auto' }}>
        <b className={s.trHead}>{live ? 'Live transcript' : lines.length ? 'Last test call' : last?.count ? lastTestLine(last) : 'Live transcript'}</b>
        {lines.length === 0 ? (
          <span className={s.tip}>{live ? 'Say hello. What you both say shows here.' : 'The transcript shows here once the call starts.'}</span>
        ) : (
          lines.map((l, i) => (
            <span key={i}>
              <b>{l.speaker === 'agent' ? 'Agent' : 'You'}:</b> {l.text}
            </span>
          ))
        )}
      </div>
      <audio ref={audioRef} autoPlay />
      {live ? (
        <Button variant="danger" busy={phase === 'ending'} busyLabel="Ending…" onClick={() => void end()}>
          <Ico name="phone" size={16} /> End call
        </Button>
      ) : (
        <Button variant="primary" busy={phase === 'asking'} busyLabel="Starting…" onClick={() => void start()}>
          <Ico name="mic" size={16} /> {last?.count || lines.length ? 'Test again' : startLabel}
        </Button>
      )}
    </div>
  )
}

export function lastTestLine(t: TestRecord): string {
  const when = t.last_at ? new Date(t.last_at).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }) : ''
  const dur = t.last_seconds ? clock(t.last_seconds) : ''
  return ['Last test', when, dur && `${dur} long`, `${t.count} ${t.count === 1 ? 'test' : 'tests'} so far`].filter(Boolean).join(' · ')
}
