from __future__ import annotations
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.core.db import init_db
from app.routes import auth as auth_routes, wallets as wallets_routes, rules as rules_routes, me as me_routes

app = FastAPI(title="PulseNotifier")

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
app.mount("/static", StaticFiles(directory=str(BASE_DIR.parent / "static")), name="static")

# API
app.include_router(auth_routes.router)
app.include_router(wallets_routes.router)
app.include_router(rules_routes.router)
app.include_router(me_routes.router)

# UI routes
@app.get("/", response_class=HTMLResponse)
async def ui_home(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})

@app.get("/ui/login", response_class=HTMLResponse)
async def ui_login(request: Request):
    return templates.TemplateResponse("login.html", {"request": request})

@app.get("/ui/rules", response_class=HTMLResponse)
async def ui_rules(request: Request, user_wallet_id: int | None = None):
    return templates.TemplateResponse("rules.html", {"request": request, "wallet_id": user_wallet_id or 0})

@app.on_event("startup")
async def on_startup():
    await init_db()
