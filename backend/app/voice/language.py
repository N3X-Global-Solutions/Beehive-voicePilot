"""Following the caller's language: which language the agent replies in, decided turn by turn in code.

The AI model isn't left to work this out from a general rule: on real calls it drifted back to the
agent's main language ("Talk in English" answered in Tamil, and "from now on I'll speak English"
promised in Hindi). LanguageTracker.observe() reads each caller turn and decides:

1. An explicit request ("talk in English", "தமிழ்ல பேசுங்க", "हिंदी में बोलिए") switches at once
   and sticks: the agent stays in that language until the caller asks for another one, or speaks
   another language for two clear sentences in a row.
2. A complaint about the current language ("I can't understand Hindi") leaves it, for the language
   the caller is speaking, else the main language, else English.
3. Otherwise the agent follows the language of the caller's last clear sentence: at least three
   words, mostly in one language. Short replies ("ok", "haan", "aa") and mixed speech never switch.

app.voice.language_follow applies the decision: a note on every request to the AI model saying
which language to reply in (reply_note), and the voice (and Navana's speech model) for it.
Everything here is plain text processing, so it also runs in the text chat test.
"""

import re
import unicodedata
from dataclasses import dataclass

from app.providers.catalog import LANGUAGES, SCRIPTS

ENGLISH = "en-IN"

# A sentence switches the language only if it has this many words, mostly in one language.
MIN_WORDS = 3
_INDIC_SHARE = 0.6  # Indic transcripts often carry English words ("PC", "budget") in Latin letters
_LATIN_SHARE = 0.85
# After an explicit request, this many clear sentences in another language in a row switch anyway.
STICKY_TURNS = 2

# Indic scripts by Unicode block (128 code points each, from U+0900). Devanagari is Hindi or
# Marathi: see _devanagari().
_BLOCKS = ("hi-IN", "bn-IN", "pa-IN", "gu-IN", "or-IN", "ta-IN", "te-IN", "kn-IN", "ml-IN")

# Common English words: a Latin-script sentence counts as English only if enough of its words are
# here, so romanised Hindi or Tamil ("aap kaise ho", "enna vilai") doesn't switch to English.
_ENGLISH_WORDS = frozenset(
    """
    a an the i i'm im i'd i'll me my mine myself you you're your yours he he's him his she her it it's its
    we us our they them their this that these those there here what which who whom whose why how when where
    is am are was were be been being do does did done doing have has had having will would shall should can
    could may might must not no yes yeah okay ok please thanks thank sorry hello hi hey and or but if so
    because then than also just only very really too more most much many some any all every each other
    to of in on at for from with about into over under by as up down out off again
    want need like know think understand speak talk tell say said ask asked call help give take get got
    make go going come let see look find buy send check explain repeat continue switch change use
    good great fine sure right well now today tomorrow yesterday time price cost money number
    """.split()
)

