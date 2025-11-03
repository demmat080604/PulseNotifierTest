# app/services/watcher.py
from __future__ import annotations
import asyncio
from dataclasses import dataclass
from typing import Dict, List, Tuple, Optional, Iterable, Any

from web3 import Web3
from hexbytes import HexBytes
from sqlmodel import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import settings
from app.core.db import SessionLocal
from app.models import Wallet, UserWallet, WalletTokenRule, Token, User
from app.services.telegram_bot import notify
from app.services.w3 import w3

# --- constants / helpers
ERC20_TRANSFER_SIG = Web3.keccak(text="Transfer(address,address,uint256)").hex().lower()
TX_EXPLORER = "https://otter.pulsechain.com/tx"  # adjust if you prefer another explorer


@dataclass
class Rule:
    token_id: Optional[int]       # None => native PLS
    direction: str                # "in" | "out" | "both"
    min_amount: float
    enabled: bool


@dataclass
class WatchWallet:
    address: str
    label: Optional[str]
    rules_by_chat: Dict[str, List[Rule]]  # chat_id -> rules that apply to THIS user_wallet


def _log(msg: str) -> None:
    print(f"[watcher] {msg}", flush=True)


def _assert_rpc() -> None:
    if not w3.is_connected():
        raise RuntimeError(f"Cannot connect to RPC: {settings.rpc_url}")
    # quick usable check
    _ = w3.eth.block_number


async def _load_watch_targets(session: AsyncSession) -> List[WatchWallet]:
    """
    Build a list of wallets that somebody tracks (UserWallet.enabled==True),
    together with per-user rules. Each WatchWallet aggregates rules by chat id.
    """
    # Get all enabled links
    q = await session.execute(
        select(UserWallet, Wallet, User)
        .join(Wallet, Wallet.id == UserWallet.wallet_id)
        .join(User, User.id == UserWallet.user_id)
        .where(UserWallet.enabled == True)
    )
    links: List[Tuple[UserWallet, Wallet, User]] = q.all()

    # Collect rules for all user_wallets
    uw_ids = [uw.id for uw, _, _ in links]
    if not uw_ids:
        return []

    qr = await session.execute(
        select(WalletTokenRule)
        .where(WalletTokenRule.user_wallet_id.in_(uw_ids))
    )
    rules_rows = qr.scalars().all()

    # Group rules by user_wallet_id
    by_uw: Dict[int, List[WalletTokenRule]] = {}
    for r in rules_rows:
        by_uw.setdefault(r.user_wallet_id, []).append(r)

    # Build per wallet structure
    out: Dict[int, WatchWallet] = {}
    for uw, wal, usr in links:
        ww = out.get(wal.id)
        if not ww:
            ww = WatchWallet(address=wal.address, label=None, rules_by_chat={})
            out[wal.id] = ww
        # keep the most recent label (any label shown is fine)
        ww.label = ww.label or (uw.label or None)

        rules = [
            Rule(
                token_id=r.token_id,
                direction=(r.direction or "both"),
                min_amount=float(r.min_notify_amount or 0),
                enabled=bool(r.enabled),
            ) for r in by_uw.get(uw.id, [])
        ]

        lst = ww.rules_by_chat.setdefault(usr.telegram_chat_id, [])
        lst.extend([r for r in rules if r.enabled])

    return list(out.values())


async def _token_by_contract(session: AsyncSession, addr: str) -> Optional[Token]:
    res = await session.execute(select(Token).where(Token.contract_address == addr))
    return res.scalars().first()


async def _token_by_id(session: AsyncSession, token_id: int) -> Optional[Token]:
    res = await session.execute(select(Token).where(Token.id == token_id))
    return res.scalars().first()


