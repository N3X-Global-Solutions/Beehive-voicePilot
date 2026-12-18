"""The word right after a number, in English: "2 இரவு" is said "two nights", not "two" in English and
"இரவு" in Tamil.

With numbers spoken in English (AgentConfig.number_language "english"), the system prompt asks the AI
model to write the word that a number counts in English too ("2 nights", "3 rooms"). This is the safety
net for when it doesn't: common counting words (night, day, week, month, year, hour, minute, people,
room, times) written in an Indian language right after a number become English before the voice reads
them. A case ending is kept after a hyphen, the way English words are written in these languages
("1 இரவுக்கு" -> "1 night-க்கு").

Only exact forms listed here change, so an unknown word is left as written. Words that also mean a
clock time are left out ("2 மணிக்கு" and "2 గంటలకు" are "at 2 o'clock"), and so is a calendar year
("2024 ஆண்டு").
"""

import re

# English: singular, plural.
_ENGLISH = {
    "night": ("night", "nights"),
    "day": ("day", "days"),
    "week": ("week", "weeks"),
    "month": ("month", "months"),
    "year": ("year", "years"),
    "hour": ("hour", "hours"),
    "minute": ("minute", "minutes"),
    "person": ("person", "people"),
    "room": ("room", "rooms"),
    "time": ("time", "times"),
}

