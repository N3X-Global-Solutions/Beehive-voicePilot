"""Following the caller's language: which language the agent replies in, decided turn by turn in code.

The AI model isn't left to work this out from a general rule: on real calls it drifted back to the
agent's main language ("Talk in English" answered in Tamil, and "from now on I'll speak English"
promised in Hindi). LanguageTracker.observe() reads each caller turn and decides:

1. An explicit request ("talk in English", "தமிழ்ல பேசுங்க", "हिंदी में बोलिए") switches at once
   and sticks: the agent stays in that language until the caller asks for another one, or speaks
   another language for two clear sentences in a row.
2. A complaint about the current language ("I can't understand Hindi") leaves it, for the language
   the caller is speaking, else the main language, else English.
3. Otherwise the agent follows the language of the caller's last clear sentence: at least three
   words, mostly in one language. Short replies ("ok", "haan", "aa") and mixed speech never switch.

app.voice.language_follow applies the decision: a note on every request to the AI model saying
which language to reply in (reply_note), and the voice (and Navana's speech model) for it.
Everything here is plain text processing, so it also runs in the text chat test.
"""

import re
import unicodedata
from dataclasses import dataclass

from app.providers.catalog import LANGUAGES, SCRIPTS
from app.voice.indic_roman import key, keys_of

ENGLISH = "en-IN"

# A sentence switches the language only if it has this many words, mostly in one language.
MIN_WORDS = 3
_INDIC_SHARE = 0.6  # Indic transcripts often carry English words ("PC", "budget") in Latin letters
_LATIN_SHARE = 0.85
# After an explicit request, this many clear sentences in another language in a row switch anyway.
STICKY_TURNS = 2

# Indic scripts by Unicode block (128 code points each, from U+0900). Devanagari is Hindi or
# Marathi: see _devanagari().
_BLOCKS = ("hi-IN", "bn-IN", "pa-IN", "gu-IN", "or-IN", "ta-IN", "te-IN", "kn-IN", "ml-IN")

# Common English words: a Latin-script sentence counts as English only if enough of its words are
# here, so romanised Hindi or Tamil ("aap kaise ho", "enna vilai") doesn't switch to English.
_ENGLISH_WORDS = frozenset(
    """
    a an the i i'm im i'd i'll me my mine myself you you're your yours he he's him his she her it it's its
    we us our they them their this that these those there here what which who whom whose why how when where
    is am are was were be been being do does did done doing have has had having will would shall should can
    could may might must not no yes yeah okay ok please thanks thank sorry hello hi hey and or but if so
    because then than also just only very really too more most much many some any all every each other
    to of in on at for from with about into over under by as up down out off again
    want need like know think understand speak talk tell say said ask asked call help give take get got
    make go going come let see look find buy send check explain repeat continue switch change use
    good great fine sure right well now today tomorrow yesterday time price cost money number
    """.split()
)

# How each language is named, in English, romanised and in the scripts callers use. Folded like
# the text (_fold). Indic forms are stems, so "தமிழ" also finds "தமிழ்", "தமிழ்ல" and "தமிழில்".
_NAME_FORMS: dict[str, tuple[str, ...]] = {
    "en-IN": (
        "english", "inglish", "angrezi", "angreji", "aangilam", "angilam",
        "अंग्रेज़ी", "अंग्रेजी", "अँग्रेज़ी", "इंग्लिश", "इंग्लीश", "इंग्रजी",
        "ஆங்கில", "இங்கிலீஷ", "இங்கிலிஷ", "இங்கிலீஸ", "இங்லீஷ",
        "ఇంగ్లీష", "ఇంగ్లిష", "ఆంగ్ల", "ಇಂಗ್ಲೀಷ", "ಇಂಗ್ಲಿಷ", "ಆಂಗ್ಲ",
        "ഇംഗ്ലീഷ", "ഇംഗ്ലിഷ", "ആംഗല", "ইংরেজি", "ইংলিশ",
        "અંગ્રેજી", "ઇંગ્લિશ", "ઈંગ્લિશ", "ਅੰਗਰੇਜ਼ੀ", "ਇੰਗਲਿਸ਼", "ଇଂରାଜୀ", "ଇଂଲିଶ",
    ),
    "hi-IN": (
        "hindi", "hindhi", "हिंदी", "हिन्दी", "ஹிந்தி", "இந்தி", "హిందీ", "ಹಿಂದಿ", "ഹിന്ദി", "হিন্দি",
        "હિન્દી", "હિંદી", "ਹਿੰਦੀ", "ହିନ୍ଦୀ",
    ),
    "ta-IN": (
        "tamil", "thamizh", "tamizh", "thamil", "தமிழ", "तमिल", "తమిళ", "ತಮಿಳ", "തമിഴ", "তামিল",
        "તમિલ", "ਤਮਿਲ", "ତାମିଲ",
    ),
    "te-IN": (
        "telugu", "తెలుగు", "தெலுங்கு", "तेलुगु", "तेलगु", "ತೆಲುಗು", "തെലുങ്ക", "তেলুগু", "તેલુગુ",
        "ਤੇਲਗੂ", "ਤੇਲੁਗੂ", "ତେଲୁଗୁ",
    ),
    "kn-IN": (
        "kannada", "ಕನ್ನಡ", "கன்னட", "कन्नड़", "కన్నడ", "കന്നഡ", "কন্নড়", "કન્નડ", "ਕੰਨੜ", "କନ୍ନଡ",
    ),
    "ml-IN": (
        "malayalam", "മലയാള", "மலையாள", "मलयालम", "మలయాళ", "ಮಲಯಾಳ", "মালয়ালম", "મલયાલમ", "ਮਲਿਆਲਮ",
        "ମାଲାୟାଲମ",
    ),
    "mr-IN": (
        "marathi", "मराठी", "மராத்தி", "మరాఠీ", "ಮರಾಠಿ", "മറാഠി", "മറാത്തി", "মারাঠি", "મરાઠી", "ਮਰਾਠੀ",
        "ମରାଠୀ",
    ),
    "gu-IN": (
        "gujarati", "gujrati", "ગુજરાતી", "गुजराती", "குஜராத்தி", "గుజరాతీ", "ಗುಜರಾತಿ", "ഗുജറാത്തി",
        "গুজরাটি", "ਗੁਜਰਾਤੀ", "ଗୁଜରାଟୀ",
    ),
    "bn-IN": (
        "bengali", "bangla", "bangali", "বাংলা", "बंगाली", "बांग्ला", "வங்காள", "பெங்காலி", "బెంగాలీ",
        "ಬಂಗಾಳಿ", "ബംഗാളി", "બંગાળી", "ਬੰਗਾਲੀ", "ବଙ୍ଗଳା",
    ),
    "pa-IN": (
        "punjabi", "panjabi", "ਪੰਜਾਬੀ", "पंजाबी", "பஞ்சாபி", "పంజాబీ", "ಪಂಜಾಬಿ", "പഞ്ചാബി", "পাঞ্জাবি",
        "પંજાબી", "ପଞ୍ଜାବୀ",
    ),
    "or-IN": (
        "odia", "oriya", "ଓଡ଼ିଆ", "ओड़िया", "उड़िया", "ஒடியா", "ఒడియా", "ಒಡಿಯಾ", "ഒഡിയ", "ওড়িয়া", "ઓડિયા",
        "ਉੜੀਆ",
    ),
}
# Places and words that contain a language name but aren't a language: removed before matching.
_NOT_NAMES = (
    "tamil nadu", "tamilnadu", "தமிழ்நாடு", "தமிழ்நாட்ட", "तमिलनाडु", "తమిళనాడు", "ತಮಿಳುನಾಡು",
    "തമിഴ്നാട", "bangladesh", "বাংলাদেশ", "बांग्लादेश", "இந்திய",
)
# A native-script name may carry a case ending ("தமிழ்ல", "తెలుగులో", "ಕನ್ನಡದಲ್ಲಿ"); anything longer
# is another word that starts the same way (a person's name such as "தமிழ்செல்வன்").
_MAX_SUFFIX = 6

