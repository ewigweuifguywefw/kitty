
import asyncio
import copy
import json
import os
import re
import time
from collections import deque
from datetime import date
from pathlib import Path

import aiohttp
import discord

API_BASE = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/") + "/v1"
API_VERSION = "2023-06-01"

DEFAULTS = {
    "enabled": False,
    "model": "",
    "persona": (
        "You are a friendly, helpful Discord bot. Keep replies short and casual, "
        "like a person chatting on Discord. Help people with questions about the server."
    ),
    "on_mention": True,
    "in_dms": True,
    "channels": [],
    "cooldown": 5,
    "max_tokens": 400,
    "memory": 12,
    "daily_limit": 0,
    "match_style": False,
    "vision": True,
}

IMAGE_TYPES = ("image/png", "image/jpeg", "image/gif", "image/webp")
MAX_IMAGES = 3

STYLE_TTL = 12 * 3600
MAX_SAMPLES = 80

status = {
    "last_error": None,
    "recent": deque(maxlen=30),
}
_cooldowns = {}
_limit_notice = set()


class AIError(Exception):
    pass


def config(store) -> dict:
    cfg = store.data.setdefault("ai", {})
    for k, v in DEFAULTS.items():
        cfg.setdefault(k, copy.deepcopy(v))
    if not cfg.get("limit_removed"):
        cfg["daily_limit"] = 0
        cfg["limit_removed"] = True
    return cfg


KEY_SUFFIX = ""


def key_file(base_dir: Path) -> Path:
    return base_dir / ("anthropic_key" + KEY_SUFFIX + ".txt")


def read_key(base_dir: Path) -> str:
    env = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if env:
        return env
    f = key_file(base_dir)
    if f.exists():
        return f.read_text("utf-8").strip()
    shared = base_dir / "anthropic_key.txt"
    return shared.read_text("utf-8").strip() if shared.exists() else ""


def usage_today(store) -> dict:
    all_usage = store.data.setdefault("ai_usage", {})
    today = date.today().isoformat()
    for day in sorted(all_usage)[:-30]:
        all_usage.pop(day, None)
    return all_usage.setdefault(today, {"replies": 0, "input": 0, "output": 0})


async def _request(key: str, method: str, path: str, payload=None) -> dict:
    headers = {"x-api-key": key, "anthropic-version": API_VERSION, "content-type": "application/json"}
    timeout = aiohttp.ClientTimeout(total=90)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.request(method, API_BASE + path, headers=headers, json=payload) as resp:
                try:
                    data = await resp.json(content_type=None)
                except Exception:
                    data = {}
                if resp.status >= 400:
                    detail = (data.get("error") or {}).get("message") if isinstance(data, dict) else None
                    if resp.status == 401:
                        raise AIError("Anthropic rejected the API key. Check it in the AI tab.")
                    if resp.status == 429:
                        raise AIError(f"Anthropic rate limit or spending limit reached. {detail or ''}".strip())
                    if resp.status in (500, 529):
                        raise AIError("Anthropic is overloaded right now. Try again in a bit.")
                    raise AIError(detail or f"Anthropic returned an error ({resp.status}).")
                return data
    except asyncio.TimeoutError:
        raise AIError("Anthropic took too long to answer.")
    except aiohttp.ClientError as e:
        raise AIError(f"Couldn't reach Anthropic: {e}")


async def list_models(key: str) -> list:
    data = await _request(key, "GET", "/models?limit=100")
    return [{"id": m["id"], "name": m.get("display_name") or m["id"]} for m in data.get("data", [])]


def pick_default_model(models: list) -> str:
    for family in ("haiku", "sonnet", "opus"):
        for m in models:
            if family in m["id"]:
                return m["id"]
    return models[0]["id"] if models else ""


async def complete(key: str, model: str, system: str, messages: list, max_tokens: int):
    data = await _request(key, "POST", "/messages", {
        "model": model,
        "max_tokens": max_tokens,
        "system": system,
        "messages": messages,
    })
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text").strip()
    return text, data.get("usage", {})


