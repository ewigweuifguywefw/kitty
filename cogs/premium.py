import time

import discord
from discord.ext import commands, tasks

import owners
import ui

m = None

DEFAULT_LOCKED = ["roblox", "tiktok", "instagram", "twitch", "x", "steam", "youtube", "mourn", "quote", "indie"]
FEATURES = {"indie": "Indie game digest", "ai": "AI chat replies"}


def conf() -> dict:
    c = m.store.data.setdefault("premium", {})
    c.setdefault("home", None)
    c.setdefault("role", None)
    c.setdefault("days", 30)
    c.setdefault("remind_days", 3)
    c.setdefault("max_servers", 1)
    c.setdefault("renew_channel", None)
    c.setdefault("locked", list(DEFAULT_LOCKED))
    c.setdefault("features", {k: True for k in FEATURES})
    c.setdefault("subs", {})
    c.setdefault("links", {})
    return c


def home_guild():
    c = conf()
    return m.bot.get_guild(int(c["home"])) if c["home"] else None


def premium_role():
    g, c = home_guild(), conf()
    return g.get_role(int(c["role"])) if g and c["role"] else None


def configured() -> bool:
    return premium_role() is not None


def is_premium(user_id: int) -> bool:
    if not configured():
        return False
    if int(user_id) in owners.helpers():
        return True
    member = home_guild().get_member(int(user_id))
    return bool(member and premium_role() in member.roles)


def why_premium(guild: discord.Guild):
    if not configured():
        return "premium isn't set up, so nothing is locked"
    c = conf()
    if guild.id == int(c["home"]):
        return "it's the home server"
    if guild.owner_id and is_premium(guild.owner_id):
        return "the owner has premium"
    uid = c["links"].get(str(guild.id))
    if uid and is_premium(uid):
        return f"activated by <@{uid}>"
    return None


def guild_premium(guild) -> bool:
    return guild is None or why_premium(guild) is not None


def feature_ok(guild_id: int, key: str) -> bool:
    if not configured() or not conf()["features"].get(key):
        return True
    return guild_premium(m.bot.get_guild(int(guild_id)))


def locked(command) -> bool:
    root = command.root_parent or command
    return root.name in conf()["locked"]


def until_of(user_id: int):
    s = conf()["subs"].get(str(user_id))
    return s["until"] if s else None


def servers_of(user_id: int) -> list:
    return [int(g) for g, u in conf()["links"].items() if int(u) == int(user_id)]


async def extend(user_id: int, days: float, reason: str = "") -> float:
    c = conf()
    sub = c["subs"].setdefault(str(user_id), {"until": 0, "reminded": False})
    sub["until"] = max(time.time(), sub["until"]) + days * 86400
    sub["reminded"] = False
    m.store.save()
    role, home = premium_role(), home_guild()
    member = home.get_member(int(user_id)) if home else None
    if role and member and role not in member.roles:
        try:
            await member.add_roles(role, reason=reason or "Premium")
        except discord.HTTPException as e:
            print(f"Premium: couldn't give the role to {member}: {e}")
    return sub["until"]


async def end(user_id: int, reason: str = "Premium ended"):
    c = conf()
    c["subs"].pop(str(user_id), None)
    for g in servers_of(user_id):
        c["links"].pop(str(g), None)
    m.store.save()
    role, home = premium_role(), home_guild()
    member = home.get_member(int(user_id)) if home else None
    if role and member and role in member.roles:
        try:
            await member.remove_roles(role, reason=reason)
        except discord.HTTPException as e:
            print(f"Premium: couldn't take the role from {member}: {e}")


async def on_purchase(guild: discord.Guild, user_id: int, item: dict, test: bool):
    if not configured() or guild.id != int(conf()["home"]):
        return None
    if not item.get("role") or int(item["role"]) != int(conf()["role"]):
        return None
    if test:
        return None
    until = await extend(user_id, conf()["days"], "Premium bought in the shop")
    print(f"Premium: {user_id} bought {conf()['days']} days, now until {time.strftime('%d %b %Y', time.localtime(until))}.")
    return until