def _decode_erc20_transfer(logentry: Any) -> Optional[Tuple[str, str, int]]:
    """
    Returns (from, to, value) or None
    """
    try:
        if not logentry["topics"]:
            return None
        if logentry["topics"][0].hex().lower() != ERC20_TRANSFER_SIG:
            return None
        if len(logentry["topics"]) < 3:
            return None
        frm = Web3.to_checksum_address(bytes(logentry["topics"][1])[-20:])
        to  = Web3.to_checksum_address(bytes(logentry["topics"][2])[-20:])
        # data could be hex string or bytes
        if isinstance(logentry["data"], str):
            val = int(logentry["data"], 16)
        else:
            val = int.from_bytes(logentry["data"], "big")
        return frm, to, val
    except Exception:
        return None


def _looks_like_swap(erc20_ins: List[Tuple[str, float, str]], erc20_outs: List[Tuple[str, float, str]], native_in: float, native_out: float) -> bool:
    """
    Heuristic:
      - at least one ERC20 in AND one ERC20 out for our wallet, OR
      - native_out > 0 and at least one ERC20 in (PLS -> token swap), OR
      - at least one ERC20 out and native_in > 0 (token -> PLS swap)
    """
    if erc20_ins and erc20_outs:
        return True
    if native_out > 0 and erc20_ins:
        return True
    if erc20_outs and native_in > 0:
        return True
    return False


def _tx_url(tx_hash_hex: str) -> str:
    return f"{TX_EXPLORER}/{tx_hash_hex}"


async def _notify_swap(chat_id: str, wallet_label_or_addr: str, amount_in: float, sym_in: str, amount_out: float, sym_out: str, txh: str, fee_pls: Optional[float]) -> None:
    head = f"🧩 Swapped {amount_in:g} {sym_in} → {amount_out:g} {sym_out}"
    body = (
        f"<b>Wallet:</b> {wallet_label_or_addr}\n"
        f"<b>Tx:</b> {_tx_url(txh)}"
    )
    if fee_pls is not None:
        body += f"\n<b>Fee:</b> {fee_pls:g} PLS"
    await notify(chat_id, f"{head}\n{body}")


async def _notify_transfer(chat_id: str, incoming: bool, wallet_label_or_addr: str, symbol: str, amount: float, frm: str, to: str, txh: str, fee_pls: Optional[float]) -> None:
    head = ("🟢 Incoming" if incoming else "🔴 Outgoing") + f" {symbol} transfer"
    body = (
        f"<b>Wallet:</b> {wallet_label_or_addr}\n"
        f"<b>From:</b> {frm}\n"
        f"<b>To:</b> {to}\n"
        f"<b>Amount:</b> {amount:g} {symbol}\n"
        f"<b>Tx:</b> {_tx_url(txh)}"
    )
    if fee_pls is not None and not incoming:
        body += f"\n<b>Fee:</b> {fee_pls:g} PLS"
    await notify(chat_id, f"{head}\n{body}")


def _rule_matches(rule: Rule, token_id: Optional[int], direction: str, amount: float) -> bool:
    if rule.token_id != token_id:
        return False
    if rule.direction != "both" and rule.direction != direction:
        return False
    if amount < rule.min_amount:
        return False
    return True


