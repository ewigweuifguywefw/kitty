import asyncio
import copy
import datetime
import html
import random
import re
import time

import aiohttp
import discord
from discord.ext import commands, tasks

import robuxshop
import shop
import ui

try:
    from curl_cffi.requests import AsyncSession as _ChromeSession
except Exception:
    _ChromeSession = None

m = None

DEFAULT_NOTE = ("delivery is by trade. you need trading enabled and 2-step verification on for your "
                "roblox account, and roblox trade holds can delay delivery.")

DEFAULTS = {
    "listings": [],
    "rap_rate": 0.0,
    "show_rate": True,
    "reserve_minutes": 30,
    "max_tickets": 1,
    "post_style": "global",
    "panel_channel": 0,
    "panel_message": 0,
    "stock_channel": 0,
    "stock_message": 0,
    "log_channel": 0,
    "note": DEFAULT_NOTE,
    "category": None,
    "proxy_listings": [],
    "post_color": None,
    "panel_title": "",
    "stock_title": "",
}


def cfg(guild_id: int) -> dict:
    c = m.store.guild(guild_id).setdefault("limiteds", {})
    for k, v in DEFAULTS.items():
        c.setdefault(k, copy.deepcopy(v))
    return c


def orders(guild_id: int) -> dict:
    return m.store.guild(guild_id).setdefault("limited_orders", {})


def listing_of(guild_id: int, asset_id: int):
    return next((l for l in cfg(guild_id)["listings"] if int(l.get("asset_id") or 0) == int(asset_id)), None)


def post_style(guild_id: int) -> str:
    return ui.effective_style(cfg(guild_id))


def effective_rate(guild_id: int) -> float:
    rate = float(cfg(guild_id).get("rap_rate") or 0)
    if rate > 0:
        return rate
    return float(robuxshop.cfg(guild_id).get("rate") or 0)


def price_for(listing: dict, guild_id: int) -> float:
    if (listing.get("price_mode") or "auto") == "manual":
        return round(float(listing.get("price_usd") or 0), 2)
    return round(int(listing.get("rap") or 0) / 1000 * effective_rate(guild_id), 2)


_items_cache = {"at": 0.0, "items": None}


async def _rolimons_item(asset_id: int):
    now = time.time()
    if _items_cache["items"] is None or now - _items_cache["at"] > 600:
        try:
            timeout = aiohttp.ClientTimeout(total=20, connect=5)
            async with aiohttp.ClientSession(timeout=timeout, headers={"Accept": "application/json"}) as s:
                async with s.get("https://api.rolimons.com/items/v1/itemdetails") as r:
                    if r.status != 200:
                        return None
                    data = await r.json(content_type=None)
            if not isinstance(data, dict) or not data.get("success"):
                return None
            _items_cache["items"] = data.get("items") or {}
            _items_cache["at"] = now
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            return None
    row = (_items_cache["items"] or {}).get(str(int(asset_id)))
    if not row:
        return None
    try:
        return {"asset_id": int(asset_id), "name": str(row[0]), "rap": int(row[2] or 0),
                "projected": len(row) > 7 and row[7] == 1}
    except (IndexError, TypeError, ValueError):
        return None


async def _economy_item(asset_id: int):
    try:
        timeout = aiohttp.ClientTimeout(total=10, connect=5)
        async with aiohttp.ClientSession(timeout=timeout, headers={"Accept": "application/json"}) as s:
            async with s.get(f"https://economy.roblox.com/v2/assets/{int(asset_id)}/details") as r:
                if r.status != 200:
                    return None
                data = await r.json(content_type=None)
        if isinstance(data, dict) and data.get("Name"):
            return {"asset_id": int(asset_id), "name": str(data["Name"]), "rap": 0}
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
        pass
    return None


async def fetch_item(asset_id: int):
    info = await _rolimons_item(asset_id)
    if info:
        return info
    return await _economy_item(asset_id)


CHECK_CLEAN_MAX = 24
CHECK_SKETCHY_MAX = 54
CHECK_WEEK_POINTS = 6
CHECK_WEEK_CAP = 30
CHECK_MONTH_POINTS = 3
CHECK_MONTH_CAP = 24
CHECK_HIDDEN_TIERS = ((0.75, 30), (0.5, 22), (0.3, 12), (0.15, 5))
CHECK_FRESH_DAY_POINTS = 15
CHECK_FRESH_3DAY_POINTS = 10
CHECK_FRESH_WEEK_POINTS = 5
CHECK_FRESH_MONTH_POINTS = 2
CHECK_PER_YEAR_POINTS = 2
CHECK_PER_YEAR_CAP = 20
CHECK_PROJECTED_POINTS = 20
CHECK_EVENTS = ("Owner Changed", "Owner Visible", "Owner Unavailable", "Owner Updated", "Discovered UAID")

_STAT_RE = re.compile(r'primary-stat-header">([^<]+)</div>\s*<div class="primary-stat-data[^"]*"([^>]*)>(.*?)</div>', re.S)
_CARD_RE = re.compile(r'<div class="card rounded-0 my-2 shadow border-0">')
_EVENT_RE = re.compile(r'<h5 class="text-light text-center">([^<]+)</h5>')
_ENTRY_TS_RE = re.compile(r'add-rel-time"\s+data-ts-sec="(\d+)"')
_OWNER_RE = re.compile(r'href="[^"]*/player/(\d+)"\s+title="([^"]*)"')
_TAG_RE = re.compile(r"<[^>]+>")
_HIDDEN_OWNERS = ("deleted/hidden", "hidden or deleted", "owner unavailable", "deleted", "hidden", "none", "")

_uaid_cache = {}


def uaid_from(text: str):
    text = (text or "").strip().strip("<>")
    mt = re.search(r"uaid/(\d+)", text)
    if mt:
        return int(mt.group(1))
    mt = re.search(r"\d{5,}", text)
    return int(mt.group(0)) if mt else None


def _stat_value(attrs, raw):
    mt = re.search(r'data-ts-sec="(\d+)"', attrs or "")
    if mt:
        return int(mt.group(1))
    return html.unescape(_TAG_RE.sub("", raw or "")).strip()


