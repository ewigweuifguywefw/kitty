import copy
import re
import time

import aiohttp
import discord
from discord.ext import commands, tasks

import owners
import style
import ui

m = None

CG_MARKETS = ("https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd"
              "&order=market_cap_desc&per_page=250&page=1&price_change_percentage=24h")
CG_MEME = ("https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd"
           "&category=meme-token&order=percent_change_24h_desc&per_page=50&page=1"
           "&price_change_percentage=24h")
CG_EXCHANGES = "https://api.coingecko.com/api/v3/exchanges?per_page=250&page=1"
DS_BOOSTS = "https://api.dexscreener.com/token-boosts/latest/v1"
DS_TOKENS = "https://api.dexscreener.com/latest/dex/tokens/"

HIGH_TRUST = 8
PINNED_EXCHANGE = {"name": "USwap", "url": "https://app.uswap.net/",
                    "note": "0.5% swap fee, 0% on weekends", "pinned": True}
CRYPTO_MIN_MCAP = 10000000.0
CRYPTO_MIN_VOL = 1000000.0
CRYPTO_MAX_RANK = 500
MEME_MIN_LIQ = 10000.0
MEME_MIN_VOL = 5000.0
MEME_MIN_TXNS = 50
MEME_MIN_AGE_MS = 3600000
MEME_MIN_MCAP = 250000.0
MAIN_DEXES = ("raydium", "orca", "meteora", "pancakeswap")
FEE_SCHEDULES = [
    {"names": ("mxc", "mexc"), "maker": 0.0, "taker": 0.05},
    {"names": ("okex", "okx"), "maker": 0.08, "taker": 0.10},
    {"names": ("binance",), "maker": 0.10, "taker": 0.10},
    {"names": ("bybit_spot", "bybit"), "maker": 0.10, "taker": 0.10},
    {"names": ("bitget",), "maker": 0.10, "taker": 0.10},
    {"names": ("kucoin",), "maker": 0.10, "taker": 0.10},
    {"names": ("gate", "gateio"), "maker": 0.10, "taker": 0.20},
    {"names": ("bitfinex",), "maker": 0.10, "taker": 0.20},
    {"names": ("huobi", "htx"), "maker": 0.10, "taker": 0.20},
    {"names": ("crypto_com", "cryptocom", "cryptocomexchange"), "maker": 0.25, "taker": 0.50},
    {"names": ("bitstamp",), "maker": 0.30, "taker": 0.40},
    {"names": ("kraken",), "maker": 0.40, "taker": 0.80},
    {"names": ("gdax", "coinbase", "coinbaseexchange"), "maker": 0.50, "taker": 0.90},
    {"names": ("gemini",), "maker": 0.60, "taker": 1.20},
]

MEME_CHAINS = ("solana", "bsc")
UA = {"Accept": "application/json", "User-Agent": "kitty-discord-bot/1.0"}

DEFAULTS = {
    "channel_id": 0,
    "interval_hours": 24,
    "enabled": False,
    "markets": "both",
    "last_posted": 0,
}


def cfg(guild_id: int) -> dict:
    c = m.store.guild(guild_id).setdefault("digest_cfg", {})
    for k, v in DEFAULTS.items():
        c.setdefault(k, copy.deepcopy(v))
    return c


def fmt_price(x: float) -> str:
    if x >= 1:
        return f"${x:,.2f}"
    if x >= 0.01:
        return f"${x:,.4f}"
    if x >= 0.0001:
        return f"${x:,.6f}"
    return f"${x:,.8f}"


def fmt_change(x: float) -> str:
    return f"+{x:.2f}%" if x >= 0 else f"{x:.2f}%"


def best_value(change: float) -> float:
    return 100.0 * (1.0 + change / 100.0)


async def _get_json(url: str):
    timeout = aiohttp.ClientTimeout(total=20, connect=5)
    try:
        async with aiohttp.ClientSession(timeout=timeout, headers=UA) as s:
            async with s.get(url) as r:
                if r.status != 200:
                    return None
                try:
                    return await r.json()
                except ValueError:
                    return None
    except Exception:
        return None


