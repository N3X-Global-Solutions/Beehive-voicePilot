"""The agent definition we own. One row per client agent; no Sarvam-side agent exists."""

import json
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.providers import catalog
from app.providers.catalog import LANGUAGES, SCRIPTS  # noqa: F401  (re-exported)
from app.voice.language import join_names, tag_for


class CaptureField(BaseModel):
    """A detail the after-call analysis pulls out of the conversation, e.g. budget or preferred area."""

    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    description: str = Field(default="", max_length=300)


class AgentConfig(BaseModel):
    greeting: str = "Hello! How can I help you today?"
    instructions: str = (
        "You are a friendly, helpful voice assistant. Keep replies short and conversational."
    )
    # One provider per part of the pipeline (see app/providers/catalog.py).
    stt_provider: Literal["sarvam", "navana", "gnani"] = "sarvam"
    llm_provider: Literal["sarvam", "gnani"] = "sarvam"
    tts_provider: Literal["sarvam", "navana", "gnani", "plivo"] = "sarvam"
    language: str = "en-IN"
    # Follow the caller's language: reply in the language the caller speaks or asks for (see
    # app.voice.language). The voice switches with it: language_voices picks the voice for a language
    # the agent's own voice can't speak; unset languages get the closest match (catalog.matching_voice).
    auto_detect_language: bool = False
    # While following the caller: "follow" switches when the caller speaks another language or asks
    # for one; "on_request" only when they ask (or say they can't understand the current one).
    language_switching: Literal["follow", "on_request"] = "follow"
    language_voices: dict[str, str] = Field(default_factory=dict)
    voice: str = "simran_enhi_customer"  # an id from the TTS provider's voice list
    pace: float = Field(default=1.0, ge=0.5, le=2.0)
    temperature: float = Field(default=0.3, ge=0.0, le=1.0)
    max_call_seconds: int = Field(default=180, ge=30, le=1800)
    idle_timeout_secs: float = Field(default=12.0, ge=4.0, le=60.0)
    end_call_enabled: bool = True
    goodbye_message: str = "Thank you for calling. Goodbye!"
    nudge_message: str = "Are you still there?"  # said after the caller is silent for idle_timeout_secs
    repeat_message: str = "Sorry, could you say that again?"  # said if the LLM fails on a turn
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
        support them), its own first."""
        others = [c for c in catalog.call_languages(self.stt_provider, self.tts_provider) if c != self.language]
        return [self.language, *others]

    def voice_for(self, language: str) -> str:
        """The voice the agent speaks `language` with."""
        if language == self.language:
            return self.voice
        return (
            self.language_voices.get(language)
            or catalog.matching_voice(self.tts_provider, self.voice, language)
            or self.voice
        )

    def language_rule(self) -> str:
        name = LANGUAGES[self.language]
        if self.auto_detect_language:
            # The same every turn, so the prompt cache holds. The model chooses each reply's language
            # and names it in a tag the code reads to switch the voice (app.voice.language).
            languages = self.follow_languages()
            tags = ", ".join(tag_for(c) for c in languages)
            if self.language_switching == "on_request":
                spoken = (
                    "Otherwise keep to the language your last reply was in, whatever language the caller speaks: "
                    "switch only when they ask for a language, or say they can't understand you."
                )
                after_request = "keep to it, even when they speak another language, until they ask for another one"
            else:
                spoken = (
                    "Otherwise reply in the language the caller is speaking: when they say a whole sentence in "
                    "another of your languages, switch to it."
                )
                after_request = (
                    "keep to it even if they mix in words of another language, until they ask for another one or "
                    "clearly carry on speaking another language"
                )
            return (
                f"You can speak {join_names(languages)}. Begin every reply with the name of the "
                f"language you are replying in, in angle brackets: {tags}. The tag is not spoken. Choose the language of each reply "
                "like this. When the caller asks for a language, in any words (\"talk in English\", \"can you change "
                "to Telugu?\", \"हिंदी में बोलिए\", \"தமிழ்ல பேசுங்க\"), switch to it at once and don't ask them to "
                f"confirm; {after_request}. When they complain that you haven't switched, or that they can't follow "
                "you, they want the other language: \"you are not changing to English, you are speaking Telugu\" "
                f"means reply in English. {spoken} Speech recognition sometimes writes English in an Indian script, "
                "or an Indian language in English letters, so go by the words, not the letters: \"కెన్ యు చేంజ్ టు "
                "ఇంగ్లీష్?\" is English (\"can you change to English?\"), and \"naaku room kaavaali\" is Telugu. A short "
                "reply (ok, yes, haan, a name or a number) or a few English words inside a sentence never change the "
                "language. If they ask for just one thing in another language, like \"say the number in English\", "
                "give that reply in that language, then go back. Never switch to a language the caller hasn't spoken "
                "or asked for. If they ask for a language you can't speak, say so in a few words and offer the ones "
                "you can. Write the whole reply in the language its tag names: never mix two "
                "Indian languages in one reply, and don't add a sentence in another language. Write it in that "
                "language's own script (English in the Latin alphabet), keeping names and brand names as they are."
            )
        if self.language == "en-IN":
            return "Always reply in English."
        return (
            f"Always reply in {name}, written in {SCRIPTS[self.language]}, even if the caller speaks "
            "English or these instructions are in English. Keep names and brand names as they are, "
            f"and use common English words the way {name} speakers naturally do."
        )

    def number_rule(self) -> str:
        """Numbers as spoken words, so the voice says "fourteen thousand", never reads "14000"."""
        rule = (
            "Never write digits for amounts, prices or quantities. Write them as spoken words, the way a person "
            "says them aloud, using the Indian system of thousand, lakh and crore."
        )
        english = "write 'fourteen thousand rupees', not '14000 rupees' or 'Rs. 14,000'"
        hindi = "in Hindi write 'चौदह हज़ार रुपये', not '14000 रुपये'"
        if self.auto_detect_language:
            return f"{rule} Use the words of the language you are replying in: {english}; {hindi}."
        if self.language == "en-IN":
            return f"{rule} For example, {english}, and 'one lakh fifty thousand', not '150000'."
        example = f" For example, {hindi}." if self.language == "hi-IN" else ""
        return f"{rule} Write the number words in {LANGUAGES[self.language]}, in {SCRIPTS[self.language]}.{example}"

    def system_prompt(self) -> str:
        """Instructions plus the voice-specific rules from Sarvam's production guide."""
        language_rule = self.language_rule()
        rules = [
            "You are speaking on a live voice call.",
            "Respond in natural spoken language. Never use markdown, bullet points, lists or emoji.",
            "Keep replies to one or two short sentences.",
            language_rule,
            # Everything below is read aloud by the voice, so write it the way it is spoken.
            "Sound warm and expressive, like a real person. Punctuation shapes your tone of voice: use an "
            "exclamation mark for genuine warmth or excitement (a greeting, good news, thanks), but not on "
            "every sentence, or you will sound over-excited.",
            self.number_rule(),
            # The voice reads phone numbers digit by digit in the reply's language (app.voice.tts_text):
            # spelling a long number out in words, the model dropped a digit on a real call.
            "A phone number is not an amount: always write it in digits, exactly as you were given it, like "
            "+91 98765 43210, in every language, and never in words; the voice reads it out one digit at a time "
            "in the language you are speaking. Read OTPs, PINs, account numbers and other codes one digit at a time, "
            "written as words, with a short pause (a comma) between groups of digits.",
            "Write times and dates as spoken words, like 'ten thirty in the morning' or 'fifth of March', "
            "and spell out abbreviations and symbols, like 'doctor' for 'Dr.' and 'percent' for '%'.",
        ]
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