def parse_uaid_page(page: str):
    if not page or "primary-stat-header" not in page:
        return None
    stats = {}
    for mt in _STAT_RE.finditer(page):
        label = mt.group(1).strip()
        if label not in stats:
            stats[label] = _stat_value(mt.group(2), mt.group(3))
    name = stats.get("Item Name")
    if not name or not isinstance(name, str):
        return None
    owner = stats.get("Last Known Owner")
    if not isinstance(owner, str) or owner.strip().lower() in _HIDDEN_OWNERS:
        owner = None
    serial = stats.get("Serial")
    if not isinstance(serial, str) or not serial or serial.lower() == "none":
        serial = None
    else:
        serial = serial.lstrip("#")
    asset_mt = re.search(r"/item/(\d+)", page)
    entries = []
    sec = page.split("Recorded Owners", 1)[1] if "Recorded Owners" in page else ""
    sec = sec.split("desktop_bottom_inline")[0]
    for chunk in _CARD_RE.split(sec)[1:]:
        ev = _EVENT_RE.search(chunk)
        if not ev:
            continue
        label = ev.group(1).strip()
        if label not in CHECK_EVENTS:
            continue
        ts_mt = _ENTRY_TS_RE.search(chunk)
        if not ts_mt:
            continue
        ow = _OWNER_RE.search(chunk)
        entries.append({"label": label, "ts": int(ts_mt.group(1)),
                        "owner_id": int(ow.group(1)) if ow else None,
                        "owner": html.unescape(ow.group(2)) if ow else None,
                        "hidden": ow is None or label == "Owner Unavailable"})
    entries.sort(key=lambda e: -e["ts"])
    return {"name": name, "serial": serial,
            "asset_id": int(asset_mt.group(1)) if asset_mt else None,
            "owner": owner,
            "owned_since": stats.get("Owned Since") if isinstance(stats.get("Owned Since"), int) else None,
            "created": stats.get("Created") if isinstance(stats.get("Created"), int) else None,
            "discovered": stats.get("UAID Discovered") if isinstance(stats.get("UAID Discovered"), int) else None,
            "entries": entries}


async def _uaid_page(uaid: int):
    url = f"https://www.rolimons.com/uaid/{int(uaid)}"
    try:
        timeout = aiohttp.ClientTimeout(total=20, connect=5)
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
                   "Accept": "text/html"}
        async with aiohttp.ClientSession(timeout=timeout, headers=headers) as s:
            async with s.get(url) as r:
                if r.status == 404:
                    return ""
                if r.status == 200:
                    return await r.text()
    except (aiohttp.ClientError, asyncio.TimeoutError):
        pass
    if _ChromeSession is not None:
        try:
            async with _ChromeSession(impersonate="chrome", timeout=20) as cs:
                r = await cs.get(url, allow_redirects=True)
                if r.status_code == 404:
                    return ""
                if r.status_code == 200:
                    return r.text
        except Exception:
            pass
    return None


async def fetch_uaid(uaid: int):
    now = time.time()
    hit = _uaid_cache.get(int(uaid))
    if hit and now - hit[0] < 600:
        return hit[1], False
    page = await _uaid_page(uaid)
    if page is None:
        return None, True
    if page == "":
        _uaid_cache[int(uaid)] = (now, None)
        return None, False
    profile = parse_uaid_page(page)
    if profile is None and "just a moment" in page.lower():
        return None, True
    _uaid_cache[int(uaid)] = (now, profile)
    return profile, False


def score_check(profile: dict, projected: bool, now: float = None) -> dict:
    now = now or time.time()
    entries = sorted((e for e in profile.get("entries") or [] if e["label"] != "Discovered UAID"),
                     key=lambda e: -e["ts"])
    moves = []
    counted = set()
    last = None
    for e in entries:
        if e["label"] == "Owner Changed":
            moves.append(e["ts"])
            counted.add(e["ts"])
            last = (e["owner_id"], e["ts"]) if e["owner_id"] else None
            continue
        if e["owner_id"]:
            if last and e["owner_id"] != last[0] and last[1] not in counted:
                moves.append(last[1])
                counted.add(last[1])
            last = (e["owner_id"], e["ts"])
    week = sum(1 for t in moves if t >= now - 7 * 86400)
    month = sum(1 for t in moves if t >= now - 30 * 86400)
    hidden = sum(1 for e in entries if e["hidden"])
    share = hidden / len(entries) if entries else 0.0
    since = profile.get("owned_since") or (entries[0]["ts"] if entries else None)
    held_days = max(0.0, (now - since) / 86400) if since else None
    created = profile.get("created")
    age_years = max(1.0, (now - created) / (365.25 * 86400)) if created else 1.0
    per_year = len(moves) / age_years
    score = 0
    scored = []
    pts = min(CHECK_WEEK_CAP, week * CHECK_WEEK_POINTS)
    if pts:
        score += pts
        scored.append((pts, f"moved {week} time{'s' if week != 1 else ''} in the last 7 days"))
    pts = min(CHECK_MONTH_CAP, month * CHECK_MONTH_POINTS)
    if pts:
        score += pts
        scored.append((pts, f"moved {month} time{'s' if month != 1 else ''} in the last 30 days"))
    hp = 0
    for floor, p in CHECK_HIDDEN_TIERS:
        if share >= floor:
            hp = p
            break
    if hp:
        score += hp
        scored.append((hp, f"{round(share * 100)}% of recorded owners are hidden, deleted or unavailable"))
    fp = 0
    fresh_line = ""
    if held_days is not None:
        if held_days < 1:
            fp, fresh_line = CHECK_FRESH_DAY_POINTS, "the current owner only just got it"
        elif held_days < 3:
            fp, fresh_line = CHECK_FRESH_3DAY_POINTS, "the current owner has had it under 3 days"
        elif held_days < 7:
            fp, fresh_line = CHECK_FRESH_WEEK_POINTS, "the current owner has had it under a week"
        elif held_days < 30:
            fp, fresh_line = CHECK_FRESH_MONTH_POINTS, "the current owner has had it under a month"
    if fp:
        score += fp
        scored.append((fp, fresh_line))
    yp = min(CHECK_PER_YEAR_CAP, round(per_year * CHECK_PER_YEAR_POINTS))
    if yp:
        score += yp
        scored.append((yp, f"it changes hands about {per_year:.1f} times a year"))
    if projected:
        score += CHECK_PROJECTED_POINTS
        scored.append((CHECK_PROJECTED_POINTS, "rolimons flags the item itself as projected"))
    reasons = [r for _, r in sorted(scored, key=lambda x: -x[0])]
    rating = "looks clean" if score <= CHECK_CLEAN_MAX else "sketchy - check it properly" if score <= CHECK_SKETCHY_MAX else "avoid"
    return {"score": score, "rating": rating, "reasons": reasons, "moves": len(moves),
            "moves_week": week, "moves_month": month, "hidden_share": share,
            "held_days": held_days, "entries": len(entries)}


