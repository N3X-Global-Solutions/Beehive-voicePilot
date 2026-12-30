"""Plivo speech recognition: settings, languages, transcripts, and reconnecting mid-sentence.
Runs against a small local server that speaks Plivo's protocol (no network, no credits).

Run from backend/:  .venv/bin/python -m unittest discover -s tests -t .
"""

import asyncio
import json
import unittest
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

from pipecat.frames.frames import TranscriptionFrame, VADUserStoppedSpeakingFrame
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.stt_service import WebsocketSTTService
from websockets.asyncio.server import serve

from app.agents.models import AgentConfig
from app.core import config
from app.providers import catalog, factory, plivo
from app.providers.plivo import PlivoSTTService, heard_language, limit_keyterms


def agent(**kw) -> AgentConfig:
    base = dict(language="ta-IN", voice="kayal", stt_provider="plivo", tts_provider="navana", auto_detect_language=True)
    return AgentConfig(**{**base, **kw})


def results(text: str, *, final=True, from_finalize=True, spans=()) -> dict:
    alternative = {"transcript": text, "language_spans": [{"language": c, "transcript": t} for c, t in spans]}
    return {"type": "Results", "is_final": final, "from_finalize": from_finalize, "channel": {"alternatives": [alternative]}}


class Languages(unittest.TestCase):
    def test_defaults_are_own_english_hindi(self):
        self.assertEqual(agent().follow_languages(), ["ta-IN", "en-IN", "hi-IN"])

    def test_never_more_than_four_and_own_language_first(self):
        cfg = agent(caller_languages=["en-IN", "hi-IN", "kn-IN", "te-IN", "ml-IN"])
        self.assertEqual(cfg.follow_languages(), ["ta-IN", "en-IN", "hi-IN", "kn-IN"])
        self.assertEqual(cfg.caller_languages, cfg.follow_languages())

    def test_only_the_primary_language_can_be_chosen(self):
        self.assertEqual(agent(caller_languages=["ta-IN"]).follow_languages(), ["ta-IN"])

    def test_languages_the_voice_cannot_speak_are_dropped(self):
        cfg = agent(tts_provider="plivo", voice=catalog.default_voice("plivo", "ta-IN"), caller_languages=["ta-IN", "ml-IN", "kn-IN"])
        self.assertEqual(cfg.follow_languages(), ["ta-IN", "kn-IN"])

    def test_not_following_still_hears_english(self):
        self.assertEqual(agent(auto_detect_language=False).heard_languages(), ["ta-IN", "en-IN"])
        self.assertEqual(agent(language="en-IN", auto_detect_language=False).heard_languages(), ["en-IN"])

    def test_other_providers_have_no_limit(self):
        cfg = agent(stt_provider="navana", caller_languages=["ta-IN", "hi-IN"])
        self.assertGreater(len(cfg.follow_languages()), 4)

    def test_tracker_stays_within_the_list(self):
        tracker = agent().language_tracker()
        self.assertFalse(tracker.observe("ನನಗೆ ಹೊಸ ಕಂಪ್ಯೂಟರ್ ಬೇಕು").switched)
        self.assertEqual(tracker.observe("मुझे नया कंप्यूटर चाहिए").language, "hi-IN")

    def test_heard_language(self):
        def heard(*spans):
            return heard_language(results("x", spans=spans)["channel"]["alternatives"][0])

        self.assertEqual(heard(("ta", "எனக்கு ஒரு"), ("en", "gaming PC")), "ta-IN")
        self.assertEqual(heard(("en", "can you tell me the price for one"), ("ta", "லேக்"), ("en", "budget")), "en-IN")
        self.assertEqual(heard_language({"languages": ["mr"]}), "mr-IN")
        self.assertIsNone(heard_language({}))


class Settings(unittest.TestCase):
    def query(self, cfg: AgentConfig) -> dict:
        stt, _ = factory.make_stt(cfg, 8000)
        self.assertIsInstance(stt, PlivoSTTService)
        stt._sample_rate = 8000
        return {k: v[0] for k, v in parse_qs(urlsplit(stt._url()).query).items()}

    def test_url(self):
        q = self.query(agent(important_words=["Nuke PC", "EMI"]))
        self.assertEqual((q["language"], q["mayna_languages"]), ("multi", "ta,en,hi"))
        self.assertEqual((q["encoding"], q["sample_rate"], q["endpointing"], q["keyterm"]), ("linear16", "8000", "false", "Nuke PC,EMI"))
        one = self.query(agent(language="en-IN", auto_detect_language=False))
        self.assertEqual(one["language"], "en")
        self.assertNotIn("mayna_languages", one)

    def test_keyterms_fit_plivos_limits(self):
        self.assertEqual(sum(len(t.split()) for t in limit_keyterms(["one two three"] * 40)), 99)
        long = limit_keyterms(["கணினி" * 12] * 50)
        self.assertLess(len(",".join(plivo.quote(t) for t in long)), 8_100)
        self.assertEqual(limit_keyterms([" a, b ", ""]), ["a b"])

    def test_price_is_per_connected_minute(self):
        pricing = catalog.call_pricing("plivo", "navana", "sarvam")
        self.assertEqual(pricing.stt_billing, "connected")


