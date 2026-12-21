"""Takes chatbot filler out of the agent's replies before the voice says them (professional agents),
and "sir" / "madam" when the agent can't know which the caller is.

    llm -> ReplyFillerFilter -> (ReplyVoiceFollower) -> tts

The prompt asks the AI model to start with the answer, but it still opens replies with "சரிங்க,",
"ரொம்ப சந்தோஷம்." or "Great!" now and then. When one of the phrases in app.voice.speech_style opens a
sentence, followed by punctuation (and optionally "sir"), it is taken out:

    "சரிங்க, 2 adults. எந்த date?"            -> "2 adults. எந்த date?"
    "ரொம்ப சந்தோஷம் சார். Booking confirm."   -> "Booking confirm."
    "Great! The room is available."           -> "The room is available."

A bare "okay" ("சரி,", "Okay,") is taken out too. With "sir" after it ("ஓகே சார்,") it is how agents
talk, so it stays at the start of a reply, but not at the start of two replies in a row; the same for a
reply that opens with just "Sir," (seen on every reply of a Hindi test call).

The voice and the conversation both get the cleaned text (the assistant aggregator records what the
voice spoke), so the model doesn't copy its own filler on the next turn. A reply that is nothing but
filler ("சரிங்க.") is said as written: better than silence.

Only the start of each sentence is held, and only while it could still be one of the phrases: a reply
that starts with anything else goes straight through, so this adds no delay.

Sir and madam: when nothing about the caller shows whether they are a man or a woman (no name or gender
in the records: an unknown inbound caller, the chat test) or the agent is set to address callers by
name, the words for sir and madam in every language are taken out wherever they are. The prompt says
so too, but on a test call the model still called an unknown caller "Madam". The punctuation is kept
right, and only the last word is held:

    "Madam, The Bee Hives ஒரு boutique property."  -> "The Bee Hives ஒரு boutique property."
    "இல்ல மேடம், அதனால ..."                        -> "இல்ல, அதனால ..."
    "Thank you, sir."                              -> "Thank you."
"""

import re
import string
import unicodedata

from loguru import logger
from pipecat.frames.frames import (
    EndFrame,
    Frame,
    InterruptionFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    SystemFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from app.voice.speech_style import AI_FILLERS, BARE_ACKS, HONORIFICS, honorific_gender

# Punctuation that ends a filler phrase ("சரிங்க," "Great!" "ठीक है।").
_PUNCT = ",.!?।॥;:…"
# The end of a sentence and the spaces after it: the next sentence starts after them.
_SENTENCE_END = re.compile(r"[.!?।॥]+[\"'”’)\]]*\s+")
# Punctuation at the very end of the text so far: a sentence end, or a decimal point ("₹3.5").
_TRAILING_END = re.compile(r"[.!?।॥]+[\"'”’)\]]*$")

_ASCII_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)


def _fold(text: str) -> str:
    """Lower-case English letters only: the same length as the text, so indexes carry over."""
    return text.translate(_ASCII_LOWER)


def _phrases(lists: dict[str, tuple[str, ...]]) -> tuple[str, ...]:
    found = {_fold(unicodedata.normalize("NFC", p)) for ps in lists.values() for p in ps}
    return tuple(sorted(found, key=len, reverse=True))  # longest first


_FILLERS = _phrases(AI_FILLERS)
_ACKS = _phrases(BARE_ACKS)
_HONORIFICS = tuple(
    sorted(
        {_fold(unicodedata.normalize("NFC", w)) for pair in HONORIFICS.values() for w in pair}
        | {"madam", "mam", "maam", "ji", "जी", "ਜੀ"},
        key=len,
        reverse=True,
    )
)

MAYBE = "maybe"  # the text so far could still be a filler phrase: wait for more
# A whole word and the spaces before it, once a space after it shows the word is complete.
_WORD = re.compile(r"(\s*)(\S+)(?=\s)")
_ENDS_SENTENCE = re.compile(r"[.!?।॥][\"'”’)\]]*$")


def _after_punct(f: str, i: int) -> int:
    """Index after the punctuation at i and the spaces after it."""
    while i < len(f) and f[i] in _PUNCT:
        i += 1
    while i < len(f) and f[i].isspace():
        i += 1
    return i


def _tail(f: str, i: int):
    """What follows a phrase that ends at i: punctuation -> (False, end); " sir" + punctuation ->
    (True, end); MAYBE if the text ends before that is known; None if something else follows."""
    if i == len(f):
        return MAYBE
    if f[i] in _PUNCT:
        return False, _after_punct(f, i)
    if f[i] != " ":
        return None
    rest = f[i + 1 :]
    if not rest:
        return MAYBE
    waiting = False
    for word in _HONORIFICS:
        if rest.startswith(word):
            end = i + 1 + len(word)
            if end == len(f):
                waiting = True
            elif f[end] in _PUNCT:
                return True, _after_punct(f, end)
        elif word.startswith(rest):
            waiting = True
    return MAYBE if waiting else None


