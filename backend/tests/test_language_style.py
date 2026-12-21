"""Everyday spoken language (AgentConfig.language_style), and a prompt that talks like a real agent.

    .venv/bin/python -m unittest tests.test_language_style
"""

import unittest

from pipecat.frames.frames import LLMFullResponseEndFrame, LLMFullResponseStartFrame, LLMTextFrame, TTSUpdateSettingsFrame
from pipecat.tests.utils import run_test

from app.agents.models import AgentConfig
from app.providers import factory
from app.providers.llm import translation_messages
from app.agents.models import OUTBOUND_GOODBYE
from app.voice.language import LanguageTracker, agent_reply_note
from app.providers.catalog import LANGUAGES
from app.voice import speech_style
from app.voice.speech_style import AI_FILLERS, BARE_ACKS, EXAMPLES, HONORIFICS, SAY_INSTEAD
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


class RealAgent(unittest.TestCase):
    """Talks like a telecaller, not a chatbot: no stock openers, sir or madam, one thing per reply."""

    def test_no_rotation_of_openers(self):
        # Naming openers to avoid ("Never repeat ... 'சரிங்க'") made the model cycle through stock phrases.
        prompt = TAMIL.system_prompt()
        self.assertNotIn("Don't start every reply the same way", prompt)
        self.assertNotIn("use a different one", prompt)
        messages = [{"role": "assistant", "content": "Sure, let me check."}, {"role": "user", "content": "ok"}]
        english = AgentConfig(language="en-IN", voice="simran_enhi_customer")
        for cfg in english, TAMIL:
            self.assertNotIn("Sure", agent_reply_note(cfg, None, messages))
            self.assertNotIn("Don't start with", agent_reply_note(cfg, None, messages))
        self.assertIn("'2 adults'", agent_reply_note(TAMIL, None, messages))  # the word after a number stays

    def test_every_turn_carries_a_short_reminder(self):
        # The model followed the system prompt's rules less than half the time on a replayed call.
        messages = [{"role": "user", "content": "Naan mattum thaan varen."}]
        note = agent_reply_note(TAMIL, None, messages)
        self.assertIn("one or two short sentences with at most one question", note)
        self.assertIn("'சார்' only if their name or details show a man, 'மேடம்' only if", note)
        self.assertIn("with no name, or a name that could be either, use neither", note)  # a test call guessed "Madam"
        tracker = LanguageTracker("ta-IN", FOLLOWING.spoken_languages(), style="everyday")
        tracker.observe("Hindi mein baat kijiye")
        self.assertIn("'सर' only if", agent_reply_note(FOLLOWING, tracker, messages))  # the reply's language
        by_name = agent_reply_note(TAMIL.model_copy(update={"address_caller": "name"}), None, messages)
        self.assertNotIn("சார்", by_name)

    def test_keeps_to_the_honorific_it_chose(self):
        # A test call: "சார்" for Mukilan for two replies, then "மேடம்".
        messages = [
            {"role": "assistant", "content": "வணக்கம் சார், Bharathi பேசறேன்."},  # the client's greeting
            {"role": "user", "content": "Sollunga."},
            {"role": "assistant", "content": "நீங்க 20th-ல இருந்து 2 nights சொல்லியிருந்தீங்க மேடம்."},
            {"role": "user", "content": "Naan mattum thaan varen."},
            {"role": "assistant", "content": "Superior Room நல்லா இருக்கும். எத்தனை nights?"},
            {"role": "user", "content": "Breakfast irukka?"},
        ]
        note = agent_reply_note(TAMIL, None, messages)
        self.assertIn("You have been calling them 'மேடம்': keep to it unless they correct you.", note)
        self.assertNotIn("only if their name", note)
        self.assertTrue(note.endswith("not as its first word.]"))
        # In the language the call has switched to.
        tracker = LanguageTracker("ta-IN", FOLLOWING.spoken_languages(), style="everyday")
        tracker.observe("Hindi mein baat kijiye")
        self.assertIn("calling them 'मैडम'", agent_reply_note(FOLLOWING, tracker, messages))
        # The greeting alone doesn't decide it: it is fixed text that may say சார் to everyone.
        self.assertIn("only if their name", agent_reply_note(TAMIL, None, messages[:2]))

    def test_unknown_caller_gets_no_sir_or_madam(self):
        # A test call: an inbound caller who gave no name was called "Madam".
        messages = [{"role": "user", "content": "Room venum, 1000 rupees-kulla irukka?"}]
        note = agent_reply_note(TAMIL, None, messages, caller_known=False)
        self.assertIn("You don't know the caller's name, so don't call them sir or madam on this call.", note)
        self.assertNotIn("only if their name", note)
        self.assertIn("only if their name", agent_reply_note(TAMIL, None, messages))  # a known caller

    def test_caller_known(self):
        from app.core.db import Lead
        from app.outreach.runtime import caller_known

        self.assertFalse(caller_known(None))  # the chat test, an unknown number
        self.assertFalse(caller_known(Lead(client_id="c", phone="+919000000000")))  # saved with only a phone
        self.assertTrue(caller_known(Lead(client_id="c", phone="+919000000000", first_name="Mukilan")))
        self.assertTrue(caller_known(Lead(client_id="c", phone="+919000000000", fields={"Gender": "Female"})))
        self.assertFalse(caller_known(Lead(client_id="c", phone="+919000000000", fields={"gender": "", "city": "Coimbatore"})))

    def test_honorific_used(self):
        def said(*replies):
            return speech_style.honorific_used([{"role": "user", "content": "hi"}, *({"role": "assistant", "content": r} for r in replies)])

        self.assertIsNone(said("Superior Room நல்லா இருக்கும்."))
        self.assertEqual(said("ஓகே சார், நாளைக்கு."), 0)
        self.assertEqual(said("Okay Madam, one minute."), 1)  # the English spelling in a Tamil reply
        self.assertEqual(said("ठीक है सर।", "Room ready है, मैडम?"), 1)  # the latest reply
        self.assertEqual(said("Sure, ma'am.", "Booking details வேணுமா?"), 1)  # a reply without one is skipped
        self.assertIsNone(said("இது அந்த area சார்ந்த hotel."))  # whole words only
        self.assertIsNone(said("सरकार का rule है।"))
        self.assertIsNone(speech_style.honorific_used([{"role": "assistant", "content": "Hello sir"}]))  # greeting only
        self.assertIsNone(speech_style.honorific_used(None))

    def test_professional_prompt(self):
        prompt = TAMIL.system_prompt()
        for text in (
            "experienced telecaller",
            "not like an AI assistant",
            "Start each reply with the answer or your next question",
            "Say one thing per reply",
            "never two questions at once",
            "don't ask again for something they already agreed to",
            "never about them as if they weren't on the call",
            "say your name, the business and the reason in one sentence",
            "that you are the business's virtual assistant",
            "Never say that something has been booked, confirmed, checked or sent unless a tool result says so",
            "don't say or ask about ending the call",
            "don't start replies with it",
        ):
            self.assertIn(text, prompt)

    def test_tamil_style_guide(self):
        prompt = TAMIL.system_prompt()
        self.assertIn("How real agents talk on the phone", prompt)
        self.assertIn("'நாளைக்கு ஓகே சார். Morning-ஆ evening-ஆ, எது convenient?'", prompt)
        self.assertIn("'சரிங்க'", prompt.split("Never use these as filler")[1])
        self.assertIn("'ரொம்ப சந்தோஷம்'", prompt)
        self.assertIn("'details' not 'தகவல்'", prompt)
        self.assertIn("Tamil 'சார்' and 'மேடம்'", prompt)

    def test_style_guide_follows_the_settings(self):
        pure = TAMIL.model_copy(update={"language_style": "pure"}).style_guide()
        self.assertNotIn("Morning-ஆ", pure)  # the examples mix in English words
        self.assertNotIn("Say 'details'", pure)
        self.assertIn("'சரிங்க'", pure)
        friendly = TAMIL.model_copy(update={"speaking_style": "friendly"}).style_guide()
        self.assertIn("Morning-ஆ", friendly)
        self.assertNotIn("Never use these as filler", friendly)

    def test_address_by_name(self):
        by_name = TAMIL.model_copy(update={"address_caller": "name"})
        prompt = by_name.system_prompt()
        self.assertIn("Don't call the caller sir or madam", prompt)
        self.assertNotIn("சார்", prompt.split("How real agents talk")[1])
        self.assertIn("'நாளைக்கு ஓகே. Morning-ஆ evening-ஆ, எது convenient?'", prompt)
        self.assertEqual(AgentConfig().address_caller, "sir_madam")  # also agents saved before the setting

    def test_every_language_has_examples_and_honorifics(self):
        self.assertEqual(set(EXAMPLES), set(LANGUAGES))
        for table in (HONORIFICS, AI_FILLERS, BARE_ACKS):
            self.assertEqual(set(table), set(LANGUAGES))
        self.assertEqual(set(SAY_INSTEAD), set(LANGUAGES) - {"en-IN"})
        for code in EXAMPLES:
            self.assertEqual(len(EXAMPLES[code]), 4, code)
            for line in EXAMPLES[code]:
                self.assertNotIn("{sir}{", line)
                self.assertFalse(line.startswith("'{sir}"), code)
                self.assertNotRegex(line, r"\d", f"{code}: no business facts like prices or dates")

    def test_other_languages_get_a_shorter_guide(self):
        guide = FOLLOWING.style_guide()
        tamil, hindi = guide.split("Tamil:\n")[1].split("\n\n")[0], guide.split("Hindi:\n")[1].split("\n\n")[0]
        self.assertEqual(tamil.count("\n- '") + tamil.count("- Caller"), 4)
        self.assertEqual(hindi.count("\n- '") + hindi.count("- Caller"), 2)

    def test_speaker_gender_in_gendered_languages(self):
        woman = AgentConfig(language="hi-IN", voice="simran_enhi_customer")
        self.assertIn("You are a woman", woman.system_prompt())
        self.assertIn("'मैं check करके बताती हूँ', not 'बताता हूँ'", woman.system_prompt())
        man = AgentConfig(language="hi-IN", voice="aayan_hi_conversational")
        self.assertIn("'मैं check करके बताता हूँ', not 'बताती हूँ'", man.system_prompt())
        self.assertNotIn("You are a woman", AgentConfig(language="ta-IN", voice="wDPugzmr5HSlFv9MaXk0", tts_provider="plivo").system_prompt())

    def test_fixed_lines_sound_like_an_agent(self):
        prompt = translation_messages("ta-IN", {"goodbye_message": "Thank you"}, "everyday")[0]["content"]
        self.assertIn("experienced call-centre agent", prompt)
        self.assertIn("not word for word", prompt)

    def test_outbound_default_goodbye(self):
        from app.outreach.runtime import prepare_call

        class _Agent:
            id, client_id = "a1", "c1"

        class _Db:
            def exec(self, *a, **k):
                class _R:
                    def all(self):
                        return []

                    def first(self):
                        return None

                return _R()

        from unittest import mock

        with mock.patch("app.outreach.runtime.docs_for_agent", return_value=[]), mock.patch(
            "app.outreach.runtime.builtin_tools", return_value=([], [])
        ), mock.patch("app.outreach.runtime.call_tools", return_value=[]):
            outbound = prepare_call(_Db(), _Agent(), AgentConfig(), None, "outbound")
            inbound = prepare_call(_Db(), _Agent(), AgentConfig(), None, "inbound")
            custom = prepare_call(_Db(), _Agent(), AgentConfig(goodbye_message="Bye."), None, "outbound")
        self.assertEqual(outbound.cfg.goodbye_message, OUTBOUND_GOODBYE)
        self.assertEqual(inbound.cfg.goodbye_message, AgentConfig().goodbye_message)
        self.assertEqual(custom.cfg.goodbye_message, "Bye.")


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
