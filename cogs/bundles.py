import copy
import random
import time

import discord
from discord.ext import commands

import limiteds
import robuxshop
import shop
import tickets
import ui

m = None

DEFAULTS = {
    "enabled": True,
    "bundles": [],
    "panel_channel": 0,
    "panel_message": 0,
    "post_color": None,
    "panel_title": "",
    "max_tickets": 1,
}


def cfg(guild_id: int) -> dict:
    c = m.store.guild(guild_id).setdefault("bundles_cfg", {})
    for k, v in DEFAULTS.items():
        c.setdefault(k, copy.deepcopy(v))
    return c


def bundles(guild_id: int) -> list:
    return cfg(guild_id).get("bundles") or []


def bundle_of(guild_id: int, bid: str):
    return next((b for b in bundles(guild_id) if str(b.get("id")) == str(bid)), None)


def _new_id(existing) -> str:
    while True:
        bid = "".join(random.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(6))
        if bid not in existing:
            return bid


def price_for(guild_id: int, b: dict) -> float:
    l = limiteds.listing_of(guild_id, int(b.get("asset_id") or 0))
    if l is None:
        return 0.0
    total = robuxshop.price_for(guild_id, int(b.get("robux") or 0)) + limiteds.price_for(l, guild_id)
    return round(total * (1 - float(b.get("discount") or 0) / 100), 2)


def _accent(c):
    v = c.get("post_color")
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _title(c, key, default):
    v = str(c.get(key) or "").strip()
    return v or default


def panel_view(guild) -> discord.ui.LayoutView:
    c = cfg(guild.id)
    live = [b for b in bundles(guild.id) if b.get("active", True)]
    lines = []
    for b in live:
        l = limiteds.listing_of(guild.id, int(b.get("asset_id") or 0))
        if l is None:
            continue
        lines.append(f"**{b.get('name') or 'bundle'}** // {int(b.get('robux') or 0):,} robux + **{l['name']}** "
                     f"// {shop.money(price_for(guild.id, b))} ({float(b.get('discount') or 0):g}% off)")
    body = "\n".join(lines) if lines else "no bundles right now."
    if ui.effective_style() == "dropdown":
        opts = [discord.SelectOption(label=str(b.get("name") or "bundle")[:100], value=str(b["id"]),
                                     description=f"{shop.money(price_for(guild.id, b))} // {float(b.get('discount') or 0):g}% off"[:100])
                for b in live if limiteds.listing_of(guild.id, int(b.get("asset_id") or 0)) is not None]
        v = ui.panel(_title(c, "panel_title", "bundle deals"), body, accent=_accent(c))
        if opts:
            v.add_item(discord.ui.ActionRow(BundleMenu(opts)))
        return v
    btns = [BundleButton(b, guild.id) for b in live
            if limiteds.listing_of(guild.id, int(b.get("asset_id") or 0)) is not None]
    v = ui.panel(_title(c, "panel_title", "bundle deals"), body, accent=_accent(c))
    for i in range(0, len(btns), 5):
        v.add_item(discord.ui.ActionRow(*btns[i:i + 5]))
    return v


async def post_panel(guild, channel):
    msg = await channel.send(view=panel_view(guild))
    c = cfg(guild.id)
    c["panel_channel"], c["panel_message"] = channel.id, msg.id
    m.store.save()
    return msg


async def refresh_panel(guild):
    c = cfg(guild.id)
    if not c.get("panel_channel") or not c.get("panel_message"):
        return
    ch = guild.get_channel(c["panel_channel"])
    if ch is None:
        return
    try:
        await ui.refresh_post(ch, c["panel_message"], panel_view(guild), lambda: post_panel(guild, ch))
    except discord.HTTPException as e:
        await ui.notify_error(m.bot, f"bundle-panel-refresh:{guild.id}", f"bundle post refresh in #{getattr(ch, 'name', ch.id)}", e)