def _num(x, default: float = 0.0) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return default
    return v


def _cg_entry(c: dict) -> dict:
    cid = str(c.get("id") or "").strip()
    return {"symbol": (c.get("symbol") or "").upper(),
            "name": c.get("name") or "",
            "price": _num(c.get("current_price")),
            "change": _num(c.get("price_change_percentage_24h")),
            "url": "https://www.coingecko.com/en/coins/" + cid if cid else "",
            "kind": "crypto"}


async def crypto_gainers(limit: int) -> tuple:
    data = await _get_json(CG_MARKETS)
    if not isinstance(data, list):
        return [], False
    out = []
    for c in data:
        if not isinstance(c, dict):
            continue
        chg = c.get("price_change_percentage_24h")
        if chg is None:
            continue
        if _num(c.get("market_cap")) < CRYPTO_MIN_MCAP:
            continue
        if _num(c.get("total_volume")) < CRYPTO_MIN_VOL:
            continue
        try:
            rank = int(c.get("market_cap_rank"))
        except (TypeError, ValueError):
            continue
        if rank < 1 or rank > CRYPTO_MAX_RANK:
            continue
        if _num(c.get("current_price")) <= 0:
            continue
        out.append(_cg_entry(c))
    out.sort(key=lambda e: e["change"], reverse=True)
    return out[:max(0, limit)], True


def _ds_pair(p: dict) -> dict:
    tx = (p.get("txns") or {}).get("h24") or {}
    mcap = p.get("marketCap")
    if mcap is None:
        mcap = p.get("fdv")
    return {"symbol": ((p.get("baseToken") or {}).get("symbol") or "").upper(),
            "name": (p.get("baseToken") or {}).get("name") or "",
            "price": _num(p.get("priceUsd")),
            "change": _num((p.get("priceChange") or {}).get("h24")),
            "liq": _num((p.get("liquidity") or {}).get("usd")),
            "vol": _num((p.get("volume") or {}).get("h24")),
            "txns": _num(tx.get("buys")) + _num(tx.get("sells")),
            "age_ms": _num(p.get("pairCreatedAt")),
            "mcap": _num(mcap, None),
            "dex": (p.get("dexId") or "").lower(),
            "url": p.get("url") or "",
            "kind": "meme"}


async def _cg_meme_gainers(limit: int) -> tuple:
    data = await _get_json(CG_MEME)
    if not isinstance(data, list):
        return [], False
    out = []
    for c in data:
        if not isinstance(c, dict):
            continue
        if c.get("price_change_percentage_24h") is None:
            continue
        if _num(c.get("current_price")) <= 0:
            continue
        if _num(c.get("market_cap")) < MEME_MIN_MCAP:
            continue
        e = _cg_entry(c)
        e["kind"] = "meme"
        out.append(e)
    out.sort(key=lambda e: e["change"], reverse=True)
    return out[:max(0, limit)], True


