import random
import re
import time
from datetime import datetime, timezone

import discord
from discord.ext import commands, tasks

import style
import ui

m = None
_dirty_counts = set()


def all_giveaways() -> list:
    return m.store.data.setdefault("giveaways", [])


def find(message_id: int):
    return next((g for g in all_giveaways() if g["id"] == message_id), None)


def find_in(guild_id: int, raw: str):
    try:
        mid = int(str(raw).strip().split("/")[-1])
    except ValueError:
        return None
    g = find(mid)
    return g if g and g["guild"] == guild_id else None


def defaults() -> dict:
    return {"prize": "", "description": "", "winners": 1, "duration": 86400, "color": "#e0569c", "image": "",
            "thumbnail": "", "required_roles": [], "blocked_roles": [], "min_account_days": 0, "min_server_days": 0,
            "min_messages": 0, "bonus_roles": {}, "ping": "", "dm_winners": True, "button_label": "Enter",
            "button_emoji": "🎉", "winner_message": "🎉 Congrats {winners}! You won **{prize}**!",
            "prize_type": "", "coin": "", "amount_usd": 0.0, "robux_amount": 0, "payouts": {},
            "nitro_code": "", "nitro_tried": [], "nitro_delivered": False, "nitro_delivered_to": 0,
            "chosen_winners": []}


def _color(g):
    try:
        return int(str(g.get("color") or "").lstrip("#"), 16)
    except ValueError:
        return m.COLOR


async def crypto_prize_label(g):
    import crypto
    from decimal import Decimal, ROUND_DOWN
    info = crypto.COINS[g["coin"]]
    usd = Decimal(str(g["amount_usd"]))
    try:
        price = await crypto.usd_price(g["coin"])
        amt = (usd / price).quantize(Decimal(1) / (Decimal(10) ** info["shown"]), rounding=ROUND_DOWN)
        s = f"{amt:.{info['shown']}f}".rstrip("0").rstrip(".")
        return f"{info['emoji']} {s} {g['coin'].upper()} (${usd:,.2f})"
    except Exception:
        return f"{info['emoji']} ${usd:,.2f} in {info['name']}"


def payout_state(g) -> str:
    ps = g.get("payouts") or {}
    if g.get("prize_type") == "robux":
        if not ps:
            return ""
        if all(p.get("paid") for p in ps.values()):
            return "paid"
        if any(p.get("username") for p in ps.values()):
            return "awaiting confirmation"
        return "awaiting username"
    if not ps:
        return ""
    if all(p.get("paid") for p in ps.values()):
        return "paid"
    if any(p.get("invoice") for p in ps.values()):
        return "invoiced"
    return "awaiting address"


def requirement_lines(g) -> list:
    lines = []
    if g["required_roles"]:
        lines.append("Must have " + (" or ".join(f"<@&{r}>" for r in g["required_roles"])))
    if g["blocked_roles"]:
        lines.append("Can't have " + ", ".join(f"<@&{r}>" for r in g["blocked_roles"]))
    if g["min_account_days"]:
        lines.append(f"Account at least {g['min_account_days']} day(s) old")
    if g["min_server_days"]:
        lines.append(f"In the server for {g['min_server_days']} day(s)")
    if g["min_messages"]:
        lines.append(f"Sent at least {g['min_messages']:,} messages here")
    return lines


def embed_for(g):
    ended = g.get("ended")
    parts = []
    if g.get("description"):
        parts.append(g["description"])
    if ended:
        parts.append("**Winners:** " + (", ".join(f"<@{w}>" for w in g.get("winner_ids", [])) or "Nobody entered"))
        parts.append(f"Ended <t:{int(g['ends_at'])}:R>")
    else:
        parts.append(f"Ends <t:{int(g['ends_at'])}:R> (<t:{int(g['ends_at'])}:f>)")
    parts.append(f"Hosted by <@{g['host']}>" + (f" · **{g['winners']}** winner{'s' if g['winners'] != 1 else ''}" if not ended else ""))
    reqs = requirement_lines(g)
    if reqs and not ended:
        parts.append("**Requirements**\n" + "\n".join(f"• {r}" for r in reqs))
    if g["bonus_roles"] and not ended:
        parts.append("**Bonus entries**\n" + "\n".join(f"• <@&{r}> +{n}" for r, n in g["bonus_roles"].items()))
    card = ui.panel(f"{'🎁' if not ended else '🏁'} {g['prize']}", "\n\n".join(parts)[:4096],
                    accent=_color(g) if not ended else 0x80848E,
                    thumb=g.get("thumbnail") or None, image=g.get("image") or None,
                    footer=f"{len(g['entrants'])} entr{'y' if len(g['entrants']) == 1 else 'ies'} · " + ("Ended" if ended else "Ends"))
    return GiveawayView(g, card)


def view_for(g):
    return embed_for(g)


def check_entry(g, member: discord.Member):
    roles = {r.id for r in member.roles}
    if g["required_roles"] and not roles & set(g["required_roles"]):
        return "You need " + " or ".join(f"<@&{r}>" for r in g["required_roles"]) + " to enter."
    if g["blocked_roles"] and roles & set(g["blocked_roles"]):
        return "Your roles can't enter this giveaway."
    now = discord.utils.utcnow()
    if g["min_account_days"] and (now - member.created_at).days < g["min_account_days"]:
        return f"Your account must be at least {g['min_account_days']} day(s) old."
    if g["min_server_days"] and member.joined_at and (now - member.joined_at).days < g["min_server_days"]:
        return f"You must be in the server for at least {g['min_server_days']} day(s)."
    if g["min_messages"]:
        import stats
        have = stats.messages_of(member.guild.id, member.id)
        if have < g["min_messages"]:
            return f"You need {g['min_messages']:,} messages here to enter (you have {have:,})."
    return None


