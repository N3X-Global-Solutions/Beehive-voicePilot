"""What the voice is given to say: numbers in English in every language, and a calm, professional tone.
No network: the voice services are built but never connected.

Run from backend/:  .venv/bin/python -m unittest discover -s tests -t .
"""

import unittest

from loguru import logger

from app.agents.models import AgentConfig
from app.providers import factory
from app.voice.language import LanguageTracker, system_note
from app.voice.tts_text import calm, speak_numbers, spoken_text, tts_text_transform

PHONE = "nine eight seven six five, four three two one zero"


class EnglishNumbers(unittest.TestCase):
    def say(self, text: str) -> str:
        return speak_numbers(text, "english")

    def test_amounts(self):
        cases = {
            "The room is ₹14,000 per night.": "The room is fourteen thousand rupees per night.",
            "Total ₹1,50,000.": "Total one lakh fifty thousand rupees.",
            "Deposit Rs. 500/- only": "Deposit five hundred rupees only",
            "INR 99.50": "ninety nine rupees and fifty paise",
            "14000 rupees": "fourteen thousand rupees",
            "₹25 lakh or ₹2.5 Cr": "twenty five lakh rupees or two point five crore rupees",
            "₹14k advance": "fourteen thousand rupees advance",
            "25 lakhs": "twenty five lakh",
            "2500000 rupees": "twenty five lakh rupees",  # an amount, not a phone number
            "18% GST": "eighteen percent GST",
        }
        for text, spoken in cases.items():
            self.assertEqual(self.say(text), spoken, text)

    def test_phone_numbers_digit_by_digit(self):
        cases = {
            "Call 9876543210.": f"Call {PHONE}.",
            "Call 98765 43210.": f"Call {PHONE}.",
            "Call 98765-43210.": f"Call {PHONE}.",
            "Call +91 98765 43210.": f"Call plus nine one, {PHONE}.",
            "Call +91-98765-43210.": f"Call plus nine one, {PHONE}.",
            "Call +919876543210.": f"Call plus nine one, {PHONE}.",
            "Call 919876543210.": f"Call nine one, {PHONE}.",
            "Call 09876543210.": f"Call zero, {PHONE}.",
            "Call 044-23456789.": "Call zero four four, two three four five six seven eight nine.",
            "Call 044 2345 6789.": "Call zero four four, two three four five, six seven eight nine.",
            "Call 1800 123 4567.": "Call one eight zero zero, one two three, four five six seven.",
        }
        for text, spoken in cases.items():
            self.assertEqual(self.say(text), spoken, text)

    def test_codes_digit_by_digit(self):
        self.assertEqual(self.say("Your OTP is 4821."), "Your OTP is four eight two one.")
        self.assertEqual(self.say("Your OTP is 482193."), "Your OTP is four eight two, one nine three.")
        self.assertEqual(self.say("order id 77812"), "order id seven seven eight one two")
        self.assertEqual(self.say("PIN code 600001"), "PIN code six zero zero, zero zero one")
        self.assertEqual(self.say("Dial 044 now"), "Dial zero four four now")

    def test_times_ordinals_and_units(self):
        cases = {
            "Open 10:30 AM to 9 pm.": "Open ten thirty AM to nine PM.",
            "At 10.30 am": "At ten thirty AM",
            "At 9 p.m. sharp": "At nine PM sharp",
            "Come at 5pm.": "Come at five PM.",
            "At 7:05": "At seven oh five",
            "At 10:00 AM": "At ten AM",
            "24/7 support": "twenty four seven support",
            "5th floor": "fifth floor",
            "16GB RAM, i5, 2BHK, 4G": "sixteen GB RAM, i five, two BHK, four G",
            "3 rooms, 1,200 guests, 0.5 km": "three rooms, one thousand two hundred guests, zero point five km",
        }
        for text, spoken in cases.items():
            self.assertEqual(self.say(text), spoken, text)

    def test_leaves_addresses_versions_and_dates_alone(self):
        for text in ("Mail support24@acme.com", "Visit acme123.com", "Version v1.2", "on 10/11"):
            self.assertEqual(self.say(text), text)

    def test_tamil(self):
        cases = {
            "உங்கள் அறை ₹14,000 ஆகும்.": "உங்கள் அறை fourteen thousand rupees ஆகும்.",
            "உங்கள் எண் 99430 88882-க்கு அழைக்கிறோம்.": "உங்கள் எண் nine nine four three zero, eight eight eight eight two-க்கு அழைக்கிறோம்.",
            "மொத்தம் 2500000 ரூபாய்க்கு": "மொத்தம் twenty five lakh rupees-க்கு",
            "₹25 லட்சம் விலை": "twenty five lakh rupees விலை",
            "காலை 10:30 மணிக்கு, 500க்கு": "காலை ten thirty மணிக்கு, five hundred-க்கு",
            "OTP எண் 4821 ஆகும்.": "OTP எண் four eight two one ஆகும்.",
            "ரூ. 500 மட்டும்": "five hundred rupees மட்டும்",
        }
        for text, spoken in cases.items():
            self.assertEqual(self.say(text), spoken, text)

    def test_hindi_and_other_scripts(self):
        cases = {
            "आपका कुल ₹1,50,000 है।": "आपका कुल one lakh fifty thousand rupees है।",
            "14000 रुपये जमा करें।": "fourteen thousand rupees जमा करें।",
            "मेरा नंबर +91-98765-43210 है।": f"मेरा नंबर plus nine one, {PHONE} है।",
            "गुरु 5 बजे आएंगे।": "गुरु five बजे आएंगे।",  # the end of गुरु is not रु (rupees)
            "मीटिंग १० बजे": "मीटिंग ten बजे",  # Devanagari digits
            "మీ నంబర్ 9876543210 కి": f"మీ నంబర్ {PHONE} కి",
            "ಬೆಲೆ ₹500": "ಬೆಲೆ five hundred rupees",
            "വില 1500 രൂപ": "വില one thousand five hundred rupees",
            "দাম 200 টাকা": "দাম two hundred rupees",
        }
        for text, spoken in cases.items():
            self.assertEqual(self.say(text), spoken, text)

    def test_huge_numbers_are_read_not_refused(self):
        self.assertEqual(self.say("₹" + "9" * 12), "nine " * 11 + "nine rupees")

    def test_text_without_digits_is_unchanged(self):
        self.assertEqual(self.say("வணக்கம், எப்படி உதவலாம்?"), "வணக்கம், எப்படி உதவலாம்?")


