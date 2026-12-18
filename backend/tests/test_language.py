"""Following the caller's language: the reply's language tag, the reply language, the prompt rule,
the per-agent plan and phone numbers read in the reply's language. No network.

Run from backend/:  .venv/bin/python -m unittest discover -s tests -t .
"""

import unittest

from app.agents.models import AgentConfig
from app.providers import catalog, navana
from app.voice.language import (
    ENGLISH,
    ReplyLanguage,
    TagReader,
    correction,
    last_caller_text,
    strip_tags,
    tag_for,
)
from app.voice.tts_text import speak_numbers

AGENT = ["ta-IN", "en-IN", "hi-IN", "te-IN", "kn-IN"]


def stream(reply: str, size: int = 3, current: str = "ta-IN", switching: str = "follow") -> tuple[TagReader, str]:
    """A reply streamed in small pieces, as the AI model sends it: (the reader, the text passed on)."""
    reader = TagReader(ReplyLanguage("ta-IN", AGENT, current, switching))
    text = "".join(reader.feed(reply[i : i + size]) for i in range(0, len(reply), size)) + reader.finish()
    return reader, text


class Tags(unittest.TestCase):
    def test_tag_is_the_language_name(self):
        self.assertEqual(tag_for("te-IN"), "<Telugu>")
        self.assertEqual(tag_for(ENGLISH), "<English>")

    def test_tag_split_across_pieces_is_read_and_never_passed_on(self):
        for size in (1, 2, 3, 5, 50):
            reader, text = stream("<English> Sure, I can help you with that.", size)
            self.assertEqual((reader.language, text), ("en-IN", "Sure, I can help you with that."), size)
            self.assertEqual(reader.tagged, "en-IN")

    def test_lenient_forms(self):
        for reply in ("< telugu >తప్పకుండా అండి", "[Telugu] తప్పకుండా అండి", "<lang=te> తప్పకుండా అండి", "<te-IN> తప్పకుండా అండి"):
            reader, text = stream(reply)
            self.assertEqual((reader.language, text), ("te-IN", "తప్పకుండా అండి"), reply)

    def test_indian_language_tag_waits_past_english_names_for_its_script(self):
        reader, text = stream("<Telugu> Premium Room కి ధర ఐదు వేలు")
        self.assertEqual((reader.language, text), ("te-IN", "Premium Room కి ధర ఐదు వేలు"))

    def test_the_text_wins_over_a_wrong_tag(self):
        # The voice must match the words: a Telugu reply tagged English is spoken in Telugu.
        reader, text = stream("<English> తప్పకుండా అండి, మీకు సహాయం చేస్తాను")
        self.assertEqual(reader.language, "te-IN")
        self.assertEqual(reader.contradicted, "en-IN")
        # A reply starting "Great!" and carrying on in Tamil is Tamil, not English.
        reader, _ = stream("<English> Great! உங்களுக்காக ஒரு சூப்பரான gaming PC இருக்கு")
        self.assertEqual(reader.language, "ta-IN")

    def test_english_letters_under_an_indian_tag_are_not_a_contradiction(self):
        reader, _ = stream("<Telugu> Premium Room and Two-Bedroom Apartment both have breakfast")
        self.assertEqual(reader.language, "en-IN")
        self.assertIsNone(reader.contradicted)

    def test_no_tag_goes_by_the_script_else_the_current_language(self):
        self.assertEqual(stream("తప్పకుండా అండి, మీకు సహాయం చేస్తాను")[0].language, "te-IN")
        self.assertEqual(stream("Sure, I can help you with that today.")[0].language, "en-IN")
        self.assertEqual(stream("Okay", current="hi-IN")[0].language, "hi-IN")  # too short to judge
        self.assertIsNone(stream("Sure, I can help you with that today.")[0].tagged)

    def test_a_language_the_agent_does_not_have_is_ignored_but_stripped(self):
        reader, text = stream("<Malayalam> ok")
        self.assertEqual((reader.language, text), ("ta-IN", "ok"))
        reader, text = stream("<French> Sorry, I can only speak Tamil and English here")
        self.assertEqual((reader.language, text), ("en-IN", "Sorry, I can only speak Tamil and English here"))

    def test_brackets_that_are_not_tags_are_text(self):
        for reply in ("[Note] this stays as it is, long enough to judge", "<3 you, that is great news for everyone"):
            self.assertEqual(stream(reply)[1], reply)

    def test_a_second_tag_inside_the_reply_is_removed(self):
        # Streamed, the space before the tag can be passed on before the tag arrives: the voice
        # doesn't mind a double space.
        self.assertEqual(" ".join(stream("<Tamil> சரி <English> fine, நன்றி")[1].split()), "சரி fine, நன்றி")
        self.assertEqual(strip_tags("<Telugu> hi <English> there"), "hi there")

    def test_a_tag_cut_off_by_the_end_of_the_reply_is_dropped(self):
        self.assertEqual(stream("Sure, the price is fine <Te")[1], "Sure, the price is fine ")

    def test_a_reply_with_no_letters_decides_nothing(self):
        reader, text = stream("98765 43210", current="te-IN")
        self.assertFalse(reader.decided)
        self.assertEqual(text, "98765 43210")


