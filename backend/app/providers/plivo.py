"""Plivo speech recognition (Mayna) and voice (Koyal text-to-speech), as Pipecat services.

Speech recognition: plivo.com/docs/models/speech-to-text/api/realtime
- wss://api.plivo.com/v1/Account/{auth_id}/STT/Realtime/ with HTTP Basic auth. All settings are
  query parameters; audio is raw 16-bit mono PCM in binary frames; control messages are JSON.
- There is no language detection: it is given the languages the caller may speak (up to 4), and
  labels each part of the text with the one it heard.
- {"type": "Finalize"} ends the phrase at once, which we send when local VAD decides the caller
  stopped. The answer is a "Results" message with from_finalize: true.
- Billed per second connected, so the whole call is billed.

Voice: plivo.com/docs/models/text-to-speech/api/batch
- POST https://api.plivo.com/v1/Account/{auth_id}/TTS/ with HTTP Basic auth (Auth ID and Auth
  Token), a JSON body, and raw 16-bit PCM back, streamed as it is generated.
- Errors are JSON: {"error": "...", "code": "voice_not_found", "number": 2080, "param": "voice_id"}.
  A full account is "insufficient_balance" (HTTP 400); 429/502/503 are retryable.
- Plivo bills characters: its launch price is per "minute", counted as 1,000 characters.

These are Plivo's AI models only. Clients' Plivo phone numbers are separate (app/telephony/), and
those use each client's own account; this uses the workspace account from .env.
"""

import asyncio
import base64
import json
from collections.abc import AsyncGenerator
from urllib.parse import quote, urlencode

import httpx
from loguru import logger
from websockets.exceptions import InvalidStatus
from websockets.protocol import State

