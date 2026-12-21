# Language switching in VoicePilot calls

As of 18 Dec 2026. Written for a developer rebuilding this language switching in another voice app.

## Summary

A VoicePilot agent can speak several of 11 Indian languages on one phone call. It switches when the caller asks ("Hindi mein baat karo") or, if the agent's "Switch to caller's language" setting is on, when the caller speaks full sentences in another of the agent's languages. The decision is made **in code on every caller turn**. The AI model is told which language to reply in; it does not decide.

The design rests on six ideas, each one a fix for something that went wrong on a real call:

1. **Code decides, the model follows.** A small processor before the AI model works out the caller's language and appends a tag to the caller's message: `[Reply only in Hindi, in Devanagari script. Do not mix languages.]`.
2. **Speech-to-text listens afresh every turn.** It runs in auto-detect mode, and after each final transcript it is told to forget the language it detected. Otherwise Sarvam keeps writing the whole call in the first turn's language.
3. **Don't trust speech-to-text's label or script.** The detector reads the words themselves: the script, word lists for Indian languages written in English letters, explicit requests, and text written in the wrong script (transliterated first).
4. **The voice follows the reply, not the request.** A second processor between the AI model and the voice reads the script of each reply's first 30 letters. If it is another of the agent's languages, it changes the voice's language, and the voice itself, just before the reply is spoken.
5. **The system prompt never changes during a call.** The language rules are fixed text; only the short per-turn tag changes, at the end of the newest message, so the AI model's prompt cache keeps working.
6. **Only offer languages the call can actually speak.** A language with no fitting voice is left out of the rules. A switch never changes the voice's gender.

Agents with one language skip both processors. Their rule says they reply only in that language and politely say so if asked for another.

The 11 languages and their codes: English `en-IN`, Hindi `hi-IN`, Marathi `mr-IN`, Bengali `bn-IN`, Punjabi `pa-IN`, Gujarati `gu-IN`, Odia `or-IN`, Tamil `ta-IN`, Telugu `te-IN`, Kannada `kn-IN`, Malayalam `ml-IN`.