class CountingWordInEnglish(unittest.TestCase):
    """The word a number counts is said in English with it: "two nights", not "two" and then "இரவு"."""

    def test_counting_words_in_each_language(self):
        cases = {
            "டீலக்ஸ் ரூம் 2 இரவு ₹9,000.": "டீலக்ஸ் ரூம் two nights nine thousand rupees.",
            "5 பேர் தங்கலாம்.": "five people தங்கலாம்.",
            "2 மணி நேரம் ஆகும்.": "two hours ஆகும்.",
            "3 दिन पहले बुक करें।": "three days पहले बुक करें।",
            "2 कमरे खाली हैं।": "two rooms खाली हैं।",
            "ವಾರಂಟಿ 2 ವರ್ಷ ಇದೆ.": "ವಾರಂಟಿ two years ಇದೆ.",
            "24 ঘণ্টা খোলা।": "twenty four hours খোলা।",
            "3 മാസം": "three months",
            "2 રાત": "two nights",
            "2 ਹਫ਼ਤੇ": "two weeks",
            "2 ଦିନ": "two days",
        }
        for text, spoken in cases.items():
            self.assertEqual(speak_numbers(text), spoken, text)

    def test_one_is_singular_and_endings_stay(self):
        self.assertEqual(speak_numbers("1 இரவுக்கு ₹4,500 ஆகும்."), "one night-க்கு four thousand five hundred rupees ஆகும்.")
        self.assertEqual(speak_numbers("2 రాత్రులకు ₹9,000."), "two nights-కు nine thousand rupees.")
        self.assertEqual(speak_numbers("1.5 ঘণ্টা"), "one point five hours")

    def test_clock_times_and_years_are_left_alone(self):
        # "At 2 o'clock" and "the year 2024" aren't counts.
        self.assertEqual(speak_numbers("2 மணிக்கு வாங்க."), "two மணிக்கு வாங்க.")
        self.assertEqual(speak_numbers("2 గంటలకు రండి."), "two గంటలకు రండి.")
        self.assertEqual(speak_numbers("2024 ஆண்டு மாடல்."), "two thousand and twenty four ஆண்டு மாடல்.")

    def test_other_words_and_english_unchanged(self):
        self.assertEqual(speak_numbers("2 nights stay costs ₹9,000."), "two nights stay costs nine thousand rupees.")
        self.assertEqual(
            speak_numbers("98765 43210 நம்பருக்கு கால் பண்ணுங்க."),
            "nine eight seven six five, four three two one zero நம்பருக்கு கால் பண்ணுங்க.",
        )
        self.assertEqual(speak_numbers("₹4,500 ஒரு இரவுக்கு"), "four thousand five hundred rupees ஒரு இரவுக்கு")

    def test_guests_in_the_callers_words(self):
        # The model repeats the caller's own word: "இரண்டு பெரியவங்க" came back as "2 பெரியவங்க".
        cases = {
            "சரிங்க, 2 பெரியவங்க. எந்த பெட் வகை?": "சரிங்க, two adults. எந்த பெட் வகை?",
            "2 பெரியவங்க மற்றும் 1 குழந்தை": "two adults மற்றும் one child",
            "4 விருந்தினர்கள் வரை தங்கலாம்.": "four guests வரை தங்கலாம்.",
            "ठीक है, 2 बड़े और 1 बच्चा, 3 रातें।": "ठीक है, two adults और one child, three nights।",
            "2 పెద్దవాళ్ళు, 1 పిల్లాడు": "two adults, one child",
            "2 ವಯಸ್ಕರು ಮತ್ತು 2 ಮಕ್ಕಳು": "two adults ಮತ್ತು two children",
            "2 മുതിർന്നവർ": "two adults",
            "3 ਮਹਿਮਾਨ": "three guests",
        }
        for text, spoken in cases.items():
            self.assertEqual(speak_numbers(text), spoken, text)

    def test_adjectives_change_only_on_their_own(self):
        # "बड़े" is "adults" in "2 बड़े और 1 बच्चा", but "big" in "2 बड़े कमरे".
        self.assertEqual(speak_numbers("2 बड़े कमरे खाली हैं।"), "two बड़े कमरे खाली हैं।")
        self.assertEqual(speak_numbers("2 बड़े rooms"), "two बड़े rooms")
        self.assertEqual(speak_numbers("ठीक है, 2 बड़े।"), "ठीक है, two adults।")

    def test_amounts(self):
        cases = {
            "₹5 ஆயிரம் மட்டும்": "five thousand rupees மட்டும்",
            "2 லட்சம் ரூபாய்க்கு கிடைக்கும்": "two lakh rupees-க்கு கிடைக்கும்",
            "₹2 லட்சம் ரூபாய்க்கு": "two lakh rupees-க்கு",  # the rupee sign and the word: said once
            "₹500 ரூபாய்க்கு": "five hundred rupees-க்கு",
            "5 వేల రూపాయలు": "five thousand rupees",
            "5 ஆயிரத்து 500 ரூபாய்": "five thousand five hundred rupees",
            "1 ரூபாய்": "one rupee",
            "10 சதவீதம் தள்ளுபடி": "ten percent தள்ளுபடி",
            "5 करोड़ का प्लॉट": "five crore का प्लॉट",
            "5 करो\u095c का प्लॉट": "five crore का प्लॉट",  # the nukta written as one letter
        }
        for text, spoken in cases.items():
            self.assertEqual(speak_numbers(text), spoken, text)

    def test_the_hindi_full_stop_ends_the_word(self):
        self.assertEqual(speak_numbers("3 रातें।"), "three nights।")
        self.assertEqual(speak_numbers("2 রাত।"), "two nights।")

    def test_two_word_forms(self):
        self.assertEqual(speak_numbers("2 பெட் ரூம் வீடு"), "two bedrooms வீடு")
        self.assertEqual(speak_numbers("3 ராத்திரி"), "three nights")

    def test_reply_language_mode_is_untouched(self):
        self.assertEqual(speak_numbers("2 இரவு", "reply"), "2 இரவு")

    def test_prompt_asks_for_the_word_in_english(self):
        prompt = AgentConfig(language="ta-IN", voice="aravind_ta_ads").system_prompt()
        self.assertIn("The word right after a number", prompt)
        self.assertIn("'2 nights'", prompt)
        self.assertIn("'2 adults'", prompt)
        self.assertIn("repeat the caller's own words", prompt)
        reply = AgentConfig(language="ta-IN", voice="aravind_ta_ads", number_language="reply").system_prompt()
        self.assertNotIn("The word right after a number", reply)

    def test_reminder_on_each_caller_message(self):
        tamil = AgentConfig(language="ta-IN", voice="aravind_ta_ads")
        self.assertIn("'2 adults'", tamil.number_note("ta-IN"))
        self.assertIsNone(tamil.number_note("en-IN"))  # English replies say it right already
        self.assertIsNone(tamil.model_copy(update={"number_language": "reply"}).number_note("ta-IN"))
        # One language: the prompt says what the note is; following the caller, the language rule does.
        self.assertIn("system note in square brackets", tamil.system_prompt())

    def test_reminder_joins_the_language_note(self):
        tamil = AgentConfig(language="ta-IN", voice="aravind_ta_ads")
        tracker = LanguageTracker("ta-IN", ["ta-IN", "en-IN"])
        note = tracker.reply_note(also=[tamil.number_note(tracker.current)])
        self.assertTrue(note.startswith("[System note, not said by the caller: Reply in Tamil"), note)
        self.assertTrue(note.endswith("'2 adults', '1 child', '3 nights'.]"), note)
        self.assertEqual(system_note(["A.", "B."]), "[System note, not said by the caller: A. B.]")


