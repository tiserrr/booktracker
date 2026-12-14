"""Static files that phones can't keep stale.

Pages link each asset as /static/<path>?v=<content hash>, so a deploy that changes a file changes its address.
Versioned addresses are cached for a year; anything else is revalidated on every use (a cheap 304).
Without this, an iPhone home-screen app kept old CSS and JS for hours after a deploy.
"""
import hashlib
from functools import cache
from pathlib import Path

from fastapi.staticfiles import StaticFiles
from starlette.types import Receive, Scope, Send

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
FOREVER = "public, max-age=31536000, immutable"


@cache
def _hash(path: str, mtime_ns: int) -> str:
    return hashlib.sha256((STATIC_DIR / path).read_bytes()).hexdigest()[:10]


def static_url(path: str) -> str:
    # Keyed on mtime too, so an edited file gets a new version without a restart (local development).
    return f"/static/{path}?v={_hash(path, (STATIC_DIR / path).stat().st_mtime_ns)}"


class VersionedStatic(StaticFiles):
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        versioned = b"v=" in scope.get("query_string", b"")

        async def send_with_cache(message):
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"cache-control"]
                headers.append((b"cache-control", (FOREVER if versioned else "no-cache").encode()))
                message["headers"] = headers
            await send(message)

        await super().__call__(scope, receive, send_with_cache)
