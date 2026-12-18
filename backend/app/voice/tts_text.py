"""Spoken-form cleanup for the agent's replies, applied just before they reach the voice (TTS).

Every line the agent speaks passes through here: the AI model's replies and the fixed phrases
(greeting, goodbye, nudge...), for every voice provider. Only the voice sees the rewrite: transcripts
keep the text as it was written.

Numbers (AgentConfig.number_language):
- "english" (the default): every number is read in English, whatever language the reply is in. The
  system prompt asks the model to write numbers as digits, and this turns them into English words: a
  Tamil or Hindi reply says "fourteen thousand rupees", and a mobile number is read one digit at a time
  ("nine eight seven six five, four three two one zero"). Left as digits, the voice would read them in
  its own language, a phone number often as one big number. The word a number counts is said in
  English too ("2 இரவு" -> "two nights", see app.voice.number_units).
- "reply": the prompt asks for number words in the reply language. Only sentences written mostly in
  Latin script are converted here (num2words has no Hindi, Tamil...): the others go to the voice as
  written.

Tone (AgentConfig.speaking_style): "professional" turns exclamation marks into full stops, since the
voices read "!" with extra emotion.
"""

import re

from loguru import logger
from num2words import num2words

from app.voice.number_units import english_units

_DIGITS = "zero one two three four five six seven eight nine".split()
_NUM = r"\d+(?:,\d+)*(?:\.\d+)?"


def _words(value: str, **kwargs) -> str:
    """Indian-English words for a number: 150000 -> 'one lakh fifty thousand'."""
    value = value.replace(",", "")
    number = float(value) if "." in value else int(value)
    try:
        text = num2words(number, lang="en_IN", **kwargs)
    except OverflowError:  # 1,000 crore and up: num2words stops there
        return " point ".join(_spell(part) for part in value.split("."))
    return text.replace(",", "").replace("-", " ")


def _spell(digits: str) -> str:
    return " ".join(_DIGITS[int(d)] for d in digits)


def _chunks(run: str) -> list[str]:
    """How a run of digits is grouped when read aloud: 9876543210 -> 98765 43210."""
    n = len(run)
    if n == 10:
        return [run[:5], run[5:]]
    if n == 11 and run[0] == "0":  # 0 + a ten-digit number
        return [run[0], run[1:6], run[6:]]
    if n == 12 and run.startswith("91"):  # 91 + a ten-digit mobile number
        return [run[:2], run[2:7], run[7:]]
    if n == 6:
        return [run[:3], run[3:]]
    if n > 6:
        return [run[i : i + 4] for i in range(0, n, 4)]
    return [run]


def _digit_by_digit(digits: str) -> str:
    """'9876543210' -> 'nine eight seven six five, four three two one zero'. Groups the writer
    separated with spaces or hyphens are kept."""
    groups = [g for g in re.split(r"[\s-]+", digits.strip()) if g]
    if len(groups) == 1:
        groups = _chunks(groups[0])
    return ", ".join(_spell(g) for g in groups)


def _number(value: str) -> str:
    """A number on its own, in words. A number with a leading zero (044, 007) is a code: digit by digit."""
    plain = value.replace(",", "")
    if len(plain) > 1 and plain[0] == "0" and "." not in plain:
        return _digit_by_digit(plain)
    return _words(plain)


def _rupees(amount: str) -> str:
    amount = amount.replace(",", "")
    rupees, _, paise = amount.partition(".")
    spoken = f"{_words(rupees)} {'rupee' if rupees == '1' else 'rupees'}"
    paise = (paise + "0")[:2] if paise else ""
    if paise and int(paise):
        spoken += f" and {_words(str(int(paise)))} paise"
    return spoken


# ---------------------------------------------------------------- numbers in the reply language
# Unchanged from before number_language existed: English sentences only, the rest left to the voice.

# A number standing on its own: not part of a word, a time (10:30), a date (10/11) or a version (v1.2).
_ALONE_BEFORE = r"(?<![\w:/.,])"
_ALONE_AFTER = r"(?![\w:/]|[.,]\d)"

