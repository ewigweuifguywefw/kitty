import copy
import re
import secrets
import time

import discord
from discord.ext import commands

import auctions
import bundles
import crypto
import giftcards
import leveling
import limiteds
import modtools
import owners
import proxy
import robuxshop
import shop
import style
import tickets
import ui
import vouch
import watches

m = None

AREAS = ("robux", "limiteds", "shop", "crypto", "tickets", "vouch", "bundles", "giftcards",
         "auctions", "leveling", "watches", "proxy", "automod", "style")

TICKET_TYPES = (("shop", "shop", None), ("robux", "robux", "robux"),
                ("limited", "limiteds", "limiteds"), ("proxy", "proxy", "proxy"),
                ("pass", "seller pass", "pass"), ("cashout", "cashout", "cashout"),
                ("bundle", "bundle", "bundle"), ("giftcard", "gift card", "giftcard"),
                ("auction", "auction win", "auction"), ("giveaway", "giveaway claim", "giveaway"))

SHOP_METHODS = ("cashapp", "paypal", "venmo", "zelle", "btc", "ltc", "eth", "sol")
POST_STYLES = ("global", "buttons", "dropdown")
NUKE_PUNISHMENTS = ("strip", "kick", "ban")
WARN_ACTIONS = ("timeout", "kick", "ban")


def _is_staff(member):
    return owners.is_guild_staff(member)


def _money(raw, lo=None, hi=None):
    s = str(raw or "").replace("$", "").replace(",", "").strip()
    try:
        v = round(float(s), 2)
    except (TypeError, ValueError):
        return None, None, "that amount doesn't work."
    if lo is not None and v < lo:
        return None, None, f"that has to be at least {shop.money(lo)}."
    if hi is not None and v > hi:
        return None, None, f"that has to be at most {shop.money(hi)}."
    return v, shop.money(v), None


def _int(raw, lo=None, hi=None):
    s = str(raw or "").replace(",", "").strip()
    try:
        v = int(s)
    except (TypeError, ValueError):
        return None, None, "that has to be a whole number."
    if str(s).strip() != str(v) and "." in s:
        return None, None, "that has to be a whole number."
    if lo is not None and v < lo:
        return None, None, f"that has to be at least {lo}."
    if hi is not None and v > hi:
        return None, None, f"that has to be at most {hi}."
    return v, f"{v:,}", None


def _float(raw, lo=None, hi=None):
    s = str(raw or "").replace(",", "").strip()
    try:
        v = float(s)
    except (TypeError, ValueError):
        return None, None, "that number doesn't work."
    if lo is not None and v < lo:
        return None, None, f"that has to be at least {lo:g}."
    if hi is not None and v > hi:
        return None, None, f"that has to be at most {hi:g}."
    return v, f"{v:g}", None


def _bool(raw):
    s = str(raw or "").strip().lower()
    if s in ("on", "yes", "true", "enable", "enabled", "1"):
        return True, "on", None
    if s in ("off", "no", "false", "disable", "disabled", "0"):
        return False, "off", None
    return None, None, "say on or off."


def _text(raw, maxlen):
    s = str(raw or "").strip()
    return s[:maxlen], (s[:60] + "...") if len(s) > 60 else s, None


def _url(raw, maxlen):
    s = str(raw or "").strip()
    if not s:
        return "", "none", None
    if not s.startswith("http"):
        return None, None, "that has to be a link starting with https://"
    return s[:maxlen], s[:60], None


def _chan_id(guild, raw):
    s = str(raw or "").strip()
    if s.lower() in ("none", "off", "clear", "0", ""):
        return "clear", None, None
    mt = re.search(r"<#(\d+)>", s)
    if mt:
        ch = guild.get_channel(int(mt.group(1)))
        return ("set", ch.id, None) if ch is not None else (None, None, "i can't see that channel.")
    if re.fullmatch(r"\d{5,}", s):
        ch = guild.get_channel(int(s))
        return ("set", ch.id, None) if ch is not None else (None, None, "i can't see that channel.")
    ch = next((c for c in guild.text_channels if c.name.lower() == s.lower().lstrip("#")), None)
    if ch is None:
        ch = next((c for c in guild.text_channels if s.lower().lstrip("#") in c.name.lower()), None)
    return ("set", ch.id, None) if ch is not None else (None, None, "i can't find that channel.")


def _role_id(guild, raw):
    s = str(raw or "").strip()
    if s.lower() in ("none", "off", "clear", "0", ""):
        return "clear", None, None
    mt = re.search(r"<@&(\d+)>", s)
    if mt:
        r = guild.get_role(int(mt.group(1)))
        return ("set", r.id, None) if r is not None else (None, None, "i can't see that role.")
    if re.fullmatch(r"\d{5,}", s):
        r = guild.get_role(int(s))
        return ("set", r.id, None) if r is not None else (None, None, "i can't see that role.")
    r = next((x for x in guild.roles if x.name.lower() == s.lower().lstrip("@")), None)
    if r is None:
        r = next((x for x in guild.roles if s.lower().lstrip("@") in x.name.lower()), None)
    return ("set", r.id, None) if r is not None else (None, None, "i can't find that role.")


def _cat_id(guild, raw):
    s = str(raw or "").strip()
    if s.lower() in ("none", "off", "clear", "0", ""):
        return "clear", None, None
    mt = re.search(r"<#(\d+)>", s)
    if mt:
        ch = guild.get_channel(int(mt.group(1)))
        if ch is not None and isinstance(ch, discord.CategoryChannel):
            return "set", ch.id, None
        return None, None, "that's not a category."
    if re.fullmatch(r"\d{5,}", s):
        ch = guild.get_channel(int(s))
        if ch is not None and isinstance(ch, discord.CategoryChannel):
            return "set", ch.id, None
        return None, None, "that's not a category."
    ch = next((c for c in guild.categories if c.name.lower() == s.lower()), None)
    if ch is None:
        ch = next((c for c in guild.categories if s.lower() in c.name.lower()), None)
    return ("set", ch.id, None) if ch is not None else (None, None, "i can't find that category.")


def _color(raw, none_value=None):
    s = str(raw or "").strip()
    if s.lower() in ("none", "off", "clear", "default", ""):
        return none_value, "default", None
    if not re.fullmatch(r"#?[0-9a-fA-F]{6}", s):
        return None, None, "colours look like #ff5599."
    v = int(s.lstrip("#"), 16)
    return v, f"#{v:06x}", None


def _choice(raw, choices):
    s = str(raw or "").strip().lower()
    if s not in choices:
        return None, None, "pick one of: " + ", ".join(choices) + "."
    return s, s, None


def _methods(raw, allowed):
    parts = [p.strip().lower() for p in re.split(r"[,\s]+", str(raw or "")) if p.strip()]
    if not parts:
        return [], "none", None
    bad = [p for p in parts if p not in allowed]
    if bad:
        return None, None, "unknown method: " + ", ".join(bad) + ". pick from: " + ", ".join(allowed) + "."
    out = [p for p in allowed if p in parts]
    return out, ", ".join(out), None


def _numlist(raw, money=False, maxn=10):
    parts = [p.strip() for p in re.split(r"[,\s]+", str(raw or "")) if p.strip()]
    out = []
    for p in parts:
        v, _, err = _money(p) if money else _int(p)
        if err or v is None or v <= 0:
            return None, None, "those have to be numbers above 0, separated by commas."
        if v not in out:
            out.append(v)
    if not out:
        return None, None, "give at least one number."
    if len(out) > maxn:
        return None, None, f"ten is the most."
    return out, ", ".join(f"{v:g}" if isinstance(v, float) else f"{v:,}" for v in out), None


def _parse(guild, spec, raw):
    kind = spec["kind"]
    if kind == "money":
        return _money(raw, spec.get("lo"), spec.get("hi"))
    if kind == "int":
        return _int(raw, spec.get("lo"), spec.get("hi"))
    if kind == "float":
        return _float(raw, spec.get("lo"), spec.get("hi"))
    if kind == "bool":
        return _bool(raw)
    if kind == "text":
        return _text(raw, spec.get("max", 256))
    if kind == "url":
        return _url(raw, spec.get("max", 500))
    if kind == "channel":
        mode, vid, err = _chan_id(guild, raw)
        if err:
            return None, None, err
        if mode == "clear":
            return spec.get("none", 0), "none", None
        return vid, f"<#{vid}>", None
    if kind == "role":
        mode, vid, err = _role_id(guild, raw)
        if err:
            return None, None, err
        if mode == "clear":
            return spec.get("none"), "none", None
        return vid, f"<@&{vid}>", None
    if kind == "category":
        mode, vid, err = _cat_id(guild, raw)
        if err:
            return None, None, err
        if mode == "clear":
            return spec.get("none"), "none", None
        ch = guild.get_channel(vid)
        return vid, f"#{ch.name}" if ch else "set", None
    if kind == "color":
        return _color(raw, spec.get("none"))
    if kind == "choice":
        return _choice(raw, spec["choices"])
    if kind == "methods":
        return _methods(raw, spec["allowed"])
    if kind == "numlist":
        return _numlist(raw, spec.get("money", False), spec.get("max", 10))
    return None, None, "that setting doesn't work."


def _fmt(guild, spec, value):
    kind = spec["kind"]
    if value is None or value == "" or value == 0:
        if kind in ("channel", "role", "category", "color"):
            return "none"
        if kind == "methods":
            return "none"
        if kind == "numlist":
            return "none"
        if kind == "bool":
            return "off"
        if kind == "text" or kind == "url":
            return "none"
        if kind == "money":
            return shop.money(0)
        return "0"
    if kind == "money":
        return shop.money(float(value))
    if kind == "int":
        return f"{int(value):,}"
    if kind == "float":
        return f"{float(value):g}"
    if kind == "bool":
        return "on" if value else "off"
    if kind == "text" or kind == "url":
        s = str(value)
        return (s[:60] + "...") if len(s) > 60 else s
    if kind == "channel":
        return f"<#{int(value)}>"
    if kind == "role":
        return f"<@&{int(value)}>"
    if kind == "category":
        ch = guild.get_channel(int(value))
        return f"#{ch.name}" if ch else "set"
    if kind == "color":
        if isinstance(value, str):
            return value if value.startswith("#") else f"#{value}"
        return f"#{int(value):06x}"
    if kind == "choice":
        return str(value)
    if kind == "methods":
        return ", ".join(str(x) for x in value)
    if kind == "numlist":
        return ", ".join(f"{v:g}" if isinstance(v, float) else f"{v:,}" for v in value)
    return str(value)


def _get(cfg, path):
    d = cfg
    for k in path:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def _put(cfg, path, value):
    d = cfg
    for k in path[:-1]:
        d = d.setdefault(k, {})
    d[path[-1]] = value


def _cfg(area, gid):
    if area == "robux":
        return robuxshop.cfg(gid)
    if area == "limiteds":
        return limiteds.cfg(gid)
    if area == "shop":
        return shop.cfg(gid)
    if area == "crypto":
        return crypto.cfg(gid)
    if area == "tickets":
        return tickets.cfg(gid)
    if area == "vouch":
        return vouch.cfg(gid)
    if area == "bundles":
        return bundles.cfg(gid)
    if area == "giftcards":
        return giftcards.cfg(gid)
    if area == "auctions":
        return auctions.cfg(gid)
    if area == "leveling":
        return leveling.cfg(gid)
    if area == "watches":
        return watches.cfg(gid)
    if area == "proxy":
        return proxy.cfg(gid)
    if area == "automod":
        return modtools.cfg(gid)
    return {}


