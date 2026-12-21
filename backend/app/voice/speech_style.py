"""How a real Indian telecaller talks, per language: what the system prompt shows the AI model, and the
filler phrases app.voice.reply_filter takes out of its replies.

Real calls showed the AI model talking like a chatbot translated into Tamil: every reply opened with
"சரிங்க", "புரியுது" ("I understand") or "ரொம்ப சந்தோஷம்" ("I'm so happy"), it never said "சார்", and
it used written words ("ஆர்வம் காட்டியிருந்தீங்க") where an agent says the English word ("enquiry
பண்ணிருந்தீங்க"). Telling the model to vary its opener made it rotate through stock phrases instead.
So the prompt now shows short examples of how agents really talk, lists the phrases to avoid in each
language's own script, and a filter in code removes the ones that still slip through.

The examples and word lists are a first version: a native speaker who has done telecalling should
check each language. "{sir}" in an example is the honorific (or nothing, for agents that address
callers by name); it always follows a word, never starts a sentence.
"""

ENGLISH = "en-IN"

# How agents address a caller: (man, woman), in the language's own script.
HONORIFICS: dict[str, tuple[str, str]] = {
    "en-IN": ("sir", "ma'am"),
    "hi-IN": ("सर", "मैडम"),
    "mr-IN": ("सर", "मॅडम"),
    "bn-IN": ("স্যার", "ম্যাডাম"),
    "pa-IN": ("ਸਰ", "ਮੈਡਮ"),
    "gu-IN": ("સર", "મેડમ"),
    "or-IN": ("ସାର୍", "ମାଡାମ୍"),
    "ta-IN": ("சார்", "மேடம்"),
    "te-IN": ("సార్", "మేడమ్"),
    "kn-IN": ("ಸರ್", "ಮೇಡಂ"),
    "ml-IN": ("സാർ", "മാഡം"),
}

# Chatbot phrases agents don't say: praise, "I understand", "I'm so happy", "absolutely". Taken out of
# a reply when one opens a sentence, with or without "sir" after it (app.voice.reply_filter).
AI_FILLERS: dict[str, tuple[str, ...]] = {
    "en-IN": (
        "Great", "Perfect", "Wonderful", "Excellent", "Awesome", "Fantastic", "Amazing", "Absolutely",
        "Certainly", "Definitely", "Of course", "Got it", "I understand", "I completely understand", "I see",
        "Understood", "No worries", "Sure thing", "That's great", "That is great", "That's wonderful",
        "Glad to hear that", "Happy to help", "I'm happy to help", "I'd be happy to help", "I would be happy to help",
        "Thank you for sharing", "Thanks for sharing", "Thank you for letting me know", "Great question",
    ),
    "hi-IN": (
        "बहुत बढ़िया", "बढ़िया", "बहुत अच्छा", "बहुत अच्छे", "अच्छा लगा", "बहुत खुशी हुई", "खुशी हुई", "ख़ुशी हुई",
        "बिल्कुल", "बिलकुल", "ज़रूर", "जरूर", "समझ गया", "समझ गई", "समझ गयी", "मैं समझ सकता हूँ",
        "मैं समझ सकती हूँ", "मैं समझता हूँ", "मैं समझती हूँ", "शानदार", "परफेक्ट", "ग्रेट",
    ),
    "mr-IN": ("खूप छान", "छान", "नक्कीच", "समजलं", "समजले", "मला समजतंय", "खूप आनंद झाला", "आनंद झाला"),
    "bn-IN": ("খুব ভালো", "দারুণ", "অবশ্যই", "নিশ্চয়ই", "বুঝতে পেরেছি", "বুঝেছি", "খুব খুশি হলাম", "খুশি হলাম"),
    "pa-IN": ("ਬਹੁਤ ਵਧੀਆ", "ਵਧੀਆ", "ਜ਼ਰੂਰ", "ਬਿਲਕੁਲ", "ਸਮਝ ਗਿਆ", "ਸਮਝ ਗਈ", "ਬਹੁਤ ਖੁਸ਼ੀ ਹੋਈ", "ਖੁਸ਼ੀ ਹੋਈ"),
    "gu-IN": ("ખૂબ સરસ", "સરસ", "ચોક્કસ", "ચોક્કસપણે", "સમજાયું", "સમજી ગયો", "સમજી ગઈ", "ખૂબ આનંદ થયો", "આનંદ થયો"),
    "or-IN": ("ବହୁତ ଭଲ", "ନିଶ୍ଚୟ", "ନିଶ୍ଚିତ ଭାବରେ", "ବୁଝିଲି", "ବହୁତ ଖୁସି ଲାଗିଲା", "ଖୁସି ଲାଗିଲା"),
    "ta-IN": (
        "சரிங்க", "ரொம்ப சந்தோஷம்", "சந்தோஷம்", "மிக்க மகிழ்ச்சி", "மகிழ்ச்சி", "புரியுது", "புரிஞ்சுது",
        "புரிகிறது", "புரிந்தது", "அருமை", "ரொம்ப நல்லது", "நல்லது", "சூப்பர்", "நிச்சயமா", "நிச்சயமாக",
        "கண்டிப்பா", "கண்டிப்பாக",
    ),
    "te-IN": (
        "సరేనండి", "చాలా సంతోషం", "సంతోషం", "అర్థమైంది", "అర్థం అయింది", "అద్భుతం", "చాలా బాగుంది",
        "బాగుంది", "తప్పకుండా", "ఖచ్చితంగా", "సూపర్",
    ),
    "kn-IN": ("ತುಂಬಾ ಸಂತೋಷ", "ಸಂತೋಷ", "ಅರ್ಥ ಆಯ್ತು", "ಅರ್ಥವಾಯಿತು", "ಖಂಡಿತ", "ಖಂಡಿತವಾಗಿ", "ಅದ್ಭುತ", "ತುಂಬಾ ಒಳ್ಳೆಯದು", "ಸೂಪರ್"),
    "ml-IN": ("വളരെ സന്തോഷം", "സന്തോഷം", "മനസ്സിലായി", "തീർച്ചയായും", "കൊള്ളാം", "വളരെ നല്ലത്", "ഗംഭീരം"),
}

