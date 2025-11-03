from __future__ import annotations
import os
from functools import lru_cache

class Settings:
    app_name: str = "PulseNotifier"
    secret_key: str = os.getenv("SECRET_KEY", "dev-secret-change-me")
    jwt_exp_minutes: int = int(os.getenv("JWT_EXP_MIN", "180"))
    database_url: str = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./pulsenotifier.db")
    rpc_url: str = os.getenv("RPC_URL", "http://localhost:8545")

    watcher_poll_interval: float = float(os.getenv("WATCHER_POLL_INTERVAL", "0.5"))
    watcher_parallel: int = int(os.getenv("WATCHER_PARALLEL", "8"))
    watcher_lookback_blocks: int = int(os.getenv("WATCHER_LOOKBACK", "2"))
    watcher_scan_mode: str = os.getenv("WATCHER_SCAN_MODE", "wallets")

    telegram_bot_token: str = os.getenv("TELEGRAM_BOT_TOKEN", "")

@lru_cache()
def get_settings() -> Settings:
    return Settings()

settings = get_settings()