async def meme_gainers(limit: int) -> tuple:
    boosts = await _get_json(DS_BOOSTS)
    addrs = []
    if isinstance(boosts, list):
        for b in boosts:
            if not isinstance(b, dict):
                continue
            if (b.get("chainId") or "") not in MEME_CHAINS:
                continue
            addr = (b.get("tokenAddress") or "").strip()
            if addr and addr not in addrs:
                addrs.append(addr)
            if len(addrs) >= 30:
                break
    out = []
    if addrs:
        data = await _get_json(DS_TOKENS + ",".join(addrs))
        pairs = (data or {}).get("pairs") or [] if isinstance(data, dict) else []
        best = {}
        now_ms = time.time() * 1000
        for p in pairs:
            if not isinstance(p, dict):
                continue
            e = _ds_pair(p)
            if not e["symbol"] or e["price"] <= 0:
                continue
            if e["liq"] < MEME_MIN_LIQ:
                continue
            if e["vol"] < MEME_MIN_VOL:
                continue
            if e["txns"] < MEME_MIN_TXNS:
                continue
            if e["age_ms"] <= 0 or now_ms - e["age_ms"] < MEME_MIN_AGE_MS:
                continue
            if e["mcap"] is not None and e["mcap"] < MEME_MIN_MCAP:
                continue
            key = ((p.get("baseToken") or {}).get("address") or "").lower()
            if key not in best:
                best[key] = e
            else:
                cur = best[key]
                cur_main = cur["dex"] in MAIN_DEXES
                new_main = e["dex"] in MAIN_DEXES
                if (new_main and not cur_main) or (new_main == cur_main and e["liq"] > cur["liq"]):
                    best[key] = e
        out = sorted(best.values(), key=lambda e: e["change"], reverse=True)
    if not out:
        return await _cg_meme_gainers(limit)
    return out[:max(0, limit)], True


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def fee_for(exchange_id: str, name: str) -> dict:
    eid = _norm(exchange_id)
    nm = _norm(name)
    for entry in FEE_SCHEDULES:
        aliases = [_norm(a) for a in entry["names"]]
        if eid in aliases or nm in aliases:
            return {"maker": entry["maker"], "taker": entry["taker"]}
    for entry in FEE_SCHEDULES:
        for a in (_norm(x) for x in entry["names"]):
            if a and a in nm:
                return {"maker": entry["maker"], "taker": entry["taker"]}
    return None


async def top_exchanges(limit: int) -> tuple:
    data = await _get_json(CG_EXCHANGES)
    if not isinstance(data, list):
        return [], False
    out = []
    for e in data:
        if not isinstance(e, dict):
            continue
        trust = e.get("trust_score")
        if trust is None:
            continue
        try:
            trust = float(trust)
        except (TypeError, ValueError):
            continue
        if trust < HIGH_TRUST:
            continue
        if _norm(e.get("name") or "") == "uswap" or _norm(e.get("id") or "") == "uswap":
            continue
        fees = fee_for(e.get("id") or "", e.get("name") or "")
        if fees is None:
            continue
        out.append({"name": e.get("name") or "", "trust": trust,
                    "maker": fees["maker"], "taker": fees["taker"],
                    "url": (e.get("url") or "").strip()})
    out.sort(key=lambda x: (x["taker"], x["maker"], -x["trust"], x["name"].lower()))
    out.insert(0, dict(PINNED_EXCHANGE))
    return out[:max(0, limit)], True


async def build_digest(markets: str) -> dict:
    markets = (markets or "both").lower()
    crypto = []
    memes = []
    crypto_ok = True
    memes_ok = True
    if markets in ("both", "crypto"):
        try:
            crypto, crypto_ok = await crypto_gainers(10 if markets == "crypto" else 5)
        except Exception:
            crypto = []
            crypto_ok = False
    if markets in ("both", "memecoins"):
        try:
            memes, memes_ok = await meme_gainers(10 if markets == "memecoins" else 5)
        except Exception:
            memes = []
            memes_ok = False
    seen = set()
    shown = []
    for e in crypto + memes:
        key = e["symbol"]
        if key in seen:
            continue
        seen.add(key)
        shown.append(e)
    best = None
    if shown:
        best = max(shown, key=lambda e: e["change"])
    exchanges = []
    exchanges_ok = True
    try:
        exchanges, exchanges_ok = await top_exchanges(5)
    except Exception:
        exchanges = []
        exchanges_ok = False
    return {"crypto": crypto, "memes": memes, "shown": shown, "best": best,
            "crypto_ok": crypto_ok, "memes_ok": memes_ok,
            "exchanges": exchanges, "exchanges_ok": exchanges_ok,
            "ok": bool(shown) or bool(exchanges)}


def link_text(text: str, url: str) -> str:
    return f"[{text}]({url})" if (url or "").strip() else text


