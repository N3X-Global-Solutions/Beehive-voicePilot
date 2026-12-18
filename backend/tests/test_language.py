"""Following the caller's language: detection, requests, the tracker and the per-agent plan.

Run from backend/:  .venv/bin/python -m unittest discover -s tests -t .
"""

import unittest

from app.agents.models import AgentConfig
from app.providers import catalog, navana
from app.voice.bot import caller_is_closing
from app.voice.indic_roman import key, romanize
from app.voice.language import (
    ENGLISH,
    LanguageTracker,
    detect_language,
    find_mentions,
    normalise_code,
    with_note,
)

TEN = ["ta-IN", "en-IN", "hi-IN", "te-IN", "kn-IN", "mr-IN", "gu-IN", "bn-IN", "pa-IN", "ml-IN"]


def mentions(text: str) -> list[tuple[str, str]]:
    return [(m.language, "asked" if m.requested else "refused" if m.refused else "named") for m in find_mentions(text)]


class DetectLanguage(unittest.TestCase):
    def test_clear_sentences(self):
        self.assertEqual(detect_language("எனக்கு புதுசா ஒரு PC வாங்கணும்.").language, "ta-IN")
        self.assertTrue(detect_language("எனக்கு புதுசா ஒரு PC வாங்கணும்.").clear)
        self.assertEqual(detect_language("मुझे एक नया कंप्यूटर चाहिए").language, "hi-IN")
        self.assertEqual(detect_language("I want to explore the options in gaming PC.").language, ENGLISH)
        self.assertTrue(detect_language("I want to explore the options in gaming PC.").clear)
        self.assertEqual(detect_language("నాకు కొత్త కంప్యూటర్ కావాలి").language, "te-IN")

    def test_short_or_unclear_never_switches(self):
        for text in ("Ok.", "Aa.", "Yes sir", "Haan ji", "சரி", "1,00,000", "India bus English."):
            self.assertFalse(detect_language(text).clear, text)

    def test_indian_languages_in_english_letters(self):
        # Hinglish and Tanglish: the language whose common words they are, never English.
        heard = detect_language("kya aap hindi me baat kar sakte ho")
        self.assertEqual((heard.language, heard.clear), ("hi-IN", True))
        self.assertEqual(detect_language("enna vilai sollunga anna").language, "ta-IN")
        self.assertEqual(detect_language("Gaming laptop chahiye").language, "hi-IN")
        # Only English nouns: says nothing, so the call keeps its language.
        self.assertIsNone(detect_language("Gaming laptop price", current="hi-IN").language)

    def test_fillers_and_numbers_never_switch(self):
        for text in ("Okay thank you", "haan haan ok", "ஆமா சரி", "98765 43210", "fifty thousand"):
            self.assertFalse(detect_language(text).clear, text)

    def test_english_written_in_indian_letters(self):
        for text in ("कैन आई स्विच टू इंग्लिश प्लीज़", "కెన్ యు చేంజ్ టు ఇంగ్లీష్"):
            heard = detect_language(text)
            self.assertEqual((heard.language, heard.clear), (ENGLISH, True), text)

    def test_one_language_in_another_languages_letters(self):
        heard = detect_language("ಕ್ಯಾ ಆಪ್ ಹಿಂದಿ ಮೇ ಬಾತ್ ಕರ್ ಸಕ್ತೇ ಹೇ")  # Hindi in Kannada letters
        self.assertEqual((heard.language, heard.clear), ("hi-IN", True))
        # Kannada letters on a call already in Hindi, with Hindi words: stays Hindi.
        self.assertEqual(detect_language("ಲ್ಯಾಪ್‌ಟಾಪ್ ಭೀ ದಿಖಾಇಯೇ", current="hi-IN").language, "hi-IN")
        # Real Kannada stays Kannada.
        self.assertEqual(detect_language("ನನಗೆ ಹೊಸ ಕಂಪ್ಯೂಟರ್ ಬೇಕು", current="hi-IN").language, "kn-IN")

    def test_mixed_hindi_and_english(self):
        self.assertEqual(detect_language("मुझे gaming laptop चाहिए").language, "hi-IN")

    def test_devanagari_is_hindi_or_marathi(self):
        # Told apart by the words when the agent offers both...
        self.assertEqual(detect_language("मला नवीन संगणक पाहिजे आहे", primary="hi-IN").language, "mr-IN")
        self.assertEqual(detect_language("मुझे नया कंप्यूटर चाहिए", primary="mr-IN").language, "hi-IN")
        # ...else by speech recognition's label, then the call's language.
        text = "संगणक नवीन"
        self.assertEqual(detect_language(text, primary="hi-IN").language, "hi-IN")
        self.assertEqual(detect_language(text, stt_language="mr-IN", primary="hi-IN").language, "mr-IN")
        # Only Hindi offered: Devanagari is Hindi.
        self.assertEqual(detect_language("मला नवीन संगणक पाहिजे आहे", languages=["en-IN", "hi-IN"]).language, "hi-IN")