SETTINGS = {
    "robux": {
        "rate": {"kind": "money", "path": ("rate",), "lo": 0},
        "stock": {"kind": "int", "path": ("stock",), "lo": 0},
        "presets": {"kind": "numlist", "path": ("presets",), "max": 10},
        "note": {"kind": "text", "path": ("note",), "max": 2000},
        "panel_channel": {"kind": "channel", "path": ("panel_channel",), "none": 0},
        "stock_channel": {"kind": "channel", "path": ("stock_channel",), "none": 0},
        "log_channel": {"kind": "channel", "path": ("log_channel",), "none": 0},
        "max_tickets": {"kind": "int", "path": ("max_tickets",), "lo": 0, "hi": 25},
        "post_style": {"kind": "choice", "path": ("post_style",), "choices": POST_STYLES},
        "post_color": {"kind": "color", "path": ("post_color",), "none": None},
        "panel_title": {"kind": "text", "path": ("panel_title",), "max": 256},
        "stock_title": {"kind": "text", "path": ("stock_title",), "max": 256},
    },
    "limiteds": {
        "rap_rate": {"kind": "money", "path": ("rap_rate",), "lo": 0},
        "show_rate": {"kind": "bool", "path": ("show_rate",)},
        "reserve_minutes": {"kind": "int", "path": ("reserve_minutes",), "lo": 1, "hi": 1440},
        "note": {"kind": "text", "path": ("note",), "max": 2000},
        "panel_channel": {"kind": "channel", "path": ("panel_channel",), "none": 0},
        "stock_channel": {"kind": "channel", "path": ("stock_channel",), "none": 0},
        "log_channel": {"kind": "channel", "path": ("log_channel",), "none": 0},
        "max_tickets": {"kind": "int", "path": ("max_tickets",), "lo": 0, "hi": 25},
        "post_style": {"kind": "choice", "path": ("post_style",), "choices": POST_STYLES},
        "post_color": {"kind": "color", "path": ("post_color",), "none": None},
        "panel_title": {"kind": "text", "path": ("panel_title",), "max": 256},
        "stock_title": {"kind": "text", "path": ("stock_title",), "max": 256},
    },
    "shop": {
        "title": {"kind": "text", "path": ("title",), "max": 256},
        "description": {"kind": "text", "path": ("description",), "max": 2000},
        "placeholder": {"kind": "text", "path": ("placeholder",), "max": 150},
        "welcome": {"kind": "text", "path": ("welcome",), "max": 2000},
        "cashapp_note": {"kind": "text", "path": ("cashapp_note",), "max": 100},
        "color": {"kind": "color", "path": ("color",), "none": "#e0569c"},
        "image": {"kind": "url", "path": ("image",), "max": 500},
        "paypal": {"kind": "text", "path": ("paypal",), "max": 100},
        "venmo": {"kind": "text", "path": ("venmo",), "max": 64},
        "zelle": {"kind": "text", "path": ("zelle",), "max": 100},
        "category": {"kind": "category", "path": ("category",), "none": None},
        "customer_role": {"kind": "role", "path": ("customer_role",), "none": None},
        "buyer_role": {"kind": "role", "path": ("buyer_role",), "none": None},
        "sales_channel": {"kind": "channel", "path": ("sales_channel",), "none": None},
        "methods": {"kind": "methods", "path": ("methods",), "allowed": SHOP_METHODS},
        "dm_delivery": {"kind": "bool", "path": ("dm_delivery",)},
    },
    "crypto": {
        "timeout": {"kind": "int", "path": ("timeout",), "lo": 5, "hi": 1440},
        "min_usd": {"kind": "money", "path": ("min_usd",), "lo": 0.5, "hi": 1000000},
        "max_usd": {"kind": "money", "path": ("max_usd",), "lo": 0.5, "hi": 1000000},
        "staff_only": {"kind": "bool", "path": ("staff_only",)},
        "only_tickets": {"kind": "bool", "path": ("only_tickets",)},
        "log_channel": {"kind": "channel", "path": ("log_channel",), "none": None},
    },
    "tickets": {
        "category": {"kind": "category", "path": ("category",), "none": None},
        "log_channel": {"kind": "channel", "path": ("log_channel",), "none": None},
        "ask_reason": {"kind": "bool", "path": ("ask_reason",)},
        "dm_transcript": {"kind": "bool", "path": ("dm_transcript",)},
        "ping_staff": {"kind": "bool", "path": ("ping_staff",)},
        "show_claim": {"kind": "bool", "path": ("show_claim",)},
        "ratings": {"kind": "bool", "path": ("ratings",)},
        "staff_close_only": {"kind": "bool", "path": ("staff_close_only",)},
        "claim_rename": {"kind": "bool", "path": ("claim_rename",)},
        "ping_opener": {"kind": "bool", "path": ("ping_opener",)},
        "max_open": {"kind": "int", "path": ("max_open",), "lo": 0, "hi": 50},
        "open_cooldown": {"kind": "int", "path": ("open_cooldown",), "lo": 0, "hi": 10080},
        "name": {"kind": "text", "path": ("name",), "max": 80},
        "welcome": {"kind": "text", "path": ("welcome",), "max": 3000},
        "auto_close_hours": {"kind": "int", "path": ("auto_close_hours",), "lo": 0, "hi": 720},
        "unpaid_close_minutes": {"kind": "int", "path": ("unpaid_close_minutes",), "lo": 0, "hi": 43200},
        "panel_style": {"kind": "choice", "path": ("panel_style",), "choices": ("global", "buttons", "menu")},
        "menu_placeholder": {"kind": "text", "path": ("menu_placeholder",), "max": 150},
        "panel_title": {"kind": "text", "path": ("panel", "title"), "max": 256},
        "panel_description": {"kind": "text", "path": ("panel", "description"), "max": 4000},
        "panel_color": {"kind": "color", "path": ("panel", "color"), "none": ""},
        "panel_button": {"kind": "text", "path": ("panel", "button_label"), "max": 80},
        "panel_emoji": {"kind": "text", "path": ("panel", "button_emoji"), "max": 64},
        "panel_image": {"kind": "url", "path": ("panel", "image"), "max": 500},
    },
    "vouch": {
        "channel": {"kind": "channel", "path": ("channel",), "none": 0},
    },
    "bundles": {
        "enabled": {"kind": "bool", "path": ("enabled",)},
        "max_tickets": {"kind": "int", "path": ("max_tickets",), "lo": 0, "hi": 25},
        "panel_channel": {"kind": "channel", "path": ("panel_channel",), "none": 0},
        "panel_title": {"kind": "text", "path": ("panel_title",), "max": 256},
        "post_color": {"kind": "color", "path": ("post_color",), "none": None},
    },
    "giftcards": {
        "enabled": {"kind": "bool", "path": ("enabled",)},
        "presets": {"kind": "numlist", "path": ("presets",), "money": True, "max": 10},
        "expiry_days": {"kind": "int", "path": ("expiry_days",), "lo": 0, "hi": 3650},
        "max_tickets": {"kind": "int", "path": ("max_tickets",), "lo": 0, "hi": 25},
    },
    "auctions": {
        "enabled": {"kind": "bool", "path": ("enabled",)},
        "duration": {"kind": "float", "path": ("default_duration_hours",), "lo": 1, "hi": 720},
        "increment": {"kind": "money", "path": ("default_min_increment",), "lo": 0},
        "pay_window": {"kind": "float", "path": ("pay_window_hours",), "lo": 1, "hi": 720},
        "channel": {"kind": "channel", "path": ("channel",), "none": 0},
    },
    "leveling": {
        "enabled": {"kind": "bool", "path": ("enabled",)},
        "xp_message": {"kind": "int", "path": ("xp_per_message",), "lo": 0, "hi": 1000},
        "msg_cooldown": {"kind": "int", "path": ("message_cooldown",), "lo": 0, "hi": 86400},
        "xp_dollar": {"kind": "int", "path": ("xp_per_dollar",), "lo": 0, "hi": 10000},
    },
    "watches": {
        "enabled": {"kind": "bool", "path": ("enabled",)},
        "dm_alerts": {"kind": "bool", "path": ("dm_alerts",)},
        "drop_pct": {"kind": "float", "path": ("default_drop_pct",), "lo": 1, "hi": 99},
        "cooldown_hours": {"kind": "float", "path": ("cooldown_hours",), "lo": 0, "hi": 720},
        "max_per_user": {"kind": "int", "path": ("max_per_user",), "lo": 1, "hi": 25},
        "alert_channel": {"kind": "channel", "path": ("alert_channel",), "none": 0},
    },
    "proxy": {
        "enabled": {"kind": "bool", "path": ("enabled",)},
        "seller_role": {"kind": "role", "path": ("seller_role",), "none": 0},
        "robux_enabled": {"kind": "bool", "path": ("robux_enabled",)},
        "limiteds_enabled": {"kind": "bool", "path": ("limiteds_enabled",)},
        "mm_fee": {"kind": "float", "path": ("mm_fee_percent",), "lo": 0, "hi": 100},
        "ticket_category": {"kind": "category", "path": ("ticket_category",), "none": 0},
        "mm_ping_role": {"kind": "role", "path": ("mm_ping_role",), "none": 0},
        "max_listings": {"kind": "int", "path": ("max_listings",), "lo": 0, "hi": 500},
        "warranty_days": {"kind": "int", "path": ("warranty_days",), "lo": 0, "hi": 365},
        "payout_methods": {"kind": "methods", "path": ("payout_methods",), "allowed": proxy.METHODS},
        "instructions_dm": {"kind": "text", "path": ("instructions_dm",), "max": 4000},
        "poison_warning": {"kind": "text", "path": ("poison_warning",), "max": 4000},
        "payout_welcome": {"kind": "text", "path": ("payout_welcome",), "max": 4000},
        "ticket_warning": {"kind": "text", "path": ("ticket_warning",), "max": 4000},
        "pass_text": {"kind": "text", "path": ("pass_text",), "max": 4000},
        "pass_line": {"kind": "text", "path": ("pass_line",), "max": 4000},
        "pass_color": {"kind": "color", "path": ("pass_color",), "none": 0x4E9A6B},
    },
    "automod": {
        "invites": {"kind": "bool", "path": ("automod", "invites")},
        "links": {"kind": "bool", "path": ("automod", "links")},
        "allow_gifs": {"kind": "bool", "path": ("automod", "allow_gifs")},
        "max_mentions": {"kind": "int", "path": ("automod", "max_mentions"), "lo": 0, "hi": 100},
        "caps": {"kind": "bool", "path": ("automod", "caps")},
        "caps_percent": {"kind": "int", "path": ("automod", "caps_percent"), "lo": 0, "hi": 100},
        "caps_min": {"kind": "int", "path": ("automod", "caps_min"), "lo": 0},
        "raid_enabled": {"kind": "bool", "path": ("antiraid", "enabled")},
        "raid_joins": {"kind": "int", "path": ("antiraid", "joins"), "lo": 1, "hi": 100},
        "raid_seconds": {"kind": "int", "path": ("antiraid", "seconds"), "lo": 1, "hi": 3600},
        "raid_min_age": {"kind": "int", "path": ("antiraid", "min_age_days"), "lo": 0, "hi": 365},
        "raid_minutes": {"kind": "int", "path": ("antiraid", "raid_minutes"), "lo": 1, "hi": 1440},
        "nuke_enabled": {"kind": "bool", "path": ("antinuke", "enabled")},
        "nuke_seconds": {"kind": "int", "path": ("antinuke", "seconds"), "lo": 1, "hi": 3600},
        "nuke_punishment": {"kind": "choice", "path": ("antinuke", "punishment"), "choices": NUKE_PUNISHMENTS},
        "nuke_restore": {"kind": "bool", "path": ("antinuke", "auto_restore")},
        "nuke_restore_minutes": {"kind": "int", "path": ("antinuke", "restore_minutes"), "lo": 1, "hi": 1440},
        "modlog_channel": {"kind": "channel", "path": ("modlog", "channel"), "none": None},
        "modlog_actions": {"kind": "bool", "path": ("modlog", "actions")},
        "modlog_automod": {"kind": "bool", "path": ("modlog", "automod")},
        "modlog_messages": {"kind": "bool", "path": ("modlog", "messages")},
        "modlog_joins": {"kind": "bool", "path": ("modlog", "joins")},
    },
}


async def _refresh(guild, area, setting=None):
    try:
        if area == "robux":
            await robuxshop.refresh_stock(guild)
            await robuxshop.refresh_panel(guild)
        elif area == "limiteds":
            if setting == "rap_rate":
                await limiteds.refresh_listings_rap(guild.id)
            await limiteds.refresh_stock(guild)
            await limiteds.refresh_panel(guild)
        elif area == "bundles":
            await bundles.refresh_panel(guild)
        elif area == "shop":
            await proxy.refresh_pass_post(guild)
        elif area == "proxy":
            await proxy.refresh_pass_post(guild)
            await robuxshop.refresh_panel(guild)
            await robuxshop.refresh_stock(guild)
            await limiteds.refresh_panel(guild)
            await limiteds.refresh_stock(guild)
        elif area == "tickets":
            await tickets.refresh_panels(guild)
        elif area == "crypto":
            await tickets.sync_guild(guild)
    except Exception:
        pass


async def _apply_scalar(guild, area, setting, raw):
    spec = SETTINGS[area].get(setting)
    if spec is None:
        return False, f"there's no {setting} setting here.", f"{m.PREFIX}setup {area}"
    if raw is None or str(raw).strip() == "":
        return False, f"give a value for {setting}.", f"{m.PREFIX}setup {area} {setting} <value>"
    value, display, err = _parse(guild, spec, raw)
    if err:
        return False, err, None
    if area == "shop" and setting == "color" and isinstance(value, int):
        value = f"#{value:06x}"
        display = value
    if area == "tickets" and setting == "panel_color" and isinstance(value, int):
        value = f"#{value:06x}"
        display = value
    if area == "crypto" and setting == "max_usd":
        c = crypto.cfg(guild.id)
        if value < float(c.get("min_usd") or 0):
            value = float(c.get("min_usd") or 0)
            display = shop.money(value)
    cfg = _cfg(area, guild.id)
    _put(cfg, spec["path"], value)
    m.store.save()
    await _refresh(guild, area, setting)
    return True, f"{area} {setting} is now {display}.", None


async def _set_scalar(ctx, area, setting, raw):
    ok, text, usage = await _apply_scalar(ctx.guild, area, setting, raw)
    if ok:
        return await m.ok(ctx, text, title="setup")
    return await m.err(ctx, text, title="setup", usage=usage)


def _area_rows(guild, area):
    cfg = _cfg(area, guild.id)
    rows = []
    for name, spec in SETTINGS[area].items():
        rows.append((name, _fmt(guild, spec, _get(cfg, spec["path"]))))
    rows.extend(_extra_rows(guild, area, cfg))
    return rows


def _extra_rows(guild, area, cfg):
    if area == "shop":
        tiers = cfg.get("tiers") or []
        bits = []
        for i, t in enumerate(tiers, 1):
            r = guild.get_role(int(t.get("role") or 0)) if t.get("role") else None
            bits.append(f"${float(t.get('min') or 0):g} {r.mention if r else 'no role'}")
        out = [("tiers", " // ".join(bits) if bits else "none")]
        out.append(("items", f"{len(cfg.get('items') or [])} item(s)"))
        out.append(("subs", f"{len(cfg.get('subs') or [])} plan(s)"))
        return out
    if area == "tickets":
        c = cfg
        cats = c.get("type_categories") or {}
        logs = c.get("type_logs") or {}
        bits = []
        for tid, label, _ in TICKET_TYPES:
            cat = guild.get_channel(int(cats[tid])) if cats.get(tid) else None
            log = guild.get_channel(int(logs[tid])) if logs.get(tid) else None
            bits.append(f"{label}: {'#' + cat.name if cat else 'default'} / {'#' + log.name if log else 'default'}")
        out = [("per type", " // ".join(bits))]
        counters = c.get("counters") or {}
        out.append(("counters", ", ".join(f"{label} {int(counters.get(p) or 0)}" for _, label, p in TICKET_TYPES if p) if counters else "none set"))
        out.append(("staff roles", ", ".join(f"<@&{r}>" for r in c.get("staff_roles") or []) or "none"))
        out.append(("types", f"{len(c.get('types') or [])} custom type(s)"))
        out.append(("auto replies", f"{len(c.get('auto_replies') or [])} rule(s)"))
        return out
    if area == "crypto":
        rows = []
        for coin in ("btc", "ltc", "eth", "sol"):
            a = str((cfg.get("addresses") or {}).get(coin) or "")
            conf = (cfg.get("confirmations") or {}).get(coin)
            rows.append((coin, (a[:8] + "..." + a[-4:] if len(a) > 12 else a or "none") + f" // {conf} confs"))
        return rows
    if area == "limiteds":
        return [("listings", f"{len(cfg.get('listings') or [])} item(s)")]
    if area == "bundles":
        return [("bundles", f"{len(cfg.get('bundles') or [])} bundle(s)")]
    if area == "giftcards":
        return [("codes", f"{len(giftcards.codes(guild.id))} code(s)")]
    if area == "leveling":
        lv = leveling._levels(guild.id)
        bits = []
        for x in lv:
            r = guild.get_role(int(x.get("role") or 0)) if x.get("role") else None
            bits.append(f"{x['xp']}xp {r.mention if r else 'no role'}")
        return [("levels", " // ".join(bits) if bits else "none")]
    if area == "watches":
        return [("watches", f"{len(watches.watches(guild.id))} watch(es)")]
    if area == "proxy":
        rows = [("tiers", f"{len(proxy.tiers(guild.id))} tier(s)"),
                ("pass plans", f"{len(proxy.seller_plans(guild.id))} plan(s)")]
        return rows
    if area == "automod":
        a = cfg.get("automod") or {}
        rows = [("allowed domains", ", ".join(a.get("allowed_domains") or []) or "none"),
                ("ignored channels", ", ".join(f"<#{x}>" for x in a.get("ignored_channels") or []) or "none"),
                ("warn rules", ", ".join(f"{r.get('count')}x {r.get('action')}" for r in cfg.get("warn_rules") or []) or "none")]
        return rows
    return []


def _find(items, match):
    s = str(match or "").strip().lower()
    for it in items or []:
        if str(it.get("id") or "").lower() == s:
            return it
    for it in items or []:
        if str(it.get("name") or "").strip().lower() == s:
            return it
    for it in items or []:
        if str(it.get("label") or "").strip().lower() == s:
            return it
    return None


def _split_name_field(rest, items, fields):
    words = str(rest or "").split()
    for i in range(len(words) - 1, 0, -1):
        name = " ".join(words[:i])
        if _find(items, name) is None:
            continue
        if words[i].lower() in fields and i + 1 < len(words):
            return name, words[i].lower(), " ".join(words[i + 1:])
    return None, None, None


def _is_num(s):
    try:
        float(str(s).replace("$", "").replace(",", "").replace("%", "").strip())
        return True
    except (TypeError, ValueError):
        return False


async def _list_set(ctx, area, items, match, field, raw, fields, refresh_area=None, deny_none=()):
    it = _find(items, match)
    if it is None:
        return await m.err(ctx, "couldn't find that one.", title="setup")
    spec = fields.get(field)
    if spec is None:
        return await m.err(ctx, f"there's no {field} field here.", title="setup")
    value, display, err = _parse(ctx.guild, spec, raw)
    if err:
        return await m.err(ctx, err, title="setup")
    if field in deny_none and value is None:
        return await m.err(ctx, "that one needs a value.", title="setup")
    if spec.get("str_color") and isinstance(value, int):
        value = f"#{value:06x}"
        display = value
    it[spec["path"][0]] = value
    m.store.save()
    if refresh_area:
        await _refresh(ctx.guild, refresh_area)
    return await m.ok(ctx, f"updated {it.get('name') or it.get('id')}: {field} is now {display}.", title="setup")


async def _area_robux(ctx, setting, value):
    if setting == "addstock":
        v, _, err = _int(value, 1, None)
        if err:
            return await m.err(ctx, "give a whole number above 0.", title="setup")
        c = robuxshop.cfg(ctx.guild.id)
        c["stock"] = int(c.get("stock") or 0) + v
        m.store.save()
        await _refresh(ctx.guild, "robux")
        return await m.ok(ctx, f"added {v:,} robux. stock is now {int(c['stock']):,}.", title="setup")
    return await _set_scalar(ctx, "robux", setting, value)


async def _list_limiteds(ctx):
    c = limiteds.cfg(ctx.guild.id)
    rows = []
    for l in c.get("listings") or []:
        mode = l.get("price_mode") or "auto"
        price = limiteds.price_for(l, ctx.guild.id)
        rows.append((l.get("name") or f"item {l.get('asset_id')}",
                     f"rap {int(l.get('rap') or 0):,} // {shop.money(price)} // {mode} // {l.get('status') or 'available'}"))
    if not rows:
        return await ctx.send(view=ui.panel("setup // limiteds items", "nothing listed yet."))
    await ctx.send(view=ui.panel("setup // limiteds items", rows=rows))


