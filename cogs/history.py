import asyncio

import discord
from discord.ext import commands

import ui

m = None

ROLE_NAME = "Message History"
REASON = "History lock (,history)"


def hcfg(guild_id: int) -> dict:
    c = m.store.guild(guild_id).setdefault("history_lock", {})
    c.setdefault("on", False)
    c.setdefault("role", None)
    c.setdefault("skip", [])
    c.setdefault("top", None)
    return c


def top_chat_channel(guild):
    roles = newbie_roles(guild)
    for _cat, chans in guild.by_category():
        for ch in chans:
            if isinstance(ch, discord.TextChannel):
                perms = [ch.permissions_for(r) for r in roles]
                if any(p.view_channel and p.send_messages for p in perms):
                    return ch
    return None


def verified_role(guild):
    try:
        import verify
        v = verify.cfg(guild.id)
        if v.get("enabled") and v.get("role"):
            return guild.get_role(v["role"])
    except Exception:
        pass
    return None


def is_staff_role(role: discord.Role) -> bool:
    p = role.permissions
    return p.administrator or p.manage_guild or p.manage_messages or p.manage_channels


def why_skip(ch, guild, newbie_roles) -> str:
    c = hcfg(guild.id)
    if ch.id in c["skip"] or (ch.category_id and ch.category_id in c["skip"] and not isinstance(ch, discord.CategoryChannel)):
        return "skipped by you"
    if ch.id == c.get("top"):
        return "top chat channel"
    try:
        import verify
        if ch.id == verify.cfg(guild.id).get("channel"):
            return "verify channel"
    except Exception:
        pass
    perms = [ch.permissions_for(r) for r in newbie_roles]
    if not any(p.view_channel for p in perms):
        return "private"
    return ""


def newbie_roles(guild):
    roles = [guild.default_role]
    vr = verified_role(guild)
    if vr:
        roles.append(vr)
    return roles


async def lock_channel(ch, guild, hrole) -> str:
    reason = why_skip(ch, guild, newbie_roles(guild))
    if reason:
        return reason
    ow = dict(ch.overwrites)
    before = {k: v.pair() for k, v in ow.items()}
    ev = ow.get(guild.default_role, discord.PermissionOverwrite())
    ev.read_message_history = False
    ow[guild.default_role] = ev
    h = ow.get(hrole, discord.PermissionOverwrite())
    h.read_message_history = True
    ow[hrole] = h
    for target, o in list(ow.items()):
        if isinstance(target, discord.Role) and target not in (guild.default_role, hrole) \
                and not is_staff_role(target) and o.read_message_history is True:
            o.read_message_history = None
            if o.is_empty():
                del ow[target]
    if {k: v.pair() for k, v in ow.items()} == before:
        return "same"
    try:
        await ch.edit(overwrites=ow, reason=REASON)
        return "done"
    except discord.Forbidden:
        return "no permission"
    except discord.HTTPException as e:
        return f"error {e.status}"


async def unlock_channel(ch, guild):
    ow = dict(ch.overwrites)
    ev = ow.get(guild.default_role)
    if ev is None or ev.read_message_history is not False:
        return "same"
    ev.read_message_history = None
    if ev.is_empty():
        del ow[guild.default_role]
    try:
        await ch.edit(overwrites=ow, reason=REASON)
        return "done"
    except discord.HTTPException:
        return "failed"


def ordered_channels(guild):
    return list(guild.categories) + [c for c in guild.channels if not isinstance(c, discord.CategoryChannel)]