class FindMentions(unittest.TestCase):
    def test_requests(self):
        cases = {
            "Talk in English, talk in English.": [("en-IN", "asked"), ("en-IN", "asked")],
            "Okay, could you talk in Hindi?": [("hi-IN", "asked")],
            "English please": [("en-IN", "asked")],
            "தமிழ்ல பேசுங்க": [("ta-IN", "asked")],
            "இங்கிலீஷ்ல பேசுங்க": [("en-IN", "asked")],
            "English-ல பேசுங்க": [("en-IN", "asked")],
            "Englishல பேசுங்க": [("en-IN", "asked")],
            "हिंदी में बात कीजिए": [("hi-IN", "asked")],
            "मतलब हिंदी में बोलिए": [("hi-IN", "asked")],
            "Telugu lo matladandi": [("te-IN", "asked")],
            "కన్నడలో మాట్లాడండి": [("kn-IN", "asked")],
            "ಕನ್ನಡದಲ್ಲಿ ಮಾತನಾಡಿ": [("kn-IN", "asked")],
            "മലയാളത്തിൽ സംസാരിക്കൂ": [("ml-IN", "asked")],
            "Could he talk in English or he could also understand?": [("en-IN", "asked")],
        }
        for text, expected in cases.items():
            self.assertEqual(mentions(text), expected, text)

    def test_refusals(self):
        self.assertEqual(mentions("The problem is I couldn't understand you when you're talking in Hindi."), [("hi-IN", "refused")])
        self.assertEqual(mentions("हिंदी में मत बोलो"), [("hi-IN", "refused")])
        self.assertEqual(mentions("Hindi is not okay"), [("hi-IN", "refused")])
        self.assertEqual(mentions("Speak English instead of Hindi"), [("en-IN", "asked"), ("hi-IN", "refused")])
        self.assertEqual(mentions("ஹிந்தி வேண்டாம், தமிழ் போதும்"), [("hi-IN", "refused"), ("ta-IN", "asked")])
        self.assertEqual(mentions("இங்கிலீஷ் புரியல"), [("en-IN", "refused")])

    def test_names_that_are_not_requests(self):
        self.assertEqual(mentions("I'm from Tamil Nadu"), [])
        self.assertEqual(mentions("நான் தமிழ்நாட்டுல இருக்கேன்"), [])
        self.assertEqual(mentions("நான் தமிழ்செல்வன் பேசுறேன்"), [])  # a person's name
        self.assertEqual(mentions("இந்தியாவுல இருந்து பேசுறேன்"), [])  # "India", not "Hindi"
        self.assertEqual(mentions("I studied in an English medium school near my house"), [("en-IN", "named")])


