"""Live check of "Follow the caller's language" against the real providers (costs about Rs 1).

  --llm     Replays scripted calls through the AI model, turn by turn, with the agent's real prompt
            and the language note, and checks each reply is in the language the tracker chose.
            --compare also runs the old rule (no note) on the same calls, for a before/after.
  --sarvam  Sarvam voice: one socket, Tamil speaker, then a new config with an English speaker
            mid-stream (what a switch does on a call); both must return audio.
  --navana  Navana voice in Tamil and English with the same speaker, and its speech recognition
            accepting each model a switch can move to.

Usage (from backend/, keys in ../.env):
    .venv/bin/python scripts/language_check.py --llm --compare --sarvam --navana
"""

import argparse
import asyncio
import base64
import json
import sys
import time
import uuid
from pathlib import Path

import httpx
import websockets

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.agents.models import AgentConfig  # noqa: E402
from app.core import config  # noqa: E402  (loads .env)
from app.providers import navana  # noqa: E402
from app.providers.catalog import LANGUAGES  # noqa: E402
from app.providers.factory import chat_request  # noqa: E402
from app.voice.language import LanguageTracker, detect_language, with_note  # noqa: E402

INSTRUCTIONS = (
    "You are Bharathi, a friendly sales agent for Nuke PC, a computer shop in Chennai that builds gaming "
    "and office PCs. You called this person because they enquired about a new PC. Find out what they need "
    "the PC for and their budget, suggest a suitable build, and offer to book a store visit. Keep replies "
    "short."
)

CALLS = {
    # The real call where the agent stayed in Tamil/Hindi after "talk in English".
    "real call (Tamil agent)": (
        "ta-IN",
        "வணக்கம், Nuke PC-க்கு வரவேற்கிறோம்! நான் பாரதி பேசுகிறேன். இன்று உங்களுக்கு எப்படி உதவ முடியும்?",
        [
            "பாரதி, என்ன? எதுக்கு கூப்பிட்டீங்க எனக்கு?",
            "எனக்கு புதுசா ஒரு PC வாங்கணும்.",
            "Bharati, I do have a foreigner with me. Could he talk in English or he could also understand?",
            "Talk in English, talk in English.",
            "Okay, could you talk in Hindi?",
            "I want to explore the options in gaming PC.",
            "मेरा बजट 1 लाख।",
            "The problem is I couldn't understand you when you're talking in Hindi.",
            "இல்லை, தமிழில் பேசினா கூட ஓகே தான். பட்ஜெட் 1,00,000-ன்னா நல்ல பிசி வாங்கலாம்னு சொன்னீங்களா?",
        ],
    ),
    "English caller on a Tamil agent": (
        "ta-IN",
        "வணக்கம், Nuke PC-யிலிருந்து பாரதி பேசுகிறேன். புது PC பற்றி கேட்டிருந்தீர்கள், பேச நேரம் இருக்கிறதா?",
        [
            "Sorry, I don't understand Tamil. Can we talk in English?",
            "I need a PC for video editing, around eighty thousand rupees.",
            "Okay. What graphics card would you suggest?",
        ],
    ),
    "Hindi agent, caller moves around": (
        "hi-IN",
        "नमस्ते, मैं Nuke PC से भारती बोल रही हूँ। आपने नए PC के बारे में पूछा था, क्या अभी बात कर सकते हैं?",
        [
            "हाँ बोलिए, लेकिन तमिल में बात कीजिए।",
            "எனக்கு office வேலைக்கு ஒரு PC வேணும்.",
            "Telugu lo matladandi please",
            "ఎంత ఖర్చు అవుతుంది?",
            "ठीक है, अब वापस हिंदी में बोलिए।",
        ],
    ),
}

OLD_RULE = (
    "Reply in the same language the caller is speaking, written in that language's own script; "
    "code-mixed speech like Hinglish is fine. If unsure, use {name}."
)


def in_language(text: str, expected: str) -> bool:
    """Is the reply written in the expected language? Script-based; English needs mostly Latin letters."""
    latin = sum(c.isascii() and c.isalpha() for c in text)
    letters = sum(c.isalpha() for c in text) or 1
    if expected == "en-IN":
        return latin / letters >= 0.8
    heard = detect_language(text, primary=expected)
    return heard.language == expected or (expected == "mr-IN" and heard.language == "hi-IN")


async def run_call(client: httpx.AsyncClient, name: str, language: str, greeting: str, turns: list[str], old: bool) -> tuple[int, int]:
    cfg = AgentConfig(language=language, voice="kayal", stt_provider="sarvam", tts_provider="navana", auto_detect_language=True, instructions=INSTRUCTIONS, greeting=greeting)
    system = cfg.system_prompt()
    if old:
        system = system.replace(cfg.language_rule(), OLD_RULE.format(name=LANGUAGES[language]))
    system += "\n\nYou are calling this person (an outbound call): they did not call you."
    tracker = LanguageTracker(cfg.language, cfg.follow_languages())
    messages = [{"role": "system", "content": system}, {"role": "assistant", "content": greeting}]
    url, headers, extra = chat_request("sarvam")
    ok = 0
    print(f"\n=== {name} ({'old rule' if old else 'new'}) ===")
    for text in turns:
        messages.append({"role": "user", "content": text})
        tracker.observe(text)
        expected = tracker.current
        request = messages if old else with_note(messages, tracker.reply_note())
        for attempt in range(3):
            resp = await client.post(url, headers=headers, json={"messages": request, "temperature": 0.3, "max_tokens": 300, **extra})
            if resp.status_code not in (429, 503):
                break
            await asyncio.sleep(1 + attempt)
        resp.raise_for_status()
        reply = (resp.json()["choices"][0]["message"].get("content") or "").strip()
        messages.append({"role": "assistant", "content": reply})
        good = in_language(reply, expected)
        ok += good
        print(f"  {'✓' if good else '✗'} want {expected}  | caller: {text[:50]}")
        print(f"      agent: {reply[:110]}")
    return ok, len(turns)


