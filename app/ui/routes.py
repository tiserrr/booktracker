from fastapi import APIRouter

from app.ui import account, admin, books, record, signup, stats_pages

router = APIRouter()
router.include_router(stats_pages.router)
router.include_router(books.router)
router.include_router(record.router)
router.include_router(account.router)
router.include_router(signup.router)
router.include_router(admin.router)
