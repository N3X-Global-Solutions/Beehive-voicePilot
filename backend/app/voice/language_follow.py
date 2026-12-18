"""Following the caller's language on a live call (the agent's "Follow the caller's language").

    stt -> user aggregator -> llm (ReplyLanguageNote) -> ReplyLanguageSwitch -> tts

- ReplyLanguageNote, mixed into the LLM service, shows the model its earlier replies tagged with
  their language in each request, without changing the stored conversation; and asks once more when
  a reply's text contradicts its tag, before any of it is spoken. The rules for choosing the language are in the system prompt
  (AgentConfig.language_rule), which stays the same every turn, so prompt caching keeps working.
- ReplyLanguageSwitch reads the tag the AI model starts each reply with (app.voice.language), and,
  when the language changes, switches the voice (language and speaker) and, for Navana, the speech
  recognition model, before any of the reply reaches the voice. It strips the tag, so it is never
  spoken, shown or kept in the conversation.
- Phrases keeps the agent's fixed lines (goodbye, "are you still there?", "sorry, say that
  again?") in the call's current language, translated in the background on the first switch.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from loguru import logger
from pipecat.frames.frames import (
    Frame,
    InterruptionFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    STTUpdateSettingsFrame,
    TTSUpdateSettingsFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.settings import STTSettings, TTSSettings

from app.voice.language import ReplyLanguage, TagReader, language_name, last_caller_text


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
    """Mixed into an OpenAI-style LLM service, when following the caller's language:

    - every request shows the agent's earlier replies tagged with their language
      (ReplyLanguage.prepare);
    - each reply's first words are held until its language is known, and if its text contradicts
      its tag in a way the caller's words side with (an English sentence answered "<English>" in
      Tamil: ReplyLanguage.recheck), the request is made once more with a short system message
      saying which language to write in.
      Nothing of the first reply reaches the voice; that turn takes about a second longer."""

    _reply_language: ReplyLanguage | None = None
    _correction: dict | None = None  # set while asking again: the message to add to the request
    _caller: str = ""  # what the caller last said, as of the last request

    def set_reply_language(self, state: ReplyLanguage | None) -> None:
        self._reply_language = state

    def build_chat_completion_params(self, params_from_context):
        params = super().build_chat_completion_params(params_from_context)
        if self._reply_language and params.get("messages"):
            self._caller = last_caller_text(params["messages"])
            params["messages"] = self._reply_language.prepare(params["messages"])
            if self._correction:
                params["messages"] = [*params["messages"], self._correction]
        return params

    async def get_chat_completions(self, context):
        stream = await super().get_chat_completions(context)
        if not self._reply_language:
            return stream
        return _CheckedStream(
            stream, self._reply_language, self._caller, lambda message: self._ask_again(context, message)
        )

    async def _ask_again(self, context, message: dict):
        self._correction = message
        try:
            return await super().get_chat_completions(context)
        finally:
            self._correction = None


class _CheckedStream:
    """A reply's stream of chunks, held until its language is known (as ReplyLanguageSwitch will
    read it), then passed on; or, if its text contradicts its tag, replaced by the reply to the request
    asked again (which is passed on as it comes). A reply that calls a tool is passed on as it comes."""

    def __init__(self, stream, state: ReplyLanguage, caller: str, ask_again: Callable[[dict], Awaitable]):
        self._stream = stream
        self._state = state
        self._caller = caller
        self._ask_again = ask_again

    def __aiter__(self):
        return self._chunks()

    async def _chunks(self):
        state = self._state
        reader = TagReader(ReplyLanguage(state.primary, state.available, state.current, state.switching))
        held: list = []
        checking = True
        async for chunk in self._stream:
            if not checking:
                yield chunk
                continue
            delta = chunk.choices[0].delta if chunk.choices else None
            if delta and delta.tool_calls:
                checking = False
            elif delta and delta.content:
                reader.feed(delta.content)
                if reader.decided:
                    checking = False
                    fix = self._state.recheck(reader, self._caller)
                    if fix:
                        tag = reader.tagged or "no tag"
                        logger.warning(f"Reply tagged {tag} but written in {reader.language}: asking again")
                        await self._close()
                        self._stream = await self._ask_again(fix)
                        async for again in self._stream:
                            yield again
                        return
            held.append(chunk)
            if not checking:
                for c in held:
                    yield c
                held = []
        for c in held:
            yield c

    async def _close(self):
        stream = self._stream
        if hasattr(stream, "close"):
            await stream.close()
        elif hasattr(stream, "aclose"):
            await stream.aclose()

    async def close(self):
        await self._close()


class ReplyLanguageSwitch(FrameProcessor):
    """Between the AI model and the voice: holds the first pieces of each reply until its language
    is known (the tag, checked against the first letters), switches the voice if it changed, then
    lets the reply through without its tag."""

    def __init__(
        self,
        state: ReplyLanguage,
        plan: LanguagePlan,
        *,
        on_switch: Callable[[str], Awaitable[None] | None] | None = None,
    ):
        super().__init__()
        self._state = state
        self._plan = plan
        self._on_switch = on_switch
        self._reader: TagReader | None = None
        self._applied = False  # this reply's language has been acted on
        self._stt_model = plan.initial_stt_model

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, LLMFullResponseStartFrame):
            self._reader = TagReader(self._state)
            self._applied = False
            await self.push_frame(frame, direction)
        elif isinstance(frame, LLMTextFrame) and self._reader is not None:
            text = self._reader.feed(frame.text)
            if self._reader.decided:
                await self._apply(self._reader.language)
            if text:
                frame.text = text
                await self.push_frame(frame, direction)
        elif isinstance(frame, LLMFullResponseEndFrame) and self._reader is not None:
            reader = self._reader
            text = reader.finish()
            if reader.decided:
                await self._apply(reader.language)
            self._reader = None
            if text:
                await self.push_frame(LLMTextFrame(text=text), direction)
            await self.push_frame(frame, direction)
        else:
            if isinstance(frame, InterruptionFrame):
                self._reader = None  # the caller cut in: this reply is dropped
            await self.push_frame(frame, direction)

    async def _apply(self, language: str):
        """Once per reply, when its language is known: switch if it changed."""
        if self._applied:
            return
        self._applied = True
        tag = self._state.last_tag
        if tag is None:
            logger.warning(f"Reply without a language tag: going by its script ({language})")
        elif tag != language:
            logger.info(f"Reply tagged {tag} but written in {language}: speaking {language}")
        if language == self._state.current:
            return
        self._state.current = language
        voice = self._plan.voices.get(language)
        logger.info(f"Language -> {language}; voice {voice}")
        # Down the pipeline ahead of the reply's text, so the voice has switched before it speaks.
        await self.push_frame(TTSUpdateSettingsFrame(delta=TTSSettings(language=language, voice=voice)))
        if self._plan.stt_model and self._stt_model:
            model = self._plan.stt_model(language, self._stt_model)
            if model != self._stt_model:
                self._stt_model = model
                await self.push_frame(
                    STTUpdateSettingsFrame(delta=STTSettings(model=model, language=language)), FrameDirection.UPSTREAM
                )
        if self._on_switch:
            result = self._on_switch(language)
            if asyncio.iscoroutine(result):
                await result


def switch_line(language: str) -> str:
    """The call transcript's note for a switch."""
    return f"Language switched to {language_name(language)}."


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
