import copy
import random
import time
from decimal import Decimal
from urllib.parse import quote

import discord
from discord.ext import commands

import shop
import ui

m = None

DEFAULTS = {
    "rate": 0.0,
    "stock": 0,
    "max_tickets": 1,
    "post_style": "global",
    "presets": [1000, 5000, 10000, 50000],
    "panel_channel": 0,
    "panel_message": 0,
    "stock_channel": 0,
    "stock_message": 0,
    "log_channel": 0,
    "note": "",
    "category": None,
    "proxy_listings": [],
    "post_color": None,
    "panel_title": "",
    "stock_title": "",
}

COINS = ("btc", "ltc", "eth", "sol")


def cfg(guild_id: int) -> dict:
    c = m.store.guild(guild_id).setdefault("robuxshop", {})
    for k, v in DEFAULTS.items():
        c.setdefault(k, copy.deepcopy(v))
    return c


def orders(guild_id: int) -> dict:
    return m.store.guild(guild_id).setdefault("robux_orders", {})


def price_for(guild_id: int, amount: int) -> float:
    rate = float(cfg(guild_id).get("rate") or 0)
    return round(int(amount) / 1000 * rate, 2)


def post_style(guild_id: int) -> str:
    return ui.effective_style(cfg(guild_id))


def _accent(c):
    v = c.get("post_color")
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _title(c, key, default):
    v = str(c.get(key) or "").strip()
    return v or default


def _view(title, body="", rows=(), button_rows=(), kind="info", footer=None, proxy_lines=(), accent=None):
    parts = [discord.ui.TextDisplay(ui.heading(title))]
    content = body or ""
    if rows:
        content = (content + "\n\n" if content else "") + ui.rows_text(rows)
    if content:
        parts += [ui.divider(), ui.text(content)]
    if proxy_lines:
        parts += [ui.divider(True), ui.text("# proxy\n" + "\n".join(proxy_lines))]
    for row in button_rows:
        if row:
            parts.append(discord.ui.ActionRow(*row))
    if footer:
        parts.append(discord.ui.TextDisplay("-# " + str(footer)))
    v = discord.ui.LayoutView(timeout=None)
    v.add_item(ui.container(*parts, kind=kind, accent=accent))
    return v


def panel_view(guild) -> discord.ui.LayoutView:
    c = cfg(guild.id)
    lines = []
    for a in c["presets"]:
        lines.append(f"**{int(a):,}** robux // {shop.money(price_for(guild.id, a))}")
    rows = [("rate", f"**{shop.money(c['rate'])}** per 1,000 robux"), ("in stock", f"**{int(c['stock']):,}** robux")]
    import proxy
    plines, popts, pbtns = proxy.robux_panel_extras(guild)
    body = "\n".join(lines)
    if post_style(guild.id) == "dropdown":
        opts = [discord.SelectOption(label=f"{int(a):,} robux", value=str(int(a)),
                                     description=shop.money(price_for(guild.id, a))) for a in c["presets"]]
        opts.append(discord.SelectOption(label="custom amount", value="custom", description="enter any amount"))
        for o in popts:
            if len(opts) >= 25:
                break
            opts.append(o)
        return _view(_title(c, "panel_title", "robux shop"), body, rows=rows, button_rows=[[RobuxMenu(opts)]],
                     proxy_lines=plines, accent=_accent(c))
    btns = [AmountButton(int(a)) for a in c["presets"][:4]] + [CustomButton()]
    btn_rows = [btns]
    extra = pbtns[:10]
    for i in range(0, len(extra), 5):
        btn_rows.append(extra[i:i + 5])
    return _view(_title(c, "panel_title", "robux shop"), body, rows=rows, button_rows=btn_rows,
                 proxy_lines=plines, accent=_accent(c))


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
        await ui.notify_error(m.bot, f"robux-panel-refresh:{guild.id}", f"robux shop post refresh in #{getattr(ch, 'name', ch.id)}", e)