class AcrossScripts(unittest.TestCase):
    """Speech recognition sometimes writes one language in another's letters (a call that opened in
    Kannada got Hindi back in Kannada letters). Requests, names and refusals are still found."""

    def test_romanize(self):
        self.assertEqual(romanize("करते"), "karte")
        self.assertEqual(romanize("কেমন"), "kemon")
        self.assertEqual(romanize("ಕ್ಯಾ ಆಪ್ ಹಿಂದಿ ಮೇ ಬಾತ್ ಕರ್ ಸಕ್ತೇ ಹೇ"), "kyaa aap hindi me baat kar sakte he")
        self.assertEqual(romanize("కెన్ యు చేంజ్ టు ఇంగ్లీష్"), "ken yu chenj tu ingliish")

    def test_keys_match_across_scripts_and_spellings(self):
        self.assertEqual({key("बात"), key("ಬಾತ್"), key("baat")}, {"bat"})
        self.assertEqual({key("ठीक"), key("theek")}, {"tik"})
        self.assertEqual({key("चाहिए"), key("chahiye")}, {"cahie"})

    def test_requests_in_other_letters(self):
        self.assertEqual(mentions("కెన్ యు చేంజ్ టు ఇంగ్లీష్?"), [("en-IN", "asked")])
        self.assertEqual(mentions("ಕ್ಯಾ ಆಪ್ ಹಿಂದಿ ಮೇ ಬಾತ್ ಕರ್ ಸಕ್ತೇ ಹೇ"), [("hi-IN", "asked")])
        self.assertEqual(mentions("ವಾಟ್ ಅಬೌಟ್ ಇಂಗ್ಲಿಷ್"), [("en-IN", "asked")])

    def test_complaint_about_not_switching_is_a_request(self):
        # 18 Dec: the caller said what the agent was doing wrong, in English and in Telugu letters.
        for text in (
            "you are not changing to English, you are speaking in Telugu only",
            "యు ఆర్ నాట్ చేంజింగ్ టు ఇంగ్లీష్, యు ఆర్ స్పీకింగ్ ఇన్ తెలుగు ఓన్లీ",
        ):
            self.assertEqual(mentions(text), [("en-IN", "asked"), ("te-IN", "named")], text)
        self.assertEqual(mentions("Why are you not speaking in Tamil?"), [("ta-IN", "asked")])
        # Still a refusal when it's about the caller: "I don't speak Hindi".
        self.assertEqual(mentions("I don't speak Hindi"), [("hi-IN", "refused")])

    def test_tracker_switches_on_a_request_in_other_letters(self):
        tracker = LanguageTracker("kn-IN", TEN)
        turn = tracker.observe("ಕ್ಯಾ ಆಪ್ ಹಿಂದಿ ಮೇ ಬಾತ್ ಕರ್ ಸಕ್ತೇ ಹೇ")
        self.assertEqual((turn.language, turn.reason), ("hi-IN", "asked"))
        # Kannada letters that are Hindi words keep the call in Hindi.
        self.assertEqual(tracker.observe("ಲ್ಯಾಪ್‌ಟಾಪ್ ಭೀ ದಿಖಾಇಯೇ").language, "hi-IN")


class FollowCaller(unittest.TestCase):
    def test_off_switches_only_when_asked(self):
        tracker = LanguageTracker("en-IN", TEN, follow=False)
        turn = tracker.observe("मुझे एक नया कंप्यूटर चाहिए")
        self.assertEqual((turn.language, turn.switched), ("en-IN", False))
        self.assertEqual(turn.heard, "hi-IN")
        self.assertIn("only switches when asked", turn.why)
        self.assertEqual(tracker.observe("Hindi mein baat kijiye").language, "hi-IN")

    def test_off_still_leaves_a_language_the_caller_cant_follow(self):
        tracker = LanguageTracker("hi-IN", TEN, follow=False)
        self.assertEqual(tracker.observe("I can't understand Hindi").reason, "complained")

    def test_on_follows_hinglish(self):
        tracker = LanguageTracker("en-IN", TEN)
        turn = tracker.observe("kya aap hindi me baat kar sakte ho")
        self.assertEqual(turn.language, "hi-IN")
        self.assertEqual(LanguageTracker("en-IN", TEN).observe("Gaming laptop chahiye mujhe").language, "hi-IN")

    def test_turn_says_why(self):
        tracker = LanguageTracker("hi-IN", TEN)
        turn = tracker.observe("Okay thank you")
        self.assertEqual((turn.language, turn.reason), ("hi-IN", "kept"))
        self.assertTrue(turn.why.startswith("kept"))

    def test_speech_recognition_codes(self):
        self.assertEqual(normalise_code("od-IN"), "or-IN")
        self.assertEqual(normalise_code("ta"), "ta-IN")
        self.assertEqual(normalise_code("hi-IN"), "hi-IN")
        self.assertIsNone(normalise_code("unknown"))
        self.assertIsNone(normalise_code(None))


class Closing(unittest.TestCase):
    def test_cut_the_call_in_every_language(self):
        for text in (
            "नहीं, कॉल कट करिए", "phone rakh do", "கால் கட் பண்ணுங்க", "కాల్ కట్ చేయండి", "ಕಾಲ್ ಕಟ್ ಮಾಡಿ",
            "കോൾ കട്ട് ചെയ്യൂ", "কল কাট করুন", "કોલ કટ કરો", "ਕਾਲ ਕੱਟ ਕਰੋ", "ଫୋନ୍ ରଖନ୍ତୁ", "फोन ठेवा", "cut the call",
        ):
            self.assertTrue(caller_is_closing(text), text)
        self.assertFalse(caller_is_closing("What is the price of the gaming laptop?"))


