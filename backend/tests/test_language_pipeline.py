"""Following the caller's language on a call: the pipeline step, the AI model's request, and each
speech provider switching mid-call. No network: services are built but never connected.

Run from backend/:  .venv/bin/python -m unittest discover -s tests -t .
"""

import asyncio
import unittest

from pipecat.frames.frames import LLMContextFrame, STTUpdateSettingsFrame, TTSUpdateSettingsFrame
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.sarvam.llm import SarvamLLMService
from pipecat.services.sarvam.tts import SarvamTTSService
from pipecat.services.settings import STTSettings, TTSSettings
from pipecat.tests.utils import run_test

from app.agents.models import AgentConfig
from app.providers import factory, navana
from app.providers.gnani import GnaniTTSService
from app.providers.navana import NavanaSTTService, NavanaTTSService
from app.providers.plivo import PlivoTTSService
from app.voice.language import LanguageTracker
from app.voice.language_follow import LanguageFollower, Phrases

NAVANA_AGENT = AgentConfig(language="ta-IN", voice="kayal", stt_provider="navana", tts_provider="navana", llm_provider="sarvam", auto_detect_language=True)
SARVAM_AGENT = AgentConfig(language="ta-IN", voice="aravind_ta_ads", stt_provider="sarvam", tts_provider="sarvam", auto_detect_language=True)


def context_frame(*user_turns: str) -> LLMContextFrame:
    messages = [{"role": "system", "content": "prompt"}, {"role": "assistant", "content": "வணக்கம்!"}]
    for text in user_turns:
        messages += [{"role": "user", "content": text}, {"role": "assistant", "content": "..."}]
    return LLMContextFrame(context=LLMContext(messages[:-1]))


class Follower(unittest.IsolatedAsyncioTestCase):
    async def test_switch_reaches_the_voice_before_the_reply(self):
        cfg = SARVAM_AGENT
        tracker = LanguageTracker(cfg.language, cfg.follow_languages())
        switches = []
        follower = LanguageFollower(tracker, factory.language_plan(cfg), on_switch=lambda turn, line: switches.append(line))
        down, up = await run_test(
            follower,
            frames_to_send=[context_frame("Talk in English please")],
            expected_down_frames=[TTSUpdateSettingsFrame, LLMContextFrame],
        )
        update = down[0]
        self.assertEqual(update.delta.language, "en-IN")
        self.assertEqual(update.delta.voice, cfg.voice_for("en-IN"))
        self.assertEqual(up, [])  # Sarvam hears every language: no speech-model change
        self.assertEqual(switches, ["Language switched to English: the caller asked for it."])
        self.assertEqual(tracker.current, "en-IN")

    async def test_same_turn_again_after_a_tool_call_is_not_decided_twice(self):
        cfg = SARVAM_AGENT
        tracker = LanguageTracker(cfg.language, cfg.follow_languages())
        follower = LanguageFollower(tracker, factory.language_plan(cfg))
        frame = context_frame("Talk in English please")
        down, _ = await run_test(follower, frames_to_send=[frame, LLMContextFrame(context=frame.context)])
        self.assertEqual([type(f) for f in down], [TTSUpdateSettingsFrame, LLMContextFrame, LLMContextFrame])

    async def test_no_switch_no_update(self):
        cfg = SARVAM_AGENT
        follower = LanguageFollower(LanguageTracker(cfg.language, cfg.follow_languages()), factory.language_plan(cfg))
        down, up = await run_test(follower, frames_to_send=[context_frame("எனக்கு புதுசா ஒரு PC வாங்கணும்.")])
        self.assertEqual([type(f) for f in down], [LLMContextFrame])

    async def test_navana_switches_its_speech_model(self):
        cfg = NAVANA_AGENT
        follower = LanguageFollower(LanguageTracker(cfg.language, cfg.follow_languages()), factory.language_plan(cfg))
        down, up = await run_test(
            follower,
            frames_to_send=[context_frame("Hindi mein baat kijiye please")],
            expected_down_frames=[TTSUpdateSettingsFrame, LLMContextFrame],
            expected_up_frames=[STTUpdateSettingsFrame],
        )
        self.assertEqual(down[0].delta.language, "hi-IN")
        self.assertEqual(down[0].delta.voice, "kayal")  # Navana voices speak every language
        self.assertEqual(up[0].delta.model, "hi-en-banking-v2-8khz")

    async def test_navana_english_keeps_the_speech_model(self):
        cfg = NAVANA_AGENT
        follower = LanguageFollower(LanguageTracker(cfg.language, cfg.follow_languages()), factory.language_plan(cfg))
        down, up = await run_test(follower, frames_to_send=[context_frame("Talk in English please")])
        self.assertEqual([type(f) for f in down], [TTSUpdateSettingsFrame, LLMContextFrame])
        self.assertEqual(up, [])


