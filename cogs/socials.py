import asyncio
import html
import json
import re
import time
from datetime import datetime, timezone
from urllib.parse import quote

import aiohttp
import discord

import style
import ui
from discord.ext import commands

import profile_card
from roblox import num

m = None

BROWSER = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/128.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}
CACHE_SECONDS = 600
_cache = {}
_blocked = {}


class NotFound(Exception):
    pass


class Unavailable(Exception):
    pass


def clean(platform: str, text: str) -> str:
    t = text.strip().strip("<>").split("?")[0].rstrip("/")
    pats = {
        "tiktok": r"tiktok\.com/@([\w.]+)",
        "instagram": r"instagram\.com/([\w.]+)",
        "twitch": r"twitch\.tv/(\w+)",
        "youtube": r"youtube\.com/((?:@|channel/|c/|user/)[\w.\-]+)",
        "mourn": r"mourn\.bio/([\w.\-]+)",
        "x": r"(?:x|twitter)\.com/(\w+)",
        "steam": r"steamcommunity\.com/((?:id|profiles)/[\w.\-]+)",
    }
    mt = re.search(pats[platform], t, re.I)
    if mt:
        t = mt.group(1)
    if platform == "youtube":
        if re.fullmatch(r"UC[\w-]{22}", t):
            return "channel/" + t
        if t.startswith(("channel/", "c/", "user/", "@")):
            return t
        return "@" + t.lstrip("@")
    if platform == "steam":
        if t.startswith(("id/", "profiles/")):
            return t
        t = t.lstrip("@")
        if re.fullmatch(r"7656\d{13}", t):
            return "profiles/" + t
        if not re.fullmatch(r"[\w.\-]{2,32}", t):
            raise NotFound()
        return "id/" + t
    t = t.lstrip("@")
    ok = {"x": r"\w{1,15}", "tiktok": r"[\w.]{2,24}", "instagram": r"[\w.]{1,30}", "twitch": r"\w{3,25}", "mourn": r"[\w.\-]{1,40}"}[platform]
    if not re.fullmatch(ok, t):
        raise NotFound()
    return t


def iso_ts(s):
    if not s:
        return None
    try:
        s = s.replace("Z", "+00:00")
        if "." in s:
            a, b = s.split(".", 1)
            frac, _, tz = b.partition("+")
            s = f"{a}.{(frac + '000000')[:6]}+{tz or '00:00'}"
        return int(datetime.fromisoformat(s).timestamp())
    except ValueError:
        return None


def ago(ts):
    if not ts:
        return None
    secs = time.time() - ts
    for size, unit in ((31536000, "y"), (2592000, "mo"), (86400, "d"), (3600, "h"), (60, "m")):
        if secs >= size:
            return f"{int(secs // size)}{unit} ago"
    return "just now"


def month(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%b %Y").lower() if ts else "?"


def parse_count(text):
    if text is None:
        return None
    t = str(text).strip().replace(",", "").upper()
    mt = re.match(r"([\d.]+)\s*([KMB]?)", t)
    if not mt:
        return None
    try:
        return int(float(mt.group(1)) * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}[mt.group(2)])
    except ValueError:
        return None


async def fetch(s, url, *, headers=None, as_json=False, method="GET", body=None):
    try:
        async with s.request(method, url, headers={**BROWSER, **(headers or {})}, json=body) as r:
            if r.status == 404:
                raise NotFound()
            if r.status in (401, 403, 429) or r.status >= 500:
                raise Unavailable(f"{url.split('/')[2]} answered {r.status}")
            if as_json:
                return await r.json(content_type=None)
            return await r.text()
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
        raise Unavailable(f"{url.split('/')[2]}: {e!r}")


IMAGE_HEADERS = {"Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8"}
NOT_IMAGES = (".mp4", ".webm", ".mov", ".m4v", ".mkv", ".mp3", ".wav", ".ogg")


def looks_like_image(data: bytes) -> bool:
    return data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n" or data[:4] == b"GIF8" or \
        (data[:4] == b"RIFF" and data[8:12] == b"WEBP") or data[:2] == b"BM" or data[4:12] in (b"ftypavif", b"ftypheic")


try:
    from curl_cffi.requests import AsyncSession as _ChromeSession
except Exception:
    _ChromeSession = None
_install_tried = False


