import asyncio
import copy
import io
import time

import random
import re

import discord

import ui
from discord import app_commands
from discord.ext import commands, tasks

import embeds
import style
import owners

m = None

DEFAULTS = {
    "category": None, "staff_roles": [], "log_channel": None, "ask_reason": True, "max_open": 0,
    "dm_transcript": True, "ping_staff": True, "name": "ticket-{number}", "counter": 0,
    "welcome": "Hey {user}, thanks for opening a ticket! Staff will be with you soon.\n**Reason:** {reason}",
    "types": [], "panel_style": "global", "menu_placeholder": "Pick what you need help with…",
    "panels": [],
    "panel_posts": [],
    "auto_replies": [],
    "counters": {}, "type_categories": {}, "type_logs": {},
    "open_cooldown": 0,
    "claim_rename": False,
    "ping_opener": True,
    "commands": [],
    "ratings": True,
    "show_claim": True, "staff_close_only": False, "auto_close_hours": 0, "unpaid_close_minutes": 0, "required_roles": [],
    "panel": {"title": "Need help?", "description": "Press the button below to open a private ticket with the staff team.",
              "color": "#e0569c", "button_label": "Open ticket", "button_emoji": "🎫", "image": ""},
}


def cfg(guild_id: int) -> dict:
    g = m.store.guild(guild_id)
    c = g.setdefault("tickets", {})
    if not c.get("_no_limit"):
        c["max_open"] = 0
        c["_no_limit"] = True
    if not c.get("_menu_default"):
        c["panel_style"] = "global"
        c["_menu_default"] = True
    for k, v in DEFAULTS.items():
        if k not in c:
            c[k] = copy.deepcopy(v)
        elif isinstance(v, dict):
            for kk, vv in v.items():
                c[k].setdefault(kk, copy.deepcopy(vv))
    return c


def blacklist(guild_id: int) -> dict:
    return m.store.guild(guild_id).setdefault("blacklist", {})


def is_blacklisted(guild_id: int, user_id: int) -> bool:
    return str(user_id) in blacklist(guild_id)


def blacklist_add(guild_id: int, user_id: int, reason: str = "", by: int = 0) -> dict:
    e = {"reason": (reason or "").strip()[:300], "by": int(by or 0), "at": time.time()}
    blacklist(guild_id)[str(user_id)] = e
    hist = m.store.guild(guild_id).setdefault("blacklist_history", [])
    hist.append({"user": int(user_id), "reason": e["reason"], "by": e["by"], "at": e["at"], "removed_at": 0})
    del hist[:-500]
    m.store.save()
    return e


def blacklist_remove(guild_id: int, user_id: int) -> bool:
    gone = blacklist(guild_id).pop(str(user_id), None)
    if gone is not None:
        hist = m.store.guild(guild_id).setdefault("blacklist_history", [])
        for h in reversed(hist):
            if int(h.get("user") or 0) == int(user_id) and not h.get("removed_at"):
                h["removed_at"] = time.time()
                break
        m.store.save()
    return gone is not None


def open_tickets(guild_id: int) -> dict:
    return m.store.guild(guild_id).setdefault("tickets_open", {})


def ticket_of(channel) -> dict:
    if getattr(channel, "guild", None) is None:
        return None
    return open_tickets(channel.guild.id).get(str(channel.id))


def open_type_tickets(guild, user_id: int, type_id) -> list:
    return [cid for cid, t in open_tickets(guild.id).items()
            if t["user"] == user_id and t.get("type") == type_id and guild.get_channel(int(cid))]


def is_staff(member: discord.Member) -> bool:
    c = cfg(member.guild.id)
    p = member.guild_permissions
    return p.administrator or p.manage_channels or owners.is_helper(member) or any(r.id in c["staff_roles"] for r in member.roles)


def _color(value):
    try:
        return int(str(value or "").lstrip("#"), 16)
    except ValueError:
        return m.COLOR


BUTTON_STYLES = {"blurple": discord.ButtonStyle.primary, "grey": discord.ButtonStyle.secondary,
                 "green": discord.ButtonStyle.success, "red": discord.ButtonStyle.danger}


def get_type(guild_id: int, tid):
    return next((t for t in cfg(guild_id)["types"] if t.get("id") == tid), None)


_CUSTOM_EMOJI_RE = re.compile(r"^<(?P<animated>a)?:(?P<name>[A-Za-z0-9_]{2,32}):(?P<id>\d{15,25})>$")


def _emoji(value, guild=None):
    value = (value or "").strip()
    if not value:
        return None
    found = _CUSTOM_EMOJI_RE.match(value)
    if found:
        return discord.PartialEmoji(name=found.group("name"), id=int(found.group("id")),
                                    animated=bool(found.group("animated")))
    if value.isdigit():
        found_emoji = None
        if guild is not None:
            getter = getattr(guild, "get_emoji", None)
            found_emoji = getter(int(value)) if callable(getter) else next(
                (e for e in getattr(guild, "emojis", []) or [] if getattr(e, "id", None) == int(value)), None)
        if found_emoji is None:
            return None
        return discord.PartialEmoji(name=found_emoji.name, id=found_emoji.id,
                                    animated=getattr(found_emoji, "animated", False))
    if "<" in value or ">" in value:
        return None
    try:
        parsed = discord.PartialEmoji.from_str(value)
    except Exception:
        return None
    if parsed is None or parsed.id is not None:
        return parsed
    name = parsed.name or ""
    if name.isascii():
        return None
    return parsed


def _emoji_text(value):
    value = (value or "").strip()
    if not value or "<" in value or ">" in value or value.isdigit():
        return ""
    if not any(ord(ch) > 127 for ch in value):
        return ""
    return value


def get_panel(guild_id: int, pid):
    if not pid:
        return None
    low = str(pid).lower().strip()
    return next((p for p in cfg(guild_id)["panels"] if p["id"] == low or p.get("name", "").lower() == low), None)


def panel_message(guild: discord.Guild, pid: str = None) -> dict:
    c = cfg(guild.id)
    xp = get_panel(guild.id, pid)
    p = xp or c["panel"]
    title, desc = (p.get("title") or "").strip()[:256], (p.get("description") or "").strip()[:3800]
    kids = []
    if title:
        kids.append(discord.ui.TextDisplay(f"### {title}"))
    if desc:
        if title:
            kids.append(ui.divider())
        kids.append(discord.ui.TextDisplay(desc))
    if (p.get("image") or "").startswith("http"):
        kids.append(ui.gallery(p["image"]))
    types = c["types"]
    if xp and xp.get("types"):
        wanted = xp["types"]
        types = sorted([t for t in c["types"] if t["id"] in wanted], key=lambda t: wanted.index(t["id"]))
    style_ = (xp or {}).get("style") or c["panel_style"]
    if style_ not in ("menu", "buttons"):
        style_ = "menu" if ui.effective_style() == "dropdown" else "buttons"
    placeholder = ((xp or {}).get("placeholder") or c["menu_placeholder"] or "Pick one…")[:150]
    if types and style_ == "menu":
        opts = [discord.SelectOption(label=t["label"][:100] or "Ticket", value=t["id"], description=(t.get("description") or None) and t["description"][:100],
                                     emoji=_emoji(t.get("emoji"), guild)) for t in types[:25]]
        kids.append(discord.ui.ActionRow(TypeMenu(opts, placeholder, xp["id"] if xp else None)))
    elif types:
        btns = [TypeButton(t["id"], t["label"][:80] or "Open ticket", _emoji(t.get("emoji"), guild),
                           BUTTON_STYLES.get(t.get("style"), discord.ButtonStyle.primary)) for t in types[:25]]
        for i in range(0, len(btns), 5):
            kids.append(discord.ui.ActionRow(*btns[i:i + 5]))
    else:
        kids.append(discord.ui.ActionRow(OpenButton((c["panel"].get("button_label") or "Open ticket")[:80],
                                                    _emoji(c["panel"].get("button_emoji"), guild))))
    if not title and not desc and len(kids) == 1:
        kids.insert(0, discord.ui.TextDisplay("### tickets"))
    v = discord.ui.LayoutView(timeout=None)
    v.add_item(ui.container(*kids, accent=_color(p.get("color") or c["panel"]["color"])))
    return {"view": v}


def _posts(guild_id, pid):
    xp = get_panel(guild_id, pid)
    return xp.setdefault("posts", []) if xp else cfg(guild_id).setdefault("panel_posts", [])


async def post_panel(guild, channel, pid: str = None):
    msg = await channel.send(**panel_message(guild, pid))
    posts = _posts(guild.id, pid)
    posts.append([channel.id, msg.id])
    del posts[:-10]
    m.store.save()
    return msg