def match_opening(text: str):
    """The filler phrase `text` starts with: (kind, end), where kind is "filler", "ack" (a bare okay),
    "ack_sir" (okay + sir) or "sir" (just sir) and end is where the rest of the sentence starts. MAYBE if
    `text` is too short to tell; None if it doesn't start with one."""
    f = _fold(text)
    best = None
    waiting = False
    for kind, phrases in (("filler", _FILLERS), ("ack", _ACKS), ("sir", _HONORIFICS)):
        for phrase in phrases:
            if f.startswith(phrase):
                tail = _tail(f, len(phrase))
                if tail == MAYBE:
                    waiting = True
                elif tail is not None:
                    with_sir, end = tail
                    found = "ack_sir" if kind == "ack" and with_sir else kind
                    if best is None or end > best[1]:
                        best = (found, end)
            elif phrase.startswith(f):
                waiting = True
    # Phrases have no punctuation in them, so once one is followed by punctuation no longer one can match.
    if best:
        return best
    return MAYBE if waiting else None


class HonorificRemover:
    """Takes sir and madam (any language) out of one reply, fed in pieces: feed() returns the text that
    can go on now, flush() the rest. The last word is held until the next one shows whether it needs
    its comma taken off ("you, sir." -> "you.")."""

    def __init__(self):
        self._held = ""  # text after the last whole word
        self._prev: str | None = None  # the last word kept, with the spaces before it, not yet released
        self._space: str | None = None  # the spaces the next word takes, after a sir that started a sentence
        self._capitalize = False
        self.removed: list[str] = []

    def feed(self, text: str) -> str:
        self._held += text
        out: list[str] = []
        while m := _WORD.match(self._held):
            self._held = self._held[m.end() :]
            out.append(self._word(m.group(1), m.group(2)))
        return "".join(out)

    def flush(self) -> str:
        text, self._held = self._held, ""
        out: list[str] = []
        m = re.match(r"(\s*)(\S+)", text)
        if m:
            out.append(self._word(m.group(1), m.group(2)))
            text = text[m.end() :]
        out.append((self._prev or "") + text)
        self._prev, self._space, self._capitalize = None, None, False
        return "".join(out)

    def _word(self, space: str, word: str) -> str:
        """Takes the next whole word; returns the text released by it."""
        at_start = self._prev is None or bool(_ENDS_SENTENCE.search(self._prev))
        if honorific_gender(word) is not None:
            self.removed.append(word)
            if at_start:
                # "Madam, The ..." / "Sir." on its own: all of it goes, and the next word takes its place.
                if self._space is None:
                    self._space = space
                self._capitalize = True
                return ""
            # "இல்ல மேடம், அதனால" -> "இல்ல, அதனால"; "you, sir." -> "you." The punctuation after it stays.
            after = "".join(ch for ch in word[len(word.rstrip(_PUNCT + "\"'”’)]")) :] if ch in _PUNCT)
            if after and self._prev.endswith(","):
                self._prev = self._prev[:-1]
            self._prev += after
            return ""
        if self._space is not None:
            space, self._space = self._space, None
        if self._capitalize:
            if word[0] in string.ascii_lowercase:
                word = word[0].upper() + word[1:]
            self._capitalize = False
        released, self._prev = self._prev or "", space + word
        return released


