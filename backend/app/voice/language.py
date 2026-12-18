"""Following the caller's language: the AI model chooses the language of each reply; code enforces it.

The model starts every reply with a short tag, "<Telugu>" for Telugu, and app.voice.language_follow
switches the voice (and Navana's speech model) to that language before the reply is spoken. The tag
is never spoken, shown or kept in the conversation.

Why the model decides: it understands what the caller meant. Rules in code could only read letters
and keywords, and on real calls (Dec 2026) they failed exactly when it mattered. Speech recognition
wrote a caller's English in Telugu letters ("కెన్ యు చేంజ్ టు ఇంగ్లీష్?" = "can you change to
English?"), so code saw a Telugu sentence and no request; and "you are not changing to English, you
are speaking in Telugu only" was read as a request for Telugu. The model understood both, but the
code's decision overruled it.

What code still does:
- offers the model only the agent's languages, and ignores a tag naming any other;
- keeps the voice matched to the text: when the tag is missing, or disagrees with the script the
  reply is actually written in (a Telugu reply tagged English), the script wins;
- shows the model its earlier replies tagged with their language (ReplyLanguage.prepare), so it keeps
  tagging and knows which language the conversation is in.

Everything here is plain text processing, so the text chat test uses it too.
"""

import re
from dataclasses import dataclass, field

from app.providers.catalog import LANGUAGES, SCRIPTS

ENGLISH = "en-IN"
_DEVANAGARI = ("hi-IN", "mr-IN")

# Indic scripts by Unicode block (128 code points each, from U+0900). Devanagari is Hindi or Marathi.
_BLOCKS = ("hi-IN", "bn-IN", "pa-IN", "gu-IN", "or-IN", "ta-IN", "te-IN", "kn-IN", "ml-IN")

# What a tag may name, lowercased: the language's name ("tamil", the form the prompt asks for) or its
# short code ("ta"). A model given names writes the reply in the language it named far more reliably
# than one given codes: on a test replay of a real call, the text matched a "<Telugu>" tag 17 times
# in 18, and a "<lang=te>" tag 11 times in 18.
TAG_CODES = {
    **{code.split("-")[0]: code for code in LANGUAGES},
    **{name.lower(): code for code, name in LANGUAGES.items()},
}
_TAG_WORDS = "|".join(sorted(TAG_CODES, key=len, reverse=True))

# A tag at the start of a reply. Lenient about spacing and a "lang="/"language:" prefix, since models
# vary: "<Telugu>", "<lang=te>", "< language: te-IN >", "[Telugu]". A word in angle brackets at the very
# start of a reply is always a tag, even for a language the agent doesn't have ("<French>"), so it is
# never spoken; in square brackets only a language's name or code counts, so "[Note] ..." is text.
_LEADING_TAG = re.compile(
    rf"\s*(?:<\s*(?:lang(?:uage)?\s*[=:]\s*)?([A-Za-z]{{2,12}})(?:[-_][A-Za-z]{{2}})?\s*>"
    rf"|\[\s*(?:lang(?:uage)?\s*[=:]\s*)?({_TAG_WORDS})(?:[-_][A-Za-z]{{2}})?\s*\])\s*",
    re.IGNORECASE,
)
# A tag anywhere else in a reply (a second one), so it is never spoken.
_ANY_TAG = re.compile(
    rf"\s*[<\[]\s*(?:lang(?:uage)?\s*[=:]\s*)?(?:{_TAG_WORDS})(?:[-_][A-Za-z]{{2}})?\s*[>\]]", re.IGNORECASE
)
# The start of a tag the stream may finish in its next piece: "<", "<Tel", "<lang=t".
_TAG_START = re.compile(r"\s*[<\[]\s*(?:lang(?:uage)?\s*[=:]?\s*)?[A-Za-z]*(?:[-_][A-Za-z]{0,2})?\s*$", re.IGNORECASE)
_TAG_MAX = 24  # longer than any tag: text starting with "<" that runs on this far isn't one
# Letters to read before judging an untagged reply by its script: enough that a name in English
# letters at the start of an Indian-language sentence ("Premium Room-க்கு...") doesn't decide it.
_UNTAGGED_LETTERS = 24


def _script_of(ch: str) -> str | None:
    if "a" <= ch <= "z" or "A" <= ch <= "Z":
        return ENGLISH
    index = (ord(ch) - 0x0900) // 0x80
    return _BLOCKS[index] if 0 <= index < len(_BLOCKS) else None


