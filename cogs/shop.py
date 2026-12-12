import asyncio
import copy
import random
import re
import time
from urllib.parse import quote

import discord
from discord.ext import commands, tasks

import embeds
import style
import ui

m = None

DEFAULTS = {
    "title": "shop", "description": "pick something below and a private order ticket opens.",
    "color": "#e0569c", "image": "", "placeholder": "pick something to buy…",
    "items": [],
    "subs": [],
    "category": None,
    "customer_role": None,
    "buyer_role": None,
    "tiers": [{"min": 500, "role": None}, {"min": 1000, "role": None}, {"min": 2500, "role": None},
              {"min": 5000, "role": None}, {"min": 10000, "role": None}, {"min": 100000, "role": None}],
    "sales_channel": None,
    "cashapp": "",
    "paypal": "",
    "venmo": "",
    "zelle": "",
    "cashapp_note": "order {order}",
    "methods": ["cashapp", "paypal", "venmo", "zelle", "btc", "ltc", "eth", "sol"],
    "dm_delivery": True,
    "welcome": "hey {user}, thanks for your order! pick how you want to pay below.",
}
COIN_NAMES = {"btc": "Bitcoin", "ltc": "Litecoin", "eth": "Ethereum", "sol": "Solana"}
MANUAL_METHODS = {
    "cashapp": {"label": "cash app", "color": 0x00D632},
    "paypal": {"label": "PayPal", "color": 0x0070E0},
    "venmo": {"label": "Venmo", "color": 0x3D95CE},
    "zelle": {"label": "zelle", "color": 0x6D1ED4},
}


def cfg(guild_id: int) -> dict:
    c = m.store.guild(guild_id).setdefault("shop", {})
    for k, v in DEFAULTS.items():
        c.setdefault(k, copy.deepcopy(v))
    return c


def orders(guild_id: int) -> dict:
    return m.store.guild(guild_id).setdefault("shop_orders", {})


def spend_totals(guild_id: int) -> dict:
    return m.store.guild(guild_id).setdefault("spend", {})


def tier_for(guild_id: int, total: float):
    best = None
    for t in cfg(guild_id)["tiers"]:
        if total >= float(t.get("min") or 0) and (best is None or float(t["min"]) > float(best["min"])):
            best = t
    return best


def next_tier(guild_id: int, total: float):
    above = [t for t in cfg(guild_id)["tiers"] if float(t.get("min") or 0) > total]
    return min(above, key=lambda t: float(t["min"])) if above else None


async def sync_tier_roles(guild, member, total: float):
    if member is None:
        return
    want = tier_for(guild.id, total)
    want_role = guild.get_role(want["role"]) if want and want.get("role") else None
    for t in cfg(guild.id)["tiers"]:
        role = guild.get_role(t["role"]) if t.get("role") else None
        if role is None or role.managed or role >= guild.me.top_role:
            continue
        try:
            if role == want_role and role not in member.roles:
                await member.add_roles(role, reason="Shop spend tier")
            elif role != want_role and role in member.roles:
                await member.remove_roles(role, reason="Shop spend tier")
        except discord.HTTPException as e:
            print(f"Shop: couldn't sync the tier role {role.name} for {member}: {e}")


async def grant_buyer_role(guild, member):
    if member is None:
        return
    rid = cfg(guild.id).get("buyer_role")
    if not rid:
        return
    try:
        role = guild.get_role(rid)
        if role is None or role.managed or role in member.roles:
            return
        me = getattr(guild, "me", None)
        if me is not None and getattr(me, "top_role", None) is not None and role >= me.top_role:
            return
        await member.add_roles(role, reason="Buyer")
    except Exception as ex:
        print(f"Shop: buyer role for {member} failed: {ex!r}")


async def record_spend(guild, user_id: int, amount: float) -> float:
    totals = spend_totals(guild.id)
    totals[str(user_id)] = round(float(totals.get(str(user_id), 0)) + float(amount), 2)
    m.store.save()
    member = guild.get_member(user_id)
    if member is not None:
        try:
            await grant_buyer_role(guild, member)
        except Exception as ex:
            print(f"Shop: buyer role for {member} failed: {ex!r}")
        try:
            await sync_tier_roles(guild, member, float(totals[str(user_id)]))
        except Exception as ex:
            print(f"Shop: tier roles for {member} failed: {ex!r}")
    try:
        import leveling
        await leveling.award_spend(guild, user_id, amount)
    except Exception as ex:
        print(f"Shop: level xp for {user_id} failed: {ex!r}")
    return float(totals[str(user_id)])


def top_spenders(guild_id: int, limit: int = 25) -> list:
    rows = sorted(spend_totals(guild_id).items(), key=lambda kv: -float(kv[1]))[:limit]
    return [{"user": int(uid), "total": float(total)} for uid, total in rows]


def item_of(guild_id: int, iid: str):
    return next((i for i in cfg(guild_id)["items"] if i.get("id") == iid), None)


def plan_of(guild_id: int, pid: str):
    return next((p for p in cfg(guild_id)["subs"] if p.get("id") == pid), None)


def active_subs(guild_id: int) -> list:
    return m.store.guild(guild_id).setdefault("shop_subs", [])


def user_subs(guild_id: int, user_id: int) -> list:
    now = time.time()
    return [r for r in active_subs(guild_id) if int(r.get("user") or 0) == int(user_id)
            and float(r.get("expires") or 0) > now]


