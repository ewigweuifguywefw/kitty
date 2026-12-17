import copy
import re
import time

import discord
from discord.ext import commands

import ui

m = None

DEFAULTS = {
    "channel": 0,
}


def cfg(guild_id: int) -> dict:
    c = m.store.guild(guild_id).setdefault("vouch", {})
    for k, v in DEFAULTS.items():
        c.setdefault(k, copy.deepcopy(v))
    return c


def vouches(guild_id: int) -> dict:
    return m.store.guild(guild_id).setdefault("vouches", {})


def stars_text(n: int) -> str:
    return "★" * n + "☆" * (5 - n)


def from_label(v: dict) -> str:
    return f"<@{v['from']}>" if v.get("from") else "manual"


def add_vouch(guild_id: int, target_id: int, from_id: int, stars: int, text: str = "", order: str = "", auto: bool = False,
              amount: float = 0, manual: bool = False, by=None) -> dict:
    v = {"for": int(target_id), "from": int(from_id), "stars": max(1, min(5, int(stars))), "text": (text or "").strip()[:500],
         "order": order or "", "at": time.time()}
    if auto:
        v["auto"] = True
    if amount:
        v["amount"] = round(float(amount), 2)
    if manual:
        v["manual"] = True
        v["manual_by"] = int(by) if by else None
    vouches(guild_id).setdefault(str(target_id), []).append(v)
    m.store.save()
    return v


def has_vouch_for_order(guild_id: int, order_id: str) -> bool:
    if not order_id:
        return False
    return any(v.get("order") == order_id for lst in vouches(guild_id).values() for v in lst)


def _vouch_for_order(guild_id: int, order_id: str):
    for uid, lst in vouches(guild_id).items():
        for v in lst:
            if v.get("order") == order_id:
                return int(uid), v
    return None, None


def _find_order(guild_id: int, oid: str):
    import crypto
    import limiteds
    import robuxshop
    import shop
    for source in (shop.orders, robuxshop.orders, limiteds.orders):
        o = source(guild_id).get(oid)
        if o:
            return o
    o = crypto.orders().get(oid)
    if o and int(o.get("guild") or 0) == int(guild_id):
        return {"id": oid, "user": int(o.get("for") or 0)}
    for gid, g in m.store.data.get("guilds", {}).items():
        for key in ("shop_orders", "robux_orders", "limited_orders"):
            o = (g.get(key) or {}).get(oid)
            if o:
                return o
    return None


def server_totals(guild_id: int) -> dict:
    import crypto
    import limiteds
    import robuxshop
    import shop
    all_vouches = [v for lst in vouches(guild_id).values() for v in lst]
    received = sum(float(v.get("amount") or 0) for v in all_vouches if v.get("manual"))
    for source in (shop.orders(guild_id), robuxshop.orders(guild_id), limiteds.orders(guild_id)):
        received += sum(float(o.get("price") or 0) for o in source.values()
                        if o.get("status") == "paid" and not o.get("test"))
    received += sum(float(o.get("usd") or 0) for o in crypto.orders().values()
                    if int(o.get("guild") or 0) == int(guild_id) and o.get("status") == "confirmed"
                    and not o.get("test") and not o.get("giveaway")
                    and not (o.get("shop") or o.get("sub") or o.get("robux") or o.get("limited")))
    spent = sum(float(v or 0) for v in shop.spend_totals(guild_id).values())
    return {"vouches": len(all_vouches),
            "average": round(sum(v["stars"] for v in all_vouches) / len(all_vouches), 2) if all_vouches else None,
            "received": round(received, 2), "spend": round(spent, 2)}


async def auto_vouch_for_order(guild, order_id: str, buyer_id: int):
    owner_id = getattr(guild, "owner_id", None)
    if not order_id or not buyer_id or not owner_id or int(buyer_id) == int(owner_id):
        return None
    if has_vouch_for_order(guild.id, order_id):
        return None
    v = add_vouch(guild.id, int(owner_id), int(buyer_id), 5, "", order_id, auto=True)
    target = getattr(guild, "owner", None) or guild.get_member(int(owner_id)) or m.bot.get_user(int(owner_id))
    if target is not None:
        msg = await post_vouch(guild, target, v)
        if msg is not None:
            v["msg"] = msg.id
            m.store.save()
    return v