async def _area_limiteds(ctx, setting, value):
    if setting == "item":
        parts = (value or "").split()
        if not parts:
            return await _list_limiteds(ctx)
        op = parts[0].lower()
        if op == "list":
            return await _list_limiteds(ctx)
        if op == "add":
            mt = re.search(r"(\d{3,})", " ".join(parts[1:]))
            if not mt:
                return await m.err(ctx, "give an item id or a catalog link.", title="setup",
                                   usage=f"{m.PREFIX}setup limiteds item add <item id> [manual price]")
            asset_id = int(mt.group(1))
            price = None
            rest = [p for p in parts[1:] if p != mt.group(1) and not p.startswith("http")]
            if rest:
                price, _, err = _money(rest[-1], 0.01, None)
                if err:
                    return await m.err(ctx, "the manual price has to be a number above $0.", title="setup")
            if limiteds.listing_of(ctx.guild.id, asset_id) is not None:
                return await m.err(ctx, "that item is already listed.", title="setup")
            try:
                info = await limiteds.fetch_item(asset_id)
            except Exception:
                info = None
            if info is None:
                return await m.err(ctx, "couldn't find that item. check the id.", title="setup")
            limiteds.add_listing(ctx.guild.id, info, "manual" if price else "auto", price or 0)
            await _refresh(ctx.guild, "limiteds")
            return await m.ok(ctx, f"listed **{info['name']}**.", title="setup")
        if op == "remove":
            mt = re.search(r"(\d{3,})", " ".join(parts[1:]))
            if not mt:
                return await m.err(ctx, "give an item id.", title="setup")
            if not limiteds.remove_listing(ctx.guild.id, int(mt.group(1))):
                return await m.err(ctx, "that item isn't listed, or it's reserved mid-sale.", title="setup")
            await _refresh(ctx.guild, "limiteds")
            return await m.ok(ctx, "item removed.", title="setup")
        return await m.err(ctx, "item takes add, remove or list.", title="setup",
                           usage=f"{m.PREFIX}setup limiteds item add <item id> [manual price]")
    return await _set_scalar(ctx, "limiteds", setting, value)


SHOP_ITEM_FIELDS = {
    "name": {"kind": "text", "path": ("name",), "max": 100},
    "price": {"kind": "money", "path": ("price",), "lo": 0.01},
    "emoji": {"kind": "text", "path": ("emoji",), "max": 64},
    "description": {"kind": "text", "path": ("description",), "max": 90},
    "delivery": {"kind": "text", "path": ("delivery",), "max": 2000},
    "role": {"kind": "role", "path": ("role",), "none": None},
    "stock": {"kind": "int", "path": ("stock",), "lo": -1},
}

SHOP_SUB_FIELDS = {
    "name": {"kind": "text", "path": ("name",), "max": 100},
    "price": {"kind": "money", "path": ("price",), "lo": 0.01},
    "days": {"kind": "int", "path": ("days",), "lo": 1, "hi": 3650},
    "role": {"kind": "role", "path": ("role",), "none": None},
}


def _split_tail_numbers(text, count):
    toks = str(text or "").split()
    nums = []
    i = len(toks) - 1
    while i >= 0 and len(nums) < count and _is_num(toks[i]):
        nums.insert(0, toks[i])
        i -= 1
    return " ".join(toks[:i + 1]), nums


async def _area_shop(ctx, setting, value):
    c = shop.cfg(ctx.guild.id)
    if setting == "cashapp":
        tag = str(value or "").strip().lstrip("$")
        if tag and not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,19}", tag):
            return await m.err(ctx, "that doesn't look like a $cashtag.", title="setup")
        c["cashapp"] = tag
        m.store.save()
        return await m.ok(ctx, f"shop cashapp is now {'$' + tag if tag else 'none'}.", title="setup")
    if setting == "tier":
        parts = (value or "").split()
        if len(parts) < 2:
            return await m.err(ctx, "pick a tier 1 to 6 and a minimum spend.", title="setup",
                               usage=f"{m.PREFIX}setup shop tier <1-6> <min spend> [@role]")
        n, _, err = _int(parts[0], 1, 6)
        if err:
            return await m.err(ctx, "tiers go from 1 to 6.", title="setup")
        tmin, _, err = _money(parts[1], 0, None)
        if err:
            return await m.err(ctx, "the minimum spend has to be a number.", title="setup")
        tiers = c.setdefault("tiers", [])
        while len(tiers) < 6:
            tiers.append({"min": 0, "role": None})
        tiers[n - 1]["min"] = tmin
        if len(parts) > 2:
            mode, vid, rerr = _role_id(ctx.guild, " ".join(parts[2:]))
            if rerr:
                return await m.err(ctx, rerr, title="setup")
            tiers[n - 1]["role"] = vid if mode == "set" else None
        m.store.save()
        return await m.ok(ctx, f"tier {n} is now {shop.money(tmin)}.", title="setup")
    if setting == "tiers":
        rows = []
        for i, t in enumerate(c.get("tiers") or [], 1):
            r = ctx.guild.get_role(int(t.get("role") or 0)) if t.get("role") else None
            rows.append((f"tier {i}", f"{shop.money(float(t.get('min') or 0))} // {r.mention if r else 'no role'}"))
        return await ctx.send(view=ui.panel("setup // spend tiers", rows=rows))
    if setting == "item":
        parts = (value or "").split()
        if not parts:
            return await _list_shop_items(ctx)
        op = parts[0].lower()
        if op == "list":
            return await _list_shop_items(ctx)
        if op == "add":
            name, nums = _split_tail_numbers(" ".join(parts[1:]), 2)
            if not nums or not name.strip():
                return await m.err(ctx, "give a name and a price.", title="setup",
                                   usage=f"{m.PREFIX}setup shop item add <name> <price> [stock]")
            price, _, err = _money(nums[-2] if len(nums) > 1 else nums[-1], 0.01, None)
            if err:
                return await m.err(ctx, "the price has to be above $0.", title="setup")
            stock = -1
            if len(nums) > 1:
                stock, _, err = _int(nums[-1], -1, None)
                if err:
                    return await m.err(ctx, "the stock has to be a whole number.", title="setup")
            iid = secrets.token_hex(3)
            c.setdefault("items", []).append({"id": iid, "name": name.strip()[:100], "price": price,
                                              "emoji": "", "description": "", "delivery": "",
                                              "role": None, "stock": stock})
            m.store.save()
            return await m.ok(ctx, f"added **{name.strip()[:100]}** for {shop.money(price)}.", title="setup")
        if op == "remove":
            it = _find(c.get("items") or [], " ".join(parts[1:]))
            if it is None:
                return await m.err(ctx, "couldn't find that item.", title="setup")
            c["items"] = [x for x in c["items"] if x is not it]
            m.store.save()
            return await m.ok(ctx, "item removed.", title="setup")
        if op == "set":
            rest = " ".join(parts[1:])
            name, field, val = _split_name_field(rest, c.get("items") or [], SHOP_ITEM_FIELDS)
            if name is None:
                return await m.err(ctx, "say which item, which field and the new value.", title="setup",
                                   usage=f"{m.PREFIX}setup shop item set <item> <field> <value>")
            return await _list_set(ctx, "shop", c.get("items") or [], name, field, val,
                                   SHOP_ITEM_FIELDS)
        return await m.err(ctx, "item takes add, remove, set or list.", title="setup")
    if setting == "sub":
        parts = (value or "").split()
        if not parts:
            return await _list_shop_subs(ctx)
        op = parts[0].lower()
        if op == "list":
            return await _list_shop_subs(ctx)
        if op == "add":
            rest = " ".join(parts[1:])
            toks = rest.split()
            if len(toks) < 4 or not re.search(r"<@&\d+>", toks[-1]):
                return await m.err(ctx, "a plan needs a name, a price, days and a role.", title="setup",
                                   usage=f"{m.PREFIX}setup shop sub add <name> <price> <days> @role")
            mode, rid, rerr = _role_id(ctx.guild, toks[-1])
            if rerr or mode != "set":
                return await m.err(ctx, "that role doesn't work.", title="setup")
            days, _, err = _int(toks[-2], 1, 3650)
            if err:
                return await m.err(ctx, "days has to be a whole number from 1 to 3650.", title="setup")
            price, _, err = _money(toks[-3], 0.01, None)
            if err:
                return await m.err(ctx, "the price has to be above $0.", title="setup")
            name = " ".join(toks[:-3]).strip()
            if not name:
                return await m.err(ctx, "give the plan a name.", title="setup")
            c.setdefault("subs", []).append({"id": secrets.token_hex(3), "name": name[:100], "price": price,
                                             "role": rid, "days": days})
            m.store.save()
            await _refresh(ctx.guild, "shop")
            return await m.ok(ctx, f"added **{name[:100]}** for {shop.money(price)} every {days} days.", title="setup")
        if op == "remove":
            p = _find(c.get("subs") or [], " ".join(parts[1:]))
            if p is None:
                return await m.err(ctx, "couldn't find that plan.", title="setup")
            c["subs"] = [x for x in c["subs"] if x is not p]
            m.store.save()
            await _refresh(ctx.guild, "shop")
            return await m.ok(ctx, "plan removed.", title="setup")
        if op == "set":
            rest = " ".join(parts[1:])
            name, field, val = _split_name_field(rest, c.get("subs") or [], SHOP_SUB_FIELDS)
            if name is None:
                return await m.err(ctx, "say which plan, which field and the new value.", title="setup",
                                   usage=f"{m.PREFIX}setup shop sub set <plan> <field> <value>")
            return await _list_set(ctx, "shop", c.get("subs") or [], name, field, val,
                                   SHOP_SUB_FIELDS, refresh_area="shop", deny_none=("role",))
        return await m.err(ctx, "sub takes add, remove, set or list.", title="setup")
    return await _set_scalar(ctx, "shop", setting, value)


async def _list_shop_items(ctx):
    c = shop.cfg(ctx.guild.id)
    rows = []
    for it in c.get("items") or []:
        r = ctx.guild.get_role(int(it.get("role") or 0)) if it.get("role") else None
        stock = "unlimited" if int(it.get("stock", -1)) < 0 else f"{int(it['stock'])} left"
        rows.append((it.get("name") or it.get("id"), f"{shop.money(float(it.get('price') or 0))} // {stock} // {r.mention if r else 'no role'}"))
    if not rows:
        return await ctx.send(view=ui.panel("setup // shop items", "no items yet."))
    await ctx.send(view=ui.panel("setup // shop items", rows=rows))


async def _list_shop_subs(ctx):
    c = shop.cfg(ctx.guild.id)
    rows = []
    for p in c.get("subs") or []:
        r = ctx.guild.get_role(int(p.get("role") or 0)) if p.get("role") else None
        rows.append((p.get("name") or p.get("id"), f"{shop.money(float(p.get('price') or 0))} // {int(p.get('days') or 0)} days // {r.mention if r else 'no role'}"))
    if not rows:
        return await ctx.send(view=ui.panel("setup // subscriptions", "no plans yet."))
    await ctx.send(view=ui.panel("setup // subscriptions", rows=rows))


async def _area_crypto(ctx, setting, value):
    c = crypto.cfg(ctx.guild.id)
    if setting == "address":
        parts = (value or "").split()
        if len(parts) < 2:
            return await m.err(ctx, "say which coin and the address.", title="setup",
                               usage=f"{m.PREFIX}setup crypto address <btc|ltc|eth|sol> <address>")
        coin = parts[0].lower()
        if coin not in crypto.COINS:
            return await m.err(ctx, "pick one of: btc, ltc, eth, sol.", title="setup")
        addr = parts[1].strip()
        if not crypto.valid_address(coin, addr):
            return await m.err(ctx, "that doesn't look like a real address for that coin.", title="setup")
        c.setdefault("addresses", {})[coin] = addr
        m.store.save()
        await _refresh(ctx.guild, "crypto")
        shown = addr[:6] + "..." + addr[-4:] if len(addr) > 10 else addr
        return await m.ok(ctx, f"{coin} address set to {shown}.", title="setup")
    if setting == "confirmations":
        parts = (value or "").split()
        if len(parts) < 2:
            return await m.err(ctx, "say which coin and how many confirmations.", title="setup",
                               usage=f"{m.PREFIX}setup crypto confirmations <btc|ltc|eth|sol> <number>")
        coin = parts[0].lower()
        if coin not in crypto.COINS:
            return await m.err(ctx, "pick one of: btc, ltc, eth, sol.", title="setup")
        n, _, err = _int(parts[1], 1, 100)
        if err:
            return await m.err(ctx, "confirmations has to be a whole number from 1 to 100.", title="setup")
        c.setdefault("confirmations", {})[coin] = n
        m.store.save()
        return await m.ok(ctx, f"{coin} needs {n} confirmation(s).", title="setup")
    return await _set_scalar(ctx, "crypto", setting, value)


TICKET_TYPE_FIELDS = {
    "label": {"kind": "text", "path": ("label",), "max": 80},
    "emoji": {"kind": "text", "path": ("emoji",), "max": 64},
    "color": {"kind": "color", "path": ("color",), "none": "", "str_color": True},
    "max_open": {"kind": "int", "path": ("max_open",), "lo": 0, "hi": 10},
    "category": {"kind": "category", "path": ("category",), "none": None},
    "log_channel": {"kind": "channel", "path": ("log_channel",), "none": None},
    "name": {"kind": "text", "path": ("name",), "max": 80},
    "welcome": {"kind": "text", "path": ("welcome",), "max": 3000},
    "description": {"kind": "text", "path": ("description",), "max": 100},
    "style": {"kind": "choice", "path": ("style",), "choices": ("blurple", "grey", "green", "red")},
}


async def _list_ticket_types(ctx):
    c = tickets.cfg(ctx.guild.id)
    rows = []
    for t in c.get("types") or []:
        rows.append((t.get("label") or t.get("id"), f"{t.get('description') or 'no description'} // {t.get('style') or 'blurple'}"))
    if not rows:
        return await ctx.send(view=ui.panel("setup // ticket types", "no custom types yet."))
    await ctx.send(view=ui.panel("setup // ticket types", rows=rows))


async def _list_autoreplies(ctx):
    c = tickets.cfg(ctx.guild.id)
    rows = []
    for r in c.get("auto_replies") or []:
        rows.append((r.get("trigger") or "", str(r.get("response") or "")[:80]))
    if not rows:
        return await ctx.send(view=ui.panel("setup // auto replies", "no auto replies yet."))
    await ctx.send(view=ui.panel("setup // auto replies", rows=rows))


