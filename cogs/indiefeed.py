import asyncio
import email.utils
import html
import json
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime

import aiohttp
import discord
from discord.ext import commands, tasks

import indie_judge as judge
import style
import ui

m = None

FETCH_EVERY = 45 * 60
KEEP_FOR = 3 * 86400
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) xDLOL-indie-digest/1.0 (discord bot)"

SOURCES = {
    "itch": ("itch.io // in development", True),
    "devlogs": ("itch.io // devlogs", True),
    "reddit": ("reddit", True),
    "indiedb": ("indiedb", True),
}
DEFAULT_SUBS = ["IndieDev", "indiegames", "playmygame", "DestroyMyGame", "IndieGaming"]
DEFAULT_EXCLUDE = ["hiring", "for hire", "commission", "looking for", "rev share", "revshare", "nsfw", "18+", "hentai"]

ITCH_FEEDS = [("https://itch.io/games/newest/in-development.xml", False),
              ("https://itch.io/games/new-and-popular/in-development.xml", True)]
ITCH_DEVLOGS = "https://itch.io/devlogs.xml"
INDIEDB_FEEDS = [("https://rss.indiedb.com/headlines/feed/rss.xml", True),
                 ("https://rss.indiedb.com/news/feed/rss.xml", False)]
ITCH_NEW_DAYS = 14
ITCH_UPDATED_DAYS = 7
PLATFORMS = {"windows", "macos", "linux", "android", "ios", "html5", "web", "other"}

try:
    from curl_cffi.requests import AsyncSession as _ChromeSession
except Exception:
    _ChromeSession = None

_status = {"fetched": 0, "errors": {}, "counts": {}}
_fetch_lock = asyncio.Lock()


def cfg(guild_id: int) -> dict:
    c = m.store.guild(guild_id).setdefault("indie", {})
    c.setdefault("enabled", False)
    c.setdefault("channel", None)
    c.setdefault("time", "18:00")
    c.setdefault("sources", {k: v[1] for k, v in SOURCES.items()})
    for k, v in SOURCES.items():
        c["sources"].setdefault(k, v[1])
    c.setdefault("subreddits", list(DEFAULT_SUBS))
    c.setdefault("include", [])
    c.setdefault("exclude", list(DEFAULT_EXCLUDE))
    c.setdefault("min_upvotes", 25)
    c.setdefault("per_source", 5)
    c.setdefault("last_post", "")
    c.setdefault("last_post_ts", 0)
    c.setdefault("posted", [])
    c.setdefault("roblox_only", True)
    c.setdefault("min_fit", 6)
    c.setdefault("use_ai", True)
    return c


def digests() -> dict:
    return m.store.data.setdefault("indie_digests", {})


def pool() -> dict:
    return m.store.data.setdefault("indie_pool", {})


def clean_sub(name: str) -> str:
    name = re.sub(r"^(https?://)?(www\.|old\.)?reddit\.com/", "", str(name).strip(), flags=re.I)
    name = re.sub(r"^/?r/", "", name, flags=re.I).strip("/ ")
    return name if re.fullmatch(r"[A-Za-z0-9_]{2,21}", name) else ""


def parse_time(text: str) -> str:
    t = str(text).strip().lower().replace(".", ":")
    mt = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", t)
    if not mt:
        raise ValueError("Time must look like 18:00 or 6pm.")
    h, mi, ap = int(mt.group(1)), int(mt.group(2) or 0), mt.group(3)
    if ap:
        if not 1 <= h <= 12:
            raise ValueError("Time must look like 18:00 or 6pm.")
        h = h % 12 + (12 if ap == "pm" else 0)
    if h > 23 or mi > 59:
        raise ValueError("Time must look like 18:00 or 6pm.")
    return f"{h:02d}:{mi:02d}"


async def _get(session: aiohttp.ClientSession, url: str, accept_json=False) -> bytes:
    headers = {"User-Agent": UA, "Accept": "application/json" if accept_json else "application/rss+xml, application/xml, */*"}
    status = None
    try:
        async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=15, connect=6)) as r:
            status = r.status
            if r.status == 200:
                return await r.read()
    except (aiohttp.ClientError, asyncio.TimeoutError) as e:
        status = repr(e)[:80]
    if _ChromeSession is not None:
        try:
            async with _ChromeSession(impersonate="chrome", timeout=15) as cs:
                r = await cs.get(url, allow_redirects=True)
                if r.status_code == 200:
                    return r.content
                status = r.status_code
        except Exception as e:
            status = repr(e)[:80]
    raise RuntimeError(f"{url.split('/')[2]} answered {status}")