def _date_text(ts) -> str:
    if not ts:
        return "unknown"
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%d %b %Y")


def _held_text(days) -> str:
    if days is None:
        return "unknown"
    if days < 1:
        return "under a day"
    if days < 30:
        d = int(days)
        return f"{d} day{'s' if d != 1 else ''}"
    if days < 365:
        mn = int(days // 30)
        return f"about {mn} month{'s' if mn != 1 else ''}"
    return f"about {days / 365.25:.1f} years"


def add_listing(guild_id: int, info: dict, price_mode: str = "auto", price_usd: float = 0.0) -> dict:
    listing = {"asset_id": int(info["asset_id"]), "name": info["name"], "rap": int(info.get("rap") or 0),
               "price_mode": "manual" if price_mode == "manual" else "auto",
               "price_usd": round(float(price_usd or 0), 2), "status": "available",
               "reserved_by": None, "reserved_order": None, "reserved_until": 0}
    cfg(guild_id)["listings"].append(listing)
    m.store.save()
    return listing


def remove_listing(guild_id: int, asset_id: int) -> bool:
    c = cfg(guild_id)
    for i, l in enumerate(c["listings"]):
        if int(l.get("asset_id") or 0) == int(asset_id):
            if l.get("status") in ("reserved", "auction"):
                return False
            del c["listings"][i]
            m.store.save()
            return True
    return False


async def refresh_listings_rap(guild_id: int):
    c = cfg(guild_id)
    changed = False
    for l in c["listings"]:
        if l.get("status") == "sold":
            continue
        try:
            info = await fetch_item(int(l["asset_id"]))
        except Exception:
            info = None
        if not info:
            continue
        if info.get("name") and info["name"] != l.get("name"):
            l["name"] = info["name"]
            changed = True
        if info.get("rap") and int(info["rap"]) != int(l.get("rap") or 0):
            l["rap"] = int(info["rap"])
            changed = True
    if changed:
        m.store.save()


def _accent(c):
    v = c.get("post_color")
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _title(c, key, default):
    v = str(c.get(key) or "").strip()
    return v or default


def _view(title, body="", rows=(), button_rows=(), kind="info", footer=None, proxy_lines=(), accent=None):
    parts = [discord.ui.TextDisplay(ui.heading(title))]
    content = body or ""
    if rows:
        content = (content + "\n\n" if content else "") + ui.rows_text(rows)
    if content:
        parts += [ui.divider(), ui.text(content)]
    if proxy_lines:
        parts += [ui.divider(True), ui.text("# proxy\n" + "\n".join(proxy_lines))]
    for row in button_rows:
        if row:
            parts.append(discord.ui.ActionRow(*row))
    if footer:
        parts.append(discord.ui.TextDisplay("-# " + str(footer)))
    v = discord.ui.LayoutView(timeout=None)
    v.add_item(ui.container(*parts, kind=kind, accent=accent))
    return v


def _price_line(guild_id: int, l: dict) -> str:
    return f"**{l['name']}** // rap **{int(l.get('rap') or 0):,}** // {shop.money(price_for(l, guild_id))}"


def panel_view(guild) -> discord.ui.LayoutView:
    c = cfg(guild.id)
    available = [l for l in c["listings"] if l.get("status") == "available"]
    rows = [("rate", f"**{shop.money(effective_rate(guild.id))}** per 1,000 rap")] if c.get("show_rate", True) else []
    import proxy
    plines, popts, pbtns = proxy.limited_panel_extras(guild)
    if post_style(guild.id) == "dropdown":
        avail = available[:25]
        lines = [_price_line(guild.id, l) for l in avail]
        opts = [discord.SelectOption(label=str(l["name"])[:100], value=str(int(l["asset_id"])),
                                     description=f"{shop.money(price_for(l, guild.id))} // rap {int(l.get('rap') or 0):,}"[:100])
                for l in avail]
        for o in popts:
            if len(opts) >= 25:
                break
            opts.append(o)
        body = "\n".join(lines) if lines else "nothing for sale right now."
        return _view(_title(c, "panel_title", "limiteds shop"), body, rows=rows,
                     button_rows=[[LimitedsMenu(opts)]] if opts else [], proxy_lines=plines, accent=_accent(c))
    avail = available[:20]
    lines = [_price_line(guild.id, l) for l in avail]
    btns = [BuyButton(l, guild.id) for l in avail]
    body = "\n".join(lines) if lines else "nothing for sale right now."
    btn_rows = [btns] if btns else []
    extra = pbtns[:10]
    for i in range(0, len(extra), 5):
        btn_rows.append(extra[i:i + 5])
    return _view(_title(c, "panel_title", "limiteds shop"), body, rows=rows, button_rows=btn_rows,
                 proxy_lines=plines, accent=_accent(c))


async def post_panel(guild, channel):
    msg = await channel.send(view=panel_view(guild))
    c = cfg(guild.id)
    c["panel_channel"], c["panel_message"] = channel.id, msg.id
    m.store.save()
    return msg


async def refresh_panel(guild):
    c = cfg(guild.id)
    if not c.get("panel_channel") or not c.get("panel_message"):
        return
    ch = guild.get_channel(c["panel_channel"])
    if ch is None:
        return
    try:
        await ui.refresh_post(ch, c["panel_message"], panel_view(guild), lambda: post_panel(guild, ch))
    except discord.HTTPException as e:
        await ui.notify_error(m.bot, f"limiteds-panel-refresh:{guild.id}", f"limiteds shop post refresh in #{getattr(ch, 'name', ch.id)}", e)


def stock_view(guild) -> discord.ui.LayoutView:
    c = cfg(guild.id)
    lines = []
    for l in c["listings"]:
        if l.get("status") == "sold":
            continue
        tag = "reserved" if l.get("status") == "reserved" else "in auction" if l.get("status") == "auction" else "for sale"
        lines.append(_price_line(guild.id, l) + f" // {tag}")
    rows = [("rate", f"**{shop.money(effective_rate(guild.id))}** per 1,000 rap")] if c.get("show_rate", True) else []
    import proxy
    plines, _, _ = proxy.limited_panel_extras(guild)
    body = "\n".join(lines) if lines else "" if plines else "nothing for sale right now."
    return ui.panel(_title(c, "stock_title", "limiteds stock"), body, rows=rows, proxy_lines=plines, accent=_accent(c))


async def post_stock(guild, channel):
    try:
        await refresh_listings_rap(guild.id)
    except Exception:
        pass
    msg = await channel.send(view=stock_view(guild))
    c = cfg(guild.id)
    c["stock_channel"], c["stock_message"] = channel.id, msg.id
    m.store.save()
    return msg


async def refresh_stock(guild):
    c = cfg(guild.id)
    if not c.get("stock_channel") or not c.get("stock_message"):
        return
    ch = guild.get_channel(c["stock_channel"])
    if ch is None:
        return
    try:
        await refresh_listings_rap(guild.id)
    except Exception:
        pass
    try:
        await ui.refresh_post(ch, c["stock_message"], stock_view(guild), lambda: post_stock(guild, ch))
    except discord.HTTPException as e:
        await ui.notify_error(m.bot, f"limiteds-stock-refresh:{guild.id}", f"limiteds stock post refresh in #{getattr(ch, 'name', ch.id)}", e)


def _find(oid: str):
    for gid, g in m.store.data.get("guilds", {}).items():
        o = (g.get("limited_orders") or {}).get(oid)
        if o:
            return int(gid), o
    return None, None


def order_view(guild, o: dict) -> discord.ui.LayoutView:
    status = {"pending": "waiting for payment", "paid": "paid // delivered",
              "cancelled": "cancelled", "expired": "reservation expired"}[o["status"]]
    rows = [("item", f"**{o['name']}**"), ("rap", f"**{int(o.get('rap') or 0):,}**"),
            ("price", f"**{shop.money(o['price'])}**"), ("order", f"`{o['id']}`"), ("status", status)]
    if o["status"] == "paid" and o.get("method"):
        rows.append(("paid with", o["method"]))
    if o["status"] != "pending":
        return _view("limited order", rows=rows, kind="ok" if o["status"] == "paid" else "info")
    mths = shop.methods_for(guild.id)
    staff = [StaffButton(o["id"], "paid"), StaffButton(o["id"], "cancel")]
    body = "pick how you want to pay below." if mths else "staff will tell you how to pay."
    bal_btns = []
    try:
        import giftcards
        if giftcards.balance_of(guild.id, o["user"]) >= float(o["price"]):
            bal_btns = [giftcards.BalanceButton("limited", o["id"])]
    except Exception:
        pass
    if mths and ui.effective_style() == "dropdown":
        opts = []
        for mth in mths:
            label = shop.MANUAL_METHODS[mth]["label"] if mth in shop.MANUAL_METHODS else mth.upper()
            em = None
            if mth in shop.COIN_NAMES:
                import crypto
                em = crypto.coin_partial(mth)
            opts.append(discord.SelectOption(label=f"pay with {label}"[:100], value=mth, emoji=em))
        return _view("limited order", body, rows=rows, button_rows=[[PayMenu(o["id"], opts)], bal_btns + staff])
    btns = [PayButton(o["id"], mth, shop.MANUAL_METHODS[mth]["label"] if mth in shop.MANUAL_METHODS else f"pay with {mth.upper()}") for mth in mths]
    btn_rows = [btns[i:i + 5] for i in range(0, len(btns), 5)]
    btn_rows.append(bal_btns + staff)
    return _view("limited order", body, rows=rows, button_rows=btn_rows)


def manual_view(guild, o: dict, mth: str) -> discord.ui.LayoutView:
    import embeds
    note = embeds.fill_vars(shop.cfg(guild.id).get("cashapp_note") or "", {"order": o["id"], "server": guild.name}).strip()
    row = "cashtag" if mth == "cashapp" else mth
    rows = [(row, f"**{shop.manual_display(guild.id, mth)}**"), ("amount", f"**{shop.money(o['price'])}**")]
    if note:
        rows.append(("note", f"`{note}`"))
    btns = []
    url = shop.manual_url(guild.id, mth, o["price"])
    if url:
        btns.append(ui.link(f"open {shop.MANUAL_METHODS[mth]['label']}", url))
    btns.append(StaffButton(o["id"], "paid"))
    body = "send it as a payment (not a request), then wait here. staff confirm it once it shows up."
    return _view(f"pay with {shop.MANUAL_METHODS[mth]['label']}", body, rows=rows, button_rows=[btns])


def cashapp_view(guild, o: dict) -> discord.ui.LayoutView:
    return manual_view(guild, o, "cashapp")


def _release(guild_id: int, o: dict):
    l = listing_of(guild_id, o["asset_id"])
    if l is not None and l.get("status") == "reserved" and l.get("reserved_order") == o["id"]:
        l["status"] = "available"
        l["reserved_by"] = None
        l["reserved_order"] = None
        l["reserved_until"] = 0


class BuyButton(discord.ui.DynamicItem[discord.ui.Button], template=r"ltd:buy:(?P<aid>\d+)"):
    def __init__(self, listing: dict = None, guild_id: int = 0, asset_id: int = 0, label: str = None):
        aid = int(listing["asset_id"]) if listing else int(asset_id)
        if label is None and listing is not None:
            label = f"{str(listing['name'])[:52]} // {shop.money(price_for(listing, guild_id))}"[:80]
        super().__init__(discord.ui.Button(label=label or str(aid), style=discord.ButtonStyle.primary,
                                           custom_id=f"ltd:buy:{aid}"))
        self.asset_id = aid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(asset_id=int(match["aid"]))

    async def callback(self, interaction: discord.Interaction):
        await start_order(interaction, self.asset_id)


class LimitedsMenu(discord.ui.DynamicItem[discord.ui.Select], template=r"ltd:menu"):
    def __init__(self, options=None):
        super().__init__(discord.ui.Select(custom_id="ltd:menu", placeholder="pick an item...",
                                           options=options or [discord.SelectOption(label="nothing for sale", value="x")]))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        value = (interaction.data.get("values") or [""])[0]
        if value.startswith("proxy:"):
            import proxy
            return await proxy.start_proxy_order(interaction, value[6:])
        try:
            asset_id = int(value)
        except (TypeError, ValueError):
            return await interaction.response.send_message(
                view=ui.panel("limiteds shop", "that item isn't for sale anymore.", kind="err"), ephemeral=True)
        await start_order(interaction, asset_id)


async def start_order(interaction: discord.Interaction, asset_id: int):
    import tickets
    guild = interaction.guild
    c = cfg(guild.id)
    l = listing_of(guild.id, asset_id)
    if l is None or l.get("status") != "available":
        return await interaction.response.send_message(
            view=ui.panel("limiteds shop", "that item isn't for sale anymore.", kind="err"), ephemeral=True)
    price = price_for(l, guild.id)
    if price <= 0:
        return await interaction.response.send_message(
            view=ui.panel("limiteds shop", "that item isn't priced yet. check back soon.", kind="err"), ephemeral=True)
    try:
        limit = int(c.get("max_tickets") if c.get("max_tickets") is not None else 1)
    except (TypeError, ValueError):
        limit = 1
    limit = max(0, min(25, limit))
    if limit and len(tickets.open_type_tickets(guild, interaction.user.id, "limited")) >= limit:
        return await interaction.response.send_message(
            view=ui.panel("limiteds shop", "you already have an open limiteds ticket. close it before opening another one.",
                          kind="err"), ephemeral=True)
    sc = shop.cfg(guild.id)
    ttype = {"id": "limited", "label": "limited order", "emoji": "", "max_open": limit,
             "category": c.get("category") or sc.get("category"),
             "welcome": sc.get("welcome"), "color": sc.get("color")}
    problem = tickets.can_open(interaction.user, ttype)
    if problem:
        return await interaction.response.send_message(problem, ephemeral=True)
    await interaction.response.defer(ephemeral=True, thinking=True)
    oid = "".join(random.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(6))
    mins = max(1, int(c.get("reserve_minutes") or 30))
    l["status"] = "reserved"
    l["reserved_by"] = interaction.user.id
    l["reserved_order"] = oid
    l["reserved_until"] = time.time() + mins * 60
    o = {"id": oid, "asset_id": int(asset_id), "name": l["name"], "rap": int(l.get("rap") or 0),
         "price": price, "user": interaction.user.id, "channel": 0, "status": "pending",
         "created": time.time(), "method": None, "message": None}
    orders(guild.id)[oid] = o
    m.store.save()
    channel, problem = await tickets.create_ticket(
        interaction.user, reason=f"{l['name']} // {shop.money(price)}", ttype=ttype,
        answers=[("item", l["name"]), ("rap", f"{int(l.get('rap') or 0):,}"), ("price", shop.money(price))])
    if problem:
        _release(guild.id, o)
        o["status"] = "cancelled"
        m.store.save()
        await refresh_stock(guild)
        await refresh_panel(guild)
        return await interaction.followup.send(problem, ephemeral=True)
    o["channel"] = channel.id
    t = tickets.ticket_of(channel)
    if t is not None:
        t["limited_order"] = oid
    m.store.save()
    try:
        msg = await channel.send(view=order_view(guild, o))
        o["message"] = msg.id
        m.store.save()
    except Exception:
        pass
    await refresh_stock(guild)
    await refresh_panel(guild)
    await interaction.followup.send(f"✅ your order ticket is open: {channel.mention}", ephemeral=True)


async def choose_payment(interaction: discord.Interaction, oid: str, mth: str):
    import tickets
    gid, o = _find(oid)
    if o is None or o["status"] != "pending":
        return await interaction.response.send_message("this order isn't waiting for payment anymore.", ephemeral=True)
    if interaction.user.id != o["user"] and not tickets.is_staff(interaction.user):
        return await interaction.response.send_message("only the buyer or staff can pick the payment.", ephemeral=True)
    if mth in shop.MANUAL_METHODS:
        o["method"] = shop.MANUAL_METHODS[mth]["label"]
        m.store.save()
        return await interaction.response.send_message(view=manual_view(interaction.guild, o, mth))
    import crypto
    o["method"] = mth.upper()
    m.store.save()
    await crypto.create_request(interaction, mth, o["price"], limited_order=o["id"])


class PayMenu(discord.ui.DynamicItem[discord.ui.Select], template=r"ltd:paymenu:(?P<oid>[a-z0-9]{6})"):
    def __init__(self, oid: str = "", options=None):
        super().__init__(discord.ui.Select(custom_id=f"ltd:paymenu:{oid}", placeholder="pick how to pay...",
                                           options=options or [discord.SelectOption(label="pay", value="x")]))
        self.oid = oid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["oid"])

    async def callback(self, interaction: discord.Interaction):
        value = (interaction.data.get("values") or [""])[0]
        await choose_payment(interaction, self.oid, value)


