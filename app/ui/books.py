"""Library, book form, book page and session editing (server-rendered, htmx-enhanced)."""
import math
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.api.books import attach_cover
from app.auth import current_user
from app.db import get_db
from app.domain import booksearch, finish, library, sessions
from app.domain.library import BookIn, InvalidTransition
from app.domain.ownership import NotFound, get_owned
from app.domain.preferences import get_prefs, user_today
from app.domain.progress import last_progress, ordered, pace_and_eta, progress_fraction
from app.domain.sessions import SessionIn
from app.ui.render import render
from app.ui.story import choose, story_reads
from app.ui.when import WhenError, parse_when

router = APIRouter()

SHELVES = [("reading", "Reading"), ("want", "Want"), ("finished", "Finished"), ("paused_abandoned", "Paused")]
BOOK_FIELDS = ("title", "authors", "kind", "total_pages", "total_minutes", "format", "isbn", "publisher",
               "series_name", "series_number", "cover_url")
FIELD_ERRORS = {"title": "Add a title", "kind": "Choose fiction or non-fiction",
                "total_pages": "Pages must be a whole number above 0",
                "total_minutes": "Length must be a whole number of minutes above 0",
                "series_number": "Series number must be 0 or more"}


def _owned(db: Session, model, id: int, user: models.User):
    try:
        return get_owned(db, model, id, user)
    except NotFound:
        raise HTTPException(404, "Not found")


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


# ---- library -------------------------------------------------------------------

def read_summary(book: models.Book, today: date) -> dict:
    """Shelf, position, progress fraction, pace and ETA for a book's latest read; None for what isn't known."""
    read = library.latest_read(book)
    out = {"read": read, "shelf": library.shelf(book), "fraction": None, "pace": None, "eta": None, "last": None}
    if read is None:
        return out
    ss = ordered(read.sessions)
    last = last_progress(ss)
    if last is None or round(last) <= 0:  # "Page 0" and "0% read" are no progress
        return out
    out["last"], fraction = last, progress_fraction(read, ss, book)
    if fraction is not None and round(fraction * 100) > 0:  # never "0%": the position says it better
        out["fraction"] = fraction
    if read.status == "reading":
        out["pace"], out["eta"] = pace_and_eta(read, ss, book, today)
    return out


