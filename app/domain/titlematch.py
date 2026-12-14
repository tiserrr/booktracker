"""Fuzzy title and author comparison that works across Cyrillic and Latin spellings."""
import re
from difflib import SequenceMatcher

# Ukrainian letters in Latin, so "Бакман" can be compared with "Backman".
_UK = dict(zip("абвгґдеєжзиіїйклмнопрстуфхцчшщьюяыэёъ",
               ["a", "b", "v", "h", "g", "d", "e", "ie", "zh", "z", "y", "i", "i", "i", "k", "l", "m", "n", "o", "p",
                "r", "s", "t", "u", "f", "kh", "ts", "ch", "sh", "shch", "", "iu", "ia", "y", "e", "e", ""]))
TITLE_SIMILARITY = 0.85
SURNAME_SIMILARITY = 0.65


def digits(isbn: str | None) -> str:
    return re.sub(r"[^\dXx]", "", isbn or "").upper()


def main_title(t: str) -> str:
    """The title without series brackets, subtitle (after ":" or ". ") or a trailing "..."."""
    t = re.sub(r"\([^)]*\)", " ", t).replace("...", " ").replace("…", " ")
    return re.split(r":|\.\s", t)[0].strip()


def norm(t: str) -> str:
    return re.sub(r"[\W_]+", "", t.casefold())


def latin(word: str) -> str:
    w = "".join(_UK.get(ch, ch) for ch in word.casefold())
    return re.sub(r"[^a-z]", "", w.replace("c", "k").replace("q", "k").replace("x", "ks").replace("w", "v"))


def _surnames(authors: str) -> set[str]:
    return {latin(a.split()[-1]) for a in authors.split(",") if a.split()} - {""}


def authors_match(book_authors: str, cand_authors: str) -> bool:
    mine = _surnames(book_authors)
    if not mine:
        return True
    theirs = {latin(w) for w in re.split(r"[\s,.]+", cand_authors)} - {""}
    return any(SequenceMatcher(None, a, b).ratio() >= SURNAME_SIMILARITY for a in mine for b in theirs)


def titles_match(a: str, b: str) -> bool:
    x, y = norm(main_title(a)), norm(main_title(b))
    return bool(x and y) and SequenceMatcher(None, x, y).ratio() >= TITLE_SIMILARITY