class GiveawayView(discord.ui.LayoutView):
    def __init__(self, g=None, card=None):
        super().__init__(timeout=None)
        if card is not None:
            for item in list(card.children):
                card.remove_item(item)
                self.add_item(item)
        self.enter_btn = discord.ui.Button(label="Enter", emoji="🎉", style=discord.ButtonStyle.primary, custom_id="gw:enter")
        if g is not None:
            self.enter_btn.label = f"{g.get('button_label') or 'Enter'} ({len(g['entrants'])})"
            self.enter_btn.emoji = g.get("button_emoji") or None
            self.enter_btn.disabled = bool(g.get("ended"))
        self.enter_btn.callback = self.enter
        self.add_item(discord.ui.ActionRow(self.enter_btn))

    async def enter(self, interaction: discord.Interaction):
        g = find(interaction.message.id)
        if g is None or g.get("ended"):
            return await interaction.response.send_message("This giveaway has ended.", ephemeral=True)
        uid = interaction.user.id
        if uid in g["entrants"]:
            return await interaction.response.send_message("You're already entered. Want to leave?", view=LeaveView(g["id"]), ephemeral=True)
        problem = check_entry(g, interaction.user)
        if problem:
            return await interaction.response.send_message(f"❌ {problem}", ephemeral=True)
        g["entrants"].append(uid)
        m.store.save()
        _dirty_counts.add(g["id"])
        bonus = sum(n for r, n in g["bonus_roles"].items() if int(r) in {x.id for x in interaction.user.roles})
        await interaction.response.send_message(
            f"🎉 You're in! Good luck." + (f" You get **{bonus + 1}** entries thanks to your roles." if bonus else ""), ephemeral=True)


class LeaveView(discord.ui.View):
    def __init__(self, gid: int):
        super().__init__(timeout=60)
        self.gid = gid

    @discord.ui.button(label="Leave giveaway", style=discord.ButtonStyle.danger)
    async def leave(self, interaction: discord.Interaction, button: discord.ui.Button):
        g = find(self.gid)
        if g and interaction.user.id in g["entrants"] and not g.get("ended"):
            g["entrants"].remove(interaction.user.id)
            m.store.save()
            _dirty_counts.add(g["id"])
        await interaction.response.edit_message(content="You left the giveaway.", view=None)


async def start(guild: discord.Guild, channel: discord.TextChannel, host_id: int, options: dict) -> dict:
    g = defaults()
    g.update({k: v for k, v in options.items() if k in g})
    g["winners"] = max(1, min(int(g["winners"]), 50))
    if g.get("prize_type") == "nitro":
        g["winners"] = 1
    g["chosen_winners"] = clean_chosen(g.get("chosen_winners"), guild)[:g["winners"]]
    g.update({"guild": guild.id, "channel": channel.id, "host": host_id, "entrants": [], "ended": False,
              "winner_ids": [], "ends_at": time.time() + max(10, int(g["duration"]))})
    if g.get("prize_type") == "crypto" and g.get("coin"):
        g["prize"] = await crypto_prize_label(g)
    elif g.get("prize_type") == "robux":
        g["prize"] = f"{int(g.get('robux_amount') or 0):,} robux"
    elif g.get("prize_type") == "nitro":
        g["prize"] = "discord nitro"
    ping = g.get("ping")
    content = "@everyone" if ping == "everyone" else "@here" if ping == "here" else f"<@&{ping}>" if ping else None
    g["id"] = 0
    view = embed_for(g)
    if content:
        view = ui.lead(view, content)
    msg = await channel.send(view=view,
                             allowed_mentions=discord.AllowedMentions(everyone=True, roles=True))
    g["id"] = msg.id
    all_giveaways().append(g)
    m.store.save()
    print(f"Giveaway started in #{channel} ({guild.name}): {g['prize']}")
    return g


def clean_chosen(raw, guild=None) -> list:
    out = []
    for value in raw or []:
        try:
            uid = int(str(value).strip().strip("<@!>"))
        except (TypeError, ValueError):
            continue
        if uid > 0 and uid not in out and (guild is None or guild.get_member(uid) is not None):
            out.append(uid)
    return out


def pick_winners(g, guild: discord.Guild, count: int, exclude=()) -> list:
    pool = []
    for uid in g["entrants"]:
        if uid in exclude:
            continue
        member = guild.get_member(uid)
        if member is None:
            continue
        roles = {r.id for r in member.roles}
        weight = 1 + sum(int(n) for r, n in g["bonus_roles"].items() if int(r) in roles)
        pool.append([uid, weight])
    winners = []
    while pool and len(winners) < count:
        total = sum(w for _, w in pool)
        pick = random.uniform(0, total)
        for i, (uid, w) in enumerate(pool):
            pick -= w
            if pick <= 0:
                winners.append(uid)
                pool.pop(i)
                break
        else:
            winners.append(pool.pop()[0])
    return winners


async def _get_message(g):
    channel = m.bot.get_channel(g["channel"])
    if channel is None:
        return None, None
    try:
        return channel, await channel.fetch_message(g["id"])
    except discord.HTTPException:
        return channel, None