def summary(guild_id: int, user_id: int) -> dict:
    lst = vouches(guild_id).get(str(user_id), [])
    return {"count": len(lst),
            "average": round(sum(v["stars"] for v in lst) / len(lst), 2) if lst else None,
            "recent": list(reversed(lst))[:5]}


def panel_data(guild_id: int) -> dict:
    counts, recent = [], []
    for uid, lst in vouches(guild_id).items():
        if not lst:
            continue
        counts.append({"user": int(uid), "count": len(lst),
                       "average": round(sum(v["stars"] for v in lst) / len(lst), 2)})
        recent += [{**v, "for": int(uid)} for v in lst]
    counts.sort(key=lambda r: -r["count"])
    recent.sort(key=lambda v: -v["at"])
    return {"channel": cfg(guild_id).get("channel") or 0, "counts": counts[:25], "recent": recent[:40]}


def vouch_view(guild, target, v: dict) -> discord.ui.LayoutView:
    rows = [("for", target.mention), ("from", from_label(v)),
            ("rating", f"{stars_text(v['stars'])} ({v['stars']}/5)")]
    if v.get("text"):
        rows.append(("said", v["text"]))
    if v.get("amount"):
        rows.append(("paid", f"${float(v['amount']):,.2f}"))
    if v.get("order"):
        rows.append(("order", f"`{v['order']}`"))
    if v.get("manual_by"):
        rows.append(("added by", f"<@{v['manual_by']}>"))
    return ui.panel("vouch", rows=rows, icon_name="star")


async def post_vouch(guild, target, v: dict):
    ch = guild.get_channel(cfg(guild.id).get("channel") or 0)
    if ch is None:
        return None
    try:
        return await ch.send(view=vouch_view(guild, target, v))
    except discord.HTTPException:
        return None


async def _refresh_vouch_post(guild, v: dict):
    msg_id = v.get("msg")
    if not msg_id:
        return
    ch = guild.get_channel(cfg(guild.id).get("channel") or 0)
    if ch is None:
        return
    try:
        msg = await ch.fetch_message(int(msg_id))
    except discord.HTTPException:
        return
    target = guild.get_member(int(v.get("for") or 0)) or getattr(guild, "owner", None)
    if target is None:
        return
    try:
        await msg.edit(view=vouch_view(guild, target, v))
    except discord.HTTPException:
        pass


class VouchStarButton(discord.ui.DynamicItem[discord.ui.Button], template=r"vouch:star:(?P<oid>[a-z0-9]{6,12}):(?P<stars>[1-5])"):
    def __init__(self, oid: str, stars: int):
        super().__init__(discord.ui.Button(
            label="★" * int(stars),
            style=discord.ButtonStyle.primary if int(stars) == 5 else discord.ButtonStyle.secondary,
            custom_id=f"vouch:star:{oid}:{stars}"))
        self.oid, self.stars = oid, int(stars)

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["oid"], int(match["stars"]))

    async def callback(self, interaction: discord.Interaction):
        guild = interaction.guild
        if guild is None:
            return await interaction.response.send_message("this only works in the server.", ephemeral=True)
        o = _find_order(guild.id, self.oid)
        if o is None:
            return await interaction.response.send_message("this order is gone.", ephemeral=True)
        if int(interaction.user.id) != int(o.get("user") or 0):
            return await interaction.response.send_message("this vouch is for the buyer.", ephemeral=True)
        seller = getattr(guild, "owner", None)
        if seller is None:
            return await interaction.response.send_message("couldn't find the seller.", ephemeral=True)
        target_id, existing = _vouch_for_order(guild.id, self.oid)
        if existing is not None:
            existing["stars"] = self.stars
            m.store.save()
            await _refresh_vouch_post(guild, existing)
        else:
            v = add_vouch(guild.id, int(seller.id), int(interaction.user.id), self.stars, "", self.oid)
            msg = await post_vouch(guild, seller, v)
            if msg is not None:
                v["msg"] = msg.id
                m.store.save()
        view = ui.panel("vouch saved",
                        f"thanks! you left {seller.mention} {stars_text(self.stars)} ({self.stars}/5).",
                        buttons=[VouchMessageButton(self.oid)], icon_name="star")
        try:
            await interaction.response.edit_message(view=view)
        except discord.HTTPException:
            await interaction.response.send_message("vouch saved, thanks!", ephemeral=True)


