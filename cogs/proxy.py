import copy
import random
import re
import time

import discord
from discord.ext import commands

import crypto
import limiteds
import owners
import robuxshop
import shop
import tickets
import ui

m = None

METHODS = ("btc", "ltc", "eth", "sol", "cashapp", "paypal", "venmo", "zelle")
METHOD_LABELS = {"btc": "BTC", "ltc": "LTC", "eth": "ETH", "sol": "SOL", "cashapp": "cash app",
                 "paypal": "PayPal", "venmo": "Venmo", "zelle": "Zelle"}
USERNAME_METHODS = ("cashapp", "paypal", "venmo", "zelle")

DEFAULT_INSTRUCTIONS = ("you now have the seller role, so you can list your own robux and limiteds in the "
                        "shop posts for other people to buy from you.\n\n"
                        "use the buttons below: list robux and list limited add your stock, my listings "
                        "shows what you have up and lets you take listings down, and payout method is "
                        "where buyers will pay you.\n\n"
                        "set your payout method before you list anything. buyers pay you directly, "
                        "the server never takes the payment for proxy deals.")
DEFAULT_POISON = ("do not list poisoned limiteds, and do not list poisoned or stolen robux. if your stock "
                  "turns out to be poisoned, your seller role is removed and you get blacklisted.")
DEFAULT_PAYOUT_WELCOME = "pick how buyers should pay you below, then enter your address or username for it."
DEFAULT_TICKET_WARNING = ("heads up: this is a proxy listing. the seller is {seller}, not the owners of this "
                          "server, and the owners are not responsible for proxy deals. always use a {days} day "
                          "warranty when buying or selling limiteds. the server owner can middleman this "
                          "deal for a {fee}% fee, press request middleman below if you want that.")
DEFAULT_PASS_TEXT = ("buy a seller pass to list your own robux and limiteds in this server's shop posts. "
                     "pick a plan and a ticket opens to pay. once it's paid, the seller role lands and "
                     "the seller panel is sent to your dms.")
DEFAULT_PASS_LINE = "**{tier}** // {shops} // {listings}\n🔁 **{name}** // {price} // {days} days"

DEFAULTS = {
    "enabled": True,
    "seller_role": 0,
    "robux_enabled": True,
    "limiteds_enabled": True,
    "mm_fee_percent": 2,
    "ticket_category": 0,
    "pass_channel": 0,
    "pass_message": 0,
    "mm_ping_role": 0,
    "max_listings": 0,
    "warranty_days": 3,
    "payout_methods": list(METHODS),
    "instructions_dm": DEFAULT_INSTRUCTIONS,
    "poison_warning": DEFAULT_POISON,
    "payout_welcome": DEFAULT_PAYOUT_WELCOME,
    "ticket_warning": DEFAULT_TICKET_WARNING,
    "pass_text": DEFAULT_PASS_TEXT,
    "pass_line": DEFAULT_PASS_LINE,
    "pass_color": 0x4E9A6B,
    "tiers": [],
    "tiers_set": False,
    "profiles": {},
}


def _tier_id(existing) -> str:
    while True:
        tid = "".join(random.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(6))
        if tid not in existing:
            return tid


def cfg(guild_id: int) -> dict:
    c = m.store.guild(guild_id).setdefault("proxy", {})
    for k, v in DEFAULTS.items():
        c.setdefault(k, copy.deepcopy(v))
    if not c.get("tiers_set") and int(c.get("seller_role") or 0) and not c.get("tiers"):
        c["tiers"] = [{"id": _tier_id(set()), "name": "seller", "role": int(c["seller_role"]),
                       "max_listings": int(c.get("max_listings") or 0),
                       "robux": bool(c.get("robux_enabled", True)),
                       "limiteds": bool(c.get("limiteds_enabled", True)),
                       "fee_percent": None}]
        c["tiers_set"] = True
    return c


def tiers(guild_id: int) -> list:
    return cfg(guild_id).get("tiers") or []


def tier_by_id(guild_id: int, tid):
    return next((t for t in tiers(guild_id) if str(t.get("id")) == str(tid)), None)


def tier_for_role(guild_id: int, role_id):
    return next((t for t in tiers(guild_id) if int(t.get("role") or 0) == int(role_id or 0)), None)


def member_tier(member):
    if member is None or getattr(member, "guild", None) is None:
        return None
    role_ids = {int(r.id) for r in getattr(member, "roles", []) or []}
    eff = None
    for t in tiers(member.guild.id):
        if int(t.get("role") or 0) in role_ids:
            eff = t
    return eff


def member_of(guild_id: int, user_id: int):
    guild = m.bot.get_guild(int(guild_id)) if m is not None and getattr(m, "bot", None) is not None else None
    return guild.get_member(int(user_id)) if guild is not None else None


def orders(guild_id: int) -> dict:
    return m.store.guild(guild_id).setdefault("proxy_orders", {})


def profile(guild_id: int, user_id: int):
    return cfg(guild_id)["profiles"].get(str(int(user_id)))


def is_seller(member) -> bool:
    return member_tier(member) is not None


def seller_gate(guild_id: int, user_id: int):
    guild = m.bot.get_guild(int(guild_id)) if m is not None and getattr(m, "bot", None) is not None else None
    if guild is None:
        return "that server isn't available anymore."
    member = guild.get_member(int(user_id))
    if member is None or not is_seller(member):
        return ("your seller pass isn't active, so the proxy panel is off. "
                "buy the seller pass in the shop to use it.")
    return None


def seller_name(guild, user_id: int) -> str:
    member = guild.get_member(int(user_id)) if guild is not None else None
    if member is not None:
        return member.display_name
    user = m.bot.get_user(int(user_id)) if m is not None and getattr(m, "bot", None) is not None else None
    return user.display_name if user is not None else str(user_id)


def fee_text(guild_id: int) -> str:
    fee = cfg(guild_id).get("mm_fee_percent")
    try:
        fee = float(fee)
    except (TypeError, ValueError):
        fee = 2.0
    return f"{fee:g}"


def tier_fee_text(guild_id: int, tier) -> str:
    if tier is not None and tier.get("fee_percent") is not None:
        try:
            return f"{float(tier['fee_percent']):g}"
        except (TypeError, ValueError):
            pass
    return fee_text(guild_id)


def order_fee_text(guild, o: dict) -> str:
    member = guild.get_member(int(o["seller"])) if guild is not None else None
    return tier_fee_text(guild.id, member_tier(member))


def tier_block(guild_id: int, user_id: int, kind: str):
    tier = member_tier(member_of(guild_id, user_id))
    if tier is None:
        return None
    if kind == "robux" and not tier.get("robux", True):
        return f"your {tier.get('name') or 'seller'} tier doesn't include robux listings."
    if kind == "limited" and not tier.get("limiteds", True):
        return f"your {tier.get('name') or 'seller'} tier doesn't include limited listings."
    return None


def warranty_days(guild_id: int) -> int:
    v = cfg(guild_id).get("warranty_days")
    if v is None:
        return 3
    try:
        return max(0, int(v))
    except (TypeError, ValueError):
        return 3


def allowed_methods(guild_id: int) -> list:
    if not guild_id or m is None or getattr(m, "store", None) is None:
        return list(METHODS)
    raw = cfg(guild_id).get("payout_methods")
    out = [x for x in METHODS if not raw or x in raw]
    return out or list(METHODS)


def listings_count(guild_id: int, user_id: int) -> int:
    n = 0
    for l in robux_listings(guild_id) + limited_listings(guild_id):
        if int(l.get("owner_id") or 0) == int(user_id) and l.get("status") == "available":
            n += 1
    return n


def listing_cap_error(guild_id: int, user_id: int):
    tier = member_tier(member_of(guild_id, user_id))
    if tier is not None:
        try:
            cap = int(tier.get("max_listings") or 0)
        except (TypeError, ValueError):
            cap = 0
    else:
        try:
            cap = int(cfg(guild_id).get("max_listings") or 0)
        except (TypeError, ValueError):
            cap = 0
    if cap > 0 and listings_count(guild_id, user_id) >= cap:
        return (f"you already have {cap} listing{'s' if cap != 1 else ''} up, which is the most "
                f"your seller tier allows here. take one down first.")
    return None


def seller_plans(guild_id: int) -> list:
    out = []
    for t in tiers(guild_id):
        rid = int(t.get("role") or 0)
        if not rid:
            continue
        for p in shop.cfg(guild_id)["subs"]:
            if int(p.get("role") or 0) == rid:
                out.append({"id": p.get("id"), "name": p.get("name") or "", "price": p.get("price"),
                            "days": p.get("days"), "tier": str(t.get("id"))})
    return out


