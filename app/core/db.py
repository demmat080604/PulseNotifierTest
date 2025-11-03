from __future__ import annotations
from typing import AsyncGenerator

from sqlmodel import SQLModel
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

from .settings import settings

# TIP: use an absolute path on Windows to avoid multiple DB files by accident
# Example: sqlite+aiosqlite:///C:/Users/demma/Desktop/Pulsenotifier/pulsenotifier.db
DATABASE_URL = settings.database_url

engine = create_async_engine(
    DATABASE_URL,
    future=True,
    echo=False,
    connect_args={"timeout": 30},  # wait for locks up to 30s
)

SessionLocal = sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
    autocommit=False,
)

async def init_db():
    # Set PRAGMAs once at startup; fail quietly if already set
    async with engine.begin() as conn:
        try:
            await conn.exec_driver_sql("PRAGMA journal_mode=WAL;")
        except Exception:
            pass
        try:
            await conn.exec_driver_sql("PRAGMA synchronous=NORMAL;")
        except Exception:
            pass
        try:
            await conn.exec_driver_sql("PRAGMA busy_timeout=5000;")
        except Exception:
            pass
        await conn.run_sync(SQLModel.metadata.create_all)

async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async with SessionLocal() as session:
        yield session
