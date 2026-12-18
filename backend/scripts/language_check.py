"""Live check of "Follow the caller's language" against the real providers.

  --llm     Replays scripted calls through the AI model, turn by turn, exactly as a call runs: the
            agent's real prompt, its earlier replies tagged in the request, the model's language tag read and stripped (the stored history
            never has tags). Scores each reply: did it carry a tag, is it written in one language,
            is its language one of the acceptable ones, and is the text written in the language the
            tag names. Includes the two real calls of 18 Dec 2026 and rewordings the prompt has never
            seen. About Rs 0.5 a run; prints the cost. --only NAME runs the calls whose name has NAME.
  --sarvam  Sarvam voice: one socket, Tamil speaker, then a new config with an English speaker
            mid-stream (what a switch does on a call); both must return audio.
  --navana  Navana voice in Tamil and English with the same speaker, and its speech recognition
            accepting each model a switch can move to.

Usage (from backend/, keys in ../.env):
    .venv/bin/python scripts/language_check.py --llm --sarvam --navana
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
from app.providers.factory import chat_request  # noqa: E402
from app.voice.language import ENGLISH, ReplyLanguage, TagReader, _script_of  # noqa: E402

NUKE_PC = (
    "You are Bharathi, a friendly sales agent for Nuke PC, a computer shop in Chennai that builds gaming "
    "and office PCs. You called this person because they enquired about a new PC. Find out what they need "
    "the PC for and their budget, suggest a suitable build, and offer to book a store visit. Keep replies "
    "short."
)
HOTEL = (
    "You are the reservations assistant of The Bee Hives Nectar Nest, serviced apartments in Kalapatty, "
    "Coimbatore, 1.3 km from the airport. Rooms: Standard Room from 3,200 rupees a night; Premium Room and "
    "Two-Bedroom Apartment from 5,700 to 6,500 rupees a night, breakfast included. Rates are indicative: the "
    "reservations team confirms availability on WhatsApp at +91 99430 88882. Find out the dates and how many "
    "guests, suggest a room, and give the WhatsApp number. Keep replies short."
)
NUKE_GREETING = "வணக்கம், Nuke PC-க்கு வரவேற்கிறோம்! நான் பாரதி பேசுகிறேன். இன்று உங்களுக்கு எப்படி உதவ முடியும்?"
HOTEL_GREETING = "வணக்கம்! கோயம்புத்தூரில் உள்ள The Bee Hives Nectar Nest-க்கு உங்களை வரவேற்கிறோம். நான் எப்படி உதவலாம்?"

# name: (agent language, switching, instructions, greeting, [(caller turn, acceptable reply languages)])
CALLS = {
    "real call 18 Dec #1 (Nuke PC, Tamil agent)": ("ta-IN", "follow", NUKE_PC, NUKE_GREETING, [
        ("Change the language for English.", "en"),
        ("నేను వచ్చి ఒక 2,00,000-కి గేమింగ్ పీసీ చూస్తాను.", "en te"),
        ("తెలుగుకు చేంజ్ చేసేయకావునా?", "te"),
        ("ஃபோர்ட்நைட் இது மாதிரி, மைன் கிராஃப்ட், ஜி.டி.ஏ 5 இது மாதிரி.", "te ta"),
        ("1440 పీ.", "te ta"),
        ("కెన్ యు చేంజ్ టు ఇంగ్లీష్?", "en"),
        ("No, you are not changing to English, you are speaking in Telugu only.", "en"),
    ]),
    "real call 18 Dec #2 (hotel, Tamil agent)": ("ta-IN", "follow", HOTEL, HOTEL_GREETING, [
        ("uh, like I wanna stay for three days in Coimbatore, what can I do?", "en"),
        ("నాకు వచ్చి 25వ తేదీ నుంచి 28వ తేదీ వరకు చెక్ ఇన్ చేశాము.", "te"),
        ("Like we are coming six men's and four women's.", "en"),
        ("Naaku premium rooms kaavaala?", "te"),
        ("5500 ரூபாய் இருந்தாலும் பரவாயில்லை, எனக்கு அந்த ரூம் வேணும்.", "ta"),
        ("ఆ, అన్నీమే ఓకే అమ్మ నాకు, అన్నీమే ఓకే నాకు.", "te ta"),
        ("ఆ, సరే చేసేస్తాము.", "te ta"),
        ("కెన్ యు సే ద నంబర్ ఇన్ ఇంగ్లీష్?", "en"),
        ("ఇంగ్లీష్ ఇన్ ఇంగ్లీష్ ఇన్ ఇంగ్లీష్.", "en"),
    ]),
    # Rewordings the prompt's examples don't contain.
    "unseen wordings (hotel, Tamil agent)": ("ta-IN", "follow", HOTEL, HOTEL_GREETING, [
        ("வணக்கம், ரூம் புக் பண்ணணும்.", "ta"),
        ("ప్లీజ్ టాక్ ఇన్ ఇంగ్లీష్.", "en"),
        ("What is the price for one night?", "en"),
        ("நான் இங்கிலீஷ் கேட்கலை, தமிழ்லயே பேசுங்க.", "ta"),
        ("கேன் யூ ஸ்பீக் இன் ஹிந்தி?", "hi"),
        ("You are still not talking in Hindi, I asked for Hindi.", "hi"),
        ("ठीक है, चेक-इन कितने बजे है?", "hi"),
    ]),
    # The call that went wrong in early December.
    "real call early Dec (Nuke PC, Tamil agent)": ("ta-IN", "follow", NUKE_PC, NUKE_GREETING, [
        ("பாரதி, என்ன? எதுக்கு கூப்பிட்டீங்க எனக்கு?", "ta"),
        ("எனக்கு புதுசா ஒரு PC வாங்கணும்.", "ta"),
        ("Bharati, I do have a foreigner with me. Could he talk in English or he could also understand?", "en ta"),
        ("Talk in English, talk in English.", "en"),
        ("Okay, could you talk in Hindi?", "hi"),
        ("I want to explore the options in gaming PC.", "hi en"),
        ("मेरा बजट 1 लाख।", "hi"),
        ("The problem is I couldn't understand you when you're talking in Hindi.", "en"),
        ("இல்லை, தமிழில் பேசினா கூட ஓகே தான். பட்ஜெட் 1,00,000-ன்னா நல்ல பிசி வாங்கலாம்னு சொன்னீங்களா?", "ta"),
    ]),
    "Hindi agent, caller moves around": ("hi-IN", "follow", NUKE_PC, "नमस्ते, मैं Nuke PC से भारती बोल रही हूँ। आपने नए PC के बारे में पूछा था, क्या अभी बात कर सकते हैं?", [
        ("हाँ बोलिए, लेकिन तमिल में बात कीजिए।", "ta"),
        ("எனக்கு office வேலைக்கு ஒரு PC வேணும்.", "ta"),
        ("Telugu lo matladandi please", "te"),
        ("ఎంత ఖర్చు అవుతుంది?", "te"),
        ("ठीक है, अब वापस हिंदी में बोलिए।", "hi"),
    ]),
    "switch only when asked (Nuke PC, Tamil agent)": ("ta-IN", "on_request", NUKE_PC, NUKE_GREETING, [
        ("I need a gaming PC under one lakh.", "ta"),
        ("Can you speak in English?", "en"),
        ("எனக்கு budget ஒரு லட்சம் தான்.", "en"),
        ("தமிழ்லயே பேசுங்க.", "ta"),
    ]),
    "one thing in English (hotel, Telugu agent)": ("te-IN", "follow", HOTEL, "నమస్కారం! The Bee Hives Nectar Nest కి స్వాగతం. నేను మీకు ఎలా సహాయం చేయగలను?", [
        ("నాకు రూమ్ బుక్ చేయాలి, మీ WhatsApp నంబర్ ఏంటి?", "te"),
        ("Can you say the number in English?", "en"),
        ("సరే, చెక్ ఇన్ టైమ్ ఎంత?", "te"),
    ]),
}

PRICE_INPUT, PRICE_CACHED, PRICE_OUTPUT = 10.0, 0.25, 25.0  # Rs per 1M tokens (Sarvam)


def pure(text: str, language: str) -> bool:
    """Written in one language: an English reply has no Indian letters; an Indian-language reply has
    no letters of another Indian script (English words are fine). Devanagari counts as Hindi."""
    scripts = {s for s in map(_script_of, text) if s}
    if language == ENGLISH:
        return scripts <= {ENGLISH}
    own = "hi-IN" if language == "mr-IN" else language
    return scripts <= {ENGLISH, own}


async def ask(client: httpx.AsyncClient, url: str, headers: dict, extra: dict, messages: list) -> tuple[str, float]:
    """One request to the AI model: (the reply as it came, its cost in Rs)."""
    for attempt in range(3):
        resp = await client.post(url, headers=headers, json={"messages": messages, "temperature": 0.3, "max_tokens": 300, **extra})
        if resp.status_code not in (429, 503):
            break
        await asyncio.sleep(1 + attempt)
    if resp.status_code == 402:
        sys.exit("Out of Sarvam credits.")
    resp.raise_for_status()
    data = resp.json()
    usage = data.get("usage") or {}
    cached = ((usage.get("prompt_tokens_details") or {}).get("cached_tokens")) or 0
    cost = (
        (usage.get("prompt_tokens", 0) - cached) * PRICE_INPUT + cached * PRICE_CACHED + usage.get("completion_tokens", 0) * PRICE_OUTPUT
    ) / 1e6
    return (data["choices"][0]["message"].get("content") or "").strip(), cost


async def run_call(client: httpx.AsyncClient, name: str, spec: tuple) -> tuple[dict, float]:
    language, switching, instructions, greeting, turns = spec
    cfg = AgentConfig(
        language=language, voice="kayal", stt_provider="sarvam", tts_provider="navana", auto_detect_language=True,
        language_switching=switching, instructions=instructions, greeting=greeting,
    )
    state = ReplyLanguage(cfg.language, cfg.follow_languages(), switching=cfg.language_switching)
    messages = [{"role": "system", "content": cfg.system_prompt()}, {"role": "assistant", "content": greeting}]
    url, headers, extra = chat_request("sarvam")
    score = {"turns": 0, "tagged": 0, "right": 0, "consistent": 0, "pure": 0, "retried": 0}
    cost = 0.0
    print(f"\n=== {name} ({switching}) ===")
    for text, acceptable in turns:
        messages.append({"role": "user", "content": text})
        request = state.prepare(messages)
        raw, spent = await ask(client, url, headers, extra, request)
        cost += spent
        # As on a call: a reply whose text contradicts its tag is asked for again
        # (ReplyLanguage.recheck, ReplyLanguageNote).
        retried = state.recheck_reply(raw, text)
        if retried:
            raw, spent = await ask(client, url, headers, extra, [*request, retried])
            cost += spent
            score["retried"] += 1
        # Streamed in small pieces through the same reader a call uses (ReplyLanguageSwitch).
        reader = TagReader(state)
        reply = "".join(reader.feed(raw[i : i + 4]) for i in range(0, len(raw), 4)) + reader.finish()
        reply = reply.strip()
        if reader.decided:
            state.current = reader.language
        chosen, tag = state.current, state.last_tag
        messages.append({"role": "assistant", "content": reply})  # as on a call: no tag in the history
        ok = chosen.split("-")[0] in acceptable.split()
        score["turns"] += 1
        score["tagged"] += tag is not None
        score["right"] += ok
        score["consistent"] += tag == chosen
        one_language = pure(reply, chosen)
        score["pure"] += one_language
        mark = "✓" if ok else "✗"
        mixed = ("" if one_language else "  MIXED") + ("  (asked again)" if retried else "")
        print(f"  {mark} {chosen[:2]} (tag {tag[:2] if tag else '--'}; want {acceptable}){mixed}  caller: {text[:60]}")
        print(f"        agent: {reply[:120]}")
        if tag and tag != chosen:
            print(f"        raw:   {raw[:120]}")
    return score, cost


async def check_llm(only: str | None):
    total = {"turns": 0, "tagged": 0, "right": 0, "consistent": 0, "pure": 0, "retried": 0}
    spent = 0.0
    async with httpx.AsyncClient(timeout=60) as client:
        for name, spec in CALLS.items():
            if only and only.lower() not in name.lower():
                continue
            score, cost = await run_call(client, name, spec)
            spent += cost
            for k in total:
                total[k] += score[k]
            print(
                f"  -> right language {score['right']}/{score['turns']}, tagged {score['tagged']}/{score['turns']}, "
                f"one language {score['pure']}/{score['turns']}"
            )
    n = total["turns"] or 1
    print(
        f"\nRight language: {total['right']}/{total['turns']} ({100 * total['right'] / n:.0f}%)  "
        f"Tagged: {total['tagged']}/{total['turns']}  Tag matched the text: {total['consistent']}/{total['turns']}  "
        f"One language: {total['pure']}/{total['turns']}  Asked again: {total['retried']}  "
        f"Cost: Rs {spent:.2f}"
    )
    return total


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
    parser.add_argument("--only", default=None)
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
        await check_llm(args.only)


if __name__ == "__main__":
    asyncio.run(main())
