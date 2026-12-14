import httpx
import pytest

from app.domain import coverfix
from app.domain.openlibrary import BookCandidate
from tests.factories import make_book as _make


def make_book(db, user, title, authors):
    b = _make(db, user, title=title)
    b.authors = authors
    return b

@pytest.fixture(autouse=True)
def no_wikidata(monkeypatch):
    """Tests that want the original-edition step patch it themselves."""
    monkeypatch.setattr(coverfix, "original_works", lambda *a: [])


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


def _book(db, user, title, authors):
    return make_book(db, user, title, authors)


def test_matches_across_scripts_and_spellings(db, user):
    backman = _book(db, user, "Моя бабуся просить їй вибачити", "Fredrik Backman")
    assert coverfix.is_match(backman, _cand("Моя бабуся просить їй вибачити", "Фредрік Бакман"))
    clear = _book(db, user, "Атомні звички. Легкий і перевірений спосіб набути корисних зв...", "James Clear")
    assert coverfix.is_match(clear, _cand("Атомні звички. Легкий і перевірений спосіб набути корисних звичок", "Джеймс Клір"))
    kahneman = _book(db, user, "Мислення швидке й повільне", "Daniel Kahneman")
    assert coverfix.is_match(kahneman, _cand("Мислення, швидке і повільне", "Деніел Канеман"))
    sanderson = _book(db, user, "Шлях королів (Хроніки Буресвітла #1)", "Brandon Sanderson")
    assert coverfix.is_match(sanderson, _cand("Шлях королів", "Брендон Сандерсон"))
    frankl = _book(db, user, "Лікар та душа. Основи логотерапії", "Viktor E. Frankl, Віктор Франкл, Любомир Шерстюк")
    assert coverfix.is_match(frankl, _cand("Лікар та душа", "Віктор Франкл"))


def test_rejects_russian_and_wrong_books(db, user):
    piranesi = _book(db, user, "Піранезі", "Сюзанна Кларк")
    assert not coverfix.is_match(piranesi, _cand("Пиранези", "Сюзанна Кларк"))
    asimov = _book(db, user, "Фундація", "Isaac Asimov")
    assert not coverfix.is_match(asimov, _cand("Фундація українознавчих студій в Австралії", "Василь Шендеровський"))
    assert not coverfix.is_match(asimov, _cand("Фундація", "Василь Шендеровський"))
    yanagihara = _book(db, user, "Маленьке життя", "Hanya Yanagihara")
    assert not coverfix.is_match(yanagihara, _cand("Маленьке життя", "Oleksandr Zhovna"))
    assert coverfix.is_match(yanagihara, _cand("Маленьке життя", "Ганья Янаґігара"))


def test_google_is_searched_by_title(db, user, tmp_path):
    seen = []

    def h(req):
        if req.url.host == "www.googleapis.com":
            seen.append(req.url.params["q"])
            return httpx.Response(200, json={"items": [{"id": "g1", "volumeInfo": {
                "title": "Шлях королів", "authors": ["Брендон Сандерсон"], "imageLinks": {"thumbnail": "x"}}}]})
        if req.url.host == "openlibrary.org":
            return httpx.Response(200, json={"docs": []})
        return httpx.Response(200, headers={"content-type": "image/jpeg"}, content=JPEG)

    b = _book(db, user, "Шлях королів (Хроніки Буресвітла #1)", "Brandon Sanderson")
    db.commit()
    rep = coverfix.fix_covers(db, user, tmp_path, httpx.Client(transport=httpx.MockTransport(h)), "KEY", dry_run=False)
    assert rep.found == 1 and b.cover_path
    assert seen[0] == 'intitle:"Шлях королів"'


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


def test_falls_back_to_original_edition(db, user, tmp_path, monkeypatch):
    from app.domain import wikidata
    searched = []

    def h(req):
        if req.url.host == "openlibrary.org":
            q = req.url.params.get("q", "")
            searched.append(q)
            if "Shadow of the Wind" in q:
                return httpx.Response(200, json={"docs": [
                    {"title": "The Shadow of the Wind", "author_name": ["Carlos Ruiz Zafón"], "cover_i": 7}]})
            return httpx.Response(200, json={"docs": []})
        if req.url.host == "www.googleapis.com":
            return httpx.Response(200, json={})
        return httpx.Response(200, headers={"content-type": "image/jpeg"}, content=JPEG)

    monkeypatch.setattr(coverfix, "original_works", lambda title, authors, client: [
        wikidata.Work(titles=["The Shadow of the Wind", "La sombra del viento"], author="Carlos Ruiz Zafón")])
    b = _book(db, user, "Тінь вітру", "Карлос Руїс Сафон")
    db.commit()
    rep = coverfix.fix_covers(db, user, tmp_path, httpx.Client(transport=httpx.MockTransport(h)), "KEY", dry_run=False)
    assert rep.found == 1 and b.cover_path
    assert rep.originals == ["Тінь вітру → The Shadow of the Wind"]
    assert "The Shadow of the Wind Carlos Ruiz Zafón" in searched


def test_original_edition_not_tried_when_direct_match(db, user, tmp_path, monkeypatch):
    monkeypatch.setattr(coverfix, "original_works", lambda *a: (_ for _ in ()).throw(AssertionError("called")))
    make_book(db, user, title="Dune", authors="Frank Herbert")
    db.commit()
    rep = coverfix.fix_covers(db, user, tmp_path, _client(), None, dry_run=True)
    assert rep.found == 1 and rep.originals == []
