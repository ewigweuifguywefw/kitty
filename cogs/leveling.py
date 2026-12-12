import copy
import time

import discord
from discord.ext import commands

import shop
import ui

m = None

DEFAULTS = {
    "enabled": True,
    "xp_per_message": 5,
    "message_cooldown": 60,
    "xp_per_dollar": 10,
    "levels": [{"xp": 100, "role": None, "reward": ""}, {"xp": 250, "role": None, "reward": ""},
               {"xp": 500, "role": None, "reward": ""}, {"xp": 1000, "role": None, "reward": ""},
               {"xp": 2500, "role": None, "reward": ""}],
}


def cfg(guild_id: int) -> dict:
    c = m.store.guild(guild_id).setdefault("leveling", {})
    for k, v in DEFAULTS.items():
        c.setdefault(k, copy.deepcopy(v))
    return c


def _data(guild_id: int) -> dict:
    return m.store.guild(guild_id).setdefault("leveling_xp", {})


def _levels(guild_id: int) -> list:
    out = []
    for lv in cfg(guild_id).get("levels") or []:
        try:
            xp = int(lv.get("xp") or 0)
        except (TypeError, ValueError):
            continue
        if xp > 0:
            out.append({"xp": xp, "role": lv.get("role"), "reward": str(lv.get("reward") or "")[:300]})
    return sorted(out, key=lambda x: x["xp"])


def level_for(guild_id: int, xp: int) -> int:
    n = 0
    for lv in _levels(guild_id):
        if xp >= lv["xp"]:
            n += 1
    return n


def next_level(guild_id: int, xp: int):
    for lv in _levels(guild_id):
        if xp < lv["xp"]:
            return lv
    return None


def _tier_roles(guild_id: int) -> set:
    c = shop.cfg(guild_id)
    out = {t.get("role") for t in c.get("tiers") or [] if t.get("role")}
    for k in ("buyer_role", "customer_role"):
        if c.get(k):
            out.add(c[k])
    return {int(r) for r in out if r}


def _role_ok(guild, role_id) -> bool:
    if not role_id:
        return False
    role = guild.get_role(int(role_id))
    if role is None or role.managed:
        return False
    me = getattr(guild, "me", None)
    if me is not None and getattr(me, "top_role", None) is not None and role >= me.top_role:
        return False
    return True


async def _sync_level_roles(guild, member, level: int):
    levels = _levels(guild.id)
    mine = {int(lv["role"]) for lv in levels[:level] if lv.get("role")}
    blocked = _tier_roles(guild.id)
    for lv in levels:
        rid = lv.get("role")
        if not rid or not _role_ok(guild, rid) or int(rid) in blocked:
            continue
        role = guild.get_role(int(rid))
        try:
            if int(rid) in mine and role not in member.roles:
                await member.add_roles(role, reason="Level role")
            elif int(rid) not in mine and role in member.roles:
                await member.remove_roles(role, reason="Level role")
        except discord.HTTPException as ex:
            print(f"Leveling: role sync for {member} failed: {ex!r}")


async def _announce(guild, user_id: int, level: int, dest=None):
    lv = _levels(guild.id)[level - 1] if 0 < level <= len(_levels(guild.id)) else None
    text = f"you hit **level {level}** in **{guild.name}**."
    if lv and lv.get("reward"):
        text += f"\nreward; {lv['reward']}"
    member = guild.get_member(user_id)
    view = ui.panel("level up", text, kind="ok")
    if dest is not None:
        try:
            await dest.send(view=ui.lead(view, f"<@{user_id}>"), allowed_mentions=discord.AllowedMentions(users=True))
            return
        except discord.HTTPException:
            pass
    if member is not None:
        try:
            await member.send(view=view)
        except discord.HTTPException:
            pass


