import asyncio
import io
import os
import re
import time
from datetime import datetime

import aiohttp
import roblox_card
import discord

import style
import ui
from discord.ext import commands

m = None

CACHE_SECONDS = 300
_cache = {}
_ids = {}

PRESENCE = {0: "offline", 1: "online", 2: "in game", 3: "in studio", 4: "offline"}


class RobloxError(Exception):
    pass


class NotFound(RobloxError):
    pass


class RateLimited(RobloxError):
    pass


async def _get(s, url, method="GET", body=None):
    try:
        async with s.request(method, url, json=body) as r:
            if r.status == 429:
                raise RateLimited()
            if r.status == 404:
                return None
            if r.status >= 400:
                return None
            return await r.json(content_type=None)
    except RateLimited:
        raise
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
        return None


def parse_target(text: str):
    text = text.strip().strip("<>")
    mt = re.search(r"roblox\.com/(?:[a-z-]+/)?users/(\d+)", text, re.I)
    if mt:
        return "id", int(mt.group(1))
    text = text.lstrip("@").strip()
    if re.fullmatch(r"\d{1,19}", text):
        return "id", int(text)
    return "name", text


async def resolve_id(s, kind, value):
    if kind == "id":
        return value
    key = value.lower()
    hit = _ids.get(key)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    if not re.fullmatch(r"[A-Za-z0-9_]{3,20}", value):
        raise NotFound()
    d = await _get(s, "https://users.roblox.com/v1/usernames/users", "POST",
                   {"usernames": [value], "excludeBannedUsers": False})
    rows = (d or {}).get("data") or []
    if not rows:
        d = await _get(s, f"https://users.roblox.com/v1/users/search?keyword={value}&limit=10")
        rows = (d or {}).get("data") or []
        rows = [r for r in rows if (r.get("displayName") or "").lower() == key] or rows[:1]
        if not rows:
            raise NotFound()
    uid = int(rows[0]["id"])
    _ids[key] = (time.time(), uid)
    return uid


RAP_PAGES = 10


def _remember_rap(uid, info):
    if m and info and info.get("rap") is not None:
        m.store.data.setdefault("roblox_rap", {})[str(uid)] = {
            "rap": info["rap"], "at": int(time.time()), "source": info.get("source")}
        m.store.save()
    return info


def _last_known_rap(uid):
    saved = (m.store.data.get("roblox_rap", {}) if m else {}).get(str(uid))
    if saved:
        return {"rap": saved["rap"], "items": None, "source": "last known", "at": saved.get("at")}
    return None


async def fetch_rap(s, uid):
    info = await _read_rap(s, uid)
    if info and info.get("rap") is not None:
        return _remember_rap(uid, info)
    return _last_known_rap(uid) or info


async def _read_rap(s, uid):
    total, items, cursor, private = 0, 0, "", False
    try:
        for _ in range(RAP_PAGES):
            d = await _get(s, f"https://inventory.roblox.com/v1/users/{uid}/assets/collectibles"
                              f"?limit=100&sortOrder=Asc&cursor={cursor}")
            if not isinstance(d, dict) or "data" not in d:
                private = True
                break
            for it in d["data"]:
                total += int(it.get("recentAveragePrice") or 0)
                items += 1
            cursor = d.get("nextPageCursor")
            if not cursor:
                return {"rap": total, "items": items, "source": "roblox"}
        else:
            return {"rap": total, "items": items, "source": "roblox", "partial": True}
    except RateLimited:
        pass
    try:
        r = await _get(s, f"https://api.rolimons.com/players/v1/playerinfo/{uid}")
        if isinstance(r, dict) and r.get("success") and r.get("rap") is not None and (r.get("rap") or not private):
            return {"rap": int(r["rap"]), "value": r.get("value"), "items": None, "source": "rolimons",
                    "at": r.get("stats_updated")}
    except RateLimited:
        pass
    return {"private": True} if private else None


