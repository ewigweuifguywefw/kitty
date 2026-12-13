
import asyncio
import copy
import re
import time
from collections import defaultdict, deque
from datetime import timedelta
from typing import Optional, Union

import discord

import style
import ui
from discord.ext import commands

FLAG_BADGES = (
    ("staff", "discord staff"),
    ("partner", "partner"),
    ("hypesquad", "hypesquad events"),
    ("early_supporter", "early supporter"),
    ("bug_hunter", "bug hunter"),
    ("bug_hunter_level_2", "bug hunter lvl 2"),
    ("verified_bot_developer", "bot dev"),
    ("active_developer", "active dev"),
    ("discord_certified_moderator", "mod alumni"),
)

BADGE_EMOJI = {
    "bot": "kitty_bot",
    "owner": "kitty_owner",
    "discord staff": "kitty_staff",
    "partner": "kitty_partner",
    "early supporter": "kitty_supporter",
    "active dev": "kitty_dev",
    "bot dev": "kitty_botdev",
    "bug hunter": "kitty_bughunter",
    "mod alumni": "kitty_mod",
    "booster": "kitty_booster",
    "timed out": "kitty_timeout",
    "jailed": "kitty_jailed",
}


async def refresh_app_emojis(bot, max_age=300):
    if bot is None:
        return
    now = time.time()
    cache = getattr(bot, "app_emoji_by_name", None)
    at = getattr(bot, "app_emoji_cache_at", 0)
    if cache and now - at < max_age:
        return
    try:
        emojis = await bot.fetch_application_emojis()
    except Exception:
        return
    bot.app_emoji_by_name = {e.name: str(e) for e in emojis}
    bot.app_emoji_cache_at = now


def badge_mark(bot, tag, fallback=""):
    name = BADGE_EMOJI.get(tag)
    if name and bot is not None:
        cache = getattr(bot, "app_emoji_by_name", None) or {}
        mark = cache.get(name)
        if mark:
            return mark
    return fallback

DEFAULTS = {
    "modlog": {"channel": None, "actions": True, "automod": True, "messages": True, "joins": True},
    "warn_rules": [{"count": 3, "action": "timeout", "minutes": 60}, {"count": 5, "action": "ban"}],
    "automod": {
        "invites": False, "links": False,
        "allowed_domains": ["tenor.com", "giphy.com", "youtube.com", "youtu.be", "twitch.tv", "tiktok.com",
                            "discord.com", "cdn.discordapp.com", "media.discordapp.net"],
        "allow_gifs": True,
        "max_mentions": 5, "caps": False, "caps_percent": 70, "caps_min": 12,
        "ignored_channels": [],
    },
    "antiraid": {"enabled": False, "joins": 8, "seconds": 15, "min_age_days": 0, "raid_minutes": 10},
    "antinuke": {"enabled": False, "seconds": 60, "punishment": "strip",
                 "auto_restore": False, "restore_minutes": 15},
    "jail": {"role": None, "channel": None},
    "jailed": {},
    "lockdown_channels": [],
}

INVITE_RE = re.compile(r"(?:discord\.gg|discord(?:app)?\.com/invite|dsc\.gg)/[A-Za-z0-9-]+", re.I)
LINK_RE = re.compile(r"https?://(?:www\.)?([^\s/:?#]+)", re.I)
URL_RE = re.compile(r"https?://(?:www\.)?([^\s/:?#<>]+)([^\s<>]*)", re.I)
GIF_HOSTS = ("tenor.com", "tenor.co", "giphy.com", "gph.is", "klipy.com", "gfycat.com", "redgifs.com",
             "media.discordapp.net", "cdn.discordapp.com", "images-ext-1.discordapp.net", "images-ext-2.discordapp.net")


def is_gif_link(domain: str, rest: str) -> bool:
    domain = domain.lower()
    if any(domain == h or domain.endswith("." + h) for h in GIF_HOSTS):
        return True
    path = rest.split("?")[0].split("#")[0].lower()
    return path.endswith((".gif", ".gifv"))
DANGEROUS = ("administrator", "manage_guild", "manage_channels", "manage_roles", "ban_members",
             "kick_members", "manage_webhooks", "moderate_members")

m = None
_join_times = defaultdict(deque)
_raid_until = {}
_automod_deleted = deque(maxlen=200)


def cfg(guild_id: int) -> dict:
    g = m.store.guild(guild_id)
    c = g.setdefault("modtools", {})
    for k, v in DEFAULTS.items():
        if k not in c:
            c[k] = copy.deepcopy(v)
        elif isinstance(v, dict):
            for kk, vv in v.items():
                c[k].setdefault(kk, copy.deepcopy(vv))
    g.setdefault("warnings", {})
    return c


def warnings_of(guild_id: int, user_id: int) -> list:
    return m.store.guild(guild_id).setdefault("warnings", {}).setdefault(str(user_id), [])


def raid_active(guild_id: int) -> float:
    until = _raid_until.get(guild_id, 0)
    return until if until > time.time() else 0


def parse_duration(arg: str) -> int:
    mt = re.fullmatch(r"(\d+)\s*(s|sec|secs|seconds?|m|min|mins|minutes?|h|hr|hrs|hours?|d|days?|w|wk|weeks?)?", str(arg).strip().lower())
    if not mt:
        raise commands.BadArgument("Duration must look like 30s, 10m, 2h, 1d or 1w.")
    n, unit = int(mt.group(1)), (mt.group(2) or "m")[0]
    return n * {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}[unit]


