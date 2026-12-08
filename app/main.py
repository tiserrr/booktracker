from fastapi import FastAPI

from app.config import Settings


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    app = FastAPI(title="BookTracker")
    app.state.settings = settings

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    return app
