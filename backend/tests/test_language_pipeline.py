"""Following the caller's language on a call: the pipeline step, the AI model's request, and each
speech provider switching mid-call. No network: services are built but never connected.

Run from backend/:  .venv/bin/python -m unittest discover -s tests -t .
"""

import asyncio
import unittest

from pipecat.frames.frames import (
    InterruptionFrame,
    LLMContextFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    STTUpdateSettingsFrame,
    TTSSpeakFrame,
    TTSUpdateSettingsFrame,
)
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.sarvam.llm import SarvamLLMService
from pipecat.services.sarvam.tts import SarvamTTSService
from pipecat.services.settings import STTSettings, TTSSettings
from pipecat.tests.utils import SleepFrame, run_test

from app.agents.models import AgentConfig
from app.providers import catalog, factory, navana
from app.providers.gnani import GnaniTTSService
from app.providers.navana import NavanaSTTService, NavanaTTSService
from app.providers.plivo import PlivoTTSService
from app.voice.language import LanguageTracker, agent_reply_note
from app.voice.language_follow import LanguageFollower, Phrases, ReplyVoiceFollower, script_language

NAVANA_AGENT = AgentConfig(language="ta-IN", voice="kayal", stt_provider="navana", tts_provider="navana", llm_provider="sarvam", auto_detect_language=True)
SARVAM_AGENT = AgentConfig(language="ta-IN", voice="aravind_ta_ads", stt_provider="sarvam", tts_provider="sarvam", auto_detect_language=True)
# Gnani's Classic Pranav (a man, English only) and Plivo's Tamil woman.
GNANI_AGENT = AgentConfig(language="en-IN", voice="v2:Pranav", stt_provider="sarvam", tts_provider="gnani", auto_detect_language=True)
PLIVO_AGENT = AgentConfig(language="ta-IN", voice="wDPugzmr5HSlFv9MaXk0", stt_provider="sarvam", tts_provider="plivo", auto_detect_language=True)


def context_frame(*user_turns: str) -> LLMContextFrame:
    messages = [{"role": "system", "content": "prompt"}, {"role": "assistant", "content": "வணக்கம்!"}]
    for text in user_turns:
        messages += [{"role": "user", "content": text}, {"role": "assistant", "content": "..."}]
    return LLMContextFrame(context=LLMContext(messages[:-1]))


def reply(*chunks: str) -> list:
    return [LLMFullResponseStartFrame(), *(LLMTextFrame(c) for c in chunks), LLMFullResponseEndFrame()]


def follower_for(cfg: AgentConfig, **kw) -> ReplyVoiceFollower:
    return ReplyVoiceFollower(factory.language_plan(cfg), language=cfg.language, **kw)


class TurnFollower(unittest.IsolatedAsyncioTestCase):
    async def test_decides_the_turn_without_touching_the_voice(self):
        cfg = SARVAM_AGENT
        tracker = LanguageTracker(cfg.language, cfg.spoken_languages())
        switches, turns = [], []
        follower = LanguageFollower(
            tracker, factory.language_plan(cfg), on_switch=lambda turn, line: switches.append(line), on_turn=turns.append
        )
        down, up = await run_test(follower, frames_to_send=[context_frame("Talk in English please")])
        self.assertEqual([type(f) for f in down], [LLMContextFrame])  # the voice follows the reply itself
        self.assertEqual(up, [])  # Sarvam hears every language: no speech-model change
        self.assertEqual(switches, ["Language switched to English: the caller asked for it."])
        self.assertEqual((tracker.current, turns[0].reason), ("en-IN", "asked"))

    async def test_same_turn_again_after_a_tool_call_is_not_decided_twice(self):
        cfg = SARVAM_AGENT
        turns = []
        follower = LanguageFollower(LanguageTracker(cfg.language, cfg.spoken_languages()), factory.language_plan(cfg), on_turn=turns.append)
        frame = context_frame("Talk in English please")
        await run_test(follower, frames_to_send=[frame, LLMContextFrame(context=frame.context)])
        self.assertEqual(len(turns), 1)

    async def test_navana_switches_its_speech_model(self):
        cfg = NAVANA_AGENT
        follower = LanguageFollower(LanguageTracker(cfg.language, cfg.spoken_languages()), factory.language_plan(cfg))
        down, up = await run_test(
            follower,
            frames_to_send=[context_frame("Hindi mein baat kijiye please")],
            expected_down_frames=[LLMContextFrame],
            expected_up_frames=[STTUpdateSettingsFrame],
        )
        self.assertEqual(up[0].delta.model, "hi-en-banking-v2-8khz")

    async def test_navana_english_keeps_the_speech_model(self):
        cfg = NAVANA_AGENT
        follower = LanguageFollower(LanguageTracker(cfg.language, cfg.spoken_languages()), factory.language_plan(cfg))
        _, up = await run_test(follower, frames_to_send=[context_frame("Talk in English please")])
        self.assertEqual(up, [])