class PayButton(discord.ui.DynamicItem[discord.ui.Button], template=r"ltd:pay:(?P<oid>[a-z0-9]{6}):(?P<mth>[a-z]+)"):
    def __init__(self, oid: str, mth: str, label: str = None):
        style_ = discord.ButtonStyle.success if mth in shop.MANUAL_METHODS else discord.ButtonStyle.primary
        em = None
        if mth in shop.COIN_NAMES:
            import crypto
            em = crypto.coin_partial(mth)
        super().__init__(discord.ui.Button(label=label or mth, style=style_, emoji=em, custom_id=f"ltd:pay:{oid}:{mth}"))
        self.oid, self.mth = oid, mth

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["oid"], match["mth"])

    async def callback(self, interaction: discord.Interaction):
        await choose_payment(interaction, self.oid, self.mth)


class StaffButton(discord.ui.DynamicItem[discord.ui.Button], template=r"ltd:(?P<act>paid|cancel):(?P<oid>[a-z0-9]{6})"):
    def __init__(self, oid: str, act: str):
        super().__init__(discord.ui.Button(
            label="mark as paid" if act == "paid" else "cancel order",
            style=discord.ButtonStyle.secondary if act == "paid" else discord.ButtonStyle.danger,
            custom_id=f"ltd:{act}:{oid}"))
        self.oid, self.act = oid, act

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["oid"], match["act"])

    async def callback(self, interaction: discord.Interaction):
        import tickets
        gid, o = _find(self.oid)
        if o is None or o["status"] != "pending":
            return await interaction.response.send_message("this order is already finished.", ephemeral=True)
        staff = tickets.is_staff(interaction.user)
        if self.act == "paid":
            if not staff:
                return await interaction.response.send_message("only staff can mark an order as paid.", ephemeral=True)
            await interaction.response.defer()
            await on_paid(gid, o["id"], o.get("method") or "manual", by=interaction.user)
        else:
            if not staff and interaction.user.id != o["user"]:
                return await interaction.response.send_message("only the buyer or staff can cancel this.", ephemeral=True)
            _release(gid, o)
            o["status"] = "cancelled"
            m.store.save()
            await interaction.response.edit_message(view=order_view(interaction.guild, o))
            guild = interaction.guild
            if guild is not None:
                await refresh_stock(guild)
                await refresh_panel(guild)