# A bare "okay" opening a sentence ("சரி, ...", "Okay, ..."). Taken out when it stands alone; agents do
# say "ஓகே சார்" or "ठीक है सर", so that stays, but not at the start of two replies in a row.
BARE_ACKS: dict[str, tuple[str, ...]] = {
    "en-IN": ("Okay", "OK", "Sure", "Alright", "All right"),
    "hi-IN": ("ठीक है", "अच्छा", "ओके"),
    "mr-IN": ("ठीक आहे", "बरं", "ओके"),
    "bn-IN": ("ঠিক আছে", "আচ্ছা", "ওকে"),
    "pa-IN": ("ਠੀਕ ਹੈ", "ਅੱਛਾ", "ਓਕੇ"),
    "gu-IN": ("ઠીક છે", "સારું", "ઓકે"),
    "or-IN": ("ଠିକ ଅଛି", "ଠିକ୍ ଅଛି", "ଆଚ୍ଛା", "ଓକେ"),
    "ta-IN": ("சரி", "ஓகே", "ஓக்கே"),
    "te-IN": ("సరే", "ఓకే"),
    "kn-IN": ("ಸರಿ", "ಓಕೆ"),
    "ml-IN": ("ശരി", "ഓക്കെ", "ഓക്കേ"),
}

# Written words people don't use on a phone call, and the English word agents say instead
# (language_style "everyday").
SAY_INSTEAD: dict[str, tuple[tuple[str, str], ...]] = {
    "hi-IN": (("जानकारी", "details"), ("पुष्टि", "confirm"), ("उपलब्ध", "available"), ("भुगतान", "payment"),
              ("शुल्क", "charges"), ("आरक्षण", "booking"), ("सहायता", "help"), ("छूट", "discount")),
    "mr-IN": (("माहिती", "details"), ("पुष्टी", "confirm"), ("उपलब्ध", "available"), ("शुल्क", "charges"),
              ("आरक्षण", "booking"), ("सवलत", "discount")),
    "bn-IN": (("তথ্য", "details"), ("নিশ্চিত করা", "confirm"), ("উপলব্ধ", "available"), ("অর্থপ্রদান", "payment"),
              ("সংরক্ষণ", "booking"), ("ছাড়", "discount")),
    "pa-IN": (("ਜਾਣਕਾਰੀ", "details"), ("ਪੁਸ਼ਟੀ", "confirm"), ("ਉਪਲਬਧ", "available"), ("ਭੁਗਤਾਨ", "payment"),
              ("ਛੋਟ", "discount")),
    "gu-IN": (("માહિતી", "details"), ("પુષ્ટિ", "confirm"), ("ઉપલબ્ધ", "available"), ("ચુકવણી", "payment"),
              ("આરક્ષણ", "booking"), ("છૂટ", "discount")),
    "or-IN": (("ସୂଚନା", "details"), ("ନିଶ୍ଚିତ କରିବା", "confirm"), ("ଉପଲବ୍ଧ", "available"), ("ଦେୟ", "payment"),
              ("ସଂରକ୍ଷଣ", "booking")),
    "ta-IN": (("ஆர்வம் காட்டினீங்க", "enquiry பண்ணிருந்தீங்க"), ("தகவல்", "details"), ("உறுதிப்படுத்து", "confirm"),
              ("முன்பதிவு", "booking"), ("கட்டணம்", "charges / payment"), ("கிடைக்கும்", "available"),
              ("அறை", "room"), ("தள்ளுபடி", "discount")),
    "te-IN": (("సమాచారం", "details"), ("నిర్ధారించు", "confirm"), ("అందుబాటులో", "available"), ("చెల్లింపు", "payment"),
              ("రుసుము", "charges"), ("గది", "room"), ("రాయితీ", "discount")),
    "kn-IN": (("ಮಾಹಿತಿ", "details"), ("ಖಚಿತಪಡಿಸು", "confirm"), ("ಲಭ್ಯವಿದೆ", "available"), ("ಪಾವತಿ", "payment"),
              ("ಶುಲ್ಕ", "charges"), ("ಕೊಠಡಿ", "room"), ("ರಿಯಾಯಿತಿ", "discount")),
    "ml-IN": (("വിവരങ്ങൾ", "details"), ("സ്ഥിരീകരിക്കുക", "confirm"), ("ലഭ്യമാണ്", "available"), ("പണമടയ്ക്കൽ", "payment"),
              ("മുറി", "room"), ("ഇളവ്", "discount")),
}