def exchange_line(i: int, e: dict) -> str:
    name = link_text(e.get("name") or "", e.get("url") or "")
    if e.get("note"):
        return f"{i}. **{name}** // pinned // {e['note']}"
    return (f"{i}. **{name}** // trust {e['trust']:g}"
            f" // maker {e['maker']:.2f}% // taker {e['taker']:.2f}%")


class _LinkSelect(discord.ui.Select):
    def __init__(self, links, placeholder="pick a link…"):
        self.links = links
        opts = [discord.SelectOption(label=label, value=str(i), description=desc)
                for i, (label, url, desc) in enumerate(links)]
        super().__init__(placeholder=placeholder, options=opts)

    async def callback(self, interaction):
        try:
            idx = int(self.values[0])
            label, url, desc = self.links[idx]
        except (IndexError, ValueError, TypeError):
            return
        await interaction.response.send_message(f"[{label}]({url})", ephemeral=True)


def link_select(data: dict):
    seen = set()
    links = []

    def add(label, url, desc):
        url = (url or "").strip()
        if not url or url in seen or len(links) >= 5:
            return
        seen.add(url)
        links.append((str(label or "").lower()[:25], url, (desc or "")[:100]))

    best = data.get("best") or {}
    if best.get("url"):
        add(best.get("symbol"), best.get("url"),
            f"best investment {fmt_change(float(best.get('change') or 0))}")
    if data.get("crypto"):
        top = data["crypto"][0]
        add(top.get("symbol"), top.get("url"),
            f"top crypto {fmt_change(float(top.get('change') or 0))}")
    if data.get("memes"):
        top = data["memes"][0]
        add(top.get("symbol"), top.get("url"),
            f"top memecoin {fmt_change(float(top.get('change') or 0))}")
    exchanges = data.get("exchanges") or []
    for e in exchanges:
        if (e.get("name") or "").lower() == "uswap":
            add("uswap", e.get("url"), "pinned exchange")
    for e in exchanges:
        if (e.get("name") or "").lower() != "uswap":
            add(e.get("name"), e.get("url"), "lowest fee exchange")
            break
    if not links:
        return None
    return _LinkSelect(links, placeholder="pick a link…")


def exchange_select(entries: list):
    seen = set()
    links = []
    for e in entries or []:
        url = (e.get("url") or "").strip()
        if not url or url in seen or len(links) >= 5:
            continue
        seen.add(url)
        name = str(e.get("name") or "").lower()[:25]
        if name == "uswap":
            desc = "pinned exchange"
        else:
            desc = (f"trust {float(e.get('trust') or 0):g}"
                    f" // maker {float(e.get('maker') or 0):.2f}%"
                    f" // taker {float(e.get('taker') or 0):.2f}%")
        links.append((name, url, desc[:100]))
    if not links:
        return None
    return _LinkSelect(links, placeholder="pick an exchange…")


