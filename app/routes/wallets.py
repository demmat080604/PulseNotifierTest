from __future__ import annotations
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select
from app.core.db import get_session
from app.core.auth import require_user
from app.models import User, Wallet, UserWallet

router = APIRouter(prefix="/api/wallets", tags=["wallets"])

async def _get_user(session: AsyncSession, chat_id: str) -> User:
    res = await session.execute(select(User).where(User.telegram_chat_id == chat_id))
    u = res.scalars().first()
    if not u:
        raise HTTPException(404, "User not found")
    return u

@router.get("")
async def list_wallets(user=Depends(require_user), session: AsyncSession = Depends(get_session)):
    u = await _get_user(session, user["chat_id"])
    q = await session.execute(
        select(UserWallet, Wallet).join(Wallet, Wallet.id == UserWallet.wallet_id).where(UserWallet.user_id == u.id)
    )
    out = []
    for uw, w in q.all():
        out.append({
            "user_wallet_id": uw.id,
            "address": w.address,
            "label": uw.label,
            "enabled": uw.enabled,
            "wallet_id": w.id
        })
    return out

@router.post("")
async def add_wallet(payload: dict, user=Depends(require_user), session: AsyncSession = Depends(get_session)):
    u = await _get_user(session, user["chat_id"])
    address = (payload.get("address") or "").strip()
    label = (payload.get("name") or "").strip() or None
    enabled = bool(payload.get("enabled", True))
    if not address or not address.startswith("0x"):
        raise HTTPException(400, "Invalid address")

    res = await session.execute(select(Wallet).where(Wallet.address == address))
    w = res.scalars().first()
    if not w:
        w = Wallet(address=address, last_scanned_block=0)
        session.add(w)
        await session.commit()
        await session.refresh(w)

    res = await session.execute(select(UserWallet).where(UserWallet.user_id == u.id, UserWallet.wallet_id == w.id))
    uw = res.scalars().first()
    if uw:
        raise HTTPException(400, "Wallet already added")

    uw = UserWallet(user_id=u.id, wallet_id=w.id, label=label, enabled=enabled)
    session.add(uw)
    await session.commit()
    await session.refresh(uw)
    return {"ok": True, "user_wallet_id": uw.id}

@router.post("/{user_wallet_id}/toggle")
async def toggle_wallet(user_wallet_id: int, user=Depends(require_user), session: AsyncSession = Depends(get_session)):
    u = await _get_user(session, user["chat_id"])
    res = await session.execute(select(UserWallet).where(UserWallet.id == user_wallet_id, UserWallet.user_id == u.id))
    uw = res.scalars().first()
    if not uw:
        raise HTTPException(404, "Not found")
    uw.enabled = not uw.enabled
    session.add(uw)
    await session.commit()
    return {"ok": True, "enabled": uw.enabled}

@router.delete("/{user_wallet_id}")
async def delete_wallet(user_wallet_id: int, user=Depends(require_user), session: AsyncSession = Depends(get_session)):
    u = await _get_user(session, user["chat_id"])
    res = await session.execute(select(UserWallet).where(UserWallet.id == user_wallet_id, UserWallet.user_id == u.id))
    uw = res.scalars().first()
    if not uw:
        raise HTTPException(404, "Not found")
    await session.delete(uw)
    await session.commit()
    return {"ok": True}
