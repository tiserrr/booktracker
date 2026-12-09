"""Text helpers for matching Ukrainian and English titles and names."""

import re
import unicodedata
from difflib import SequenceMatcher

# Ukrainian national transliteration (2010); a few Russian letters for old editions.
_TABLE = {
    "а": "a", "б": "b", "в": "v", "г": "h", "ґ": "g", "д": "d", "е": "e", "є": "ie", "ж": "zh", "з": "z",
    "и": "y", "і": "i", "ї": "i", "й": "i", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p",
    "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh",
    "щ": "shch", "ь": "", "ю": "iu", "я": "ia", "ы": "y", "э": "e", "ё": "io", "ъ": "",
}
_WORD_START = {"є": "ye", "ї": "yi", "й": "y", "ю": "yu", "я": "ya"}
_APOSTROPHES = re.compile(r"['’ʼ`]")


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).lower()
    s = _APOSTROPHES.sub("", s)
    s = re.sub(r"[^\w\s]|_", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def translit(s: str) -> str:
    out = []
    prev_letter = False
    for ch in s.lower():
        if not prev_letter and ch in _WORD_START:
            out.append(_WORD_START[ch])
        else:
            out.append(_TABLE.get(ch, ch))
        prev_letter = ch.isalpha()
    return "".join(out)


def key(s: str) -> str:
    """The comparable form: normalised, then transliterated to Latin."""
    return translit(norm(s))


def similarity(a: str, b: str) -> float:
    ka, kb = key(a), key(b)
    if not ka or not kb:
        return 0.0
    return SequenceMatcher(None, ka, kb).ratio()


def surname(name: str) -> str:
    parts = key(name).split()
    return parts[-1] if parts else ""