async def activate_subscription(guild, user_id: int, plan: dict, channel=None) -> float:
    days = max(1, int(plan.get("days") or 1))
    rid = plan.get("role")
    now = time.time()
    recs = active_subs(guild.id)
    rec = next((r for r in recs if int(r.get("user") or 0) == int(user_id) and r.get("role") == rid), None)
    base = max(now, float(rec.get("expires") or 0)) if rec else now
    expires = base + days * 86400
    if rec is None:
        rec = {"user": int(user_id), "role": rid, "plan": plan.get("id"), "name": plan.get("name") or "subscription"}
        recs.append(rec)
    rec.update(plan=plan.get("id"), name=plan.get("name") or rec.get("name") or "subscription", expires=expires)
    m.store.save()
    member = guild.get_member(int(user_id))
    role = guild.get_role(rid) if rid else None
    if role is not None and member is not None:
        me = getattr(guild, "me", None)
        if not role.managed and not (me is not None and getattr(me, "top_role", None) is not None and role >= me.top_role):
            try:
                if role not in member.roles:
                    await member.add_roles(role, reason="Shop subscription")
            except discord.HTTPException as ex:
                print(f"Shop: subscription role for {member} failed: {ex}")
            else:
                try:
                    import proxy
                    await proxy.on_seller_role_granted(guild, member, rid, channel=channel)
                except Exception as ex:
                    print(f"Shop: proxy onboarding for {member} failed: {ex!r}")
    return expires


async def expire_subscription(guild, rec: dict):
    role = guild.get_role(rec["role"]) if rec.get("role") else None
    member = guild.get_member(int(rec["user"]))
    if role is not None and member is not None and role in member.roles:
        me = getattr(guild, "me", None)
        if not role.managed and not (me is not None and getattr(me, "top_role", None) is not None and role >= me.top_role):
            try:
                await member.remove_roles(role, reason="Subscription expired")
            except discord.HTTPException as ex:
                print(f"Shop: subscription role removal for {member} failed: {ex}")
    user = member or m.bot.get_user(int(rec["user"]))
    if user is not None:
        try:
            await user.send(view=ui.card("subscription expired",
                                         f"your **{rec.get('name') or 'subscription'}** subscription in **{guild.name}** "
                                         f"has ended, so the role was taken back. buy it again in the shop to renew it."))
        except discord.HTTPException:
            pass


async def check_sub_expiries():
    now = time.time()
    for gid, g in list(m.store.data.get("guilds", {}).items()):
        recs = (g or {}).get("shop_subs") or []
        if not recs:
            continue
        try:
            guild = m.bot.get_guild(int(gid))
        except (TypeError, ValueError):
            guild = None
        if guild is None:
            continue
        changed = False
        for rec in list(recs):
            if float(rec.get("expires") or 0) <= now:
                recs.remove(rec)
                changed = True
                await expire_subscription(guild, rec)
        if changed:
            m.store.save()


def money(v) -> str:
    v = float(v or 0)
    return f"${v:,.0f}" if v == int(v) else f"${v:,.2f}"


def _color(v):
    try:
        return int(str(v or "").lstrip("#"), 16)
    except ValueError:
        return m.COLOR


def _emoji(v):
    v = (v or "").strip()
    if not v:
        return None
    try:
        return discord.PartialEmoji.from_str(v)
    except Exception:
        return None


def cashtag(guild_id: int) -> str:
    tag = (cfg(guild_id).get("cashapp") or "").strip().lstrip("$")
    return re.sub(r"[^A-Za-z0-9_-]", "", tag)


def manual_handle(guild_id: int, mth: str) -> str:
    if mth == "cashapp":
        return cashtag(guild_id)
    raw = (cfg(guild_id).get(mth) or "").strip()
    if mth == "venmo":
        return raw.lstrip("@").strip()
    return raw


def manual_display(guild_id: int, mth: str) -> str:
    h = manual_handle(guild_id, mth)
    if mth == "cashapp":
        return f"${h}"
    if mth == "venmo":
        return f"@{h}"
    return h


def _zelle_kind(h: str) -> str:
    if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", h or ""):
        return "email"
    digits = re.sub(r"\D", "", h or "")
    if 7 <= len(digits) <= 15:
        return "phone"
    return ""


def manual_url(guild_id: int, mth: str, amount=None):
    h = manual_handle(guild_id, mth)
    if not h:
        return None
    if mth == "cashapp":
        return f"https://cash.app/${quote(h)}" + (f"/{float(amount):.2f}" if amount else "")
    if mth == "paypal":
        if "@" in h or " " in h:
            return None
        name = h.rstrip("/").split("/")[-1]
        if not name:
            return None
        return f"https://www.paypal.com/paypalme/{quote(name)}" + (f"/{float(amount):.2f}" if amount else "")
    if mth == "venmo":
        return f"https://venmo.com/u/{quote(h)}" + (f"?txn=pay&amount={float(amount):.2f}" if amount else "?txn=pay")
    if mth == "zelle":
        kind = _zelle_kind(h)
        if kind == "email":
            return f"mailto:{h}"
        if kind == "phone":
            digits = re.sub(r"\D", "", h)
            if len(digits) == 10:
                digits = "1" + digits
            return f"tel:+{digits}"
        return None
    return None


def methods_for(guild_id: int) -> list:
    import crypto
    c = cfg(guild_id)
    addrs = crypto.cfg(guild_id)["addresses"]
    out = []
    for mth in c["methods"]:
        if mth in MANUAL_METHODS and manual_handle(guild_id, mth):
            if mth == "zelle" and not _zelle_kind(manual_handle(guild_id, mth)):
                continue
            out.append(mth)
        elif mth in COIN_NAMES and (addrs.get(mth) or "").strip():
            out.append(mth)
    return out


