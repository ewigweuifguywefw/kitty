import asyncio
import time
from collections import defaultdict, deque
from datetime import timedelta

import discord
from discord.ext import commands

import owners
import ui

m = None

ACTIONS = {
    "channel_delete": ("deleting channels", 2),
    "channel_create": ("creating channels", 4),
    "role_delete": ("deleting roles", 2),
    "role_create": ("creating roles", 4),
    "role_perms": ("giving roles dangerous permissions", 2),
    "ban": ("banning members", 3),
    "kick": ("kicking members", 4),
    "webhook_create": ("creating webhooks", 3),
    "server_edit": ("changing the server's name or icon", 2),
    "everyone_ping": ("pinging @everyone / @here", 2),
    "dangerous_grant": ("giving members roles with dangerous permissions", 3),
}
INSTANT = {
    "bot_add": "adding a bot",
    "admin_grant": "giving a member Administrator",
    "admin_role": "making a role Administrator",
    "vanity": "changing the vanity link",
    "prune": "pruning members",
}
DANGEROUS = ("administrator", "manage_guild", "manage_channels", "manage_roles", "ban_members",
             "kick_members", "manage_webhooks", "moderate_members", "mention_everyone")

_seen = defaultdict(deque)
_caught = {}


def cfg(guild_id: int) -> dict:
    import modtools
    an = modtools.cfg(guild_id)["antinuke"]
    an.setdefault("enabled", False)
    an.setdefault("seconds", 60)
    an.setdefault("punishment", "strip")
    an.setdefault("auto_restore", False)
    an.setdefault("restore_minutes", 15)
    an.setdefault("cleanup", True)
    an.setdefault("limits", {})
    for k, (_, n) in ACTIONS.items():
        an["limits"].setdefault(k, n)
    an.setdefault("instant", {k: True for k in INSTANT})
    for k in INSTANT:
        an["instant"].setdefault(k, True)
    an.setdefault("trusted", [])
    if an.get("whitelist"):
        for uid in an.pop("whitelist"):
            if uid not in an["trusted"]:
                an["trusted"].append(uid)
    an.setdefault("auto_panic", True)
    an.setdefault("panic", {"active": False, "since": 0, "by": None, "invites_paused": False})
    return an


def trust_level(guild: discord.Guild, user_id: int) -> str:
    if user_id in (guild.owner_id, m.bot.user.id) or owners.is_helper(user_id):
        return "owner"
    if user_id in cfg(guild.id)["trusted"]:
        return "trusted"
    return "watched"


def panicking(guild_id: int) -> bool:
    return bool(cfg(guild_id)["panic"].get("active"))


def _perms(obj):
    p = getattr(obj, "permissions", None)
    return p if isinstance(p, discord.Permissions) else None


def classify(entry: discord.AuditLogEntry):
    A = discord.AuditLogAction
    a = entry.action
    simple = {A.channel_delete: "channel_delete", A.channel_create: "channel_create", A.role_delete: "role_delete",
              A.role_create: "role_create", A.ban: "ban", A.kick: "kick", A.webhook_create: "webhook_create",
              A.member_prune: "prune", A.bot_add: "bot_add"}
    if a in simple:
        return simple[a], None
    try:
        if a == A.role_update:
            before, after = _perms(entry.before), _perms(entry.after)
            if after is None:
                return None, None
            if after.administrator and not (before and before.administrator):
                return "admin_role", before
            gained = [p for p in DANGEROUS if getattr(after, p) and not (before and getattr(before, p))]
            return ("role_perms", before) if gained else (None, None)
        if a == A.member_role_update:
            added = [r for r in (getattr(entry.after, "roles", None) or []) if isinstance(r, discord.Role)]
            if any(r.permissions.administrator for r in added):
                return "admin_grant", added
            if any(any(getattr(r.permissions, p) for p in DANGEROUS) for r in added):
                return "dangerous_grant", added
            return None, None
        if a == A.guild_update:
            if getattr(entry.before, "vanity_url_code", None) != getattr(entry.after, "vanity_url_code", None) \
                    and hasattr(entry.after, "vanity_url_code"):
                return "vanity", getattr(entry.before, "vanity_url_code", None)
            if any(hasattr(entry.after, k) for k in ("name", "icon", "banner")):
                return "server_edit", None
    except (AttributeError, TypeError, ValueError):
        pass
    return None, None