async def announce(g, channel, winners: list, reroll=False):
    guild = channel.guild
    if winners:
        text = (g.get("winner_message") or "🎉 Congrats {winners}! You won **{prize}**!") \
            .replace("{winners}", ", ".join(f"<@{w}>" for w in winners)).replace("{prize}", g["prize"])
        if reroll:
            text = "🔁 New pick! " + text
    else:
        text = f"Nobody entered (or met the requirements) for **{g['prize']}**, so there's no winner."
    try:
        await channel.send(text, reference=discord.MessageReference(message_id=g["id"], channel_id=channel.id, fail_if_not_exists=False),
                           allowed_mentions=discord.AllowedMentions(users=True))
    except discord.HTTPException:
        pass
    if g.get("dm_winners"):
        for w in winners:
            if g.get("prize_type") == "nitro":
                continue
            member = guild.get_member(w)
            if member:
                await m.try_dm(member, f"🎉 You won **{g['prize']}** in **{guild.name}**! "
                                       f"https://discord.com/channels/{guild.id}/{channel.id}/{g['id']}")


class AddressButton(discord.ui.DynamicItem[discord.ui.Button], template=r"gw:addr:(?P<gid>\d+)"):
    def __init__(self, gid: int):
        super().__init__(discord.ui.Button(label="Submit your address", style=discord.ButtonStyle.primary,
                                           custom_id=f"gw:addr:{gid}"))
        self.gid = gid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["gid"]))

    async def callback(self, interaction: discord.Interaction):
        g = find(self.gid)
        if g is None or g.get("prize_type") != "crypto" or not g.get("ended"):
            return await interaction.response.send_message("That giveaway is gone.", ephemeral=True)
        if interaction.user.id not in g.get("winner_ids", []):
            return await interaction.response.send_message("Only the winner can submit an address for this prize.", ephemeral=True)
        p = (g.get("payouts") or {}).get(str(interaction.user.id)) or {}
        if p.get("invoice"):
            return await interaction.response.send_message("You already submitted an address for this prize.", ephemeral=True)
        await interaction.response.send_modal(AddressModal(self.gid))


class AddressModal(discord.ui.Modal, title="Your payout address"):
    def __init__(self, gid: int):
        super().__init__()
        self.gid = gid
        g = find(gid)
        import crypto
        name = crypto.COINS[g["coin"]]["name"] if g and g.get("coin") in crypto.COINS else "crypto"
        self.address = discord.ui.TextInput(label=f"Your {name} address", style=discord.TextStyle.short,
                                            required=True, max_length=120)
        self.add_item(self.address)

    async def on_submit(self, interaction: discord.Interaction):
        await submit_address(interaction, self.gid, str(self.address))


async def submit_address(interaction: discord.Interaction, gid: int, raw: str):
    g = find(gid)
    if g is None or g.get("prize_type") != "crypto":
        return await interaction.response.send_message("That giveaway is gone.", ephemeral=True)
    uid = interaction.user.id
    if uid not in g.get("winner_ids", []):
        return await interaction.response.send_message("Only the winner can submit an address for this prize.", ephemeral=True)
    import crypto
    addr = (raw or "").strip()
    if not crypto.valid_address(g["coin"], addr):
        return await interaction.response.send_message(
            f"That doesn't look like a {crypto.COINS[g['coin']]['name']} address. Press the button and try again.",
            ephemeral=True)
    payouts = g.setdefault("payouts", {})
    p = payouts.setdefault(str(uid), {"address": "", "invoice": None, "paid": False})
    if p.get("invoice"):
        return await interaction.response.send_message("You already submitted an address for this prize.", ephemeral=True)
    p["address"] = addr
    m.store.save()
    await interaction.response.defer(ephemeral=True)
    guild = m.bot.get_guild(g["guild"])
    channel = m.bot.get_channel(g["channel"])
    order = None
    if guild is not None:
        order = await crypto.create_giveaway_invoice(guild, channel, g["host"], uid, g["coin"],
                                                     g["amount_usd"], addr, g["id"])
    if order is None:
        return await interaction.followup.send(
            "Your address was saved, but the invoice couldn't be created right now. Press the button and try "
            "again in a minute; if it keeps failing, let the host know.", ephemeral=True)
    p["invoice"] = order["id"]
    m.store.save()
    await interaction.followup.send(
        "Got it — the host has been sent the invoice for your prize. You'll get a message here once it's paid.",
        ephemeral=True)


def address_prompt_view(g) -> discord.ui.LayoutView:
    import crypto
    info = crypto.COINS[g["coin"]]
    card = ui.panel(f"{info['emoji']} You won a crypto prize",
                    f"You won **{g['prize']}**.\n\nPress the button below and paste your {info['name']} address. "
                    f"The host gets an invoice for it, and you'll get a message here as soon as it's paid.",
                    accent=_color(g))
    v = discord.ui.LayoutView(timeout=None)
    for item in list(card.children):
        card.remove_item(item)
        v.add_item(item)
    v.add_item(discord.ui.ActionRow(AddressButton(g["id"])))
    return v


async def prompt_address(g, uid: int):
    payouts = g.setdefault("payouts", {})
    payouts.setdefault(str(uid), {"address": "", "invoice": None, "paid": False})
    m.store.save()
    guild = m.bot.get_guild(g["guild"])
    member = guild.get_member(uid) if guild else None
    sent = False
    if member is not None:
        try:
            await member.send(view=address_prompt_view(g))
            sent = True
        except discord.HTTPException:
            sent = False
    if sent:
        return
    channel = m.bot.get_channel(g["channel"])
    if channel is not None:
        try:
            await channel.send(view=ui.lead(address_prompt_view(g), f"<@{uid}>"),
                               allowed_mentions=discord.AllowedMentions(users=True))
        except discord.HTTPException:
            pass