class LLMNote(unittest.TestCase):
    def test_request_carries_the_note_and_the_context_does_not(self):
        llm = factory.make_llm(SARVAM_AGENT)
        self.assertIsInstance(llm, SarvamLLMService)
        tracker = LanguageTracker("ta-IN", SARVAM_AGENT.follow_languages())
        tracker.observe("Talk in English please")
        llm.set_reply_note(tracker.reply_note)
        messages = [{"role": "system", "content": "prompt"}, {"role": "user", "content": "Talk in English please"}]
        params = llm.build_chat_completion_params({"messages": messages})
        self.assertTrue(params["messages"][-1]["content"].endswith("Reply in English, using only the Latin alphabet.]"))
        self.assertEqual(messages[-1]["content"], "Talk in English please")
        self.assertEqual(params["messages"][0], messages[0])  # the prompt's start stays the same: cache-friendly

    def test_no_note_when_not_following(self):
        llm = factory.make_llm(SARVAM_AGENT.model_copy(update={"auto_detect_language": False}))
        messages = [{"role": "user", "content": "hi"}]
        self.assertEqual(llm.build_chat_completion_params({"messages": messages})["messages"], messages)


class Providers(unittest.IsolatedAsyncioTestCase):
    async def test_navana_tts_sends_the_new_language(self):
        tts = NavanaTTSService(voice="kayal", language="ta-IN", pace=1.0, sample_rate=8000)
        self.assertEqual(tts._lang, "ta")
        await tts._update_settings(TTSSettings(language="en-IN", voice="kayal"))
        self.assertEqual((tts._lang, tts._settings.voice), ("en", "kayal"))

    async def test_navana_stt_reconnects_with_the_new_model(self):
        stt = NavanaSTTService(model=navana.stt_model("ta-IN", True), language="ta-IN", sample_rate=8000)
        calls = []

        async def disconnect():
            calls.append("disconnect")

        async def connect():
            calls.append("connect")

        stt._disconnect, stt._connect = disconnect, connect
        stt._websocket = object()  # "connected"
        await stt._update_settings(STTSettings(model="hi-en-banking-v2-8khz", language="hi-IN"))
        self.assertEqual(stt._settings.model, "hi-en-banking-v2-8khz")
        self.assertEqual(calls, ["disconnect", "connect"])
        await stt._update_settings(STTSettings(model="hi-en-banking-v2-8khz"))  # same model: no reconnect
        self.assertEqual(calls, ["disconnect", "connect"])

    async def test_sarvam_tts_switch_while_disconnected_waits_for_the_next_connect(self):
        tts = factory.make_tts(SARVAM_AGENT, 8000)
        self.assertIsInstance(tts, SarvamTTSService)
        self.assertIsNone(tts._websocket)
        await tts._update_settings(TTSSettings(language="en-IN", voice="aditi_en_stories"))
        self.assertEqual((str(tts._settings.language), tts._settings.voice), ("en-IN", "aditi_en_stories"))

    async def test_plivo_changes_voice_and_keeps_auto(self):
        tts = PlivoTTSService(voice="wDPugzmr5HSlFv9MaXk0", language="ta-IN", auto_detect=True, pace=1.0, sample_rate=8000)
        await tts._update_settings(TTSSettings(language="hi-IN", voice="6uWzc4xFj31t4jNJUaED"))
        self.assertEqual((tts._settings.voice, tts._language), ("6uWzc4xFj31t4jNJUaED", "auto"))

    async def test_gnani_classic_voice_switch(self):
        tts = GnaniTTSService(voice="v2:Asmita", language="ta-IN", auto_detect=True, pace=1.0, sample_rate=8000)
        await tts._update_settings(TTSSettings(language="hi-IN", voice="v2:Nalini"))
        self.assertEqual((tts._settings.voice, tts._language), ("Nalini", "hi-IN"))
        tts3 = GnaniTTSService(voice="v3:Lakshmi", language="ta-IN", auto_detect=True, pace=1.0, sample_rate=8000)
        await tts3._update_settings(TTSSettings(language="en-IN", voice="v3:Lakshmi"))
        self.assertEqual((tts3._settings.voice, tts3._language), ("Lakshmi", "auto"))


class FixedPhrases(unittest.IsolatedAsyncioTestCase):
    async def test_translated_once_per_language_and_used_once_ready(self):
        asked = []

        async def translate(language, texts):
            asked.append(language)
            return {k: f"{v} [{language}]" for k, v in texts.items()}

        phrases = Phrases(base={"goodbye_message": "நன்றி, வணக்கம்!"}, primary="ta-IN", translate=translate)
        phrases.switch("en-IN")
        self.assertEqual(phrases.get("goodbye_message"), "நன்றி, வணக்கம்!")  # not translated yet
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        self.assertEqual(phrases.get("goodbye_message"), "நன்றி, வணக்கம்! [en-IN]")
        phrases.switch("ta-IN")
        phrases.switch("en-IN")
        self.assertEqual(asked, ["en-IN"])
        self.assertEqual(phrases.get("goodbye_message"), "நன்றி, வணக்கம்! [en-IN]")

    async def test_failed_translation_keeps_the_agents_wording(self):
        async def translate(language, texts):
            raise RuntimeError("no credits")

        phrases = Phrases(base={"nudge_message": "இருக்கீங்களா?"}, primary="ta-IN", translate=translate)
        phrases.switch("en-IN")
        await asyncio.sleep(0)
        self.assertEqual(phrases.get("nudge_message"), "இருக்கீங்களா?")


if __name__ == "__main__":
    unittest.main()
