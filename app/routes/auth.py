from __future__ import annotations
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.core.db import get_session
from app.core.auth import create_jwt, require_user
from app.models import TelegramLoginCode, User

router = APIRouter(prefix="/api/auth", tags=["auth"])

@router.post("/exchange")
async def exchange_code(payload: dict, session: AsyncSession = Depends(get_session)):
    from datetime import datetime, timezone
    code = (payload or {}).get("code", "").strip().upper()
    if not code:
        raise HTTPException(400, "Code is required")

    result = await session.execute(select(TelegramLoginCode).where(TelegramLoginCode.code == code))
    rec = result.scalars().first()
    if not rec or rec.used or rec.expires_at.replace(tzinfo=None) < datetime.utcnow():
        raise HTTPException(400, "Invalid or expired code")

    chat_id = rec.telegram_chat_id

    # Consume the code: keep row, but unlink the code value
    rec.used = True
    rec.consumed_at = datetime.now(timezone.utc)
    rec.code = None                      # <-- now NULL
    session.add(rec)
    await session.commit()

    # Ensure user
    ures = await session.execute(select(User).where(User.telegram_chat_id == chat_id))
    user = ures.scalars().first()
    if not user:
        user = User(telegram_chat_id=chat_id)
        session.add(user)
        await session.commit()
        await session.refresh(user)

    token = create_jwt(sub=str(user.id), chat_id=chat_id)
    return {"access_token": token, "token_type": "bearer", "expires_in_minutes": 180}

@router.get("/me")
async def me(user=Depends(require_user)):
    return {"chat_id": user["chat_id"], "sub": user["sub"]}

@router.get("/logout")
async def logout():
    return {"ok": True}
