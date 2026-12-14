import httpx

from app.domain import wikidata


def _entity(qid, labels, author=None, title=None, kind=None):
    claims = {"P31": [{"mainsnak": {"datavalue": {"value": {"id": kind}}}}]} if kind else {}
    if author:
        claims["P50"] = [{"mainsnak": {"datavalue": {"value": {"id": author}}}}]
    if title:
        claims["P1476"] = [{"mainsnak": {"datavalue": {"value": {"text": title, "language": "es"}}}}]
    return {"id": qid, "labels": {k: {"language": k, "value": v} for k, v in labels.items()}, "claims": claims}


ENTITIES = {
    "Q52910": _entity("Q52910", {"en": "The Shadow of the Wind", "uk": "Тінь вітру"}, "Q296752", "La sombra del viento"),
    "Q1": _entity("Q1", {"en": "Shadow of the Wind (film)", "uk": "Тінь вітру"}),  # no author: not a book
    "Q2": _entity("Q2", {"en": "Other novel", "uk": "Тінь вітру"}, "Q9"),  # someone else's book
    "Q3": _entity("Q3", {"en": "Shadow series", "uk": "Тінь вітру"}, "Q296752", kind="Q277759"),  # a series
    "Q296752": _entity("Q296752", {"en": "Carlos Ruiz Zafón", "uk": "Карлос Руїс Сафон"}),
    "Q9": _entity("Q9", {"en": "Somebody Else", "uk": "Хтось Інший"}),
}


def _client(calls, search_ids=("Q1", "Q52910", "Q2", "Q3"), first_status=None):
    def h(req):
        p = req.url.params
        calls.append(p["action"])
        if first_status and len(calls) == 1:
            return httpx.Response(first_status, headers={"Retry-After": "0"})
        if p["action"] == "wbsearchentities":
            assert p["language"] == "uk"
            return httpx.Response(200, json={"search": [{"id": i} for i in search_ids]})
        ids = p["ids"].split("|")
        return httpx.Response(200, json={"entities": {i: ENTITIES[i] for i in ids}})
    return httpx.Client(transport=httpx.MockTransport(h))


def test_finds_original_title_and_author():
    calls = []
    works = wikidata.original_works("Тінь вітру", "Карлос Руїс Сафон", _client(calls), pause=0)
    assert works == [wikidata.Work(titles=["The Shadow of the Wind", "La sombra del viento"],
                                   author="Carlos Ruiz Zafón")]
    assert calls == ["wbsearchentities", "wbgetentities", "wbgetentities"]


def test_author_in_latin_matches_and_no_author_skips_check():
    assert wikidata.original_works("Тінь вітру", "Carlos Ruiz Zafon", _client([]), pause=0)[0].author == "Carlos Ruiz Zafón"
    assert len(wikidata.original_works("Тінь вітру", "", _client([]), pause=0)) == 2


def test_title_must_match_ukrainian_label():
    assert wikidata.original_works("Зовсім інша книга", "Карлос Руїс Сафон", _client([]), pause=0) == []


def test_nothing_found_or_errors_give_empty():
    assert wikidata.original_works("Тінь вітру", "Сафон", _client([], search_ids=()), pause=0) == []

    def boom(req):
        return httpx.Response(500)
    assert wikidata.original_works("Тінь вітру", "Сафон", httpx.Client(transport=httpx.MockTransport(boom)), pause=0) == []


def test_retries_once_when_rate_limited():
    calls = []
    works = wikidata.original_works("Тінь вітру", "Сафон", _client(calls, first_status=429), pause=0)
    assert len(works) == 1 and calls[:2] == ["wbsearchentities", "wbsearchentities"]


def test_keeps_at_most_three_titles():
    many = [{"mainsnak": {"datavalue": {"value": {"text": f"T{i}"}}}} for i in range(10)]
    ENTITIES["Q52910"]["claims"]["P1476"], saved = many, ENTITIES["Q52910"]["claims"]["P1476"]
    try:
        works = wikidata.original_works("Тінь вітру", "Сафон", _client([]), pause=0)
    finally:
        ENTITIES["Q52910"]["claims"]["P1476"] = saved
    assert works[0].titles == ["The Shadow of the Wind", "T0", "T1"]