# How each language is named, in English, romanised and in the scripts callers use. Folded like
# the text (_fold). Indic forms are stems, so "தமிழ" also finds "தமிழ்", "தமிழ்ல" and "தமிழில்".
_NAME_FORMS: dict[str, tuple[str, ...]] = {
    "en-IN": (
        "english", "inglish", "angrezi", "angreji", "aangilam", "angilam",
        "अंग्रेज़ी", "अंग्रेजी", "अँग्रेज़ी", "इंग्लिश", "इंग्लीश", "इंग्रजी",
        "ஆங்கில", "இங்கிலீஷ", "இங்கிலிஷ", "இங்கிலீஸ", "இங்லீஷ",
        "ఇంగ్లీష", "ఇంగ్లిష", "ఆంగ్ల", "ಇಂಗ್ಲೀಷ", "ಇಂಗ್ಲಿಷ", "ಆಂಗ್ಲ",
        "ഇംഗ്ലീഷ", "ഇംഗ്ലിഷ", "ആംഗല", "ইংরেজি", "ইংলিশ",
        "અંગ્રેજી", "ઇંગ્લિશ", "ઈંગ્લિશ", "ਅੰਗਰੇਜ਼ੀ", "ਇੰਗਲਿਸ਼", "ଇଂରାଜୀ", "ଇଂଲିଶ",
    ),
    "hi-IN": (
        "hindi", "hindhi", "हिंदी", "हिन्दी", "ஹிந்தி", "இந்தி", "హిందీ", "ಹಿಂದಿ", "ഹിന്ദി", "হিন্দি",
        "હિન્દી", "હિંદી", "ਹਿੰਦੀ", "ହିନ୍ଦୀ",
    ),
    "ta-IN": (
        "tamil", "thamizh", "tamizh", "thamil", "தமிழ", "तमिल", "తమిళ", "ತಮಿಳ", "തമിഴ", "তামিল",
        "તમિલ", "ਤਮਿਲ", "ତାମିଲ",
    ),
    "te-IN": (
        "telugu", "తెలుగు", "தெலுங்கு", "तेलुगु", "तेलगु", "ತೆಲುಗು", "തെലുങ്ക", "তেলুগু", "તેલુગુ",
        "ਤੇਲਗੂ", "ਤੇਲੁਗੂ", "ତେଲୁଗୁ",
    ),
    "kn-IN": (
        "kannada", "ಕನ್ನಡ", "கன்னட", "कन्नड़", "కన్నడ", "കന്നഡ", "কন্নড়", "કન્નડ", "ਕੰਨੜ", "କନ୍ନଡ",
    ),
    "ml-IN": (
        "malayalam", "മലയാള", "மலையாள", "मलयालम", "మలయాళ", "ಮಲಯಾಳ", "মালয়ালম", "મલયાલમ", "ਮਲਿਆਲਮ",
        "ମାଲାୟାଲମ",
    ),
    "mr-IN": (
        "marathi", "मराठी", "மராத்தி", "మరాఠీ", "ಮರಾಠಿ", "മറാഠി", "മറാത്തി", "মারাঠি", "મરાઠી", "ਮਰਾਠੀ",
        "ମରାଠୀ",
    ),
    "gu-IN": (
        "gujarati", "gujrati", "ગુજરાતી", "गुजराती", "குஜராத்தி", "గుజరాతీ", "ಗುಜರಾತಿ", "ഗുജറാത്തി",
        "গুজরাটি", "ਗੁਜਰਾਤੀ", "ଗୁଜରାଟୀ",
    ),
    "bn-IN": (
        "bengali", "bangla", "bangali", "বাংলা", "बंगाली", "बांग्ला", "வங்காள", "பெங்காலி", "బెంగాలీ",
        "ಬಂಗಾಳಿ", "ബംഗാളി", "બંગાળી", "ਬੰਗਾਲੀ", "ବଙ୍ଗଳା",
    ),
    "pa-IN": (
        "punjabi", "panjabi", "ਪੰਜਾਬੀ", "पंजाबी", "பஞ்சாபி", "పంజాబీ", "ಪಂಜಾಬಿ", "പഞ്ചാബി", "পাঞ্জাবি",
        "પંજાબી", "ପଞ୍ଜାବୀ",
    ),
    "or-IN": (
        "odia", "oriya", "ଓଡ଼ିଆ", "ओड़िया", "उड़िया", "ஒடியா", "ఒడియా", "ಒಡಿಯಾ", "ഒഡിയ", "ওড়িয়া", "ઓડિયા",
        "ਉੜੀਆ",
    ),
}
# Places and words that contain a language name but aren't a language: removed before matching.
_NOT_NAMES = (
    "tamil nadu", "tamilnadu", "தமிழ்நாடு", "தமிழ்நாட்ட", "तमिलनाडु", "తమిళనాడు", "ತಮಿಳುನಾಡು",
    "തമിഴ്നാട", "bangladesh", "বাংলাদেশ", "बांग्लादेश", "இந்திய",
)
# A native-script name may carry a case ending ("தமிழ்ல", "తెలుగులో", "ಕನ್ನಡದಲ್ಲಿ"); anything longer
# is another word that starts the same way (a person's name such as "தமிழ்செல்வன்").
_MAX_SUFFIX = 6