def fmt_duration(seconds: int) -> str:
    for size, name in ((604800, "week"), (86400, "day"), (3600, "hour"), (60, "minute"), (1, "second")):
        if seconds >= size and seconds % size == 0:
            n = seconds // size
            return f"{n} {name}{'' if n == 1 else 's'}"
    return f"{seconds} seconds"


async def log(guild: discord.Guild, kind: str, title: str, description: str = "", color: int = None,
              fields=(), thumb: str = None):
    lc = cfg(guild.id)["modlog"]
    if not lc.get("channel") or not lc.get(kind, True):
        return
    channel = guild.get_channel(lc["channel"])
    if channel is None:
        return
    rows = [(name, str(value)[:1024]) for name, value, inline in fields if value]
    v = ui.panel(title, description[:4000], rows, thumb=thumb, accent=style.semantic(color) if color else None)
    try:
        await channel.send(view=v, allowed_mentions=discord.AllowedMentions.none())
    except discord.HTTPException:
        pass


def actor_from_reason(entry) -> tuple:
    reason = entry.reason or ""
    if entry.user_id == m.bot.user.id:
        mt = re.match(r"^(.+?) \((\d+)\): (.*)$", reason, re.S)
        if mt:
            return f"{mt.group(1)} (via bot)", mt.group(3)
        if reason.startswith("kitty panel: "):
            return "kitty app", reason[len("kitty panel: "):]
    who = entry.user.mention if entry.user else (f"<@{entry.user_id}>" if entry.user_id else "Unknown")
    return who, reason or "No reason given"


async def punish(guild: discord.Guild, member: discord.Member, action: str, reason: str, minutes: int = 60) -> str:
    if not m.bot_outranks(member):
        return "couldn't auto-punish (their role is above the bot's)"
    if action == "timeout":
        await member.timeout(timedelta(minutes=minutes), reason=reason)
        return f"timed out for {fmt_duration(minutes * 60)}"
    if action == "kick":
        await m.try_dm(member, f"You were kicked from **{guild.name}**. Reason: {reason}")
        await guild.kick(member, reason=reason)
        return "kicked"
    if action == "ban":
        await m.try_dm(member, f"You were banned from **{guild.name}**. Reason: {reason}")
        await guild.ban(member, reason=reason, delete_message_seconds=0)
        return "banned"
    if action == "jail":
        ok, text = await jail_member(guild, member, reason)
        return "jailed" if ok else text
    return ""


async def add_warning(guild: discord.Guild, member: discord.Member, moderator, reason: str):
    warns = warnings_of(guild.id, member.id)
    warns.append({"reason": reason[:400], "mod": str(moderator), "mod_id": getattr(moderator, "id", 0), "time": time.time()})
    m.store.save()
    count = len(warns)
    await m.try_dm(member, f"⚠️ You were warned in **{guild.name}** ({count} warning{'s' if count != 1 else ''}). Reason: {reason}")
    punished = ""
    rule = next((r for r in cfg(guild.id)["warn_rules"] if r.get("count") == count), None)
    if rule:
        try:
            punished = await punish(guild, member, rule["action"], f"Auto-punish: reached {count} warnings",
                                    int(rule.get("minutes", 60)))
        except discord.HTTPException as e:
            punished = f"auto-punish failed: {e.text or e}"
    await log(guild, "actions", "⚠️ Member warned",
              f"{member.mention} (`{member.id}`) by {moderator}",
              0xF0B232, [("Reason", reason, False), ("Warnings", str(count), True), ("Auto-punish", punished, True)],
              member.display_avatar.url)
    return count, punished


async def setup_jail(guild: discord.Guild) -> tuple:
    jc = cfg(guild.id)["jail"]
    role = guild.get_role(jc["role"]) if jc["role"] else None
    if role is None:
        role = await guild.create_role(name="Jailed", reason="Jail setup", colour=discord.Colour.dark_grey())
    hidden = discord.PermissionOverwrite(view_channel=False, send_messages=False, connect=False, add_reactions=False)
    for ch in guild.channels:
        if ch.category is not None and ch.permissions_synced:
            continue
        try:
            await ch.set_permissions(role, overwrite=hidden, reason="Jail setup")
        except discord.HTTPException:
            pass
    channel = guild.get_channel(jc["channel"]) if jc["channel"] else None
    if channel is None:
        channel = await guild.create_text_channel("jail", reason="Jail setup", overwrites={
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            role: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
            guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True),
        })
    jc["role"], jc["channel"] = role.id, channel.id
    m.store.save()
    return role, channel


async def jail_member(guild: discord.Guild, member: discord.Member, reason: str) -> tuple:
    c = cfg(guild.id)
    role = guild.get_role(c["jail"]["role"]) if c["jail"]["role"] else None
    if role is None:
        return False, "Jail isn't set up yet. Use `,jailsetup` or the app's Moderation tab."
    if str(member.id) in c["jailed"]:
        return False, f"**{member}** is already jailed."
    me = guild.me
    saved = [r.id for r in member.roles if not r.is_default() and not r.managed and r < me.top_role and r != role]
    keep = [r for r in member.roles if not r.is_default() and (r.managed or r >= me.top_role)]
    await member.edit(roles=keep + [role], reason=f"Jailed: {reason}")
    c["jailed"][str(member.id)] = {"roles": saved, "reason": reason[:400], "time": time.time()}
    m.store.save()
    if member.voice:
        try:
            await member.move_to(None, reason="Jailed")
        except discord.HTTPException:
            pass
    channel = guild.get_channel(c["jail"]["channel"]) if c["jail"]["channel"] else None
    if channel:
        await m.safe_send(channel, view=ui.lead(ui.card("jailed", f"{member.mention}, you've been jailed. Reason: {reason}\nWait here until a moderator lets you out.", kind="warn"), member.mention))
    await log(guild, "actions", "🔒 Member jailed", f"{member.mention} (`{member.id}`)", m.RED,
              [("Reason", reason, False)], member.display_avatar.url)
    return True, ""


