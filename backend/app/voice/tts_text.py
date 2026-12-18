"""Spoken-form cleanup for the agent's replies, applied just before they reach the TTS.

The system prompt asks the LLM to write numbers as words. This catches the digits it
still writes, so the voice says "fourteen thousand rupees" instead of reading "14000".
Only the voice sees the rewrite: transcripts keep the text as the LLM wrote it.

Sentences written mostly in Latin script (English, or Hinglish in Latin letters) get the full
treatment. num2words has no Hindi, Tamil, Marathi, Gujarati, Punjabi or Malayalam, so in a
sentence in an Indian script only phone numbers are rewritten, digit by digit in that language
(the prompt asks for them in digits: spelling a long number out, the model dropped a digit on a
real call); other numbers are left to the prompt rule, and to the voice's own normalisation.
"""

import re
from collections.abc import Callable

from num2words import num2words

_DIGITS = "zero one two three four five six seven eight nine".split()
# Digit words per language, for reading phone numbers in an Indian-language sentence.
_DIGIT_WORDS = {
    "hi-IN": "शून्य एक दो तीन चार पाँच छह सात आठ नौ".split(),
    "mr-IN": "शून्य एक दोन तीन चार पाच सहा सात आठ नऊ".split(),
    "ta-IN": "பூஜ்ஜியம் ஒன்று இரண்டு மூன்று நான்கு ஐந்து ஆறு ஏழு எட்டு ஒன்பது".split(),
    "te-IN": "సున్నా ఒకటి రెండు మూడు నాలుగు ఐదు ఆరు ఏడు ఎనిమిది తొమ్మిది".split(),
    "kn-IN": "ಸೊನ್ನೆ ಒಂದು ಎರಡು ಮೂರು ನಾಲ್ಕು ಐದು ಆರು ಏಳು ಎಂಟು ಒಂಬತ್ತು".split(),
    "ml-IN": "പൂജ്യം ഒന്ന് രണ്ട് മൂന്ന് നാല് അഞ്ച് ആറ് ഏഴ് എട്ട് ഒമ്പത്".split(),
    "gu-IN": "શૂન્ય એક બે ત્રણ ચાર પાંચ છ સાત આઠ નવ".split(),
    "bn-IN": "শূন্য এক দুই তিন চার পাঁচ ছয় সাত আট নয়".split(),
    "pa-IN": "ਸਿਫ਼ਰ ਇੱਕ ਦੋ ਤਿੰਨ ਚਾਰ ਪੰਜ ਛੇ ਸੱਤ ਅੱਠ ਨੌਂ".split(),
    "or-IN": "ଶୂନ୍ୟ ଏକ ଦୁଇ ତିନି ଚାରି ପାଞ୍ଚ ଛଅ ସାତ ଆଠ ନଅ".split(),
}
# Indian scripts by Unicode block (as app.voice.language); Devanagari is Hindi or Marathi.
_BLOCKS = ("hi-IN", "bn-IN", "pa-IN", "gu-IN", "or-IN", "ta-IN", "te-IN", "kn-IN", "ml-IN")
_NUM = r"\d+(?:,\d+)*(?:\.\d+)?"
# A number standing on its own: not part of a word, a time (10:30), a date (10/11) or a version (v1.2).
_ALONE_BEFORE = r"(?<![\w:/.,])"
_ALONE_AFTER = r"(?![\w:/]|[.,]\d)"

# ₹14,000 / Rs. 500 / INR 99.50 / Rs 500/-
_RUPEES_BEFORE = re.compile(rf"(?:₹|\bRs\.?|\bINR)\s?({_NUM})(?:\s?/-)?", re.IGNORECASE)
# 14000 rupees / 500 Rs
_RUPEES_AFTER = re.compile(rf"{_ALONE_BEFORE}({_NUM})\s?(?:rupees?|rs\b\.?|inr\b)", re.IGNORECASE)
# 25 lakh / 2.5 crore
_LAKH_CRORE = re.compile(rf"{_ALONE_BEFORE}({_NUM})\s?(lakhs?|crores?)\b", re.IGNORECASE)
# OTP 4821 / PIN: 1234 / account number 00123456 / order id 77812
_CODE = re.compile(
    r"\b(otp|pin|code|account(?:\s+(?:number|no\.?))?|a/c|order(?:\s+(?:id|number|no\.?))?|"
    r"ref(?:erence)?(?:\s+(?:id|number|no\.?))?|ticket(?:\s+(?:id|number|no\.?))?|policy(?:\s+(?:number|no\.?))?)"
    r"(\s*(?:is|:|-|#)?\s*)(\d{3,})\b",
    re.IGNORECASE,
)
# +91 98765 43210 / 98765-43210 / 9876543210 (any run of 7+ digits is a code, not an amount)
_PHONE = re.compile(r"(?:\+\d{1,3}[\s-]?)?\b\d{5}[\s-]\d{5}\b|\+\d{1,3}[\s-]?\d{7,}\b|\b\d{7,}\b")
_PERCENT = re.compile(rf"{_ALONE_BEFORE}({_NUM})\s?%")
_ORDINAL = re.compile(r"\b(\d+)(st|nd|rd|th)\b", re.IGNORECASE)
_NUMBER = re.compile(rf"{_ALONE_BEFORE}({_NUM}){_ALONE_AFTER}")
# A phone number in an Indian-language sentence. Indian scripts join case endings to the number
# ("99430 88882-க்கு", "9943088882కి"), so the edges are "not a digit" rather than word boundaries.
_PHONE_INDIC = re.compile(r"(?<![\d,.])(?:\+\d{1,3}[\s-]?)?(?:\d{5}[\s-]\d{5}|\d{7,})(?![\d,.]\d|\d)")
# An amount, not a phone number: a currency sign just before, or a currency word just after.
_MONEY_BEFORE = re.compile(r"(?:₹|\bRs\.?|\bINR)\s?$", re.IGNORECASE)
_MONEY_AFTER = re.compile(r"^\s?(?:rupees?|rs\b|inr\b|रुपय|रुपए|रुपये|ரூபா|రూపాయ|ರೂಪಾಯ|രൂപ|টাকা|ਰੁਪਏ|રૂપિય|ଟଙ୍କା)", re.IGNORECASE)
_LATIN = re.compile(r"[A-Za-z]")
_LETTER = re.compile(r"[^\W\d_]")


