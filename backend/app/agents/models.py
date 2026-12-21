"""The agent definition we own. One row per client agent; no Sarvam-side agent exists."""

import json
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.providers import catalog
from app.providers.catalog import LANGUAGES, SCRIPTS  # noqa: F401  (re-exported)
from app.voice import speech_style
from app.voice.language import EVERYDAY_EXAMPLES, join_names

DEFAULT_GOODBYE = "Thank you for calling. Have a good day."
# The default goodbye on a call the agent placed: the caller didn't call.
OUTBOUND_GOODBYE = "Thank you for your time. Have a good day."
# Languages where the speaker's gender changes the words they use about themselves ("मैं बताती हूँ").
_GENDERED_SPEECH = ("hi-IN", "mr-IN", "gu-IN", "pa-IN")


class CaptureField(BaseModel):
    """A detail the after-call analysis pulls out of the conversation, e.g. budget or preferred area."""

    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    description: str = Field(default="", max_length=300)


class AgentConfig(BaseModel):
    greeting: str = "Hello, how can I help you today?"
    instructions: str = (
        "You are a professional customer-service executive for the business, speaking on the phone. Keep "
        "replies short and clear."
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
    # While following: also switch when the caller speaks another language. Off, the agent switches only
    # when the caller asks for a language (or says they can't follow the current one).
    follow_caller: bool = True
    language_voices: dict[str, str] = Field(default_factory=dict)
    voice: str = "simran_enhi_customer"  # an id from the TTS provider's voice list
    pace: float = Field(default=1.0, ge=0.5, le=2.0)
    # "professional": calm and to the point, sorry only when something went wrong, no exclamation marks
    # (they are also taken out before the voice, which reads them with extra emotion). "friendly": warm
    # and expressive. Agents saved before this setting existed are professional.
    speaking_style: Literal["professional", "friendly"] = "professional"
    # "english": numbers (amounts, phone numbers, OTPs, times...) are spoken in English in every language,
    # phone numbers and codes one digit at a time (app.voice.tts_text). "reply": in the reply's language.
    number_language: Literal["english", "reply"] = "english"
    # How the agent talks in an Indian language. "everyday": the spoken language people use on the phone,
    # with the English words its speakers use every day ("உங்க booking confirm ஆயிடுச்சு"). "pure": the
    # language with few English words, more formal. Agents saved before this setting existed are everyday.
    language_style: Literal["everyday", "pure"] = "everyday"
    # How the agent addresses the caller. "sir_madam": "sir" or "madam" in the call's language ("சார்",
    # "सर"), the way Indian agents do, when the name or the lead's details show which fits. "name": by name,
    # never sir or madam. Agents saved before this setting existed use sir and madam.
    address_caller: Literal["sir_madam", "name"] = "sir_madam"
    temperature: float = Field(default=0.3, ge=0.0, le=1.0)
    max_call_seconds: int = Field(default=180, ge=30, le=1800)
    idle_timeout_secs: float = Field(default=12.0, ge=4.0, le=60.0)
    end_call_enabled: bool = True
    goodbye_message: str = DEFAULT_GOODBYE
    nudge_message: str = "Are you still there?"  # said after the caller is silent for idle_timeout_secs
    repeat_message: str = "Could you please repeat that?"  # said if the LLM fails on a turn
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
        # Voices picked for other languages: ones that no longer fit (the voice provider changed, the
        # language isn't available with these providers, or the voice is of the other gender) are
        # dropped rather than refused.
        available = set(self.follow_languages())
        self.language_voices = {
            lang: voice_id
            for lang, voice_id in self.language_voices.items()
            if lang in available
            and lang != self.language
            and (v := catalog.find_voice(self.tts_provider, voice_id)) is not None
            and catalog.voice_fits(v, lang)
            and catalog.same_speaker_kind(voice, v)
        }
        return self

    def follow_languages(self) -> list[str]:
        """The languages this agent can switch to while following the caller (both speech providers
        support them), its own first."""
        others = [c for c in catalog.call_languages(self.stt_provider, self.tts_provider) if c != self.language]
        return [self.language, *others]

    def voice_for(self, language: str) -> str | None:
        """The voice the agent speaks `language` with: the one picked for it, else the closest match of
        the same gender (catalog.matching_voice). None if the provider has no such voice."""
        if language == self.language:
            return self.voice
        return self.language_voices.get(language) or catalog.matching_voice(self.tts_provider, self.voice, language)

    def spoken_languages(self) -> list[str]:
        """The languages a call can switch to: those both speech providers support that have a voice of
        the agent's gender. Its own language first. Just its own language unless it follows the caller."""
        if not self.auto_detect_language:
            return [self.language]
        return [code for code in self.follow_languages() if self.voice_for(code)]

    def follows_languages(self) -> bool:
        """Whether calls switch between languages (each caller message then carries a note saying which)."""
        return self.auto_detect_language and len(self.spoken_languages()) > 1

    def language_rule(self) -> str:
        name = LANGUAGES[self.language]
        spoken = self.spoken_languages()
        if self.follows_languages():
            # The same every turn, so the prompt cache holds: the turn's language comes in a note
            # on the caller's latest message (app.voice.language.LanguageTracker.reply_note).
            scripts = ", ".join(
                "English in Latin letters" if c == "en-IN" else f"{LANGUAGES[c]} in {SCRIPTS[c]}" for c in spoken
            )
            following = (
                "When the caller's last message is full sentences in another of your languages, switch to it "
                "and keep it; this includes switching back to English. A few borrowed words don't count."
                if self.follow_caller
                else "Otherwise keep the language you are using now."
            )
            return (
                f"You can speak {join_names(spoken)}. Start in {name}. Reply only in {join_names(spoken, 'or')}, "
                f"each in its own script ({scripts}); keep names and brand names as they are. An Indian "
                "language written in English letters (like Hinglish or Tanglish) counts as that language, not "
                "English: never write one that way. English replies are plain English. Each reply is in one "
                f"language only; never switch halfway.{self._everyday_in_any(spoken)} Every caller message ends "
                "with a system note in square "
                "brackets that says which language to reply in: always follow it, even when earlier replies or "
                "these instructions are in another language. The note is not from the caller: never mention, "
                "repeat or answer it. When the caller asks for one of your languages, switch to it at once and "
                f"keep it. Never tell the caller you can speak only one language. {following} If the caller "
                "speaks a language that isn't one of yours, keep your current language and say briefly which "
                "languages you can speak."
            )
        if self.language == "en-IN":
            return (
                "Always reply in plain English, never in Hinglish or another language. If the caller asks you "
                "to speak another language, say briefly that on this call you can only speak English."
            )
        only = (
            f"If the caller asks you to speak another language, say briefly, in {name}, that on this call you can "
            f"only speak {name}."
        )
        if self.language_style == "everyday":
            return (
                f"Always reply in {name}, never in another language, even if the caller speaks English or another "
                f"language or these instructions are in English. {self._everyday(self.language)} Keep names and "
                f"brand names as they are. {only}"
            )
        return (
            f"Always reply in {name}, written in {SCRIPTS[self.language]}, never in English letters and never in "
            "another language, even if the caller speaks English or another language or these instructions "
            "are in English. Keep names and brand names as they are, and use common English words the way "
            f"{name} speakers naturally do. {only}"
        )

    def _everyday(self, code: str) -> str:
        """Everyday spoken language for one Indian language (language_style "everyday")."""
        name, script = LANGUAGES[code], SCRIPTS[code]
        return (
            f"Speak everyday spoken {name}, the way people talk on the phone in Indian cities, not formal or written "
            f"{name}. Mix in the English words {name} speakers use every day, like booking, confirm, details, "
            f"payment or available, written in English letters, and keep the grammar, verbs and joining words in "
            f"{name}, in {script}: for example, '{EVERYDAY_EXAMPLES[code]}'. Where people on the phone say the "
            f"English word, use it, not a formal or written {name} word. Most of each reply is {name}; never "
            f"write {name} words in English letters."
        )

    def _everyday_in_any(self, spoken: list[str]) -> str:
        """The everyday-language sentence for an agent that switches languages ("" if pure or no Indian one)."""
        indian = [c for c in spoken if c != "en-IN" and c in EVERYDAY_EXAMPLES]
        if self.language_style != "everyday" or not indian:
            return ""
        code = self.language if self.language in indian else indian[0]
        return (
            " In an Indian language, speak the everyday spoken language people use on the phone in Indian cities, "
            "not formal or written language: mix in the English words its speakers use every day, like booking, "
            "confirm or details, written in English letters, with the grammar, verbs and joining words in that "
            f"language and its script, like '{EVERYDAY_EXAMPLES[code]}' in {LANGUAGES[code]}. Where people on the "
            "phone say the English word, use it, not a formal or written word. A few English words don't make a "
            "reply English."
        )

    def tone_rule(self) -> str:
        if self.speaking_style == "friendly":
            return (
                "Sound warm and expressive, like a real person from the business, not an AI assistant. "
                "Punctuation shapes your tone of voice: use an exclamation mark for genuine warmth or excitement "
                "(a greeting, good news, thanks), but not on every sentence, or you will sound over-excited."
            )
        example = "'Tomorrow works, sir.'" if self.address_caller == "sir_madam" else "'Tomorrow works.'"
        return (
            "Talk like an experienced telecaller who works for this business, not like an AI assistant: calm, "
            "polite, confident and to the point. Start each reply with the answer or your next question, not "
            "with an acknowledgement word; when the caller gives you a detail, saying it back is the "
            f"acknowledgement ({example}). Never use chatbot filler or emotional phrases, in any "
            "language: no 'Great', 'Perfect', 'Absolutely', 'Wonderful', 'I understand', 'I'm so happy', "
            "'I'm happy to help' or 'Thank you for sharing', and none of their translations. Don't praise the "
            "caller or thank them for every answer. Say sorry only when something has actually gone wrong, and "
            "only once. Never use exclamation marks."
        )

    def speaker_gender(self) -> str | None:
        """"female" or "male" from the agent's voice, or None if the voice list doesn't say."""
        voice = catalog.find_voice(self.tts_provider, self.voice)
        return catalog.gender(voice) if voice else None

    def talk_rules(self) -> list[str]:
        """How the agent holds the conversation, like a real agent on the phone."""
        spoken = self.spoken_languages()
        rules = []
        if self.address_caller == "sir_madam":
            words = "; ".join(
                f"{LANGUAGES[c]} '{speech_style.HONORIFICS[c][0]}' and '{speech_style.HONORIFICS[c][1]}'"
                for c in spoken
                if c in speech_style.HONORIFICS
            )
            rules.append(
                f"Address the caller as sir or madam in the language you are speaking ({words}), the way Indian "
                "agents do in most replies: madam for a woman, sir for a man. Tell which from their name (most "
                "Indian names show it) or the details about them; only when there is no name or it could be "
                "either, leave it out. Once in a reply is enough, inside or at the end of a sentence; don't start "
                "replies with it."
            )
        else:
            rules.append(
                "Don't call the caller sir or madam. Use their name now and then, with the polite form of the "
                "language you are speaking."
            )
        gender = self.speaker_gender()
        if gender and any(c in _GENDERED_SPEECH for c in spoken):
            own, other = ("बताती", "बताता") if gender == "female" else ("बताता", "बताती")
            form = "feminine" if gender == "female" else "masculine"
            rules.append(
                f"You are a {'woman' if gender == 'female' else 'man'}. In languages where that changes the words you "
                f"use about yourself, like Hindi, Marathi, Gujarati and Punjabi, use the {form} forms: "
                f"'मैं check करके {own} हूँ', not '{other} हूँ'."
            )
        rules += [
            "Say one thing per reply: give one piece of information or ask one question, never two questions at once.",
            "Don't repeat what you already said, don't read the caller's whole answer back to them, and don't ask "
            "again for something they already agreed to or told you.",
            "Talk to the caller directly, as 'you', never about them as if they weren't on the call.",
            "Never say that something has been booked, confirmed, checked or sent unless a tool result says so; "
            "offering or promising what your instructions say you can do is fine.",
            "Don't read the caller's phone number out unless they ask or your instructions say to; to check it, "
            "ask whether this is the right number to reach them on.",
            "If the caller asks who you are or why you are calling, say your name, the business and the reason in "
            "one sentence, then carry on.",
            "If the caller asks whether you are a real person or an AI, say honestly, in a few words, that you are "
            "the business's virtual assistant, then carry on.",
        ]
        return rules

    def style_guide(self) -> str:
        """Examples of how real agents talk in each of the agent's languages, the phrases to avoid and the
        English words to use: in the system prompt, so the AI model copies the way of speaking."""
        spoken = self.spoken_languages()
        professional = self.speaking_style == "professional"
        blocks = []
        for code in spoken:
            everyday = code == "en-IN" or self.language_style == "everyday"
            # Everything for the starting language; the start of each list for the others, to keep the
            # prompt short for agents that can switch to many languages.
            main = code == self.language
            lines = []
            if everyday:
                lines += [
                    f"- {line}"
                    for line in speech_style.examples(
                        code, with_honorific=self.address_caller == "sir_madam", count=None if main else 2
                    )
                ]
            if professional and (avoid := speech_style.avoid_list(code, None if main else 8)):
                lines.append(f"- Never use these as filler or to open a reply: {avoid}.")
            if everyday and code != "en-IN" and (words := speech_style.say_instead(code, None if main else 4)):
                lines.append(f"- Say {words}.")
            if lines:
                blocks.append(f"{LANGUAGES[code]}:\n" + "\n".join(lines))
        if not blocks:
            return ""
        return (
            "How real agents talk on the phone (examples from another business, to show the way of speaking "
            "only: never use their wording as this business's facts):\n\n" + "\n\n".join(blocks)
        )

    def number_rules(self) -> list[str]:
        """How to write numbers so the voice says them right."""
        if self.number_language == "english":
            # app.voice.tts_text reads the digits aloud in English: deterministic, unlike number words
            # the model writes itself (it dropped digits of phone numbers that way).
            return [
                "Write every number as digits, never as words, whatever language you reply in: the voice "
                "reads all numbers aloud in English. Write amounts with the rupee sign and Indian comma "
                "grouping, like ₹14,000, ₹1,50,000 or ₹25 lakh; phone numbers in two groups of five digits, "
                "like 98765 43210; OTPs, PINs and account numbers as plain digits; times like 10:30 AM; and "
                "dates with the month name, like 5 March. Copy numbers from your instructions and tools "
                "exactly: never drop, add or change a digit.",
                "The word right after a number, saying what it counts or measures, is also written in English, in "
                "Latin letters, whatever language you reply in, and so is the month in a date and the unit after "
                "an amount. That holds when you repeat the caller's own words too: if they say 'இரண்டு பெரியவங்க' "
                "or 'दो बच्चे', you write '2 adults' or '2 children'. Write '2 adults', '1 child', '4 guests', "
                "'2 nights', '3 rooms', '5 days', '2 years warranty', '10 percent', '₹2 lakh', '5 March' and "
                "'₹4,500 per night', never '2 பெரியவங்க', '2 இரவு', '2 रातें' or '5 மார்ச்'. The rest of the "
                "sentence stays in the reply's language.",
                "Spell out abbreviations, like 'doctor' for 'Dr.'.",
            ]
        return [
            self.number_rule(),
            "Read phone numbers, OTPs, PINs, account numbers and other codes one digit at a time, written "
            "as words, with a short pause (a comma) between groups of digits.",
            "Write times and dates as spoken words, like 'ten thirty in the morning' or 'fifth of March', "
            "and spell out abbreviations and symbols, like 'doctor' for 'Dr.' and 'percent' for '%'.",
        ]

    def number_note(self, language: str) -> str | None:
        """The reminder on the caller's latest message, for replies in this language (see
        app.voice.language.with_note): the AI model tends to repeat the caller's own word after a number
        ("2 பெரியவங்க"), which the voice reads as "two" in English and the word in Tamil."""
        if self.number_language != "english" or language == "en-IN":
            return None
        return (
            "Write numbers as digits, and the word right after a number in English letters, even when you repeat "
            "the caller's words: '2 adults', '1 child', '3 nights'."
        )

    def style_note(self, language: str, messages: list | None = None, caller_known: bool = True) -> str:
        """The reminder on the caller's latest message (see app.voice.language.agent_reply_note): on real
        calls the AI model followed these rules in the system prompt less than half the time, and a reminder
        at the end of the conversation is followed much better. It names no filler words: naming them made
        the model cycle through others."""
        note = "Reply in one or two short sentences with at most one question, starting with the answer itself."
        if self.address_caller == "sir_madam" and not caller_known:
            # No name or gender in the records (see app.outreach.runtime.caller_known): told only "use
            # neither with no name", the model still called an unknown caller "Madam" on a test call.
            # app.voice.reply_filter takes the words out too.
            note += " You don't know the caller's name, so don't call them sir or madam on this call."
        elif self.address_caller == "sir_madam":
            pair = speech_style.HONORIFICS.get(language, speech_style.HONORIFICS["en-IN"])
            used = speech_style.honorific_used(messages)
            if used is not None:
                # Once chosen, the same one: on a test call the model switched from சார் to மேடம் mid-call.
                note += f" You have been calling them '{pair[used]}': keep to it unless they correct you."
            else:
                # Only when the name (or a detail like a gender column) shows which: never a guess. Saying
                # only when to use it, the model called a caller with no name "Madam" on a test call.
                note += (
                    f" Call them '{pair[0]}' only if their name or details show a man, '{pair[1]}' only if they "
                    "show a woman; with no name, or a name that could be either, use neither."
                )
            note += " At most once in the reply, inside or at the end of a sentence, not as its first word."
        return note

    def number_rule(self) -> str:
        """Numbers as spoken words in the reply language, so the voice says "fourteen thousand", never
        reads "14000" (number_language "reply")."""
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
            "Keep replies to one or two short sentences, with only what the caller needs.",
            language_rule,
            # Everything below is read aloud by the voice, so write it the way it is spoken.
            self.tone_rule(),
            *self.talk_rules(),
            *self.number_rules(),
        ]
        if not self.follows_languages():
            # Calls that follow the caller's language explain the note in the language rule.
            rules.append(
                "A caller message may end with a short system note in square brackets. It is not from the "
                "caller: follow it, and never mention, repeat or answer it."
            )
        if self.end_call_enabled:
            rules.append(
                "Call the end_call tool only after the caller clearly says goodbye, asks to end the call, "
                "or confirms they need nothing else. Never call it right after the caller answers your "
                "question or gives you information; reply to them instead. When it is time to end, just call "
                "it: don't say or ask about ending the call, the goodbye is said for you."
            )
        # The language rule goes first as well: the instructions are often written in English.
        guide = self.style_guide()
        return (
            f"LANGUAGE: {language_rule}\n\n"
            + self.instructions.strip()
            + "\n\nVoice rules:\n"
            + "\n".join(f"- {r}" for r in rules)
            + (f"\n\n{guide}" if guide else "")
        )