def render_digest(data: dict) -> discord.ui.LayoutView:
    parts = [discord.ui.TextDisplay(ui.heading("market digest"))]
    best = data.get("best") or {}
    if best:
        chg = float(best.get("change") or 0)
        val = best_value(chg)
        word = "best investment today" if chg > 0 else "no gainers today, least bad was"
        parts.append(discord.ui.TextDisplay(
            f"{word}: **{link_text(best.get('symbol'), best.get('url') or '')}** {fmt_change(chg)}"
            f" // $100 this morning would be **${val:,.2f}** now"))
    if data.get("crypto"):
        parts.append(ui.divider())
        lines = ["crypto:"]
        for i, e in enumerate(data["crypto"], 1):
            lines.append(f"{i}. **{link_text(e['symbol'], e.get('url') or '')}** // {fmt_price(e['price'])} // {fmt_change(e['change'])}")
        parts.append(ui.text("\n".join(lines)))
    elif not data.get("crypto_ok", True):
        parts.append(ui.divider())
        parts.append(ui.text("crypto couldn't load right now."))
    if data.get("memes"):
        parts.append(ui.divider())
        lines = ["memecoins:"]
        for i, e in enumerate(data["memes"], 1):
            lines.append(f"{i}. **{link_text(e['symbol'], e.get('url') or '')}** // {fmt_price(e['price'])} // {fmt_change(e['change'])}")
        parts.append(ui.text("\n".join(lines)))
    elif not data.get("memes_ok", True):
        parts.append(ui.divider())
        parts.append(ui.text("memecoins couldn't load right now."))
    if data.get("exchanges"):
        parts.append(ui.divider())
        lines = ["exchanges:"]
        for i, e in enumerate(data["exchanges"], 1):
            lines.append(exchange_line(i, e))
        lines.append("-# base tier spot fees")
        parts.append(ui.text("\n".join(lines)))
    elif not data.get("exchanges_ok", True):
        parts.append(ui.divider())
        parts.append(ui.text("exchanges couldn't load right now."))
    select = link_select(data)
    if select is not None:
        parts.append(discord.ui.ActionRow(select))
    view = discord.ui.LayoutView(timeout=None)
    view.add_item(ui.container(*parts, accent=style.ACCENT))
    return view


async def _dm_owner(owner_id: int, view) -> bool:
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


async def post_due(now: float = None) -> int:
    now = now if now is not None else time.time()
    posted = 0
    guilds = (m.store.data or {}).get("guilds") or {}
    for raw_gid, g in list(guilds.items()):
        try:
            gid = int(raw_gid)
        except (TypeError, ValueError):
            continue
        if not isinstance(g, dict):
            continue
        c = g.get("digest_cfg") or {}
        if not c.get("enabled"):
            continue
        interval = int(c.get("interval_hours") or 24)
        last = float(c.get("last_posted") or 0)
        if now - last < interval * 3600:
            continue
        markets = (c.get("markets") or "both").lower()
        try:
            data = await build_digest(markets)
        except Exception:
            continue
        if not data.get("ok"):
            continue
        view = render_digest(data)
        sent = False
        cid = int(c.get("channel_id") or 0)
        if cid:
            ch = m.bot.get_channel(cid)
            if ch is not None:
                try:
                    await ch.send(view=view)
                    sent = True
                except discord.HTTPException:
                    sent = False
        if not sent:
            guild = m.bot.get_guild(gid)
            owner_id = getattr(guild, "owner_id", None) if guild is not None else None
            if owner_id:
                try:
                    sent = await _dm_owner(owner_id, view)
                except Exception:
                    sent = False
        if sent:
            c["last_posted"] = now
            posted += 1
    if posted:
        m.store.save()
    return posted


