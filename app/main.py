from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import auth
from app.api import books as books_api
from app.api import covers as covers_api
from app.api import sessions as sessions_api
from app.api import stats as stats_api
from app.api import timer as timer_api
from app.config import Settings
from app.db import make_engine, make_sessionmaker
from app.domain.openlibrary import default_client
from app.security import SecurityMiddleware
from app.ui import routes as ui_routes
from app.ui.assets import VersionedStatic, static_url
from app.ui.format import FILTERS
from app.ui.pictures import drawn_cover

HERE = Path(__file__).parent


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    app = FastAPI(title="BookTracker")
    app.state.settings = settings
    app.state.engine = make_engine(settings.database_url)
    app.state.sessionmaker = make_sessionmaker(app.state.engine)
    app.state.templates = Jinja2Templates(directory=HERE / "ui" / "templates")
    app.state.templates.env.filters.update(FILTERS)
    app.state.templates.env.globals["progress_label"] = FILTERS["progress_label"]
    app.state.templates.env.globals["static"] = static_url
    app.state.templates.env.globals["drawn_cover"] = drawn_cover
    app.state.rate_limiter = auth.RateLimiter()
    app.state.ip_login_limiter = auth.RateLimiter(20, 15 * 60)
    app.state.link_limiter = auth.RateLimiter(10, 15 * 60)
    app.state.signup_limiter = auth.RateLimiter(5, 60 * 60)
    app.add_middleware(SecurityMiddleware)
    app.state.http_client_factory = default_client

    @app.exception_handler(auth.LoginRequired)
    def _login_required(request: Request, exc: auth.LoginRequired):
        return RedirectResponse(f"/login?next={exc.next_path}", status_code=303)

    @app.exception_handler(RequestValidationError)
    def _invalid(request: Request, exc: RequestValidationError):
        # Don't echo the rejected input: it may be inf/NaN, which JSON can't carry.
        detail = [{"loc": list(e.get("loc", ())), "msg": e.get("msg", ""), "type": e.get("type", "")}
                  for e in exc.errors()]
        return JSONResponse({"detail": detail}, status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException):
        # Under /admin a wrong method must look like a missing page, or the admin area can be discovered.
        if exc.status_code == 405 and (request.url.path == "/admin" or request.url.path.startswith("/admin/")):
            exc = StarletteHTTPException(404)
        return await http_exception_handler(request, exc)

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    app.mount("/static", VersionedStatic(directory=HERE / "static"), name="static")
    app.include_router(auth.router)
    app.include_router(books_api.router, prefix="/api/v1")
    app.include_router(sessions_api.router, prefix="/api/v1")
    app.include_router(timer_api.router, prefix="/api/v1")
    app.include_router(stats_api.router, prefix="/api/v1")
    app.include_router(covers_api.router)
    app.include_router(ui_routes.router)
    return app
