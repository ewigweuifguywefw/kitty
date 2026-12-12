import copy
import re
import time

import discord
from discord.ext import commands, tasks

import limiteds
import shop
import tickets
import ui

m = None

DEFAULTS = {
    "enabled": True,
    "default_drop_pct": 10,
    "cooldown_hours": 24,
    "max_per_user": 5,
    "alert_channel": 0,
    "dm_alerts": True,
}


def cfg(guild_id: int) -> dict:
    c = m.store.guild(guild_id).setdefault("watches_cfg", {})
    for k, v in DEFAULTS.items():
        c.setdefault(k, copy.deepcopy(v))
    return c


def watches(guild_id: int) -> list:
    return m.store.guild(guild_id).setdefault("watches", [])


def parse_asset(arg: str):
    mt = re.search(r"(\d{3,})", arg or "")
    return int(mt.group(1)) if mt else None


def _mine(guild_id: int, user_id: int) -> list:
    return [w for w in watches(guild_id) if w["user"] == user_id]


def _find(guild_id: int, user_id: int, asset_id: int, kind: str):
    return next((w for w in watches(guild_id) if w["user"] == user_id and int(w["asset_id"]) == int(asset_id)
                 and w["kind"] == kind), None)


def _alert_text(guild_id: int, w: dict, info: dict) -> str:
    name = info.get("name") or f"item {w['asset_id']}"
    rap = int(info.get("rap") or 0)
    rate = limiteds.effective_rate(guild_id)
    price = f" // {shop.money(rap / 1000 * rate)}" if rate > 0 else ""
    if w["kind"] == "restock":
        return (f"**{name}** is back in stock // rap **{rap:,}**{price}\n"
                f"https://www.roblox.com/catalog/{w['asset_id']}")
    base = int(w.get("last_rap") or rap)
    drop = round((base - rap) / base * 100, 1) if base else 0
    return (f"**{name}** dropped **{drop}%** // rap **{base:,}** to **{rap:,}**{price}\n"
            f"https://www.roblox.com/catalog/{w['asset_id']}")


async def _alert(guild, w: dict, info: dict):
    c = cfg(guild.id)
    user = guild.get_member(w["user"]) or m.bot.get_user(w["user"])
    view = ui.panel("price watch" if w["kind"] == "price" else "back in stock",
                    _alert_text(guild.id, w, info), kind="ok")
    sent = False
    if c.get("dm_alerts", True) and user is not None:
        try:
            await user.send(view=view)
            sent = True
        except discord.HTTPException:
            sent = False
    if not sent and c.get("alert_channel"):
        ch = guild.get_channel(c["alert_channel"])
        if ch is not None:
            try:
                await ch.send(view=ui.lead(view, f"<@{w['user']}>"),
                              allowed_mentions=discord.AllowedMentions(users=True))
            except discord.HTTPException:
                pass


async def check_once():
    now = time.time()
    for gid, g in list(m.store.data.get("guilds", {}).items()):
        ws = (g.get("watches") or [])
        if not ws:
            continue
        guild = m.bot.get_guild(int(gid))
        if guild is None:
            continue
        c = cfg(int(gid))
        if not c.get("enabled", True):
            continue
        changed = False
        for asset_id in {int(w["asset_id"]) for w in ws}:
            try:
                info = await limiteds.fetch_item(asset_id)
            except Exception:
                info = None
            if not info:
                continue
            rap = int(info.get("rap") or 0)
            for w in list(ws):
                if int(w["asset_id"]) != asset_id:
                    continue
                if w["kind"] == "restock":
                    l = limiteds.listing_of(int(gid), asset_id)
                    if l is not None and l.get("status") == "available":
                        await _alert(guild, w, info)
                        ws.remove(w)
                        changed = True
                    continue
                if not w.get("last_rap"):
                    w["last_rap"] = rap
                    changed = True
                    continue
                if now - float(w.get("last_alert") or 0) < float(c.get("cooldown_hours") or 0) * 3600:
                    continue
                base = int(w["last_rap"])
                if not base or rap >= base:
                    w["last_rap"] = rap
                    changed = True
                    continue
                pct = float(w.get("drop_pct") or c.get("default_drop_pct") or 10)
                below = float(w.get("below_price") or 0)
                rate = limiteds.effective_rate(int(gid))
                price = rap / 1000 * rate if rate > 0 else 0
                if (rap <= base * (1 - pct / 100)) or (below > 0 and price > 0 and price <= below):
                    await _alert(guild, w, info)
                    w["last_alert"] = now
                    w["last_rap"] = rap
                    changed = True
        if changed:
            m.store.save()