def _renew_hint() -> str:
    c, home = conf(), home_guild()
    ch = home.get_channel(int(c["renew_channel"])) if home and c["renew_channel"] else None
    return f"renew in {ch.mention} (**{home.name}**)" if ch else f"renew in **{home.name}**'s shop" if home else ""


async def _dm(user_id: int, title: str, text: str):
    user = m.bot.get_user(int(user_id))
    if user is None:
        return
    try:
        await user.send(view=ui.card(title, text))
    except discord.HTTPException:
        pass


class Premium(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        m.bot.add_check(self.gate)
        if not self.expiry.is_running():
            self.expiry.start()

    def cog_unload(self):
        m.bot.remove_check(self.gate)
        self.expiry.cancel()

    async def gate(self, ctx) -> bool:
        if ctx.command is None or not configured() or not locked(ctx.command):
            return True
        inter = getattr(ctx, "interaction", None)
        if inter is not None and inter.is_user_integration() and not inter.is_guild_integration():
            if is_premium(ctx.author.id):
                return True
            home = home_guild()
            raise commands.CheckFailure(f"using `/{(ctx.command.root_parent or ctx.command).name}` outside "
                                        f"servers with the bot is a premium feature. get premium in **{home.name}**.")
        if ctx.guild is None or guild_premium(ctx.guild):
            return True
        home = home_guild()
        raise commands.CheckFailure(
            f"`{m.PREFIX}{(ctx.command.root_parent or ctx.command).name}` is a premium feature. "
            f"the server owner can get premium in **{home.name}**, then use `{m.PREFIX}premium activate` here.")

    @tasks.loop(minutes=10)
    async def expiry(self):
        if not configured():
            return
        c, now = conf(), time.time()
        for uid, sub in list(c["subs"].items()):
            left = sub["until"] - now
            if left <= 0:
                await end(int(uid), "Premium ran out")
                await _dm(uid, "premium ended", f"your premium ran out, so the premium features are off now.\n{_renew_hint()}")
                print(f"Premium: {uid} ran out.")
            elif left <= c["remind_days"] * 86400 and not sub.get("reminded"):
                sub["reminded"] = True
                m.store.save()
                await _dm(uid, "premium ends soon",
                          f"your premium ends <t:{int(sub['until'])}:R> (<t:{int(sub['until'])}:D>).\n"
                          f"{_renew_hint()}: buying again adds {c['days']} days on top of what's left.")

    @expiry.before_loop
    async def _ready(self):
        await m.bot.wait_until_ready()

    @expiry.error
    async def _err(self, error):
        print(f"Premium loop error: {error!r}")

    @commands.group(name="premium", aliases=["prem"], invoke_without_command=True)
    async def premium(self, ctx):
        c = conf()
        if not configured():
            return await m.err(ctx, "premium isn't set up yet (app → community → shop → premium).", title="premium")
        lines = []
        until = until_of(ctx.author.id)
        if is_premium(ctx.author.id):
            lines.append("you; premium " + (f"until <t:{int(until)}:D> (<t:{int(until)}:R>)" if until else "(no end date)"))
            mine = [m.bot.get_guild(g) for g in servers_of(ctx.author.id)]
            lines.append(f"activated; {', '.join(g.name for g in mine if g) or 'none'} ({len(mine)}/{c['max_servers']})")
        else:
            lines.append(f"you; not premium // get it in **{home_guild().name}**")
        if ctx.guild:
            why = why_premium(ctx.guild)
            lines.append(f"this server; {'premium // ' + why if why else 'not premium'}")
        if c["locked"]:
            lines.append("premium commands; " + ", ".join(f"`{m.PREFIX}{n}`" for n in c["locked"][:25]))
        feats = [FEATURES[k].lower() for k, v in c["features"].items() if v and k in FEATURES]
        if feats:
            lines.append("premium features; " + ", ".join(feats))
        lines.append(f"\n`{m.PREFIX}premium activate` // `{m.PREFIX}premium deactivate`")
        await m.safe_send(ctx, view=ui.card("premium", "\n".join(lines)),
                          allowed_mentions=discord.AllowedMentions.none())

    @premium.command(name="activate")
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def activate(self, ctx):
        c = conf()
        if not configured():
            return await m.err(ctx, "premium isn't set up yet.", title="premium")
        if not is_premium(ctx.author.id):
            return await m.err(ctx, f"you need premium first. get it in **{home_guild().name}**.", title="premium")
        why = why_premium(ctx.guild)
        if why:
            return await m.ok(ctx, f"this server already has premium ({why}).", title="premium")
        mine = servers_of(ctx.author.id)
        if len(mine) >= c["max_servers"] and int(ctx.author.id) not in owners.helpers():
            names = ", ".join(g.name for g in (m.bot.get_guild(x) for x in mine) if g) or "another server"
            return await m.err(ctx, f"your premium is already on in {names} ({len(mine)}/{c['max_servers']}). "
                                    f"use `{m.PREFIX}premium deactivate` there first.", title="premium")
        c["links"][str(ctx.guild.id)] = ctx.author.id
        m.store.save()
        await m.ok(ctx, "premium is on in this server. thanks for the support.", title="premium")

    @premium.command(name="deactivate")
    @commands.guild_only()
    async def deactivate(self, ctx):
        c = conf()
        uid = c["links"].get(str(ctx.guild.id))
        if not uid:
            return await m.err(ctx, "premium wasn't activated here.", title="premium")
        if int(uid) != ctx.author.id and not ctx.author.guild_permissions.manage_guild and ctx.author.id not in owners.helpers():
            return await m.err(ctx, "only the person who activated it or someone with manage server can.", title="premium")
        c["links"].pop(str(ctx.guild.id), None)
        m.store.save()
        await m.ok(ctx, "premium is off in this server. it can be activated somewhere else now.", title="premium")

    def _home_staff(self, ctx) -> bool:
        return (ctx.author.id in owners.helpers() or
                (ctx.guild is not None and str(ctx.guild.id) == str(conf()["home"]) and ctx.author.guild_permissions.manage_guild))

    @premium.command(name="give")
    async def give(self, ctx, user: discord.User, days: int = None):
        if not self._home_staff(ctx):
            return await m.err(ctx, "only staff in the home server can give premium.", title="premium")
        if not configured():
            return await m.err(ctx, "premium isn't set up yet.", title="premium")
        days = conf()["days"] if days is None else max(1, min(3650, days))
        until = await extend(user.id, days, f"Given by {ctx.author}")
        await m.ok(ctx, f"{user.mention} has premium until <t:{int(until)}:D>.", title="premium")

    @premium.command(name="remove")
    async def remove(self, ctx, user: discord.User):
        if not self._home_staff(ctx):
            return await m.err(ctx, "only staff in the home server can remove premium.", title="premium")
        await end(user.id, f"Removed by {ctx.author}")
        await m.ok(ctx, f"{user.mention} doesn't have premium anymore.", title="premium")

    @premium.command(name="list")
    async def list_(self, ctx):
        if not self._home_staff(ctx):
            return await m.err(ctx, "only staff in the home server can see this.", title="premium")
        role = premium_role()
        if role is None:
            return await m.err(ctx, "premium isn't set up yet.", title="premium")
        rows = []
        for member in role.members[:40]:
            until = until_of(member.id)
            rows.append(f"{member.mention} // " + (f"until <t:{int(until)}:D>" if until else "no end date")
                        + (f" // {len(servers_of(member.id))} server(s)" if servers_of(member.id) else ""))
        await m.safe_send(ctx, view=ui.card(f"premium // {len(role.members)}", "\n".join(rows) or "nobody yet."),
                          allowed_mentions=discord.AllowedMentions.none())