class ReplyLanguageNumbers(unittest.TestCase):
    """number_language "reply": English sentences are converted, Indian-script ones left as written."""

    def test_english_sentence(self):
        self.assertEqual(speak_numbers("Call 98765 43210 for ₹500.", "reply"), f"Call {PHONE} for five hundred rupees.")

    def test_indian_script_sentence_untouched(self):
        self.assertEqual(speak_numbers("உங்கள் அறை ₹14,000 ஆகும்.", "reply"), "உங்கள் அறை ₹14,000 ஆகும்.")


class Tone(unittest.TestCase):
    def test_calm(self):
        self.assertEqual(calm("Hello! How can I help you today?"), "Hello. How can I help you today?")
        self.assertEqual(calm("Wow!! Really?! Okay!?"), "Wow. Really? Okay?")
        self.assertEqual(calm("नमस्ते! आपका स्वागत है।"), "नमस्ते. आपका स्वागत है।")

    def test_style(self):
        self.assertEqual(spoken_text("Great! ₹500", "english", "professional"), "Great. five hundred rupees")
        self.assertEqual(spoken_text("Great! ₹500", "english", "friendly"), "Great! five hundred rupees")


class Transform(unittest.IsolatedAsyncioTestCase):
    async def test_failure_says_the_text_as_written(self):
        transform = tts_text_transform("english", "professional")
        self.assertEqual(await transform("₹14,000!", "sentence"), "fourteen thousand rupees.")
        logger.disable("app.voice.tts_text")
        try:
            self.assertEqual(await transform(None, "sentence"), None)  # an error: passed through, not raised
        finally:
            logger.enable("app.voice.tts_text")

    async def test_every_voice_provider_uses_the_agents_settings(self):
        agents = [
            AgentConfig(language="ta-IN", voice="aravind_ta_ads"),
            AgentConfig(language="ta-IN", voice="kayal", stt_provider="navana", tts_provider="navana"),
            AgentConfig(language="ta-IN", voice="v2:Asmita", tts_provider="gnani"),
            AgentConfig(language="ta-IN", voice="wDPugzmr5HSlFv9MaXk0", tts_provider="plivo"),
        ]
        for cfg in agents:
            tts = factory.make_tts(cfg, 8000)
            said = await tts._transform_text("அறை ₹14,000! எண் 9876543210.", "sentence")
            self.assertEqual(said, f"அறை fourteen thousand rupees. எண் {PHONE}.", cfg.tts_provider)
            friendly = factory.make_tts(cfg.model_copy(update={"speaking_style": "friendly", "number_language": "reply"}), 8000)
            self.assertEqual(await friendly._transform_text("அறை ₹14,000!", "sentence"), "அறை ₹14,000!", cfg.tts_provider)


