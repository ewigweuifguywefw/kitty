import copy
import random
import re
import time

import discord
from discord.ext import commands

import shop
import tickets
import ui

m = None

DEFAULTS = {
    "enabled": True,
    "presets": [5, 10, 25, 50],
    "expiry_days": 0,
    "max_tickets": 1,
}


def cfg(guild_id: int) -> dict:
    c = m.store.guild(guild_id).setdefault("giftcards_cfg", {})
    for k, v in DEFAULTS.items():
        c.setdefault(k, copy.deepcopy(v))
    return c


def codes(guild_id: int) -> list:
    return m.store.guild(guild_id).setdefault("giftcards", [])


def balances(guild_id: int) -> dict:
    return m.store.guild(guild_id).setdefault("shop_balance", {})


def balance_of(guild_id: int, user_id: int) -> float:
    return round(float(balances(guild_id).get(str(user_id)) or 0), 2)


def _new_code() -> str:
    chars = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
    while True:
        code = "-".join("".join(random.choice(chars) for _ in range(4)) for _ in range(3))
        return code


def issue(guild_id: int, o: dict) -> str:
    c = cfg(guild_id)
    code = _new_code()
    while any(x["code"] == code for x in codes(guild_id)):
        code = _new_code()
    days = int(c.get("expiry_days") or 0)
    codes(guild_id).append({"code": code, "amount": float(o["price"]), "buyer": o["user"],
                            "order": o["id"], "created": time.time(),
                            "expires": time.time() + days * 86400 if days > 0 else 0,
                            "redeemed_by": None, "redeemed_at": 0})
    m.store.save()
    return code


def find_code(guild_id: int, raw: str):
    code = re.sub(r"[^A-Z0-9]", "", (raw or "").upper())
    dashed = "-".join(code[i:i + 4] for i in range(0, len(code), 4))
    for x in codes(guild_id):
        if x["code"] == dashed or x["code"].replace("-", "") == code:
            return x
    return None


def panel_data(guild_id: int) -> dict:
    c = cfg(guild_id)
    return {"enabled": bool(c.get("enabled", True)), "presets": [float(a) for a in c.get("presets") or []],
            "expiry_days": c.get("expiry_days"), "max_tickets": c.get("max_tickets"),
            "codes": [{"code": x["code"], "amount": x["amount"], "buyer": x["buyer"], "order": x["order"],
                       "created": x["created"], "expires": x.get("expires") or 0,
                       "redeemed_by": x.get("redeemed_by"), "redeemed_at": x.get("redeemed_at") or 0}
                      for x in sorted(codes(guild_id), key=lambda x: -x["created"])[:100]]}


class BalanceButton(discord.ui.DynamicItem[discord.ui.Button],
                    template=r"gc:bal:(?P<kind>shop|robux|limited):(?P<oid>[a-z0-9]{6})"):
    def __init__(self, kind: str = "shop", oid: str = ""):
        super().__init__(discord.ui.Button(label="pay with shop balance", style=discord.ButtonStyle.success,
                                           custom_id=f"gc:bal:{kind}:{oid}"))
        self.kind, self.oid = kind, oid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["kind"], match["oid"])

    async def callback(self, interaction: discord.Interaction):
        kind, oid = self.kind, self.oid
        if kind == "robux":
            import robuxshop
            gid, o = robuxshop._find(oid)
            paid = robuxshop.on_paid
        elif kind == "limited":
            import limiteds
            gid, o = limiteds._find(oid)
            paid = limiteds.on_paid
        else:
            gid, o = shop._find(oid)
            paid = shop.on_paid
        if o is None or o["status"] != "pending":
            return await interaction.response.send_message("this order isn't waiting for payment anymore.", ephemeral=True)
        if interaction.user.id != o["user"]:
            return await interaction.response.send_message("only the buyer can pay with their balance.", ephemeral=True)
        bal = balance_of(interaction.guild.id, o["user"])
        if bal < float(o["price"]):
            return await interaction.response.send_message(
                f"your shop balance is {shop.money(bal)}, but this order is {shop.money(o['price'])}.", ephemeral=True)
        balances(interaction.guild.id)[str(o["user"])] = round(bal - float(o["price"]), 2)
        m.store.save()
        await interaction.response.defer()
        await paid(gid, oid, "shop balance", by=interaction.user)


class GiftcardButton(discord.ui.DynamicItem[discord.ui.Button], template=r"gc:buy:(?P<amt>\d+(?:\.\d+)?)"):
    def __init__(self, amount: float = 0):
        super().__init__(discord.ui.Button(label=f"{shop.money(amount)} gift card", style=discord.ButtonStyle.primary,
                                           custom_id=f"gc:buy:{amount:g}"))
        self.amount = float(amount)

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(float(match["amt"]))

    async def callback(self, interaction: discord.Interaction):
        await start_order(interaction, self.amount)


class GiftcardMenu(discord.ui.DynamicItem[discord.ui.Select], template=r"gc:menu"):
    def __init__(self, options=None):
        super().__init__(discord.ui.Select(custom_id="gc:menu", placeholder="pick a gift card amount...",
                                           options=options or [discord.SelectOption(label="gift card", value="x")]))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        value = (interaction.data.get("values") or [""])[0]
        try:
            amount = float(value)
        except (TypeError, ValueError):
            return await interaction.response.send_message(
                view=ui.panel("gift cards", "that amount doesn't work.", kind="err"), ephemeral=True)
        await start_order(interaction, amount)


