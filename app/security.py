"""App-wide request hardening: same-origin check for state-changing requests, and security headers."""
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

SESSION_COOKIE = "bt_session"
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: https://covers.openlibrary.org https://books.google.com; font-src 'self'; connect-src 'self'; "
       "frame-ancestors 'none'; base-uri 'self'; form-action 'self'")


def client_ip(request: Request) -> str:
    """The visitor's IP. uvicorn's --proxy-headers already resolves X-Forwarded-For from the edge Caddy."""
    return request.client.host if request.client else "unknown"


def _same_origin(headers: Headers) -> bool:
    host = headers.get("host", "")
    source = headers.get("origin") or headers.get("referer")
    if not source or source == "null" or not host:
        return False
    return urlsplit(source).netloc.lower() == host.lower()


def _has_session_cookie(headers: Headers) -> bool:
    return any(part.strip().startswith(f"{SESSION_COOKIE}=") for part in headers.get("cookie", "").split(";"))


class SecurityMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                h = MutableHeaders(scope=message)
                h["X-Content-Type-Options"] = "nosniff"
                h["X-Frame-Options"] = "DENY"
                # same-origin, not no-referrer: no-referrer makes browsers send "Origin: null" on form posts.
                h["Referrer-Policy"] = "same-origin"
                h["Content-Security-Policy"] = CSP
            await send(message)

        if scope["method"] in UNSAFE and not _same_origin(headers):
            # Non-browser API clients authenticate with a header, never the cookie, so forgery can't ride on them.
            exempt = "authorization" in headers and not _has_session_cookie(headers)
            if not exempt:
                await PlainTextResponse("Cross-site request blocked.", 403)(scope, receive, send_with_headers)
                return
        await self.app(scope, receive, send_with_headers)
