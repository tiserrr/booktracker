"""Small books drawn as SVG: spines on a shelf, day books, piles, covers.

Every function returns one <svg> string with role="img" and an aria-label; all user text is escaped.
A picture shows at its natural size and shrinks with a narrower container, so it needs no CSS of its own.
"""
import math
import secrets
import unicodedata
from collections import defaultdict
from datetime import date, timedelta
from html import escape

from app import models
from app.domain.insights import DayBook
from app.domain.stats import MonthPages
from app.ui.format import fmt_num

SPINES = ["#7A2E35", "#2F4560", "#C9A25C", "#35564A", "#8B9096", "#A65F43", "#4B3F52", "#D9D1C0"]
DAY_LEVELS = ["#C3D0DC", "#8CA3B8", "#527291", "#23415F"]
INK, MUTED, LINE, BOARD, WHITE = "#1D1F22", "#62666B", "#DCDDDE", "#B79A74", "#FFFFFF"
DARK_TEXT_ON = {"#C9A25C", "#8B9096", "#D9D1C0", *DAY_LEVELS[:2]}
SERIF = "font-family=\"'Source Serif 4', Georgia, serif\" font-weight=\"600\""

WIDTH = 346  # the content width of a 390 px phone
UNKNOWN_PAGES = 300
SPINE_CURVE, SPINE_STRETCH = 1.4, 1.2  # px for the square root of the pages; at most this much wider to fill a shelf
SPINE_MIN, SPINE_MAX = 15, 42  # the thinnest book still has room for its name, the thickest still looks like a book
SPINE_TALLEST, SPINE_ENDS, TYPE_MIN = 140, 12, 8.5
GAP_SCROLLED = 62  # "6 to go" lying flat


# ---- shared pieces -------------------------------------------------------------------

def spine_colour(book_id: int) -> str:
    return SPINES[book_id % 8]


def text_on(colour: str) -> str:
    return INK if colour in DARK_TEXT_ON else WHITE


def day_level(pages: float | None) -> int:
    if pages is None or pages < 20:
        return 1
    return 2 if pages < 50 else 3 if pages < 100 else 4