class Digest(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        if not self.digest_loop.is_running():
            self.digest_loop.start()

    def cog_unload(self):
        self.digest_loop.cancel()

    @tasks.loop(minutes=10)
    async def digest_loop(self):
        try:
            await post_due()
        except Exception as ex:
            print(f"Digest: post failed: {ex!r}")

    @digest_loop.before_loop
    async def _wait(self):
        await m.bot.wait_until_ready()

    def _staff(self, ctx) -> bool:
        return owners.is_guild_staff(ctx.author)

    @commands.command(name="digest")
    async def digest_cmd(self, ctx, arg: str = "", *, rest: str = ""):
        arg = (arg or "").strip().lower()
        rest = (rest or "").strip()
        if not arg:
            data = None
            try:
                data = await build_digest("both")
            except Exception:
                data = None
            if not data or not data.get("ok"):
                return await m.err(ctx, "couldn't pull market data right now, try again in a bit.",
                                   title="market digest")
            return await ctx.send(view=render_digest(data))
        if arg == "status":
            if ctx.guild is None or not self._staff(ctx):
                return await m.err(ctx, "only staff can change the digest.", title="market digest")
            c = cfg(ctx.guild.id)
            ch = f"<#{c['channel_id']}>" if c.get("channel_id") else "not set (dms the owner)"
            lines = [f"enabled: {'on' if c.get('enabled') else 'off'}",
                     f"channel: {ch}",
                     f"every {int(c.get('interval_hours') or 24)} hours",
                     f"markets: {c.get('markets') or 'both'}"]
            if c.get("last_posted"):
                lines.append(f"last posted <t:{int(c['last_posted'])}:R>")
            return await m.ok(ctx, "\n".join(lines), title="market digest")
        if arg == "set":
            if ctx.guild is None or not self._staff(ctx):
                return await m.err(ctx, "only staff can change the digest.", title="market digest")
            cid = 0
            try:
                cid = int(re.sub(r"\D", "", rest))
            except (TypeError, ValueError):
                cid = 0
            ch = ctx.guild.get_channel(cid) if cid else None
            if ch is None:
                return await m.err(ctx, "give a channel for the digest, like #general.",
                                   title="market digest", usage=f"{m.PREFIX}digest set <#channel>")
            cfg(ctx.guild.id)["channel_id"] = cid
            m.store.save()
            return await m.ok(ctx, f"the digest will post in <#{cid}>.", title="market digest")
        if arg == "time":
            if ctx.guild is None or not self._staff(ctx):
                return await m.err(ctx, "only staff can change the digest.", title="market digest")
            try:
                hours = int(rest)
            except (TypeError, ValueError):
                return await m.err(ctx, "give the interval in hours, 1 to 168.",
                                   title="market digest", usage=f"{m.PREFIX}digest time <hours>")
            if hours < 1 or hours > 168:
                return await m.err(ctx, "the interval has to be between 1 and 168 hours.",
                                   title="market digest", usage=f"{m.PREFIX}digest time <hours>")
            cfg(ctx.guild.id)["interval_hours"] = hours
            m.store.save()
            return await m.ok(ctx, f"the digest will post every {hours} hours.", title="market digest")
        if arg in ("on", "off"):
            if ctx.guild is None or not self._staff(ctx):
                return await m.err(ctx, "only staff can change the digest.", title="market digest")
            cfg(ctx.guild.id)["enabled"] = arg == "on"
            m.store.save()
            if arg == "on":
                return await m.ok(ctx, "the scheduled digest is on.", title="market digest")
            return await m.ok(ctx, "the scheduled digest is off.", title="market digest")
        if arg == "markets":
            if ctx.guild is None or not self._staff(ctx):
                return await m.err(ctx, "only staff can change the digest.", title="market digest")
            choice = rest.lower()
            if choice not in ("crypto", "memecoins", "both"):
                return await m.err(ctx, "pick crypto, memecoins or both.",
                                   title="market digest", usage=f"{m.PREFIX}digest markets <crypto, memecoins or both>")
            cfg(ctx.guild.id)["markets"] = choice
            m.store.save()
            return await m.ok(ctx, f"the digest will cover {choice}.", title="market digest")
        return await m.err(ctx, "that isn't a digest command.",
                           title="market digest",
                           usage=f"{m.PREFIX}digest / {m.PREFIX}digest set <#channel> / {m.PREFIX}digest time <hours> / {m.PREFIX}digest on / {m.PREFIX}digest off / {m.PREFIX}digest markets <crypto, memecoins or both>")

    @commands.command(name="exchanges")
    async def exchanges_cmd(self, ctx):
        entries = []
        ok = True
        try:
            entries, ok = await top_exchanges(10)
        except Exception:
            entries = []
            ok = False
        if not ok or not entries:
            return await m.err(ctx, "couldn't pull exchange data right now, try again in a bit.",
                               title="lowest fee exchanges")
        lines = ["lowest fees first, only high trust exchanges:"]
        for i, e in enumerate(entries, 1):
            lines.append(exchange_line(i, e))
        lines.append("-# base tier spot fees")
        select = exchange_select(entries)
        await ctx.send(view=ui.panel("lowest fee exchanges", "\n".join(lines), accent=style.ACCENT,
                                     buttons=[select] if select is not None else []))
