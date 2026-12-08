"""Hand-built SVG charts in the reading-lamp palette. Server-rendered strings, no chart library.

Every chart: role="img" + an aria-label summary, a <title> per mark for hover, a legend when there
are two series, thin marks with rounded data ends and a 2 px surface gap between stacked fills.
Colours: fiction #9C8FD9; non-fiction uses #36A391 for fills (the spec's #5FB3A6 failed the chroma and
lightness checks on the dark panel; #36A391 is the nearest passing step of the same teal).
"""
import math
from datetime import date, timedelta
from html import escape

from app.domain.stats import MonthBooks, MonthPages

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
FICTION, NONFICTION, LAMP = "#9C8FD9", "#36A391", "#F0B44C"
TRACK, BASELINE, LABEL = "rgba(242,233,216,.09)", "rgba(242,233,216,.18)", "#B9B3C9"
SURFACE = "#1F2740"


def _svg(w: int, h: int, label: str, body: str, cls: str) -> str:
    return (f'<svg class="chart {cls}" viewBox="0 0 {w} {h}" role="img" aria-label="{escape(label)}" '
            f'xmlns="http://www.w3.org/2000/svg" preserveAspectRatio="xMidYMid meet">{body}</svg>')


def _plural(n: float, word: str) -> str:
    return f"{n:g} {word}" + ("" if n == 1 else "s")


def _bar(x: float, y: float, w: float, h: float, fill: str, rounded_top: bool = True, extra: str = "") -> str:
    """A bar whose top (data end) is rounded 4px and whose baseline end is square."""
    if h <= 0:
        return ""
    r = min(4.0, w / 2, h) if rounded_top else 0
    d = (f"M{x:.2f},{y + h:.2f} L{x:.2f},{y + r:.2f} Q{x:.2f},{y:.2f} {x + r:.2f},{y:.2f} "
         f"L{x + w - r:.2f},{y:.2f} Q{x + w:.2f},{y:.2f} {x + w:.2f},{y + r:.2f} L{x + w:.2f},{y + h:.2f} Z")
    return f'<path d="{d}" fill="{fill}"{extra}/>'


def _legend(items: list[tuple[str, str, str]], y: float) -> str:
    """items: (label, fill, extra attrs). Text stays in the text ink; the swatch carries identity."""
    out, x = [], 0.0
    for label, fill, extra in items:
        out.append(f'<rect x="{x}" y="{y - 8}" width="10" height="10" rx="2" fill="{fill}"{extra}/>'
                   f'<text x="{x + 15}" y="{y + 1}" class="legend">{escape(label)}</text>')
        x += 24 + len(label) * 6.6
    return "".join(out)


# ---- goal ring ---------------------------------------------------------------------

def goal_ring(finished: int, goal: int | None, size: int = 160) -> str:
    stroke = size * 0.085
    r = (size - stroke) / 2 - 2
    c = size / 2
    circ = 2 * math.pi * r
    body = [f'<circle cx="{c}" cy="{c}" r="{r:.2f}" fill="none" stroke="{TRACK}" stroke-width="{stroke:.2f}"/>']
    if goal:
        arc = circ * min(1.0, finished / goal)
        body.append(f'<circle class="ring-arc" cx="{c}" cy="{c}" r="{r:.2f}" fill="none" stroke="{LAMP}" '
                    f'stroke-width="{stroke:.2f}" stroke-linecap="round" stroke-dasharray="{arc:.2f} {circ:.2f}" '
                    f'transform="rotate(-90 {c} {c})"/>')
        sub, label = f"of {goal} books", f"{finished} of {goal} books finished this year"
    else:
        sub, label = ("book" if finished == 1 else "books") + " this year", f"{_plural(finished, 'book')} finished"
    body.append(f'<text x="{c}" y="{c + size * 0.07:.1f}" text-anchor="middle" class="ring-num" '
                f'font-size="{size * 0.27:.0f}">{finished}</text>')
    body.append(f'<text x="{c}" y="{c + size * 0.2:.1f}" text-anchor="middle" class="ring-sub" '
                f'font-size="{size * 0.075:.0f}">{escape(sub)}</text>')
    return _svg(size, size, label, "".join(body), "goal-ring")