# Forms in each script, after a number. "form=ending" keeps the case ending after a hyphen; "_" joins a
# two-word form ("மணி_நேரம்", hours).
_FORMS = {
    "night": """
        रात रातें रातों रात्रि रात्री रात्र रात्रीं रात्रींसाठी=साठी नाइट नाइट्स
        இரவு இரவுகள் இரவுக்கு=க்கு இரவுகளுக்கு=க்கு நைட் நைட்டு நைட்டுக்கு=க்கு நைட்ஸ்
        రాత్రి రాత్రులు రాత్రికి=కి రాత్రులకు=కు నైట్ నైట్స్ నైట్లు
        ರಾತ್ರಿ ರಾತ್ರಿಗಳು ರಾತ್ರಿಗೆ=ಗೆ ರಾತ್ರಿಗಳಿಗೆ=ಗೆ ನೈಟ್
        രാത്രി രാത്രികൾ രാത്രിക്ക്=ക്ക് നൈറ്റ്
        রাত রাতের=এর রাত্রি নাইট
        રાત રાતો રાત્રિ નાઈટ
        ਰਾਤ ਰਾਤਾਂ
        ରାତି ରାତିର=ର
    """,
    "day": """
        दिन दिनों दिवस दिवसांसाठी=साठी दिवसांत=त
        நாள் நாட்கள் நாளுக்கு=க்கு நாட்களுக்கு=க்கு நாட்களில்=ல நாளில்=ல தினம் தினங்கள் தினங்களுக்கு=க்கு
        రోజు రోజులు రోజుకు=కు రోజులకు=కు రోజుల్లో=లో
        ದಿನ ದಿನಗಳು ದಿನಕ್ಕೆ=ಕ್ಕೆ ದಿನಗಳಿಗೆ=ಗೆ ದಿನಗಳಲ್ಲಿ=ಲ್ಲಿ ದಿನದಲ್ಲಿ=ಲ್ಲಿ
        ദിവസം ദിവസങ്ങൾ ദിവസത്തേക്ക്=ക്ക് ദിവസങ്ങളിൽ=ൽ
        দিন দিনের=এর দিনে=এ
        દિવસ દિવસો દિવસમાં=માં
        ਦਿਨ ਦਿਨਾਂ
        ଦିନ ଦିନର=ର ଦିନରେ=ରେ
    """,
    "week": """
        हफ्ते हफ़्ते हफ्ता हफ़्ता हफ्तों हफ़्तों सप्ताह सप्ताहों आठवडे आठवडा आठवड्यांसाठी=साठी
        வாரம் வாரங்கள் வாரத்துக்கு=க்கு வாரங்களுக்கு=க்கு வாரத்தில்=ல
        వారం వారాలు వారానికి=కి వారాలకు=కు
        ವಾರ ವಾರಗಳು ವಾರಕ್ಕೆ=ಕ್ಕೆ ವಾರಗಳಲ್ಲಿ=ಲ್ಲಿ
        ആഴ്ച ആഴ്ചകൾ
        সপ্তাহ সপ্তাহের=এর সপ্তাহে=এ
        અઠવાડિયું અઠવાડિયા અઠવાડિયામાં=માં
        ਹਫ਼ਤਾ ਹਫ਼ਤੇ ਹਫ਼ਤਿਆਂ ਹਫਤਾ ਹਫਤੇ ਹਫਤਿਆਂ
        ସପ୍ତାହ ସପ୍ତାହର=ର
    """,
    "month": """
        महीने महीना महीनों महिने महिना महिन्यांसाठी=साठी
        மாதம் மாதங்கள் மாதத்துக்கு=க்கு மாதங்களுக்கு=க்கு மாதத்தில்=ல மாசம் மாசத்துக்கு=க்கு
        నెల నెలలు నెలకు=కు నెలలకు=కు నెలల్లో=లో
        ತಿಂಗಳು ತಿಂಗಳುಗಳು ತಿಂಗಳಿಗೆ=ಗೆ ತಿಂಗಳಲ್ಲಿ=ಲ್ಲಿ
        മാസം മാസങ്ങൾ മാസത്തേക്ക്=ക്ക്
        মাস মাসের=এর মাসে=এ
        મહિનો મહિના મહિનામાં=માં
        ਮਹੀਨਾ ਮਹੀਨੇ ਮਹੀਨਿਆਂ
        ମାସ ମାସର=ର
    """,
    "year": """
        साल सालों वर्ष वर्षों वर्षे वर्षांसाठी=साठी
        வருடம் வருடங்கள் வருடத்துக்கு=க்கு வருடங்களுக்கு=க்கு வருஷம் வருஷங்கள் ஆண்டு ஆண்டுகள் ஆண்டுகளுக்கு=க்கு
        సంవత్సరం సంవత్సరాలు సంవత్సరానికి=కి సంవత్సరాలకు=కు ఏళ్ళు ఏళ్లు ఏడాది
        ವರ್ಷ ವರ್ಷಗಳು ವರ್ಷಕ್ಕೆ=ಕ್ಕೆ ವರ್ಷಗಳಿಗೆ=ಗೆ ವರ್ಷಗಳಲ್ಲಿ=ಲ್ಲಿ
        വർഷം വർഷങ്ങൾ വർഷത്തേക്ക്=ക്ക് കൊല്ലം
        বছর বছরের=এর বছরে=এ
        વર્ષ વર્ષો વર્ષમાં=માં
        ਸਾਲ ਸਾਲਾਂ
        ବର୍ଷ ବର୍ଷର=ର
    """,
    "hour": """
        घंटे घंटा घंटों तास
        மணி_நேரம் மணி_நேரத்துக்கு=க்கு மணி_நேரத்தில்=ல மணிநேரம் மணிநேரத்தில்=ல
        గంటల్లో=లో
        ಗಂಟೆಗಳು ಗಂಟೆಗಳಲ್ಲಿ=ಲ್ಲಿ
        മണിക്കൂർ മണിക്കൂറുകൾ
        ঘণ্টা ঘন্টা ঘণ্টার=এর ঘণ্টায়=এ
        કલાક કલાકમાં=માં
        ਘੰਟਾ ਘੰਟੇ ਘੰਟਿਆਂ
        ଘଣ୍ଟା ଘଣ୍ଟାର=ର
    """,
    "minute": """
        मिनट मिनटों मिनिटे मिनिट मिनिटांत=त
        நிமிடம் நிமிடங்கள் நிமிஷம் நிமிஷங்கள் நிமிடத்தில்=ல நிமிடங்களில்=ல
        నిమిషం నిమిషాలు నిమిషాల్లో=లో నిమిషాలకు=కు
        ನಿಮಿಷ ನಿಮಿಷಗಳು ನಿಮಿಷಗಳಲ್ಲಿ=ಲ್ಲಿ ನಿಮಿಷದಲ್ಲಿ=ಲ್ಲಿ
        മിനിറ്റ് മിനിറ്റുകൾ
        মিনিট মিনিটের=এর মিনিটে=এ
        મિનિટ મિનિટમાં=માં
        ਮਿੰਟ ਮਿੰਟਾਂ
        ମିନିଟ ମିନିଟ୍ ମିନିଟରେ=ରେ
    """,
    "person": """
        लोग लोगों व्यक्ति व्यक्तियों लोक व्यक्ती जण
        பேர் பேருக்கு=க்கு நபர் நபர்கள் நபருக்கு=க்கு நபர்களுக்கு=க்கு
        మంది మందికి=కి వ్యక్తులు
        ಜನ ಜನರು ಜನರಿಗೆ=ಗೆ ಜನಕ್ಕೆ=ಕ್ಕೆ
        പേർ ആളുകൾ പേർക്ക്=ക്ക്
        জন জনের=এর
        લોકો વ્યક્તિઓ
        ਲੋਕ ਲੋਕਾਂ ਜਣੇ
        ଜଣ
    """,
    "room": """
        कमरे कमरा कमरों खोल्या खोली रूम रूम्स
        அறை அறைகள் அறைக்கு=க்கு ரூம் ரூம்ஸ் ரூமுக்கு=க்கு
        గది గదులు గదికి=కి రూమ్ రూములు రూమ్స్
        ಕೋಣೆ ಕೋಣೆಗಳು ರೂಮ್
        മുറി മുറികൾ റൂം
        ঘর রুম
        રૂમ ઓરડો ઓરડા
        ਕਮਰਾ ਕਮਰੇ ਕਮਰਿਆਂ ਰੂਮ
        କୋଠରୀ ରୁମ
    """,
    "time": """
        बार वेळा
        முறை தடவை
        సార్లు సారి
        ಬಾರಿ ಸಲ
        തവണ പ്രാവശ്യം
        বার
        વાર વખત
        ਵਾਰ ਵਾਰੀ
        ଥର
    """,
}