async def on_paid(guild_id: int, oid: str, how: str, by=None, test: bool = False):
    guild = m.bot.get_guild(guild_id)
    o = orders(guild_id).get(oid)
    if guild is None or o is None or o["status"] != "pending":
        return
    c = cfg(guild_id)
    o.update(status="paid", paid_at=time.time(), method=how, test=bool(test), confirmed_by=getattr(by, "id", None))
    l = listing_of(guild_id, o["asset_id"])
    if test:
        _release(guild_id, o)
    elif l is not None:
        l["status"] = "sold"
        l["reserved_by"] = None
        l["reserved_order"] = None
        l["reserved_until"] = 0
    m.store.save()
    if not test:
        try:
            await shop.record_spend(guild, o["user"], o["price"])
        except Exception as ex:
            print(f"Limiteds: spend for order {oid} failed: {ex!r}")
    ch = guild.get_channel(o["channel"])
    rows = [("item", f"**{o['name']}**"), ("rap", f"**{int(o.get('rap') or 0):,}**"),
            ("paid", f"{shop.money(o['price'])} with {how}"), ("order", f"`{oid}`")]
    if test:
        rows.append(("note", "test order // not a real payment"))
    view = _view("limited delivered", (c.get("note") or "").strip(), rows=rows, kind="ok")
    if ch:
        try:
            await ch.send(view=ui.lead(view, f"<@{o['user']}>"), allowed_mentions=discord.AllowedMentions(users=True))
            if o.get("message"):
                await ch.get_partial_message(o["message"]).edit(view=order_view(guild, o))
        except discord.HTTPException:
            pass
    log_id = c.get("log_channel") or shop.cfg(guild_id).get("sales_channel")
    log = guild.get_channel(log_id) if log_id and not test else None
    if log:
        lrows = rows + [("buyer", f"<@{o['user']}>"), ("ticket", f"<#{o['channel']}>")]
        if by:
            lrows.append(("confirmed by", by.mention))
        try:
            await log.send(view=_view("sale // limited", rows=lrows, kind="ok"))
        except discord.HTTPException:
            pass
    try:
        await refresh_stock(guild)
        await refresh_panel(guild)
    except Exception as ex:
        print(f"Limiteds: post refresh for order {oid} failed: {ex!r}")
    if not test and ch is not None:
        try:
            import vouch
            await vouch.prompt_for_order(guild, o, ch)
        except Exception as ex:
            print(f"Limiteds: vouch prompt for order {oid} failed: {ex!r}")
    if not test:
        try:
            import receipts
            await receipts.send_for_order(guild, "limited", o)
        except Exception as ex:
            print(f"Limiteds: receipt for order {oid} failed: {ex!r}")
    print(f"Limiteds: order {oid} ({o['name']}, {shop.money(o['price'])}) paid with {how} in {guild.name}{' (test)' if test else ''}.")


