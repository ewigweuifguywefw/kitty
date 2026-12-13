import os
from datetime import datetime, timezone

try:
    from PIL import Image
except ImportError:
    Image = None

import profile_card

STAFF = {
    "trialmod": ("trial mod", (120, 200, 160)),
    "mod": ("mod", (110, 170, 255)),
    "admin": ("admin", (180, 140, 255)),
    "headadmin": ("head admin", (255, 110, 150)),
    "manager": ("manager", (255, 170, 90)),
    "owner": ("owner", (255, 205, 80)),
}

TIER_COLOURS = {
    "hightier": (255, 205, 80),
    "midtier": (255, 95, 95),
    "lowtier": (110, 170, 255),
}

STATUS_DOTS = {
    "online": (35, 165, 90),
    "in game": (35, 165, 90),
    "in studio": (240, 178, 50),
    "offline": (110, 114, 122),
    "terminated": (237, 66, 69),
    "unknown": (110, 114, 122),
}


def _month(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%b %Y").lower()


def _ago(ts):
    secs = datetime.now(timezone.utc).timestamp() - ts
    for size, unit in ((31536000, "y"), (2592000, "mo"), (86400, "d"), (3600, "h"), (60, "m")):
        if secs >= size:
            return f"{int(secs // size)}{unit} ago"
    return "just now"


def render(p, avatar_bytes=None, status="offline", joined=None, num=str, tier=None):
    tags = []
    if p.get("special"):
        tags.append("#BOSS")
    if p.get("verified"):
        tags.append("verified")
    if p.get("banned"):
        tags.append("terminated")
    staff = p.get("staff")
    if staff in STAFF:
        tags.append(STAFF[staff][0])
    if tier:
        tags.append(tier)
    rap = (p.get("rap") or {}).get("rap")
    if rap:
        for limit, label in ((10_000_000, "10m+ rap"), (1_000_000, "1m+ rap"), (100_000, "100k+ rap")):
            if rap >= limit:
                tags.append(label)
                break

    tiles = [
        (num(p.get("friends")), "friends"),
        (num(p.get("followers")), "followers"),
        (num(p.get("following")), "following"),
        (status, "status", STATUS_DOTS.get(status, STATUS_DOTS["offline"])),
    ]
    if joined:
        tiles.append((_month(joined), "joined", None, _ago(joined)))
    tiles.append((str(p["groups"]) if p.get("groups") is not None else "?", "groups"))
    if p.get("playtime"):
        tiles.append((str(p["playtime"]), p.get("playtime_game") or "in game"))

    details = []
    if p.get("primary"):
        group = p["primary"].get("group") or {}
        role = p["primary"].get("role") or {}
        details.append(("main group", f"{group.get('name', 'group')} // {role.get('name', '?')}"))
    if p.get("past_names"):
        shown = p["past_names"][:6]
        more = len(p["past_names"]) - len(shown)
        details.append(("past names", " // ".join(shown) + (f" // +{more} more" if more > 0 else "")))
    if p.get("badges"):
        details.append(("roblox badges", " // ".join(str(b) for b in p["badges"][:6])))

    accent = None
    if staff in STAFF:
        accent = STAFF[staff][1]
    elif tier in TIER_COLOURS:
        accent = TIER_COLOURS[tier]

    banner = None
    bg = p.get("background")
    if bg and os.path.exists(bg):
        try:
            with open(bg, "rb") as f:
                banner = f.read()
        except OSError:
            banner = None

    card = {
        "platform": "roblox",
        "label": "roblox // profile",
        "handle": p.get("name") or "?",
        "display": p.get("display") or p.get("name") or "?",
        "tags": tags,
        "tiles": tiles[:6],
        "details": details[:3],
        "left_note": f"id {p.get('id')}",
        "accent": accent or profile_card.PINK,
        "ring": accent or profile_card.PINK,
    }
    return profile_card.render(card, avatar_bytes, banner)