def _card(title, body="", accent=None, footer=None, extra_view=None) -> discord.ui.LayoutView:
    parts = []
    if title:
        parts.append(discord.ui.TextDisplay(f"### {title}"[:4000]))
    if body:
        if parts:
            parts.append(ui.divider())
        parts.append(discord.ui.TextDisplay(body[:4000]))
    if extra_view is not None:
        items = list(extra_view.children)
        buf = []
        for it in items:
            if isinstance(it, discord.ui.Select) or isinstance(getattr(it, "item", None), discord.ui.Select):
                if buf:
                    parts.append(discord.ui.ActionRow(*buf))
                    buf = []
                parts.append(discord.ui.ActionRow(it))
            else:
                buf.append(it)
                if len(buf) == 5:
                    parts.append(discord.ui.ActionRow(*buf))
                    buf = []
        if buf:
            parts.append(discord.ui.ActionRow(*buf))
    if footer:
        parts.append(discord.ui.TextDisplay("-# " + footer))
    if not parts:
        parts.append(discord.ui.TextDisplay("​"))
    v = discord.ui.LayoutView(timeout=None)
    v.add_item(ui.container(*parts, accent=accent))
    return v


def seller_pass_plans(guild_id: int) -> list:
    try:
        import proxy
        tier_list = proxy.tiers(guild_id)
    except Exception:
        return []
    out = []
    for t in tier_list:
        rid = int(t.get("role") or 0)
        if not rid:
            continue
        plans = [p for p in cfg(guild_id)["subs"] if int(p.get("role") or 0) == rid]
        if plans:
            out.append((t, min(plans, key=lambda p: float(p.get("price") or 0))))
    return out


def seller_pass_plan(guild_id: int):
    plans = seller_pass_plans(guild_id)
    return plans[0][1] if plans else None


def panel_message(guild: discord.Guild) -> dict:
    c = cfg(guild.id)
    pps = seller_pass_plans(guild.id)
    pass_ids = {p.get("id") for _, p in pps}
    lines = []
    for it in c["items"]:
        sold = it.get("stock", -1) == 0
        head = f"{it.get('emoji', '')} **{it['name']}** // {money(it['price'])}".strip()
        if sold:
            head += " // sold out"
        lines.append(head + (f"\n-# {it['description']}" if it.get("description") else ""))
    for p in c["subs"]:
        if p.get("id") in pass_ids:
            continue
        lines.append(f"🔁 **{p['name']}** // {money(p['price'])}\n-# subscription // {int(p['days'])} days")
    try:
        import proxy
        _pass_line = proxy.pass_line
    except Exception:
        _pass_line = None
    for t, pp in pps:
        block = _pass_line(guild.id, t, pp) if _pass_line is not None else \
            f"🔁 **{pp['name']}** // {money(pp['price'])} // {int(pp['days'])} days"
        lines.append(f"**sell ur own items here // {t.get('name') or 'seller'}**\n{block}\n"
                     f"-# seller pass // get the {t.get('name') or 'seller'} role & list ur own robux + limiteds in this server // {int(pp['days'])} days")
    desc = (c["description"] or "").strip()
    body = (desc + "\n\n" if desc else "") + "\n\n".join(lines)
    kids = [discord.ui.TextDisplay(f"### {(c['title'] or 'shop')[:256]}")]
    if body:
        kids.append(ui.divider())
        kids.append(discord.ui.TextDisplay(body[:4096]))
    if str(c.get("image", "")).startswith("http"):
        kids.append(ui.gallery(c["image"]))
    footer = f"{guild.name} // payments: " + " · ".join(
        MANUAL_METHODS[x]["label"] if x in MANUAL_METHODS else x.upper() for x in methods_for(guild.id)) if methods_for(guild.id) else guild.name
    kids.append(discord.ui.TextDisplay("-# " + footer))
    opts = []
    for it in c["items"][:25]:
        if it.get("stock", -1) == 0:
            continue
        opts.append(discord.SelectOption(label=it["name"][:100], value=it["id"], emoji=_emoji(it.get("emoji")),
                                         description=f"{money(it['price'])}" + (f" // {it['description']}" if it.get("description") else "")[:100]))
    for p in c["subs"]:
        if len(opts) >= 25:
            break
        if p.get("id") in pass_ids:
            continue
        opts.append(discord.SelectOption(label=p["name"][:100], value=f"sub:{p['id']}", emoji=_emoji("🔁"),
                                         description=f"{money(p['price'])} // subscription, {int(p['days'])} days"[:100]))
    for t, pp in pps:
        if len(opts) >= 25:
            break
        opts.append(discord.SelectOption(label=f"seller pass // {t.get('name') or 'seller'}"[:100], value=f"sub:{pp['id']}",
                                         emoji=_emoji("🔁"),
                                         description=f"{money(pp['price'])} // {pp['name']}, {int(pp['days'])} days"[:100]))
    if opts and ui.effective_style() == "dropdown":
        kids.append(discord.ui.ActionRow(ShopMenu(opts, (c["placeholder"] or "pick something…")[:150])))
    elif opts:
        btns = [ShopItemButton(o.value, o.label, o.emoji) for o in opts]
        for i in range(0, len(btns), 5):
            kids.append(discord.ui.ActionRow(*btns[i:i + 5]))
    view = discord.ui.LayoutView(timeout=None)
    view.add_item(ui.container(*kids, accent=_color(c["color"])))
    return {"view": view}