async def prompt_username(g, uid: int):
    payouts = g.setdefault("payouts", {})
    payouts.setdefault(str(uid), {"username": "", "paid": False})
    m.store.save()
    guild = m.bot.get_guild(g["guild"])
    member = guild.get_member(uid) if guild else None
    if member is None:
        return
    channel = None
    try:
        import shop
        import tickets
        sc = shop.cfg(guild.id)
        ttype = {"id": "giveaway", "label": "giveaway claim", "emoji": "🎁",
                 "category": sc.get("category"), "welcome": sc.get("welcome"), "color": sc.get("color")}
        channel, problem = await tickets.create_ticket(
            member, reason=f"robux giveaway win // {int(g.get('robux_amount') or 0):,} robux", ttype=ttype,
            answers=[("prize", f"{int(g.get('robux_amount') or 0):,} robux"), ("giveaway", str(g["id"]))])
        if channel is not None:
            payouts[str(uid)]["ticket"] = channel.id
            m.store.save()
            host = guild.get_member(g["host"])
            if host is not None:
                try:
                    await channel.set_permissions(host, view_channel=True, send_messages=True,
                                                  read_message_history=True, attach_files=True, embed_links=True,
                                                  reason="Giveaway host")
                except discord.HTTPException:
                    pass
    except Exception as ex:
        print(f"Giveaway: claim ticket for {uid} failed: {ex!r}")
        channel = None
    view = username_prompt_view(g)
    if channel is not None:
        try:
            await channel.send(view=view)
        except discord.HTTPException:
            pass
    try:
        await member.send(view=view)
    except discord.HTTPException:
        pass


def username_prompt_view(g) -> discord.ui.LayoutView:
    card = ui.panel("🎁 You won robux",
                    f"You won **{int(g.get('robux_amount') or 0):,} robux**.\n\n"
                    f"Press the button below and type your roblox username. The host sends the robux, "
                    f"then confirms it here.",
                    accent=_color(g))
    v = discord.ui.LayoutView(timeout=None)
    for item in list(card.children):
        card.remove_item(item)
        v.add_item(item)
    v.add_item(discord.ui.ActionRow(UsernameButton(g["id"])))
    return v


class UsernameButton(discord.ui.DynamicItem[discord.ui.Button], template=r"gw:user:(?P<gid>\d+)"):
    def __init__(self, gid: int):
        super().__init__(discord.ui.Button(label="Submit your roblox username", style=discord.ButtonStyle.primary,
                                           custom_id=f"gw:user:{gid}"))
        self.gid = gid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["gid"]))

    async def callback(self, interaction: discord.Interaction):
        g = find(self.gid)
        if g is None or g.get("prize_type") != "robux" or not g.get("ended"):
            return await interaction.response.send_message("That giveaway is gone.", ephemeral=True)
        if interaction.user.id not in g.get("winner_ids", []):
            return await interaction.response.send_message("Only the winner can submit a username for this prize.", ephemeral=True)
        p = (g.get("payouts") or {}).get(str(interaction.user.id)) or {}
        if p.get("paid"):
            return await interaction.response.send_message("Your prize was already sent.", ephemeral=True)
        await interaction.response.send_modal(UsernameModal(self.gid))


class UsernameModal(discord.ui.Modal, title="Your roblox username"):
    username = discord.ui.TextInput(label="Roblox username", style=discord.TextStyle.short,
                                    required=True, max_length=20)

    def __init__(self, gid: int):
        super().__init__()
        self.gid = gid

    async def on_submit(self, interaction: discord.Interaction):
        await submit_username(interaction, self.gid, str(self.username.value))


async def submit_username(interaction: discord.Interaction, gid: int, raw: str):
    g = find(gid)
    if g is None or g.get("prize_type") != "robux":
        return await interaction.response.send_message("That giveaway is gone.", ephemeral=True)
    uid = interaction.user.id
    if uid not in g.get("winner_ids", []):
        return await interaction.response.send_message("Only the winner can submit a username for this prize.", ephemeral=True)
    name = (raw or "").strip().lstrip("@")
    if not name or len(name) > 20:
        return await interaction.response.send_message("That username doesn't look right. Try again.", ephemeral=True)
    p = g.setdefault("payouts", {}).setdefault(str(uid), {"username": "", "paid": False})
    if p.get("paid"):
        return await interaction.response.send_message("Your prize was already sent.", ephemeral=True)
    p["username"] = name
    m.store.save()
    await interaction.response.defer(ephemeral=True)
    guild = m.bot.get_guild(g["guild"])
    host = guild.get_member(g["host"]) if guild else None
    card = ui.panel("robux prize // confirm delivery",
                    f"<@{uid}> won **{int(g.get('robux_amount') or 0):,} robux**.\n\n"
                    f"roblox username; **{name}**\n\nsend the robux to that account, then press confirm below.",
                    accent=_color(g))
    v = discord.ui.LayoutView(timeout=None)
    for item in list(card.children):
        card.remove_item(item)
        v.add_item(item)
    v.add_item(discord.ui.ActionRow(ConfirmButton(g["id"], uid)))
    if host is not None:
        try:
            await host.send(view=v)
        except discord.HTTPException:
            pass
    ch = guild.get_channel(p.get("ticket")) if guild and p.get("ticket") else None
    if ch is not None:
        try:
            await ch.send(view=ui.lead(v, f"<@{g['host']}>"), allowed_mentions=discord.AllowedMentions(users=True))
        except discord.HTTPException:
            pass
    await interaction.followup.send(
        "Got it — the host has your username and will send the robux. You'll get a message here once it's confirmed.",
        ephemeral=True)


