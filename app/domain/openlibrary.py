import re
import uuid
from dataclasses import dataclass
from pathlib import Path

import httpx

USER_AGENT = "BookTracker/1.0 (personal use)"
SEARCH_URL = "https://openlibrary.org/search.json"
FIELDS = "title,author_name,number_of_pages_median,isbn,cover_i,publisher"
MAX_COVER_BYTES = 5 * 1024 * 1024
IMAGE_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}


@dataclass(frozen=True)
class BookCandidate:
    title: str
    authors: str
    total_pages: int | None
    isbn: str | None
    cover_url: str | None
    publisher: str | None


def default_client() -> httpx.Client:
    return httpx.Client(timeout=5.0, headers={"User-Agent": USER_AGENT}, follow_redirects=True)


def _isbn(q: str) -> str | None:
    digits = re.sub(r"[\s-]", "", q)
    return digits if re.fullmatch(r"\d{9}[\dXx]|\d{13}", digits) else None


def search_openlibrary(q: str, client: httpx.Client) -> list[BookCandidate]:
    isbn = _isbn(q)
    params = {"isbn": isbn} if isbn else {"q": q.strip()}
    params |= {"limit": "8", "fields": FIELDS}
    try:
        resp = client.get(SEARCH_URL, params=params)
        resp.raise_for_status()
        docs = resp.json().get("docs", [])
    except (httpx.HTTPError, ValueError):
        return []
    out = []
    for d in docs:
        cover = d.get("cover_i")
        out.append(BookCandidate(
            title=d.get("title", ""),
            authors=", ".join(d.get("author_name", [])),
            total_pages=d.get("number_of_pages_median"),
            isbn=(d.get("isbn") or [None])[0],
            cover_url=f"https://covers.openlibrary.org/b/id/{cover}-L.jpg" if cover else None,
            publisher=(d.get("publisher") or [None])[0],
        ))
    return out


def download_cover(url: str, data_dir: Path, user_id: int, client: httpx.Client, min_bytes: int = 0) -> str | None:
    """Save the cover under data_dir/covers/<user_id>/ and return its path relative to data_dir.

    Images smaller than min_bytes are treated as a source's "no cover" placeholder and skipped.
    """
    try:
        with client.stream("GET", url) as resp:
            if resp.status_code != 200:
                return None
            ext = IMAGE_TYPES.get(resp.headers.get("content-type", "").split(";")[0].strip())
            if ext is None:
                return None
            body = b""
            for chunk in resp.iter_bytes():
                body += chunk
                if len(body) > MAX_COVER_BYTES:
                    return None
    except httpx.HTTPError:
        return None
    if len(body) < min_bytes:
        return None
    rel = f"covers/{user_id}/{uuid.uuid4().hex}{ext}"
    dest = data_dir / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(body)
    return rel
