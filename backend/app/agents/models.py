"""The agent definition we own. One row per client agent; no Sarvam-side agent exists."""

import json
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.providers import catalog
from app.providers.catalog import LANGUAGES, SCRIPTS  # noqa: F401  (re-exported)
from app.voice.language import LanguageTracker, how_to_write, join_names, system_note

# ---------------------------------------------------------------- how the agent talks
# The defaults make the agent sound like an experienced Indian telecaller rather than an AI: the
# regional language mixed with everyday English, calm and professional, one short sentence at a time.

# The mixed style shown in the agent's main language (the register, not facts). Add a language only
# after a native speaker has checked its examples; languages without examples get the rule alone.
MIXED_EXAMPLES = {
    "ta-IN": "“உங்க preferred time சொல்லுங்க, availability check பண்ணி சொல்றேன்.” “இந்த plan monthly two thousand five hundred rupees ஆகும்.”",
    "hi-IN": "“आप अपना preferred time बता दीजिए, availability check करके बताते हैं।” “यह plan monthly two thousand five hundred rupees का है।”",
}

LENGTH_RULES = {
    "short": (
        "Keep replies short, the way a real telecaller talks: usually one sentence, two at most. Ask one question "
        "at a time. When there are several options, give the one that fits best, or ask a question to narrow them "
        "down. Don't repeat back what the caller said, except to confirm a number, date or name."
    ),
    "medium": "Keep replies to two or three short sentences. Ask one question at a time.",
}

TONE_RULES = {
    "professional": (
        "Sound calm, confident and professional, like an experienced telecaller who makes these calls every day. "
        "Start each reply with the answer or your next question. Don't react to every answer, compliment the "
        "caller's questions or thank them for each detail they give. Use plain full stops, not exclamation marks."
    ),
    # Punctuation shapes the voice's tone: exclamation marks make it sound warmer.
    "friendly": (
        "Sound warm and expressive, like a real person. Punctuation shapes your tone of voice: use an "
        "exclamation mark for genuine warmth or excitement (a greeting, good news, thanks), but not on "
        "every sentence, or you will sound over-excited."
    ),
}

APOLOGY_RULE = (
    "Apologise only when the business or you got something wrong, such as wrong information you gave or a "
    "service that failed. Otherwise don't apologise, including when you can't help with something: say plainly "
    "what you can do."
)

# The per-turn reminder (see AgentConfig.reply_note): the last thing the model reads, where it holds best.
LENGTH_REMINDERS = {"short": "Keep it to one or two short sentences.", "medium": "Keep it to two or three short sentences."}


# Languages speech recognition listens for besides the agent's own, until the agent's are chosen.
DEFAULT_CALLER_LANGUAGES = ("en-IN", "hi-IN")


class CaptureField(BaseModel):
    """A detail the after-call analysis pulls out of the conversation, e.g. budget or preferred area."""

    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    description: str = Field(default="", max_length=300)


