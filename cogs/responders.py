import re
import secrets
import time

import discord
from discord.ext import commands

import embeds
import ui

m = None
MATCH_TYPES = ("contains", "exact", "starts", "word", "regex")
_cooldowns = {}
_regex_cache = {}


def responders(guild_id: int) -> list:
    return m.store.guild(guild_id).setdefault("autoresponders", [])


def new_responder(**k) -> dict:
    r = {"id": secrets.token_hex(4), "enabled": True, "trigger": "", "match": "contains", "case": False,
         "response": "", "use_embed": False, "embed": {}, "reply": True, "delete_trigger": False,
         "react": "", "cooldown": 5, "channels": [], "roles": []}
    r.update(k)
    return r


def _regex(pattern: str, case: bool):
    key = (pattern, case)
    if key not in _regex_cache:
        try:
            _regex_cache[key] = re.compile(pattern, 0 if case else re.I)
        except re.error:
            _regex_cache[key] = None
    return _regex_cache[key]


def matches(r: dict, text: str) -> bool:
    trig = r["trigger"]
    if not trig:
        return False
    if r["match"] == "regex":
        rx = _regex(trig, r["case"])
        return bool(rx and rx.search(text[:2000]))
    a, b = (text, trig) if r["case"] else (text.lower(), trig.lower())
    a = a.strip()
    if r["match"] == "exact":
        return a == b.strip()
    if r["match"] == "starts":
        return a.startswith(b)
    if r["match"] == "word":
        return re.search(r"(?<!\w)" + re.escape(b) + r"(?!\w)", a) is not None
    return b in a


async def check(message: discord.Message) -> bool:
    if not message.content:
        return False
    for r in responders(message.guild.id):
        if not r.get("enabled", True) or not matches(r, message.content):
            continue
        if r["channels"] and message.channel.id not in r["channels"]:
            continue
        if r["roles"] and not any(role.id in r["roles"] for role in getattr(message.author, "roles", [])):
            continue
        key = (r["id"], message.channel.id)
        now = time.monotonic()
        if now - _cooldowns.get(key, -1e9) < r.get("cooldown", 0):
            return True
        _cooldowns[key] = now
        values = embeds.member_vars(message.author, message.guild, {
            "channel": message.channel.mention, "channel.name": getattr(message.channel, "name", ""),
            "message": message.content[:500]})
        kwargs = embeds.message(r["response"], r["embed"], values, r["use_embed"])
        try:
            if r.get("react"):
                await message.add_reaction(r["react"].strip())
            if kwargs["content"] or "view" in kwargs:
                pings = discord.AllowedMentions(users=True, roles=False, everyone=False, replied_user=True)
                if r["reply"] and not r["delete_trigger"]:
                    await message.reply(**kwargs, allowed_mentions=pings)
                else:
                    await message.channel.send(**kwargs, allowed_mentions=pings)
            if r["delete_trigger"]:
                await message.delete()
        except discord.HTTPException as e:
            print(f"Auto responder '{r['trigger'][:30]}' failed: {e}")
        return True
    return False


class Responders(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module

    @commands.group(name="autoresponder", aliases=["ar", "autoresponse"], invoke_without_command=True)
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def ar(self, ctx):
        p = m.PREFIX
        await m.safe_send(ctx, view=ui.card("Auto responders",
            f"`{p}ar add <trigger> | <response>` – reply when a message contains the trigger\n"
            f"`{p}ar list` – show them\n`{p}ar remove <number>` – delete one\n\n"
            "More options are in the kitty app → Community."))

    @ar.command(name="add")
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def ar_add(self, ctx, *, text: str):
        if "|" not in text:
            return await m.err(ctx, f"Use `{m.PREFIX}ar add trigger | response`.")
        trigger, response = (x.strip() for x in text.split("|", 1))
        if not trigger or not response:
            return await m.err(ctx, "Both the trigger and the response need some text.")
        rs = responders(ctx.guild.id)
        if len(rs) >= 100:
            return await m.err(ctx, "You can have up to 100 auto responders.")
        rs.append(new_responder(trigger=trigger[:200], response=response[:2000]))
        m.store.save()
        await m.ok(ctx, f"Added auto responder #{len(rs)}: messages containing **{discord.utils.escape_markdown(trigger)}** get a reply.")

    @ar.command(name="list")
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def ar_list(self, ctx):
        rs = responders(ctx.guild.id)
        if not rs:
            return await m.safe_send(ctx, view=ui.card(None, "No auto responders yet."))
        lines = [f"`{i}.` {'' if r.get('enabled', True) else '⏸️ '}**{discord.utils.escape_markdown(r['trigger'][:40])}** ({r['match']}) → "
                 f"{discord.utils.escape_markdown((r['response'] or '[embed]')[:50])}" for i, r in enumerate(rs, 1)]
        await m.safe_send(ctx, view=ui.card("Auto responders", "\n".join(lines)[:4000]))

    @ar.command(name="remove", aliases=["delete", "del"])
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def ar_remove(self, ctx, number: int):
        rs = responders(ctx.guild.id)
        if not 1 <= number <= len(rs):
            return await m.err(ctx, f"Pick a number from `{m.PREFIX}ar list`.")
        r = rs.pop(number - 1)
        m.store.save()
        await m.ok(ctx, f"Removed the auto responder for **{discord.utils.escape_markdown(r['trigger'][:60])}**.")
