"""The agent's speaking style (Voice tab → Speaking style): language mix, tone and reply length, in the
system prompt, the note on every turn, the translated fixed phrases and the spoken numbers.

Run from backend/:  .venv/bin/python -m unittest discover -s tests -t .
"""

import unittest

from app.agents.models import MIXED_EXAMPLES, AgentConfig
from app.providers.llm import translation_messages
from app.voice.tts_text import speak_numbers

TAMIL = dict(language="ta-IN", voice="aravind_ta_ads", stt_provider="sarvam", tts_provider="sarvam")
HINDI = dict(language="hi-IN", voice="ishita_hi_banking", stt_provider="sarvam", tts_provider="sarvam")

# Stock phrases that make a call sound like an AI. Naming them in the prompt makes the model say them
# more, so the prompt describes the behaviour instead and must never contain them.
FILLERS = ("சரிங்க", "ரொம்ப சந்தோஷம்", "புரியுது", "बहुत बढ़िया", "Great!", "Absolutely")


class Defaults(unittest.TestCase):
    def test_new_and_old_agents_get_the_telecaller_style(self):
        cfg = AgentConfig.model_validate({"language": "ta-IN", "voice": "aravind_ta_ads"})  # saved before the setting
        self.assertEqual((cfg.language_mix, cfg.tone, cfg.reply_length), ("mixed", "professional", "short"))

    def test_default_lines_have_no_apology_or_exclamation(self):
        cfg = AgentConfig()
        for line in (cfg.greeting, cfg.goodbye_message, cfg.nudge_message, cfg.repeat_message):
            self.assertNotIn("!", line)
            self.assertNotIn("sorry", line.lower())

    def test_unknown_values_are_refused(self):
        for key, value in (("language_mix", "tanglish"), ("tone", "casual"), ("reply_length", "long")):
            with self.assertRaises(ValueError):
                AgentConfig(**{key: value})


class LanguageMix(unittest.TestCase):
    def test_mixed_tamil(self):
        cfg = AgentConfig(**TAMIL)
        self.assertTrue(cfg.mixes_english())
        rule = cfg.language_rule()
        self.assertTrue(rule.startswith("Always reply in Tamil"))
        self.assertIn("English letters", rule)
        self.assertIn(MIXED_EXAMPLES["ta-IN"], rule)
        self.assertIn("English words written in English letters, in every language", cfg.number_rule())

    def test_examples_appear_once(self):
        prompt = AgentConfig(**TAMIL).system_prompt()
        self.assertEqual(prompt.count(MIXED_EXAMPLES["ta-IN"]), 1)
        self.assertTrue(prompt.startswith("LANGUAGE: Always reply in Tamil"))

    def test_language_without_examples_gets_the_rule_alone(self):
        cfg = AgentConfig(language="te-IN", voice="v3:Kalpana", stt_provider="sarvam", tts_provider="gnani")
        self.assertIn("Telugu sentences in Telugu script", cfg.language_rule())
        self.assertNotIn("For example", cfg.language_rule())

    def test_pure(self):
        cfg = AgentConfig(**TAMIL, language_mix="pure")
        self.assertFalse(cfg.mixes_english())
        rule = cfg.language_rule()
        self.assertIn("Use clear, standard Tamil", rule)
        self.assertNotIn("English letters", rule)
        self.assertIn("in Tamil script", cfg.number_rule())

    def test_english_agent_is_unchanged(self):
        cfg = AgentConfig(language="en-IN", voice="simran_enhi_customer")
        self.assertFalse(cfg.mixes_english())
        self.assertEqual(cfg.language_rule(), "Always reply in English.")
        self.assertIn("Reply in English, using only the Latin alphabet.", cfg.reply_note())

    def test_following_the_caller(self):
        cfg = AgentConfig(**TAMIL, auto_detect_language=True)
        self.assertTrue(cfg.mixes_english())
        rule = cfg.language_rule()
        self.assertIn("In every Indian language, mix in the everyday English words", rule)
        self.assertEqual(rule, cfg.language_rule())  # the same every turn, so the prompt cache holds
        pure = AgentConfig(**TAMIL, auto_detect_language=True, language_mix="pure").language_rule()
        self.assertNotIn("mix in", pure)