The code is Python on [Pipecat](https://github.com/pipecat-ai/pipecat) (a framework that streams frames through a chain of processors), with Sarvam for speech-to-text, the AI model and the voice by default. The ideas carry over to any stack that lets you sit between speech-to-text, the AI model and the voice.

## Architecture

Language switching adds two processors to a standard voice pipeline: a guide before the AI model and a follower after it. Nothing else in the pipeline changes, and agents with one language get neither.

The code picks the language of each turn; the voice follows the reply. The double boxes are the two steps this design adds to a standard voice pipeline.

```text
Caller speaks
          │ audio
          ▼
┌─────────────────────────────────────────────────┐
│ Speech-to-text, auto-detect                     │  sarvam_stt.py
│ Sarvam realtime, language_code = auto           │
│ Resets its detected language after every turn   │
└─────────────────────────────────────────────────┘
          │ "Mujhe gaming laptop chahiye", labelled English
          ▼
╔═════════════════════════════════════════════════╗
║ Caller language guide              (added step) ║  caller_language.py, indic_roman.py
║ Asked by name? Else judge the script and words  ║
║ Tags each caller message with one language      ║
╚═════════════════════════════════════════════════╝
          │ + [Reply only in Hindi, in Devanagari script. Do not mix languages.]
          ▼
┌─────────────────────────────────────────────────┐
│ AI model                                        │  models.py: language_rule(), language_tag()
│ Fixed system prompt with the language rule      │
│ Replies in the tagged language and script       │
└─────────────────────────────────────────────────┘
          │ reply streams in Devanagari letters
          ▼
╔═════════════════════════════════════════════════╗
║ Reply language follower            (added step) ║  reply_language.py
║ Holds the first 30 letters, reads their script  ║
║ Switches the voice language and voice if needed ║
╚═════════════════════════════════════════════════╝
          │ voice update (Hindi, Hindi voice), then the held text
          ▼
┌─────────────────────────────────────────────────┐
│ Voice (text-to-speech)                          │  factory.py: make_tts()
│ Speaks with the language and voice it was told  │
└─────────────────────────────────────────────────┘
          │ audio in the Hindi voice
          ▼
Caller hears the reply
```

The guide decides and tags; the AI model writes the reply; the follower makes the voice match whatever script the reply actually came out in. The pipeline order in `backend/app/voice/bot.py`:

```python
Pipeline([
    transport.input(),
    stt,                  # Sarvam realtime: auto-detect, reset after each turn
    user_aggregator,      # collects the caller's turn into the AI model's context
    guide,                # CallerLanguageGuide: decide + tag (2+ languages only)
    llm,
    follower,             # ReplyLanguageFollower: voice follows the reply (2+ languages only)
    tts,
    transport.output(),
    assistant_aggregator,
])
```

The two processors share state. The follower holds a reference to the guide so it can check each reply against the tag. Code-spoken lines (nudge, goodbye, wait lines) use the follower's current voice language. Both send their results down the pipeline to the call log (see "Logging and debugging").

## Agent setup

Each agent has a starting language, optional extra languages, and one switch. The business picks them in the agent editor; the server turns them into the call's runtime config.

What the business view saves (`agent.vp_config.language`):

```json
{ "primary": "English", "others": ["Hindi", "Tamil"], "switchToCaller": true }
```

What each call runs with (`AgentConfig` in `backend/app/agents/models.py`):

| Field | Example | Meaning |
| --- | --- | --- |
| `language` | `en-IN` | Starting language. The greeting is spoken in it. |
| `languages` | `["en-IN", "hi-IN", "ta-IN"]` | Every language the agent may speak, starting language first. |
| `voice` | `simran_enhi_customer` | The voice for the starting language. |
| `voices_by_language` | `{"hi-IN": "simran_enhi_customer", "ta-IN": "aparna_en_edtech"}` | The voice to use after switching to each language. A language with no entry is never switched to. |
| `follow_caller` | `true` | On: switch when the caller asks *or* speaks full sentences in another of the languages. Off: switch only when asked. |
| `auto_detect_language` | `true` | Speech-to-text in auto-detect mode. Set automatically when there are 2+ languages. |
| `line_translations` | `{"hi-IN": {"Are you still there?": "क्या आप अभी भी हैं?"}}` | Fixed lines (nudge, goodbye, repeat, tool wait lines) in each language. |

Three rules keep this config safe:

1. **Read the languages fresh when the call starts.** `provider_choice.runtime_for_call` reads the agent's languages and picks a voice for each one (`language_fields` → `switch_voice`, see "Switching the voice"). Agents saved before languages existed still switch.
2. **Drop what can't work, don't fail.** The config validator silently drops extra languages that the chosen speech-to-text and voice providers can't both handle (`catalog.call_languages`) and voices that don't speak their language. Only the starting language and voice are strict errors.
3. **Offer only languages with a voice.** `spoken_languages()` returns the languages that have a voice. Only these go into the language rule, the detector and the voice follower, so the AI model is never told it may speak a language the voice can't switch to.

Two lookup tables are used everywhere (`backend/app/providers/catalog.py`): `LANGUAGES` maps a code to its English name (`hi-IN` → Hindi) and `SCRIPTS` maps it to the script the replies must be written in (`hi-IN` → Devanagari script, `pa-IN` → Gurmukhi script, `en-IN` → English).

## Speech-to-text

An agent with 2+ languages runs speech-to-text in auto-detect mode, and the detection is reset after every final transcript. Without the reset, Sarvam writes the whole call in the language of the caller's first turn.

**Auto mode.** The Sarvam realtime service is created with `language=None` (auto) and `mode="transcribe"` when `auto_detect_language` is true (`factory.make_stt`). One-language agents pass a fixed code such as `hi-IN`, which is more accurate.

**The sticky-language problem.** In auto mode Sarvam detects the language once and keeps it for the whole connection (its docs call it the "sticky language"). A real call opened in Kannada. After that, Hindi speech came back in Kannada letters, or was even turned into Kannada words: "Toh 40,000 mein kya ho sakta hai?" became "ತೋ 40,000ರಲ್ಲಿ ಏನು ಆಗಬಹುದು?". No text processing can recover the Hindi from that.

**The fix** (`backend/app/voice/sarvam_stt.py`, about 50 lines): after each final transcript, send this on the same socket:

```json
{"event": "config.update", "language_code": "auto"}
```

Sarvam says this "re-arms auto-LID and resets the sticky language", applied at the next utterance. It costs nothing (Sarvam bills audio seconds) and changes no other setting. If Sarvam ever answers with an `invalid_config` error, the service stops sending resets for that call and carries on. It must not report an error, because the pipeline ends calls on speech-service errors.

```python
class SarvamAutoLanguageSTTService(SarvamRealtimeSTTService):
    async def _handle_final_transcript(self, message):
        await super()._handle_final_transcript(message)
        if self._reset_language and self._language_code() == "auto":
            await self._send_json({"event": "config.update", "language_code": "auto"})
```

**Keep the language label, but don't trust it.** Each final transcript carries Sarvam's `language_code` and `language_confidence`. They are stored per line for debugging (`heard_language`, `stt_label`, `stt_confidence` in `call_metrics.py`). Sarvam writes Odia as `od-IN` and some providers send bare codes (`ta`), so normalise them to your own codes. The decision itself ignores the label: a real call had Hindi written in English letters and labelled English.

**Other providers.** Gnani has its own auto-detect flag. Navana can follow only one language, or Hindi + English through its Hinglish model (`catalog.stt_hears`), so the console warns when a Navana agent has other language pairs.

**What to look for in another stack.** Find out whether your speech-to-text keeps a detected language per session. If it does, find its reset call, or reconnect per turn as a last resort. Test it with a call that starts in one language and moves to another.

## Deciding the caller's language on every turn

`CallerLanguageGuide` (`backend/app/voice/caller_language.py`) decides one language per caller turn, in about a millisecond, with no model call. It uses word lists and letter counts, so every decision comes with a short reason you can read in the logs.

### The decision order

`decide(text)` returns (language to reply in, language the caller spoke, reason):

1. **An explicit request wins.** If the caller asks for one of the agent's languages by name, switch to it (reason `request`), even when "Switch to caller's language" is off. A request for a language the agent doesn't speak keeps the current one (`kept: not offered`); the language rule tells the model to say which languages it speaks.
2. **Otherwise judge the words** (`judge`). If the turn is unclear, keep the current language with a `kept: …` reason.
3. **If "Switch to caller's language" is off**, keep the current language (`kept: not following`).
4. **Otherwise follow the caller**: reply in the language the turn was judged to be in.

### Asking for a language (`_last_request`)

A language name counts as a request only with a cue next to it. A name on its own is not a request.

- **Names** are listed per language in English letters (`hindi`, `thamizh`, `angrezi`) and in every Indian script (`हिंदी`, `தமிழ`, `హిందీ`). A suffix may be attached: "Hindimein", "Tamil-la", "Telugulo", "தமிழ்ல".
- **Cues**: an attached suffix; a word right after ("please", "mein", "la", "में"); "in" right before; a request verb within 4 words before or 3 after ("speak", "switch", "bolo", "baat", "pesunga", "matladandi", "बोलो"); or "what/how about" with the name ending the sentence.
- **Negations** within 2 words cancel it: "I don't speak Hindi", "Hindi nahi". A negation only counts inside its own clause (split on punctuation).
- **Places** are not languages: "Tamil Nadu" is skipped.
- **The last request wins**: "not Hindi, Tamil please" asks for Tamil.
- **Any script**: names and cues are also compared through the spelling-free key (next section), so Hindi written in Kannada letters still counts as a request.

### Judging the words (`judge`)

**Step 1: drop words that say nothing.** Fillers ("ok", "thank you", "haan ji", "theek hai", "ओके", "சரி"), numbers and number words are removed. If fewer than 3 words are left, keep the current language (`kept: filler` or `kept: short`). This stops a Hindi call flipping to English on "Okay thank you".

**Step 2: choose the path by letters.** Count letters per script. If Indian letters are at least as many as English letters, use the script path. Also use it when the English-letter words are only nouns, with no English grammar word ("मुझे gaming laptop चाहिए").

**Script path** (`_judge_script`):

1. If the turn has none of the script's own common words and 60% or more of its words are English written in Indian letters ("कैन आई स्विच टू"), the turn is English. Sarvam writes English speech this way.
2. Read the turn as another language written in the wrong script (`_other_letters`, next section).
3. Otherwise the script's language: Devanagari is Hindi or Marathi, told apart by common words; every other script has one language.

**English-letter path:**

1. Score each Indian language the agent speaks against its list of very common words written in English letters (Hinglish "aap kya chahiye", Tanglish "enna venum", and so on). Hindi and Punjabi also score future and polite verb endings (-iye, -ega, -enge, -unga, -oge) on words of 5+ letters. A language needs 2 or more hits and at least 25% of the words.
2. If the turn has no English grammar word (pronouns, articles, helping verbs, question words), one hit is enough: "Gaming laptop chahiye" is Hindi.
3. If a word of the current language is present, keep it (`kept: unclear`).
4. English nouns alone ("Gaming laptop price") keep a non-English call (`kept: no English words`).
5. Otherwise English, if the agent speaks it.

The word lists leave out common English words ("to", "me", "main", "chai"), so plain English never scores as an Indian language. When scores tie, the order is: most hits, then most words no other language has, then the current language, then the language listed first.

### Real outputs

These are the detector's actual answers for an English + Hindi + Tamil agent (the last four rows are an English + Hindi + Kannada agent):

| Caller says | Call is in | Decision | Reason |
| --- | --- | --- | --- |
| Can you speak in Hindi? | English | Hindi | request |
| not Hindi, Tamil please | Hindi | Tamil | request |
| I don't speak Hindi | English | English | words en 4/4 |
| I live in Tamil Nadu and need a laptop | English | English | words en 9/9 |
| Mujhe gaming laptop chahiye | English | Hindi | words hi 2/4 |
| Gaming laptop chahiye | English | Hindi | words hi 1/3 |
| Gaming laptop price | Hindi | Hindi | kept: no English words |
| Okay thank you | Hindi | Hindi | kept: filler |
| What is the price of the gaming laptop? | Hindi | English | words en 8/8 |
| enakku oru laptop venum | English | Tamil | words ta 3/4 |
| मुझे एक अच्छा लैपटॉप चाहिए | English | Hindi | script hi 4/4 |
| कैन आई स्विच टू इंग्लिश प्लीज़ | Hindi | English | request |
| ಕ್ಯಾ ಆಪ್ ಹಿಂದಿ ಮೇ ಬಾತ್ ಕರ್ ಸಕ್ತೇ ಹೇ (Hindi in Kannada letters) | Kannada | Hindi | request |
| ವಾಟ್ ಅಬೌಟ್ ಇಂಗ್ಲಿಷ್ ("What about English") | Kannada | English | request |
| ಲ್ಯಾಪ್‌ಟಾಪ್ ಭೀ ದಿಖಾಇಯೇ ("laptop bhi dikhaiye") | Hindi | Hindi | words hi 2/3 in Kannada letters |
| ನನಗೆ ಒಂದು ಲ್ಯಾಪ್‌ಟಾಪ್ ಬೇಕು | Kannada | Kannada | script kn 4/4 |

### Settings to copy

| Setting | Value | What it controls |
| --- | --- | --- |
| `MIN_WORDS` | 3 | Content words needed before a turn can change the language |
| `MIN_HITS` | 2 | Common-word hits for an Indian language in English letters |
| `MIN_SHARE` | 0.25 | Share of the turn's words those hits must reach |
| `ENGLISH_NATIVE_SHARE` | 0.6 | Share of English words that makes an Indian-letter turn English |
| `CROSS_SCRIPT_SHARE` | 0.4 | Share needed to read a turn as a language written in another script |
| `CROSS_SCRIPT_MIN_KEY` | 3 letters | Shortest word that counts across scripts, unless only one language has it |
| Negation window | 2 words | Distance at which a negation cancels a request |
| Cue window | 4 before, 3 after | Distance at which a request verb makes a name a request |

## Reading text written in the wrong script

Speech-to-text often writes one language in another language's letters, so the detector reads every word through one shared spelling. `backend/app/voice/indic_roman.py` (210 lines, no dependencies) does this in microseconds per turn.

Examples from real calls: after a Kannada first turn, Hindi came back as ಕ್ಯಾ ಆಪ್ ಹಿಂದಿ ಮೇ ಬಾತ್ ಕರ್ ಸಕ್ತೇ ಹೇ ("kya aap Hindi mein baat kar sakte hai") and English as ವಾಟ್ ಅಬೌಟ್ ಇಂಗ್ಲಿಷ್ ("What about English"). After a Hindi first turn in English letters, Kannada came back in English letters.

### One table for nine scripts

The nine Indian scripts share one Unicode layout. Each has a 128-character block (Devanagari U+0900, Bengali U+0980, Gurmukhi U+0A00, Gujarati U+0A80, Odia U+0B00, Tamil U+0B80, Telugu U+0C00, Kannada U+0C80, Malayalam U+0D00), and the same offset in each block is the same sound. So `codepoint & 0x7F` gives the offset, and one table reads all nine: 0x15 is "k", 0x3E is the "aa" sign, 0x4D is the virama (no vowel).

`romanize(text)` builds syllables (consonants, then a vowel, then a final nasal or consonant) and handles the details that matter:

- **The unwritten "a"** after a consonant is added, except at the end of a word and between single consonants in Hindi, Bengali, Punjabi and Gujarati ("करते" is "karte", not "karate").
- **Dotted letters** (क़ ड़ फ़) map to q/r/f in the four scripts that have them.
- **Script-only letters** outside the shared layout (Malayalam's final letters, Bengali's final t, Gurmukhi's nasal sign) have their own small table.
- English letters, digits and punctuation pass through, English letters in lower case.

### A spelling-free key

`key(word)` removes the spelling differences that don't change a word: long and short vowels (ee/i, oo/u), aspiration (kh/k, th/t), doubled letters, w/v, z/j, f/p, ai/e and au/o. With `voiceless=True` it also merges g/k, j/c, d/t and b/p, because Tamil letters don't mark that difference.

| Word | `romanize` | `key` | `key`, voiceless |
| --- | --- | --- | --- |
| baat | baat | bat | pat |
| बात (Devanagari) | baat | bat | pat |
| ಬಾತ್ (Kannada) | baat | bat | pat |
| theek | theek | tik | tik |
| ठीक (Devanagari) | thiik | tik | tik |
| हिंदी (Devanagari) | hindii | hindi | hinti |
| ஹிந்தி (Tamil) | hinti | hinti | hinti |

All word lists (common words per language, English words, language names, request words, negations) are converted to keys once at start-up. A turn's words are converted per turn and compared by key.

### Reading another language across scripts (`_other_letters`)

When a turn is in, say, Kannada letters, every other language the agent speaks is scored by key against its common words. Another language wins when all three hold:

1. it has 2 or more hits,
2. the hits are at least 40% of the turn's words,
3. it has more hits than the script's own language.

Only keys of 3+ letters count, unless a 2-letter key is in one language's list only ("aap" and "hai" are only Hindi's). English counts only words written in Indian letters, since English-letter words inside an Indian-letter turn are mostly names ("gaming PC").

**Staying switched.** A call already switched away from the script's language stays where it is while the turn has none of the script's words and at least one of its own (two for English, since Indian languages borrow English words). Example: "ಲ್ಯಾಪ್‌ಟಾಪ್ ಭೀ ದಿಖಾಇಯೇ" ("laptop bhi dikhaiye") keeps a Hindi call in Hindi.

**One exception.** Hindi is never read from Gurmukhi letters, because Punjabi shares most short Hindi words (ਕੀ, ਮੈਂ, ਹੈ). Hindi in Gurmukhi counts only when the caller asks for it by name.

**Known limits.** English written in Tamil letters is read only when asked for by name. If speech-to-text already turned the words into the script's own language (as in the Kannada example under Speech-to-text), nothing can recover them; that is what the sticky-language reset fixes.

## Steering the AI model

The AI model gets two things: a fixed language rule at the top of the system prompt, and a one-line tag at the end of every caller message. The rule explains the game once; the tag gives the answer for this turn.

### The per-turn tag

The guide rewrites the newest caller message just before it goes to the AI model:

```text
Mujhe gaming laptop chahiye
[Reply only in Hindi, in Devanagari script. Do not mix languages.]
```

For English the tag is `[Reply only in English. Do not mix languages.]`. It is built by `AgentConfig.language_tag(code)` from `LANGUAGES` and `SCRIPTS`.

Why it is built this way:

- **At the end of the last message**, so the system prompt and earlier messages never change. The AI model's prompt cache keeps hitting (real calls show about 95% of the prompt cached). An earlier version edited the system message per turn and broke the cache.
- **Short**, because it is billed on every turn and stays in the history.
- **Names the script**, because the voice needs Devanagari for Hindi; Hindi in English letters is read badly.
- **Removable**: `strip_tag()` takes it off wherever the caller's own words are needed (transcripts, the hang-up check in `bot.py`). The guide also strips an old tag before adding a new one.

### The language rule (agents with several languages)

`AgentConfig.language_rule()` builds it from the agent's spoken languages. For an English + Hindi + Tamil agent with "Switch to caller's language" on, it reads:

> You can speak: English, Hindi, Tamil. Start in English. Reply only in English, Hindi, or Tamil, each in its own script (English in Latin letters, Hindi in Devanagari script, Tamil in Tamil script); keep names and brand names as they are. An Indian language written in English letters (like Hinglish or Tanglish) counts as that language, not English: never write one that way. English replies are plain English. Each reply is in one language only; never switch halfway. The note in square brackets at the end of the caller's message says which language to reply in: follow it. When the caller asks for one of your languages, switch to it at once and keep it. Never tell the caller you can speak only one language. When the caller's last message is full sentences in another of your languages, switch to it and keep it; this includes switching back to English. A few borrowed words don't count. If the caller speaks a language that isn't one of yours, keep your current language and say briefly which languages you can speak.

With the switch off, the "full sentences" sentence is replaced by "Otherwise keep the language you are using now."

Each sentence fixes a failure seen on a real call:

| Sentence | Failure it fixes |
| --- | --- |
| Indian language in English letters counts as that language | Model treated Hinglish as English and replied in Hinglish |
| Each reply in one language; never switch halfway | Replies that started in English and ended in Hindi |
| Follow the note in square brackets | Model ignored the decision made in code |
| Never say you can speak only one language | After wrong-script text, the agent said "Sorry, I can only speak Kannada" |
| Keep names and brand names as they are | Brand names were translated or transliterated |

### One-language agents

No tag is added. The rule is strict instead. For Hindi:

> Always reply in Hindi, written in Devanagari script, never in English letters and never in another language, even if the caller speaks English or another language or these instructions are in English. Keep names and brand names as they are, and use common English words the way Hindi speakers naturally do. If the caller asks you to speak another language, say briefly, in Hindi, that on this call you can only speak Hindi.

An English-only agent is told to reply only in plain English, never in Hinglish, and to say briefly that it can only speak English on this call.

### Where the rule sits

`system_prompt()` puts the rule **first**, as `LANGUAGE: …`, before the business's own instructions, because those instructions are usually written in English and would otherwise pull the model into English. The rule appears again in the voice rules list. The number rule follows the same idea: numbers are written as words in the reply language's own script ("चौदह हज़ार रुपये", not "14000 रुपये"), so the voice reads them correctly.

## Switching the voice

The voice switches to the language the reply is **written in**, not the language the guide asked for. If the AI model ignores the tag, the caller still hears a voice that can read the text. `ReplyLanguageFollower` (`backend/app/voice/reply_language.py`) sits between the AI model and the voice and does this with no extra model calls.

### How one reply is handled

1. **Reply starts** (`LLMFullResponseStartFrame`): start holding the reply's text frames.
2. **Hold until 30 letters** (`DECIDE_AFTER_LETTERS = 30`). Enough letters that a brand name at the start ("Nuke PC में …") doesn't decide the language. A shorter reply is decided at its end. The voice waits for about 30 characters before speaking anyway, so this adds almost no delay.
3. **Find the script.** Count letters per Unicode block (digits and the Devanagari full stop don't count) and map the main script to one of the agent's languages. Devanagari is Hindi or Marathi: the current one if it is either, else the one listed first.
4. **Switch if it changed.** Send a voice-settings update with the new language and that language's voice (`TTSUpdateSettingsFrame(delta=TTSSettings(language=code, voice=voice))`), then release the held text. The update reaches the voice before the first word of the reply.
5. **Reply ends**: ask the guide whether the reply matched the tag. If not, add a note to the transcript, for example "The agent replied in English letters instead of Hindi."

Two details matter for real calls:

- **Interruptions.** If the caller interrupts, the held frames are dropped (they will never be spoken), except frames marked as uninterruptible.
- **System frames** pass straight through and are never held.

### Can the call switch to this language?

`_voice_for(code)` answers before any switch:

- The agent has a voice list (`voices_by_language`): switch only if the language has a voice in it.
- No voice list (an old config): Sarvam and Navana voices speak several languages, so the language code alone may change. Other providers' voices speak one language each, and their services refuse another language, which would end the call. So they don't switch.

### Choosing each language's voice

The voice per language is chosen once, when the call starts (`provider_choice.switch_voice`). The goal is that the caller hears the same person, or as close as possible, in every language:

1. **The team's voice match** for this product voice and language (set in the VoicePilot console), unless its known gender differs. A mismatch is logged and skipped.
2. **The starting voice itself**, if it speaks the language.
3. **The same persona** at the same provider (Sarvam voice ids start with the persona name, such as `simran_…`).
4. **A voice of the same gender** that speaks the language, preferring the same style word (customer, conversation, narration).

If the gender is unknown, only steps 1–3 are tried; it never picks a random voice. A voice of the other known gender is never returned. If nothing fits, the language gets no voice, and the call won't switch to it (it is also left out of the language rule).

### Provider notes

- **Sarvam** voices take a new language code and voice id in the same settings update. Some voices speak several languages (the Hindi-English code-mixed group speaks both; `aparna_en_edtech` covers languages that have no voice of their own).
- **Navana, Gnani and Plivo** voice services were changed to accept updates mid-call. Plivo and Gnani Classic voices speak one language each, so each language needs its own voice.
- **Gaps today**: Sarvam has no Odia voice and no male Malayalam voice, so those languages are not switched to unless another provider's voice is matched in the console.

## Fixed lines, greetings and wait lines

Some lines are spoken by code, not written by the AI model, so they must be translated ahead of time. Otherwise a call that switched to Tamil would suddenly say "Are you still there?" in English.

| Line | Who writes it | How it follows the language |
| --- | --- | --- |
| Nudge ("Are you still there?"), goodbye, repeat ("Sorry, could you say that again?") | The business, in the agent editor | Translated in the background; the call speaks the version for its current language |
| A custom tool's wait line ("Let me check that for you") | The business, per tool | Same as above |
| "Just a moment." while knowledge search or the calendar runs | VoicePilot | A fixed table in all 11 languages (`builtin_tools.WAIT_LINES`) |
| The agent's greeting | The business | Spoken in the starting language, as written |
| A campaign script's greeting | The business, per campaign | Translated once per campaign into the agent's starting language |

### Fixed-line translations

`backend/app/services/line_translations.py`:

1. **Work out what is needed.** For each of the agent's languages, take every fixed line whose script doesn't already match that language (an English line needs Hindi; a Hindi line needs English). The script check is the same `script_language` the voice follower uses.
2. **Translate in the background**, one AI-model call per language, as a queued task (`agents.translate_lines`). It is queued after the agent is saved, and by any call that finds a translation missing.
3. **Check placeholders.** If a translation loses or changes a `{{variable}}`, or comes back unchanged, it is stored as `""`, meaning "tried, speak the line as written". It isn't retried until the line changes.
4. **Store** in the runtime config: `line_translations = {language: {line as written: translated line}}`. The task re-reads the agent before saving, so it never overwrites someone's edit made meanwhile.

During the call, every fixed line goes through one helper:

```python
def spoken_line(cfg, follower, text):
    # the language the voice last switched to, else the starting language
    return cfg.line_for(text, follower.current if follower else cfg.language)

def line_for(self, text, language):
    return (self.line_translations.get(language) or {}).get(text) or text
```

A one-language agent benefits too: a Hindi agent with the default English nudge says it in Hindi.

**Known gaps.** A call that starts before the task finishes speaks the lines as written. Hindi and Marathi share a script, so a Devanagari line isn't translated between them. The translations still need a native speaker's check.

## Logging and debugging

Every call stores, for every turn, what speech-to-text heard, what the guide decided and why, and which script and voice the reply used. Build this on day one: almost every fix in this document came from reading one real call's turn log.

### What is stored per caller line

The call metrics observer (`backend/app/voice/call_metrics.py`) writes these into the call's transcript JSON:

```json
{
  "role": "user",
  "text": "Mujhe gaming laptop chahiye",
  "language": "hi-IN",
  "heard_as": "en-IN",
  "stt_language": "en-IN",
  "stt_confidence": 0.62,
  "decision": {"previous": "en-IN", "target": "hi-IN", "reason": "words hi 2/4",
               "tag": "[Reply only in Hindi, in Devanagari script. Do not mix languages.]"}
}
```

- `language` is the guide's decision. `heard_as` is speech-to-text's label, kept only when it differs.
- `stt_language` and `stt_confidence` are speech-to-text's raw label and confidence, never overwritten.
- Agent lines carry `reply_script` (the language the reply's script maps to, and letters per script) and `tts` (the voice language and voice id in effect when it was spoken).

### What is stored per call

- **Events** in the transcript: "Switched to Hindi." when the call's language changes, and wrong-language notes such as "The agent replied in English letters instead of Hindi."
- **The code version** (`GIT_SHA`, else the git commit) and a **config snapshot**: starting language, spoken languages, voice per language, follow-caller setting, speech-to-text mode, providers and models. You can read an old call without knowing what the agent looked like that day.

### How it gets there

The guide sends a `CallerLanguageFrame(language, switched_to, reason, tag)` down the pipeline on every turn, rather than calling the observer directly. The frame travels behind the caller's transcript lines, so the observer labels exactly the lines of that turn. The follower's wrong-language note travels the same way as a `TranscriptEventFrame`.

### Reading a call

```bash
psql "$DATABASE_URL" -v id=<call id> -f backend/scripts/call_turns.sql
```

It prints the config snapshot, then one row per transcript line: who, text, decided language, `heard_as`, raw label and confidence, previous → target and reason, the tag, the reply's script and letters, and the voice. A third query prints per-turn latency.

The business view also shows a transcript panel on test calls, with lines such as "Caller (Hindi; speech-to-text heard English)" and a Copy button. That makes it easy to paste a failing call into a bug report.

## Lessons from real calls and known limits

The current design came from about ten failed real calls over three days. Each row is one failure and the change it led to. Expect the same failures in another application if you skip a step.

| Date | What went wrong on the call | Change |
| --- | --- | --- |
| 16 Dec 2026 | Hindi in English letters with English nouns ("Gaming laptop chahiye") didn't switch unless the caller asked | One Hindi word is enough when the turn has no English grammar word; Hindi verb endings score; Sarvam's sticky language reset after each turn |
| 16 Dec 2026 | Caller opened in Kannada. Later Hindi and English came back in Kannada letters, and the agent said "Sorry, I can only speak Kannada" | Transliteration and cross-script reading (`indic_roman.py`); "Never tell the caller you can speak only one language" |
| 15 Dec 2026 | A language switch could change the voice from female to male | `switch_voice` keeps the gender, or doesn't switch |
| 15 Dec 2026 | "नहीं, कॉल कट करिए" ("No, cut the call") didn't end the call | The hang-up guard knows call-ending phrases in all 11 languages, in their own script and in English letters |
| 14 Dec 2026 | A Hindi call flipped to English on "Okay thank you"; "Tamil Nadu" counted as asking for Tamil | Fillers and numbers ignored, 3-word minimum, a request needs a cue, places skipped |
| 14 Dec 2026 | Speech-to-text wrote Hindi in English letters and labelled it English. The model drifted into Hinglish and mixed languages halfway through replies | The language is decided in code each turn and given to the model as a tag |
| 14 Dec 2026 | An English + Tamil agent replied in Hinglish and never went back to English | Stricter rules: replies only in the agent's languages; Indian languages in English letters count as those languages |
| 14 Dec 2026 | Starting languages other than English, Hindi, Tamil and Telugu silently became English | All 11 codes mapped; Sarvam's `od-IN` and bare codes normalised |
| 14 Dec 2026 | A Navana agent with Hindi + Tamil never heard Tamil | Navana's Hinglish model only for Hindi + English; console warns about other pairs |
| 14 Dec 2026 | Nudge and goodbye stayed in English after a switch | Fixed lines translated in the background |

**Offline accuracy after the 16 Dec changes:** Hindi in English letters read correctly in 40 of 40 test sentences (31 before) and 60 of 60 held-out sentences from other businesses. None of 68 English sentences read as Hindi. 0 wrong out of 517 in the native-script sentence matrix.

### Known limits

- **Not yet confirmed on real calls:** that Sarvam honours the sticky-language reset (the transcript's "speech-to-text heard" labels should change per turn), and switching in both directions for each language. Most tests use fake providers.
- **Lost words can't come back.** If speech-to-text already turned speech into the script's own language's words, no reading of the text recovers it.
- **English in Tamil letters** is read only when the caller asks for English by name.
- **Hindi and Marathi** share Devanagari; they are told apart by a short list of common words only.
- **Voices and copy need a native speaker:** the voice matches for the 7 newer languages, the default greetings, the "Just a moment." lines and the translated fixed lines are first guesses.
- **Missing voices:** no Sarvam voice for Odia, none for male Malayalam, and no female Tamil voice (female agents use `aparna_en_edtech` in Tamil).

## How to rebuild it in another application

Build it in four stages and test each on a real call before the next. Stage 1 alone already handles callers who ask for a language or speak in its native script.

### What your stack must allow

1. **A hook before the AI model** that can rewrite the newest caller message. On a hosted voice platform this usually means its custom-LLM option, so your server sees each turn.
2. **A hook between the AI model and the voice** that can hold the first few text chunks of a reply.
3. **A mid-call voice update** (language and voice id). Without it, use one voice that speaks all your languages and skip the voice follower.
4. **Speech-to-text with auto-detect**, and a way to reset its detected language per turn (or reconnect per turn).

### Stage 1: the core loop

1. **Config.** Store `language`, `languages`, `voices_by_language` and `follow_caller` per agent. At call start, keep only languages that have a voice (`spoken_languages()`).
2. **Speech-to-text.** Auto-detect when there are 2+ languages, a fixed code otherwise. Reset the detection after each final transcript.
3. **System prompt.** Put the language rule first (copy the text of `language_rule()` and adapt it). Never change the system prompt during the call.
4. **Guide, before the AI model.** Detect requests by name (`_last_request`) and the native script (`letter_counts`). Append the tag to the newest caller message.
5. **Voice follower, after the AI model.** Hold 30 letters, map the script to a language, send the voice update before releasing the text.
6. **Turn log.** Store text, speech-to-text label, decision, reason, tag, reply script and voice for every turn.

The two hooks, in framework-free Python:

```python
# Before the AI model, once per caller turn.
def on_caller_turn(messages, state, cfg):
    text = strip_tag(messages[-1]["content"])
    target, spoke, reason = decide(text, cfg.spoken_languages(), state.target, cfg.follow_caller)
    messages[-1]["content"] = f"{text}\n{language_tag(target)}"
    log_turn(text=text, spoke=spoke, previous=state.target, target=target, reason=reason)
    state.target = target

# Between the AI model and the voice, once per reply.
async def on_reply(chunks, tts, state, cfg):
    held = []
    async for chunk in chunks:
        held.append(chunk)
        if sum(letter_counts("".join(held)).values()) >= 30:
            break
    code = script_language("".join(held), cfg.spoken_languages(), state.voice_language)
    if code and code != state.voice_language and code in cfg.voices_by_language:
        await tts.update(language=code, voice=cfg.voices_by_language[code])
        state.voice_language = code
    for chunk in held:
        yield chunk
    async for chunk in chunks:
        yield chunk
```

On an interruption, drop the held chunks. Use `state.voice_language` (not `state.target`) to pick the language of any line your code speaks.

### Stage 2: Indian languages in English letters

1. Copy the `_ROMAN` word lists, `_ENGLISH_LATIN`, `_FILLERS`, `_FILLER_PAIRS` and the number words.
2. Add the English-letter path of `judge`: drop fillers and numbers, keep the language under 3 words, score word lists (2 hits, 25%), relax to 1 hit when there is no English grammar word, keep a non-English call on English nouns alone.
3. Add English written in Indian letters (`_ENGLISH_NATIVE`, 60%).
4. Add the reasons to your log.

### Stage 3: text in the wrong script

1. Copy `indic_roman.py` as is. It has no dependencies.
2. Convert the word lists, names, cues and negations to keys at start-up; compare turn words by key.
3. Add `_other_letters` (2 hits, 40%, more than the script's own language; 3-letter keys; Tamil voiceless; no Hindi from Gurmukhi).

### Stage 4: polish

1. Fixed lines translated in the background, with the placeholder check.
2. Voice per language by match, then same voice, persona, same gender.
3. Wrong-language notes in the transcript and a transcript view for test calls.
4. Every other place that reads caller text must handle all your languages too, such as hang-up phrases.

### Code you can lift

| File | Lines | Depends on | Notes |
| --- | --- | --- | --- |
| `backend/app/voice/indic_roman.py` | 210 | nothing | Copy as is |
| `backend/app/voice/caller_language.py` | 840 | `indic_roman`, `letter_counts`, `script_language`, `SCRIPT_LANGUAGES`, a `LANGUAGES` table | Word lists, `judge`, `_last_request` and `decide` are plain Python; replace the Pipecat processor class with your hook |
| `backend/app/voice/reply_language.py` | 243 | Pipecat frames | `letter_counts`, `script_language` and `SCRIPT_LANGUAGES` are plain Python; the processor class is Pipecat-only |
| `backend/app/agents/models.py` | 262 | pydantic | Copy `language_rule`, `language_tag`, `number_rule`, `line_for`, `spoken_languages` |
| `backend/app/voice/sarvam_stt.py` | 51 | Pipecat Sarvam service | Only if you use Sarvam realtime |

### Real-call checks before you ship

- [ ] Starts in English; caller asks for Hindi; agent and voice switch and stay in Hindi
- [ ] Starts in Hindi; caller speaks full English sentences; switches back (switch on), stays (switch off)
- [ ] "Okay thank you" and "Gaming laptop price" on a Hindi call keep Hindi
- [ ] Caller opens in Kannada, then speaks Hindi; speech-to-text labels change per turn
- [ ] One-language agent asked for Hindi says it can only speak its language
- [ ] Voice gender is the same after every switch; the first reply after a switch is in the new voice
- [ ] Nudge and goodbye are spoken in the language the call ended in
- [ ] The turn log shows a decision and reason for every caller line

## Tests worth copying

About 130 test functions in 11 files cover language switching, many run across all 11 languages. None calls a real provider: the pipeline tests use a fake AI model and a fake voice, and the voice-service tests replace the HTTP client with a recorder. Copy the sentences, not just the code: every failing real call became a test.

| File (in `backend/tests/`) | Tests | What it checks |
| --- | --- | --- |
| `test_caller_language.py` | 34 | Lines from the failing calls; native script and English letters for every language; short and unclear turns; English look-alike words; the tag; transcript labels; a small pipeline |
| `test_reply_language.py` | 16 | Script detection; one voice update before the first text in a new language, none otherwise; wrong-language notes; interruptions |
| `test_language_switch_all_languages.py` | 14 | Each language: reply script maps to it, follower switches English → it → English with its voice, runtime fills its voice, each voice service sends the right language |
| `test_language_switch_config.py` | 13 | Config: languages and voices dropped when unusable, auto-detect set, `spoken_languages` |
| `test_caller_language_scripts.py` | 10 | Transliteration; one key for every spelling; the Kannada-letters call; requests and non-requests in any script |
| `test_fixed_lines_language.py` | 10 | Fixed lines spoken in the current language |
| `test_caller_language_plain.py` | 8 | Hindi in English letters switches without a request; English never reads as Hindi; English nouns keep a Hindi call; verb endings; mixed letters |
| `test_tts_language_update.py` | 8 | Navana, Gnani and Plivo voices follow a mid-call language and voice update |
| `test_voice_switch_gender.py` | 7 | Wrong-gender match skipped; persona then same-gender fallback; unknown gender never guesses |
| `test_sarvam_stt.py` | 5 | Reset after every final transcript; fixed language left alone; refused reset stops quietly; other errors still reported |
| `test_line_translations.py` | 5 | What needs translating; placeholder check; stored results |

Run them with the fake providers:

```bash
cd backend
TEST_DATABASE_URL=postgresql://voicepilot:voicepilot@localhost:5432/voicepilot_test FAKE_PROVIDERS=1 \
  uv run pytest -q tests/test_caller_language*.py tests/test_reply_language.py tests/test_language_switch_*.py tests/test_sarvam_stt.py
```

## File reference

All paths are in the VoicePilot repo (branch `voicepilot-v2`).

| File | What it holds |
| --- | --- |
| `backend/app/voice/caller_language.py` | `CallerLanguageGuide`, `decide`, `judge`, `_judge_script`, `_other_letters`, `_last_request`, word lists, `strip_tag`, `reply_note` |
| `backend/app/voice/indic_roman.py` | `romanize`, `key`, `word_key`, `keys_of` |
| `backend/app/voice/reply_language.py` | `ReplyLanguageFollower`, `letter_counts`, `script_language`, `SCRIPT_LANGUAGES`, `DECIDE_AFTER_LETTERS` |
| `backend/app/voice/sarvam_stt.py` | `SarvamAutoLanguageSTTService` (sticky-language reset) |
| `backend/app/voice/stt_preroll.py` | Sarvam service for fast turn detection; inherits the reset |
| `backend/app/voice/bot.py` | Pipeline order, `spoken_line`, nudge, goodbye and tool wait lines |
| `backend/app/voice/call_metrics.py` | `CallerLanguageFrame`, `TranscriptEventFrame`, per-turn labels, `heard_language`, config snapshot |
| `backend/app/agents/models.py` | `AgentConfig`: language fields, `spoken_languages`, `language_rule`, `language_tag`, `number_rule`, `line_for`, `system_prompt` |
| `backend/app/providers/catalog.py` | `LANGUAGES`, `SCRIPTS`, `call_languages`, `stt_hears`, `voice_fits` |
| `backend/app/providers/factory.py` | Speech-to-text and voice services per provider, auto-detect wiring |
| `backend/app/services/provider_choice.py` | `runtime_for_call`, `language_fields`, `switch_voice` |
| `backend/app/services/agent_config.py` | Business view's `language` settings to runtime config |
| `backend/app/services/line_translations.py` | Background translation of fixed lines |
| `backend/app/outreach/builtin_tools.py` | `WAIT_LINES` ("Just a moment." in 11 languages) |
| `backend/app/agents/product_voice_map.json` | Product voice to Sarvam voice per language |
| `backend/scripts/call_turns.sql` | Read one call's per-turn log |