async def _area_tickets(ctx, setting, value):
    c = tickets.cfg(ctx.guild.id)
    if setting == "staff_role":
        parts = (value or "").split(None, 1)
        if not parts:
            roles = c.get("staff_roles") or []
            return await ctx.send(view=ui.panel("setup // staff roles",
                                                rows=[("staff roles", ", ".join(f"<@&{r}>" for r in roles) or "none")]))
        op = parts[0].lower()
        if op == "add":
            mode, vid, err = _role_id(ctx.guild, " ".join(parts[1:]) if len(parts) > 1 else "")
            if err:
                return await m.err(ctx, err, title="setup")
            roles = c.setdefault("staff_roles", [])
            if vid in roles:
                return await m.err(ctx, "that role is already staff.", title="setup")
            if len(roles) >= 20:
                return await m.err(ctx, "twenty staff roles is the most.", title="setup")
            roles.append(vid)
            m.store.save()
            return await m.ok(ctx, f"<@&{vid}> can now manage tickets.", title="setup")
        if op == "remove":
            mode, vid, err = _role_id(ctx.guild, " ".join(parts[1:]) if len(parts) > 1 else "")
            if err:
                return await m.err(ctx, err, title="setup")
            roles = c.setdefault("staff_roles", [])
            if vid not in roles:
                return await m.err(ctx, "that role isn't staff.", title="setup")
            roles.remove(vid)
            m.store.save()
            return await m.ok(ctx, "role removed from ticket staff.", title="setup")
        return await m.err(ctx, "staff_role takes add or remove.", title="setup")
    if setting == "required_role":
        parts = (value or "").split(None, 1)
        if not parts:
            roles = c.get("required_roles") or []
            return await ctx.send(view=ui.panel("setup // required roles",
                                                rows=[("required roles", ", ".join(f"<@&{r}>" for r in roles) or "none")]))
        op = parts[0].lower()
        if op == "add":
            mode, vid, err = _role_id(ctx.guild, " ".join(parts[1:]) if len(parts) > 1 else "")
            if err:
                return await m.err(ctx, err, title="setup")
            roles = c.setdefault("required_roles", [])
            if vid in roles:
                return await m.err(ctx, "that role is already required.", title="setup")
            if len(roles) >= 10:
                return await m.err(ctx, "ten required roles is the most.", title="setup")
            roles.append(vid)
            m.store.save()
            return await m.ok(ctx, f"opening tickets now needs <@&{vid}>.", title="setup")
        if op == "remove":
            mode, vid, err = _role_id(ctx.guild, " ".join(parts[1:]) if len(parts) > 1 else "")
            if err:
                return await m.err(ctx, err, title="setup")
            roles = c.setdefault("required_roles", [])
            if vid not in roles:
                return await m.err(ctx, "that role isn't required.", title="setup")
            roles.remove(vid)
            m.store.save()
            return await m.ok(ctx, "role removed from the required list.", title="setup")
        return await m.err(ctx, "required_role takes add or remove.", title="setup")
    if setting in ("typecat", "typelog", "counter"):
        parts = (value or "").split(None, 1)
        if len(parts) < 2:
            return await m.err(ctx, "say which type and the new value.", title="setup",
                               usage=f"{m.PREFIX}setup tickets {setting} <type> <value>")
        tid = parts[0].lower()
        match = next((t for t in TICKET_TYPES if t[0] == tid or t[2] == tid), None)
        if match is None:
            return await m.err(ctx, "unknown ticket type. try robux, limiteds, proxy, pass, cashout, bundle, giftcard, auction, giveaway or shop.", title="setup")
        if setting == "typecat":
            mode, vid, err = _cat_id(ctx.guild, parts[1])
            if err:
                return await m.err(ctx, err, title="setup")
            c.setdefault("type_categories", {})[match[0]] = vid if mode == "set" else None
            m.store.save()
            return await m.ok(ctx, f"{match[1]} tickets go to {'#' + ctx.guild.get_channel(vid).name if mode == 'set' else 'the default category'}.", title="setup")
        if setting == "typelog":
            mode, vid, err = _chan_id(ctx.guild, parts[1])
            if err:
                return await m.err(ctx, err, title="setup")
            c.setdefault("type_logs", {})[match[0]] = vid if mode == "set" else None
            m.store.save()
            return await m.ok(ctx, f"{match[1]} ticket logs go to {'<#' + str(vid) + '>' if mode == 'set' else 'the default log channel'}.", title="setup")
        n, _, err = _int(parts[1], 0, None)
        if err:
            return await m.err(ctx, "the counter has to be a whole number from 0.", title="setup")
        if match[2] is None:
            c["counter"] = n
        else:
            c.setdefault("counters", {})[match[2]] = n
        m.store.save()
        return await m.ok(ctx, f"{match[1]} ticket counter is now {n}.", title="setup")
    if setting == "type":
        parts = (value or "").split()
        if not parts:
            return await _list_ticket_types(ctx)
        op = parts[0].lower()
        if op == "list":
            return await _list_ticket_types(ctx)
        if op == "add":
            label = " ".join(parts[1:]).strip()
            if not label:
                return await m.err(ctx, "give the type a name.", title="setup",
                                   usage=f"{m.PREFIX}setup tickets type add <name>")
            if _find(c.get("types") or [], label) is not None:
                return await m.err(ctx, "a type with that name already exists.", title="setup")
            c.setdefault("types", []).append({"id": secrets.token_hex(4), "label": label[:80], "emoji": "",
                                              "description": "", "style": "blurple", "color": "", "max_open": 1,
                                              "category": None, "log_channel": None, "name": "", "welcome": "",
                                              "ping_roles": [], "required_roles": [], "staff_roles": [],
                                              "questions": []})
            m.store.save()
            await _refresh(ctx.guild, "tickets")
            return await m.ok(ctx, f"added ticket type **{label[:80]}**.", title="setup")
        if op == "remove":
            t = _find(c.get("types") or [], " ".join(parts[1:]))
            if t is None:
                return await m.err(ctx, "couldn't find that type.", title="setup")
            c["types"] = [x for x in c["types"] if x is not t]
            m.store.save()
            await _refresh(ctx.guild, "tickets")
            return await m.ok(ctx, "ticket type removed.", title="setup")
        if op in ("ping", "req", "staff"):
            kind = {"ping": "ping_roles", "req": "required_roles", "staff": "staff_roles"}[op]
            rest = " ".join(parts[1:])
            words = rest.split()
            t = None
            sub = []
            for i in range(len(words), 0, -1):
                cand = _find(c.get("types") or [], " ".join(words[:i]))
                if cand is not None:
                    t = cand
                    sub = words[i:]
                    break
            if t is None:
                return await m.err(ctx, "say which type.", title="setup",
                                   usage=f"{m.PREFIX}setup tickets type {op} <type> <add|remove|list> [@role]")
            subop = sub[0].lower() if sub else "list"
            roles = t.setdefault(kind, [])
            if subop == "list":
                return await ctx.send(view=ui.panel(f"setup // {t.get('label')} {kind}",
                                                    rows=[(kind, ", ".join(f"<@&{r}>" for r in roles) or "none")]))
            if subop not in ("add", "remove"):
                return await m.err(ctx, f"{op} takes add, remove or list.", title="setup")
            mode, vid, err = _role_id(ctx.guild, sub[1] if len(sub) > 1 else "")
            if err:
                return await m.err(ctx, err, title="setup")
            if subop == "add":
                if vid in roles:
                    return await m.err(ctx, "that role is already on the list.", title="setup")
                if len(roles) >= 10:
                    return await m.err(ctx, "ten roles is the most.", title="setup")
                roles.append(vid)
                m.store.save()
                await _refresh(ctx.guild, "tickets")
                return await m.ok(ctx, f"<@&{vid}> added to {t.get('label')} {kind}.", title="setup")
            if vid not in roles:
                return await m.err(ctx, "that role isn't on the list.", title="setup")
            roles.remove(vid)
            m.store.save()
            await _refresh(ctx.guild, "tickets")
            return await m.ok(ctx, "role removed.", title="setup")
        if op == "set":
            rest = " ".join(parts[1:])
            name, field, val = _split_name_field(rest, c.get("types") or [], TICKET_TYPE_FIELDS)
            if name is None:
                return await m.err(ctx, "say which type, which field and the new value.", title="setup",
                                   usage=f"{m.PREFIX}setup tickets type set <type> <field> <value>")
            return await _list_set(ctx, "tickets", c.get("types") or [], name, field, val,
                                   TICKET_TYPE_FIELDS, refresh_area="tickets")
        return await m.err(ctx, "type takes add, remove, set, list, ping, req or staff.", title="setup")
    if setting == "autoreply":
        parts = (value or "").split()
        if not parts:
            return await _list_autoreplies(ctx)
        op = parts[0].lower()
        if op == "list":
            return await _list_autoreplies(ctx)
        if op == "add":
            raw = " ".join(parts[1:])
            if "|" not in raw:
                return await m.err(ctx, "split the trigger and the reply with |", title="setup",
                                   usage=f"{m.PREFIX}setup tickets autoreply add <trigger> | <reply>")
            trig, resp = [x.strip() for x in raw.split("|", 1)]
            if not trig or not resp:
                return await m.err(ctx, "both a trigger and a reply are needed.", title="setup")
            rules = c.setdefault("auto_replies", [])
            if len(rules) >= 50:
                return await m.err(ctx, "fifty auto replies is the most.", title="setup")
            rules.append({"trigger": trig[:150], "response": resp[:4000]})
            m.store.save()
            return await m.ok(ctx, f"auto reply added for **{trig[:150]}**.", title="setup")
        if op == "remove":
            trig = " ".join(parts[1:]).strip()
            rules = c.get("auto_replies") or []
            kept = [r for r in rules if str(r.get("trigger") or "").lower() != trig.lower()]
            if len(kept) == len(rules):
                return await m.err(ctx, "no auto reply has that trigger.", title="setup")
            c["auto_replies"] = kept
            m.store.save()
            return await m.ok(ctx, "auto reply removed.", title="setup")
        return await m.err(ctx, "autoreply takes add, remove or list.", title="setup")
    return await _set_scalar(ctx, "tickets", setting, value)


async def _area_vouch(ctx, setting, value):
    return await _set_scalar(ctx, "vouch", setting, value)


BUNDLE_FIELDS = {
    "name": {"kind": "text", "path": ("name",), "max": 80},
    "robux": {"kind": "int", "path": ("robux",), "lo": 1},
    "asset_id": {"kind": "int", "path": ("asset_id",), "lo": 1},
    "discount": {"kind": "money", "path": ("discount",), "lo": 0, "hi": 99},
    "active": {"kind": "bool", "path": ("active",)},
}


async def _list_bundles(ctx):
    c = bundles.cfg(ctx.guild.id)
    rows = []
    for b in c.get("bundles") or []:
        rows.append((b.get("name") or b.get("id"),
                     f"{int(b.get('robux') or 0):,} robux // {shop.money(float(b.get('discount') or 0))} off // {'active' if b.get('active') else 'off'}"))
    if not rows:
        return await ctx.send(view=ui.panel("setup // bundles", "no bundles yet."))
    await ctx.send(view=ui.panel("setup // bundles", rows=rows))


async def _area_bundles(ctx, setting, value):
    c = bundles.cfg(ctx.guild.id)
    if setting == "bundle":
        parts = (value or "").split()
        if not parts:
            return await _list_bundles(ctx)
        op = parts[0].lower()
        if op == "list":
            return await _list_bundles(ctx)
        if op == "add":
            name, nums = _split_tail_numbers(" ".join(parts[1:]), 3)
            if len(nums) < 2 or not name.strip():
                return await m.err(ctx, "give a name, robux and a limited id.", title="setup",
                                   usage=f"{m.PREFIX}setup bundles bundle add <name> <robux> <limited id> [discount%]")
            robux, _, err = _int(nums[0], 1, None)
            if err:
                return await m.err(ctx, "robux has to be a whole number above 0.", title="setup")
            asset, _, err = _int(nums[1], 1, None)
            if err:
                return await m.err(ctx, "the limited id has to be a whole number.", title="setup")
            discount = 0.0
            if len(nums) > 2:
                discount, _, err = _money(nums[2].rstrip("%"), 0, 99)
                if err:
                    return await m.err(ctx, "the discount has to be a number from 0 to 99.", title="setup")
            bid = secrets.token_hex(3)
            c.setdefault("bundles", []).append({"id": bid, "name": name.strip()[:80], "robux": robux,
                                                "asset_id": asset, "discount": discount, "active": True})
            m.store.save()
            await _refresh(ctx.guild, "bundles")
            return await m.ok(ctx, f"added bundle **{name.strip()[:80]}**.", title="setup")
        if op == "remove":
            b = _find(c.get("bundles") or [], " ".join(parts[1:]))
            if b is None:
                return await m.err(ctx, "couldn't find that bundle.", title="setup")
            c["bundles"] = [x for x in c["bundles"] if x is not b]
            m.store.save()
            await _refresh(ctx.guild, "bundles")
            return await m.ok(ctx, "bundle removed.", title="setup")
        if op == "set":
            rest = " ".join(parts[1:])
            name, field, val = _split_name_field(rest, c.get("bundles") or [], BUNDLE_FIELDS)
            if name is None:
                return await m.err(ctx, "say which bundle, which field and the new value.", title="setup",
                                   usage=f"{m.PREFIX}setup bundles bundle set <bundle> <field> <value>")
            return await _list_set(ctx, "bundles", c.get("bundles") or [], name, field, val,
                                   BUNDLE_FIELDS, refresh_area="bundles")
        return await m.err(ctx, "bundle takes add, remove, set or list.", title="setup")
    return await _set_scalar(ctx, "bundles", setting, value)


async def _area_giftcards(ctx, setting, value):
    return await _set_scalar(ctx, "giftcards", setting, value)


async def _area_auctions(ctx, setting, value):
    return await _set_scalar(ctx, "auctions", setting, value)


LEVEL_FIELDS = {
    "role": {"kind": "role", "path": ("role",), "none": None},
    "reward": {"kind": "text", "path": ("reward",), "max": 300},
}


async def _list_levels(ctx):
    lv = leveling._levels(ctx.guild.id)
    rows = []
    for x in lv:
        r = ctx.guild.get_role(int(x.get("role") or 0)) if x.get("role") else None
        rows.append((f"{x['xp']} xp", f"{r.mention if r else 'no role'} // {x.get('reward') or 'no reward'}"))
    if not rows:
        return await ctx.send(view=ui.panel("setup // levels", "no level rewards yet."))
    await ctx.send(view=ui.panel("setup // levels", rows=rows))


async def _area_leveling(ctx, setting, value):
    c = leveling.cfg(ctx.guild.id)
    if setting == "level":
        parts = (value or "").split()
        if not parts:
            return await _list_levels(ctx)
        op = parts[0].lower()
        if op == "list":
            return await _list_levels(ctx)
        if op == "add":
            if len(parts) < 2:
                return await m.err(ctx, "give an xp amount.", title="setup",
                                   usage=f"{m.PREFIX}setup leveling level add <xp> [@role] [reward]")
            xp, _, err = _int(parts[1], 1, None)
            if err:
                return await m.err(ctx, "xp has to be a whole number above 0.", title="setup")
            lv = leveling._levels(ctx.guild.id)
            if any(int(x.get("xp") or 0) == xp for x in lv):
                return await m.err(ctx, "a level at that xp already exists.", title="setup")
            rest = parts[2:]
            role = None
            if rest and re.fullmatch(r"<@&\d+>", rest[0]):
                role = int(re.search(r"<@&(\d+)>", rest[0]).group(1))
                rest = rest[1:]
            reward = " ".join(rest).strip()[:300]
            lv.append({"xp": xp, "role": role, "reward": reward})
            c["levels"] = sorted(lv, key=lambda x: int(x.get("xp") or 0))
            m.store.save()
            return await m.ok(ctx, f"level added at {xp:,} xp.", title="setup")
        if op == "remove":
            if len(parts) < 2:
                return await m.err(ctx, "give an xp amount.", title="setup")
            xp, _, err = _int(parts[1], 0, None)
            if err:
                return await m.err(ctx, "xp has to be a whole number.", title="setup")
            lv = leveling._levels(ctx.guild.id)
            kept = [x for x in lv if int(x.get("xp") or 0) != xp]
            if len(kept) == len(lv):
                return await m.err(ctx, "no level at that xp.", title="setup")
            c["levels"] = kept
            m.store.save()
            return await m.ok(ctx, "level removed.", title="setup")
        if op == "set":
            rest = " ".join(parts[1:])
            bits = rest.split(None, 2)
            if len(bits) < 3:
                return await m.err(ctx, "say which xp, which field and the new value.", title="setup",
                                   usage=f"{m.PREFIX}setup leveling level set <xp> <field> <value>")
            xp, _, err = _int(bits[0], 0, None)
            if err:
                return await m.err(ctx, "xp has to be a whole number.", title="setup")
            lv = leveling._levels(ctx.guild.id)
            target = next((x for x in lv if int(x.get("xp") or 0) == xp), None)
            if target is None:
                return await m.err(ctx, "no level at that xp.", title="setup")
            field = bits[1].lower()
            spec = LEVEL_FIELDS.get(field)
            if spec is None:
                return await m.err(ctx, f"there's no {field} field here.", title="setup")
            v, display, perr = _parse(ctx.guild, spec, bits[2])
            if perr:
                return await m.err(ctx, perr, title="setup")
            target[spec["path"][0]] = v
            c["levels"] = lv
            m.store.save()
            return await m.ok(ctx, f"level {xp:,} xp: {field} is now {display}.", title="setup")
        return await m.err(ctx, "level takes add, remove, set or list.", title="setup")
    return await _set_scalar(ctx, "leveling", setting, value)