class VoiceFollowsTheReply(unittest.IsolatedAsyncioTestCase):
    async def test_switches_before_the_first_word(self):
        cfg = SARVAM_AGENT
        voices = []
        follower = follower_for(cfg, on_voice=lambda language, voice: voices.append((language, voice)))
        down, _ = await run_test(follower, frames_to_send=reply("Sure, ", "the price of this laptop is ₹45,000."))
        self.assertEqual(
            [type(f) for f in down],
            [LLMFullResponseStartFrame, TTSUpdateSettingsFrame, LLMTextFrame, LLMTextFrame, LLMFullResponseEndFrame],
        )
        self.assertEqual((down[1].delta.language, down[1].delta.voice), ("en-IN", cfg.voice_for("en-IN")))
        self.assertEqual(voices, [("en-IN", cfg.voice_for("en-IN"))])
        self.assertEqual(follower.language, "en-IN")

    async def test_same_language_no_update(self):
        down, _ = await run_test(follower_for(SARVAM_AGENT), frames_to_send=reply("இந்த லேப்டாப் விலை ₹45,000."))
        self.assertNotIn(TTSUpdateSettingsFrame, [type(f) for f in down])

    async def test_brand_name_at_the_start_doesnt_decide(self):
        cfg = AgentConfig(language="en-IN", voice="dev_en_conversational", stt_provider="sarvam", tts_provider="sarvam", auto_detect_language=True)
        down, _ = await run_test(follower_for(cfg), frames_to_send=reply("Nuke PC ", "में आपका स्वागत है, आप कौन सा लैपटॉप देख रहे हैं?"))
        update = next(f for f in down if isinstance(f, TTSUpdateSettingsFrame))
        self.assertEqual(update.delta.language, "hi-IN")
        self.assertEqual(catalog.gender(catalog.find_voice("sarvam", update.delta.voice)), "male")

    async def test_short_reply_never_moves_the_voice(self):
        down, _ = await run_test(follower_for(SARVAM_AGENT), frames_to_send=reply("OK."))
        self.assertNotIn(TTSUpdateSettingsFrame, [type(f) for f in down])

    async def test_frames_during_the_hold_keep_their_order(self):
        down, _ = await run_test(
            follower_for(SARVAM_AGENT),
            frames_to_send=[LLMFullResponseStartFrame(), LLMTextFrame("Let me"), TTSSpeakFrame("One moment."), LLMTextFrame(" check the price for you."), LLMFullResponseEndFrame()],
        )
        self.assertEqual(
            [type(f) for f in down],
            [LLMFullResponseStartFrame, TTSUpdateSettingsFrame, LLMTextFrame, TTSSpeakFrame, LLMTextFrame, LLMFullResponseEndFrame],
        )

    async def test_interruption_drops_what_is_held(self):
        follower = follower_for(SARVAM_AGENT)
        down, _ = await run_test(
            follower,
            frames_to_send=[LLMFullResponseStartFrame(), LLMTextFrame("Sure"), SleepFrame(sleep=0.05), InterruptionFrame()],
        )
        self.assertEqual([type(f) for f in down], [LLMFullResponseStartFrame, InterruptionFrame])
        self.assertEqual(follower.language, "ta-IN")

    async def test_wrong_language_is_noted(self):
        notes = []
        follower = follower_for(SARVAM_AGENT, expected=lambda: "ta-IN", on_note=notes.append)
        await run_test(follower, frames_to_send=reply("Sure, the price of this laptop is ₹45,000."))
        self.assertEqual(notes, ["The agent replied in English letters instead of Tamil."])
        notes.clear()
        await run_test(follower_for(SARVAM_AGENT, expected=lambda: "ta-IN", on_note=notes.append), frames_to_send=reply("விலை ₹45,000."))
        self.assertEqual(notes, [])

    def test_devanagari_is_the_calls_hindi_or_marathi(self):
        text = "मला नवीन संगणक पाहिजे"
        self.assertEqual(script_language(text, ["en-IN", "hi-IN", "mr-IN"], "mr-IN"), "mr-IN")
        self.assertEqual(script_language(text, ["en-IN", "hi-IN", "mr-IN"], "en-IN"), "hi-IN")
        self.assertEqual(script_language(text, ["en-IN", "mr-IN"], "en-IN"), "mr-IN")
        self.assertIsNone(script_language("నమస్కారం", ["en-IN", "hi-IN"], "en-IN"))  # not a call language


