import asyncio
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

m = None
AUTO_DEFER = 2.2


def ANYWHERE(cmd):
    cmd = app_commands.allowed_installs(guilds=True, users=True)(cmd)
    return app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)(cmd)


def GUILDONLY(cmd):
    cmd = app_commands.allowed_installs(guilds=True, users=False)(cmd)
    return app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)(cmd)


class SlashContext(commands.Context):

    def __init__(self, **kw):
        super().__init__(**kw)
        self._lock = asyncio.Lock()
        self.sent = False

    async def send(self, *args, **kwargs):
        async with self._lock:
            msg = await super().send(*args, **kwargs)
        self.sent = True
        return msg

    async def defer_now(self, ephemeral: bool = False):
        async with self._lock:
            if self.interaction and not self.interaction.response.is_done() and not self.interaction.is_expired():
                try:
                    await self.interaction.response.defer(ephemeral=ephemeral)
                except (discord.HTTPException, discord.InteractionResponded):
                    pass

    def typing(self, *, ephemeral: bool = False):
        return _Defer(self, ephemeral)


class _Defer:
    def __init__(self, ctx, ephemeral):
        self.ctx, self.ephemeral = ctx, ephemeral

    def __await__(self):
        return self.ctx.defer_now(self.ephemeral).__await__()

    async def __aenter__(self):
        await self.ctx.defer_now(self.ephemeral)

    async def __aexit__(self, *exc):
        return False


async def run(interaction: discord.Interaction, name: str, *args, convert=None, **kwargs):
    bot = interaction.client
    cmd = bot.get_command(name)
    if cmd is None:
        return await interaction.response.send_message(f"`{name}` isn't loaded right now.", ephemeral=True)
    ctx = await SlashContext.from_interaction(interaction)
    ctx.command, ctx.invoked_with = cmd, cmd.name

    async def auto_defer():
        await asyncio.sleep(AUTO_DEFER)
        await ctx.defer_now()
    timer = asyncio.create_task(auto_defer())

    try:
        if not await cmd.can_run(ctx):
            raise commands.CheckFailure("")
        if convert:
            args = await convert(*args) if asyncio.iscoroutinefunction(convert) else convert(*args)
        await cmd.call_before_hooks(ctx)
        try:
            if cmd.cog is not None:
                await cmd.callback(cmd.cog, ctx, *args, **kwargs)
            else:
                await cmd.callback(ctx, *args, **kwargs)
        finally:
            await cmd.call_after_hooks(ctx)
    except Exception as e:
        if not isinstance(e, commands.CommandError):
            e = commands.CommandInvokeError(e)
        ctx.command_failed = True
        await bot.on_command_error(ctx, e)
    finally:
        timer.cancel()

    if not ctx.sent:
        try:
            if not interaction.response.is_done():
                await interaction.response.send_message("done.", ephemeral=True)
            else:
                await interaction.delete_original_response()
        except discord.HTTPException:
            pass


def _hours(user, duration):
    return user, m.parse_hours(duration)


def _duration(member, duration):
    import modtools
    return member, modtools.parse_duration(duration)


