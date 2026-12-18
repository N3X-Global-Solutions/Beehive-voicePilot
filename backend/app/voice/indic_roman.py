"""Reading words in any Indian script through one spelling, so a word matches however speech
recognition wrote it.

Speech recognition often writes one language in another's letters: after a Kannada first turn,
Hindi came back as "ಕ್ಯಾ ಆಪ್ ಹಿಂದಿ ಮೇ ಬಾತ್" ("kya aap Hindi mein baat"), and English as
"ವಾಟ್ ಅಬೌಟ್ ಇಂಗ್ಲಿಷ್" ("what about English"). romanize() turns any of the nine Indian scripts into
English letters, and key() removes the spelling differences that don't change a word (long and short
vowels, aspiration, doubled letters...), so "बात", "ಬಾತ್" and "baat" all become "bat".

The nine scripts share one Unicode layout: each has a 128-code-point block, and the same offset in
each block is the same sound (0x15 is "k" in all of them). So one table reads them all.
"""

import re

# Block start -> script. Bengali and Odia read the unwritten vowel as "o" and "a"; the four scripts
# in _DROPS_SCHWA leave it out at the end of a word and between single consonants ("करते" = karte).
_SCRIPTS = {0x0900: "deva", 0x0980: "beng", 0x0A00: "guru", 0x0A80: "gujr", 0x0B00: "orya", 0x0B80: "taml", 0x0C00: "telu", 0x0C80: "knda", 0x0D00: "mlym"}
_DROPS_SCHWA = {"deva", "beng", "guru", "gujr"}
_INHERENT = {"beng": "o"}  # else "a"

_VOWELS = {
    0x05: "a", 0x06: "aa", 0x07: "i", 0x08: "ii", 0x09: "u", 0x0A: "uu", 0x0B: "ri", 0x0C: "li",
    0x0D: "e", 0x0E: "e", 0x0F: "e", 0x10: "ai", 0x11: "o", 0x12: "o", 0x13: "o", 0x14: "au",
    0x60: "ri", 0x61: "li",
}  # fmt: skip
_SIGNS = {
    0x3E: "aa", 0x3F: "i", 0x40: "ii", 0x41: "u", 0x42: "uu", 0x43: "ri", 0x44: "ri", 0x45: "e",
    0x46: "e", 0x47: "e", 0x48: "ai", 0x49: "o", 0x4A: "o", 0x4B: "o", 0x4C: "au", 0x57: "au",
    0x62: "li", 0x63: "li",
}  # fmt: skip
_CONSONANTS = {
    0x15: "k", 0x16: "kh", 0x17: "g", 0x18: "gh", 0x19: "ng", 0x1A: "ch", 0x1B: "chh", 0x1C: "j",
    0x1D: "jh", 0x1E: "ny", 0x1F: "t", 0x20: "th", 0x21: "d", 0x22: "dh", 0x23: "n", 0x24: "t",
    0x25: "th", 0x26: "d", 0x27: "dh", 0x28: "n", 0x29: "n", 0x2A: "p", 0x2B: "ph", 0x2C: "b",
    0x2D: "bh", 0x2E: "m", 0x2F: "y", 0x30: "r", 0x31: "r", 0x32: "l", 0x33: "l", 0x34: "zh",
    0x35: "v", 0x36: "sh", 0x37: "sh", 0x38: "s", 0x39: "h",
}  # fmt: skip
# Per-script differences from the shared table: Bengali and Odia "য"/"ଯ" is j; dotted letters.
_SCRIPT_CONSONANTS = {
    "deva": {0x58: "q", 0x59: "kh", 0x5A: "g", 0x5B: "z", 0x5C: "r", 0x5D: "rh", 0x5E: "f", 0x5F: "y"},
    "beng": {0x2F: "j", 0x5C: "r", 0x5D: "rh", 0x5F: "y", 0x70: "r", 0x71: "w"},
    "guru": {0x59: "kh", 0x5A: "g", 0x5B: "z", 0x5C: "r", 0x5E: "f"},
    "orya": {0x2F: "j", 0x5C: "r", 0x5D: "rh", 0x5F: "y", 0x71: "w"},
}
# A nukta (dot) under these consonants changes the sound: क़ q, ज़ z, ड़ r, ढ़ rh, फ़ f.
_NUKTA = {"k": "q", "j": "z", "d": "r", "dh": "rh", "ph": "f"}
_NASALS = {0x01, 0x02, 0x70}  # candrabindu, anusvara, Gurmukhi tippi
_FINALS = {"mlym": {0x7A: "n", 0x7B: "n", 0x7C: "r", 0x7D: "l", 0x7E: "l", 0x7F: "k"}, "beng": {0x4E: "t"}}
_VIRAMA, _NUKTA_SIGN = 0x4D, 0x3C


def script_of(ch: str) -> str | None:
    """The Indian script a character belongs to, or None."""
    return _SCRIPTS.get(ord(ch) & ~0x7F) if "\u0900" <= ch <= "\u0d7f" else None