# Words that make a mention of a language a request for it.
_CUE_WORDS = frozenset(
    """
    speak speaking spoke talk talking reply replying respond answer continue switch change say tell
    explain use prefer please only better fine ok okay understand know
    bolo boliye bolie bol bolna bolenge baat pesu pesunga pesungal pesungo pesalama pesuveengala pesa
    sollunga matladu matladandi maatladu mathadi maatadi samsarikku samsarikkamo parayu bolun bola
    kotha katha
    """.split()
)
_CUE_BEFORE_NAME = frozenset({"in", "into", "to"})
_CUE_AFTER_NAME = frozenset(
    {"la", "le", "lo", "me", "mein", "mai", "mey", "lae", "leye", "layae", "dalli", "alli", "il", "ile", "ilae", "में", "मे", "ਵਿੱਚ", "ਵਿਚ"}
)
_CUE_STEMS = (
    "बोल", "बात", "जवाब", "मध्ये", "ठीक", "பேச", "சொல்", "பதில்", "சரி", "ஓகே", "మాట్లాడ", "చెప్ప",
    "ಮಾತನಾಡ", "ಮಾತಾಡ", "ಹೇಳ", "സംസാര", "പറയ", "બોલ", "વાત", "বল", "কথা", "ਬੋਲ", "ਗੱਲ", "କୁହ", "କଥା",
)

# Negations. English ones negate the language named after them ("couldn't understand ... Hindi",
# "instead of Hindi"), else the one before ("Hindi is not ok"). Indic ones follow what they negate
# ("हिंदी में मत बोलो", "இங்கிலீஷ் தெரியாது"), so they negate the language named before them.
_NEGATIONS_EN = frozenset(
    """
    not no don't dont can't cant cannot couldn't couldnt won't wont isn't isnt doesn't doesnt didn't didnt
    never stop instead except rather without unable nor
    """.split()
)
# Whole words (romanised, and short native ones that begin other words, like "मत" in "मतलब")...
_NEGATION_WORDS_INDIC = (
    "nahi", "nahin", "nai", "mat", "illa", "illai", "venda", "vendam", "venam", "theriyadhu", "theriyathu",
    "theriyala", "puriyala", "puriyalai", "ledu", "vaddu", "radu", "beda", "gottilla", "nako", "naka",
    "नहीं", "नही", "मत", "नाही", "नको", "नका", "নেই", "নয়", "નથી", "નહીં", "નહિ", "ਨਹੀਂ", "ਨਹੀ", "ਮਤ",
    "ନାହିଁ", "ନୁହେଁ",
)
# ...and parts of words: Dravidian languages fuse the negation into the verb ("புரியவில்லை",
# "മനസ്സിലാകുന്നില്ല").
_NEGATION_PARTS = (
    "இல்ல", "வில்ல", "வேண்டா", "வேணா", "தெரியா", "தெரியல", "புரியல", "புரியா", "లేదు", "వద్దు", "రాదు",
    "తెలియదు", "కాదు", "ಇಲ್ಲ", "ಬೇಡ", "ಬರಲ್ಲ", "ಆಗಲ್ಲ", "ಗೊತ್ತಿಲ್ಲ", "ഇല്ല", "ില്ല", "വേണ്ട",
)

