import json
import threading
import urllib.error
import urllib.request

import pytest

from scripts.importer.review import apply_defaults, make_server

PROPOSAL = {
    "books": [
        {"row": 2, "title": "A", "authors": ["X"], "kind_guess": {"value": "fiction", "confidence": 1.0},
         "series_guess": {"name": "Dune", "number": 1.0, "confidence": 0.9}, "reads": []},
        {"row": 3, "title": "B", "authors": ["Y"], "kind_guess": {"value": "fiction", "confidence": 0.4},
         "series_guess": None, "reads": []},
    ],
    "notes": [],
    "sections": [
        {"key": "0", "match": {"book_row": 2, "confident": True, "alternatives": [2, 3]}, "skip": False},
        {"key": "1", "match": {"book_row": None, "confident": False, "alternatives": [3, 2]}, "skip": False},
        {"key": "2", "match": {"book_row": 3, "confident": True, "alternatives": [3]}, "skip": True},
    ],
    "sections_text": {"0": "secret full text", "1": "more", "2": "short"},
    "stats": {},
}


def test_apply_defaults_fills_from_guesses():
    got = apply_defaults(PROPOSAL, {"kind": {"3": "nonfiction"}, "match": {"1": 3}, "series": {"2": None}})
    assert got == {
        "kind": {"2": "fiction", "3": "nonfiction"},
        "series": {"2": None, "3": None},
        "match": {"0": 2, "1": 3, "2": 3},
        "skip": {"0": False, "1": False, "2": True},
    }
    assert apply_defaults(PROPOSAL, {})["match"]["1"] is None  # a doubtful match is never accepted silently
    assert apply_defaults(PROPOSAL, {})["series"]["2"] == {"name": "Dune", "number": 1.0}


@pytest.fixture
def server(tmp_path):
    (tmp_path / "proposal.json").write_text(json.dumps(PROPOSAL))
    srv = make_server(tmp_path / "proposal.json", tmp_path / "decisions.json", port=0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield srv, tmp_path
    srv.shutdown()
    srv.server_close()


def _url(srv, path):
    return f"http://127.0.0.1:{srv.server_address[1]}{path}"


def _post(srv, body, origin):
    headers = {"Content-Type": "application/json"}
    if origin:
        headers["Origin"] = origin
    req = urllib.request.Request(_url(srv, "/decisions"), data=json.dumps(body).encode(), headers=headers,
                                 method="POST")
    return urllib.request.urlopen(req)


def test_proposal_endpoint_has_no_full_text(server):
    srv, _ = server
    body = urllib.request.urlopen(_url(srv, "/proposal")).read().decode()
    assert "sections_text" not in body and "secret full text" not in body
    page = urllib.request.urlopen(_url(srv, "/")).read().decode()
    assert "<title>" in page


def test_post_requires_origin(server):
    srv, tmp = server
    for origin in (None, "http://evil.example", "null"):
        with pytest.raises(urllib.error.HTTPError) as e:
            _post(srv, {"kind": {}}, origin)
        assert e.value.code == 403
    assert not (tmp / "decisions.json").exists()


def test_post_writes_decisions(server):
    srv, tmp = server
    origin = f"http://127.0.0.1:{srv.server_address[1]}"
    assert _post(srv, {"kind": {"3": "nonfiction"}}, origin).status == 200
    assert json.loads((tmp / "decisions.json").read_text()) == {"kind": {"3": "nonfiction"}}
    assert (tmp / "decisions.json").stat().st_mode & 0o777 == 0o600
    got = json.loads(urllib.request.urlopen(_url(srv, "/decisions")).read())
    assert got == {"kind": {"3": "nonfiction"}}


def test_post_rejects_unknown_shape(server):
    srv, _ = server
    origin = f"http://127.0.0.1:{srv.server_address[1]}"
    with pytest.raises(urllib.error.HTTPError) as e:
        _post(srv, {"evil": 1}, origin)
    assert e.value.code == 400


def test_unknown_path_404(server):
    srv, _ = server
    for path in ("/../proposal.json", "/static/fonts/../../x", "/nope"):
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(_url(srv, path))
        assert e.value.code == 404
