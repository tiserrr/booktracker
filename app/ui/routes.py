from fastapi import APIRouter

from app.ui import books, record, stats_pages
from app.ui.stats_pages import greeting  # noqa: F401  (re-exported for tests)

router = APIRouter()
router.include_router(stats_pages.router)
router.include_router(books.router)
router.include_router(record.router)
