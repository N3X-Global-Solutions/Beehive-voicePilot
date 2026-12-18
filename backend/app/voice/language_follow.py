"""Following the caller's language on a live call (the agent's "Follow the caller's language").

    stt -> LanguageHints -> user aggregator -> LanguageFollower -> llm (ReplyLanguageNote)
        -> ReplyVoiceFollower -> tts

- LanguageHints notes the language speech recognition reported for each final transcript
  (Sarvam reports one), used to tell Hindi from Marathi.
- LanguageFollower sees each caller turn as the AI model will (the aggregated turn, after
  muting) and lets the LanguageTracker decide the reply language. For Navana it also switches the
  speech recognition model, which hears one language at a time.
- ReplyLanguageNote, mixed into the LLM service, adds the tracker's note ("reply in English") to
  the caller's latest message in each request, without changing the stored conversation.
- ReplyVoiceFollower switches the voice to the language each reply is actually written in, read
  from its first 30 letters, before any of it is spoken. If the AI model doesn't follow the note,
  the caller still hears a voice that can read the text. Works the same for every voice provider:
  Sarvam, Navana, Gnani and Plivo all take a new language and voice mid-call.
- Phrases keeps the agent's fixed lines (goodbye, "are you still there?", "sorry, say that
  again?") in the language the voice speaks now, translated in the background.
"""