def _try_install_chrome_client():
    global _install_tried
    if _ChromeSession is not None or _install_tried:
        return
    _install_tried = True

    def run():
        import subprocess
        import sys
        exe = sys.executable
        if exe.lower().endswith("pythonw.exe"):
            exe = exe[:-11] + "python.exe"
        try:
            r = subprocess.run([exe, "-m", "pip", "install", "-q", "curl_cffi"], capture_output=True, text=True, timeout=300,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            print("socials: installed curl_cffi, press reload to use it" if r.returncode == 0
                  else f"socials: couldn't install curl_cffi: {(r.stderr or r.stdout)[-300:]}")
        except Exception as e:
            print(f"socials: couldn't install curl_cffi: {e!r}")
    import threading
    threading.Thread(target=run, daemon=True).start()


async def http_get(s, url, headers=None, timeout=6):
    h = {**BROWSER, **(headers or {})}
    chrome_err = None
    if _ChromeSession is not None:
        ch = {k: v for k, v in h.items() if k != "User-Agent"}
        try:
            async with _ChromeSession(impersonate="chrome", timeout=timeout) as cs:
                r = await cs.get(url, headers=ch, allow_redirects=True)
                return r.status_code, r.headers.get("content-type") or "", r.content
        except Exception as e:
            chrome_err = f"{e!r}"[:200]
    try:
        async with s.get(url, headers=h, timeout=aiohttp.ClientTimeout(total=timeout, connect=min(4, timeout))) as r:
            return r.status, r.headers.get("Content-Type") or "", await r.content.read(8_000_001)
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
        raise Unavailable(f"{url.split('/')[2]}: {e!r}" + (f" // chrome client: {chrome_err}" if chrome_err else ""))


async def grab(s, url, referer=None, tries=2):
    if not url or not url.startswith(("http://", "https://")):
        return None
    if url.split("?")[0].lower().endswith(NOT_IMAGES):
        return None
    headers = dict(IMAGE_HEADERS)
    if referer:
        headers["Referer"] = referer
    why = "?"
    for attempt in range(tries):
        try:
            status, ctype, data = await http_get(s, url, headers, timeout=6)
            if status == 200:
                if ctype.startswith(("video/", "audio/")):
                    return None
                if len(data) > 8_000_000:
                    why = "too big"
                    break
                if looks_like_image(data):
                    return data
                why = f"not a picture ({ctype or 'no type'}, starts {data[:16]!r})"
                break
            why = f"answered {status}"
            if status in (404, 410):
                break
        except Unavailable as e:
            why = str(e)
        if attempt + 1 < tries:
            await asyncio.sleep(0.6)
    print(f"picture failed: {url[:120]} // {why}")
    return None


def base(platform, handle, url):
    return {"platform": platform, "handle": handle, "display": handle, "bio": "", "avatar": None,
            "tags": [], "tiles": [], "details": [], "url": url, "buttons": []}


async def tiktok(s, handle):
    page = await fetch(s, f"https://www.tiktok.com/@{handle}")
    mt = re.search(r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>', page, re.S)
    if not mt:
        raise Unavailable("tiktok page had no profile data (probably a captcha)")
    data = json.loads(mt.group(1))
    detail = data.get("__DEFAULT_SCOPE__", {}).get("webapp.user-detail", {})
    info = detail.get("userInfo") or {}
    user = info.get("user") or {}
    if not user.get("uniqueId"):
        if detail.get("statusCode") in (10202, 10221, 10223):
            raise NotFound()
        raise Unavailable(f"tiktok status {detail.get('statusCode')}")
    st = info.get("statsV2") or info.get("stats") or {}
    p = base("tiktok", user["uniqueId"], f"https://www.tiktok.com/@{user['uniqueId']}")
    p.update(display=user.get("nickname") or user["uniqueId"], bio=user.get("signature") or "",
             avatar=user.get("avatarLarger") or user.get("avatarMedium"))
    if user.get("verified"):
        p["tags"].append("verified")
    if user.get("privateAccount"):
        p["tags"].append("private")
    p["tiles"] = [(num(parse_count(st.get("followerCount"))), "followers"),
                  (num(parse_count(st.get("followingCount"))), "following"),
                  (num(parse_count(st.get("heartCount") or st.get("heart"))), "likes"),
                  (num(parse_count(st.get("videoCount"))), "videos"),
                  (num(parse_count(st.get("friendCount"))), "friends")]
    created = user.get("createTime")
    if created:
        p["tiles"].append((month(int(created)), "joined", None, ago(int(created))))
    link = (user.get("bioLink") or {}).get("link")
    if link:
        p["details"].append(("link", link))
        p["buttons"].append(("bio link", link if link.startswith("http") else "https://" + link))
    if user.get("region"):
        p["details"].append(("region", user["region"]))
    return p


IG_HEADERS = {"x-ig-app-id": "936619743392459", "Accept": "*/*",
              "Referer": "https://www.instagram.com/", "X-Requested-With": "XMLHttpRequest"}


async def instagram(s, handle):
    try:
        data = await fetch(s, f"https://i.instagram.com/api/v1/users/web_profile_info/?username={handle}",
                           headers=IG_HEADERS, as_json=True)
        user = (data.get("data") or {}).get("user")
        if user is None and isinstance(data, dict) and data.get("status") == "ok":
            raise NotFound()
        if not user:
            raise Unavailable("instagram gave no user")
    except Unavailable:
        return await instagram_page(s, handle)
    p = base("instagram", user.get("username") or handle, f"https://www.instagram.com/{user.get('username') or handle}/")
    p.update(display=user.get("full_name") or p["handle"], bio=user.get("biography") or "",
             avatar=user.get("profile_pic_url_hd") or user.get("profile_pic_url"))
    if user.get("is_verified"):
        p["tags"].append("verified")
    if user.get("is_private"):
        p["tags"].append("private")
    if user.get("is_business_account") or user.get("is_professional_account"):
        p["tags"].append("business" if user.get("is_business_account") else "creator")
    cnt = lambda k: (user.get(k) or {}).get("count")
    p["tiles"] = [(num(cnt("edge_followed_by")), "followers"),
                  (num(cnt("edge_follow")), "following"),
                  (num(cnt("edge_owner_to_timeline_media")), "posts")]
    if user.get("category_name"):
        p["details"].append(("category", user["category_name"]))
    link = user.get("external_url")
    if link:
        p["details"].append(("link", link))
        p["buttons"].append(("bio link", link))
    return p


async def instagram_page(s, handle):
    page = await fetch(s, f"https://www.instagram.com/{handle}/")
    desc = re.search(r'<meta (?:property|name)="og:description" content="([^"]*)"', page)
    if not desc:
        if "Page Not Found" in page or "isn't available" in page:
            raise NotFound()
        raise Unavailable("instagram page had no preview (login wall)")
    d = html.unescape(desc.group(1))
    def grab_n(word):
        mt = re.search(r"([\d.,]+[KMB]?)\s+" + word, d, re.I)
        return parse_count(mt.group(1)) if mt else None
    name = re.search(r"from (.+?) \(@", d)
    img = re.search(r'<meta property="og:image" content="([^"]*)"', page)
    p = base("instagram", handle, f"https://www.instagram.com/{handle}/")
    p.update(display=html.unescape(name.group(1)) if name else handle, avatar=html.unescape(img.group(1)) if img else None)
    p["tiles"] = [(num(grab_n("Followers")), "followers"), (num(grab_n("Following")), "following"),
                  (num(grab_n("Posts")), "posts")]
    return p


GQL_QUERY = """query($login: String!) { user(login: $login) {
  login displayName description createdAt profileImageURL(width: 300) bannerImageURL offlineImageURL
  roles { isPartner isAffiliate }
  followers { totalCount }
  stream { title viewersCount createdAt game { displayName } }
  lastBroadcast { startedAt title game { displayName } }
} }"""


def _live_for(started):
    a = ago(iso_ts(started)) if started else None
    if not a:
        return None
    return "just now" if a == "just now" else "for " + a.replace(" ago", "")


async def twitch(s, handle):
    try:
        return await twitch_gql(s, handle)
    except Unavailable:
        return await twitch_decapi(s, handle)


async def twitch_gql(s, handle):
    data = await fetch(s, "https://gql.twitch.tv/gql", method="POST", as_json=True,
                       headers={"Client-Id": "kimne78kx3ncx6brgo4mv6wki5h1ko"},
                       body={"query": GQL_QUERY, "variables": {"login": handle.lower()}})
    if not isinstance(data, dict) or data.get("errors") and not (data.get("data") or {}).get("user"):
        raise Unavailable(f"twitch gql: {str(data)[:120]}")
    u = (data.get("data") or {}).get("user")
    if u is None:
        raise NotFound()
    p = base("twitch", u["login"], f"https://www.twitch.tv/{u['login']}")
    p.update(display=u.get("displayName") or u["login"], bio=u.get("description") or "", avatar=u.get("profileImageURL"))
    p["background"] = u.get("bannerImageURL") or u.get("offlineImageURL") or None
    roles = u.get("roles") or {}
    stream = u.get("stream")
    if stream:
        p["tags"].append("live")
    if roles.get("isPartner"):
        p["tags"].append("partner")
    elif roles.get("isAffiliate"):
        p["tags"].append("affiliate")
    created = iso_ts(u.get("createdAt"))
    if stream:
        game = (stream.get("game") or {}).get("displayName")
        status = ("live", "status", (237, 66, 69), game)
        p["tiles"] = [(num((u.get("followers") or {}).get("totalCount")), "followers"), status,
                      (num(stream.get("viewersCount")), "watching", None, _live_for(stream.get("createdAt")))]
        if stream.get("title"):
            p["details"].append(("stream", stream["title"]))
        if created:
            p["details"].append(("joined", f"{month(created)} // {ago(created)}"))
    else:
        last = u.get("lastBroadcast") or {}
        lts = iso_ts(last.get("startedAt"))
        p["tiles"] = [(num((u.get("followers") or {}).get("totalCount")), "followers"),
                      ("offline", "status", (110, 114, 122), f"live {ago(lts)}" if lts else None),
                      (month(created), "joined", None, ago(created))]
        if last.get("title"):
            game = (last.get("game") or {}).get("displayName")
            p["details"].append(("last stream", last["title"] + (f" // {game}" if game else "")))
    return p


async def twitch_decapi(s, handle):
    async def t(path):
        try:
            return (await fetch(s, f"https://decapi.me/twitch/{path}/{handle}")).strip()
        except NotFound:
            return ""
    avatar, follows, uptime, game = await asyncio.gather(t("avatar"), t("followcount"), t("uptime"), t("game"))
    if "not found" in avatar.lower() or "not found" in follows.lower():
        raise NotFound()
    p = base("twitch", handle.lower(), f"https://www.twitch.tv/{handle.lower()}")
    p["avatar"] = avatar if avatar.startswith("http") else None
    live = uptime and "offline" not in uptime.lower() and "error" not in uptime.lower()
    if live:
        p["tags"].append("live")
    p["tiles"] = [(num(parse_count(follows)), "followers"),
                  ("live" if live else "offline", "status", (237, 66, 69) if live else (110, 114, 122), game if live else None)]
    return p


YT_HEADERS = {"Cookie": "SOCS=CAI; CONSENT=YES+cb"}


async def youtube(s, path):
    page = await fetch(s, f"https://www.youtube.com/{path}", headers=YT_HEADERS)
    cid = re.search(r'"externalId":"(UC[\w-]{22})"', page)
    if not cid:
        if "consent.youtube.com" in page or "before you continue" in page.lower():
            raise Unavailable("youtube consent page")
        raise NotFound()
    cid = cid.group(1)
    def field(name):
        mt = re.search(r'"channelMetadataRenderer":\{[^{}]*?"' + name + r'":"((?:[^"\\]|\\.)*)"', page)
        if not mt:
            return ""
        try:
            return json.loads('"' + mt.group(1) + '"')
        except ValueError:
            return mt.group(1)
    title = field("title")
    desc = field("description")
    vanity = re.search(r'"vanityChannelUrl":"https?://www\.youtube\.com/(@[^"]+)"', page)
    handle = vanity.group(1)[1:] if vanity else (path[1:] if path.startswith("@") else cid)
    avatar = re.search(r'"avatar":\{"thumbnails":\[\{"url":"([^"]+)"', page)
    subs = re.search(r'"(?:content|simpleText|label)":"([\d.,]+[KMB]?) subscribers?"', page)
    vids = re.search(r'"(?:content|text)":"([\d.,]+[KMB]?) videos?"', page)
    p = base("youtube", handle, f"https://www.youtube.com/channel/{cid}")
    p.update(display=title or handle, bio=desc, avatar=avatar.group(1).replace("\\u0026", "&") if avatar else None)
    if p["avatar"] and p["avatar"].startswith("//"):
        p["avatar"] = "https:" + p["avatar"]
    if "BADGE_STYLE_TYPE_VERIFIED" in page[:400000] or '"CHECK_CIRCLE_FILLED"' in page[:400000]:
        p["tags"].append("verified")
    p["tiles"] = [(num(parse_count(subs.group(1))) if subs else "hidden", "subscribers"),
                  (num(parse_count(vids.group(1))) if vids else "?", "videos")]
    try:
        feed = await fetch(s, f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}")
        entry = re.search(r"<entry>.*?<yt:videoId>([^<]+)</yt:videoId>.*?<title>([^<]*)</title>.*?<published>([^<]+)</published>", feed, re.S)
        if entry:
            vid, vtitle, pub = entry.groups()
            pts = iso_ts(pub)
            p["tiles"].append((ago(pts) or "?", "last upload"))
            p["details"].append(("latest", html.unescape(vtitle)))
            p["buttons"].append(("latest video", f"https://www.youtube.com/watch?v={vid}"))
    except (NotFound, Unavailable):
        pass
    return p


MOURN_SOCIALS = {"discord": "discord", "telegram": "telegram", "tiktok": "tiktok", "instagram": "instagram",
                 "youtube": "youtube", "twitter": "x", "x": "x", "twitch": "twitch", "github": "github",
                 "spotify": "spotify", "soundcloud": "soundcloud", "roblox": "roblox", "snapchat": "snapchat",
                 "steam": "steam", "reddit": "reddit", "kick": "kick", "cashapp": "cash app", "paypal": "paypal"}


MOURN_HEADERS = {"Accept": "application/json, text/plain, */*", "Referer": "https://mourn.bio/", "Origin": "https://mourn.bio"}


_mourn_lb = {}


async def mourn_api(s, handle):
    last = None
    for attempt in range(3):
        try:
            status, _, body = await http_get(s, f"https://mourn.bio/api/v1/profiles/{quote(handle)}", MOURN_HEADERS, timeout=7)
            if status == 404:
                raise NotFound()
            if status == 200:
                return json.loads(body)
            last = Unavailable(f"mourn.bio answered {status}: {body[:120]!r}")
            if status == 429:
                raise last
        except (Unavailable, ValueError) as e:
            if isinstance(e, Unavailable) and "429" in str(e):
                raise
            last = e if isinstance(e, Unavailable) else Unavailable(f"mourn.bio sent bad json: {e!r}")
        print(f"mourn api try {attempt + 1} for {handle}: {last}")
        await asyncio.sleep(0.8 * (attempt + 1))
    raise last


async def mourn_leaderboard(s, sort="referrals"):
    hit = _mourn_lb.setdefault(sort, [0, {}])
    if time.time() - hit[0] < 600 and hit[1]:
        return hit[1]
    try:
        status, _, body = await http_get(s, f"https://mourn.bio/api/v1/public/leaderboard?limit=100&sort={sort}",
                                         MOURN_HEADERS, timeout=5)
        if status == 200:
            lb = json.loads(body)
            rows = {str(x.get("username", "")).lower(): x for x in (lb or {}).get("data") or [] if isinstance(x, dict)}
            if rows:
                hit[:] = [time.time(), rows]
        else:
            print(f"mourn {sort} leaderboard answered {status}")
    except (Unavailable, ValueError, AttributeError, TypeError) as e:
        print(f"mourn {sort} leaderboard failed: {e}")
    return hit[1]


async def mourn(s, handle):
    _try_install_chrome_client()
    started = time.time()
    user = prof = None
    lb_task = asyncio.ensure_future(asyncio.gather(
        mourn_leaderboard(s, "referrals"), mourn_leaderboard(s, "contribution")))
    try:
        try:
            r = await mourn_api(s, handle)
            if isinstance(r, dict) and r.get("success") and r.get("data"):
                user, prof = r["data"].get("user"), r["data"].get("profile")
            elif isinstance(r, dict) and r.get("success") is False:
                raise NotFound()
            else:
                print(f"mourn api gave something odd for {handle}: {str(r)[:200]}")
        except Unavailable as e:
            print(f"mourn api failed for {handle}: {e} // trying the page instead")
        if not user or not prof:
            status, _, body = await http_get(s, f"https://mourn.bio/{quote(handle)}",
                                             {"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}, timeout=8)
            if status == 404:
                raise NotFound()
            if status != 200:
                raise Unavailable(f"mourn.bio page answered {status}")
            page = body.decode("utf-8", "replace")
            mt = re.search(r"window\.__INITIAL_STATE__\s*=\s*(\{.*?\});\s*(?:document\.currentScript|</script>)", page, re.S)
            if not mt:
                print(f"mourn page for {handle} had no profile data. start of page: {page[:300]!r}")
                raise Unavailable("mourn page had no profile data (probably a cloudflare check)")
            pub = json.loads(mt.group(1)).get("publicProfile") or {}
            user, prof = pub.get("profileUser"), pub.get("profile")
            if pub.get("notFound") or not user or not prof:
                raise NotFound()
        pic = prof.get("profilePicture") if prof.get("showProfilePicture", True) is not False else None
        av_task = asyncio.ensure_future(grab(s, pic, referer="https://mourn.bio/")) if pic else None
        bg = prof.get("backgroundImage") or prof.get("backgroundGif")
        bg = bg if isinstance(bg, str) and bg.startswith("http") else None
        bg_task = asyncio.ensure_future(grab(s, bg, referer="https://mourn.bio/")) if bg else None
        rows, gave = await lb_task
    except BaseException:
        lb_task.cancel()
        raise
    row = rows.get((user.get("username") or handle).lower())
    if row:
        user["referralCount"] = row.get("referrals", user.get("referralCount"))
        prof["reputation"] = row.get("reputation", prof.get("reputation"))
    name = user.get("username") or handle
    p = base("mourn", name, f"https://mourn.bio/{name}")
    p.update(display=prof.get("displayName") or name, bio=prof.get("bio") or "", avatar=pic)
    key = name.lower()
    try:
        amount = max(float((gave.get(key) or {}).get("contribution") or 0), float((row or {}).get("contribution") or 0))
    except (TypeError, ValueError):
        amount = 0
    if amount > 0:
        p["tags"].append("donator")
    if user.get("emailVerified"):
        p["tags"].append("verified")
    joined = iso_ts(user.get("createdAt"))
    p["tiles"] = [(num(prof.get("views")), "views"),
                  (num(prof.get("reputation")), "reputation"),
                  (num(user.get("referralCount")), "referrals")]
    if joined:
        p["details"].append(("joined", f"{month(joined)} // {ago(joined)}"))
    links = {k: v for k, v in (prof.get("socialLinks") or {}).items() if isinstance(v, str) and v.strip()}
    if links:
        p["details"].append(("links", " // ".join(MOURN_SOCIALS.get(k.lower(), k.lower()) for k in links)))
    for k, v in list(links.items())[:3]:
        url = v if v.startswith("http") else "https://" + v.lstrip("/")
        p["buttons"].append((MOURN_SOCIALS.get(k.lower(), k.lower()), url))
    if prof.get("seoTitle") and prof.get("seoTitle") != name:
        p["details"].append(("title", prof["seoTitle"]))
    p["background"] = bg
    p["avatar_bytes"] = await av_task if av_task else None
    p["background_bytes"] = await bg_task if bg_task else None
    print(f"mourn {name}: {time.time() - started:.1f}s // picture {'ok' if p['avatar_bytes'] else ('hidden' if not pic else 'failed')}"
          f" // client {'chrome' if _ChromeSession else 'aiohttp'}")
    return p


MOURN_RANKS = {"staff": "mourn_staff"}


def mourn_ranks() -> dict:
    return m.store.data.setdefault("mourn_ranks", {})


async def x_profile(s, handle):
    data = None
    for url in (f"https://api.fxtwitter.com/2/profile/{handle}", f"https://api.fxtwitter.com/{handle}"):
        for attempt in range(2):
            try:
                d = await fetch(s, url, as_json=True, headers={"Accept": "application/json"})
            except NotFound:
                d = None
            if isinstance(d, dict) and d.get("user"):
                data = d
                break
            await asyncio.sleep(0.6)
        if data:
            break
    if not data:
        raise NotFound()
    u = data["user"]
    name = u.get("screen_name") or handle
    p = base("x", name, f"https://x.com/{name}")
    av = (u.get("avatar_url") or "").replace("_normal.", "_400x400.")
    p.update(display=u.get("name") or name, bio=u.get("description") or "", avatar=av or None)
    if u.get("banner_url"):
        p["background"] = u["banner_url"].rstrip("/") + "/1500x500"
    ver = u.get("verification") or {}
    if ver.get("verified"):
        p["tags"].append("verified")
        kind = (ver.get("type") or "").lower()
        if kind in ("business", "organization"):
            p["verified_color"] = (226, 178, 56)
        elif kind == "government":
            p["verified_color"] = (130, 136, 150)
    if u.get("protected"):
        p["tags"].append("private")
    joined = None
    try:
        joined = int(datetime.strptime(u.get("joined", ""), "%a %b %d %H:%M:%S %z %Y").timestamp())
    except ValueError:
        pass
    p["tiles"] = [(num(u.get("followers")), "followers"), (num(u.get("following")), "following"),
                  (num(u.get("statuses") or u.get("tweets")), "posts"), (num(u.get("likes")), "likes")]
    if joined:
        p["tiles"].append((month(joined), "joined", None, ago(joined)))
    if u.get("location"):
        p["details"].append(("location", u["location"]))
    site = (u.get("website") or {}) if isinstance(u.get("website"), dict) else {}
    if site.get("url"):
        p["details"].append(("website", site.get("display_url") or site["url"]))
        p["buttons"].append(("website", site["url"]))
    return p


STEAM_STATE = {"online": ("online", (102, 192, 244)), "in-game": ("in game", (144, 186, 60)), "offline": ("offline", (110, 114, 122))}


async def steam(s, path):
    base_url = f"https://steamcommunity.com/{path}"
    xml = await fetch(s, base_url + "/?xml=1")
    if "<error>" in xml or "<profile>" not in xml:
        raise NotFound()

    def x(tag):
        mt = re.search(rf"<{tag}>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</{tag}>", xml, re.S)
        return html.unescape(mt.group(1).strip()) if mt else ""
    sid, name = x("steamID64"), x("steamID") or path.split("/")[-1]
    custom = x("customURL")
    p = base("steam", custom or sid, f"https://steamcommunity.com/{'id/' + custom if custom else 'profiles/' + sid}")
    p.update(display=name, bio=re.sub(r"[ \t]+", " ", re.sub(r"<[^>]+>", "", re.sub(r"<br\s*/?>", "\n", x("summary")))).strip(), avatar=x("avatarFull") or None)
    p["handle_text"] = f"@{custom.lower()}" if custom else f"id {sid}"
    private = x("privacyState") != "public"
    page = ""
    if not private:
        try:
            page = await fetch(s, base_url + "/")
        except (NotFound, Unavailable):
            page = ""

    def grab_n(label):
        mt = re.search(rf">{label}</span>(?:&nbsp;|\s)*<span class=\"profile_count_link_total\">\s*([\d,]+)", page)
        return int(mt.group(1).replace(",", "")) if mt else None
    level = re.search(r'friendPlayerLevelNum">(\d+)<', page)
    state = x("onlineState")
    label, dot = STEAM_STATE.get(state, ("offline", (110, 114, 122)))
    game = x("inGameInfo") and re.search(r"<gameName><!\[CDATA\[(.*?)\]\]>", xml)
    playing = game.group(1) if game else None
    if private:
        p["tags"].append("private")
    if x("vacBanned") == "1":
        p["tags"].append("vac banned")
    if state == "in-game":
        p["tags"].append("in game")
    tiles = [(level.group(1) if level else "?", "level"), (num(grab_n("Games")) if grab_n("Games") is not None else "hidden", "games"),
             (num(grab_n("Badges")) if grab_n("Badges") is not None else "hidden", "badges"),
             (label, "status", dot, playing[:24] if playing else None)]
    since = x("memberSince")
    joined = None
    try:
        joined = int(datetime.strptime(since, "%B %d, %Y").replace(tzinfo=timezone.utc).timestamp())
    except ValueError:
        pass
    if joined:
        tiles.append((month(joined), "joined", None, ago(joined)))
    friends = grab_n("Friends")
    if friends is not None and len(tiles) < 6:
        tiles.append((num(friends), "friends"))
    p["tiles"] = tiles
    if x("location"):
        p["details"].append(("location", x("location")))
    if x("realname"):
        p["details"].append(("real name", x("realname")))
    p["details"].append(("steam id", sid))
    bg = re.search(r'class="profile_animated_background">\s*<video[^>]*poster="([^"]+)"', page) or \
        re.search(r"background-image: url\( '(https://[^']+\.(?:jpg|png|jpeg))' \)", page)
    p["background"] = bg.group(1) if bg else None
    return p


FETCHERS = {"tiktok": tiktok, "instagram": instagram, "twitch": twitch, "youtube": youtube, "mourn": mourn,
            "x": x_profile, "steam": steam}


async def lookup(platform, raw):
    handle = clean(platform, raw)
    key = (platform, handle.lower())
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    if time.time() < _blocked.get(platform, 0):
        raise Unavailable("backing off")
    timeout = aiohttp.ClientTimeout(total=20, connect=6)
    async with aiohttp.ClientSession(timeout=timeout) as s:
        try:
            p = await FETCHERS[platform](s, handle)
        except Unavailable as e:
            if "429" in str(e):
                _blocked[platform] = time.time() + 60
            raise
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise Unavailable(f"couldn't read {platform}: {e!r}")
        if "avatar_bytes" not in p or "background_bytes" not in p:
            p["avatar_bytes"], p["background_bytes"] = await asyncio.gather(
                grab(s, p.get("avatar")), grab(s, p.get("background")))
    _cache[key] = (time.time(), p)
    if len(_cache) > 300:
        for k, _ in sorted(_cache.items(), key=lambda kv: kv[1][0])[:150]:
            _cache.pop(k, None)
    return p


def link_buttons(p) -> list:
    out = [ui.link("open profile", p["url"], "user")]
    for label, url in p["buttons"][:3]:
        if url and url.startswith(("http://", "https://")) and len(url) <= 512:
            out.append(ui.link(label, url))
    return out


class Links(discord.ui.LayoutView):
    def __init__(self, p, card=None):
        super().__init__(timeout=None)
        if card is not None:
            for item in list(card.children):
                card.remove_item(item)
                self.add_item(item)
        self.add_item(discord.ui.ActionRow(*link_buttons(p)[:5]))


def text_card(p):
    lines = [f"**{discord.utils.escape_markdown(p['display'])}**"]
    if p["tags"]:
        lines.append("-# " + " // ".join(p["tags"]))
    rows = [(t[1], str(t[0]) + (f" // {t[3]}" if len(t) > 3 and t[3] else "")) for t in p["tiles"]]
    rows += [(lab, str(val)[:1000]) for lab, val in p["details"]]
    return ui.card(f"{p['platform']} // {p['handle']}", "\n".join(lines), rows, thumb=p["avatar"],
                   accent=style.ACCENT)


def bio_text(p):
    bio = (p.get("bio") or "").strip()
    if not bio:
        return "-# no bio"
    bio = discord.utils.escape_mentions(bio)
    if len(bio) > 400:
        bio = bio[:397].rstrip() + "…"
    return ">>> " + bio


async def send_profile(cog, ctx, platform, raw):
    if not raw.strip():
        return await m.err(ctx, f"give a {platform} name or profile link.", title=platform,
                           usage=f"{m.PREFIX}{platform} <name>")
    try:
        async with ctx.typing():
            p = await lookup(platform, raw)
            p.pop("ring_image", None)
            if platform == "mourn":
                rk = mourn_ranks().get(p["handle"].lower())
                if rk and rk.get("rank") in MOURN_RANKS:
                    p["ring_image"] = MOURN_RANKS[rk["rank"]]
            buf = None
            if profile_card.Image is not None:
                try:
                    buf = await cog.bot.loop.run_in_executor(None, profile_card.render, p, p.get("avatar_bytes"), p.get("background_bytes"))
                except Exception as ex:
                    print(f"{platform} card picture failed: {ex!r}")
    except NotFound:
        return await m.err(ctx, f"no {platform} account called `{raw.strip()[:40]}`.", title=platform)
    except Unavailable as ex:
        print(f"{platform} lookup failed: {ex}")
        return await m.err(ctx, f"{platform} isn't answering right now. try again in a minute.", title=platform)
    if buf:
        view = ui.picture_panel(f"{platform} // {p['handle']}", f"attachment://{platform}.png", bio_text(p),
                                accent=style.ACCENT, buttons=link_buttons(p))
        kw = {"file": discord.File(buf, filename=f"{platform}.png")}
    else:
        view, kw = Links(p, text_card(p)), {}
    try:
        await ctx.reply(view=view, mention_author=False, **kw)
    except discord.HTTPException:
        if buf:
            buf.seek(0)
            kw["file"] = discord.File(buf, filename=f"{platform}.png")
        await m.safe_send(ctx, view=view, **kw)


class Socials(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        self.bot = bot_module.bot

    @commands.command(name="tiktok", aliases=["tt"])
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def tiktok_cmd(self, ctx, *, user: str = ""):
        await send_profile(self, ctx, "tiktok", user)

    @commands.command(name="instagram", aliases=["ig", "insta"])
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def instagram_cmd(self, ctx, *, user: str = ""):
        await send_profile(self, ctx, "instagram", user)

    @commands.command(name="twitch", aliases=["ttv"])
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def twitch_cmd(self, ctx, *, user: str = ""):
        await send_profile(self, ctx, "twitch", user)

    @commands.command(name="x", aliases=["twitter", "tw"])
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def x_cmd(self, ctx, *, user: str = ""):
        await send_profile(self, ctx, "x", user)

    @commands.command(name="steam")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def steam_cmd(self, ctx, *, user: str = ""):
        await send_profile(self, ctx, "steam", user)

    @commands.group(name="mourn", aliases=["mournbio"], invoke_without_command=True, case_insensitive=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def mourn_cmd(self, ctx, *, user: str = ""):
        await send_profile(self, ctx, "mourn", user)

    @mourn_cmd.command(name="rank", aliases=["setrank"])
    @commands.has_permissions(administrator=True)
    async def mourn_rank(self, ctx, *, args: str = ""):
        parts = args.split()
        usage = f"{m.PREFIX}mourn rank <user> {' / '.join(MOURN_RANKS)} / none"
        if len(parts) < 2 or parts[-1].lower() not in (*MOURN_RANKS, "none", "remove", "off"):
            return await m.err(ctx, "give a mourn.bio user and a rank.", title="mourn rank", usage=usage)
        rank = parts[-1].lower()
        try:
            handle = clean("mourn", " ".join(parts[:-1]))
        except NotFound:
            return await m.err(ctx, "that isn't a mourn.bio name.", title="mourn rank", usage=usage)
        name = handle
        try:
            async with ctx.typing():
                name = (await lookup("mourn", handle))["handle"]
        except NotFound:
            return await m.err(ctx, f"no mourn.bio account called `{handle[:40]}`.", title="mourn rank")
        except Unavailable:
            pass
        r = mourn_ranks()
        if rank in ("none", "remove", "off"):
            if r.pop(name.lower(), None) is None:
                return await m.err(ctx, f"`@{name}` doesn't have a rank.", title="mourn rank")
            m.store.save()
            return await m.ok(ctx, f"removed the rank from `@{name}`.", title="mourn rank")
        r[name.lower()] = {"rank": rank, "name": name, "by": ctx.author.id}
        m.store.save()
        await m.ok(ctx, f"`@{name}` is now **{rank}** // their card on `{m.PREFIX}mourn {name}` has the {rank} ring.",
                   title="mourn rank")

    @mourn_cmd.command(name="ranks")
    async def mourn_ranks_cmd(self, ctx):
        r = mourn_ranks()
        if not r:
            return await m.err(ctx, f"nobody has a rank yet. `{m.PREFIX}mourn rank <user> staff`", title="mourn ranks")
        lines = [f"`@{v['name']}` // {v['rank']}" for v in sorted(r.values(), key=lambda v: (v["rank"], v["name"].lower()))]
        await m.safe_send(ctx, view=ui.card("mourn ranks", "\n".join(lines)[:4000]))

    @commands.command(name="youtube", aliases=["yt"])
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def youtube_cmd(self, ctx, *, channel: str = ""):
        await send_profile(self, ctx, "youtube", channel)
