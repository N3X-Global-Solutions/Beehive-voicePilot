"""Following the caller's language on a live call (the agent's "Follow the caller's language").

    stt -> LanguageHints -> user aggregator -> LanguageFollower -> llm (ReplyLanguageNote) -> tts

- LanguageHints notes the language speech recognition reported for each final transcript
  (Sarvam reports one), used to tell Hindi from Marathi.
- LanguageFollower sees each caller turn as the AI model will (the aggregated turn, after
  muting), lets the LanguageTracker decide the reply language and, when it changes, switches
  the voice (language and speaker) and, for Navana, the speech recognition model. The voice's
  update travels down the pipeline ahead of the reply, so the reply is spoken with the new voice.
- ReplyLanguageNote, mixed into the LLM service, adds the tracker's note ("reply in English") to
  the caller's latest message in each request, without changing the stored conversation.
- Phrases keeps the agent's fixed lines (goodbye, "are you still there?", "sorry, say that
  again?") in the call's current language, translated in the background on the first switch.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from loguru import logger
from pipecat.frames.frames import (
    Frame,
    LLMContextFrame,
    STTUpdateSettingsFrame,
    TranscriptionFrame,
    TTSUpdateSettingsFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.settings import STTSettings, TTSSettings

from app.voice.language import LanguageTracker, Turn, with_note


@dataclass
class LanguagePlan:
    """What following the caller's language can switch on this call."""

    languages: list[str]  # the languages both speech providers support for this agent
    voices: dict[str, str]  # language -> voice id to speak it with
    # Navana: the speech recognition model to use once the caller speaks a language, given the
    # model in use. None for providers that detect the language themselves.
    stt_model: Callable[[str, str], str] | None = None
    initial_stt_model: str | None = None


class ReplyLanguageNote:
    """Mixed into an OpenAI-style LLM service: every request carries the tracker's note on the
    caller's latest message (see app.voice.language.with_note)."""

    _reply_note: Callable[[], str | None] | None = None

    def set_reply_note(self, note: Callable[[], str | None] | None) -> None:
        self._reply_note = note

    def build_chat_completion_params(self, params_from_context):
        params = super().build_chat_completion_params(params_from_context)
        note = self._reply_note() if self._reply_note else None
        if note and params.get("messages"):
            params["messages"] = with_note(params["messages"], note)
        return params


class LanguageHints(FrameProcessor):
    """Before the user aggregator: remembers the language speech recognition reported last."""

    def __init__(self):
        super().__init__()
        self.stt_language: str | None = None

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame) and frame.language:
            self.stt_language = str(frame.language)
        await self.push_frame(frame, direction)


def _last_caller_message(messages: list) -> tuple[int, str] | None:
    for i in range(len(messages) - 1, -1, -1):
        message = messages[i]
        if not isinstance(message, dict) or message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, list):
            content = " ".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
        return (i, content) if isinstance(content, str) and content.strip() else None
    return None


class LanguageFollower(FrameProcessor):
    """After the user aggregator: decides the reply language for each new caller turn and switches
    the voice (and Navana's speech model) before the AI model's reply is spoken."""

    def __init__(
        self,
        tracker: LanguageTracker,
        plan: LanguagePlan,
        *,
        hints: LanguageHints | None = None,
        on_switch: Callable[[Turn, str], Awaitable[None] | None] | None = None,
    ):
        super().__init__()
        self._tracker = tracker
        self._plan = plan
        self._hints = hints
        self._on_switch = on_switch
        self._seen: tuple[int, str] | None = None
        self._stt_model = plan.initial_stt_model

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, LLMContextFrame) and direction == FrameDirection.DOWNSTREAM:
            await self._observe(frame.context.get_messages())
        await self.push_frame(frame, direction)

    async def _observe(self, messages: list):
        latest = _last_caller_message(messages)
        # The same turn comes back after a tool call; only a new caller turn is decided.
        if latest is None or latest == self._seen:
            return
        self._seen = latest
        turn = self._tracker.observe(latest[1], self._hints.stt_language if self._hints else None)
        if not turn.switched:
            return
        language = turn.language
        voice = self._plan.voices.get(language)
        logger.info(f"Language -> {language} ({turn.reason}); voice {voice}")
        # Down the pipeline ahead of this context frame, so the TTS has switched before the reply.
        await self.push_frame(TTSUpdateSettingsFrame(delta=TTSSettings(language=language, voice=voice)))
        if self._plan.stt_model and self._stt_model:
            model = self._plan.stt_model(language, self._stt_model)
            if model != self._stt_model:
                self._stt_model = model
                await self.push_frame(
                    STTUpdateSettingsFrame(delta=STTSettings(model=model, language=language)), FrameDirection.UPSTREAM
                )
        if self._on_switch:
            result = self._on_switch(turn, self._tracker.describe(turn))
            if asyncio.iscoroutine(result):
                await result


@dataclass
class Phrases:
    """The agent's fixed lines in the call's current language. A line is translated the first time
    the call switches to a language (in the background, one small AI request); until then, and if
    translating fails, the agent's own wording is used."""

    base: dict[str, str]  # key -> the agent's wording, in its main language
    primary: str
    translate: Callable[[str, dict[str, str]], Awaitable[dict[str, str]]]
    language: str = ""
    _by_language: dict[str, dict[str, str]] = field(default_factory=dict)
    _tasks: dict[str, asyncio.Task] = field(default_factory=dict)

    def __post_init__(self):
        self.language = self.language or self.primary
        self._by_language[self.primary] = dict(self.base)

    def switch(self, language: str) -> None:
        self.language = language
        if language in self._by_language or language in self._tasks:
            return
        self._tasks[language] = asyncio.create_task(self._translate(language))

    async def _translate(self, language: str):
        try:
            texts = await self.translate(language, self.base)
            self._by_language[language] = {k: (texts.get(k) or v) for k, v in self.base.items()}
        except Exception as e:
            logger.warning(f"Couldn't translate the agent's call messages to {language}: {e}")

    def get(self, key: str) -> str:
        return self._by_language.get(self.language, self.base).get(key) or self.base[key]

    def cancel(self) -> None:
        for task in self._tasks.values():
            task.cancel()
