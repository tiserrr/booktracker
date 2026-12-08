from datetime import date

import pytest
import sqlalchemy as sa

from app import models
from app.domain import library
from app.domain.library import BookIn


def _book(**kw):
    data = {"title": "Dune", "authors": "Frank Herbert", "kind": "fiction"} | kw
    return BookIn(**data)


def test_create_book_creates_series_once(db, user):
    a = library.create_book(db, user, _book(series_name="Dune", series_number=1))
    b = library.create_book(db, user, _book(title="Dune Messiah", series_name="dune", series_number=2))
    assert a.series_id == b.series_id
    assert db.scalar(sa.select(sa.func.count()).select_from(models.Series)) == 1


def test_default_unit_by_format(db, user):
    assert library.default_unit(library.create_book(db, user, _book(format="audio"))) == "minutes"
    assert library.default_unit(library.create_book(db, user, _book(format="ebook"))) == "pages"
    assert library.default_unit(library.create_book(db, user, _book())) == "pages"


def test_start_read_uses_default_unit_and_shelf(db, user):
    book = library.create_book(db, user, _book(format="audio"))
    assert library.shelf(book) == "want"
    read = library.start_read(db, user, book.id, date(2026, 12, 1))
    assert read.progress_unit == "minutes" and read.status == "reading"
    db.refresh(book)
    assert library.shelf(book) == "reading"


def test_finish_sets_date_and_rating(db, user):
    book = library.create_book(db, user, _book())
    read = library.start_read(db, user, book.id, date(2026, 12, 1))
    read = library.change_read_status(db, user, read.id, "finish", date(2026, 12, 9), rating=4.5)
    assert read.status == "finished" and read.finished_on == date(2026, 12, 9) and read.rating == 4.5


@pytest.mark.parametrize("rating", [0, 5.2, 3.3])
def test_rating_must_be_half_steps_0_5_to_5(auth_client, rating):
    bid = auth_client.post("/api/v1/books", json=_book().model_dump()).json()["id"]
    rid = auth_client.post(f"/api/v1/books/{bid}/reads", json={"started_on": "2026-12-01"}).json()["id"]
    r = auth_client.post(f"/api/v1/reads/{rid}/finish", json={"on": "2026-12-09", "rating": rating})
    assert r.status_code == 422


def test_resume_only_from_paused(db, user):
    book = library.create_book(db, user, _book())
    read = library.start_read(db, user, book.id, date(2026, 12, 1))
    library.change_read_status(db, user, read.id, "finish", date(2026, 12, 2))
    with pytest.raises(library.InvalidTransition):
        library.change_read_status(db, user, read.id, "resume", date(2026, 12, 3))


def test_resume_api_conflict_is_409(auth_client):
    bid = auth_client.post("/api/v1/books", json=_book().model_dump()).json()["id"]
    rid = auth_client.post(f"/api/v1/books/{bid}/reads", json={"started_on": "2026-12-01"}).json()["id"]
    assert auth_client.post(f"/api/v1/reads/{rid}/resume", json={"on": "2026-12-02"}).status_code == 409


def test_read_again_creates_second_read(db, user):
    book = library.create_book(db, user, _book())
    r1 = library.start_read(db, user, book.id, date(2025, 1, 1))
    library.change_read_status(db, user, r1.id, "finish", date(2025, 2, 1))
    db.refresh(book)
    assert library.shelf(book) == "finished"
    library.start_read(db, user, book.id, date(2026, 12, 1))
    db.refresh(book)
    assert len(book.reads) == 2 and library.shelf(book) == "reading"


def test_several_books_can_be_reading(db, user):
    for t in ("A", "B", "C"):
        b = library.create_book(db, user, _book(title=t))
        library.start_read(db, user, b.id, date(2026, 12, 1))
    assert len(library.search_books(db, user, "", "reading")) == 3


def test_other_users_book_is_404(auth_client, other_client):
    bid = auth_client.post("/api/v1/books", json=_book().model_dump()).json()["id"]
    assert other_client.get(f"/api/v1/books/{bid}").status_code == 404
    assert other_client.patch(f"/api/v1/books/{bid}", json=_book(title="X").model_dump()).status_code == 404
    assert other_client.post(f"/api/v1/books/{bid}/reads", json={"started_on": "2026-12-01"}).status_code == 404
    assert other_client.delete(f"/api/v1/books/{bid}").status_code == 404
    assert other_client.get("/api/v1/books").json() == []
    assert auth_client.get(f"/api/v1/books/{bid}").status_code == 200


def test_other_users_read_is_404(auth_client, other_client):
    bid = auth_client.post("/api/v1/books", json=_book().model_dump()).json()["id"]
    rid = auth_client.post(f"/api/v1/books/{bid}/reads", json={"started_on": "2026-12-01"}).json()["id"]
    assert other_client.post(f"/api/v1/reads/{rid}/pause", json={"on": "2026-12-02"}).status_code == 404


def test_search_is_unicode_case_insensitive(db, user):
    library.create_book(db, user, _book(title="Сліпобачення", authors="Пітер Воттс"))
    library.create_book(db, user, _book(title="Messiah", series_name="Dune"))
    assert [b.title for b in library.search_books(db, user, "сліпо", None)] == ["Сліпобачення"]
    assert [b.title for b in library.search_books(db, user, "ВОТТС", None)] == ["Сліпобачення"]
    assert [b.title for b in library.search_books(db, user, "DUNE", None)] == ["Messiah"]


def test_update_and_delete_book(auth_client):
    bid = auth_client.post("/api/v1/books", json=_book().model_dump()).json()["id"]
    r = auth_client.patch(f"/api/v1/books/{bid}", json=_book(title="Dune (new)", total_pages=600).model_dump())
    assert r.json()["title"] == "Dune (new)" and r.json()["total_pages"] == 600
    assert auth_client.delete(f"/api/v1/books/{bid}").status_code == 204
    assert auth_client.get(f"/api/v1/books/{bid}").status_code == 404