class ConfirmButton(discord.ui.DynamicItem[discord.ui.Button], template=r"gw:confirm:(?P<gid>\d+):(?P<uid>\d+)"):
    def __init__(self, gid: int, uid: int):
        super().__init__(discord.ui.Button(label="Confirm robux sent", style=discord.ButtonStyle.success,
                                           custom_id=f"gw:confirm:{gid}:{uid}"))
        self.gid, self.uid = gid, uid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["gid"]), int(match["uid"]))

    async def callback(self, interaction: discord.Interaction):
        g = find(self.gid)
        if g is None or g.get("prize_type") != "robux":
            return await interaction.response.send_message("That giveaway is gone.", ephemeral=True)
        if interaction.user.id != g.get("host"):
            return await interaction.response.send_message("Only the host can confirm this delivery.", ephemeral=True)
        p = (g.get("payouts") or {}).get(str(self.uid)) or {}
        if p.get("paid"):
            return await interaction.response.send_message("This prize was already confirmed.", ephemeral=True)
        p["paid"] = True
        m.store.save()
        import robuxshop
        guild = m.bot.get_guild(g["guild"])
        if guild is not None:
            rc = robuxshop.cfg(guild.id)
            rc["stock"] = max(0, int(rc.get("stock") or 0) - int(g.get("robux_amount") or 0))
            m.store.save()
            try:
                await robuxshop.refresh_stock(guild)
                await robuxshop.refresh_panel(guild)
            except Exception:
                pass
            member = guild.get_member(self.uid)
            if member is not None:
                try:
                    await member.send(view=ui.panel("✅ Your robux prize was sent",
                                                    f"**{int(g.get('robux_amount') or 0):,} robux** was sent to "
                                                    f"**{p.get('username') or 'your roblox account'}**."))
                except discord.HTTPException:
                    pass
            ch = guild.get_channel(p.get("ticket")) if p.get("ticket") else None
            if ch is not None:
                try:
                    await ch.send(view=ui.panel("robux prize delivered",
                                                f"**{int(g.get('robux_amount') or 0):,} robux** sent to "
                                                f"**{p.get('username') or 'the winner'}**.", kind="ok"))
                except discord.HTTPException:
                    pass
        await interaction.response.send_message(
            view=ui.panel("confirmed", "the winner has been told the robux was sent.", kind="ok"), ephemeral=True)


async def on_invoice_paid(o):
    g = find(o.get("giveaway") or 0)
    if g is None or g["guild"] != o["guild"]:
        return
    hit = None
    for uid, p in (g.get("payouts") or {}).items():
        if p.get("invoice") == o["id"]:
            hit = (uid, p)
            break
    if hit is None or hit[1].get("paid"):
        return
    uid, p = hit
    p["paid"] = True
    m.store.save()
    import crypto
    info = crypto.COINS[o["coin"]]
    body = f"**{crypto.fmt(o['coin'], o.get('got', o['units']))} {o['coin'].upper()}** (${o['usd']}) was sent to `{p.get('address')}`."
    if o.get("txid"):
        body += f"\n[view the transaction]({info['tx'].format(o['txid'])})"
    guild = m.bot.get_guild(g["guild"])
    member = guild.get_member(int(uid)) if guild else None
    if member is not None:
        try:
            await member.send(view=ui.panel("✅ Your giveaway prize has been sent", body, accent=0x57F287))
        except discord.HTTPException:
            pass
    print(f"Giveaway prize paid out: {g['prize']} to {uid} (invoice {o['id']}).")


NITRO_PENDING_TTL = 3600
NITRO_MAX_REROLLS = 10


def nitro_pending() -> dict:
    return m.store.data.setdefault("nitro_pending", {})


def awaiting_code(user_id: int) -> bool:
    return str(user_id) in nitro_pending()


def extract_nitro_code(raw: str):
    text = (raw or "").strip()
    if not text:
        return None
    found = re.search(r"(?:https?://)?(?:www\.)?discord\.(?:gift|com/gifts?)/([A-Za-z0-9]+)", text)
    if found:
        code = found.group(1)
    else:
        parts = text.split()
        if len(parts) != 1:
            return None
        code = parts[0]
    if not re.fullmatch(r"[A-Za-z0-9]{8,32}", code):
        return None
    return code


def nitro_code_request_view(replace=False):
    if replace:
        body = ("a new winner was picked and there is no code left.\n\n"
                "reply to this dm with a replacement nitro code. send the full discord.gift link or just the code. "
                "reply cancel to drop this.")
    else:
        body = ("send the nitro code for your giveaway. send the full discord.gift link or just the code.\n\n"
                "the giveaway will not start until you send it. reply cancel to drop this.")
    return ui.panel("nitro code", body, accent=style.ACCENT)


