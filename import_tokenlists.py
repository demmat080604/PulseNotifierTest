import asyncio, argparse, json, os, sys
from typing import Any, Dict, List, Tuple

import httpx
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select
from web3 import Web3

# ---- locate your app package ----
# make sure "app" is importable when running from project root
sys.path.append(os.path.join(os.path.dirname(__file__), "app"))

# --- project imports (inside app/ folder) ---
from app.core.db import SessionLocal           # ✅ your db.py is in app/
from app.models import Token              # ✅ your models.py is in app/

CHAIN_ID = 369  # PulseChain

# ------------ ERC20 meta resolve (local fallback) ------------
_MIN_ABI = [
    {"constant": True, "inputs": [], "name": "symbol", "outputs": [{"name": "", "type": "string"}], "type": "function"},
    {"constant": True, "inputs": [], "name": "name", "outputs": [{"name": "", "type": "string"}], "type": "function"},
    {"constant": True, "inputs": [], "name": "decimals", "outputs": [{"name": "", "type": "uint8"}], "type": "function"},
]

# --- set up Web3 provider (prefer app/w3.py if present) ---
try:
    from app.services.w3 import w3 as _WEB3  # use your existing w3.py
except Exception:
    _RPC = os.getenv("RPC_URL") or os.getenv("PULSECHAIN_RPC") or "https://rpc.pulsechain.com"
    _WEB3 = Web3(Web3.HTTPProvider(_RPC))

def resolve_erc20_meta(address: str) -> Dict[str, Any]:
    """Lightweight on-chain metadata resolver used if your services module is absent."""
    try:
        c = _WEB3.eth.contract(address=Web3.to_checksum_address(address), abi=_MIN_ABI)
        sym = c.functions.symbol().call()
        nam = c.functions.name().call()
        dec = int(c.functions.decimals().call())
        return {"symbol": sym, "name": nam, "decimals": dec}
    except Exception:
        return {}

