from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse

from app import models
from app.auth import current_user

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
def home(user: models.User = Depends(current_user)):
    return f"Hello, {user.display_name}"
