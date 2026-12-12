import copy
import random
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
    "default_duration_hours": 24,
    "default_min_increment": 1.0,
    "pay_window_hours": 24,
    "channel": 0,
}


def cfg(guild_id: int) -> dict:
    c = m.store.guild(guild_id).setdefault("auctions_cfg", {})
    for k, v in DEFAULTS.items():
        c.setdefault(k, copy.deepcopy(v))
    return c


def auctions(guild_id: int) -> list:
    return m.store.guild(guild_id).setdefault("auctions", [])


def auction_of(guild_id: int, aid: str):
    return next((a for a in auctions(guild_id) if str(a.get("id")) == str(aid)), None)


def _new_id(existing) -> str:
    while True:
        aid = "".join(random.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(6))
        if aid not in existing:
            return aid


def current_price(a: dict) -> float:
    if a.get("bids"):
        return float(max(b["amount"] for b in a["bids"]))
    return float(a.get("start_price") or 0)


def top_bid(a: dict):
    if not a.get("bids"):
        return None
    return max(a["bids"], key=lambda b: b["amount"])


def auction_view(guild, a: dict) -> discord.ui.LayoutView:
    top = top_bid(a)
    rows = [("item", f"**{a['name']}**"), ("rap", f"**{int(a.get('rap') or 0):,}**"),
            ("starting price", shop.money(a["start_price"])),
            ("current bid", f"**{shop.money(current_price(a))}**" + (f" // <@{top['user']}>" if top else "")),
            ("minimum increment", shop.money(a.get("min_inc") or 0)),
            ("ends", f"<t:{int(a['ends_at'])}:R>")]
    if a.get("status") != "live":
        rows.append(("status", a["status"]))
    body = f"{len(a.get('bids') or [])} bid{'s' if len(a.get('bids') or []) != 1 else ''} so far"
    v = ui.panel("auction", body, rows=rows, kind="ok" if a.get("status") == "live" else "info")
    if a.get("status") == "live":
        v.add_item(discord.ui.ActionRow(BidButton(a["id"])))
    return v


async def refresh_message(guild, a: dict):
    ch = guild.get_channel(a["channel"])
    if ch is None or not a.get("message"):
        return
    try:
        await ch.get_partial_message(a["message"]).edit(view=auction_view(guild, a))
    except discord.HTTPException:
        pass


class BidButton(discord.ui.DynamicItem[discord.ui.Button], template=r"au:bid:(?P<aid>[a-z0-9]{6})"):
    def __init__(self, aid: str = ""):
        super().__init__(discord.ui.Button(label="place a bid", style=discord.ButtonStyle.primary,
                                           custom_id=f"au:bid:{aid}"))
        self.aid = aid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["aid"])

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.send_modal(BidModal(self.aid))


class BidModal(discord.ui.Modal, title="place a bid"):
    amount = discord.ui.TextInput(label="your bid (usd)", placeholder="e.g. 45", min_length=1, max_length=12)

    def __init__(self, aid: str):
        super().__init__()
        self.aid = aid

    async def on_submit(self, interaction: discord.Interaction):
        await place_bid(interaction, self.aid, str(self.amount.value))


async def place_bid(interaction: discord.Interaction, aid: str, raw: str):
    guild = interaction.guild
    a = auction_of(guild.id, aid)
    if a is None or a.get("status") != "live":
        return await interaction.response.send_message(
            view=ui.panel("auction", "that auction isn't live anymore.", kind="err"), ephemeral=True)
    try:
        amount = round(float(str(raw).replace("$", "").replace(",", "").strip()), 2)
    except ValueError:
        return await interaction.response.send_message(
            view=ui.panel("auction", "that bid doesn't work. use a number.", kind="err"), ephemeral=True)
    need = round(current_price(a) + float(a.get("min_inc") or 0), 2)
    if a.get("bids") and amount < need:
        return await interaction.response.send_message(
            view=ui.panel("auction", f"the next bid has to be at least {shop.money(need)}.", kind="err"), ephemeral=True)
    if not a.get("bids") and amount < float(a.get("start_price") or 0):
        return await interaction.response.send_message(
            view=ui.panel("auction", f"bids start at {shop.money(a['start_price'])}.", kind="err"), ephemeral=True)
    if amount <= 0:
        return await interaction.response.send_message(
            view=ui.panel("auction", "the bid has to be more than $0.", kind="err"), ephemeral=True)
    prev = top_bid(a)
    a.setdefault("bids", []).append({"user": interaction.user.id, "amount": amount, "at": time.time()})
    m.store.save()
    await refresh_message(guild, a)
    if prev is not None and prev["user"] != interaction.user.id:
        user = guild.get_member(prev["user"]) or m.bot.get_user(prev["user"])
        if user is not None:
            try:
                await user.send(view=ui.panel("you've been outbid",
                                              f"someone bid **{shop.money(amount)}** on **{a['name']}**. "
                                              f"the next bid is **{shop.money(round(amount + float(a.get('min_inc') or 0), 2))}**.",
                                              footer=f"auction ends <t:{int(a['ends_at'])}:f>"))
            except discord.HTTPException:
                pass
    await interaction.response.send_message(
        view=ui.panel("bid placed", f"you bid **{shop.money(amount)}** on **{a['name']}**.", kind="ok"), ephemeral=True)