# Words that make a mention of a language a request for it.
_CUE_WORDS = frozenset(
    """
    speak speaking spoke talk talking reply replying respond answer continue switch change say tell
    explain use prefer please only better fine ok okay understand know
    bolo boliye bolie bol bolna bolenge baat pesu pesunga pesungal pesungo pesalama pesuveengala pesa
    sollunga matladu matladandi maatladu mathadi maatadi samsarikku samsarikkamo parayu bolun bola
    kotha katha
    """.split()
)
_CUE_BEFORE_NAME = frozenset({"in", "into", "to"})
_CUE_AFTER_NAME = frozenset(
    {"la", "le", "lo", "me", "mein", "mai", "mey", "lae", "leye", "layae", "dalli", "alli", "il", "ile", "ilae", "में", "मे", "ਵਿੱਚ", "ਵਿਚ"}
)
_CUE_STEMS = (
    "बोल", "बात", "जवाब", "मध्ये", "ठीक", "பேச", "சொல்", "பதில்", "சரி", "ஓகே", "మాట్లాడ", "చెప్ప",
    "ಮಾತನಾಡ", "ಮಾತಾಡ", "ಹೇಳ", "സംസാര", "പറയ", "બોલ", "વાત", "বল", "কথা", "ਬੋਲ", "ਗੱਲ", "କୁହ", "କଥା",
)

# Negations. English ones negate the language named after them ("couldn't understand ... Hindi",
# "instead of Hindi"), else the one before ("Hindi is not ok"). Indic ones follow what they negate
# ("हिंदी में मत बोलो", "இங்கிலீஷ் தெரியாது"), so they negate the language named before them.
_NEGATIONS_EN = frozenset(
    """
    not no don't dont can't cant cannot couldn't couldnt won't wont isn't isnt doesn't doesnt didn't didnt
    never stop instead except rather without unable nor
    """.split()
)
# Whole words (romanised, and short native ones that begin other words, like "मत" in "मतलब")...
_NEGATION_WORDS_INDIC = (
    "nahi", "nahin", "nai", "mat", "illa", "illai", "venda", "vendam", "venam", "theriyadhu", "theriyathu",
    "theriyala", "puriyala", "puriyalai", "ledu", "vaddu", "radu", "beda", "gottilla", "nako", "naka",
    "नहीं", "नही", "मत", "नाही", "नको", "नका", "নেই", "নয়", "નથી", "નહીં", "નહિ", "ਨਹੀਂ", "ਨਹੀ", "ਮਤ",
    "ନାହିଁ", "ନୁହେଁ",
)
# ...and parts of words: Dravidian languages fuse the negation into the verb ("புரியவில்லை",
# "മനസ്സിലാകുന്നില്ല").
_NEGATION_PARTS = (
    "இல்ல", "வில்ல", "வேண்டா", "வேணா", "தெரியா", "தெரியல", "புரியல", "புரியா", "లేదు", "వద్దు", "రాదు",
    "తెలియదు", "కాదు", "ಇಲ್ಲ", "ಬೇಡ", "ಬರಲ್ಲ", "ಆಗಲ್ಲ", "ಗೊತ್ತಿಲ್ಲ", "ഇല്ല", "ില്ല", "വേണ്ട",
)

_CLAUSE_SPLIT = re.compile(r"[,.!?।॥|;:\n]+")
_TOKEN_SPLIT = re.compile(r"[\s\-–—\"“”()\[\]/]+")
_NUKTAS = dict.fromkeys(map(ord, "़়਼઼଼‌‍"))


def _fold(text: str) -> str:
    """Lowercase, NFC, without nuktas or zero-width joiners, curly apostrophes made straight: STT
    output and the name lists then match however each was typed."""
    text = unicodedata.normalize("NFC", text).lower().replace("’", "'").replace("‘", "'")
    return text.translate(_NUKTAS)