class PassButton(discord.ui.DynamicItem[discord.ui.Button], template=r"shop:pass:(?P<pid>[a-z0-9]{1,12})"):
    def __init__(self, pid: str = "", label: str = None):
        super().__init__(discord.ui.Button(label=(label or "buy the seller pass")[:80],
                                           style=discord.ButtonStyle.success,
                                           custom_id=f"shop:pass:{pid}"))
        self.pid = pid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["pid"])

    async def callback(self, interaction: discord.Interaction):
        await start_sub_order(interaction, self.pid)


class ShopMenu(discord.ui.DynamicItem[discord.ui.Select], template=r"shop:menu"):
    def __init__(self, options=None, placeholder=None):
        super().__init__(discord.ui.Select(custom_id="shop:menu", placeholder=placeholder,
                                           options=options or [discord.SelectOption(label="item", value="x")]))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        value = (interaction.data.get("values") or [""])[0]
        if value.startswith("sub:"):
            return await start_sub_order(interaction, value[4:])
        await start_order(interaction, value)


class ShopItemButton(discord.ui.DynamicItem[discord.ui.Button], template=r"shop:buy:(?P<val>[a-z0-9:]{1,24})"):
    def __init__(self, value: str = "", label: str = None, emoji=None):
        super().__init__(discord.ui.Button(label=(label or "buy")[:80], emoji=emoji,
                                           style=discord.ButtonStyle.primary,
                                           custom_id=f"shop:buy:{value}"))
        self.value = value

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["val"])

    async def callback(self, interaction: discord.Interaction):
        if self.value.startswith("sub:"):
            return await start_sub_order(interaction, self.value[4:])
        await start_order(interaction, self.value)


async def start_order(interaction: discord.Interaction, iid: str):
    import tickets
    guild = interaction.guild
    it = item_of(guild.id, iid)
    if it is None:
        return await interaction.response.send_message("That item isn't in the shop anymore.", ephemeral=True)
    if it.get("stock", -1) == 0:
        return await interaction.response.send_message(f"**{it['name']}** is sold out.", ephemeral=True)
    c = cfg(guild.id)
    ttype = {"id": "shop", "label": "order", "emoji": it.get("emoji", ""), "category": c.get("category"),
             "welcome": c.get("welcome"), "color": c.get("color")}
    problem = tickets.can_open(interaction.user, ttype)
    if problem:
        return await interaction.response.send_message(problem, ephemeral=True)
    await interaction.response.defer(ephemeral=True, thinking=True)
    channel, problem = await tickets.create_ticket(
        interaction.user, reason=f"{it['name']} // {money(it['price'])}", ttype=ttype,
        answers=[("item", it["name"]), ("price", money(it["price"]))])
    if problem:
        return await interaction.followup.send(problem, ephemeral=True)
    oid = "".join(random.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(6))
    o = {"id": oid, "item": it["id"], "name": it["name"], "price": float(it["price"]), "user": interaction.user.id,
         "channel": channel.id, "status": "pending", "created": time.time(), "method": None, "message": None}
    orders(guild.id)[oid] = o
    t = tickets.ticket_of(channel)
    if t is not None:
        t["shop_order"] = oid
    m.store.save()
    try:
        msg = await channel.send(view=order_embed(guild, o))
        o["message"] = msg.id
        m.store.save()
    except discord.HTTPException as e:
        print(f"Shop: couldn't post the order card in {channel}: {e}")
        await ui.notify_error(m.bot, f"shop-order-card:{guild.id}:{channel.id}", f"shop order card in #{getattr(channel, 'name', channel.id)}", e)
    await interaction.followup.send(f"✅ Your order ticket is open: {channel.mention}", ephemeral=True)


async def start_sub_order(interaction: discord.Interaction, pid: str):
    import tickets
    guild = interaction.guild
    plan = plan_of(guild.id, pid)
    if plan is None:
        return await interaction.response.send_message("That subscription isn't in the shop anymore.", ephemeral=True)
    role = guild.get_role(plan["role"]) if plan.get("role") else None
    if role is None:
        return await interaction.response.send_message("That subscription's role is gone. Tell staff.", ephemeral=True)
    c = cfg(guild.id)
    ttype = {"id": "shop", "label": "order", "emoji": "🔁", "category": c.get("category"),
             "welcome": c.get("welcome"), "color": c.get("color")}
    problem = tickets.can_open(interaction.user, ttype)
    if problem:
        return await interaction.response.send_message(problem, ephemeral=True)
    await interaction.response.defer(ephemeral=True, thinking=True)
    channel, problem = await tickets.create_ticket(
        interaction.user, reason=f"{plan['name']} // {money(plan['price'])}", ttype=ttype,
        answers=[("plan", plan["name"]), ("price", money(plan["price"])), ("length", f"{int(plan['days'])} days")])
    if problem:
        return await interaction.followup.send(problem, ephemeral=True)
    oid = "".join(random.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(6))
    o = {"id": oid, "kind": "sub", "item": plan["id"], "plan": plan["id"], "name": plan["name"],
         "price": float(plan["price"]), "role": plan["role"], "days": int(plan["days"]),
         "user": interaction.user.id, "channel": channel.id, "status": "pending", "created": time.time(),
         "method": None, "message": None}
    orders(guild.id)[oid] = o
    t = tickets.ticket_of(channel)
    if t is not None:
        t["shop_order"] = oid
    m.store.save()
    try:
        msg = await channel.send(view=order_embed(guild, o))
        o["message"] = msg.id
        m.store.save()
    except discord.HTTPException as e:
        print(f"Shop: couldn't post the order card in {channel}: {e}")
        await ui.notify_error(m.bot, f"shop-sub-order-card:{guild.id}:{channel.id}", f"shop subscription order card in #{getattr(channel, 'name', channel.id)}", e)
    await interaction.followup.send(f"✅ Your order ticket is open: {channel.mention}", ephemeral=True)


