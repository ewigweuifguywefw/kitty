import re

import discord

import style
import ui


def fill_vars(text, values: dict) -> str:
    text = str(text or "")
    if "{" not in text:
        return text
    return re.sub(r"\{([a-z_.]+)\}", lambda mt: str(values.get(mt.group(1), mt.group(0))), text)


def member_vars(member, guild=None, extra: dict = None) -> dict:
    guild = guild or getattr(member, "guild", None)
    v = {}
    if member is not None:
        v.update({
            "user": member.mention, "user.mention": member.mention, "user.name": member.name,
            "user.display": member.display_name, "user.id": member.id, "user.avatar": member.display_avatar.url,
            "user.created": f"<t:{int(member.created_at.timestamp())}:R>",
        })
    if guild is not None:
        count = guild.member_count or len(guild.members)
        v.update({
            "server": guild.name, "server.name": guild.name, "server.id": guild.id,
            "server.icon": guild.icon.url if guild.icon else "", "membercount": f"{count:,}",
            "membercount.ordinal": ordinal(count),
        })
    v.update(extra or {})
    return v


def ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n:,}{suffix}"


def _url(value):
    value = str(value or "").strip()
    return value if re.match(r"https?://\S+$", value) else None


def build(data: dict, values: dict = None):
    if not isinstance(data, dict):
        return None
    values = values or {}
    f = lambda x, n: fill_vars(x, values).strip()[:n]
    color = str(data.get("color") or "").lstrip("#")
    try:
        color_value = int(color, 16) if color else None
    except ValueError:
        color_value = None
    title = f(data.get("title"), 256)
    a = data.get("author") or {}
    author = f(a.get("name"), 256)
    desc = f(data.get("description"), 4096)
    rows = []
    for fl in (data.get("fields") or [])[:25]:
        name, value = f(fl.get("name"), 256), f(fl.get("value"), 1024)
        if name or value:
            rows.append((name or "​", value or "​"))
    thumb = _url(fill_vars(data.get("thumbnail"), values))
    image = _url(fill_vars(data.get("image"), values))
    ft = data.get("footer") or {}
    footer = f(ft.get("text"), 2048)
    if not (title or desc or rows or author or footer or thumb or image):
        return None
    body = desc or ""
    if rows:
        body = (body + "\n\n" if body else "") + "\n".join(f"{k}; {v}" for k, v in rows)
    head = title or author
    sub = author if title and author else None
    parts = []
    if head:
        head_text = "### " + head + (("\n-# " + sub) if sub else "")
        if thumb:
            parts.append(discord.ui.Section(discord.ui.TextDisplay(head_text[:4000]),
                                            accessory=discord.ui.Thumbnail(thumb)))
        else:
            parts.append(discord.ui.TextDisplay(head_text[:4000]))
    elif thumb:
        parts.append(discord.ui.Section(discord.ui.TextDisplay(body[:4000] or "​"),
                                        accessory=discord.ui.Thumbnail(thumb)))
        body = ""
    if body:
        if parts:
            parts.append(discord.ui.Separator(spacing=discord.SeparatorSpacing.small))
        parts.append(discord.ui.TextDisplay(body[:4000]))
    if image:
        parts.append(ui.gallery(image))
    if footer:
        parts.append(discord.ui.TextDisplay("-# " + footer))
    if not parts:
        return None
    v = discord.ui.LayoutView(timeout=None)
    v.add_item(discord.ui.Container(*parts, accent_colour=color_value))
    return v


def message(content, embed_data, values: dict, use_embed: bool = True) -> dict:
    text = fill_vars(content, values).strip()[:2000]
    v = build(embed_data, values) if use_embed else None
    if v is not None:
        if text:
            ui.lead(v, text)
        return {"content": None, "view": v}
    return {"content": text or None}