class BundleButton(discord.ui.DynamicItem[discord.ui.Button], template=r"bd:buy:(?P<bid>[a-z0-9]{6})"):
    def __init__(self, bundle: dict = None, guild_id: int = 0, bid: str = ""):
        bid = str(bundle["id"]) if bundle else str(bid)
        label = str(bundle.get("name") or "bundle")[:80] if bundle else "bundle"
        super().__init__(discord.ui.Button(label=label, style=discord.ButtonStyle.primary, custom_id=f"bd:buy:{bid}"))
        self.bid = bid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(bid=match["bid"])

    async def callback(self, interaction: discord.Interaction):
        await start_order(interaction, self.bid)


class BundleMenu(discord.ui.DynamicItem[discord.ui.Select], template=r"bd:menu"):
    def __init__(self, options=None):
        super().__init__(discord.ui.Select(custom_id="bd:menu", placeholder="pick a bundle...",
                                           options=options or [discord.SelectOption(label="bundle", value="x")]))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        await start_order(interaction, (interaction.data.get("values") or [""])[0])


async def start_order(interaction: discord.Interaction, bid: str):
    guild = interaction.guild
    c = cfg(guild.id)
    b = bundle_of(guild.id, bid)
    if b is None or not b.get("active", True):
        return await interaction.response.send_message(
            view=ui.panel("bundle deals", "that bundle isn't for sale anymore.", kind="err"), ephemeral=True)
    if not c.get("enabled", True):
        return await interaction.response.send_message(
            view=ui.panel("bundle deals", "bundles are off in this server right now.", kind="err"), ephemeral=True)
    robux = int(b.get("robux") or 0)
    l = limiteds.listing_of(guild.id, int(b.get("asset_id") or 0))
    if l is None or l.get("status") != "available":
        return await interaction.response.send_message(
            view=ui.panel("bundle deals", "that bundle's limited isn't for sale anymore.", kind="err"), ephemeral=True)
    if robux <= 0 or int(robuxshop.cfg(guild.id).get("stock") or 0) < robux:
        return await interaction.response.send_message(
            view=ui.panel("bundle deals", "there isn't enough robux in stock for that bundle right now.", kind="err"),
            ephemeral=True)
    price = price_for(guild.id, b)
    if price <= 0:
        return await interaction.response.send_message(
            view=ui.panel("bundle deals", "that bundle isn't priced yet. check back soon.", kind="err"), ephemeral=True)
    try:
        limit = max(0, min(25, int(c.get("max_tickets") if c.get("max_tickets") is not None else 1)))
    except (TypeError, ValueError):
        limit = 1
    if limit and len(tickets.open_type_tickets(guild, interaction.user.id, "bundle")) >= limit:
        return await interaction.response.send_message(
            view=ui.panel("bundle deals", "you already have an open bundle ticket. close it before opening another one.",
                          kind="err"), ephemeral=True)
    sc = shop.cfg(guild.id)
    ttype = {"id": "bundle", "label": "bundle deal", "emoji": "", "max_open": limit,
             "category": sc.get("category"), "welcome": sc.get("welcome"), "color": sc.get("color")}
    problem = tickets.can_open(interaction.user, ttype)
    if problem:
        return await interaction.response.send_message(problem, ephemeral=True)
    await interaction.response.defer(ephemeral=True, thinking=True)
    oid = "".join(random.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(6))
    mins = max(1, int(limiteds.cfg(guild.id).get("reserve_minutes") or 30))
    l["status"] = "reserved"
    l["reserved_by"] = interaction.user.id
    l["reserved_order"] = oid
    l["reserved_until"] = time.time() + mins * 60
    o = {"id": oid, "kind": "bundle", "item": f"bundle:{b['id']}", "name": b.get("name") or "bundle",
         "price": price, "user": interaction.user.id, "channel": 0, "status": "pending",
         "created": time.time(), "method": None, "message": None, "bundle": b["id"],
         "robux": robux, "asset_id": int(b.get("asset_id") or 0), "limited_name": l["name"],
         "discount": float(b.get("discount") or 0)}
    shop.orders(guild.id)[oid] = o
    m.store.save()
    channel, problem = await tickets.create_ticket(
        interaction.user, reason=f"{o['name']} // {shop.money(price)}", ttype=ttype,
        answers=[("bundle", o["name"]), ("robux", f"{robux:,}"), ("limited", l["name"]),
                 ("discount", f"{float(b.get('discount') or 0):g}%"), ("price", shop.money(price))])
    if problem:
        limiteds._release(guild.id, o)
        o["status"] = "cancelled"
        m.store.save()
        await limiteds.refresh_stock(guild)
        await limiteds.refresh_panel(guild)
        return await interaction.followup.send(problem, ephemeral=True)
    o["channel"] = channel.id
    t = tickets.ticket_of(channel)
    if t is not None:
        t["shop_order"] = oid
    m.store.save()
    try:
        msg = await channel.send(view=shop.order_embed(guild, o))
        o["message"] = msg.id
        m.store.save()
    except discord.HTTPException:
        pass
    await limiteds.refresh_stock(guild)
    await limiteds.refresh_panel(guild)
    await interaction.followup.send(f"✅ your bundle ticket is open: {channel.mention}", ephemeral=True)