async def start_pass_order(interaction: discord.Interaction, pid: str):
    import tickets
    guild = interaction.guild
    plan = plan_of(guild.id, pid)
    if plan is None:
        return await interaction.response.send_message("That seller pass isn't in the shop anymore.", ephemeral=True)
    role = guild.get_role(plan["role"]) if plan.get("role") else None
    if role is None:
        return await interaction.response.send_message("That pass's role is gone. Tell staff.", ephemeral=True)
    c = cfg(guild.id)
    category = c.get("category")
    try:
        import proxy
        category = proxy.cfg(guild.id).get("ticket_category") or category
    except Exception:
        pass
    ttype = {"id": "pass", "label": "seller pass", "emoji": "🔁", "category": category,
             "welcome": c.get("welcome"), "color": c.get("color")}
    problem = tickets.can_open(interaction.user, ttype)
    if problem:
        return await interaction.response.send_message(problem, ephemeral=True)
    await interaction.response.defer(ephemeral=True, thinking=True)
    channel, problem = await tickets.create_ticket(
        interaction.user, reason=f"{plan['name']} // {money(plan['price'])}", ttype=ttype,
        answers=[("plan", plan["name"]), ("price", money(plan["price"])), ("length", f"{int(plan['days'])} days")])
    if problem:
        return await interaction.followup.send(problem, ephemeral=True)
    oid = "".join(random.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(6))
    o = {"id": oid, "kind": "sub", "item": plan["id"], "plan": plan["id"], "name": plan["name"],
         "price": float(plan["price"]), "role": plan["role"], "days": int(plan["days"]),
         "user": interaction.user.id, "channel": channel.id, "status": "pending", "created": time.time(),
         "method": None, "message": None, "pass": True}
    orders(guild.id)[oid] = o
    t = tickets.ticket_of(channel)
    if t is not None:
        t["shop_order"] = oid
    m.store.save()
    try:
        msg = await channel.send(view=order_embed(guild, o))
        o["message"] = msg.id
        m.store.save()
    except discord.HTTPException as e:
        print(f"Shop: couldn't post the order card in {channel}: {e}")
        await ui.notify_error(m.bot, f"shop-pass-order-card:{guild.id}:{channel.id}", f"seller pass order card in #{getattr(channel, 'name', channel.id)}", e)
    await interaction.followup.send(f"✅ Your seller pass ticket is open: {channel.mention}", ephemeral=True)


def order_embed(guild, o: dict) -> discord.ui.LayoutView:
    status = {"pending": "waiting for payment", "paid": "paid // delivered", "cancelled": "cancelled"}[o["status"]]
    lines = [f"item; **{o['name']}**", f"price; **{money(o['price'])}**", f"order; `{o['id']}`", f"status; {status}"]
    if o.get("kind") == "sub":
        lines.insert(1, f"length; {int(o.get('days') or 0)} days")
    if o.get("kind") == "bundle":
        lines.insert(1, f"robux; **{int(o.get('robux') or 0):,}**")
        if o.get("limited_name"):
            lines.insert(2, f"limited; **{o['limited_name']}**")
        lines.insert(3, f"discount; **{o.get('discount') or 0}% off**")
    if o.get("kind") == "giftcard":
        lines.insert(1, "gift card; the code is sent to your dms once this is paid")
    if o["status"] == "paid" and o.get("method"):
        lines.append(f"paid with; {o['method']}")
    if o["status"] == "pending":
        mths = methods_for(guild.id)
        lines.append("")
        lines.append("pick how you want to pay below." if mths else "staff will tell you how to pay.")
    return _card("order", "\n".join(lines), accent=style.semantic(m.COLOR), extra_view=order_view(guild, o))


def order_view(guild, o: dict):
    if o["status"] != "pending":
        return None
    v = discord.ui.View(timeout=None)
    mths = methods_for(guild.id)
    if mths and (o.get("pass") or ui.effective_style() == "dropdown"):
        opts = []
        for mth in mths:
            label = MANUAL_METHODS[mth]["label"] if mth in MANUAL_METHODS else mth.upper()
            em = None
            if mth in COIN_NAMES:
                import crypto
                em = crypto.coin_partial(mth)
            opts.append(discord.SelectOption(label=f"pay with {label}"[:100], value=mth, emoji=em))
        v.add_item(PayMenu(o["id"], opts))
    else:
        for mth in mths:
            label = MANUAL_METHODS[mth]["label"] if mth in MANUAL_METHODS else f"pay with {mth.upper()}"
            v.add_item(PayButton(o["id"], mth, label))
    try:
        import giftcards
        if giftcards.balance_of(guild.id, o["user"]) >= float(o["price"]):
            v.add_item(giftcards.BalanceButton("shop", o["id"]))
    except Exception:
        pass
    v.add_item(StaffButton(o["id"], "paid"))
    v.add_item(StaffButton(o["id"], "cancel"))
    return v


async def choose_payment(interaction: discord.Interaction, oid: str, mth: str):
    import tickets
    gid, o = _find(oid)
    if o is None or o["status"] != "pending":
        return await interaction.response.send_message("This order isn't waiting for payment anymore.", ephemeral=True)
    if interaction.user.id != o["user"] and not tickets.is_staff(interaction.user):
        return await interaction.response.send_message("Only the buyer or staff can pick the payment.", ephemeral=True)
    if mth in MANUAL_METHODS:
        o["method"] = MANUAL_METHODS[mth]["label"]
        m.store.save()
        return await interaction.response.send_message(view=manual_embed(interaction.guild, mth, o["price"], o["id"]))
    import crypto
    o["method"] = mth.upper()
    m.store.save()
    if o.get("kind") == "sub":
        await crypto.create_request(interaction, mth, o["price"], sub_order=o["id"])
    else:
        await crypto.create_request(interaction, mth, o["price"], shop_order=o["id"])