def panel_data(guild_id: int) -> dict:
    c = cfg(guild_id)
    return {"enabled": bool(c.get("enabled", True)), "default_drop_pct": c.get("default_drop_pct"),
            "cooldown_hours": c.get("cooldown_hours"), "max_per_user": c.get("max_per_user"),
            "alert_channel": c.get("alert_channel") or 0, "dm_alerts": bool(c.get("dm_alerts", True)),
            "watches": [{"user": w["user"], "asset_id": int(w["asset_id"]), "kind": w["kind"],
                         "drop_pct": w.get("drop_pct"), "below_price": w.get("below_price"),
                         "last_rap": w.get("last_rap"), "last_alert": w.get("last_alert") or 0,
                         "created": w.get("created") or 0} for w in watches(guild_id)]}


class Watches(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        if not self.watch_loop.is_running():
            self.watch_loop.start()

    def cog_unload(self):
        self.watch_loop.cancel()

    @tasks.loop(minutes=5)
    async def watch_loop(self):
        try:
            await check_once()
        except Exception as ex:
            print(f"Watches: check failed: {ex!r}")

    @watch_loop.before_loop
    async def _wait(self):
        await m.bot.wait_until_ready()

    async def _add(self, ctx, arg: str, kind: str, drop_pct=None, below=None):
        c = cfg(ctx.guild.id)
        if not c.get("enabled", True):
            return await m.err(ctx, "watches are off in this server right now.", title="watchlist")
        asset_id = parse_asset(arg)
        if asset_id is None:
            return await m.err(ctx, "give an item id or a catalog link.", title="watchlist",
                               usage=f"{m.PREFIX}watch <item id or link> [10% or $50]")
        if _find(ctx.guild.id, ctx.author.id, asset_id, kind) is not None:
            return await m.err(ctx, "you're already watching that item.", title="watchlist")
        if len(_mine(ctx.guild.id, ctx.author.id)) >= max(1, int(c.get("max_per_user") or 5)):
            return await m.err(ctx, f"you can watch up to {int(c.get('max_per_user') or 5)} items at once.", title="watchlist")
        info = None
        try:
            info = await limiteds.fetch_item(asset_id)
        except Exception:
            info = None
        if info is None:
            return await m.err(ctx, "couldn't find that item. check the id or link.", title="watchlist")
        w = {"user": ctx.author.id, "asset_id": asset_id, "kind": kind, "created": time.time(),
             "last_rap": int(info.get("rap") or 0), "last_alert": 0}
        if kind == "price":
            w["drop_pct"] = float(drop_pct) if drop_pct else float(c.get("default_drop_pct") or 10)
            w["below_price"] = float(below) if below else 0
        watches(ctx.guild.id).append(w)
        m.store.save()
        if kind == "restock":
            text = f"you'll get pinged when **{info['name']}** is back in stock."
        else:
            bits = [f"drop of **{w['drop_pct']:g}%**"]
            if w["below_price"]:
                bits.append(f"under **{shop.money(w['below_price'])}**")
            text = f"watching **{info['name']}** (rap **{int(info.get('rap') or 0):,}**) for a " + " or ".join(bits) + "."
        await m.ok(ctx, text, title="watchlist")

    @commands.command(name="watch")
    @commands.guild_only()
    async def watch_cmd(self, ctx, arg: str = "", *, rest: str = ""):
        drop, below = None, None
        raw = (rest or "").strip().replace("$", "").replace(",", "")
        if raw.endswith("%"):
            try:
                drop = float(raw[:-1])
            except ValueError:
                drop = None
        elif raw:
            try:
                below = float(raw)
            except ValueError:
                below = None
        if drop is not None and not 0 < drop <= 99:
            return await m.err(ctx, "the drop percent has to be between 1 and 99.", title="watchlist")
        if below is not None and below <= 0:
            return await m.err(ctx, "the price has to be more than $0.", title="watchlist")
        await self._add(ctx, arg, "price", drop, below)

    @commands.command(name="unwatch")
    @commands.guild_only()
    async def unwatch_cmd(self, ctx, *, arg: str = ""):
        ws = watches(ctx.guild.id)
        if (arg or "").strip().lower() in ("all", "everything"):
            before = len(ws)
            ws[:] = [w for w in ws if w["user"] != ctx.author.id]
            m.store.save()
            return await m.ok(ctx, f"removed {before - len(ws)} watch{'es' if before - len(ws) != 1 else ''}.", title="watchlist")
        asset_id = parse_asset(arg)
        if asset_id is None:
            return await m.err(ctx, "give an item id or link, or `all`.", title="watchlist", usage=f"{m.PREFIX}unwatch <item id or link>")
        before = len(ws)
        ws[:] = [w for w in ws if not (w["user"] == ctx.author.id and int(w["asset_id"]) == asset_id)]
        m.store.save()
        if len(ws) == before:
            return await m.err(ctx, "you weren't watching that item.", title="watchlist")
        await m.ok(ctx, "watch removed.", title="watchlist")

    @commands.command(name="watches", aliases=["mywatches"])
    @commands.guild_only()
    async def watches_cmd(self, ctx):
        mine = _mine(ctx.guild.id, ctx.author.id)
        if not mine:
            return await ctx.send(view=ui.panel("your watches",
                                                f"nothing yet. `{m.PREFIX}watch <item id or link>` to track a price, "
                                                f"`{m.PREFIX}restock <item id or link>` for stock alerts."))
        lines = []
        for w in mine:
            l = limiteds.listing_of(ctx.guild.id, int(w["asset_id"]))
            name = l["name"] if l else f"item {w['asset_id']}"
            if w["kind"] == "restock":
                lines.append(f"**{name}** // restock alert // {'in stock now' if l and l.get('status') == 'available' else 'out of stock'}")
            else:
                bits = f"drop {w.get('drop_pct'):g}%"
                if w.get("below_price"):
                    bits += f" or under {shop.money(w['below_price'])}"
                lines.append(f"**{name}** // price watch // {bits} // rap {int(w.get('last_rap') or 0):,}")
        await ctx.send(view=ui.panel("your watches", "\n".join(lines)))

    @commands.command(name="restock")
    @commands.guild_only()
    async def restock_cmd(self, ctx, arg: str = ""):
        await self._add(ctx, arg, "restock")

    @commands.command(name="unrestock")
    @commands.guild_only()
    async def unrestock_cmd(self, ctx, *, arg: str = ""):
        ws = watches(ctx.guild.id)
        asset_id = parse_asset(arg)
        if asset_id is None:
            return await m.err(ctx, "give an item id or link.", title="restock alerts", usage=f"{m.PREFIX}unrestock <item id or link>")
        before = len(ws)
        ws[:] = [w for w in ws if not (w["user"] == ctx.author.id and int(w["asset_id"]) == asset_id and w["kind"] == "restock")]
        m.store.save()
        if len(ws) == before:
            return await m.err(ctx, "you weren't watching that item for restocks.", title="restock alerts")
        await m.ok(ctx, "restock alert removed.", title="restock alerts")