class Tracker(unittest.TestCase):
    def test_the_call_that_went_wrong(self):
        """A real call (Dec 2026) where the agent kept replying in Tamil/Hindi after the caller asked for English."""
        tracker = LanguageTracker("ta-IN", TEN)
        call = [
            ("பாரதி, என்ன? எதுக்கு கூப்பிட்டீங்க எனக்கு?", "ta-IN"),
            ("எனக்கு புதுசா ஒரு PC வாங்கணும்.", "ta-IN"),
            ("Bharati, I do have a foreigner with me. Could he talk in English or he could also understand?", "en-IN"),
            ("Talk in English, talk in English.", "en-IN"),
            ("India bus English.", "en-IN"),
            ("Okay, could you talk in Hindi?", "hi-IN"),
            ("I want to explore the options in gaming PC.", "hi-IN"),  # asked for Hindi: one English sentence doesn't undo it
            ("मेरा बजट 1 लाख।", "hi-IN"),
            ("The problem is I couldn't understand you when you're talking in Hindi.", "en-IN"),
            ("Aa.", "en-IN"),
            ("இல்லை, தமிழில் பேசினா கூட ஓகே தான். என்ன சொன்னீங்க? பட்ஜெட் 1,00,000-ன்னா நல்ல பிசி வாங்கலாம்னு சொன்னீங்களா?", "ta-IN"),
        ]
        for text, expected in call:
            self.assertEqual(tracker.observe(text).language, expected, text)

    def test_follows_the_spoken_language_without_a_request(self):
        tracker = LanguageTracker("ta-IN", TEN)
        self.assertEqual(tracker.observe("What is the price of the gaming PC?").language, ENGLISH)
        self.assertEqual(tracker.observe("சரி, அதோட விலை என்ன சொல்லுங்க").language, "ta-IN")
        for short in ("ok", "yes", "haan ji", "PC"):
            self.assertEqual(tracker.observe(short).language, "ta-IN", short)

    def test_a_request_sticks_until_two_clear_sentences(self):
        tracker = LanguageTracker("ta-IN", TEN)
        tracker.observe("Please speak in Hindi")
        self.assertEqual(tracker.observe("I want a gaming PC for my son.").language, "hi-IN")
        self.assertEqual(tracker.observe("What is the price of that one?").language, ENGLISH)

    def test_a_language_the_agent_cannot_speak(self):
        tracker = LanguageTracker("ta-IN", ["ta-IN", "en-IN"])
        turn = tracker.observe("Can you speak Punjabi?")
        self.assertEqual(turn.language, "ta-IN")
        self.assertEqual(turn.unavailable, "pa-IN")
        note = tracker.reply_note()
        self.assertIn("Punjabi", note)
        self.assertIn("Tamil or English", note)

    def test_complaint_about_the_main_language(self):
        tracker = LanguageTracker("ta-IN", TEN)
        turn = tracker.observe("Sorry, I don't understand Tamil")
        self.assertEqual((turn.language, turn.reason, turn.left), (ENGLISH, "complained", "ta-IN"))

    def test_reply_note(self):
        tracker = LanguageTracker("ta-IN", TEN)
        tracker.observe("Talk in English please")
        note = tracker.reply_note()
        self.assertTrue(note.startswith("[System note, not said by the caller:"))
        self.assertIn("asked you to speak English", note)
        self.assertIn("Reply in English, using only the Latin alphabet.", note)
        tracker.observe("How much is it?")
        self.assertNotIn("asked you", tracker.reply_note())
        self.assertIn("Reply in English", tracker.reply_note())


class WithNote(unittest.TestCase):
    def test_note_goes_on_the_latest_caller_message_only(self):
        messages = [
            {"role": "system", "content": "prompt"},
            {"role": "user", "content": "first"},
            {"role": "assistant", "content": "reply"},
            {"role": "user", "content": "second"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "1"}]},
            {"role": "tool", "tool_call_id": "1", "content": "{}"},
        ]
        out = with_note(messages, "[note]")
        self.assertEqual(out[3]["content"], "second\n\n[note]")
        self.assertEqual(out[1]["content"], "first")
        self.assertEqual(messages[3]["content"], "second")  # the stored conversation is untouched
        self.assertIs(out[5], messages[5])
        self.assertIs(with_note(messages, None), messages)

    def test_list_content(self):
        out = with_note([{"role": "user", "content": [{"type": "text", "text": "hi"}]}], "[note]")
        self.assertEqual(out[0]["content"][-1], {"type": "text", "text": "[note]"})