async def _process_tx_for_wallet(session: AsyncSession, ww: WatchWallet, tx: Any, receipt: Any) -> None:
    """
    For a single tx that *touches* ww.address, decide if it's a pure transfer or a swap
    and broadcast accordingly (obeying rules). Suppress external/native transfer messages
    when a swap is detected.
    """
    wl = ww.address.lower()
    txh = tx["hash"].hex()

    # Native value + fee
    native_in  = 1 if (tx.get("to") and tx["to"].lower() == wl and int(tx.get("value", 0)) > 0) else 0
    native_out = 1 if (tx.get("from") and tx["from"].lower() == wl and int(tx.get("value", 0)) > 0) else 0
    native_amount_pls = float(Web3.from_wei(int(tx.get("value", 0)), "ether"))

    fee_pls: Optional[float] = None
    if tx.get("from") and tx["from"].lower() == wl:
        # only sender pays fee
        try:
            effective_price = receipt.get("effectiveGasPrice") or tx.get("gasPrice") or 0
            fee_pls = float(Web3.from_wei(int(effective_price) * int(receipt["gasUsed"]), "ether"))
        except Exception:
            fee_pls = None

    # Gather ERC20 transfers
    erc20_in: List[Tuple[str, float, str]] = []   # (symbol, amount, contract)
    erc20_out: List[Tuple[str, float, str]] = []

    for lg in receipt["logs"]:
        dec = _decode_erc20_transfer(lg)
        if not dec:
            continue
        frm, to, raw = dec
        direction = "in" if to.lower() == wl else ("out" if frm.lower() == wl else None)
        if not direction:
            continue
        tok = await _token_by_contract(session, lg["address"])
        if not tok:
            continue
        amount = float(raw) / (10 ** tok.decimals)
        if direction == "in":
            erc20_in.append((tok.symbol or lg["address"], amount, lg["address"]))
        else:
            erc20_out.append((tok.symbol or lg["address"], amount, lg["address"]))

    # Is this a swap?
    is_swap = _looks_like_swap(erc20_in, erc20_out, native_in * native_amount_pls, native_out * native_amount_pls)

    # Build quick token_id cache for rule checks
    # {contract -> Token} + {symbol -> Token} as fallback
    token_ids: Dict[str, int] = {}
    for (sym, _, contract) in erc20_in + erc20_out:
        tok = await _token_by_contract(session, contract)
        if tok:
            token_ids[contract.lower()] = tok.id

    # --- Notify per-user (by rules) ---
    for chat_id, rules in ww.rules_by_chat.items():
        # SWAP path
        if is_swap:
            # choose first legs as representative
            # prefer (out -> in), else (native_out -> in) or (out -> native_in)
            sym_in, amt_in = None, None
            sym_out, amt_out = None, None

            if erc20_out:
                sym_in, amt_in, _ = erc20_out[0]
            elif native_out and native_amount_pls > 0:
                sym_in, amt_in = "PLS", native_amount_pls

            if erc20_in:
                sym_out, amt_out, _ = erc20_in[0]
            elif native_in and native_amount_pls > 0:
                sym_out, amt_out = "PLS", native_amount_pls

            # If we couldn't classify, bail out quietly
            if not (sym_in and amt_in is not None and sym_out and amt_out is not None):
                continue

            # Apply rules: if EITHER leg matches a rule for this user, send the swap
            leg_out_ok = False
            if sym_in != "PLS":
                # find token_id of outgoing leg
                try:
                    out_contract = next(c for s, _, c in erc20_out if s == sym_in)
                    tid = token_ids.get(out_contract.lower())
                except StopIteration:
                    tid = None
                for r in rules:
                    if _rule_matches(r, tid, "out", float(amt_in)):
                        leg_out_ok = True
                        break
            else:
                # native out; token_id should be None
                for r in rules:
                    if _rule_matches(r, None, "out", float(amt_in)):
                        leg_out_ok = True
                        break

            leg_in_ok = False
            if sym_out != "PLS":
                try:
                    in_contract = next(c for s, _, c in erc20_in if s == sym_out)
                    tid = token_ids.get(in_contract.lower())
                except StopIteration:
                    tid = None
                for r in rules:
                    if _rule_matches(r, tid, "in", float(amt_out)):
                        leg_in_ok = True
                        break
            else:
                for r in rules:
                    if _rule_matches(r, None, "in", float(amt_out)):
                        leg_in_ok = True
                        break

            if leg_out_ok or leg_in_ok:
                wallet_name = ww.label or ww.address
                await _notify_swap(
                    chat_id=chat_id,
                    wallet_label_or_addr=wallet_name,
                    amount_in=float(amt_in),
                    sym_in=sym_in,
                    amount_out=float(amt_out),
                    sym_out=sym_out,
                    txh=txh,
                    fee_pls=fee_pls,          # show fee on swap (sender paid)
                )

            # IMPORTANT: do not fall through to pure transfer notifications for swaps
            continue

        # PURE TRANSFERS path (no swap)
        # 1) Native
        if native_amount_pls > 0:
            direction = "out" if native_out else ("in" if native_in else None)
            if direction:
                for r in rules:
                    if _rule_matches(r, None, direction, native_amount_pls):
                        wallet_name = ww.label or ww.address
                        await _notify_transfer(
                            chat_id=chat_id,
                            incoming=(direction == "in"),
                            wallet_label_or_addr=wallet_name,
                            symbol="PLS",
                            amount=native_amount_pls,
                            frm=tx.get("from") or "(contract)",
                            to=tx.get("to") or "(contract)",
                            txh=txh,
                            fee_pls=fee_pls if direction == "out" else None,
                        )
                        break  # one rule match is enough

        # 2) ERC20 Outs (pure)
        for sym, amt, contract in erc20_out:
            tid = token_ids.get(contract.lower())
            if tid is None:
                continue
            for r in rules:
                if _rule_matches(r, tid, "out", float(amt)):
                    wallet_name = ww.label or ww.address
                    await _notify_transfer(
                        chat_id=chat_id,
                        incoming=False,
                        wallet_label_or_addr=wallet_name,
                        symbol=sym,
                        amount=float(amt),
                        frm=tx.get("from") or ww.address,
                        to=tx.get("to") or "(contract)",
                        txh=txh,
                        fee_pls=fee_pls,     # only sender pays
                    )
                    break

        # 3) ERC20 Ins (pure)
        for sym, amt, contract in erc20_in:
            tid = token_ids.get(contract.lower())
            if tid is None:
                continue
            for r in rules:
                if _rule_matches(r, tid, "in", float(amt)):
                    wallet_name = ww.label or ww.address
                    await _notify_transfer(
                        chat_id=chat_id,
                        incoming=True,
                        wallet_label_or_addr=wallet_name,
                        symbol=sym,
                        amount=float(amt),
                        frm=tx.get("from") or "(contract)",
                        to=tx.get("to") or ww.address,
                        txh=txh,
                        fee_pls=None,        # never show fee on incoming
                    )
                    break


