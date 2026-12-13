import time
from pathlib import Path

import discord

import style

INFO = style.NEUTRAL
OK = 0x4E9A6B
WARN = 0xC99A3B
ERR = 0xC0504A
KINDS = {"info": INFO, "ok": OK, "warn": WARN, "err": ERR}
KIND_ICON = {"ok": "ui_ok", "warn": "ui_warn", "err": "ui_err"}


def colour(kind: str) -> int:
    return KINDS.get(kind, INFO)


_ERROR_LAST = {}


async def notify_error(bot, key, where, exc):
    try:
        now = time.time()
        if now - _ERROR_LAST.get(key, 0) < 1800:
            return False
        _ERROR_LAST[key] = now
        if bot is None:
            return False
        owner_id = getattr(bot, "owner_id", None)
        if not owner_id:
            try:
                info = await bot.application_info()
                owner_id = info.owner.id
            except Exception:
                return False
        owner = bot.get_user(owner_id) if hasattr(bot, "get_user") else None
        if owner is None:
            try:
                owner = await bot.fetch_user(owner_id)
            except Exception:
                return False
        body = f"{where}\n{type(exc).__name__}: {exc}"[:1800]
        await owner.send(view=panel("something went wrong", body, kind="err"))
        return True
    except Exception:
        return False


ICON_DIR = Path(__file__).resolve().parent.parent / "icons" / "ui"
_icons = {}

store = None
STYLE_DEFAULT = "dropdown"


def global_style() -> str:
    if store is not None:
        v = store.data.get("ui_style")
        if v in ("buttons", "dropdown"):
            return v
    return STYLE_DEFAULT


def set_global_style(value: str) -> str:
    v = value if value in ("buttons", "dropdown") else STYLE_DEFAULT
    if store is not None:
        store.data["ui_style"] = v
        store.save()
    return v


def effective_style(cfg=None) -> str:
    if cfg:
        v = cfg.get("post_style")
        if v in ("buttons", "dropdown"):
            return v
    return global_style()


def icon(name: str) -> str:
    return _icons.get(name if name.startswith("ui_") else "ui_" + name, "")


def emoji(name: str):
    text = icon(name)
    return discord.PartialEmoji.from_str(text) if text else None


async def sync_icons(bot) -> int:
    try:
        have = {e.name: e for e in await bot.fetch_application_emojis()}
    except discord.HTTPException as ex:
        print(f"Icons: couldn't list the bot's emojis ({ex})")
        return 0
    added = 0
    for f in sorted(ICON_DIR.glob("ui_*.png")):
        name = f.stem
        if name not in have:
            try:
                have[name] = await bot.create_application_emoji(name=name, image=f.read_bytes())
                added += 1
            except discord.HTTPException as ex:
                print(f"Icons: couldn't upload {name} ({ex})")
    _icons.clear()
    _icons.update({n: str(e) for n, e in have.items() if n.startswith("ui_")})
    if added:
        print(f"Icons: uploaded {added} new icon{'s' if added != 1 else ''}.")
    return len(_icons)


def rows_text(rows) -> str:
    return "\n".join(f"{k}; {v}" for k, v in rows if v not in (None, ""))


def card(title: str = None, text: str = "", rows=(), kind: str = "info", footer: str = None,
         thumb: str = None, image: str = None, icon_name: str = None, accent: int = None) -> discord.ui.LayoutView:
    body = text or ""
    if rows:
        body = (body + "\n\n" if body else "") + rows_text(rows)
    if title:
        return panel(title, body, kind=kind, footer=footer, thumb=thumb, image=image, accent=accent,
                     icon_name=icon_name or KIND_ICON.get(kind, ""))
    parts = []
    if thumb:
        parts.append(discord.ui.Section(discord.ui.TextDisplay(style.lower(body)[:4000] or "​"),
                                        accessory=discord.ui.Thumbnail(thumb)))
    elif body:
        parts.append(discord.ui.TextDisplay(style.lower(body)[:4000]))
    if image:
        parts.append(gallery(image))
    if footer:
        parts.append(discord.ui.TextDisplay("-# " + style.lower(footer)))
    if not parts:
        parts.append(discord.ui.TextDisplay("​"))
    v = discord.ui.LayoutView(timeout=None)
    v.add_item(container(*parts, kind=kind, accent=accent))
    return v


def heading(title: str, sub: str = None, icon_name: str = None) -> str:
    ic = icon(icon_name) if icon_name else ""
    out = f"### {(ic + ' ') if ic else ''}{style.lower(title)}"
    if sub:
        out += f"\n-# {style.lower(sub)}"
    return out


def text(s: str) -> discord.ui.TextDisplay:
    return discord.ui.TextDisplay(style.lower(s)[:4000])