from pipecat.frames.frames import (
    CancelFrame,
    EndFrame,
    ErrorFrame,
    Frame,
    InterimTranscriptionFrame,
    StartFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.settings import STTSettings, TTSSettings
from pipecat.services.stt_service import WebsocketSTTService
from pipecat.services.tts_service import TTSService
from pipecat.utils.time import time_now_iso8601

from app.core import config
from app.providers.catalog import LANGUAGES, PLIVO_STT_MAX_LANGUAGES, PLIVO_STT_MODEL, PLIVO_TTS_MODEL, find_voice
from app.providers.navana import _pcm_chunks

API = "https://api.plivo.com/v1/Account"
STT_API = "wss://api.plivo.com/v1/Account"
PACE_RANGE = (0.7, 1.2)  # Plivo rejects other values
_RETRYABLE = {429, 502, 503}
# Errors that every later sentence would hit too (bad voice, unsupported setting). Their text
# says "validation error", which makes the call runtime end the call instead of going silent.
_CONFIG_ERRORS = {"voice_not_found", "model_not_found", "language_not_supported", "unsupported_format", "invalid_request"}


# ---------------------------------------------------------------- speech recognition

KEYTERM_WORDS = 100  # Plivo refuses the connection above this many words in all
_KEYTERM_URL_BYTES = 8_000  # they travel in the URL, which Plivo caps at 16 KiB
_CONNECT_TIMEOUT = 4.0
_CONNECT_RETRY_WAITS = (0.3, 1.0)  # a busy service or a network blip, before giving up on the call
_PREROLL_SECS = 1.0  # audio kept while nobody is speaking, for a reconnect
_REPLAY_SECS = 10.0  # most of the caller's unfinished sentence sent again after a reconnect
# Errors a new connection would hit again: the call ends instead of going on without hearing.
_STT_PERMANENT = {"unauthorized", "forbidden", "insufficient_balance", "usage_limit_exceeded", "not_found"}
_APP_LANGUAGE = {code.split("-")[0]: code for code in LANGUAGES}  # "ta" -> "ta-IN"


def limit_keyterms(words: list[str] | None) -> list[str]:
    """The important words that fit Plivo's limits, in order; a phrase counts as its words."""
    kept: list[str] = []
    count = size = 0
    for word in words or []:
        term = " ".join(word.replace(",", " ").split())
        if not term:
            continue
        n, length = len(term.split()), len(quote(term)) + 3  # + an encoded comma
        if count + n > KEYTERM_WORDS or size + length > _KEYTERM_URL_BYTES:
            continue
        kept.append(term)
        count, size = count + n, size + length
    if words and len(kept) < len(words):
        logger.warning(f"Plivo speech recognition: using {len(kept)} of {len(words)} important words (limit {KEYTERM_WORDS} words)")
    return kept


def heard_language(alternative: dict) -> str | None:
    """The app's code for the language of a transcript, e.g. "ta-IN". Indian-language sentences are
    full of English words, so one counts as Indian from a third of the text; a stray word doesn't."""
    letters: dict[str, int] = {}
    for span in alternative.get("language_spans") or []:
        code = _APP_LANGUAGE.get(str(span.get("language") or ""))
        if code:
            letters[code] = letters.get(code, 0) + len(span.get("transcript") or "")
    if not letters:
        codes = [_APP_LANGUAGE[c] for c in alternative.get("languages") or [] if c in _APP_LANGUAGE]
        letters = {c: 1 for c in codes}
    indian = {c: n for c, n in letters.items() if c != "en-IN"}
    pool = indian if sum(indian.values()) * 3 >= sum(letters.values()) else letters
    return max(pool, key=pool.__getitem__) if pool else None


def _refusal(e: Exception) -> tuple[str, str, bool]:
    """(error code, readable reason, worth retrying) for a connection that didn't open."""
    if not isinstance(e, InvalidStatus):
        return "", str(e) or type(e).__name__, True  # network trouble or a timeout
    status = e.response.status_code
    code, reason = "", bytes(e.response.body or b"").decode(errors="replace")[:200]
    try:
        data = json.loads(e.response.body or b"")
        code, reason = str(data.get("code") or ""), str(data.get("error") or reason)
    except (ValueError, AttributeError):
        pass
    retry = code not in _STT_PERMANENT and (status in (408, 429) or status >= 500)
    return code, f"HTTP {status} {code}: {reason}", retry


class PlivoSTTService(WebsocketSTTService):
    """Streaming Mayna STT. Local VAD ends the turn; Plivo's own endpointing is off, so each turn
    comes back as one final transcript.

    Audio is kept until its final transcript arrives. If the connection drops mid-sentence, the new
    one gets that audio again, so the caller's words aren't lost.
    """

    def __init__(self, *, languages: list[str], sample_rate: int, keyterms: list[str] | None = None, **kwargs):
        if not 1 <= len(languages) <= PLIVO_STT_MAX_LANGUAGES:
            raise ValueError(f"Plivo speech recognition takes 1 to {PLIVO_STT_MAX_LANGUAGES} languages, got {len(languages)}")
        kwargs.setdefault("ttfs_p99_latency", 0.9)  # end of speech -> transcript, our pause included
        # With no audio Plivo closes the stream after ~10 s; its KeepAlive also pauses billing.
        kwargs.setdefault("keepalive_timeout", 4.0)
        kwargs.setdefault("keepalive_interval", 1.0)
        kwargs.setdefault("reconnect_backoff_min_wait", 1.0)
        super().__init__(
            sample_rate=sample_rate,
            settings=STTSettings(model=PLIVO_STT_MODEL, language=languages[0]),
            **kwargs,
        )
        self._languages = [code.split("-")[0] for code in languages]
        self._keyterms = limit_keyterms(keyterms)
        self._receive_task = None
        self._ready = False
        self._unheard = bytearray()  # audio with no final transcript yet
        self._finalizing = False  # Finalize sent, answer not here yet

    def can_generate_metrics(self) -> bool:
        return True

    def _url(self) -> str:
        params = {
            "model": PLIVO_STT_MODEL,
            "encoding": "linear16",
            "sample_rate": self.sample_rate,
            "interim_results": "true",
            "endpointing": "false",
        }
        if len(self._languages) == 1:
            params["language"] = self._languages[0]
        else:
            params["language"] = "multi"
            params["mayna_languages"] = ",".join(self._languages)
        if self._keyterms:
            params["keyterm"] = ",".join(self._keyterms)
        return f"{STT_API}/{config.PLIVO_AUTH_ID}/STT/Realtime/?{urlencode(params)}"

    # -- pipeline ---------------------------------------------------------

    async def start(self, frame: StartFrame):
        await super().start(frame)
        await self._connect()

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, VADUserStoppedSpeakingFrame):
            self._finalizing = True
            if self._ready:  # otherwise it is sent once the connection is back
                await self._send(json.dumps({"type": "Finalize"}))

    async def run_stt(self, audio: bytes) -> AsyncGenerator[Frame | None, None]:
        self._unheard.extend(audio)
        if self._ready:
            await self._send(audio)
            self._trim_unheard()
        yield None

    def _trim_unheard(self):
        secs = _REPLAY_SECS if self._user_speaking or self._finalizing else _PREROLL_SECS
        excess = len(self._unheard) - int(self.sample_rate * 2 * secs)
        if excess > 0:
            del self._unheard[: excess + excess % 2]  # keep whole 16-bit samples

    async def _send(self, message: bytes | str):
        if self._websocket and self._websocket.state is State.OPEN:
            try:
                await self._websocket.send(message)
            except Exception as e:  # the receive loop notices the drop and reconnects
                logger.warning(f"{self}: send failed: {e}")

    async def _send_keepalive(self, silence: bytes):
        await self._send(json.dumps({"type": "KeepAlive"}))

    # -- connection -------------------------------------------------------

    async def _connect(self):
        await self._connect_websocket()
        await super()._connect()
        if self._websocket and not self._receive_task:
            self._receive_task = self.create_task(self._receive_task_handler(self._report_error))

    async def _disconnect(self):
        await super()._disconnect()
        if self._receive_task:
            await self.cancel_task(self._receive_task)
            self._receive_task = None
        await self._disconnect_websocket()

    async def _connect_websocket(self):
        if self._websocket and self._websocket.state is State.OPEN:
            return
        self._ready = False
        login = base64.b64encode(f"{config.PLIVO_AUTH_ID}:{config.PLIVO_AUTH_TOKEN}".encode()).decode()
        for wait in (*_CONNECT_RETRY_WAITS, None):
            try:
                self._websocket = await self._websocket_connect(
                    self._url(), additional_headers={"Authorization": f"Basic {login}"}, open_timeout=_CONNECT_TIMEOUT
                )
                break
            except Exception as e:
                self._websocket = None
                code, reason, retry = _refusal(e)
                if retry and wait is not None:
                    logger.warning(f"{self}: connection didn't open ({reason}), trying again")
                    await asyncio.sleep(wait)
                    continue
                # "connection failed" makes the call runtime end the call instead of going on deaf.
                await self._report_error(
                    ErrorFrame(f"Speech recognition connection failed: {reason}", exception=e),
                    force_treat_as_permanent=not retry,
                )
                return
        await self._replay()
        await self._call_event_handler("on_connected")

    async def _replay(self):
        """Send the audio Plivo hasn't transcribed (after a drop), then go live. More can arrive
        meanwhile; the last check and going live happen without a pause, so the order holds."""
        self._trim_unheard()
        chunk = int(self.sample_rate * 2 * 0.1) & ~1  # 100 ms
        sent = 0
        while sent < len(self._unheard):
            part = bytes(self._unheard[sent : sent + chunk])
            sent += len(part)
            await self._send(part)
        self._ready = True
        if self._finalizing:
            await self._send(json.dumps({"type": "Finalize"}))

    async def _disconnect_websocket(self):
        self._ready = False
        try:
            if self._websocket and self._websocket.state is State.OPEN:
                await self._websocket.close()
        except Exception as e:
            logger.debug(f"{self}: error closing websocket: {e}")
        finally:
            self._websocket = None
            await self._call_event_handler("on_disconnected")

    # -- results ----------------------------------------------------------

    async def _receive_messages(self):
        if self._websocket is None:
            raise ConnectionError("Websocket not connected")
        try:
            async for message in self._websocket:
                if isinstance(message, bytes):
                    continue
                try:
                    data = json.loads(message)
                except json.JSONDecodeError:
                    continue
                if not isinstance(data, dict):
                    continue
                if data.get("type") == "Results":
                    await self._on_results(data)
                elif str(data.get("type")).lower() == "error":
                    await self._on_error(data)
        finally:
            self._ready = False  # keep audio for the next connection from here on

    async def _on_results(self, data: dict):
        alternatives = (data.get("channel") or {}).get("alternatives") or [{}]
        text = (alternatives[0].get("transcript") or "").strip()
        if not any(ch.isalnum() for ch in text):  # nothing, or a lone full stop
            text = ""
        language = heard_language(alternatives[0])
        if not data.get("is_final"):
            if text:
                await self.push_frame(InterimTranscriptionFrame(text, self._user_id, time_now_iso8601(), language, result=data))
            return
        answered = bool(data.get("from_finalize"))
        if answered:
            self._finalizing = False
        self._unheard.clear()
        if text:
            await self.emit_stt_usage_metrics()
            # Finalized: nothing more is coming for this turn, so the agent can reply at once.
            done = answered and not self._user_speaking
            await self.push_frame(TranscriptionFrame(text, self._user_id, time_now_iso8601(), language, result=data, finalized=done))

    async def _on_error(self, data: dict):
        code = str(data.get("code") or "")
        reason = f"{code}: {data.get('message') or data.get('error') or ''}"
        if code in _STT_PERMANENT:
            await self._report_error(ErrorFrame(f"Speech recognition connection failed: {reason}"), force_treat_as_permanent=True)
        else:  # Plivo closes the stream after an error; the receive loop opens a new one
            logger.warning(f"{self}: Plivo error {reason}")


