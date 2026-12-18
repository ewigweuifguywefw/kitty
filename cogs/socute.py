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

GROUP_ID = 629998500
CATALOG_URL = ("https://catalog.roblox.com/v1/search/items/details?category=All"
               f"&creatorTargetId={GROUP_ID}&creatorType=Group&limit=30&sortType=3")
THUMB_URL = "https://thumbnails.roblox.com/v1/assets?assetIds={ids}&size=420x420&format=Png&isCircular=false"
UA = {"Accept": "application/json", "User-Agent": "kitty-discord-bot/1.0"}
HAIR_TYPES = {41}
ACCESSORY_TYPES = {8, 42, 43, 44, 45, 46, 47}
CATEGORIES = ("all", "hairs", "accessories", "hairs+accessories")
TYPE_LABELS = {"hairs": "hair", "accessories": "accessory", "other": "other"}
MAX_POSTS = 10
SEEN_CAP = 2000

DEFAULTS = {
    "enabled": False,
    "channel_id": 0,
    "ping_role_id": 0,
    "category": "all",
    "seen": [],
    "seeded": False,
    "last_checked": 0,
    "last_posted": 0,
}


def cfg(guild_id: int) -> dict:
    c = m.store.guild(guild_id).setdefault("socute_cfg", {})
    for k, v in DEFAULTS.items():
        c.setdefault(k, copy.deepcopy(v))
    c["category"] = normalize_category(c.get("category")) or "all"
    return c


def normalize_category(value) -> str:
    choice = str(value or "").strip().lower()
    choice = choice.replace(" and ", "+").replace("&", "+").replace(",", "+")
    choice = re.sub(r"\s+", "", choice)
    if choice in ("accessories+hairs", "both"):
        choice = "hairs+accessories"
    return choice if choice in CATEGORIES else ""


def category_label(category: str) -> str:
    return (category or "all").replace("+", " + ")


def item_category(item: dict) -> str:
    try:
        asset_type = int(item.get("assetType"))
    except (TypeError, ValueError):
        return "other"
    if asset_type in HAIR_TYPES:
        return "hairs"
    if asset_type in ACCESSORY_TYPES:
        return "accessories"
    return "other"


def wanted(item: dict, category: str) -> bool:
    category = normalize_category(category) or "all"
    if category == "all":
        return True
    if category == "hairs+accessories":
        return item_category(item) in ("hairs", "accessories")
    return item_category(item) == category


def channel_problem(channel) -> str:
    if channel is None:
        return "no channel"
    if getattr(channel, "type", None) not in (discord.ChannelType.text, discord.ChannelType.news):
        return "bad channel"
    guild = getattr(channel, "guild", None)
    me = getattr(guild, "me", None) if guild is not None else None
    if me is None:
        return "bad channel"
    try:
        perms = channel.permissions_for(me)
    except Exception:
        return "bad channel"
    if not (perms.view_channel and perms.send_messages):
        return "bad channel"
    return ""


def catalog_link(item: dict) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(item.get("name") or "").lower()).strip("-")
    return f"https://www.roblox.com/catalog/{item.get('id')}/{slug}" if slug else f"https://www.roblox.com/catalog/{item.get('id')}"


def price_text(item: dict) -> str:
    price = item.get("price")
    if price is None:
        price = item.get("lowestPrice")
    if price is None:
        return "off sale"
    try:
        amount = int(price)
    except (TypeError, ValueError):
        return "off sale"
    return "free" if amount == 0 else f"{amount:,} robux"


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


async def fetch_newest():
    data = await _get_json(CATALOG_URL)
    if not isinstance(data, dict) or not isinstance(data.get("data"), list):
        return None
    return [i for i in data["data"] if isinstance(i, dict) and i.get("id")]


async def fetch_thumbs(items) -> dict:
    ids = ",".join(str(i["id"]) for i in items)
    if not ids:
        return {}
    data = await _get_json(THUMB_URL.format(ids=ids))
    out = {}
    if isinstance(data, dict):
        for row in data.get("data") or []:
            if isinstance(row, dict) and row.get("targetId") and row.get("imageUrl"):
                out[int(row["targetId"])] = row["imageUrl"]
    return out


