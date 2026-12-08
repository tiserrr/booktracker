import re

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from app import models
from app.auth import current_user

router = APIRouter()
_NAME = re.compile(r"^[0-9a-f]{32}\.(jpg|png|webp)$")


@router.get("/covers/{user_id}/{name}")
def cover(user_id: int, name: str, request: Request, user: models.User = Depends(current_user)):
    if user_id != user.id or not _NAME.match(name):
        raise HTTPException(404)
    path = request.app.state.settings.data_dir / "covers" / str(user_id) / name
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, headers={"Cache-Control": "private, max-age=31536000, immutable"})