class History(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        self.bot = bot_module.bot
        self.busy = set()

    @commands.group(name="history", aliases=["historylock", "hlock"], invoke_without_command=True)
    @commands.guild_only()
    async def history_cmd(self, ctx):
        c = hcfg(ctx.guild.id)
        role = ctx.guild.get_role(c["role"]) if c["role"] else None
        p = m.PREFIX
        lines = [("status", "on: new people can't read old messages" if c["on"] and role else "off"),
                 ("open history", f"<#{c['top']}>" if c["on"] and c.get("top") else "-"),
                 ("role", role.mention + f" // {len(role.members)} people" if role else "none yet"),
                 ("skipped", " ".join(f"<#{i}>" for i in c["skip"]) or "none"),
                 ("", ""),
                 ("commands", f"`{p}history lock` // `{p}history unlock` // `{p}history give @user` // "
                              f"`{p}history take @user` // `{p}history skip #channel` // `{p}history unskip #channel`")]
        await m.safe_send(ctx, view=ui.card("history lock", "\n".join(f"{k}; {v}" if k else v for k, v in lines)))

    @history_cmd.command(name="lock", aliases=["on"])
    @commands.has_permissions(manage_guild=True)
    @commands.bot_has_permissions(manage_roles=True, manage_channels=True)
    async def lock_cmd(self, ctx):
        g = ctx.guild
        if g.id in self.busy:
            return await m.err(ctx, "already working on it, give it a moment.", title="history lock")
        self.busy.add(g.id)
        try:
            await self._lock(ctx)
        finally:
            self.busy.discard(g.id)

    async def _lock(self, ctx):
        g = ctx.guild
        c = hcfg(g.id)
        role = g.get_role(c["role"]) if c["role"] else None
        if role is None:
            role = discord.utils.get(g.roles, name=ROLE_NAME)
        if role is None:
            role = await g.create_role(name=ROLE_NAME, permissions=discord.Permissions.none(), reason=REASON)
        if role >= g.me.top_role:
            return await m.err(ctx, f"{role.mention} is above my role, so i can't give it out. drag my role above it.", title="history lock")
        c["role"] = role.id
        top = top_chat_channel(g)
        c["top"] = top.id if top else None
        if top:
            await unlock_channel(top, g)
        try:
            import community
            ar = community.cfg(g.id)["autorole"]
            for k in ("humans", "bots"):
                if role.id in ar.get(k, []):
                    ar[k].remove(role.id)
        except Exception:
            pass
        m.store.save()

        status = await ctx.reply(view=ui.card("history lock", "working on it // setting up channels…"), mention_author=False)

        results = {}
        for ch in ordered_channels(g):
            r = await lock_channel(ch, g, role)
            results.setdefault(r, []).append(ch)

        if not g.chunked:
            try:
                await g.chunk()
            except discord.HTTPException:
                pass
        todo = [mem for mem in g.members if not mem.bot and role not in mem.roles]
        given, failed = 0, 0
        for i, mem in enumerate(todo, 1):
            try:
                await mem.add_roles(role, reason=REASON)
                given += 1
            except discord.HTTPException:
                failed += 1
            if i % 25 == 0:
                try:
                    await status.edit(view=ui.card("history lock",
                                      f"working on it // giving {role.mention} to current members… {i}/{len(todo)}"))
                except discord.HTTPException:
                    pass
                await asyncio.sleep(1)

        c["on"] = True
        m.store.save()
        locked = results.get("done", []) + results.get("same", [])
        left = {k: v for k, v in results.items() if k not in ("done", "same", "private", "top chat channel")}
        lines = [("locked", f"{len(locked)} channel{'s' if len(locked) != 1 else ''}"),
                 ("open history", f"<#{c['top']}> (top chat channel)" if c["top"] else "none, no channel new people can type in"),
                 ("role", f"{role.mention} given to {given} current member{'s' if given != 1 else ''}"
                          + (f" // {failed} failed" if failed else ""))]
        for why, chans in left.items():
            lines.append((f"left alone ({why})", " ".join(ch.mention for ch in chans[:15]) + (f" +{len(chans) - 15}" if len(chans) > 15 else "")))
        text = ("\n".join(f"{k}; {v}" for k, v in lines) +
                f"\n\n-# new people only see messages from after they joined. "
                f"give {role.mention} (`{m.PREFIX}history give @user`) to let someone read older messages.")
        try:
            await status.edit(view=ui.card("history lock on", text))
        except discord.HTTPException:
            await m.ok(ctx, text, title="history lock on")

    @history_cmd.command(name="unlock", aliases=["off"])
    @commands.has_permissions(manage_guild=True)
    @commands.bot_has_permissions(manage_roles=True, manage_channels=True)
    async def unlock_cmd(self, ctx):
        g = ctx.guild
        c = hcfg(g.id)
        async with ctx.typing():
            n = 0
            for ch in ordered_channels(g):
                if await unlock_channel(ch, g) == "done":
                    n += 1
            role = g.get_role(c["role"]) if c["role"] else None
            if role:
                try:
                    await role.delete(reason=REASON)
                except discord.HTTPException:
                    pass
        c.update(on=False, role=None, top=None)
        m.store.save()
        await m.ok(ctx, f"history lock is off. everyone can read message history again ({n} channels changed).", title="history lock")

    async def _role_or_err(self, ctx):
        c = hcfg(ctx.guild.id)
        role = ctx.guild.get_role(c["role"]) if c["role"] else None
        if not c["on"] or role is None:
            await m.err(ctx, f"history lock isn't on. use `{m.PREFIX}history lock` first.", title="history lock")
            return None
        return role

    @history_cmd.command(name="give", aliases=["allow", "add"])
    @commands.has_permissions(manage_roles=True)
    async def give_cmd(self, ctx, member: discord.Member):
        role = await self._role_or_err(ctx)
        if role:
            await member.add_roles(role, reason=f"{REASON} by {ctx.author}")
            await m.ok(ctx, f"{member.mention} can read message history now.", title="history lock")

    @history_cmd.command(name="take", aliases=["remove", "deny"])
    @commands.has_permissions(manage_roles=True)
    async def take_cmd(self, ctx, member: discord.Member):
        role = await self._role_or_err(ctx)
        if role:
            await member.remove_roles(role, reason=f"{REASON} by {ctx.author}")
            await m.ok(ctx, f"{member.mention} can't read old messages anymore.", title="history lock")

    @history_cmd.command(name="skip", aliases=["exclude"])
    @commands.has_permissions(manage_guild=True)
    async def skip_cmd(self, ctx, channel: discord.abc.GuildChannel):
        c = hcfg(ctx.guild.id)
        if channel.id not in c["skip"]:
            c["skip"].append(channel.id)
            m.store.save()
        if c["on"]:
            await unlock_channel(channel, ctx.guild)
        await m.ok(ctx, f"{channel.mention} is left alone now, new people can read its history.", title="history lock")

    @history_cmd.command(name="unskip", aliases=["include"])
    @commands.has_permissions(manage_guild=True)
    async def unskip_cmd(self, ctx, channel: discord.abc.GuildChannel):
        c = hcfg(ctx.guild.id)
        if channel.id in c["skip"]:
            c["skip"].remove(channel.id)
            m.store.save()
        role = ctx.guild.get_role(c["role"]) if c["role"] else None
        result = await lock_channel(channel, ctx.guild, role) if c["on"] and role else "lock is off"
        note = "" if result in ("done", "same", "lock is off") else f" (not locked: {result})"
        await m.ok(ctx, f"{channel.mention} follows the history lock again.{note}", title="history lock")

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel):
        c = hcfg(channel.guild.id)
        if not c["on"] or not c["role"]:
            return
        role = channel.guild.get_role(c["role"])
        if role is None:
            return
        await asyncio.sleep(2)
        try:
            channel = channel.guild.get_channel(channel.id) or channel
            await lock_channel(channel, channel.guild, role)
        except Exception as e:
            print(f"History lock on new channel failed: {e}")