async def unjail_member(guild: discord.Guild, member: discord.Member, reason: str = "Unjailed") -> tuple:
    c = cfg(guild.id)
    data = c["jailed"].get(str(member.id))
    if data is None:
        return False, f"**{member}** isn't jailed."
    role = guild.get_role(c["jail"]["role"]) if c["jail"]["role"] else None
    me = guild.me
    restore = [r for r in (guild.get_role(i) for i in data["roles"]) if r and r < me.top_role]
    keep = [r for r in member.roles if not r.is_default() and r != role and (r.managed or r >= me.top_role)]
    await member.edit(roles=keep + restore, reason=reason)
    c["jailed"].pop(str(member.id), None)
    m.store.save()
    await log(guild, "actions", "🔓 Member unjailed", f"{member.mention} (`{member.id}`)", m.GREEN)
    return True, ""


async def set_lock(channel: discord.TextChannel, locked: bool, reason: str):
    ow = channel.overwrites_for(channel.guild.default_role)
    ow.send_messages = False if locked else None
    ow.send_messages_in_threads = False if locked else None
    ow.create_public_threads = False if locked else None
    await channel.set_permissions(channel.guild.default_role, overwrite=None if ow.is_empty() else ow, reason=reason)


async def lockdown(guild: discord.Guild, on: bool, reason: str) -> int:
    c = cfg(guild.id)
    changed = 0
    if on:
        for ch in guild.text_channels:
            if ch.overwrites_for(guild.default_role).send_messages is False or ch.id in c["lockdown_channels"]:
                continue
            if not ch.permissions_for(guild.default_role).send_messages:
                continue
            try:
                await set_lock(ch, True, reason)
                c["lockdown_channels"].append(ch.id)
                changed += 1
            except discord.HTTPException:
                pass
    else:
        for cid in list(c["lockdown_channels"]):
            ch = guild.get_channel(cid)
            if ch:
                try:
                    await set_lock(ch, False, reason)
                    changed += 1
                except discord.HTTPException:
                    pass
            c["lockdown_channels"].remove(cid)
    m.store.save()
    await log(guild, "actions", "🚨 Server locked down" if on else "✅ Lockdown lifted",
              f"{changed} channel{'s' if changed != 1 else ''} {'locked' if on else 'unlocked'}. {reason}",
              m.RED if on else m.GREEN)
    return changed


async def check_message(message: discord.Message) -> bool:
    member = message.author
    if not isinstance(member, discord.Member) or m.is_staff(member):
        return False
    a = cfg(message.guild.id)["automod"]
    if message.channel.id in a["ignored_channels"]:
        return False
    content = message.content or ""
    reason, timeout_minutes = None, 0
    if a["invites"] and INVITE_RE.search(content):
        reason = "Invite links to other servers aren't allowed here."
    elif a["links"]:
        allowed = [d.lower().strip() for d in a["allowed_domains"] if d.strip()]
        for domain, rest in URL_RE.findall(content):
            domain = domain.lower()
            if a.get("allow_gifs", True) and is_gif_link(domain, rest):
                continue
            if not any(domain == d or domain.endswith("." + d) for d in allowed):
                reason = "Links aren't allowed here."
                break
    if not reason and a["max_mentions"]:
        mentions = len({u.id for u in message.mentions if not u.bot}) + len(message.role_mentions)
        if mentions >= a["max_mentions"]:
            reason, timeout_minutes = f"Mass mentioning ({mentions} pings) isn't allowed.", 10
    if not reason and a["caps"]:
        letters = [ch for ch in content if ch.isalpha()]
        if len(letters) >= a["caps_min"] and sum(ch.isupper() for ch in letters) * 100 >= a["caps_percent"] * len(letters):
            reason = "Please don't type in all caps."
    if not reason:
        return False

    _automod_deleted.append(message.id)
    try:
        await message.delete()
    except discord.HTTPException:
        pass
    if timeout_minutes and m.bot_outranks(member):
        try:
            await member.timeout(timedelta(minutes=timeout_minutes), reason=f"Automod: {reason}")
        except discord.HTTPException:
            pass
    await m.safe_send(message.channel,
                      view=ui.lead(ui.card("automod", f"{reason}", kind="err"), member.mention), delete_after=6)
    await log(message.guild, "automod", "🛡️ Automod removed a message",
              f"{member.mention} in {message.channel.mention}", m.RED,
              [("Why", reason + (f" (timed out {timeout_minutes} min)" if timeout_minutes else ""), False),
               ("Message", content[:1000], False)])
    return True


async def antinuke_track(entry):
    import antinuke
    await antinuke.on_audit(entry)


def antinuke_info(guild):
    import antinuke
    return antinuke.info(guild)