def nitro_winner_view(g):
    guild = m.bot.get_guild(g["guild"])
    name = guild.name if guild is not None else "the server"
    code = g.get("nitro_code") or ""
    card = ui.panel("you won discord nitro",
                    f"you won **discord nitro** in **{name}**.\n\n"
                    f"your nitro code, one tap to redeem:\nhttps://discord.gift/{code}\n\n"
                    f"redeem it soon, it can only be used once.",
                    accent=style.ACCENT)
    v = discord.ui.LayoutView(timeout=None)
    for item in list(card.children):
        card.remove_item(item)
        v.add_item(item)
    return v


async def send_nitro_dm(g, uid: int) -> bool:
    guild = m.bot.get_guild(g["guild"])
    member = guild.get_member(uid) if guild is not None else None
    if member is None or not g.get("nitro_code"):
        return False
    try:
        await member.send(view=nitro_winner_view(g))
        return True
    except discord.HTTPException:
        return False


async def notify_host_nitro(g, title: str, body: str):
    guild = m.bot.get_guild(g["guild"])
    host = guild.get_member(g["host"]) if guild is not None else None
    if host is None:
        return
    try:
        await host.send(view=ui.panel(title, body, accent=style.ACCENT))
    except discord.HTTPException:
        pass


async def request_replacement_code(g):
    pending = nitro_pending()
    pending[str(g["host"])] = {"kind": "replace", "gid": g["id"], "created": time.time()}
    m.store.save()
    guild = m.bot.get_guild(g["guild"])
    host = guild.get_member(g["host"]) if guild is not None else None
    if host is not None:
        try:
            await host.send(view=nitro_code_request_view(replace=True))
        except discord.HTTPException:
            pass
    current = (g.get("winner_ids") or [])[-1] if g.get("winner_ids") else None
    if current is not None and guild is not None:
        member = guild.get_member(current)
        if member is not None:
            try:
                await member.send(view=ui.panel("you won discord nitro",
                                                "you won the nitro giveaway. the host is sending a replacement code, "
                                                "you will get it here as soon as it arrives.",
                                                accent=style.ACCENT))
            except discord.HTTPException:
                pass


async def deliver_nitro(g) -> bool:
    guild = m.bot.get_guild(g["guild"])
    channel = m.bot.get_channel(g["channel"])
    if not g.get("nitro_code"):
        await request_replacement_code(g)
        return False
    tried = set(g.get("nitro_tried") or [])
    cap = min(NITRO_MAX_REROLLS, max(1, len(g.get("entrants") or [])))
    rerolls = 0
    while True:
        current = (g.get("winner_ids") or [])[-1] if g.get("winner_ids") else None
        if current is None:
            break
        if await send_nitro_dm(g, current):
            g["nitro_delivered"] = True
            g["nitro_delivered_to"] = current
            g["nitro_code"] = ""
            m.store.save()
            return True
        tried.add(current)
        g["nitro_tried"] = sorted(tried)
        m.store.save()
        if rerolls >= cap:
            break
        nxt = pick_winners(g, guild, 1, exclude=set(g.get("winner_ids", [])) | tried) if guild is not None else []
        if not nxt:
            break
        rerolls += 1
        g["winner_ids"] = list(g.get("winner_ids", [])) + nxt
        m.store.save()
        if channel is not None:
            await announce(g, channel, nxt, reroll=True)
    g["nitro_code"] = ""
    m.store.save()
    await notify_host_nitro(g, "nitro prize not delivered",
                            "nobody who entered could receive a dm, so the code was not delivered. "
                            "you still have the code, you can send it yourself or start a new giveaway.")
    return False


async def collect_nitro_code(message: discord.Message) -> bool:
    pending = nitro_pending()
    req = pending.get(str(message.author.id))
    if req is None:
        return False
    content = (message.content or "").strip()
    if content.lower() == "cancel":
        pending.pop(str(message.author.id), None)
        m.store.save()
        try:
            await message.author.send(view=ui.panel("cancelled", "dropped the nitro code request.", accent=style.ACCENT))
        except discord.HTTPException:
            pass
        return True
    code = extract_nitro_code(content)
    if code is None:
        try:
            await message.author.send(view=ui.panel("that code doesn't look right",
                                                    "send the full discord.gift link or just the code, like "
                                                    "https://discord.gift/abc123. reply cancel to drop this.",
                                                    accent=style.ACCENT))
        except discord.HTTPException:
            pass
        return True
    pending.pop(str(message.author.id), None)
    m.store.save()
    if req.get("kind") == "replace":
        g = find(req.get("gid") or 0)
        if g is None:
            return True
        g["nitro_code"] = code
        m.store.save()
        delivered = await deliver_nitro(g)
        try:
            await message.author.send(view=ui.panel(
                "code saved",
                "got it, the replacement code was sent to the winner." if delivered else
                "got it, but the winner could not receive a dm, so a new winner was picked.",
                accent=style.ACCENT))
        except discord.HTTPException:
            pass
        return True
    guild = m.bot.get_guild(req.get("guild"))
    channel = m.bot.get_channel(req.get("channel"))
    if guild is None or channel is None:
        return True
    opts = dict(req.get("options") or {})
    opts["nitro_code"] = code
    g = await start(guild, channel, req.get("host"), opts)
    try:
        await message.author.send(view=ui.panel(
            "giveaway live",
            f"got it, your nitro giveaway is live: https://discord.com/channels/{guild.id}/{channel.id}/{g['id']}",
            accent=style.ACCENT))
    except discord.HTTPException:
        pass
    return True