# Short examples of a real agent on a call, without any business's facts (no prices, dates or names, so
# the model can't repeat them as this business's). The first ones matter most: agents with many
# languages show only the first two for their other languages.
EXAMPLES: dict[str, tuple[str, ...]] = {
    "en-IN": (
        "Caller: 'I'm free tomorrow.' You: 'Tomorrow works {sir}. Would morning or evening suit you?'",
        "'You had enquired about a booking {sir}, so I'm calling about that. Is this a good time to talk for two minutes?'",
        "'Shall I confirm the booking {sir}?'",
        "'Is there anything else I can help you with {sir}?'",
    ),
    "hi-IN": (
        "Caller: 'कल मैं free हूँ।' You: 'कल ठीक है {sir}। Morning convenient रहेगा या evening?'",
        "'आपने booking के लिए enquiry की थी {sir}, उसी के लिए call किया है। अभी दो मिनट बात हो सकती है?'",
        "'Booking confirm कर दूँ {sir}?'",
        "'और कोई doubt है {sir}?'",
    ),
    "mr-IN": (
        "Caller: 'उद्या मी free आहे.' You: 'उद्या चालेल {sir}. Morning convenient आहे की evening?'",
        "'तुम्ही booking साठी enquiry केली होती {sir}, त्यासाठीच call केला आहे. आत्ता दोन मिनिटं बोलता येईल का?'",
        "'Booking confirm करू का {sir}?'",
        "'अजून काही doubt आहे का {sir}?'",
    ),
    "bn-IN": (
        "Caller: 'কাল আমি free আছি।' You: 'কাল ঠিক আছে {sir}। Morning convenient হবে, না evening?'",
        "'আপনি booking নিয়ে enquiry করেছিলেন {sir}, সেই জন্যই call করলাম। এখন দু মিনিট কথা বলা যাবে?'",
        "'Booking confirm করে দেব {sir}?'",
        "'আর কোনো doubt আছে {sir}?'",
    ),
    "pa-IN": (
        "Caller: 'ਕੱਲ੍ਹ ਮੈਂ free ਹਾਂ।' You: 'ਕੱਲ੍ਹ ਠੀਕ ਹੈ {sir}। Morning convenient ਰਹੇਗੀ ਜਾਂ evening?'",
        "'ਤੁਸੀਂ booking ਲਈ enquiry ਕੀਤੀ ਸੀ {sir}, ਇਸੇ ਲਈ call ਕੀਤਾ ਹੈ। ਹੁਣ ਦੋ ਮਿੰਟ ਗੱਲ ਹੋ ਸਕਦੀ ਹੈ?'",
        "'Booking confirm ਕਰ ਦਿਆਂ {sir}?'",
        "'ਹੋਰ ਕੋਈ doubt ਹੈ {sir}?'",
    ),
    "gu-IN": (
        "Caller: 'કાલે હું free છું.' You: 'કાલે ચાલશે {sir}. Morning convenient રહેશે કે evening?'",
        "'તમે booking માટે enquiry કરી હતી {sir}, એટલે જ call કર્યો છે. અત્યારે બે મિનિટ વાત થઈ શકે?'",
        "'Booking confirm કરી દઉં {sir}?'",
        "'બીજો કોઈ doubt છે {sir}?'",
    ),
    "or-IN": (
        "Caller: 'କାଲି ମୁଁ free ଅଛି।' You: 'କାଲି ଠିକ ଅଛି {sir}। Morning convenient ହେବ ନା evening?'",
        "'ଆପଣ booking ପାଇଁ enquiry କରିଥିଲେ {sir}, ସେଥିପାଇଁ call କଲି। ଏବେ ଦୁଇ ମିନିଟ୍ କଥା ହୋଇପାରିବ କି?'",
        "'Booking confirm କରିଦେବି କି {sir}?'",
        "'ଆଉ କିଛି doubt ଅଛି କି {sir}?'",
    ),
    "ta-IN": (
        "Caller: 'நாளைக்கு நான் free-ஆ இருப்பேன்.' You: 'நாளைக்கு ஓகே {sir}. Morning-ஆ evening-ஆ, எது convenient?'",
        "'நீங்க booking பத்தி enquiry பண்ணிருந்தீங்க {sir}, அதுக்காக தான் call பண்ணேன். இப்போ ரெண்டு நிமிஷம் பேசலாமா?'",
        "'Booking confirm பண்ணட்டுமா {sir}?'",
        "'வேற ஏதாவது doubt இருக்கா {sir}?'",
    ),
    "te-IN": (
        "Caller: 'రేపు నేను free గా ఉంటాను.' You: 'రేపు ఓకే {sir}. Morning convenient ఆ, evening ఆ?'",
        "'మీరు booking గురించి enquiry చేశారు {sir}, అందుకే call చేశాను. ఇప్పుడు రెండు నిమిషాలు మాట్లాడొచ్చా?'",
        "'Booking confirm చేయమంటారా {sir}?'",
        "'ఇంకా ఏమైనా doubt ఉందా {sir}?'",
    ),
    "kn-IN": (
        "Caller: 'ನಾಳೆ ನಾನು free ಇದೀನಿ.' You: 'ನಾಳೆ ಓಕೆ {sir}. Morning convenient ಆ, evening ಆ?'",
        "'ನೀವು booking ಬಗ್ಗೆ enquiry ಮಾಡಿದ್ರಿ {sir}, ಅದಕ್ಕೆ call ಮಾಡಿದೀನಿ. ಈಗ ಎರಡು ನಿಮಿಷ ಮಾತಾಡಬಹುದಾ?'",
        "'Booking confirm ಮಾಡ್ಲಾ {sir}?'",
        "'ಇನ್ನೇನಾದ್ರೂ doubt ಇದೆಯಾ {sir}?'",
    ),
    "ml-IN": (
        "Caller: 'നാളെ ഞാൻ free ആണ്.' You: 'നാളെ ഓക്കെ {sir}. Morning ആണോ evening ആണോ convenient?'",
        "'Booking-നെ കുറിച്ച് enquiry ചെയ്തിരുന്നല്ലോ {sir}, അതിനാണ് call ചെയ്തത്. ഇപ്പോ രണ്ട് മിനിറ്റ് സംസാരിക്കാമോ?'",
        "'Booking confirm ചെയ്യട്ടെ {sir}?'",
        "'വേറെ എന്തെങ്കിലും doubt ഉണ്ടോ {sir}?'",
    ),
}