def _words(value: str, **kwargs) -> str:
    """Indian-English words for a number: 150000 -> 'one lakh fifty thousand'."""
    number = float(value) if "." in value else int(value)
    text = num2words(number, lang="en_IN", **kwargs)
    return text.replace(",", "").replace("-", " ")


def _digit_by_digit(digits: str, words: list[str] = _DIGITS) -> str:
    """'9876543210' -> 'nine eight seven six five, four three two one zero'."""
    groups = [g for g in re.split(r"[\s-]+", digits.strip()) if g]
    if len(groups) == 1:
        run = groups[0]
        size = 5 if len(run) == 10 else 4
        groups = [run[i : i + size] for i in range(0, len(run), size)] if len(run) > 6 else [run]
    return ", ".join(" ".join(words[int(d)] for d in g) for g in groups)


def _indic_language(text: str, language: str) -> str | None:
    """The Indian language a sentence is written in, by its script; Devanagari follows `language`
    (the reply language) between Hindi and Marathi."""
    counts: dict[str, int] = {}
    for ch in text:
        index = (ord(ch) - 0x0900) // 0x80
        if 0 <= index < len(_BLOCKS):
            counts[_BLOCKS[index]] = counts.get(_BLOCKS[index], 0) + 1
    if not counts:
        return None
    script = max(counts, key=counts.__getitem__)
    return ("mr-IN" if language == "mr-IN" else "hi-IN") if script == "hi-IN" else script


def _speak_indic_phone_numbers(text: str, language: str) -> str:
    words = _DIGIT_WORDS.get(_indic_language(text, language) or "")
    if not words:
        return text

    def phone(m: re.Match) -> str:
        if _MONEY_BEFORE.search(text[: m.start()]) or _MONEY_AFTER.match(text[m.end() :]):
            return m[0]
        return _digit_by_digit(m[0].lstrip("+"), words)

    return _PHONE_INDIC.sub(phone, text)


def _rupees(amount: str) -> str:
    amount = amount.replace(",", "")
    rupees, _, paise = amount.partition(".")
    spoken = f"{_words(rupees)} rupees"
    paise = (paise + "0")[:2] if paise else ""
    if paise and int(paise):
        spoken += f" and {_words(str(int(paise)))} paise"
    return spoken


def _mostly_latin(text: str) -> bool:
    letters = _LETTER.findall(text)
    return bool(letters) and len(_LATIN.findall(text)) * 2 >= len(letters)


def speak_numbers(text: str, language: str = "en-IN") -> str:
    """Rewrite the digits in a sentence the way a person would say them: all of them in an English
    sentence, phone numbers in a sentence in an Indian script. `language` is the reply language,
    used to tell Hindi from Marathi."""
    if not any(c.isdigit() for c in text):
        return text
    # A sentence in an Indian script: by the reply language when it is an Indian one (its sentences
    # often carry English words, "మా WhatsApp నంబర్ ...", and vowel signs don't count as letters), else
    # by which letters the sentence mostly uses.
    if _indic_language(text, language) and (not language.startswith("en") or not _mostly_latin(text)):
        return _speak_indic_phone_numbers(text, language)
    # Money first, so a long amount like "2500000 rupees" isn't read out as a phone number.
    text = _RUPEES_BEFORE.sub(lambda m: _rupees(m[1]), text)
    text = _RUPEES_AFTER.sub(lambda m: _rupees(m[1]), text)
    text = _LAKH_CRORE.sub(lambda m: f"{_words(m[1].replace(',', ''))} {m[2].lower()}", text)
    text = _CODE.sub(lambda m: f"{m[1]}{m[2]}{_digit_by_digit(m[3])}", text)
    text = _PHONE.sub(lambda m: _digit_by_digit(m[0].lstrip("+")), text)
    text = _PERCENT.sub(lambda m: f"{_words(m[1].replace(',', ''))} percent", text)
    text = _ORDINAL.sub(lambda m: _words(m[1], to="ordinal"), text)
    return _NUMBER.sub(lambda m: _words(m[1].replace(",", "")), text)


def text_transform(language: Callable[[], str]):
    """Pipecat text transform: runs on each sentence just before it is sent to the voice.
    `language` gives the reply language at that moment (it changes when the agent follows the caller)."""

    async def transform(text: str, _text_type) -> str:
        return speak_numbers(text, language())

    return transform


async def tts_text_transform(text: str, _text_type) -> str:
    """The transform for an agent that always speaks English or doesn't need the reply language."""
    return speak_numbers(text)
