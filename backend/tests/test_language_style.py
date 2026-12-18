"""Everyday spoken language (AgentConfig.language_style), and replies that don't all start the same way.

    .venv/bin/python -m unittest tests.test_language_style
"""

import unittest

from pipecat.frames.frames import LLMFullResponseEndFrame, LLMFullResponseStartFrame, LLMTextFrame, TTSUpdateSettingsFrame
from pipecat.tests.utils import run_test

from app.agents.models import AgentConfig
from app.providers import factory
from app.providers.llm import translation_messages
from app.voice.language import LanguageTracker, agent_reply_note, opening, variety_note
from app.voice.language_follow import ReplyVoiceFollower, script_language

TAMIL = AgentConfig(language="ta-IN", voice="aravind_ta_ads")
FOLLOWING = AgentConfig(language="ta-IN", voice="aravind_ta_ads", auto_detect_language=True)


def reply(*chunks: str) -> list:
    return [LLMFullResponseStartFrame(), *(LLMTextFrame(c) for c in chunks), LLMFullResponseEndFrame()]


class Style(unittest.TestCase):
    def test_everyday_is_the_default_also_for_agents_saved_before(self):
        self.assertEqual(AgentConfig().language_style, "everyday")
        self.assertEqual(AgentConfig.model_validate({"language": "ta-IN", "voice": "aravind_ta_ads"}).language_style, "everyday")

    def test_everyday_prompt_mixes_in_english_words(self):
        rule = TAMIL.language_rule()
        self.assertIn("everyday spoken Tamil", rule)
        self.assertIn("உங்க booking confirm ஆயிடுச்சு", rule)
        self.assertIn("never write Tamil words in English letters", rule)
        self.assertNotIn("never in English letters and never in another language", rule)

    def test_pure_prompt_is_as_before(self):
        rule = TAMIL.model_copy(update={"language_style": "pure"}).language_rule()
        self.assertIn("never in English letters", rule)
        self.assertNotIn("everyday", rule)

    def test_following_the_caller(self):
        self.assertIn("everyday spoken language people use on the phone", FOLLOWING.language_rule())
        pure = FOLLOWING.model_copy(update={"language_style": "pure"})
        self.assertNotIn("everyday", pure.language_rule())

    def test_english_agent_is_plain_english(self):
        english = AgentConfig(language="en-IN", voice="simran_enhi_customer")
        self.assertNotIn("everyday", english.language_rule())

    def test_note_says_how_to_write_each_turn(self):
        tracker = LanguageTracker("ta-IN", FOLLOWING.spoken_languages(), style="everyday")
        self.assertIn("Reply in everyday spoken Tamil: Tamil words in Tamil script", tracker.reply_note())
        tracker.observe("Hindi mein baat kijiye")
        self.assertIn("everyday spoken Hindi", tracker.reply_note())
        tracker.observe("Talk in English please")
        self.assertIn("Reply in English, using only the Latin alphabet", tracker.reply_note())

    def test_fixed_lines_are_translated_the_same_way(self):
        everyday = translation_messages("ta-IN", {"goodbye_message": "Thank you"}, "everyday")[0]["content"]
        self.assertIn("everyday spoken Tamil", everyday)
        pure = translation_messages("ta-IN", {"goodbye_message": "Thank you"}, "pure")[0]["content"]
        self.assertNotIn("everyday", pure)