# ------------- helpers -------------
async def _fetch_json(url_or_path: str) -> Dict[str, Any]:
    """Fetch JSON via http(s) or from a local path."""
    if url_or_path.startswith(("http://", "https://")):
        timeout = httpx.Timeout(20.0, read=20.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.get(url_or_path)
            r.raise_for_status()
            return r.json()
    if not os.path.exists(url_or_path):
        raise FileNotFoundError(f"File not found: {url_or_path}")
    with open(url_or_path, "r", encoding="utf-8") as f:
        return json.load(f)

def _checksum(addr: str) -> str:
    if not (isinstance(addr, str) and addr.startswith("0x") and len(addr) == 42):
        raise ValueError("Invalid contract address format")
    return Web3.to_checksum_address(addr)

async def _get_by_address(session: AsyncSession, addr: str) -> Token | None:
    res = await session.execute(select(Token).where(Token.contract_address == addr))
    return res.scalar_one_or_none()

async def _symbol_taken_by_other(session: AsyncSession, symbol: str, address: str) -> bool:
    if not symbol:
        return False
    res = await session.execute(select(Token).where(Token.symbol == symbol))
    tok = res.scalar_one_or_none()
    return bool(tok and tok.contract_address != address)

async def _upsert_token(
    session: AsyncSession,
    *,
    address: str,
    symbol: str | None,
    name: str | None,
    decimals: int | None,
    enabled: bool = True,
) -> Tuple[str, str]:
    """
    Upsert by contract address. Returns ("inserted"|"updated"|"skipped", note).
    Your Token.symbol is unique → on conflict we set symbol=None instead of failing.
    """
    addr = _checksum(address)
    existing = await _get_by_address(session, addr)

    # backfill missing metadata from chain
    if symbol is None or name is None or decimals is None:
        meta = resolve_erc20_meta(addr)
        symbol = symbol or meta.get("symbol") or None
        name = name or meta.get("name") or None
        try:
            decimals = int(decimals if decimals is not None else meta.get("decimals", 18))
        except Exception:
            decimals = 18

    # enforce unique symbol constraint
    note = ""
    if symbol:
        if await _symbol_taken_by_other(session, symbol, addr):
            sym_note = symbol
            symbol = None
            note = f"symbol conflict: '{sym_note}' already used → symbol unset"

    if existing is None:
        token = Token(
            contract_address=addr,
            symbol=symbol,
            name=name or "",
            decimals=int(decimals or 18),
            enabled=enabled,
        )
        session.add(token)
        try:
            await session.commit()
        except Exception as e:
            await session.rollback()
            return ("skipped", f"DB insert error: {type(e).__name__}")
        return ("inserted", note or "ok")
    else:
        changed = False
        if symbol is not None and existing.symbol != symbol:
            existing.symbol = symbol; changed = True
        if name is not None and (existing.name or "") != (name or ""):
            existing.name = name or ""; changed = True
        if decimals is not None and int(existing.decimals) != int(decimals):
            existing.decimals = int(decimals); changed = True
        if enabled is not None and existing.enabled != enabled:
            existing.enabled = bool(enabled); changed = True

        if not changed:
            return ("skipped", "already up-to-date")

        try:
            session.add(existing)
            await session.commit()
        except Exception as e:
            await session.rollback()
            return ("skipped", f"DB update error: {type(e).__name__}")
        return ("updated", note or "ok")

def _iter_token_entries(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Extract 'tokens' from a Token List JSON and keep only chainId=369."""
    tokens = data.get("tokens") or []
    out: List[Dict[str, Any]] = []
    for t in tokens:
        try:
            if int(t.get("chainId")) != CHAIN_ID:
                continue
        except Exception:
            continue
        addr = t.get("address")
        if not addr:
            continue
        out.append(
            {
                "address": addr,
                "symbol": t.get("symbol"),
                "name": t.get("name"),
                "decimals": t.get("decimals"),
            }
        )
    return out

# ------------- main -------------
async def main(urls: List[str], enable_by_default: bool) -> None:
    if not urls:
        print("⚠️  No URL(s)/path(s) passed. Use --urls ...", file=sys.stderr)
        sys.exit(2)

    # Merge lists (last one wins for same address)
    combined: Dict[str, Dict[str, Any]] = {}
    total_raw = 0

    for u in urls:
        try:
            data = await _fetch_json(u)
            entries = _iter_token_entries(data)
            total_raw += len(entries)
            for e in entries:
                try:
                    addr_cs = _checksum(e["address"])
                except Exception:
                    continue
                combined[addr_cs.lower()] = {
                    "address": addr_cs,
                    "symbol": e.get("symbol"),
                    "name": e.get("name"),
                    "decimals": e.get("decimals"),
                }
            print(f"✓ Loaded: {u} → {len(entries)} tokens (chainId={CHAIN_ID})")
        except Exception as e:
            print(f"✗ Failed reading {u}: {e}")

    if not combined:
        print("⚠️  Nothing to import after merge/filter.")
        return

    print(f"→ Combined set has {len(combined)} unique contracts (from {total_raw} raw items).")

    inserted = updated = skipped = 0

    async with SessionLocal() as session:  # AsyncSession expected in your project
        for _, rec in combined.items():
            status, reason = await _upsert_token(
                session,
                address=rec["address"],
                symbol=rec.get("symbol"),
                name=rec.get("name"),
                decimals=rec.get("decimals"),
                enabled=enable_by_default,
            )
            if status == "inserted":
                inserted += 1
            elif status == "updated":
                updated += 1
            else:
                skipped += 1

    print(f"✅ Done. Inserted: {inserted}, Updated: {updated}, Skipped: {skipped}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Import/Merge Token Lists (chainId=369) into the Token table."
    )
    parser.add_argument(
        "--urls",
        nargs="+",
        required=True,
        help="One or more http(s) URLs or local paths to Token List JSON.",
    )
    parser.add_argument(
        "--disable-by-default",
        action="store_true",
        help="Set imported tokens enabled=False instead of True.",
    )
    args = parser.parse_args()
    asyncio.run(main(args.urls, enable_by_default=not args.disable_by_default))
