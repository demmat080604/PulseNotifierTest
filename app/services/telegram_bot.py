# app/services/telegram_bot.py
from __future__ import annotations
import asyncio, os, string, random
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from dotenv import load_dotenv
load_dotenv()

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import Application, CommandHandler, ContextTypes
from sqlalchemy.exc import OperationalError
from sqlmodel import SQLModel, select, delete
from sqlalchemy.orm import sessionmaker
from app.core.db import SessionLocal
# --- DB / Models (import from app)
from app.core.settings import settings
from app.models import TelegramLoginCode



def _rand_code(n: int = 8) -> str:
    import random, string
    return ''.join(random.choice(string.ascii_uppercase + string.digits) for _ in range(n))

async def _issue_code(chat_id: str) -> str:
    """Always maintain exactly one row per telegram_chat_id."""
    max_retries = 5
    backoff = 0.4

    for attempt in range(max_retries):
        try:
            async with SessionLocal() as session:
                now = datetime.now(timezone.utc)

                # Try to find existing record for this chat
                result = await session.execute(
                    select(TelegramLoginCode).where(TelegramLoginCode.telegram_chat_id == str(chat_id))
                )
                rec = result.scalars().first()

                # If it exists and still valid → reuse it
                if rec and not rec.used and rec.expires_at > now:
                    return rec.code

                # Otherwise, update existing or create new one
                code = _rand_code(8)
                if rec:
                    rec.code = code
                    rec.used = False
                    rec.created_at = now
                    rec.expires_at = now + timedelta(minutes=5)
                    rec.consumed_at = None
                else:
                    rec = TelegramLoginCode(
                        code=code,
                        telegram_chat_id=str(chat_id),
                        used=False,
                        created_at=now,
                        expires_at=now + timedelta(minutes=5),
                    )
                    session.add(rec)

                await session.commit()
                return code

        except OperationalError as e:
            if "database is locked" in str(e).lower() and attempt < max_retries - 1:
                await asyncio.sleep(backoff * (attempt + 1))
                continue
            raise

async def login_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = str(update.effective_chat.id)
    code = await _issue_code(chat_id)
    msg = (
        f"<b>🔐 Login code</b>\n\n"
        f"<a href='https://example.invalid'>{code}</a>\n\n"
        f"Go to the website → <b>Login</b> → paste this code.\n"
        f"Valid for 5 minutes and single-use."
    )
    await update.message.reply_html(msg, disable_web_page_preview=True)

# --- Optional notify() used by watcher
async def notify(chat_id: str, text: str):
    """Watcher calls this to push a message to the user."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", settings.telegram_bot_token)
    if not token:
        return
    app = Application.builder().token(token).build()
    async with app:
        await app.bot.send_message(chat_id=chat_id, text=text, parse_mode=ParseMode.HTML)

# ... keep the rest of your file as-is (login_cmd, notify, etc.)

def main():
    import os
    from telegram.ext import Application, CommandHandler
    from app.core.settings import settings

    token = os.getenv("TELEGRAM_BOT_TOKEN", settings.telegram_bot_token)
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is missing")

    application = Application.builder().token(token).build()
    application.add_handler(CommandHandler("login", login_cmd))

    print("Telegram bot started. Send /login to get a code.")
    # IMPORTANT: do NOT 'await' this and do NOT wrap in asyncio.run(...)
    application.run_polling(close_loop=False)

if __name__ == "__main__":
    main()