async def check_llm(compare: bool):
    async with httpx.AsyncClient(timeout=60) as client:
        results = {}
        for old in ([False, True] if compare else [False]):
            total_ok = total = 0
            for name, (language, greeting, turns) in CALLS.items():
                ok, n = await run_call(client, name, language, greeting, turns, old)
                total_ok, total = total_ok + ok, total + n
            results["old rule" if old else "new"] = (total_ok, total)
        print("\nReplies in the right language:")
        for label, (ok, n) in results.items():
            print(f"  {label:9} {ok}/{n}")
        return results


async def check_sarvam():
    url = "wss://api.sarvam.ai/text-to-speech/ws?model=bulbul:v4-flash&send_completion_event=true"
    base = {"speech_sample_rate": "8000", "enable_preprocessing": False, "min_buffer_size": 30, "max_chunk_length": 150,
            "output_audio_codec": "linear16", "output_audio_bitrate": "128k", "pace": 1.0, "model": "bulbul:v4-flash"}
    results = []
    async with websockets.connect(url, additional_headers={"api-subscription-key": config.SARVAM_API_KEY}) as ws:
        for language, speaker, text in (
            ("ta-IN", "aravind_ta_ads", "வணக்கம், நான் பாரதி பேசுகிறேன்."),
            ("en-IN", "aditi_en_stories", "Sure, I'll continue in English from now on."),
        ):
            await ws.send(json.dumps({"type": "config", "data": {**base, "target_language_code": language, "speaker": speaker}}))
            await ws.send(json.dumps({"type": "text", "data": {"text": text}}))
            await ws.send(json.dumps({"type": "flush"}))
            audio, error, started = 0, None, time.monotonic()
            while time.monotonic() - started < 15:
                try:
                    msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
                except TimeoutError:
                    break
                if msg.get("type") == "audio":
                    audio += len(base64.b64decode(msg["data"]["audio"]))
                elif msg.get("type") == "error":
                    error = msg["data"].get("message")
                    break
                elif msg.get("type") == "event" and msg.get("data", {}).get("event_type") == "final":
                    break
            results.append((language, speaker, audio, error))
            print(f"  Sarvam {language} {speaker}: {audio} bytes of audio{f', error: {error}' if error else ''}")
    return all(a > 0 and not e for _, _, a, e in results)


async def check_navana():
    good = True
    async with httpx.AsyncClient(timeout=30) as client:
        for lang, text in (("ta", "வணக்கம், நான் பாரதி பேசுகிறேன்."), ("en", "Sure, I'll continue in English."), ("hi", "ठीक है, अब हिंदी में बात करते हैं।")):
            resp = await client.post(
                config.NAVANA_TTS_URL,
                json={"text": text, "lang": lang, "voice": "kayal", "output_format": "8000:pcm16", "speed": 1.0},
                headers={"X-API-Key": config.NAVANA_API_KEY, "Content-Type": "application/json"},
            )
            ok = resp.status_code == 200 and len(resp.content) > 1000
            good &= ok
            print(f"  Navana voice kayal, {lang}: HTTP {resp.status_code}, {len(resp.content)} bytes" + ("" if ok else f" {resp.text[:200]}"))
    tamil = navana.stt_model("ta-IN", True)
    for model in dict.fromkeys([tamil, navana.follow_model("hi-IN", tamil), navana.follow_model("te-IN", tamil)]):
        try:
            async with websockets.connect(config.NAVANA_STT_URL, additional_headers=navana._headers()) as ws:
                await ws.send(json.dumps({"config": {"sample_rate": 8000, "transaction_id": str(uuid.uuid4()), "model": model, "channels": 1, "parse_number": False, "endpoint_silence_duration": 0.44}}))
                await ws.send(b"\x00\x00" * 8000)  # one second of silence
                await ws.send(json.dumps({"eof": 1}))
                error = None
                try:
                    while True:
                        msg = await asyncio.wait_for(ws.recv(), timeout=3)
                        if isinstance(msg, str) and json.loads(msg).get("error"):
                            error = msg[:200]
                            break
                except (TimeoutError, websockets.ConnectionClosed):
                    pass
            print(f"  Navana speech model {model}: {'accepted' if not error else error}")
            good &= error is None
        except Exception as e:
            print(f"  Navana speech model {model}: failed: {navana.rejection_text(e)}")
            good = False
    return good


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--llm", action="store_true")
    parser.add_argument("--compare", action="store_true")
    parser.add_argument("--sarvam", action="store_true")
    parser.add_argument("--navana", action="store_true")
    args = parser.parse_args()
    if args.sarvam:
        print("Sarvam voice switch on one socket:")
        print("  ->", "OK" if await check_sarvam() else "FAILED")
    if args.navana:
        print("Navana:")
        print("  ->", "OK" if await check_navana() else "FAILED")
    if args.llm:
        await check_llm(args.compare)


if __name__ == "__main__":
    asyncio.run(main())