def render(item: dict, thumb: str = "", ping_role_id: int = 0):
    rows = [("price", price_text(item)), ("type", TYPE_LABELS[item_category(item)])]
    view = ui.panel(str(item.get("name") or "new ugc"), rows=rows, accent=style.ACCENT,
                    image=thumb or None, buttons=[ui.link("view item", catalog_link(item))],
                    footer="new in #socute")
    if ping_role_id:
        ui.lead(view, f"<@&{int(ping_role_id)}>")
    return view


async def check_guild(guild_id: int, items=None) -> dict:
    c = cfg(guild_id)
    if not c.get("enabled"):
        return {"ok": False, "posted": 0, "seeded": False, "error": "off"}
    try:
        cid = int(c.get("channel_id") or 0)
    except (TypeError, ValueError):
        cid = 0
    channel = m.bot.get_channel(cid) if cid else None
    problem = channel_problem(channel)
    if problem:
        return {"ok": False, "posted": 0, "seeded": False, "error": problem}
    if items is None:
        items = await fetch_newest()
    if items is None:
        return {"ok": False, "posted": 0, "seeded": False, "error": "fetch failed"}
    c["last_checked"] = time.time()
    if not c.get("seeded"):
        seeded_ids = []
        for item in items:
            iid = int(item["id"])
            if iid not in seeded_ids:
                seeded_ids.append(iid)
        c["seen"] = seeded_ids[:SEEN_CAP]
        c["seeded"] = True
        m.store.save()
        return {"ok": True, "posted": 0, "seeded": True, "error": ""}
    seen = []
    for x in c.get("seen") or []:
        try:
            seen.append(int(x))
        except (TypeError, ValueError):
            continue
    seen_set = set(seen)
    fresh = []
    fresh_ids = set()
    for item in items:
        iid = int(item["id"])
        if iid not in seen_set and iid not in fresh_ids:
            fresh.append(item)
            fresh_ids.add(iid)
    to_post = [i for i in reversed(fresh) if wanted(i, c.get("category") or "all")][:MAX_POSTS]
    thumbs = await fetch_thumbs(to_post) if to_post else {}
    try:
        ping_role_id = int(c.get("ping_role_id") or 0)
    except (TypeError, ValueError):
        ping_role_id = 0
    guild = getattr(channel, "guild", None)
    if ping_role_id and (guild is None or guild.get_role(ping_role_id) is None
                         or ping_role_id == guild.id):
        ping_role_id = 0
    mentions = discord.AllowedMentions(
        everyone=False, users=False, replied_user=False,
        roles=[discord.Object(id=ping_role_id)] if ping_role_id else False)
    posted_ids = []
    failed = False
    for item in to_post:
        try:
            await channel.send(view=render(item, thumbs.get(int(item["id"]), ""), ping_role_id),
                               allowed_mentions=mentions)
            posted_ids.append(int(item["id"]))
        except Exception:
            failed = True
            break
    done = set(posted_ids)
    for item in fresh:
        iid = int(item["id"])
        if not wanted(item, c.get("category") or "all") or iid in done:
            seen.append(iid)
    c["seen"] = seen[-SEEN_CAP:]
    if posted_ids:
        c["last_posted"] = time.time()
    m.store.save()
    if failed:
        return {"ok": False, "posted": len(posted_ids), "seeded": False, "error": "send failed"}
    return {"ok": True, "posted": len(posted_ids), "seeded": False, "error": ""}


async def check_all() -> int:
    guild_ids = []
    for gid in list(m.store.data.get("guilds", {}).keys()):
        try:
            c = cfg(int(gid))
        except (TypeError, ValueError):
            continue
        if c.get("enabled") and c.get("channel_id"):
            guild_ids.append(int(gid))
    if not guild_ids:
        return 0
    items = await fetch_newest()
    if items is None:
        return 0
    posted = 0
    for gid in guild_ids:
        try:
            result = await check_guild(gid, items=items)
            posted += int(result.get("posted") or 0)
        except Exception as ex:
            print(f"socute: check failed for {gid}: {ex!r}")
    return posted


