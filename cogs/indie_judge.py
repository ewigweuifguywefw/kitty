import json
import re
import time
from pathlib import Path

m = None

NOT_GAME = [
    "asset pack", "asset", "assets", "tileset", "tile set", "sprite pack", "sprites", "sprite sheet", "icon pack",
    "font", "soundtrack", "music pack", "sound pack", "sfx", "plugin", "addon", "add-on", "shader", "template",
    "tutorial", "course", "tool", "toolkit", "editor", "engine", "library", "framework", "brush", "texture pack",
    "3d model", "model pack", "mockup", "ui kit", "gui pack", "portrait pack", "character pack", "comic", "zine",
    "artbook", "wallpaper", "ttrpg", "tabletop", "pdf", "rulebook", "physical game", "hiring", "for hire",
    "commission", "job", "looking for", "rev share", "revshare", "collab", "survey", "giveaway",
]
NOT_GAME_FLAIRS = {"discussion", "question", "meta", "article", "tutorial", "resource", "resources", "hiring",
                   "for hire", "job", "jobs", "news", "self promotion thread", "announcement", "help", "feedback thread",
                   "community", "rant", "postmortem", "marketing", "tools", "art", "music", "sound", "asset"}
QUESTION_START = re.compile(r"^(how|why|what|which|where|when|should|is|are|does|do|can|could|would|any|anyone|"
                            r"need|help|question|advice|tips?)\b", re.I)

GOOD = {
    3: ["multiplayer", "co-op", "coop", "online", "pvp", "party game", "battle royale", "obby", "tycoon", "simulator",
        "tower defense", "hangout", "social", "roleplay"],
    2: ["horror", "survival", "platformer", "parkour", "obstacle", "shooter", "fps", "fighting", "arena", "racing",
        "sandbox", "building", "crafting", "idle", "incremental", "clicker", "pets", "collect", "collecting",
        "escape", "zombie", "physics", "ragdoll", "minigame", "mini-game", "minigames", "brawler",
        "hide and seek", "survive", "waves", "base building", "bullet heaven"],
    1: ["battle", "monster", "creature", "farming", "fishing", "cooking", "low poly", "low-poly", "voxel", "cartoon",
        "stylized", "cute", "anime", "roguelite", "roguelike", "dungeon crawler", "loot", "upgrade", "upgrades",
        "open world", "exploration", "adventure", "action", "3d", "chase", "mech", "robot", "pirate", "sword", "magic"],
}
BAD = {
    4: ["visual novel", "interactive fiction", "text-based", "text based", "kinetic novel", "dating sim", "otome",
        "twine", "choose your own adventure", "ascii", "typing game", "educational", "quiz"],
    2: ["point & click", "point and click", "story rich", "narrative", "walking simulator", "card game", "deckbuilder",
        "deck-builder", "deck builder", "chess", "board game", "solitaire", "mahjong", "sokoban", "match 3", "match-3",
        "hidden object", "text adventure", "jrpg", "turn-based", "turn based", "grand strategy", "4x", "management sim",
        "spreadsheet", "realistic", "photorealistic", "16+", "18+", "gore", "erotic", "nsfw"],
}
ITCH_GENRES = {
    "action": 1, "platformer": 2, "shooter": 2, "survival": 2, "fighting": 2, "racing": 2, "sports": 2,
    "simulation": 1, "adventure": 1, "role playing": 0, "strategy": -1, "puzzle": -1, "rhythm": 0,
    "card game": -2, "visual novel": -4, "interactive fiction": -4, "educational": -3, "other": 0,
}


def _hay(item: dict) -> str:
    return " ".join([item.get("title", ""), item.get("summary", ""), item.get("game", ""),
                     " ".join(item.get("tags", [])), item.get("selftext", "")[:400]]).lower()


def _has(hay: str, word: str) -> bool:
    return re.search(r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])", hay) is not None


def is_game(item: dict) -> bool:
    if "ai_game" in item:
        return bool(item["ai_game"])
    title = item.get("title", "").lower()
    hay = _hay(item)
    if any(_has(title, w) for w in NOT_GAME) or any(_has(" ".join(item.get("tags", [])).lower(), w) for w in NOT_GAME):
        return False
    if item["src"] == "reddit":
        flair = (item.get("flair") or "").strip().lower()
        if flair in NOT_GAME_FLAIRS:
            return False
        if title.rstrip().endswith("?") or QUESTION_START.match(title):
            return False
        if not (item.get("image") or item.get("video")):
            return False
    if item["src"] == "devlogs" and any(_has(hay, w) for w in ("tool", "editor", "plugin", "asset", "font")):
        return False
    return True


