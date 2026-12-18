"""The word right after a number, in English: "2 இரவு" is said "two nights", not "two" in English and
"இரவு" in Tamil.

With numbers spoken in English (AgentConfig.number_language "english"), the system prompt asks the AI
model to write the word that a number counts in English too ("2 nights", "2 adults"). This is the safety
net for when it doesn't, typically when it repeats the caller's own words ("2 பெரியவங்க"): common
counting words written in an Indian language right after a number become English before the voice reads
them. A case ending is kept after a hyphen, the way English words are written in these languages
("1 இரவுக்கு" -> "1 night-க்கு").

Only exact forms listed here change, so an unknown word is left as written. Words that also mean a
clock time are left out ("2 மணிக்கு" and "2 గంటలకు" are "at 2 o'clock"), and so is a calendar year
("2024 ஆண்டு"). A word that is also an adjective ("बड़े": adults, or big) changes only when no other
word follows it, or "and" does ("2 बड़े और 1 बच्चा"), never in "2 बड़े कमरे" (2 big rooms).

Amounts: "2 லட்சம் ரூபாய்" -> "2 lakh rupees", and after a rupee sign the rupee word goes, so the voice
doesn't say it twice ("₹500 ரூபாய்க்கு" -> "₹500-க்கு").
"""

import re
import unicodedata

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
    "adult": ("adult", "adults"),
    "child": ("child", "children"),
    "guest": ("guest", "guests"),
    "member": ("member", "members"),
    "bed": ("bed", "beds"),
    "bedroom": ("bedroom", "bedrooms"),
    "rupee": ("rupee", "rupees"),
    "thousand": ("thousand", "thousand"),
    "lakh": ("lakh", "lakh"),
    "crore": ("crore", "crore"),
    "percent": ("percent", "percent"),
    "kilometre": ("kilometre", "kilometres"),
}