# ---------------------------------------------------------------- voice


def tts_url() -> str:
    return f"{API}/{config.PLIVO_AUTH_ID}/TTS/"


def error_text(status: int, body: bytes) -> str:
    """Plivo's own reason, worded so bot.on_pipeline_error knows whether retrying can help."""
    code, reason = "", body.decode(errors="replace")[:300]
    try:
        data = json.loads(body)
        code, reason = str(data.get("code") or ""), str(data.get("error") or reason)
    except (ValueError, AttributeError):
        pass
    kind = "validation error" if code in _CONFIG_ERRORS else "error"
    detail = f"{code}: {reason}" if code else reason
    return f"Voice provider {kind} {status} ({detail})"


class PlivoTTSService(TTSService):
    """Koyal TTS over HTTP, one request per sentence, audio streamed as it downloads."""

    def __init__(self, *, voice: str, language: str, auto_detect: bool, pace: float, sample_rate: int, **kwargs):
        entry = find_voice("plivo", voice)
        if entry is None:
            raise ValueError(f"Unknown voice {voice!r}")
        super().__init__(
            sample_rate=sample_rate,
            push_stop_frames=True,
            push_start_frame=True,
            settings=TTSSettings(model=PLIVO_TTS_MODEL, voice=voice, language=language),
            **kwargs,
        )
        # Following the caller's language: let Plivo read each sentence in the language it is
        # written in. Otherwise the voice's own language code (en-IN, hi, ta...).
        self._auto = auto_detect
        self._language = "auto" if auto_detect else entry["api_language"]
        self._pace = round(max(PACE_RANGE[0], min(PACE_RANGE[1], pace)), 2)
        self._client: httpx.AsyncClient | None = None

    def can_generate_metrics(self) -> bool:
        return True

    async def _update_settings(self, delta: TTSSettings) -> dict:
        """Following the caller's language: each Koyal voice speaks one language, so a switch changes
        the voice to one for the new language (the language itself stays "auto")."""
        changed = await super()._update_settings(delta)
        if "voice" in changed:
            entry = find_voice("plivo", str(self._settings.voice))
            if entry is None:
                logger.warning(f"{self}: unknown voice {self._settings.voice!r}, keeping the previous one")
                self._settings.voice = changed["voice"]
            elif not self._auto:
                self._language = entry["api_language"]
        return changed

    async def stop(self, frame: EndFrame):
        await super().stop(frame)
        await self._close()

    async def cancel(self, frame: CancelFrame):
        await super().cancel(frame)
        await self._close()

    async def _close(self):
        if self._client:
            await self._client.aclose()
            self._client = None

    async def run_tts(self, text: str, context_id: str) -> AsyncGenerator[Frame | None, None]:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=5.0))
        payload = {
            "voice_id": self._settings.voice,
            "text": text,
            "model_id": PLIVO_TTS_MODEL,
            "language": self._language,
            "pace": self._pace,
            "output_format": {"container": "raw", "encoding": "pcm_s16le", "sample_rate": self.sample_rate},
        }
        auth = (config.PLIVO_AUTH_ID, config.PLIVO_AUTH_TOKEN)
        feed = _pcm_chunks()
        try:
            for attempt in range(2):  # one retry when Plivo is busy (it sends Retry-After: 1)
                async with self._client.stream("POST", tts_url(), json=payload, auth=auth) as resp:
                    if resp.status_code in _RETRYABLE and attempt == 0:
                        await resp.aread()
                        await asyncio.sleep(min(float(resp.headers.get("retry-after") or 1), 1.0))
                        continue
                    if resp.status_code != 200:
                        body = await resp.aread()
                        if b"empty_text" in body:  # e.g. a sentence that was only punctuation
                            logger.debug(f"{self}: nothing to say in {text!r}")
                            return
                        yield ErrorFrame(error=error_text(resp.status_code, body))
                        return
                    await self.start_tts_usage_metrics(text)
                    async for chunk in resp.aiter_bytes(4096):
                        pcm = feed(chunk)
                        if pcm:
                            yield TTSAudioRawFrame(audio=pcm, sample_rate=self.sample_rate, num_channels=1, context_id=context_id)
                    return
        except Exception as e:
            yield ErrorFrame(error=f"Voice generation failed: {e}", exception=e)