def _n(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _pages(book: models.Book) -> int:
    return book.total_pages if book.total_pages and book.total_pages > 0 else UNKNOWN_PAGES


def _count(n: int, word: str) -> str:
    return f"{fmt_num(n)} {word}" + ("" if n == 1 else "s")


def _date(d: date) -> str:
    return f"{d.day} {d:%B}"


def _whole(pages: float) -> int:
    """Rounded down, so the number never belongs to the next colour; a day with reading shows at least 1."""
    return max(1, int(pages))


def _svg(w: float, h: float, label: str, body: str, cls: str, fluid: bool = True) -> str:
    style = "display:block" + (";max-width:100%;height:auto" if fluid else "")
    return (f'<svg class="{cls}" width="{_n(w)}" height="{_n(h)}" viewBox="0 0 {_n(w)} {_n(h)}" style="{style}" '
            f'role="img" aria-label="{escape(label)}" xmlns="http://www.w3.org/2000/svg">{body}</svg>')


def _rect(x: float, y: float, w: float, h: float, fill: str, extra: str = "", cls: str = "") -> str:
    name = f'class="{cls}" ' if cls else ""
    return f'<rect {name}x="{_n(x)}" y="{_n(y)}" width="{_n(w)}" height="{_n(h)}" fill="{fill}"{extra}/>'


def _label(x: float, y: float, text: str, size: float = 11.5, fill: str = MUTED, extra: str = "") -> str:
    return (f'<text x="{_n(x)}" y="{_n(y)}" text-anchor="middle" font-size="{_n(size)}" '
            f'fill="{fill}"{extra}>{escape(text)}</text>')


def _tip(tip: str, body: str) -> str:
    return f"<g><title>{escape(tip)}</title>{body}</g>"


def _shading(stops: list[tuple[float, str, float]]) -> tuple[str, str]:
    """(definition, fill) of the soft light across a book. A fresh id each time: a picture hidden by CSS
    must never own the shading of a visible one."""
    ref = "shade-" + secrets.token_hex(4)
    marks = "".join(f'<stop offset="{at}" stop-color="{c}" stop-opacity="{o}"/>' for at, c, o in stops)
    return f'<defs><linearGradient id="{ref}">{marks}</linearGradient></defs>', f"url(#{ref})"


def _spine_shading() -> tuple[str, str]:
    # Bright only at the very edge: from 8 % to 82 % there may be letters, which need their contrast.
    return _shading([(0, "#000", .2), (.04, "#fff", .22), (.08, "#fff", .035), (.4, "#fff", 0), (.6, "#000", 0),
                     (.82, "#000", .07), (1, "#000", .22)])


def _cover_shading() -> tuple[str, str]:
    return _shading([(0, "#000", .25), (.04, "#fff", .16), (.07, "#000", .12), (.12, "#000", 0)])


# Letter widths in ems, rounded up, measured in Source Serif 4 semibold.
_LETTERS = {
    .35: " ’ʼ'ії!,-.:;ijl|", .4: "ІЇ()/IJ[]`ft", .5: "\"?гґз*rsz", .55: "еєсэ–#$+<=>_ce0123456789",
    .6: "ГҐЗабвотухья«»SZagovxy", .65: "БЕЄРТЬЭдклрчEFLPTbdhkpqu", .7: "ВСХЯийнпцъBCXYn",
    .75: "АДКЛОУЧ&ADGKOQRV", .85: "ПФЦЪмNUИЙНы—Hw", .95: "жфю…@Мшщ%M", 1.1: "ЖЫmЮWШЩ",
}
_LETTER_WIDTH = {c: width for width, letters in _LETTERS.items() for c in letters}


def _char_width(c: str) -> float:
    if unicodedata.combining(c):
        return 0
    return _LETTER_WIDTH.get(c) or (1.1 if unicodedata.east_asian_width(c) in "WF" else .8)


def _text_width(text: str, size: float) -> float:
    return sum(map(_char_width, text)) * size


def _cut(text: str, room: float, size: float) -> str:
    """The text, or as much of it as fits followed by an ellipsis."""
    if _text_width(text, size) <= room:
        return text
    while text and _text_width(text + "…", size) > room:
        text = text[:-1]
    return text.rstrip() + "…"


def _outline(x: float, y: float, w: float, h: float, dark: bool = False) -> str:
    inset, colour, stroke = (1, INK, 1.6) if dark else (.5, LINE, 1)
    return _rect(x + inset, y + inset, w - 2 * inset, h - 2 * inset, "none",
                 f' rx="1.5" stroke="{colour}" stroke-width="{stroke}"')


def _small_book(x: float, y: float, w: float, h: float, colour: str) -> str:
    """A tiny closed book: cover, the groove by its spine, page edges at the foot."""
    foot = min(3.0, h * .14)
    return (_rect(x, y, w, h, colour, f' rx="{_n(min(1.8, w * .12))}"')
            + _rect(x + w * .16, y, min(1.0, w * .08), h - foot, "#fff", ' opacity=".45"')
            + _rect(x + w * .1, y + h - foot, w * .9, foot * .6, "#fff", ' opacity=".85"'))


def _day_book(x: float, y: float, w: float, h: float, level: int) -> str:
    """Level 0 is a day without reading: a faint outline."""
    return _small_book(x, y, w, h, DAY_LEVELS[level - 1]) if level else _outline(x, y, w, h)


def _filled_book(x: float, y: float, w: float, h: float) -> str:
    """A day whose pages were worked out, not logged: a dashed, empty book."""
    return _rect(x + .6, y + .6, w - 1.2, h - 1.2, WHITE,
                 f' rx="1.5" stroke="{DAY_LEVELS[1]}" stroke-width="1.2" stroke-dasharray="3 2"')


# ---- the year's shelf ----------------------------------------------------------------

def _spine_widths(pages: list[int], room: float) -> list[float]:
    """Longer books are thicker, but gently: four times the pages is twice the width. They may overflow the room."""
    widths = [max(float(SPINE_MIN), SPINE_CURVE * math.sqrt(p)) for p in pages]
    stretch = max(1.0, min(SPINE_STRETCH, room / sum(widths))) if widths else 1.0
    return [min(float(SPINE_MAX), w * stretch) for w in widths]


def _spine_title(title: str, w: float, h: float) -> tuple[list[str], float, float]:
    """(lines, type size, height of the book): the name in one or two lines, whichever reads larger.

    The width is given; a name too long for the book makes it taller, up to SPINE_TALLEST, and only then is cut.
    """
    words = title.split()
    title = " ".join(words)
    # The largest type whose letters keep off the shaded edges, for one line and for two.
    one_max, two_max = min(13.0, w * .75), min(11.5, w * .355)
    one = max(.1, _text_width(title, 1))
    splits = [(" ".join(words[:k]), " ".join(words[k:])) for k in range(1, len(words))]
    halves = min(splits, key=lambda s: max(_text_width(line, 1) for line in s), default=None)
    two = max(_text_width(line, 1) for line in halves) if halves else math.inf

    def fit(room: float) -> tuple[float, list[str]]:
        single, double = min(one_max, room / one), min(two_max, room / two)
        return (double, list(halves)) if double > single else (single, [title])

    good = min(10.0, max(one_max, two_max if halves else 0))
    size, lines = fit(h - SPINE_ENDS)
    while size < good and h < SPINE_TALLEST:
        h = min(SPINE_TALLEST, h + 4)
        size, lines = fit(h - SPINE_ENDS)
    if size >= TYPE_MIN:
        return lines, size, h

    size, room = TYPE_MIN, h - SPINE_ENDS
    if two_max < TYPE_MIN or not halves:
        return [_cut(title, room, size)], size, h
    k = 1  # as many words as fit on the first line, the rest cut on the second
    while k < len(words) - 1 and _text_width(" ".join(words[:k + 1]), size) <= room:
        k += 1
    return [_cut(" ".join(words[:k]), room, size), _cut(" ".join(words[k:]), room, size)], size, h


def shelf(books: list[models.Book], goal: int | None, width: int = WIDTH) -> str:
    board, gap_margin, gap_min = 7, 6, 24
    n = len(books)
    to_go = max(0, goal - n) if goal else 0
    room = min(width * n / goal, width - gap_min) if to_go else width
    widths = _spine_widths([_pages(b) for b in books], room)
    names = [_spine_title(b.title, w, max(84 + (b.id * 37) % 27, w * 2.5)) for b, w in zip(books, widths, strict=True)]
    base = max([112, *(h + 2 for _, _, h in names)])
    used = sum(widths)
    if to_go and used + gap_min > width:
        gap_min = GAP_SCROLLED
    total = max(width, used + (gap_min if to_go else 0))

    shade, fill = _spine_shading()
    body, x = [shade if books else ""], 0.0
    for b, w, (lines, size, h) in zip(books, widths, names, strict=True):
        colour = spine_colour(b.id)
        spine = (_rect(x, base - h, w, h, colour, ' rx="1.5"', cls="spine-book")
                 + _rect(x, base - h, w, h, fill, ' rx="1.5"'))
        for i, line in enumerate(lines):
            across = x + w / 2 + ((len(lines) - 1) / 2 - i) * size * 1.12  # turned: the first line is on the right
            spine += (f'<text transform="translate({_n(across)} {_n(base - h / 2)}) rotate(90)" y="{_n(size * .32)}" '
                      f'text-anchor="middle" {SERIF} font-size="{_n(size)}" fill="{text_on(colour)}">'
                      f"{escape(line)}</text>")
        body.append(_tip(b.title, spine))
        x += w

    label = f"{_count(n, 'book')} finished" if n or goal else "No books finished yet"
    if to_go:
        label += f", {to_go} to go"
        left = x + (gap_margin if n else .75)
        right, top = total - .75, base - 88
        body.append(f'<path d="M{_n(left)} {base}V{top + 3}Q{_n(left)} {top} {_n(left + 3)} {top}H{_n(right - 3)}'
                    f'Q{_n(right)} {top} {_n(right)} {top + 3}V{base}" fill="none" stroke="{MUTED}" '
                    'stroke-width="1.5" stroke-dasharray="4 3" opacity=".6"/>')
        cx, cy, text = (left + right) / 2, (top + base) / 2, f"{to_go} to go"
        turn = "" if right - left >= _text_width(text, 12.5) + 6 else f' transform="rotate(90 {_n(cx)} {_n(cy)})"'
        body.append(_label(cx, cy + 4, text, 12.5, extra=turn))
    body.append(_rect(0, base, total, board, BOARD, ' rx="1"'))
    body.append(_rect(1, base + board, total - 2, 1.5, "#000", ' opacity=".1"'))
    overfull = total > width
    return _svg(total, base + board + 3, label, "".join(body), "shelf overfull" if overfull else "shelf",
                fluid=not overfull)


# ---- day books -----------------------------------------------------------------------

def month_books(days: list[DayBook], today: date, month: date | None = None) -> str:
    """One month of day books, this one unless another is given."""
    step, w, height = 38.0, 32.5, 204.0
    first = (month or today).replace(day=1)
    last = (first + timedelta(days=31)).replace(day=1) - timedelta(days=1)
    offset = first.weekday()
    rows = max(5, math.ceil((offset + last.day) / 7))
    pitch = (height + 6) / rows if rows == 5 else (height + 5) / rows  # always the same height
    h = height - pitch * (rows - 1)
    known = {d.day: d for d in days}
    body, read_days, guessed = [], 0, False
    for i in range(last.day):
        day = first + timedelta(days=i)
        x, y = (offset + i) % 7 * step, (offset + i) // 7 * pitch
        entry = known.get(day)
        cls, tip = "day", _date(day)
        read_days += bool(entry and entry.read and day <= today)
        if entry and entry.estimated and day <= today:
            guessed = True
            number = fmt_num(_whole(entry.estimated))
            cell = _filled_book(x, y, w, h) + _label(x + w / 2, y + h / 2 + 4, number, 12.5 if len(number) < 4 else 9)
            tip += f": about {number} page" + ("" if number == "1" else "s") + ", estimated"
        elif entry and entry.filled and day <= today:  # filled in, with pages that can't be worked out
            guessed = True
            cell = _filled_book(x, y, w, h)
            tip += ": filled in"
        elif entry and entry.read and day <= today:
            level = day_level(entry.pages)
            cell = _day_book(x, y, w, h, level)
            if entry.pages:
                number = fmt_num(_whole(entry.pages))
                size = 12.5 if len(number) < 4 else 9
                cell += _label(x + w / 2 + 2.5, y + h / 2 + 4, number, size, text_on(DAY_LEVELS[level - 1]),
                               ' font-weight="600"')
                tip += f": {number} page" + ("" if number == "1" else "s")
            else:
                tip += ": read"
        else:
            if day == today:
                cls = "today"
            cell = _outline(x, y, w, h, dark=day == today) + _label(x + w / 2, y + h / 2 + 4, str(day.day))
        body.append(f'<g class="{cls}"><title>{tip}</title>{cell}</g>')
    label = f"{first:%B %Y}: {_count(read_days, 'day')} with reading" + (", some days estimated" if guessed else "")
    return _svg(step * 6 + w, height, label, "".join(body), "month-books")


def week_books(days: list[DayBook], today: date) -> str:
    step, w, pitch, h = 25, 21, 27, 24
    if not days:
        return _svg(WIDTH, 1, "No reading days", "", "week-books")
    first, last = min(d.day for d in days), max(d.day for d in days)
    monday = first - timedelta(days=first.weekday())
    body, read_days = [], 0
    for d in days:
        x, y = (d.day - monday).days // 7 * step, d.day.weekday() * pitch
        read = d.read and d.day <= today
        read_days += read
        is_today = d.day == today and not read
        tip = _date(d.day)
        if read and d.filled:
            cell = _filled_book(x, y, w, h)
            tip += ": filled in"
        else:
            cell = (_outline(x, y, w, h, dark=True) if is_today
                    else _day_book(x, y, w, h, day_level(d.pages) if read else 0))
        if read and not d.filled:
            tip += f": {_count(_whole(d.pages), 'page')}" if d.pages else ": read"
        body.append(f'<g class="{"today" if is_today else "day"}"><title>{tip}</title>{cell}</g>')
    columns = (last - monday).days // 7 + 1
    so_far, until = sum(d.day <= today for d in days), min(last, today)
    label = f"Read on {read_days} of {_count(so_far, 'day')}, {_date(first)} to {_date(until)} {until.year}"
    return _svg((columns - 1) * step + w, 6 * pitch + h, label, "".join(body), "week-books")


def day_legend() -> str:
    """What the colours of the day books mean."""
    books = "".join(_day_book(76 + i * 20, 0, 15, 17, i + 1) for i in range(4))
    start = ' style="text-anchor:start"'
    words = _label(0, 13, "Few pages", 13.5, extra=start) + _label(161, 13, "100 or more", 13.5, extra=start)
    return _svg(250, 18, "Darker means more pages, from a few to 100 or more", words + books, "day-legend")


# ---- piles and rows ------------------------------------------------------------------

def _lying(x: float, y: float, w: float, h: float, colour: str) -> str:
    """A book lying flat, spine towards you, with a hair of air above the next one."""
    thick = h - min(1.0, h * .25)
    bands = "".join(_rect(bx, y, 1.2, thick, "#fff", ' opacity=".4"') for bx in (x + 3, x + w - 4.2)) if h > 5 else ""
    return _rect(x, y, w, thick, colour, f' rx="{_n(min(1.5, thick / 3))}"', cls="lying") + bands


def piles(groups: list[tuple[str, list[models.Book]]], letters: bool = False) -> str:
    """One pile per named group. letters prints only the first letter of each name, as for months."""
    shown = [name[:1] if letters else name for name, _ in groups]
    tallest_allowed, top = 130, 2
    slot = WIDTH / max(1, len(groups))
    w = min(46.0, slot * .8)
    thickness = [[max(5.0, _pages(b) / 27) for b in books] for _, books in groups]
    tallest = max((sum(t) for t in thickness), default=0)
    scale = min(1.0, tallest_allowed / tallest) if tallest else 1.0
    base = top + tallest * scale
    widest = max((_text_width(name, 11.5) for name in shown), default=0)
    every = math.ceil((widest + 10) / slot)  # many years: name only some of them
    body = []
    for i, (name, (_, books), heights) in enumerate(zip(shown, groups, thickness, strict=True)):
        cx, y = slot * (i + .5), base
        for j, (b, t) in enumerate(zip(books, heights, strict=True)):
            y -= t * scale
            nudge = (0, 1.5, -1)[j % 3] * w / 23 * .8
            body.append(_tip(b.title, _lying(cx - w / 2 + nudge, max(0.0, y), w, t * scale, spine_colour(b.id))))
        if (len(groups) - 1 - i) % every == 0:
            body.append(_label(min(cx, WIDTH - _text_width(name, 13) / 2), base + 19, name))
    body.append(_rect(0, base, WIDTH, 1.5, INK))
    counts = ", ".join(f"{name} {len(books)}" for name, books in groups if books)
    label = f"Books finished: {counts}" if counts else "No books finished"
    return _svg(WIDTH, base + 24, label, "".join(body), "piles")


def row_of_books(n: int, colour: str, most: int | None = None) -> str:
    """Books side by side, wrapping. Give rows shown together the same `most`, the longest row's count,
    so a book is the same size in each."""
    step, w, h, pitch, max_lines = 13.2, 10.5, 26, 30, 6
    per_line = max(22, math.ceil(max(n, most or 0) / max_lines))
    lines = max(1, math.ceil(n / per_line))
    body = "".join(_small_book(i % per_line * step, i // per_line * pitch, w, h, colour) for i in range(n))
    return _svg(per_line * step - (step - w), (lines - 1) * pitch + h, _count(n, "book"), body, "book-row")


# ---- speed ---------------------------------------------------------------------------

def speed_columns(speeds: list[tuple[float, bool]]) -> str:
    """Each book stands on its pages an hour, in steps of 10. Fiction is dark, non-fiction light."""
    if not speeds:
        return _svg(WIDTH, 1, "No timed books", "", "speed-columns")
    bins: dict[int, list[bool]] = defaultdict(list)
    for speed, nonfiction in speeds:
        bins[int(speed // 10)].append(nonfiction)
    low, high = min(bins), max(bins)
    while high - low < 7:  # a few empty steps either side keep the books small
        high += 1
        if high - low < 7 and low > 0:
            low -= 1
    slot = WIDTH / (high - low + 1)
    most = max(map(len, bins.values()))
    abreast = 1
    while True:  # stand books side by side before a column gets too tall
        w = min(18.0, slot * .8 / abreast - 1.5) if abreast > 1 else min(18.0, slot * .75)
        h = w * 21 / 18
        pitch = h + min(4.0, w * .22)
        rows = math.ceil(most / abreast)
        if rows * pitch <= 160 or w < 2:
            break
        abreast += 1
    base = rows * pitch
    every = math.ceil((_text_width(str(high * 10), 11.5) + 6) / slot)
    body = []
    for k in range(low, high + 1):
        cx = (k - low + .5) * slot
        across = min(abreast, len(bins.get(k, [])))
        left = cx - (across * (w + 1.5) - 1.5) / 2
        for i, nonfiction in enumerate(sorted(bins.get(k, []))):
            body.append(_small_book(left + i % abreast * (w + 1.5), base - (i // abreast + 1) * pitch + 1, w, h,
                                    DAY_LEVELS[1 if nonfiction else 3]))
        if k % every == 0:
            body.append(_label(cx, base + 19, str(k * 10)))
    body.append(_rect(0, base + .5, WIDTH, 1.5, INK))
    fastest, slowest = max(s for s, _ in speeds), min(s for s, _ in speeds)
    label = f"{_count(len(speeds), 'book')} by pages an hour, from {round(slowest)} to {round(fastest)}"
    return _svg(WIDTH, base + 24, label, "".join(body), "speed-columns")


# ---- spines for authors and lengths --------------------------------------------------

def author_spines(books: list[models.Book]) -> str:
    h = 24
    widths = [max(6.0, _pages(b) / 24) for b in books]
    scale = min(1.0, WIDTH / sum(widths)) if widths else 1.0
    body, x = [], 0.0
    for b, full in zip(books, widths, strict=True):
        w = full * scale
        seen = w - min(1.5, w * .2)
        body.append(_tip(b.title, _rect(x, 0, seen, h, spine_colour(b.id), f' rx="{_n(min(2.0, seen / 4))}"',
                                        cls="spine-book")
                         + "".join(_rect(x, y, seen, 1.2, "#fff", ' opacity=".4"') for y in (3.5, 19))))
        x += w
    return _svg(WIDTH, h, _count(len(books), "book"), "".join(body), "author-spines")


def length_spines(items: list[tuple[int, int]]) -> str:
    base, h = 106, 104
    if not items:
        return _svg(WIDTH, 1, "No books with page counts", "", "length-spines")
    colours = ["#8B9096", "#A65F43", "#2F4560"]
    slot = WIDTH / len(items)
    k = min(1 / 9, min(80.0, slot * .8) / max(1, *(pages for _, pages in items)))
    shade, fill = _spine_shading()
    body = [shade]
    for i, (year, pages) in enumerate(items):
        w, cx, colour = max(14.0, pages * k), slot * (i + .5), colours[(i - len(items)) % 3]
        body.append(_rect(cx - w / 2, base - h, w, h, colour, ' rx="1.5"', cls="spine-book")
                    + _rect(cx - w / 2, base - h, w, h, fill, ' rx="1.5"')
                    + f'<text transform="translate({_n(cx)} {_n(base - h / 2)}) rotate(90)" y="4.8" '
                      f'text-anchor="middle" {SERIF} font-size="{15 if w >= 18 else 11}" fill="{text_on(colour)}">'
                      f"{year}</text>")
        body.append(_label(cx, base + 28, _count(pages, "page"), 13.5, INK, ' font-weight="600"'))
    body.append(_rect(0, base, WIDTH, 7, BOARD, ' rx="1"'))
    body.append(_rect(1, base + 7, WIDTH - 2, 1.5, "#000", ' opacity=".1"'))
    label = "Average book: " + ", ".join(f"{_count(pages, 'page')} in {year}" for year, pages in items)
    return _svg(WIDTH, base + 34, label, "".join(body), "length-spines")


# ---- pages a month -------------------------------------------------------------------

def month_pages(data: list[MonthPages]) -> str:
    base, tallest, w = 92, 90, 17
    slot = WIDTH / 12
    totals = [m.actual + m.estimated for m in data]
    peak = max(totals, default=0)
    body = []
    for i, (m, pages) in enumerate(zip(data, totals, strict=True)):
        cx, name = slot * (i + .5), f"{date(2000, m.month, 1):%b}"
        if pages > 0:
            h = max(1.5, pages / peak * tallest)
            tip = f"{name}: {_count(max(1, round(pages)), 'page')}"
            if m.estimated:
                tip += ", some estimated" if m.actual else ", estimated"
            colour = DAY_LEVELS[3 if i == totals.index(peak) else 1]
            body.append(_tip(tip, _rect(cx - w / 2, base - h, w, h, colour, f' rx="{_n(min(2.0, h / 2))}"')))
        body.append(_label(cx, base + 18, name[0]))
    body.append(_rect(0, base, WIDTH, 1, LINE))
    label = f"Pages each month, {fmt_num(max(1, round(sum(totals))) if peak else 0)} in total"
    if peak:
        label += f", most in {date(2000, data[totals.index(peak)].month, 1):%B}"
    return _svg(WIDTH, base + 23, label, "".join(body), "month-pages")


def year_pages(items: list[tuple[int, float]], selected: int | None) -> str:
    """The pages of each year as bars to one scale, the selected year dark."""
    if not items:
        return _svg(WIDTH, 1, "No pages", "", "year-pages")
    pitch, h, left = 27, 15, 44
    numbers = [fmt_num(max(1, round(pages))) for _, pages in items]
    room = WIDTH - left - max(_text_width(n, 13.5) for n in numbers) - 10
    most = max(pages for _, pages in items)
    start = ' style="text-anchor:start"'
    body = []
    for i, ((year, pages), number) in enumerate(zip(items, numbers, strict=True)):
        y, w = i * pitch, max(2.0, pages / most * room)
        body.append(_label(0, y + 12.5, str(year), 13.5, extra=start)
                    + _rect(left, y, w, h, DAY_LEVELS[3 if year == selected else 1], f' rx="{_n(min(2.0, w / 2))}"')
                    + _label(left + w + 8, y + 12.5, number, 13.5, INK, start))
    label = "Pages each year: " + ", ".join(f"{year} {n}" for (year, _), n in zip(items, numbers, strict=True))
    return _svg(WIDTH, (len(items) - 1) * pitch + h + 2, label, "".join(body), "year-pages")


# ---- covers --------------------------------------------------------------------------

def _title_lines(title: str, room: float) -> tuple[float, list[str]]:
    """The largest size at which whole words fit on four lines; past that, a small size with cuts."""
    def wrap(size: float) -> list[str]:
        lines: list[str] = []
        for word in title.split():
            if lines and _text_width(f"{lines[-1]} {word}", size) <= room:
                lines[-1] += f" {word}"
            else:
                lines.append(word)
        return lines

    for size in (18.5, 16.5, 14.5):
        lines = wrap(size)
        if len(lines) <= 4 and all(_text_width(line, size) <= room for line in lines):
            return size, lines
    if len(lines) > 4:
        lines = lines[:3] + [" ".join(lines[3:])]
    return size, [_cut(line, room, size) for line in lines]


def _cover_shape(which: int, colour: str) -> str:
    if which == 0:
        return (f'<circle cx="104" cy="164" r="38" fill="{colour}" opacity=".22"/>'
                f'<circle cx="68" cy="182" r="38" fill="{colour}" opacity=".16"/>')
    if which == 1:
        return f'<path d="M0 190L50 132L88 176L118 146L160 198V240H0Z" fill="{colour}" opacity=".2"/>'
    if which == 2:
        waves = "".join(f"M0 {y}Q80 {y - 24} 160 {y}" for y in range(150, 223, 18))
        return f'<path d="{waves}" fill="none" stroke="{colour}" stroke-width="3" opacity=".28"/>'
    return f'<rect x="44" y="124" width="72" height="160" rx="36" fill="{colour}" opacity=".2"/>'


def drawn_cover(book: models.Book) -> str:
    """Fills its container, as a cover image would. The container gives the size, shadow and corners."""
    colour = spine_colour(book.id)
    ink = text_on(colour)
    size, lines = _title_lines(book.title, 126)
    shade, fill = _cover_shading()
    text = "".join(f'<text x="21" y="{_n(40 + i * size * 1.2)}" {SERIF} font-size="{_n(size)}" fill="{ink}">'
                   f"{escape(line)}</text>" for i, line in enumerate(lines))
    # The shape moves on after each round of colours, so equal colours still differ.
    body = (shade + _rect(0, 0, 160, 240, colour) + _cover_shape((book.id + book.id // 8) % 4, ink)
            + _rect(0, 0, 160, 240, fill) + text)
    return ('<svg class="drawn-cover" width="100%" height="100%" viewBox="0 0 160 240" style="display:block" '
            f'preserveAspectRatio="xMidYMid slice" role="img" aria-label="{escape(f"Cover of {book.title}".strip())}" '
            f'xmlns="http://www.w3.org/2000/svg">{body}</svg>')


BOOK_THIN, BOOK_THICK = 9, 28  # px


def written_book(name: str, years: str, pages: int, title: str = "Retellings") -> str:
    """The reader's own book, standing half turned. Every page makes it a little thicker, up to BOOK_THICK."""
    thick = BOOK_THIN + (BOOK_THICK - BOOK_THIN) * pages / (pages + 300)
    side, low = 100 + thick, 7 + thick * .24    # the back cover's edge, leaning away
    inner = 104 + (thick - 4) * .81             # the page block ends inside it
    colour = DAY_LEVELS[3]
    shade, fill = _cover_shading()
    front = "M8 13L104 7V183L8 177Z"
    back = f"M100 7L{_n(side)} {_n(low)}V{_n(190 - low)}L100 183Z"
    body = [shade, _path(back, colour), _path(back, "#000", .35),
            _path(f"M104 11L{_n(inner)} {_n(11 + (inner - 104) * .3)}V{_n(179 - (inner - 104) * .3)}L104 179Z", WHITE)]
    body += [f'<path d="M{x} {_n(11 + (x - 104) * .3)}V{_n(179 - (x - 104) * .3)}" stroke="{LINE}" stroke-width=".8"/>'
             for x in range(107, math.ceil(inner - 1), 3)]
    body += [_path(front, colour), _path(front, fill)]

    def on_cover(text: str, y: float, size: float, smallest: float) -> str:
        """Text on the turned cover: narrower, and leaning with its edges. y is 0 to 1 down the cover."""
        while size > smallest and _text_width(text, size) > 122:
            size -= 1
        slope, x = (12 * y - 6) / 96, 11
        across, down = .6, .71
        top = 13 + 164 * y + slope * x
        return (f'<text transform="matrix({across} {slope * across:.4f} 0 {down} {8 + x} {_n(top)})" {SERIF} '
                f'font-size="{_n(size)}" fill="{WHITE}">{escape(_cut(text, 122, size))}</text>')

    if title:
        body.append(on_cover(title, .21, 25, 16))
    if name:
        body.append(on_cover(name, .3, 14, 11))
    if years:
        body.append(f'<path d="M19 {_n(154.5)}L93 {_n(157.8)}" stroke="{WHITE}" stroke-width=".8" opacity=".5"/>')
        body.append(on_cover(years, .94, 13, 11))
    label = f"{title or 'A book'}" + (f" by {name}" if name else "") + (f", {years}" if years else "")
    return _svg(134, 190, label, "".join(body), "written-book")


def _path(d: str, fill: str, opacity: float = 1) -> str:
    return f'<path d="{d}" fill="{fill}"' + (f' opacity="{opacity}"' if opacity < 1 else "") + "/>"