# Forms in each script, after a number. "form=ending" keeps the case ending after a hyphen; "_" joins a
# two-word form ("மணி_நேரம்", hours); "!form" is also an adjective, so it changes only when no other word
# follows (see the module docstring).
_FORMS = {
    "night": """
        रात रातें रातों रात्रि रात्री रात्र रात्रीं रात्रींसाठी=साठी नाइट नाइट्स
        இரவு இரவுகள் இரவுக்கு=க்கு இரவுகளுக்கு=க்கு நைட் நைட்டு நைட்டுக்கு=க்கு நைட்ஸ் ராத்திரி ராத்திரிக்கு=க்கு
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
        लोग लोगों व्यक्ति व्यक्तियों लोक व्यक्ती जण जने
        பேர் பேரு பேருக்கு=க்கு நபர் நபர்கள் நபருக்கு=க்கு நபர்களுக்கு=க்கு ஆட்கள் ஆளுங்க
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
    "adult": """
        वयस्क वयस्कों बालिग बालिगों एडल्ट एडल्ट्स बड़ों बड़े_लोग !बड़े प्रौढ प्रौढांसाठी=साठी मोठी_माणसं मोठी_माणसे !मोठे
        பெரியவர் பெரியவர்கள் பெரியவங்க பெரியவங்களுக்கு=க்கு பெரியவர்களுக்கு=க்கு பெரியோர் அடல்ட் அடல்ட்ஸ்
        పెద్దలు పెద్దవాళ్ళు పెద్దవాళ్లు పెద్దవారు పెద్దలకు=కు పెద్దవాళ్ళకి=కి పెద్దవాళ్లకి=కి అడల్ట్ అడల్ట్స్
        ವಯಸ್ಕರು ದೊಡ್ಡವರು ವಯಸ್ಕರಿಗೆ=ಗೆ ದೊಡ್ಡವರಿಗೆ=ಗೆ ಅಡಲ್ಟ್ಸ್
        മുതിർന്നവർ മുതിർന്നവർക്ക്=ക്ക് വലിയവർ
        প্রাপ্তবয়স্ক
        પુખ્ત પુખ્તો પુખ્ત_વયના !મોટા
        ਬਾਲਗ ਬਾਲਗਾਂ ਵੱਡਿਆਂ !ਵੱਡੇ
        ବୟସ୍କ
    """,
    "child": """
        बच्चे बच्चा बच्चों बच्ची किड्स !छोटे मुले मुलं मुलांसाठी=साठी लहान_मुले लहान_मुलं
        குழந்தை குழந்தைகள் குழந்தைங்க குழந்தைக்கு=க்கு குழந்தைகளுக்கு=க்கு குழந்தைங்களுக்கு=க்கு பிள்ளைகள் பிள்ளைங்க
        புள்ளைங்க சின்னவங்க கிட்ஸ்
        పిల్లలు పిల్ల పిల్లాడు పిల్లలకు=కు పిల్లలకి=కి చిన్నపిల్లలు కిడ్స్
        ಮಕ್ಕಳು ಮಗು ಮಕ್ಕಳಿಗೆ=ಗೆ ಮಗುವಿಗೆ=ಗೆ ಕಿಡ್ಸ್
        കുട്ടികൾ കുട്ടി കുട്ടികൾക്ക്=ക്ക് കുട്ടിക്ക്=ക്ക്
        বাচ্চা বাচ্চারা শিশু ছেলেমেয়ে
        બાળકો બાળક છોકરાં
        ਬੱਚੇ ਬੱਚਾ ਬੱਚਿਆਂ !ਛੋਟੇ
        ପିଲା ପିଲାମାନେ ଶିଶୁ
    """,
    "guest": """
        मेहमान मेहमानों अतिथि अतिथियों गेस्ट गेस्ट्स पाहुणे पाहुण्यांसाठी=साठी
        விருந்தினர் விருந்தினர்கள் விருந்தினர்களுக்கு=க்கு விருந்தாளிகள் விருந்தாளிங்க கெஸ்ட் கெஸ்ட்ஸ்
        అతిథులు అతిథి అతిథులకు=కు గెస్ట్ గెస్ట్స్ గెస్టులు
        ಅತಿಥಿಗಳು ಅತಿಥಿ ಅತಿಥಿಗಳಿಗೆ=ಗೆ ಗೆಸ್ಟ್ ಗೆಸ್ಟ್ಸ್
        അതിഥികൾ അതിഥി ഗസ്റ്റ് ഗസ്റ്റുകൾ
        অতিথি গেস্ট
        મહેમાન મહેમાનો ગેસ્ટ
        ਮਹਿਮਾਨ ਮਹਿਮਾਨਾਂ
        ଅତିଥି
    """,
    "member": """
        सदस्य सदस्यों मेंबर मेंबर्स मेम्बर मेम्बर्स
        உறுப்பினர் உறுப்பினர்கள் மெம்பர் மெம்பர்ஸ்
        సభ్యులు సభ్యుడు మెంబర్ మెంబర్స్ మెంబర్లు
        ಸದಸ್ಯರು ಸದಸ್ಯ ಮೆಂಬರ್
        അംഗങ്ങൾ അംഗം മെമ്പർ മെമ്പർമാർ
        সদস্য মেম্বার
        સભ્યો સભ્ય મેમ્બર
        ਮੈਂਬਰ ਮੈਂਬਰਾਂ
        ସଦସ୍ୟ
    """,
    "bed": """
        बेड बेड्स बिस्तर
        பெட் பெட்ஸ் படுக்கை படுக்கைகள்
        బెడ్ బెడ్స్ బెడ్లు పడకలు మంచాలు
        ಬೆಡ್ ಬೆಡ್ಸ್ ಹಾಸಿಗೆ ಹಾಸಿಗೆಗಳು
        ബെഡ് ബെഡുകൾ കിടക്ക കിടക്കകൾ
        বেড বিছানা
        બેડ પલંગ
        ਬੈੱਡ ਬੈਡ
        ବେଡ୍ ବେଡ
    """,
    "bedroom": """
        बेडरूम बेड_रूम
        பெட்ரூம் பெட்_ரூம் படுக்கையறை படுக்கையறைகள்
        బెడ్రూమ్ బెడ్_రూమ్ బెడ్రూములు
        ಬೆಡ್ರೂಮ್ ಬೆಡ್_ರೂಮ್
        ബെഡ്റൂം ബെഡ്_റൂം കിടപ്പുമുറി കിടപ്പുമുറികൾ
        বেডরুম শোবার_ঘর
        બેડરૂમ બેડ_રૂમ
        ਬੈੱਡਰੂਮ
        ବେଡରୁମ
    """,
    "rupee": """
        रुपये रुपए रुपया रुपयों रूपये रूपए
        ரூபாய் ரூபாய்க்கு=க்கு ரூபாயில்=ல ரூபா ரூவா
        రూపాయలు రూపాయి రూపాయిలు రూపాయలకు=కు రూపాయల
        ರೂಪಾಯಿ ರೂಪಾಯಿಗಳು ರೂಪಾಯಿಗೆ=ಗೆ
        രൂപ രൂപയ്ക്ക്=ക്ക്
        টাকা টাকার=র রুপি
        રૂપિયા રૂપિયો
        ਰੁਪਏ ਰੁਪਈਏ ਰੁਪਿਆ
        ଟଙ୍କା ଟଙ୍କାର=ର
    """,
    "thousand": """
        हज़ार हजार
        ஆயிரம் ஆயிரத்து
        వేలు వెయ్యి వేల
        ಸಾವಿರ
        ആയിരം
        হাজার
        હજાર
        ਹਜ਼ਾਰ ਹਜਾਰ
        ହଜାର
    """,
    "lakh": """
        लाख
        லட்சம் லட்ச லட்சத்துக்கு=க்கு லட்சத்தில்=ல
        లక్ష లక్షలు లక్షల
        ಲಕ್ಷ
        ലക്ഷം
        লাখ লক্ষ
        લાખ
        ਲੱਖ
        ଲକ୍ଷ
    """,
    "crore": """
        करोड़ करोड कोटी
        கோடி
        కోటి కోట్లు కోట్ల
        ಕೋಟಿ
        കോടി
        কোটি
        કરોડ
        ਕਰੋੜ
        କୋଟି
    """,
    "percent": """
        प्रतिशत फीसदी फ़ीसदी टक्के टक्का पर्सेंट परसेंट
        சதவீதம் சதவிகிதம் சதவீத பர்சென்ட் பெர்சென்ட்
        శాతం పర్సెంట్
        ಶೇಕಡಾ ಶೇಕಡ ಪರ್ಸೆಂಟ್
        ശതമാനം
        শতাংশ পার্সেন্ট
        ટકા
        ਪ੍ਰਤੀਸ਼ਤ ਫ਼ੀਸਦੀ ਫੀਸਦੀ
        ପ୍ରତିଶତ
    """,
    "kilometre": """
        किलोमीटर
        கிலோமீட்டர் கிலோமீட்டர்கள் கிலோமீட்டருக்கு=க்கு
        కిలోమీటర్లు కిలోమీటర్ కిలోమీటర్ల
        ಕಿಲೋಮೀಟರ್
        കിലോമീറ്റർ
        কিলোমিটার
        કિલોમીટર
        ਕਿਲੋਮੀਟਰ
        କିଲୋମିଟର
    """,
}


def _nfc(text: str) -> str:
    # "करोड़" and "हज़ार" are written with the nukta as one letter or as two: compare them one way.
    return unicodedata.normalize("NFC", text)


def _table() -> dict[str, tuple[str, str, bool]]:
    """form -> (unit, case ending, whether it is also an adjective)."""
    table: dict[str, tuple[str, str, bool]] = {}
    for unit, forms in _FORMS.items():
        for form in forms.split():
            word, _, ending = form.partition("=")
            table[_nfc(word.lstrip("!").replace("_", " "))] = (unit, ending, word.startswith("!"))
    return table


_TABLE = _table()
# Letters of the Indian scripts, without the danda (। and ॥, the full stop of Hindi and Bengali).
_INDIC_WORD = r"[\u0900-\u0963\u0966-\u0DFF\u200c\u200d]+"
# A number, then one or two words in Indian letters (two for "மணி நேரம்").
_NUMBER_THEN_WORD = re.compile(rf"(?<![\w.,])(\d+(?:,\d+)*(?:\.\d+)?)(\s?)({_INDIC_WORD}(?:\s{_INDIC_WORD})?)")
_NEXT_WORD = re.compile(rf"\s*({_INDIC_WORD}|[^\W\d_]+)")
_AND = {_nfc(w) for w in "और व आणि மற்றும் మరియు ಮತ್ತು എന്നിവ এবং અને ਅਤੇ ଏବଂ".split()}
_MULTIPLIERS = {"thousand", "lakh", "crore"}
_RUPEE_SIGN_BEFORE = re.compile(r"(?:₹|\bRs\.?|\bINR)\s?$", re.IGNORECASE)


def _english(unit: str, value: float) -> str:
    singular, plural = _ENGLISH[unit]
    return singular if value == 1 else plural


def _replace(m: re.Match) -> str:
    number, space, words = m[1], m[2], _nfc(m[3])
    first = words.split()[0]
    found, rest = (_TABLE[words], "") if words in _TABLE else (_TABLE.get(first), words[len(first) :])
    if not found:
        return m[0]
    unit, ending, adjective = found
    if adjective and (after := _NEXT_WORD.match(rest + m.string[m.end() :])) and after[1] not in _AND:
        return m[0]  # "2 बड़े कमरे": 2 big rooms, not adults
    value = float(number.replace(",", ""))
    if unit == "year" and value.is_integer() and 1900 <= value <= 2100:
        return m[0]  # "2024 ஆண்டு": the year 2024, not 2024 years
    english = _english(unit, value)
    rupee_sign = bool(_RUPEE_SIGN_BEFORE.search(m.string, 0, m.start()))
    if unit in _MULTIPLIERS and not ending and (nxt := _NEXT_WORD.match(rest)):
        then = _TABLE.get(_nfc(nxt[1]))
        if then and then[0] == "rupee":  # "2 லட்சம் ரூபாய்" -> "2 lakh rupees"
            english += "" if rupee_sign else " rupees"
            ending, rest = then[1], rest[nxt.end() :]
    elif unit == "rupee" and rupee_sign:
        english = ""  # "₹500 ரூபாய்க்கு" -> "₹500-க்கு": the voice reads ₹500 as "five hundred rupees"
    spoken = f"{space or ' '}{english}" if english else ""
    return f"{number}{spoken}{'-' + ending if ending else ''}{rest}"


def english_units(text: str) -> str:
    """The counting word right after each number, in English: "2 இரவு" -> "2 nights"."""
    return _NUMBER_THEN_WORD.sub(_replace, text)