def stock_view(guild) -> discord.ui.LayoutView:
    c = cfg(guild.id)
    lines = []
    for a in c["presets"]:
        lines.append(f"**{int(a):,}** robux // {shop.money(price_for(guild.id, a))}")
    rows = [("in stock", f"**{int(c['stock']):,}** robux"), ("rate", f"**{shop.money(c['rate'])}** per 1,000 robux")]
    import proxy
    plines, _, _ = proxy.robux_panel_extras(guild)
    body = "\n".join(lines)
    return ui.panel(_title(c, "stock_title", "robux stock"), body, rows=rows, proxy_lines=plines, accent=_accent(c))


async def post_stock(guild, channel):
    msg = await channel.send(view=stock_view(guild))
    c = cfg(guild.id)
    c["stock_channel"], c["stock_message"] = channel.id, msg.id
    m.store.save()
    return msg


async def refresh_stock(guild):
    c = cfg(guild.id)
    if not c.get("stock_channel") or not c.get("stock_message"):
        return
    ch = guild.get_channel(c["stock_channel"])
    if ch is None:
        return
    try:
        await ui.refresh_post(ch, c["stock_message"], stock_view(guild), lambda: post_stock(guild, ch))
    except discord.HTTPException as e:
        await ui.notify_error(m.bot, f"robux-stock-refresh:{guild.id}", f"robux stock post refresh in #{getattr(ch, 'name', ch.id)}", e)


def _find(oid: str):
    for gid, g in m.store.data.get("guilds", {}).items():
        o = (g.get("robux_orders") or {}).get(oid)
        if o:
            return int(gid), o
    return None, None


def order_view(guild, o: dict) -> discord.ui.LayoutView:
    status = {"pending": "waiting for payment", "paid": "paid // delivered", "cancelled": "cancelled"}[o["status"]]
    rows = [("robux", f"**{int(o['robux']):,}**"), ("price", f"**{shop.money(o['price'])}**"),
            ("order", f"`{o['id']}`"), ("status", status)]
    if o["status"] == "paid" and o.get("method"):
        rows.append(("paid with", o["method"]))
    if o["status"] != "pending":
        return _view("robux order", rows=rows, kind="ok" if o["status"] == "paid" else "info")
    mths = shop.methods_for(guild.id)
    staff = [StaffButton(o["id"], "paid"), StaffButton(o["id"], "cancel")]
    body = "pick how you want to pay below." if mths else "staff will tell you how to pay."
    bal_btns = []
    try:
        import giftcards
        if giftcards.balance_of(guild.id, o["user"]) >= float(o["price"]):
            bal_btns = [giftcards.BalanceButton("robux", o["id"])]
    except Exception:
        pass
    if mths and ui.effective_style() == "dropdown":
        opts = []
        for mth in mths:
            label = shop.MANUAL_METHODS[mth]["label"] if mth in shop.MANUAL_METHODS else mth.upper()
            em = None
            if mth in shop.COIN_NAMES:
                import crypto
                em = crypto.coin_partial(mth)
            opts.append(discord.SelectOption(label=f"pay with {label}"[:100], value=mth, emoji=em))
        return _view("robux order", body, rows=rows, button_rows=[[PayMenu(o["id"], opts)], bal_btns + staff])
    btns = [PayButton(o["id"], mth, shop.MANUAL_METHODS[mth]["label"] if mth in shop.MANUAL_METHODS else f"pay with {mth.upper()}") for mth in mths]
    btn_rows = [btns[i:i + 5] for i in range(0, len(btns), 5)]
    btn_rows.append(bal_btns + staff)
    return _view("robux order", body, rows=rows, button_rows=btn_rows)


def manual_view(guild, o: dict, mth: str) -> discord.ui.LayoutView:
    import embeds
    note = embeds.fill_vars(shop.cfg(guild.id).get("cashapp_note") or "", {"order": o["id"], "server": guild.name}).strip()
    row = "cashtag" if mth == "cashapp" else mth
    rows = [(row, f"**{shop.manual_display(guild.id, mth)}**"), ("amount", f"**{shop.money(o['price'])}**")]
    if note:
        rows.append(("note", f"`{note}`"))
    btns = []
    url = shop.manual_url(guild.id, mth, o["price"])
    if url:
        btns.append(ui.link(f"open {shop.MANUAL_METHODS[mth]['label']}", url))
    btns.append(StaffButton(o["id"], "paid"))
    body = "send it as a payment (not a request), then wait here. staff confirm it once it shows up."
    return _view(f"pay with {shop.MANUAL_METHODS[mth]['label']}", body, rows=rows, button_rows=[btns])