def _view(title, body="", rows=(), button_rows=(), kind="info", footer=None, accent=None):
    parts = [discord.ui.TextDisplay(ui.heading(title))]
    content = body or ""
    if rows:
        content = (content + "\n\n" if content else "") + ui.rows_text(rows)
    if content:
        parts += [ui.divider(), ui.text(content)]
    for row in button_rows:
        if row:
            parts.append(discord.ui.ActionRow(*row))
    if footer:
        parts.append(discord.ui.TextDisplay("-# " + str(footer)))
    v = discord.ui.LayoutView(timeout=None)
    v.add_item(ui.container(*parts, kind=kind, accent=accent))
    return v


def _new_id(existing) -> str:
    while True:
        lid = "".join(random.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(6))
        if lid not in existing:
            return lid


def _shops_text(t: dict) -> str:
    bits = []
    if t.get("robux", True):
        bits.append("robux")
    if t.get("limiteds", True):
        bits.append("limiteds")
    return "list " + (" + ".join(bits) if bits else "nothing")


def _listings_text(t: dict) -> str:
    try:
        cap = int(t.get("max_listings") or 0)
    except (TypeError, ValueError):
        cap = 0
    return f"up to {cap} listings" if cap > 0 else "unlimited listings"


def _tier_allows(t: dict) -> str:
    return f"{_shops_text(t)} // {_listings_text(t)}"


def pass_text(guild_id: int) -> str:
    v = str(cfg(guild_id).get("pass_text") or "").strip()
    return v or DEFAULT_PASS_TEXT


def pass_color(guild_id: int) -> int:
    v = cfg(guild_id).get("pass_color")
    try:
        return int(v) if v is not None else ui.OK
    except (TypeError, ValueError):
        return ui.OK


def pass_line(guild_id: int, t: dict, pp: dict) -> str:
    tpl = str(t.get("line") or "").strip() or \
        str(cfg(guild_id).get("pass_line") or "").strip() or DEFAULT_PASS_LINE
    out = tpl.replace("{tier}", str(t.get("name") or "seller"))
    out = out.replace("{shops}", _shops_text(t))
    out = out.replace("{listings}", _listings_text(t))
    out = out.replace("{name}", str(pp.get("name") or ""))
    out = out.replace("{price}", shop.money(pp.get("price")))
    out = out.replace("{days}", str(int(pp.get("days") or 0)))
    return out


class PassPostButton(discord.ui.DynamicItem[discord.ui.Button], template=r"px:pass:(?P<pid>[a-z0-9]{1,12})"):
    def __init__(self, pid: str = "", label: str = None):
        super().__init__(discord.ui.Button(label=(label or "buy the seller pass")[:80],
                                           style=discord.ButtonStyle.success,
                                           custom_id=f"px:pass:{pid}"))
        self.pid = pid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["pid"])

    async def callback(self, interaction: discord.Interaction):
        await shop.start_pass_order(interaction, self.pid)


class PassPostMenu(discord.ui.DynamicItem[discord.ui.Select], template=r"px:passmenu"):
    def __init__(self, options=None):
        super().__init__(discord.ui.Select(custom_id="px:passmenu", placeholder="pick a pass...",
                                           options=options or [discord.SelectOption(label="pass", value="x")]))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        value = (interaction.data.get("values") or [""])[0]
        await shop.start_pass_order(interaction, value)


def pass_post_view(guild) -> discord.ui.LayoutView:
    pps = shop.seller_pass_plans(guild.id)
    plans = seller_plans(guild.id)
    lines = [pass_text(guild.id)]
    for t, pp in pps:
        lines.append(pass_line(guild.id, t, pp))
    if not pps:
        lines.append("no seller passes are set up right now.")
    btn_rows = []
    if ui.effective_style() == "dropdown" and plans:
        opts = []
        for p in plans[:25]:
            t = tier_by_id(guild.id, p.get("tier")) or {}
            opts.append(discord.SelectOption(
                label=f"{p['name']} // {t.get('name') or 'seller'}"[:100], value=str(p["id"]),
                description=f"{shop.money(p['price'])} // {int(p['days'] or 0)} days"[:100]))
        btn_rows.append([PassPostMenu(opts)])
    else:
        btns = [PassPostButton(pp["id"], f"buy the {t.get('name') or 'seller'} pass") for t, pp in pps[:5]]
        if btns:
            btn_rows.append(btns)
    return _view("seller pass", "\n\n".join(lines), button_rows=btn_rows, kind="ok",
                 accent=pass_color(guild.id))


async def post_pass_panel(guild, channel):
    msg = await channel.send(view=pass_post_view(guild))
    c = cfg(guild.id)
    c["pass_channel"], c["pass_message"] = channel.id, msg.id
    m.store.save()
    return msg


async def post_pass_post(guild, channel):
    c = cfg(guild.id)
    if int(c.get("pass_channel") or 0) == channel.id and c.get("pass_message"):
        try:
            msg = await channel.fetch_message(int(c["pass_message"]))
            await msg.edit(view=pass_post_view(guild))
            return msg
        except discord.HTTPException:
            pass
    return await post_pass_panel(guild, channel)


async def refresh_pass_post(guild):
    c = cfg(guild.id)
    if not c.get("pass_channel") or not c.get("pass_message"):
        return
    ch = guild.get_channel(c["pass_channel"])
    if ch is None:
        return
    try:
        await ui.refresh_post(ch, c["pass_message"], pass_post_view(guild), lambda: post_pass_panel(guild, ch))
    except discord.HTTPException:
        pass


def robux_listings(guild_id: int) -> list:
    return robuxshop.cfg(guild_id).setdefault("proxy_listings", [])


def limited_listings(guild_id: int) -> list:
    return limiteds.cfg(guild_id).setdefault("proxy_listings", [])


def find_listing(guild_id: int, lid: str):
    lid = str(lid or "").strip().lower()
    for l in robux_listings(guild_id):
        if str(l.get("id")) == lid:
            return "robux", l
    for l in limited_listings(guild_id):
        if str(l.get("id")) == lid:
            return "limited", l
    return None, None


def listing_desc(kind: str, l: dict) -> str:
    if kind == "robux":
        return f"{int(l.get('amount') or 0):,} robux"
    return str(l.get("name") or "limited")


def _find_order(oid: str):
    for gid, g in m.store.data.get("guilds", {}).items():
        o = (g.get("proxy_orders") or {}).get(oid)
        if o:
            return int(gid), o
    return None, None


def test_gate(guild_id: int, user_id: int):
    guild = m.bot.get_guild(int(guild_id)) if m is not None and getattr(m, "bot", None) is not None else None
    if guild is None:
        return "that server isn't available anymore."
    if int(user_id) != int(guild.owner_id or 0):
        return "this test panel only works for the server owner."
    return None


PANEL_OPTIONS = [("list robux", "listrbx"), ("list limited", "listltd"),
                 ("my listings", "mine"), ("payout method", "pay")]


class PanelMenu(discord.ui.DynamicItem[discord.ui.Select], template=r"px:dmmenu:(?P<gid>\d+)"):
    def __init__(self, guild_id: int = 0):
        opts = [discord.SelectOption(label=label, value=value) for label, value in PANEL_OPTIONS]
        super().__init__(discord.ui.Select(custom_id=f"px:dmmenu:{int(guild_id)}",
                                           placeholder="what do you want to do...", options=opts))
        self.guild_id = int(guild_id)

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["gid"]))

    async def callback(self, interaction: discord.Interaction):
        value = (interaction.data.get("values") or [""])[0]
        if value == "listrbx":
            return await PanelListRobuxButton(self.guild_id).callback(interaction)
        if value == "listltd":
            return await PanelListLimitedButton(self.guild_id).callback(interaction)
        if value == "mine":
            return await PanelMineButton(self.guild_id).callback(interaction)
        if value == "pay":
            return await PanelPayoutButton(self.guild_id).callback(interaction)


class TestPanelMenu(discord.ui.DynamicItem[discord.ui.Select], template=r"px:tdmmenu:(?P<gid>\d+)"):
    def __init__(self, guild_id: int = 0):
        opts = [discord.SelectOption(label=label, value=value) for label, value in PANEL_OPTIONS]
        super().__init__(discord.ui.Select(custom_id=f"px:tdmmenu:{int(guild_id)}",
                                           placeholder="what do you want to do...", options=opts))
        self.guild_id = int(guild_id)

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["gid"]))

    async def callback(self, interaction: discord.Interaction):
        value = (interaction.data.get("values") or [""])[0]
        if value == "listrbx":
            return await TestListRobuxButton(self.guild_id).callback(interaction)
        if value == "listltd":
            return await TestListLimitedButton(self.guild_id).callback(interaction)
        if value == "mine":
            return await TestMineButton(self.guild_id).callback(interaction)
        if value == "pay":
            return await TestPayoutButton(self.guild_id).callback(interaction)