# ---------------------------------------------------------------- words that tell languages apart
# Compared through indic_roman.key(), so each list also finds its words in any Indian script:
# "baat", "बात" and "ಬಾತ್" are one word. The lists leave out words that are also English ("to", "me",
# "main", "do", "par", "chai"), so plain English never reads as an Indian language.
_COMMON_ROMAN: dict[str, str] = {
    "hi-IN": """
        aap aapka aapki aapke aapko apna apni apne kya kaise kaisa kaisi kaun kahan kahaan kab kyun kyon kyu
        kitna kitne kitni mujhe mujhko mera meri mere humko hamara hamare hame tum tumko tumhara yeh woh voh
        hai hain hoon tha thi nahi nahin batao bataiye bataye bolo boliye chahiye chahie chahta chahte
        chahti karna karo kariye karenge karunga raha rahi rahe sakta sakte sakti mein ka ki ke ko se aur
        lekin magar bhi sirf abhi aaj paisa paise rupaye baat dikhao dikhaiye lena dena wala wali wale kuch
        sab bahut zyada jyada theek thik matlab samajh samjha samjhe toh jaise jab tab agar phir kaha kaho
        bilkul zaroor jarur hoga hogi honge dijiye diya liya lijiye chalega
        """,
    "mr-IN": """
        mala tumhi tumhala aahe ahe ahet nahi kay kaay kasa kashi kase kuthe kevha kiti pahije havay hava
        sanga sangaa kara bola majha mazha maza majhi tumcha tumchi aamhi amhi kahi aata barobar zala jhala
        hoil udya mhanje aani
        """,
    "ta-IN": """
        enna enakku unga ungalukku ungal naan neenga avan aval avanga ivanga idhu ithu adhu athu edhu venum
        vendum venam vendam vendaam irukku iruku irukka illa illai sollunga sollu solla pannunga pannu panna
        pannalam panren ponga poga vaanga vanga eppadi epdi enga engey eppo ethana evlo evvalavu konjam romba
        nalla nallaa paarunga paaru kudunga kudu kaasu vilai rendu moonu theriyum theriyadhu theriyala
        puriyala puriyudhu pesunga pesu pesalaam kekkuren kelunga vandhu irundhu kitta dhaan thaan inga anga
        """,
    "te-IN": """
        emi emiti enti ela ekkada eppudu enduku entha nenu meeru miru naaku meeku miku idi adi ivvandi ivvu
        cheppandi cheppu kavali kaavali vaddu ledu undi unnayi unnaru unnara chesta chestanu cheyandi
        chudandi choodandi matladandi maatladandi matladu baagundi bagundi inka kuda kooda ayyindi dhara
        dabbulu okati andi garu ante kada
        """,
    "kn-IN": """
        enu yenu hege hegide yaake elli yaavaga eshtu yeshtu nanage nange nimage nimge naanu neevu nivu idu
        beku beda bedi ide ilva heli helri kodi maadi madi maadu banni hogi gottilla gotthu gottu swalpa
        tumba chennagide chennagi namma nimma illi aagutte aagalla matadi maatadi mathadi yaaru
        """,
    "ml-IN": """
        enthu entha enthaa engane evide eppol ethra enikku ningal ningalkku njan nyan ente ningalude alle
        aano aanu undu undo venda vendaa parayu parayoo tharu tharoo cheyyu nokku kittum kollam valare
        kurachu ningade avide ivide pinne ippo ipol enthanu
        """,
    "bn-IN": """
        ami amar amake amra tumi tomar tomake apni apnar apnake keno kothay kobe koto kemon ache achhe nei
        lagbe bolun korben korbo korun koro dekhan dekhi dao hobe bhalo khub ektu taka kintu ebar ekhon
        """,
    "gu-IN": """
        hun tame tamne mane maru mari tamaru tamari shu kem kyare ketla ketlu ketli chhe nathi joie joiye
        kaho aapo saru majama kevi kevu
        """,
    "pa-IN": """
        tusi tussi tuhanu mainu saanu kiven kiwen kithe kado kinna kinne haige chahida chaida chahidi dasso
        daso dasdo gal paaji veere tuhada sada vich hega hegi kuj kujh
        """,
    "or-IN": """
        mun mote mora apana apananka kana kahinki kouthi kebe kete achhi darkar kahantu kuhantu karantu
        dekhantu bhala hela heba
        """,
}
# Polite and future verb endings that mark Hindi or Punjabi in English letters ("bataiyega", "karunga").
_HINDI_ENDINGS = ("iye", "iyega", "ega", "egi", "enge", "unga", "ungi", "oge")
_NOT_HINDI_ENDINGS = frozenset({"challenge", "challenges", "revenge", "avenge", "omega", "bodega"})
# Words that say nothing about the language: "Okay thank you" mustn't move a Hindi call to English.
_FILLER_WORDS = """
    ok okay okk yes yeah yep no nope hmm hm haan han ha ji haanji achha accha acha theek thik sari seri
    sare sheri aamaa ama avunu haudu howdu ho athe thank thanks hello hi hey sir madam mam bye oh ah uh
    um umm aa yes please fine sure right alright good nice
    ओके हाँ हां जी अच्छा ठीक சரி ஆமா ஓகே సరే అవును ఓకే ಸರಿ ಹೌದು ಓಕೆ ശരി അതെ ഓക്കേ हो হ্যাঁ ঠিক আচ্ছা
    ওকে હા ઓકે ਹਾਂ ਠੀਕ ਜੀ ହଁ ଠିକ
"""
_NUMBER_WORDS = """
    one two three four five six seven eight nine ten hundred thousand lakh lakhs crore crores
    ek teen char paanch das sau hazaar hazar onnu rendu moonu aayiram okati padi
"""
# English grammar words: a Latin-letter turn without one is nouns only ("Gaming laptop price").
_ENGLISH_GRAMMAR = frozenset(
    """
    i i'm im i'd i'll you you're your he she it it's we they me my our their the a an is am are was were
    be been do does did have has had will would can could should shall may might must what which who
    where when why how this that these those there of to in on for with from about not and but or if
    please want need tell give
    """.split()
)
# English as speech recognition writes it in Indian letters ("కెన్ యు చేంజ్ టు ఇంగ్లీష్"), spelled the
# way romanize() reads it back.
_ENGLISH_SPOKEN = """
    i ai aim yu you yuar yor yur hi shi it its vi dey they mi mai yor da di dha the en an end and aar ar
    is iz em am vaj vas var ver vil vud kan ken kud shud mast vat vaat vot vich hu ven vai hau hav haav
    dis dhis dat dhat der dheyar of ov tu to too in on for fram from vith abaut abaut nat not no yes es
    yeah okay oke plij pliz please sori sorry thenks tenks thanks thenk velkam helo hello bai vant vaant
    ned nid tel giv spik speek tok taak chenj cheinj svich svitch inglish ingliish english langvej
    anderstend andarstend nau gud greit nais ples just jast oni onli only mor mach vel yas
    can change speak talk switch understand language what about
"""
# Words that ask the agent to speak a language, and negations, as English in Indian letters.
_CUE_SPOKEN = "spik speek tok taak chenj cheinj chenjing svich svitch plij pliz kan ken kud ripli rippy kantinyu"
_CUE_BEFORE_SPOKEN = "tu intu"
_NEGATIONS_SPOKEN = "nat not dont dont kant kanot nevar evar instead insted"
# "you're not switching to English" complains that the agent didn't: a request, not a refusal.
_YOU = frozenset({"you", "you're", "youre", "your", "u", "yu", "yur", "yuar"})
_ONGOING = frozenset({"speaking", "talking", "replying", "answering", "spiking", "toking"})
_ASK_WORDS = frozenset({"can", "could", "will", "would", "please", "kan", "ken", "kud", "plij", "pliz", "switch", "change", "svich", "chenj"})