async def fetch_profile(target: str) -> dict:
    kind, value = parse_target(target)
    timeout = aiohttp.ClientTimeout(total=20, connect=5)
    async with aiohttp.ClientSession(timeout=timeout, headers={"Accept": "application/json"}) as s:
        uid = await resolve_id(s, kind, value)
        hit = _cache.get(uid)
        if hit and time.time() - hit[0] < CACHE_SECONDS:
            return hit[1]
        user = await _get(s, f"https://users.roblox.com/v1/users/{uid}")
        if not user or "id" not in user:
            if kind == "id":
                return await _by_name_digits(s, str(value))
            raise NotFound()
        results = await asyncio.gather(
            _get(s, f"https://thumbnails.roblox.com/v1/users/avatar-headshot?userIds={uid}&size=420x420&format=Png&isCircular=false"),
            _get(s, f"https://thumbnails.roblox.com/v1/users/avatar?userIds={uid}&size=720x720&format=Png&isCircular=false"),
            _get(s, f"https://friends.roblox.com/v1/users/{uid}/friends/count"),
            _get(s, f"https://friends.roblox.com/v1/users/{uid}/followers/count"),
            _get(s, f"https://friends.roblox.com/v1/users/{uid}/followings/count"),
            _get(s, "https://presence.roblox.com/v1/presence/users", "POST", {"userIds": [uid]}),
            _get(s, f"https://users.roblox.com/v1/users/{uid}/username-history?limit=10&sortOrder=Desc"),
            _get(s, f"https://groups.roblox.com/v1/users/{uid}/groups/primary/role"),
            _get(s, f"https://groups.roblox.com/v2/users/{uid}/groups/roles"),
            _get(s, f"https://accountinformation.roblox.com/v1/users/{uid}/roblox-badges"),
            fetch_rap(s, uid),
            return_exceptions=True,
        )
        if any(isinstance(r, RateLimited) for r in results):
            if not any(isinstance(r, dict) for r in results):
                raise RateLimited()
        head, body_img, friends, followers, following, presence, history, primary, groups, badges, rap = \
            [None if isinstance(r, BaseException) else r for r in results]

    def count(d):
        return d.get("count") if isinstance(d, dict) else None

    pres = None
    if isinstance(presence, dict) and presence.get("userPresences"):
        pres = presence["userPresences"][0]
    p = {
        "id": uid,
        "name": user.get("name") or "?",
        "display": user.get("displayName") or user.get("name") or "?",
        "bio": (user.get("description") or "").strip(),
        "created": user.get("created"),
        "banned": bool(user.get("isBanned")),
        "verified": bool(user.get("hasVerifiedBadge")),
        "avatar": next((x.get("imageUrl") for x in (body_img or {}).get("data", []) if x.get("state") == "Completed"), None),
        "headshot": next((x.get("imageUrl") for x in (head or {}).get("data", []) if x.get("state") == "Completed"), None),
        "friends": count(friends), "followers": count(followers), "following": count(following),
        "presence": pres.get("userPresenceType") if pres else None,
        "last_location": (pres or {}).get("lastLocation"),
        "past_names": [x["name"] for x in (history or {}).get("data", []) if x.get("name")],
        "primary": primary if isinstance(primary, dict) and primary.get("group") else None,
        "groups": len((groups or {}).get("data", [])) if isinstance(groups, dict) else None,
        "badges": [b.get("name") for b in badges if b.get("name")] if isinstance(badges, list) else [],
        "rap": rap if isinstance(rap, dict) else None,
    }
    _cache[uid] = (time.time(), p)
    if len(_cache) > 500:
        for k, _ in sorted(_cache.items(), key=lambda kv: kv[1][0])[:250]:
            _cache.pop(k, None)
    return p


async def _by_name_digits(s, digits):
    d = await _get(s, "https://users.roblox.com/v1/usernames/users", "POST",
                   {"usernames": [digits], "excludeBannedUsers": False})
    rows = (d or {}).get("data") or []
    if not rows:
        raise NotFound()
    return await fetch_profile(str(rows[0]["id"]))


async def fetch_avatar(uid: int):
    timeout = aiohttp.ClientTimeout(total=10, connect=5)
    async with aiohttp.ClientSession(timeout=timeout) as s:
        d = await _get(s, f"https://thumbnails.roblox.com/v1/users/avatar?userIds={uid}&size=720x720&format=Png&isCircular=false")
    return next((x.get("imageUrl") for x in (d or {}).get("data", []) if x.get("state") == "Completed"), None)