async def refresh_panels(guild) -> int:
    done = 0
    c = cfg(guild.id)
    for pid in [None] + [p["id"] for p in c["panels"]]:
        posts = _posts(guild.id, pid)
        keep = []
        for ch_id, msg_id in posts:
            ch = guild.get_channel(ch_id)
            if ch is None:
                continue
            try:
                await ch.get_partial_message(msg_id).edit(content=None, attachments=[], **panel_message(guild, pid))
                keep.append([ch_id, msg_id])
                done += 1
            except discord.NotFound:
                continue
            except discord.HTTPException as ex:
                if not ui.is_v2_error(ex):
                    keep.append([ch_id, msg_id])
                    continue
                try:
                    new = await ch.send(**panel_message(guild, pid))
                    keep.append([ch_id, new.id])
                    done += 1
                    try:
                        await ch.get_partial_message(msg_id).delete()
                    except discord.HTTPException:
                        pass
                except discord.HTTPException:
                    keep.append([ch_id, msg_id])
        posts[:] = keep
    m.store.save()
    return done


def can_open(member: discord.Member, ttype: dict = None):
    guild = member.guild
    if is_blacklisted(guild.id, member.id):
        return "you are blacklisted from buying, so you can't open tickets."
    c = cfg(guild.id)
    ttype = ttype or {}
    staff = is_staff(member)
    tneed = [r for r in (guild.get_role(i) for i in ttype.get("required_roles") or []) if r]
    if tneed and not any(r in member.roles for r in tneed) and not staff:
        return f"**{ttype.get('label', 'This option')}** needs " + " or ".join(f"**@{r.name}**" for r in tneed) + "."
    if ttype.get("max_open"):
        same = [cid for cid, t in open_tickets(guild.id).items()
                if t["user"] == member.id and t.get("type") == ttype.get("id") and guild.get_channel(int(cid))]
        if len(same) >= ttype["max_open"]:
            return f"You already have an open **{ttype.get('label', 'ticket')}** ticket: <#{same[0]}>"
    cool = c.get("open_cooldown") or 0
    last = m.store.guild(guild.id).setdefault("tickets_last_open", {}).get(str(member.id), 0)
    if cool and not staff and time.time() - last < cool * 60:
        left = int(cool * 60 - (time.time() - last))
        return f"You can open another ticket in {max(1, left // 60)} minute{'s' if left >= 120 else ''}."
    need = [guild.get_role(r) for r in c["required_roles"]]
    need = [r for r in need if r]
    if need and not any(r in member.roles for r in need) and not is_staff(member):
        return "You need " + " or ".join(f"**@{r.name}**" for r in need) + " to open a ticket."
    mine = [cid for cid, t in open_tickets(guild.id).items() if t["user"] == member.id and guild.get_channel(int(cid))]
    if c.get("max_open") and len(mine) >= c["max_open"]:
        return f"You already have an open ticket: <#{mine[0]}>"
    return None


MAX_QUESTIONS = 25


def add_answer_fields(lines: list, answers, budget: int = 4800, limit: int = 25):
    used = 0
    for i, (q, a) in enumerate(answers):
        name = q[:250] if q else "​"
        value = (a or "-# left empty")[:1024]
        line = f"{name}; {value}"
        if len(lines) >= limit or used + len(line) > budget:
            return list(answers[i:])
        lines.append(line)
        used += len(line)
    return []


async def roomy_category(category: discord.CategoryChannel) -> discord.CategoryChannel:
    if len(category.channels) < 50:
        return category
    return await next_roomy_category(category)


async def next_roomy_category(category: discord.CategoryChannel) -> discord.CategoryChannel:
    guild = category.guild
    base = re.sub(r"\s+\d+$", "", category.name)
    mt = re.search(r"\s(\d+)$", category.name)
    start = int(mt.group(1)) + 1 if mt and base != category.name else 2
    for n in range(start, 20):
        name = f"{base} {n}"
        cat = discord.utils.get(guild.categories, name=name)
        if cat is None:
            try:
                return await guild.create_category(name, overwrites=category.overwrites, position=category.position + 1,
                                                   reason="Ticket category full (50 channels)")
            except discord.HTTPException:
                return None
        if len(cat.channels) < 50:
            return cat
    return None


TEXT_BUDGET = 3700


def answer_blocks(answers) -> list:
    return [f"**{(q or 'question')[:250]}**\n{(a or '-# left empty')[:1024]}" for q, a in answers]


def welcome_layouts(guild, member, number, ttype, welcome, reason, answers, pings, show_claim=True):
    kind = f"{_emoji_text(ttype.get('emoji'))} {ttype['label']}".strip() if ttype.get("label") else "ticket"
    head = (f"### #{number:04d} // {kind}\n"
            f"-# opened by {member.mention} // <t:{int(time.time())}:R>")
    foot = f"-# {guild.name} // close with the button or {m.PREFIX}close"
    acc = _color(ttype.get("color") or cfg(guild.id)["panel"]["color"])
    blocks = answer_blocks(answers) if answers else ([f"**reason**\n{reason[:1024]}"] if reason else [])
    used = len(head) + len(foot) + len(pings) + len(welcome[:3000])
    shown = []
    while blocks and used + len(blocks[0]) + 2 < TEXT_BUDGET:
        used += len(blocks[0]) + 2
        shown.append(blocks.pop(0))
    kids = [discord.ui.Section(discord.ui.TextDisplay(head), accessory=discord.ui.Thumbnail(member.display_avatar.url))]
    if welcome:
        kids += [ui.divider(), discord.ui.TextDisplay(welcome[:3000])]
    if shown:
        kids += [ui.divider(), discord.ui.TextDisplay("\n\n".join(shown))]
    buttons = [CloseButton()] + ([ClaimButton()] if show_claim else [])
    kids += [ui.divider(), discord.ui.ActionRow(*buttons), discord.ui.TextDisplay(foot)]
    first = discord.ui.LayoutView(timeout=None)
    if pings:
        first.add_item(discord.ui.TextDisplay(pings))
    first.add_item(ui.container(*kids, accent=acc))
    more = []
    while blocks:
        part, size = [], 0
        while blocks and size + len(blocks[0]) + 2 < TEXT_BUDGET:
            size += len(blocks[0]) + 2
            part.append(blocks.pop(0))
        if not part:
            part.append(blocks.pop(0)[:TEXT_BUDGET])
        v = discord.ui.LayoutView(timeout=None)
        v.add_item(ui.container(discord.ui.TextDisplay(f"### #{number:04d} // answers (continued)"), ui.divider(),
                                discord.ui.TextDisplay("\n\n".join(part)), accent=acc))
        more.append(v)
    return first, more


TYPE_NAME_PREFIXES = {"robux": "robux", "limited": "limiteds", "cashout": "cashout", "proxy": "proxy",
                      "pass": "pass", "bundle": "bundle", "giftcard": "giftcard", "auction": "auction",
                      "giveaway": "giveaway"}


def type_name_prefix(ttype: dict):
    prefix = TYPE_NAME_PREFIXES.get(str(ttype.get("id") or "").lower())
    if prefix:
        return prefix
    label = "".join(ch for ch in str(ttype.get("label") or "").lower() if ch.isalnum())
    return TYPE_NAME_PREFIXES.get(label)