class ClaimButton(discord.ui.DynamicItem[discord.ui.Button], template=r"au:claim:(?P<aid>[a-z0-9]{6})"):
    def __init__(self, aid: str = ""):
        super().__init__(discord.ui.Button(label="claim it", style=discord.ButtonStyle.success,
                                           custom_id=f"au:claim:{aid}"))
        self.aid = aid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["aid"])

    async def callback(self, interaction: discord.Interaction):
        a = auction_of(interaction.guild.id, self.aid)
        if a is None or a.get("status") != "ended":
            return await interaction.response.send_message("that auction is gone.", ephemeral=True)
        if interaction.user.id not in (a.get("offered_to") or []):
            return await interaction.response.send_message("that offer isn't for you.", ephemeral=True)
        bid = next((b for b in a.get("bids") or [] if b["user"] == interaction.user.id), None)
        if bid is None:
            return await interaction.response.send_message("there's no bid from you on this auction.", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        ok, problem = await create_winner_order(interaction.guild, a, bid)
        if not ok:
            return await interaction.followup.send(problem, ephemeral=True)
        await interaction.followup.send("your ticket is open. pay in there to finish the deal.", ephemeral=True)


async def create_winner_order(guild, a: dict, bid: dict):
    l = limiteds.listing_of(guild.id, int(a["asset_id"]))
    if l is None or l.get("status") not in ("available", "auction", "reserved"):
        return False, "that item isn't for sale anymore."
    sc = shop.cfg(guild.id)
    ttype = {"id": "auction", "label": "auction win", "emoji": "", "max_open": 0,
             "category": sc.get("category"), "welcome": sc.get("welcome"), "color": sc.get("color")}
    member = guild.get_member(bid["user"])
    if member is None:
        return False, "the winner left the server."
    problem = tickets.can_open(member, ttype)
    if problem:
        return False, problem
    oid = "".join(random.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(6))
    mins = max(1, int(limiteds.cfg(guild.id).get("reserve_minutes") or 30))
    l["status"] = "reserved"
    l["reserved_by"] = bid["user"]
    l["reserved_order"] = oid
    l["reserved_until"] = time.time() + mins * 60
    o = {"id": oid, "kind": "auction", "asset_id": int(a["asset_id"]), "name": a["name"],
         "rap": int(a.get("rap") or 0), "price": float(bid["amount"]), "user": bid["user"],
         "channel": 0, "status": "pending", "created": time.time(), "method": None, "message": None,
         "auction": a["id"]}
    limiteds.orders(guild.id)[oid] = o
    m.store.save()
    channel, problem = await tickets.create_ticket(
        member, reason=f"auction win // {a['name']} // {shop.money(bid['amount'])}", ttype=ttype,
        answers=[("item", a["name"]), ("winning bid", shop.money(bid["amount"]))])
    if problem:
        limiteds._release(guild.id, o)
        o["status"] = "cancelled"
        m.store.save()
        return False, problem
    o["channel"] = channel.id
    t = tickets.ticket_of(channel)
    if t is not None:
        t["limited_order"] = oid
    a["winner"] = bid["user"]
    a["winner_order"] = oid
    a["pay_until"] = time.time() + float(cfg(guild.id).get("pay_window_hours") or 24) * 3600
    m.store.save()
    try:
        msg = await channel.send(view=limiteds.order_view(guild, o))
        o["message"] = msg.id
        m.store.save()
    except discord.HTTPException:
        pass
    await limiteds.refresh_stock(guild)
    await limiteds.refresh_panel(guild)
    return True, None


async def _offer_next(guild, a: dict):
    tried = set(a.get("offered_to") or [])
    left = [b for b in sorted(a.get("bids") or [], key=lambda b: -b["amount"])
            if b["user"] != a.get("winner") and b["user"] not in tried]
    if not left:
        l = limiteds.listing_of(guild.id, int(a["asset_id"]))
        if l is not None and l.get("status") in ("reserved", "auction"):
            l["status"] = "available"
            l["reserved_by"] = None
            l["reserved_order"] = None
            l["reserved_until"] = 0
            m.store.save()
            await limiteds.refresh_stock(guild)
            await limiteds.refresh_panel(guild)
        return False
    nxt = left[0]
    a.setdefault("offered_to", []).append(nxt["user"])
    a["winner"] = nxt["user"]
    a["pay_until"] = time.time() + float(cfg(guild.id).get("pay_window_hours") or 24) * 3600
    m.store.save()
    user = guild.get_member(nxt["user"]) or m.bot.get_user(nxt["user"])
    if user is not None:
        v = ui.panel("auction // second chance",
                     f"the winner of **{a['name']}** didn't pay, so it's yours for your bid of "
                     f"**{shop.money(nxt['amount'])}** if you want it.\n\npress claim it within "
                     f"{float(cfg(guild.id).get('pay_window_hours') or 24):g} hours and a ticket opens for you.",
                     kind="warn")
        v.add_item(discord.ui.ActionRow(ClaimButton(a["id"])))
        try:
            await user.send(view=v)
        except discord.HTTPException:
            pass
    return True


async def end_auction(guild, a: dict):
    a["status"] = "ended"
    m.store.save()
    await refresh_message(guild, a)
    top = top_bid(a)
    if top is None:
        l = limiteds.listing_of(guild.id, int(a["asset_id"]))
        if l is not None and l.get("status") == "auction":
            l["status"] = "available"
            m.store.save()
            await limiteds.refresh_stock(guild)
            await limiteds.refresh_panel(guild)
        return
    ok, problem = await create_winner_order(guild, a, top)
    if not ok:
        print(f"Auctions: winner order for {a['id']} failed: {problem}")
        await _offer_next(guild, a)


async def check_once():
    now = time.time()
    for gid, g in list(m.store.data.get("guilds", {}).items()):
        aucs = (g.get("auctions") or [])
        if not aucs:
            continue
        guild = m.bot.get_guild(int(gid))
        if guild is None:
            continue
        if not cfg(int(gid)).get("enabled", True):
            continue
        changed = False
        for a in list(aucs):
            if a.get("status") == "live" and now >= float(a.get("ends_at") or 0):
                try:
                    await end_auction(guild, a)
                except Exception as ex:
                    print(f"Auctions: ending {a.get('id')} failed: {ex!r}")
                changed = True
            elif a.get("status") == "ended" and a.get("winner_order") and a.get("pay_until") \
                    and now >= float(a["pay_until"]):
                o = limiteds.orders(int(gid)).get(a["winner_order"])
                if o is not None and o.get("status") == "pending":
                    o["status"] = "cancelled"
                    limiteds._release(int(gid), o)
                    m.store.save()
                    try:
                        import crypto
                        await crypto.cancel_for_order(limited_order=o["id"])
                    except Exception:
                        pass
                    a["winner_order"] = None
                    a["pay_until"] = 0
                    try:
                        await _offer_next(guild, a)
                    except Exception as ex:
                        print(f"Auctions: offering next bidder for {a.get('id')} failed: {ex!r}")
                    changed = True
        if changed:
            m.store.save()


def panel_data(guild_id: int) -> dict:
    c = cfg(guild_id)
    return {"enabled": bool(c.get("enabled", True)), "default_duration_hours": c.get("default_duration_hours"),
            "default_min_increment": c.get("default_min_increment"),
            "pay_window_hours": c.get("pay_window_hours"), "channel": c.get("channel") or 0,
            "auctions": [{"id": a["id"], "asset_id": int(a["asset_id"]), "name": a["name"],
                          "rap": int(a.get("rap") or 0), "start_price": a["start_price"],
                          "min_inc": a.get("min_inc"), "current": current_price(a),
                          "bids": len(a.get("bids") or []), "ends_at": a["ends_at"],
                          "status": a.get("status"), "winner": a.get("winner"),
                          "channel": a.get("channel")} for a in auctions(guild_id)]}


class Auctions(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        if not self.auction_loop.is_running():
            self.auction_loop.start()

    def cog_unload(self):
        self.auction_loop.cancel()

    @tasks.loop(minutes=1)
    async def auction_loop(self):
        try:
            await check_once()
        except Exception as ex:
            print(f"Auctions: check failed: {ex!r}")

    @auction_loop.before_loop
    async def _wait(self):
        await m.bot.wait_until_ready()

    @commands.command(name="auction")
    @commands.guild_only()
    async def auction_cmd(self, ctx, action: str = "", *, rest: str = ""):
        import owners
        action = (action or "").lower()
        if action == "start":
            if not owners.is_guild_staff(ctx.author):
                return await m.err(ctx, "only staff can start auctions.", title="auctions")
            parts = (rest or "").split()
            if len(parts) < 2:
                return await m.err(ctx, "give an item id or link and a starting price.",
                                   title="auctions", usage=f"{m.PREFIX}auction start <item id> <start price> [increment] [hours]")
            asset_id = limiteds.parse_asset(parts[0]) if hasattr(limiteds, "parse_asset") else None
            if asset_id is None:
                import re as _re
                mt = _re.search(r"(\d{3,})", parts[0])
                asset_id = int(mt.group(1)) if mt else None
            if asset_id is None:
                return await m.err(ctx, "that item id doesn't work.", title="auctions")
            try:
                start_price = round(float(parts[1].replace("$", "").replace(",", "")), 2)
                inc = round(float(parts[2].replace("$", "").replace(",", "")), 2) if len(parts) > 2 else None
                hours = float(parts[3]) if len(parts) > 3 else None
            except ValueError:
                return await m.err(ctx, "the prices have to be numbers.", title="auctions")
            if start_price <= 0:
                return await m.err(ctx, "the starting price has to be more than $0.", title="auctions")
            c = cfg(ctx.guild.id)
            if inc is None:
                inc = float(c.get("default_min_increment") or 1)
            if hours is None:
                hours = float(c.get("default_duration_hours") or 24)
            if inc <= 0 or hours <= 0 or hours > 720:
                return await m.err(ctx, "increment and duration have to be more than 0 (max 720 hours).", title="auctions")
            l = limiteds.listing_of(ctx.guild.id, asset_id)
            if l is None or l.get("status") != "available":
                return await m.err(ctx, "that item isn't listed as available right now.", title="auctions")
            channel = ctx.guild.get_channel(c.get("channel") or 0) or ctx.channel
            a = {"id": _new_id({x["id"] for x in auctions(ctx.guild.id)}), "asset_id": asset_id,
                 "name": l["name"], "rap": int(l.get("rap") or 0), "start_price": start_price,
                 "min_inc": inc, "ends_at": time.time() + hours * 3600, "channel": channel.id,
                 "message": 0, "bids": [], "status": "live", "winner": None, "winner_order": None,
                 "pay_until": 0, "offered_to": []}
            l["status"] = "auction"
            auctions(ctx.guild.id).append(a)
            m.store.save()
            try:
                msg = await channel.send(view=auction_view(ctx.guild, a))
                a["message"] = msg.id
                m.store.save()
            except discord.HTTPException as e:
                return await m.err(ctx, f"couldn't post the auction: {e.text or e}", title="auctions")
            await limiteds.refresh_stock(ctx.guild)
            await limiteds.refresh_panel(ctx.guild)
            return await m.ok(ctx, f"auction started for **{l['name']}** in {channel.mention}.", title="auctions")
        if action == "end":
            if not owners.is_guild_staff(ctx.author):
                return await m.err(ctx, "only staff can end auctions.", title="auctions")
            a = auction_of(ctx.guild.id, (rest or "").strip())
            if a is None or a.get("status") != "live":
                return await m.err(ctx, "no live auction with that id.", title="auctions")
            await end_auction(ctx.guild, a)
            return await m.ok(ctx, "auction ended.", title="auctions")
        if action == "cancel":
            if not owners.is_guild_staff(ctx.author):
                return await m.err(ctx, "only staff can cancel auctions.", title="auctions")
            a = auction_of(ctx.guild.id, (rest or "").strip())
            if a is None or a.get("status") != "live":
                return await m.err(ctx, "no live auction with that id.", title="auctions")
            a["status"] = "cancelled"
            l = limiteds.listing_of(ctx.guild.id, int(a["asset_id"]))
            if l is not None and l.get("status") == "auction":
                l["status"] = "available"
            m.store.save()
            await refresh_message(ctx.guild, a)
            await limiteds.refresh_stock(ctx.guild)
            await limiteds.refresh_panel(ctx.guild)
            return await m.ok(ctx, "auction cancelled. the item is back for sale.", title="auctions")
        if action in ("list", ""):
            live = [a for a in auctions(ctx.guild.id) if a.get("status") == "live"]
            if not live:
                return await ctx.send(view=ui.panel("auctions", "no live auctions right now."))
            lines = [f"**{a['name']}** // current **{shop.money(current_price(a))}** // ends <t:{int(a['ends_at'])}:R> // `{a['id']}`"
                     for a in live]
            return await ctx.send(view=ui.panel("live auctions", "\n".join(lines)))
        return await m.err(ctx, "use `auction start`, `auction end`, `auction cancel` or `auction list`.",
                           title="auctions", usage=f"{m.PREFIX}auction start <item id> <start price>")