def _find(oid: str):
    for gid, g in m.store.data.get("guilds", {}).items():
        o = (g.get("shop_orders") or {}).get(oid)
        if o:
            return int(gid), o
    return None, None


class PayButton(discord.ui.DynamicItem[discord.ui.Button], template=r"shop:pay:(?P<oid>[a-z0-9]{6}):(?P<mth>[a-z]+)"):
    def __init__(self, oid: str, mth: str, label: str = None):
        style_ = discord.ButtonStyle.success if mth in MANUAL_METHODS else discord.ButtonStyle.primary
        em = None
        if mth in COIN_NAMES:
            import crypto
            em = crypto.coin_partial(mth)
        super().__init__(discord.ui.Button(label=label or mth, style=style_, emoji=em, custom_id=f"shop:pay:{oid}:{mth}"))
        self.oid, self.mth = oid, mth

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["oid"], match["mth"])

    async def callback(self, interaction: discord.Interaction):
        await choose_payment(interaction, self.oid, self.mth)


class PayMenu(discord.ui.DynamicItem[discord.ui.Select], template=r"shop:paymenu:(?P<oid>[a-z0-9]{6})"):
    def __init__(self, oid: str = "", options=None):
        super().__init__(discord.ui.Select(custom_id=f"shop:paymenu:{oid}", placeholder="pick how to pay…",
                                           options=options or [discord.SelectOption(label="pay", value="x")]))
        self.oid = oid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["oid"])

    async def callback(self, interaction: discord.Interaction):
        value = (interaction.data.get("values") or [""])[0]
        await choose_payment(interaction, self.oid, value)


class StaffButton(discord.ui.DynamicItem[discord.ui.Button], template=r"shop:(?P<act>paid|cancel):(?P<oid>[a-z0-9]{6})"):
    def __init__(self, oid: str, act: str):
        super().__init__(discord.ui.Button(
            label="mark as paid" if act == "paid" else "cancel order",
            style=discord.ButtonStyle.secondary if act == "paid" else discord.ButtonStyle.danger,
            custom_id=f"shop:{act}:{oid}"))
        self.oid, self.act = oid, act

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["oid"], match["act"])

    async def callback(self, interaction: discord.Interaction):
        import tickets
        gid, o = _find(self.oid)
        if o is None or o["status"] != "pending":
            return await interaction.response.send_message("This order is already finished.", ephemeral=True)
        staff = tickets.is_staff(interaction.user)
        if self.act == "paid":
            if not staff:
                return await interaction.response.send_message("Only staff can mark an order as paid.", ephemeral=True)
            await interaction.response.defer()
            await on_paid(gid, o["id"], o.get("method") or "manual", by=interaction.user)
        else:
            if not staff and interaction.user.id != o["user"]:
                return await interaction.response.send_message("Only the buyer or staff can cancel this.", ephemeral=True)
            o["status"] = "cancelled"
            if o.get("kind") == "bundle":
                try:
                    import limiteds
                    limiteds._release(gid, o)
                    await limiteds.refresh_stock(interaction.guild)
                    await limiteds.refresh_panel(interaction.guild)
                except Exception as ex:
                    print(f"Shop: bundle release for order {self.oid} failed: {ex!r}")
            m.store.save()
            await interaction.response.edit_message(view=order_embed(interaction.guild, o))


def manual_embed(guild, mth: str, amount, oid=None) -> discord.ui.LayoutView:
    info = MANUAL_METHODS[mth]
    note = embeds.fill_vars(cfg(guild.id).get("cashapp_note") or "", {"order": oid or "", "server": guild.name}).strip()
    row = "cashtag" if mth == "cashapp" else mth
    lines = [f"{row}; **{manual_display(guild.id, mth)}**"]
    if amount:
        lines.append(f"amount; **{money(amount)}**")
    if note and oid:
        lines.append(f"note; `{note}`")
    lines += ["", "-# send it as a payment (not a request), then wait here. staff confirm it once it shows up."]
    return _card(f"pay with {info['label']}", "\n".join(lines), accent=style.semantic(info["color"]),
                 extra_view=manual_view(guild, mth, amount))


def manual_view(guild, mth: str, amount):
    url = manual_url(guild.id, mth, amount)
    if not url:
        return None
    v = discord.ui.View(timeout=None)
    v.add_item(discord.ui.Button(label=f"open {MANUAL_METHODS[mth]['label']}", url=url))
    return v


def cashapp_embed(guild, amount, oid=None) -> discord.ui.LayoutView:
    return manual_embed(guild, "cashapp", amount, oid)


def cashapp_view(guild, amount):
    return manual_view(guild, "cashapp", amount)