def num(n):
    if n is None:
        return "?"
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.1f}b".replace(".0b", "b")
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}m".replace(".0m", "m")
    if n >= 10_000:
        return f"{n / 1000:.1f}k".replace(".0k", "k")
    return f"{n:,}"


def profile_url(uid):
    return f"https://www.roblox.com/users/{uid}/profile"


def trade_url(uid):
    return f"https://www.roblox.com/users/{uid}/trade"


def profile_text(p: dict):
    url = profile_url(p["id"])
    name_line = f"**{discord.utils.escape_markdown(p['display'])}**"
    sub = [f"[@{p['name']}]({url})"]
    if p["verified"]:
        sub.append("verified")
    if p["banned"]:
        sub.append("terminated")
    if special_of(p):
        sub.insert(0, "#BOSS")
    if staff_of(p["id"]):
        sub.append(staff_label(staff_of(p["id"])))
    if tier_of(p["id"]):
        sub.append(tier_of(p["id"]))
    rb = rap_bracket(p)
    if rb:
        sub.append(rb + " rap")
    body = name_line + "\n-# " + " // ".join(sub)
    bio = p["bio"]
    if bio:
        bio = discord.utils.escape_mentions(bio)
        if len(bio) > 400:
            bio = bio[:397].rstrip() + "…"
        body += "\n\n>>> " + bio
    rows = [("friends", num(p["friends"])),
            ("followers", num(p["followers"])),
            ("following", num(p["following"]))]
    if p["banned"]:
        status = "terminated"
    elif p["presence"] is None:
        status = "unknown"
    else:
        status = PRESENCE.get(p["presence"], "offline")
        where = p.get("last_location") or ""
        if p["presence"] == 2 and where and where.lower() not in ("website", "online"):
            status += f"\n-# {where[:40]}"
    rows.append(("status", status))
    joined = "unknown"
    if p["created"]:
        try:
            ts = int(datetime.fromisoformat(_iso(p["created"])).timestamp())
            joined = f"<t:{ts}:D>\n-# <t:{ts}:R>"
        except ValueError:
            pass
    rows.append(("joined", joined))
    rows.append(("groups", str(p["groups"]) if p["groups"] is not None else "?"))
    if p["primary"]:
        g, r = p["primary"]["group"], p["primary"].get("role") or {}
        gname = str(g.get("name", "group")).replace("[", "(").replace("]", ")")[:60]
        rows.append(("main group", f"[{gname}](https://www.roblox.com/communities/{g.get('id')}) // {r.get('name', '?')}"))
    if p["past_names"]:
        shown = p["past_names"][:6]
        more = len(p["past_names"]) - len(shown)
        rows.append(("past names", " // ".join(discord.utils.escape_markdown(n) for n in shown) + (f" // +{more} more" if more > 0 else "")))
    if p["badges"]:
        rows.append(("roblox badges", " // ".join(str(b) for b in p["badges"][:6])))
    return body, rows


def _iso(s: str) -> str:
    s = s.replace("Z", "")
    if "." in s:
        a, b = s.split(".", 1)
        s = a + "." + (b + "000000")[:6]
    return s + "+00:00"


def status_word(p):
    if p["banned"]:
        return "terminated"
    if p["presence"] is None:
        return "unknown"
    return PRESENCE.get(p["presence"], "offline")


def joined_ts(p):
    try:
        return int(datetime.fromisoformat(_iso(p["created"])).timestamp()) if p.get("created") else None
    except ValueError:
        return None


async def download(url):
    if not url:
        return None
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8, connect=5)) as s:
            async with s.get(url) as r:
                if r.status == 200:
                    return await r.read()
    except (aiohttp.ClientError, asyncio.TimeoutError):
        pass
    return None


TIER_WORDS = {"hightier": "hightier", "high": "hightier", "ht": "hightier", "gold": "hightier",
              "midtier": "midtier", "mid": "midtier", "mt": "midtier", "red": "midtier",
              "lowtier": "lowtier", "low": "lowtier", "lt": "lowtier", "blue": "lowtier",
              "none": None, "remove": None, "clear": None, "off": None}