async def _area_watches(ctx, setting, value):
    if setting == "watch":
        parts = (value or "").split(None, 1)
        if not parts:
            return await m.err(ctx, "say add or remove.", title="setup",
                               usage=f"{m.PREFIX}setup watches watch remove <user>")
        if parts[0].lower() == "remove":
            if len(parts) < 2:
                return await m.err(ctx, "say whose watch to remove.", title="setup")
            mt = re.search(r"<@!?(\d+)>", parts[1])
            uid = int(mt.group(1)) if mt else None
            if uid is None and re.fullmatch(r"\d{5,}", parts[1].strip()):
                uid = int(parts[1].strip())
            if uid is None:
                member = next((x for x in ctx.guild.members
                               if x.name.lower() == parts[1].strip().lower()), None)
                uid = member.id if member else None
            if uid is None:
                return await m.err(ctx, "couldn't find that user.", title="setup")
            ws = watches.watches(ctx.guild.id)
            before = len(ws)
            ws[:] = [w for w in ws if w.get("user") != uid]
            if len(ws) == before:
                return await m.err(ctx, "that user has no watch.", title="setup")
            m.store.save()
            return await m.ok(ctx, f"removed {before - len(ws)} watch(es).", title="setup")
        return await m.err(ctx, "watch takes remove.", title="setup")
    return await _set_scalar(ctx, "watches", setting, value)


TIER_FIELDS = {
    "name": {"kind": "text", "path": ("name",), "max": 60},
    "role": {"kind": "role", "path": ("role",), "none": None},
    "max_listings": {"kind": "int", "path": ("max_listings",), "lo": 0, "hi": 500},
    "robux": {"kind": "bool", "path": ("robux",)},
    "limiteds": {"kind": "bool", "path": ("limiteds",)},
    "fee_percent": {"kind": "money", "path": ("fee_percent",), "lo": 0, "hi": 100},
    "line": {"kind": "text", "path": ("line",), "max": 4000},
}

PASS_FIELDS = {
    "name": {"kind": "text", "path": ("name",), "max": 100},
    "price": {"kind": "money", "path": ("price",), "lo": 0.01},
    "days": {"kind": "int", "path": ("days",), "lo": 1, "hi": 3650},
    "tier": {"kind": "text", "path": ("tier",), "max": 10},
}


async def _list_proxy_tiers(ctx):
    rows = []
    for t in proxy.tiers(ctx.guild.id):
        r = ctx.guild.get_role(int(t.get("role") or 0)) if t.get("role") else None
        fee = t.get("fee_percent")
        rows.append((t.get("name") or t.get("id"),
                     f"{r.mention if r else 'no role'} // max {int(t.get('max_listings') or 0)} // fee {'global' if fee is None else str(fee) + '%'}"))
    if not rows:
        return await ctx.send(view=ui.panel("setup // proxy tiers", "no proxy tiers yet."))
    await ctx.send(view=ui.panel("setup // proxy tiers", rows=rows))


async def _list_proxy_passes(ctx):
    rows = []
    for p in proxy.seller_plans(ctx.guild.id):
        tier = proxy.tier_by_id(ctx.guild.id, str(p.get("tier") or ""))
        rows.append((p.get("name") or p.get("id"),
                     f"{shop.money(float(p.get('price') or 0))} // {int(p.get('days') or 0)} days // {tier.get('name') if tier else 'no tier'}"))
    if not rows:
        return await ctx.send(view=ui.panel("setup // proxy passes", "no seller passes yet."))
    await ctx.send(view=ui.panel("setup // proxy passes", rows=rows))


async def _area_proxy(ctx, setting, value):
    c = proxy.cfg(ctx.guild.id)
    if setting == "tier":
        parts = (value or "").split()
        if not parts:
            return await _list_proxy_tiers(ctx)
        op = parts[0].lower()
        if op == "list":
            return await _list_proxy_tiers(ctx)
        if op == "add":
            toks = " ".join(parts[1:]).split()
            fee = None
            if toks and toks[-1].endswith("%"):
                fee, _, err = _money(toks[-1][:-1], 0, 100)
                if err:
                    return await m.err(ctx, "the fee has to be a number from 0 to 100.", title="setup")
                toks = toks[:-1]
            max_listings = None
            if toks and re.fullmatch(r"\d+", toks[-1]):
                max_listings = int(toks[-1])
                toks = toks[:-1]
            if not toks or not re.fullmatch(r"<@&\d+>", toks[-1]):
                return await m.err(ctx, "a tier needs a name and a role.", title="setup",
                                   usage=f"{m.PREFIX}setup proxy tier add <name> @role [max listings] [fee%]")
            rid = int(re.search(r"<@&(\d+)>", toks[-1]).group(1))
            name = " ".join(toks[:-1]).strip()
            if not name:
                return await m.err(ctx, "give the tier a name.", title="setup")
            tid = secrets.token_hex(3)
            c.setdefault("tiers", []).append({"id": tid, "name": name[:60], "role": rid,
                                              "max_listings": max_listings if max_listings is not None else 10,
                                              "robux": True, "limiteds": True,
                                              "fee_percent": fee, "line": ""})
            m.store.save()
            await _refresh(ctx.guild, "proxy")
            return await m.ok(ctx, f"added proxy tier **{name[:60]}**.", title="setup")
        if op == "remove":
            t = _find(c.get("tiers") or [], " ".join(parts[1:]))
            if t is None:
                return await m.err(ctx, "couldn't find that tier.", title="setup")
            c["tiers"] = [x for x in c["tiers"] if x is not t]
            m.store.save()
            await _refresh(ctx.guild, "proxy")
            return await m.ok(ctx, "proxy tier removed.", title="setup")
        if op == "set":
            rest = " ".join(parts[1:])
            name, field, val = _split_name_field(rest, c.get("tiers") or [], TIER_FIELDS)
            if name is None:
                return await m.err(ctx, "say which tier, which field and the new value.", title="setup",
                                   usage=f"{m.PREFIX}setup proxy tier set <tier> <field> <value>")
            return await _list_set(ctx, "proxy", c.get("tiers") or [], name, field, val,
                                   TIER_FIELDS, refresh_area="proxy", deny_none=("role",))
        return await m.err(ctx, "tier takes add, remove, set or list.", title="setup")
    if setting == "pass":
        sc = shop.cfg(ctx.guild.id)
        parts = (value or "").split()
        if not parts:
            return await _list_proxy_passes(ctx)
        op = parts[0].lower()
        if op == "list":
            return await _list_proxy_passes(ctx)
        if op == "add":
            toks = " ".join(parts[1:]).split()
            if len(toks) < 4:
                return await m.err(ctx, "a pass needs a name, a tier, a price and days.", title="setup",
                                   usage=f"{m.PREFIX}setup proxy pass add <name> <tier id> <price> <days>")
            days, _, err = _int(toks[-1], 1, 3650)
            if err:
                return await m.err(ctx, "days has to be a whole number from 1 to 3650.", title="setup")
            price, _, err = _money(toks[-2], 0.01, None)
            if err:
                return await m.err(ctx, "the price has to be above $0.", title="setup")
            tier_id = toks[-3].lower()
            if proxy.tier_by_id(ctx.guild.id, tier_id) is None:
                return await m.err(ctx, "no proxy tier with that id. check the tier list.", title="setup")
            name = " ".join(toks[:-3]).strip()
            if not name:
                return await m.err(ctx, "give the pass a name.", title="setup")
            sc.setdefault("subs", []).append({"id": secrets.token_hex(3), "name": name[:100], "price": price,
                                              "role": proxy.tier_by_id(ctx.guild.id, tier_id).get("role"),
                                              "days": days, "tier": tier_id})
            m.store.save()
            await _refresh(ctx.guild, "proxy")
            return await m.ok(ctx, f"added seller pass **{name[:100]}** for {shop.money(price)} every {days} days.", title="setup")
        if op == "remove":
            p = _find(proxy.seller_plans(ctx.guild.id), " ".join(parts[1:]))
            if p is None:
                return await m.err(ctx, "couldn't find that pass.", title="setup")
            sc["subs"] = [x for x in sc.get("subs") or [] if str(x.get("id")) != str(p.get("id"))]
            m.store.save()
            await _refresh(ctx.guild, "proxy")
            return await m.ok(ctx, "seller pass removed.", title="setup")
        if op == "set":
            rest = " ".join(parts[1:])
            split_fields = dict(PASS_FIELDS)
            split_fields["tier"] = {"kind": "text", "path": ("tier",), "max": 10}
            name, field, val = _split_name_field(rest, proxy.seller_plans(ctx.guild.id), split_fields)
            if name is None:
                return await m.err(ctx, "say which pass, which field and the new value.", title="setup",
                                   usage=f"{m.PREFIX}setup proxy pass set <pass> <field> <value>")
            p = _find(proxy.seller_plans(ctx.guild.id), name)
            if p is None:
                return await m.err(ctx, "couldn't find that pass.", title="setup")
            if field == "tier":
                tier = proxy.tier_by_id(ctx.guild.id, val.strip().lower())
                if tier is None:
                    return await m.err(ctx, "no proxy tier with that id.", title="setup")
                sub = next((x for x in sc.get("subs") or [] if str(x.get("id")) == str(p.get("id"))), None)
                if sub is None:
                    return await m.err(ctx, "couldn't find that pass.", title="setup")
                sub["tier"] = tier.get("id")
                sub["role"] = tier.get("role")
                m.store.save()
                await _refresh(ctx.guild, "proxy")
                return await m.ok(ctx, f"updated {p.get('name')}: tier is now {tier.get('name')}.", title="setup")
            return await _list_set(ctx, "proxy", sc.get("subs") or [], p.get("id"), field,
                                   val, PASS_FIELDS, refresh_area="proxy")
        return await m.err(ctx, "pass takes add, remove, set or list.", title="setup")
    return await _set_scalar(ctx, "proxy", setting, value)


async def _area_automod(ctx, setting, value):
    c = modtools.cfg(ctx.guild.id)
    if setting == "domain":
        parts = (value or "").split(None, 1)
        if not parts:
            doms = (c.get("automod") or {}).get("allowed_domains") or []
            return await ctx.send(view=ui.panel("setup // allowed domains",
                                                rows=[("allowed domains", ", ".join(doms) or "none")]))
        op = parts[0].lower()
        if op == "add":
            d = (parts[1] if len(parts) > 1 else "").strip().lower().removeprefix("https://").removeprefix("http://").split("/")[0]
            if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", d):
                return await m.err(ctx, "that doesn't look like a domain.", title="setup")
            doms = c.setdefault("automod", {}).setdefault("allowed_domains", [])
            if d in doms:
                return await m.err(ctx, "that domain is already allowed.", title="setup")
            doms.append(d)
            m.store.save()
            return await m.ok(ctx, f"allowed **{d}**.", title="setup")
        if op == "remove":
            d = (parts[1] if len(parts) > 1 else "").strip().lower()
            doms = c.setdefault("automod", {}).setdefault("allowed_domains", [])
            if d not in doms:
                return await m.err(ctx, "that domain isn't allowed.", title="setup")
            doms.remove(d)
            m.store.save()
            return await m.ok(ctx, "domain removed.", title="setup")
        return await m.err(ctx, "domain takes add or remove.", title="setup")
    if setting == "ignore":
        parts = (value or "").split(None, 1)
        if not parts:
            chans = (c.get("automod") or {}).get("ignored_channels") or []
            return await ctx.send(view=ui.panel("setup // ignored channels",
                                                rows=[("ignored channels", ", ".join(f"<#{x}>" for x in chans) or "none")]))
        op = parts[0].lower()
        if op == "add":
            mode, vid, err = _chan_id(ctx.guild, " ".join(parts[1:]) if len(parts) > 1 else "")
            if err or mode != "set":
                return await m.err(ctx, err or "give a channel.", title="setup")
            chans = c.setdefault("automod", {}).setdefault("ignored_channels", [])
            if vid in chans:
                return await m.err(ctx, "that channel is already ignored.", title="setup")
            chans.append(vid)
            m.store.save()
            return await m.ok(ctx, f"<#{vid}> is now ignored by automod.", title="setup")
        if op == "remove":
            mode, vid, err = _chan_id(ctx.guild, " ".join(parts[1:]) if len(parts) > 1 else "")
            if err or mode != "set":
                return await m.err(ctx, err or "give a channel.", title="setup")
            chans = c.setdefault("automod", {}).setdefault("ignored_channels", [])
            if vid not in chans:
                return await m.err(ctx, "that channel isn't ignored.", title="setup")
            chans.remove(vid)
            m.store.save()
            return await m.ok(ctx, "channel no longer ignored.", title="setup")
        return await m.err(ctx, "ignore takes add or remove.", title="setup")
    if setting == "warn":
        parts = (value or "").split()
        if not parts:
            rules = c.get("warn_rules") or []
            rows = [(f"warn {r.get('count')}x", f"{r.get('action')} // {r.get('minutes') or 0} min") for r in rules]
            return await ctx.send(view=ui.panel("setup // warn rules", rows=rows or [("warn rules", "none")]))
        op = parts[0].lower()
        if op == "add":
            if len(parts) < 3:
                return await m.err(ctx, "give a warn count and an action.", title="setup",
                                   usage=f"{m.PREFIX}setup automod warn add <count> <timeout|kick|ban> [minutes]")
            count, _, err = _int(parts[1], 1, 100)
            if err:
                return await m.err(ctx, "the count has to be a whole number from 1 to 100.", title="setup")
            action, _, err = _choice(parts[2], WARN_ACTIONS)
            if err:
                return await m.err(ctx, err, title="setup")
            minutes = 0
            if len(parts) > 3:
                minutes, _, err = _int(parts[3], 0, 525600)
                if err:
                    return await m.err(ctx, "minutes has to be a whole number from 0 to 525600.", title="setup")
            if action == "timeout" and minutes == 0:
                minutes = 10
            rules = c.setdefault("warn_rules", [])
            if len(rules) >= 10:
                return await m.err(ctx, "ten warn rules is the most.", title="setup")
            for r in rules:
                if int(r.get("count") or 0) == count:
                    return await m.err(ctx, "a rule at that count already exists.", title="setup")
            rules.append({"count": count, "action": action, "minutes": minutes})
            rules.sort(key=lambda r: int(r.get("count") or 0))
            m.store.save()
            return await m.ok(ctx, f"at {count} warn(s): {action}.", title="setup")
        if op == "remove":
            if len(parts) < 2:
                return await m.err(ctx, "give a warn count.", title="setup")
            count, _, err = _int(parts[1], 1, 100)
            if err:
                return await m.err(ctx, "the count has to be a whole number.", title="setup")
            rules = c.get("warn_rules") or []
            kept = [r for r in rules if int(r.get("count") or 0) != count]
            if len(kept) == len(rules):
                return await m.err(ctx, "no rule at that count.", title="setup")
            c["warn_rules"] = kept
            m.store.save()
            return await m.ok(ctx, "warn rule removed.", title="setup")
        return await m.err(ctx, "warn takes add, remove or list.", title="setup")
    return await _set_scalar(ctx, "automod", setting, value)


async def _apply_style(guild, setting, raw):
    if setting == "global":
        v, _, err = _choice(raw, ("buttons", "dropdown"))
        if err:
            return False, err, None
        ui.set_global_style(v)
        await _refresh(guild, "robux")
        await _refresh(guild, "limiteds")
        return True, f"shop posts are now {v}.", None
    if setting in ("robux", "limiteds"):
        v, _, err = _choice(raw, ("buttons", "dropdown"))
        if err:
            return False, err, None
        c = _cfg(setting, guild.id)
        c["post_style"] = v
        m.store.save()
        await _refresh(guild, setting)
        return True, f"{setting} posts are now {v}.", None
    return False, "style takes global, robux or limiteds.", f"{m.PREFIX}setup style <global|robux|limiteds> <buttons|dropdown>"


async def _area_style(ctx, setting, value):
    ok, text, usage = await _apply_style(ctx.guild, setting, value)
    if ok:
        return await m.ok(ctx, text, title="setup")
    return await m.err(ctx, text, title="setup", usage=usage)