def _table() -> dict[str, tuple[str, str]]:
    table: dict[str, tuple[str, str]] = {}
    for unit, forms in _FORMS.items():
        for form in forms.split():
            word, _, ending = form.partition("=")
            table[word.replace("_", " ")] = (unit, ending)
    return table


_TABLE = _table()
_INDIC_WORD = r"[\u0900-\u0DFF\u200c\u200d]+"
# A number, then one or two words in Indian letters (two for "மணி நேரம்").
_NUMBER_THEN_WORD = re.compile(rf"(?<![\w.,])(\d+(?:,\d+)*(?:\.\d+)?)(\s?)({_INDIC_WORD}(?:\s{_INDIC_WORD})?)")


def _replace(m: re.Match) -> str:
    number, space, words = m[1], m[2], m[3]
    first = words.split()[0]
    found, rest = (_TABLE[words], "") if words in _TABLE else (_TABLE.get(first), words[len(first) :])
    if not found:
        return m[0]
    unit, ending = found
    value = float(number.replace(",", ""))
    if unit == "year" and value.is_integer() and 1900 <= value <= 2100:
        return m[0]  # "2024 ஆண்டு": the year 2024, not 2024 years
    singular, plural = _ENGLISH[unit]
    english = singular if value == 1 else plural
    return f"{number}{space or ' '}{english}{'-' + ending if ending else ''}{rest}"


def english_units(text: str) -> str:
    """The counting word right after each number, in English: "2 இரவு" -> "2 nights"."""
    return _NUMBER_THEN_WORD.sub(_replace, text)
