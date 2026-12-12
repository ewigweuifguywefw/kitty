
import asyncio
import html
import re
import time
import uuid
import xml.etree.ElementTree as ET

import aiohttp
import discord

import ui

TWITCH_COLOR = 0x9146FF
TIKTOK_COLOR = 0xFE2C55
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) DiscordBot-notifier"}

DEFAULT_MESSAGES = {
    "twitch": "@everyone **{name}** is live on Twitch! {link}",
    "tiktok": "@everyone **{name}** just posted a new TikTok! {link}",
}
INTERVALS = {"twitch": 60, "tiktok": 300}

_twitch_token = {"value": None, "expires": 0, "for": None}


class NotifierError(Exception):
    pass


def settings(store) -> dict:
    s = store.data.setdefault("notifier_settings", {})
    s.setdefault("twitch_client_id", "")
    s.setdefault("twitch_client_secret", "")
    s.setdefault("rsshub", "https://rsshub.app")
    return s


def notifiers(store) -> list:
    return store.data.setdefault("notifiers", [])


def clean_account(platform: str, raw: str) -> str:
    raw = str(raw or "").strip()
    if platform == "twitch":
        m = re.search(r"twitch\.tv/([A-Za-z0-9_]+)", raw)
        name = m.group(1) if m else raw.lstrip("@")
        if not re.fullmatch(r"[A-Za-z0-9_]{3,25}", name):
            raise NotifierError("That doesn't look like a Twitch username.")
        return name.lower()
    m = re.search(r"tiktok\.com/@([A-Za-z0-9_.]+)", raw)
    name = m.group(1) if m else raw.lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9_.]{2,24}", name):
        raise NotifierError("That doesn't look like a TikTok username.")
    return name.lower()


def new_notifier(platform: str, account: str, guild_id: int, channel_id: int, message: str = "", feed: str = "") -> dict:
    return {
        "id": uuid.uuid4().hex[:10],
        "platform": platform,
        "account": account,
        "guild": guild_id,
        "channel": channel_id,
        "message": message or DEFAULT_MESSAGES[platform],
        "feed": feed,
        "enabled": True,
        "state": {},
    }


async def _get(session, url, *, headers=None, params=None, as_json=False):
    try:
        async with session.get(url, headers={**UA, **(headers or {})}, params=params) as r:
            body = await (r.json(content_type=None) if as_json else r.text())
            if r.status >= 400:
                raise NotifierError(f"{url.split('/')[2]} answered with error {r.status}.")
            return body
    except asyncio.TimeoutError:
        raise NotifierError(f"{url.split('/')[2]} took too long to answer.")
    except aiohttp.ClientError as e:
        raise NotifierError(f"Couldn't reach {url.split('/')[2]}: {e}")


def session():
    return aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=25))


async def _helix_token(s, cid, secret):
    if _twitch_token["value"] and _twitch_token["for"] == cid and time.time() < _twitch_token["expires"] - 300:
        return _twitch_token["value"]
    try:
        async with s.post("https://id.twitch.tv/oauth2/token", params={
            "client_id": cid, "client_secret": secret, "grant_type": "client_credentials"}) as r:
            data = await r.json(content_type=None)
            if r.status >= 400 or "access_token" not in data:
                raise NotifierError("Twitch rejected the Client ID / Secret. Check them in Features → Notifier settings.")
    except aiohttp.ClientError as e:
        raise NotifierError(f"Couldn't reach Twitch: {e}")
    _twitch_token.update(value=data["access_token"], expires=time.time() + data.get("expires_in", 3600), **{"for": cid})
    return data["access_token"]