def proxy_panel_view(guild_id: int, user_id: int = 0, test: bool = False) -> discord.ui.LayoutView:
    c = cfg(guild_id)
    body = str(c.get("instructions_dm") or DEFAULT_INSTRUCTIONS)
    body += "\n\n" + str(c.get("poison_warning") or DEFAULT_POISON)
    if test:
        body = "this is a test copy of the proxy panel. the buttons work, but submissions are off, " \
               "so nothing here touches the live shops.\n\n" + body
    rows = []
    prof = profile(guild_id, user_id) if user_id else None
    if prof:
        rows.append(("payout", f"{METHOD_LABELS.get(prof.get('method'), prof.get('method'))} // `{prof.get('detail')}`"))
    else:
        rows.append(("payout", "not set yet"))
    if user_id:
        mine = [l for l in robux_listings(guild_id) + limited_listings(guild_id)
                if int(l.get("owner_id") or 0) == int(user_id) and l.get("status") == "available"]
        rows.append(("listings up", f"**{len(mine)}**"))
    if ui.effective_style() == "buttons":
        if test:
            btn_rows = [[TestListRobuxButton(guild_id), TestListLimitedButton(guild_id)],
                        [TestMineButton(guild_id), TestPayoutButton(guild_id)]]
        else:
            btn_rows = [[PanelListRobuxButton(guild_id), PanelListLimitedButton(guild_id)],
                        [PanelMineButton(guild_id), PanelPayoutButton(guild_id)]]
        return _view("proxy panel", body, rows=rows, button_rows=btn_rows, kind="ok")
    menu = TestPanelMenu(guild_id) if test else PanelMenu(guild_id)
    return _view("proxy panel", body, rows=rows, button_rows=[[menu]], kind="ok")


def payout_view(guild_id: int, user_id: int = 0, test: bool = False) -> discord.ui.LayoutView:
    c = cfg(guild_id)
    rows = []
    prof = profile(guild_id, user_id) if user_id else None
    if prof:
        rows.append(("current payout", f"{METHOD_LABELS.get(prof.get('method'), prof.get('method'))} // `{prof.get('detail')}`"))
    body = str(c.get("payout_welcome") or DEFAULT_PAYOUT_WELCOME)
    menu = TestMethodMenu(guild_id) if test else MethodMenu(guild_id)
    return _view("payout setup", body, rows=rows, button_rows=[[menu]])


def listings_view(guild_id: int, user_id: int, test: bool = False) -> discord.ui.LayoutView:
    rows = []
    btns = []
    for l in robux_listings(guild_id):
        if int(l.get("owner_id") or 0) == int(user_id):
            rows.append((f"{int(l.get('amount') or 0):,} robux",
                         f"`{l['id']}` // {shop.money(l.get('price_usd'))} // {l.get('status')}"))
            if l.get("status") == "available" and not test:
                btns.append(PanelUnlistButton(guild_id, l, "robux"))
    for l in limited_listings(guild_id):
        if int(l.get("owner_id") or 0) == int(user_id):
            rows.append((str(l.get("name")),
                         f"`{l['id']}` // {shop.money(l.get('price_usd'))} // {l.get('status')}"))
            if l.get("status") == "available" and not test:
                btns.append(PanelUnlistButton(guild_id, l, "limited"))
    rows_out = []
    for i in range(0, len(btns), 5):
        rows_out.append(btns[i:i + 5])
    body = "press a take down button to remove that listing." if btns else ""
    if not rows:
        body = "you have no proxy listings right now."
    return _view("your listings", body, rows=rows, button_rows=rows_out)


async def on_seller_role_granted(guild, member, role_id, channel=None):
    c = cfg(guild.id)
    if not c.get("enabled", True):
        return None
    if tier_for_role(guild.id, role_id) is None:
        return None
    try:
        await member.send(view=proxy_panel_view(guild.id, member.id))
        return True
    except discord.HTTPException as ex:
        print(f"Proxy: seller panel DM to {member} failed: {ex!r}")
    if channel is not None:
        try:
            await channel.send(view=ui.lead(ui.panel(
                "seller panel",
                "i couldn't dm your seller panel, your dms are closed. open them (server name, "
                "privacy settings, direct messages on) then type `,proxy` in the server and i'll send it again.",
                kind="err"), f"<@{member.id}>"))
        except discord.HTTPException as ex:
            print(f"Proxy: seller panel fallback in #{getattr(channel, 'name', channel.id)} failed: {ex!r}")
    return False


async def _refresh_shop_posts(guild, kind: str):
    if guild is None:
        return
    try:
        if kind == "robux":
            await robuxshop.refresh_panel(guild)
            await robuxshop.refresh_stock(guild)
        else:
            await limiteds.refresh_panel(guild)
            await limiteds.refresh_stock(guild)
    except Exception as ex:
        print(f"Proxy: post refresh failed: {ex!r}")


class PanelListRobuxButton(discord.ui.DynamicItem[discord.ui.Button], template=r"px:dm:listrbx:(?P<gid>\d+)"):
    def __init__(self, guild_id: int = 0):
        super().__init__(discord.ui.Button(label="list robux", style=discord.ButtonStyle.primary,
                                           custom_id=f"px:dm:listrbx:{int(guild_id)}"))
        self.guild_id = int(guild_id)

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["gid"]))

    async def callback(self, interaction: discord.Interaction):
        err = seller_gate(self.guild_id, interaction.user.id)
        if err:
            return await interaction.response.send_message(view=ui.panel("proxy panel", err, kind="err"),
                                                           ephemeral=interaction.guild is not None)
        block = tier_block(self.guild_id, interaction.user.id, "robux")
        if block:
            return await interaction.response.send_message(view=ui.panel("list robux", block, kind="err"),
                                                           ephemeral=interaction.guild is not None)
        await interaction.response.send_modal(ListRobuxModal(self.guild_id))


class PanelListLimitedButton(discord.ui.DynamicItem[discord.ui.Button], template=r"px:dm:listltd:(?P<gid>\d+)"):
    def __init__(self, guild_id: int = 0):
        super().__init__(discord.ui.Button(label="list limited", style=discord.ButtonStyle.primary,
                                           custom_id=f"px:dm:listltd:{int(guild_id)}"))
        self.guild_id = int(guild_id)

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["gid"]))

    async def callback(self, interaction: discord.Interaction):
        err = seller_gate(self.guild_id, interaction.user.id)
        if err:
            return await interaction.response.send_message(view=ui.panel("proxy panel", err, kind="err"),
                                                           ephemeral=interaction.guild is not None)
        block = tier_block(self.guild_id, interaction.user.id, "limited")
        if block:
            return await interaction.response.send_message(view=ui.panel("list limited", block, kind="err"),
                                                           ephemeral=interaction.guild is not None)
        await interaction.response.send_modal(ListLimitedModal(self.guild_id))


class PanelMineButton(discord.ui.DynamicItem[discord.ui.Button], template=r"px:dm:mine:(?P<gid>\d+)"):
    def __init__(self, guild_id: int = 0):
        super().__init__(discord.ui.Button(label="my listings", style=discord.ButtonStyle.secondary,
                                           custom_id=f"px:dm:mine:{int(guild_id)}"))
        self.guild_id = int(guild_id)

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["gid"]))

    async def callback(self, interaction: discord.Interaction):
        err = seller_gate(self.guild_id, interaction.user.id)
        if err:
            return await interaction.response.send_message(view=ui.panel("proxy panel", err, kind="err"),
                                                           ephemeral=interaction.guild is not None)
        await interaction.response.send_message(view=listings_view(self.guild_id, interaction.user.id))


class PanelPayoutButton(discord.ui.DynamicItem[discord.ui.Button], template=r"px:dm:pay:(?P<gid>\d+)"):
    def __init__(self, guild_id: int = 0):
        super().__init__(discord.ui.Button(label="payout method", style=discord.ButtonStyle.secondary,
                                           custom_id=f"px:dm:pay:{int(guild_id)}"))
        self.guild_id = int(guild_id)

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["gid"]))

    async def callback(self, interaction: discord.Interaction):
        err = seller_gate(self.guild_id, interaction.user.id)
        if err:
            return await interaction.response.send_message(view=ui.panel("proxy panel", err, kind="err"),
                                                           ephemeral=interaction.guild is not None)
        await interaction.response.send_message(view=payout_view(self.guild_id, interaction.user.id))