def cashapp_view(guild, o: dict) -> discord.ui.LayoutView:
    return manual_view(guild, o, "cashapp")


class AmountButton(discord.ui.DynamicItem[discord.ui.Button], template=r"rxb:buy:(?P<amt>\d+)"):
    def __init__(self, amount: int):
        super().__init__(discord.ui.Button(label=f"{int(amount):,} robux", style=discord.ButtonStyle.primary,
                                           custom_id=f"rxb:buy:{int(amount)}"))
        self.amount = int(amount)

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["amt"]))

    async def callback(self, interaction: discord.Interaction):
        await start_order(interaction, self.amount)


class CustomButton(discord.ui.DynamicItem[discord.ui.Button], template=r"rxb:custom"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="custom amount", style=discord.ButtonStyle.secondary,
                                           custom_id="rxb:custom"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.send_modal(AmountModal())


class RobuxMenu(discord.ui.DynamicItem[discord.ui.Select], template=r"rxb:menu"):
    def __init__(self, options=None):
        super().__init__(discord.ui.Select(custom_id="rxb:menu", placeholder="pick an amount...",
                                           options=options or [discord.SelectOption(label="custom amount", value="custom")]))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        value = (interaction.data.get("values") or [""])[0]
        if value.startswith("proxy:"):
            import proxy
            return await proxy.start_proxy_order(interaction, value[6:])
        if value == "custom":
            return await interaction.response.send_modal(AmountModal())
        try:
            amount = int(value)
        except (TypeError, ValueError):
            return await interaction.response.send_message(
                view=ui.panel("robux shop", "that amount doesn't work. use a whole number.", kind="err"), ephemeral=True)
        await start_order(interaction, amount)


class AmountModal(discord.ui.Modal, title="buy robux"):
    amount = discord.ui.TextInput(label="how much robux?", placeholder="e.g. 2500", min_length=1, max_length=12)

    async def on_submit(self, interaction: discord.Interaction):
        raw = str(self.amount.value).replace(",", "").replace(" ", "").lower().removesuffix("robux").strip()
        try:
            amount = int(float(raw))
        except ValueError:
            return await interaction.response.send_message(
                view=ui.panel("robux shop", "that amount doesn't work. use a whole number.", kind="err"), ephemeral=True)
        await start_order(interaction, amount)


async def start_order(interaction: discord.Interaction, amount: int):
    import tickets
    guild = interaction.guild
    c = cfg(guild.id)
    amount = int(amount)
    if amount <= 0:
        return await interaction.response.send_message(
            view=ui.panel("robux shop", "that amount doesn't work. use a whole number.", kind="err"), ephemeral=True)
    if not float(c.get("rate") or 0) > 0:
        return await interaction.response.send_message(
            view=ui.panel("robux shop", "the robux shop isn't set up yet. check back soon.", kind="err"), ephemeral=True)
    if int(c.get("stock") or 0) < amount:
        return await interaction.response.send_message(
            view=ui.panel("robux shop", f"only **{int(c.get('stock') or 0):,}** robux in stock right now.", kind="err"),
            ephemeral=True)
    try:
        limit = int(c.get("max_tickets") if c.get("max_tickets") is not None else 1)
    except (TypeError, ValueError):
        limit = 1
    limit = max(0, min(25, limit))
    if limit and len(tickets.open_type_tickets(guild, interaction.user.id, "robux")) >= limit:
        return await interaction.response.send_message(
            view=ui.panel("robux shop", "you already have an open robux ticket. close it before opening another one.",
                          kind="err"), ephemeral=True)
    price = price_for(guild.id, amount)
    sc = shop.cfg(guild.id)
    ttype = {"id": "robux", "label": "robux order", "emoji": "", "max_open": limit,
             "category": c.get("category") or sc.get("category"),
             "welcome": sc.get("welcome"), "color": sc.get("color")}
    problem = tickets.can_open(interaction.user, ttype)
    if problem:
        return await interaction.response.send_message(problem, ephemeral=True)
    await interaction.response.defer(ephemeral=True, thinking=True)
    channel, problem = await tickets.create_ticket(
        interaction.user, reason=f"{amount:,} robux // {shop.money(price)}", ttype=ttype,
        answers=[("robux", f"{amount:,}"), ("price", shop.money(price))])
    if problem:
        return await interaction.followup.send(problem, ephemeral=True)
    oid = "".join(random.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(6))
    o = {"id": oid, "robux": amount, "price": price, "user": interaction.user.id,
         "channel": channel.id, "status": "pending", "created": time.time(), "method": None, "message": None}
    orders(guild.id)[oid] = o
    t = tickets.ticket_of(channel)
    if t is not None:
        t["robux_order"] = oid
    m.store.save()
    try:
        msg = await channel.send(view=order_view(guild, o))
        o["message"] = msg.id
        m.store.save()
    except Exception:
        pass
    await interaction.followup.send(f"✅ your order ticket is open: {channel.mention}", ephemeral=True)


async def choose_payment(interaction: discord.Interaction, oid: str, mth: str):
    import tickets
    gid, o = _find(oid)
    if o is None or o["status"] != "pending":
        return await interaction.response.send_message("this order isn't waiting for payment anymore.", ephemeral=True)
    if interaction.user.id != o["user"] and not tickets.is_staff(interaction.user):
        return await interaction.response.send_message("only the buyer or staff can pick the payment.", ephemeral=True)
    if mth in shop.MANUAL_METHODS:
        o["method"] = shop.MANUAL_METHODS[mth]["label"]
        m.store.save()
        return await interaction.response.send_message(view=manual_view(interaction.guild, o, mth))
    import crypto
    o["method"] = mth.upper()
    m.store.save()
    await crypto.create_request(interaction, mth, o["price"], robux_order=o["id"])


class PayMenu(discord.ui.DynamicItem[discord.ui.Select], template=r"rxb:paymenu:(?P<oid>[a-z0-9]{6})"):
    def __init__(self, oid: str = "", options=None):
        super().__init__(discord.ui.Select(custom_id=f"rxb:paymenu:{oid}", placeholder="pick how to pay...",
                                           options=options or [discord.SelectOption(label="pay", value="x")]))
        self.oid = oid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["oid"])

    async def callback(self, interaction: discord.Interaction):
        value = (interaction.data.get("values") or [""])[0]
        await choose_payment(interaction, self.oid, value)