async def create_ticket(member: discord.Member, reason: str = "", ttype: dict = None, answers=None):
    guild = member.guild
    c = cfg(guild.id)
    ttype = ttype or {}
    problem = can_open(member, ttype)
    if problem:
        return None, problem
    answers = answers or []
    cat_id = c.get("type_categories", {}).get(ttype.get("id")) or ttype.get("category") or c["category"]
    category = guild.get_channel(cat_id) if cat_id else None
    if category is not None and not isinstance(category, discord.CategoryChannel):
        category = None
    if category is not None:
        category = await roomy_category(category)
    prefix = type_name_prefix(ttype)
    if prefix:
        counters = c.setdefault("counters", {})
        if prefix not in counters:
            counters[prefix] = int(c.get("counter") or 0)
        counters[prefix] += 1
        number = counters[prefix]
    else:
        c["counter"] += 1
        number = c["counter"]
    if prefix:
        name = f"{prefix}-{number:04d}"
    else:
        name = embeds.fill_vars(ttype.get("name") or c["name"] or "ticket-{number}",
                                {"number": f"{number:04d}", "user.name": member.name, "user.display": member.display_name,
                                 "user.id": member.id, "type": ttype.get("label", "ticket")})
    name = "".join(ch for ch in name.lower().replace(" ", "-") if ch.isalnum() or ch in "-_")[:90] or f"ticket-{number}"
    overwrites = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        member: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True,
                                            attach_files=True, embed_links=True),
        guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True,
                                              manage_channels=True, manage_messages=True, embed_links=True, attach_files=True),
    }
    staff = [r for r in (guild.get_role(i) for i in dict.fromkeys(c["staff_roles"] + list(ttype.get("staff_roles") or []))) if r]
    for role in staff:
        overwrites[role] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True,
                                                       attach_files=True, manage_messages=True)
    topic = ((f"{ttype['label']} · " if ttype.get("label") else "") + f"Ticket #{number} for {member} ({member.id})")[:1000]

    async def _make(cat):
        return await guild.create_text_channel(name, category=cat, overwrites=overwrites, topic=topic,
                                               reason=f"Ticket opened by {member}")
    try:
        channel = await _make(category)
    except discord.Forbidden:
        return None, "I don't have permission to make channels. Give my role **Manage Channels** and **Manage Roles**."
    except discord.HTTPException as e:
        if category is None:
            return None, f"Couldn't create the ticket: {e.text or e}"
        nxt = await next_roomy_category(category)
        if nxt is None:
            return None, f"Couldn't create the ticket: {e.text or e}"
        try:
            channel = await _make(nxt)
        except discord.Forbidden:
            return None, "I don't have permission to make channels. Give my role **Manage Channels** and **Manage Roles**."
        except discord.HTTPException as e2:
            return None, f"Couldn't create the ticket: {e2.text or e2}"
    if not reason and answers:
        reason = next((a for _, a in answers if a), "")
    open_tickets(guild.id)[str(channel.id)] = {"user": member.id, "opened": time.time(), "number": number,
                                               "reason": reason[:1000], "claimed": None, "type": ttype.get("id"),
                                               "type_label": ttype.get("label"), "answers": [list(x) for x in answers][:MAX_QUESTIONS]}
    m.store.save()
    m.store.guild(guild.id).setdefault("tickets_last_open", {})[str(member.id)] = time.time()
    values = embeds.member_vars(member, guild, {"reason": reason or "Not given", "number": number, "type": ttype.get("label", "ticket")})
    welcome = embeds.fill_vars(ttype.get("welcome") or c["welcome"], values).strip()
    ping_roles = [r for r in (guild.get_role(i) for i in ttype.get("ping_roles") or []) if r]
    pings = (member.mention if c.get("ping_opener", True) else "") \
        + ("".join(f" {r.mention}" for r in staff) if c["ping_staff"] else "") \
        + "".join(f" {r.mention}" for r in ping_roles if r not in staff or not c["ping_staff"])
    first, more = welcome_layouts(guild, member, number, ttype, welcome, reason, answers[:MAX_QUESTIONS], pings.strip(),
                                  show_claim=c["show_claim"])
    await channel.send(view=first, allowed_mentions=discord.AllowedMentions(users=True, roles=True))
    for extra in more:
        try:
            await channel.send(view=extra, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            break
    print(f"Ticket #{number} opened by {member} in {guild.name}.")
    import modtools
    await modtools.log(guild, "actions", "🎫 Ticket opened", f"{member.mention} opened {channel.mention}", m.GREEN,
                       [("Type", ttype.get("label"), True), ("Reason", reason, False)])
    return channel, None


def transcript_pages(msgs, guild, number, staff_ids=(), opener_id=None) -> list:
    import transcript_html
    color = _color(cfg(guild.id)["panel"]["color"])
    chunks, cur, last = [], "", None
    staff_ids = set(staff_ids)
    PAGE = 3900

    def flush():
        nonlocal cur
        if cur.strip():
            chunks.append(cur[:3900])
        cur = ""

    def who(msg):
        a = msg.author
        tag = " `bot`" if a.bot else (" `staff`" if a.id in staff_ids else (" `opener`" if a.id == opener_id else ""))
        return f"**{discord.utils.escape_markdown(a.display_name)}**{tag} <t:{int(msg.created_at.timestamp())}:t>\n"
    for msg in transcript_html.clean_messages(msgs, m.PREFIX):
        bits = []
        if msg.content:
            bits.append(msg.content)
        for em in msg.embeds:
            inner = " // ".join(x for x in [em.title or "", (em.description or "").replace("\n", " ")] if x).strip()
            if len(inner) > 300:
                inner = inner[:297] + "…"
            if inner:
                bits.append("> " + inner)
        for at in msg.attachments:
            bits.append(f"[{at.filename}]({at.url})")
        if not bits:
            continue
        text = "\n".join(bits)
        head = "" if last == msg.author.id else who(msg)
        last = msg.author.id
        block = head + text + "\n"
        if head and cur:
            block = "\n" + block
        if len(cur) + len(block) > PAGE:
            flush()
            block = who(msg) + text + "\n"
        while len(block) > PAGE:
            cur += block[:PAGE]
            flush()
            block = block[PAGE:]
        cur += block
    flush()
    pages = []
    total = len(chunks)
    for start in range(0, total, 5):
        v = discord.ui.LayoutView(timeout=None)
        for i, chunk in enumerate(chunks[start:start + 5], start + 1):
            body = chunk.rstrip() + f"\n-# ticket #{number} transcript // page {i} of {total}"
            v.add_item(ui.container(discord.ui.TextDisplay(body[:4000]), accent=color))
        pages.append(v)
    return pages


async def send_pages(dest, pages, limit_msgs: int = 40):
    for v in pages[:limit_msgs]:
        await dest.send(view=v, allowed_mentions=discord.AllowedMentions.none())


async def transcript(channel: discord.TextChannel, counts: dict = None) -> str:
    lines = [f"Transcript of #{channel.name} ({channel.guild.name}) – saved {time.strftime('%Y-%m-%d %H:%M')}", ""]
    opener = (ticket_of(channel) or {}).get("user")
    async for msg in channel.history(limit=5000, oldest_first=True):
        if counts is not None and not msg.author.bot and msg.author.id != opener and isinstance(msg.author, discord.Member) \
                and is_staff(msg.author):
            counts[msg.author.id] = counts.get(msg.author.id, 0) + 1
        when = msg.created_at.strftime("%Y-%m-%d %H:%M")
        text = msg.content or ""
        for e in msg.embeds:
            text += f" [embed: {e.title or ''} {e.description or ''}]".rstrip()
        for a in msg.attachments:
            text += f" [file: {a.url}]"
        lines.append(f"[{when}] {msg.author} : {text.strip()}")
    return "\n".join(lines)


MEDIA_EACH = 3_000_000
MEDIA_TOTAL = 5_000_000


async def save_media(msgs, guild):
    import transcript_html
    files, avatars, total = {}, {}, 0
    for msg in msgs:
        for at in msg.attachments:
            ct = at.content_type or ""
            if not ct.startswith("image/") or (at.size or 0) > MEDIA_EACH or total + (at.size or 0) > MEDIA_TOTAL:
                continue
            try:
                data = await asyncio.wait_for(at.read(), 10)
            except (discord.HTTPException, asyncio.TimeoutError):
                continue
            total += len(data)
            files[at.url] = transcript_html.data_uri(data, ct)
    seen = {}
    for msg in msgs:
        seen.setdefault(msg.author.id, msg.author)
    for uid, a in list(seen.items())[:40]:
        try:
            data = await asyncio.wait_for(a.display_avatar.replace(size=64, format="png").read(), 6)
            avatars[uid] = transcript_html.data_uri(data, "image/png")
        except (discord.HTTPException, asyncio.TimeoutError, ValueError, AttributeError):
            pass
    if guild.icon:
        try:
            data = await asyncio.wait_for(guild.icon.replace(size=128, format="png").read(), 6)
            avatars["guild"] = transcript_html.data_uri(data, "image/png")
        except (discord.HTTPException, asyncio.TimeoutError, ValueError):
            pass
    return files, avatars


def summary_layout(rec: dict, links: bool = True) -> discord.ui.LayoutView:
    import transcript_html
    rows = [("opened by", f"<@{rec['user']}>"), ("closed by", f"<@{rec['closer']}>" if rec.get("closer") else "?"),
            ("claimed by", f"<@{rec['claimed']}>" if rec.get("claimed") else "nobody"),
            ("messages", str(rec.get("messages", "?")))]
    helpers = [f"<@{x}>" for x in rec.get("staff", []) if x != rec.get("claimed")]
    if helpers:
        rows.append(("staff who helped", " ".join(helpers[:10])))
    sub = f"{(rec.get('type') or 'ticket').lower()} // open for {transcript_html.duration(rec['closed'] - rec['opened'])}"
    kids = [discord.ui.TextDisplay(ui.heading(f"ticket #{rec['n']} // closed", sub, icon_name="ticket")),
            ui.divider(), discord.ui.TextDisplay(style.lower(ui.rows_text(rows)))]
    answers = [tuple(x) for x in rec.get("answers") or []]
    if answers:
        blocks = answer_blocks(answers[:12])
        if len(answers) > 12:
            blocks.append(f"-# +{len(answers) - 12} more in the transcript")
        kids += [ui.divider(), discord.ui.TextDisplay("\n\n".join(blocks)[:2400])]
    elif rec.get("reason"):
        kids += [ui.divider(), discord.ui.TextDisplay(f"**reason**\n{rec['reason'][:1000]}")]
    if rec.get("close_reason"):
        kids.append(discord.ui.TextDisplay(f"**close reason**\n{rec['close_reason'][:500]}"))
    if rec.get("stars"):
        rating = f"**rating** {stars_text(rec['stars'])}" + (f"\n> {rec['feedback'][:300]}" if links and rec.get("feedback") else "")
        kids.append(discord.ui.TextDisplay(rating))
    if rec.get("file"):
        kids.append(discord.ui.File(f"attachment://{rec['file']}"))
    buttons = []
    if links and rec.get("thread"):
        buttons.append(ui.link("open chat", rec["thread"], "chat"))
    if links:
        buttons.append(discord.ui.Button(label=f"opener's id {rec['user']}", disabled=True, style=discord.ButtonStyle.secondary))
    if buttons:
        kids.append(discord.ui.ActionRow(*buttons))
    kids.append(discord.ui.TextDisplay("-# " + ("the chat is in the thread below // open the .html file to search it" if links
                                               else "open the .html file to read the whole chat")))
    v = discord.ui.LayoutView(timeout=None)
    v.add_item(ui.container(*kids, accent=0x80848E))
    return v


def archive(guild_id: int) -> list:
    return m.store.guild(guild_id).setdefault("ticket_archive", [])


def archive_add(guild_id: int, rec: dict):
    lst = archive(guild_id)
    lst.append(rec)
    if len(lst) > 3000:
        del lst[:len(lst) - 3000]
    m.store.save()


def archive_find(guild, query: str) -> list:
    q = (query or "").strip()
    lst = list(reversed(archive(guild.id)))
    if not q:
        return lst
    mt = re.fullmatch(r"#?(\d{1,7})", q)
    if mt:
        return [r for r in lst if r["n"] == int(mt.group(1))]
    mt = re.fullmatch(r"<@!?(\d+)>|(\d{15,20})", q)
    if mt:
        uid = int(mt.group(1) or mt.group(2))
        return [r for r in lst if r["user"] == uid or uid in (r.get("staff") or []) or r.get("claimed") == uid or r.get("closer") == uid]
    low = q.lower().lstrip("@")
    member = discord.utils.find(lambda x: x.name.lower() == low or x.display_name.lower() == low, guild.members)
    if member:
        return [r for r in lst if r["user"] == member.id or member.id in (r.get("staff") or []) or r.get("claimed") == member.id]
    return [r for r in lst if low in (r.get("user_name") or "").lower() or low in (r.get("type") or "").lower()
            or low in (r.get("reason") or "").lower() or low in (r.get("close_reason") or "").lower()]


async def rating_to_log(guild_id: int, r: dict):
    rec = next((x for x in reversed(archive(guild_id)) if x["n"] == r.get("ticket")), None)
    if not rec:
        return
    rec["stars"] = r.get("stars")
    rec["feedback"] = (r.get("feedback") or "")[:300]
    m.store.save()
    guild = m.bot.get_guild(guild_id)
    ch = guild.get_channel(rec.get("channel")) if guild and rec.get("channel") else None
    if not ch:
        return
    try:
        msg = await ch.fetch_message(rec["message"])
        await msg.edit(view=summary_layout(rec))
    except (discord.HTTPException, IndexError, KeyError):
        pass


def linked_orders(guild_id: int, t: dict) -> list:
    import limiteds
    import robuxshop
    import shop
    out = []
    for kind, key, source in (("shop", "shop_order", shop.orders(guild_id)),
                              ("robux", "robux_order", robuxshop.orders(guild_id)),
                              ("limited", "limited_order", limiteds.orders(guild_id))):
        oid = (t or {}).get(key)
        if oid and source.get(oid) is not None:
            out.append((kind, oid, source[oid]))
    return out


async def auto_vouch_for_ticket(guild, t: dict):
    try:
        import vouch
        for kind, oid, o in linked_orders(guild.id, t):
            if o.get("status") == "paid" and not o.get("test"):
                await vouch.auto_vouch_for_order(guild, oid, int(o["user"]))
    except Exception as ex:
        print(f"Tickets: auto vouch failed: {ex!r}")


async def cancel_unpaid_order(guild, kind: str, oid: str, o: dict):
    import crypto
    try:
        await crypto.cancel_for_order(shop_order=oid if kind == "shop" else None,
                                      robux_order=oid if kind == "robux" else None,
                                      limited_order=oid if kind == "limited" else None,
                                      sub_order=oid if kind == "shop" else None)
    except Exception as ex:
        print(f"Tickets: crypto cancel for order {oid} failed: {ex!r}")
    if kind == "limited":
        import limiteds
        limiteds._release(guild.id, o)
        o["status"] = "expired"
        m.store.save()
        try:
            await limiteds.refresh_stock(guild)
            await limiteds.refresh_panel(guild)
        except Exception as ex:
            print(f"Tickets: limiteds refresh after unpaid close of {oid} failed: {ex!r}")
    elif kind == "shop" and o.get("kind") == "bundle":
        import limiteds
        limiteds._release(guild.id, o)
        o["status"] = "cancelled"
        m.store.save()
        try:
            await limiteds.refresh_stock(guild)
            await limiteds.refresh_panel(guild)
        except Exception as ex:
            print(f"Tickets: limiteds refresh after unpaid bundle close of {oid} failed: {ex!r}")
    else:
        o["status"] = "cancelled"
        m.store.save()


async def close_unpaid_ticket(guild, channel, t: dict, minutes: int) -> bool:
    refs = linked_orders(guild.id, t)
    if not refs:
        return False
    if any(o.get("status") != "pending" for _, _, o in refs):
        return False
    now = time.time()
    if any(now - float(o.get("created") or t.get("opened") or now) < minutes * 60 for _, _, o in refs):
        return False
    for kind, oid, o in refs:
        await cancel_unpaid_order(guild, kind, oid, o)
    await close_ticket(channel, guild.me, f"No payment after {minutes} minutes",
                       notice=f"this ticket was closed because no payment was confirmed within {minutes} minutes.")
    return True


async def close_ticket(channel: discord.TextChannel, closer, reason: str = "", notice: str = ""):
    guild = channel.guild
    t = ticket_of(channel)
    if t is None:
        return "This isn't a ticket."
    c = cfg(guild.id)
    try:
        body = f"Closing this ticket in 5 seconds… (by {closer.mention})"
        if notice:
            body = f"{notice}\n\n{body}"
        await channel.send(view=ui.card("closing", body, kind="warn"))
    except discord.HTTPException:
        pass
    helpers = {}
    opener = guild.get_member(t["user"]) or m.bot.get_user(t["user"])
    try:
        msgs = [msg async for msg in channel.history(limit=5000, oldest_first=True)]
    except discord.HTTPException:
        msgs = []
    for msg in msgs:
        if not msg.author.bot and msg.author.id != t["user"] and isinstance(msg.author, discord.Member) and is_staff(msg.author):
            helpers[msg.author.id] = helpers.get(msg.author.id, 0) + 1
    import transcript_html
    closed_at = time.time()
    staff_ids = {mm.author.id for mm in msgs if not mm.author.bot and mm.author.id != t["user"]
                 and isinstance(mm.author, discord.Member) and is_staff(mm.author)}
    claimed = guild.get_member(t["claimed"]) if t.get("claimed") else None
    chat = transcript_html.clean_messages(msgs, m.PREFIX)
    try:
        try:
            files, avatars = await save_media(msgs, guild)
        except Exception as ex:
            print(f"Transcript pictures failed: {ex!r}")
            files, avatars = {}, {}
        page = transcript_html.build(channel, msgs, {
            "number": t["number"], "type": t.get("type_label"), "opened": t["opened"], "closed": closed_at, "reason": reason,
            "opener": getattr(opener, "display_name", None) or str(t["user"]), "opener_id": t["user"],
            "claimed": getattr(claimed, "display_name", None) or (str(t["claimed"]) if t.get("claimed") else None),
            "closed_by": getattr(closer, "display_name", str(closer)), "answers": t.get("answers")},
            prefix=m.PREFIX, staff_ids=staff_ids, files=files, avatars=avatars)
        data, fname = page.encode("utf-8"), f"ticket-{t['number']}.html"
    except Exception as ex:
        print(f"HTML transcript failed: {ex!r}")
        text = "\n".join(f"[{x.created_at:%Y-%m-%d %H:%M}] {x.author} : {x.content}" for x in msgs)
        data, fname = text.encode("utf-8"), f"ticket-{t['number']}.txt"
    tt = get_type(guild.id, t.get("type")) or {}
    log_id = tt.get("log_channel") or c.get("type_logs", {}).get(t.get("type")) or c["log_channel"]
    log_ch = guild.get_channel(log_id) if log_id else None
    pages = transcript_pages(msgs, guild, t["number"], staff_ids, t["user"]) if chat else []
    rec = {"n": t["number"], "user": t["user"], "user_name": getattr(opener, "name", None) or str(t["user"]),
           "type": t.get("type_label"), "opened": t["opened"], "closed": closed_at, "closer": getattr(closer, "id", None),
           "claimed": t.get("claimed"), "staff": sorted(staff_ids), "messages": len(chat),
           "reason": (t.get("reason") or "")[:200], "close_reason": (reason or "")[:200], "file": fname,
           "answers": [[str(q)[:120], str(a)[:300]] for q, a in (t.get("answers") or [])][:14]}
    if log_ch:
        try:
            first = await log_ch.send(view=summary_layout(rec), file=discord.File(io.BytesIO(data), filename=fname))
            rec.update(channel=log_ch.id, message=first.id, link=first.jump_url)
            if pages:
                try:
                    opener_name = getattr(opener, "name", None) or str(t["user"])
                    where = await first.create_thread(name=f"ticket #{t['number']} // {opener_name}"[:100], auto_archive_duration=10080)
                    rec["thread"] = where.jump_url
                except (discord.HTTPException, AttributeError):
                    where = log_ch
                await send_pages(where, pages)
            try:
                await first.edit(view=summary_layout(rec))
            except discord.HTTPException:
                pass
        except discord.HTTPException as ex:
            print(f"Couldn't post the transcript for ticket #{t['number']}: {ex}")
    archive_add(guild.id, rec)
    if c["dm_transcript"] and opener:
        try:
            await opener.send(view=summary_layout(rec, links=False), file=discord.File(io.BytesIO(data), filename=fname))
            if pages:
                await send_pages(opener, pages, limit_msgs=8)
        except discord.HTTPException:
            pass
    await auto_vouch_for_ticket(guild, t)
    open_tickets(guild.id).pop(str(channel.id), None)
    m.store.save()
    if c.get("ratings", True) and opener and (helpers or t.get("claimed")):
        asyncio.create_task(ask_rating(guild, t, opener, helpers))
    await asyncio.sleep(5)
    try:
        await channel.delete(reason=f"Ticket closed by {closer}")
    except discord.HTTPException:
        pass
    print(f"Ticket #{t['number']} closed by {closer} in {guild.name}.")
    return None


RATING_DAYS = 7


def ratings(guild_id: int) -> list:
    return m.store.guild(guild_id).setdefault("ticket_ratings", [])


def find_rating(rid: str):
    for gid, g in m.store.data.get("guilds", {}).items():
        for r in g.get("ticket_ratings", []):
            if r["id"] == rid:
                return int(gid), r
    return None, None


def stars_text(n: int) -> str:
    return "★" * n + "☆" * (5 - n)


async def ask_rating(guild, t: dict, opener, helpers: dict):
    staff_id = t.get("claimed") or (max(helpers, key=helpers.get) if helpers else None)
    rid = "".join(random.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(8))
    entry = {"id": rid, "ticket": t["number"], "type": t.get("type_label"), "user": opener.id, "staff": staff_id,
             "helpers": sorted(helpers, key=helpers.get, reverse=True)[:5], "closed": time.time(),
             "stars": None, "feedback": "", "rated": None, "dm": False}
    lst = ratings(guild.id)
    lst.append(entry)
    del lst[:-2000]
    by = f"helped by <@{staff_id}>" if staff_id else "handled by the staff team"
    view = discord.ui.LayoutView(timeout=None)
    view.add_item(ui.container(
        discord.ui.TextDisplay(ui.heading("how was your support?", icon_name="star")), ui.divider(),
        discord.ui.TextDisplay(style.lower(f"your ticket **#{t['number']}** in **{guild.name}** was closed ({by}).\n\n"
                                           f"tap a rating below. comments only go to the server owner.")),
        discord.ui.ActionRow(*[RateButton(rid, n) for n in range(1, 6)]),
        discord.ui.TextDisplay(f"-# you can rate this for {RATING_DAYS} days")))
    try:
        await opener.send(view=view)
        entry["dm"] = True
    except discord.HTTPException:
        pass
    m.store.save()


async def note_edit(interaction: discord.Interaction, title: str, text: str, kind: str = "info"):
    try:
        if interaction.message is not None and interaction.message.flags.components_v2:
            await interaction.response.edit_message(view=ui.panel(title, text, kind=kind))
        else:
            await interaction.response.edit_message(view=ui.card(title, text, kind=kind))
    except discord.HTTPException:
        if not interaction.response.is_done():
            await interaction.response.send_message(view=ui.card(title, text, kind=kind))


class FeedbackModal(discord.ui.Modal, title="Anything to add? (optional)"):
    text = discord.ui.TextInput(label="Your feedback", style=discord.TextStyle.paragraph, required=False, max_length=1000,
                                placeholder="What went well, or what could be better?")

    def __init__(self, rid: str, stars: int):
        super().__init__(timeout=900)
        self.rid, self.stars = rid, stars

    async def on_submit(self, interaction: discord.Interaction):
        gid, r = find_rating(self.rid)
        if r is not None:
            r["feedback"] = str(self.text.value or "").strip()[:1000]
            r["stars"], r["rated"] = self.stars, time.time()
            m.store.save()
            asyncio.create_task(rating_to_log(gid, r))
        await note_edit(interaction, "thanks for the feedback!", f"you rated ticket **#{r['ticket'] if r else '?'}** {stars_text(self.stars)}", "ok")


class RateButton(discord.ui.DynamicItem[discord.ui.Button], template=r"tr:(?P<rid>[a-z0-9]{8}):(?P<n>[1-5])"):
    def __init__(self, rid: str, n: int):
        super().__init__(discord.ui.Button(label="★" * n, style=discord.ButtonStyle.secondary if n < 4 else discord.ButtonStyle.success,
                                           custom_id=f"tr:{rid}:{n}"))
        self.rid, self.n = rid, n

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["rid"], int(match["n"]))

    async def callback(self, interaction: discord.Interaction):
        gid, r = find_rating(self.rid)
        if r is None:
            return await interaction.response.send_message("This rating isn't available anymore.")
        if interaction.user.id != r["user"]:
            return await interaction.response.send_message("This rating isn't yours.")
        if time.time() - r["closed"] > RATING_DAYS * 86400:
            return await note_edit(interaction, "rating closed", f"ratings can be left for {RATING_DAYS} days.")
        r["stars"], r["rated"] = self.n, time.time()
        m.store.save()
        asyncio.create_task(rating_to_log(gid, r))
        await interaction.response.send_modal(FeedbackModal(self.rid, self.n))


