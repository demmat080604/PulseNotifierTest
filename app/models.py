from __future__ import annotations
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlmodel import SQLModel, Field

class User(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    telegram_chat_id: str = Field(index=True, unique=True)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class Wallet(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    address: str = Field(index=True, unique=True)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    last_scanned_block: Optional[int] = Field(default=0)

class UserWallet(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    wallet_id: int = Field(foreign_key="wallet.id", index=True)
    label: Optional[str] = Field(default=None)
    enabled: bool = Field(default=True)

class Token(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    symbol: str = Field(index=True)
    name: Optional[str] = Field(default=None)
    contract_address: Optional[str] = Field(default=None, index=True)
    decimals: int = Field(default=18)

class WalletTokenRule(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    user_wallet_id: int = Field(foreign_key="userwallet.id", index=True)
    token_id: Optional[int] = Field(default=None, foreign_key="token.id", index=True)
    direction: str = Field(default="both")  # 'in' | 'out' | 'both'
    min_notify_amount: float = Field(default=0.0)
    enabled: bool = Field(default=True)

class TelegramLoginCode(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    code: Optional[str] = Field(default=None, index=True, unique=True)
    telegram_chat_id: str = Field(index=True)
    used: bool = Field(default=False)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc) + timedelta(minutes=5))
    consumed_at: Optional[datetime] = Field(default=None)