class PanelUnlistButton(discord.ui.DynamicItem[discord.ui.Button],
                        template=r"px:dm:unlist:(?P<gid>\d+):(?P<lid>[a-z0-9]{6})"):
    def __init__(self, guild_id: int = 0, listing: dict = None, kind: str = "", lid: str = ""):
        lid = str(listing["id"]) if listing else str(lid)
        if listing:
            label = f"take down {listing_desc(kind, listing)}"[:80]
        else:
            label = "take down listing"
        super().__init__(discord.ui.Button(label=label, style=discord.ButtonStyle.danger,
                                           custom_id=f"px:dm:unlist:{int(guild_id)}:{lid}"))
        self.guild_id = int(guild_id)
        self.lid = lid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["gid"]), lid=match["lid"])

    async def callback(self, interaction: discord.Interaction):
        err = seller_gate(self.guild_id, interaction.user.id)
        if err:
            return await interaction.response.send_message(view=ui.panel("proxy panel", err, kind="err"),
                                                           ephemeral=interaction.guild is not None)
        kind, l = find_listing(self.guild_id, self.lid)
        if l is None or int(l.get("owner_id") or 0) != interaction.user.id:
            return await interaction.response.send_message(
                view=ui.panel("your listings", "that listing isn't yours anymore.", kind="err"),
                ephemeral=interaction.guild is not None)
        if l.get("status") == "reserved":
            return await interaction.response.send_message(
                view=ui.panel("your listings", "that listing is in an open ticket right now.", kind="err"),
                ephemeral=interaction.guild is not None)
        lst = robux_listings(self.guild_id) if kind == "robux" else limited_listings(self.guild_id)
        lst[:] = [x for x in lst if str(x.get("id")) != str(l["id"])]
        m.store.save()
        guild = m.bot.get_guild(self.guild_id)
        await _refresh_shop_posts(guild, kind)
        await interaction.response.edit_message(view=listings_view(self.guild_id, interaction.user.id))


class TestListRobuxButton(discord.ui.DynamicItem[discord.ui.Button], template=r"px:dt:listrbx:(?P<gid>\d+)"):
    def __init__(self, guild_id: int = 0):
        super().__init__(discord.ui.Button(label="list robux", style=discord.ButtonStyle.primary,
                                           custom_id=f"px:dt:listrbx:{int(guild_id)}"))
        self.guild_id = int(guild_id)

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["gid"]))

    async def callback(self, interaction: discord.Interaction):
        err = test_gate(self.guild_id, interaction.user.id)
        if err:
            return await interaction.response.send_message(view=ui.panel("proxy panel", err, kind="err"),
                                                           ephemeral=interaction.guild is not None)
        await interaction.response.send_modal(ListRobuxModal(self.guild_id, test=True))


class TestListLimitedButton(discord.ui.DynamicItem[discord.ui.Button], template=r"px:dt:listltd:(?P<gid>\d+)"):
    def __init__(self, guild_id: int = 0):
        super().__init__(discord.ui.Button(label="list limited", style=discord.ButtonStyle.primary,
                                           custom_id=f"px:dt:listltd:{int(guild_id)}"))
        self.guild_id = int(guild_id)

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["gid"]))

    async def callback(self, interaction: discord.Interaction):
        err = test_gate(self.guild_id, interaction.user.id)
        if err:
            return await interaction.response.send_message(view=ui.panel("proxy panel", err, kind="err"),
                                                           ephemeral=interaction.guild is not None)
        await interaction.response.send_modal(ListLimitedModal(self.guild_id, test=True))


class TestMineButton(discord.ui.DynamicItem[discord.ui.Button], template=r"px:dt:mine:(?P<gid>\d+)"):
    def __init__(self, guild_id: int = 0):
        super().__init__(discord.ui.Button(label="my listings", style=discord.ButtonStyle.secondary,
                                           custom_id=f"px:dt:mine:{int(guild_id)}"))
        self.guild_id = int(guild_id)

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["gid"]))

    async def callback(self, interaction: discord.Interaction):
        err = test_gate(self.guild_id, interaction.user.id)
        if err:
            return await interaction.response.send_message(view=ui.panel("proxy panel", err, kind="err"),
                                                           ephemeral=interaction.guild is not None)
        await interaction.response.send_message(view=listings_view(self.guild_id, interaction.user.id, test=True))


class TestPayoutButton(discord.ui.DynamicItem[discord.ui.Button], template=r"px:dt:pay:(?P<gid>\d+)"):
    def __init__(self, guild_id: int = 0):
        super().__init__(discord.ui.Button(label="payout method", style=discord.ButtonStyle.secondary,
                                           custom_id=f"px:dt:pay:{int(guild_id)}"))
        self.guild_id = int(guild_id)

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["gid"]))

    async def callback(self, interaction: discord.Interaction):
        err = test_gate(self.guild_id, interaction.user.id)
        if err:
            return await interaction.response.send_message(view=ui.panel("proxy panel", err, kind="err"),
                                                           ephemeral=interaction.guild is not None)
        await interaction.response.send_message(view=payout_view(self.guild_id, interaction.user.id, test=True))


class TestMethodMenu(discord.ui.DynamicItem[discord.ui.Select], template=r"px:tpaymenu:(?P<gid>\d+)"):
    def __init__(self, guild_id: int = 0):
        opts = [discord.SelectOption(label=METHOD_LABELS[x], value=x,
                                     description="your username or email" if x in USERNAME_METHODS else "your address")
                for x in allowed_methods(guild_id)]
        super().__init__(discord.ui.Select(custom_id=f"px:tpaymenu:{int(guild_id)}",
                                           placeholder="pick a payment method...", options=opts))
        self.guild_id = int(guild_id)

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["gid"]))

    async def callback(self, interaction: discord.Interaction):
        err = test_gate(self.guild_id, interaction.user.id)
        if err:
            return await interaction.response.send_message(view=ui.panel("payout setup", err, kind="err"),
                                                           ephemeral=interaction.guild is not None)
        method = (interaction.data.get("values") or [""])[0]
        if method not in allowed_methods(self.guild_id):
            return await interaction.response.send_message(
                view=ui.panel("payout setup", "that payment method doesn't work.", kind="err"),
                ephemeral=interaction.guild is not None)
        await interaction.response.send_modal(PayoutModal(self.guild_id, method, test=True))


class ListRobuxModal(discord.ui.Modal):
    def __init__(self, guild_id: int, test: bool = False):
        super().__init__(title="list robux")
        self.guild_id = int(guild_id)
        self.test = bool(test)
        self.amount = discord.ui.TextInput(label="how much robux?", placeholder="e.g. 5000",
                                           style=discord.TextStyle.short, required=True, max_length=12)
        self.price = discord.ui.TextInput(label="price in usd", placeholder="e.g. 12",
                                          style=discord.TextStyle.short, required=True, max_length=12)
        self.add_item(self.amount)
        self.add_item(self.price)

    async def on_submit(self, interaction: discord.Interaction):
        eph = interaction.guild is not None
        if self.test:
            err = test_gate(self.guild_id, interaction.user.id)
            if err:
                return await interaction.response.send_message(view=ui.panel("proxy panel", err, kind="err"),
                                                               ephemeral=eph)
            return await interaction.response.send_message(
                view=ui.panel("list robux", "this is the test panel, so listing submissions are off. "
                                            "nothing was listed.", kind="warn"), ephemeral=eph)
        err = seller_gate(self.guild_id, interaction.user.id)
        if err:
            return await interaction.response.send_message(view=ui.panel("proxy panel", err, kind="err"), ephemeral=eph)
        if not cfg(self.guild_id).get("enabled", True):
            return await interaction.response.send_message(
                view=ui.panel("list robux", "proxy selling is off in that server right now.", kind="err"), ephemeral=eph)
        if not cfg(self.guild_id).get("robux_enabled"):
            return await interaction.response.send_message(
                view=ui.panel("list robux", "proxy robux listings are off in that server.", kind="err"), ephemeral=eph)
        block = tier_block(self.guild_id, interaction.user.id, "robux")
        if block:
            return await interaction.response.send_message(
                view=ui.panel("list robux", block, kind="err"), ephemeral=eph)
        raw_amount = str(self.amount.value or "").replace(",", "").replace(" ", "").lower().removesuffix("robux").strip()
        try:
            amount = int(float(raw_amount))
            price = float(str(self.price.value or "").replace("$", "").replace(",", "").strip())
        except ValueError:
            return await interaction.response.send_message(
                view=ui.panel("list robux", "that amount or price doesn't work. use numbers only.", kind="err"),
                ephemeral=eph)
        if amount <= 0 or price <= 0:
            return await interaction.response.send_message(
                view=ui.panel("list robux", "the amount and the price both have to be above 0.", kind="err"), ephemeral=eph)
        if not profile(self.guild_id, interaction.user.id):
            return await interaction.response.send_message(
                view=ui.panel("list robux", "set your payout method first with the payout method button, then list.",
                              kind="err"), ephemeral=eph)
        cap_err = listing_cap_error(self.guild_id, interaction.user.id)
        if cap_err:
            return await interaction.response.send_message(
                view=ui.panel("list robux", cap_err, kind="err"), ephemeral=eph)
        lid = _new_id({l["id"] for l in robux_listings(self.guild_id)} |
                      {l["id"] for l in limited_listings(self.guild_id)})
        tier = member_tier(member_of(self.guild_id, interaction.user.id))
        robux_listings(self.guild_id).append(
            {"id": lid, "owner_id": interaction.user.id, "amount": int(amount),
             "price_usd": round(price, 2), "status": "available", "created": time.time(),
             "tier": (tier or {}).get("name") or ""})
        m.store.save()
        guild = m.bot.get_guild(self.guild_id)
        await _refresh_shop_posts(guild, "robux")
        await interaction.response.send_message(
            view=ui.panel("list robux",
                          f"listed **{int(amount):,} robux** for **{shop.money(price)}**. your listing id is `{lid}`.",
                          kind="ok"), ephemeral=eph)