def _fold_all(forms) -> tuple[str, ...]:
    return tuple(dict.fromkeys(_fold(f) for f in forms))


_NAMES = {code: _fold_all(forms) for code, forms in _NAME_FORMS.items()}
_NOT_NAMES_FOLDED = _fold_all(_NOT_NAMES)
_CUE_STEMS_FOLDED = _fold_all(_CUE_STEMS)
_NEGATION_WORDS_INDIC_FOLDED = frozenset(_fold_all(_NEGATION_WORDS_INDIC))
_NEGATION_PARTS_FOLDED = _fold_all(_NEGATION_PARTS)
_CUE_AFTER_FOLDED = frozenset(_fold_all(_CUE_AFTER_NAME))


def _script_of(ch: str) -> str | None:
    if "a" <= ch <= "z" or "A" <= ch <= "Z":
        return ENGLISH
    index = (ord(ch) - 0x0900) // 0x80
    return _BLOCKS[index] if 0 <= index < len(_BLOCKS) else None


def _words(text: str) -> list[str]:
    return [w for w in _TOKEN_SPLIT.split(_CLAUSE_SPLIT.sub(" ", _fold(text))) if any(c.isalpha() for c in w)]


def _devanagari(stt_language: str | None, primary: str) -> str:
    """Hindi or Marathi: what speech recognition heard if it said, else the agent's own of the two."""
    if stt_language in ("hi-IN", "mr-IN"):
        return stt_language
    return "mr-IN" if primary == "mr-IN" else "hi-IN"


@dataclass(frozen=True)
class Heard:
    """The language of one caller turn."""

    language: str | None  # None: no letters at all
    clear: bool  # long enough and mostly one language: may switch the reply language


def detect_language(text: str, stt_language: str | None = None, primary: str = ENGLISH) -> Heard:
    counts: dict[str, int] = {}
    for ch in text:
        script = _script_of(ch)
        if script:
            counts[script] = counts.get(script, 0) + 1
    if not counts:
        return Heard(None, False)
    script = max(counts, key=counts.__getitem__)
    share = counts[script] / sum(counts.values())
    words = _words(text)
    if script == ENGLISH:
        known = sum(1 for w in words if w.strip("'") in _ENGLISH_WORDS)
        english = known >= 2 and known / max(len(words), 1) >= 0.34
        return Heard(ENGLISH if english else None, english and len(words) >= MIN_WORDS and share >= _LATIN_SHARE)
    language = _devanagari(stt_language, primary) if script == "hi-IN" else script
    return Heard(language, len(words) >= MIN_WORDS and share >= _INDIC_SHARE)


@dataclass(frozen=True)
class Mention:
    """A language the caller named."""

    language: str
    requested: bool  # asked for it ("talk in English")
    refused: bool  # refused it or can't follow it ("I can't understand Hindi")


def _name_at(token: str) -> tuple[str, bool] | None:
    """(language, has a case ending) if the word names a language: "english", "தமிழ்ல" (Tamil + "in"),
    "English-ல" split as "english" + "ல", or "englishல" written as one word."""
    for code, forms in _NAMES.items():
        for form in forms:
            if form.isascii():
                rest = token[len(form) :] if token.startswith(form) else None
                if rest in ("", "'s"):
                    return code, False
                if rest and not rest[0].isascii() and len(rest) <= _MAX_SUFFIX:
                    return code, True
            elif token.startswith(form) and len(token) - len(form) <= _MAX_SUFFIX:
                # A virama alone just closes the stem ("தமிழ" + "்"); more is a case ending.
                return code, len(token) - len(form) > 1
    return None


def _negates_before(token: str) -> bool:
    """An Indic negation, which follows what it negates."""
    return token in _NEGATION_WORDS_INDIC_FOLDED or (not token.isascii() and any(p in token for p in _NEGATION_PARTS_FOLDED))


