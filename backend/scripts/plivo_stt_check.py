"""Live check of Plivo speech recognition through the app's own service (costs well under Rs 1).

Speaks one sentence per language with Plivo's voices at phone quality (8 kHz), streams them on one
connection in real time, as on a call, and prints what was heard, the language and the delay.
  --wav FILE   use a recording instead (16-bit mono WAV, 8 or 16 kHz; repeat for several turns)
  --drop       also cut the connection in the middle of each sentence, to check nothing is lost

Usage (from backend/, keys in ../.env):
    .venv/bin/python scripts/plivo_stt_check.py [--languages ta-IN,en-IN,hi-IN,kn-IN] [--drop] [--wav a.wav]
"""

import argparse
import asyncio
import sys
import time
import wave
from pathlib import Path

import httpx
from pipecat.frames.frames import (
    ErrorFrame,
    InputAudioRawFrame,
    TranscriptionFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.workers.runner import WorkerRunner

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.core import config  # noqa: E402  (loads .env)
from app.providers.catalog import PLIVO_TTS_MODEL, default_voice, find_voice  # noqa: E402
from app.providers.plivo import PlivoSTTService, tts_url  # noqa: E402

SENTENCES = {
    "ta-IN": "எனக்கு ஒரு புது gaming PC வாங்கணும், price எவ்வளவு ஆகும்?",
    "en-IN": "Can you tell me the price for one lakh budget?",
    "hi-IN": "मुझे कल सुबह दस बजे store visit book करना है।",
    "kn-IN": "ನನಗೆ ಹೊಸ ಕಂಪ್ಯೂಟರ್ ಬೇಕು, ಬೆಲೆ ಎಷ್ಟು ಹೇಳಿ.",
    "te-IN": "నాకు కొత్త కంప్యూటర్ కావాలి, ధర ఎంత?",
}
PAUSE_SECS = 0.3  # the agents' default end-of-turn pause


async def speak(client: httpx.AsyncClient, language: str, rate: int) -> bytes:
    voice = find_voice("plivo", default_voice("plivo", language))
    body = {
        "voice_id": voice["id"], "text": SENTENCES[language], "model_id": PLIVO_TTS_MODEL, "language": voice["api_language"],
        "output_format": {"container": "raw", "encoding": "pcm_s16le", "sample_rate": rate},
    }
    r = await client.post(tts_url(), json=body, auth=(config.PLIVO_AUTH_ID, config.PLIVO_AUTH_TOKEN))
    r.raise_for_status()
    return r.content[: len(r.content) & ~1]


class Listener(FrameProcessor):
    def __init__(self):
        super().__init__()
        self.stopped_at = 0.0
        self.heard = asyncio.Event()
        self.count = 0

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame):
            delay = f"{(time.monotonic() - self.stopped_at) * 1000:.0f} ms" if self.stopped_at else "before the pause"
            print(f"    heard [{frame.language}] {frame.text}   ({delay}, final={frame.finalized})")
            self.count += 1
            if frame.finalized:
                self.heard.set()
        await self.push_frame(frame, direction)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--languages", default="ta-IN,en-IN,hi-IN,kn-IN")
    parser.add_argument("--wav", action="append", default=[])
    parser.add_argument("--drop", action="store_true")
    args = parser.parse_args()
    languages = args.languages.split(",")

    rate, clips = 8000, []
    if args.wav:
        for path in args.wav:
            with wave.open(path) as w:
                if w.getsampwidth() != 2 or w.getnchannels() != 1:
                    sys.exit(f"{path}: needs to be a 16-bit mono WAV")
                rate = w.getframerate()
                clips.append((path, w.readframes(w.getnframes())))
    else:
        async with httpx.AsyncClient(timeout=30) as client:
            clips = [(SENTENCES[c], await speak(client, c, rate)) for c in languages]

    stt, listener = PlivoSTTService(languages=languages, sample_rate=rate, keyterms=["gaming PC"]), Listener()
    worker = PipelineWorker(Pipeline([stt, listener]), params=PipelineParams(audio_in_sample_rate=rate), enable_rtvi=False)
    errors = []

    @worker.event_handler("on_pipeline_error")
    async def on_error(_, frame: ErrorFrame):
        errors.append(frame.error)
        print("    ERROR", frame.error)

    async def play(audio: bytes, drop_at: int | None = None):
        step = rate * 2 // 50  # 20 ms
        for n, i in enumerate(range(0, len(audio), step)):
            if n == drop_at and stt._websocket:
                print("    (cutting the connection)")
                stt._websocket.transport.abort()
            await worker.queue_frame(InputAudioRawFrame(audio=audio[i : i + step], sample_rate=rate, num_channels=1))
            await asyncio.sleep(0.02)

    async def call():
        await asyncio.sleep(1.5)
        for text, audio in clips:
            print(f"  said {text}")
            listener.heard.clear()
            listener.stopped_at = 0.0
            await worker.queue_frame(VADUserStartedSpeakingFrame())
            await play(audio, len(audio) // (rate * 2 // 50) // 2 if args.drop else None)
            await play(b"\0" * int(rate * 2 * PAUSE_SECS))
            listener.stopped_at = time.monotonic()
            await worker.queue_frame(VADUserStoppedSpeakingFrame(stop_secs=PAUSE_SECS))
            quiet = asyncio.create_task(play(b"\0" * rate * 2 * 5))
            try:
                await asyncio.wait_for(listener.heard.wait(), 5)
            except TimeoutError:
                print("    NOTHING HEARD")
            quiet.cancel()
        await worker.cancel()

    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)
    task = asyncio.create_task(call())
    await runner.run()
    await task
    ok = not errors and listener.count >= len(clips)
    print("->", "OK" if ok else "FAILED")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    asyncio.run(main())