RAP_BRACKETS = ((10_000_000, "10m+", "gold"), (1_000_000, "1m+", "red"), (100_000, "100k+", "blue"))


def rap_bracket(p):
    rap = (p.get("rap") or {}).get("rap")
    if not rap:
        return None
    for limit, label, _ in RAP_BRACKETS:
        if rap >= limit:
            return label
    return None


def ranks() -> dict:
    return m.store.data.setdefault("roblox_ranks", {})


SPECIAL = {}


def special_of(p):
    sp = m.store.data.setdefault("roblox_special_ids", {}) if m else {}
    name = (p.get("name") or "").lower()
    if name in SPECIAL:
        if sp.get(name) != p["id"] and m:
            sp[name] = p["id"]
            m.store.save()
        return SPECIAL[name]
    for n, uid in sp.items():
        if uid == p["id"] and n in SPECIAL:
            return SPECIAL[n]
    return None


BG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backgrounds")


def background_of(uid):
    path = os.path.join(BG_DIR, f"{uid}.jpg")
    return path if os.path.exists(path) else None


def save_background(uid, data: bytes):
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    im.load()
    if getattr(im, "is_animated", False):
        im.seek(0)
    im = im.convert("RGB")
    im.thumbnail((1600, 1600))
    os.makedirs(BG_DIR, exist_ok=True)
    im.save(os.path.join(BG_DIR, f"{uid}.jpg"), "JPEG", quality=90)


def tier_of(uid):
    return ranks().get(str(uid), {}).get("tier") if m else None


STAFF_WORDS = {"trialmod": "trialmod", "trial": "trialmod", "tmod": "trialmod", "trial-mod": "trialmod",
               "mod": "mod", "moderator": "mod",
               "admin": "admin", "administrator": "admin",
               "headadmin": "headadmin", "head-admin": "headadmin", "ha": "headadmin",
               "manager": "manager", "mgr": "manager",
               "owner": "owner",
               "unstaff": False, "nostaff": False, "removestaff": False}


async def rank_target(text: str) -> dict:
    text = re.sub(r"^(?:id[:\s]*|#)(?=\d)", "", text.strip(), flags=re.I)
    kind, value = parse_target(text)
    if kind != "id":
        p = await fetch_profile(text)
        return {"id": p["id"], "name": p["name"]}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8, connect=4)) as s:
            async with s.get(f"https://users.roblox.com/v1/users/{value}", headers={"Accept": "application/json"}) as r:
                if r.status == 404 or r.status == 400:
                    raise NotFound()
                if r.status == 200:
                    d = await r.json(content_type=None)
                    if d and d.get("name"):
                        return {"id": int(value), "name": d["name"]}
    except NotFound:
        raise
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
        pass
    return {"id": int(value), "name": str(value), "unchecked": True}


def staff_of(uid):
    return ranks().get(str(uid), {}).get("staff") if m else None


def staff_label(key):
    return roblox_card.STAFF.get(key, (key,))[0] if key else None


async def picture_card(p, loop):
    if roblox_card.Image is None:
        return None
    try:
        av = await download(p.get("avatar")) or await download(p.get("headshot"))
        rec = ranks().get(str(p["id"])) if m else None
        if rec and rec.get("name") != p["name"]:
            rec["name"] = p["name"]
            m.store.save()
        import roblox_cloud
        played = await roblox_cloud.real_playtime(int(p["id"]))
        p = dict(p, special=special_of(p), background=background_of(p["id"]), staff=staff_of(p["id"]),
                 playtime=played, playtime_game=roblox_cloud.cfg().get("game_name") or "in game")
        buf = await loop.run_in_executor(None, roblox_card.render, p, av, status_word(p), joined_ts(p), num, tier_of(p["id"]))
    except Exception as ex:
        print(f"roblox card picture failed: {ex!r}")
        return None
    body = ""
    if p["bio"]:
        bio = discord.utils.escape_mentions(p["bio"])
        if len(bio) > 400:
            bio = bio[:397].rstrip() + "…"
        body = ">>> " + bio
    else:
        body = "-# no bio"
    col = roblox_card.STAFF.get(p.get("staff"), (None, None))[1]
    return {"title": f"roblox // {p['name']}", "body": body, "accent": col, "file": discord.File(buf, filename="roblox.png")}