AREA_BLURBS = {
    "robux": "robux shop rate, stock, presets, posts",
    "limiteds": "limiteds shop rate, listings, reserve time, posts",
    "shop": "shop panel, spend tiers, items, subscriptions, buyer role",
    "crypto": "crypto addresses, confirmations, limits",
    "tickets": "ticket settings, per-type categories and logs, custom types, auto replies",
    "vouch": "vouch channel",
    "bundles": "bundle deals",
    "giftcards": "gift cards",
    "auctions": "limiteds auctions",
    "leveling": "xp, levels and rewards",
    "watches": "price watchlist and restock alerts",
    "proxy": "proxy tiers, seller passes, middleman settings",
    "automod": "automod, anti raid, anti nuke, modlog, warn rules",
    "style": "buttons or dropdown posts",
}

HANDLERS = {
    "robux": _area_robux,
    "limiteds": _area_limiteds,
    "shop": _area_shop,
    "crypto": _area_crypto,
    "tickets": _area_tickets,
    "vouch": _area_vouch,
    "bundles": _area_bundles,
    "giftcards": _area_giftcards,
    "auctions": _area_auctions,
    "leveling": _area_leveling,
    "watches": _area_watches,
    "proxy": _area_proxy,
    "automod": _area_automod,
    "style": _area_style,
}


def _style_rows(guild):
    return [("global", ui.global_style()),
            ("robux", robuxshop.cfg(guild.id).get("post_style") or "global"),
            ("limiteds", limiteds.cfg(guild.id).get("post_style") or "global")]


STYLE_SPECS = {
    "global": {"kind": "choice", "choices": ("buttons", "dropdown")},
    "robux": {"kind": "choice", "choices": ("buttons", "dropdown")},
    "limiteds": {"kind": "choice", "choices": ("buttons", "dropdown")},
}


def _view_specs(area):
    if area == "style":
        return STYLE_SPECS
    return SETTINGS.get(area, {})


def _view_current(guild, area, setting):
    if area == "style":
        return dict(_style_rows(guild)).get(setting, "global")
    spec = SETTINGS[area].get(setting)
    if spec is None:
        return "none"
    return _fmt(guild, spec, _get(_cfg(area, guild.id), spec["path"]))


async def _view_apply(guild, area, setting, raw):
    if area == "style":
        ok, text, _ = await _apply_style(guild, setting, raw)
        return ok, text
    ok, text, _ = await _apply_scalar(guild, area, setting, raw)
    return ok, text


def _hint(spec):
    kind = spec["kind"]
    if kind == "money":
        return "an amount, like $4.50"
    if kind == "int":
        lo = spec.get("lo")
        hi = spec.get("hi")
        if lo is not None and hi is not None:
            return f"a whole number from {lo} to {hi}"
        if lo is not None:
            return f"a whole number from {lo}"
        return "a whole number"
    if kind == "float":
        lo = spec.get("lo")
        hi = spec.get("hi")
        if lo is not None and hi is not None:
            return f"a number from {lo:g} to {hi:g}"
        return "a number"
    if kind == "bool":
        return "on or off"
    if kind == "text":
        return "some text"
    if kind == "url":
        return "a link starting with https://"
    if kind == "channel":
        return "pick a channel, or clear it"
    if kind == "role":
        return "pick a role, or clear it"
    if kind == "category":
        return "pick a category, or clear it"
    if kind == "color":
        return "a hex colour like #ff5599, or clear it"
    if kind == "choice":
        return "pick one: " + ", ".join(spec["choices"])
    if kind == "methods":
        return "pick the payment methods to accept"
    if kind == "numlist":
        return "numbers separated by commas, like 1000,5000,10000"
    return "a value"


MANAGE_LABELS = {
    ("robux", "addstock"): "add robux to the stock",
    ("limiteds", "item"): "add, remove or list items",
    ("shop", "tier"): "spend tier minimums and roles",
    ("shop", "item"): "add, remove or list items",
    ("shop", "sub"): "add, remove or list plans",
    ("crypto", "address"): "set a coin payout address",
    ("crypto", "confirmations"): "set confirmations per coin",
    ("tickets", "staff_role"): "roles that can manage tickets",
    ("tickets", "required_role"): "roles needed to open a ticket",
    ("tickets", "typecat"): "which category a type goes in",
    ("tickets", "typelog"): "where a type logs",
    ("tickets", "counter"): "next ticket number per type",
    ("tickets", "type"): "add, remove or list custom types",
    ("tickets", "autoreply"): "add or remove auto replies",
    ("bundles", "bundle"): "add, remove or list bundles",
    ("leveling", "level"): "add, remove or list level rewards",
    ("watches", "watch"): "remove someone's watch",
    ("proxy", "tier"): "add, remove or list proxy tiers",
    ("proxy", "pass"): "add, remove or list seller passes",
    ("automod", "domain"): "allow or remove a domain",
    ("automod", "ignore"): "ignore or unignore a channel",
    ("automod", "warn"): "add or remove a warn rule",
}

MANAGE_FLOWS = {
    ("robux", "addstock"): "modal",
    ("limiteds", "item"): "list",
    ("shop", "tier"): "typed",
    ("shop", "item"): "list",
    ("shop", "sub"): "list",
    ("crypto", "address"): "coin",
    ("crypto", "confirmations"): "coin",
    ("tickets", "staff_role"): "role",
    ("tickets", "required_role"): "role",
    ("tickets", "typecat"): "type",
    ("tickets", "typelog"): "type",
    ("tickets", "counter"): "type",
    ("tickets", "type"): "list",
    ("tickets", "autoreply"): "list",
    ("bundles", "bundle"): "list",
    ("leveling", "level"): "list",
    ("watches", "watch"): "user",
    ("proxy", "tier"): "list",
    ("proxy", "pass"): "list",
    ("automod", "domain"): "list",
    ("automod", "ignore"): "list",
    ("automod", "warn"): "list",
}


def _mg_entries(guild, area, name):
    gid = guild.id
    if area == "limiteds" and name == "item":
        return [(str(l.get("asset_id")), l.get("name") or f"item {l.get('asset_id')}",
                 f"rap {int(l.get('rap') or 0):,}") for l in limiteds.cfg(gid).get("listings") or []]
    if area == "shop" and name == "item":
        return [(it.get("id"), it.get("name") or it.get("id"),
                 shop.money(float(it.get("price") or 0))) for it in shop.cfg(gid).get("items") or []]
    if area == "shop" and name == "sub":
        return [(p.get("id"), p.get("name") or p.get("id"),
                 f"{shop.money(float(p.get('price') or 0))} // {int(p.get('days') or 0)} days")
                for p in shop.cfg(gid).get("subs") or []]
    if area == "tickets" and name == "type":
        return [(t.get("id"), t.get("label") or t.get("id"),
                 t.get("description") or "no description") for t in tickets.cfg(gid).get("types") or []]
    if area == "tickets" and name == "autoreply":
        return [(str(r.get("trigger") or ""), str(r.get("trigger") or ""),
                 str(r.get("response") or "")[:60]) for r in tickets.cfg(gid).get("auto_replies") or []]
    if area == "bundles" and name == "bundle":
        return [(b.get("id"), b.get("name") or b.get("id"),
                 f"{int(b.get('robux') or 0):,} robux") for b in bundles.cfg(gid).get("bundles") or []]
    if area == "leveling" and name == "level":
        out = []
        for x in leveling._levels(gid):
            r = guild.get_role(int(x.get("role") or 0)) if x.get("role") else None
            out.append((str(x.get("xp")), f"{int(x.get('xp') or 0):,} xp", r.mention if r else "no role"))
        return out
    if area == "proxy" and name == "tier":
        return [(t.get("id"), t.get("name") or t.get("id"),
                 f"max {int(t.get('max_listings') or 0)}") for t in proxy.tiers(gid)]
    if area == "proxy" and name == "pass":
        return [(p.get("id"), p.get("name") or p.get("id"),
                 shop.money(float(p.get("price") or 0))) for p in proxy.seller_plans(gid)]
    if area == "automod" and name == "domain":
        return [(d, d, "") for d in (modtools.cfg(gid).get("automod") or {}).get("allowed_domains") or []]
    if area == "automod" and name == "ignore":
        return [(str(x), f"#{guild.get_channel(int(x)).name}" if guild.get_channel(int(x)) else str(x), "")
                for x in (modtools.cfg(gid).get("automod") or {}).get("ignored_channels") or []]
    if area == "automod" and name == "warn":
        return [(str(r.get("count")), f"{r.get('count')}x {r.get('action')}",
                 f"{r.get('minutes') or 0} min") for r in modtools.cfg(gid).get("warn_rules") or []]
    return []


def _mg_add_fields(area, name):
    if area == "limiteds" and name == "item":
        return [("asset_id", "item id", "e.g. 1029025", "short", True, 20),
                ("price", "manual price, optional", "leave blank for auto", "short", False, 12)]
    if area == "shop" and name == "item":
        return [("name", "item name", "e.g. cool sword", "short", True, 100),
                ("price", "price", "e.g. 25", "short", True, 12),
                ("stock", "stock, optional", "leave blank for unlimited", "short", False, 12)]
    if area == "tickets" and name == "type":
        return [("name", "type name", "e.g. support", "short", True, 80)]
    if area == "tickets" and name == "autoreply":
        return [("trigger", "trigger", "e.g. hi", "short", True, 150),
                ("reply", "reply", "what the bot says back", "paragraph", True, 4000)]
    if area == "bundles" and name == "bundle":
        return [("name", "bundle name", "e.g. starter", "short", True, 80),
                ("robux", "robux", "e.g. 5000", "short", True, 12),
                ("asset_id", "limited id", "e.g. 1029025", "short", True, 20),
                ("discount", "discount %, optional", "e.g. 10", "short", False, 6)]
    if area == "leveling" and name == "level":
        return [("xp", "xp amount", "e.g. 250", "short", True, 12),
                ("reward", "reward, optional", "e.g. a shoutout", "short", False, 300)]
    if area == "automod" and name == "domain":
        return [("domain", "domain", "e.g. example.com", "short", True, 100)]
    return None


def _mg_typed(area, name):
    p = m.PREFIX
    if area == "shop" and name == "tier":
        return f"{p}setup shop tier <1-6> <min spend> [@role]"
    if area == "shop" and name == "item":
        return f"{p}setup shop item set <item> <field> <value>"
    if area == "shop" and name == "sub":
        return f"{p}setup shop sub add <name> <price> <days> @role"
    if area == "tickets" and name == "type":
        return f"{p}setup tickets type set <type> <field> <value>"
    if area == "bundles" and name == "bundle":
        return f"{p}setup bundles bundle set <bundle> <field> <value>"
    if area == "leveling" and name == "level":
        return f"{p}setup leveling level set <xp> <field> <value>"
    if area == "proxy" and name == "tier":
        return f"{p}setup proxy tier add <name> @role [max listings] [fee%]"
    if area == "proxy" and name == "pass":
        return f"{p}setup proxy pass add <name> <tier id> <price> <days>"
    if area == "automod" and name == "warn":
        return f"{p}setup automod warn add <count> <timeout|kick|ban> [minutes]"
    return None


async def _mg_add(guild, area, name, values):
    gid = guild.id
    if area == "limiteds" and name == "item":
        asset_raw = (values.get("asset_id") or "").strip()
        if not re.fullmatch(r"\d{3,}", asset_raw):
            return False, "give an item id."
        asset_id = int(asset_raw)
        price = None
        praw = (values.get("price") or "").strip()
        if praw:
            price, _, err = _money(praw, 0.01, None)
            if err:
                return False, "the manual price has to be a number above $0."
        if limiteds.listing_of(gid, asset_id) is not None:
            return False, "that item is already listed."
        try:
            info = await limiteds.fetch_item(asset_id)
        except Exception:
            info = None
        if info is None:
            return False, "couldn't find that item. check the id."
        limiteds.add_listing(gid, info, "manual" if price else "auto", price or 0)
        await _refresh(guild, "limiteds")
        return True, f"listed **{info['name']}**."
    if area == "shop" and name == "item":
        nm = (values.get("name") or "").strip()
        if not nm:
            return False, "give a name and a price."
        price, _, err = _money(values.get("price") or "", 0.01, None)
        if err:
            return False, "the price has to be above $0."
        stock = -1
        sraw = (values.get("stock") or "").strip()
        if sraw:
            stock, _, err = _int(sraw, -1, None)
            if err:
                return False, "the stock has to be a whole number."
        c = shop.cfg(gid)
        iid = secrets.token_hex(3)
        c.setdefault("items", []).append({"id": iid, "name": nm[:100], "price": price,
                                          "emoji": "", "description": "", "delivery": "",
                                          "role": None, "stock": stock})
        m.store.save()
        return True, f"added **{nm[:100]}** for {shop.money(price)}."
    if area == "tickets" and name == "type":
        label = (values.get("name") or "").strip()
        if not label:
            return False, "give the type a name."
        c = tickets.cfg(gid)
        if _find(c.get("types") or [], label) is not None:
            return False, "a type with that name already exists."
        c.setdefault("types", []).append({"id": secrets.token_hex(4), "label": label[:80], "emoji": "",
                                          "description": "", "style": "blurple", "color": "", "max_open": 1,
                                          "category": None, "log_channel": None, "name": "", "welcome": "",
                                          "ping_roles": [], "required_roles": [], "staff_roles": [],
                                          "questions": []})
        m.store.save()
        await _refresh(guild, "tickets")
        return True, f"added ticket type **{label[:80]}**."
    if area == "tickets" and name == "autoreply":
        trig = (values.get("trigger") or "").strip()
        resp = (values.get("reply") or "").strip()
        if not trig or not resp:
            return False, "both a trigger and a reply are needed."
        c = tickets.cfg(gid)
        rules = c.setdefault("auto_replies", [])
        if len(rules) >= 50:
            return False, "fifty auto replies is the most."
        rules.append({"trigger": trig[:150], "response": resp[:4000]})
        m.store.save()
        return True, f"auto reply added for **{trig[:150]}**."
    if area == "bundles" and name == "bundle":
        nm = (values.get("name") or "").strip()
        if not nm:
            return False, "give a name, robux and a limited id."
        robux, _, err = _int(values.get("robux") or "", 1, None)
        if err:
            return False, "robux has to be a whole number above 0."
        asset, _, err = _int(values.get("asset_id") or "", 1, None)
        if err:
            return False, "the limited id has to be a whole number."
        discount = 0.0
        draw = (values.get("discount") or "").strip()
        if draw:
            discount, _, err = _money(draw.rstrip("%"), 0, 99)
            if err:
                return False, "the discount has to be a number from 0 to 99."
        c = bundles.cfg(gid)
        bid = secrets.token_hex(3)
        c.setdefault("bundles", []).append({"id": bid, "name": nm[:80], "robux": robux,
                                            "asset_id": asset, "discount": discount, "active": True})
        m.store.save()
        await _refresh(guild, "bundles")
        return True, f"added bundle **{nm[:80]}**."
    if area == "leveling" and name == "level":
        xp, _, err = _int(values.get("xp") or "", 1, None)
        if err:
            return False, "xp has to be a whole number above 0."
        c = leveling.cfg(gid)
        lv = leveling._levels(gid)
        if any(int(x.get("xp") or 0) == xp for x in lv):
            return False, "a level at that xp already exists."
        reward = (values.get("reward") or "").strip()[:300]
        lv.append({"xp": xp, "role": None, "reward": reward})
        c["levels"] = sorted(lv, key=lambda x: int(x.get("xp") or 0))
        m.store.save()
        return True, f"level added at {xp:,} xp."
    if area == "automod" and name == "domain":
        d = (values.get("domain") or "").strip().lower().removeprefix("https://").removeprefix("http://").split("/")[0]
        if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", d):
            return False, "that doesn't look like a domain."
        c = modtools.cfg(gid)
        doms = c.setdefault("automod", {}).setdefault("allowed_domains", [])
        if d in doms:
            return False, "that domain is already allowed."
        doms.append(d)
        m.store.save()
        return True, f"allowed **{d}**."
    return False, "that one can't be added here."


