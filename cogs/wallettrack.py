import copy
import re
import time
from urllib.parse import quote

import aiohttp
import discord
from discord.ext import commands, tasks

import owners
import ui

m = None

WSOL_MINT = "So11111111111111111111111111111111111111112"
WBNB = "0xbb4cdb9cbd36b01bd1cbaebf2de08d9173bc095c"
LAMPORTS = 1000000000
ADDR_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
EVM_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")

DEFAULTS = {
    "helius_key": "",
    "alchemy_key": "",
    "max_trackers": 10,
}

_meta_cache = {}
_sol_price_cache = {"price": 0.0, "at": 0.0}


def cfg() -> dict:
    c = m.store.data.setdefault("wallet_tracker_cfg", {})
    for k, v in DEFAULTS.items():
        c.setdefault(k, copy.deepcopy(v))
    return c


def trackers() -> list:
    return m.store.data.setdefault("wallet_trackers", [])


def positions() -> dict:
    return m.store.data.setdefault("wallet_positions", {})


def pnl() -> dict:
    return m.store.data.setdefault("wallet_pnl", {})


def chain_of(addr: str) -> str:
    return "bnb" if EVM_RE.match(addr or "") else "sol"


def base_sym(chain: str) -> str:
    return "bnb" if chain == "bnb" else "sol"


def short(addr: str) -> str:
    return addr[:4] + "..." + addr[-4:]


def fmt_base(x: float, sym: str) -> str:
    return f"{x:,.4f} {sym}"


def fmt_usd(x: float) -> str:
    return f"${x:,.2f}"


def find_tracker(addr: str):
    return next((t for t in trackers() if t["address"] == addr), None)


async def _get_json(url: str):
    timeout = aiohttp.ClientTimeout(total=20, connect=5)
    async with aiohttp.ClientSession(timeout=timeout, headers={"Accept": "application/json"}) as s:
        async with s.get(url) as r:
            if r.status != 200:
                return None
            try:
                return await r.json()
            except ValueError:
                return None


async def _post_json(url: str, payload: dict):
    timeout = aiohttp.ClientTimeout(total=20, connect=5)
    async with aiohttp.ClientSession(timeout=timeout, headers={"Accept": "application/json"}) as s:
        async with s.post(url, json=payload) as r:
            if r.status != 200:
                return None
            try:
                return await r.json()
            except ValueError:
                return None


async def _helius_txs(address: str, api_key: str, limit: int = 5):
    url = ("https://api.helius.xyz/v0/addresses/" + address + "/transactions"
           f"?api-key={api_key}&type=SWAP&limit={limit}")
    return await _get_json(url)