class Slash(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module

    profile = ANYWHERE(app_commands.Group(name="profile", description="Profile cards"))

    @profile.command(name="roblox", description="Roblox profile card")
    @app_commands.describe(user="roblox username or user id (empty = your linked account)")
    async def p_roblox(self, i: discord.Interaction, user: Optional[str] = None):
        await run(i, "roblox", user=user or "")

    @ANYWHERE
    @app_commands.command(name="mourn", description="mourn profile card")
    @app_commands.describe(user="mourn username")
    async def mourn(self, i: discord.Interaction, user: Optional[str] = None):
        await run(i, "mourn", user=user or "")

    @profile.command(name="tiktok", description="TikTok profile card")
    @app_commands.describe(user="tiktok username")
    async def p_tiktok(self, i: discord.Interaction, user: str):
        await run(i, "tiktok", user=user)

    @profile.command(name="instagram", description="Instagram profile card")
    @app_commands.describe(user="instagram username")
    async def p_instagram(self, i: discord.Interaction, user: str):
        await run(i, "instagram", user=user)

    @profile.command(name="twitch", description="Twitch channel card")
    @app_commands.describe(user="twitch username")
    async def p_twitch(self, i: discord.Interaction, user: str):
        await run(i, "twitch", user=user)

    @profile.command(name="x", description="X (twitter) profile card")
    @app_commands.describe(user="x username")
    async def p_x(self, i: discord.Interaction, user: str):
        await run(i, "x", user=user)

    @profile.command(name="steam", description="Steam profile card")
    @app_commands.describe(user="steam id, custom url name or profile link")
    async def p_steam(self, i: discord.Interaction, user: str):
        await run(i, "steam", user=user)

    @profile.command(name="youtube", description="YouTube channel card")
    @app_commands.describe(channel="channel name, @handle or link")
    async def p_youtube(self, i: discord.Interaction, channel: str):
        await run(i, "youtube", channel=channel)

    mod = GUILDONLY(app_commands.Group(name="mod", description="Moderation commands"))

    @mod.command(name="ban", description="Ban someone (works with a user id too)")
    @app_commands.default_permissions(ban_members=True)
    async def m_ban(self, i: discord.Interaction, user: discord.User, reason: Optional[str] = None):
        await run(i, "ban", user, reason=reason or "No reason provided")

    @mod.command(name="tempban", description="Ban someone for a while")
    @app_commands.describe(duration="e.g. 12h, 3d, 1w")
    @app_commands.default_permissions(ban_members=True)
    async def m_tempban(self, i: discord.Interaction, user: discord.User, duration: str, reason: Optional[str] = None):
        await run(i, "tempban", user, duration, reason=reason or "No reason provided", convert=_hours)

    @mod.command(name="unban", description="Unban someone by id or name")
    @app_commands.describe(user="user id or name")
    @app_commands.default_permissions(ban_members=True)
    async def m_unban(self, i: discord.Interaction, user: str, reason: Optional[str] = None):
        await run(i, "unban", user, reason=reason or "No reason provided")

    @mod.command(name="kick", description="Kick a member")
    @app_commands.default_permissions(kick_members=True)
    async def m_kick(self, i: discord.Interaction, member: discord.Member, reason: Optional[str] = None):
        await run(i, "kick", member, reason=reason or "No reason provided")

    @mod.command(name="timeout", description="Time someone out")
    @app_commands.describe(duration="e.g. 10m, 2h, 1d (max 28d)")
    @app_commands.default_permissions(moderate_members=True)
    async def m_timeout(self, i: discord.Interaction, member: discord.Member, duration: str, reason: Optional[str] = None):
        await run(i, "timeout", member, duration, reason=reason or "No reason provided", convert=_duration)

    @mod.command(name="untimeout", description="Remove someone's timeout")
    @app_commands.default_permissions(moderate_members=True)
    async def m_untimeout(self, i: discord.Interaction, member: discord.Member, reason: Optional[str] = None):
        await run(i, "untimeout", member, reason=reason or "No reason provided")

    @mod.command(name="warn", description="Warn a member")
    @app_commands.default_permissions(moderate_members=True)
    async def m_warn(self, i: discord.Interaction, member: discord.Member, reason: Optional[str] = None):
        await run(i, "warn", member, reason=reason or "No reason provided")

    @mod.command(name="warnings", description="See someone's warnings")
    @app_commands.default_permissions(moderate_members=True)
    async def m_warnings(self, i: discord.Interaction, user: discord.User):
        await run(i, "warnings", user)

    @mod.command(name="purge", description="Delete messages (pinned ones are kept)")
    @app_commands.describe(amount="how many messages, or 'all'", user="only delete this person's messages")
    @app_commands.default_permissions(manage_messages=True)
    async def m_purge(self, i: discord.Interaction, amount: Optional[str] = None, user: Optional[discord.User] = None):
        await run(i, "purge", user, amount)

    @mod.command(name="lock", description="Lock a channel so members can't talk")
    @app_commands.default_permissions(manage_channels=True)
    async def m_lock(self, i: discord.Interaction, channel: Optional[discord.TextChannel] = None,
                     reason: Optional[str] = None):
        await run(i, "lock", channel, reason=reason or "No reason provided")

    @mod.command(name="unlock", description="Unlock a channel")
    @app_commands.default_permissions(manage_channels=True)
    async def m_unlock(self, i: discord.Interaction, channel: Optional[discord.TextChannel] = None):
        await run(i, "unlock", channel)

    @mod.command(name="slowmode", description="Set a channel's slowmode")
    @app_commands.describe(duration="e.g. 5s, 1m, 2h, or off")
    @app_commands.default_permissions(manage_channels=True)
    async def m_slowmode(self, i: discord.Interaction, duration: str, channel: Optional[discord.TextChannel] = None):
        await run(i, "slowmode", duration, channel)

    ticket = app_commands.Group(name="ticket", description="Ticket commands", guild_only=True)

    @ticket.command(name="close", description="Close this ticket")
    async def t_close(self, i: discord.Interaction, reason: Optional[str] = None):
        await run(i, "close", reason=reason or "")

    @ticket.command(name="add", description="Give people or roles access to this ticket")
    @app_commands.describe(users="@mentions, roles or ids, separated by spaces")
    async def t_add(self, i: discord.Interaction, users: str):
        await run(i, "add", users=users)

    @ticket.command(name="remove", description="Take people or roles out of this ticket")
    @app_commands.describe(users="@mentions, roles or ids, separated by spaces")
    async def t_remove(self, i: discord.Interaction, users: str):
        await run(i, "remove", users=users)

    @ticket.command(name="rename", description="Rename this ticket")
    async def t_rename(self, i: discord.Interaction, name: str):
        await run(i, "rename", name=name)

    @ticket.command(name="transcripts", description="Find closed tickets")
    @app_commands.describe(search="#number, user, user id or a word")
    async def t_transcripts(self, i: discord.Interaction, search: Optional[str] = None):
        await run(i, "transcripts", query=search or "")

    @ticket.command(name="transcript", description="One closed ticket's card and chat link")
    async def t_transcript(self, i: discord.Interaction, number: str):
        await run(i, "transcript", number)

    spending = ANYWHERE(app_commands.Group(name="spending", description="Your personal spending tracker"))

    @spending.command(name="add", description="Log something you spent money on")
    @app_commands.describe(amount="how much, e.g. 12.50", category="e.g. food, games, bills", note="optional note")
    async def sp_add(self, i: discord.Interaction, amount: float, category: str, note: Optional[str] = None):
        import spending as personal
        await personal.slash_add(i, "spend", amount, category, note)

    @spending.command(name="today", description="What you spent today")
    async def sp_today(self, i: discord.Interaction):
        import spending as personal
        await personal.slash_period(i, "spend", "today")

    @spending.command(name="week", description="What you spent in the last 7 days")
    async def sp_week(self, i: discord.Interaction):
        import spending as personal
        await personal.slash_period(i, "spend", "week")

    @spending.command(name="month", description="What you spent this month")
    async def sp_month(self, i: discord.Interaction):
        import spending as personal
        await personal.slash_period(i, "spend", "month")

    @spending.command(name="history", description="Your latest spending entries")
    @app_commands.describe(n="how many to show (default 10, max 25)")
    async def sp_history(self, i: discord.Interaction, n: Optional[int] = None):
        import spending as personal
        await personal.slash_history(i, "spend", n)

    @spending.command(name="remove", description="Remove your most recent spending entry")
    async def sp_remove(self, i: discord.Interaction):
        import spending as personal
        await personal.slash_remove(i, "spend")

    @spending.command(name="budget", description="Set a monthly budget for a category")
    @app_commands.describe(category="e.g. food, games, bills", amount="monthly limit, e.g. 200")
    async def sp_budget(self, i: discord.Interaction, category: str, amount: float):
        import spending as personal
        await personal.slash_budget(i, category, amount)

    @spending.command(name="budgets", description="Your budgets and what's left of them this month")
    async def sp_budgets(self, i: discord.Interaction):
        import spending as personal
        await personal.slash_budgets(i)

    @spending.command(name="summary", description="Your money this month: income, spending, net and budgets")
    async def sp_summary(self, i: discord.Interaction):
        import spending as personal
        await personal.slash_summary(i)

    income = ANYWHERE(app_commands.Group(name="income", description="Your personal income tracker"))

    @income.command(name="add", description="Log money you got")
    @app_commands.describe(amount="how much, e.g. 250", source="e.g. sales, wages, gifts", note="optional note")
    async def in_add(self, i: discord.Interaction, amount: float, source: str, note: Optional[str] = None):
        import spending as personal
        await personal.slash_add(i, "income", amount, source, note)

    @income.command(name="today", description="What you earned today")
    async def in_today(self, i: discord.Interaction):
        import spending as personal
        await personal.slash_period(i, "income", "today")

    @income.command(name="week", description="What you earned in the last 7 days")
    async def in_week(self, i: discord.Interaction):
        import spending as personal
        await personal.slash_period(i, "income", "week")

    @income.command(name="month", description="What you earned this month, by source")
    async def in_month(self, i: discord.Interaction):
        import spending as personal
        await personal.slash_period(i, "income", "month")

    @income.command(name="history", description="Your latest income entries")
    @app_commands.describe(n="how many to show (default 10, max 25)")
    async def in_history(self, i: discord.Interaction, n: Optional[int] = None):
        import spending as personal
        await personal.slash_history(i, "income", n)

    @income.command(name="remove", description="Remove your most recent income entry")
    async def in_remove(self, i: discord.Interaction):
        import spending as personal
        await personal.slash_remove(i, "income")

    @income.command(name="summary", description="Your money this month: income, spending, net and budgets")
    async def in_summary(self, i: discord.Interaction):
        import spending as personal
        await personal.slash_summary(i)

    @ANYWHERE
    @app_commands.command(name="assistant", description="Your personal money assistant panel")
    async def assistant_panel(self, i: discord.Interaction):
        import spending as personal
        await personal.slash_assistant_panel(i)

    @app_commands.command(name="mysub", description="Your active subscriptions in this server")
    async def mysub_cmd(self, i: discord.Interaction):
        await run(i, "mysub")

    @ANYWHERE
    @app_commands.command(name="vouches", description="Server vouch and payment totals")
    async def vouches_cmd(self, i: discord.Interaction):
        import ui
        if i.guild is None:
            return await i.response.send_message(
                view=ui.panel("vouches", "server totals need a server. use this in the server you want totals for.", kind="err"),
                ephemeral=True)
        import shop
        import vouch
        totals = vouch.server_totals(i.guild.id)
        rows = [("vouches", f"**{totals['vouches']}**"),
                ("payments received", f"**{shop.money(totals['received'])}**")]
        if abs(totals["spend"] - totals["received"]) >= 0.01:
            rows.append(("spend recorded", f"**{shop.money(totals['spend'])}**"))
        if totals["average"] is not None:
            rows.append(("average rating", f"{vouch.stars_text(round(totals['average']))} ({totals['average']}/5)"))
        await i.response.send_message(view=ui.panel("vouches", rows=rows, icon_name="star"),
                                      allowed_mentions=discord.AllowedMentions.none())
