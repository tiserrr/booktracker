from datetime import date

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, field_validator
from sqlalchemy.orm import Session

from app import models
from app.auth import current_user
from app.db import get_db
from app.domain import booksearch, finish, googlebooks, library, openlibrary
from app.domain.library import Action, BookIn, Unit
from app.domain.ownership import NotFound, get_owned
from app.domain.preferences import get_prefs, user_today

router = APIRouter()
COVER_HOSTS = {"covers.openlibrary.org", "books.google.com"}


def book_out(b: models.Book) -> dict:
    return {
        "id": b.id, "title": b.title, "authors": b.authors, "kind": b.kind, "format": b.format,
        "total_pages": b.total_pages, "total_minutes": b.total_minutes, "isbn": b.isbn, "publisher": b.publisher,
        "series": b.series.name if b.series else None, "series_number": b.series_number,
        "cover_path": b.cover_path, "shelf": library.shelf(b),
        "reads": [read_out(r) for r in sorted(b.reads, key=lambda r: r.id)],
    }


def read_out(r: models.Read) -> dict:
    return {
        "id": r.id, "book_id": r.book_id, "status": r.status, "progress_unit": r.progress_unit,
        "started_on": r.started_on, "finished_on": r.finished_on, "rating": r.rating,
    }


class ReadIn(BaseModel):
    started_on: date
    unit: Unit | None = None


class StatusIn(BaseModel):
    on: date
    rating: float | None = None

    @field_validator("rating")
    @classmethod
    def _rating(cls, v):
        return library.valid_rating(v)


def _owned_book(db, user, book_id):
    try:
        return get_owned(db, models.Book, book_id, user)
    except NotFound:
        raise HTTPException(404, "Book not found")


@router.get("/books")
def list_books(q: str = "", shelf: str | None = None, user: models.User = Depends(current_user),
               db: Session = Depends(get_db)):
    return [book_out(b) for b in library.search_books(db, user, q, shelf)]


@router.post("/books", status_code=201)
def create_book(data: BookIn, request: Request, user: models.User = Depends(current_user),
                db: Session = Depends(get_db)):
    book = library.create_book(db, user, data)
    attach_cover(request, db, user, book, data.cover_url)
    return book_out(book)


def attach_cover(request: Request, db: Session, user: models.User, book: models.Book, url: str | None) -> None:
    if not url or httpx.URL(url).scheme != "https" or httpx.URL(url).host not in COVER_HOSTS:
        return
    min_bytes = googlebooks.MIN_COVER_BYTES if httpx.URL(url).host == "books.google.com" else 0
    with request.app.state.http_client_factory() as client:
        rel = openlibrary.download_cover(url, request.app.state.settings.data_dir, user.id, client, min_bytes)
    if rel:
        book.cover_path = rel
        db.commit()


@router.get("/lookup")
def lookup(q: str, request: Request, user: models.User = Depends(current_user)):
    if not q.strip():
        return []
    with request.app.state.http_client_factory() as client:
        return [c.__dict__ for c in booksearch.search_all(q, client, request.app.state.settings.google_books_api_key)]


@router.get("/books/{book_id}")
def get_book(book_id: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    return book_out(_owned_book(db, user, book_id))


@router.patch("/books/{book_id}")
def update_book(book_id: int, data: BookIn, request: Request, user: models.User = Depends(current_user),
                db: Session = Depends(get_db)):
    _owned_book(db, user, book_id)
    book = library.update_book(db, user, book_id, data)
    attach_cover(request, db, user, book, data.cover_url)
    return book_out(book)


@router.delete("/books/{book_id}", status_code=204)
def delete_book(book_id: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    _owned_book(db, user, book_id)
    library.delete_book(db, user, book_id)
    return Response(status_code=204)


@router.post("/books/{book_id}/reads", status_code=201)
def start_read(book_id: int, data: ReadIn, user: models.User = Depends(current_user),
               db: Session = Depends(get_db)):
    _owned_book(db, user, book_id)
    return read_out(library.start_read(db, user, book_id, data.started_on, data.unit))


@router.post("/reads/{read_id}/{action}")
def change_status(read_id: int, action: Action, data: StatusIn, user: models.User = Depends(current_user),
                  db: Session = Depends(get_db)):
    try:
        if action == "finish":
            return read_out(finish.finish_read(db, user, read_id, data.on, user_today(get_prefs(db, user)),
                                               data.rating))
        return read_out(library.change_read_status(db, user, read_id, action, data.on, data.rating))
    except NotFound:
        raise HTTPException(404, "Read not found")
    except library.InvalidTransition as e:
        raise HTTPException(409, str(e))
    except finish.FinishError as e:
        raise HTTPException(422, str(e))