class ListLimitedModal(discord.ui.Modal):
    def __init__(self, guild_id: int, test: bool = False):
        super().__init__(title="list limited")
        self.guild_id = int(guild_id)
        self.test = bool(test)
        self.item = discord.ui.TextInput(label="item id or catalog link", placeholder="e.g. 1029025",
                                         style=discord.TextStyle.short, required=True, max_length=200)
        self.price = discord.ui.TextInput(label="price in usd", placeholder="e.g. 25",
                                          style=discord.TextStyle.short, required=True, max_length=12)
        self.add_item(self.item)
        self.add_item(self.price)

    async def on_submit(self, interaction: discord.Interaction):
        eph = interaction.guild is not None
        if self.test:
            err = test_gate(self.guild_id, interaction.user.id)
            if err:
                return await interaction.response.send_message(view=ui.panel("proxy panel", err, kind="err"),
                                                               ephemeral=eph)
            return await interaction.response.send_message(
                view=ui.panel("list limited", "this is the test panel, so listing submissions are off. "
                                              "nothing was listed.", kind="warn"), ephemeral=eph)
        err = seller_gate(self.guild_id, interaction.user.id)
        if err:
            return await interaction.response.send_message(view=ui.panel("proxy panel", err, kind="err"), ephemeral=eph)
        if not cfg(self.guild_id).get("enabled", True):
            return await interaction.response.send_message(
                view=ui.panel("list limited", "proxy selling is off in that server right now.", kind="err"), ephemeral=eph)
        if not cfg(self.guild_id).get("limiteds_enabled"):
            return await interaction.response.send_message(
                view=ui.panel("list limited", "proxy limiteds listings are off in that server.", kind="err"), ephemeral=eph)
        block = tier_block(self.guild_id, interaction.user.id, "limited")
        if block:
            return await interaction.response.send_message(
                view=ui.panel("list limited", block, kind="err"), ephemeral=eph)
        try:
            price = float(str(self.price.value or "").replace("$", "").replace(",", "").strip())
        except ValueError:
            price = 0.0
        if price <= 0:
            return await interaction.response.send_message(
                view=ui.panel("list limited", "that price doesn't work. use a number above 0.", kind="err"), ephemeral=eph)
        if not profile(self.guild_id, interaction.user.id):
            return await interaction.response.send_message(
                view=ui.panel("list limited", "set your payout method first with the payout method button, then list.",
                              kind="err"), ephemeral=eph)
        cap_err = listing_cap_error(self.guild_id, interaction.user.id)
        if cap_err:
            return await interaction.response.send_message(
                view=ui.panel("list limited", cap_err, kind="err"), ephemeral=eph)
        raw = str(self.item.value or "").strip().strip("<>")
        mt = re.search(r"catalog/(\d+)", raw)
        if mt:
            asset_id = int(mt.group(1))
        elif re.fullmatch(r"\d{3,}", raw):
            asset_id = int(raw)
        else:
            return await interaction.response.send_message(
                view=ui.panel("list limited", "that doesn't look like an item id or catalog link.", kind="err"),
                ephemeral=eph)
        await interaction.response.defer(ephemeral=eph)
        try:
            info = await limiteds.fetch_item(asset_id)
        except Exception:
            info = None
        if not info:
            return await interaction.followup.send(
                view=ui.panel("list limited", "couldn't find that item on roblox.", kind="err"), ephemeral=eph)
        lid = _new_id({l["id"] for l in robux_listings(self.guild_id)} |
                      {l["id"] for l in limited_listings(self.guild_id)})
        tier = member_tier(member_of(self.guild_id, interaction.user.id))
        limited_listings(self.guild_id).append(
            {"id": lid, "owner_id": interaction.user.id, "asset_id": int(asset_id), "name": info["name"],
             "rap": int(info.get("rap") or 0), "price_usd": round(price, 2),
             "status": "available", "created": time.time(),
             "tier": (tier or {}).get("name") or ""})
        m.store.save()
        guild = m.bot.get_guild(self.guild_id)
        await _refresh_shop_posts(guild, "limited")
        await interaction.followup.send(
            view=ui.panel("list limited",
                          f"listed **{info['name']}** for **{shop.money(price)}**. your listing id is `{lid}`.",
                          kind="ok"), ephemeral=eph)


class MethodMenu(discord.ui.DynamicItem[discord.ui.Select], template=r"px:paymenu:(?P<gid>\d+)"):
    def __init__(self, guild_id: int = 0):
        opts = [discord.SelectOption(label=METHOD_LABELS[x], value=x,
                                     description="your username or email" if x in USERNAME_METHODS else "your address")
                for x in allowed_methods(guild_id)]
        super().__init__(discord.ui.Select(custom_id=f"px:paymenu:{int(guild_id)}",
                                           placeholder="pick a payment method...", options=opts))
        self.guild_id = int(guild_id)

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["gid"]))

    async def callback(self, interaction: discord.Interaction):
        err = seller_gate(self.guild_id, interaction.user.id)
        if err:
            return await interaction.response.send_message(view=ui.panel("payout setup", err, kind="err"),
                                                           ephemeral=interaction.guild is not None)
        method = (interaction.data.get("values") or [""])[0]
        if method not in allowed_methods(self.guild_id):
            return await interaction.response.send_message(
                view=ui.panel("payout setup", "that payment method doesn't work.", kind="err"),
                ephemeral=interaction.guild is not None)
        await interaction.response.send_modal(PayoutModal(self.guild_id, method))


class PayoutModal(discord.ui.Modal):
    def __init__(self, guild_id: int, method: str, test: bool = False):
        label = METHOD_LABELS.get(method, method)
        super().__init__(title=f"payout // {label}"[:45])
        self.guild_id = int(guild_id)
        self.method = method
        self.test = bool(test)
        self.detail = discord.ui.TextInput(
            label=f"your {label} phone or email" if method == "zelle" else (f"your {label} username or email" if method in USERNAME_METHODS else f"your {label} address"),
            placeholder="phone number or email" if method == "zelle" else ("$yourname" if method == "cashapp" else ("yourname or you@mail.com" if method in USERNAME_METHODS else "paste your address")),
            style=discord.TextStyle.short, required=True, max_length=120)
        self.add_item(self.detail)

    async def on_submit(self, interaction: discord.Interaction):
        eph = interaction.guild is not None
        if self.test:
            err = test_gate(self.guild_id, interaction.user.id)
            if err:
                return await interaction.response.send_message(view=ui.panel("payout setup", err, kind="err"),
                                                               ephemeral=eph)
            return await interaction.response.send_message(
                view=ui.panel("payout setup", "this is the test panel, so payout changes are off. "
                                              "nothing was saved.", kind="warn"), ephemeral=eph)
        err = seller_gate(self.guild_id, interaction.user.id)
        if err:
            return await interaction.response.send_message(view=ui.panel("payout setup", err, kind="err"), ephemeral=eph)
        raw = str(self.detail.value or "").strip()
        if self.method in USERNAME_METHODS:
            detail = raw.lstrip("$").strip() if self.method == "cashapp" else raw
            if len(detail) < 2:
                return await interaction.response.send_message(
                    view=ui.panel("payout setup", "that username doesn't look right. try again.", kind="err"),
                    ephemeral=eph)
        else:
            detail = raw
            if not crypto.valid_address(self.method, detail):
                return await interaction.response.send_message(
                    view=ui.panel("payout setup",
                                  f"that doesn't look like a {crypto.COINS[self.method]['name']} address. try again.",
                                  kind="err"), ephemeral=eph)
        cfg(self.guild_id)["profiles"][str(interaction.user.id)] = {"method": self.method, "detail": detail}
        m.store.save()
        await interaction.response.send_message(
            view=ui.panel("payout setup",
                          f"buyers will pay you with **{METHOD_LABELS[self.method]}** at `{detail}`.", kind="ok"),
            ephemeral=eph)