async def scan_loop() -> None:
    poll = float(settings.watcher_poll_interval)
    lookback = int(settings.watcher_lookback_blocks)

    _assert_rpc()
    _log(f"✅ connected to RPC: head={w3.eth.block_number}")
    _log(f"started. poll={poll}s, lookback={lookback}")

    while True:
        try:
            async with SessionLocal() as session:
                # load wallets+rules
                targets = await _load_watch_targets(session)
                if not targets:
                    await asyncio.sleep(poll)
                    continue

                # get head once per cycle
                head = w3.eth.block_number

                # iterate all wallets we track
                for wal_row in (await session.execute(select(Wallet).where(Wallet.id.in_(select(UserWallet.wallet_id))))).scalars().all():
                    # only proceed if this address is among our targets
                    ww = next((t for t in targets if t.address.lower() == wal_row.address.lower()), None)
                    if not ww:
                        # nobody enabled for this wallet now; fast-forward
                        wal_row.last_scanned_block = head
                        session.add(wal_row)
                        await session.commit()
                        continue

                    # compute from block
                    start = max(int(wal_row.last_scanned_block or 0), head - lookback)
                    if start >= head:
                        continue

                    wl = wal_row.address.lower()
                    for b in range(start + 1, head + 1):
                        block = w3.eth.get_block(b, full_transactions=True)
                        # only transactions where from/to is us (fast prefilter)
                        for tx in block.transactions:
                            f = (tx.get("from") or "").lower()
                            t = (tx.get("to") or "").lower()
                            if wl not in (f, t):
                                continue
                            receipt = w3.eth.get_transaction_receipt(tx["hash"])
                            await _process_tx_for_wallet(session, ww, tx, receipt)

                        wal_row.last_scanned_block = b
                        session.add(wal_row)
                        await session.commit()

        except Exception as e:
            _log(f"ERROR: {e}")

        await asyncio.sleep(poll)


if __name__ == "__main__":
    asyncio.run(scan_loop())
