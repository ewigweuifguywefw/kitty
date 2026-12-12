import discord
from discord.ext import commands

import tickets
import ui

m = None


def _staff(ctx) -> bool:
    return m.is_staff(ctx.author) or tickets.is_staff(ctx.author)


async def _deny(ctx):
    return await ctx.send(view=ui.panel("blacklist", "only staff can use the blacklist.", kind="err"))


def _resolve(ctx, raw):
    if ctx.message.mentions:
        u = ctx.message.mentions[0]
        return u.id, u
    text = str(raw or "").strip().strip("<@!>")
    if text.isdigit():
        uid = int(text)
        return uid, ctx.guild.get_member(uid) or m.bot.get_user(uid)
    return None, None


class Blacklist(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module

    @commands.group(name="blacklist", aliases=["bl"], invoke_without_command=True)
    @commands.guild_only()
    async def blacklist_cmd(self, ctx):
        rows = [("add", f"`{m.PREFIX}blacklist add @user reason`"),
                ("remove", f"`{m.PREFIX}blacklist remove @user`"),
                ("list", f"`{m.PREFIX}blacklist list`")]
        await ctx.send(view=ui.panel("blacklist", "blacklisted people can't open tickets or buy anything.", rows=rows))

    @blacklist_cmd.command(name="add")
    @commands.guild_only()
    async def blacklist_add_cmd(self, ctx, target: str = None, *, reason: str = ""):
        if not _staff(ctx):
            return await _deny(ctx)
        uid, user = _resolve(ctx, target)
        if uid is None:
            return await ctx.send(view=ui.panel("blacklist", "say who to blacklist, as a mention or an id.", kind="err"))
        if uid == ctx.author.id:
            return await ctx.send(view=ui.panel("blacklist", "you can't blacklist yourself.", kind="err"))
        if uid == getattr(m.bot.user, "id", None) or (user is not None and getattr(user, "bot", False)):
            return await ctx.send(view=ui.panel("blacklist", "you can't blacklist a bot.", kind="err"))
        tickets.blacklist_add(ctx.guild.id, uid, reason, ctx.author.id)
        rows = [("user", user.mention if user is not None else f"<@{uid}>")]
        if reason.strip():
            rows.append(("reason", reason.strip()[:300]))
        await ctx.send(view=ui.panel("blacklisted", rows=rows, kind="ok"),
                       allowed_mentions=discord.AllowedMentions.none())

    @blacklist_cmd.command(name="remove", aliases=["rm", "unblacklist"])
    @commands.guild_only()
    async def blacklist_remove_cmd(self, ctx, target: str = None):
        if not _staff(ctx):
            return await _deny(ctx)
        uid, user = _resolve(ctx, target)
        if uid is None:
            return await ctx.send(view=ui.panel("blacklist", "say who to take off, as a mention or an id.", kind="err"))
        if not tickets.blacklist_remove(ctx.guild.id, uid):
            return await ctx.send(view=ui.panel("blacklist", "that person isn't blacklisted.", kind="err"))
        name = user.mention if user is not None else f"<@{uid}>"
        await ctx.send(view=ui.panel("blacklist", f"{name} is off the blacklist and can open tickets again.", kind="ok"),
                       allowed_mentions=discord.AllowedMentions.none())

    @blacklist_cmd.command(name="list")
    @commands.guild_only()
    async def blacklist_list_cmd(self, ctx):
        if not _staff(ctx):
            return await _deny(ctx)
        entries = sorted(tickets.blacklist(ctx.guild.id).items(), key=lambda kv: -float(kv[1].get("at") or 0))
        if not entries:
            return await ctx.send(view=ui.panel("blacklist", "nobody is blacklisted."))
        lines = []
        for uid, e in entries[:25]:
            line = f"<@{uid}>"
            if e.get("reason"):
                line += f" // {e['reason']}"
            if e.get("at"):
                line += f" // <t:{int(e['at'])}:D>"
            lines.append(line)
        body = "\n".join(lines)
        if len(entries) > 25:
            body += f"\n-# …and {len(entries) - 25} more"
        await ctx.send(view=ui.panel(f"blacklist // {len(entries)}", body),
                       allowed_mentions=discord.AllowedMentions.none())