_styles = None
_styles_path = None
_styles_dirty = 0


def _styles_db(base_dir: Path) -> dict:
    global _styles, _styles_path
    if _styles is None:
        _styles_path = base_dir / ("ai_styles" + KEY_SUFFIX + ".json")
        try:
            _styles = json.loads(_styles_path.read_text("utf-8"))
        except Exception:
            try:
                _styles = json.loads((base_dir / "ai_styles.json").read_text("utf-8"))
            except Exception:
                _styles = {}
    return _styles


def _save_styles():
    global _styles_dirty
    if _styles is None or _styles_path is None:
        return
    tmp = _styles_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(_styles, indent=1), "utf-8")
    os.replace(tmp, _styles_path)
    _styles_dirty = 0


def record_sample(cfg: dict, base_dir: Path, message: discord.Message, prefix: str):
    global _styles_dirty
    if not cfg.get("match_style") or message.author.bot:
        return
    text = (message.clean_content or "").strip()
    if len(text) < 2 or text.startswith(prefix):
        return
    entry = _styles_db(base_dir).setdefault(str(message.author.id), {"samples": []})
    entry["name"] = message.author.display_name
    entry["samples"].append(text[:300])
    del entry["samples"][:-MAX_SAMPLES]
    _styles_dirty += 1
    if _styles_dirty >= 10:
        _save_styles()


def list_styles(base_dir: Path) -> list:
    db = _styles_db(base_dir)
    return sorted(
        [{"id": uid, "name": e.get("name") or uid, "notes": e.get("profile"), "updated": e.get("updated"),
          "samples": len(e.get("samples", []))} for uid, e in db.items()],
        key=lambda x: -(x["updated"] or 0),
    )


def forget_style(base_dir: Path, user_id=None):
    db = _styles_db(base_dir)
    if user_id is None:
        db.clear()
    else:
        db.pop(str(user_id), None)
    _save_styles()


STYLE_SYSTEM = (
    "You study how a Discord user writes so a chatbot can mirror their style when it talks with them. "
    "Describe ONLY their writing style and conversational tone: capitalization, punctuation, typical message length, "
    "slang and abbreviations, emoji or emoticon habits, how much they swear, their humor and energy (hype, dry, chill, "
    "chaotic...). Write 4-7 short bullet points and include a few of their actual typical words or phrases as examples. "
    "Do not include personal details, judgments about them as a person, or guesses about sensitive things like age, "
    "location, health or identity."
)


async def style_notes(key: str, cfg: dict, base_dir: Path, message: discord.Message, usage: dict):
    user = message.author
    db = _styles_db(base_dir)
    entry = db.setdefault(str(user.id), {"samples": []})
    entry["name"] = user.display_name
    if entry.get("profile") and time.time() - entry.get("updated", 0) < STYLE_TTL:
        return entry["profile"]

    samples = list(entry.get("samples", []))
    if len(samples) < 25:
        found = []
        try:
            async for m in message.channel.history(limit=400, before=message):
                text = (m.clean_content or "").strip()
                if m.author.id == user.id and len(text) >= 2:
                    found.append(text[:300])
                    if len(found) >= 60:
                        break
        except discord.HTTPException:
            pass
        found.reverse()
        for t in found:
            if t not in samples:
                samples.insert(0, t)
        samples = samples[-MAX_SAMPLES:]
        entry["samples"] = samples
    if len(samples) < 5:
        return entry.get("profile")

    listing = "\n".join(f"- {t}" for t in samples[-60:])
    notes, used = await complete(key, cfg["model"], STYLE_SYSTEM,
                                 [{"role": "user", "content": f"Messages written by {user.display_name}:\n{listing}"}], 350)
    usage["input"] += int(used.get("input_tokens", 0))
    usage["output"] += int(used.get("output_tokens", 0))
    if notes:
        entry["profile"] = notes
        entry["updated"] = time.time()
        _save_styles()
        print(f"AI: made typing-style notes for {user} from {len(samples)} messages.")
    return entry.get("profile")


