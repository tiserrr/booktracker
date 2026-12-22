from datetime import date

from app import models


def make_book(db, user, title="Book", kind="fiction", total_pages=None, total_minutes=None, fmt=None,
              series=None, series_number=None, source="app", authors="A"):
    b = models.Book(user_id=user.id, title=title, authors=authors, kind=kind, total_pages=total_pages,
                    total_minutes=total_minutes, format=fmt, tags=[], source=source, series_number=series_number)
    if series is not None:
        b.series_id = series.id
    db.add(b)
    db.flush()
    return b


def make_series(db, user, name):
    s = models.Series(user_id=user.id, name=name)
    db.add(s)
    db.flush()
    return s


def make_read(db, user, book, status="reading", unit="pages", started_on=None, finished_on=None, rating=None,
              source="app", imported_time_seconds=None, start_value=0):
    r = models.Read(user_id=user.id, book_id=book.id, status=status, progress_unit=unit, started_on=started_on,
                    finished_on=finished_on, rating=rating, source=source,
                    imported_time_seconds=imported_time_seconds, start_value=start_value)
    db.add(r)
    db.flush()
    return r


def make_session(db, user, read, on: date, progress=None, duration=None, text=None, source="app",
                 retelling_source=None):
    s = models.ReadingSession(user_id=user.id, read_id=read.id, date=on, progress_end=progress,
                              duration_seconds=duration, retelling_text=text, source=source,
                              retelling_source=retelling_source or ("typed" if text else None))
    db.add(s)
    db.flush()
    return s