def robux_panel_extras(guild):
    c = cfg(guild.id)
    if not c.get("enabled", True) or not c.get("robux_enabled"):
        return [], [], []
    avail = [l for l in robux_listings(guild.id) if l.get("status") == "available"]
    lines, opts, btns = [], [], []
    for l in avail:
        name = seller_name(guild, int(l["owner_id"]))
        who = f"{name} ({l['tier']})" if l.get("tier") else name
        lines.append(f"**{int(l.get('amount') or 0):,}** robux // {shop.money(l.get('price_usd'))} // sold by {name}")
        opts.append(discord.SelectOption(
            label=f"{int(l.get('amount') or 0):,} robux"[:100], value=f"proxy:{l['id']}",
            description=f"proxy - {who} // {shop.money(l.get('price_usd'))}"[:100]))
        btns.append(ProxyRobuxButton(l))
    return lines, opts, btns


def limited_panel_extras(guild):
    c = cfg(guild.id)
    if not c.get("enabled", True) or not c.get("limiteds_enabled"):
        return [], [], []
    avail = [l for l in limited_listings(guild.id) if l.get("status") == "available"]
    lines, opts, btns = [], [], []
    for l in avail:
        name = seller_name(guild, int(l["owner_id"]))
        who = f"{name} ({l['tier']})" if l.get("tier") else name
        lines.append(f"**{l.get('name')}** // rap **{int(l.get('rap') or 0):,}** // "
                     f"{shop.money(l.get('price_usd'))} // sold by {name}")
        opts.append(discord.SelectOption(
            label=str(l.get("name"))[:100], value=f"proxy:{l['id']}",
            description=f"proxy - {who} // {shop.money(l.get('price_usd'))}"[:100]))
        btns.append(ProxyLimitedButton(l, guild.id))
    return lines, opts, btns


class ProxyRobuxButton(discord.ui.DynamicItem[discord.ui.Button], template=r"rxb:px:(?P<lid>[a-z0-9]{6})"):
    def __init__(self, listing: dict = None, lid: str = ""):
        lid = str(listing["id"]) if listing else str(lid)
        if listing:
            label = f"{int(listing.get('amount') or 0):,} robux // {shop.money(listing.get('price_usd'))} (proxy)"[:80]
        else:
            label = "proxy robux"
        super().__init__(discord.ui.Button(label=label, style=discord.ButtonStyle.secondary,
                                           custom_id=f"rxb:px:{lid}"))
        self.lid = lid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(lid=match["lid"])

    async def callback(self, interaction: discord.Interaction):
        await start_proxy_order(interaction, self.lid)


class ProxyLimitedButton(discord.ui.DynamicItem[discord.ui.Button], template=r"ltd:px:(?P<lid>[a-z0-9]{6})"):
    def __init__(self, listing: dict = None, guild_id: int = 0, lid: str = ""):
        lid = str(listing["id"]) if listing else str(lid)
        if listing:
            label = f"{str(listing.get('name'))[:52]} // {shop.money(listing.get('price_usd'))} (proxy)"[:80]
        else:
            label = "proxy limited"
        super().__init__(discord.ui.Button(label=label, style=discord.ButtonStyle.secondary,
                                           custom_id=f"ltd:px:{lid}"))
        self.lid = lid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(lid=match["lid"])

    async def callback(self, interaction: discord.Interaction):
        await start_proxy_order(interaction, self.lid)


def order_view(guild, o: dict) -> discord.ui.LayoutView:
    c = cfg(guild.id)
    if o.get("pay_method") or o.get("pay_detail"):
        method = METHOD_LABELS.get(o.get("pay_method"), o.get("pay_method") or "not set")
        detail = o.get("pay_detail") or "not set"
    else:
        prof = profile(guild.id, int(o["seller"])) or {}
        method = METHOD_LABELS.get(prof.get("method"), prof.get("method") or "not set")
        detail = prof.get("detail") or "not set"
    warn = str(c.get("ticket_warning") or DEFAULT_TICKET_WARNING)
    warn = warn.replace("{fee}", order_fee_text(guild, o)).replace("{seller}", f"<@{o['seller']}>")
    warn = warn.replace("{days}", str(warranty_days(guild.id)))
    status = {"open": "waiting for payment", "paid": "payment received // waiting on delivery",
              "done": "sale complete"}[o["status"]]
    rows = [("item", f"**{o['desc']}**"), ("price", f"**{shop.money(o['price'])}**"),
            ("seller", f"<@{o['seller']}>"), ("buyer", f"<@{o['buyer']}>"),
            ("pay with", f"**{method}**"), ("pay to", f"`{detail}`"),
            ("status", status)]
    btns = []
    if o["status"] == "open":
        btns = [MMButton(o["id"]), PaidButton(o["id"])]
    elif o["status"] == "paid":
        btns = [MMButton(o["id"]), ReceivedButton(o["id"])]
    return _view("proxy deal", warn, rows=rows, button_rows=[btns] if btns else [],
                 footer="test ticket // nothing here is real" if o.get("test") else None)


async def open_test_ticket(guild, member):
    sc = shop.cfg(guild.id)
    ttype = {"id": "proxy", "label": "proxy deal", "emoji": "",
             "category": cfg(guild.id).get("ticket_category") or sc.get("category"),
             "welcome": sc.get("welcome"), "color": sc.get("color")}
    channel, problem = await tickets.create_ticket(
        member, reason="proxy // test sample", ttype=ttype,
        answers=[("item", "test // 1,000 robux sample"), ("price", shop.money(10)),
                 ("seller", member.display_name)])
    if problem:
        return None, problem
    oid = _new_id(orders(guild.id))
    o = {"id": oid, "kind": "robux", "listing": "testsample", "desc": "test // 1,000 robux sample",
         "price": 10.0, "buyer": member.id, "seller": member.id, "channel": channel.id,
         "status": "open", "payment_confirmed": False, "created": time.time(), "message": None, "test": True,
         "pay_method": "ltc", "pay_detail": "test address // not a real address", "amount": 1000}
    orders(guild.id)[oid] = o
    t = tickets.ticket_of(channel)
    if t is not None:
        t["proxy_order"] = oid
    m.store.save()
    try:
        msg = await channel.send(view=order_view(guild, o))
        o["message"] = msg.id
        m.store.save()
    except discord.HTTPException:
        pass
    return channel, None


class MMButton(discord.ui.DynamicItem[discord.ui.Button], template=r"px:mm:(?P<oid>[a-z0-9]{6})"):
    def __init__(self, oid: str):
        super().__init__(discord.ui.Button(label="request middleman", style=discord.ButtonStyle.primary,
                                           custom_id=f"px:mm:{oid}"))
        self.oid = oid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["oid"])

    async def callback(self, interaction: discord.Interaction):
        gid, o = _find_order(self.oid)
        if o is None or o["status"] == "done":
            return await interaction.response.send_message("this deal is already finished.", ephemeral=True)
        if interaction.user.id not in (int(o["buyer"]), int(o["seller"])) and not tickets.is_staff(interaction.user):
            return await interaction.response.send_message("only the buyer, the seller or staff can ask for a middleman.",
                                                           ephemeral=True)
        guild = interaction.guild
        pings = []
        ping_role = None
        ping_role_id = int(cfg(guild.id).get("mm_ping_role") or 0)
        if ping_role_id:
            ping_role = guild.get_role(ping_role_id)
        if ping_role is not None:
            pings.append(ping_role.mention)
        else:
            if guild.owner_id:
                pings.append(f"<@{guild.owner_id}>")
            for rid in tickets.cfg(guild.id).get("staff_roles") or []:
                role = guild.get_role(rid)
                if role is not None:
                    pings.append(role.mention)
        view = ui.panel("middleman requested",
                        f"a middleman was requested for this deal. the fee is **{order_fee_text(guild, o)}%** "
                        f"of {shop.money(o['price'])}. hold the item and the payment until they join.")
        await interaction.response.send_message(view=ui.lead(view, " ".join(pings)),
                                                allowed_mentions=discord.AllowedMentions(users=True, roles=True))