# Minimum share of a turn's words for a language's word-list hits, and the cross-script rules.
_ROMAN_MIN_HITS, _ROMAN_MIN_SHARE = 2, 0.25
_ENGLISH_NATIVE_SHARE = 0.6
_CROSS_MIN_HITS, _CROSS_SHARE, _CROSS_MIN_KEY = 2, 0.4, 3

_CLAUSE_SPLIT = re.compile(r"[,.!?।॥|;:\n]+")
_TOKEN_SPLIT = re.compile(r"[\s\-–—\"“”()\[\]/]+")
_NUKTAS = dict.fromkeys(map(ord, "़়਼઼଼‌‍"))


def _fold(text: str) -> str:
    """Lowercase, NFC, without nuktas or zero-width joiners, curly apostrophes made straight: STT
    output and the name lists then match however each was typed."""
    text = unicodedata.normalize("NFC", text).lower().replace("’", "'").replace("‘", "'")
    return text.translate(_NUKTAS)


def _fold_all(forms) -> tuple[str, ...]:
    return tuple(dict.fromkeys(_fold(f) for f in forms))


_NAMES = {code: _fold_all(forms) for code, forms in _NAME_FORMS.items()}
# The English-letter names as keys, to find a name written in another language's letters.
_NAME_KEYS = {code: keys_of(f for f in forms if f.isascii()) for code, forms in _NAME_FORMS.items()}
_NOT_NAMES_FOLDED = _fold_all(_NOT_NAMES)
_CUE_STEMS_FOLDED = _fold_all(_CUE_STEMS)
_NEGATION_WORDS_INDIC_FOLDED = frozenset(_fold_all(_NEGATION_WORDS_INDIC))
_NEGATION_PARTS_FOLDED = _fold_all(_NEGATION_PARTS)
_CUE_AFTER_FOLDED = frozenset(_fold_all(_CUE_AFTER_NAME))
# The same words as keys, for words written in another language's letters.
_CUE_KEYS = keys_of([*_CUE_WORDS, *_CUE_SPOKEN.split()])
_CUE_BEFORE_KEYS = keys_of([*_CUE_BEFORE_NAME, *_CUE_BEFORE_SPOKEN.split()])
_CUE_AFTER_KEYS = keys_of(w for w in _CUE_AFTER_NAME if w.isascii())
_NEGATION_KEYS = keys_of([*_NEGATIONS_EN, *_NEGATIONS_SPOKEN.split()])
_YOU_KEYS, _ONGOING_KEYS, _ASK_KEYS = keys_of(_YOU), keys_of(_ONGOING), keys_of(_ASK_WORDS)


def _is(token: str, words: frozenset[str], keys: frozenset[str]) -> bool:
    """The word is one of `words`, or, written in Indian letters, sounds like one."""
    return token in words or (not token.isascii() and key(token) in keys)


def _script_of(ch: str) -> str | None:
    if "a" <= ch <= "z" or "A" <= ch <= "Z":
        return ENGLISH
    index = (ord(ch) - 0x0900) // 0x80
    return _BLOCKS[index] if 0 <= index < len(_BLOCKS) else None


def _words(text: str) -> list[str]:
    return [w for w in _TOKEN_SPLIT.split(_CLAUSE_SPLIT.sub(" ", _fold(text))) if any(c.isalpha() for c in w)]


def _key_sets(words: str) -> tuple[frozenset[str], frozenset[str]]:
    return keys_of(words.split()), keys_of(words.split(), voiceless=True)


_COMMON_KEYS = {code: _key_sets(words) for code, words in _COMMON_ROMAN.items()}
_KEY_OWNERS: dict[str, set[str]] = {}
for _code, (_keys, _) in _COMMON_KEYS.items():
    for _k in _keys:
        _KEY_OWNERS.setdefault(_k, set()).add(_code)
_FILLER_KEYS = keys_of(_FILLER_WORDS.split())
_NUMBER_KEYS = keys_of(_NUMBER_WORDS.split())
_ENGLISH_SPOKEN_KEYS = _key_sets(_ENGLISH_SPOKEN)