async def award(guild, user_id: int, amount: int, dest=None) -> dict:
    if amount <= 0:
        return {}
    c = cfg(guild.id)
    if not c.get("enabled", True):
        return {}
    rec = _data(guild.id).setdefault(str(user_id), {"xp": 0, "level": 0})
    before = level_for(guild.id, int(rec.get("xp") or 0))
    rec["xp"] = int(rec.get("xp") or 0) + int(amount)
    after = level_for(guild.id, rec["xp"])
    rec["level"] = after
    m.store.save()
    if after > before:
        member = guild.get_member(user_id)
        if member is not None:
            try:
                await _sync_level_roles(guild, member, after)
            except Exception as ex:
                print(f"Leveling: role sync for {member} failed: {ex!r}")
        await _announce(guild, user_id, after, dest=dest)
    return rec


async def on_chat_message(message: discord.Message):
    if message.guild is None or message.author.bot:
        return
    c = cfg(message.guild.id)
    if not c.get("enabled", True):
        return
    now = time.time()
    rec = _data(message.guild.id).setdefault(str(message.author.id), {"xp": 0, "level": 0, "last_msg": 0})
    if now - float(rec.get("last_msg") or 0) < max(0, int(c.get("message_cooldown") or 0)):
        return
    rec["last_msg"] = now
    m.store.save()
    await award(message.guild, message.author.id, int(c.get("xp_per_message") or 0), dest=message.channel)


async def award_spend(guild, user_id: int, amount: float):
    c = cfg(guild.id)
    if not c.get("enabled", True):
        return
    xp = int(round(float(amount or 0) * float(c.get("xp_per_dollar") or 0)))
    if xp > 0:
        await award(guild, user_id, xp)


def panel_data(guild_id: int) -> dict:
    c = cfg(guild_id)
    data = _data(guild_id)
    top = sorted(data.items(), key=lambda kv: -int(kv[1].get("xp") or 0))[:25]
    return {"enabled": bool(c.get("enabled", True)), "xp_per_message": c.get("xp_per_message"),
            "message_cooldown": c.get("message_cooldown"), "xp_per_dollar": c.get("xp_per_dollar"),
            "levels": _levels(guild_id),
            "top": [{"user": int(uid), "xp": int(v.get("xp") or 0), "level": level_for(guild_id, int(v.get("xp") or 0))}
                    for uid, v in top]}


class Leveling(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module

    @commands.command(name="level")
    @commands.guild_only()
    async def level_cmd(self, ctx, member: discord.Member = None):
        target = member or ctx.author
        rec = _data(ctx.guild.id).get(str(target.id)) or {"xp": 0, "level": 0}
        xp = int(rec.get("xp") or 0)
        level = level_for(ctx.guild.id, xp)
        nxt = next_level(ctx.guild.id, xp)
        rows = [("level", f"**{level}**"), ("xp", f"**{xp:,}**")]
        if nxt:
            have = xp - (_levels(ctx.guild.id)[level - 1]["xp"] if level else 0)
            need = nxt["xp"] - (_levels(ctx.guild.id)[level - 1]["xp"] if level else 0)
            bar = "▰" * max(0, min(10, round(have / need * 10))) + "▱" * max(0, 10 - max(0, min(10, round(have / need * 10))))
            rows.append(("next level", f"{bar} // **{need - have:,}** more xp to level {level + 1}"))
            role = ctx.guild.get_role(nxt["role"]) if nxt.get("role") else None
            if role:
                rows.append(("reward", role.mention))
        else:
            rows.append(("next level", "max level"))
        title = "your level" if target.id == ctx.author.id else f"{target.display_name}'s level"
        await ctx.send(view=ui.panel(title, rows=rows), allowed_mentions=discord.AllowedMentions.none())

    @commands.command(name="levels")
    @commands.guild_only()
    async def levels_cmd(self, ctx):
        data = _data(ctx.guild.id)
        if not data:
            return await ctx.send(view=ui.panel("level leaderboard", "nobody has earned xp yet. chat and buy to level up."))
        top = sorted(data.items(), key=lambda kv: -int(kv[1].get("xp") or 0))[:10]
        lines = []
        for i, (uid, v) in enumerate(top, 1):
            mem = ctx.guild.get_member(int(uid))
            name = mem.display_name if mem else str(uid)
            lines.append(f"**{i}.** {name} // level **{level_for(ctx.guild.id, int(v.get('xp') or 0))}** // {int(v.get('xp') or 0):,} xp")
        await ctx.send(view=ui.panel("level leaderboard", "\n".join(lines)))
