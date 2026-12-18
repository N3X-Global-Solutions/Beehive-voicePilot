"""Following the caller's language on a call: the step that switches the voice, the AI model's
requests (tagged history, asking again), the call transcript, and each speech provider switching
mid-call. No network: services are built but never connected; the AI model is a fake client.

Run from backend/:  .venv/bin/python -m unittest discover -s tests -t .
"""

import asyncio
import unittest
from types import SimpleNamespace as NS

from pipecat.frames.frames import (
    InterruptionFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    STTUpdateSettingsFrame,
    TranscriptionFrame,
    TTSTextFrame,
    TTSUpdateSettingsFrame,
)
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.services.sarvam.llm import SarvamLLMService
from pipecat.services.sarvam.tts import SarvamTTSService
from pipecat.services.settings import STTSettings, TTSSettings
from pipecat.tests.utils import run_test
from pipecat.utils.time import time_now_iso8601

from app.agents.models import AgentConfig
from app.providers import factory, navana
from app.providers.gnani import GnaniTTSService
from app.providers.navana import NavanaSTTService, NavanaTTSService
from app.providers.plivo import PlivoTTSService
from app.voice.call_metrics import CallMetricsObserver
from app.voice.language import ReplyLanguage
from app.voice.language_follow import Phrases, ReplyLanguageSwitch, switch_line

NAVANA_AGENT = AgentConfig(language="ta-IN", voice="kayal", stt_provider="navana", tts_provider="navana", llm_provider="sarvam", auto_detect_language=True)
SARVAM_AGENT = AgentConfig(language="ta-IN", voice="aravind_ta_ads", stt_provider="sarvam", tts_provider="sarvam", auto_detect_language=True)


def reply(*pieces: str) -> list:
    """One streamed reply from the AI model, as the frames reach the step after it."""
    return [LLMFullResponseStartFrame(), *(LLMTextFrame(p) for p in pieces), LLMFullResponseEndFrame()]


def spoken(frames: list) -> str:
    return "".join(f.text for f in frames if isinstance(f, LLMTextFrame))


def switch_step(cfg: AgentConfig, **kw):
    state = ReplyLanguage(cfg.language, cfg.follow_languages(), switching=cfg.language_switching)
    switches: list[str] = []
    step = ReplyLanguageSwitch(state, factory.language_plan(cfg), on_switch=switches.append, **kw)
    return state, step, switches


class Switch(unittest.IsolatedAsyncioTestCase):
    async def test_the_voice_switches_before_the_reply_and_the_tag_is_never_spoken(self):
        state, step, switches = switch_step(SARVAM_AGENT)
        down, up = await run_test(step, frames_to_send=reply("<Eng", "lish> Sure, I can", " help you with that today."))
        kinds = [type(f) for f in down]
        self.assertEqual(kinds[:2], [LLMFullResponseStartFrame, TTSUpdateSettingsFrame])
        self.assertEqual(kinds[-1], LLMFullResponseEndFrame)
        update = down[1]
        self.assertEqual((update.delta.language, update.delta.voice), ("en-IN", SARVAM_AGENT.voice_for("en-IN")))
        self.assertEqual(spoken(down), "Sure, I can help you with that today.")
        self.assertEqual(up, [])  # Sarvam hears every language: no speech-model change
        self.assertEqual((state.current, switches), ("en-IN", ["en-IN"]))

    async def test_same_language_no_update(self):
        state, step, switches = switch_step(SARVAM_AGENT)
        down, _ = await run_test(step, frames_to_send=reply("<Tamil>", " சரி, உங்களுக்கு என்ன", " வேண்டும்?"))
        self.assertNotIn(TTSUpdateSettingsFrame, [type(f) for f in down])
        self.assertEqual(spoken(down), "சரி, உங்களுக்கு என்ன வேண்டும்?")
        self.assertEqual(switches, [])

    async def test_short_reply_is_decided_at_its_end(self):
        state, step, _ = switch_step(SARVAM_AGENT)
        down, _ = await run_test(step, frames_to_send=reply("<English>", " Sure!"))
        self.assertEqual([type(f) for f in down], [LLMFullResponseStartFrame, TTSUpdateSettingsFrame, LLMTextFrame, LLMFullResponseEndFrame])
        self.assertEqual(spoken(down), "Sure!")

    async def test_the_voice_follows_the_words_when_the_tag_is_wrong(self):
        state, step, _ = switch_step(SARVAM_AGENT)
        down, _ = await run_test(step, frames_to_send=reply("<English> ", "తప్పకుండా అండి, మీకు సహాయం చేస్తాను"))
        self.assertEqual(down[1].delta.language, "te-IN")

    async def test_navana_switches_its_speech_model(self):
        state, step, _ = switch_step(NAVANA_AGENT)
        down, up = await run_test(
            step, frames_to_send=reply("<Hindi>", " जी बिल्कुल, बताइए"), expected_up_frames=[STTUpdateSettingsFrame]
        )
        self.assertEqual((down[1].delta.language, down[1].delta.voice), ("hi-IN", "kayal"))  # Navana voices speak every language
        self.assertEqual(up[0].delta.model, "hi-en-banking-v2-8khz")

    async def test_navana_english_keeps_the_speech_model(self):
        state, step, _ = switch_step(NAVANA_AGENT)
        down, up = await run_test(step, frames_to_send=reply("<English>", " Sure, I can help you with that."))
        self.assertIn(TTSUpdateSettingsFrame, [type(f) for f in down])
        self.assertEqual(up, [])

    async def test_an_interrupted_reply_is_dropped(self):
        state, step, switches = switch_step(SARVAM_AGENT)
        frames = [LLMFullResponseStartFrame(), LLMTextFrame("<English> Sure"), InterruptionFrame(), *reply("<Tamil> சரி")]
        down, _ = await run_test(step, frames_to_send=frames)
        self.assertEqual(spoken(down), "சரி")
        self.assertEqual((state.current, switches), ("ta-IN", []))

    def test_transcript_line(self):
        self.assertEqual(switch_line("te-IN"), "Language switched to Telugu.")