def script_language(text: str, devanagari: str = "hi-IN", limit: int | None = None) -> str | None:
    """The language a text is written in, by the script most of its letters use (the first `limit`
    letters, if given). English letters count as English. Devanagari is Hindi or Marathi: `devanagari`
    says which. None when there are no letters."""
    counts: dict[str, int] = {}
    seen = 0
    for ch in text:
        script = _script_of(ch)
        if script:
            counts[script] = counts.get(script, 0) + 1
            seen += 1
            if limit and seen >= limit:
                break
    if not counts:
        return None
    script = max(counts, key=counts.__getitem__)
    if script == "hi-IN":
        return devanagari if devanagari in _DEVANAGARI else "hi-IN"
    return script


def letter_count(text: str) -> int:
    return sum(1 for ch in text if _script_of(ch))


def _letters(text: str, devanagari: str, limit: int) -> tuple[int, str | None, int]:
    """(English letters, the Indian script most of the other letters use, how many of those), over
    the first `limit` letters."""
    latin, indic, seen = 0, {}, 0
    for ch in text:
        script = _script_of(ch)
        if not script:
            continue
        if script == ENGLISH:
            latin += 1
        else:
            indic[script] = indic.get(script, 0) + 1
        seen += 1
        if seen >= limit:
            break
    if not indic:
        return latin, None, 0
    script = max(indic, key=indic.__getitem__)
    if script == "hi-IN":
        script = devanagari if devanagari in _DEVANAGARI else "hi-IN"
    return latin, script, sum(indic.values())


def language_name(code: str) -> str:
    return LANGUAGES.get(code, code)


def join_names(codes: list[str], conjunction: str = "and") -> str:
    names = [language_name(c) for c in codes]
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} {conjunction} {names[-1]}"


def tag_for(code: str) -> str:
    """The tag a reply in this language starts with: "<Telugu>"."""
    return f"<{language_name(code)}>"


def _leading_tag(text: str) -> tuple[str | None, int] | None:
    """The tag a reply starts with: (the language it names, or None for one the app doesn't know;
    where the text after it starts). None if the reply doesn't start with a tag."""
    match = _LEADING_TAG.match(text)
    if not match:
        return None
    return TAG_CODES.get((match[1] or match[2]).lower()), match.end()


def _maybe_tag(fragment: str, start_of_reply: bool = False) -> bool:
    """Could this be the start of a tag still arriving? "<Tel" and "<lang=" could; "<3" can't. At the
    start of a reply any word in angle brackets is a tag, so "<Fre" could be too."""
    if not _TAG_START.match(fragment):
        return False
    if start_of_reply and fragment.lstrip().startswith("<"):
        return True
    word = re.sub(r"^\s*[<\[]\s*(?:lang(?:uage)?\s*[=:]?\s*)?", "", fragment, flags=re.IGNORECASE).strip().lower()
    word = re.split(r"[-_]", word)[0]
    return not word or any(t.startswith(word) for t in TAG_CODES) or "language".startswith(word)


def how_to_write(code: str) -> str:
    """How a reply in this language must be written, so the voice reads it right."""
    if code == ENGLISH:
        return "in English, using only the Latin alphabet"
    name = language_name(code)
    return f"in {name}, written in {SCRIPTS[code]}; common English words are fine the way {name} speakers use them"


def strip_tags(text: str) -> str:
    """The text without any language tag in it."""
    tag = _leading_tag(text)
    if tag:
        text = text[tag[1] :]
    return _ANY_TAG.sub("", text)