class Prompt(unittest.TestCase):
    def test_professional_and_english_numbers_by_default(self):
        prompt = AgentConfig().system_prompt()
        self.assertIn("experienced telecaller", prompt)
        self.assertIn("not like an AI assistant", prompt)
        self.assertIn("Never use exclamation marks", prompt)
        self.assertIn("Write every number as digits", prompt)
        self.assertNotIn("Sound warm and expressive", prompt)
        self.assertNotIn("written as words", prompt)

    def test_friendly_and_reply_language_numbers(self):
        prompt = AgentConfig(speaking_style="friendly", number_language="reply", language="hi-IN", voice="kavya_hi_conversational").system_prompt()
        self.assertIn("Sound warm and expressive", prompt)
        self.assertIn("Write the number words in Hindi", prompt)
        self.assertIn("one digit at a time, written as words", prompt)
        self.assertNotIn("Write every number as digits", prompt)

    def test_agents_saved_before_the_settings_are_professional_with_english_numbers(self):
        saved = AgentConfig().model_dump()
        del saved["speaking_style"], saved["number_language"]
        cfg = AgentConfig.model_validate(saved)
        self.assertEqual((cfg.speaking_style, cfg.number_language), ("professional", "english"))

    def test_default_phrases_are_calm(self):
        cfg = AgentConfig()
        for phrase in (cfg.greeting, cfg.goodbye_message, cfg.nudge_message, cfg.repeat_message):
            self.assertNotIn("!", phrase)
            self.assertNotIn("Sorry", phrase)


if __name__ == "__main__":
    unittest.main()