async def on_audit(entry: discord.AuditLogEntry):
    guild = entry.guild
    an = cfg(guild.id)
    if not an["enabled"] and not panicking(guild.id):
        return
    key, extra = classify(entry)
    if key is None or not entry.user_id:
        return
    uid = entry.user_id
    if trust_level(guild, uid) != "watched":
        return
    if key in INSTANT:
        if an["instant"].get(key) or panicking(guild.id):
            await revert(guild, entry, key, extra)
            return await caught(guild, uid, f"{INSTANT[key]} (blocked on the first try)")
        return
    if panicking(guild.id):
        return await caught(guild, uid, f"{ACTIONS[key][0]} during panic mode")
    if count(guild.id, uid, key, an):
        await caught(guild, uid, f"{ACTIONS[key][0]} too fast ({an['limits'][key]} in {an['seconds']}s)")


def count(guild_id, uid, key, an) -> bool:
    limit = int(an["limits"].get(key) or ACTIONS[key][1])
    now = time.time()
    dq = _seen[(guild_id, uid, key)]
    dq.append(now)
    while dq and now - dq[0] > an["seconds"]:
        dq.popleft()
    return len(dq) >= limit


async def on_message(message: discord.Message):
    if message.guild is None or not message.mention_everyone or message.author.bot:
        return
    guild, an = message.guild, cfg(message.guild.id)
    if not an["enabled"] or trust_level(guild, message.author.id) != "watched":
        return
    if count(guild.id, message.author.id, "everyone_ping", an):
        try:
            await message.delete()
        except discord.HTTPException:
            pass
        await caught(guild, message.author.id, f"{ACTIONS['everyone_ping'][0]} too fast")


async def revert(guild: discord.Guild, entry, key: str, extra):
    why = "Antinuke: blocked"
    try:
        if key == "bot_add":
            bot_member = guild.get_member(getattr(entry.target, "id", 0))
            if bot_member and bot_member.bot:
                await bot_member.kick(reason=f"{why} (added by {entry.user_id})")
        elif key == "admin_grant":
            target = guild.get_member(getattr(entry.target, "id", 0))
            roles = [r for r in (extra or []) if isinstance(r, discord.Role) and r < guild.me.top_role]
            if target and roles:
                await target.remove_roles(*roles, reason=why)
        elif key == "admin_role":
            role = guild.get_role(getattr(entry.target, "id", 0))
            if role and role < guild.me.top_role:
                await role.edit(permissions=extra or discord.Permissions.none(), reason=why)
        elif key == "vanity" and extra:
            await guild.edit(vanity_code=extra, reason=why)
    except discord.HTTPException as ex:
        print(f"Antinuke couldn't revert {key} in {guild.name}: {ex}")


async def punish(guild: discord.Guild, user_id: int, what: str) -> str:
    an = cfg(guild.id)
    member = guild.get_member(user_id)
    if member is None:
        return "they already left the server"
    if not m.bot_outranks(member):
        return "**couldn't stop them: their role is above the bot's.** move the bot's role to the top!"
    try:
        if an["punishment"] == "ban":
            await guild.ban(member, reason=f"Antinuke: {what}", delete_message_seconds=0)
            return "banned"
        if an["punishment"] == "kick" or member.bot:
            await guild.kick(member, reason=f"Antinuke: {what}")
            return "kicked" + (" (it's a bot)" if member.bot and an["punishment"] != "kick" else "")
        strip = [r for r in member.roles if not r.is_default() and not r.managed and r < guild.me.top_role
                 and any(getattr(r.permissions, p) for p in DANGEROUS)]
        if any(r.managed and any(getattr(r.permissions, p) for p in DANGEROUS) for r in member.roles):
            await guild.kick(member, reason=f"Antinuke: {what}")
            return "kicked (their role comes from an app and can't be removed)"
        if strip:
            await member.remove_roles(*strip, reason=f"Antinuke: {what}")
        try:
            await member.timeout(timedelta(hours=1), reason=f"Antinuke: {what}")
        except discord.HTTPException:
            pass
        return f"stripped of {len(strip)} role{'s' if len(strip) != 1 else ''} with dangerous permissions and timed out for an hour"
    except discord.HTTPException as e:
        return f"punishment failed: {e.text or e}"