@dataclass
class ReplyLanguage:
    """The language the agent is replying in, on a call or in a text chat test."""

    primary: str
    available: list[str]  # the agent's languages, its own first
    current: str = ""
    switching: str = "follow"  # AgentConfig.language_switching: "follow" or "on_request"
    last_tag: str | None = field(default=None, init=False)  # what the last reply's tag said, for logs

    def __post_init__(self):
        self.available = list(dict.fromkeys([self.primary, *self.available]))
        self.current = self.current if self.current in self.available else self.primary

    def prepare(self, messages: list) -> list:
        """The messages of a request to the AI model, with the agent's earlier replies tagged with the
        language they are written in. The copy is only for the request: the call's context is never
        changed.

        The conversation itself keeps no tags (they are stripped before the voice), and a model that
        sees its own earlier replies untagged stops tagging: on a test replay of real calls, 5 replies
        in 7 came back untagged; with the history tagged, all of them were. The tags also show the
        model which language the conversation is in, so nothing is added to the caller's message.
        (A note there, in English, was tried: it pulled replies towards English, 30 to 37 right in 44
        against 40 without it.) Each tag is worked out from the reply's own text, so a message is
        tagged the same way on every request and the provider's prompt cache keeps working."""
        return [
            self._tagged(m) if isinstance(m, dict) and m.get("role") == "assistant" else m for m in messages or []
        ]

    def _tagged(self, message: dict) -> dict:
        content = message.get("content")
        if isinstance(content, str):
            text = content
        elif isinstance(content, list) and content and isinstance(content[0], dict) and content[0].get("type") == "text":
            text = str(content[0].get("text") or "")
        else:
            return message
        if not text.strip() or _leading_tag(text):
            return message
        language = self._written_in(text)
        if not language:
            return message
        tagged = f"{tag_for(language)} {text.lstrip()}"
        if isinstance(content, str):
            return {**message, "content": tagged}
        return {**message, "content": [{**content[0], "text": tagged}, *content[1:]]}

    def _written_in(self, text: str) -> str | None:
        """The language a whole earlier reply is written in, by its letters alone (not the call's
        state), so the answer never changes from one request to the next."""
        if self.primary in _DEVANAGARI:
            devanagari = self.primary
        else:
            devanagari = "mr-IN" if "mr-IN" in self.available and "hi-IN" not in self.available else "hi-IN"
        latin, indic, indic_count = _letters(text, devanagari, 10_000)
        if indic and indic_count >= latin:
            return indic
        return ENGLISH if latin else None

    def resolve(self, tagged: str | None, text: str) -> str:
        """The language of a reply, so the voice matches the words: what its tag names, unless the
        text says otherwise. An Indian script other than the tag's wins (a Tamil reply tagged Telugu
        is Tamil); so does a reply written mostly in an Indian script but tagged English, and a long
        run of English letters with no Indian script under an Indian-language tag. A few English
        letters never decide: names and brands are written in them. No tag: the script, else the
        current language."""
        if tagged not in self.available:
            tagged = None
        devanagari = tagged if tagged in _DEVANAGARI else self.current if self.current in _DEVANAGARI else "hi-IN"
        latin, indic, indic_count = _letters(text, devanagari, _UNTAGGED_LETTERS)
        if indic not in self.available:
            indic, indic_count = None, 0
        english = ENGLISH if ENGLISH in self.available and latin >= _UNTAGGED_LETTERS and not indic else None
        if tagged == ENGLISH:
            return indic if indic and indic_count > latin else ENGLISH
        if tagged:
            return indic or english or tagged
        if indic and indic_count >= latin:
            return indic
        return english or self.current

    def recheck(self, reader: "TagReader", caller: str) -> dict | None:
        """Once a reply's language is known (reader.decided): the message to ask again with, if its
        text contradicts its tag ("<English>" followed by Tamil: the model decided one language and
        wrote in another), else None. `caller` is what the caller last said.

        Which of the two is right? On test replays of real calls, the caller's own words settled it:
        an English sentence answered "<English>" in Tamil wanted English (the tag), and a Telugu
        question answered "<English>" in Telugu wanted Telugu (the text). So the request is asked
        again only when the caller's words are written in the tag's language; otherwise the text
        wins, as the voice already does (resolve). And only when following the caller's language:
        when switching only on request, the text was right (an English caller who hadn't asked for
        English, answered "<English>" in Tamil).

        (Also tried: a second look when a reply switched to a language the caller hadn't used, after
        a Telugu caller was answered in Malayalam. Asked to check, the model backed down on real
        requests, "could you talk in Hindi?" among them, so it was dropped.)"""
        wanted = reader.contradicted if self.switching == "follow" else None
        if not wanted:
            return None
        devanagari = wanted if wanted in _DEVANAGARI else "hi-IN"
        return correction(wanted) if script_language(caller, devanagari) == wanted else None

    def recheck_reply(self, reply: str, caller: str) -> dict | None:
        """recheck() for a whole reply (text chat). Changes nothing."""
        reader = TagReader(ReplyLanguage(self.primary, self.available, self.current, self.switching))
        reader.feed(reply)
        reader.finish()
        return self.recheck(reader, caller)

    def read(self, reply: str) -> tuple[str, str]:
        """A whole reply (text chat): its language and its text without tags. Sets current."""
        tag = _leading_tag(reply)
        tagged = tag[0] if tag else None
        self.last_tag = tagged
        text = strip_tags(reply).strip()
        self.current = self.resolve(tagged, text)
        return self.current, text