def rating_summary(guild_id: int, since: float = 0) -> dict:
    lst = [r for r in ratings(guild_id) if r["closed"] >= since]
    rated = [r for r in lst if r.get("stars")]
    asked = [r for r in lst if r.get("dm")]
    dist = {n: sum(1 for r in rated if r["stars"] == n) for n in range(1, 6)}
    staff = {}
    for r in rated:
        if r.get("staff"):
            s = staff.setdefault(r["staff"], {"count": 0, "total": 0, "dist": {n: 0 for n in range(1, 6)}})
            s["count"] += 1
            s["total"] += r["stars"]
            s["dist"][r["stars"]] += 1
    return {
        "average": round(sum(r["stars"] for r in rated) / len(rated), 2) if rated else None,
        "count": len(rated), "asked": len(asked), "closed": len(lst),
        "response_rate": round(len(rated) / len(asked) * 100) if asked else None,
        "dist": dist,
        "staff": {sid: {**v, "average": round(v["total"] / v["count"], 2)} for sid, v in staff.items()},
        "recent": sorted(rated, key=lambda r: -(r.get("rated") or 0))[:200],
    }


CMD_NAME = re.compile(r"^[a-z0-9_-]{1,32}$")


def find_command(guild_id: int, name: str):
    return next((c for c in cfg(guild_id)["commands"] if c.get("name") == name), None)