class ToneAndLength(unittest.TestCase):
    def test_professional(self):
        prompt = AgentConfig(**TAMIL).system_prompt()
        self.assertIn("calm, confident and professional", prompt)
        self.assertIn("not exclamation marks", prompt)
        self.assertNotIn("warm and expressive", prompt)

    def test_friendly(self):
        prompt = AgentConfig(**TAMIL, tone="friendly").system_prompt()
        self.assertIn("warm and expressive", prompt)
        self.assertNotIn("calm, confident and professional", prompt)

    def test_apologies_only_for_real_mistakes_in_both_tones(self):
        for tone in ("professional", "friendly"):
            self.assertIn("Apologise only when the business or you got something wrong", AgentConfig(**TAMIL, tone=tone).system_prompt())

    def test_length(self):
        self.assertIn("usually one sentence, two at most", AgentConfig(**TAMIL).system_prompt())
        self.assertIn("two or three short sentences", AgentConfig(**TAMIL, reply_length="medium").system_prompt())

    def test_prompt_never_names_fillers(self):
        for kw in ({}, {"tone": "friendly"}, {"language_mix": "pure"}, {"auto_detect_language": True}):
            for base in (TAMIL, HINDI):
                cfg = AgentConfig(**base, **kw)
                text = cfg.system_prompt() + cfg.reply_note()
                for filler in FILLERS:
                    self.assertNotIn(filler, text)

    def test_prompt_does_not_mention_whatsapp(self):
        # A WhatsApp call back adds its own context; a plain call must not suggest WhatsApp.
        self.assertNotIn("WhatsApp", AgentConfig(**TAMIL).system_prompt())


class ReplyNote(unittest.TestCase):
    def test_every_agent_gets_one(self):
        note = AgentConfig(**TAMIL).reply_note()
        self.assertTrue(note.startswith("[System note, not said by the caller:"))
        self.assertIn("Tamil mixed with everyday English words", note)
        self.assertIn("one or two short sentences", note)
        self.assertIn("Start with the answer or your next question.", note)
        self.assertIn("never mention, repeat or answer it", AgentConfig(**TAMIL).system_prompt())

    def test_style_options_change_the_note(self):
        note = AgentConfig(**TAMIL, language_mix="pure", tone="friendly", reply_length="medium").reply_note()
        self.assertIn("written in Tamil script", note)
        self.assertNotIn("mixed with", note)
        self.assertIn("two or three short sentences", note)
        self.assertNotIn("Start with the answer", note)

    def test_following_the_caller_keeps_the_style(self):
        cfg = AgentConfig(**TAMIL, auto_detect_language=True)
        tracker = cfg.language_tracker()
        self.assertIn("Tamil mixed with everyday English words", cfg.reply_note(tracker))
        tracker.observe("Talk in English please")
        note = cfg.reply_note(tracker)
        self.assertIn("Reply in English, using only the Latin alphabet.", note)
        self.assertIn("one or two short sentences", note)
        self.assertIsNone(AgentConfig(**TAMIL).language_tracker())

    def test_switching_language_is_not_an_apology(self):
        cfg = AgentConfig(**TAMIL, auto_detect_language=True)
        tracker = cfg.language_tracker()
        tracker.observe("Sorry, I don't understand Tamil")
        note = cfg.reply_note(tracker)
        self.assertIn("continue in English from this reply", note)
        self.assertNotIn("apologise", note.lower())


class TranslatedPhrases(unittest.TestCase):
    def system(self, **kw) -> str:
        return translation_messages("ta-IN", {"goodbye_message": "Thank you. Have a good day."}, **kw)[0]["content"]

    def test_mixed_and_professional_by_default(self):
        text = self.system()
        self.assertIn("everyday English words", text)
        self.assertIn("without exclamation marks", text)
        self.assertIn("{{first_name|there}}", text)  # variables survive translation
        self.assertIn("A phrase already in Tamil is rewritten in this style.", text)  # "Rewrite in this style"

    def test_pure_and_friendly(self):
        text = self.system(mixed=False, professional=False)
        self.assertNotIn("everyday English words", text)
        self.assertIn("warm and friendly", text)


class SpokenNumbers(unittest.TestCase):
    def test_english_numbers_in_any_script(self):
        text = "Call 9943088882 பண்ணுங்க"
        self.assertEqual(speak_numbers(text), text)  # mostly Tamil letters: left to the voice provider
        self.assertEqual(speak_numbers(text, any_script=True), "Call nine nine four three zero, eight eight eight eight two பண்ணுங்க")

    def test_times_are_left_alone(self):
        self.assertEqual(speak_numbers("10:30-க்கு வாங்க", any_script=True), "10:30-க்கு வாங்க")


if __name__ == "__main__":
    unittest.main()
