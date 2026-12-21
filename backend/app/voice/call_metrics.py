"""Per-call latency + usage metering.

Latency per turn = time from the user's end of speech, as decided by Sarvam's
server-side VAD (ProposedUserStoppedSpeakingFrame), to the moment our transport
starts sending agent audio. It includes final transcription, LLM and TTS time. It
does not include the VAD silence window before Sarvam declares end of speech, nor
the network/telephony leg back to the caller.
"""

import math
import statistics
import time
from collections.abc import Awaitable, Callable

from loguru import logger

from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    LLMTextFrame,
    MetricsFrame,
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
    TTSTextFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.metrics.metrics import (
    LLMUsageMetricsData,
    STTUsageMetricsData,
    TTFBMetricsData,
    TTSUsageMetricsData,
)
from pipecat.observers.base_observer import BaseObserver, FramePushed

from app.core import config
from app.providers.catalog import CallPricing, call_pricing
from app.voice.language import Turn, normalise_code

ServerMessageSender = Callable[[dict], Awaitable[None]]


def _service_kind(processor: str) -> str | None:
    name = processor.lower()
    for kind in ("stt", "llm", "tts"):
        if kind in name:
            return kind
    return None


class CallMetricsObserver(BaseObserver):
    def __init__(
        self,
        send: ServerMessageSender | None = None,
        pause_ms: int | None = None,
        channel: str = "browser",
        pricing: CallPricing | None = None,
        telephony_rate: tuple[float, int] | None = None,
    ):
        super().__init__(observe_every_push=False)
        self._send = send
        # Rates of the providers this call uses.
        self.pricing = pricing or call_pricing("sarvam", "sarvam", "sarvam")
        # Phone channels (exotel/twilio/plivo) add a per-minute line cost; browser calls don't.
        # A client's own number can carry its own rate (INR per minute, pulse seconds).
        self.channel = channel
        self.telephony_rate = telephony_rate
        self.ended_at: float | None = None
        # Configured silence the caller must leave before their turn ends (None = unknown
        # provider default). Shown next to each turn: it is waited before the clock starts.
        self._pause_ms = pause_ms
        self.started_at = time.time()

        # Usage
        self.stt_seconds = 0.0
        self.tts_chars = 0
        self.llm_prompt_tokens = 0
        self.llm_cached_tokens = 0
        self.llm_completion_tokens = 0

        # Transcript
        self.transcript: list[dict] = []
        self._bot_text: list[str] = []
        # When the agent's current line started: the line is only written once the caller speaks next,
        # and stamping it then gave every agent line the time of the caller's reply.
        self._bot_text_at: float | None = None
        # Following the caller's language: the voice's language and voice id now (set by the call),
        # noted on each agent line; notes about a reply, added after its line.
        self.reply_voice: Callable[[], tuple[str, str | None]] | None = None
        self._bot_voice: tuple[str, str | None] | None = None
        self._notes: list[str] = []
        self.end_reason: str | None = None  # saved as the last transcript line

        # Latency
        self.turns: list[dict] = []
        self._pending: dict | None = None
        self._connected_at: float | None = None
        self.greeting_ms: int | None = None

    # -- cost -------------------------------------------------------------

    def line_seconds(self) -> float:
        """How long the phone line has been connected (from when the call's audio started)."""
        start = self._connected_at if self._connected_at is not None else self.started_at
        return max((self.ended_at or time.time()) - start, 0.0)

    def stt_billed_seconds(self) -> float:
        """Speech recognition seconds the provider bills: speech sent, or the whole connected call."""
        if self.pricing.stt_billing == "connected":
            return self.line_seconds()
        return self.stt_seconds

    def cost_breakdown(self) -> dict:
        """Cost in INR per part: speech recognition, voice, AI model and phone line."""
        p = self.pricing
        uncached = max(self.llm_prompt_tokens - self.llm_cached_tokens, 0)
        rate, pulse = self.telephony_rate or config.telephony_rate(self.channel)
        billed_secs = math.ceil(self.line_seconds() / pulse) * pulse if rate and pulse else 0
        return {
            "stt": round(self.stt_billed_seconds() / 60 * p.stt_per_min, 4),
            "tts": round(self.tts_chars / 1000 * p.tts_per_1k_chars, 4),
            "llm": round(
                uncached / 1e6 * p.llm_input_per_1m
                + self.llm_cached_tokens / 1e6 * p.llm_cached_per_1m
                + self.llm_completion_tokens / 1e6 * p.llm_output_per_1m,
                4,
            ),
            "telephony": round(billed_secs / 60 * rate, 4),
            "telephony_billed_secs": billed_secs,
            # The rates used, so old calls keep their cost explanation if prices change later.
            "rates": {
                "stt_per_min": p.stt_per_min,
                "stt_billing": p.stt_billing,
                "tts_per_1k_chars": p.tts_per_1k_chars,
                "llm_input_per_1m": p.llm_input_per_1m,
                "llm_output_per_1m": p.llm_output_per_1m,
            },
        }

    def ai_cost_inr(self) -> float:
        """Voice AI provider cost only (what the per-call credit cap protects)."""
        b = self.cost_breakdown()
        return round(b["stt"] + b["tts"] + b["llm"], 4)

    def cost_inr(self) -> float:
        """Total cost of the call: voice AI plus the phone line."""
        return round(self.ai_cost_inr() + self.cost_breakdown()["telephony"], 4)

    def usage(self) -> dict:
        return {
            "stt_seconds": round(self.stt_billed_seconds(), 2),
            "tts_chars": self.tts_chars,
            "llm_prompt_tokens": self.llm_prompt_tokens,
            "llm_cached_tokens": self.llm_cached_tokens,
            "llm_completion_tokens": self.llm_completion_tokens,
            "cost_inr": self.cost_inr(),
            "cost_breakdown": self.cost_breakdown(),
        }

    def latency_summary(self) -> dict:
        totals = [t["total_ms"] for t in self.turns]
        if not totals:
            return {"turns": 0, "avg_ms": None, "p50_ms": None, "p95_ms": None, "max_ms": None}
        ordered = sorted(totals)
        p95_index = max(0, round(0.95 * (len(ordered) - 1)))
        return {
            "turns": len(totals),
            "avg_ms": round(statistics.fmean(totals)),
            "p50_ms": round(statistics.median(totals)),
            "p95_ms": round(ordered[p95_index]),
            "max_ms": round(ordered[-1]),
        }

    # -- frames -----------------------------------------------------------

    async def on_push_frame(self, data: FramePushed):
        frame = data.frame
        now = time.time()

        if isinstance(
            frame, (ProposedUserStartedSpeakingFrame, VADUserStartedSpeakingFrame, UserStartedSpeakingFrame)
        ):
            self._pending = None
        elif isinstance(frame, (ProposedUserStoppedSpeakingFrame, VADUserStoppedSpeakingFrame)):
            # Sarvam's VAD (sarvam mode) or local Silero (fast mode) decided the turn ended.
            self._pending = {"user_stopped_at": now, "ttfb": {}}
        elif isinstance(frame, UserStoppedSpeakingFrame):
            # Fallback anchor when the STT does not propose turn boundaries.
            if self._pending is None:
                self._pending = {"user_stopped_at": now, "ttfb": {}}
        elif isinstance(frame, TranscriptionFrame):
            self._flush_bot_text()
            line = {"role": "user", "text": frame.text, "at": now}
            if frame.language and (heard := normalise_code(str(frame.language))):
                line["stt_language"] = heard  # what speech recognition labelled it, kept for debugging
            self.transcript.append(line)
            if self._pending is not None:
                self._pending.setdefault("transcript_ms", (now - self._pending["user_stopped_at"]) * 1000)
        elif isinstance(frame, LLMTextFrame):
            if self._pending is not None:
                self._pending.setdefault("llm_first_text_ms", (now - self._pending["user_stopped_at"]) * 1000)
        elif isinstance(frame, TTSTextFrame):
            if not self._bot_text:
                self._bot_text_at = now
                if self.reply_voice:
                    self._bot_voice = self.reply_voice()
            self._bot_text.append(frame.text)
        elif isinstance(frame, TTSAudioRawFrame):
            if self._pending is not None:
                self._pending.setdefault("tts_first_audio_ms", (now - self._pending["user_stopped_at"]) * 1000)
        elif isinstance(frame, BotStartedSpeakingFrame):
            await self._close_turn(now)
        elif isinstance(frame, MetricsFrame):
            await self._on_metrics(frame)

    async def _on_metrics(self, frame: MetricsFrame):
        changed = False
        for item in frame.data:
            if isinstance(item, TTFBMetricsData) and self._pending is not None and item.value:
                kind = _service_kind(item.processor)
                if kind:
                    self._pending["ttfb"][kind] = round(item.value * 1000)
            elif isinstance(item, LLMUsageMetricsData):
                usage = item.value
                self.llm_prompt_tokens += usage.prompt_tokens or 0
                self.llm_cached_tokens += usage.cache_read_input_tokens or 0
                self.llm_completion_tokens += usage.completion_tokens or 0
                changed = True
            elif isinstance(item, TTSUsageMetricsData):
                self.tts_chars += item.value or 0
                changed = True
            elif isinstance(item, STTUsageMetricsData):
                self.stt_seconds += item.value.audio_seconds or 0
                changed = True
        if changed:
            await self._emit({"type": "usage", **self.usage()})

    def mark_connected(self) -> None:
        self._connected_at = time.time()

    async def _close_turn(self, now: float):
        if self.greeting_ms is None and self._connected_at is not None and not self.turns:
            self.greeting_ms = round((now - self._connected_at) * 1000)
            await self._emit({"type": "greeting_latency", "greeting_ms": self.greeting_ms})
        if self._pending is None:
            return
        turn = self._pending
        self._pending = None
        total_ms = (now - turn["user_stopped_at"]) * 1000
        record = {
            "turn": len(self.turns) + 1,
            "total_ms": round(total_ms),
            "transcript_ms": _round(turn.get("transcript_ms")),
            "llm_first_text_ms": _round(turn.get("llm_first_text_ms")),
            "tts_first_audio_ms": _round(turn.get("tts_first_audio_ms")),
            "ttfb_ms": turn["ttfb"],
            "pause_ms": self._pause_ms,
        }
        self.turns.append(record)
        logger.info(f"Turn latency: {record}")
        await self._emit({"type": "latency", **record, "summary": self.latency_summary()})

    def _flush_bot_text(self):
        if self._bot_text:
            text = " ".join(t.strip() for t in self._bot_text if t.strip())
            if text:
                line = {"role": "agent", "text": text, "at": self._bot_text_at or time.time()}
                if self._bot_voice:
                    line["language"], line["voice"] = self._bot_voice
                self.transcript.append(line)
            self._bot_text = []
            self._bot_text_at = None
            self._bot_voice = None
        for note in self._notes:
            self.transcript.append({"role": "event", "text": note, "at": time.time()})
        self._notes = []

    def label_caller_turn(self, turn: Turn) -> None:
        """Following the caller's language: what one caller turn was heard as and what it decided,
        on its lines (the lines since the agent last spoke)."""
        for line in reversed(self.transcript):
            if line["role"] != "user" or "language" in line:
                break
            line["language"] = turn.language
            if turn.heard:
                line["heard"] = turn.heard
            line["reason"] = turn.why or turn.reason

    def add_note(self, text: str) -> None:
        """A note about the reply being spoken now, added after its line."""
        self._notes.append(text)

    def add_event(self, text: str) -> None:
        """A note in the transcript (not speech), e.g. why the call ended."""
        self._flush_bot_text()
        self.transcript.append({"role": "event", "text": text, "at": time.time()})

    def finish(self) -> None:
        self.ended_at = self.ended_at or time.time()
        self._flush_bot_text()
        if self.end_reason:
            self.transcript.append({"role": "event", "text": self.end_reason, "at": time.time()})

    async def _emit(self, payload: dict):
        if self._send:
            try:
                await self._send(payload)
            except Exception as e:  # never let UI updates break the call
                logger.debug(f"Could not send metrics to client: {e}")


def _round(value: float | None) -> int | None:
    return None if value is None else round(value)