async def caught(guild: discord.Guild, user_id: int, what: str):
    key = (guild.id, user_id)
    if time.time() - _caught.get(key, 0) < 60:
        return
    _caught[key] = time.time()
    an = cfg(guild.id)
    result = await punish(guild, user_id, what)
    steps = [result]
    if an.get("auto_panic") and not panicking(guild.id):
        await panic(guild, True, by=None, reason=f"antinuke caught <@{user_id}>")
        steps.append("panic mode is on")
    if an.get("auto_restore"):
        steps.append("undoing their bans and rebuilding deleted channels")
        import restore
        asyncio.create_task(restore.auto_undo(guild, user_id, what))
    if an.get("cleanup", True):
        asyncio.create_task(cleanup(guild, user_id, int(an.get("restore_minutes") or 15)))
        steps.append("deleting what they created")
    who = f"<@{user_id}> (`{user_id}`)"
    print(f"Antinuke in {guild.name}: {user_id} {what} -> {result}")
    import modtools
    await modtools.log(guild, "actions", "antinuke triggered", f"{who} was caught {what}.\n" + "\n".join(f"- {s}" for s in steps), m.RED)
    if guild.owner:
        hint = "" if an.get("auto_restore") else f"\nundo the damage with `{m.PREFIX}restore` in the server."
        off = f"\n`{m.PREFIX}panic off` when it's safe." if panicking(guild.id) else ""
        try:
            await guild.owner.send(view=ui.card("antinuke triggered", f"**{guild.name}**: {who} was caught {what}.\n\n"
                                                 + "\n".join(f"- {s}" for s in steps) + hint + off, kind="err", icon_name="shield"))
        except discord.HTTPException:
            pass


async def cleanup(guild: discord.Guild, user_id: int, minutes: int):
    A = discord.AuditLogAction
    cut = discord.utils.utcnow() - timedelta(minutes=minutes)
    removed = 0
    try:
        async for e in guild.audit_logs(limit=100, user=discord.Object(id=user_id), after=cut):
            tid = getattr(e.target, "id", None)
            try:
                if e.action == A.channel_create and (ch := guild.get_channel(tid)):
                    await ch.delete(reason="Antinuke cleanup"); removed += 1
                elif e.action == A.role_create and (r := guild.get_role(tid)) and r < guild.me.top_role:
                    await r.delete(reason="Antinuke cleanup"); removed += 1
                elif e.action == A.webhook_create:
                    for wh in await guild.webhooks():
                        if wh.id == tid:
                            await wh.delete(reason="Antinuke cleanup"); removed += 1
            except discord.HTTPException:
                pass
    except discord.HTTPException as ex:
        print(f"Antinuke cleanup in {guild.name} failed: {ex}")
    if removed:
        import modtools
        await modtools.log(guild, "actions", "antinuke cleanup", f"deleted {removed} thing{'s' if removed != 1 else ''} <@{user_id}> created.", m.GREEN)


async def panic(guild: discord.Guild, on: bool, by=None, reason: str = "") -> dict:
    import modtools
    p = cfg(guild.id)["panic"]
    out = {"channels": 0, "invites": False}
    if on:
        if p.get("active"):
            return out
        p.update(active=True, since=time.time(), by=getattr(by, "id", None), reason=reason[:200])
        m.store.save()
        out["channels"] = await modtools.lockdown(guild, True, f"Panic mode: {reason or by}")
        if "INVITES_DISABLED" not in guild.features:
            try:
                await guild.edit(invites_disabled=True, reason="Panic mode")
                p["invites_paused"] = out["invites"] = True
            except Exception as ex:
                print(f"Panic mode couldn't pause invites in {guild.name}: {ex!r}")
        await modtools.log(guild, "actions", "panic mode on", f"{out['channels']} channels locked"
                           + (", invites paused" if out["invites"] else "") + f". {reason or ''}\n`{m.PREFIX}panic off` to undo.", m.RED)
    else:
        if not p.get("active"):
            return out
        out["channels"] = await modtools.lockdown(guild, False, "Panic mode off")
        if p.get("invites_paused"):
            try:
                await guild.edit(invites_disabled=False, reason="Panic mode off")
                out["invites"] = True
            except Exception as ex:
                print(f"Panic mode couldn't turn invites back on in {guild.name}: {ex!r}")
        p.update(active=False, since=0, by=None, invites_paused=False, reason="")
        await modtools.log(guild, "actions", "panic mode off", f"{out['channels']} channels unlocked"
                           + (", invites back on" if out["invites"] else "") + f". by {getattr(by, 'mention', 'the app')}", m.GREEN)
    m.store.save()
    return out


def info(guild: discord.Guild) -> dict:
    an = cfg(guild.id)
    p = an["panic"]
    trusted = []
    for uid in an["trusted"]:
        mem = guild.get_member(int(uid))
        trusted.append({"id": str(uid), "name": str(mem) if mem else f"left ({uid})", "avatar": mem.display_avatar.url if mem else ""})
    return {"enabled": an["enabled"], "seconds": an["seconds"], "punishment": an["punishment"],
            "auto_restore": an["auto_restore"], "restore_minutes": an["restore_minutes"], "cleanup": an["cleanup"],
            "auto_panic": an["auto_panic"], "limits": an["limits"], "instant": an["instant"],
            "actions": {k: v[0] for k, v in ACTIONS.items()}, "instant_names": INSTANT, "trusted": trusted,
            "panic": {"active": bool(p.get("active")), "since": int(p.get("since") or 0), "reason": p.get("reason", ""),
                      "invites": bool(p.get("invites_paused"))},
            "bot_top": guild.me.top_role.position >= max((r.position for r in guild.roles), default=0) - 1}