def romanize(text: str) -> str:
    """Any of the nine Indian scripts in English letters: "बात" -> "baat", "ಬಾತ್" -> "baat".
    English letters are lowercased; other characters pass through."""
    return "".join(_romanize_word(w) if any(script_of(c) for c in w) else w.lower() for w in re.split(r"(\s+)", text))


def _romanize_word(word: str) -> str:
    # Syllables as [consonants, vowel, the vowel was unwritten]; anything else as a plain string.
    parts: list = []
    script = None
    pending: list | None = None  # a consonant waiting for its vowel

    def close(vowel: str | None) -> None:
        nonlocal pending
        if pending is not None:
            parts.append([pending[0], vowel if vowel is not None else _INHERENT.get(script, "a"), vowel is None])
            pending = None

    for ch in word:
        script_here = script_of(ch)
        if script_here is None:
            close(None)
            parts.append(ch.lower())
            continue
        script = script_here
        off = ord(ch) & 0x7F
        consonant = _SCRIPT_CONSONANTS.get(script, {}).get(off) or _CONSONANTS.get(off)
        if consonant is not None and off not in _SIGNS:
            close(None)
            pending = [consonant]
        elif off == _NUKTA_SIGN:
            if pending is not None:
                pending[0] = _NUKTA.get(pending[0], pending[0])
        elif off in _SIGNS:
            if pending is not None:
                close(_SIGNS[off])
            else:
                parts.append(_SIGNS[off])
        elif off == _VIRAMA:
            if pending is not None:
                parts.append([pending[0], "", False])  # no vowel
                pending = None
        elif off in _VOWELS:
            close(None)
            parts.append(_VOWELS[off])
        elif off in _NASALS:
            close(None)
            parts.append("n")
        elif off == 0x03:  # visarga, Tamil aytham
            close(None)
            parts.append("h")
        elif off in _FINALS.get(script, {}):
            close(None)
            parts.append(_FINALS[script][off])
        elif 0x66 <= off <= 0x6F:  # digits
            close(None)
            parts.append(str(off - 0x66))
        elif off in (0x72, 0x73):  # Gurmukhi vowel bearers
            close(None)
            parts.append("i" if off == 0x72 else "u")
        else:
            close(None)  # dandas, length marks and rare signs: nothing to read
    close(None)

    syllables = [i for i, p in enumerate(parts) if isinstance(p, list)]
    if script in _DROPS_SCHWA and syllables:
        last = syllables[-1]
        if parts[last][2] and last == len(parts) - 1:
            parts[last][1] = ""  # "बात" = baat, not baata
        # Between a vowel and a consonant that has its own vowel, right to left: "करते" = karte,
        # "समझना" = samajhna.
        for n in range(len(syllables) - 2, 0, -1):
            i, before, after = syllables[n], parts[syllables[n - 1]], parts[syllables[n + 1]]
            if parts[i][2] and before[1] and after[0] and after[1]:
                parts[i][1] = ""
    elif script == "mlym" and syllables and syllables[-1] == len(parts) - 1 and parts[syllables[-1]][1] == "":
        parts[syllables[-1]][1] = "u"  # a final Malayalam virama is said "u": "ഉണ്ട്" = undu
    return "".join(p if isinstance(p, str) else p[0] + p[1] for p in parts)


_ASPIRATES = (("chh", "c"), ("tch", "c"), ("ch", "c"), ("kh", "k"), ("gh", "g"), ("jh", "j"), ("th", "t"), ("dh", "d"), ("ph", "p"), ("bh", "b"), ("sh", "s"), ("zh", "l"), ("rh", "r"))
_LETTERS = str.maketrans({"w": "v", "z": "j", "f": "p", "q": "k", "x": "k"})
_VOWEL_PAIRS = (("aa", "a"), ("ii", "i"), ("ee", "i"), ("oo", "u"), ("uu", "u"), ("ai", "e"), ("ei", "e"), ("ay", "e"), ("au", "o"), ("ou", "o"))
_VOICELESS = str.maketrans({"g": "k", "j": "c", "d": "t", "b": "p"})


def key(word: str, voiceless: bool = False) -> str:
    """A word without the spelling differences that don't change it: "बात", "ಬಾತ್" and "baat" are
    all "bat"; "theek" and "ठीक" are "tik". voiceless also merges g/k, j/c, d/t and b/p, which Tamil
    letters don't tell apart."""
    word = re.sub(r"[^a-z]", "", romanize(word) if any(script_of(c) for c in word) else word.lower())
    for a, b in _ASPIRATES:
        word = word.replace(a, b)
    word = word.translate(_LETTERS)
    for a, b in _VOWEL_PAIRS:
        word = word.replace(a, b)
    word = re.sub(r"(?<=[ie])y(?=[aeiou])", "", word)  # chahiye = चाहिए
    word = re.sub(r"(.)\1+", r"\1", word)
    return word.translate(_VOICELESS) if voiceless else word


def keys_of(words, voiceless: bool = False) -> frozenset[str]:
    return frozenset(k for w in words if (k := key(w, voiceless)))