@router.get("/library", response_class=HTMLResponse)
def library_page(request: Request, shelf: str = "reading", q: str = "",
                 user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    if shelf not in dict(SHELVES):
        shelf = "reading"
    today = user_today(get_prefs(db, user))
    everything = library.search_books(db, user, "", None)
    counts = {k: 0 for k, _ in SHELVES}
    for b in everything:
        s = library.shelf(b)
        counts["paused_abandoned" if s in ("paused", "abandoned") else s] += 1
    books = library.search_books(db, user, q, None if q.strip() else shelf, with_progress=True)
    items = [(b, read_summary(b, today)) for b in books]
    if shelf == "finished" and not q.strip():  # newest first; unknown finish dates last
        items.sort(key=lambda item: item[1]["read"].finished_on or date.min, reverse=True)
    return render(request, db, user, "library.html", "library", shelves=SHELVES, shelf=shelf, q=q,
                  items=items, counts=counts)


# ---- add / edit book --------------------------------------------------------------

def _form_to_book(form) -> tuple[BookIn | None, dict, list[str]]:
    values = {k: (form.get(k) or "").strip() for k in BOOK_FIELDS}
    data = {k: (v if v != "" else None) for k, v in values.items()}
    data["authors"] = data["authors"] or ""
    try:
        return BookIn(**data), values, []
    except ValidationError as e:
        errors = []
        for err in e.errors():
            field = str(err["loc"][0]) if err["loc"] else ""
            msg = FIELD_ERRORS.get(field, f"Check {field.replace('_', ' ')}")
            if msg not in errors:
                errors.append(msg)
        return None, values, errors


def _book_values(b: models.Book) -> dict:
    num = b.series_number
    return {
        "title": b.title, "authors": b.authors or "", "kind": b.kind, "format": b.format or "",
        "total_pages": b.total_pages or "", "total_minutes": b.total_minutes or "", "isbn": b.isbn or "",
        "publisher": b.publisher or "", "series_name": b.series.name if b.series else "",
        "series_number": "" if num is None else (int(num) if float(num).is_integer() else num), "cover_url": "",
    }


LAST_LABEL = {"pages": "Last page", "percent": "Finished at, %", "minutes": "Total length, minutes"}
CURRENT_LABEL = {"pages": "Current page", "percent": "Percent read", "minutes": "Minutes listened"}


def _start_from_form(form, today: date, always: bool) -> tuple[tuple[date, float | None] | None, dict, str | None]:
    """Whether to start reading now, and from when: (start date, where they are now or None), raw values, error.

    A filled-in start date or page always means "reading", whatever else the form says: nobody types them for a
    book they haven't started. `always` is the Start page, where empty fields mean "start today".
    """
    values = {"shelf": (form.get("shelf") or "").strip(),
              "started_on": (form.get("started_on") or "").strip(), "current": (form.get("current") or "").strip()}
    filled = bool(values["started_on"] or values["current"])
    if filled:
        values["shelf"] = "reading"
    if not (always or filled or values["shelf"] == "reading" or form.get("already_started") == "1"):
        return None, values, None
    try:
        started_on = date.fromisoformat(values["started_on"]) if values["started_on"] else today
    except ValueError:
        return None, values, "Choose the date you started reading"
    current = None
    if values["current"]:
        try:
            current = _num_or_none(values["current"])
        except ValueError:
            current = 0
    try:
        library.check_backfill(started_on, current, today)
    except library.BackfillError as e:
        return None, values, str(e)
    return (started_on, current), values, None


def _start(db, user, book_id: int, plan: tuple[date, float | None], today: date) -> None:
    started_on, current = plan
    if current is None:
        library.start_read(db, user, book_id, started_on)
    else:
        library.start_read_backfilled(db, user, book_id, started_on, current, today)


@router.get("/books/new", response_class=HTMLResponse)
def new_book_form(request: Request, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    return render(request, db, user, "book_form.html", "library", book=None,
                  values={"kind": "fiction", "format": "paper"}, errors=[])


@router.post("/books/new")
async def create_book(request: Request, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    form = await request.form()
    today = user_today(get_prefs(db, user))
    data, values, errors = _form_to_book(form)
    plan, started_values, error = _start_from_form(form, today, always=False)
    values |= started_values
    if error:
        errors.append(error)
    elif values["shelf"] not in ("want", "reading"):
        errors.append("Choose Want to read or Reading now")
    if data is None or errors:
        return render(request, db, user, "book_form.html", "library", status_code=422, book=None,
                      values=values, errors=errors)
    book = library.create_book(db, user, data)
    attach_cover(request, db, user, book, data.cover_url)
    if plan:
        _start(db, user, book.id, plan, today)
    return _redirect(f"/books/{book.id}")


@router.get("/books/lookup", response_class=HTMLResponse)
def lookup(request: Request, q: str = "", user: models.User = Depends(current_user),
           db: Session = Depends(get_db)):
    results = []
    if len(q.strip()) >= 2:
        with request.app.state.http_client_factory() as client:
            results = booksearch.search_all(q.strip(), client, request.app.state.settings.google_books_api_key)
    return request.app.state.templates.TemplateResponse(request, "partials/lookup_results.html",
                                                        {"results": results, "q": q.strip()})


@router.get("/books/{book_id}/edit", response_class=HTMLResponse)
def edit_book_form(book_id: int, request: Request, user: models.User = Depends(current_user),
                   db: Session = Depends(get_db)):
    book = _owned(db, models.Book, book_id, user)
    return render(request, db, user, "book_form.html", "library", book=book, values=_book_values(book), errors=[])


@router.post("/books/{book_id}/edit")
async def edit_book(book_id: int, request: Request, user: models.User = Depends(current_user),
                    db: Session = Depends(get_db)):
    book = _owned(db, models.Book, book_id, user)
    data, values, errors = _form_to_book(await request.form())
    if data is None:
        return render(request, db, user, "book_form.html", "library", status_code=422, book=book,
                      values=values, errors=errors)
    library.update_book(db, user, book_id, data)
    attach_cover(request, db, user, book, data.cover_url)
    return _redirect(f"/books/{book_id}")


@router.post("/books/{book_id}/delete")
def delete_book(book_id: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    _owned(db, models.Book, book_id, user)
    library.delete_book(db, user, book_id)
    return _redirect("/library")


# ---- book page -----------------------------------------------------------------------

def _session_rows(read: models.Read) -> list[dict]:
    """Sessions newest first, each with the progress range it covered."""
    rows, prev = [], read.start_value or 0
    for s in ordered(read.sessions):
        start = prev
        if s.progress_end is not None:
            prev = s.progress_end
        rows.append({"s": s, "start": start})
    return list(reversed(rows))


def _finish_values(read: models.Read) -> dict:
    """A finished read's saved answers, for the Edit finish form to start from."""
    log = finish.ending_retelling(read)
    return {"when": "other", "on": read.finished_on.isoformat() if read.finished_on else "",
            "rating": read.rating, "retelling_text": log.retelling_text if log else ""}


def _book_page(request, db, user, book, *, saved=False, notices=(), values=None, error=None, status_code=200,
               view=None, read_id=None):
    """values and error: a Finish or Edit finish form to show again. view, read_id: the Story/Sessions switch."""
    prefs = get_prefs(db, user)
    today = user_today(prefs)
    reads = sorted(book.reads, key=lambda r: (r.started_on or date.min, r.created_at, r.id), reverse=True)
    notes = db.scalars(select(models.Note).where(models.Note.book_id == book.id, models.Note.user_id == user.id)
                       .order_by(models.Note.date.desc(), models.Note.id.desc())).all()
    summary = read_summary(book, today)
    read = summary["read"]
    story = story_reads(book.reads) if prefs.retellings_enabled else []
    view, chosen = choose(story, read, view, read_id)
    finished = read is not None and read.status == "finished"
    if values is None and finished:
        values = _finish_values(read)
    return render(request, db, user, "book.html", "library", status_code=status_code, book=book, summary=summary,
                  reads=[(r, _session_rows(r)) for r in reads], notes=notes, saved=saved,
                  notices=notices, values=values or {}, error=error, story=story, view=view, chosen=chosen,
                  ask_last=read is not None and finish.needs_last(read),
                  ask_retelling=prefs.retellings_enabled and read is not None
                  and (finished or finish.needs_retelling(read)),
                  last_label=LAST_LABEL[read.progress_unit] if read else "")


@router.get("/books/{book_id}", response_class=HTMLResponse)
def book_page(book_id: int, request: Request, saved: int = 0, notice: list[str] = Query([]),
              view: str | None = None, read: str | None = None,
              user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    book = _owned(db, models.Book, book_id, user)
    return _book_page(request, db, user, book, saved=bool(saved), notices=[n[:200] for n in notice[:3]],
                      view=view, read_id=read)


def _start_page(request, db, user, book, values, error=None, status_code=200):
    return render(request, db, user, "start_form.html", "library", status_code=status_code, book=book,
                  values=values, error=error, label=CURRENT_LABEL[library.default_unit(book)])


@router.get("/books/{book_id}/start", response_class=HTMLResponse)
def start_form(book_id: int, request: Request, user: models.User = Depends(current_user),
               db: Session = Depends(get_db)):
    book = _owned(db, models.Book, book_id, user)
    return _start_page(request, db, user, book, {})


@router.post("/books/{book_id}/start")
async def start_reading(book_id: int, request: Request, user: models.User = Depends(current_user),
                        db: Session = Depends(get_db)):
    book = _owned(db, models.Book, book_id, user)
    current = library.latest_read(book)
    if current is not None and current.status in ("reading", "paused"):
        raise HTTPException(409, "This book is already being read")
    today = user_today(get_prefs(db, user))
    plan, values, error = _start_from_form(await request.form(), today, always=True)
    if error:
        return _start_page(request, db, user, book, values, error, status_code=422)
    _start(db, user, book.id, plan, today)
    return _redirect(f"/books/{book.id}")


def _last_from_form(form) -> float | None:
    try:
        last = _num_or_none(form.get("last"))
    except ValueError:
        last = 0
    if last is not None and not 0 < last <= 1_000_000:
        raise finish.FinishError("Enter where the book ends as a number above 0")
    return last


def _finish_form_values(form) -> dict:
    return {k: (form.get(k) or "").strip() for k in ("when", "on", "last", "rating", "retelling_text")}


def _rating_from_form(form) -> float | None:
    value = (form.get("rating") or "").strip()
    try:
        return library.valid_rating(float(value)) if value else None
    except ValueError:
        raise HTTPException(422, "Rating must be 0.5 to 5 in half steps")


@router.post("/reads/{read_id}/finish")
async def finish_reading(read_id: int, request: Request, user: models.User = Depends(current_user),
                         db: Session = Depends(get_db)):
    read = _owned(db, models.Read, read_id, user)
    form = await request.form()
    values = _finish_form_values(form)
    prefs = get_prefs(db, user)
    today = user_today(prefs)
    rating = _rating_from_form(form)
    try:
        finish.finish_read(db, user, read.id, parse_when(form, today), today, rating, _last_from_form(form),
                           values["retelling_text"] if prefs.retellings_enabled else None)
    except InvalidTransition as e:
        raise HTTPException(409, str(e))
    except (WhenError, finish.FinishError) as e:
        return _book_page(request, db, user, read.book, values=values, error=str(e), status_code=422)
    return _redirect(f"/books/{read.book_id}")


@router.post("/reads/{read_id}/finish/edit")
async def edit_finish(read_id: int, request: Request, user: models.User = Depends(current_user),
                      db: Session = Depends(get_db)):
    read = _owned(db, models.Read, read_id, user)
    form = await request.form()
    values = _finish_form_values(form)
    prefs = get_prefs(db, user)
    today = user_today(prefs)
    rating = _rating_from_form(form)
    # A read finished on an unknown date can keep it unknown.
    undated = read.finished_on is None and values["when"] == "other" and not values["on"]
    try:
        finish.edit_finish(db, user, read.id, None if undated else parse_when(form, today), today, rating,
                           _last_from_form(form), form.get("retelling_text") if prefs.retellings_enabled else None)
    except InvalidTransition as e:
        raise HTTPException(409, str(e))
    except (WhenError, finish.FinishError) as e:
        return _book_page(request, db, user, read.book, values=values, error=str(e), status_code=422)
    return _redirect(f"/books/{read.book_id}")


@router.post("/reads/{read_id}/{action}")
def change_status(read_id: int, action: str, user: models.User = Depends(current_user),
                  db: Session = Depends(get_db)):
    if action not in ("pause", "resume", "abandon"):
        raise HTTPException(404, "Not found")
    read = _owned(db, models.Read, read_id, user)
    try:
        library.change_read_status(db, user, read.id, action, user_today(get_prefs(db, user)))
    except InvalidTransition as e:
        raise HTTPException(409, str(e))
    return _redirect(f"/books/{read.book_id}")


# ---- session edit -------------------------------------------------------------------

def _num_or_none(v, cast=float):
    v = (v or "").strip().replace(",", ".")
    if not v:
        return None
    n = cast(v)
    if not math.isfinite(n):
        raise ValueError("not a finite number")
    return n


@router.get("/sessions/{session_id}/edit", response_class=HTMLResponse)
def edit_session_form(session_id: int, request: Request, user: models.User = Depends(current_user),
                      db: Session = Depends(get_db)):
    s = _owned(db, models.ReadingSession, session_id, user)
    return render(request, db, user, "session_form.html", "library", s=s, read=s.read, book=s.read.book,
                  error=None, warnings=[])


@router.post("/sessions/{session_id}/edit")
async def edit_session(session_id: int, request: Request, user: models.User = Depends(current_user),
                       db: Session = Depends(get_db)):
    s = _owned(db, models.ReadingSession, session_id, user)
    prefs = get_prefs(db, user)
    form = await request.form()
    old_text, old_source = s.retelling_text, s.retelling_source
    try:
        minutes = _num_or_none(form.get("duration_minutes"))
        data = SessionIn(
            read_id=s.read_id,
            date=form.get("date") or s.date,
            progress_end=_num_or_none(form.get("progress_end")),
            # Hidden features keep their stored values: toggles never delete data.
            duration_seconds=(round(minutes * 60) if minutes is not None else None) if prefs.track_reading_time
            else s.duration_seconds,
            retelling_text=form.get("retelling_text") if prefs.retellings_enabled else old_text,
        )
        sessions.update_session(db, user, s.id, data)
    except (ValueError, ValidationError, sessions.EmptySession) as e:
        msg = str(e) if isinstance(e, sessions.EmptySession) else "Check the date and numbers"
        db.rollback()
        return render(request, db, user, "session_form.html", "library", status_code=422, s=s, read=s.read,
                      book=s.read.book, error=msg, warnings=[])
    if s.retelling_text == old_text and old_source:
        s.retelling_source = old_source
        db.commit()
    return _redirect(f"/books/{s.read.book_id}")


@router.post("/sessions/{session_id}/delete")
def delete_session(session_id: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    s = _owned(db, models.ReadingSession, session_id, user)
    book_id = s.read.book_id
    sessions.delete_session(db, user, s.id)
    return _redirect(f"/books/{book_id}")