import asyncio
import unicodedata
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from loguru import logger
from pipecat.frames.frames import (
    EndFrame,
    Frame,
    InterruptionFrame,
    LLMContextFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    STTUpdateSettingsFrame,
    SystemFrame,
    TranscriptionFrame,
    TTSUpdateSettingsFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.settings import STTSettings, TTSSettings

from app.voice.language import ENGLISH, LanguageTracker, Turn, language_name, with_note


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
    """Mixed into an OpenAI-style LLM service: every request carries a note on the caller's latest
    message (see app.voice.language.with_note and agent_reply_note). The note is made from the request's
    messages, so it can see how the agent's last replies started."""

    _reply_note: Callable[[list], str | None] | None = None

    def set_reply_note(self, note: Callable[[list], str | None] | None) -> None:
        self._reply_note = note

    def build_chat_completion_params(self, params_from_context):
        params = super().build_chat_completion_params(params_from_context)
        note = self._reply_note(params.get("messages") or []) if self._reply_note else None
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
    """After the user aggregator: decides the reply language for each new caller turn (the note the
    AI model gets) and, for Navana, switches the speech recognition model. The voice follows the
    reply itself (ReplyVoiceFollower)."""

    def __init__(
        self,
        tracker: LanguageTracker,
        plan: LanguagePlan,
        *,
        hints: LanguageHints | None = None,
        on_switch: Callable[[Turn, str], Awaitable[None] | None] | None = None,
        on_turn: Callable[[Turn], None] | None = None,
    ):
        super().__init__()
        self._tracker = tracker
        self._plan = plan
        self._hints = hints
        self._on_switch = on_switch
        self._on_turn = on_turn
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
        logger.info(f"Caller turn: reply in {turn.language} ({turn.reason}; heard {turn.heard}: {turn.why})")
        if self._on_turn:
            self._on_turn(turn)
        if not turn.switched:
            return
        language = turn.language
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


# Letters held before the reply's language is decided: enough that a brand name at the start
# ("Nuke PC में ...") doesn't decide it. The voice waits for about this much text anyway.
DECIDE_AFTER_LETTERS = 30
# A reply shorter than this ("OK.", "Nuke PC.") never moves the voice: too little to tell.
MIN_LETTERS_TO_SWITCH = 8
# This many Indian letters make a reply that language, however many English letters it has: replies in
# everyday Indian languages mix in English words written in English letters ("Room available है, booking
# confirm कर दूँ?" has more English letters than Hindi ones), while English replies have no Indian letters.
_MIN_INDIC_LETTERS = 2
_DEVANAGARI = ("hi-IN", "mr-IN")
_SCRIPT_BLOCKS = ("hi-IN", "bn-IN", "pa-IN", "gu-IN", "or-IN", "ta-IN", "te-IN", "kn-IN", "ml-IN")


def letter_counts(text: str) -> dict[str, int]:
    """Letters per script, as the language each script is first used for (Devanagari as "hi-IN",
    Latin as English). Vowel signs count; digits, punctuation and the danda don't."""
    counts: dict[str, int] = {}
    for ch in text:
        if "a" <= ch <= "z" or "A" <= ch <= "Z":
            script = ENGLISH
        else:
            index = (ord(ch) - 0x0900) // 0x80
            if not 0 <= index < len(_SCRIPT_BLOCKS) or unicodedata.category(ch)[0] not in "LM":
                continue
            script = _SCRIPT_BLOCKS[index]
        counts[script] = counts.get(script, 0) + 1
    return counts


def script_language(text: str, languages: list[str], current: str) -> str | None:
    """The call language a piece of text is written in, or None if it has no letters or its script
    isn't one of the call's languages. Devanagari is Hindi or Marathi: the current one if it is
    either, else the one the call has."""
    counts = letter_counts(text)
    total = sum(counts.values())
    if not total:
        return None
    indic = {code: n for code, n in counts.items() if code != ENGLISH}
    if sum(indic.values()) >= _MIN_INDIC_LETTERS:
        script = max(indic, key=indic.__getitem__)
    else:
        script = ENGLISH
    if script == "hi-IN":
        if current in _DEVANAGARI and current in languages:
            return current
        return next((code for code in languages if code in _DEVANAGARI), None)
    return script if script in languages else None


def _letters(text: str) -> int:
    return sum(letter_counts(text).values())


class ReplyVoiceFollower(FrameProcessor):
    """Between the AI model and the voice: holds the start of each reply until DECIDE_AFTER_LETTERS
    letters (or the reply's end), reads which of the call's languages it is written in and, if that
    isn't the voice's language now, switches the voice (language and speaker) before releasing it.

    Frames that arrive during the hold are kept in order; system frames pass straight through. An
    interruption drops what is held (it would never be spoken), except uninterruptible frames."""

    def __init__(
        self,
        plan: LanguagePlan,
        *,
        language: str,
        expected: Callable[[], str] | None = None,
        on_voice: Callable[[str, str], None] | None = None,
        on_note: Callable[[str], None] | None = None,
    ):
        super().__init__()
        self._plan = plan
        self.language = language  # the language the voice speaks now
        self.voice = plan.voices.get(language)
        self._expected = expected  # the language the tracker asked for (the note)
        self._on_voice = on_voice
        self._on_note = on_note
        self._holding = False
        self._held: list[Frame] = []
        self._text = ""  # the reply so far, for the check at its end

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if direction != FrameDirection.DOWNSTREAM:
            await self.push_frame(frame, direction)
            return
        if isinstance(frame, InterruptionFrame):
            self._held = [f for f in self._held if not getattr(f, "interruptible", True)]
            self._holding = False
            self._text = ""
            await self.push_frame(frame, direction)
            for held in self._held:
                await self.push_frame(held)
            self._held = []
            return
        if isinstance(frame, SystemFrame):
            await self.push_frame(frame, direction)
            return
        if isinstance(frame, LLMFullResponseStartFrame):
            await self._release()  # a reply that never ended
            self._holding = True
            self._text = ""
            await self.push_frame(frame, direction)
            return
        if isinstance(frame, LLMFullResponseEndFrame):
            await self._release()
            await self.push_frame(frame, direction)
            self._check(self._text)
            self._text = ""
            return
        if isinstance(frame, EndFrame):
            await self._release()  # never hold the end of the call
            await self.push_frame(frame, direction)
            return
        if isinstance(frame, LLMTextFrame) and not frame.skip_tts:
            self._text += frame.text
            if self._holding:
                self._held.append(frame)
                if _letters(self._text) >= DECIDE_AFTER_LETTERS:
                    await self._release()
                return
        elif self._holding:
            self._held.append(frame)
            return
        await self.push_frame(frame, direction)

    async def _release(self):
        if not self._holding:
            return
        self._holding = False
        await self._follow(self._text)
        held, self._held = self._held, []
        for frame in held:
            await self.push_frame(frame)

    async def _follow(self, text: str):
        if _letters(text) < MIN_LETTERS_TO_SWITCH:
            return
        code = script_language(text, self._plan.languages, self.language)
        expected = self._expected() if self._expected else None
        if code == ENGLISH and expected and expected != ENGLISH:
            # Only English letters so far: as likely the start of a reply in the caller's language that
            # mixes in English words ("OK sir, deluxe room available இருக்கு") as an English reply.
            code = expected
        voice = self._plan.voices.get(code) if code else None
        if not code or code == self.language or not voice:
            return
        logger.info(f"Reply written in {code}: voice -> {voice}")
        await self.push_frame(TTSUpdateSettingsFrame(delta=TTSSettings(language=code, voice=voice)))
        self.language, self.voice = code, voice
        if self._on_voice:
            self._on_voice(code, voice)

    def _check(self, text: str):
        """A note in the transcript when the reply isn't in the language the caller's turn asked for."""
        expected = self._expected() if self._expected else None
        if not expected or not self._on_note or _letters(text) < 2:
            return
        written = script_language(text, [*self._plan.languages, *_SCRIPT_BLOCKS, ENGLISH], expected)
        same_script = {written, expected} <= set(_DEVANAGARI)
        if written and written != expected and not same_script:
            how = "English letters" if written == ENGLISH else f"{language_name(written)} script"
            self._on_note(f"The agent replied in {how} instead of {language_name(expected)}.")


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
        """Speak the lines in `language` from now on (the voice switched to it)."""
        self.language = language
        self.prepare(language)

    def prepare(self, language: str) -> None:
        """Start translating the lines to `language` (the call is about to switch to it)."""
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