class PaidButton(discord.ui.DynamicItem[discord.ui.Button], template=r"px:paid:(?P<oid>[a-z0-9]{6})"):
    def __init__(self, oid: str):
        super().__init__(discord.ui.Button(label="payment received", style=discord.ButtonStyle.success,
                                           custom_id=f"px:paid:{oid}"))
        self.oid = oid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["oid"])

    async def callback(self, interaction: discord.Interaction):
        gid, o = _find_order(self.oid)
        if o is None or o["status"] != "open":
            return await interaction.response.send_message("this deal isn't waiting for payment anymore.", ephemeral=True)
        if interaction.user.id != int(o["seller"]):
            return await interaction.response.send_message("only the seller can confirm the payment.", ephemeral=True)
        o["status"] = "paid"
        o["paid_at"] = time.time()
        o["payment_confirmed"] = True
        m.store.save()
        guild = interaction.guild
        if o["kind"] == "robux":
            how = "send the robux to the buyer's roblox account the normal way, then the buyer presses received."
        else:
            how = "trade the item to the buyer in roblox, then the buyer presses received."
        note = _view("payment received", how, rows=[("item", f"**{o['desc']}**"),
                                                    ("price", f"**{shop.money(o['price'])}**")], kind="ok")
        await interaction.response.edit_message(view=order_view(guild, o))
        try:
            await interaction.channel.send(view=ui.lead(note, f"<@{o['buyer']}>"),
                                           allowed_mentions=discord.AllowedMentions(users=True))
        except discord.HTTPException:
            pass


class ReceivedButton(discord.ui.DynamicItem[discord.ui.Button], template=r"px:recv:(?P<oid>[a-z0-9]{6})"):
    def __init__(self, oid: str):
        super().__init__(discord.ui.Button(label="received", style=discord.ButtonStyle.success,
                                           custom_id=f"px:recv:{oid}"))
        self.oid = oid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["oid"])

    async def callback(self, interaction: discord.Interaction):
        gid, o = _find_order(self.oid)
        if o is None or o["status"] == "done":
            return await interaction.response.send_message("this sale is already complete.", ephemeral=True)
        if interaction.user.id != int(o["buyer"]):
            return await interaction.response.send_message("only the buyer can confirm they received it.", ephemeral=True)
        if not o.get("payment_confirmed"):
            if o["status"] == "paid" and o.get("paid_at"):
                o["payment_confirmed"] = True
                m.store.save()
            else:
                return await interaction.response.send_message("the seller hasn't confirmed your payment yet.", ephemeral=True)
        guild = interaction.guild
        await interaction.response.edit_message(view=order_view(guild, {**o, "status": "done"}))
        await complete_sale(guild, o)


async def complete_sale(guild, o: dict):
    if o.get("status") == "done":
        return
    if not o.get("test") and not o.get("payment_confirmed"):
        if o.get("status") == "paid" and o.get("paid_at"):
            o["payment_confirmed"] = True
        else:
            return
    o["status"] = "done"
    o["done_at"] = time.time()
    if o.get("test"):
        m.store.save()
        ch = guild.get_channel(o["channel"])
        if ch is not None:
            done = _view("sale complete", "this was a test ticket, so nothing was logged and nothing was sold.",
                         rows=[("item", f"**{o['desc']}**"), ("price", f"**{shop.money(o['price'])}**")],
                         button_rows=[[tickets.CloseButton()]], kind="ok")
            try:
                await ch.send(view=done)
            except discord.HTTPException:
                pass
        print(f"Proxy: test sale {o['id']} completed in {guild.name}.")
        return
    kind, l = find_listing(guild.id, o["listing"])
    if l is not None:
        lst = robux_listings(guild.id) if kind == "robux" else limited_listings(guild.id)
        lst[:] = [x for x in lst if str(x.get("id")) != str(o["listing"])]
    sales = m.store.guild(guild.id).setdefault("proxy_sales", [])
    sales.append({"buyer": o["buyer"], "seller": o["seller"], "price": float(o["price"]),
                  "desc": o["desc"], "at": time.time(), "order": o["id"], "kind": o["kind"]})
    del sales[:-500]
    m.store.save()
    ch = guild.get_channel(o["channel"])
    if ch is not None:
        done = _view("sale complete", "this proxy sale is done. thanks for dealing here.",
                     rows=[("item", f"**{o['desc']}**"), ("price", f"**{shop.money(o['price'])}**")],
                     button_rows=[[tickets.CloseButton()]], kind="ok")
        try:
            await ch.send(view=done)
        except discord.HTTPException:
            pass
    if o["kind"] == "robux":
        log_id = robuxshop.cfg(guild.id).get("log_channel") or shop.cfg(guild.id).get("sales_channel")
    else:
        log_id = limiteds.cfg(guild.id).get("log_channel") or shop.cfg(guild.id).get("sales_channel")
    log = guild.get_channel(log_id) if log_id else None
    if log is not None:
        rows = [("item", f"**{o['desc']}**"), ("price", f"**{shop.money(o['price'])}**"),
                ("seller", f"<@{o['seller']}>"), ("buyer", f"<@{o['buyer']}>"),
                ("ticket", f"<#{o['channel']}>")]
        try:
            await log.send(view=_view("sale // proxy", rows=rows, kind="ok"))
        except discord.HTTPException:
            pass
    try:
        import receipts
        await receipts.send_proxy_receipt(guild, o)
    except Exception as ex:
        print(f"Proxy: receipt for sale {o['id']} failed: {ex!r}")
    await _refresh_shop_posts(guild, o["kind"])
    print(f"Proxy: sale {o['id']} ({o['desc']}, {shop.money(o['price'])}) completed in {guild.name}.")


async def start_proxy_order(interaction: discord.Interaction, lid: str):
    guild = interaction.guild
    kind, l = find_listing(guild.id, lid)
    if l is None or l.get("status") != "available":
        return await interaction.response.send_message(
            view=ui.panel("proxy", "that listing isn't for sale anymore.", kind="err"), ephemeral=True)
    c = cfg(guild.id)
    if not c.get("enabled", True):
        return await interaction.response.send_message(
            view=ui.panel("proxy", "proxy selling is off in this server right now.", kind="err"), ephemeral=True)
    if (kind == "robux" and not c.get("robux_enabled")) or (kind == "limited" and not c.get("limiteds_enabled")):
        return await interaction.response.send_message(
            view=ui.panel("proxy", "proxy selling is off for this shop right now.", kind="err"), ephemeral=True)
    if interaction.user.id == int(l["owner_id"]):
        return await interaction.response.send_message(
            view=ui.panel("proxy", "you can't buy your own listing.", kind="err"), ephemeral=True)
    prof = profile(guild.id, int(l["owner_id"]))
    if not prof or not prof.get("detail"):
        return await interaction.response.send_message(
            view=ui.panel("proxy", "the seller hasn't set up their payout method yet, so this can't be bought right now.",
                          kind="err"), ephemeral=True)
    sc = shop.cfg(guild.id)
    ttype = {"id": "proxy", "label": "proxy deal", "emoji": "",
             "category": c.get("ticket_category") or sc.get("category"),
             "welcome": sc.get("welcome"), "color": sc.get("color")}
    problem = tickets.can_open(interaction.user, ttype)
    if problem:
        return await interaction.response.send_message(problem, ephemeral=True)
    await interaction.response.defer(ephemeral=True, thinking=True)
    desc = listing_desc(kind, l)
    price = round(float(l.get("price_usd") or 0), 2)
    channel, problem = await tickets.create_ticket(
        interaction.user, reason=f"proxy // {desc} // {shop.money(price)}", ttype=ttype,
        answers=[("item", desc), ("price", shop.money(price)), ("seller", seller_name(guild, int(l["owner_id"])))])
    if problem:
        return await interaction.followup.send(problem, ephemeral=True)
    seller = guild.get_member(int(l["owner_id"]))
    if seller is not None:
        try:
            await channel.set_permissions(seller, view_channel=True, send_messages=True,
                                          read_message_history=True, attach_files=True, embed_links=True)
        except discord.HTTPException:
            pass
    l["status"] = "reserved"
    oid = _new_id(orders(guild.id))
    o = {"id": oid, "kind": kind, "listing": str(l["id"]), "desc": desc, "price": price,
         "buyer": interaction.user.id, "seller": int(l["owner_id"]), "channel": channel.id,
         "status": "open", "payment_confirmed": False, "created": time.time(), "message": None}
    if kind == "limited":
        o["asset_id"] = int(l.get("asset_id") or 0)
    else:
        o["amount"] = int(l.get("amount") or 0)
    orders(guild.id)[oid] = o
    t = tickets.ticket_of(channel)
    if t is not None:
        t["proxy_order"] = oid
    m.store.save()
    try:
        msg = await channel.send(view=ui.lead(order_view(guild, o), f"<@{o['seller']}>"),
                                 allowed_mentions=discord.AllowedMentions(users=True))
        o["message"] = msg.id
        m.store.save()
    except discord.HTTPException:
        pass
    await _refresh_shop_posts(guild, kind)
    await interaction.followup.send(f"✅ your proxy ticket is open: {channel.mention}", ephemeral=True)


