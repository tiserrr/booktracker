import httpx

from app.domain import coverfix
from app.domain.openlibrary import BookCandidate
from tests.factories import make_book as _make


def make_book(db, user, title, authors):
    b = _make(db, user, title=title)
    b.authors = authors
    return b

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 5000


def _cand(title, authors="", isbn=None, cover="https://covers.openlibrary.org/b/id/1-L.jpg"):
    return BookCandidate(title=title, authors=authors, total_pages=None, isbn=isbn, cover_url=cover, publisher=None)


def test_is_match_cases(db, user):
    b = make_book(db, user, title="Тіні забутих предків", authors="Михайло Коцюбинський")
    b.isbn = "978-966-03-1234-5"
    assert coverfix.is_match(b, _cand("Whatever", isbn="9789660312345"))
    assert coverfix.is_match(b, _cand("Тіні забутих предків: повість", "М. Коцюбинський"))
    assert not coverfix.is_match(b, _cand("Тіні забутих предків", "Інший Автор"))
    assert not coverfix.is_match(b, _cand("Інша книга", "Михайло Коцюбинський"))
    b.authors = ""
    assert coverfix.is_match(b, _cand("Тіні забутих предків!", "Хтось"))


def _client():
    def h(req):
        if req.url.host == "openlibrary.org":
            return httpx.Response(200, json={"docs": [
                {"title": "Wrong book", "author_name": ["Nobody"], "cover_i": 9},
                {"title": "Dune", "author_name": ["Frank Herbert"], "cover_i": 1}]})
        return httpx.Response(200, headers={"content-type": "image/jpeg"}, content=JPEG)
    return httpx.Client(transport=httpx.MockTransport(h))


def test_fix_covers_saves_and_keeps_updated_at(db, user, tmp_path):
    b = make_book(db, user, title="Dune", authors="Frank Herbert")
    miss = make_book(db, user, title="Unknown thing", authors="Anon")
    db.commit()
    db.refresh(b)
    before = b.updated_at
    rep = coverfix.fix_covers(db, user, tmp_path, _client(), None, dry_run=False)
    db.refresh(b)
    assert b.cover_path and (tmp_path / b.cover_path).read_bytes() == JPEG
    assert b.updated_at == before
    assert miss.cover_path is None
    assert rep.found == 1 and rep.skipped == ["Unknown thing — Anon"]


def test_fix_covers_skips_books_with_cover(db, user, tmp_path):
    b = make_book(db, user, title="Dune", authors="Frank Herbert")
    b.cover_path = "covers/1/x.jpg"
    db.commit()
    rep = coverfix.fix_covers(db, user, tmp_path, _client(), None, dry_run=False)
    assert rep.found == 0 and rep.skipped == [] and b.cover_path == "covers/1/x.jpg"


def test_dry_run_saves_nothing(db, user, tmp_path):
    b = make_book(db, user, title="Dune", authors="Frank Herbert")
    db.commit()
    rep = coverfix.fix_covers(db, user, tmp_path, _client(), None, dry_run=True)
    db.refresh(b)
    assert rep.found == 1 and b.cover_path is None and not (tmp_path / "covers").exists()
