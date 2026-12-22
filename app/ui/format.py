import math

"""Display helpers shared by templates: progress labels, durations, dates."""
from datetime import date


def _num(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else f"{v:g}"


def fmt_minutes(m: float) -> str:
    m = round(m)
    return f"{m // 60}h {m % 60:02d}m" if m >= 60 else f"{m}m"


def fmt_value(v: float | None, unit: str) -> str:
    if v is None:
        return ""
    return {"pages": f"p. {_num(v)}", "percent": f"{_num(v)} %", "minutes": fmt_minutes(v)}.get(unit, _num(v))


def progress_label(start: float | None, end: float | None, unit: str) -> str:
    """'p. 189–212', '45–60 %' or '2h 10m–3h 05m'. A missing start means the beginning."""
    if end is None:
        return ""
    start = start or 0
    if unit == "pages":
        return f"p. {_num(start)}–{_num(end)}"
    if unit == "percent":
        return f"{_num(start)}–{_num(end)} %"
    if unit == "minutes":
        return f"{fmt_minutes(start)}–{fmt_minutes(end)}"
    return f"{_num(start)}–{_num(end)}"


def fmt_duration(seconds: int | None) -> str:
    if not seconds:
        return ""
    m = max(1, round(seconds / 60))
    return f"{m} min" if m < 60 else f"{m // 60}h {m % 60:02d}m"


def fmt_clock(seconds: int | None) -> str:
    """Timer display: 42:05 or 1:02:05."""
    s = int(seconds or 0)
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def fmt_num(v: float | None, digits: int = 0) -> str:
    """8 412 (narrow no-break space) / 31.5 — never 'None' or 'nan'."""
    if v is None or math.isnan(v):
        return "–"
    return f"{v:,.{digits}f}".replace(",", "\u202f")


def fmt_date(d: date | None, today: date | None = None) -> str:
    if d is None:
        return ""
    if today is not None:
        if d == today:
            return "Today"
        if (today - d).days == 1:
            return "Yesterday"
    return f"{d.day} {d:%b}" + (f" {d.year}" if today is None or d.year != today.year else "")


def fmt_pace(pace: float | None, unit: str) -> str:
    if not pace:
        return ""
    if unit == "pages":
        return f"{pace:.0f} pages a day"
    if unit == "percent":
        return f"{pace:.1f} % a day"
    return f"{fmt_minutes(pace)} a day"


def fmt_rating(r: float | None) -> str:
    if r is None:
        return ""
    return "★" * int(r) + ("½" if r % 1 else "")


def cover_url(path: str | None) -> str | None:
    return f"/{path}" if path else None


FILTERS = {
    "progress_label": progress_label, "fmt_clock": fmt_clock, "fmt_num": fmt_num, "fmt_duration": fmt_duration, "fmt_date": fmt_date,
    "fmt_value": fmt_value, "fmt_pace": fmt_pace, "fmt_rating": fmt_rating, "cover_url": cover_url,
}