async def twitch_status(s, store, login: str) -> dict:
    cfg = settings(store)
    thumb = f"https://static-cdn.jtvnw.net/previews-ttv/live_user_{login}-1280x720.jpg"
    if cfg["twitch_client_id"] and cfg["twitch_client_secret"]:
        token = await _helix_token(s, cfg["twitch_client_id"], cfg["twitch_client_secret"])
        headers = {"Client-Id": cfg["twitch_client_id"], "Authorization": f"Bearer {token}"}
        data = await _get(s, "https://api.twitch.tv/helix/streams", headers=headers, params={"user_login": login}, as_json=True)
        streams = data.get("data", [])
        if not streams:
            return {"live": False, "source": "Twitch API"}
        st = streams[0]
        return {
            "live": True, "source": "Twitch API", "id": st.get("id"),
            "name": st.get("user_name") or login, "title": st.get("title") or "",
            "game": st.get("game_name") or "", "viewers": st.get("viewer_count"),
            "thumb": (st.get("thumbnail_url") or thumb).replace("{width}", "1280").replace("{height}", "720"),
        }
    uptime = (await _get(s, f"https://decapi.me/twitch/uptime/{login}")).strip()
    low = uptime.lower()
    if "not found" in low or "error" in low or "invalid" in low:
        raise NotifierError(f"DecAPI: {uptime[:150]}")
    if "offline" in low:
        return {"live": False, "source": "DecAPI"}
    title = (await _get(s, f"https://decapi.me/twitch/title/{login}")).strip()
    game = (await _get(s, f"https://decapi.me/twitch/game/{login}")).strip()
    return {"live": True, "source": "DecAPI", "id": None, "name": login, "title": title, "game": game,
            "viewers": None, "thumb": thumb, "uptime": uptime}


def _text(el, *names):
    for n in names:
        found = el.find(n)
        if found is not None:
            if found.text and found.text.strip():
                return found.text.strip()
            if found.get("href"):
                return found.get("href")
    return ""


def parse_feed(xml_text: str) -> list:
    try:
        root = ET.fromstring(xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text)
    except ET.ParseError:
        raise NotifierError("The feed didn't return valid RSS. The feed source might be down or blocked.")
    atom = "{http://www.w3.org/2005/Atom}"
    media = "{http://search.yahoo.com/mrss/}"
    items = root.findall(".//item") or root.findall(f".//{atom}entry")
    out = []
    for it in items:
        link = _text(it, "link", f"{atom}link")
        guid = _text(it, "guid", f"{atom}id") or link
        title = html.unescape(re.sub(r"<[^>]+>", " ", _text(it, "title", f"{atom}title"))).strip()
        thumb = ""
        enc = it.find("enclosure")
        if enc is not None and (enc.get("type") or "").startswith("image"):
            thumb = enc.get("url", "")
        for tag in (f"{media}thumbnail", f"{media}content"):
            el = it.find(f".//{tag}")
            if not thumb and el is not None and el.get("url"):
                thumb = el.get("url")
        if not thumb:
            desc = _text(it, "description", f"{atom}summary", f"{atom}content")
            m = re.search(r'<img[^>]+src="([^"]+)"', html.unescape(desc))
            thumb = m.group(1) if m else ""
        if link:
            out.append({"id": guid, "link": link, "title": title[:250], "thumb": thumb})
    return out


async def tiktok_posts(s, store, n: dict) -> list:
    url = n.get("feed") or f"{settings(store)['rsshub'].rstrip('/')}/tiktok/user/@{n['account']}"
    try:
        return parse_feed(await _get(s, url))
    except NotifierError as e:
        if not n.get("feed"):
            raise NotifierError(f"{e} The free RSSHub server is refusing TikTok requests. Make a feed for this "
                                "account at rss.app and paste its link in Edit → Feed link.")
        raise


def fill(template: str, **values) -> str:
    out = template
    for k, v in values.items():
        out = out.replace("{" + k + "}", str(v or ""))
    return out