def find_mentions(text: str) -> list[Mention]:
    """Languages the caller named, in order, and whether each was asked for or refused."""
    folded = _fold(text)
    for phrase in _NOT_NAMES_FOLDED:
        folded = folded.replace(phrase, " ")
    mentions: list[Mention] = []
    for clause in _CLAUSE_SPLIT.split(folded):
        tokens = [t.strip("'") for t in _TOKEN_SPLIT.split(clause) if t.strip("'")]
        names = [(i, *found) for i, t in enumerate(tokens) if (found := _name_at(t))]
        if not names:
            continue
        refused: set[int] = set()
        for i, token in enumerate(tokens):
            before = [n[0] for n in names if n[0] < i]
            after = [n[0] for n in names if n[0] > i]
            if token in _NEGATIONS_EN:
                target = after[0] if after else (before[-1] if before else None)
            elif _negates_before(token):
                target = before[-1] if before else (after[0] if after else None)
            else:
                continue
            if target is not None:
                refused.add(target)
        letters = [t for t in tokens if any(c.isalpha() for c in t)]
        clause_cue = (
            len(letters) <= MIN_WORDS
            or any(t in _CUE_WORDS for t in tokens)
            or any(stem in clause for stem in _CUE_STEMS_FOLDED)
        )
        for i, code, case_ending in names:
            cue = (
                clause_cue
                or case_ending  # "தமிழ்ல", "తెలుగులో", "मराठीत": "in Tamil"...
                or (i > 0 and tokens[i - 1] in _CUE_BEFORE_NAME)
                or (i + 1 < len(tokens) and tokens[i + 1] in _CUE_AFTER_FOLDED)
            )
            mentions.append(Mention(code, requested=cue and i not in refused, refused=i in refused))
    return mentions


def language_name(code: str) -> str:
    return LANGUAGES.get(code, code)


def join_names(codes: list[str], conjunction: str = "and") -> str:
    names = [language_name(c) for c in codes]
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} {conjunction} {names[-1]}"


def how_to_write(code: str, mixed: bool = False) -> str:
    """How a reply in this language must be written, so the voice reads it right. `mixed`: the
    agent's "Mixed with English" speaking style (AgentConfig.language_mix)."""
    if code == ENGLISH:
        return "in English, using only the Latin alphabet"
    name = language_name(code)
    if mixed:
        return (
            f"in {name} mixed with everyday English words, the way people talk on business calls: "
            f"the {name} in {SCRIPTS[code]}, the English words in English letters"
        )
    return f"in {name}, written in {SCRIPTS[code]}, keeping English only for names, brands and terms with no common {name} word"


def system_note(parts: list[str]) -> str:
    """A note added to the caller's latest message for the AI model (see with_note)."""
    return "[System note, not said by the caller: " + " ".join(p for p in parts if p) + "]"


@dataclass(frozen=True)
class Turn:
    """What one caller turn decided."""

    language: str  # the language to reply in
    switched: bool
    reason: str  # start | asked | spoke | complained | kept
    left: str | None = None  # complained: the language the caller can't follow
    unavailable: str | None = None  # a language the caller asked for that this agent can't speak