async def run_command(interaction: discord.Interaction, name: str):
    guild = interaction.guild
    if guild is None:
        return await interaction.response.send_message("This only works in a server.", ephemeral=True)
    spec = find_command(guild.id, name)
    if spec is None:
        return await interaction.response.send_message("This command was removed.", ephemeral=True)
    t = ticket_of(interaction.channel)
    if spec.get("only_tickets", True) and t is None:
        return await interaction.response.send_message(f"`/{name}` only works inside a ticket.", ephemeral=True)
    if spec.get("staff_only") and not is_staff(interaction.user):
        return await interaction.response.send_message(f"Only staff can use `/{name}`.", ephemeral=True)
    opener = guild.get_member(t["user"]) if t else None
    values = embeds.member_vars(opener or interaction.user, guild, {
        "staff": interaction.user.mention, "staff.name": interaction.user.display_name,
        "number": t["number"] if t else "", "type": (t or {}).get("type_label") or "ticket",
        "ticket": interaction.channel.mention})
    content = embeds.fill_vars(spec.get("content"), values).strip()[:2000] or None
    view = embeds.build(spec.get("embed") or {}, values)
    links = [b for b in spec.get("buttons") or [] if b.get("label") and str(b.get("url", "")).startswith(("http://", "https://"))]
    if links:
        btns = [discord.ui.Button(label=b["label"][:80], url=b["url"], emoji=_emoji(b.get("emoji"))) for b in links[:5]]
        if view is not None:
            view.add_item(discord.ui.ActionRow(*btns))
        else:
            view = discord.ui.View(timeout=None)
            for b in btns:
                view.add_item(b)
    if not content and view is None:
        return await interaction.response.send_message(f"`/{name}` has no reply set yet. Set it in the app (Community → Tickets).", ephemeral=True)
    kwargs = {"content": content, "ephemeral": bool(spec.get("ephemeral")),
              "allowed_mentions": discord.AllowedMentions(users=True, roles=False, everyone=False)}
    if view is not None:
        kwargs["view"] = view
    await interaction.response.send_message(**kwargs)