# ₹14,000 / Rs. 500 / INR 99.50 / Rs 500/-
_RUPEES_BEFORE = re.compile(rf"(?:₹|\bRs\.?|\bINR)\s?({_NUM})(?:\s?/-)?", re.IGNORECASE)
# 14000 rupees / 500 Rs
_RUPEES_AFTER = re.compile(rf"{_ALONE_BEFORE}({_NUM})\s?(?:rupees?|rs\b\.?|inr\b)", re.IGNORECASE)
# 25 lakh / 2.5 crore
_LAKH_CRORE = re.compile(rf"{_ALONE_BEFORE}({_NUM})\s?(lakhs?|crores?)\b", re.IGNORECASE)
_CODE_WORDS = (
    r"otp|pin|code|a/c|pnr|account(?:\s+(?:number|no\.?))?|customer\s+id|"
    r"(?:order|ref(?:erence)?|ticket|policy|booking|registration)(?:\s+(?:id|number|no\.?))?"
)
# OTP 4821 / PIN: 1234 / account number 00123456 / order id 77812
_CODE = re.compile(rf"\b({_CODE_WORDS})(\s*(?:is|:|-|#)?\s*)(\d{{3,}})\b", re.IGNORECASE)
# +91 98765 43210 / 98765-43210 / 9876543210 (any run of 7+ digits is a code, not an amount)
_PHONE = re.compile(r"(?:\+\d{1,3}[\s-]?)?\b\d{5}[\s-]\d{5}\b|\+\d{1,3}[\s-]?\d{7,}\b|\b\d{7,}\b")
_PERCENT = re.compile(rf"{_ALONE_BEFORE}({_NUM})\s?%")
_ORDINAL = re.compile(r"\b(\d+)(st|nd|rd|th)\b", re.IGNORECASE)
_NUMBER = re.compile(rf"{_ALONE_BEFORE}({_NUM}){_ALONE_AFTER}")
_LATIN = re.compile(r"[A-Za-z]")
_LETTER = re.compile(r"[^\W\d_]")


def _mostly_latin(text: str) -> bool:
    letters = _LETTER.findall(text)
    return bool(letters) and len(_LATIN.findall(text)) * 2 >= len(letters)


def _speak_numbers_latin(text: str) -> str:
    if not _mostly_latin(text):
        return text
    # Money first, so a long amount like "2500000 rupees" isn't read out as a phone number.
    text = _RUPEES_BEFORE.sub(lambda m: _rupees(m[1]), text)
    text = _RUPEES_AFTER.sub(lambda m: _rupees(m[1]), text)
    text = _LAKH_CRORE.sub(lambda m: f"{_words(m[1])} {m[2].lower()}", text)
    text = _CODE.sub(lambda m: f"{m[1]}{m[2]}{_digit_by_digit(m[3])}", text)
    text = _PHONE.sub(lambda m: _digit_by_digit(m[0].lstrip("+")), text)
    text = _PERCENT.sub(lambda m: f"{_words(m[1])} percent", text)
    text = _ORDINAL.sub(lambda m: _words(m[1], to="ordinal"), text)
    return _NUMBER.sub(lambda m: _number(m[1]), text)


# ---------------------------------------------------------------- numbers in English, in every script
# Edges are about Latin letters, digits and separators only: a number may touch Indian-script letters,
# like the case ending in "500-க்கு" or "10மணிக்கு".
_BEFORE = r"(?<![A-Za-z\d:/.,_])"
_AFTER = r"(?![A-Za-z\d:/_]|[.,]\d)"

