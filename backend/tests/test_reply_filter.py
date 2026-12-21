"""Chatbot filler taken out of replies before the voice says them (app.voice.reply_filter).

    .venv/bin/python -m unittest tests.test_reply_filter
"""

import random
import unittest
from unittest import mock

from pipecat.frames.frames import (
    FunctionCallInProgressFrame,
    InterruptionFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
    TTSTextFrame,
)
from pipecat.tests.utils import SleepFrame, run_test

from app.voice.reply_filter import MAYBE, HonorificRemover, ReplyCleaner, ReplyFillerFilter, clean_reply, match_opening, opened_with_ack

# Agent lines from a real Tamil call (18 Dec 2026), and what the caller should have heard.
REAL_CALL = {
    "சரிங்க. நீங்க 20th-ல இருந்து 2 nights தங்க போறதா முன்னாடி சொல்லிருந்தீங்க.":
        "நீங்க 20th-ல இருந்து 2 nights தங்க போறதா முன்னாடி சொல்லிருந்தீங்க.",
    "புரியுது, 1 adult மட்டும் வராங்க. Solo travelers-க்கு Superior Room நல்லா இருக்கும்.":
        "1 adult மட்டும் வராங்க. Solo travelers-க்கு Superior Room நல்லா இருக்கும்.",
    "சரிங்க, இந்த rate approximate starting rate தான்.": "இந்த rate approximate starting rate தான்.",
    "ரொம்ப சந்தோஷம். உங்க details-அ note பண்ணிக்கிறேன். வேற ஏதாவது help வேணுமா?":
        "உங்க details-அ note பண்ணிக்கிறேன். வேற ஏதாவது help வேணுமா?",
}

OTHERS = {
    # With "sir" after it, filler still goes.
    "ரொம்ப சந்தோஷம் சார். Booking confirm பண்ணிடறேன்.": "Booking confirm பண்ணிடறேன்.",
    "Great! The room is available. Perfect, shall I book it?": "The room is available. Shall I book it?",
    "Absolutely sir, I understand. Your room is ready.": "Your room is ready.",
    "Sure, the deluxe room is ₹3.5 lakh.": "The deluxe room is ₹3.5 lakh.",  # capitalised; the decimal stays
    "बहुत बढ़िया! आपकी booking confirm हो गई है।": "आपकी booking confirm हो गई है।",
    "ज़रूर, मैं भेज देती हूँ।": "मैं भेज देती हूँ।",
    "సరేనండి, మీ booking confirm అయింది.": "మీ booking confirm అయింది.",
    "சரி, details அனுப்புறேன்.": "Details அனுப்புறேன்.",  # a sentence's first English word, capitalised
    # A filler in the middle of a reply, at a sentence start.
    "Room available இருக்கு. சரிங்க, booking confirm பண்ணட்டுமா?": "Room available இருக்கு. Booking confirm பண்ணட்டுமா?",
}

UNTOUCHED = (
    "ஓகே சார், நாளைக்கு call பண்றேன்.",  # okay + sir: how agents talk
    "ठीक है सर, कल बात करते हैं।",
    "Okay sir I will check.",  # no punctuation after it: part of the sentence
    "சரியா சொன்னீங்க சார்.",  # a word that starts like சரி
    "Greater Noida-ல ஒரு branch இருக்கு.",  # starts like "Great"
    "நல்லது கெட்டது எல்லாம் பாத்துட்டு சொல்றேன்.",
    "Deluxe room ₹3,200 per night.",
    "சரிங்க.",  # nothing but filler: said as written, not silence
)


def reply(*chunks: str) -> list:
    return [LLMFullResponseStartFrame(), *(LLMTextFrame(c) for c in chunks), LLMFullResponseEndFrame()]


def text_of(frames: list) -> str:
    return "".join(f.text for f in frames if isinstance(f, LLMTextFrame))