# ---- month bars -------------------------------------------------------------------

W, H, TOP, BOTTOM = 320, 150, 26, 18  # plot frame shared by the bar charts


def _frame_x(i: int) -> tuple[float, float]:
    slot = W / 12
    w = min(16.0, slot * 0.56)
    return i * slot + (slot - w) / 2, w


def _month_labels() -> str:
    return "".join(f'<text x="{_frame_x(i)[0] + _frame_x(i)[1] / 2:.2f}" y="{H - 4}" text-anchor="middle" '
                   f'class="axis">{m[0]}</text>' for i, m in enumerate(MONTHS))


def month_bars(data: list[MonthBooks]) -> str:
    peak = max((m.fiction + m.nonfiction for m in data), default=0)
    scale = (H - TOP - BOTTOM) / max(peak, 1)
    base = H - BOTTOM
    body = [_legend([("Fiction", FICTION, ""), ("Non-fiction", NONFICTION, "")], 10)]
    for i, m in enumerate(data):
        x, w = _frame_x(i)
        nf_h, f_h = m.nonfiction * scale, m.fiction * scale
        gap = 2 if nf_h and f_h else 0
        tip = f"{MONTHS[i]}: {m.fiction} fiction, {m.nonfiction} non-fiction"
        parts = [_bar(x, base - nf_h, w, nf_h, NONFICTION, rounded_top=not f_h),
                 _bar(x, base - nf_h - gap - f_h, w, f_h, FICTION)]
        # Hit target: the whole column, wider than the mark.
        slot = W / 12
        parts.append(f'<rect x="{i * slot:.2f}" y="{TOP}" width="{slot:.2f}" height="{base - TOP}" fill="transparent"/>')
        body.append(f'<g class="bar-group"><title>{tip}</title>{"".join(parts)}</g>')
    body.append(f'<line x1="0" x2="{W}" y1="{base + .5}" y2="{base + .5}" stroke="{BASELINE}"/>')
    body.append(_month_labels())
    total_f, total_n = sum(m.fiction for m in data), sum(m.nonfiction for m in data)
    label = f"Books finished per month: {total_f} fiction and {total_n} non-fiction"
    if peak:
        best = max(range(12), key=lambda i: data[i].fiction + data[i].nonfiction)
        label += f"; most in {MONTHS[best]} ({data[best].fiction + data[best].nonfiction})"
    return _svg(W, H, label, "".join(body), "month-bars")


def pages_bars(data: list[MonthPages]) -> str:
    peak = max((m.actual + m.estimated for m in data), default=0)
    scale = (H - TOP - BOTTOM) / max(peak, 1)
    base = H - BOTTOM
    body = [('<defs><pattern id="hatch" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
            f'<rect width="5" height="5" fill="{LAMP}" fill-opacity=".28"/>'
            f'<line x1="0" y1="0" x2="0" y2="5" stroke="{LAMP}" stroke-width="2"/></pattern></defs>')]
    legend = [("Logged", LAMP, "")]
    if any(m.estimated for m in data):
        legend.append(("Estimated (imported)", "url(#hatch)", ' class="est"'))
    body.append(_legend(legend, 10))
    for i, m in enumerate(data):
        x, w = _frame_x(i)
        a_h, e_h = m.actual * scale, m.estimated * scale
        gap = 2 if a_h and e_h else 0
        total = round(m.actual + m.estimated)
        tip = f"{MONTHS[i]}: {total} pages" + (", estimated" if m.estimated and not m.actual else
                                               f", {round(m.estimated)} estimated" if m.estimated else "")
        parts = [_bar(x, base - a_h, w, a_h, LAMP, rounded_top=not e_h)]
        if e_h:
            parts.append(_bar(x, base - a_h - gap - e_h, w, e_h, "url(#hatch)", extra=' class="est"'))
        slot = W / 12
        parts.append(f'<rect x="{i * slot:.2f}" y="{TOP}" width="{slot:.2f}" height="{base - TOP}" fill="transparent"/>')
        body.append(f'<g class="bar-group"><title>{tip}</title>{"".join(parts)}</g>')
    body.append(f'<line x1="0" x2="{W}" y1="{base + .5}" y2="{base + .5}" stroke="{BASELINE}"/>')
    body.append(_month_labels())
    total = round(sum(m.actual + m.estimated for m in data))
    est = round(sum(m.estimated for m in data))
    label = f"Pages per month: {total} in total" + (f", {est} of them estimated from imported books" if est else "")
    return _svg(W, H, label, "".join(body), "pages-bars")