async def on_paid(guild_id: int, oid: str, how: str, by=None, test: bool = False):
    guild = m.bot.get_guild(guild_id)
    o = orders(guild_id).get(oid)
    if guild is None or o is None or o["status"] != "pending":
        return
    c = cfg(guild_id)
    it = item_of(guild_id, o["item"]) or {}
    o.update(status="paid", paid_at=time.time(), method=how, test=bool(test), confirmed_by=getattr(by, "id", None))
    if it and it.get("stock", -1) > 0 and not test:
        it["stock"] -= 1
    if o.get("kind") == "bundle" and not test:
        import limiteds
        import robuxshop
        rc = robuxshop.cfg(guild_id)
        rc["stock"] = max(0, int(rc.get("stock") or 0) - int(o.get("robux") or 0))
        l = limiteds.listing_of(guild_id, o.get("asset_id"))
        if l is not None:
            l["status"] = "sold"
            l["reserved_by"] = None
            l["reserved_order"] = None
            l["reserved_until"] = 0
        try:
            await limiteds.refresh_stock(guild)
            await limiteds.refresh_panel(guild)
            await robuxshop.refresh_stock(guild)
            await robuxshop.refresh_panel(guild)
        except Exception as ex:
            print(f"Shop: bundle post refresh for order {oid} failed: {ex!r}")
    m.store.save()
    if not test:
        await record_spend(guild, o["user"], o["price"])
    member = guild.get_member(o["user"])
    ch = guild.get_channel(o["channel"])
    gave = []
    for rid in dict.fromkeys([c.get("customer_role"), it.get("role")]):
        role = guild.get_role(rid) if rid else None
        if role and member and role not in member.roles:
            try:
                await member.add_roles(role, reason=f"Shop order {oid}")
                gave.append(role)
            except discord.HTTPException:
                pass
    prem_until = None
    try:
        import premium
        prem_until = await premium.on_purchase(guild, o["user"], it, test)
    except Exception as ex:
        print(f"Shop: premium for order {oid} failed: {ex!r}")
    sub_until = None
    if not test and o.get("kind") == "sub":
        try:
            sub_until = await activate_subscription(guild, o["user"], {
                "id": o.get("plan"), "name": o["name"], "role": o.get("role"), "days": o.get("days") or 0},
                channel=ch)
        except Exception as ex:
            print(f"Shop: subscription for order {oid} failed: {ex!r}")
    extra = {"item": o["name"], "price": money(o["price"]), "order": oid}
    if member is None:
        extra.update({"user": f"<@{o['user']}>", "user.mention": f"<@{o['user']}>"})
    values = embeds.member_vars(member, guild, extra)
    text = embeds.fill_vars(it.get("delivery") or "", values).strip()
    lines = [f"item; **{o['name']}**", f"paid; {money(o['price'])} with {how}"]
    if o.get("kind") == "bundle":
        lines.append(f"robux; **{int(o.get('robux') or 0):,}**")
        if o.get("limited_name"):
            lines.append(f"limited; **{o['limited_name']}**")
        lines.append(f"discount; **{o.get('discount') or 0}% off**")
    if o.get("kind") == "giftcard":
        lines.append("gift card; the code is sent to your dms once this is paid")
    if gave:
        lines.append("roles; " + " ".join(r.mention for r in gave))
    if prem_until:
        lines.append(f"premium; until <t:{int(prem_until)}:D> // `{m.PREFIX}premium activate` in your server to turn it on there")
    if sub_until:
        sub_role = guild.get_role(o["role"]) if o.get("role") else None
        lines.append(f"subscription; {sub_role.mention if sub_role else o['name']} until <t:{int(sub_until)}:D> (<t:{int(sub_until)}:R>)")
    if text:
        lines += ["", text]
    if test:
        lines += ["", "-# test order // not a real payment"]
    view = _card("order delivered", "\n".join(lines)[:4096], accent=style.semantic(0x57F287), footer=f"order {oid}")
    if ch:
        try:
            await ch.send(view=ui.lead(view, f"<@{o['user']}>"), allowed_mentions=discord.AllowedMentions(users=True))
            if o.get("message"):
                await ch.get_partial_message(o["message"]).edit(view=order_embed(guild, o))
        except discord.HTTPException:
            pass
    if member and c.get("dm_delivery", True) and text:
        try:
            await member.send(view=view)
        except discord.HTTPException:
            pass
    log = guild.get_channel(c.get("sales_channel")) if c.get("sales_channel") and not test else None
    if log:
        log_view = _card("sale", (f"item; **{o['name']}**\nprice; **{money(o['price'])}**\npaid with; {how}\n"
                                  f"buyer; <@{o['user']}>\nticket; <#{o['channel']}>\norder; `{oid}`"
                                  + (f"\nconfirmed by; {by.mention}" if by else "")),
                         accent=style.semantic(0x57F287), footer=f"<t:{int(time.time())}:F>")
        try:
            await log.send(view=log_view)
        except discord.HTTPException:
            pass
    if not test and ch is not None:
        try:
            import vouch
            await vouch.prompt_for_order(guild, o, ch)
        except Exception as ex:
            print(f"Shop: vouch prompt for order {oid} failed: {ex!r}")
    if o.get("kind") == "giftcard" and not test:
        try:
            import giftcards
            code = giftcards.issue(guild_id, o)
            user = guild.get_member(o["user"]) or m.bot.get_user(o["user"])
            if user is not None:
                await user.send(view=ui.panel("gift card",
                                              f"your **{money(o['price'])}** gift card is ready.\n\n"
                                              f"code; `{code}`\n\nsend it to whoever you want. they redeem it with "
                                              f"`{m.PREFIX}redeem {code}`."))
        except Exception as ex:
            print(f"Shop: gift card for order {oid} failed: {ex!r}")
    if not test:
        try:
            import receipts
            await receipts.send_for_order(guild, "shop", o)
        except Exception as ex:
            print(f"Shop: receipt for order {oid} failed: {ex!r}")
    print(f"Shop: order {oid} ({o['name']}, {money(o['price'])}) paid with {how} in {guild.name}{' (test)' if test else ''}.")