class ProfilePanel(discord.ui.LayoutView):

    def __init__(self, p, pic: dict):
        super().__init__(timeout=600)
        self.uid, self.name, self.message = p["id"], p["name"], None
        self.avatar_btn = discord.ui.Button(label="full avatar", style=discord.ButtonStyle.secondary, emoji=ui.emoji("image"))
        self.avatar_btn.callback = self.avatar
        buttons = [ui.link("profile", profile_url(p["id"]), "user"),
                   ui.link("games", f"https://www.roblox.com/users/{p['id']}/profile#!/creations", "game"),
                   ui.link("trade", trade_url(p["id"]), "trade"), self.avatar_btn]
        ui.picture_panel(pic["title"], "attachment://roblox.png", pic["body"], accent=style.ACCENT, buttons=buttons, view=self)

    async def avatar(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        url = await fetch_avatar(self.uid)
        if not url:
            return await interaction.followup.send("couldn't load that avatar right now.", ephemeral=True)
        await interaction.followup.send(view=ui.panel(f"{self.name}'s avatar", image=url, accent=style.ACCENT), ephemeral=True)

    async def on_timeout(self):
        self.avatar_btn.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


class ProfileView(discord.ui.LayoutView):

    def __init__(self, p):
        super().__init__(timeout=600)
        self.uid, self.name, self.message = p["id"], p["name"], None
        self.avatar_btn = discord.ui.Button(label="full avatar", style=discord.ButtonStyle.secondary, emoji=ui.emoji("image"))
        self.avatar_btn.callback = self.avatar
        buttons = [ui.link("profile", profile_url(p["id"]), "user"),
                   ui.link("games", f"https://www.roblox.com/users/{p['id']}/profile#!/creations", "game"),
                   ui.link("trade", trade_url(p["id"]), "trade"), self.avatar_btn]
        body, rows = profile_text(p)
        head = ui.heading(f"roblox // {p['name']}")
        top = (discord.ui.Section(discord.ui.TextDisplay(head), accessory=discord.ui.Thumbnail(p["headshot"]))
               if p["headshot"] else discord.ui.TextDisplay(head))
        parts = [top]
        content = body
        if rows:
            content = (content + "\n\n" if content else "") + ui.rows_text(rows)
        if content:
            parts += [ui.divider(), ui.text(content)]
        parts.append(discord.ui.ActionRow(*buttons[:5]))
        parts.append(ui.text(f"-# user id {p['id']}"))
        self.add_item(ui.container(*parts, accent=style.ACCENT))

    async def avatar(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        url = await fetch_avatar(self.uid)
        if not url:
            return await interaction.followup.send("couldn't load that avatar right now.", ephemeral=True)
        await interaction.followup.send(view=ui.panel(f"{self.name}'s avatar", image=url, accent=style.ACCENT), ephemeral=True)

    async def on_timeout(self):
        self.avatar_btn.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


import roblox_banner


class Roblox(roblox_banner.BannerCommands, commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        roblox_banner.m = bot_module
        self.bot = bot_module.bot

    @commands.group(name="roblox", aliases=["rblx", "rbx", "rlookup"], invoke_without_command=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def roblox_cmd(self, ctx, *, user: str = ""):
        if not user.strip():
            return await m.err(ctx, "give a roblox username, user id or profile link.", title="roblox",
                               usage=f"{m.PREFIX}roblox <username>")
        try:
            async with ctx.typing():
                p = await fetch_profile(user)
        except NotFound:
            return await m.err(ctx, f"no roblox account called `{user.strip()[:40]}`.", title="roblox")
        except RateLimited:
            return await m.err(ctx, "roblox is limiting lookups right now. try again in a minute.", title="roblox")
        except Exception as e:
            print(f"roblox lookup failed: {e!r}")
            return await m.err(ctx, "couldn't reach roblox. try again in a bit.", title="roblox")
        async with ctx.typing():
            pic = await picture_card(p, self.bot.loop)
        if pic:
            view, kw = ProfilePanel(p, pic), {"file": pic["file"]}
        else:
            view, kw = ProfileView(p), {}
        try:
            view.message = await ctx.reply(view=view, mention_author=False, **kw)
        except discord.HTTPException:
            if pic:
                pic["file"].fp.seek(0)
            view.message = await m.safe_send(ctx, view=view, **kw)

    @roblox_cmd.command(name="rank", aliases=["tier", "setrank"])
    @commands.has_permissions(administrator=True)
    async def rank_cmd(self, ctx, *, args: str = ""):
        parts = args.split()
        usage = (f"{m.PREFIX}roblox rank <user or id> hightier / midtier / lowtier / none\n"
                 f"{m.PREFIX}roblox rank <user or id> trial mod / mod / admin / head admin / manager / owner / unstaff")
        if len(parts) >= 3 and (parts[-2] + parts[-1]).lower() in STAFF_WORDS:
            word, user = (parts[-2] + parts[-1]).lower(), " ".join(parts[:-2])
        elif len(parts) >= 2:
            word, user = parts[-1].lower(), " ".join(parts[:-1])
        else:
            word = user = ""
        if word not in TIER_WORDS and word not in STAFF_WORDS:
            return await m.err(ctx, "give a roblox user and a rank.", title="roblox rank", usage=usage)
        try:
            async with ctx.typing():
                p = await rank_target(user)
        except NotFound:
            what = "with the id" if re.fullmatch(r"(?:id[:\s]*|#)?\d+", user.strip(), re.I) else "called"
            return await m.err(ctx, f"no roblox account {what} `{user[:40]}`.", title="roblox rank")
        except RateLimited:
            return await m.err(ctx, "roblox is limiting lookups right now. try again in a minute.", title="roblox rank")
        except Exception as e:
            print(f"roblox rank lookup failed: {e!r}")
            return await m.err(ctx, "couldn't reach roblox. try again in a bit.", title="roblox rank")
        r = ranks()
        key = str(p["id"])
        rec = r.get(key, {})
        tier_before = rec.get("tier")
        if word in STAFF_WORDS:
            staff = STAFF_WORDS[word]
            if staff is False:
                if not rec.pop("staff", None):
                    return await m.err(ctx, f"`@{p['name']}` doesn't have a staff rank.", title="roblox rank")
                msg = f"removed the staff rank from `@{p['name']}`."
            else:
                rec["staff"] = staff
                msg = (f"`@{p['name']}` is now **{staff_label(staff)}**. their card on `{m.PREFIX}roblox {p['name']}` "
                       f"gets the {staff_label(staff)} tick and colour.")
        else:
            tier = TIER_WORDS[word]
            if tier is None:
                if word in ("none", "clear") and (rec.get("tier") or rec.get("staff")):
                    rec.pop("tier", None)
                    rec.pop("staff", None)
                    msg = f"removed every rank from `@{p['name']}`."
                elif not rec.pop("tier", None):
                    return await m.err(ctx, f"`@{p['name']}` doesn't have a tier.", title="roblox rank")
                else:
                    msg = f"removed the tier from `@{p['name']}`."
            else:
                rec["tier"] = tier
                msg = f"`@{p['name']}` is now **{tier}**. the badge shows next to their name on `{m.PREFIX}roblox {p['name']}`."
        if not p.get("unchecked") or not rec.get("name"):
            rec["name"] = p["name"]
        rec["by"] = ctx.author.id
        msg += f"\n-# roblox id {p['id']}" + (" // roblox didn't answer, so the name shows once it does" if p.get("unchecked") else "")
        if rec.get("tier") or rec.get("staff"):
            r[key] = rec
        else:
            r.pop(key, None)
        m.store.save()
        if rec.get("tier") != tier_before or (word in TIER_WORDS and TIER_WORDS[word]):
            import roblox_cloud
            async with ctx.typing():
                note = await roblox_cloud.push_tier(int(p["id"]), rec.get("tier") if key in r else None)
            if note:
                msg += f"\n-# {note}"
            else:
                msg += "\n-# in game title: " + ({"hightier": "hightier ogu", "midtier": "midtier ogu", "lowtier": "lowtier ogu"}
                                                  .get(r.get(key, {}).get("tier"), "removed"))
        await m.ok(ctx, msg, title="roblox rank")

    @roblox_cmd.command(name="unrank", aliases=["untier"])
    @commands.has_permissions(administrator=True)
    async def unrank_cmd(self, ctx, *, user: str = ""):
        await self.rank_cmd(ctx, args=f"{user} none")

    @roblox_cmd.command(name="bg", aliases=["background", "setbg"])
    @commands.has_permissions(administrator=True)
    async def bg_cmd(self, ctx, *, args: str = ""):
        parts = args.split()
        usage = f"{m.PREFIX}roblox bg <user> (attach a picture or paste a link) // {m.PREFIX}roblox bg <user> none"
        if not parts:
            return await m.err(ctx, "give a roblox user and a picture.", title="roblox background", usage=usage)
        url, remove = None, False
        if parts[-1].lower() in ("none", "remove", "clear", "off"):
            remove, parts = True, parts[:-1]
        elif re.match(r"https?://", parts[-1]):
            url, parts = parts[-1].strip("<>"), parts[:-1]
        elif ctx.message.attachments:
            url = ctx.message.attachments[0].url
        if not parts or (not remove and not url):
            return await m.err(ctx, "give a roblox user and a picture.", title="roblox background", usage=usage)
        user = " ".join(parts)
        try:
            async with ctx.typing():
                p = await fetch_profile(user)
        except NotFound:
            return await m.err(ctx, f"no roblox account called `{user[:40]}`.", title="roblox background")
        except Exception as e:
            print(f"roblox bg lookup failed: {e!r}")
            return await m.err(ctx, "couldn't reach roblox. try again in a bit.", title="roblox background")
        if remove:
            path = background_of(p["id"])
            if not path:
                return await m.err(ctx, f"`@{p['name']}` doesn't have a background.", title="roblox background")
            os.remove(path)
            return await m.ok(ctx, f"removed `@{p['name']}`'s card background.", title="roblox background")
        data = await download(url)
        if not data or len(data) > 10_000_000:
            return await m.err(ctx, "couldn't download that picture (max 10 mb).", title="roblox background")
        try:
            await self.bot.loop.run_in_executor(None, save_background, p["id"], data)
        except Exception:
            return await m.err(ctx, "that isn't a picture i can read. use a png, jpg, webp or gif.", title="roblox background")
        await m.ok(ctx, f"`@{p['name']}`'s card has a background now. it doesn't show while they have the gold card.",
                   title="roblox background")

    @roblox_cmd.command(name="banner", aliases=["mybanner", "banners"])
    @commands.guild_only()
    async def banner_sub(self, ctx, *, args: str = ""):
        await self.banner_cmd(ctx, args)

    @roblox_cmd.command(name="ranks", aliases=["tiers"])
    async def ranks_cmd(self, ctx):
        r = ranks()
        if not r:
            return await m.err(ctx, f"nobody has a rank yet. `{m.PREFIX}roblox rank <user> hightier` or `mod`", title="roblox ranks")
        lines = []
        for k in reversed(list(roblox_card.STAFF)):
            names = sorted(v.get("name", "?") for v in r.values() if v.get("staff") == k)
            if names:
                lines.append(f"{staff_label(k)} ({len(names)}); " + " // ".join(f"`@{n}`" for n in names[:40]))
        for t in ("hightier", "midtier", "lowtier"):
            names = sorted(v.get("name", k) for k, v in r.items() if v.get("tier") == t)
            if names:
                shown = " // ".join(f"`@{n}`" for n in names[:40]) + (f" +{len(names) - 40}" if len(names) > 40 else "")
                lines.append(f"{t} ({len(names)}); {shown}")
        await m.safe_send(ctx, view=ui.panel("roblox ranks", "\n".join(lines)[:4000]))