def system_prompt(cfg: dict, bot_name: str, where: str, people: dict = None, style=None) -> str:
    text = (
        f"You are {bot_name}, a Discord bot chatting in {where}.\n\n"
        "## Your character\n"
        f"{cfg['persona'].strip()}\n\n"
        "Fully commit to this character in every single reply: your word choice, slang, attitude, humor and "
        "opinions should all come from it. Don't sound like a generic, polite AI assistant, don't water the "
        "character down, and don't explain that you're playing a character. Match Discord's energy: short, "
        "casual messages, lowercase is fine, no customer-service phrases like 'How can I help you today?'.\n\n"
    )
    if style:
        name, notes = style
        text += (
            f"## How {name} types\n{notes.strip()}\n\n"
            f"When replying to {name}, write the way they write: mirror their capitalization, punctuation, slang, "
            "emoji habits, message length and energy, so it feels like you talk like them. Blend it with your "
            "character (keep its attitude and interests). Don't copy their messages word for word and never claim "
            "to be them.\n\n"
        )
    if people:
        text += "## People in this chat (name: how to ping them)\n" + "\n".join(
            f"- {name}: <@{uid}>" for uid, name in people.items()) + "\n\n"
    text += (
        "## Chat rules\n"
        "- Each user message starts with the sender's name ('name: message'). Never start your own replies with a name.\n"
        "- To ping someone, write their mention exactly like <@123456789> using the IDs above. Ping only when it "
        "makes sense, like when you're asked to or need someone's attention. Don't ping the person you're replying to "
        "just to answer them.\n"
        "- The earlier chat is only background. Reply ONLY to the last message (the one marked '>>> reply to this'), "
        "and only to the person who sent it. Don't answer, react to or call out other people's earlier messages, and "
        "don't talk to anyone else in your reply unless that person asks you to.\n"
        "- Write one single message with no blank lines: never press enter twice or split it into paragraphs. "
        "Keep it short like a real Discord message.\n"
        "- You can see images people send (they appear right after the message they came with). React to them "
        "naturally when they're relevant.\n"
        "- Keep replies under 1800 characters. Discord markdown is fine.\n"
        "- Never ping @everyone, @here or roles.\n"
        "- If someone sincerely asks whether you're a human, say you're an AI bot (you can stay in character while saying it)."
    )
    return text


def where_text(message: discord.Message) -> str:
    if message.guild is None:
        return f"a direct message with {message.author.display_name}"
    return f'the #{getattr(message.channel, "name", "chat")} channel of the Discord server "{message.guild.name}"'


def _is_image(a) -> bool:
    ctype = (getattr(a, "content_type", "") or "").split(";")[0]
    if ctype:
        return ctype in IMAGE_TYPES and (getattr(a, "size", 0) or 0) <= 5 * 1024 * 1024
    return a.filename.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp"))


def _image_block(url: str) -> dict:
    return {"type": "image", "source": {"type": "url", "url": url}}


def strip_images(msgs: list) -> list:
    out = []
    for msg in msgs:
        blocks = [b if b["type"] == "text" else {"type": "text", "text": "[image]"} for b in msg["content"]]
        out.append({"role": msg["role"], "content": blocks})
    return out