def mod_check(**perms):
    return commands.check_any(commands.has_permissions(**perms), commands.has_permissions(administrator=True))


class CopyIdButton(discord.ui.DynamicItem[discord.ui.Button], template=r"ui:id:(?P<uid>\d{15,21})"):
    def __init__(self, uid: int):
        super().__init__(discord.ui.Button(label="copy id", style=discord.ButtonStyle.secondary, custom_id=f"ui:id:{uid}"))
        self.uid = uid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["uid"]))

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.send_message(str(self.uid), ephemeral=True)


class ModTools(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        self.bot = bot_module.bot

    @commands.command(name="timeout", aliases=["mute", "to"])
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    @commands.bot_has_permissions(moderate_members=True)
    async def timeout_cmd(self, ctx, member: discord.Member, duration: parse_duration, *, reason: str = "No reason provided"):
        problem = m.hierarchy_problem(ctx, member)
        if problem:
            return await m.err(ctx, problem)
        if duration > 28 * 86400:
            return await m.err(ctx, "Timeouts can be at most 28 days.")
        await member.timeout(timedelta(seconds=duration), reason=f"{ctx.author} ({ctx.author.id}): {reason}")
        await m.try_dm(member, f"🔇 You were timed out in **{ctx.guild.name}** for {fmt_duration(duration)}. Reason: {reason}")
        await m.ok(ctx, f"Timed out **{member}** for {fmt_duration(duration)} – {reason}")

    @commands.command(name="untimeout", aliases=["unmute", "uto"])
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    @commands.bot_has_permissions(moderate_members=True)
    async def untimeout_cmd(self, ctx, member: discord.Member, *, reason: str = "No reason provided"):
        if not member.is_timed_out():
            return await m.err(ctx, f"**{member}** isn't timed out.")
        await member.timeout(None, reason=f"{ctx.author} ({ctx.author.id}): {reason}")
        await m.ok(ctx, f"Removed **{member}**'s timeout.")

    @commands.command(name="warn")
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    async def warn_cmd(self, ctx, member: discord.Member, *, reason: str = "No reason provided"):
        problem = m.hierarchy_problem(ctx, member)
        if problem:
            return await m.err(ctx, problem)
        count, punished = await add_warning(ctx.guild, member, ctx.author, reason)
        text = f"Warned **{member}** – {reason}\nThey now have **{count}** warning{'s' if count != 1 else ''}."
        if punished:
            text += f" Auto-punish: **{punished}**."
        await m.ok(ctx, text)

    @commands.command(name="warnings", aliases=["warns"])
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    async def warnings_cmd(self, ctx, member: Union[discord.Member, discord.User]):
        warns = warnings_of(ctx.guild.id, member.id)
        rows = [(f"#{i} · <t:{int(w['time'])}:R> · by {w['mod']}", w["reason"][:1000])
                for i, w in enumerate(warns[-15:], start=max(1, len(warns) - 14))]
        e = ui.card(f"Warnings for {member}", "No warnings. 😇" if not warns else "", rows,
                    thumb=member.display_avatar.url,
                    footer=f"{len(warns)} total · ,delwarn @user <number> · ,clearwarns @user")
        await m.safe_send(ctx, view=e)

    @commands.command(name="delwarn", aliases=["unwarn"])
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    async def delwarn_cmd(self, ctx, member: Union[discord.Member, discord.User], number: int):
        warns = warnings_of(ctx.guild.id, member.id)
        if not 1 <= number <= len(warns):
            return await m.err(ctx, f"**{member}** has {len(warns)} warning(s). Pick a number from `,warnings`.")
        removed = warns.pop(number - 1)
        m.store.save()
        await m.ok(ctx, f"Removed warning #{number} from **{member}** ({removed['reason'][:100]}).")

    @commands.command(name="clearwarns", aliases=["clearwarnings"])
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    async def clearwarns_cmd(self, ctx, member: Union[discord.Member, discord.User]):
        n = len(warnings_of(ctx.guild.id, member.id))
        m.store.guild(ctx.guild.id)["warnings"].pop(str(member.id), None)
        m.store.save()
        await m.ok(ctx, f"Cleared {n} warning{'s' if n != 1 else ''} from **{member}**.")

    @commands.command(name="lock")
    @commands.guild_only()
    @commands.has_permissions(manage_channels=True)
    @commands.bot_has_permissions(manage_roles=True)
    async def lock_cmd(self, ctx, channel: Optional[discord.TextChannel] = None, *, reason: str = "No reason provided"):
        channel = channel or ctx.channel
        await set_lock(channel, True, f"{ctx.author} ({ctx.author.id}): {reason}")
        await m.safe_send(channel, view=ui.card("locked", f"This channel was locked by {ctx.author.mention}. {reason}", kind="warn"))
        if channel != ctx.channel:
            await m.ok(ctx, f"Locked {channel.mention}.")
        await log(ctx.guild, "actions", "🔒 Channel locked", f"{channel.mention} by {ctx.author.mention}", m.RED, [("Reason", reason, False)])

    @commands.command(name="unlock")
    @commands.guild_only()
    @commands.has_permissions(manage_channels=True)
    @commands.bot_has_permissions(manage_roles=True)
    async def unlock_cmd(self, ctx, channel: Optional[discord.TextChannel] = None):
        channel = channel or ctx.channel
        await set_lock(channel, False, f"Unlocked by {ctx.author}")
        c = cfg(ctx.guild.id)
        if channel.id in c["lockdown_channels"]:
            c["lockdown_channels"].remove(channel.id)
            m.store.save()
        await m.safe_send(channel, view=ui.card("unlocked", f"This channel was unlocked by {ctx.author.mention}.", kind="ok"))
        if channel != ctx.channel:
            await m.ok(ctx, f"Unlocked {channel.mention}.")
        await log(ctx.guild, "actions", "🔓 Channel unlocked", f"{channel.mention} by {ctx.author.mention}", m.GREEN)

    @commands.command(name="lockdown")
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    @commands.bot_has_permissions(manage_roles=True)
    async def lockdown_cmd(self, ctx, *, reason: str = "No reason provided"):
        msg = await m.safe_send(ctx, view=ui.card("lockdown", "Locking every channel…", kind="warn"))
        n = await lockdown(ctx.guild, True, f"{ctx.author} ({ctx.author.id}): {reason}")
        text = f"🚨 Server locked down: {n} channel{'s' if n != 1 else ''} locked. Use `,unlockdown` to undo."
        if msg:
            await msg.edit(view=ui.card(None, text, kind="err"))

    @commands.command(name="unlockdown", aliases=["endlockdown"])
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    @commands.bot_has_permissions(manage_roles=True)
    async def unlockdown_cmd(self, ctx):
        n = await lockdown(ctx.guild, False, f"Lockdown lifted by {ctx.author}")
        await m.ok(ctx, f"Lockdown lifted: {n} channel{'s' if n != 1 else ''} unlocked.")

    @commands.command(name="slowmode", aliases=["slow", "sm"])
    @commands.guild_only()
    @commands.has_permissions(manage_channels=True)
    @commands.bot_has_permissions(manage_channels=True)
    async def slowmode_cmd(self, ctx, duration: str, channel: Optional[discord.TextChannel] = None):
        channel = channel or ctx.channel
        seconds = 0 if duration.lower() in ("off", "0", "none") else parse_duration(duration if not duration.isdigit() else duration + "s")
        if seconds > 21600:
            return await m.err(ctx, "Slowmode can be at most 6 hours.")
        await channel.edit(slowmode_delay=seconds, reason=f"Slowmode by {ctx.author}")
        await m.ok(ctx, f"Slowmode in {channel.mention} is now **{fmt_duration(seconds) if seconds else 'off'}**.")

    @commands.command(name="jailsetup")
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    @commands.bot_has_permissions(manage_roles=True, manage_channels=True)
    async def jailsetup_cmd(self, ctx):
        msg = await m.safe_send(ctx, view=ui.card(None, "⏳ Setting up jail (hiding every channel from the Jailed role)…"))
        role, channel = await setup_jail(ctx.guild)
        if msg:
            await msg.edit(view=ui.card("done", f"Jail ready: role {role.mention}, channel {channel.mention}.", kind="ok"))

    @commands.command(name="jail")
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    @commands.bot_has_permissions(manage_roles=True)
    async def jail_cmd(self, ctx, member: discord.Member, *, reason: str = "No reason provided"):
        problem = m.hierarchy_problem(ctx, member)
        if problem:
            return await m.err(ctx, problem)
        ok, text = await jail_member(ctx.guild, member, f"{reason} (by {ctx.author})")
        if not ok:
            return await m.err(ctx, text)
        await m.try_dm(member, f"🔒 You were jailed in **{ctx.guild.name}**. Reason: {reason}")
        await m.ok(ctx, f"Jailed **{member}** – {reason}")

    @commands.command(name="unjail")
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    @commands.bot_has_permissions(manage_roles=True)
    async def unjail_cmd(self, ctx, member: discord.Member):
        ok, text = await unjail_member(ctx.guild, member, f"Unjailed by {ctx.author}")
        if not ok:
            return await m.err(ctx, text)
        await m.ok(ctx, f"Unjailed **{member}** and gave their roles back.")

    @commands.command(name="userinfo", aliases=["ui", "whois"])
    @commands.guild_only()
    @commands.cooldown(1, 4, commands.BucketType.user)
    async def userinfo_cmd(self, ctx, user: Optional[Union[discord.Member, discord.User]] = None):
        user = user or ctx.author
        member = ctx.guild.get_member(user.id)
        try:
            import profile_card
        except ImportError:
            profile_card = None
        if profile_card is None or profile_card.Image is None:
            return await self.userinfo_text(ctx, user, member)
        async with ctx.typing():
            try:
                full = await self.bot.fetch_user(user.id)
            except discord.HTTPException:
                full = user
            try:
                av = await user.display_avatar.replace(size=512, static_format="png").read()
            except discord.HTTPException:
                av = None
            banner = None
            if getattr(full, "banner", None):
                try:
                    banner = await full.banner.replace(size=1024, static_format="png").read()
                except discord.HTTPException:
                    banner = None
            p = self.discord_card_data(ctx, user, member, full)
            try:
                buf = await self.bot.loop.run_in_executor(None, profile_card.render, p, av, banner)
            except Exception as ex:
                print(f"userinfo picture failed: {ex!r}")
                return await self.userinfo_text(ctx, user, member)
        await refresh_app_emojis(ctx.bot)
        lines = [user.mention]
        marks = [badge_mark(ctx.bot, t, t) for t in p["tags"]]
        if marks:
            lines.append(" ".join(marks))
        if member:
            act = next((a for a in member.activities if a.type != discord.ActivityType.custom), None)
            custom = next((a for a in member.activities if a.type == discord.ActivityType.custom), None)
            bits = []
            st = str(member.status)
            if st != "offline":
                bits.append({"dnd": "busy"}.get(st, st))
            if act and act.name:
                verb = {discord.ActivityType.playing: "playing", discord.ActivityType.listening: "listening to",
                        discord.ActivityType.watching: "watching", discord.ActivityType.streaming: "streaming",
                        discord.ActivityType.competing: "competing in"}.get(act.type, "")
                extra = f" // {act.title}" if isinstance(act, discord.Spotify) else ""
                bits.append(f"{verb} {act.name}{extra}".strip())
            if custom and (custom.state or custom.name):
                bits.append(custom.state or custom.name)
            if bits:
                lines.append("-# " + " // ".join(bits))
            roles = [r.mention for r in reversed(member.roles) if not r.is_default()]
            if roles:
                lines.append(f"-# roles // {len(roles)}; " + " ".join(roles[:15]) + (f" +{len(roles) - 15}" if len(roles) > 15 else ""))
        buttons = [CopyIdButton(user.id), ui.link("avatar", user.display_avatar.replace(size=1024).url, "image")]
        if getattr(full, "banner", None):
            buttons.append(ui.link("banner", full.banner.replace(size=1024).url, "image"))
        sub = user.display_name if user.display_name != user.name else None
        view = ui.picture_panel(f"discord // {user.name}", "attachment://discord.png", "\n".join(lines)[:3000],
                                sub=sub, accent=style.ACCENT, buttons=buttons)
        try:
            await ctx.reply(view=view, file=discord.File(buf, filename="discord.png"), mention_author=False,
                            allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            buf.seek(0)
            await m.safe_send(ctx, view=view, file=discord.File(buf, filename="discord.png"),
                              allowed_mentions=discord.AllowedMentions.none())

    def discord_card_data(self, ctx, user, member, full):
        import time as _t
        def month(ts):
            return __import__("datetime").datetime.fromtimestamp(ts, __import__("datetime").timezone.utc).strftime("%b %Y").lower()
        def ago(ts):
            secs = _t.time() - ts
            for size, unit in ((31536000, "y"), (2592000, "mo"), (86400, "d"), (3600, "h"), (60, "m")):
                if secs >= size:
                    return f"{int(secs // size)}{unit} ago"
            return "just now"
        tags = []
        if user.bot:
            tags.append("bot")
        if ctx.guild.owner_id == user.id:
            tags.append("owner")
        flags = getattr(user, "public_flags", None)
        if flags:
            for attr, word in FLAG_BADGES:
                if getattr(flags, attr, False):
                    tags.append(word)
        if member:
            if member.premium_since:
                tags.append("booster")
            if member.is_timed_out():
                tags.append("timed out")
            if str(member.id) in cfg(ctx.guild.id)["jailed"]:
                tags.append("jailed")

        created = int(user.created_at.timestamp())
        tiles = [(month(created), "created", None, ago(created))]
        if member and member.joined_at:
            j = int(member.joined_at.timestamp())
            tiles.append((month(j), "joined", None, ago(j)))
        else:
            tiles.append(("not here", "joined"))
        tiles.append((str(len(member.roles) - 1) if member else "0", "roles"))
        dots = {"online": (35, 165, 90), "idle": (240, 178, 50), "dnd": (237, 66, 69), "offline": (110, 114, 122)}
        if member:
            st = str(member.status)
            tiles.append(({"dnd": "busy"}.get(st, st), "status", dots.get(st, dots["offline"])))
        try:
            import stats
            us = stats.user_stats(ctx.guild.id, user.id)
            tiles.append((f"{us['msgs']:,}", "messages", None, f"#{us['rank']}" if us.get("rank") else None))
            tiles.append((stats.fmt_time(us["voice"]) if us["voice"] else "0m", "voice"))
        except Exception:
            pass

        details = []
        if member:
            top = member.top_role
            if not top.is_default():
                details.append(("top role", top.name))
            act = next((a for a in member.activities if a.type != discord.ActivityType.custom), None)
            custom = next((a for a in member.activities if a.type == discord.ActivityType.custom), None)
            if act and act.name:
                verb = {discord.ActivityType.playing: "playing", discord.ActivityType.listening: "listening to",
                        discord.ActivityType.watching: "watching", discord.ActivityType.streaming: "streaming",
                        discord.ActivityType.competing: "competing in"}.get(act.type, "")
                extra = f" // {act.title}" if isinstance(act, discord.Spotify) else ""
                details.append(("activity", f"{verb} {act.name}{extra}".strip()))
            if custom and (custom.name or getattr(custom, "state", None)):
                details.append(("custom status", custom.state or custom.name))
            if member.is_timed_out():
                details.append(("timed out", f"for {max(1, int((member.timed_out_until.timestamp() - _t.time()) // 60))} more min"))
        warns = warnings_of(ctx.guild.id, user.id)
        if warns:
            details.append(("warnings", str(len(warns))))

        color = None
        if member and member.color.value:
            color = member.color.to_rgb()
        elif getattr(full, "accent_color", None):
            color = full.accent_color.to_rgb()
        if color is None:
            color = (255, 143, 171)
        badges = {t: BADGE_EMOJI[t] for t in tags if t in BADGE_EMOJI}
        return {"platform": "discord", "handle": user.name, "display": user.display_name, "tags": tags,
                "badges": badges, "tiles": tiles[:6], "details": details[:4], "left_note": f"id {user.id}",
                "accent": color, "ring": color}

    async def userinfo_text(self, ctx, user, member):
        await refresh_app_emojis(ctx.bot)
        marks = []
        if user.bot:
            marks.append(badge_mark(ctx.bot, "bot", "bot"))
        if ctx.guild.owner_id == user.id:
            marks.append(badge_mark(ctx.bot, "owner", "owner"))
        flags = getattr(user, "public_flags", None)
        if flags:
            for attr, word in FLAG_BADGES:
                if getattr(flags, attr, False):
                    marks.append(badge_mark(ctx.bot, word, word))
        if member and member.premium_since:
            marks.append(badge_mark(ctx.bot, "booster", "booster"))
        lines = [user.mention]
        if marks:
            lines.append(" ".join(marks))
        rows = [("id", f"`{user.id}`"),
                ("created", f"<t:{int(user.created_at.timestamp())}:D> (<t:{int(user.created_at.timestamp())}:R>)")]
        if member:
            rows.append(("joined", f"<t:{int(member.joined_at.timestamp())}:D> (<t:{int(member.joined_at.timestamp())}:R>)" if member.joined_at else "?"))
            if not member.top_role.is_default():
                rows.append(("top role", member.top_role.mention))
            bits = []
            st = str(member.status)
            if st != "offline":
                bits.append({"dnd": "busy"}.get(st, st))
            act = next((a for a in member.activities if a.type != discord.ActivityType.custom), None)
            custom = next((a for a in member.activities if a.type == discord.ActivityType.custom), None)
            if act and act.name:
                verb = {discord.ActivityType.playing: "playing", discord.ActivityType.listening: "listening to",
                        discord.ActivityType.watching: "watching", discord.ActivityType.streaming: "streaming",
                        discord.ActivityType.competing: "competing in"}.get(act.type, "")
                extra = f" // {act.title}" if isinstance(act, discord.Spotify) else ""
                bits.append(f"{verb} {act.name}{extra}".strip())
            if custom and (custom.state or custom.name):
                bits.append(custom.state or custom.name)
            if member.is_timed_out():
                bits.append(f"{badge_mark(ctx.bot, 'timed out', 'timed out')} until <t:{int(member.timed_out_until.timestamp())}:R>")
            if str(member.id) in cfg(ctx.guild.id)["jailed"]:
                bits.append(badge_mark(ctx.bot, "jailed", "jailed"))
            if bits:
                rows.append(("status", " // ".join(bits)))
            roles = [r.mention for r in reversed(member.roles) if not r.is_default()]
            rows.append((f"roles // {len(roles)}", " ".join(roles[:25]) + (f" +{len(roles) - 25}" if len(roles) > 25 else "") or "none"))
        else:
            rows.append(("server", "not in this server"))
        warns = warnings_of(ctx.guild.id, user.id)
        if warns:
            rows.append(("warnings", str(len(warns))))
        sub = user.display_name if user.display_name != user.name else None
        e = ui.panel(f"discord // {user.name}", "\n".join(lines), rows, sub=sub, accent=style.ACCENT,
                     thumb=user.display_avatar.url, footer=f"id {user.id}")
        await m.safe_send(ctx, view=e)

    @commands.Cog.listener()
    async def on_audit_log_entry_create(self, entry: discord.AuditLogEntry):
        A = discord.AuditLogAction
        guild = entry.guild
        if entry.action not in (A.ban, A.unban, A.kick, A.member_update):
            return await antinuke_track(entry)
        try:
            try:
                target = entry.target
            except (TypeError, ValueError, AttributeError):
                tid = getattr(entry, "_target_id", None)
                target = discord.Object(id=tid) if tid else None
            target_text = f"{getattr(target, 'mention', '')} (`{getattr(target, 'id', '?')}`)" if target else "?"
            if entry.action in (A.ban, A.unban, A.kick):
                who, reason = actor_from_reason(entry)
                title = {A.ban: "🔨 Member banned", A.unban: "♻️ Member unbanned", A.kick: "👢 Member kicked"}[entry.action]
                color = m.GREEN if entry.action == A.unban else m.RED
                await log(guild, "actions", title, target_text, color, [("By", who, True), ("Reason", reason, False)],
                          getattr(getattr(target, "display_avatar", None), "url", None))
            elif entry.action == A.member_update:
                try:
                    before = getattr(entry.before, "timed_out_until", None)
                    after = getattr(entry.after, "timed_out_until", None)
                except (TypeError, ValueError):
                    return await antinuke_track(entry)
                if before != after:
                    who, reason = actor_from_reason(entry)
                    if after:
                        await log(guild, "actions", "🔇 Member timed out", target_text, 0xF0B232,
                                  [("Until", f"<t:{int(after.timestamp())}:f> (<t:{int(after.timestamp())}:R>)", True),
                                   ("By", who, True), ("Reason", reason, False)])
                    else:
                        await log(guild, "actions", "🔊 Timeout removed", target_text, m.GREEN, [("By", who, True)])
        except Exception as e:
            print(f"Mod log error: {e!r}")
        await antinuke_track(entry)

    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message):
        if message.guild is None or message.author.bot or message.id in _automod_deleted:
            return
        files = ", ".join(a.filename for a in message.attachments)
        await log(message.guild, "messages", "🗑️ Message deleted",
                  f"By {message.author.mention} in {message.channel.mention}", 0x80848E,
                  [("Message", (message.content or "*no text*")[:1000], False), ("Attachments", files, False)])

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        if after.guild is None or after.author.bot or before.content == after.content:
            return
        await log(after.guild, "messages", "✏️ Message edited",
                  f"By {after.author.mention} in {after.channel.mention} · [jump]({after.jump_url})", 0x5865F2,
                  [("Before", (before.content or "*empty*")[:1000], False), ("After", (after.content or "*empty*")[:1000], False)])

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        guild = member.guild
        c = cfg(guild.id)
        age_days = (discord.utils.utcnow() - member.created_at).total_seconds() / 86400
        await log(guild, "joins", "📥 Member joined", f"{member.mention} (`{member.id}`)", m.GREEN,
                  [("Account age", f"<t:{int(member.created_at.timestamp())}:R>" + (" ⚠️ new account" if age_days < 7 else ""), True),
                   ("Members", str(guild.member_count), True)], member.display_avatar.url)

        if str(member.id) in c["jailed"] and c["jail"]["role"]:
            role = guild.get_role(c["jail"]["role"])
            if role:
                try:
                    await member.add_roles(role, reason="Rejoined while jailed")
                except discord.HTTPException:
                    pass

        ar = c["antiraid"]
        if not ar["enabled"] or member.bot:
            return
        now = time.time()
        dq = _join_times[guild.id]
        dq.append(now)
        while dq and now - dq[0] > ar["seconds"]:
            dq.popleft()
        if len(dq) >= ar["joins"] and not raid_active(guild.id):
            _raid_until[guild.id] = now + ar["raid_minutes"] * 60
            print(f"Antiraid: raid detected in {guild.name} ({len(dq)} joins in {ar['seconds']}s).")
            await log(guild, "automod", "🚨 Raid detected",
                      f"{len(dq)} people joined in {ar['seconds']} seconds. New joiners will be kicked for the next {ar['raid_minutes']} minutes.", m.RED)
            if guild.owner:
                await m.try_dm(guild.owner, f"🚨 Raid detected in **{guild.name}**: {len(dq)} joins in {ar['seconds']}s. "
                                            f"New joiners are being kicked for {ar['raid_minutes']} minutes.")
        reason = None
        if raid_active(guild.id):
            reason = "Raid protection is on. Try joining again later."
        elif ar["min_age_days"] and age_days < ar["min_age_days"]:
            reason = f"Your account must be at least {ar['min_age_days']} day{'s' if ar['min_age_days'] != 1 else ''} old to join."
        if reason and m.bot_outranks(member):
            await m.try_dm(member, f"You were removed from **{guild.name}**: {reason}")
            try:
                await guild.kick(member, reason=f"Antiraid: {reason}")
                await log(guild, "automod", "🛡️ Antiraid kick", f"{member.mention} (`{member.id}`)", m.RED, [("Why", reason, False)])
            except discord.HTTPException:
                pass

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        roles = [r.mention for r in member.roles if not r.is_default()]
        await log(member.guild, "joins", "📤 Member left", f"{member.mention} (`{member.id}`) · {member}", 0x80848E,
                  [("Roles", " ".join(roles[:20]), False)], member.display_avatar.url)

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel):
        jc = cfg(channel.guild.id)["jail"]
        role = channel.guild.get_role(jc["role"]) if jc["role"] else None
        if role and channel.id != jc["channel"] and not (channel.category and channel.permissions_synced):
            try:
                await channel.set_permissions(role, view_channel=False, send_messages=False, connect=False, reason="Hide from jailed")
            except discord.HTTPException:
                pass


