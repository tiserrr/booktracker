import httpx

from app.domain import openlibrary

SEARCH_DOC = {
    "docs": [{
        "title": "Dune", "author_name": ["Frank Herbert"], "number_of_pages_median": 612,
        "isbn": ["9780441172719"], "cover_i": 123, "publisher": ["Ace"],
    }, {"title": "Dune Messiah"}]
}
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 100


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_search_maps_fields():
    seen = {}

    def h(req):
        seen["url"] = req.url
        return httpx.Response(200, json=SEARCH_DOC)

    res = openlibrary.search_openlibrary("dune", _client(h))
    assert seen["url"].path == "/search.json" and seen["url"].params["q"] == "dune"
    assert res[0] == openlibrary.BookCandidate(
        title="Dune", authors="Frank Herbert", total_pages=612, isbn="9780441172719",
        cover_url="https://covers.openlibrary.org/b/id/123-L.jpg", publisher="Ace")
    assert res[1].authors == "" and res[1].cover_url is None


def test_isbn_query_uses_isbn_search():
    seen = {}

    def h(req):
        seen["url"] = req.url
        return httpx.Response(200, json=SEARCH_DOC)

    openlibrary.search_openlibrary("978-0441172719", _client(h))
    assert seen["url"].params["isbn"] == "9780441172719" and "q" not in seen["url"].params


def test_timeout_returns_empty_list():
    def h(req):
        raise httpx.ReadTimeout("slow", request=req)

    assert openlibrary.search_openlibrary("dune", _client(h)) == []


def test_bad_json_returns_empty_list():
    assert openlibrary.search_openlibrary("dune", _client(lambda r: httpx.Response(500, text="x"))) == []


def test_cover_download_rejects_non_image(tmp_path):
    c = _client(lambda r: httpx.Response(200, headers={"content-type": "text/html"}, content=b"<html>"))
    assert openlibrary.download_cover("https://x/y.jpg", tmp_path, 1, c) is None


def test_cover_download_rejects_too_big(tmp_path):
    big = JPEG + b"0" * (5 * 1024 * 1024)
    c = _client(lambda r: httpx.Response(200, headers={"content-type": "image/jpeg"}, content=big))
    assert openlibrary.download_cover("https://x/y.jpg", tmp_path, 1, c) is None


def test_cover_download_saves_file(tmp_path):
    c = _client(lambda r: httpx.Response(200, headers={"content-type": "image/jpeg"}, content=JPEG))
    rel = openlibrary.download_cover("https://x/y.jpg", tmp_path, 7, c)
    assert rel.startswith("covers/7/") and rel.endswith(".jpg")
    assert (tmp_path / rel).read_bytes() == JPEG


def _install_mock(app, handler):
    app.state.http_client_factory = lambda: _client(handler)


def test_lookup_api(app, auth_client):
    _install_mock(app, lambda r: httpx.Response(200, json=SEARCH_DOC))
    r = auth_client.get("/api/v1/lookup", params={"q": "dune"})
    assert r.status_code == 200 and r.json()[0]["title"] == "Dune"


def test_create_book_with_cover_url_and_owner_only_serving(app, auth_client, other_client):
    _install_mock(app, lambda r: httpx.Response(200, headers={"content-type": "image/jpeg"}, content=JPEG))
    b = auth_client.post("/api/v1/books", json={"title": "Dune", "kind": "fiction",
                                                "cover_url": "https://covers.openlibrary.org/b/id/1-L.jpg"}).json()
    assert b["cover_path"]
    url = "/" + b["cover_path"]
    assert auth_client.get(url).content == JPEG
    assert other_client.get(url).status_code == 404
    assert auth_client.get("/covers/1/../../t.db").status_code == 404


def test_cover_url_from_other_hosts_is_ignored(app, auth_client):
    _install_mock(app, lambda r: httpx.Response(200, headers={"content-type": "image/jpeg"}, content=JPEG))
    b = auth_client.post("/api/v1/books", json={"title": "Dune", "kind": "fiction",
                                                "cover_url": "https://169.254.169.254/latest.jpg"}).json()
    assert b["cover_path"] is None
