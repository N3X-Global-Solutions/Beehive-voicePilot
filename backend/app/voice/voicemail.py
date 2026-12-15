"""Voicemail and network messages on outbound phone calls.

To the phone network, a voicemail box or a network message ("the number you are calling is switched
off") picking up looks the same as the person answering, and its greeting sounds like a caller's
"Hello?", so the agent would greet it and talk to it. VoicemailDetector reads what the line says
in the first seconds of the call. Words only a recording says ("leave a message after the tone")
mean nobody is there: the agent hangs up without leaving a message, and the call counts as not
answered, so a campaign tries again and the missed-call WhatsApp message goes out.

Call-screening assistants (iPhone, Pixel: "say your name and why you're calling") are not matched:
the agent's greeting answers them, and the person may then pick up. If nobody does, the after-call
analysis still marks the call as voicemail (app.outreach.analysis).
"""

import re
import time
from collections.abc import Awaitable, Callable, Iterable

from pipecat.frames.frames import (
    Frame,
    InterimTranscriptionFrame,
    StartFrame,
    TranscriptionFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

# Lower-case, matched anywhere in what the line said. Each must be something a recording says and a
# person answering a call almost never does: "not available", "call later" or "you have reached"
# (a receptionist says it too) are left out. A phone menu ("press 1 for sales") counts: nobody's there.
PHRASES = (
    # Voicemail greetings
    "leave a message", "leave your message", "leave me a message", "leave us a message",
    "leave a voice message", "leave a brief message", "leave your name and number",
    "after the tone", "after the beep", "at the tone", "at the beep", "after the signal",
    "record your message", "finished recording", "done recording",
    "voicemail", "voice mail", "mailbox",
    "can't take your call", "cannot take your call", "can not take your call", "unable to take your call",
    "not available to take your call", "can't come to the phone", "cannot come to the phone",
    "you may hang up", "for more options", "press 1 for", "press one for",
    "call has been forwarded", "automated voice messaging", "automatic voice message",
    # Network messages
    "the number you are calling", "the number you're calling", "the number you have called",
    "the number you have dialled", "the number you have dialed", "the number you dialled", "the number you dialed",
    "the person you are calling", "the person you're calling", "the person you have called",
    "the subscriber you", "the mobile number you", "the customer you are calling",
    "switched off", "not reachable", "out of coverage", "outside the coverage area",
    # Hindi
    "बीप के बाद", "टोन के बाद", "वॉइस मेल", "वॉयस मेल", "वॉइसमेल", "वॉयसमेल", "संदेश छोड़", "मैसेज छोड़",
    "आप जिस नंबर", "जिस नंबर पर आप", "आप जिस व्यक्ति", "स्विच ऑफ", "स्विच्ड ऑफ", "पहुंच से बाहर",
    "पहुँच से बाहर", "कवरेज क्षेत्र से बाहर", "नेटवर्क क्षेत्र से बाहर",
    "beep ke baad", "tone ke baad", "aap jis number", "jis number par aap", "pahunch se bahar",
    # Tamil
    "பீப் ஒலிக்கு", "பீப் சத்தத்திற்கு", "குரல் அஞ்சல்", "வாய்ஸ் மெயில்", "நீங்கள் அழைக்கும் எண்",
    "நீங்கள் அழைத்த எண்", "நீங்கள் தொடர்பு கொள்ள", "நீங்கள் அழைக்கும் நபர்", "ஸ்விட்ச் ஆஃப்",
    "சுவிட்ச் ஆஃப்", "தொடர்பு எல்லைக்கு வெளியே",
    # Telugu, Kannada, Malayalam, Bengali
    "మీరు కాల్ చేస్తున్న", "స్విచ్ ఆఫ్", "ನೀವು ಕರೆ ಮಾಡುತ್ತಿರುವ", "ಸ್ವಿಚ್ ಆಫ್", "നിങ്ങൾ വിളിക്കുന്ന",
    "സ്വിച്ച് ഓഫ്", "আপনি যে নম্বরে", "সুইচ অফ",
)

# Punctuation that speech recognition may put between words. Not \W: Indic vowel signs aren't \w.
_PUNCTUATION = re.compile(r"[.,!?;:\"()\[\]\-–—।|…]+")


def normalize(text: str) -> str:
    text = text.lower().replace("’", "'").replace("‘", "'")
    return " ".join(_PUNCTUATION.sub(" ", text).split())


def voicemail_phrase(text: str, extra: Iterable[str] = ()) -> str | None:
    """The first voicemail or network-message phrase in `text`, or None."""
    heard = normalize(text)
    for phrase in (*PHRASES, *extra):
        if (p := normalize(phrase)) and p in heard:
            return p
    return None


class VoicemailDetector(FrameProcessor):
    """After speech recognition: when what the line said in the first `window_secs` of the call
    sounds like a voicemail greeting or a network message, calls `on_detected(heard)` once and stops
    passing the line's words on, so the agent doesn't reply to a recording."""

    def __init__(
        self,
        on_detected: Callable[[str], Awaitable[None]],
        *,
        window_secs: float = 30.0,
        extra_phrases: Iterable[str] = (),
    ):
        super().__init__()
        self._on_detected = on_detected
        self._window_secs = window_secs
        self._extra = tuple(extra_phrases)
        self._started: float | None = None
        self._heard: list[str] = []
        self.detected: str | None = None  # what the line said, once it matched

    def _listening(self) -> bool:
        return self.detected is None and (self._started is None or time.monotonic() - self._started <= self._window_secs)

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, StartFrame):
            self._started = time.monotonic()  # the call connected
        elif isinstance(frame, (TranscriptionFrame, InterimTranscriptionFrame)) and self.detected is not None:
            return  # a recording: nothing for the agent to answer
        elif isinstance(frame, TranscriptionFrame) and frame.text and self._listening():
            self._heard.append(frame.text.strip())
            heard = " ".join(self._heard)
            if voicemail_phrase(heard, self._extra):
                self.detected = heard
                await self._on_detected(heard)
                return
        await self.push_frame(frame, direction)