async def _mg_remove(guild, area, name, key):
    gid = guild.id
    if area == "limiteds" and name == "item":
        try:
            asset_id = int(key)
        except (TypeError, ValueError):
            return False, "couldn't find that item."
        if not limiteds.remove_listing(gid, asset_id):
            return False, "that item isn't listed, or it's reserved mid-sale."
        await _refresh(guild, "limiteds")
        return True, "item removed."
    if area == "shop" and name == "item":
        c = shop.cfg(gid)
        it = _find(c.get("items") or [], key)
        if it is None:
            return False, "couldn't find that item."
        c["items"] = [x for x in c["items"] if x is not it]
        m.store.save()
        return True, "item removed."
    if area == "shop" and name == "sub":
        c = shop.cfg(gid)
        p = next((x for x in c.get("subs") or [] if str(x.get("id")) == str(key)), None)
        if p is None:
            return False, "couldn't find that plan."
        c["subs"] = [x for x in c["subs"] if x is not p]
        m.store.save()
        await _refresh(guild, "shop")
        return True, "plan removed."
    if area == "tickets" and name == "type":
        c = tickets.cfg(gid)
        t = next((x for x in c.get("types") or [] if str(x.get("id")) == str(key)), None)
        if t is None:
            return False, "couldn't find that type."
        c["types"] = [x for x in c["types"] if x is not t]
        m.store.save()
        await _refresh(guild, "tickets")
        return True, "ticket type removed."
    if area == "tickets" and name == "autoreply":
        c = tickets.cfg(gid)
        rules = c.get("auto_replies") or []
        kept = [r for r in rules if str(r.get("trigger") or "").lower() != str(key).lower()]
        if len(kept) == len(rules):
            return False, "no auto reply has that trigger."
        c["auto_replies"] = kept
        m.store.save()
        return True, "auto reply removed."
    if area == "bundles" and name == "bundle":
        c = bundles.cfg(gid)
        b = next((x for x in c.get("bundles") or [] if str(x.get("id")) == str(key)), None)
        if b is None:
            return False, "couldn't find that bundle."
        c["bundles"] = [x for x in c["bundles"] if x is not b]
        m.store.save()
        await _refresh(guild, "bundles")
        return True, "bundle removed."
    if area == "leveling" and name == "level":
        try:
            xp = int(key)
        except (TypeError, ValueError):
            return False, "no level at that xp."
        c = leveling.cfg(gid)
        lv = leveling._levels(gid)
        kept = [x for x in lv if int(x.get("xp") or 0) != xp]
        if len(kept) == len(lv):
            return False, "no level at that xp."
        c["levels"] = kept
        m.store.save()
        return True, "level removed."
    if area == "proxy" and name == "tier":
        c = proxy.cfg(gid)
        t = next((x for x in c.get("tiers") or [] if str(x.get("id")) == str(key)), None)
        if t is None:
            return False, "couldn't find that tier."
        c["tiers"] = [x for x in c["tiers"] if x is not t]
        m.store.save()
        await _refresh(guild, "proxy")
        return True, "proxy tier removed."
    if area == "proxy" and name == "pass":
        sc = shop.cfg(gid)
        p = next((x for x in proxy.seller_plans(gid) if str(x.get("id")) == str(key)), None)
        if p is None:
            return False, "couldn't find that pass."
        sc["subs"] = [x for x in sc.get("subs") or [] if str(x.get("id")) != str(p.get("id"))]
        m.store.save()
        await _refresh(guild, "proxy")
        return True, "seller pass removed."
    if area == "automod" and name == "domain":
        c = modtools.cfg(gid)
        doms = c.setdefault("automod", {}).setdefault("allowed_domains", [])
        if key not in doms:
            return False, "that domain isn't allowed."
        doms.remove(key)
        m.store.save()
        return True, "domain removed."
    if area == "automod" and name == "ignore":
        try:
            cid = int(key)
        except (TypeError, ValueError):
            return False, "that channel isn't ignored."
        c = modtools.cfg(gid)
        chans = c.setdefault("automod", {}).setdefault("ignored_channels", [])
        if cid not in chans:
            return False, "that channel isn't ignored."
        chans.remove(cid)
        m.store.save()
        return True, "channel no longer ignored."
    if area == "automod" and name == "warn":
        try:
            count = int(key)
        except (TypeError, ValueError):
            return False, "no rule at that count."
        c = modtools.cfg(gid)
        rules = c.get("warn_rules") or []
        kept = [r for r in rules if int(r.get("count") or 0) != count]
        if len(kept) == len(rules):
            return False, "no rule at that count."
        c["warn_rules"] = kept
        m.store.save()
        return True, "warn rule removed."
    return False, "that one can't be removed here."


async def _mg_addstock(guild, raw):
    v, _, err = _int(raw, 1, None)
    if err:
        return False, "give a whole number above 0."
    c = robuxshop.cfg(guild.id)
    c["stock"] = int(c.get("stock") or 0) + v
    m.store.save()
    await _refresh(guild, "robux")
    return True, f"added {v:,} robux. stock is now {int(c['stock']):,}."


async def _mg_coin_apply(guild, area, name, coin, raw):
    gid = guild.id
    if area != "crypto" or coin is None:
        return False, "pick a coin first."
    coin = str(coin).lower()
    if coin not in crypto.COINS:
        return False, "pick one of: btc, ltc, eth, sol."
    if name == "address":
        addr = (raw or "").strip()
        if not crypto.valid_address(coin, addr):
            return False, "that doesn't look like a real address for that coin."
        c = crypto.cfg(gid)
        c.setdefault("addresses", {})[coin] = addr
        m.store.save()
        await _refresh(guild, "crypto")
        shown = addr[:6] + "..." + addr[-4:] if len(addr) > 10 else addr
        return True, f"{coin} address set to {shown}."
    if name == "confirmations":
        n, _, err = _int(raw, 1, 100)
        if err:
            return False, "confirmations has to be a whole number from 1 to 100."
        c = crypto.cfg(gid)
        c.setdefault("confirmations", {})[coin] = n
        m.store.save()
        return True, f"{coin} needs {n} confirmation(s)."
    return False, "that one doesn't work here."


async def _mg_role_apply(guild, area, name, role_id, op):
    gid = guild.id
    if area != "tickets" or name not in ("staff_role", "required_role") or not role_id:
        return False, "pick a role first."
    c = tickets.cfg(gid)
    if name == "staff_role":
        key, limit = "staff_roles", 20
        dup, full, missing = "that role is already staff.", "twenty staff roles is the most.", "that role isn't staff."
        added, removed = f"<@&{role_id}> can now manage tickets.", "role removed from ticket staff."
    else:
        key, limit = "required_roles", 10
        dup, full, missing = "that role is already required.", "ten required roles is the most.", "that role isn't required."
        added, removed = f"opening tickets now needs <@&{role_id}>.", "role removed from the required list."
    roles = c.setdefault(key, [])
    if op == "add":
        if role_id in roles:
            return False, dup
        if len(roles) >= limit:
            return False, full
        roles.append(role_id)
        m.store.save()
        return True, added
    if op == "remove":
        if role_id not in roles:
            return False, missing
        roles.remove(role_id)
        m.store.save()
        return True, removed
    return False, "pick add or remove."


async def _mg_type_apply(guild, area, name, tid, raw):
    gid = guild.id
    if area != "tickets" or name not in ("typecat", "typelog", "counter") or not tid:
        return False, "pick a ticket type first."
    match = next((t for t in TICKET_TYPES if t[0] == tid or t[2] == tid), None)
    if match is None:
        return False, "unknown ticket type."
    c = tickets.cfg(gid)
    if name == "typecat":
        mode, vid, err = _cat_id(guild, raw)
        if err:
            return False, err
        c.setdefault("type_categories", {})[match[0]] = vid if mode == "set" else None
        m.store.save()
        if mode == "set":
            ch = guild.get_channel(vid)
            return True, f"{match[1]} tickets go to #{ch.name if ch else 'set'}."
        return True, f"{match[1]} tickets go to the default category."
    if name == "typelog":
        mode, vid, err = _chan_id(guild, raw)
        if err:
            return False, err
        c.setdefault("type_logs", {})[match[0]] = vid if mode == "set" else None
        m.store.save()
        if mode == "set":
            return True, f"{match[1]} ticket logs go to <#{vid}>."
        return True, f"{match[1]} ticket logs go to the default log channel."
    n, _, err = _int(raw, 0, None)
    if err:
        return False, "the counter has to be a whole number from 0."
    if match[2] is None:
        c["counter"] = n
    else:
        c.setdefault("counters", {})[match[2]] = n
    m.store.save()
    return True, f"{match[1]} ticket counter is now {n}."


async def _mg_watch_remove(guild, user_id):
    ws = watches.watches(guild.id)
    before = len(ws)
    ws[:] = [w for w in ws if w.get("user") != user_id]
    if len(ws) == before:
        return False, "that user has no watch."
    m.store.save()
    return True, f"removed {before - len(ws)} watch(es)."


async def _mg_ignore_add(guild, channel_id):
    c = modtools.cfg(guild.id)
    chans = c.setdefault("automod", {}).setdefault("ignored_channels", [])
    if channel_id in chans:
        return False, "that channel is already ignored."
    chans.append(channel_id)
    m.store.save()
    return True, f"<#{channel_id}> is now ignored by automod."


def _setting_options(view):
    area = view.area
    opts = []
    for name in _view_specs(area):
        cur = _view_current(view.guild, area, name)
        opts.append(discord.SelectOption(label=name, value=name, description=str(cur)[:100],
                                         default=(name == view.setting)))
    for (a, name), label in MANAGE_LABELS.items():
        if a != area:
            continue
        opts.append(discord.SelectOption(label=name, value="m:" + name, description=label[:100],
                                         default=(name == view.manage)))
    return opts


class _PromptModal(discord.ui.Modal):
    def __init__(self, view, title, fields, apply, clear_setting=False, defaults=None):
        super().__init__(title=title[:45])
        self.sv = view
        self.apply = apply
        self.clear_setting = clear_setting
        self.inputs = {}
        for key, label, placeholder, style_name, required, maxlen in fields:
            st = discord.TextStyle.paragraph if style_name == "paragraph" else discord.TextStyle.short
            inp = discord.ui.TextInput(label=label[:45], placeholder=placeholder[:100], required=required,
                                       max_length=maxlen, style=st)
            if defaults and defaults.get(key):
                inp.default = str(defaults[key])[:maxlen]
            self.add_item(inp)
            self.inputs[key] = inp

    async def on_submit(self, interaction):
        if interaction.user.id != self.sv.author_id:
            await interaction.response.send_message("staff only.", ephemeral=True)
            return
        values = {k: inp.value for k, inp in self.inputs.items()}
        ok, text = await self.apply(interaction.guild, values)
        await self.sv._done(interaction, text, clear_setting=self.clear_setting, ok=ok)


class _AreaSelect(discord.ui.Select):
    def __init__(self, view):
        opts = [discord.SelectOption(label=a, value=a, description=AREA_BLURBS[a][:100],
                                     default=(a == view.area)) for a in AREAS]
        super().__init__(placeholder="pick an area…", options=opts)
        self.sv = view

    async def callback(self, interaction):
        self.sv.area = self.values[0]
        self.sv.setting = None
        self.sv.manage = None
        self.sv.sub = {}
        self.sv.notice = None
        self.sv.render()
        await interaction.response.edit_message(view=self.sv)


class _SettingSelect(discord.ui.Select):
    def __init__(self, view, options, placeholder="pick a setting…"):
        super().__init__(placeholder=placeholder, options=options)
        self.sv = view

    async def callback(self, interaction):
        value = self.values[0]
        if value.startswith("m:"):
            self.sv.manage = value[2:]
            self.sv.setting = None
        else:
            self.sv.setting = value
            self.sv.manage = None
        self.sv.sub = {}
        self.sv.notice = None
        self.sv.render()
        await interaction.response.edit_message(view=self.sv)


class _ValueSelect(discord.ui.Select):
    def __init__(self, view, spec):
        self.sv = view
        self.spec = spec
        kind = spec["kind"]
        if kind == "bool":
            cur = _view_current(view.guild, view.area, view.setting)
            opts = [discord.SelectOption(label="on", value="on", default=(cur == "on")),
                    discord.SelectOption(label="off", value="off", default=(cur == "off"))]
            super().__init__(placeholder="pick on or off", options=opts)
        elif kind == "choice":
            cur = _view_current(view.guild, view.area, view.setting)
            opts = [discord.SelectOption(label=c, value=c, default=(c == cur)) for c in spec["choices"]]
            super().__init__(placeholder="pick one", options=opts)
        else:
            cur = _view_current(view.guild, view.area, view.setting)
            curset = set(x.strip() for x in str(cur).split(",") if x.strip()) if cur != "none" else set()
            opts = [discord.SelectOption(label=mth, value=mth, default=(mth in curset)) for mth in spec["allowed"]]
            super().__init__(placeholder="pick the methods", options=opts, min_values=1,
                             max_values=len(spec["allowed"]))

    async def callback(self, interaction):
        raw = ",".join(self.values)
        ok, text = await _view_apply(interaction.guild, self.sv.area, self.sv.setting, raw)
        await self.sv._done(interaction, text, clear_setting=True, ok=ok)


class _ChannelPick(discord.ui.ChannelSelect):
    def __init__(self, view, spec):
        self.sv = view
        self.spec = spec
        if spec["kind"] == "category":
            super().__init__(placeholder="pick a category", channel_types=[discord.ChannelType.category])
        else:
            super().__init__(placeholder="pick a channel", channel_types=[discord.ChannelType.text])

    async def callback(self, interaction):
        ch = self.values[0]
        ok, text = await _view_apply(interaction.guild, self.sv.area, self.sv.setting, f"<#{ch.id}>")
        await self.sv._done(interaction, text, clear_setting=True, ok=ok)


class _RolePick(discord.ui.RoleSelect):
    def __init__(self, view, spec):
        self.sv = view
        self.spec = spec
        super().__init__(placeholder="pick a role")

    async def callback(self, interaction):
        role = self.values[0]
        ok, text = await _view_apply(interaction.guild, self.sv.area, self.sv.setting, f"<@&{role.id}>")
        await self.sv._done(interaction, text, clear_setting=True, ok=ok)


class _ClearButton(discord.ui.Button):
    def __init__(self, view):
        super().__init__(label="clear", style=discord.ButtonStyle.secondary)
        self.sv = view

    async def callback(self, interaction):
        ok, text = await _view_apply(interaction.guild, self.sv.area, self.sv.setting, "none")
        await self.sv._done(interaction, text, clear_setting=True, ok=ok)


class _ValueButton(discord.ui.Button):
    def __init__(self, view, spec):
        super().__init__(label="enter a value", style=discord.ButtonStyle.primary)
        self.sv = view
        self.spec = spec

    async def callback(self, interaction):
        spec = self.spec
        kind = spec["kind"]
        style_name = "paragraph" if kind in ("text", "url") and spec.get("max", 256) > 256 else "short"
        if kind == "color":
            maxlen = 7
        elif kind in ("money", "int", "float"):
            maxlen = 20
        elif kind == "numlist":
            maxlen = 200
        elif kind in ("text", "url"):
            maxlen = min(spec.get("max", 256), 4000)
        else:
            maxlen = 100
        cur = _view_current(self.sv.guild, self.sv.area, self.sv.setting)
        fields = [("value", self.sv.setting, _hint(spec), style_name, True, maxlen)]
        defaults = {"value": cur} if cur and cur != "none" else None
        apply = lambda g, v, a=self.sv.area, s=self.sv.setting: _view_apply(g, a, s, v.get("value") or "")
        modal = _PromptModal(self.sv, f"set {self.sv.setting}", fields, apply,
                             clear_setting=True, defaults=defaults)
        await interaction.response.send_modal(modal)


class _ManageModalButton(discord.ui.Button):
    def __init__(self, view, label, title, fields, apply, defaults=None):
        super().__init__(label=label, style=discord.ButtonStyle.primary)
        self.sv = view
        self.title = title
        self.fields = fields
        self.apply = apply
        self.defaults = defaults

    async def callback(self, interaction):
        modal = _PromptModal(self.sv, self.title, self.fields, self.apply,
                             clear_setting=False, defaults=self.defaults)
        await interaction.response.send_modal(modal)


class _ManageRemoveSelect(discord.ui.Select):
    def __init__(self, view, area, name, entries):
        self.sv = view
        self.area = area
        self.name = name
        opts = [discord.SelectOption(label=lab[:100], value=key) for key, lab, _ in entries[:25]]
        super().__init__(placeholder="pick one to remove", options=opts)

    async def callback(self, interaction):
        ok, text = await _mg_remove(interaction.guild, self.area, self.name, self.values[0])
        await self.sv._done(interaction, text, clear_setting=False, ok=ok)