class LanguageTracker:
    """The reply language for a call (or a text chat test), updated from each caller turn."""

    def __init__(self, primary: str, available: list[str], *, mixed: bool = False, reminder: str = ""):
        self.primary = primary
        self.mixed = mixed  # the agent's "Mixed with English" speaking style
        self.reminder = reminder  # added to every note: reply length and tone (AgentConfig.reply_reminder)
        self.available = list(dict.fromkeys([primary, *available]))
        self.current = primary
        self.locked = False  # the caller asked for the current language
        self.last = Turn(primary, False, "start")
        self._other: str | None = None  # a different language the caller kept speaking while locked
        self._other_count = 0

    def observe(self, text: str, stt_language: str | None = None) -> Turn:
        mentions = find_mentions(text)
        heard = detect_language(text, stt_language, self.primary)
        wanted = [m.language for m in mentions if m.requested]
        refused = {m.language for m in mentions if m.refused}
        unavailable = next((code for code in reversed(wanted) if code not in self.available), None)
        asked = next((code for code in reversed(wanted) if code in self.available), None)

        if asked:
            return self._set(asked, "asked", locked=True, unavailable=unavailable)
        if self.current in refused:
            spoken = heard.language if heard.clear and heard.language not in (None, self.current) else None
            fallback = self.primary if self.primary != self.current else ENGLISH
            target = next((c for c in (spoken, fallback, ENGLISH) if c and c != self.current and c in self.available), None)
            if target:
                return self._set(target, "complained", locked=False, left=self.current, unavailable=unavailable)
        if unavailable:
            # "Can you speak Punjabi?": a sentence about language, not a switch to the one it's said in.
            self.last = Turn(self.current, False, "kept", unavailable=unavailable)
            return self.last
        if heard.clear and heard.language and heard.language != self.current and heard.language in self.available:
            if not self.locked:
                return self._set(heard.language, "spoke", locked=False, unavailable=unavailable)
            self._other_count = self._other_count + 1 if self._other == heard.language else 1
            self._other = heard.language
            if self._other_count >= STICKY_TURNS:
                return self._set(heard.language, "spoke", locked=False, unavailable=unavailable)
        elif heard.clear and heard.language == self.current:
            self._other, self._other_count = None, 0
        self.last = Turn(self.current, False, "kept", unavailable=unavailable)
        return self.last

    def _set(self, language: str, reason: str, *, locked: bool, left: str | None = None, unavailable: str | None = None) -> Turn:
        switched = language != self.current
        self.current = language
        self.locked = locked
        self._other, self._other_count = None, 0
        self.last = Turn(language, switched, reason if switched or reason == "asked" else "kept", left=left, unavailable=unavailable)
        return self.last

    def reply_note(self) -> str:
        """The note added to the caller's latest message on each request to the AI model."""
        turn, name = self.last, language_name(self.current)
        parts: list[str] = []
        if turn.unavailable:
            others = [c for c in self.available if c != turn.unavailable]
            parts.append(
                f"The caller asked for {language_name(turn.unavailable)}, which you can't speak on this call: "
                f"say so in a few words and offer {join_names(others, 'or')}."
            )
        if turn.reason == "asked" and turn.switched:
            parts.append(f"The caller asked you to speak {name}: switch now, keep to {name} until they ask for another language, and don't ask them to confirm.")
        elif turn.reason == "complained":
            # Not a mistake to apologise for: a telecaller just carries on in the caller's language.
            parts.append(f"The caller can't follow {language_name(turn.left or '')}: continue in {name} from this reply.")
        elif turn.reason == "spoke" and turn.switched:
            parts.append(f"The caller is now speaking {name}.")
        parts.append(f"Reply {how_to_write(self.current, self.mixed)}.")
        parts.append(self.reminder)
        return system_note(parts)

    def describe(self, turn: Turn) -> str:
        """A line for the call's transcript when the language changes."""
        name = language_name(turn.language)
        if turn.reason == "asked":
            return f"Language switched to {name}: the caller asked for it."
        if turn.reason == "complained":
            return f"Language switched to {name}: the caller couldn't follow {language_name(turn.left or '')}."
        return f"Language switched to {name}: the caller is speaking it."


def with_note(messages: list, note: str | None) -> list:
    """A copy of the request's messages with the note added to the caller's latest message.
    Only the request carries it: the call's context and transcript never do, so the start of the
    conversation stays the same from turn to turn (the AI provider's prompt cache keeps working)."""
    if not note:
        return messages
    out = list(messages or [])
    for i in range(len(out) - 1, -1, -1):
        message = out[i]
        if not isinstance(message, dict) or message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, str):
            out[i] = {**message, "content": f"{content}\n\n{note}"}
        elif isinstance(content, list):
            out[i] = {**message, "content": [*content, {"type": "text", "text": note}]}
        break
    return out