class EveryVoiceProvider(unittest.IsolatedAsyncioTestCase):
    """The voice follows the reply the same way with Sarvam, Navana, Gnani and Plivo voices, and never
    changes the speaker's gender."""

    async def switched_to(self, cfg: AgentConfig, *chunks: str) -> TTSSettings:
        down, _ = await run_test(follower_for(cfg), frames_to_send=reply(*chunks))
        return next(f for f in down if isinstance(f, TTSUpdateSettingsFrame)).delta

    async def test_navana_keeps_its_voice_and_changes_the_language(self):
        delta = await self.switched_to(NAVANA_AGENT, "Sure, the price of this laptop is ₹45,000.")
        self.assertEqual((delta.language, delta.voice), ("en-IN", "kayal"))

    async def test_gnani_classic_moves_to_a_man_who_speaks_tamil(self):
        delta = await self.switched_to(GNANI_AGENT, "இந்த லேப்டாப் விலை ₹45,000 ஆகும்.")
        voice = catalog.find_voice("gnani", delta.voice)
        self.assertEqual((delta.language, catalog.gender(voice)), ("ta-IN", "male"))
        self.assertTrue(catalog.voice_fits(voice, "ta-IN"))
        tts = factory.make_tts(GNANI_AGENT, 8000)
        await tts._update_settings(delta)
        self.assertEqual((tts._settings.voice, tts._settings.model), (voice["name"], voice["model"]))

    async def test_plivo_moves_to_a_woman_who_speaks_hindi(self):
        delta = await self.switched_to(PLIVO_AGENT, "इस लैपटॉप की कीमत ₹45,000 है।")
        voice = catalog.find_voice("plivo", delta.voice)
        self.assertEqual((delta.language, voice["language"], catalog.gender(voice)), ("hi-IN", "hi-IN", "female"))

    def test_languages_without_a_voice_of_the_same_gender_are_not_offered(self):
        # Plivo has no woman's voice in Telugu or Gujarati: a woman's agent doesn't switch to them.
        spoken = PLIVO_AGENT.spoken_languages()
        self.assertEqual(spoken[0], "ta-IN")
        self.assertIn("hi-IN", spoken)
        self.assertNotIn("te-IN", spoken)
        self.assertNotIn("gu-IN", spoken)
        self.assertEqual(set(factory.language_plan(PLIVO_AGENT).voices), set(spoken))
        self.assertNotIn("Telugu", PLIVO_AGENT.language_rule())
        # Navana and Gnani v3 voices speak every language they offer.
        self.assertEqual(NAVANA_AGENT.spoken_languages(), NAVANA_AGENT.follow_languages())
        gnani3 = GNANI_AGENT.model_copy(update={"voice": "v3:Lakshmi"})
        self.assertEqual(gnani3.spoken_languages(), gnani3.follow_languages())

    def test_never_the_other_gender(self):
        for provider in ("sarvam", "navana", "gnani", "plivo"):
            for main in catalog.voices(provider):
                g = catalog.gender(main)
                for language in catalog.part(provider, "tts")["languages"]:
                    picked = catalog.matching_voice(provider, main["id"], language)
                    if picked and picked != main["id"]:
                        other = catalog.find_voice(provider, picked)
                        same = other["name"].lower() == main["name"].lower() or (g is not None and catalog.gender(other) == g)
                        self.assertTrue(same, f"{provider} {main['id']} -> {picked} for {language}")