class Clean(unittest.TestCase):
    def test_the_real_call(self):
        for said, heard in REAL_CALL.items():
            self.assertEqual(clean_reply(said), heard)

    def test_other_languages_and_cases(self):
        for said, heard in OTHERS.items():
            self.assertEqual(clean_reply(said), heard)

    def test_untouched(self):
        for said in UNTOUCHED:
            self.assertEqual(clean_reply(said), said)

    def test_okay_sir_not_twice_in_a_row(self):
        self.assertTrue(opened_with_ack("ஓகே சார், நாளைக்கு."))
        self.assertFalse(opened_with_ack("நாளைக்கு ஓகே சார்."))
        self.assertEqual(clean_reply("ஓகே சார், நாளைக்கு call பண்றேன்.", previous_opened_with_ack=True), "நாளைக்கு call பண்றேன்.")

    def test_sir_not_first_in_two_replies_in_a_row(self):
        # A Hindi test call opened every reply with "Sir,".
        self.assertTrue(opened_with_ack("Sir, मैं अभी भेज देती हूँ।"))
        self.assertEqual(clean_reply("Sir, मैं अभी भेज देती हूँ।"), "Sir, मैं अभी भेज देती हूँ।")
        self.assertEqual(clean_reply("सर, आपका room ready है।", previous_opened_with_ack=True), "आपका room ready है।")
        self.assertEqual(clean_reply("Sirf 2 rooms बचे हैं।", previous_opened_with_ack=True), "Sirf 2 rooms बचे हैं।")

    def test_matching(self):
        self.assertEqual(match_opening("சரி"), MAYBE)  # could be "சரி," or "சரிங்க"
        self.assertEqual(match_opening("Great "), MAYBE)  # could be "Great sir," or "Great question"
        self.assertEqual(match_opening("ரொம்ப சந்தோஷம் சா"), MAYBE)
        self.assertIsNone(match_opening("Deluxe"))
        self.assertEqual(match_opening("OK sir, the room")[0], "ack_sir")
        self.assertEqual(match_opening("okay, the room")[0], "ack")
        self.assertEqual(match_opening("I'm happy to help. The room")[0], "filler")

    def test_any_split_of_the_stream_gives_the_same_reply(self):
        rng = random.Random(7)
        for text in (*REAL_CALL, *OTHERS, *UNTOUCHED):
            expected = clean_reply(text)
            for _ in range(50):
                cleaner, out, i = ReplyCleaner(), "", 0
                while i < len(text):
                    n = rng.randint(1, 5)
                    out += cleaner.feed(text[i : i + n])
                    i += n
                self.assertEqual(out + cleaner.flush(), expected, text)

    def test_normal_replies_are_not_held(self):
        cleaner = ReplyCleaner()
        self.assertEqual(cleaner.feed("Deluxe room "), "Deluxe room ")  # straight through
        self.assertEqual(cleaner.feed("சரி"), "சரி")  # mid-sentence: not an opener
        self.assertEqual(ReplyCleaner().feed("சரி"), "")  # a reply's start: could be filler, held a moment


# Sir and madam taken out (no name or gender in the records, or address by name): reply -> spoken.
NO_HONORIFIC = (
    # A test call: the caller gave no name and was called "Madam" anyway.
    (
        "Madam, The Bee Hives ஒரு boutique serviced-apartment property, உங்க budget-க்குள்ள room இல்ல. இது ஓகே-வா மேடம்?",
        "The Bee Hives ஒரு boutique serviced-apartment property, உங்க budget-க்குள்ள room இல்ல. இது ஓகே-வா?",
    ),
    ("எங்ககிட்ட எந்த discount-உம் இல்ல மேடம், அதனால room குடுக்க முடியாது.", "எங்ககிட்ட எந்த discount-உம் இல்ல, அதனால room குடுக்க முடியாது."),
    ("Thank you, sir. The room is ready.", "Thank you. The room is ready."),
    ("Yes, sir, the room is ready.", "Yes, the room is ready."),
    ("The room is ready, ma'am.", "The room is ready."),
    ("Rooms are ready. Madam, the rate is approximate.", "Rooms are ready. The rate is approximate."),
    ("जी हाँ सर, room available है। Booking कर दूँ, मैडम?", "जी हाँ, room available है। Booking कर दूँ?"),
    ("అలాగే సార్, రేపు ఓకే.", "అలాగే, రేపు ఓకే."),
    # Not sir: a word that starts with the same letters, and "ji".
    ("இது அந்த area சார்ந்த hotel.", "இது அந்த area சார்ந்த hotel."),
    ("सरकार का rule है जी।", "सरकार का rule है जी।"),
)


class NoHonorific(unittest.TestCase):
    def test_taken_out_with_the_punctuation_kept_right(self):
        for text, spoken in NO_HONORIFIC:
            self.assertEqual(clean_reply(text, fillers=False, honorifics=True), spoken)
            self.assertEqual(clean_reply(text, fillers=True, honorifics=True), spoken)

    def test_okay_sir_goes_like_a_bare_okay(self):
        # "ஓகே சார்," opens a reply for a known caller; without sir it is a bare okay, which is filler.
        self.assertEqual(clean_reply("ஓகே சார், நாளைக்கு ஓகே.", honorifics=True), "நாளைக்கு ஓகே.")
        self.assertEqual(clean_reply("ஓகே சார், நாளைக்கு ஓகே.", fillers=False, honorifics=True), "ஓகே, நாளைக்கு ஓகே.")
        self.assertEqual(clean_reply("சரிங்க சார், 2 adults. எந்த date மேடம்?", honorifics=True), "2 adults. எந்த date?")

    def test_kept_when_the_caller_is_known(self):
        for text, _ in NO_HONORIFIC:
            self.assertEqual(clean_reply(text, fillers=False), text)

    def test_any_split_of_the_stream_gives_the_same_reply(self):
        rng = random.Random(11)
        for text, spoken in NO_HONORIFIC:
            for fillers in (True, False):
                for _ in range(50):
                    cleaner, out, i = ReplyCleaner(fillers=fillers, honorifics=True), "", 0
                    while i < len(text):
                        n = rng.randint(1, 5)
                        out += cleaner.feed(text[i : i + n])
                        i += n
                    self.assertEqual(out + cleaner.flush(), spoken, text)

    def test_only_the_last_word_is_held(self):
        remover = HonorificRemover()
        self.assertEqual(remover.feed("The room is "), "The room")
        self.assertEqual(remover.feed("ready "), " is")
        self.assertEqual(remover.flush(), " ready ")
        self.assertEqual(remover.removed, [])