class PayButton(discord.ui.DynamicItem[discord.ui.Button], template=r"rxb:pay:(?P<oid>[a-z0-9]{6}):(?P<mth>[a-z]+)"):
    def __init__(self, oid: str, mth: str, label: str = None):
        style_ = discord.ButtonStyle.success if mth in shop.MANUAL_METHODS else discord.ButtonStyle.primary
        em = None
        if mth in shop.COIN_NAMES:
            import crypto
            em = crypto.coin_partial(mth)
        super().__init__(discord.ui.Button(label=label or mth, style=style_, emoji=em, custom_id=f"rxb:pay:{oid}:{mth}"))
        self.oid, self.mth = oid, mth

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["oid"], match["mth"])

    async def callback(self, interaction: discord.Interaction):
        await choose_payment(interaction, self.oid, self.mth)


class StaffButton(discord.ui.DynamicItem[discord.ui.Button], template=r"rxb:(?P<act>paid|cancel):(?P<oid>[a-z0-9]{6})"):
    def __init__(self, oid: str, act: str):
        super().__init__(discord.ui.Button(
            label="mark as paid" if act == "paid" else "cancel order",
            style=discord.ButtonStyle.secondary if act == "paid" else discord.ButtonStyle.danger,
            custom_id=f"rxb:{act}:{oid}"))
        self.oid, self.act = oid, act

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["oid"], match["act"])

    async def callback(self, interaction: discord.Interaction):
        import tickets
        gid, o = _find(self.oid)
        if o is None or o["status"] != "pending":
            return await interaction.response.send_message("this order is already finished.", ephemeral=True)
        staff = tickets.is_staff(interaction.user)
        if self.act == "paid":
            if not staff:
                return await interaction.response.send_message("only staff can mark an order as paid.", ephemeral=True)
            await interaction.response.defer()
            await on_paid(gid, o["id"], o.get("method") or "manual", by=interaction.user)
        else:
            if not staff and interaction.user.id != o["user"]:
                return await interaction.response.send_message("only the buyer or staff can cancel this.", ephemeral=True)
            o["status"] = "cancelled"
            m.store.save()
            await interaction.response.edit_message(view=order_view(interaction.guild, o))