def _word_script(word: str) -> str | None:
    counts: dict[str, int] = {}
    for ch in word:
        if script := _script_of(ch):
            counts[script] = counts.get(script, 0) + 1
    return max(counts, key=counts.__getitem__) if counts else None


def _is_noise(word: str) -> bool:
    """A filler ("ok", "haan ji", "சரி"), a number or a number word: says nothing about the language."""
    if any(c.isdigit() for c in word):
        return True
    k = key(word)
    return not k or k in _FILLER_KEYS or k in _NUMBER_KEYS


def _hits(words: list[str], language: str, voiceless: bool = False, cross: bool = False) -> int:
    """How many of the words are in the language's list of common words, in any script. Across
    scripts only keys of 3+ letters count, unless only this language has the word ("aap", "hai")."""
    if language not in _COMMON_KEYS:
        return 0
    keys = _COMMON_KEYS[language][1 if voiceless else 0]
    count = 0
    for word in words:
        k = key(word, voiceless)
        if k in keys and (not cross or len(k) >= _CROSS_MIN_KEY or _KEY_OWNERS.get(key(word)) == {language}):
            count += 1
    return count


def _hindi_endings(words: list[str]) -> int:
    """Hindi/Punjabi polite and future verbs in English letters ("bataiyega", "karunga")."""
    hindi = _COMMON_KEYS["hi-IN"][0]
    return sum(
        1
        for w in words
        if len(w) >= 5 and w.isascii() and w not in _NOT_HINDI_ENDINGS and w.endswith(_HINDI_ENDINGS) and key(w) not in hindi
    )


def _hindi_or_marathi(words: list[str], stt_language: str | None, current: str, primary: str, languages: list[str]) -> str:
    """Devanagari is Hindi or Marathi: told apart by common words, else what speech recognition
    heard, else the call's or the agent's own of the two."""
    options = [c for c in ("hi-IN", "mr-IN") if c in languages] or ["hi-IN"]
    if len(options) == 1:
        return options[0]
    hindi, marathi = _hits(words, "hi-IN"), _hits(words, "mr-IN")
    if hindi != marathi:
        return "hi-IN" if hindi > marathi else "mr-IN"
    for code in (stt_language, current, primary):
        if code in options:
            return code
    return "hi-IN"


@dataclass(frozen=True)
class Heard:
    """The language of one caller turn."""

    language: str | None  # None: no letters at all, or nothing to tell
    clear: bool  # long enough and plainly one language: may switch the reply language
    reason: str = ""  # why, for the call's turn log ("words hi 2/4", "kept: filler")


def detect_language(
    text: str,
    stt_language: str | None = None,
    primary: str = ENGLISH,
    *,
    current: str | None = None,
    languages: list[str] | None = None,
) -> Heard:
    """The language a caller turn is in, read from its words: the script, common words of each
    language in any script (Hinglish, Tanglish, Hindi in Kannada letters...), and English written in
    Indian letters. Speech recognition's own label only tells Hindi from Marathi.

    languages: the ones the call can switch to (all by default); current: the call's language now."""
    current = current or primary
    languages = list(languages) if languages else list(LANGUAGES)
    words = _words(text)
    content = [w for w in words if not _is_noise(w)]
    if not content:
        return Heard(None, False, "kept: filler" if words else "kept: no words")
    counts: dict[str, int] = {}
    for word in content:
        for ch in word:
            if script := _script_of(ch):
                counts[script] = counts.get(script, 0) + 1
    latin = counts.pop(ENGLISH, 0)
    indic = sum(counts.values())
    latin_words = [w for w in content if _word_script(w) == ENGLISH]
    grammar = any(w.strip("'") in _ENGLISH_GRAMMAR for w in latin_words)
    # Indian letters, or English letters that are only nouns ("मुझे gaming laptop चाहिए").
    if indic and (indic >= latin or not grammar):
        script = max(counts, key=counts.__getitem__)
        native = [w for w in content if _word_script(w) not in (None, ENGLISH)]
        if script == "hi-IN":
            script = _hindi_or_marathi(native, stt_language, current, primary, languages)
        clear = len(content) >= MIN_WORDS and (indic / (indic + latin) >= _INDIC_SHARE or not grammar)
        return _judge_script(script, native, clear, current, languages)
    return _judge_latin(words, latin_words, grammar, len(content) >= MIN_WORDS, latin / (latin + indic), current, languages)


def _judge_script(script: str, native: list[str], clear: bool, current: str, languages: list[str]) -> Heard:
    """A turn in Indian letters: the script's language, unless the words are English or another of
    the call's languages written in this script."""
    voiceless = script == "ta-IN"  # Tamil letters don't tell g/k, d/t, b/p apart
    n = len(native)
    name = language_name(script)
    own = _hits(native, script, voiceless)
    english = sum(1 for w in native if key(w, voiceless) in _ENGLISH_SPOKEN_KEYS[1 if voiceless else 0])
    if clear and ENGLISH in languages and own == 0 and english >= 2 and english >= _ENGLISH_NATIVE_SHARE * n:
        return Heard(ENGLISH, True, f"English in {name} letters {english}/{n}")
    best, best_hits = None, 0
    for code in languages:
        if code in (ENGLISH, script) or {code, script} <= {"hi-IN", "mr-IN"}:
            continue
        if code == "hi-IN" and script == "pa-IN":
            continue  # Punjabi shares most short Hindi words: Hindi in Gurmukhi only when asked for
        hits = _hits(native, code, voiceless, cross=True)
        if hits > best_hits:
            best, best_hits = code, hits
    if clear and best and best_hits >= _CROSS_MIN_HITS and best_hits >= _CROSS_SHARE * n and best_hits > own:
        return Heard(best, True, f"{language_name(best)} in {name} letters {best_hits}/{n}")
    # A call already switched away from this script stays while the turn has none of the script's
    # words and some of its own ("ಲ್ಯಾಪ್‌ಟಾಪ್ ಭೀ ದಿಖಾಇಯೇ" keeps a Hindi call in Hindi).
    if current != script and current in languages and own == 0:
        mine = english if current == ENGLISH else _hits(native, current, voiceless, cross=True)
        if mine >= (2 if current == ENGLISH else 1):
            return Heard(current, False, f"kept: {language_name(current)} in {name} letters")
    return Heard(script, clear, f"script {script} {n}" if clear else "kept: short or mixed")