class ReplyCleaner:
    """One reply, fed in pieces as the AI model writes it: feed() returns the text that can go on to
    the voice now, flush() the rest. fillers: take out chatbot filler (professional agents); honorifics:
    take out sir and madam (see HonorificRemover)."""

    def __init__(self, previous_opened_with_ack: bool = False, *, fillers: bool = True, honorifics: bool = False):
        self._fillers = fillers
        self._remover = HonorificRemover() if honorifics else None
        # "ஓகே சார்," may open a reply, unless sir is being taken out: then it goes like a bare okay.
        self._previous_ack = previous_opened_with_ack or honorifics  # the last reply started with "ஓகே சார்" or "Sir,"
        self._held = ""  # text not yet released
        self._at_start = True  # _held starts a sentence
        self._first = True  # ... the reply's first sentence
        self._dropped = ""  # the filler taken out so far
        self._just_dropped = False  # filler was just taken out of this sentence's start
        self._released = False
        self.opened_with_ack = False
        self.removed: list[str] = []

    def feed(self, text: str) -> str:
        self._held = unicodedata.normalize("NFC", self._held + text)
        if not self._fillers:
            text, self._held = self._held, ""
            return self._release(text)
        out: list[str] = []
        while self._held:
            if self._at_start:
                lead = len(self._held) - len(self._held.lstrip())
                body = self._held[lead:]
                if not body:
                    break
                found = match_opening(body)
                if found == MAYBE:
                    break
                if found is not None:
                    kind, end = found
                    if kind not in ("ack_sir", "sir") or not self._first or self._previous_ack:
                        phrase = self._held[: lead + end]
                        self._dropped += phrase
                        self.removed.append(phrase.strip())
                        self._held = self._held[lead + end :]
                        self._just_dropped = True
                        continue
                    self.opened_with_ack = True
                self._at_start = self._first = False
                if self._just_dropped:
                    # The space before the filler is already out (or there was none): drop the one after it.
                    self._held = (body[0].upper() + body[1:]) if body[0] in string.ascii_lowercase else body
                self._just_dropped = False
                continue
            end = _SENTENCE_END.search(self._held)
            if end:
                out.append(self._held[: end.end()])
                self._held = self._held[end.end() :]
                self._at_start = True
                continue
            # Hold punctuation at the very end until it's known whether a sentence ends there.
            trailing = _TRAILING_END.search(self._held)
            cut = trailing.start() if trailing else len(self._held)
            out.append(self._held[:cut])
            self._held = self._held[cut:]
            break
        return self._release("".join(out))

    def flush(self, *, restore: bool = True) -> str:
        """Everything still held. restore: if the whole reply was filler, say it after all."""
        text = self._held
        if restore and not self._released and self._dropped:
            text = self._dropped + text
        self._held, self._dropped = "", ""
        self._at_start, self._just_dropped = True, False
        text = self._release(text)
        if self._remover is None:
            return text
        self.removed += self._remover.removed
        self._remover.removed = []
        return text + self._remover.flush()

    def _release(self, text: str) -> str:
        if text:
            self._released = True
        if self._remover is not None:
            text = self._remover.feed(text)
        return text


def clean_reply(text: str, previous_opened_with_ack: bool = False, *, fillers: bool = True, honorifics: bool = False) -> str:
    """A whole reply, cleaned (the chat test)."""
    cleaner = ReplyCleaner(previous_opened_with_ack, fillers=fillers, honorifics=honorifics)
    return cleaner.feed(text) + cleaner.flush()


def opened_with_ack(text: str) -> bool:
    """Whether a (cleaned) reply starts with "okay + sir" ("ஓகே சார், ...") or just "sir"."""
    cleaner = ReplyCleaner()
    cleaner.feed(text)
    return cleaner.opened_with_ack


class ReplyFillerFilter(FrameProcessor):
    """Between the AI model and the voice: each reply goes through a ReplyCleaner. Frames other than
    the reply's text are passed on in order, after the text held before them; system frames go
    straight through. An interruption drops what is held (it would never be spoken).
    fillers: take out chatbot filler; honorifics: take out sir and madam."""

    def __init__(self, *, fillers: bool = True, honorifics: bool = False):
        super().__init__()
        self._fillers = fillers
        self._honorifics = honorifics
        self._cleaner: ReplyCleaner | None = None
        self._previous_ack = False
        self._other = False  # the reply had more than text (a tool call): don't say dropped filler

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if direction != FrameDirection.DOWNSTREAM:
            await self.push_frame(frame, direction)
            return
        if isinstance(frame, InterruptionFrame):
            self._cleaner = None
            await self.push_frame(frame, direction)
            return
        if isinstance(frame, SystemFrame):
            await self.push_frame(frame, direction)
            return
        if isinstance(frame, LLMFullResponseStartFrame):
            await self._finish()
            self._cleaner = ReplyCleaner(self._previous_ack, fillers=self._fillers, honorifics=self._honorifics)
            self._other = False
            await self.push_frame(frame, direction)
            return
        if isinstance(frame, LLMFullResponseEndFrame):
            await self._finish()
            await self.push_frame(frame, direction)
            return
        if self._cleaner is not None and isinstance(frame, LLMTextFrame) and not frame.skip_tts:
            await self._say(self._cleaner.feed(frame.text))
            return
        if self._cleaner is not None:
            await self._say(self._cleaner.flush(restore=False))
            if isinstance(frame, EndFrame):
                self._cleaner = None
            else:
                self._other = True
        await self.push_frame(frame, direction)

    async def _finish(self):
        cleaner, self._cleaner = self._cleaner, None
        if cleaner is None:
            return
        await self._say(cleaner.flush(restore=not self._other))
        self._previous_ack = cleaner.opened_with_ack
        if cleaner.removed:
            logger.info(f"Took out of the reply: {cleaner.removed}")

    async def _say(self, text: str):
        if text:
            await self.push_frame(LLMTextFrame(text))
