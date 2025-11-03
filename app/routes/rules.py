from __future__ import annotations
from typing import List, Dict, Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select, delete

from app.core.db import get_session
from app.core.auth import require_user
from app.models import User, UserWallet, Token, WalletTokenRule

router = APIRouter(prefix="/api/rules", tags=["rules"])


# ------- helpers -------
async def _get_user_by_chat_id(session: AsyncSession, chat_id: str) -> User:
    res = await session.execute(select(User).where(User.telegram_chat_id == chat_id))
    user = res.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user


async def _get_user_wallet_or_404(session: AsyncSession, user_id: int, user_wallet_id: int) -> UserWallet:
    res = await session.execute(
        select(UserWallet).where(UserWallet.id == user_wallet_id, UserWallet.user_id == user_id)
    )
    uw = res.scalars().first()
    if not uw:
        raise HTTPException(status_code=404, detail="Wallet not found")
    return uw


# ------- GET /api/rules/tokens -------
@router.get("/tokens")
async def get_tokens(session: AsyncSession = Depends(get_session)):
    res = await session.execute(select(Token))
    tokens: List[Token] = res.scalars().all()
    # expose both `contract` and `address` keys for UI compatibility
    return [
        {
            "id": t.id,
            "symbol": t.symbol,
            "name": t.name,
            "contract": t.contract_address,
            "address": t.contract_address,
            "decimals": t.decimals,
        }
        for t in tokens
    ]


# ------- GET /api/rules/{user_wallet_id} -------
@router.get("/{user_wallet_id}")
async def get_rules(
    user_wallet_id: int,
    user=Depends(require_user),
    session: AsyncSession = Depends(get_session),
):
    # resolve current user from JWT (chat_id) and ensure wallet belongs to them
    current = await _get_user_by_chat_id(session, user["chat_id"])
    uw = await _get_user_wallet_or_404(session, current.id, user_wallet_id)

    res = await session.execute(
        select(WalletTokenRule).where(WalletTokenRule.user_wallet_id == uw.id)
    )
    rows: List[WalletTokenRule] = res.scalars().all()

    return [
        {
            "id": r.id,
            "token_id": r.token_id,
            "direction": r.direction,
            "min_notify_amount": r.min_notify_amount,
            "enabled": r.enabled,
        }
        for r in rows
    ]


# ------- POST /api/rules/{user_wallet_id} -------
@router.post("/{user_wallet_id}")
async def save_rules(
    user_wallet_id: int,
    payload: Dict[str, Any],
    user=Depends(require_user),
    session: AsyncSession = Depends(get_session),
):
    # resolve user + wallet
    current = await _get_user_by_chat_id(session, user["chat_id"])
    uw = await _get_user_wallet_or_404(session, current.id, user_wallet_id)

    incoming: List[Dict[str, Any]] = list(payload.get("rules", []))

    # clear existing rules for this wallet
    await session.execute(
        delete(WalletTokenRule).where(WalletTokenRule.user_wallet_id == uw.id)
    )

    # load tokens for legacy address-based payloads
    res_tokens = await session.execute(select(Token))
    token_rows: List[Token] = res_tokens.scalars().all()
    by_addr = { (t.contract_address or "").lower(): t.id for t in token_rows }

    # insert new set
    for r in incoming:
        token_id: Optional[int] = r.get("token_id")

        # Backward-compat: resolve by address if token_id not provided
        if not token_id:
            addr = (
                r.get("token_address") or
                r.get("contract_address") or
                r.get("address") or
                r.get("token") or
                ""
            ).lower()
            token_id = by_addr.get(addr)

        if not token_id:
            # skip unknown tokens instead of raising
            continue

        direction = r.get("direction") or r.get("tx_direction") or "both"
        min_notify_amount = r.get("min_notify_amount", r.get("min_amount", r.get("min_value", 0)))
        try:
            min_notify_amount = float(min_notify_amount or 0)
        except Exception:
            min_notify_amount = 0.0

        enabled = r.get("enabled", r.get("is_enabled", True))
        enabled = bool(enabled)

        session.add(
            WalletTokenRule(
                user_wallet_id=uw.id,
                token_id=token_id,
                direction=direction,
                min_notify_amount=min_notify_amount,
                enabled=enabled,
            )
        )

    await session.commit()
    return {"ok": True}