def _judge_latin(words: list[str], latin: list[str], grammar: bool, long_enough: bool, share: float, current: str, languages: list[str]) -> Heard:
    """A turn in English letters: an Indian language written in English letters (Hinglish,
    Tanglish...) by its common words, else English if it reads as English."""
    n = len(latin)
    scores: dict[str, int] = {}
    for code in languages:
        if code == ENGLISH:
            continue
        hits = _hits(latin, code) + (_hindi_endings(latin) if code in ("hi-IN", "pa-IN") else 0)
        if hits:
            scores[code] = hits
    if scores:
        best = max(scores, key=lambda c: (scores[c], c == current, -languages.index(c)))
        hits = scores[best]
        # With no English grammar word, one Hindi word is enough: "Gaming laptop chahiye".
        if long_enough and hits >= (_ROMAN_MIN_HITS if grammar else 1) and hits >= _ROMAN_MIN_SHARE * n:
            return Heard(best, True, f"words {best} {hits}/{n}")
        if current != ENGLISH and scores.get(current):
            return Heard(current, False, "kept: unclear")
    if not grammar:
        return Heard(None, False, "kept: no English words")  # "Gaming laptop price" keeps a Hindi call
    known = sum(1 for w in latin if w.strip("'") in _ENGLISH_WORDS)
    english = known >= 2 and known / max(len(words), 1) >= 0.34
    clear = english and long_enough and share >= _LATIN_SHARE
    return Heard(ENGLISH if english else None, clear, f"words en {known}/{n}" if clear else "kept: unclear")


@dataclass(frozen=True)
class Mention:
    """A language the caller named."""

    language: str
    requested: bool  # asked for it ("talk in English")
    refused: bool  # refused it or can't follow it ("I can't understand Hindi")


def _name_at(token: str) -> tuple[str, bool] | None:
    """(language, has a case ending) if the word names a language: "english", "தமிழ்ல" (Tamil + "in"),
    "English-ல" split as "english" + "ல", or "englishల" written as one word; or a name in another
    language's letters ("ಹಿಂದಿ", "ఇంగ్లీష్")."""
    found = _native_name_at(token)
    if found or token.isascii():
        return found
    k = key(token)
    for code, names in _NAME_KEYS.items():
        for name in names:
            if k == name or (len(name) >= 4 and k.startswith(name) and len(k) - len(name) <= 4):
                return code, k != name
    return None


def _native_name_at(token: str) -> tuple[str, bool] | None:
    for code, forms in _NAMES.items():
        for form in forms:
            if form.isascii():
                rest = token[len(form) :] if token.startswith(form) else None
                if rest in ("", "'s"):
                    return code, False
                if rest and not rest[0].isascii() and len(rest) <= _MAX_SUFFIX:
                    return code, True
            elif token.startswith(form) and len(token) - len(form) <= _MAX_SUFFIX:
                # A virama alone just closes the stem ("தமிழ" + "்"); more is a case ending.
                return code, len(token) - len(form) > 1
    return None


def _negates_before(token: str) -> bool:
    """An Indic negation, which follows what it negates."""
    return token in _NEGATION_WORDS_INDIC_FOLDED or (not token.isascii() and any(p in token for p in _NEGATION_PARTS_FOLDED))


def find_mentions(text: str) -> list[Mention]:
    """Languages the caller named, in order, and whether each was asked for or refused. Names, cues
    and negations are also found written in another language's letters ("కెన్ యు చేంజ్ టు ఇంగ్లీష్")."""
    folded = _fold(text)
    for phrase in _NOT_NAMES_FOLDED:
        folded = folded.replace(phrase, " ")
    mentions: list[Mention] = []
    for clause in _CLAUSE_SPLIT.split(folded):
        tokens = [t.strip("'") for t in _TOKEN_SPLIT.split(clause) if t.strip("'")]
        names = [(i, *found) for i, t in enumerate(tokens) if (found := _name_at(t))]
        if not names:
            continue
        refused: set[int] = set()
        complained: set[int] = set()  # "you're not switching to English": they want English
        for i, token in enumerate(tokens):
            before = [n[0] for n in names if n[0] < i]
            after = [n[0] for n in names if n[0] > i]
            if _is(token, _NEGATIONS_EN, _NEGATION_KEYS):
                target = after[0] if after else (before[-1] if before else None)
                if target is not None and target > i and any(_is(t, _YOU, _YOU_KEYS) for t in tokens[max(0, i - 3) : i]):
                    complained.add(target)
                    continue
            elif _negates_before(token):
                target = before[-1] if before else (after[0] if after else None)
            else:
                continue
            if target is not None:
                refused.add(target)
        letters = [t for t in tokens if any(c.isalpha() for c in t)]
        asking = any(_is(t, _ASK_WORDS, _ASK_KEYS) for t in tokens)
        clause_cue = (
            len(letters) <= MIN_WORDS
            or any(_is(t, _CUE_WORDS, _CUE_KEYS) for t in tokens)
            or any(stem in clause for stem in _CUE_STEMS_FOLDED)
        )
        for i, code, case_ending in names:
            if i in complained:
                mentions.append(Mention(code, requested=True, refused=False))
                continue
            # "You are speaking in Telugu": says what the agent is doing, doesn't ask for it.
            describing = (
                not asking
                and any(_is(t, _YOU, _YOU_KEYS) for t in tokens[:i])
                and any(_is(t, _ONGOING, _ONGOING_KEYS) for t in tokens[:i])
            )
            cue = not describing and (
                clause_cue
                or case_ending  # "தமிழ்ல", "తెలుగులో", "मराठीत": "in Tamil"...
                or (i > 0 and _is(tokens[i - 1], _CUE_BEFORE_NAME, _CUE_BEFORE_KEYS))
                or (i + 1 < len(tokens) and _is(tokens[i + 1], _CUE_AFTER_FOLDED, _CUE_AFTER_KEYS))
            )
            mentions.append(Mention(code, requested=cue and i not in refused, refused=i in refused))
    return mentions


