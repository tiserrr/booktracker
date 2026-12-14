import httpx

from app.domain import booksearch, googlebooks, openlibrary
from app.domain.openlibrary import BookCandidate

GB_URL = "https://books.google.com/books/content?id={id}&printsec=frontcover&img=1&zoom=1&fife=w600"
VOLUMES = {"items": [{
    "id": "abc123",
    "volumeInfo": {
        "title": "Тіні забутих предків", "authors": ["Михайло Коцюбинський"], "pageCount": 120,
        "publisher": "Фоліо",
        "industryIdentifiers": [{"type": "ISBN_10", "identifier": "9660312345"},
                                {"type": "ISBN_13", "identifier": "9789660312345"}],
        "imageLinks": {"thumbnail": "http://books.google.com/books/content?id=abc123&zoom=1"},
    },
}, {"id": "nocover", "volumeInfo": {"title": "Bare"}}]}
OL_DOC = {"docs": [{"title": "Dune", "author_name": ["Frank Herbert"], "isbn": ["9780441172719"]},
                   {"title": "Other", "isbn": ["111"], "cover_i": 5}]}


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_maps_volume_fields():
    seen = {}

    def h(req):
        seen["url"] = req.url
        return httpx.Response(200, json=VOLUMES)

    res = googlebooks.search_googlebooks("тіні", _client(h), "KEY")
    assert seen["url"].host == "www.googleapis.com" and seen["url"].params["key"] == "KEY"
    assert seen["url"].params["q"] == "тіні"
    assert res[0] == BookCandidate(title="Тіні забутих предків", authors="Михайло Коцюбинський", total_pages=120,
                                   isbn="9789660312345", cover_url=GB_URL.format(id="abc123"), publisher="Фоліо")
    assert res[1].cover_url is None and res[1].isbn is None and res[1].authors == ""


def test_isbn_query():
    seen = {}

    def h(req):
        seen["q"] = req.url.params["q"]
        return httpx.Response(200, json={})

    assert googlebooks.search_googlebooks("978-966-03-1234-5", _client(h), "KEY") == []
    assert seen["q"] == "isbn:9789660312345"


def test_no_key_makes_no_request():
    def h(req):
        raise AssertionError("no request expected")

    assert googlebooks.search_googlebooks("dune", _client(h), None) == []


def test_error_returns_empty():
    assert googlebooks.search_googlebooks("dune", _client(lambda r: httpx.Response(429, json={})), "K") == []

    def slow(req):
        raise httpx.ReadTimeout("slow", request=req)

    assert googlebooks.search_googlebooks("dune", _client(slow), "K") == []


def _both(gb_json, gb_status=200):
    def h(req):
        if req.url.host == "openlibrary.org":
            return httpx.Response(200, json=OL_DOC)
        return httpx.Response(gb_status, json=gb_json)
    return _client(h)


def test_merge_dedupes_by_isbn_and_fills_missing_cover():
    gb = {"items": [
        {"id": "dune1", "volumeInfo": {"title": "Dune", "industryIdentifiers": [
            {"type": "ISBN_13", "identifier": "9780441172719"}], "imageLinks": {"thumbnail": "x"}}},
        {"id": "u1", "volumeInfo": {"title": "Ukr", "imageLinks": {"thumbnail": "x"}}},
    ]}
    res = booksearch.search_all("dune", _both(gb), "KEY")
    assert [c.title for c in res] == ["Dune", "Other", "Ukr"]
    assert res[0].cover_url == GB_URL.format(id="dune1")
    assert res[1].cover_url == "https://covers.openlibrary.org/b/id/5-L.jpg"


def test_merge_google_down():
    res = booksearch.search_all("dune", _both({}, gb_status=429), "KEY")
    assert [c.title for c in res] == ["Dune", "Other"]


def test_download_rejects_tiny_placeholder(tmp_path):
    png = b"\x89PNG" + b"0" * 1300
    c = _client(lambda r: httpx.Response(200, headers={"content-type": "image/png"}, content=png))
    assert openlibrary.download_cover("https://books.google.com/x", tmp_path, 1, c, min_bytes=4096) is None
    assert openlibrary.download_cover("https://books.google.com/x", tmp_path, 1, c) is not None


def test_ui_lookup_shows_google_results(app, auth_client):
    app.state.settings.google_books_api_key = "KEY"

    def h(req):
        if req.url.host == "openlibrary.org":
            return httpx.Response(200, json={"docs": []})
        return httpx.Response(200, json=VOLUMES)

    app.state.http_client_factory = lambda: _client(h)
    r = auth_client.get("/books/lookup", params={"q": "тіні"})
    assert "Тіні забутих предків" in r.text
    assert "fife=w200" in r.text  # small thumbnail in the list, full size saved on "Use this"


def test_google_cover_host_allowed(app, auth_client):
    jpeg = b"\xff\xd8\xff\xe0" + b"0" * 5000
    app.state.http_client_factory = lambda: _client(
        lambda r: httpx.Response(200, headers={"content-type": "image/jpeg"}, content=jpeg))
    b = auth_client.post("/api/v1/books", json={"title": "Ukr", "kind": "fiction",
                                                "cover_url": GB_URL.format(id="abc")}).json()
    assert b["cover_path"]
