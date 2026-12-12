import asyncio
import copy

import discord
from discord.ext import commands

import embeds

m = None

DEFAULTS = {
    "welcome": {
        "enabled": False, "channel": None, "content": "Welcome {user} to **{server}**! You're our {membercount.ordinal} member.",
        "use_embed": True, "delete_after": 0, "dm": False, "dm_content": "Welcome to **{server}**, {user.display}!",
        "embed": {"title": "Welcome!", "description": "Hey {user}, glad you're here. Read the rules and say hi!",
                  "color": "#e0569c", "thumbnail": "{user.avatar}", "footer": {"text": "Member #{membercount}"}},
    },
    "goodbye": {
        "enabled": False, "channel": None, "content": "", "use_embed": True,
        "embed": {"description": "**{user.name}** left the server. We're down to {membercount} members.",
                  "color": "#80848e", "thumbnail": "{user.avatar}"},
    },
    "autorole": {"humans": [], "bots": [], "delay": 0},
}


def cfg(guild_id: int) -> dict:
    g = m.store.guild(guild_id)
    c = g.setdefault("community", {})
    for k, v in DEFAULTS.items():
        if k not in c:
            c[k] = copy.deepcopy(v)
        else:
            for kk, vv in v.items():
                c[k].setdefault(kk, copy.deepcopy(vv))
    return c


async def send_welcome(member: discord.Member, kind: str = "welcome", channel_override=None):
    c = cfg(member.guild.id)[kind]
    channel = channel_override or (member.guild.get_channel(c["channel"]) if c["channel"] else None)
    values = embeds.member_vars(member, member.guild)
    kwargs = embeds.message(c["content"], c["embed"], values, c["use_embed"])
    if not kwargs["content"] and "view" not in kwargs:
        return "The message is empty."
    if channel is None:
        return "Pick a channel first."
    try:
        msg = await channel.send(**kwargs, allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False))
    except discord.Forbidden:
        return f"The bot can't post in #{channel.name}."
    except discord.HTTPException as e:
        return f"Discord rejected the message: {e.text or e}"
    if kind == "welcome" and c.get("delete_after"):
        try:
            await msg.delete(delay=int(c["delete_after"]))
        except discord.HTTPException:
            pass
    return None


async def give_autoroles(member: discord.Member):
    ar = cfg(member.guild.id)["autorole"]
    ids = ar["bots"] if member.bot else ar["humans"]
    me = member.guild.me
    roles = [r for r in (member.guild.get_role(i) for i in ids) if r and r < me.top_role and not r.managed and r not in member.roles]
    if not roles:
        return
    try:
        await member.add_roles(*roles, reason="Autorole")
    except discord.HTTPException as e:
        print(f"Autorole failed in {member.guild.name}: {e}")


def verification_gated(member: discord.Member) -> bool:
    import verify
    v = verify.cfg(member.guild.id)
    return bool(v["enabled"] and v["role"] and v["after_verify"] and not member.bot)


async def greet(member: discord.Member):
    c = cfg(member.guild.id)
    if c["welcome"]["enabled"]:
        await send_welcome(member, "welcome")
        if c["welcome"]["dm"] and c["welcome"]["dm_content"].strip():
            text = embeds.fill_vars(c["welcome"]["dm_content"], embeds.member_vars(member, member.guild))[:2000]
            await m.try_dm(member, text)


async def after_verified(member: discord.Member):
    if cfg(member.guild.id)["autorole"]["humans"]:
        await give_autoroles(member)
    await greet(member)


def still_here(member: discord.Member) -> bool:
    return member.guild.get_member(member.id) is not None


class Community(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        self.bot = bot_module.bot

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        guild = member.guild
        c = cfg(guild.id)
        await asyncio.sleep(1.5)
        if not still_here(member):
            return
        member = guild.get_member(member.id) or member
        if verification_gated(member):
            return
        ar = c["autorole"]
        if ar["humans"] or ar["bots"]:
            if ar["delay"]:
                await asyncio.sleep(min(int(ar["delay"]), 3600))
                member = guild.get_member(member.id)
                if member is None:
                    return
            if not member.pending or member.bot:
                await give_autoroles(member)
        if not member.bot:
            await greet(member)

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        if before.pending and not after.pending and not verification_gated(after):
            ar = cfg(after.guild.id)["autorole"]
            if ar["humans"]:
                await give_autoroles(after)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        if cfg(member.guild.id)["goodbye"]["enabled"] and not member.bot:
            await send_welcome(member, "goodbye")


def remap_channel(old_id: int, new_id: int):
    for g in m.store.data.get("guilds", {}).values():
        c = g.get("community", {})
        for key in ("welcome", "goodbye"):
            if c.get(key, {}).get("channel") == old_id:
                c[key]["channel"] = new_id