class Pipeline(unittest.IsolatedAsyncioTestCase):
    async def test_no_honorific_for_an_unknown_caller(self):
        frames = reply("Madam", ", The Bee Hives ", "ஒரு boutique property. ", "இது ஓகே-வா ", "மேடம்", "?")
        down, _ = await run_test(ReplyFillerFilter(fillers=False, honorifics=True), frames_to_send=frames)
        self.assertEqual(text_of(down), "The Bee Hives ஒரு boutique property. இது ஓகே-வா?")
        self.assertIsInstance(down[-1], LLMFullResponseEndFrame)

    async def test_cleaned_reply_reaches_the_voice(self):
        down, _ = await run_test(ReplyFillerFilter(), frames_to_send=reply("ரொம்ப ", "சந்தோஷம்.", " உங்க booking ", "confirm ஆயிடுச்சு."))
        self.assertEqual(text_of(down), "உங்க booking confirm ஆயிடுச்சு.")
        self.assertIsInstance(down[0], LLMFullResponseStartFrame)
        self.assertIsInstance(down[-1], LLMFullResponseEndFrame)

    async def test_only_filler_is_said(self):
        down, _ = await run_test(ReplyFillerFilter(), frames_to_send=reply("சரிங்க", "."))
        self.assertEqual(text_of(down), "சரிங்க.")

    async def test_okay_sir_twice_in_a_row(self):
        frames = [*reply("ஓகே சார், நாளைக்கு."), *reply("ஓகே சார், 10 AM convenient-ஆ?")]
        down, _ = await run_test(ReplyFillerFilter(), frames_to_send=frames)
        self.assertEqual(text_of(down), "ஓகே சார், நாளைக்கு.10 AM convenient-ஆ?")

    async def test_other_frames_keep_their_order(self):
        frames = [
            LLMFullResponseStartFrame(),
            LLMTextFrame("Sure, let me check."),
            TTSSpeakFrame("Just a moment."),
            FunctionCallInProgressFrame(function_name="check_availability", tool_call_id="1", arguments={}),
            LLMFullResponseEndFrame(),
        ]
        down, _ = await run_test(ReplyFillerFilter(), frames_to_send=frames)
        kinds = [type(f).__name__ for f in down]
        kinds = [k for i, k in enumerate(kinds) if not (k == "LLMTextFrame" and kinds[i - 1] == k)]  # text may come in pieces
        self.assertEqual(kinds, ["LLMFullResponseStartFrame", "LLMTextFrame", "TTSSpeakFrame", "FunctionCallInProgressFrame", "LLMFullResponseEndFrame"])
        self.assertEqual(text_of(down), "Let me check.")

    async def test_filler_before_a_tool_call_is_not_said(self):
        frames = [
            LLMFullResponseStartFrame(),
            LLMTextFrame("Sure."),
            FunctionCallInProgressFrame(function_name="check_availability", tool_call_id="1", arguments={}),
            LLMFullResponseEndFrame(),
        ]
        down, _ = await run_test(ReplyFillerFilter(), frames_to_send=frames)
        self.assertEqual(text_of(down), "")

    async def test_interruption_drops_what_is_held(self):
        frames = [LLMFullResponseStartFrame(), LLMTextFrame("சரி"), SleepFrame(0.05), InterruptionFrame(), *reply("Deluxe room available.")]
        down, _ = await run_test(ReplyFillerFilter(), frames_to_send=frames)
        self.assertEqual(text_of(down), "Deluxe room available.")

    async def test_text_not_for_the_voice_passes_untouched(self):
        silent = LLMTextFrame("Great, noted.")
        silent.skip_tts = True
        down, _ = await run_test(ReplyFillerFilter(), frames_to_send=[LLMFullResponseStartFrame(), silent, LLMFullResponseEndFrame()])
        self.assertEqual(text_of(down), "Great, noted.")


class TranscriptTimes(unittest.IsolatedAsyncioTestCase):
    async def test_agent_line_has_the_time_it_was_spoken(self):
        from app.voice.call_metrics import CallMetricsObserver

        metrics = CallMetricsObserver()

        class Pushed:
            def __init__(self, frame):
                self.frame = frame

        with mock.patch("app.voice.call_metrics.time.time", return_value=100.0):
            await metrics.on_push_frame(Pushed(TTSTextFrame("நாளைக்கு ஓகே சார்.", aggregated_by="sentence")))
        with mock.patch("app.voice.call_metrics.time.time", return_value=112.0):
            await metrics.on_push_frame(Pushed(TranscriptionFrame("Seri", "user", "now")))
        agent, caller = metrics.transcript[-2:]
        self.assertEqual((agent["role"], agent["at"]), ("agent", 100.0))
        self.assertEqual((caller["role"], caller["at"]), ("user", 112.0))


if __name__ == "__main__":
    unittest.main()