class Connection(unittest.IsolatedAsyncioTestCase):
    """The service's own connect, send and receive code against a local server."""

    async def asyncSetUp(self):
        self.received: list[list] = []  # one list of messages per connection
        self.refuse: list[tuple[int, dict]] = []
        self.drop_first_after = 0  # bytes of audio after which the first connection is cut

        async def handler(ws):
            log: list = []
            self.received.append(log)
            async for message in ws:
                log.append(message)
                if message == json.dumps({"type": "Finalize"}):
                    await ws.send(json.dumps(results("வணக்கம்", spans=[("ta", "வணக்கம்")])))
                audio = sum(len(m) for m in log if isinstance(m, bytes))
                if len(self.received) == 1 and self.drop_first_after and audio >= self.drop_first_after:
                    ws.transport.abort()
                    return

        def refuse(connection, request):
            if self.refuse:
                status, body = self.refuse.pop(0)
                return connection.respond(status, json.dumps(body))

        self.server = await serve(handler, "127.0.0.1", 0, process_request=refuse)
        port = self.server.sockets[0].getsockname()[1]
        for p in (
            patch.object(plivo, "STT_API", f"ws://127.0.0.1:{port}"),
            patch.object(plivo, "_CONNECT_RETRY_WAITS", (0.01, 0.01)),
            patch.object(config, "PLIVO_AUTH_ID", "id"),
            patch.object(config, "PLIVO_AUTH_TOKEN", "token"),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.stt = PlivoSTTService(languages=["ta-IN", "en-IN"], sample_rate=8000)
        self.stt._sample_rate = 8000
        self.stt.push_frame = AsyncMock()
        self.stt._report_error = AsyncMock()
        self.stt._call_event_handler = AsyncMock()
        self.stt.emit_stt_usage_metrics = AsyncMock()
        self.stt.create_task = lambda coro, name=None: asyncio.create_task(coro)

        async def cancel_task(task, timeout=None):
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        self.stt.cancel_task = cancel_task

    async def asyncTearDown(self):
        await self.stt._disconnect()
        self.server.close()

    async def say(self, audio: bytes):
        async for _ in self.stt.run_stt(audio):
            pass

    async def stop_speaking(self):
        self.stt._user_speaking = False
        with patch.object(WebsocketSTTService, "process_frame", AsyncMock()):
            await self.stt.process_frame(VADUserStoppedSpeakingFrame(), FrameDirection.DOWNSTREAM)

    async def until(self, condition):
        for _ in range(300):
            if condition():
                return
            await asyncio.sleep(0.01)
        self.fail("timed out")

    def transcripts(self) -> list[TranscriptionFrame]:
        return [c.args[0] for c in self.stt.push_frame.call_args_list if isinstance(c.args[0], TranscriptionFrame)]

    async def test_a_turn(self):
        await self.stt._connect()
        await self.say(b"\1\0" * 800)
        await self.stop_speaking()
        await self.until(self.transcripts)
        frame = self.transcripts()[0]
        self.assertEqual((frame.text, frame.language, frame.finalized), ("வணக்கம்", "ta-IN", True))
        self.assertEqual(self.received[0], [b"\1\0" * 800, '{"type": "Finalize"}'])
        self.assertEqual(len(self.stt._unheard), 0)

    async def test_connection_cut_mid_sentence_loses_no_audio(self):
        self.drop_first_after = 3200
        self.stt._user_speaking = True
        await self.stt._connect()
        audio = bytes(range(1, 251)) * 64  # 16,000 bytes: one second
        for i in range(0, len(audio), 1600):
            await self.say(audio[i : i + 1600])
            await asyncio.sleep(0.005)
        await self.stop_speaking()
        await self.until(self.transcripts)
        self.assertEqual(len(self.received), 2)
        self.assertEqual(b"".join(m for m in self.received[1] if isinstance(m, bytes)), audio)
        self.assertEqual(self.received[1][-1], '{"type": "Finalize"}')
        self.stt._report_error.assert_not_called()

    async def test_busy_service_is_tried_again(self):
        self.refuse = [(503, {"code": "at_capacity", "error": "busy"}), (429, {"code": "concurrency_limit", "error": "too many"})]
        await self.stt._connect()
        self.assertTrue(self.stt._ready)
        self.stt._report_error.assert_not_called()

    async def test_no_credit_ends_the_call_at_once(self):
        self.refuse = [(400, {"code": "insufficient_balance", "error": "add credit"})] * 3
        await self.stt._connect()
        self.assertEqual(len(self.refuse), 2)  # not tried again
        error = self.stt._report_error.call_args
        self.assertIn("connection failed", error.args[0].error)
        self.assertIn("insufficient", error.args[0].error)
        self.assertTrue(error.kwargs["force_treat_as_permanent"])

    async def test_silence_and_interim_text(self):
        await self.stt._on_results(results("."))
        await self.stt._on_results(results("", from_finalize=True))
        self.stt.push_frame.assert_not_called()
        await self.stt._on_results(results("vana", final=False, from_finalize=False))
        self.assertEqual(self.transcripts(), [])

    async def test_audio_kept_while_idle_is_bounded(self):
        await self.stt._connect()
        for _ in range(30):
            await self.say(b"\0" * 1600)
        self.assertEqual(len(self.stt._unheard), 16_000)


if __name__ == "__main__":
    unittest.main()