async def on_paid(guild_id: int, oid: str, how: str, by=None, test: bool = False):
    guild = m.bot.get_guild(guild_id)
    o = orders(guild_id).get(oid)
    if guild is None or o is None or o["status"] != "pending":
        return
    c = cfg(guild_id)
    o.update(status="paid", paid_at=time.time(), method=how, test=bool(test), confirmed_by=getattr(by, "id", None))
    if not test:
        c["stock"] = max(0, int(c.get("stock") or 0) - int(o["robux"]))
    m.store.save()
    if not test:
        try:
            await shop.record_spend(guild, o["user"], o["price"])
        except Exception as ex:
            print(f"Robux shop: spend for order {oid} failed: {ex!r}")
    ch = guild.get_channel(o["channel"])
    rows = [("robux", f"**{int(o['robux']):,}**"), ("paid", f"{shop.money(o['price'])} with {how}"),
            ("order", f"`{oid}`")]
    if test:
        rows.append(("note", "test order // not a real payment"))
    view = _view("robux delivered", (c.get("note") or "").strip(), rows=rows, kind="ok")
    if ch:
        try:
            await ch.send(view=ui.lead(view, f"<@{o['user']}>"), allowed_mentions=discord.AllowedMentions(users=True))
            if o.get("message"):
                await ch.get_partial_message(o["message"]).edit(view=order_view(guild, o))
        except discord.HTTPException:
            pass
    log_id = c.get("log_channel") or shop.cfg(guild_id).get("sales_channel")
    log = guild.get_channel(log_id) if log_id and not test else None
    if log:
        lrows = rows + [("buyer", f"<@{o['user']}>"), ("ticket", f"<#{o['channel']}>")]
        if by:
            lrows.append(("confirmed by", by.mention))
        try:
            await log.send(view=_view("sale // robux", rows=lrows, kind="ok"))
        except discord.HTTPException:
            pass
    if not test:
        await refresh_stock(guild)
        await refresh_panel(guild)
        if ch is not None:
            try:
                import vouch
                await vouch.prompt_for_order(guild, o, ch)
            except Exception as ex:
                print(f"Robux shop: vouch prompt for order {oid} failed: {ex!r}")
        try:
            import receipts
            await receipts.send_for_order(guild, "robux", o)
        except Exception as ex:
            print(f"Robux shop: receipt for order {oid} failed: {ex!r}")
    print(f"Robux shop: order {oid} ({int(o['robux']):,} robux, {shop.money(o['price'])}) paid with {how} in {guild.name}{' (test)' if test else ''}.")


def panel_data(guild_id: int) -> dict:
    c = cfg(guild_id)
    recent = sorted(orders(guild_id).values(), key=lambda o: -o.get("paid_at", o["created"]))[:40]
    return {"rate": c["rate"], "stock": c["stock"], "presets": [int(a) for a in c["presets"]],
            "max_tickets": int(c.get("max_tickets") if c.get("max_tickets") is not None else 1),
            "post_style": c.get("post_style") if c.get("post_style") in ("global", "buttons", "dropdown") else "global",
            "note": c["note"], "panel_channel": c["panel_channel"] or 0, "stock_channel": c["stock_channel"] or 0,
            "log_channel": c.get("log_channel") or 0,
            "post_color": f"#{c['post_color']:06x}" if isinstance(c.get("post_color"), int) and not isinstance(c.get("post_color"), bool) else "",
            "panel_title": c.get("panel_title") or "", "stock_title": c.get("stock_title") or "",
            "orders": [{"id": o["id"], "robux": o["robux"], "price": o["price"], "status": o["status"],
                        "method": o.get("method"), "user": o["user"], "channel": o["channel"],
                        "time": o.get("paid_at") or o["created"], "test": bool(o.get("test"))} for o in recent]}