def _make_command(spec: dict) -> app_commands.Command:
    name = spec["name"]

    async def callback(interaction: discord.Interaction):
        await run_command(interaction, name)
    return app_commands.Command(name=name, description=(spec.get("description") or "Ticket command")[:100], callback=callback)


async def sync_guild(guild: discord.Guild):
    tree = m.bot.tree
    tree.clear_commands(guild=guild)
    taken = {c.name for c in tree.get_commands() if isinstance(c, (discord.app_commands.Command, discord.app_commands.Group))}
    import crypto
    for cmd in crypto.slash_commands(guild.id):
        if cmd.name not in taken and len(taken) < 100:
            tree.add_command(cmd, guild=guild)
            taken.add(cmd.name)
    for spec in cfg(guild.id)["commands"]:
        if spec.get("name") and spec["name"] not in taken and CMD_NAME.match(spec["name"]) and len(taken) < 100:
            tree.add_command(_make_command(spec), guild=guild)
            taken.add(spec["name"])
    try:
        await tree.sync(guild=guild)
    except discord.Forbidden:
        return ("Discord didn't let the bot add slash commands here. Re-invite it with the "
                "“applications.commands” permission (the app's invite link includes it).")
    except discord.HTTPException as e:
        return f"Discord rejected the commands: {e.text or e}"
    return None