def fit_reasons(item: dict):
    hay = _hay(item)
    score, good, bad = 4.0, [], []
    for pts, words in GOOD.items():
        for w in words:
            if _has(hay, w):
                score += pts * (0.5 if good else 1)
                good.append(w)
    for pts, words in BAD.items():
        for w in words:
            if _has(hay, w):
                score -= pts
                bad.append(w)
    for t in item.get("tags", []):
        score += ITCH_GENRES.get(t.lower(), 0) * 0.5
    if item["src"] == "reddit" and item.get("video"):
        score += 0.5
    return max(0, min(10, round(score))), good[:5], bad[:3]


def roblox_fit(item: dict) -> int:
    if isinstance(item.get("ai_fit"), (int, float)):
        return int(item["ai_fit"])
    return fit_reasons(item)[0]


def ai_ready() -> bool:
    try:
        import ai
        return bool(ai.read_key(Path(m.BASE_DIR))) and bool(ai.config(m.store).get("model"))
    except Exception:
        return False


RATE_SYSTEM = (
    "You sort posts from indie game sites for a Roblox game studio. For each post decide:\n"
    "game: true only if the post is about a playable video game (finished, demo or work in progress). "
    "false for asset packs, tools, music, art, tutorials, questions, hiring, discussions or tabletop games.\n"
    "fit: 0-10, how well the game's idea would translate into a successful Roblox experience. High: multiplayer or "
    "social play, simple controls, short replayable loops, progression and collecting, horror, obby/parkour, "
    "simulator/tycoon, survival, tower defense, fighting, stylized visuals. Low: text or story heavy, visual novels, "
    "complex single player puzzles, card or turn-based systems, realistic or mature content.\n"
    "why: at most 8 words.\n"
    'Answer with JSON only: [{"i": 0, "game": true, "fit": 7, "why": "..."}, ...]'
)


async def ai_rate(items: list) -> int:
    if not items or not ai_ready():
        return 0
    import ai
    key, cfg = ai.read_key(Path(m.BASE_DIR)), ai.config(m.store)
    batch = items[:40]
    lines = []
    for i, it in enumerate(batch):
        bits = [f"site: {it['src']}", f"title: {it.get('title', '')[:120]}"]
        if it.get("tags"):
            bits.append("tags: " + ", ".join(it["tags"][:4]))
        text = (it.get("summary") or it.get("selftext") or "")[:220]
        if text:
            bits.append("text: " + text)
        if it["src"] == "reddit":
            bits.append(f"r/{it.get('sub', '')}, has {'video' if it.get('video') else 'image' if it.get('image') else 'no media'}")
        lines.append(f"{i}. " + " | ".join(bits))
    try:
        text, used = await ai.complete(key, cfg["model"], RATE_SYSTEM, [{"role": "user", "content": "\n".join(lines)}], 2000)
        u = ai.usage_today(m.store)
        u["input"] += used.get("input_tokens", 0)
        u["output"] += used.get("output_tokens", 0)
        data = json.loads(re.search(r"\[.*\]", text, re.S).group(0))
    except Exception as e:
        print(f"Indie digest: AI check skipped ({str(e)[:150]})")
        return 0
    n = 0
    for row in data:
        try:
            it = batch[int(row["i"])]
            it["ai_game"] = bool(row.get("game", True))
            it["ai_fit"] = max(0, min(10, int(row.get("fit", 0))))
            it["ai_why"] = str(row.get("why", ""))[:80]
            n += 1
        except (KeyError, IndexError, ValueError, TypeError):
            continue
    return n