def sales_summary(guild_id: int) -> dict:
    paid = [o for o in orders(guild_id).values() if o["status"] == "paid" and not o.get("test")]
    now = time.time()
    per = {}
    for o in paid:
        p = per.setdefault(o["name"], {"count": 0, "total": 0.0})
        p["count"] += 1
        p["total"] += o["price"]
    return {"total": sum(o["price"] for o in paid), "count": len(paid),
            "week": sum(o["price"] for o in paid if now - o.get("paid_at", 0) < 7 * 86400),
            "pending": sum(1 for o in orders(guild_id).values() if o["status"] == "pending"),
            "items": sorted(({"name": k, **v} for k, v in per.items()), key=lambda x: -x["total"])}


class Shop(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        if not self.sub_expiry.is_running():
            self.sub_expiry.start()

    def cog_unload(self):
        self.sub_expiry.cancel()

    @tasks.loop(hours=1)
    async def sub_expiry(self):
        try:
            await check_sub_expiries()
        except Exception as ex:
            print(f"Shop: subscription expiry check failed: {ex!r}")

    @sub_expiry.before_loop
    async def _sub_ready(self):
        await m.bot.wait_until_ready()

    @commands.command(name="cashapp", aliases=["ca", "cash"])
    @commands.guild_only()
    async def cashapp_cmd(self, ctx, amount: str = None):
        import tickets
        if not cashtag(ctx.guild.id):
            return await m.err(ctx, "no $cashtag is set. add it in the app (community → shop).", title="cash app")
        t = tickets.ticket_of(ctx.channel)
        if not tickets.is_staff(ctx.author) and t is None:
            return await m.err(ctx, "only staff can use this outside tickets.", title="cash app")
        oid = (t or {}).get("shop_order")
        o = orders(ctx.guild.id).get(oid) if oid else None
        usd = None
        if amount:
            try:
                usd = float(amount.replace("$", "").replace(",", ""))
            except ValueError:
                return await m.err(ctx, f"usage; `{m.PREFIX}cashapp 50`", title="cash app")
        elif o:
            usd = o["price"]
        if o and o["status"] == "pending":
            o["method"] = "cash app"
            m.store.save()
        await ctx.send(view=cashapp_embed(ctx.guild, usd, o["id"] if o else None))

    @commands.command(name="shoppanel", aliases=["shoppost"])
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def shoppanel_cmd(self, ctx, channel: discord.TextChannel = None):
        if not cfg(ctx.guild.id)["items"] and not cfg(ctx.guild.id)["subs"]:
            return await m.err(ctx, "the shop has no items yet. add them in the app (community → shop).", title="shop")
        channel = channel or ctx.channel
        try:
            await channel.send(**panel_message(ctx.guild))
        except discord.HTTPException as e:
            return await m.err(ctx, f"couldn't post there: {e.text or e}", title="shop")
        if channel != ctx.channel:
            await m.ok(ctx, f"posted the shop in {channel.mention}.", title="shop")

    @commands.command(name="markpaid", aliases=["paid"])
    @commands.guild_only()
    async def markpaid_cmd(self, ctx):
        import tickets
        t = tickets.ticket_of(ctx.channel)
        if not tickets.is_staff(ctx.author):
            return await m.err(ctx, "only staff can mark orders as paid.", title="shop")
        o = orders(ctx.guild.id).get((t or {}).get("shop_order") or "")
        if o is None or o["status"] != "pending":
            return await m.err(ctx, "there's no unpaid order in this ticket.", title="shop")
        await on_paid(ctx.guild.id, o["id"], o.get("method") or "manual", by=ctx.author)

    @commands.command(name="spend", aliases=["spent"])
    @commands.guild_only()
    async def spend_cmd(self, ctx, member: discord.Member = None):
        import tickets
        target = member or ctx.author
        if target.id != ctx.author.id and not (m.is_staff(ctx.author) or tickets.is_staff(ctx.author)):
            view = ui.panel("spend", "you can only check your own spend. staff can check anyone.", kind="err")
            return await ctx.send(view=view)
        total = float(spend_totals(ctx.guild.id).get(str(target.id), 0))
        rows = [("spent", f"**{money(total)}**")]
        tier = tier_for(ctx.guild.id, total)
        if tier:
            role = ctx.guild.get_role(tier["role"]) if tier.get("role") else None
            rows.append(("tier", f"**{money(tier['min'])}+**" + (f" // {role.mention}" if role else "")))
        else:
            rows.append(("tier", "none yet"))
        nxt = next_tier(ctx.guild.id, total)
        if nxt:
            rows.append(("next tier", f"**{money(nxt['min'])}+** // {money(float(nxt['min']) - total)} more to go"))
        title = "your spend" if target.id == ctx.author.id else f"{target.display_name}'s spend"
        await ctx.send(view=ui.panel(title, rows=rows), allowed_mentions=discord.AllowedMentions.none())

    @commands.command(name="mysub", aliases=["mysubs", "subscriptions"])
    @commands.guild_only()
    async def mysub_cmd(self, ctx):
        now = time.time()
        rows = []
        for rec in user_subs(ctx.guild.id, ctx.author.id):
            role = ctx.guild.get_role(rec["role"]) if rec.get("role") else None
            left = max(0, int((float(rec["expires"]) - now + 86399) // 86400))
            rows.append((rec.get("name") or "subscription",
                         f"{role.mention if role else 'role gone'} // **{left} day{'s' if left != 1 else ''} left** "
                         f"// ends <t:{int(float(rec['expires']))}:D>"))
        if not rows:
            return await ctx.send(view=ui.panel("your subscriptions",
                                                "you don't have any active subscriptions in this server."),
                                  allowed_mentions=discord.AllowedMentions.none())
        await ctx.send(view=ui.panel("your subscriptions", rows=rows),
                       allowed_mentions=discord.AllowedMentions.none())