def honorific(code: str) -> str:
    """The word for "sir" in this language."""
    return HONORIFICS.get(code, HONORIFICS[ENGLISH])[0]


# Every language's word for sir (0) and madam (1), and the English spellings agents mix in.
_HONORIFIC_WORDS: dict[str, int] = {
    **{word.casefold(): i for pair in HONORIFICS.values() for i, word in enumerate(pair)},
    **{word: 1 for word in ("madam", "mam", "maam", "ma’am", "मैम")},
}
# Punctuation around a word: "சார்," "Madam?" "(sir)".
EDGES = ",.!?।॥;:…\"'“”‘’()[]"


def honorific_gender(token: str) -> int | None:
    """0 if this word (punctuation around it aside) is sir in any language, 1 if madam, else None.
    Whole words only: "சார்ந்த" ("related") or "सरकार" isn't sir. Not "ji": it says nothing about whether
    the caller is a man or a woman."""
    return _HONORIFIC_WORDS.get(token.strip(EDGES).casefold())


def honorific_used(messages: list | None) -> int | None:
    """Whether the agent has been calling the caller sir (0) or madam (1): the last one in its latest reply
    that has one, in any language. None if it hasn't used either. On a test call the model called Mukilan
    "சார்" for two replies, then "மேடம்"; the reply note now tells it to keep to the one it chose.
    The greeting (before the caller's first words) doesn't count: it is the client's fixed text, which
    may say "சார்" to every caller."""
    messages = list(messages or [])
    first_caller = next((i for i, m in enumerate(messages) if isinstance(m, dict) and m.get("role") == "user"), len(messages))
    for message in reversed(messages[first_caller:]):
        if not isinstance(message, dict) or message.get("role") != "assistant":
            continue
        content = message.get("content")
        if not isinstance(content, str):
            continue
        found = None
        for token in content.split():
            gender = honorific_gender(token)
            if gender is not None:
                found = gender
        if found is not None:
            return found
    return None


def examples(code: str, *, with_honorific: bool = True, count: int | None = None) -> list[str]:
    """The language's examples, with "{sir}" as its word for sir, or taken out."""
    word = honorific(code)
    lines = EXAMPLES.get(code, ())[:count]
    return [line.replace("{sir}", word) if with_honorific else line.replace(" {sir}", "") for line in lines]


def avoid_list(code: str, limit: int | None = None) -> str:
    """The language's filler phrases, quoted, for the prompt (the first `limit`, and the bare okays)."""
    return ", ".join(f"'{p}'" for p in (*AI_FILLERS.get(code, ())[:limit], *_bare_for_prompt(code)))


def _bare_for_prompt(code: str) -> tuple[str, ...]:
    # The bare "okay" words, as said on their own: "சரி," but not "சரி சார்".
    return tuple(f"{p}," for p in BARE_ACKS.get(code, ())[:2])


def say_instead(code: str, limit: int | None = None) -> str:
    """'details' not 'தகவல்', ... for the prompt ("" if none)."""
    return ", ".join(f"'{english}' not '{formal}'" for formal, english in SAY_INSTEAD.get(code, ())[:limit])