class VouchMessageButton(discord.ui.DynamicItem[discord.ui.Button], template=r"vouch:msg:(?P<oid>[a-z0-9]{6,12})"):
    def __init__(self, oid: str):
        super().__init__(discord.ui.Button(
            label="add a message", style=discord.ButtonStyle.secondary,
            custom_id=f"vouch:msg:{oid}"))
        self.oid = oid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["oid"])

    async def callback(self, interaction: discord.Interaction):
        guild = interaction.guild
        if guild is None:
            return await interaction.response.send_message("this only works in the server.", ephemeral=True)
        o = _find_order(guild.id, self.oid)
        if o is None:
            return await interaction.response.send_message("this order is gone.", ephemeral=True)
        if int(interaction.user.id) != int(o.get("user") or 0):
            return await interaction.response.send_message("this is for the buyer.", ephemeral=True)
        target_id, existing = _vouch_for_order(guild.id, self.oid)
        if existing is None:
            return await interaction.response.send_message("tap a star first to leave your vouch.", ephemeral=True)
        await interaction.response.send_modal(VouchMessageModal(self.oid))


class VouchMessageModal(discord.ui.Modal, title="add a message to your vouch"):
    message = discord.ui.TextInput(label="your message", placeholder="what was good about it?",
                                   style=discord.TextStyle.paragraph, required=False, max_length=500)

    def __init__(self, oid: str):
        super().__init__()
        self.oid = oid

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        if guild is None:
            return await interaction.response.send_message("this only works in the server.", ephemeral=True)
        target_id, v = _vouch_for_order(guild.id, self.oid)
        if v is None:
            return await interaction.response.send_message("no vouch found for this order.", ephemeral=True)
        v["text"] = (self.message.value or "").strip()[:500]
        m.store.save()
        await _refresh_vouch_post(guild, v)
        await interaction.response.send_message("message added to your vouch, thanks!", ephemeral=True)


def parse_amount(text: str):
    raw = (text or "").strip().replace("$", "").replace(",", "")
    if not re.fullmatch(r"\d+(?:\.\d{1,2})?", raw):
        return None
    amount = round(float(raw), 2)
    return amount if 0 < amount <= 100000 else None


async def add_manual_vouch(guild, buyer, amount: float = 0, text: str = "", by=None):
    seller = guild.owner
    if seller is None:
        return None, None, "couldn't find the seller."
    if buyer is None or getattr(buyer, "bot", False):
        return None, None, "that buyer can't be vouched for."
    if int(buyer.id) == int(seller.id):
        return None, None, "the seller can't vouch for themselves."
    v = add_vouch(guild.id, int(seller.id), int(buyer.id), 5, text, "", amount=amount,
                  manual=True, by=getattr(by, "id", by))
    msg = await post_vouch(guild, seller, v)
    if msg is not None:
        v["msg"] = msg.id
        m.store.save()
    total = None
    if amount:
        import shop
        total = await shop.record_spend(guild, int(buyer.id), float(amount))
    return v, total, ""


async def add_manual_vouches(guild, target_id, buyer_id=0, count=1, amount=0, text="", by=None):
    owner_id = int(getattr(guild, "owner_id", 0) or 0)
    target_id = int(target_id or 0)
    buyer_id = int(buyer_id or 0)
    try:
        count = int(count)
    except (TypeError, ValueError):
        return [], None, "number of vouches must be between 1 and 500."
    if not owner_id or not target_id:
        return [], None, "couldn't find who the vouches are for."
    if not 1 <= count <= 500:
        return [], None, "number of vouches must be between 1 and 500."
    if buyer_id and buyer_id == target_id:
        return [], None, "the buyer can't vouch for themselves."
    target = guild.get_member(target_id)
    buyer = guild.get_member(buyer_id) if buyer_id else None
    if getattr(target, "bot", False) or getattr(buyer, "bot", False):
        return [], None, "bots can't get vouches."
    from_id = buyer_id or (owner_id if target_id != owner_id else 0)
    now = time.time()
    added = []
    for i in range(count):
        v = {"for": target_id, "from": from_id, "stars": 5,
             "text": (text or "").strip()[:500] if i == 0 else "", "order": "", "at": now + i / 1000,
             "manual": True, "manual_by": int(by) if by else None}
        if amount and i == 0:
            v["amount"] = round(float(amount), 2)
        added.append(v)
    vouches(guild.id).setdefault(str(target_id), []).extend(added)
    m.store.save()
    total = None
    if amount and buyer_id:
        import shop
        total = await shop.record_spend(guild, buyer_id, float(amount))
    return added, total, ""