async def build_messages(bot, message: discord.Message, memory: int, vision: bool = True) -> list:
    items = []
    if memory > 1:
        async for m in message.channel.history(limit=memory - 1, before=message):
            items.append(m)
        items.reverse()
    items.append(message)

    allowed = set()
    ref = getattr(getattr(message, "reference", None), "resolved", None)
    if vision:
        candidates = [a.url for a in message.attachments if _is_image(a)]
        if ref is not None and getattr(ref, "attachments", None):
            candidates += [a.url for a in ref.attachments if _is_image(a)]
        for m in reversed(items[:-1]):
            if m.author.id != bot.user.id:
                candidates += [a.url for a in m.attachments if _is_image(a)]
        allowed = set(candidates[:MAX_IMAGES])

    msgs = []
    people = {}
    sent = set()
    for m in items:
        for u in [m.author, *getattr(m, "mentions", [])]:
            if not u.bot and u.id != bot.user.id:
                people[u.id] = u.display_name
        text = (m.clean_content or "").strip()
        images = [a.url for a in m.attachments if a.url in allowed]
        others = [a for a in m.attachments if a.url not in allowed]
        if images:
            text = (text + " " + " ".join("[image below]" for _ in images)).strip()
        if others:
            text = (text + " " + " ".join(f"[{'image' if _is_image(a) else 'attachment'}: {a.filename}]" for a in others)).strip()
        if not text and m.embeds:
            e = m.embeds[0]
            text = f"[embed: {e.title or ''} {e.description or ''}]".strip()
        if not text:
            continue
        if m.author.id == bot.user.id:
            role = "assistant"
            images = []
        elif m is message:
            role = "user"
            note = ""
            if ref is not None and getattr(ref, "author", None) is not None and ref.author.id != bot.user.id:
                note = f" (replying to {ref.author.display_name}: \"{(ref.clean_content or '')[:200]}\"" + \
                       (", which had an image" if any(a.url in allowed for a in getattr(ref, "attachments", [])) else "") + ")"
                images += [a.url for a in getattr(ref, "attachments", []) if a.url in allowed and a.url not in images]
            text = f"\n>>> reply to this, from {m.author.display_name}{note}:\n{text}"
        else:
            role = "user"
            text = f"{m.author.display_name}: {text}"
        images = [u for u in dict.fromkeys(images) if u not in sent]
        sent.update(images)
        blocks = [{"type": "text", "text": text}] + [_image_block(u) for u in images]
        if msgs and msgs[-1]["role"] == role:
            msgs[-1]["content"].extend(blocks)
        else:
            msgs.append({"role": role, "content": blocks})
    while msgs and msgs[0]["role"] == "assistant":
        msgs.pop(0)
    return msgs, people


_AT_NAME = re.compile(r"(?<![<\w])@([\w.]{2,32})")


def resolve_pings(text: str, guild, people: dict) -> str:
    by_name = {name.lower(): uid for uid, name in people.items()}

    def sub(match):
        word = match.group(1).rstrip(".")
        low = word.lower()
        if low in ("everyone", "here"):
            return match.group(0)
        uid = by_name.get(low)
        if uid is None and guild is not None:
            member = discord.utils.find(
                lambda x: low in (x.name.lower(), x.display_name.lower(), (getattr(x, "global_name", None) or "").lower()),
                guild.members,
            )
            uid = member.id if member else None
        if uid is None:
            return match.group(0)
        return f"<@{uid}>" + match.group(1)[len(word):]

    return _AT_NAME.sub(sub, text)


def split_text(text: str, size: int = 1900) -> list:
    chunks = []
    while len(text) > size:
        cut = text.rfind("\n", 0, size)
        if cut < size // 2:
            cut = text.rfind(" ", 0, size)
        if cut < size // 2:
            cut = size
        chunks.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    if text:
        chunks.append(text)
    return chunks


def should_reply(cfg: dict, bot, message: discord.Message) -> bool:
    if not cfg["enabled"] or message.author.bot:
        return False
    if message.guild is None:
        return cfg["in_dms"]
    if message.channel.id in cfg["channels"]:
        return True
    if cfg["on_mention"]:
        if bot.user in message.mentions:
            return True
        ref = message.reference.resolved if message.reference else None
        if isinstance(ref, discord.Message) and ref.author.id == bot.user.id:
            return True
    return False


