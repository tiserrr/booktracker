"""One-off local review page for the import proposal.

Usage:
    python -m scripts.importer.review --proposal imports/work/proposal.json --decisions imports/work/decisions.json

Then open http://127.0.0.1:8766. Every change is saved to the decisions file straight away.
Listens on 127.0.0.1 only; saves are accepted only from the page itself.
"""

import argparse
import json
import os
import re
import tempfile
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
FONTS = HERE.parents[1] / "app" / "static" / "fonts"
FONT_NAME = re.compile(r"^[a-z0-9-]+\.woff2$")
DECISION_KEYS = {"kind", "series", "match", "skip"}
MAX_BODY = 2_000_000


def apply_defaults(proposal: dict, decisions: dict) -> dict:
    """The full decision set: Vitalii's choice where he made one, the proposal's guess elsewhere."""
    kind, series, match, skip = (decisions.get(k, {}) for k in ("kind", "series", "match", "skip"))
    out: dict = {"kind": {}, "series": {}, "match": {}, "skip": {}}
    for b in proposal["books"]:
        row = str(b["row"])
        out["kind"][row] = kind.get(row, b["kind_guess"]["value"])
        if row in series:
            out["series"][row] = series[row]
        else:
            g = b.get("series_guess")
            out["series"][row] = {"name": g["name"], "number": g["number"]} if g else None
    for s in proposal["sections"]:
        k = s["key"]
        out["match"][k] = match.get(k, s["match"]["book_row"])
        out["skip"][k] = skip.get(k, s["skip"])
    return out


def _write_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".decisions-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def make_server(proposal_path: Path, decisions_path: Path, port: int = 8766,
                host: str = "127.0.0.1") -> ThreadingHTTPServer:
    proposal = json.loads(Path(proposal_path).read_text(encoding="utf-8"))
    public = json.dumps({k: v for k, v in proposal.items() if k != "sections_text"}, ensure_ascii=False).encode()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep the terminal quiet; requests carry nothing useful
            pass

        def _own_origins(self) -> set[str]:
            p = self.server.server_address[1]
            return {f"http://127.0.0.1:{p}", f"http://localhost:{p}"}

        def _host_ok(self) -> bool:  # defeats DNS rebinding
            return f"http://{self.headers.get('Host', '')}" in self._own_origins()

        def _send(self, status: int, body: bytes = b"", ctype: str = "text/plain; charset=utf-8") -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "same-origin")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not self._host_ok():
                return self._send(HTTPStatus.FORBIDDEN)
            path = self.path.split("?", 1)[0]
            if path == "/":
                return self._send(200, (HERE / "review.html").read_bytes(), "text/html; charset=utf-8")
            if path == "/review.js":
                return self._send(200, (HERE / "review.js").read_bytes(), "text/javascript; charset=utf-8")
            if path == "/proposal":
                return self._send(200, public, "application/json")
            if path == "/decisions":
                p = Path(decisions_path)
                body = p.read_bytes() if p.exists() else b"{}"
                return self._send(200, body, "application/json")
            if path.startswith("/fonts/"):
                name = path.removeprefix("/fonts/")
                if FONT_NAME.match(name) and (FONTS / name).is_file():
                    return self._send(200, (FONTS / name).read_bytes(), "font/woff2")
            return self._send(HTTPStatus.NOT_FOUND)

        def do_POST(self):
            if self.path != "/decisions":
                return self._send(HTTPStatus.NOT_FOUND)
            if not self._host_ok() or self.headers.get("Origin") not in self._own_origins():
                return self._send(HTTPStatus.FORBIDDEN)
            if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
                return self._send(HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= MAX_BODY:
                return self._send(HTTPStatus.BAD_REQUEST)
            try:
                data = json.loads(self.rfile.read(length))
            except ValueError:
                return self._send(HTTPStatus.BAD_REQUEST)
            if not isinstance(data, dict) or not set(data) <= DECISION_KEYS or \
                    not all(isinstance(v, dict) for v in data.values()):
                return self._send(HTTPStatus.BAD_REQUEST)
            _write_atomic(Path(decisions_path), data)
            return self._send(HTTPStatus.OK, b"saved")

    return ThreadingHTTPServer((host, port), Handler)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--proposal", type=Path, default=Path("imports/work/proposal.json"))
    ap.add_argument("--decisions", type=Path, default=Path("imports/work/decisions.json"))
    ap.add_argument("--port", type=int, default=8766)
    a = ap.parse_args(argv)
    srv = make_server(a.proposal, a.decisions, port=a.port)
    print(f"Review page: http://127.0.0.1:{srv.server_address[1]}  (Ctrl+C to stop)", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