async def release_expired():
    now = time.time()
    changed = []
    for gid, g in list(m.store.data.get("guilds", {}).items()):
        listings = (g.get("limiteds") or {}).get("listings") or []
        ords = g.get("limited_orders") or {}
        dirty = False
        for l in listings:
            if l.get("status") != "reserved":
                continue
            until = float(l.get("reserved_until") or 0)
            if not until or until > now:
                continue
            o = ords.get(l.get("reserved_order") or "")
            if o is not None and o.get("status") != "pending":
                continue
            l["status"] = "available"
            l["reserved_by"] = None
            l["reserved_order"] = None
            l["reserved_until"] = 0
            if o is not None:
                o["status"] = "expired"
            dirty = True
        if dirty:
            changed.append(int(gid))
    if changed:
        m.store.save()
        for gid in changed:
            guild = m.bot.get_guild(gid)
            if guild is not None:
                try:
                    await refresh_stock(guild)
                    await refresh_panel(guild)
                except Exception as ex:
                    print(f"Limiteds: post refresh after expiry in {gid} failed: {ex!r}")


def panel_data(guild_id: int) -> dict:
    c = cfg(guild_id)
    recent = sorted(orders(guild_id).values(), key=lambda o: -o.get("paid_at", o["created"]))[:40]
    return {"listings": [{"asset_id": int(l["asset_id"]), "name": l["name"], "rap": int(l.get("rap") or 0),
                          "price_mode": l.get("price_mode") or "auto", "price_usd": float(l.get("price_usd") or 0),
                          "price": price_for(l, guild_id), "status": l.get("status") or "available",
                          "reserved_by": l.get("reserved_by"), "reserved_until": l.get("reserved_until") or 0}
                         for l in c["listings"]],
            "rap_rate": c["rap_rate"], "rate": effective_rate(guild_id),
            "show_rate": bool(c.get("show_rate", True)),
            "reserve_minutes": c["reserve_minutes"],
            "max_tickets": int(c.get("max_tickets") if c.get("max_tickets") is not None else 1),
            "post_style": c.get("post_style") if c.get("post_style") in ("global", "buttons", "dropdown") else "global",
            "note": c["note"],
            "panel_channel": c["panel_channel"] or 0, "stock_channel": c["stock_channel"] or 0,
            "log_channel": c.get("log_channel") or 0,
            "post_color": f"#{c['post_color']:06x}" if isinstance(c.get("post_color"), int) and not isinstance(c.get("post_color"), bool) else "",
            "panel_title": c.get("panel_title") or "", "stock_title": c.get("stock_title") or "",
            "orders": [{"id": o["id"], "asset_id": o["asset_id"], "name": o["name"], "price": o["price"],
                        "status": o["status"], "method": o.get("method"), "user": o["user"],
                        "channel": o["channel"], "time": o.get("paid_at") or o["created"],
                        "test": bool(o.get("test"))} for o in recent]}