# The rupee written before the amount: ₹, Rs, INR, or the short form in an Indian script (ரூ. 500,
# रु. 500). Those must start a word, or the end of गुरु would read as rupees.
_RUPEE_SIGNS = r"₹|\bRs\.?|\bINR|(?<!\S)(?:ரூ|रु|रू|రూ|ರೂ|രൂ|રૂ|ਰੁ|ৰু|রু)\.?"
# ₹14,000 / Rs. 500 / ₹25 lakh / ₹2.5 Cr / ₹14k / ₹5 thousand / Rs 500/-
_MONEY_BEFORE = re.compile(
    rf"(?:{_RUPEE_SIGNS})\s?({_NUM})(?:\s?(lakhs?|lacs?|crores?|cr\b\.?|k\b|thousand\b)|\s?/-)?(?![\d.,]\d)",
    re.IGNORECASE,
)
# 14000 rupees / 500 Rs
_MONEY_AFTER = re.compile(rf"{_BEFORE}({_NUM})\s?(?:rupees?|rs\b\.?|inr\b)", re.IGNORECASE)
# 14000 ரூபாய் / 14000 रुपये: the number becomes English words, the word itself (and any case ending
# on it) stays as written. Caught before phone numbers, so a big amount isn't read digit by digit.
_RUPEE_WORDS = r"ரூபா|रुप|रूप|రూపా|ರೂಪಾ|രൂപ|টাকা|রুপি|ৰুপী|રૂપિ|ਰੁਪ|ଟଙ୍କା"
_MONEY_WORD_AFTER = re.compile(rf"{_BEFORE}({_NUM})(?=\s?-?(?:{_RUPEE_WORDS}))")
# Lakh and crore in Indian scripts, after "₹25": read "twenty five லட்சம்", not "twenty five rupees லட்சம்".
_INDIAN_LAKH_CRORE = re.compile(
    r"\s?-?(?:லட்ச|கோடி|लाख|करोड|कोटी|లక్ష|కోట|ಲಕ್ಷ|ಕೋಟಿ|ലക്ഷ|കോടി|লাখ|লক্ষ|কোটি|લાખ|કરોડ|ਲੱਖ|ਕਰੋੜ|ଲକ୍ଷ|କୋଟି)"
)
_LAKH_CRORE_EN = re.compile(rf"{_BEFORE}({_NUM})\s?(lakhs?|lacs?|crores?)(?![A-Za-z])", re.IGNORECASE)
# OTP 4821 / PIN: 1234 / account number 0012 3456 / OTP எண் 4821 (one Indian-script word may come between)
_CODE_EN = re.compile(
    rf"\b({_CODE_WORDS})(\s*(?:is|:|-|#)?\s*(?:[^\x00-\x7F\s\d]+\s*[:-]?\s*)?)(\d{{3,}}(?:[ -]\d{{3,}})*)(?![\d.,]\d|\d)",
    re.IGNORECASE,
)
# Phone numbers, as people write them: +91 98765 43210, 98765-43210, 987 654 3210, 1800 123 4567,
# 044-23456789, 044 2345 6789, or any run of 6+ digits (a mobile number, PIN code or account number:
# amounts and quantities that long are written with commas, ₹ or lakh).
_PHONE_EN = re.compile(
    r"(?<![A-Za-z\d.,/_])(\+\s?\d{1,3}[\s-]?)?"
    r"(\d{5}[\s-]\d{5}|\d{4}[\s-]\d{3}[\s-]\d{3,4}|\d{3}[\s-]\d{3,4}[\s-]\d{4}|\d{2}[\s-]\d{4}[\s-]\d{4}"
    r"|\d{3,5}[\s-]\d{6,8}|\d{6,})"
    r"(?![\d_]|[.,]\d)"
)
# 10:30 AM / 10.30 am / 5pm / 9 p.m.
_TIME_AM_PM = re.compile(r"(?<![A-Za-z\d:/.,_])(\d{1,2})(?:[:.](\d{2}))?\s?([ap])(?:\.\s?m\.|\s?m)(?![A-Za-z])", re.IGNORECASE)
_TIME = re.compile(r"(?<![\d:/.,_])(\d{1,2}):(\d{2})(?![\d:])")
_PERCENT_EN = re.compile(rf"{_BEFORE}({_NUM})\s?%")
_ORDINAL_EN = re.compile(r"(?<![A-Za-z\d_])(\d+)(st|nd|rd|th)(?![A-Za-z])", re.IGNORECASE)
_ALL_DAY = re.compile(r"(?<![\d/])24\s?[/x×]\s?7(?![\d/])")
# Digits touching Latin letters: 16GB, 2BHK, 4G (the number first) and i5, COVID19 (the letters first).
# Not inside an email address, a web address or a longer code.
_NUMBER_THEN_LETTERS = re.compile(r"(?<![A-Za-z\d.,/@:_])(\d+(?:\.\d+)?)([A-Za-z]+)(?![A-Za-z\d@_/]|\.[A-Za-z])")
_LETTERS_THEN_NUMBER = re.compile(r"(?<![A-Za-z\d.,/@:_])([A-Za-z]+)(\d+)(?![A-Za-z\d@_/]|[.,]\d|\.[A-Za-z])")
_NUMBER_EN = re.compile(rf"{_BEFORE}({_NUM}){_AFTER}")
# An English word touching an Indian-script ending ("hundredக்கு") gets the hyphen "500-க்கு" would have had.
_JOIN = re.compile(r"(?<=[A-Za-z])(?=[^\W\d_])(?=[^\x00-\x7F])")


