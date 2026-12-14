"""Find the original of a translated book on Wikidata, so its cover can be looked up under the original title.

Only used by the one-off cover fix: Wikidata asks clients to go slowly, so requests are spaced out.
"""
import time
from dataclasses import dataclass

import httpx

from app.domain.titlematch import authors_match, main_title, norm, titles_match

API_URL = "https://www.wikidata.org/w/api.php"
AUTHOR = "P50"
TITLE = "P1476"
INSTANCE_OF = "P31"
SERIES = {"Q277759", "Q1667921"}  # book series, novel series: their "cover" is a box set
MAX_TITLES = 3
MAX_RETRY_WAIT = 30.0


@dataclass(frozen=True)
class Work:
    titles: list[str]  # English label first, then the title in the original language
    author: str


def _get(client: httpx.Client, params: dict, pause: float) -> dict:
    """One API call, then a pause. Retries once if Wikidata says to slow down."""
    params = params | {"format": "json"}
    for attempt in range(2):
        resp = client.get(API_URL, params=params)
        if resp.status_code in (429, 503) and attempt == 0:
            try:
                wait = float(resp.headers.get("Retry-After", 5))
            except ValueError:
                wait = 5.0
            time.sleep(min(wait, MAX_RETRY_WAIT))
            continue
        resp.raise_for_status()
        time.sleep(pause)
        return resp.json()
    return {}


def _label(entity: dict, lang: str) -> str:
    return entity.get("labels", {}).get(lang, {}).get("value", "")


def _values(entity: dict, prop: str) -> list:
    return [c.get("mainsnak", {}).get("datavalue", {}).get("value")
            for c in entity.get("claims", {}).get(prop, [])]


def _is_series(entity: dict) -> bool:
    return any(isinstance(v, dict) and v.get("id") in SERIES for v in _values(entity, INSTANCE_OF))


def original_works(title: str, authors: str, client: httpx.Client, pause: float = 1.0) -> list[Work]:
    """Works whose Ukrainian name matches `title` and whose author matches `authors` (if given)."""
    search = main_title(title)
    if not search:
        return []
    try:
        found = _get(client, {"action": "wbsearchentities", "search": search, "language": "uk", "uselang": "uk",
                              "type": "item", "limit": "7"}, pause).get("search", [])
        if not found:
            return []
        entities = _get(client, {"action": "wbgetentities", "ids": "|".join(f["id"] for f in found),
                                 "props": "labels|claims", "languages": "uk|en"}, pause).get("entities", {})
        works = [e for e in entities.values()
                 if any(_values(e, AUTHOR)) and not _is_series(e) and titles_match(title, _label(e, "uk"))]
        author_ids = {v["id"] for e in works for v in _values(e, AUTHOR) if isinstance(v, dict) and "id" in v}
        if not author_ids:
            return []
        people = _get(client, {"action": "wbgetentities", "ids": "|".join(sorted(author_ids)),
                               "props": "labels", "languages": "uk|en"}, pause).get("entities", {})
    except (httpx.HTTPError, ValueError):
        return []

    out = []
    for e in works:
        names = [people.get(v["id"], {}) for v in _values(e, AUTHOR) if isinstance(v, dict) and "id" in v]
        every_name = " ".join(_label(p, lang) for p in names for lang in ("en", "uk"))
        if authors and not authors_match(authors, every_name):
            continue
        author = next((_label(p, "en") or _label(p, "uk") for p in names if _label(p, "en") or _label(p, "uk")), "")
        titles = []
        for t in [_label(e, "en")] + [v.get("text", "") for v in _values(e, TITLE) if isinstance(v, dict)]:
            if t and norm(t) != norm(main_title(title)) and t not in titles:
                titles.append(t)
        if titles:
            out.append(Work(titles=titles[:MAX_TITLES], author=author))
    return out