def chunk(text: str | None = None, tool: bool = False):
    delta = NS(content=text, tool_calls=[NS(index=0, id="t1", function=NS(name="end_call", arguments="{}"))] if tool else None)
    return NS(choices=[NS(delta=delta)], usage=None, model="sarvam-105b")


class FakeStream:
    def __init__(self, *chunks):
        self.chunks, self.closed = chunks, False

    def __aiter__(self):
        return self._gen()

    async def _gen(self):
        for c in self.chunks:
            yield c

    async def close(self):
        self.closed = True


class Requests(unittest.IsolatedAsyncioTestCase):
    """What the AI model is sent, and asking again when a reply contradicts its tag."""

    def llm(self, cfg: AgentConfig, *streams: FakeStream):
        llm = factory.make_llm(cfg)
        llm.set_reply_language(ReplyLanguage(cfg.language, cfg.follow_languages(), switching=cfg.language_switching))
        sent: list[dict] = []

        async def create(**params):
            sent.append(params)
            return streams[len(sent) - 1]

        llm._client = NS(chat=NS(completions=NS(create=create)))
        return llm, sent

    async def answer(self, llm, caller: str) -> list[str]:
        context = LLMContext([{"role": "assistant", "content": "வணக்கம்!"}, {"role": "user", "content": caller}])
        stream = await llm.get_chat_completions(context)
        return [c.choices[0].delta.content async for c in stream if c.choices[0].delta.content]

    def test_request_shows_earlier_replies_tagged_and_the_context_does_not(self):
        llm = factory.make_llm(SARVAM_AGENT)
        self.assertIsInstance(llm, SarvamLLMService)
        llm.set_reply_language(ReplyLanguage("ta-IN", SARVAM_AGENT.follow_languages()))
        messages = [{"role": "system", "content": "prompt"}, {"role": "assistant", "content": "வணக்கம்!"}, {"role": "user", "content": "hi"}]
        params = llm.build_chat_completion_params({"messages": messages})
        self.assertEqual(params["messages"][1]["content"], "<Tamil> வணக்கம்!")
        self.assertEqual(messages[1]["content"], "வணக்கம்!")
        self.assertEqual(params["messages"][-1], messages[-1])  # nothing added to the caller's words

    def test_nothing_changes_when_not_following(self):
        llm = factory.make_llm(SARVAM_AGENT.model_copy(update={"auto_detect_language": False}))
        messages = [{"role": "assistant", "content": "வணக்கம்!"}, {"role": "user", "content": "hi"}]
        self.assertEqual(llm.build_chat_completion_params({"messages": messages})["messages"], messages)

    async def test_asks_again_when_the_text_contradicts_the_tag(self):
        first = FakeStream(chunk("<English>"), chunk(" நிச்சயமாக! நீங்கள் எத்தனை பேர்"), chunk(" வருகிறீர்கள்?"))
        second = FakeStream(chunk("<English>"), chunk(" Sure! How many guests are coming?"))
        llm, sent = self.llm(SARVAM_AGENT, first, second)
        out = await self.answer(llm, "uh, like I wanna stay for three days in Coimbatore")
        self.assertEqual(out, ["<English>", " Sure! How many guests are coming?"])  # nothing of the first reply
        self.assertTrue(first.closed)
        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[1]["messages"][-1]["role"], "system")
        self.assertIn("Your reply must be in English", sent[1]["messages"][-1]["content"])
        self.assertEqual(sent[1]["messages"][:-1], sent[0]["messages"])
        self.assertIsNone(llm._correction)  # only that one request carried it

    async def test_a_consistent_reply_passes_untouched(self):
        stream = FakeStream(chunk("<English>"), chunk(" Sure! How many guests"), chunk(" are coming?"))
        llm, sent = self.llm(SARVAM_AGENT, stream)
        self.assertEqual(await self.answer(llm, "I wanna stay"), ["<English>", " Sure! How many guests", " are coming?"])
        self.assertEqual(len(sent), 1)

    async def test_the_words_win_when_the_caller_wrote_in_them(self):
        stream = FakeStream(chunk("<English> తప్పకుండా! మా WhatsApp నంబర్"), chunk(" +91 99430 88882."))
        llm, sent = self.llm(SARVAM_AGENT, stream)
        await self.answer(llm, "నాకు రూమ్ బుక్ చేయాలి, మీ WhatsApp నంబర్ ఏంటి?")
        self.assertEqual(len(sent), 1)

    async def test_no_second_look_when_switching_only_on_request(self):
        stream = FakeStream(chunk("<English> அருமை! ஒரு லட்சம் ரூபாய் பட்ஜெட்டில்"), chunk(" நல்ல build தரலாம்."))
        llm, sent = self.llm(SARVAM_AGENT.model_copy(update={"language_switching": "on_request"}), stream)
        await self.answer(llm, "I need a gaming PC under one lakh.")
        self.assertEqual(len(sent), 1)

    async def test_a_tool_call_passes_as_it_comes(self):
        stream = FakeStream(chunk(tool=True), chunk(tool=True))
        llm, sent = self.llm(SARVAM_AGENT, stream)
        context = LLMContext([{"role": "user", "content": "bye"}])
        chunks = [c async for c in await llm.get_chat_completions(context)]
        self.assertEqual(len(chunks), 2)
        self.assertEqual(len(sent), 1)