def _ago_seconds(text):
    t=(text or "").lower()
    if "unknown" in t: return None
    mt=re.search(r"(\d+|a|an)\s*(second|minute|hour|day|week|month|year)s?\s*ago",t)
    if not mt: return None
    n=1 if mt.group(1) in ("a","an") else int(mt.group(1))
    return n*{"second":1,"minute":60,"hour":3600,"day":86400,"week":604800,"month":2592000,"year":31536000}[mt.group(2)]

def parse_owners(page):
    out={}
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>",page or "",re.S|re.I):
        mt=re.search(r"/player/(\d+)[^>]*>([^<]+)</a>",row)
        if not mt: continue
        uid=int(mt.group(1)); name=html.unescape(mt.group(2)).strip()
        cells=[html.unescape(re.sub(r"\s+"," ",re.sub(r"<[^>]+>"," ",c))).strip()
               for c in re.findall(r"<td[^>]*>(.*?)</td>",row,re.S|re.I)]
        last=cells[3] if len(cells)>3 else ""
        if _ago_seconds(last) is None and "unknown" not in last.lower():
            text=" ".join(cells)
            ago=re.search(r"((?:\d+|a|an)\s*(?:seconds?|minutes?|hours?|days?|weeks?|months?|years?)\s*ago|unknown)",text,re.I)
            last=ago.group(1).lower() if ago else ""
        owner={"id":uid,"name":name,"last":last.lower(),"ago":_ago_seconds(last)}
        old=out.get(uid)
        if old is None or (owner["ago"] is not None and (old["ago"] is None or owner["ago"]<old["ago"])):
            out[uid]=owner
    return list(out.values())

async def fetch_owners(asset_id):
    page=None
    url=f"https://www.rolimons.com/item/{int(asset_id)}"
    headers={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36","Accept":"text/html"}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20,connect=5),headers=headers) as ss:
            async with ss.get(url) as r:
                if r.status==200: page=await r.text()
    except Exception: pass
    if (not page or "just a moment" in page.lower()) and _ChromeSession is not None:
        try:
            async with _ChromeSession(impersonate="chrome",timeout=20) as cs:
                r=await cs.get(url,allow_redirects=True)
                if r.status_code==200: page=r.text
        except Exception: pass
    return parse_owners(page or "")

async def fetch_presence(ids):
    out={}
    for i in range(0,len(ids),100):
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15,connect=5)) as ss:
                async with ss.post("https://presence.roblox.com/v1/presence/users",json={"userIds":ids[i:i+100]}) as r:
                    data=await r.json(content_type=None) if r.status==200 else {}
            for u in data.get("userPresences") or []:
                out[int(u["userId"])]=u
        except Exception: pass
    return out