def _can_panic(member) -> bool:
    return (member.id == member.guild.owner_id or owners.is_helper(member) or member.guild_permissions.administrator
            or member.id in cfg(member.guild.id)["trusted"])


class Antinuke(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module

    @commands.Cog.listener()
    async def on_message(self, message):
        await on_message(message)

    @commands.group(name="panic", invoke_without_command=True)
    @commands.guild_only()
    async def panic_cmd(self, ctx, *, reason: str = ""):
        if reason.strip().lower() in ("off", "stop", "end"):
            return await self.panic_off(ctx)
        if not _can_panic(ctx.author):
            return await m.err(ctx, "only the owner, admins and trusted people can start panic mode.", title="panic")
        out = await panic(ctx.guild, True, ctx.author, reason or f"started by {ctx.author}")
        await m.warn(ctx, f"{out['channels']} channels locked" + (", invites paused" if out["invites"] else "")
                     + f". any risky action by someone who isn't trusted gets punished right away.\n`{m.PREFIX}panic off` when it's safe.",
                     title="panic mode on")

    @panic_cmd.command(name="off")
    async def panic_off(self, ctx):
        if not _can_panic(ctx.author):
            return await m.err(ctx, "only the owner, admins and trusted people can end panic mode.", title="panic")
        if not panicking(ctx.guild.id):
            return await m.note(ctx, "panic mode isn't on.", title="panic")
        out = await panic(ctx.guild, False, ctx.author)
        await m.ok(ctx, f"{out['channels']} channels unlocked" + (", invites back on" if out["invites"] else "") + ".",
                   title="panic mode off")

    @commands.command(name="trust")
    @commands.guild_only()
    async def trust_cmd(self, ctx, user: discord.User):
        if ctx.author.id != ctx.guild.owner_id and not owners.is_helper(ctx.author):
            return await m.err(ctx, "only the server owner can choose who's trusted.", title="antinuke")
        t = cfg(ctx.guild.id)["trusted"]
        if user.id not in t:
            t.append(user.id)
            m.store.save()
        await m.ok(ctx, f"{user.mention} is trusted: antinuke won't stop them.", title="antinuke")

    @commands.command(name="untrust")
    @commands.guild_only()
    async def untrust_cmd(self, ctx, user: discord.User):
        if ctx.author.id != ctx.guild.owner_id and not owners.is_helper(ctx.author):
            return await m.err(ctx, "only the server owner can choose who's trusted.", title="antinuke")
        t = cfg(ctx.guild.id)["trusted"]
        if user.id in t:
            t.remove(user.id)
            m.store.save()
        await m.ok(ctx, f"{user.mention} isn't trusted anymore: limits apply to them.", title="antinuke")

    @commands.command(name="trusted", aliases=["antinuke"])
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def trusted_cmd(self, ctx):
        an = cfg(ctx.guild.id)
        lim = "\n" + "\n".join(f"-# {ACTIONS[k][0]}; {n}" for k, n in an["limits"].items() if k in ACTIONS)
        inst = ", ".join(v for k, v in INSTANT.items() if an["instant"].get(k)) or "none"
        rows = [("status", ("on" if an["enabled"] else "off") + (" // panic mode is on" if panicking(ctx.guild.id) else "")),
                ("window", f"{an['seconds']}s"), ("limits", lim), ("blocked on the first try", inst),
                ("punishment", {"strip": "strip dangerous roles + 1h timeout", "kick": "kick", "ban": "ban"}[an["punishment"]]),
                ("after", ", ".join(x for x, on in (("panic mode", an["auto_panic"]), ("undo the damage", an["auto_restore"]),
                                                   ("delete what they made", an["cleanup"])) if on) or "nothing else"),
                ("trusted", " ".join(f"<@{u}>" for u in an["trusted"]) or "only the owner")]
        await m.safe_send(ctx, view=ui.panel("antinuke", rows=rows, icon_name="shield",
                                            footer=f"{m.PREFIX}trust / {m.PREFIX}untrust @user // {m.PREFIX}panic // change limits in the app's security page"),
                          allowed_mentions=discord.AllowedMentions.none())