class ManualVouchModal(discord.ui.Modal, title="add vouch"):
    buyer = discord.ui.TextInput(label="buyer", placeholder="@user or user id", max_length=40)
    amount = discord.ui.TextInput(label="amount paid", placeholder="50", required=False, max_length=20)
    message = discord.ui.TextInput(label="message", required=False, max_length=500,
                                   style=discord.TextStyle.paragraph)

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        if guild is None:
            return await interaction.response.send_message("this only works in the server.", ephemeral=True)
        import tickets
        if not tickets.is_staff(interaction.user):
            return await interaction.response.send_message("only staff can add vouches.", ephemeral=True)
        found = re.search(r"\d{15,25}", self.buyer.value or "")
        member = guild.get_member(int(found.group())) if found else None
        if member is None and found:
            try:
                member = await guild.fetch_member(int(found.group()))
            except discord.HTTPException:
                member = None
        if member is None:
            return await interaction.response.send_message("couldn't find that buyer in the server.", ephemeral=True)
        amount = parse_amount(self.amount.value) if (self.amount.value or "").strip() else 0
        if amount is None:
            return await interaction.response.send_message("amount must be a dollar amount like 50 or 50.00.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        v, total, problem = await add_manual_vouch(guild, member, amount, self.message.value or "", interaction.user)
        if problem:
            return await interaction.followup.send(problem, ephemeral=True)
        rows = [("buyer", member.mention), ("rating", "★★★★★ (5/5)")]
        if amount:
            rows += [("paid", f"${amount:,.2f}"), ("total spend", f"${total:,.2f}")]
        await interaction.followup.send(view=ui.panel("vouch added", rows=rows, icon_name="star"), ephemeral=True)


class ManualVouchButton(discord.ui.DynamicItem[discord.ui.Button], template=r"vouch:add"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="add vouch", style=discord.ButtonStyle.success,
                                           custom_id="vouch:add"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        if interaction.guild is None:
            return await interaction.response.send_message("this only works in the server.", ephemeral=True)
        import tickets
        if not tickets.is_staff(interaction.user):
            return await interaction.response.send_message("only staff can add vouches.", ephemeral=True)
        await interaction.response.send_modal(ManualVouchModal())


async def prompt_for_order(guild, order: dict, channel):
    seller = guild.owner
    if seller is None or channel is None:
        return
    c = cfg(guild.id)
    where = f" it shows in <#{c['channel']}>" if c.get("channel") else ""
    stars = [VouchStarButton(order["id"], s) for s in range(1, 6)]
    view = ui.panel("leave a vouch",
                    f"happy with your order? tap a star to vouch for {seller.mention}.{where}",
                    buttons=stars, icon_name="star")
    try:
        await channel.send(view=view, allowed_mentions=discord.AllowedMentions.none())
    except discord.HTTPException:
        pass


async def _say(ctx, title: str, text: str, kind: str = "info", usage: str = None):
    view = ui.panel(title, text, rows=[("usage", usage)] if usage else (), kind=kind)
    try:
        return await ctx.message.reply(view=view, mention_author=False)
    except discord.HTTPException:
        return await ctx.send(view=view)


class Vouch(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module

    @commands.command(name="vouch")
    @commands.guild_only()
    async def vouch_cmd(self, ctx, member: discord.Member = None, stars: int = None, *, text: str = ""):
        usage = f"`{m.PREFIX}vouch @user 5 great service`"
        if member is None or stars is None:
            return await _say(ctx, "vouch", "say who you're vouching for and how many stars.", kind="err", usage=usage)
        if member.id == ctx.author.id:
            return await _say(ctx, "vouch", "you can't vouch for yourself.", kind="err")
        if member.bot:
            return await _say(ctx, "vouch", "bots can't get vouches.", kind="err")
        if not 1 <= stars <= 5:
            return await _say(ctx, "vouch", "stars go from 1 to 5.", kind="err", usage=usage)
        oid = ""
        try:
            import tickets
            t = tickets.ticket_of(ctx.channel)
            if t:
                oid = t.get("shop_order") or t.get("robux_order") or t.get("limited_order") or ""
        except Exception:
            pass
        if oid:
            target_id, existing = _vouch_for_order(ctx.guild.id, oid)
            if existing is not None and int(existing.get("from") or 0) == int(ctx.author.id):
                existing["stars"] = stars
                existing["text"] = text
                m.store.save()
                await _refresh_vouch_post(ctx.guild, existing)
                return await _say(ctx, "vouch", f"vouch updated for {member.mention} ({stars}/5). thanks!", kind="ok")
        v = add_vouch(ctx.guild.id, member.id, ctx.author.id, stars, text, oid)
        msg = await post_vouch(ctx.guild, member, v)
        if msg is not None:
            v["msg"] = msg.id
            m.store.save()
        await _say(ctx, "vouch", f"vouch saved for {member.mention} ({stars}/5). thanks!", kind="ok")

    @commands.command(name="addvouch", aliases=["manualvouch"])
    @commands.guild_only()
    async def addvouch_cmd(self, ctx, buyer: discord.Member = None, *, rest: str = ""):
        usage = f"`{m.PREFIX}addvouch @buyer 50 great service`"
        import tickets
        if not tickets.is_staff(ctx.author):
            return await _say(ctx, "add vouch", "only staff can add vouches.", kind="err")
        if buyer is None:
            return await _say(ctx, "add vouch", "say who bought it.", kind="err", usage=usage)
        parts = (rest or "").strip().split(None, 1)
        amount, text = 0, (rest or "").strip()
        if parts and re.fullmatch(r"\$?\d[\d,]*(?:\.\d{1,2})?", parts[0]):
            amount = parse_amount(parts[0])
            if amount is None:
                return await _say(ctx, "add vouch", "amount must be a dollar amount like 50 or 50.00.", kind="err", usage=usage)
            text = parts[1].strip() if len(parts) > 1 else ""
        v, total, problem = await add_manual_vouch(ctx.guild, buyer, amount, text, ctx.author)
        if problem:
            return await _say(ctx, "add vouch", problem, kind="err", usage=usage)
        rows = [("buyer", buyer.mention), ("rating", "★★★★★ (5/5)")]
        if amount:
            rows += [("paid", f"${amount:,.2f}"), ("total spend", f"${total:,.2f}")]
        view = ui.panel("vouch added", rows=rows, buttons=[ManualVouchButton()], icon_name="star")
        await ctx.send(view=view, allowed_mentions=discord.AllowedMentions.none())

    @commands.command(name="vouches", aliases=["vouchlist"])
    @commands.guild_only()
    async def vouches_cmd(self, ctx, member: discord.Member = None):
        target = member or ctx.author
        s = summary(ctx.guild.id, target.id)
        import tickets
        buttons = [ManualVouchButton()] if tickets.is_staff(ctx.author) else []
        if not s["count"]:
            view = ui.panel("vouches", f"{target.mention} has no vouches yet.", buttons=buttons, icon_name="star")
            return await ctx.send(view=view, allowed_mentions=discord.AllowedMentions.none())
        lines = [f"vouches; **{s['count']}**", f"average; {stars_text(round(s['average']))} ({s['average']}/5)", ""]
        for v in s["recent"]:
            line = f"{stars_text(v['stars'])} {from_label(v)}"
            if v.get("amount"):
                line += f" // ${float(v['amount']):,.2f}"
            if v["text"]:
                line += f" // {v['text']}"
            line += f" // <t:{int(v['at'])}:R>"
            lines.append(line)
        view = ui.panel(f"vouches // {target.display_name}", "\n".join(lines), buttons=buttons, icon_name="star")
        await ctx.send(view=view, allowed_mentions=discord.AllowedMentions.none())