def _money_before(m: re.Match) -> str:
    amount, unit = m[1], (m[2] or "").lower().rstrip(".")
    if unit.startswith(("lakh", "lac")):
        return f"{_words(amount)} lakh rupees"
    if unit.startswith(("crore", "cr")):
        return f"{_words(amount)} crore rupees"
    if unit == "k":
        return _rupees(str(round(float(amount.replace(",", "")) * 1000)))
    if unit == "thousand":
        return f"{_words(amount)} thousand rupees"
    if _INDIAN_LAKH_CRORE.match(m.string, m.end()):
        return _words(amount)
    return _rupees(amount)


def _phone(m: re.Match) -> str:
    country, number = m[1], m[2]
    if country is None:
        if (pair := re.fullmatch(r"(\d{5})-(\d{5})", number)) and pair[1].endswith("00") and pair[2].endswith("00"):
            return f"{_number(pair[1])} to {_number(pair[2])}"  # a range like 14000-20000
        return _digit_by_digit(number)
    code = re.sub(r"\D", "", country)
    if re.fullmatch(r"\d+", number) and len(code + number) > 10 and len(number) < 10:
        # +919876543210: the country code took a digit of the number.
        joined = code + number
        code, number = joined[:-10], joined[-10:]
    return f"plus {_spell(code)}, {_digit_by_digit(number)}"


def _time(hours: str, minutes: str | None) -> str:
    spoken = _words(str(int(hours)))
    if minutes and minutes != "00":
        spoken += f" oh {_DIGITS[int(minutes)]}" if minutes[0] == "0" else f" {_words(minutes)}"
    return spoken


def _clock(m: re.Match) -> str:
    hours, minutes = m[1], m[2]
    if int(hours) > 23 or int(minutes) > 59:
        return m[0]
    return _time(hours, minutes)


def _speak_numbers_english(text: str) -> str:
    # The counting word after a number in English first ("2 இரவு" -> "2 nights"): it needs the digits.
    text = english_units(text)
    # Money first, so a long amount like "2500000 rupees" isn't read out as a phone number.
    text = _MONEY_BEFORE.sub(_money_before, text)
    text = _MONEY_AFTER.sub(lambda m: _rupees(m[1]), text)
    text = _MONEY_WORD_AFTER.sub(lambda m: _words(m[1]), text)
    text = _LAKH_CRORE_EN.sub(lambda m: f"{_words(m[1])} {'crore' if m[2].lower().startswith('c') else 'lakh'}", text)
    text = _CODE_EN.sub(lambda m: f"{m[1]}{m[2]}{_digit_by_digit(m[3])}", text)
    text = _PHONE_EN.sub(_phone, text)
    text = _TIME_AM_PM.sub(lambda m: f"{_time(m[1], m[2])} {m[3].upper()}M", text)
    text = _TIME.sub(_clock, text)
    text = _ALL_DAY.sub("twenty four seven", text)
    text = _PERCENT_EN.sub(lambda m: f"{_words(m[1])} percent", text)
    text = _ORDINAL_EN.sub(lambda m: _words(m[1], to="ordinal"), text)
    text = _NUMBER_THEN_LETTERS.sub(lambda m: f"{_number(m[1])} {m[2]}", text)
    text = _LETTERS_THEN_NUMBER.sub(lambda m: f"{m[1]} {_number(m[2])}", text)
    text = _NUMBER_EN.sub(lambda m: _number(m[1]), text)
    return _JOIN.sub("-", text)


def speak_numbers(text: str, number_language: str = "english") -> str:
    """Rewrite the digits in a sentence the way a person would say them (see the module docstring)."""
    if not any(c.isdigit() for c in text):
        return text
    if number_language == "english":
        return _speak_numbers_english(text)
    return _speak_numbers_latin(text)


# ---------------------------------------------------------------- tone

_EXCLAMATION = re.compile(r"(\?)?!+(\?)?")


def calm(text: str) -> str:
    """'Great!' -> 'Great.', '?!' -> '?': the voices read an exclamation mark with extra emotion."""
    return _EXCLAMATION.sub(lambda m: "?" if m[1] or m[2] else ".", text)


def spoken_text(text: str, number_language: str = "english", speaking_style: str = "professional") -> str:
    text = speak_numbers(text, number_language)
    return calm(text) if speaking_style == "professional" else text


def tts_text_transform(number_language: str = "english", speaking_style: str = "professional"):
    """The Pipecat text transform for one agent: runs on each sentence just before it goes to the voice."""

    async def transform(text: str, _text_type) -> str:
        # Pipecat drops the sentence when a transform raises: better to say it as written.
        try:
            return spoken_text(text, number_language, speaking_style)
        except Exception:
            logger.exception("Couldn't prepare a sentence for the voice; speaking it as written")
            return text

    return transform