class AgentPlan(unittest.TestCase):
    def sarvam(self, **kw):
        base = dict(language="ta-IN", voice="aravind_ta_ads", stt_provider="sarvam", tts_provider="sarvam", auto_detect_language=True)
        return AgentConfig(**{**base, **kw})

    def test_prompt_rule_is_the_same_every_turn(self):
        cfg = self.sarvam()
        rule = cfg.language_rule()
        self.assertIn("Start in Tamil", rule)
        self.assertIn("system note in square brackets", rule)
        self.assertEqual(rule, cfg.language_rule())
        self.assertTrue(cfg.system_prompt().startswith(f"LANGUAGE: {rule}"))

    def test_fixed_language_rule(self):
        cfg = self.sarvam(auto_detect_language=False)
        self.assertIn("Always reply in Tamil", cfg.language_rule())
        self.assertIn("you can only speak Tamil", cfg.language_rule())
        self.assertEqual(cfg.spoken_languages(), ["ta-IN"])

    def test_following_rule(self):
        rule = self.sarvam().language_rule()
        for sentence in (
            "counts as that language, not English",
            "Each reply is in one language only",
            "Never tell the caller you can speak only one language",
            "keep names and brand names as they are",
            "When the caller's last message is full sentences in another of your languages",
        ):
            self.assertIn(sentence, rule)
        self.assertIn("Otherwise keep the language you are using now", self.sarvam(follow_caller=False).language_rule())

    def test_number_and_tone_rules_unchanged_when_following(self):
        prompt = self.sarvam().system_prompt()
        self.assertIn("Write every number as digits", prompt)
        self.assertIn("Never use exclamation marks", prompt)

    def test_language_voices_drop_what_no_longer_fits(self):
        cfg = self.sarvam(language_voices={"en-IN": "dev_en_conversational", "hi-IN": "not-a-voice", "xx": "y", "ta-IN": "gokul_ta_narration"})
        self.assertEqual(cfg.language_voices, {"en-IN": "dev_en_conversational"})
        self.assertEqual(cfg.voice_for("en-IN"), "dev_en_conversational")
        self.assertEqual(cfg.voice_for("ta-IN"), "aravind_ta_ads")
        # A voice of the other gender is dropped too: Aravind is a man, Aditi a woman.
        self.assertEqual(self.sarvam(language_voices={"en-IN": "aditi_en_stories"}).language_voices, {})

    def test_voice_for_each_provider(self):
        # Navana: every voice speaks every language, so the voice never changes.
        nav = AgentConfig(language="ta-IN", voice="kayal", stt_provider="navana", tts_provider="navana", auto_detect_language=True)
        self.assertEqual({nav.voice_for(c) for c in nav.follow_languages()}, {"kayal"})
        # Sarvam: the same speaker when they have the language (Ishita speaks Hindi, English and Marathi).
        sarvam = AgentConfig(language="hi-IN", voice="ishita_hi_banking", stt_provider="sarvam", tts_provider="sarvam", auto_detect_language=True)
        for language in ("en-IN", "mr-IN"):
            voice = catalog.find_voice("sarvam", sarvam.voice_for(language))
            self.assertEqual((voice["name"], catalog.voice_fits(voice, language)), ("Ishita", True), language)
        # Plivo: a voice of the same gender in the new language.
        plivo = AgentConfig(language="ta-IN", voice="wDPugzmr5HSlFv9MaXk0", stt_provider="sarvam", tts_provider="plivo", auto_detect_language=True)
        self.assertEqual(catalog.find_voice("plivo", plivo.voice_for("en-IN"))["style"], "female")
        self.assertEqual(catalog.find_voice("plivo", plivo.voice_for("hi-IN"))["language"], "hi-IN")

    def test_follow_languages_are_what_both_providers_support(self):
        cfg = AgentConfig(language="ta-IN", voice="kayal", stt_provider="navana", tts_provider="navana", auto_detect_language=True)
        self.assertEqual(cfg.follow_languages()[0], "ta-IN")
        self.assertNotIn("pa-IN", cfg.follow_languages())  # Navana has no Punjabi


class NavanaModels(unittest.TestCase):
    def test_follow_model(self):
        tamil = navana.stt_model("ta-IN", True)
        self.assertEqual(navana.follow_model("en-IN", tamil), tamil)  # English: keep the model that hears both
        self.assertEqual(navana.follow_model("hi-IN", tamil), "hi-en-banking-v2-8khz")
        self.assertEqual(navana.follow_model("ta-IN", "hi-en-banking-v2-8khz"), tamil)
        self.assertEqual(navana.follow_model("te-IN", tamil), "te-banking-v2-8khz")


if __name__ == "__main__":
    unittest.main()