class Transcript(unittest.IsolatedAsyncioTestCase):
    async def test_lines_note_their_language(self):
        metrics = CallMetricsObserver(language="ta-IN")

        async def push(frame):
            await metrics.on_push_frame(NS(frame=frame))

        await push(TranscriptionFrame("Talk in English please", "caller", time_now_iso8601(), language="en-IN"))
        await push(TTSTextFrame("வணக்கம்!", text_type="sentence"))
        await push(TTSUpdateSettingsFrame(delta=TTSSettings(language="en-IN", voice="aditi_en_stories")))
        await push(TTSTextFrame("Sure, I can help.", text_type="sentence"))
        metrics._flush_bot_text()
        lines = [(line["role"], line["text"], line.get("language")) for line in metrics.transcript]
        self.assertEqual(lines, [
            ("user", "Talk in English please", "en-IN"),
            ("agent", "வணக்கம்!", "ta-IN"),
            ("agent", "Sure, I can help.", "en-IN"),
        ])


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

    def test_sarvam_stt_codemix_only_when_following(self):
        follow, _ = factory.make_stt(SARVAM_AGENT, 8000)
        fixed, _ = factory.make_stt(SARVAM_AGENT.model_copy(update={"auto_detect_language": False}), 8000)
        self.assertEqual(follow._settings.mode, "codemix")
        self.assertEqual(fixed._settings.mode, "transcribe")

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