async def end(g, early=False):
    if g.get("ended"):
        return g.get("winner_ids", [])
    channel, msg = await _get_message(g)
    g["ended"] = True
    g["ends_at"] = time.time() if early else g["ends_at"]
    winners = clean_chosen(g.get("chosen_winners"), channel.guild)[:g["winners"]] if channel else []
    if channel and len(winners) < g["winners"]:
        winners += pick_winners(g, channel.guild, g["winners"] - len(winners), exclude=set(winners))
    g["winner_ids"] = winners
    m.store.save()
    if msg:
        try:
            await msg.edit(view=embed_for(g))
        except discord.HTTPException:
            pass
    if channel:
        await announce(g, channel, winners)
    if g.get("prize_type") == "crypto":
        for w in winners:
            await prompt_address(g, w)
    if g.get("prize_type") == "robux":
        for w in winners:
            await prompt_username(g, w)
    if g.get("prize_type") == "nitro":
        if winners:
            await deliver_nitro(g)
        else:
            g["nitro_code"] = ""
            m.store.save()
            await notify_host_nitro(g, "nitro giveaway ended",
                                    "nobody entered, so the code was not delivered.")
    print(f"Giveaway ended: {g['prize']} → {winners}")
    return winners


async def reroll(g, count: int = 1):
    channel, msg = await _get_message(g)
    if channel is None:
        return []
    if g.get("prize_type") == "nitro":
        count = 1
    winners = pick_winners(g, channel.guild, max(1, min(count, 50)), exclude=set(g.get("winner_ids", [])))
    g["winner_ids"] = list(g.get("winner_ids", [])) + winners
    m.store.save()
    if msg:
        try:
            await msg.edit(view=embed_for(g))
        except discord.HTTPException:
            pass
    await announce(g, channel, winners, reroll=True)
    if g.get("prize_type") == "crypto":
        for w in winners:
            await prompt_address(g, w)
    if g.get("prize_type") == "robux":
        for w in winners:
            await prompt_username(g, w)
    if g.get("prize_type") == "nitro" and winners:
        await deliver_nitro(g)
    return winners


async def choose(g, raw_ids, guild):
    ids = clean_chosen(raw_ids, guild)
    if not g.get("ended"):
        g["chosen_winners"] = ids[:g["winners"]]
        m.store.save()
        return g["chosen_winners"]
    fresh = [uid for uid in ids if uid not in g.get("winner_ids", [])]
    if not fresh:
        return []
    channel, msg = await _get_message(g)
    g["chosen_winners"] = clean_chosen(list(g.get("chosen_winners") or []) + fresh, guild)
    g["winner_ids"] = list(g.get("winner_ids", [])) + fresh
    m.store.save()
    if msg:
        try:
            await msg.edit(view=embed_for(g))
        except discord.HTTPException:
            pass
    if channel:
        await announce(g, channel, fresh, reroll=True)
    if g.get("prize_type") == "crypto":
        for w in fresh:
            await prompt_address(g, w)
    if g.get("prize_type") == "robux":
        for w in fresh:
            await prompt_username(g, w)
    if g.get("prize_type") == "nitro":
        await deliver_nitro(g)
    return fresh


async def cancel(g):
    channel, msg = await _get_message(g)
    if msg:
        try:
            await msg.delete()
        except discord.HTTPException:
            pass
    all_giveaways().remove(g)
    m.store.save()


def cleanup():
    cutoff = time.time() - 30 * 86400
    before = len(all_giveaways())
    m.store.data["giveaways"] = [g for g in all_giveaways() if not (g.get("ended") and g["ends_at"] < cutoff)]
    if len(m.store.data["giveaways"]) != before:
        m.store.save()
    pending = m.store.data.get("nitro_pending") or {}
    stale = [k for k, v in pending.items() if time.time() - float(v.get("created") or 0) > NITRO_PENDING_TTL]
    for k in stale:
        pending.pop(k, None)
    if stale:
        m.store.save()


