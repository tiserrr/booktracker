"""Split Vitalii's retellings Doc (.docx export) into one section per book heading."""

import re
from pathlib import Path

import docx

from scripts.importer.model import DocSection

YEAR = re.compile(r"\d{4}")
# “Title”, Author — also «…», "…", odd spacing, and no author at all
HEADING = re.compile(r'^[“"«„]\s*(?P<title>.+?)\s*[”"»“]\s*(?:,\s*(?P<author>.+?))?\s*$')
TRILOGY = re.compile(r"\(\s*трилогія\s*\)", re.IGNORECASE)
PART = re.compile(r"^Частина\s+(Перша|Друга|Третя)\b\s*[:.\-–—]?\s*(?P<title>.*)$")
PART_NO = {"Перша": 1, "Друга": 2, "Третя": 3}


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def parse_heading(text: str) -> tuple[str, str | None]:
    text = _clean(TRILOGY.sub("", text))
    m = HEADING.match(text)
    if not m:
        return text, None
    author = m.group("author")
    return _clean(m.group("title")), _clean(author) if author else None


def _section(index, year, title, author, paras, part=None) -> DocSection:
    text = "\n\n".join(paras)
    return DocSection(index=index, year=year, title=title, author=author, text=text,
                      words=len(text.split()), part=part)


def _split_trilogy(index, year, title, author, paras) -> list[DocSection]:
    parts: list[list[str]] = [[]]
    titles = [title]
    for p in paras:
        m = PART.match(p)
        if m and PART_NO[m.group(1)] > 1:
            parts.append([])
            titles.append(title)
        if m and m.group("title").strip():
            titles[-1] = _clean(m.group("title"))  # each part is matched on its own book's title
        parts[-1].append(p)
    return [_section(index, year, t, author, ps, part=n) for n, (t, ps) in enumerate(zip(titles, parts), start=1)]


def parse_doc(path: Path) -> list[DocSection]:
    year: str | None = None
    current: dict | None = None
    started = False
    books: list[dict] = []
    for p in docx.Document(str(path)).paragraphs:
        text = p.text.strip()
        if p.style.name == "Heading 1":
            if YEAR.fullmatch(text):
                year, started = text, True
                continue
            if not started:
                continue
            title, author = parse_heading(text)
            current = {"year": year, "title": title, "author": author,
                       "trilogy": bool(TRILOGY.search(text)), "paras": []}
            books.append(current)
        elif current is not None and text:
            current["paras"].append(text)

    sections: list[DocSection] = []
    for index, b in enumerate(books):
        if b["trilogy"]:
            sections += _split_trilogy(index, b["year"], b["title"], b["author"], b["paras"])
        else:
            sections.append(_section(index, b["year"], b["title"], b["author"], b["paras"]))
    return sections