def _text(el, tag, default=""):
    x = el.find(tag)
    return (x.text or "").strip() if x is not None and x.text else default


def _ts(date_text: str) -> float:
    try:
        return email.utils.parsedate_to_datetime(date_text).timestamp()
    except Exception:
        return 0.0


def _strip_html(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def _first_img(s: str) -> str:
    mt = re.search(r'<img[^>]+src="([^"]+)"', s or "")
    return html.unescape(mt.group(1)) if mt else ""


def _items(xml_bytes: bytes):
    root = ET.fromstring(xml_bytes)
    return root.iter("item")


def parse_itch(xml_bytes: bytes, popular: bool) -> list:
    out, now = [], time.time()
    for it in _items(xml_bytes):
        link = _text(it, "link")
        if not link:
            continue
        made = _ts(_text(it, "createDate") or _text(it, "pubDate"))
        updated = _ts(_text(it, "updateDate")) or made
        if popular:
            if not updated or now - updated > ITCH_UPDATED_DAYS * 86400:
                continue
        elif made and now - made > ITCH_NEW_DAYS * 86400:
            continue
        full = html.unescape(_text(it, "title"))
        name = html.unescape(_text(it, "plainTitle")) or full.split(" [")[0]
        tags = [t for t in re.findall(r"\[([^\]]+)\]", full[len(name):])]
        price = next((t for t in tags if t.startswith("$") or t.lower() == "free"), "")
        tags = [t for t in tags if t != price and t.lower() not in PLATFORMS][:2]
        desc = _text(it, "description")
        out.append({
            "id": "itch:" + link.rstrip("/"), "src": "itch", "title": name[:120], "url": link,
            "by": link.split("//")[1].split(".itch.io")[0], "tags": tags,
            "price": "free" if price.lower() in ("free", "$0.00") else price,
            "summary": _strip_html(desc)[:140], "image": _text(it, "imageurl") or _first_img(desc),
            "score": None, "rank": 3 if popular else (2 if _strip_html(desc) else 1), "ts": updated if popular else (made or now),
            "updated": bool(popular and made and updated - made > 86400),
        })
    return out


def parse_devlogs(xml_bytes: bytes) -> list:
    out = []
    for it in _items(xml_bytes):
        link = _text(it, "link")
        mt = re.match(r"https://([^.]+)\.itch\.io/([^/]+)/devlog/", link)
        if not mt:
            continue
        desc = _text(it, "description")
        game = mt.group(2).replace("-", " ")
        out.append({
            "id": "devlog:" + link, "src": "devlogs", "title": html.unescape(_text(it, "title"))[:120], "url": link,
            "by": mt.group(1), "game": game, "tags": [], "summary": _strip_html(desc)[:140],
            "image": _first_img(desc), "score": None, "rank": 1 if _first_img(desc) else 0, "ts": _ts(_text(it, "pubDate")),
        })
    return out


def parse_indiedb(xml_bytes: bytes, headline: bool) -> list:
    out = []
    for it in _items(xml_bytes):
        link = _text(it, "link")
        mt = re.search(r"indiedb\.com/(games|mods|engines)/([^/]+)", link)
        if not mt or mt.group(1) != "games":
            continue
        desc = _text(it, "description")
        enc = it.find("enclosure")
        out.append({
            "id": "indiedb:" + link, "src": "indiedb", "title": html.unescape(_text(it, "title"))[:120], "url": link,
            "by": mt.group(2).replace("-", " "), "tags": [], "summary": _strip_html(desc)[:140],
            "image": (enc.get("url") if enc is not None else "") or _first_img(desc),
            "score": None, "rank": 2 if headline else 1, "ts": _ts(_text(it, "pubDate")),
        })
    return out


def parse_reddit_json(raw: bytes) -> list:
    out = []
    for ch in (json.loads(raw).get("data") or {}).get("children") or []:
        d = ch.get("data") or {}
        if d.get("stickied") or d.get("over_18") or not d.get("permalink"):
            continue
        img = ""
        try:
            img = d["preview"]["images"][0]["source"]["url"]
        except (KeyError, IndexError, TypeError):
            if str(d.get("url", "")).split("?")[0].lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp")):
                img = d["url"]
        video = bool(d.get("is_video") or str(d.get("post_hint", "")).endswith("video")
                     or re.search(r"(youtube\.com|youtu\.be|streamable|v\.redd\.it)", str(d.get("url", ""))))
        out.append({
            "flair": d.get("link_flair_text") or "", "video": video, "selftext": (d.get("selftext") or "")[:1500],
            "id": "reddit:" + d.get("id", d["permalink"]), "src": "reddit", "title": html.unescape(d.get("title", ""))[:140],
            "url": "https://www.reddit.com" + d["permalink"], "by": d.get("author", ""), "sub": d.get("subreddit", ""),
            "tags": [d["link_flair_text"]] if d.get("link_flair_text") else [], "summary": "",
            "image": html.unescape(img), "score": int(d.get("score") or 0), "comments": int(d.get("num_comments") or 0),
            "rank": 1, "ts": float(d.get("created_utc") or time.time()),
        })
    return out


def parse_reddit_rss(raw: bytes) -> list:
    out, ns = [], {"a": "http://www.w3.org/2005/Atom"}
    root = ET.fromstring(raw)
    for e in root.findall("a:entry", ns):
        link = e.find("a:link", ns)
        url = link.get("href") if link is not None else ""
        cat = e.find("a:category", ns)
        content = (e.find("a:content", ns).text or "") if e.find("a:content", ns) is not None else ""
        author = e.find("a:author/a:name", ns)
        out.append({
            "id": "reddit:" + (e.findtext("a:id", "", ns) or url).replace("t3_", ""), "src": "reddit",
            "title": html.unescape(e.findtext("a:title", "", ns))[:140], "url": url,
            "by": (author.text or "").replace("/u/", "") if author is not None else "",
            "sub": cat.get("term") if cat is not None else "", "tags": [], "summary": "",
            "image": _first_img(html.unescape(content)), "score": None, "comments": 0, "rank": 1,
            "ts": time.time(),
        })
    return out


def wanted_subs() -> list:
    subs = []
    for g in m.bot.guilds:
        c = m.store.guild(g.id).get("indie") or {}
        if c.get("sources", {}).get("reddit", True):
            for s in c.get("subreddits") or DEFAULT_SUBS:
                if s and s.lower() not in [x.lower() for x in subs]:
                    subs.append(s)
    return subs[:40] or list(DEFAULT_SUBS)


async def fetch_all(force=False) -> dict:
    async with _fetch_lock:
        if not force and time.time() - _status["fetched"] < 120:
            return _status["counts"]
        found, errors = {}, {}
        jobs = []
        async with aiohttp.ClientSession() as s:
            async def run(key, coro):
                try:
                    items = await coro
                    found.setdefault(key, []).extend(items)
                except Exception as e:
                    errors[key] = str(e)[:160]

            for url, popular in ITCH_FEEDS:
                jobs.append(run("itch", _parse_after(_get(s, url), parse_itch, popular)))
            jobs.append(run("devlogs", _parse_after(_get(s, ITCH_DEVLOGS), parse_devlogs)))
            for url, headline in INDIEDB_FEEDS:
                jobs.append(run("indiedb", _parse_after(_get(s, url), parse_indiedb, headline)))
            jobs.append(run("reddit", fetch_reddit(s, wanted_subs())))
            await asyncio.gather(*jobs)

        p, now = pool(), time.time()
        for key, items in found.items():
            for it in items:
                old = p.get(it["id"])
                if old:
                    it["seen"] = old.get("seen", now)
                    it["rank"] = max(it["rank"], old.get("rank", 0))
                    for k in ("ai_game", "ai_fit", "ai_why"):
                        if k in old:
                            it[k] = old[k]
                else:
                    it["seen"] = now
                p[it["id"]] = it
        for k in [k for k, v in p.items() if now - v.get("seen", now) > KEEP_FOR]:
            del p[k]
        if any((m.store.guild(g.id).get("indie") or {}).get("use_ai", True) for g in m.bot.guilds):
            todo = sorted((v for v in p.values() if "ai_fit" not in v and judge.is_game(v)),
                          key=lambda v: v.get("seen", 0), reverse=True)
            if todo:
                n = await judge.ai_rate(todo)
                if n:
                    print(f"Indie digest: AI checked {n} new post{'s' if n != 1 else ''}.")
        _status.update(fetched=now, errors=errors, counts={k: len(v) for k, v in found.items()})
        for key, why in errors.items():
            print(f"Indie digest: couldn't read {key}: {why}")
        m.store.save()
        return _status["counts"]


async def _parse_after(get_coro, parser, *args):
    raw = await get_coro
    return parser(raw, *args)


async def fetch_reddit(s, subs: list) -> list:
    if not subs:
        return []
    multi = "+".join(subs)
    last = None
    for host in ("www.reddit.com", "old.reddit.com"):
        try:
            raw = await _get(s, f"https://{host}/r/{multi}/top.json?t=day&limit=100&raw_json=1", accept_json=True)
            return parse_reddit_json(raw)
        except Exception as e:
            last = e
    try:
        return parse_reddit_rss(await _get(s, f"https://www.reddit.com/r/{multi}/top/.rss?t=day&limit=50"))
    except Exception:
        raise RuntimeError(f"reddit refused ({last})")


def _words(lst) -> list:
    return [w.strip().lower() for w in lst if w and w.strip()]


def _matches(item: dict, words: list) -> bool:
    hay = " ".join([item.get("title", ""), item.get("summary", ""), item.get("game", ""), " ".join(item.get("tags", []))]).lower()
    return any(re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", hay) for w in words)


def pick(guild_id: int, since: float = None) -> dict:
    c = cfg(guild_id)
    since = since if since is not None else max(c.get("last_post_ts") or 0, time.time() - 86400)
    posted = set(c["posted"])
    inc, exc = _words(c["include"]), _words(c["exclude"])
    subs = {s.lower() for s in c["subreddits"]}
    out = {}
    for it in pool().values():
        src = it["src"]
        if not c["sources"].get(src):
            continue
        if it["id"] in posted or it.get("seen", 0) < since - 3600:
            continue
        if src == "reddit":
            if it.get("sub", "").lower() not in subs:
                continue
            if it.get("score") is not None and it["score"] < int(c["min_upvotes"] or 0):
                continue
        if exc and _matches(it, exc):
            continue
        if inc and not _matches(it, inc):
            continue
        if c["roblox_only"]:
            if not judge.is_game(it) or judge.roblox_fit(it) < int(c["min_fit"]):
                continue
        out.setdefault(src, []).append(it)
    cap = max(1, min(8, int(c["per_source"] or 5)))
    fit = (lambda i: judge.roblox_fit(i)) if c["roblox_only"] else (lambda i: 0)
    for src, items in out.items():
        if src == "reddit":
            items.sort(key=lambda i: (fit(i), i.get("score") or 0, i.get("ts", 0)), reverse=True)
        else:
            items.sort(key=lambda i: (fit(i), i.get("rank", 0), bool(i.get("image")), i.get("ts", 0)), reverse=True)
        out[src] = items[:cap]
    return out


def _esc(s: str) -> str:
    s = re.sub(r"\s+[·•]\s+", " - ", str(s or ""))
    return discord.utils.escape_markdown(s).replace("[", "(").replace("]", ")")


def _line(it: dict, show_fit=False) -> str:
    title = _esc(it["title"])[:80]
    bits = []
    if it["src"] == "reddit":
        bits.append(f"r/{it.get('sub', '')}")
        if it.get("score") is not None:
            bits.append(f"{it['score']:,} upvotes")
    elif it["src"] == "devlogs":
        bits.append(_esc(it.get("game", ""))[:40])
        bits.append(_esc(it.get("by", ""))[:30])
    else:
        bits.append(_esc(it.get("by", ""))[:30])
        bits += [_esc(t)[:20] for t in it.get("tags", [])[:2]]
        if it.get("price"):
            bits.append(it["price"])
        if it.get("updated"):
            bits.append("new update")
    if show_fit:
        bits.append(f"roblox {judge.roblox_fit(it)}/10")
    bits = [b for b in bits if b]
    return f"[{title}]({it['url']})" + (" // " + " // ".join(bits) if bits else "")


SITE_ICON = {"itch": "game", "devlogs": "file", "reddit": "chat", "indiedb": "blocks"}


def build_digest(guild_id: int, picks: dict, did: str = None, items: list = None) -> discord.ui.LayoutView:
    total = sum(len(v) for v in picks.values())
    day = datetime.now().strftime("%a %d %b").lower()
    parts = []
    for key, (label, _) in SOURCES.items():
        rows = picks.get(key)
        if rows:
            ic = ui.icon(SITE_ICON.get(key, ""))
            parts.append(f"{ic + ' ' if ic else ''}**{label}**\n" + "\n".join(_line(i, cfg(guild_id)["roblox_only"]) for i in rows))
    while sum(len(p) for p in parts) > 3500 and parts:
        longest = max(range(len(parts)), key=lambda i: len(parts[i]))
        lines = parts[longest].split("\n")
        parts[longest] = "\n".join(lines[:-1]) if len(lines) > 2 else ""
        parts = [p for p in parts if p]
    top = None
    for key in ("reddit", "itch", "indiedb", "devlogs"):
        top = next((i for i in picks.get(key, []) if i.get("image")), None)
        if top:
            break
    sub = f"{total} pick{'s' if total != 1 else ''}" + (" // pick one below to see what it is" if items else "")
    kids = [discord.ui.TextDisplay(ui.heading(f"indie digest // {day}", sub, icon_name="sparkle"))]
    for p in parts or ["nothing new matched today."]:
        kids += [ui.divider(), discord.ui.TextDisplay(style.lower(p))]
    if top:
        kids.append(ui.gallery(top["image"]))
    if did and items:
        kids.append(discord.ui.ActionRow(PickMenu(did, items)))
    v = discord.ui.LayoutView(timeout=None)
    v.add_item(ui.container(*kids))
    return v


DIGEST_KEEP = ("id", "src", "title", "url", "by", "game", "tags", "price", "summary", "image", "score", "sub",
               "flair", "video", "ai_fit", "ai_why", "ai_game", "updated")


def save_digest(guild_id: int, picks: dict) -> tuple:
    items = []
    for key in SOURCES:
        for it in picks.get(key, []):
            d = {k: it[k] for k in DIGEST_KEEP if k in it}
            if it.get("selftext"):
                d["selftext"] = it["selftext"][:600]
            items.append(d)
    items = items[:25]
    did = format(int(time.time() * 1000) % (36 ** 8), "x")[-8:].rjust(8, "0")
    ds = digests()
    ds[did] = {"guild": guild_id, "made": int(time.time()), "items": items}
    for k in sorted(ds, key=lambda k: ds[k].get("made", 0))[:-15]:
        del ds[k]
    return did, items


_SITE = {"itch": "itch.io", "devlogs": "itch.io devlog", "reddit": "reddit", "indiedb": "indiedb"}


class PickMenu(discord.ui.DynamicItem[discord.ui.Select], template=r"indie:pick:(?P<d>[0-9a-f]{8})"):

    def __init__(self, did: str, items: list = None):
        if items is None:
            items = (digests().get(did) or {}).get("items", [])
        opts = []
        for i, it in enumerate(items[:25]):
            desc = f"{_SITE.get(it['src'], it['src'])} // roblox {judge.roblox_fit(it)}/10"
            if it.get("ai_why"):
                desc += f" // {it['ai_why']}"
            opts.append(discord.SelectOption(label=(it.get("title") or "untitled")[:100], value=str(i), description=desc[:100]))
        super().__init__(discord.ui.Select(custom_id=f"indie:pick:{did}", placeholder="pick a game to see what it is",
                                           options=opts or [discord.SelectOption(label="nothing here", value="x")]))
        self.did = did

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["d"])

    async def callback(self, interaction: discord.Interaction):
        val = (self.item.values or ["x"])[0]
        d = digests().get(self.did)
        if not d or not val.isdigit() or int(val) >= len(d["items"]):
            return await interaction.response.send_message(
                view=ui.card(None, "this digest is too old to look up. try a newer one."), ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        it = d["items"][int(val)]
        ex = await judge.explain(it)
        await interaction.followup.send(view=explain_view(it, ex), ephemeral=True)


def explain_view(it: dict, ex: dict):
    lines = [ex.get("what", ""), "", f"**on roblox** // fit {ex.get('fit', judge.roblox_fit(it))}/10", ex.get("roblox", "")]
    facts = [("site", _SITE.get(it["src"], it["src"])), ("by", it.get("by") or it.get("game"))]
    if it["src"] == "reddit":
        facts.append(("post", f"r/{it.get('sub', '')}" + (f" // {it['score']:,} upvotes" if it.get("score") is not None else "")))
    info = ex.get("info") or {}
    for label in ("Status", "Genre", "Platforms", "Tags", "Made with", "Rating", "Average session", "Inputs"):
        if info.get(label):
            facts.append((label.lower(), info[label][:120]))
    if it.get("price") and "Price" not in info:
        facts.append(("price", it["price"]))
    body = "\n".join(lines).strip() + "\n\n" + "\n".join(f"{k}; {_esc(v)}" for k, v in facts if v)
    return ui.panel((it.get("title") or "game")[:200], body[:4000], image=it.get("image") or None,
                    buttons=[ui.link(f"open on {_SITE.get(it['src'], 'site')}", it["url"])])


async def post_digest(guild: discord.Guild, channel=None, scheduled=False):
    c = cfg(guild.id)
    channel = channel or guild.get_channel(c["channel"] or 0)
    if channel is None:
        return None, "pick a channel for the indie digest first."
    if time.time() - _status["fetched"] > 15 * 60:
        await fetch_all()
    picks = pick(guild.id)
    if not any(picks.values()):
        if scheduled:
            c["last_post"] = datetime.now().strftime("%Y-%m-%d")
            m.store.save()
        return None, "nothing new matched the filters since the last digest."
    did, items = save_digest(guild.id, picks)
    msg = await channel.send(view=build_digest(guild.id, picks, did, items))
    ids = [i["id"] for v in picks.values() for i in v]
    c["posted"] = (c["posted"] + ids)[-1500:]
    c["last_post_ts"] = time.time()
    if scheduled:
        c["last_post"] = datetime.now().strftime("%Y-%m-%d")
    m.store.save()
    return msg, f"posted {len(ids)} game{'' if len(ids) == 1 else 's'} in #{channel.name}."


def info(guild: discord.Guild) -> dict:
    c = cfg(guild.id)
    preview = pick(guild.id)
    return {
        "enabled": c["enabled"], "channel": str(c["channel"]) if c["channel"] else "", "time": c["time"],
        "sources": c["sources"], "subreddits": c["subreddits"], "include": c["include"], "exclude": c["exclude"],
        "min_upvotes": c["min_upvotes"], "per_source": c["per_source"], "last_post": c["last_post"],
        "fetched": int(_status["fetched"]), "errors": _status["errors"], "pool": len(pool()),
        "waiting": {k: len(v) for k, v in preview.items()},
        "has_chrome": _ChromeSession is not None,
        "roblox_only": c["roblox_only"], "min_fit": c["min_fit"], "use_ai": c["use_ai"], "has_ai": judge.ai_ready(),
    }


class IndieFeed(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        judge.m = bot_module
        if not self.loop.is_running():
            self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    @tasks.loop(minutes=5)
    async def loop(self):
        import premium
        active = [g for g in m.bot.guilds if (m.store.guild(g.id).get("indie") or {}).get("enabled")
                  and premium.feature_ok(g.id, "indie")]
        if not active:
            return
        if time.time() - _status["fetched"] >= FETCH_EVERY:
            await fetch_all()
        now = datetime.now()
        today = now.strftime("%Y-%m-%d")
        for g in active:
            c = cfg(g.id)
            if c["last_post"] == today or now.strftime("%H:%M") < c["time"]:
                continue
            try:
                _, text = await post_digest(g, scheduled=True)
                print(f"Indie digest ({g.name}): {text}")
            except discord.HTTPException as e:
                c["last_post"] = today
                m.store.save()
                print(f"Indie digest ({g.name}) couldn't post: {e}")

    @loop.before_loop
    async def _ready(self):
        await m.bot.wait_until_ready()
        await asyncio.sleep(20)

    @loop.error
    async def _err(self, error):
        print(f"Indie digest loop error: {error!r}")

    @commands.group(name="indie", aliases=["indiedigest"], invoke_without_command=True)
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def indie(self, ctx):
        c = cfg(ctx.guild.id)
        on = [SOURCES[k][0].split(" //")[0] for k, v in c["sources"].items() if v and k in SOURCES]
        lines = [
            ("status", "on" if c["enabled"] else "off"),
            ("channel", f"<#{c['channel']}>" if c["channel"] else "not set"),
            ("time", f"{c['time']} (pc time)"),
            ("sites", ", ".join(dict.fromkeys(on)) or "none"),
            ("subreddits", ", ".join(f"r/{s}" for s in c["subreddits"]) or "none"),
            ("min upvotes", str(c["min_upvotes"])),
            ("roblox filter", f"games with fit {c['min_fit']}/10 or more" + (" (ai checked)" if c["use_ai"] and judge.ai_ready() else "")
             if c["roblox_only"] else "off"),
            ("include", ", ".join(c["include"]) or "anything"),
            ("exclude", ", ".join(c["exclude"]) or "nothing"),
        ]
        e = ui.card("indie digest",
                    "\n".join(f"{k}; {v}" for k, v in lines) +
                    f"\n\n`{m.PREFIX}indie on` // `{m.PREFIX}indie channel #ch` // `{m.PREFIX}indie time 18:00`\n"
                    f"`{m.PREFIX}indie roblox on 6` // `{m.PREFIX}indie preview` // `{m.PREFIX}indie now` // more in the app's features tab")
        await m.safe_send(ctx, view=e, allowed_mentions=discord.AllowedMentions.none())

    @indie.command(name="on")
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def indie_on(self, ctx):
        c = cfg(ctx.guild.id)
        if not c["channel"]:
            c["channel"] = ctx.channel.id
        c["enabled"] = True
        m.store.save()
        await m.ok(ctx, f"the indie digest posts in <#{c['channel']}> every day at {c['time']}.", title="indie digest")

    @indie.command(name="off")
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def indie_off(self, ctx):
        cfg(ctx.guild.id)["enabled"] = False
        m.store.save()
        await m.ok(ctx, "the indie digest is off.", title="indie digest")

    @indie.command(name="channel")
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def indie_channel(self, ctx, channel: discord.TextChannel = None):
        channel = channel or ctx.channel
        cfg(ctx.guild.id)["channel"] = channel.id
        m.store.save()
        await m.ok(ctx, f"the indie digest goes in {channel.mention}.", title="indie digest")

    @indie.command(name="time")
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def indie_time(self, ctx, *, when: str):
        try:
            t = parse_time(when)
        except ValueError as e:
            return await m.err(ctx, str(e).lower(), title="indie digest", usage=f"`{m.PREFIX}indie time 18:00`")
        c = cfg(ctx.guild.id)
        c["time"] = t
        if datetime.now().strftime("%H:%M") >= t:
            c["last_post"] = datetime.now().strftime("%Y-%m-%d")
        m.store.save()
        await m.ok(ctx, f"the indie digest posts at {t} (your pc's time).", title="indie digest")

    @indie.command(name="roblox")
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def indie_roblox(self, ctx, setting: str = "", min_fit: int = None):
        c = cfg(ctx.guild.id)
        setting = setting.lower()
        if setting not in ("on", "off"):
            return await m.err(ctx, "", title="indie digest", usage=f"`{m.PREFIX}indie roblox on [0-10]` // `{m.PREFIX}indie roblox off`")
        c["roblox_only"] = setting == "on"
        if min_fit is not None:
            c["min_fit"] = max(0, min(10, min_fit))
        m.store.save()
        await m.ok(ctx, f"only games with a roblox fit of {c['min_fit']}/10 or more." if c["roblox_only"]
               else "the roblox filter is off: every game that passes the other filters shows up.", title="indie digest")

    @indie.command(name="preview")
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def indie_preview(self, ctx):
        async with ctx.typing():
            await fetch_all()
            picks = pick(ctx.guild.id)
        did, items = save_digest(ctx.guild.id, picks)
        e = build_digest(ctx.guild.id, picks, did, items)
        m.store.save()
        try:
            if ctx.interaction is not None:
                return await ctx.send(view=e, ephemeral=True)
            await ctx.author.send(view=e)
            await m.ok(ctx, "sent you a preview in dms.", title="indie digest")
        except discord.HTTPException:
            await m.safe_send(ctx, view=build_digest(ctx.guild.id, picks, did, items))

    @indie.command(name="now")
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def indie_now(self, ctx, channel: discord.TextChannel = None):
        async with ctx.typing():
            await fetch_all()
            msg, text = await post_digest(ctx.guild, channel)
        if msg is None:
            await m.err(ctx, text, title="indie digest")
        elif (channel or msg.channel).id != ctx.channel.id:
            await m.ok(ctx, text, title="indie digest")