class FreshStart(unittest.TestCase):
    """Not "சரிங்க" at the start of every reply."""

    def test_openings(self):
        cases = {
            "சரிங்க, 2 adults. எந்த தேதி?": "சரிங்க",
            "ठीक है, 2 adults और 1 child.": "ठीक है",
            "OK sir, the room is free.": "OK sir",
            "Deluxe room ₹3,200 per night.": None,  # the answer itself
            "2 adults. எந்த தேதி?": None,
            "உங்க booking confirm ஆயிடுச்சு. வேற?": None,
            "எந்த தேதி?": None,  # the whole reply
        }
        for text, expected in cases.items():
            self.assertEqual(opening(text), expected, text)

    def test_note_names_the_last_openings(self):
        messages = [
            {"role": "assistant", "content": "சரிங்க, 2 adults. எந்த தேதி?"},
            {"role": "user", "content": "25th"},
            {"role": "assistant", "content": [{"type": "text", "text": "OK, 25th-ல room இருக்கு. எத்தனை nights?"}]},
            {"role": "user", "content": "2"},
        ]
        self.assertEqual(variety_note(messages), "Don't start with 'சரிங்க' or 'OK' again: start differently, or with the answer itself.")
        self.assertIsNone(variety_note([{"role": "assistant", "content": "Deluxe room ₹3,200 per night."}]))

    def test_only_the_last_three_replies_count(self):
        messages = [{"role": "assistant", "content": "சரிங்க, முதல் reply."}] + [
            {"role": "assistant", "content": "Deluxe room available."} for _ in range(3)
        ]
        self.assertIsNone(variety_note(messages))

    def test_every_agent_gets_the_note(self):
        messages = [{"role": "assistant", "content": "Sure, let me check."}, {"role": "user", "content": "ok"}]
        english = AgentConfig(language="en-IN", voice="simran_enhi_customer")
        self.assertEqual(
            agent_reply_note(english, None, messages),
            "[System note, not said by the caller: Don't start with 'Sure' again: start differently, or with the answer itself.]",
        )
        self.assertIsNone(agent_reply_note(english, None, [{"role": "user", "content": "hi"}]))
        tamil = agent_reply_note(TAMIL, None, messages)
        self.assertIn("'2 adults'", tamil)  # with the word after a number
        self.assertIn("'Sure'", tamil)

    def test_prompt_asks_for_variety(self):
        prompt = TAMIL.system_prompt()
        self.assertIn("Don't start every reply the same way", prompt)
        self.assertNotIn("Acknowledge in a word or two, then answer", prompt)


class VoiceWithMixedReplies(unittest.IsolatedAsyncioTestCase):
    """A reply in everyday Hindi or Tamil can have more English letters than Indian ones: it keeps the
    Hindi or Tamil voice."""

    def test_a_few_indian_letters_make_it_that_language(self):
        languages = ["ta-IN", "en-IN", "hi-IN"]
        self.assertEqual(script_language("Room available है, booking confirm कर दूँ?", languages, "hi-IN"), "hi-IN")
        self.assertEqual(script_language("Sure, deluxe room available இருக்கு.", languages, "ta-IN"), "ta-IN")
        self.assertEqual(script_language("Sure, the deluxe room is available.", languages, "ta-IN"), "en-IN")

    async def voice_after(self, text: str, *, voice_now: str, expected: str):
        plan = factory.language_plan(FOLLOWING)
        follower = ReplyVoiceFollower(plan, language=voice_now, expected=lambda: expected)
        down, _ = await run_test(follower, frames_to_send=reply(text))
        update = next((f for f in down if isinstance(f, TTSUpdateSettingsFrame)), None)
        return update.delta.language if update else None

    async def test_english_words_first_keep_the_callers_language(self):
        # "OK sir, Deluxe room 3200 per night, breakfast": 30 English letters before the first Tamil word.
        text = "OK sir, Deluxe room 3200 per night, breakfast included. Booking confirm பண்ணட்டுமா?"
        self.assertIsNone(await self.voice_after(text, voice_now="ta-IN", expected="ta-IN"))
        # The voice still speaks English from before, and the caller now speaks Tamil: Tamil voice.
        self.assertEqual(await self.voice_after(text, voice_now="en-IN", expected="ta-IN"), "ta-IN")

    async def test_an_english_reply_to_an_english_caller(self):
        self.assertEqual(await self.voice_after("Sure, the deluxe room is available.", voice_now="ta-IN", expected="en-IN"), "en-IN")

    async def test_mixed_reply_is_not_noted_as_english(self):
        notes = []
        plan = factory.language_plan(FOLLOWING)
        follower = ReplyVoiceFollower(plan, language="ta-IN", expected=lambda: "ta-IN", on_note=notes.append)
        await run_test(follower, frames_to_send=reply("OK sir, Deluxe room 3200 per night. Booking confirm பண்ணட்டுமா?"))
        self.assertEqual(notes, [])


if __name__ == "__main__":
    unittest.main()