class QuestionModal(discord.ui.Modal):
    def __init__(self, ttype: dict, page: int = 0, answers=None):
        allq = (ttype.get("questions") or [])[:MAX_QUESTIONS]
        self.pages = max(1, (len(allq) + 4) // 5)
        title = ttype.get("label") or "Open a ticket"
        if self.pages > 1:
            title = f"{title[:34]} ({page + 1}/{self.pages})"
        super().__init__(title=title[:45], timeout=900)
        self.ttype, self.page, self.answers = ttype, page, list(answers or [])
        self.qs = allq[page * 5:(page + 1) * 5]
        for q in self.qs:
            long = bool(q.get("long"))
            self.add_item(discord.ui.TextInput(
                label=(q.get("label") or "Question")[:45], placeholder=(q.get("placeholder") or "")[:100] or None,
                style=discord.TextStyle.paragraph if long else discord.TextStyle.short,
                required=q.get("required", True), max_length=1000 if long else 200))

    async def on_submit(self, interaction: discord.Interaction):
        answers = self.answers + [(q.get("label") or "Question", str(item.value).strip()) for q, item in zip(self.qs, self.children)]
        if self.page + 1 < self.pages:
            view = NextPage(self.ttype, self.page + 1, answers,
                            card=ui.card(f"page {self.page + 1} of {self.pages} saved", "press the button for the next questions."))
            return await interaction.response.send_message(view=view, ephemeral=True)
        if interaction.response.is_done():
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        channel, problem = await create_ticket(interaction.user, ttype=self.ttype, answers=answers)
        await opened_reply(interaction, channel, problem)


class NextPage(discord.ui.LayoutView):
    def __init__(self, ttype: dict, page: int, answers, card: discord.ui.LayoutView = None):
        super().__init__(timeout=900)
        self.ttype, self.page, self.answers = ttype, page, answers
        pages = max(1, (len((ttype.get("questions") or [])[:MAX_QUESTIONS]) + 4) // 5)
        if card is not None:
            for item in list(card.children):
                card.remove_item(item)
                self.add_item(item)
        self.go = discord.ui.Button(label=f"Next page ({page + 1}/{pages})", style=discord.ButtonStyle.primary)
        self.go.callback = self._go
        self.cancel_btn = discord.ui.Button(label="Cancel", style=discord.ButtonStyle.secondary)
        self.cancel_btn.callback = self._cancel
        self.add_item(discord.ui.ActionRow(self.go, self.cancel_btn))

    async def _go(self, interaction: discord.Interaction):
        await interaction.response.send_modal(QuestionModal(self.ttype, self.page, self.answers))

    async def _cancel(self, interaction: discord.Interaction):
        self.stop()
        await interaction.response.edit_message(view=ui.card("cancelled", "no ticket was opened."))


async def opened_reply(interaction: discord.Interaction, channel, problem):
    if problem:
        return await interaction.followup.send(view=ui.card("couldn't open a ticket", problem, kind="err"), ephemeral=True)
    v = ui.card("ticket opened", f"your ticket is open: {channel.mention}", kind="ok")
    v.add_item(discord.ui.ActionRow(ui.link("go to your ticket", channel.jump_url, "ticket")))
    await interaction.followup.send(view=v, ephemeral=True)


async def start_open(interaction: discord.Interaction, tid: str):
    ttype = get_type(interaction.guild.id, tid)
    if ttype is None:
        return await interaction.response.send_message(view=ui.card("ticket", "that ticket option doesn't exist anymore. ask staff to repost the panel.", kind="err"), ephemeral=True)
    problem = can_open(interaction.user, ttype)
    if problem:
        return await interaction.response.send_message(view=ui.card("couldn't open a ticket", problem, kind="err"), ephemeral=True)
    if ttype.get("questions"):
        return await interaction.response.send_modal(QuestionModal(ttype))
    await interaction.response.defer(ephemeral=True, thinking=True)
    channel, problem = await create_ticket(interaction.user, ttype=ttype)
    await opened_reply(interaction, channel, problem)


class TypeButton(discord.ui.DynamicItem[discord.ui.Button], template=r"tk:t:(?P<tid>[a-z0-9]{1,20})"):
    def __init__(self, tid: str, label: str = "Open ticket", emoji=None, style_=discord.ButtonStyle.primary):
        super().__init__(discord.ui.Button(label=label, emoji=emoji, style=style_, custom_id=f"tk:t:{tid}"))
        self.tid = tid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["tid"])

    async def callback(self, interaction: discord.Interaction):
        await start_open(interaction, self.tid)


class TypeMenu(discord.ui.DynamicItem[discord.ui.Select], template=r"tk:menu(?::(?P<pid>[a-z0-9]{1,20}))?"):
    def __init__(self, options=None, placeholder=None, pid=None):
        super().__init__(discord.ui.Select(custom_id=f"tk:menu:{pid}" if pid else "tk:menu", placeholder=placeholder,
                                           options=options or [discord.SelectOption(label="ticket", value="x")]))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(pid=match["pid"])

    async def callback(self, interaction: discord.Interaction):
        await start_open(interaction, (interaction.data.get("values") or [""])[0])


class ReasonModal(discord.ui.Modal, title="Open a ticket"):
    reason = discord.ui.TextInput(label="What do you need help with?", style=discord.TextStyle.paragraph,
                                  max_length=1000, required=True)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        channel, problem = await create_ticket(interaction.user, str(self.reason.value))
        await opened_reply(interaction, channel, problem)


async def open_default(interaction: discord.Interaction):
    c = cfg(interaction.guild.id)
    problem = can_open(interaction.user)
    if problem:
        return await interaction.response.send_message(view=ui.card("couldn't open a ticket", problem, kind="err"), ephemeral=True)
    if c["ask_reason"]:
        return await interaction.response.send_modal(ReasonModal())
    await interaction.response.defer(ephemeral=True, thinking=True)
    channel, problem = await create_ticket(interaction.user)
    await opened_reply(interaction, channel, problem)


async def _still_open(interaction) -> bool:
    if ticket_of(interaction.channel) is None:
        await interaction.response.send_message(view=ui.card("ticket", "this ticket is already closed.", kind="err"), ephemeral=True)
        return False
    return True


async def ask_close(interaction: discord.Interaction):
    if not await _still_open(interaction):
        return
    if cfg(interaction.guild.id)["staff_close_only"] and not is_staff(interaction.user):
        return await interaction.response.send_message(view=ui.card("ticket", "only staff can close tickets here.", kind="err"), ephemeral=True)
    await interaction.response.send_message(view=ConfirmClose(card=ui.card("close this ticket?", "a transcript is saved first.", kind="warn")),
                                            ephemeral=True)


async def claim_ticket(interaction: discord.Interaction):
    if not await _still_open(interaction):
        return
    t = ticket_of(interaction.channel)
    if not is_staff(interaction.user):
        return await interaction.response.send_message(view=ui.card("ticket", "only staff can claim tickets.", kind="err"), ephemeral=True)
    if t.get("claimed"):
        return await interaction.response.send_message(view=ui.card("ticket", f"<@{t['claimed']}> already claimed this ticket."), ephemeral=True)
    t["claimed"] = interaction.user.id
    m.store.save()
    await interaction.response.send_message(view=ui.card("ticket claimed", f"{interaction.user.mention} will help you with this ticket.", icon_name="user"))
    if cfg(interaction.guild.id).get("claim_rename"):
        try:
            await interaction.channel.edit(name=f"claimed-{interaction.user.name}"[:90], reason="Ticket claimed")
        except discord.HTTPException:
            pass


class OpenButton(discord.ui.DynamicItem[discord.ui.Button], template=r"tk:go"):
    def __init__(self, label: str = "Open ticket", emoji=None):
        super().__init__(discord.ui.Button(label=label, emoji=emoji or ui.emoji("ticket"), style=discord.ButtonStyle.primary, custom_id="tk:go"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        await open_default(interaction)


class CloseButton(discord.ui.DynamicItem[discord.ui.Button], template=r"tk:x"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="close", emoji=ui.emoji("lock"), style=discord.ButtonStyle.danger, custom_id="tk:x"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        await ask_close(interaction)


class ClaimButton(discord.ui.DynamicItem[discord.ui.Button], template=r"tk:cl"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="claim", emoji=ui.emoji("user"), style=discord.ButtonStyle.secondary, custom_id="tk:cl"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        await claim_ticket(interaction)


class PanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Open ticket", emoji="🎫", style=discord.ButtonStyle.primary, custom_id="tk:open")
    async def open(self, interaction: discord.Interaction, button: discord.ui.Button):
        await open_default(interaction)


class ConfirmClose(discord.ui.LayoutView):
    def __init__(self, card: discord.ui.LayoutView = None):
        super().__init__(timeout=30)
        if card is not None:
            for item in list(card.children):
                card.remove_item(item)
                self.add_item(item)
        self.yes_btn = discord.ui.Button(label="Close it", style=discord.ButtonStyle.danger)
        self.yes_btn.callback = self._yes
        self.add_item(discord.ui.ActionRow(self.yes_btn))

    async def _yes(self, interaction: discord.Interaction):
        await interaction.response.edit_message(view=ui.card("closing", "saving the transcript…", kind="warn"))
        await close_ticket(interaction.channel, interaction.user)


class TicketView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Close", emoji="🔒", style=discord.ButtonStyle.danger, custom_id="tk:close")
    async def close(self, interaction: discord.Interaction, button: discord.ui.Button):
        await ask_close(interaction)

    @discord.ui.button(label="Claim", emoji="🙋", style=discord.ButtonStyle.secondary, custom_id="tk:claim")
    async def claim(self, interaction: discord.Interaction, button: discord.ui.Button):
        await claim_ticket(interaction)


AUTO_MATCH = ("contains", "exact", "starts", "word", "regex")
_auto_seen = {}


def auto_matches(rule: dict, text: str) -> bool:
    trig = str(rule.get("trigger") or "").strip()
    if not trig:
        return False
    how = rule.get("match") or "contains"
    t, low = text.strip(), trig.lower()
    if how == "regex":
        try:
            return re.search(trig, t, re.I) is not None
        except re.error:
            return False
    lt = t.lower()
    if how == "exact":
        return lt == low
    if how == "starts":
        return lt.startswith(low)
    if how == "word":
        return re.search(rf"(?<!\w){re.escape(low)}(?!\w)", lt) is not None
    return low in lt


async def run_auto_replies(message: discord.Message):
    t = ticket_of(message.channel)
    if t is None or message.author.bot or message.content.startswith(m.PREFIX):
        return
    rules = cfg(message.guild.id).get("auto_replies") or []
    if not rules:
        return
    staff = isinstance(message.author, discord.Member) and is_staff(message.author)
    opener = message.author.id == t["user"]
    now = time.time()
    for i, rule in enumerate(rules):
        if rule.get("type") and rule["type"] != t.get("type"):
            continue
        who = rule.get("who") or "anyone"
        if (who == "opener" and not opener) or (who == "staff" and not staff) or (who == "members" and staff):
            continue
        if not auto_matches(rule, message.content or ""):
            continue
        key = (message.channel.id, i)
        fired = t.setdefault("auto_fired", [])
        if rule.get("once") and i in fired:
            continue
        if now - _auto_seen.get(key, 0) < 15:
            continue
        _auto_seen[key] = now
        if i not in fired:
            fired.append(i)
            m.store.save()
        owner = message.guild.get_member(t["user"]) or message.author
        values = embeds.member_vars(owner, message.guild, {
            "number": t["number"], "type": t.get("type_label") or "ticket", "ticket": message.channel.mention,
            "author": message.author.mention, "author.name": message.author.display_name})
        text = embeds.fill_vars(rule.get("response") or "", values).strip()
        if not text:
            continue
        try:
            if rule.get("as_embed"):
                v = discord.ui.LayoutView(timeout=None)
                v.add_item(ui.container(discord.ui.TextDisplay(text[:4000]),
                                        accent=_color(cfg(message.guild.id)["panel"]["color"])))
                await message.channel.send(view=v,
                                           allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False))
            else:
                await message.reply(text[:2000], mention_author=False,
                                    allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False))
            if rule.get("delete"):
                await message.delete()
        except discord.HTTPException:
            pass
        break


def in_ticket():
    async def pred(ctx):
        if ticket_of(ctx.channel) is None:
            raise commands.CheckFailure("This only works inside a ticket.")
        return True
    return commands.check(pred)


class Tickets(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        if not self.auto_close.is_running():
            self.auto_close.start()
        if not self.unpaid_close.is_running():
            self.unpaid_close.start()

    def cog_unload(self):
        self.auto_close.cancel()
        self.unpaid_close.cancel()

    @tasks.loop(minutes=1)
    async def unpaid_close(self):
        for gid, g in list(m.store.data.get("guilds", {}).items()):
            try:
                minutes = int((g.get("tickets") or {}).get("unpaid_close_minutes") or 0)
            except (TypeError, ValueError):
                minutes = 0
            if minutes <= 0 or not g.get("tickets_open"):
                continue
            guild = m.bot.get_guild(int(gid))
            if guild is None:
                continue
            for cid, t in list(g["tickets_open"].items()):
                ch = guild.get_channel(int(cid))
                if ch is None:
                    continue
                try:
                    await close_unpaid_ticket(guild, ch, t, minutes)
                except Exception as ex:
                    print(f"Tickets: unpaid close check for channel {cid} failed: {ex!r}")

    @unpaid_close.before_loop
    async def _wait_unpaid(self):
        await m.bot.wait_until_ready()

    @tasks.loop(minutes=10)
    async def auto_close(self):
        now = time.time()
        for gid, g in list(m.store.data.get("guilds", {}).items()):
            hours = (g.get("tickets") or {}).get("auto_close_hours") or 0
            if not hours or not g.get("tickets_open"):
                continue
            guild = m.bot.get_guild(int(gid))
            if guild is None:
                continue
            for cid, t in list(g["tickets_open"].items()):
                ch = guild.get_channel(int(cid))
                if ch is None:
                    continue
                last = discord.utils.snowflake_time(ch.last_message_id).timestamp() if ch.last_message_id else t["opened"]
                if now - max(last, t["opened"]) > hours * 3600:
                    await close_ticket(ch, guild.me, f"No messages for {hours} hour{'s' if hours != 1 else ''}")

    @auto_close.before_loop
    async def _wait(self):
        await m.bot.wait_until_ready()

    @commands.command(name="ticketpanel", aliases=["tpanel"])
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def ticketpanel(self, ctx, *, args: str = ""):
        channel = ctx.message.channel_mentions[0] if ctx.message.channel_mentions else ctx.channel
        name = re.sub(r"<#\d+>", "", args).strip()
        pid = None
        if name and name.lower() not in ("main", "default"):
            xp = get_panel(ctx.guild.id, name)
            if xp is None:
                names = ", ".join(f"`{p['name']}`" for p in cfg(ctx.guild.id)["panels"]) or "none yet (add them in the app)"
                return await m.err(ctx, f"no ticket panel called `{name[:40]}`. panels; main, {names}", title="ticket panel",
                                   usage=f"{m.PREFIX}ticketpanel [panel name] [#channel]")
            pid = xp["id"]
        try:
            await post_panel(ctx.guild, channel, pid)
        except discord.HTTPException as e:
            return await m.err(ctx, f"couldn't post there: {e.text or e}", title="ticket panel")
        if channel != ctx.channel:
            await m.ok(ctx, f"posted the {name or 'main'} panel in {channel.mention}.", title="ticket panel")

    @commands.command(name="ticketpanels", aliases=["tpanels"])
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def ticketpanels(self, ctx):
        c = cfg(ctx.guild.id)
        def where(posts):
            chans = []
            for ch_id, _ in posts:
                if ch_id not in chans:
                    chans.append(ch_id)
            return " ".join(f"<#{x}>" for x in chans) or "not posted"
        def opts(ids):
            ts = [t for t in c["types"] if not ids or t["id"] in ids]
            return ", ".join(t["label"] for t in ts) or "one open ticket button"
        lines = [f"**main** // {opts([])}\n-# {where(c.get('panel_posts', []))}"]
        for p in c["panels"]:
            lines.append(f"**{p['name']}** // {opts(p.get('types'))}\n-# {where(p.get('posts', []))}")
        await m.safe_send(ctx, view=ui.panel("ticket panels", "\n".join(lines)[:3500], icon_name="ticket",
                                            footer=f"{m.PREFIX}ticketpanel <name> #channel posts one // add and edit panels in the app"))

    @commands.command(name="close")
    @commands.guild_only()
    @in_ticket()
    async def close_cmd(self, ctx, *, reason: str = ""):
        t = ticket_of(ctx.channel)
        if not is_staff(ctx.author) and (ctx.author.id != t["user"] or cfg(ctx.guild.id)["staff_close_only"]):
            return await m.err(ctx, "Only staff can close this ticket." if cfg(ctx.guild.id)["staff_close_only"]
                               else "Only staff or the person who opened it can close this ticket.")
        await close_ticket(ctx.channel, ctx.author, reason)

    async def _targets(self, ctx, text: str):
        found, missing = [], []
        for tok in re.findall(r"<@[!&]?\d+>|\d{15,20}|[^\s,]+", text or ""):
            tid = re.sub(r"\D", "", tok) if re.fullmatch(r"<@[!&]?\d+>|\d{15,20}", tok) else None
            obj = None
            if tid:
                tid = int(tid)
                obj = ctx.guild.get_member(tid) or ctx.guild.get_role(tid)
                if obj is None and not tok.startswith("<@&"):
                    try:
                        obj = await ctx.guild.fetch_member(tid)
                    except discord.HTTPException:
                        obj = None
            else:
                low = tok.lstrip("@").lower()
                obj = discord.utils.find(lambda x: x.name.lower() == low or x.display_name.lower() == low, ctx.guild.members) \
                    or discord.utils.find(lambda r: r.name.lower() == low, ctx.guild.roles)
            if obj is None or obj in found:
                if obj is None:
                    missing.append(tok)
                continue
            found.append(obj)
        return found, missing

    @commands.command(name="add", aliases=["tadd", "adduser"])
    @commands.guild_only()
    @in_ticket()
    async def add_cmd(self, ctx, *, users: str = ""):
        if not is_staff(ctx.author):
            return await m.err(ctx, "only staff can add people to tickets.", title="ticket")
        found, missing = await self._targets(ctx, users)
        if not found:
            note = f"couldn't find `{', '.join(missing)[:200]}` in this server. " if missing else ""
            return await m.err(ctx, note + "give one or more user ids, @mentions or roles.", title="ticket",
                               usage=f"{m.PREFIX}add <user id> [more ids / @users / @roles]")
        t = ticket_of(ctx.channel)
        added, failed = [], []
        for obj in found:
            try:
                await ctx.channel.set_permissions(obj, view_channel=True, send_messages=True, read_message_history=True,
                                                  attach_files=True, embed_links=True,
                                                  reason=f"Added to ticket by {ctx.author}")
                added.append(obj)
                if isinstance(obj, discord.Member):
                    t.setdefault("added", [])
                    if obj.id not in t["added"]:
                        t["added"].append(obj.id)
            except discord.HTTPException:
                failed.append(obj)
        m.store.save()
        lines = []
        if added:
            lines.append("added; " + " // ".join(o.mention for o in added))
        if failed:
            lines.append("couldn't add; " + " // ".join(o.mention for o in failed) + " (check my permissions)")
        if missing:
            lines.append("not found; " + ", ".join(f"`{x[:30]}`" for x in missing[:10]))
        await (m.ok if added else m.err)(ctx, "\n".join(lines), title="ticket")

    @commands.command(name="remove", aliases=["tremove", "removeuser"])
    @commands.guild_only()
    @in_ticket()
    async def remove_cmd(self, ctx, *, users: str = ""):
        if not is_staff(ctx.author):
            return await m.err(ctx, "only staff can remove people from tickets.", title="ticket")
        found, missing = await self._targets(ctx, users)
        if not found:
            return await m.err(ctx, "give one or more user ids, @mentions or roles.", title="ticket",
                               usage=f"{m.PREFIX}remove <user id> [more ids / @users / @roles]")
        t = ticket_of(ctx.channel)
        removed, skipped = [], []
        for obj in found:
            if obj.id == t["user"]:
                skipped.append(obj)
                continue
            try:
                await ctx.channel.set_permissions(obj, overwrite=None, reason=f"Removed from ticket by {ctx.author}")
                removed.append(obj)
                if obj.id in t.get("added", []):
                    t["added"].remove(obj.id)
            except discord.HTTPException:
                skipped.append(obj)
        m.store.save()
        lines = []
        if removed:
            lines.append("removed; " + " // ".join(o.mention for o in removed))
        if skipped:
            lines.append("kept; " + " // ".join(o.mention for o in skipped) + " (the opener can't be removed, close it instead)")
        await (m.ok if removed else m.err)(ctx, "\n".join(lines), title="ticket")

    @commands.command(name="transcripts", aliases=["tickets", "ticketlog", "tlog"])
    @commands.guild_only()
    async def transcripts_cmd(self, ctx, *, query: str = ""):
        if not is_staff(ctx.author):
            return await m.err(ctx, "only staff can look through ticket transcripts.", title="transcripts")
        found = archive_find(ctx.guild, query)
        if not found:
            return await m.err(ctx, f"no closed tickets match `{query[:60]}`." if query else
                               "no closed tickets saved yet. they show up here after the next ticket closes.", title="transcripts",
                               usage=f"{m.PREFIX}transcripts [#number / @user / user id / word]")
        lines = []
        for r in found[:12]:
            link = r.get("thread") or r.get("link")
            head = f"[#{r['n']}]({link})" if link else f"#{r['n']}"
            stars = f" // {'★' * r['stars']}" if r.get("stars") else ""
            lines.append(f"{head} // <@{r['user']}> // {(r.get('type') or 'ticket').lower()} // {r.get('messages', '?')} msgs"
                         f" // <t:{int(r['closed'])}:R>{stars}")
        foot = f"{len(found)} closed ticket{'s' if len(found) != 1 else ''}" + (" // showing the newest 12" if len(found) > 12 else "")
        await m.safe_send(ctx, view=ui.panel("transcripts" + (f" // {query[:40]}" if query else ""), "\n".join(lines),
                                            icon_name="file", footer=foot + f" // {m.PREFIX}transcript <number> for one"),
                          allowed_mentions=discord.AllowedMentions.none())

    @commands.command(name="transcript", aliases=["tr"])
    @commands.guild_only()
    async def transcript_cmd(self, ctx, number: str = ""):
        if not is_staff(ctx.author):
            return await m.err(ctx, "only staff can look through ticket transcripts.", title="transcripts")
        found = archive_find(ctx.guild, number) if re.fullmatch(r"#?\d{1,7}", number or "") else []
        if not found:
            return await m.err(ctx, "give a closed ticket's number.", title="transcript", usage=f"{m.PREFIX}transcript <number>")
        r = found[0]
        view = summary_layout({**r, "file": None})
        if r.get("link"):
            view.children[0].add_item(discord.ui.ActionRow(ui.link("summary + .html file", r["link"], "file")))
        await m.safe_send(ctx, view=view, allowed_mentions=discord.AllowedMentions.none())

    @commands.command(name="rename")
    @commands.guild_only()
    @in_ticket()
    async def rename_cmd(self, ctx, *, name: str):
        if not is_staff(ctx.author):
            return await m.err(ctx, "Only staff can rename tickets.")
        await ctx.channel.edit(name=name[:90])
        await m.ok(ctx, "Renamed.")

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.guild is not None and not message.author.bot:
            await run_auto_replies(message)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        if ticket_of(channel) is not None:
            open_tickets(channel.guild.id).pop(str(channel.id), None)
            m.store.save()


def remap_channel(old_id: int, new_id: int):
    for g in m.store.data.get("guilds", {}).values():
        c = g.get("tickets", {})
        for posts in [c.get("panel_posts", [])] + [p.get("posts", []) for p in c.get("panels", [])]:
            posts[:] = [x for x in posts if x[0] != old_id]
        if c.get("log_channel") == old_id:
            c["log_channel"] = new_id