async def _alchemy_rpc(api_key: str, method: str, params: list):
    data = await _post_json("https://bnb-mainnet.g.alchemy.com/v2/" + api_key,
                            {"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
    if not isinstance(data, dict):
        return None
    return data.get("result")


async def _bnb_block(api_key: str):
    res = await _alchemy_rpc(api_key, "eth_blockNumber", [])
    try:
        return int(res, 16)
    except (TypeError, ValueError):
        return None


async def _bnb_transfers(api_key: str, address: str, from_block: int):
    out = []
    for field in ("fromAddress", "toAddress"):
        params = [{"fromBlock": hex(from_block), "toBlock": "latest",
                   field: address, "category": ["external", "internal", "erc20"],
                   "withMetadata": False, "excludeZeroValue": True, "maxCount": "0x64"}]
        res = await _alchemy_rpc(api_key, "alchemy_getAssetTransfers", params)
        if isinstance(res, dict):
            out.extend(res.get("transfers") or [])
    return out


def _sol_leg(tx: dict, address: str) -> float:
    out = 0.0
    inn = 0.0
    for t in tx.get("nativeTransfers") or []:
        try:
            amt = float(t.get("amount") or 0) / LAMPORTS
        except (TypeError, ValueError):
            continue
        if t.get("fromUserAccount") == address:
            out += amt
        if t.get("toUserAccount") == address:
            inn += amt
    for t in tx.get("tokenTransfers") or []:
        if t.get("mint") != WSOL_MINT:
            continue
        try:
            amt = float(t.get("tokenAmount") or 0)
        except (TypeError, ValueError):
            continue
        if t.get("fromUserAccount") == address:
            out += amt
        if t.get("toUserAccount") == address:
            inn += amt
    return inn - out


def parse_trade(tx: dict, address: str):
    if not isinstance(tx, dict):
        return None
    sig = tx.get("signature")
    if not sig:
        return None
    incoming = {}
    outgoing = {}
    for t in tx.get("tokenTransfers") or []:
        mint = t.get("mint")
        if not mint or mint == WSOL_MINT:
            continue
        try:
            amt = float(t.get("tokenAmount") or 0)
        except (TypeError, ValueError):
            continue
        if amt <= 0:
            continue
        if t.get("toUserAccount") == address:
            incoming[mint] = incoming.get(mint, 0.0) + amt
        if t.get("fromUserAccount") == address:
            outgoing[mint] = outgoing.get(mint, 0.0) + amt
    sol_net = _sol_leg(tx, address)
    if incoming and sol_net < 0:
        mint, qty = max(incoming.items(), key=lambda kv: kv[1])
        return {"sig": sig, "ts": tx.get("timestamp") or 0, "mint": mint,
                "side": "buy", "token_amount": qty, "sol_amount": abs(sol_net)}
    if outgoing and sol_net > 0:
        mint, qty = max(outgoing.items(), key=lambda kv: kv[1])
        return {"sig": sig, "ts": tx.get("timestamp") or 0, "mint": mint,
                "side": "sell", "token_amount": qty, "sol_amount": sol_net}
    return None


def parse_bnb_trades(transfers: list, address: str) -> list:
    wallet = (address or "").lower()
    by_hash = {}
    for t in transfers or []:
        if not isinstance(t, dict):
            continue
        h = t.get("hash")
        if not h:
            continue
        by_hash.setdefault(h, []).append(t)
    trades = []
    for h, items in by_hash.items():
        bnb_net = 0.0
        incoming = {}
        outgoing = {}
        block = 0
        try:
            block = int((items[0].get("blockNum") or "0x0"), 16)
        except (TypeError, ValueError):
            block = 0
        for t in items:
            try:
                val = float(t.get("value") or 0)
            except (TypeError, ValueError):
                continue
            if val <= 0:
                continue
            cat = t.get("category")
            frm = (t.get("from") or "").lower()
            to = (t.get("to") or "").lower()
            contract = ((t.get("rawContract") or {}).get("address") or "").lower()
            if cat in ("external", "internal") and (t.get("asset") or "") == "BNB":
                if frm == wallet:
                    bnb_net -= val
                if to == wallet:
                    bnb_net += val
            elif cat == "erc20" and contract:
                if contract == WBNB:
                    if frm == wallet:
                        bnb_net -= val
                    if to == wallet:
                        bnb_net += val
                elif to == wallet:
                    incoming[contract] = incoming.get(contract, 0.0) + val
                elif frm == wallet:
                    outgoing[contract] = outgoing.get(contract, 0.0) + val
        if incoming and bnb_net < 0:
            mint, qty = max(incoming.items(), key=lambda kv: kv[1])
            trades.append({"sig": h, "ts": 0, "mint": mint, "side": "buy",
                           "token_amount": qty, "base_amount": abs(bnb_net), "block": block})
        elif outgoing and bnb_net > 0:
            mint, qty = max(outgoing.items(), key=lambda kv: kv[1])
            trades.append({"sig": h, "ts": 0, "mint": mint, "side": "sell",
                           "token_amount": qty, "base_amount": bnb_net, "block": block})
    trades.sort(key=lambda x: x.get("block") or 0)
    return trades


async def _token_meta(mint: str) -> dict:
    now = time.time()
    hit = _meta_cache.get(mint)
    if hit and now - hit[0] < 300:
        return hit[1]
    data = await _get_json("https://api.dexscreener.com/latest/dex/tokens/" + mint)
    meta = {"symbol": short(mint), "name": "", "price_usd": 0.0, "mcap": 0.0}
    try:
        pairs = (data or {}).get("pairs") or []
        if pairs:
            p = max(pairs, key=lambda x: float((x.get("liquidity") or {}).get("usd") or 0))
            meta["symbol"] = (p.get("baseToken") or {}).get("symbol") or meta["symbol"]
            meta["name"] = (p.get("baseToken") or {}).get("name") or ""
            meta["price_usd"] = float(p.get("priceUsd") or 0)
            meta["mcap"] = float(p.get("marketCap") or p.get("fdv") or 0)
    except (TypeError, ValueError):
        pass
    _meta_cache[mint] = (now, meta)
    return meta


def fmt_price(x: float) -> str:
    if x >= 1:
        return f"${x:,.2f}"
    if x >= 0.01:
        return f"${x:,.4f}"
    if x >= 0.0001:
        return f"${x:,.6f}"
    return f"${x:,.8f}"


def fmt_big(x: float) -> str:
    if x >= 1000000000000:
        return f"${x / 1000000000000:,.2f}t"
    if x >= 1000000000:
        return f"${x / 1000000000:,.2f}b"
    if x >= 1000000:
        return f"${x / 1000000:,.2f}m"
    if x >= 1000:
        return f"${x / 1000:,.1f}k"
    return f"${x:,.2f}"


def _ds_pair_meta(p: dict) -> dict:
    meta = {"symbol": "", "name": "", "price_usd": 0.0, "change_24h": 0.0, "mcap": 0.0,
            "fdv": 0.0, "volume_24h": 0.0, "liquidity_usd": 0.0, "chain": "", "dex": "", "url": ""}
    try:
        meta["symbol"] = (p.get("baseToken") or {}).get("symbol") or ""
        meta["name"] = (p.get("baseToken") or {}).get("name") or ""
        meta["price_usd"] = float(p.get("priceUsd") or 0)
        meta["change_24h"] = float((p.get("priceChange") or {}).get("h24") or 0)
        meta["mcap"] = float(p.get("marketCap") or 0)
        meta["fdv"] = float(p.get("fdv") or 0)
        meta["volume_24h"] = float((p.get("volume") or {}).get("h24") or 0)
        meta["liquidity_usd"] = float((p.get("liquidity") or {}).get("usd") or 0)
        meta["chain"] = p.get("chainId") or ""
        meta["dex"] = p.get("dexId") or ""
        meta["url"] = p.get("url") or ""
    except (TypeError, ValueError):
        pass
    return meta


async def _cg_coin(query: str):
    data = await _get_json("https://api.coingecko.com/api/v3/search?query=" + quote(query))
    coins = (data or {}).get("coins") or []
    if not coins:
        return None
    q = query.lower()
    pick = next((c for c in coins if (c.get("symbol") or "").lower() == q), None)
    if pick is None:
        pick = next((c for c in coins if (c.get("name") or "").lower() == q), None)
    if pick is None:
        pick = coins[0]
    return pick


async def _cg_price(coin_id: str):
    data = await _get_json("https://api.coingecko.com/api/v3/simple/price?ids=" + quote(coin_id)
                           + "&vs_currencies=usd&include_market_cap=true&include_24hr_vol=true&include_24hr_change=true")
    try:
        return (data or {}).get(coin_id) or None
    except AttributeError:
        return None


async def _coin_lookup(query: str):
    if ADDR_RE.match(query) or EVM_RE.match(query):
        data = await _get_json("https://api.dexscreener.com/latest/dex/tokens/" + query)
        pairs = (data or {}).get("pairs") or []
        if not pairs:
            return None
        p = max(pairs, key=lambda x: float((x.get("liquidity") or {}).get("usd") or 0))
        meta = _ds_pair_meta(p)
        meta["source"] = "dexscreener"
        return meta
    pick = None
    try:
        pick = await _cg_coin(query)
    except Exception:
        pick = None
    if pick:
        price = None
        try:
            price = await _cg_price(pick.get("id") or "")
        except Exception:
            price = None
        if price and price.get("usd"):
            return {"symbol": (pick.get("symbol") or "").upper(), "name": pick.get("name") or "",
                    "price_usd": float(price.get("usd") or 0),
                    "change_24h": float(price.get("usd_24h_change") or 0),
                    "mcap": float(price.get("usd_market_cap") or 0), "fdv": 0.0,
                    "volume_24h": float(price.get("usd_24h_vol") or 0), "liquidity_usd": 0.0,
                    "chain": "", "dex": "",
                    "url": "https://www.coingecko.com/en/coins/" + (pick.get("id") or ""),
                    "source": "coingecko"}
    data = await _get_json("https://api.dexscreener.com/latest/dex/search?q=" + quote(query))
    pairs = (data or {}).get("pairs") or []
    if not pairs:
        return None
    p = max(pairs, key=lambda x: float((x.get("liquidity") or {}).get("usd") or 0))
    meta = _ds_pair_meta(p)
    meta["source"] = "dexscreener"
    return meta


async def _sol_price() -> float:
    now = time.time()
    if _sol_price_cache["price"] > 0 and now - _sol_price_cache["at"] < 60:
        return _sol_price_cache["price"]
    price = 0.0
    data = await _get_json("https://api.jup.ag/price/v2?ids=" + WSOL_MINT)
    try:
        price = float((data.get("data") or {}).get(WSOL_MINT, {}).get("price") or 0)
    except (TypeError, ValueError, AttributeError):
        price = 0.0
    if price <= 0:
        meta = await _token_meta(WSOL_MINT)
        price = meta.get("price_usd") or 0.0
    _sol_price_cache["price"] = price
    _sol_price_cache["at"] = now
    return price


def apply_trade(addr: str, mint: str, side: str, token_amount: float, base_amount: float, base_price: float):
    pos = positions().setdefault(addr, {}).setdefault(
        mint, {"amount": 0.0, "cost_base": 0.0, "cost_usd": 0.0})
    p = pnl().setdefault(addr, {"realized_base": 0.0, "realized_usd": 0.0,
                                "trades": 0, "wins": 0, "losses": 0})
    usd = base_amount * base_price if base_price > 0 else 0.0
    realized_base = 0.0
    realized_usd = 0.0
    if side == "buy":
        pos["amount"] += token_amount
        pos["cost_base"] += base_amount
        pos["cost_usd"] += usd
    else:
        if pos["amount"] > 0:
            avg_base = pos["cost_base"] / pos["amount"]
            avg_usd = pos["cost_usd"] / pos["amount"]
            take = min(token_amount, pos["amount"])
            realized_base = base_amount - take * avg_base
            realized_usd = usd - take * avg_usd
            pos["amount"] -= take
            pos["cost_base"] -= take * avg_base
            pos["cost_usd"] -= take * avg_usd
            if pos["amount"] <= 1e-9:
                positions()[addr].pop(mint, None)
        else:
            realized_base = base_amount
            realized_usd = usd
        p["realized_base"] += realized_base
        p["realized_usd"] += realized_usd
        if realized_base > 0.0000001:
            p["wins"] += 1
        elif realized_base < -0.0000001:
            p["losses"] += 1
    p["trades"] += 1
    return realized_base, realized_usd


async def _dm(owner_id: int, view) -> bool:
    user = m.bot.get_user(owner_id)
    if user is None:
        try:
            user = await m.bot.fetch_user(owner_id)
        except Exception:
            return False
    if user is None:
        return False
    try:
        await user.send(view=view)
        return True
    except discord.HTTPException:
        return False


async def _alert(tracker: dict, trade: dict, meta: dict, base_price: float, realized: tuple):
    chain = tracker.get("chain") or "sol"
    sym = base_sym(chain)
    name = tracker.get("name") or short(tracker["address"])
    token_sym = meta.get("symbol") or short(trade["mint"])
    token_name = f"**{token_sym}**" + (f" ({meta['name']})" if meta.get("name") else "")
    base_amount = trade.get("base_amount", trade.get("sol_amount", 0))
    price_base = base_amount / trade["token_amount"] if trade["token_amount"] else 0
    lines = [f"wallet **{name}** // `{short(tracker['address'])}`",
             f"{token_name} // {trade['token_amount']:,.2f} {token_sym}"]
    if trade["side"] == "buy":
        title = "wallet buy"
        lines.append(f"spent **{fmt_base(base_amount, sym)}**"
                     + (f" ({fmt_usd(base_amount * base_price)})" if base_price > 0 else ""))
        lines.append(f"price **{price_base:.8f} {sym}**"
                     + (f" (${price_base * base_price:.6f})" if base_price > 0 else ""))
    else:
        title = "wallet sell"
        lines.append(f"got **{fmt_base(base_amount, sym)}**"
                     + (f" ({fmt_usd(base_amount * base_price)})" if base_price > 0 else ""))
        lines.append(f"price **{price_base:.8f} {sym}**"
                     + (f" (${price_base * base_price:.6f})" if base_price > 0 else ""))
        r_base, r_usd = realized
        sign = "+" if r_base >= 0 else "-"
        lines.append(f"realized pnl **{sign}{fmt_base(abs(r_base), sym)}**"
                     + (f" ({sign}{fmt_usd(abs(r_usd))})" if base_price > 0 else ""))
        p = pnl().get(tracker["address"]) or {}
        total = float(p.get("realized_base") or 0)
        tsign = "+" if total >= 0 else "-"
        lines.append(f"wallet total realized **{tsign}{fmt_base(abs(total), sym)}**"
                     + (f" ({tsign}{fmt_usd(abs(float(p.get('realized_usd') or 0)))})" if base_price > 0 else ""))
    if meta.get("mcap"):
        lines.append(f"mcap **{fmt_usd(meta['mcap'])}**")
    if chain == "bnb":
        lines.append(f"https://bscscan.com/tx/{trade['sig']}")
    else:
        lines.append(f"https://solscan.io/tx/{trade['sig']}")
    await _dm(tracker["owner"], ui.panel(title, "\n".join(lines),
                                         kind="ok" if trade["side"] == "buy" else "warn"))


async def _check_sol(t: dict, key: str, base_price: float) -> bool:
    addr = t["address"]
    try:
        txs = await _helius_txs(addr, key)
    except Exception:
        return False
    if not txs:
        return False
    seen = t.setdefault("seen", [])
    changed = False
    for tx in reversed(txs):
        sig = (tx or {}).get("signature")
        if not sig or sig in seen:
            continue
        seen.append(sig)
        t["seen"] = seen[-50:]
        changed = True
        try:
            trade = parse_trade(tx, addr)
        except Exception:
            trade = None
        if trade is None:
            continue
        trade["base_amount"] = trade.get("sol_amount", 0)
        meta = {"symbol": short(trade["mint"]), "name": "", "price_usd": 0.0, "mcap": 0.0}
        try:
            meta = await _token_meta(trade["mint"])
        except Exception:
            pass
        realized = apply_trade(addr, trade["mint"], trade["side"],
                               trade["token_amount"], trade["base_amount"], base_price)
        try:
            await _alert(t, trade, meta, base_price, realized)
        except Exception:
            pass
    return changed


async def _check_bnb(t: dict, key: str, base_price: float) -> bool:
    addr = t["address"]
    last = t.get("last_block")
    if last is None:
        block = None
        try:
            block = await _bnb_block(key)
        except Exception:
            block = None
        if block is None:
            return False
        t["last_block"] = block
        return True
    try:
        transfers = await _bnb_transfers(key, addr, int(last))
    except Exception:
        return False
    if not transfers:
        return False
    seen = t.setdefault("seen", [])
    changed = False
    max_block = int(last)
    try:
        trades = parse_bnb_trades(transfers, addr)
    except Exception:
        trades = []
    for tr in transfers:
        try:
            b = int((tr.get("blockNum") or "0x0"), 16)
        except (TypeError, ValueError):
            b = int(last)
        if b > max_block:
            max_block = b
    for trade in trades:
        sig = trade["sig"]
        if sig in seen:
            continue
        seen.append(sig)
        t["seen"] = seen[-50:]
        changed = True
        meta = {"symbol": short(trade["mint"]), "name": "", "price_usd": 0.0, "mcap": 0.0}
        try:
            meta = await _token_meta(trade["mint"])
        except Exception:
            pass
        realized = apply_trade(addr, trade["mint"], trade["side"],
                               trade["token_amount"], trade["base_amount"], base_price)
        try:
            await _alert(t, trade, meta, base_price, realized)
        except Exception:
            pass
    t["last_block"] = max_block
    return changed or max_block != int(last)


async def check_once():
    c = cfg()
    sol_key = (c.get("helius_key") or "").strip()
    bnb_key = (c.get("alchemy_key") or "").strip()
    active = [t for t in trackers() if t.get("enabled", True)]
    if not active:
        return
    sol_price = 0.0
    bnb_price = 0.0
    if sol_key and any((t.get("chain") or "sol") == "sol" for t in active):
        try:
            sol_price = await _sol_price()
        except Exception:
            sol_price = 0.0
    if bnb_key and any((t.get("chain") or "sol") == "bnb" for t in active):
        try:
            meta = await _token_meta(WBNB)
            bnb_price = meta.get("price_usd") or 0.0
        except Exception:
            bnb_price = 0.0
    changed = False
    for t in active:
        chain = t.get("chain") or "sol"
        if chain == "bnb":
            if not bnb_key:
                continue
            if await _check_bnb(t, bnb_key, bnb_price):
                changed = True
        else:
            if not sol_key:
                continue
            if await _check_sol(t, sol_key, sol_price):
                changed = True
    if changed:
        m.store.save()


def panel_data() -> dict:
    c = cfg()
    out = []
    for t in trackers():
        p = pnl().get(t["address"]) or {}
        out.append({"address": t["address"], "name": t.get("name") or "",
                    "owner": t.get("owner"), "enabled": bool(t.get("enabled", True)),
                    "chain": t.get("chain") or "sol",
                    "added": t.get("added") or 0,
                    "realized_base": float(p.get("realized_base") or 0),
                    "realized_usd": float(p.get("realized_usd") or 0),
                    "trades": int(p.get("trades") or 0)})
    return {"helius_key_set": bool((c.get("helius_key") or "").strip()),
            "alchemy_key_set": bool((c.get("alchemy_key") or "").strip()),
            "max_trackers": int(c.get("max_trackers") or 10),
            "trackers": out}


class WalletTrack(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        if not self.track_loop.is_running():
            self.track_loop.start()

    def cog_unload(self):
        self.track_loop.cancel()

    @tasks.loop(seconds=30)
    async def track_loop(self):
        try:
            await check_once()
        except Exception as ex:
            print(f"WalletTrack: check failed: {ex!r}")

    @track_loop.before_loop
    async def _wait(self):
        await m.bot.wait_until_ready()

    def _gate(self, ctx) -> bool:
        return owners.is_helper(ctx.author)

    @commands.command(name="track")
    async def track_cmd(self, ctx, arg: str = "", *, rest: str = ""):
        if not self._gate(ctx):
            return await m.err(ctx, "only the owner can track wallets.", title="wallet tracker")
        if not arg:
            c = cfg()
            lines = []
            lines.append(f"helius key (solana): {'set' if (c.get('helius_key') or '').strip() else 'not set'}"
                         " // free at helius.dev")
            lines.append(f"alchemy key (bnb chain): {'set' if (c.get('alchemy_key') or '').strip() else 'not set'}"
                         " // free at alchemy.com, enable bnb smart chain for the app")
            lines.append(f"tracking {len(trackers())}/{int(c.get('max_trackers') or 10)} wallets"
                         " // checked every 30 seconds")
            lines.append("")
            lines.append(f"`{m.PREFIX}track <wallet address> [name]` to add one")
            lines.append("solana addresses are base58, bnb chain addresses start with 0x")
            lines.append(f"`{m.PREFIX}tracks` to list them")
            lines.append(f"`{m.PREFIX}trackpnl <wallet address>` for the full pnl breakdown")
            lines.append(f"`{m.PREFIX}untrack <wallet address>` to stop tracking one")
            lines.append(f"`{m.PREFIX}track key <key>` sets the helius key, "
                         f"`{m.PREFIX}track key alchemy <key>` sets the alchemy key, both in dm only")
            return await m.ok(ctx, "\n".join(lines), title="wallet tracker")
        if arg.lower() == "key":
            if ctx.guild is not None:
                return await m.err(ctx, "send keys in dm with me, not in a server.",
                                   title="wallet tracker")
            parts = (rest or "").strip().split(None, 1)
            if not parts:
                return await m.err(ctx, "give the key after `key`.",
                                   title="wallet tracker", usage=f"{m.PREFIX}track key <helius api key>")
            if parts[0].lower() == "alchemy":
                if len(parts) < 2 or not parts[1].strip():
                    return await m.err(ctx, "give the key after `alchemy`.",
                                       title="wallet tracker", usage=f"{m.PREFIX}track key alchemy <alchemy api key>")
                cfg()["alchemy_key"] = parts[1].strip()
                m.store.save()
                return await m.ok(ctx, "alchemy key saved. bnb chain wallet checks will run every 30 seconds.",
                                  title="wallet tracker")
            cfg()["helius_key"] = parts[0].strip()
            m.store.save()
            return await m.ok(ctx, "helius key saved. solana wallet checks will run every 30 seconds.",
                              title="wallet tracker")
        addr = arg.strip()
        chain = chain_of(addr)
        if chain == "bnb":
            if not EVM_RE.match(addr):
                return await m.err(ctx, "that doesn't look like a bnb chain wallet address.",
                                   title="wallet tracker", usage=f"{m.PREFIX}track <wallet address> [name]")
        elif not ADDR_RE.match(addr):
            return await m.err(ctx, "that doesn't look like a solana wallet address.",
                               title="wallet tracker", usage=f"{m.PREFIX}track <wallet address> [name]")
        if find_tracker(addr) is not None:
            return await m.err(ctx, "that wallet is already being tracked.", title="wallet tracker")
        if len(trackers()) >= max(1, int(cfg().get("max_trackers") or 10)):
            return await m.err(ctx, f"you can track up to {int(cfg().get('max_trackers') or 10)} wallets at once.",
                               title="wallet tracker")
        t = {"address": addr, "name": (rest or "").strip()[:40], "owner": ctx.author.id,
             "added": time.time(), "enabled": True, "seen": [], "chain": chain}
        if chain == "bnb":
            key = (cfg().get("alchemy_key") or "").strip()
            if key:
                try:
                    block = await _bnb_block(key)
                    if block is not None:
                        t["last_block"] = block
                except Exception:
                    pass
        else:
            key = (cfg().get("helius_key") or "").strip()
            if key:
                try:
                    txs = await _helius_txs(addr, key)
                    if txs:
                        t["seen"] = [x.get("signature") for x in txs if x.get("signature")][:50]
                except Exception:
                    pass
        trackers().append(t)
        m.store.save()
        label = f"**{t['name']}**" if t["name"] else f"`{short(addr)}`"
        if chain == "bnb":
            note = "" if (cfg().get("alchemy_key") or "").strip() else \
                " // set an alchemy key first with `,track key alchemy <key>` in dm, or no alerts will come through."
        else:
            note = "" if (cfg().get("helius_key") or "").strip() else \
                " // set a helius key first with `,track key <key>` in dm, or no alerts will come through."
        await m.ok(ctx, f"tracking {label} on {'bnb chain' if chain == 'bnb' else 'solana'}. "
                        f"you'll get a dm for every buy and sell, with pnl on every sale.{note}",
                   title="wallet tracker")

    @commands.command(name="untrack")
    async def untrack_cmd(self, ctx, *, arg: str = ""):
        if not self._gate(ctx):
            return await m.err(ctx, "only the owner can track wallets.", title="wallet tracker")
        addr = (arg or "").strip()
        t = find_tracker(addr)
        if t is None:
            return await m.err(ctx, "that wallet isn't being tracked.", title="wallet tracker",
                               usage=f"{m.PREFIX}untrack <wallet address>")
        trackers().remove(t)
        positions().pop(addr, None)
        pnl().pop(addr, None)
        m.store.save()
        await m.ok(ctx, f"stopped tracking `{short(addr)}`. its positions and pnl were cleared.",
                   title="wallet tracker")

    @commands.command(name="tracks", aliases=["tracked"])
    async def tracks_cmd(self, ctx):
        if not self._gate(ctx):
            return await m.err(ctx, "only the owner can track wallets.", title="wallet tracker")
        if not trackers():
            return await ctx.send(view=ui.panel("tracked wallets",
                                                f"nothing yet. `{m.PREFIX}track <wallet address> [name]` to add one."))
        lines = []
        for t in trackers():
            p = pnl().get(t["address"]) or {}
            total = float(p.get("realized_base") or 0)
            sign = "+" if total >= 0 else "-"
            sym = base_sym(t.get("chain") or "sol")
            label = f"**{t['name']}**" if t.get("name") else f"`{short(t['address'])}`"
            state = "" if t.get("enabled", True) else " // paused"
            lines.append(f"{label} // {'bnb' if (t.get('chain') or 'sol') == 'bnb' else 'sol'}"
                         f" // realized **{sign}{fmt_base(abs(total), sym)}**"
                         f" // {int(p.get('trades') or 0)} trades{state}")
        await ctx.send(view=ui.panel("tracked wallets", "\n".join(lines)))

    @commands.command(name="trackpnl")
    async def trackpnl_cmd(self, ctx, *, arg: str = ""):
        if not self._gate(ctx):
            return await m.err(ctx, "only the owner can track wallets.", title="wallet tracker")
        addr = (arg or "").strip()
        t = find_tracker(addr)
        if t is None and not (ADDR_RE.match(addr) or EVM_RE.match(addr)):
            return await m.err(ctx, "give a tracked wallet address.", title="wallet tracker",
                               usage=f"{m.PREFIX}trackpnl <wallet address>")
        chain = (t.get("chain") if t else chain_of(addr)) or "sol"
        sym = base_sym(chain)
        p = pnl().get(addr) or {}
        total_base = float(p.get("realized_base") or 0)
        total_usd = float(p.get("realized_usd") or 0)
        sign = "+" if total_base >= 0 else "-"
        lines = [f"wallet **{t['name']}**" if t and t.get("name") else f"wallet `{short(addr)}`",
                 f"realized pnl **{sign}{fmt_base(abs(total_base), sym)}** ({sign}{fmt_usd(abs(total_usd))})",
                 f"trades **{int(p.get('trades') or 0)}** // wins **{int(p.get('wins') or 0)}**"
                 f" // losses **{int(p.get('losses') or 0)}**"]
        open_pos = positions().get(addr) or {}
        if open_pos:
            lines.append("")
            lines.append("open positions:")
            base_price = 0.0
            try:
                if chain == "bnb":
                    meta = await _token_meta(WBNB)
                    base_price = meta.get("price_usd") or 0.0
                else:
                    base_price = await _sol_price()
            except Exception:
                base_price = 0.0
            for mint, pos in open_pos.items():
                meta = {"symbol": short(mint), "name": "", "price_usd": 0.0, "mcap": 0.0}
                try:
                    meta = await _token_meta(mint)
                except Exception:
                    pass
                amt = float(pos.get("amount") or 0)
                cost_base = float(pos.get("cost_base") or 0)
                avg = cost_base / amt if amt else 0
                cur_base = 0.0
                if meta.get("price_usd") and base_price > 0:
                    cur_base = amt * meta["price_usd"] / base_price
                unrl = cur_base - cost_base
                usign = "+" if unrl >= 0 else "-"
                lines.append(f"**{meta.get('symbol') or short(mint)}** // holding {amt:,.2f}"
                             f" // avg {avg:.8f} {sym} // now {fmt_base(cur_base, sym)}"
                             f" // unrealized **{usign}{fmt_base(abs(unrl), sym)}**")
        else:
            lines.append("")
            lines.append("no open positions.")
        await ctx.send(view=ui.panel("wallet pnl", "\n".join(lines)))

    @commands.command(name="coin")
    async def coin_cmd(self, ctx, *, query: str = ""):
        query = (query or "").strip()
        if not query:
            return await m.err(ctx, "give a coin to check.", title="coin price",
                               usage=f"{m.PREFIX}coin <symbol, name or address>")
        meta = None
        try:
            meta = await _coin_lookup(query)
        except Exception:
            meta = None
        if not meta or not meta.get("price_usd"):
            return await m.err(ctx, f"couldn't find a price for `{query}`.", title="coin price")
        sym = meta.get("symbol") or query.upper()
        name = meta.get("name") or ""
        chg = float(meta.get("change_24h") or 0)
        sign = "+" if chg >= 0 else "-"
        lines = [f"**{sym}**" + (f" // {name}" if name else ""),
                 f"price **{fmt_price(meta['price_usd'])}** // 24h **{sign}{abs(chg):.2f}%**"]
        mcap = float(meta.get("mcap") or 0)
        if mcap > 0:
            lines.append(f"market cap **{fmt_big(mcap)}**")
        vol = float(meta.get("volume_24h") or 0)
        if vol > 0:
            lines.append(f"24h volume **{fmt_big(vol)}**")
        liq = float(meta.get("liquidity_usd") or 0)
        if liq > 0:
            lines.append(f"liquidity **{fmt_big(liq)}**")
        chain = meta.get("chain") or ""
        dex = meta.get("dex") or ""
        if chain or dex:
            lines.append(f"chain **{chain}**" + (f" // dex **{dex}**" if dex else ""))
        url = meta.get("url") or ""
        if url:
            lines.append(url)
        await ctx.send(view=ui.panel("coin price", "\n".join(lines)))