def last_caller_text(messages: list) -> str:
    """What the caller said last, from a request's messages ("" if nothing yet)."""
    for message in reversed(messages or []):
        if isinstance(message, dict) and message.get("role") == "user":
            content = message.get("content")
            if isinstance(content, list):
                return " ".join(str(p.get("text") or "") for p in content if isinstance(p, dict))
            return str(content or "")
    return ""


def correction(code: str) -> dict:
    """Added to the end of a request asked again, when the model's reply was tagged with this
    language but written in another: on test replays of real calls the model did that on about one
    turn in twenty ("<English>" followed by Tamil), and once told, it writes in the tagged language."""
    return {
        "role": "system",
        "content": f"Your reply must be in {language_name(code)}: begin it with {tag_for(code)} and write all of it "
        f"{how_to_write(code)}.",
    }


class TagReader:
    """Reads one streamed reply: holds back its first few pieces until the language is known (the
    tag, and a few letters of text to check it against), then passes text on without tags.

    feed() returns the text to pass on now ("" while holding); `decided` turns true once the
    language is known, and `language` holds it. finish() returns whatever is still held."""

    def __init__(self, state: ReplyLanguage):
        self._state = state
        self._buffer = ""
        self._carry = ""  # a possible tag cut in two by the stream: "...<lan" + "g=en>..."
        self._tagged: str | None = None
        self._tag_done = False
        self.decided = False
        self.language = state.current

    def feed(self, text: str) -> str:
        if self.decided:
            return self._clean(text)
        self._buffer += text
        if not self._tag_done:
            head = self._buffer.lstrip()
            if not head:
                return ""
            if head[0] in "<[":
                tag = _leading_tag(self._buffer)
                if tag:
                    self._tagged, end = tag
                    self._buffer = self._buffer[end:]
                elif len(head) <= _TAG_MAX and _maybe_tag(head, start_of_reply=True):
                    return ""  # maybe a tag still arriving
                # else: starts with a bracket but isn't a tag: ordinary text
            self._tag_done = True
        # Enough text to check the tag against (or to judge an untagged reply by its script)? A few
        # words, since a reply can start in English letters ("Great!", a name, a brand) and carry on in
        # an Indian script. An Indian-language tag is confirmed at once by a letter of its script.
        # Holding a few words costs nothing in practice: the voice waits for a whole sentence anyway.
        latin, indic, indic_count = _letters(self._buffer, "hi-IN", _UNTAGGED_LETTERS)
        ready = (self._tagged not in (None, ENGLISH) and bool(indic)) or latin + indic_count >= _UNTAGGED_LETTERS
        if not ready:
            return ""
        return self._decide()

    @property
    def tagged(self) -> str | None:
        """The language the reply's tag named, if it had one the app knows."""
        return self._tagged

    @property
    def contradicted(self) -> str | None:
        """The language the tag named, when the text after it is written in another Indian script (or
        in an Indian script under an English tag): the model decided on one language and wrote in
        another. Text in English letters under an Indian-language tag doesn't count: it can be names.
        None otherwise, and until the language is known."""
        if not self.decided or self._tagged not in self._state.available:
            return None
        if self.language in (self._tagged, ENGLISH):
            return None
        return self._tagged

    def finish(self) -> str:
        """The end of the reply: decide with what there is, and return what's left to pass on. A
        reply with no letters (only a tool call, or only digits) decides nothing: the language stays."""
        if self.decided:
            out = ""
        elif letter_count(self._buffer):
            out = self._decide()
        else:
            out, self._buffer = self._clean(self._buffer.lstrip()), ""
        rest = self._carry
        self._carry = ""
        # A tag cut off by the end of the reply is dropped; anything else is text.
        if rest and not (rest.strip() and _maybe_tag(rest) and len(rest.strip()) > 1):
            out += rest
        return out

    def _decide(self) -> str:
        self.decided = True
        self._state.last_tag = self._tagged
        self.language = self._state.resolve(self._tagged, self._buffer)
        text, self._buffer = self._buffer.lstrip(), ""
        return self._clean(text)

    def _clean(self, text: str) -> str:
        text = self._carry + text
        self._carry = ""
        start = max(text.rfind("<"), text.rfind("["))
        if start >= 0 and len(text) - start < _TAG_MAX and _maybe_tag(text[start:]):
            text, self._carry = text[:start], text[start:]
        return _ANY_TAG.sub("", text)