class Reply(unittest.TestCase):
    def test_read_a_whole_reply(self):
        state = ReplyLanguage("ta-IN", AGENT)
        self.assertEqual(state.read("<Hindi> ठीक है, बताइए।"), ("hi-IN", "ठीक है, बताइए।"))
        self.assertEqual(state.current, "hi-IN")
        self.assertEqual(state.read("[TAMIL] சரி"), ("ta-IN", "சரி"))

    def test_the_agents_own_language_comes_first(self):
        state = ReplyLanguage("te-IN", ["en-IN", "te-IN", "hi-IN"], current="xx")
        self.assertEqual(state.available, ["te-IN", "en-IN", "hi-IN"])
        self.assertEqual(state.current, "te-IN")

    def test_request_shows_earlier_replies_tagged_without_changing_the_conversation(self):
        state = ReplyLanguage("ta-IN", AGENT, current="en-IN")
        messages = [
            {"role": "system", "content": "prompt"},
            {"role": "assistant", "content": "வணக்கம்! Nuke PC-க்கு வரவேற்கிறோம்."},
            {"role": "user", "content": "Talk in English"},
            {"role": "assistant", "content": "Sure, I can help."},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "1"}]},
            {"role": "assistant", "content": "<Telugu> తప్పకుండా"},
            {"role": "assistant", "content": [{"type": "text", "text": "ठीक है"}]},
        ]
        before = [dict(m) for m in messages]
        out = state.prepare(messages)
        self.assertEqual(messages, before)
        self.assertEqual(out[0], messages[0])  # the prompt's start stays the same: cache-friendly
        self.assertEqual(out[1]["content"], "<Tamil> வணக்கம்! Nuke PC-க்கு வரவேற்கிறோம்.")
        self.assertEqual(out[2], messages[2])  # the caller's words are untouched
        self.assertEqual(out[3]["content"], "<English> Sure, I can help.")
        self.assertEqual(out[4], messages[4])
        self.assertEqual(out[5]["content"], "<Telugu> తప్పకుండా")  # already tagged
        self.assertEqual(out[6]["content"][0]["text"], "<Hindi> ठीक है")
        # By the text alone: the same on every request, whatever the call's state.
        state.current = "hi-IN"
        self.assertEqual(state.prepare(messages), out)

    def test_last_caller_text(self):
        messages = [{"role": "user", "content": "first"}, {"role": "assistant", "content": "x"}, {"role": "user", "content": "second"}]
        self.assertEqual(last_caller_text(messages), "second")
        self.assertEqual(last_caller_text([]), "")


class Recheck(unittest.TestCase):
    """When a reply's text contradicts its tag, the request is asked again only if the caller's own
    words side with the tag, and only when following the caller."""

    tamil_tagged_english = "<English> நிச்சயமாக! நீங்கள் எத்தனை பேர் வருகிறீர்கள்?"

    def test_english_caller_answered_in_tamil_under_an_english_tag(self):
        state = ReplyLanguage("ta-IN", AGENT)
        fix = state.recheck_reply(self.tamil_tagged_english, "uh, like I wanna stay for three days in Coimbatore")
        self.assertEqual(fix, correction("en-IN"))
        self.assertEqual(fix["role"], "system")
        self.assertIn("<English>", fix["content"])

    def test_caller_wrote_in_the_replys_language(self):
        state = ReplyLanguage("ta-IN", AGENT)
        self.assertIsNone(state.recheck_reply(self.tamil_tagged_english, "எனக்கு ஒரு ரூம் வேணும்"))

    def test_not_when_switching_only_on_request(self):
        state = ReplyLanguage("ta-IN", AGENT, switching="on_request")
        self.assertIsNone(state.recheck_reply(self.tamil_tagged_english, "I need a gaming PC under one lakh."))

    def test_no_contradiction_no_second_look(self):
        state = ReplyLanguage("ta-IN", AGENT)
        self.assertIsNone(state.recheck_reply("<English> Sure, how many guests are coming?", "I wanna stay"))
        self.assertIsNone(state.recheck_reply("<Hindi> जी बिल्कुल, मैं हिंदी में बात करूँगा", "கேன் யூ ஸ்பீக் இன் ஹிந்தி?"))