# ---- reading calendar -------------------------------------------------------------------

def reading_calendar(days: set[date], end: date, weeks: int = 12) -> str:
    """Columns are weeks (Mon–Sun), newest on the right; a filled cell is a day with an app session."""
    cell, gap = 12, 3
    start = end - timedelta(days=end.weekday()) - timedelta(weeks=weeks - 1)
    body = []
    n_on = 0
    for w in range(weeks):
        for d in range(7):
            day = start + timedelta(days=w * 7 + d)
            if day > end:
                continue
            on = day in days
            n_on += on
            body.append(f'<rect class="day{" on" if on else ""}" x="{w * (cell + gap)}" y="{d * (cell + gap)}" '
                        f'width="{cell}" height="{cell}" rx="3" fill="{LAMP if on else TRACK}">'
                        f'<title>{day.day} {MONTHS[day.month - 1]}: {"read" if on else "no reading"}</title></rect>')
    width, height = weeks * (cell + gap) - gap, 7 * (cell + gap) - gap
    label = f"{_plural(n_on, 'reading day')} in the last {weeks} weeks"
    return _svg(width, height, label, "".join(body), "calendar")


# ---- ratings -------------------------------------------------------------------------

def ratings_bars(dist: dict[float, int]) -> str:
    steps = [x / 2 for x in range(1, 11)]
    peak = max(dist.values(), default=0)
    w, h, base = 300, 110, 92
    slot = w / 10
    body = []
    for i, s in enumerate(steps):
        n = dist.get(s, 0)
        bh = (base - 10) * n / max(peak, 1)
        bw = min(16.0, slot * 0.56)
        x = i * slot + (slot - bw) / 2
        body.append(f'<g class="rating-bar"><title>{s:g} stars: {_plural(n, "book")}</title>'
                    f'{_bar(x, base - bh, bw, bh, LAMP)}'
                    f'<rect x="{i * slot:.2f}" y="0" width="{slot:.2f}" height="{base}" fill="transparent"/></g>')
        if s.is_integer():
            body.append(f'<text x="{x + bw / 2:.2f}" y="{h - 4}" text-anchor="middle" class="axis">{s:g}★</text>')
    body.append(f'<line x1="0" x2="{w}" y1="{base + .5}" y2="{base + .5}" stroke="{BASELINE}"/>')
    total = sum(dist.values())
    label = f"Ratings: {_plural(total, 'rated book')}"
    if total:
        label += ", average " + f"{sum(k * v for k, v in dist.items()) / total:.1f} stars"
    return _svg(w, h, label, "".join(body), "ratings")


def month_values(values: list[float], label: str, unit: str, digits: int = 0) -> str:
    """One series per month (words retold, hours read): single hue, so no legend; the section title names it."""
    peak = max(values, default=0)
    scale = (H - TOP - BOTTOM) / (peak or 1)
    base = H - BOTTOM
    body = []
    for i, v in enumerate(values):
        x, w = _frame_x(i)
        slot = W / 12
        body.append(f'<g class="bar-group"><title>{MONTHS[i]}: {v:.{digits}f} {escape(unit)}</title>'
                    f'{_bar(x, base - v * scale, w, v * scale, LAMP)}'
                    f'<rect x="{i * slot:.2f}" y="{TOP}" width="{slot:.2f}" height="{base - TOP}" fill="transparent"/></g>')
    body.append(f'<line x1="0" x2="{W}" y1="{base + .5}" y2="{base + .5}" stroke="{BASELINE}"/>')
    body.append(_month_labels())
    summary = f"{label}: {sum(values):.{digits}f} {unit} in total"
    if peak:
        best = max(range(12), key=lambda i: values[i])
        summary += f", most in {MONTHS[best]}"
    return _svg(W, H, summary, "".join(body), "month-values")