class _CoinSelect(discord.ui.Select):
    def __init__(self, view, area, name):
        self.sv = view
        self.area = area
        self.name = name
        cur = view.sub.get("coin")
        opts = [discord.SelectOption(label=coin, value=coin, description=crypto.COINS[coin]["name"],
                                     default=(coin == cur)) for coin in ("btc", "ltc", "eth", "sol")]
        super().__init__(placeholder="pick a coin", options=opts)

    async def callback(self, interaction):
        self.sv.sub["coin"] = self.values[0]
        self.sv.notice = None
        self.sv.render()
        await interaction.response.edit_message(view=self.sv)


class _ManageTypeSelect(discord.ui.Select):
    def __init__(self, view, area, name):
        self.sv = view
        self.area = area
        self.name = name
        cur = view.sub.get("ttype")
        opts = [discord.SelectOption(label=label, value=tid, default=(tid == cur)) for tid, label, _ in TICKET_TYPES]
        super().__init__(placeholder="pick a ticket type", options=opts)

    async def callback(self, interaction):
        self.sv.sub["ttype"] = self.values[0]
        self.sv.notice = None
        self.sv.render()
        await interaction.response.edit_message(view=self.sv)


class _ManageRoleSelect(discord.ui.RoleSelect):
    def __init__(self, view, area, name):
        self.sv = view
        self.area = area
        self.name = name
        super().__init__(placeholder="pick a role")

    async def callback(self, interaction):
        role = self.values[0]
        self.sv.sub["role_id"] = role.id
        self.sv.notice = None
        self.sv.render()
        await interaction.response.edit_message(view=self.sv)


class _ManageChannelPick(discord.ui.ChannelSelect):
    def __init__(self, view, area, name, kind):
        self.sv = view
        self.area = area
        self.name = name
        if kind == "category":
            super().__init__(placeholder="pick a category", channel_types=[discord.ChannelType.category])
        else:
            super().__init__(placeholder="pick a channel", channel_types=[discord.ChannelType.text])

    async def callback(self, interaction):
        ch = self.values[0]
        ttype = self.sv.sub.get("ttype")
        ok, text = await _mg_type_apply(interaction.guild, self.area, self.name, ttype, f"<#{ch.id}>")
        await self.sv._done(interaction, text, clear_setting=False, ok=ok)


class _ManageClearButton(discord.ui.Button):
    def __init__(self, view, area, name):
        super().__init__(label="clear", style=discord.ButtonStyle.secondary)
        self.sv = view
        self.area = area
        self.name = name

    async def callback(self, interaction):
        ttype = self.sv.sub.get("ttype")
        ok, text = await _mg_type_apply(interaction.guild, self.area, self.name, ttype, "none")
        await self.sv._done(interaction, text, clear_setting=False, ok=ok)


class _IgnoreAddSelect(discord.ui.ChannelSelect):
    def __init__(self, view):
        self.sv = view
        super().__init__(placeholder="pick a channel to ignore",
                         channel_types=[discord.ChannelType.text])

    async def callback(self, interaction):
        ch = self.values[0]
        ok, text = await _mg_ignore_add(interaction.guild, ch.id)
        await self.sv._done(interaction, text, clear_setting=False, ok=ok)


class _ManageUserSelect(discord.ui.UserSelect):
    def __init__(self, view, area, name):
        self.sv = view
        self.area = area
        self.name = name
        super().__init__(placeholder="pick someone")

    async def callback(self, interaction):
        user = self.values[0]
        ok, text = await _mg_watch_remove(interaction.guild, user.id)
        await self.sv._done(interaction, text, clear_setting=False, ok=ok)


class _RoleAddButton(discord.ui.Button):
    def __init__(self, view, area, name):
        super().__init__(label="add", style=discord.ButtonStyle.primary)
        self.sv = view
        self.area = area
        self.name = name

    async def callback(self, interaction):
        rid = self.sv.sub.get("role_id")
        ok, text = await _mg_role_apply(interaction.guild, self.area, self.name, rid, "add")
        await self.sv._done(interaction, text, clear_setting=False, ok=ok)


class _RoleRemoveButton(discord.ui.Button):
    def __init__(self, view, area, name):
        super().__init__(label="remove", style=discord.ButtonStyle.secondary)
        self.sv = view
        self.area = area
        self.name = name

    async def callback(self, interaction):
        rid = self.sv.sub.get("role_id")
        ok, text = await _mg_role_apply(interaction.guild, self.area, self.name, rid, "remove")
        await self.sv._done(interaction, text, clear_setting=False, ok=ok)


class SetupView(discord.ui.LayoutView):
    def __init__(self, guild, author_id, area=None):
        super().__init__(timeout=600)
        self.guild = guild
        self.author_id = author_id
        self.area = area
        self.setting = None
        self.manage = None
        self.sub = {}
        self.notice = None
        self.message = None
        self.render()

    async def interaction_check(self, interaction):
        if interaction.user.id != self.author_id or not _is_staff(interaction.user):
            await interaction.response.send_message("staff only.", ephemeral=True)
            return False
        return True

    async def on_timeout(self):
        for item in self.children:
            if isinstance(item, discord.ui.Container):
                for child in item.children:
                    if hasattr(child, "disabled"):
                        child.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass

    async def _done(self, interaction, text, clear_setting=False, ok=True):
        self.notice = text
        if ok:
            self.sub = {}
            if clear_setting:
                self.setting = None
        self.render()
        await interaction.response.edit_message(view=self)

    def render(self):
        self.clear_items()
        parts = []
        if self.area is None:
            parts.append(discord.ui.TextDisplay(ui.heading("setup")))
            parts.append(ui.divider())
            parts.append(ui.text("pick an area to see its settings."))
            if self.notice:
                parts.append(ui.text(self.notice))
            parts.append(discord.ui.ActionRow(_AreaSelect(self)))
            parts.append(discord.ui.TextDisplay("-# usage: " + m.PREFIX + "setup <area> [setting] [value]"))
            self.add_item(ui.container(*parts, accent=style.ACCENT))
            return
        if self.setting is not None:
            self._render_setting(parts)
        elif self.manage is not None:
            self._render_manage(parts)
        else:
            self._render_area(parts)
        self.add_item(ui.container(*parts, accent=style.ACCENT))

    def _render_area(self, parts):
        area = self.area
        parts.append(discord.ui.TextDisplay(ui.heading(f"setup // {area}", sub=AREA_BLURBS.get(area, ""))))
        parts.append(ui.divider())
        rows = _style_rows(self.guild) if area == "style" else _area_rows(self.guild, area)
        parts.append(ui.text(ui.rows_text(rows)))
        if self.notice:
            parts.append(ui.text(self.notice))
        parts.append(discord.ui.ActionRow(_AreaSelect(self)))
        opts = _setting_options(self)
        if len(opts) <= 25:
            parts.append(discord.ui.ActionRow(_SettingSelect(self, opts)))
        else:
            scalars = [o for o in opts if not o.value.startswith("m:")]
            manages = [o for o in opts if o.value.startswith("m:")]
            parts.append(discord.ui.ActionRow(_SettingSelect(self, scalars)))
            parts.append(discord.ui.ActionRow(_SettingSelect(self, manages, placeholder="manage…")))

    def _render_setting(self, parts):
        area = self.area
        setting = self.setting
        spec = _view_specs(area)[setting]
        parts.append(discord.ui.TextDisplay(ui.heading(f"setup // {area} // {setting}", sub=AREA_BLURBS.get(area, ""))))
        parts.append(ui.divider())
        cur = _view_current(self.guild, area, setting)
        parts.append(ui.text(f"current: {cur}\n{_hint(spec)}"))
        if self.notice:
            parts.append(ui.text(self.notice))
        parts.append(discord.ui.ActionRow(_AreaSelect(self)))
        opts = _setting_options(self)
        scalars = [o for o in opts if not o.value.startswith("m:")]
        parts.append(discord.ui.ActionRow(_SettingSelect(self, scalars)))
        kind = spec["kind"]
        if kind in ("bool", "choice", "methods"):
            parts.append(discord.ui.ActionRow(_ValueSelect(self, spec)))
        elif kind == "channel":
            parts.append(discord.ui.ActionRow(_ChannelPick(self, spec)))
            parts.append(discord.ui.ActionRow(_ClearButton(self)))
        elif kind == "role":
            parts.append(discord.ui.ActionRow(_RolePick(self, spec)))
            parts.append(discord.ui.ActionRow(_ClearButton(self)))
        elif kind == "category":
            parts.append(discord.ui.ActionRow(_ChannelPick(self, spec)))
            parts.append(discord.ui.ActionRow(_ClearButton(self)))
        else:
            parts.append(discord.ui.ActionRow(_ValueButton(self, spec)))

    def _render_manage(self, parts):
        area = self.area
        name = self.manage
        flow = MANAGE_FLOWS.get((area, name), "typed")
        parts.append(discord.ui.TextDisplay(ui.heading(f"setup // {area} // {name}", sub=AREA_BLURBS.get(area, ""))))
        parts.append(ui.divider())
        if flow == "typed":
            typed = _mg_typed(area, name) or f"{m.PREFIX}setup {area} {name} <value>"
            parts.append(ui.text(f"set it with:\n`{typed}`"))
        elif flow == "modal":
            cur = robuxshop.cfg(self.guild.id).get("stock") or 0
            parts.append(ui.text(f"stock is now {cur:,}.\nadd robux to the stock."))
        elif flow == "list":
            entries = _mg_entries(self.guild, area, name)
            if entries:
                shown = entries[:15]
                rows = [(lab, det) for _, lab, det in shown]
                if len(entries) > 15:
                    rows.append(("…", f"{len(entries) - 15} more"))
                parts.append(ui.text(ui.rows_text(rows)))
            else:
                parts.append(ui.text("nothing here yet."))
            typed = _mg_typed(area, name)
            if typed:
                parts.append(ui.text(f"to change one: `{typed}`"))
        elif flow == "coin":
            c = crypto.cfg(self.guild.id)
            rows = []
            for coin in ("btc", "ltc", "eth", "sol"):
                if name == "address":
                    a = str((c.get("addresses") or {}).get(coin) or "")
                    rows.append((coin, (a[:8] + "..." + a[-4:] if len(a) > 12 else a or "none")))
                else:
                    conf = (c.get("confirmations") or {}).get(coin)
                    rows.append((coin, f"{conf} confs" if conf else "default"))
            parts.append(ui.text(ui.rows_text(rows)))
        elif flow == "role":
            c = tickets.cfg(self.guild.id)
            key = "staff_roles" if name == "staff_role" else "required_roles"
            roles = c.get(key) or []
            parts.append(ui.text("roles: " + (", ".join(f"<@&{r}>" for r in roles) if roles else "none")))
        elif flow == "type":
            c = tickets.cfg(self.guild.id)
            if name == "typecat":
                d = c.get("type_categories") or {}
                rows = []
                for tid, lab, _ in TICKET_TYPES:
                    ch = self.guild.get_channel(int(d[tid])) if d.get(tid) else None
                    rows.append((lab, "#" + ch.name if ch else "default"))
                parts.append(ui.text(ui.rows_text(rows)))
            elif name == "typelog":
                d = c.get("type_logs") or {}
                rows = []
                for tid, lab, _ in TICKET_TYPES:
                    ch = self.guild.get_channel(int(d[tid])) if d.get(tid) else None
                    rows.append((lab, "#" + ch.name if ch else "default"))
                parts.append(ui.text(ui.rows_text(rows)))
            else:
                counters = c.get("counters") or {}
                rows = []
                for tid, lab, p in TICKET_TYPES:
                    if p:
                        rows.append((lab, str(int(counters.get(p) or 0))))
                    else:
                        rows.append((lab, str(int(c.get("counter") or 0))))
                parts.append(ui.text(ui.rows_text(rows)))
        elif flow == "user":
            ws = watches.watches(self.guild.id)
            parts.append(ui.text(f"{len(ws)} watch(es). pick someone to remove theirs."))
        if self.notice:
            parts.append(ui.text(self.notice))
        parts.append(discord.ui.ActionRow(_AreaSelect(self)))
        opts = _setting_options(self)
        manages = [o for o in opts if o.value.startswith("m:")]
        parts.append(discord.ui.ActionRow(_SettingSelect(self, manages, placeholder="manage…")))
        if flow == "modal":
            fields = [("value", "how much robux?", "e.g. 5000", "short", True, 12)]
            apply = lambda g, v: _mg_addstock(g, v.get("value") or "")
            parts.append(discord.ui.ActionRow(_ManageModalButton(self, "add robux", "add stock", fields, apply)))
        elif flow == "list":
            fields = _mg_add_fields(area, name)
            if fields is not None:
                apply = lambda g, v, a=area, n=name: _mg_add(g, a, n, v)
                parts.append(discord.ui.ActionRow(_ManageModalButton(self, "add", f"add {name}", fields, apply)))
            if area == "automod" and name == "ignore":
                parts.append(discord.ui.ActionRow(_IgnoreAddSelect(self)))
            entries = _mg_entries(self.guild, area, name)
            if entries:
                parts.append(discord.ui.ActionRow(_ManageRemoveSelect(self, area, name, entries)))
        elif flow == "coin":
            parts.append(discord.ui.ActionRow(_CoinSelect(self, area, name)))
            if self.sub.get("coin"):
                coin = self.sub["coin"]
                if name == "address":
                    fields = [("value", f"{coin} address", "paste the address", "short", True, 200)]
                    title = f"set {coin} address"
                else:
                    fields = [("value", "confirmations", "e.g. 3", "short", True, 6)]
                    title = f"set {coin} confirmations"
                apply = lambda g, v, a=area, n=name, c=coin: _mg_coin_apply(g, a, n, c, v.get("value") or "")
                parts.append(discord.ui.ActionRow(_ManageModalButton(self, "set value", title, fields, apply)))
        elif flow == "role":
            parts.append(discord.ui.ActionRow(_ManageRoleSelect(self, area, name)))
            if self.sub.get("role_id"):
                parts.append(discord.ui.ActionRow(_RoleAddButton(self, area, name), _RoleRemoveButton(self, area, name)))
        elif flow == "type":
            parts.append(discord.ui.ActionRow(_ManageTypeSelect(self, area, name)))
            if self.sub.get("ttype"):
                ttype = self.sub["ttype"]
                if name == "typecat":
                    parts.append(discord.ui.ActionRow(_ManageChannelPick(self, area, name, "category")))
                    parts.append(discord.ui.ActionRow(_ManageClearButton(self, area, name)))
                elif name == "typelog":
                    parts.append(discord.ui.ActionRow(_ManageChannelPick(self, area, name, "channel")))
                    parts.append(discord.ui.ActionRow(_ManageClearButton(self, area, name)))
                else:
                    fields = [("value", "next ticket number", "e.g. 60", "short", True, 12)]
                    apply = lambda g, v, a=area, n=name, t=ttype: _mg_type_apply(g, a, n, t, v.get("value") or "")
                    parts.append(discord.ui.ActionRow(_ManageModalButton(self, "set number", "set counter", fields, apply)))
        elif flow == "user":
            parts.append(discord.ui.ActionRow(_ManageUserSelect(self, area, name)))



class SetupCmds(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module

    @commands.command(name="setup")
    @commands.guild_only()
    async def setup(self, ctx, *, rest: str = ""):
        if not _is_staff(ctx.author):
            return await m.err(ctx, "staff only.", title="setup")
        parts = (rest or "").strip().split(None, 2)
        if not parts:
            view = SetupView(ctx.guild, ctx.author.id)
            view.message = await ctx.send(view=view)
            return
        area = parts[0].lower()
        handler = HANDLERS.get(area)
        if handler is None:
            return await m.err(ctx, "unknown area. try: " + ", ".join(AREAS) + ".", title="setup")
        if len(parts) == 1:
            view = SetupView(ctx.guild, ctx.author.id, area=area)
            view.message = await ctx.send(view=view)
            return
        setting = parts[1].lower()
        value = parts[2] if len(parts) > 2 else None
        return await handler(ctx, setting, value)