class RobuxShop(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module

    @commands.command(name="calc", aliases=["price"])
    @commands.guild_only()
    async def calc_cmd(self, ctx, *args: str):
        c = cfg(ctx.guild.id)
        rate = float(c.get("rate") or 0)
        usage = f"`{m.PREFIX}calc 10000` or `{m.PREFIX}calc usd 50`"
        if rate <= 0:
            return await ctx.send(view=ui.panel("robux calculator", "no rate is set for this server yet.", kind="err"))
        if not args:
            return await ctx.send(view=ui.panel("robux calculator", "say how much robux, or a dollar amount.",
                                                rows=[("usage", usage)], kind="err"))
        reverse = args[0].lower() in ("usd", "$", "dollars")
        raw = (args[1] if reverse and len(args) > 1 else args[-1] if reverse else args[0])
        raw = str(raw).replace("$", "").replace(",", "").strip()
        try:
            value = float(raw)
        except ValueError:
            return await ctx.send(view=ui.panel("robux calculator", "that amount doesn't work.",
                                                rows=[("usage", usage)], kind="err"))
        if value <= 0:
            return await ctx.send(view=ui.panel("robux calculator", "that amount doesn't work.",
                                                rows=[("usage", usage)], kind="err"))
        if reverse:
            robux = int(value / rate * 1000)
            rows = [("you pay", f"**{shop.money(value)}**"), ("you get", f"**{robux:,}** robux"),
                    ("rate", f"{shop.money(rate)} per 1,000 robux")]
            return await ctx.send(view=ui.panel("robux calculator", rows=rows))
        amount = int(value)
        usd = price_for(ctx.guild.id, amount)
        rows = [("robux", f"**{amount:,}**"), ("price", f"**{shop.money(usd)}**"),
                ("rate", f"{shop.money(rate)} per 1,000 robux")]
        import crypto
        for coin in COINS:
            try:
                p = await crypto.usd_price(coin)
                units = int((Decimal(str(usd)) / p) * (Decimal(10) ** crypto.COINS[coin]["dec"]))
                rows.append((f"{crypto.COINS[coin]['emoji']} {coin.upper()}", f"**{crypto.fmt(coin, units)}**"))
            except Exception:
                pass
        await ctx.send(view=ui.panel("robux calculator", rows=rows))

    @commands.command(name="robuxstock", aliases=["rbxstock"])
    @commands.guild_only()
    async def robuxstock_cmd(self, ctx, channel: discord.TextChannel = None):
        import tickets
        if not (m.is_staff(ctx.author) or tickets.is_staff(ctx.author)):
            return await ctx.send(view=ui.panel("robux stock", "only staff can post the stock message.", kind="err"))
        target = channel or ctx.guild.get_channel(cfg(ctx.guild.id).get("stock_channel") or 0) or ctx.channel
        try:
            await post_stock(ctx.guild, target)
        except discord.HTTPException as e:
            return await ctx.send(view=ui.panel("robux stock", f"couldn't post there: {e.text or e}", kind="err"))
        if target != ctx.channel:
            await ctx.send(view=ui.panel("robux stock", f"posted the stock message in {target.mention}.", kind="ok"))

    @commands.command(name="robuxpanel", aliases=["rbxpanel"])
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def robuxpanel_cmd(self, ctx, channel: discord.TextChannel = None):
        if not float(cfg(ctx.guild.id).get("rate") or 0) > 0:
            return await ctx.send(view=ui.panel("robux shop", "set a rate in the app first (tickets & shop → robux shop).", kind="err"))
        channel = channel or ctx.channel
        try:
            await post_panel(ctx.guild, channel)
        except discord.HTTPException as e:
            return await ctx.send(view=ui.panel("robux shop", f"couldn't post there: {e.text or e}", kind="err"))
        if channel != ctx.channel:
            await ctx.send(view=ui.panel("robux shop", f"posted the robux shop in {channel.mention}.", kind="ok"))