class Socute(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        if not self.socute_loop.is_running():
            self.socute_loop.start()

    def cog_unload(self):
        self.socute_loop.cancel()

    @tasks.loop(minutes=5)
    async def socute_loop(self):
        try:
            await check_all()
        except Exception as ex:
            print(f"socute: check failed: {ex!r}")

    @socute_loop.before_loop
    async def _wait(self):
        await m.bot.wait_until_ready()

    def _staff(self, ctx) -> bool:
        return owners.is_guild_staff(ctx.author)

    @commands.command(name="socute")
    async def socute_cmd(self, ctx, arg: str = "", *, rest: str = ""):
        arg = (arg or "").strip().lower()
        rest = (rest or "").strip()
        usage = (f"{m.PREFIX}socute status / {m.PREFIX}socute on / {m.PREFIX}socute off / "
                 f"{m.PREFIX}socute set <#channel> / {m.PREFIX}socute ping <@role or none> / "
                 f"{m.PREFIX}socute category <all, hairs, accessories or hairs + accessories> / {m.PREFIX}socute check")
        if ctx.guild is None or not self._staff(ctx):
            return await m.err(ctx, "only staff can change this.", title="#socute")
        c = cfg(ctx.guild.id)
        if arg in ("", "status"):
            channel_text = f"<#{c['channel_id']}>" if c.get("channel_id") else "not set"
            ping_text = f"<@&{c['ping_role_id']}>" if c.get("ping_role_id") else "nobody"
            lines = [f"enabled: {'on' if c.get('enabled') else 'off'}",
                     f"channel: {channel_text}",
                     f"ping: {ping_text}",
                     f"category: {category_label(c.get('category') or 'all')}"]
            if c.get("last_checked"):
                lines.append(f"last checked <t:{int(c['last_checked'])}:R>")
            if c.get("last_posted"):
                lines.append(f"last posted <t:{int(c['last_posted'])}:R>")
            return await m.ok(ctx, "\n".join(lines), title="#socute")
        if arg in ("on", "off"):
            c["enabled"] = arg == "on"
            m.store.save()
            return await m.ok(ctx, f"new #socute posts are {arg}.", title="#socute")
        if arg == "set":
            cid = 0
            try:
                cid = int(re.sub(r"\D", "", rest))
            except (TypeError, ValueError):
                cid = 0
            channel = ctx.guild.get_channel(cid) if cid else None
            if channel is None:
                return await m.err(ctx, "give a channel, like #new-ugc.", title="#socute", usage=usage)
            if channel_problem(channel):
                return await m.err(ctx, "pick a text channel i can post in.", title="#socute", usage=usage)
            c["channel_id"] = cid
            m.store.save()
            return await m.ok(ctx, f"new #socute ugc will post in <#{cid}>.", title="#socute")
        if arg == "ping":
            if rest.lower() in ("none", "nobody", "off", ""):
                c["ping_role_id"] = 0
                m.store.save()
                return await m.ok(ctx, "no ping on new #socute posts.", title="#socute")
            rid = 0
            try:
                rid = int(re.sub(r"\D", "", rest))
            except (TypeError, ValueError):
                rid = 0
            role = ctx.guild.get_role(rid) if rid else None
            if role is None or rid == ctx.guild.id:
                return await m.err(ctx, "give a role, or none.", title="#socute", usage=usage)
            c["ping_role_id"] = rid
            m.store.save()
            return await m.ok(ctx, f"new #socute posts will ping <@&{rid}>.", title="#socute")
        if arg == "category":
            choice = normalize_category(rest)
            if not choice:
                return await m.err(ctx, "pick all, hairs, accessories or hairs + accessories.",
                                   title="#socute", usage=usage)
            c["category"] = choice
            m.store.save()
            return await m.ok(ctx, f"#socute posts cover {category_label(choice)}.", title="#socute")
        if arg == "check":
            result = await check_guild(ctx.guild.id)
            if not result.get("ok"):
                errors = {"off": "turn it on first.", "no channel": "set a channel first.",
                          "bad channel": "couldn't post in that channel, pick a text channel i can post in.",
                          "send failed": "couldn't post in that channel, check my permissions there.",
                          "fetch failed": "couldn't pull #socute right now, try again in a bit."}
                message = errors.get(result.get("error"), "check failed.")
                if result.get("error") == "send failed" and result.get("posted"):
                    message = f"posted {result['posted']}, then {message}"
                return await m.err(ctx, message, title="#socute")
            if result.get("seeded"):
                return await m.ok(ctx, "ready, only new ugc from now on will post.", title="#socute")
            posted = int(result.get("posted") or 0)
            return await m.ok(ctx, f"posted {posted} new item{'s' if posted != 1 else ''}." if posted else "nothing new.",
                              title="#socute")
        return await m.err(ctx, "that isn't a #socute command.", title="#socute", usage=usage)
