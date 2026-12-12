import asyncio
import json
import time
from pathlib import Path

import aiohttp

m = None
API = "https://apis.roblox.com"
DEFAULT_PLACE = 127153083107200
PLAYTIME_STORE, PLAYTIME_SCOPE = "RealPlaytime_V1", "season1"
TIER_STORE, TIER_TOPIC = "BotTiers_v1", "BotTiers"
CACHE_SECONDS = 120

_universe = {}
_cache = {}


def key_file() -> Path:
    return Path(m.BASE_DIR) / ("roblox_key" + getattr(m, "BOT_KEY_SUFFIX", "") + ".txt")


def read_key() -> str:
    try:
        return key_file().read_text(encoding="utf-8").strip()
    except OSError:
        pass
    try:
        return (Path(m.BASE_DIR) / "roblox_key.txt").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def cfg() -> dict:
    c = m.store.data.setdefault("roblox_cloud", {})
    c.setdefault("place_id", DEFAULT_PLACE)
    c.setdefault("game_name", "niche hangout")
    c.setdefault("show_playtime", True)
    return c


def ready() -> bool:
    return bool(read_key()) and bool(cfg().get("place_id"))


class CloudError(Exception):
    pass


async def _req(s, method, url, body=None):
    headers = {"x-api-key": read_key(), "Content-Type": "application/json"}
    async with s.request(method, url, headers=headers, json=body) as r:
        text = await r.text()
        if r.status == 404:
            return None
        if r.status in (401, 403):
            raise CloudError("the roblox api key was refused (check it has the right permissions and this game)")
        if r.status == 429:
            raise CloudError("roblox is rate limiting the api key, try again in a minute")
        if r.status >= 400:
            raise CloudError(f"roblox answered {r.status}: {text[:200]}")
        try:
            return json.loads(text) if text else {}
        except ValueError:
            return {}


async def universe_id(s) -> int:
    place = int(cfg()["place_id"])
    if place not in _universe:
        async with s.get(f"{API}/universes/v1/places/{place}/universe") as r:
            if r.status != 200:
                raise CloudError(f"couldn't find the game for place {place}")
            _universe[place] = int((await r.json(content_type=None))["universeId"])
    return _universe[place]


def _session():
    return aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10, connect=5))


async def real_playtime(user_id: int):
    if not ready() or not cfg().get("show_playtime", True):
        return None
    hit = _cache.get(user_id)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    try:
        async with _session() as s:
            u = await universe_id(s)
            d = await _req(s, "GET", f"{API}/cloud/v2/universes/{u}/ordered-data-stores/{PLAYTIME_STORE}"
                                     f"/scopes/{PLAYTIME_SCOPE}/entries/{user_id}")
        secs = int((d or {}).get("value") or 0) if d is not None else 0
    except Exception as e:
        print(f"Roblox playtime for {user_id} failed: {e}")
        return None
    _cache[user_id] = (time.time(), secs)
    return secs


def fmt_playtime(secs: int) -> str:
    h, mi = secs // 3600, secs % 3600 // 60
    if h >= 1000:
        return f"{h:,}h"
    if h:
        return f"{h}h {mi}m" if mi and h < 100 else f"{h}h"
    return f"{mi}m" if mi else ("<1m" if secs else "0m")


TIER_KEYS = {"hightier": "high", "midtier": "mid", "lowtier": "low", None: "none"}


async def push_tier(user_id: int, tier) -> str:
    if not ready():
        return "set a roblox api key in the app (settings → roblox game) to give the title in game too"
    value = {"tier": TIER_KEYS.get(tier, "none"), "t": int(time.time() * 1000)}
    try:
        async with _session() as s:
            u = await universe_id(s)
            await _req(s, "PATCH", f"{API}/cloud/v2/universes/{u}/data-stores/{TIER_STORE}/entries/{user_id}"
                                   f"?allowMissing=true", {"value": value})
            try:
                await _req(s, "POST", f"{API}/cloud/v2/universes/{u}:publishMessage",
                           {"topic": TIER_TOPIC, "message": json.dumps({"u": user_id, **value})})
            except CloudError as e:
                print(f"Roblox tier message failed (they'll still get it when they join): {e}")
    except Exception as e:
        print(f"Roblox tier push for {user_id} failed: {e}")
        return f"couldn't send it to the game: {e}"
    return ""


async def test() -> dict:
    if not read_key():
        return {"ok": False, "error": "No key saved."}
    try:
        async with _session() as s:
            u = await universe_id(s)
            await _req(s, "GET", f"{API}/cloud/v2/universes/{u}/ordered-data-stores/{PLAYTIME_STORE}"
                                 f"/scopes/{PLAYTIME_SCOPE}/entries?maxPageSize=1")
        return {"ok": True, "universe": u}
    except Exception as e:
        return {"ok": False, "error": str(e)}