class Giveaways(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        self.ticker.start()

    def cog_unload(self):
        self.ticker.cancel()

    @commands.Cog.listener("on_message")
    async def nitro_code_watch(self, message: discord.Message):
        if message.guild is not None or message.author.bot:
            return
        await collect_nitro_code(message)

    @tasks.loop(seconds=10)
    async def ticker(self):
        if not m.bot.is_ready():
            return
        now = time.time()
        for g in list(all_giveaways()):
            if not g.get("ended") and g["ends_at"] <= now:
                try:
                    await end(g)
                except Exception as e:
                    print(f"Couldn't end giveaway {g.get('prize')}: {e}")
        for gid in list(_dirty_counts):
            _dirty_counts.discard(gid)
            g = find(gid)
            if g and not g.get("ended"):
                _, msg = await _get_message(g)
                if msg:
                    try:
                        await msg.edit(view=embed_for(g))
                    except discord.HTTPException:
                        pass
        cleanup()

    @commands.command(name="gstart", aliases=["giveaway"])
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def gstart(self, ctx, duration: str, winners: str, *, prize: str):
        import modtools
        secs = modtools.parse_duration(duration)
        try:
            count = int(winners.lower().rstrip("w"))
        except ValueError:
            return await m.err(ctx, f"Use `{m.PREFIX}gstart <duration> <winners> <prize>`, like `{m.PREFIX}gstart 1d 1 Nitro`.")
        try:
            await ctx.message.delete()
        except discord.HTTPException:
            pass
        opts = {"prize": prize[:200], "duration": secs, "winners": count}
        if prize.strip().lower().startswith("crypto:"):
            bits = prize.strip().lower().split(":")
            coin = bits[1] if len(bits) > 1 else ""
            amt = None
            if len(bits) > 2:
                try:
                    amt = float(bits[2].replace("$", "").replace(",", ""))
                except ValueError:
                    amt = None
            import crypto
            if coin not in crypto.COINS or not amt or amt <= 0:
                return await m.err(ctx, f"For a crypto prize use `crypto:<coin>:<usd>`, like "
                                        f"`{m.PREFIX}gstart 1d 1 crypto:ltc:50` (coins: btc, ltc, eth, sol).")
            opts.update({"prize": "", "prize_type": "crypto", "coin": coin, "amount_usd": amt})
        elif prize.strip().lower().startswith("robux:"):
            bits = prize.strip().lower().split(":")
            try:
                amt = int(float(bits[1].replace(",", ""))) if len(bits) > 1 else 0
            except ValueError:
                amt = 0
            import robuxshop
            if not amt or amt <= 0:
                return await m.err(ctx, f"For a robux prize use `robux:<amount>`, like "
                                        f"`{m.PREFIX}gstart 1d 1 robux:5000`.")
            if int(robuxshop.cfg(ctx.guild.id).get("stock") or 0) < amt:
                return await m.err(ctx, f"There are only {int(robuxshop.cfg(ctx.guild.id).get('stock') or 0):,} robux in stock.")
            opts.update({"prize": "", "prize_type": "robux", "robux_amount": amt})
        elif prize.strip().lower().startswith("nitro"):
            opts.update({"prize": "", "prize_type": "nitro", "winners": 1})
            pending = nitro_pending()
            pending[str(ctx.author.id)] = {"kind": "start", "guild": ctx.guild.id, "channel": ctx.channel.id,
                                           "host": ctx.author.id, "options": opts, "created": time.time()}
            m.store.save()
            try:
                await ctx.author.send(view=nitro_code_request_view())
            except discord.HTTPException:
                pending.pop(str(ctx.author.id), None)
                m.store.save()
                return await m.err(ctx, "i couldn't dm you. turn your dms on and try again, i need the nitro code to start the giveaway.")
            return await m.safe_send(ctx.channel, view=ui.panel(
                "nitro giveaway",
                "check your dms and send the nitro code. the giveaway starts as soon as you send it.",
                accent=style.ACCENT))
        await start(ctx.guild, ctx.channel, ctx.author.id, opts)

    @commands.command(name="gend")
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def gend(self, ctx, message_id: str):
        g = find_in(ctx.guild.id, message_id)
        if g is None:
            return await m.err(ctx, "Couldn't find that giveaway. Use the giveaway message's ID or link.")
        if g.get("ended"):
            return await m.err(ctx, f"That giveaway already ended. Use `{m.PREFIX}greroll` to pick someone new.")
        await end(g, early=True)

    @commands.command(name="gpick", aliases=["gchoose", "gwinner"])
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def gpick(self, ctx, message_id: str, *, who: str = ""):
        g = find_in(ctx.guild.id, message_id)
        if g is None:
            return await m.err(ctx, "couldn't find that giveaway. use the giveaway message's id or link.")
        if who.strip().lower() in ("none", "random", "clear", "off"):
            if g.get("ended"):
                return await m.err(ctx, "that giveaway already ended.")
            g["chosen_winners"] = []
            m.store.save()
            return await m.ok(ctx, "winner is random again.", title="giveaway")
        ids = [member.id for member in ctx.message.mentions]
        ids += [int(x) for x in re.findall(r"\b\d{15,22}\b", who)]
        ids = clean_chosen(ids, ctx.guild)
        if not ids:
            return await m.err(ctx, f"use `{m.PREFIX}gpick <id> @user` to choose the winner, or `{m.PREFIX}gpick <id> random` to clear it.")
        if not g.get("ended") and len(ids) > g["winners"]:
            return await m.err(ctx, f"this giveaway has {g['winners']} winner{'s' if g['winners'] != 1 else ''}, pick that many or fewer.")
        picked = await choose(g, ids, ctx.guild)
        if not picked:
            return await m.err(ctx, "they already won this giveaway.")
        names = ", ".join(f"<@{uid}>" for uid in picked)
        if g.get("ended"):
            return await m.ok(ctx, f"{names} won **{g['prize']}**.", title="giveaway")
        return await m.ok(ctx, f"{names} will win **{g['prize']}** when it ends.", title="giveaway")

    @commands.command(name="greroll", aliases=["reroll"])
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def greroll(self, ctx, message_id: str, count: int = 1):
        g = find_in(ctx.guild.id, message_id)
        if g is None or not g.get("ended"):
            return await m.err(ctx, "Couldn't find an ended giveaway with that ID or link.")
        if not await reroll(g, count):
            await m.err(ctx, "There's nobody left to pick.")

    @commands.command(name="glist", aliases=["giveaways"])
    @commands.guild_only()
    async def glist(self, ctx):
        active = [g for g in all_giveaways() if g["guild"] == ctx.guild.id and not g.get("ended")]
        if not active:
            return await m.safe_send(ctx, view=ui.card(None, "No giveaways running right now."))
        lines = [f"**[{g['prize']}](https://discord.com/channels/{g['guild']}/{g['channel']}/{g['id']})** · ends <t:{int(g['ends_at'])}:R> · "
                 f"{len(g['entrants'])} entries" for g in active]
        await m.safe_send(ctx, view=ui.card("🎁 Running giveaways", "\n".join(lines)[:4000]))