def giftcard_view(guild) -> discord.ui.LayoutView:
    c = cfg(guild.id)
    presets = [float(a) for a in c.get("presets") or [] if float(a or 0) > 0]
    lines = [f"**{shop.money(a)}** gift card" for a in presets]
    body = "\n".join(lines) if lines else "gift cards aren't set up yet."
    if ui.effective_style() == "dropdown":
        opts = [discord.SelectOption(label=f"{shop.money(a)} gift card", value=str(a)) for a in presets]
        v = ui.panel("gift cards", body + "\n\nbuy one and the code is sent to your dms. anyone can redeem it with "
                     f"`{m.PREFIX}redeem <code>`.", buttons=[])
        if opts:
            v.add_item(discord.ui.ActionRow(GiftcardMenu(opts)))
        return v
    btns = [GiftcardButton(a) for a in presets[:5]]
    v = ui.panel("gift cards", body + "\n\nbuy one and the code is sent to your dms. anyone can redeem it with "
                 f"`{m.PREFIX}redeem <code>`.")
    if btns:
        v.add_item(discord.ui.ActionRow(*btns))
    return v


async def create_order(guild, user, amount: float):
    c = cfg(guild.id)
    amount = round(float(amount), 2)
    if not c.get("enabled", True):
        return None, "gift cards are off in this server right now.", None
    if amount <= 0:
        return None, "pick an amount first.", None
    sc = shop.cfg(guild.id)
    try:
        limit = max(0, min(25, int(c.get("max_tickets") if c.get("max_tickets") is not None else 1)))
    except (TypeError, ValueError):
        limit = 1
    if limit and len(tickets.open_type_tickets(guild, user.id, "giftcard")) >= limit:
        return None, "you already have an open gift card ticket. close it before opening another one.", None
    ttype = {"id": "giftcard", "label": "gift card", "emoji": "🎁", "max_open": limit,
             "category": sc.get("category"), "welcome": sc.get("welcome"), "color": sc.get("color")}
    problem = tickets.can_open(user, ttype)
    if problem:
        return None, problem, None
    channel, problem = await tickets.create_ticket(
        user, reason=f"gift card // {shop.money(amount)}", ttype=ttype,
        answers=[("gift card", shop.money(amount))])
    if problem:
        return None, problem, None
    oid = "".join(random.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(6))
    o = {"id": oid, "kind": "giftcard", "item": "giftcard", "name": f"gift card // {shop.money(amount)}",
         "price": amount, "user": user.id, "channel": channel.id, "status": "pending",
         "created": time.time(), "method": None, "message": None}
    shop.orders(guild.id)[oid] = o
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
    return channel, None, o


async def start_order(interaction: discord.Interaction, amount: float):
    channel, problem, _ = await create_order(interaction.guild, interaction.user, amount)
    if problem:
        if interaction.response.is_done():
            return await interaction.followup.send(view=ui.panel("gift cards", problem, kind="err"), ephemeral=True)
        return await interaction.response.send_message(view=ui.panel("gift cards", problem, kind="err"), ephemeral=True)
    if not interaction.response.is_done():
        await interaction.response.defer(ephemeral=True, thinking=True)
    await interaction.followup.send(f"✅ your gift card ticket is open: {channel.mention}", ephemeral=True)


class Giftcards(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module

    @commands.command(name="giftcard", aliases=["giftcards", "gc"])
    @commands.guild_only()
    async def giftcard_cmd(self, ctx, amount: str = None):
        if amount is None:
            return await ctx.send(view=giftcard_view(ctx.guild))
        raw = str(amount).replace("$", "").replace(",", "").strip()
        try:
            value = float(raw)
        except ValueError:
            return await m.err(ctx, "give an amount, like `,giftcard 25`.", title="gift cards")
        if value <= 0:
            return await m.err(ctx, "the amount has to be more than $0.", title="gift cards")
        channel, problem, _ = await create_order(ctx.guild, ctx.author, value)
        if problem:
            return await m.err(ctx, problem, title="gift cards")
        await m.ok(ctx, f"your gift card ticket is open: {channel.mention}", title="gift cards")

    @commands.command(name="redeem")
    @commands.guild_only()
    async def redeem_cmd(self, ctx, *, code: str = ""):
        x = find_code(ctx.guild.id, code)
        if x is None:
            return await m.err(ctx, "that code doesn't exist. check it and try again.", title="redeem")
        if x.get("redeemed_by"):
            return await m.err(ctx, "that code was already redeemed.", title="redeem")
        if x.get("expires") and time.time() > float(x["expires"]):
            return await m.err(ctx, "that code expired.", title="redeem")
        x["redeemed_by"] = ctx.author.id
        x["redeemed_at"] = time.time()
        bal = balances(ctx.guild.id)
        bal[str(ctx.author.id)] = round(float(bal.get(str(ctx.author.id)) or 0) + float(x["amount"]), 2)
        m.store.save()
        await m.ok(ctx, f"redeemed **{shop.money(x['amount'])}**. your shop balance is now "
                        f"**{shop.money(bal[str(ctx.author.id)])}**. use it at checkout with the shop balance button.",
                   title="redeem")

    @commands.command(name="shopbalance", aliases=["mybalance"])
    @commands.guild_only()
    async def shopbalance_cmd(self, ctx):
        bal = balance_of(ctx.guild.id, ctx.author.id)
        await ctx.send(view=ui.panel("your shop balance", f"**{shop.money(bal)}**",
                                     footer=f"redeem a code with {m.PREFIX}redeem <code>"))