class SarvamLanguageReset(unittest.IsolatedAsyncioTestCase):
    """Sarvam keeps the first language it detects for the whole call unless told to detect again."""

    def make(self, language=None):
        from app.voice.sarvam_stt import SarvamAutoLanguageSTTService

        stt = SarvamAutoLanguageSTTService(
            api_key="test", sample_rate=8000, settings=SarvamAutoLanguageSTTService.Settings(language=language, mode="transcribe")
        )
        sent, errors = [], []

        async def send_json(payload):
            sent.append(payload)
            return True

        async def push_error(**kw):
            errors.append(kw)

        stt._send_json, stt.push_error = send_json, push_error
        return stt, sent, errors

    async def final(self, stt, text="नमस्ते"):
        stt.push_frame = lambda *a, **k: asyncio.sleep(0)
        stt.emit_stt_usage_metrics = lambda: asyncio.sleep(0)
        stt._trace_transcription = lambda *a, **k: asyncio.sleep(0)
        await stt._handle_final_transcript({"text": text, "language": "hi-IN"})

    async def test_resets_after_every_final(self):
        stt, sent, _ = self.make()
        await self.final(stt)
        await self.final(stt)
        self.assertEqual(sent, [{"event": "config.update", "language_code": "auto"}] * 2)

    async def test_fixed_language_never_resets(self):
        stt, sent, _ = self.make(language="hi-IN")
        await self.final(stt)
        self.assertEqual(sent, [])

    async def test_a_rejected_reset_stops_quietly(self):
        stt, sent, errors = self.make()
        await self.final(stt)
        await stt._handle_error({"event": "error", "data": {"code": "invalid_config", "message": "language_code"}})
        self.assertEqual(errors, [])  # not reported: the pipeline would end the call
        await self.final(stt)
        self.assertEqual(len(sent), 1)
        await stt._handle_error({"event": "error", "data": {"message": "something else"}})
        self.assertEqual(len(errors), 1)  # other errors still go through

    def test_factory_uses_it_for_both_turn_modes(self):
        from app.voice.sarvam_stt import LanguageResetMixin

        for mode in ("fast", "sarvam"):
            stt, _ = factory.make_stt(SARVAM_AGENT.model_copy(update={"turn_detection": mode}), 8000)
            self.assertIsInstance(stt, LanguageResetMixin, mode)


class TranscriptLabels(unittest.TestCase):
    def test_caller_and_agent_lines_say_their_language(self):
        from app.voice.call_metrics import CallMetricsObserver

        metrics = CallMetricsObserver()
        metrics.transcript.append({"role": "user", "text": "Mujhe gaming laptop chahiye", "at": 0, "stt_language": "en-IN"})
        tracker = LanguageTracker("en-IN", ["en-IN", "hi-IN"])
        metrics.label_caller_turn(tracker.observe("Mujhe gaming laptop chahiye"))
        line = metrics.transcript[-1]
        self.assertEqual((line["language"], line["heard"], line["stt_language"]), ("hi-IN", "hi-IN", "en-IN"))
        self.assertTrue(line["reason"].startswith("words hi"))
        metrics.reply_voice = lambda: ("hi-IN", "kavya_hi_conversational")
        metrics._bot_voice = metrics.reply_voice()
        metrics._bot_text = ["जी, बताइए।"]
        metrics.add_note("The agent replied in English letters instead of Hindi.")
        metrics._flush_bot_text()
        agent, note = metrics.transcript[-2:]
        self.assertEqual((agent["role"], agent["language"], agent["voice"]), ("agent", "hi-IN", "kavya_hi_conversational"))
        self.assertEqual(note["role"], "event")


class LLMNote(unittest.TestCase):
    def test_request_carries_the_note_and_the_context_does_not(self):
        llm = factory.make_llm(SARVAM_AGENT)
        self.assertIsInstance(llm, SarvamLLMService)
        tracker = LanguageTracker("ta-IN", SARVAM_AGENT.spoken_languages())
        tracker.observe("Talk in English please")
        llm.set_reply_note(lambda messages: agent_reply_note(SARVAM_AGENT, tracker, messages))
        messages = [{"role": "system", "content": "prompt"}, {"role": "user", "content": "Talk in English please"}]
        params = llm.build_chat_completion_params({"messages": messages})
        self.assertIn("Reply in English, using only the Latin alphabet.", params["messages"][-1]["content"])
        self.assertTrue(params["messages"][-1]["content"].endswith("not as its first word.]"))
        self.assertEqual(messages[-1]["content"], "Talk in English please")
        self.assertEqual(params["messages"][0], messages[0])  # the prompt's start stays the same: cache-friendly

    def test_the_note_never_names_the_last_openers(self):
        # Naming them ("don't start with 'சரிங்க' again") made the model rotate to the next stock phrase.
        llm = factory.make_llm(SARVAM_AGENT)
        tracker = LanguageTracker("ta-IN", SARVAM_AGENT.spoken_languages(), style="everyday")
        llm.set_reply_note(lambda messages: agent_reply_note(SARVAM_AGENT, tracker, messages))
        messages = [
            {"role": "system", "content": "prompt"},
            {"role": "assistant", "content": "சரிங்க, 2 adults. எந்த தேதி?"},
            {"role": "user", "content": "25th"},
        ]
        note = llm.build_chat_completion_params({"messages": messages})["messages"][-1]["content"]
        self.assertIn("Reply in everyday spoken Tamil", note)
        self.assertNotIn("சரிங்க", note)
        self.assertNotIn("Don't start with", note)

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