def info(guild: discord.Guild) -> dict:
    c = cfg(guild.id)
    warns = m.store.guild(guild.id).get("warnings", {})
    warned = []
    for uid, lst in warns.items():
        if not lst:
            continue
        member = guild.get_member(int(uid))
        warned.append({"id": uid, "name": member.display_name if member else uid, "count": len(lst),
                       "last": lst[-1]["time"], "last_reason": lst[-1]["reason"]})
    warned.sort(key=lambda x: -x["last"])
    jailed = []
    for uid, d in c["jailed"].items():
        member = guild.get_member(int(uid))
        jailed.append({"id": uid, "name": member.display_name if member else uid, "reason": d.get("reason"), "time": d.get("time")})
    jail_role = guild.get_role(c["jail"]["role"]) if c["jail"]["role"] else None
    return {
        "modlog": {**c["modlog"], "channel": str(c["modlog"]["channel"]) if c["modlog"]["channel"] else None},
        "warn_rules": c["warn_rules"],
        "automod": {**c["automod"], "ignored_channels": [str(x) for x in c["automod"]["ignored_channels"]]},
        "antiraid": c["antiraid"],
        "raid_until": raid_active(guild.id),
        "antinuke": antinuke_info(guild),
        "jail_ready": jail_role is not None,
        "jail_role": jail_role.name if jail_role else None,
        "jailed": jailed,
        "warned": warned,
        "lockdown": len(c["lockdown_channels"]),
        "can_audit": guild.me.guild_permissions.view_audit_log,
        "bot_top": guild.me.top_role.position >= max((r.position for r in guild.roles), default=0) - 1,
    }
