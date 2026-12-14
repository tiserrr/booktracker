"""Book lookup across Open Library and Google Books, merged into one list."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import httpx

from app.domain.googlebooks import search_googlebooks
from app.domain.openlibrary import BookCandidate, search_openlibrary


def merge(ol: list[BookCandidate], gb: list[BookCandidate]) -> list[BookCandidate]:
    """Open Library first; Google adds books OL doesn't have and covers OL lacks (matched by ISBN)."""
    by_isbn = {c.isbn: c for c in gb if c.isbn}
    out = [replace(c, cover_url=by_isbn[c.isbn].cover_url)
           if not c.cover_url and c.isbn in by_isbn and by_isbn[c.isbn].cover_url else c for c in ol]
    seen = {c.isbn for c in ol if c.isbn}
    return out + [c for c in gb if not c.isbn or c.isbn not in seen]


def search_all(q: str, client: httpx.Client, api_key: str | None) -> list[BookCandidate]:
    with ThreadPoolExecutor(max_workers=2) as pool:
        ol = pool.submit(search_openlibrary, q, client)
        gb = pool.submit(search_googlebooks, q, client, api_key)
        return merge(ol.result(), gb.result())