def _strip(s: str) -> str:
    import html as _h
    s = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", s or "", flags=re.S | re.I)
    s = re.sub(r"<br\s*/?>|</p>|</h\d>|</li>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = _h.unescape(s)
    s = re.sub(r"[ \t\r\f\v]+", " ", s)
    s = re.sub(r"<[^>]*$", "", s)
    s = re.sub(r"\s+([,.;:!?])", r"\1", s)
    return re.sub(r"\n\s*\n+", "\n", s).strip()


def _cut(h: str, start_marker: str, end_markers, size=8000) -> str:
    i = h.find(start_marker)
    if i < 0:
        return ""
    i = h.find(">", i) + 1
    chunk = h[i:i + size]
    ends = [chunk.find(e) for e in end_markers if chunk.find(e) > 0]
    return chunk[:min(ends)] if ends else chunk


def _meta(h: str, prop: str) -> str:
    import html as _h
    mt = (re.search(r'<meta[^>]+content="([^"]*)"[^>]+(?:property|name)="' + prop + '"', h)
          or re.search(r'<meta[^>]+(?:property|name)="' + prop + '"[^>]+content="([^"]*)"', h))
    return _h.unescape(mt.group(1)).strip() if mt else ""


def parse_page(item: dict, h: str) -> dict:
    info, text = {}, ""
    if item["src"] == "itch":
        text = _strip(_cut(h, 'class="formatted_description', ['class="more_information_toggle', 'class="uploads',
                                                                  'id="buy_row"', 'class="game_comments_widget',
                                                                  'class="right_col', 'class="purchase_banner']))
        panel = _cut(h, 'class="game_info_panel_widget', ["</table>"], 12000)
        for label, value in re.findall(r"<tr><td>(.*?)</td><td>(.*?)</td></tr>", panel, re.S):
            label = _strip(label)
            if label == "Rating":
                tip = re.search(r'data-tooltip="([^"]+)"', value)
                value = tip.group(1) if tip else _strip(value)
            elif label in ("Published", "Updated", "Release date"):
                tip = re.search(r'title="([^"@]+)', value)
                value = tip.group(1).strip() if tip else _strip(value)
            else:
                value = _strip(value)
            if label and value and label not in ("Links", "Accessibility"):
                info[label] = value[:200]
    elif item["src"] == "devlogs":
        text = _strip(_cut(h, "post_body", ['class="post_files', 'class="more_posts', 'class="post_footer']))
    elif item["src"] == "indiedb":
        text = _strip(_cut(h, 'id="articlecontent"', ['class="footer', 'id="comments', 'class="share'])) or ""
    if len(text) < 60:
        text = _meta(h, "og:description") or _meta(h, "description") or text
    return {"text": text[:2500], "info": info}


async def page_details(item: dict) -> dict:
    if item["src"] == "reddit":
        return {"text": item.get("selftext", "")[:2500], "info": {}}
    import aiohttp
    import indiefeed
    try:
        async with aiohttp.ClientSession() as s:
            raw = await indiefeed._get(s, item["url"])
        return parse_page(item, raw.decode("utf-8", "replace"))
    except Exception as e:
        print(f"Indie digest: couldn't open {item['url'][:80]}: {e}")
        return {"text": "", "info": {}}


EXPLAIN_SYSTEM = (
    "You explain indie games to a Roblox game developer, in plain casual English, lowercase is fine. "
    "Use only the information given; if something isn't stated, don't invent it. Answer in exactly this format:\n"
    "WHAT: 2-3 sentences: what kind of game it is, what you do in it, what stands out, how far along it is.\n"
    "ROBLOX: 2-3 sentences: how the idea could become a Roblox experience (what to keep, what to change for "
    "multiplayer / short sessions / roblox players), or honestly why it wouldn't fit.\n"
    "FIT: a number 0-10."
)


async def explain(item: dict) -> dict:
    cache = m.store.data.setdefault("indie_explain", {})
    if item["id"] in cache:
        return cache[item["id"]]
    page = await page_details(item)
    fit, good, bad = fit_reasons(item)
    out = {"info": page["info"], "fit": roblox_fit(item), "ai": False}
    if ai_ready():
        import ai
        key, cfg = ai.read_key(Path(m.BASE_DIR)), ai.config(m.store)
        facts = [f"title: {item.get('title')}", f"site: {item['src']}", f"by: {item.get('by', '')}"]
        if item.get("game"):
            facts.append(f"game: {item['game']}")
        if item.get("tags"):
            facts.append("tags: " + ", ".join(item["tags"]))
        facts += [f"{k.lower()}: {v}" for k, v in page["info"].items()]
        facts.append("description:\n" + (page["text"] or item.get("summary") or "(none)")[:2500])
        try:
            text, used = await ai.complete(key, cfg["model"], EXPLAIN_SYSTEM, [{"role": "user", "content": "\n".join(facts)}], 500)
            u = ai.usage_today(m.store)
            u["input"] += used.get("input_tokens", 0)
            u["output"] += used.get("output_tokens", 0)
            what = re.search(r"WHAT:\s*(.+?)(?=\nROBLOX:|$)", text, re.S)
            rob = re.search(r"ROBLOX:\s*(.+?)(?=\nFIT:|$)", text, re.S)
            fitm = re.search(r"FIT:\s*(\d+)", text)
            if what and rob:
                out.update(what=what.group(1).strip()[:900], roblox=rob.group(1).strip()[:900], ai=True)
                if fitm:
                    out["fit"] = max(0, min(10, int(fitm.group(1))))
        except Exception as e:
            print(f"Indie digest: AI explanation failed ({str(e)[:150]})")
    if not out.get("what"):
        desc = page["text"] or item.get("summary") or item.get("selftext") or ""
        desc = re.sub(r"\s+", " ", desc).strip()
        out["what"] = (desc[:600].rsplit(" ", 1)[0] + "…") if len(desc) > 600 else (desc or "the post doesn't say much about the game.")
        why = []
        if good:
            why.append("works for roblox: " + ", ".join(good))
        if bad:
            why.append("harder on roblox: " + ", ".join(bad))
        out["roblox"] = (" // ".join(why) or "not enough info to tell.") + \
            ("" if ai_ready() else "\n(add an anthropic key in the app's ai tab for a written breakdown)")
    cache[item["id"]] = out
    for k in list(cache)[:-300]:
        del cache[k]
    m.store.save()
    return out