def panel_data(guild_id: int) -> dict:
    c = cfg(guild_id)
    return {"enabled": bool(c.get("enabled", True)),
            "seller_role": int(c.get("seller_role") or 0),
            "robux_enabled": bool(c.get("robux_enabled", True)),
            "limiteds_enabled": bool(c.get("limiteds_enabled", True)),
            "mm_fee_percent": c.get("mm_fee_percent", 2),
            "ticket_category": int(c.get("ticket_category") or 0),
            "pass_channel": int(c.get("pass_channel") or 0),
            "pass_message": int(c.get("pass_message") or 0),
            "mm_ping_role": int(c.get("mm_ping_role") or 0),
            "max_listings": int(c.get("max_listings") or 0),
            "warranty_days": warranty_days(guild_id),
            "payout_methods": allowed_methods(guild_id),
            "tiers": [{"id": str(t.get("id") or ""), "name": t.get("name") or "",
                       "role": int(t.get("role") or 0),
                       "max_listings": int(t.get("max_listings") or 0),
                       "robux": bool(t.get("robux", True)), "limiteds": bool(t.get("limiteds", True)),
                       "fee_percent": t.get("fee_percent"), "line": t.get("line") or ""} for t in tiers(guild_id)],
            "plans": seller_plans(guild_id),
            "instructions_dm": c.get("instructions_dm") or "",
            "poison_warning": c.get("poison_warning") or "",
            "payout_welcome": c.get("payout_welcome") or "",
            "ticket_warning": c.get("ticket_warning") or "",
            "pass_text": c.get("pass_text") or "",
            "pass_line": c.get("pass_line") or "",
            "pass_color": f"#{pass_color(guild_id):06x}",
            "robux_listings": len([l for l in robux_listings(guild_id) if l.get("status") == "available"]),
            "limited_listings": len([l for l in limited_listings(guild_id) if l.get("status") == "available"])}


class Proxy(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module

    @commands.command(name="proxy")
    async def proxy_cmd(self, ctx):
        if ctx.guild is not None:
            if not is_seller(ctx.author):
                return await ctx.send(view=ui.panel(
                    "proxy panel", "you don't have an active seller pass, so there's no proxy panel to send.", kind="err"))
            try:
                await ctx.author.send(view=proxy_panel_view(ctx.guild.id, ctx.author.id))
            except discord.HTTPException:
                return await ctx.send(view=ui.panel(
                    "proxy panel", "i couldn't dm you. open your dms and try again.", kind="err"))
            return await ctx.send(view=ui.panel(
                "proxy panel", "check your dms, your proxy panel is there. everything runs through that panel.", kind="ok"))
        sent = 0
        for guild in list(m.bot.guilds):
            member = guild.get_member(ctx.author.id)
            if member is not None and is_seller(member):
                try:
                    await ctx.author.send(view=proxy_panel_view(guild.id, ctx.author.id))
                    sent += 1
                except discord.HTTPException:
                    pass
        if not sent:
            return await ctx.send(view=ui.panel(
                "proxy panel", "you don't have an active seller pass in any server i'm in.", kind="err"))
        await ctx.send(view=ui.panel(
            "proxy panel", "sent. everything runs through the panel in your dms.", kind="ok"))

    @commands.command(name="rank")
    @commands.guild_only()
    async def rank_cmd(self, ctx, member: discord.Member = None, *, tier_name: str = None):
        if not (owners.is_helper(ctx.author) or await m.bot.is_owner(ctx.author)):
            return await ctx.send(view=ui.panel("rank", "only the owner and bot helpers can change seller ranks.", kind="err"))
        if member is None:
            return await ctx.send(view=ui.panel(
                "rank", f"usage; `{m.PREFIX}rank @user <tier>`, `{m.PREFIX}rank @user off`, or `{m.PREFIX}rank @user` to see their tier.", kind="err"))
        tier_list = tiers(ctx.guild.id)
        if tier_name is None:
            cur = member_tier(member)
            if cur is None:
                return await ctx.send(view=ui.panel("rank", f"**{member.display_name}** doesn't have a seller tier."))
            return await ctx.send(view=ui.panel(
                "rank", f"**{member.display_name}** is on the **{cur.get('name') or 'seller'}** seller tier."))
        want = tier_name.strip().lower()
        if want == "off":
            removed = 0
            for t in tier_list:
                role = ctx.guild.get_role(int(t.get("role") or 0))
                if role is not None and role in member.roles:
                    try:
                        await member.remove_roles(role, reason="Seller rank removed")
                        removed += 1
                    except discord.HTTPException:
                        pass
            if not removed:
                return await ctx.send(view=ui.panel("rank", f"**{member.display_name}** doesn't have a seller tier to take off."))
            return await ctx.send(view=ui.panel(
                "rank", f"took the seller tier off **{member.display_name}**. they can't list until they get a pass again.", kind="ok"))
        match = next((t for t in tier_list if (t.get("name") or "").strip().lower() == want), None)
        if match is None:
            names = ", ".join(f"**{t.get('name') or 'seller'}**" for t in tier_list) or "none are set up"
            return await ctx.send(view=ui.panel(
                "rank", f"there's no seller tier called **{tier_name.strip()}**. tiers here: {names}.", kind="err"))
        role = ctx.guild.get_role(int(match.get("role") or 0))
        if role is None:
            return await ctx.send(view=ui.panel("rank", "that tier's role is gone. pick another role for it in the app.", kind="err"))
        me = ctx.guild.me
        if role.managed or (me is not None and me.top_role is not None and role >= me.top_role):
            return await ctx.send(view=ui.panel("rank", "i can't manage that tier's role, it's at or above mine.", kind="err"))
        had_it = role in member.roles
        for t in tier_list:
            if t is match:
                continue
            other = ctx.guild.get_role(int(t.get("role") or 0))
            if other is not None and other in member.roles:
                try:
                    await member.remove_roles(other, reason="Seller rank changed")
                except discord.HTTPException:
                    pass
        if not had_it:
            try:
                await member.add_roles(role, reason="Seller rank")
            except discord.HTTPException as ex:
                return await ctx.send(view=ui.panel("rank", f"couldn't give them that role: {ex.text or ex}", kind="err"))
        sent = await on_seller_role_granted(ctx.guild, member, role.id)
        if sent is False:
            return await ctx.send(view=ui.panel(
                "rank", f"**{member.display_name}** is now on the **{match.get('name') or 'seller'}** seller tier, "
                        f"but i couldn't dm them the panel. have them open their dms and type `,proxy` in the server.",
                kind="err"))
        return await ctx.send(view=ui.panel(
            "rank", f"**{member.display_name}** is now on the **{match.get('name') or 'seller'}** seller tier. "
                    f"this is a staff grant, so there's no timer on it.", kind="ok"))

    @commands.command(name="passpanel", aliases=["passpost"])
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def passpanel_cmd(self, ctx, channel: discord.TextChannel = None):
        if not seller_plans(ctx.guild.id):
            return await ctx.send(view=ui.panel(
                "seller pass", "there are no pass plans yet. add a tier and a plan on the seller pass tab in the app first.", kind="err"))
        channel = channel or ctx.guild.get_channel(cfg(ctx.guild.id).get("pass_channel") or 0) or ctx.channel
        try:
            await post_pass_post(ctx.guild, channel)
        except discord.HTTPException as e:
            return await ctx.send(view=ui.panel("seller pass", f"couldn't post there: {e.text or e}", kind="err"))
        if channel != ctx.channel:
            await ctx.send(view=ui.panel("seller pass", f"posted the seller pass post in {channel.mention}.", kind="ok"))
