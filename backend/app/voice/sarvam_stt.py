"""Sarvam realtime speech recognition that hears each caller turn's language afresh.

In auto-detect mode Sarvam detects the language once and keeps it for the whole connection (its
"sticky language"). A call that opened in Kannada then came back in Kannada letters, or even as
Kannada words, when the caller moved to Hindi: "Toh 40,000 mein kya ho sakta hai?" arrived as
"ತೋ 40,000ರಲ್ಲಿ ಏನು ಆಗಬಹುದು?", which no text processing can turn back into Hindi.

After each final transcript this sends {"event": "config.update", "language_code": "auto"} on the
same socket, which re-arms Sarvam's language detection from the next utterance. It costs nothing
(Sarvam bills audio seconds) and changes no other setting. Agents with a fixed language never send
it. If Sarvam ever rejects it, resets stop for the rest of the call and the call carries on: the
rejection isn't reported as an error, because the pipeline ends calls on speech service errors.
"""

import json
from typing import Any

from loguru import logger
from pipecat.services.sarvam.stt import SarvamRealtimeSTTService

from app.voice.stt_preroll import PrerollSarvamRealtimeSTTService

_RESET = {"event": "config.update", "language_code": "auto"}


def _is_config_error(message: dict[str, Any]) -> bool:
    """Sarvam's answer to a config.update it won't take (an "invalid_config" error)."""
    text = json.dumps(message, ensure_ascii=False).lower()
    return "invalid_config" in text or "config.update" in text or "language_code" in text


class LanguageResetMixin:
    """Mixed into a Sarvam realtime STT service: re-arm language detection after every final."""

    _language_resets = True  # off for the rest of the call once Sarvam rejects one
    _reset_sent = False  # a reset is out and not yet known to be accepted

    async def _handle_final_transcript(self, message: dict[str, Any]):
        await super()._handle_final_transcript(message)
        await self._reset_language()

    async def _reset_language(self):
        if not self._language_resets or self._language_code() != "auto":
            return
        try:
            self._reset_sent = await self._send_json(_RESET) or self._reset_sent
        except Exception as e:  # the socket closed under us: the base class reconnects
            logger.debug(f"{self} language reset not sent: {e}")

    async def _handle_error(self, message: dict[str, Any]):
        if self._reset_sent and _is_config_error(message):
            self._language_resets = False
            self._reset_sent = False
            logger.warning(f"{self} Sarvam rejected the language reset; not resetting again on this call: {message}")
            return
        await super()._handle_error(message)

    async def _handle_message(self, message: dict[str, Any]):
        if message.get("event") == "config.updated":
            self._reset_sent = False  # accepted
        await super()._handle_message(message)


class SarvamAutoLanguageSTTService(LanguageResetMixin, SarvamRealtimeSTTService):
    """Sarvam realtime STT with server-side turns, hearing each turn's language afresh."""


class PrerollSarvamAutoLanguageSTTService(LanguageResetMixin, PrerollSarvamRealtimeSTTService):
    """Sarvam realtime STT with local turns and pre-roll, hearing each turn's language afresh."""