class Limiteds(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        if not self.expire_loop.is_running():
            self.expire_loop.start()

    def cog_unload(self):
        self.expire_loop.cancel()

    @tasks.loop(minutes=1)
    async def expire_loop(self):
        try:
            await release_expired()
        except Exception as ex:
            print(f"Limiteds: reservation check failed: {ex!r}")

    @expire_loop.before_loop
    async def _wait(self):
        await m.bot.wait_until_ready()

    @commands.command(name="limiteds", aliases=["ltdpanel"])
    @commands.guild_only()
    async def limiteds_cmd(self, ctx):
        import tickets
        if not (m.is_staff(ctx.author) or tickets.is_staff(ctx.author)):
            return await ctx.send(view=ui.panel("limiteds shop", "only staff can post the limiteds messages.", kind="err"))
        c = cfg(ctx.guild.id)
        panel_ch = ctx.guild.get_channel(c.get("panel_channel") or 0) or ctx.channel
        stock_ch = ctx.guild.get_channel(c.get("stock_channel") or 0) or ctx.channel
        try:
            await post_panel(ctx.guild, panel_ch)
            await post_stock(ctx.guild, stock_ch)
        except discord.HTTPException as e:
            return await ctx.send(view=ui.panel("limiteds shop", f"couldn't post: {e.text or e}", kind="err"))
        await ctx.send(view=ui.panel("limiteds shop",
                                     f"buy post is in {panel_ch.mention}, stock post is in {stock_ch.mention}.", kind="ok"))

    @commands.command(name="rap")
    @commands.guild_only()
    async def rap_cmd(self, ctx, *, arg: str = ""):
        arg = (arg or "").strip().strip("<>")
        if not arg:
            return await ctx.send(view=ui.panel("rap", f"usage; `{m.PREFIX}rap <item id or catalog link>` or `{m.PREFIX}rap <username>`", kind="err"))
        rate = effective_rate(ctx.guild.id)
        asset_id = None
        mt = re.search(r"catalog/(\d+)", arg)
        if mt:
            asset_id = int(mt.group(1))
        elif re.fullmatch(r"\d{3,}", arg):
            asset_id = int(arg)
        info = None
        if asset_id is not None:
            try:
                info = await fetch_item(asset_id)
            except Exception:
                info = None
        if info:
            rap = int(info.get("rap") or 0)
            rows = [("item", f"**{info['name']}**"), ("rap", f"**{rap:,}**")]
            if rate > 0:
                rows.append(("value", f"**{shop.money(rap / 1000 * rate)}** at {shop.money(rate)} per 1,000 rap"))
            else:
                rows.append(("value", "no rate set for this server yet"))
            rows.append(("link", f"https://www.roblox.com/catalog/{asset_id}"))
            return await ctx.send(view=ui.panel("rap", rows=rows))
        import roblox
        try:
            p = await roblox.fetch_profile(arg)
        except roblox.NotFound:
            return await ctx.send(view=ui.panel("rap", "couldn't find that item or user.", kind="err"))
        except roblox.RateLimited:
            return await ctx.send(view=ui.panel("rap", "roblox is rate limiting the bot, try again in a bit.", kind="err"))
        except Exception:
            return await ctx.send(view=ui.panel("rap", "couldn't look that up right now.", kind="err"))
        rapinfo = p.get("rap") or {}
        rap = rapinfo.get("rap")
        if rap is None:
            return await ctx.send(view=ui.panel("rap", f"**{p['name']}**'s inventory is private, so there's no rap to show."))
        rows = [("user", f"**{p['name']}**"), ("total rap", f"**{int(rap):,}**")]
        if rapinfo.get("items") is not None:
            rows.append(("limiteds", f"**{int(rapinfo['items']):,}**"))
        if rate > 0:
            rows.append(("value", f"**{shop.money(int(rap) / 1000 * rate)}** at {shop.money(rate)} per 1,000 rap"))
        else:
            rows.append(("value", "no rate set for this server yet"))
        await ctx.send(view=ui.panel("rap", rows=rows))


    @commands.command(name="find")
    @commands.guild_only()
    @commands.cooldown(1,20,commands.BucketType.user)
    async def find_cmd(self,ctx,*,arg:str=""):
        mt=re.search(r"(\d{3,})",arg or "")
        if not mt:
            return await ctx.send(view=ui.panel("find",f"usage; `{m.PREFIX}find <item id>`",kind="err",accent=0xff8fab))
        asset_id=int(mt.group(1))
        info=await fetch_item(asset_id)
        owners=await fetch_owners(asset_id)
        owners.sort(key=lambda o:(o["ago"] is None,o["ago"] or 0))
        owners=owners[:300]
        pres=await fetch_presence([o["id"] for o in owners])
        now=int(time.time())
        for o in owners:
            pr=pres.get(o["id"]) or {}
            o["presence"]=int(pr.get("userPresenceType") or 0)
            o["place"]=pr.get("placeId") or pr.get("rootPlaceId"); o["game"]=pr.get("gameId")
            o["joinable"]=o["presence"]==2 and bool(o["place"] and o["game"])
            if o["presence"] in (1,2,3):
                o["ago"]=0
            elif pr.get("lastOnline"):
                try:
                    seen=datetime.datetime.fromisoformat(str(pr["lastOnline"]).replace("Z","+00:00"))
                    o["ago"]=max(0,now-int(seen.timestamp()))
                    o["last"]="recently" if o["ago"]<3600 else f"{o['ago']//3600}h ago" if o["ago"]<86400 else f"{o['ago']//86400}d ago"
                except Exception: pass
        owners=[o for o in owners if o.get("ago") is not None and o["ago"]<=7*86400]
        owners.sort(key=lambda o:(0 if o["joinable"] else 1 if o["presence"] in (1,2,3) else 2,o["ago"]))
        name=(info or {}).get("name") or str(asset_id)
        if not owners:
            return await ctx.send(view=ui.panel("find",f"**{name.lower()}**\nno owners online in the last 7 days found.",accent=0xff8fab))
        lines=[]
        for o in owners[:15]:
            tag="joinable" if o["joinable"] else "online" if o["presence"] in (1,2,3) else o["last"]
            line=f"[{o['name']}](https://www.roblox.com/users/{o['id']}/profile) · {tag}"
            if o["joinable"]:
                line+=f" · [join](https://www.roblox.com/games/start?placeId={o['place']}&gameInstanceId={o['game']})"
            lines.append(line)
        await ctx.send(view=ui.panel("find",f"**{name.lower()}**\n" + "\n".join(lines),accent=0xff8fab))

    @commands.command(name="check", aliases=["poisoncheck", "uaidcheck"])
    @commands.guild_only()
    async def check_cmd(self, ctx, *, arg: str = ""):
        uaid = uaid_from(arg)
        if uaid is None:
            return await ctx.send(view=ui.panel("copy check", f"usage; `{m.PREFIX}check <uaid or rolimons uaid link>`", kind="err"))
        profile, failed = await fetch_uaid(uaid)
        if failed:
            return await ctx.send(view=ui.panel("copy check", "rolimons couldn't be reached right now, try again in a bit.", kind="err"))
        if profile is None:
            return await ctx.send(view=ui.panel("copy check", f"rolimons has no record of copy `{uaid}`.", kind="err"))
        projected = False
        if profile.get("asset_id"):
            try:
                info = await _rolimons_item(profile["asset_id"])
            except Exception:
                info = None
            projected = bool(info and info.get("projected"))
        res = score_check(profile, projected)
        kind = "ok" if res["score"] <= CHECK_CLEAN_MAX else "warn" if res["score"] <= CHECK_SKETCHY_MAX else "err"
        rows = [("item", f"**{profile['name']}**"),
                ("serial", f"**#{profile['serial']}**" if profile.get("serial") else "none"),
                ("created", _date_text(profile.get("created"))),
                ("last owner", f"**{profile['owner']}**" if profile.get("owner") else "hidden or deleted"),
                ("held for", _held_text(res["held_days"])),
                ("owner changes", f"**{res['moves']}** recorded // **{res['moves_month']}** in the last 30 days"),
                ("hidden owners", f"**{round(res['hidden_share'] * 100)}%** of recorded owners"),
                ("rating", f"**{res['rating']}** // score {res['score']}"),
                ("rolimons", f"https://www.rolimons.com/uaid/{uaid}")]
        body = "\n".join(f"// {r}" for r in res["reasons"])
        await ctx.send(view=ui.panel("copy check", body, rows=rows, kind=kind,
                                     footer="based on rolimons data only - not proof"))