def language_name(code: str) -> str:
    return LANGUAGES.get(code, code)


def join_names(codes: list[str], conjunction: str = "and") -> str:
    names = [language_name(c) for c in codes]
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} {conjunction} {names[-1]}"


# Everyday spoken language (AgentConfig.language_style "everyday"): the language's own words in its own
# script, with the English words its speakers use every day in English letters, as people talk on the phone.
EVERYDAY_EXAMPLES = {
    "hi-IN": "आपकी booking confirm हो गई है। और कोई details चाहिए?",
    "mr-IN": "तुमची booking confirm झाली आहे. अजून काही details हवेत का?",
    "ta-IN": "உங்க booking confirm ஆயிடுச்சு. வேற ஏதாவது details வேணுமா?",
    "te-IN": "మీ booking confirm అయింది. ఇంకా ఏమైనా details కావాలా?",
    "kn-IN": "ನಿಮ್ಮ booking confirm ಆಗಿದೆ. ಇನ್ನೇನಾದ್ರೂ details ಬೇಕಾ?",
    "ml-IN": "നിങ്ങളുടെ booking confirm ആയി. വേറെ എന്തെങ്കിലും details വേണോ?",
    "bn-IN": "আপনার booking confirm হয়ে গেছে। আর কোনো details লাগবে?",
    "gu-IN": "તમારું booking confirm થઈ ગયું છે. બીજી કોઈ details જોઈએ છે?",
    "pa-IN": "ਤੁਹਾਡੀ booking confirm ਹੋ ਗਈ ਹੈ। ਹੋਰ ਕੋਈ details ਚਾਹੀਦੀਆਂ ਹਨ?",
    "or-IN": "ଆପଣଙ୍କ booking confirm ହୋଇଗଲା। ଆଉ କିଛି details ଦରକାର କି?",
}


def how_to_write(code: str, style: str = "pure") -> str:
    """How a reply in this language must be written, so the voice reads it right."""
    if code == ENGLISH:
        return "in English, using only the Latin alphabet"
    name = language_name(code)
    if style == "everyday":
        return (
            f"in everyday spoken {name}: {name} words in {SCRIPTS[code]}, with the English words {name} speakers "
            "use every day in English letters"
        )
    return f"in {name}, written in {SCRIPTS[code]}; common English words are fine the way {name} speakers use them"


@dataclass(frozen=True)
class Turn:
    """What one caller turn decided."""

    language: str  # the language to reply in
    switched: bool
    reason: str  # start | asked | spoke | complained | kept
    left: str | None = None  # complained: the language the caller can't follow
    unavailable: str | None = None  # a language the caller asked for that this agent can't speak
    heard: str | None = None  # the language the turn was in, if it could tell
    why: str = ""  # how it was decided, for the call's transcript ("words hi 4/7", "kept: filler")


def normalise_code(code: str | None) -> str | None:
    """A speech recognition language label as one of ours: "od-IN" (Sarvam's Odia) is "or-IN", a bare
    "hi" is "hi-IN"; "unknown" or anything else we don't have is None."""
    if not code:
        return None
    code = str(code).strip()
    base = code.split("-")[0].lower()
    base = {"od": "or"}.get(base, base)
    found = f"{base}-IN"
    return found if found in LANGUAGES else None