class AgentPlan(unittest.TestCase):
    def sarvam(self, **kw):
        base = dict(language="ta-IN", voice="aravind_ta_ads", stt_provider="sarvam", tts_provider="sarvam", auto_detect_language=True)
        return AgentConfig(**{**base, **kw})

    def test_prompt_rule_is_the_same_every_turn(self):
        cfg = self.sarvam()
        rule = cfg.language_rule()
        self.assertEqual(rule, cfg.language_rule())
        self.assertTrue(cfg.system_prompt().startswith(f"LANGUAGE: {rule}"))
        self.assertTrue(rule.startswith("You can speak Tamil, "))
        for language in cfg.follow_languages():
            self.assertIn(tag_for(language), rule)
        self.assertIn("never mix two Indian languages", rule)
        self.assertIn("Never switch to a language the caller hasn't spoken or asked for", rule)
        # The failures of the 18 Dec calls, as examples the model can follow.
        self.assertIn("కెన్ యు చేంజ్ టు ఇంగ్లీష్?", rule)
        self.assertIn("you are not changing to English, you are speaking Telugu", rule)

    def test_switching_modes(self):
        follow = self.sarvam().language_rule()
        on_request = self.sarvam(language_switching="on_request").language_rule()
        self.assertEqual(self.sarvam().language_switching, "follow")
        self.assertIn("reply in the language the caller is speaking", follow)
        self.assertNotIn("reply in the language the caller is speaking", on_request)
        self.assertIn("whatever language the caller speaks", on_request)

    def test_unknown_switching_mode_is_refused(self):
        with self.assertRaises(ValueError):
            self.sarvam(language_switching="sometimes")

    def test_fixed_language_rule_unchanged(self):
        cfg = self.sarvam(auto_detect_language=False)
        self.assertIn("Always reply in Tamil", cfg.language_rule())
        self.assertNotIn("<Tamil>", cfg.system_prompt())

    def test_phone_numbers_in_digits(self):
        self.assertIn("A phone number is not an amount: always write it in digits", self.sarvam().system_prompt())

    def test_language_voices_drop_what_no_longer_fits(self):
        cfg = self.sarvam(language_voices={"en-IN": "aditi_en_stories", "hi-IN": "not-a-voice", "xx": "y", "ta-IN": "gokul_ta_narration"})
        self.assertEqual(cfg.language_voices, {"en-IN": "aditi_en_stories"})
        self.assertEqual(cfg.voice_for("en-IN"), "aditi_en_stories")
        self.assertEqual(cfg.voice_for("ta-IN"), "aravind_ta_ads")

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


class PhoneNumbers(unittest.TestCase):
    """The voice reads a phone number one digit at a time, in the language of the sentence."""

    def test_in_an_indian_language_sentence(self):
        self.assertEqual(
            speak_numbers("మా WhatsApp నంబర్ +91 99430 88882.", "te-IN"),
            "మా WhatsApp నంబర్ తొమ్మిది ఒకటి, తొమ్మిది తొమ్మిది నాలుగు మూడు సున్నా, ఎనిమిది ఎనిమిది ఎనిమిది ఎనిమిది రెండు.",
        )
        # A case ending joined to the number.
        self.assertEqual(
            speak_numbers("9943088882-க்கு அழைக்கவும்", "ta-IN"),
            "ஒன்பது ஒன்பது நான்கு மூன்று பூஜ்ஜியம், எட்டு எட்டு எட்டு எட்டு இரண்டு-க்கு அழைக்கவும்",
        )
        self.assertEqual(speak_numbers("मेरा नंबर 98765 43210 है", "hi-IN"), "मेरा नंबर नौ आठ सात छह पाँच, चार तीन दो एक शून्य है")

    def test_amounts_are_not_phone_numbers(self):
        self.assertEqual(speak_numbers("₹5700000 ஆகும்", "ta-IN"), "₹5700000 ஆகும்")
        self.assertEqual(speak_numbers("2500000 ரூபாய் ஆகும்", "ta-IN"), "2500000 ரூபாய் ஆகும்")

    def test_english(self):
        self.assertEqual(
            speak_numbers("Call +91 99430 88882 now.", "en-IN"),
            "Call nine one, nine nine four three zero, eight eight eight eight two now.",
        )
        self.assertEqual(speak_numbers("Premium Room is 5700 rupees.", "te-IN"), "Premium Room is five thousand seven hundred rupees.")


if __name__ == "__main__":
    unittest.main()
