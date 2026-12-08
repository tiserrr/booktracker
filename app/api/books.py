from fastapi import APIRouter, Depends

from app import models
from app.auth import current_user

router = APIRouter()


@router.get("/books")
def list_books(user: models.User = Depends(current_user)):
    return []
