"""Google Books search. Its catalogue has many more Ukrainian books (and covers) than Open Library.

Google allows no keyless requests, so without an API key this returns nothing and makes no request.
"""
import httpx

from app.domain.openlibrary import BookCandidate, _isbn

SEARCH_URL = "https://www.googleapis.com/books/v1/volumes"
FIELDS = "items(id,volumeInfo(title,authors,pageCount,publisher,industryIdentifiers,imageLinks))"
COVER_URL = "https://books.google.com/books/content?id={id}&printsec=frontcover&img=1&zoom=1&fife=w600"
# A missing cover comes back as a ~1.3 KB "image not available" PNG: anything this small is not a cover.
MIN_COVER_BYTES = 4096


def search_googlebooks(q: str, client: httpx.Client, api_key: str | None) -> list[BookCandidate]:
    if not api_key:
        return []
    isbn = _isbn(q)
    params = {"q": f"isbn:{isbn}" if isbn else q.strip(), "maxResults": "8", "fields": FIELDS, "key": api_key}
    try:
        resp = client.get(SEARCH_URL, params=params)
        resp.raise_for_status()
        items = resp.json().get("items", [])
    except (httpx.HTTPError, ValueError):
        return []
    out = []
    for it in items:
        v = it.get("volumeInfo", {})
        ids = {i.get("type"): i.get("identifier") for i in v.get("industryIdentifiers", [])}
        out.append(BookCandidate(
            title=v.get("title", ""),
            authors=", ".join(v.get("authors", [])),
            total_pages=v.get("pageCount") or None,
            isbn=ids.get("ISBN_13") or ids.get("ISBN_10"),
            cover_url=COVER_URL.format(id=it["id"]) if v.get("imageLinks") and it.get("id") else None,
            publisher=v.get("publisher"),
        ))
    return out