def panel_data(guild_id: int) -> dict:
    c = cfg(guild_id)
    out = []
    for b in bundles(guild_id):
        l = limiteds.listing_of(guild_id, int(b.get("asset_id") or 0))
        out.append({"id": b["id"], "name": b.get("name") or "", "robux": int(b.get("robux") or 0),
                    "asset_id": int(b.get("asset_id") or 0), "limited_name": l["name"] if l else "",
                    "discount": float(b.get("discount") or 0), "active": bool(b.get("active", True)),
                    "price": price_for(guild_id, b)})
    return {"enabled": bool(c.get("enabled", True)), "max_tickets": c.get("max_tickets"),
            "panel_channel": c.get("panel_channel") or 0,
            "panel_title": c.get("panel_title") or "",
            "post_color": f"#{c['post_color']:06x}" if isinstance(c.get("post_color"), int) and not isinstance(c.get("post_color"), bool) else "",
            "bundles": out}


class Bundles(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module

    @commands.command(name="bundlepanel", aliases=["bundlespanel"])
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def bundlepanel_cmd(self, ctx, channel: discord.TextChannel = None):
        if not bundles(ctx.guild.id):
            return await m.err(ctx, "there are no bundles yet. add them in the app (tickets & shop → bundles).", title="bundles")
        channel = channel or ctx.channel
        try:
            await post_panel(ctx.guild, channel)
        except discord.HTTPException as e:
            return await m.err(ctx, f"couldn't post there: {e.text or e}", title="bundles")
        if channel != ctx.channel:
            await m.ok(ctx, f"posted the bundles in {channel.mention}.", title="bundles")

    @commands.command(name="bundles")
    @commands.guild_only()
    async def bundles_cmd(self, ctx):
        live = [b for b in bundles(ctx.guild.id) if b.get("active", True)]
        if not live:
            return await ctx.send(view=ui.panel("bundle deals", "no bundles right now."))
        lines = []
        for b in live:
            l = limiteds.listing_of(ctx.guild.id, int(b.get("asset_id") or 0))
            if l is None:
                continue
            lines.append(f"**{b.get('name') or 'bundle'}** // {int(b.get('robux') or 0):,} robux + **{l['name']}** "
                         f"// {shop.money(price_for(ctx.guild.id, b))} ({float(b.get('discount') or 0):g}% off)")
        await ctx.send(view=ui.panel("bundle deals", "\n".join(lines),
                                 footer=f"buy one from the bundles post, or ask staff"))
