from __future__ import annotations
from fastapi import APIRouter, Depends
from app.core.auth import require_user

router = APIRouter(prefix="/api/me", tags=["me"])

@router.get("/notifications")
async def me_notifications(user=Depends(require_user)):
    return {"telegram_verified": bool(user.get("chat_id"))}