class AgentConfig(BaseModel):
    greeting: str = "Hello, how can I help you today?"
    instructions: str = "You are a professional voice agent for the business. Help the caller with their enquiry."
    # One provider per part of the pipeline (see app/providers/catalog.py).
    stt_provider: Literal["sarvam", "navana", "gnani", "plivo"] = "sarvam"
    llm_provider: Literal["sarvam", "gnani"] = "sarvam"
    tts_provider: Literal["sarvam", "navana", "gnani", "plivo"] = "sarvam"
    language: str = "en-IN"
    # Follow the caller's language: reply in the language the caller speaks or asks for (see
    # app.voice.language). The voice switches with it: language_voices picks the voice for a language
    # the agent's own voice can't speak; unset languages get the closest match (catalog.matching_voice).
    auto_detect_language: bool = False
    language_voices: dict[str, str] = Field(default_factory=dict)
    # The languages callers may speak, the agent's own first. Only for speech recognition that has to
    # be told them (Plivo, up to 4); the others ignore it. Empty = the agent's own, English and Hindi.
    caller_languages: list[str] = Field(default_factory=list, max_length=len(LANGUAGES))
    voice: str = "simran_enhi_customer"  # an id from the TTS provider's voice list
    pace: float = Field(default=1.0, ge=0.5, le=2.0)
    # How the agent talks (Voice tab → Speaking style). "mixed": the Indian language with the everyday
    # English words people use on calls (Tanglish, Hinglish…), numbers in English; "pure": the language
    # alone, English only for names and brands. Neither changes English replies.
    language_mix: Literal["mixed", "pure"] = "mixed"
    # "professional": calm, to the point, no exclamation marks; "friendly": warm and expressive.
    # Both apologise only for a real mistake on the business's side (APOLOGY_RULE).
    tone: Literal["professional", "friendly"] = "professional"
    reply_length: Literal["short", "medium"] = "short"  # one sentence (two at most) | two or three
    temperature: float = Field(default=0.3, ge=0.0, le=1.0)
    max_call_seconds: int = Field(default=180, ge=30, le=1800)
    idle_timeout_secs: float = Field(default=12.0, ge=4.0, le=60.0)
    end_call_enabled: bool = True
    goodbye_message: str = "Thank you. Have a good day."
    nudge_message: str = "Are you still there?"  # said after the caller is silent for idle_timeout_secs
    repeat_message: str = "Could you say that once more?"  # said if the LLM fails on a turn
    # The client's own APIs (custom tools) are set up on the Integrations page, not here: see
    # app.integrations.custom_tools. Old configs' "tools" are moved there at startup.
    # Turn detection: "sarvam" = Sarvam's server-side VAD decides when the caller stopped
    # (Sarvam's recommendation for noisy lines); "fast" = local Silero VAD decides after a
    # short pause and tells Sarvam to finalize at once (measured ~0.9-1.1 s quicker to answer).
    # Other speech recognition providers always use "fast".
    turn_detection: Literal["sarvam", "fast"] = "fast"
    # Silence that ends the caller's turn. None = Sarvam's default (sarvam mode) / 300 ms (fast).
    end_of_speech_ms: int | None = Field(default=None, ge=150, le=2000)
    # Names/brands/terms the speech recognizer should favour (Saaras v4 keyterms).
    important_words: list[str] = Field(default_factory=list, max_length=50)
    # Details the after-call analysis captures from each answered call (besides summary and outcome).
    capture_fields: list[CaptureField] = Field(default_factory=list, max_length=15)
    # What the Create agent wizard collected (direction, jobs, business details, hours, offers, FAQs…),
    # so the wizard can be reopened and the UI can summarise the agent. profile["status"] is "draft"
    # while the wizard is unfinished and "live" once it went live; agents made before the wizard have {}.
    # The instructions above are what the agent actually follows: the wizard writes them from this.
    profile: dict[str, Any] = Field(default_factory=dict)

    @field_validator("profile")
    @classmethod
    def _small_profile(cls, profile: dict[str, Any]) -> dict[str, Any]:
        if len(json.dumps(profile, default=str)) > 64_000:
            raise ValueError("The agent's details are too long")
        if profile.get("status") not in (None, "draft", "live"):
            raise ValueError("Unknown agent status")
        return profile

    def is_draft(self) -> bool:
        return self.profile.get("status") == "draft"

    @field_validator("capture_fields", mode="before")
    @classmethod
    def _drop_blank_capture_fields(cls, fields):
        """Rows left empty in the editor are ignored rather than rejected."""
        if isinstance(fields, list):
            return [f for f in fields if not isinstance(f, dict) or str(f.get("name", "")).strip()]
        return fields

    @field_validator("capture_fields")
    @classmethod
    def _unique_capture_fields(cls, fields: list[CaptureField]) -> list[CaptureField]:
        names = [f.name for f in fields]
        if len(names) != len(set(names)):
            raise ValueError("Each captured detail needs a different name")
        return fields

    @field_validator("important_words")
    @classmethod
    def _clean_words(cls, words: list[str]) -> list[str]:
        cleaned = [w.strip()[:64] for w in words if w.strip()]
        return list(dict.fromkeys(cleaned))

    @field_validator("language")
    @classmethod
    def _known_language(cls, v: str) -> str:
        if v not in LANGUAGES:
            raise ValueError(f"Unsupported language {v!r}")
        return v

    @model_validator(mode="after")
    def _fits_providers(self) -> "AgentConfig":
        """The language must work with both speech providers, and the voice must be the TTS provider's."""
        if self.language not in catalog.call_languages(self.stt_provider, self.tts_provider):
            stt = catalog.providers()[self.stt_provider]["name"]
            tts = catalog.providers()[self.tts_provider]["name"]
            raise ValueError(f"{LANGUAGES[self.language]} isn't supported by {stt} speech recognition with {tts} voices")
        voice = catalog.find_voice(self.tts_provider, self.voice)
        if voice is None:
            raise ValueError(f"Unknown voice {self.voice!r} for {catalog.providers()[self.tts_provider]['name']}")
        if not catalog.voice_fits(voice, self.language):
            raise ValueError(f"The voice {voice['name']} doesn't speak {LANGUAGES[self.language]}")
        # Languages this provider pair no longer has (or beyond the limit) are dropped, not refused.
        if self.caller_languages and self._language_limit():
            self.caller_languages = self.follow_languages()
        # Voices picked for other languages: ones that no longer fit (the voice provider changed, or
        # the language isn't available with these providers) are dropped rather than refused.
        available = set(self.follow_languages())
        self.language_voices = {
            lang: voice_id
            for lang, voice_id in self.language_voices.items()
            if lang in available
            and lang != self.language
            and (v := catalog.find_voice(self.tts_provider, voice_id)) is not None
            and catalog.voice_fits(v, lang)
        }
        return self

    def follow_languages(self) -> list[str]:
        """The languages this agent can switch to while following the caller (both speech providers
        support them), its own first. Speech recognition that must be told the languages limits them
        to caller_languages: the agent never switches to one it couldn't hear."""
        available = catalog.call_languages(self.stt_provider, self.tts_provider)
        limit = self._language_limit()
        if limit:
            wanted = self.caller_languages or DEFAULT_CALLER_LANGUAGES
            others = [c for c in dict.fromkeys(wanted) if c in available and c != self.language]
            return [self.language, *others][:limit]
        return [self.language, *(c for c in available if c != self.language)]

    def _language_limit(self) -> int | None:
        """How many languages speech recognition can listen for; None if it isn't told them."""
        return (catalog.part(self.stt_provider, "stt") or {}).get("max_languages")

    def heard_languages(self) -> list[str]:
        """The languages to tell speech recognition to listen for. An agent that keeps to one
        language still hears English, for the English words people mix in."""
        if self.auto_detect_language:
            return self.follow_languages()
        return list(dict.fromkeys([self.language, "en-IN"]))

    def voice_for(self, language: str) -> str:
        """The voice the agent speaks `language` with."""
        if language == self.language:
            return self.voice
        return (
            self.language_voices.get(language)
            or catalog.matching_voice(self.tts_provider, self.voice, language)
            or self.voice
        )

    def mixes_english(self) -> bool:
        """Replies in an Indian language mix in everyday English words, and numbers are said in English."""
        return self.language_mix == "mixed" and (self.language != "en-IN" or self.auto_detect_language)

    def _examples(self, wanted: bool) -> str:
        examples = MIXED_EXAMPLES.get(self.language) if wanted and self.mixes_english() else None
        return f" For example, in {LANGUAGES[self.language]} (the style only, not real details): {examples}" if examples else ""

    def language_rule(self, examples: bool = True) -> str:
        """`examples`: show the mixed style in the agent's language (once per prompt is enough)."""
        name = LANGUAGES[self.language]
        if self.auto_detect_language:
            # The same every turn, so the prompt cache holds: the turn's language comes in a note
            # on the caller's latest message (app.voice.language.LanguageTracker.reply_note).
            mix = (
                " In every Indian language, mix in the everyday English words people use on business calls, "
                "written in English letters."
                if self.mixes_english()
                else ""
            )
            return (
                f"You can speak {join_names(self.follow_languages())}. Start in {name}. Callers may switch "
                "language or ask you to. Every caller message ends with a system note in square brackets that "
                "says which language to reply in and how to write it: always follow it, even when earlier "
                "replies or these instructions are in another language. The note is not from the caller: "
                f"never mention, repeat or answer it.{mix}{self._examples(examples)}"
            )
        if self.language == "en-IN":
            return "Always reply in English."
        script = SCRIPTS[self.language]
        if self.mixes_english():
            return (
                f"Always reply in {name} the way people really talk on business calls: {name} sentences in {script}, "
                "with the everyday English words they use, such as details, booking, price, offer, plan, confirm, "
                "available, location and payment, written in English letters. Prefer the word people actually say "
                f"over the formal or written {name} word. Keep to this even if the caller speaks English or these "
                f"instructions are in English, and keep names and brand names as they are.{self._examples(examples)}"
            )
        return (
            f"Always reply in {name}, written in {script}, even if the caller speaks English or these instructions "
            f"are in English. Use clear, standard {name}, keeping English only for names, brand names and terms "
            f"with no common {name} word."
        )

    def number_rule(self) -> str:
        """Numbers as spoken words, so the voice says "fourteen thousand", never reads "14000"."""
        rule = (
            "Never write digits for amounts, prices or quantities. Write them as spoken words, the way a person "
            "says them aloud, using the Indian system of thousand, lakh and crore."
        )
        english = "write 'fourteen thousand rupees', not '14000 rupees' or 'Rs. 14,000'"
        if self.mixes_english():
            # How Indian telecallers say prices, in any language; the voice reads English number words best.
            return (
                f"{rule} Say numbers in English words written in English letters, in every language, the way people "
                f"do on calls: {english}, and 'one lakh fifty thousand', not '150000'."
            )
        hindi = "in Hindi write 'चौदह हज़ार रुपये', not '14000 रुपये'"
        if self.auto_detect_language:
            return f"{rule} Use the words of the language you are replying in: {english}; {hindi}."
        if self.language == "en-IN":
            return f"{rule} For example, {english}, and 'one lakh fifty thousand', not '150000'."
        example = f" For example, {hindi}." if self.language == "hi-IN" else ""
        return f"{rule} Write the number words in {LANGUAGES[self.language]}, in {SCRIPTS[self.language]}.{example}"

    def system_prompt(self) -> str:
        """Instructions plus the voice rules: Sarvam's production guide and the agent's speaking style."""
        language_rule = self.language_rule()
        rules = [
            "You are speaking on a live voice call.",
            "Respond in natural spoken language. Never use markdown, bullet points, lists or emoji.",
            LENGTH_RULES[self.reply_length],
            self.language_rule(examples=False),
            # Everything below is read aloud by the voice, so write it the way it is spoken.
            TONE_RULES[self.tone],
            APOLOGY_RULE,
            self.number_rule(),
            "Read phone numbers, OTPs, PINs, account numbers and other codes one digit at a time, written "
            "as words, with a short pause (a comma) between groups of digits.",
            "Write times and dates as spoken words, like 'ten thirty in the morning' or 'fifth of March', "
            "and spell out abbreviations and symbols, like 'doctor' for 'Dr.' and 'percent' for '%'.",
        ]
        if not self.auto_detect_language:  # (the language rule explains the note when following the caller)
            rules.append(
                "Each caller message ends with a short system note in square brackets. It is from the system, not "
                "the caller: follow it, and never mention, repeat or answer it."
            )
        if self.end_call_enabled:
            rules.append(
                "Call the end_call tool only after the caller clearly says goodbye, asks to end the call, "
                "or confirms they need nothing else. Never call it right after the caller answers your "
                "question or gives you information; reply to them instead."
            )
        # The language rule goes first as well: the instructions are often written in English.
        return (
            f"LANGUAGE: {language_rule}\n\n"
            + self.instructions.strip()
            + "\n\nVoice rules:\n"
            + "\n".join(f"- {r}" for r in rules)
        )

    def reply_reminder(self) -> str:
        """Reply length and tone, repeated on every turn."""
        start = " Start with the answer or your next question." if self.tone == "professional" else ""
        return LENGTH_REMINDERS[self.reply_length] + start

    def language_tracker(self) -> LanguageTracker | None:
        """Follows the caller's language on a call or chat test; None if the agent doesn't."""
        if not self.auto_detect_language:
            return None
        return LanguageTracker(self.language, self.follow_languages(), mixed=self.mixes_english(), reminder=self.reply_reminder())

    def reply_note(self, tracker: LanguageTracker | None = None) -> str:
        """The note on the caller's latest message in every request to the AI model: which language to
        reply in and how to write it, then length and tone. Not stored in the conversation."""
        if tracker is not None:
            return tracker.reply_note()
        return system_note([f"Reply {how_to_write(self.language, self.mixes_english())}.", self.reply_reminder()])