class LanguageTracker:
    """The reply language for a call (or a text chat test), updated from each caller turn.

    follow: switch when the caller speaks another language. Off, the language changes only when the
    caller asks for one or can't follow the current one."""

    def __init__(self, primary: str, available: list[str], *, follow: bool = True, style: str = "pure"):
        self.primary = primary
        self.available = list(dict.fromkeys([primary, *available]))
        self.follow = follow
        self.style = style  # AgentConfig.language_style: how a reply in an Indian language is written
        self.current = primary
        self.locked = False  # the caller asked for the current language
        self.last = Turn(primary, False, "start")
        self._other: str | None = None  # a different language the caller kept speaking while locked
        self._other_count = 0
        self._heard = Heard(None, False)  # the latest turn's language, for the transcript

    def observe(self, text: str, stt_language: str | None = None) -> Turn:
        mentions = find_mentions(text)
        heard = detect_language(
            text, normalise_code(stt_language), self.primary, current=self.current, languages=self.available
        )
        self._heard = heard
        wanted = [m.language for m in mentions if m.requested]
        refused = {m.language for m in mentions if m.refused}
        unavailable = next((code for code in reversed(wanted) if code not in self.available), None)
        asked = next((code for code in reversed(wanted) if code in self.available), None)

        if asked:
            return self._set(asked, "asked", locked=True, unavailable=unavailable)
        if self.current in refused:
            spoken = heard.language if heard.clear and heard.language not in (None, self.current) else None
            fallback = self.primary if self.primary != self.current else ENGLISH
            target = next((c for c in (spoken, fallback, ENGLISH) if c and c != self.current and c in self.available), None)
            if target:
                return self._set(target, "complained", locked=False, left=self.current, unavailable=unavailable)
        if unavailable:
            # "Can you speak Punjabi?": a sentence about language, not a switch to the one it's said in.
            return self._keep(unavailable)
        if not self.follow:
            return self._keep(None)
        if heard.clear and heard.language and heard.language != self.current and heard.language in self.available:
            if not self.locked:
                return self._set(heard.language, "spoke", locked=False, unavailable=unavailable)
            self._other_count = self._other_count + 1 if self._other == heard.language else 1
            self._other = heard.language
            if self._other_count >= STICKY_TURNS:
                return self._set(heard.language, "spoke", locked=False, unavailable=unavailable)
        elif heard.clear and heard.language == self.current:
            self._other, self._other_count = None, 0
        return self._keep(unavailable)

    def _keep(self, unavailable: str | None) -> Turn:
        heard = self._heard
        why = heard.reason
        if not self.follow and heard.clear and heard.language not in (None, self.current):
            why = f"{why}; not followed: only switches when asked"
        elif self.locked and heard.clear and heard.language not in (None, self.current):
            why = f"{why}; asked for {language_name(self.current)}, {self._other_count}/{STICKY_TURNS} to switch"
        self.last = Turn(self.current, False, "kept", unavailable=unavailable, heard=heard.language, why=why)
        return self.last

    def _set(self, language: str, reason: str, *, locked: bool, left: str | None = None, unavailable: str | None = None) -> Turn:
        switched = language != self.current
        self.current = language
        self.locked = locked
        self._other, self._other_count = None, 0
        heard = self._heard
        self.last = Turn(
            language,
            switched,
            reason if switched or reason == "asked" else "kept",
            left=left,
            unavailable=unavailable,
            heard=heard.language,
            why=heard.reason if reason == "spoke" else reason,
        )
        return self.last

    def reply_note(self, also: list[str] | None = None) -> str:
        """The note added to the caller's latest message on each request to the AI model; `also` is
        added at its end (see agent_reply_note)."""
        turn, name = self.last, language_name(self.current)
        parts: list[str] = []
        if turn.unavailable:
            others = [c for c in self.available if c != turn.unavailable]
            parts.append(
                f"The caller asked for {language_name(turn.unavailable)}, which you can't speak on this call: "
                f"say so in a few words and offer {join_names(others, 'or')}."
            )
        if turn.reason == "asked" and turn.switched:
            parts.append(f"The caller asked you to speak {name}: switch now, keep to {name} until they ask for another language, and don't ask them to confirm.")
        elif turn.reason == "complained":
            parts.append(f"The caller can't follow {language_name(turn.left or '')}: continue in {name}, with a brief acknowledgement at most and no apology.")
        elif turn.reason == "spoke" and turn.switched:
            parts.append(f"The caller is now speaking {name}.")
        parts.append(f"Reply {how_to_write(self.current, self.style)}.")
        return system_note([*parts, *(also or [])])

    def describe(self, turn: Turn) -> str:
        """A line for the call's transcript when the language changes."""
        name = language_name(turn.language)
        if turn.reason == "asked":
            return f"Language switched to {name}: the caller asked for it."
        if turn.reason == "complained":
            return f"Language switched to {name}: the caller couldn't follow {language_name(turn.left or '')}."
        return f"Language switched to {name}: the caller is speaking it."


def system_note(parts: list[str]) -> str:
    """The note on the caller's latest message, worded so the AI model never takes it for the caller's."""
    return "[System note, not said by the caller: " + " ".join(parts) + "]"


# The opening of a reply, up to its first comma or sentence end ("சரிங்க, ...", "ठीक है, ...", "Sure. ...").
_OPENING = re.compile(r"\s*([^,.!?।\n]+)[,.!?।]\s*\S")


def opening(reply: str) -> str | None:
    """The short acknowledgement a reply starts with, if any: at most three words before the first comma
    or sentence end, with more of the reply after them ("2 adults." and "எந்த தேதி?" aren't openings)."""
    m = _OPENING.match(reply)
    if not m:
        return None
    head = m[1].strip()
    if not head or len(head.split()) > 3 or any(c.isdigit() for c in head):
        return None
    return head


def _text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(p.get("text", "") for p in content if isinstance(p, dict))
    return ""


def variety_note(messages: list, last: int = 3) -> str | None:
    """A reminder not to start with the acknowledgements the agent's last replies started with: the AI
    model copies its own earlier replies, so "சரிங்க" on one turn tends to come back on every turn."""
    replies = [_text(m.get("content")) for m in messages if isinstance(m, dict) and m.get("role") == "assistant"]
    replies = [r for r in replies if r.strip()][-last:]
    openings = list(dict.fromkeys(o for r in replies if (o := opening(r))))
    if not openings:
        return None
    quoted = " or ".join(f"'{o}'" for o in openings)
    return f"Don't start with {quoted} again: start differently, or with the answer itself."


def agent_reply_note(cfg, tracker: "LanguageTracker | None", messages: list) -> str | None:
    """The note on the caller's latest message for this agent (an AgentConfig): the language to reply
    in when the call follows the caller's, the word after a number in English, and not starting the way
    the last replies did."""
    language = tracker.current if tracker else cfg.language
    also = [n for n in (cfg.number_note(language), variety_note(messages)) if n]
    if tracker:
        return tracker.reply_note(also=also)
    return system_note(also) if also else None


def with_note(messages: list, note: str | None) -> list:
    """A copy of the request's messages with the note added to the caller's latest message.
    Only the request carries it: the call's context and transcript never do, so the start of the
    conversation stays the same from turn to turn (the AI provider's prompt cache keeps working)."""
    if not note:
        return messages
    out = list(messages or [])
    for i in range(len(out) - 1, -1, -1):
        message = out[i]
        if not isinstance(message, dict) or message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, str):
            out[i] = {**message, "content": f"{content}\n\n{note}"}
        elif isinstance(content, list):
            out[i] = {**message, "content": [*content, {"type": "text", "text": note}]}
        break
    return out