async def post(bot, n: dict, info: dict, test: bool = False):
    channel = bot.get_channel(n["channel"])
    if channel is None:
        raise NotifierError("The announcement channel doesn't exist any more (or the bot can't see it).")
    if n["platform"] == "twitch":
        link = f"https://twitch.tv/{n['account']}"
        name = info.get("name") or n["account"]
        rows = []
        if info.get("game"):
            rows.append(("Playing", info["game"]))
        if info.get("viewers") is not None:
            rows.append(("Viewers", f"{info['viewers']:,}"))
        e = ui.panel(info.get("title") or f"{name} is live!", "", rows, sub=f"{name} is now live on Twitch",
                     image=f"{info['thumb']}?t={int(time.time())}" if info.get("thumb") else None,
                     buttons=[ui.link("watch", link)], footer="Twitch", accent=TWITCH_COLOR)
        content = fill(n["message"], name=name, link=link, title=info.get("title"), game=info.get("game"))
    else:
        link = info["link"]
        name = n["account"]
        e = ui.panel(info.get("title") or "New TikTok", "", sub=f"@{name} posted on TikTok",
                     image=info.get("thumb") or None, buttons=[ui.link("open", link)], footer="TikTok", accent=TIKTOK_COLOR)
        content = fill(n["message"], name=name, link=link, title=info.get("title"), game="")
    if test:
        content = "🧪 **Test notification** (no one was pinged)\n" + content
        allowed = discord.AllowedMentions.none()
    else:
        allowed = discord.AllowedMentions(everyone=True, roles=True, users=True)
    await channel.send(view=ui.lead(e, content[:2000]), allowed_mentions=allowed)


async def check(bot, store, n: dict, s, announce: bool = True) -> dict:
    st = n.setdefault("state", {})
    st["last_check"] = time.time()
    if n["platform"] == "twitch":
        info = await twitch_status(s, store, n["account"])
        if info["live"]:
            st["offline_checks"] = 0
            new_stream = (not st.get("live")) or (info.get("id") and info["id"] != st.get("stream_id"))
            if new_stream and announce:
                await post(bot, n, info)
                st["last_post"] = time.time()
                print(f"Notifier: {n['account']} is live on Twitch, announced.")
            st["live"] = True
            st["stream_id"] = info.get("id") or st.get("stream_id")
        else:
            st["offline_checks"] = st.get("offline_checks", 0) + 1
            if st["offline_checks"] >= (1 if info["source"] == "Twitch API" else 3):
                st["live"] = False
        st["error"] = None
        return {"live": info["live"], "title": info.get("title"), "game": info.get("game"), "source": info["source"]}

    posts = await tiktok_posts(s, store, n)
    seen = st.setdefault("seen", [])
    if not st.get("initialized"):
        st["seen"] = [p["id"] for p in posts][:60]
        st["initialized"] = True
    else:
        new = [p for p in posts if p["id"] not in seen]
        for p in reversed(new[:3]):
            if announce:
                await post(bot, n, p)
                st["last_post"] = time.time()
                print(f"Notifier: new TikTok from @{n['account']}, announced.")
        st["seen"] = ([p["id"] for p in new] + seen)[:60]
    st["error"] = None
    latest = posts[0] if posts else None
    return {"posts_found": len(posts), "latest": latest}


async def check_all(bot, store):
    due = [n for n in notifiers(store)
           if n.get("enabled") and time.time() - n.get("state", {}).get("last_check", 0) >= INTERVALS[n["platform"]] - 5]
    if not due:
        return
    async with session() as s:
        for n in due:
            try:
                await check(bot, store, n, s)
            except NotifierError as e:
                if n["state"].get("error") != str(e):
                    print(f"Notifier ({n['platform']} {n['account']}): {e}")
                n["state"]["error"] = str(e)
            except discord.HTTPException as e:
                n["state"]["error"] = f"Discord wouldn't let the bot post: {e.text or e}"
                print(f"Notifier ({n['platform']} {n['account']}): {n['state']['error']}")
            except Exception as e:
                n["state"]["error"] = f"Unexpected error: {e}"
                print(f"Notifier ({n['platform']} {n['account']}): {e!r}")
    store.save()