def divider(big: bool = False) -> discord.ui.Separator:
    return discord.ui.Separator(spacing=discord.SeparatorSpacing.large if big else discord.SeparatorSpacing.small)


def gallery(*urls: str) -> discord.ui.MediaGallery:
    return discord.ui.MediaGallery(*[discord.MediaGalleryItem(u) for u in urls if u])


def container(*items, kind: str = "info", accent: int = None) -> discord.ui.Container:
    acc = accent if accent is not None else (None if kind == "info" else colour(kind))
    return discord.ui.Container(*[i for i in items if i is not None], accent_colour=acc)


def panel(title: str, body: str = "", rows=(), *, sub: str = None, kind: str = "info", accent: int = None,
          thumb: str = None, image: str = None, buttons=(), footer: str = None, icon_name: str = None,
          timeout=None, proxy_lines=()) -> discord.ui.LayoutView:
    head = heading(title, sub, icon_name)
    top = (discord.ui.Section(discord.ui.TextDisplay(head), accessory=discord.ui.Thumbnail(thumb))
           if thumb else discord.ui.TextDisplay(head))
    parts = [top]
    content = (body or "")
    if rows:
        content = (content + "\n\n" if content else "") + rows_text(rows)
    if content:
        parts += [divider(), text(content)]
    if proxy_lines:
        parts += [divider(big=True), text("# proxy\n" + "\n".join(proxy_lines))]
    if image:
        parts.append(gallery(image))
    if buttons:
        parts.append(discord.ui.ActionRow(*buttons[:5]))
    if footer:
        parts.append(discord.ui.TextDisplay("-# " + style.lower(footer)))
    v = discord.ui.LayoutView(timeout=timeout)
    v.add_item(container(*parts, kind=kind, accent=accent))
    return v


def lead(view, text):
    if view is None or not text:
        return view
    td = discord.ui.TextDisplay(str(text)[:2000])
    for item in view.children:
        if isinstance(item, discord.ui.Container):
            item._children.insert(0, td)
            td._parent = item
            if item.view is not None:
                td._update_view(item.view)
            return view
    view.add_item(td)
    return view


def is_v2_error(ex) -> bool:
    if not isinstance(ex, discord.HTTPException):
        return False
    return "IS_COMPONENTS_V2" in str(getattr(ex, "text", None) or ex)


async def refresh_post(channel, message_id, view, post) -> bool:
    try:
        await channel.get_partial_message(message_id).edit(view=view)
        return True
    except discord.HTTPException as ex:
        if not is_v2_error(ex):
            raise
        try:
            await channel.get_partial_message(message_id).delete()
        except discord.HTTPException:
            pass
        await post()
        return True


def picture_panel(title: str, picture: str, body: str = "", *, sub: str = None, accent=None, buttons=(),
                  footer: str = None, timeout=None, view: discord.ui.LayoutView = None) -> discord.ui.LayoutView:
    if isinstance(accent, (tuple, list)):
        accent = (int(accent[0]) << 16) | (int(accent[1]) << 8) | int(accent[2])
    parts = [discord.ui.TextDisplay(heading(title, sub))]
    if body:
        parts.append(discord.ui.TextDisplay(body[:3000]))
    parts.append(gallery(picture))
    if buttons:
        parts.append(discord.ui.ActionRow(*buttons[:5]))
    if footer:
        parts.append(discord.ui.TextDisplay("-# " + style.lower(footer)))
    v = view or discord.ui.LayoutView(timeout=timeout)
    v.add_item(container(*parts, accent=accent))
    return v


class ConfirmView(discord.ui.LayoutView):
    def __init__(self, author_id: int, label: str = "Nuke", card: discord.ui.LayoutView = None):
        super().__init__(timeout=20)
        self.author_id = author_id
        self.confirmed = False
        if card is not None:
            for item in list(card.children):
                card.remove_item(item)
                self.add_item(item)
        self.confirm_btn = discord.ui.Button(label=label, style=discord.ButtonStyle.danger)
        self.cancel_btn = discord.ui.Button(label="Cancel", style=discord.ButtonStyle.secondary)
        self.confirm_btn.callback = self._confirm
        self.cancel_btn.callback = self._cancel
        self.add_item(discord.ui.ActionRow(self.confirm_btn, self.cancel_btn))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message("This button isn't for you.", ephemeral=True)
            return False
        return True

    async def _confirm(self, interaction: discord.Interaction):
        self.confirmed = True
        await interaction.response.defer()
        self.stop()

    async def _cancel(self, interaction: discord.Interaction):
        await interaction.response.defer()
        self.stop()


def link(label: str, url: str, icon_name: str = None):
    return discord.ui.Button(label=label, url=url, emoji=emoji(icon_name) if icon_name else None)