async def respond(bot, store, base_dir: Path, message: discord.Message):
    cfg = config(store)
    key = read_key(base_dir)
    if not key or not cfg["model"]:
        status["last_error"] = "Add your Anthropic API key and pick a model in the AI tab."
        return

    now = time.monotonic()
    if now - _cooldowns.get(message.author.id, -1e9) < cfg["cooldown"]:
        return
    _cooldowns[message.author.id] = now

    usage = usage_today(store)
    if cfg["daily_limit"] and usage["replies"] >= cfg["daily_limit"]:
        notice_key = (date.today().isoformat(), message.channel.id)
        if notice_key not in _limit_notice:
            _limit_notice.add(notice_key)
            try:
                await message.reply("I've hit my chat limit for today. Try again tomorrow!", mention_author=False)
            except discord.HTTPException:
                pass
        return

    where = where_text(message)
    try:
        async with message.channel.typing():
            style = None
            if cfg.get("match_style"):
                try:
                    notes = await style_notes(key, cfg, base_dir, message, usage)
                    if notes:
                        style = (message.author.display_name, notes)
                except AIError as e:
                    print(f"AI: couldn't make style notes: {e}")
            msgs, people = await build_messages(bot, message, cfg["memory"], cfg.get("vision", True))
            if not msgs:
                return
            prompt = system_prompt(cfg, bot.user.display_name, where, people, style)
            try:
                text, used = await complete(key, cfg["model"], prompt, msgs, cfg["max_tokens"])
            except AIError as e:
                has_images = any(b["type"] == "image" for msg in msgs for b in msg["content"])
                if not has_images or not re.search(r"image|url|media|download|fetch", str(e), re.I):
                    raise
                print(f"AI: couldn't load an image ({e}), answering without it.")
                text, used = await complete(key, cfg["model"], prompt, strip_images(msgs), cfg["max_tokens"])
    except AIError as e:
        status["last_error"] = str(e)
        print(f"AI error: {e}")
        return
    except discord.HTTPException as e:
        status["last_error"] = f"Discord error while reading the chat: {e}"
        print(status["last_error"])
        return

    if not text:
        return
    text = re.sub(r"\n[ \t]*\n+", "\n", text.strip())
    text = resolve_pings(text, message.guild, people)
    pings = discord.AllowedMentions(everyone=False, roles=False, users=True, replied_user=False)
    try:
        for i, chunk in enumerate(split_text(text)):
            if i == 0:
                await message.reply(chunk, mention_author=False, allowed_mentions=pings)
            else:
                await message.channel.send(chunk, allowed_mentions=pings)
    except discord.HTTPException as e:
        status["last_error"] = f"Couldn't send the reply: {e}"
        print(status["last_error"])
        return

    usage["replies"] += 1
    usage["input"] += int(used.get("input_tokens", 0))
    usage["output"] += int(used.get("output_tokens", 0))
    store.save()
    status["last_error"] = None
    status["recent"].appendleft({
        "time": time.time(),
        "user": message.author.display_name,
        "where": where,
        "prompt": message.clean_content[:300],
        "reply": text[:600],
        "tokens": int(used.get("input_tokens", 0)) + int(used.get("output_tokens", 0)),
    })
    print(f"AI replied to {message.author} in {where} ({used.get('input_tokens', 0)} in / {used.get('output_tokens', 0)} out tokens)")


async def try_it(store, base_dir: Path, bot_name: str, text: str) -> dict:
    cfg = config(store)
    key = read_key(base_dir)
    if not key:
        raise AIError("Add your Anthropic API key first.")
    if not cfg["model"]:
        raise AIError("Pick a model first.")
    reply, used = await complete(
        key, cfg["model"], system_prompt(cfg, bot_name, "a test chat inside the bot's control panel"),
        [{"role": "user", "content": f"you: {text}"}], cfg["max_tokens"],
    )
    return {"reply": reply, "tokens": int(used.get("input_tokens", 0)) + int(used.get("output_tokens", 0))}
