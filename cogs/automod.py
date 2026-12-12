import discord
from discord.ext import commands

import modtools
import ui

m = None

PREFIX = "automod: "

RULES = [
    {
        "name": "scam phrases",
        "trigger": discord.AutoModTrigger(
            type=discord.AutoModRuleTriggerType.keyword,
            keyword_filter=[
                "free robux", "free nitro", "free steam", "free discord nitro",
                "claim your nitro", "verify your account", "verify to claim",
                "double your robux", "free robux generator", "robux generator",
                "click here to claim", "you won nitro", "nitro giveaway",
            ],
        ),
    },
    {
        "name": "scam domains",
        "trigger": discord.AutoModTrigger(
            type=discord.AutoModRuleTriggerType.keyword,
            keyword_filter=[
                "*nitro-gift*", "*free-nitro*", "*discord-gift*", "*robux-free*",
                "*steam-gift*", "*discord-nitro*", "*nitro-free*",
            ],
        ),
    },
    {
        "name": "self promo invites",
        "trigger": discord.AutoModTrigger(
            type=discord.AutoModRuleTriggerType.keyword,
            keyword_filter=[
                "*discord.gg/*", "*dsc.gg/*", "*discord.com/invite*",
                "*discordapp.com/invite*",
            ],
        ),
    },
    {
        "name": "doxxing patterns",
        "trigger": discord.AutoModTrigger(
            type=discord.AutoModRuleTriggerType.keyword,
            regex_patterns=[
                r"\b\d{3}[-. ]\d{3}[-. ]\d{4}\b",
                r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
            ],
        ),
    },
    {
        "name": "link spam",
        "trigger": discord.AutoModTrigger(
            type=discord.AutoModRuleTriggerType.keyword,
            regex_patterns=[r"(https?://\S+\s*){3,}"],
        ),
    },
    {
        "name": "crypto scam phrases",
        "trigger": discord.AutoModTrigger(
            type=discord.AutoModRuleTriggerType.keyword,
            keyword_filter=[
                "double your crypto", "double your btc", "double your eth",
                "send 0.1 btc", "send 1 btc", "guaranteed profit",
                "guaranteed returns", "investment opportunity",
                "crypto giveaway", "send eth and get",
            ],
        ),
    },
    {
        "name": "flagged words",
        "trigger": discord.AutoModTrigger(
            type=discord.AutoModRuleTriggerType.keyword_preset,
            presets=discord.AutoModPresets(
                profanity=True, sexual_content=True, slurs=True,
            ),
        ),
    },
    {
        "name": "spam",
        "trigger": discord.AutoModTrigger(
            type=discord.AutoModRuleTriggerType.spam,
        ),
    },
    {
        "name": "mention spam",
        "trigger": discord.AutoModTrigger(
            type=discord.AutoModRuleTriggerType.mention_spam,
            mention_limit=5,
        ),
    },
    {
        "name": "profile names",
        "trigger": discord.AutoModTrigger(
            type=discord.AutoModRuleTriggerType.member_profile,
            keyword_filter=[
                "admin", "official", "staff", "moderator", "owner", "support",
            ],
        ),
    },
]


def _alert_channel(guild):
    try:
        channel_id = modtools.cfg(guild.id)["modlog"]["channel"]
    except Exception:
        return None
    if not channel_id:
        return None
    channel = guild.get_channel(channel_id)
    return channel if isinstance(channel, discord.TextChannel) else None


def _actions(guild):
    actions = [discord.AutoModRuleAction(
        type=discord.AutoModRuleActionType.block_message,
    )]
    channel = _alert_channel(guild)
    if channel is not None:
        actions.append(discord.AutoModRuleAction(
            type=discord.AutoModRuleActionType.send_alert_message,
            channel_id=channel.id,
        ))
    return actions


async def _own_rules(guild):
    rules = await guild.fetch_automod_rules()
    me = guild.me.id if guild.me is not None else None
    return [r for r in rules if r.creator_id == me and r.name.startswith(PREFIX)]


class AutoMod(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module

    @commands.group(name="automod", invoke_without_command=True)
    @commands.guild_only()
    async def automod_cmd(self, ctx):
        rows = [
            ("setup", f"`{m.PREFIX}automod setup`"),
            ("status", f"`{m.PREFIX}automod status`"),
            ("remove", f"`{m.PREFIX}automod remove`"),
        ]
        await ctx.send(view=ui.panel(
            "automod",
            "creates the full set of 10 native automod rules in this server. setup skips any that already exist.",
            rows=rows,
        ))

    @automod_cmd.command(name="setup")
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    @commands.bot_has_permissions(manage_guild=True)
    async def automod_setup_cmd(self, ctx):
        guild = ctx.guild
        try:
            existing = {r.name for r in await _own_rules(guild)}
        except discord.Forbidden:
            return await ctx.send(view=ui.panel(
                "automod", "i need the manage server permission to read the automod rules.", kind="err",
            ))
        except discord.HTTPException:
            return await ctx.send(view=ui.panel(
                "automod", "discord wouldnt give me the automod rules right now, try again in a bit.", kind="err",
            ))
        created, skipped, failed = [], [], []
        actions = _actions(guild)
        for spec in RULES:
            name = PREFIX + spec["name"]
            if name in existing:
                skipped.append(spec["name"])
                continue
            try:
                await guild.create_automod_rule(
                    name=name,
                    event_type=discord.AutoModRuleEventType.message_send,
                    trigger=spec["trigger"],
                    actions=actions,
                    enabled=True,
                    reason=f"automod setup by {ctx.author} ({ctx.author.id})",
                )
            except (discord.Forbidden, discord.HTTPException):
                failed.append(spec["name"])
            else:
                created.append(spec["name"])
        total = len(created) + len(skipped)
        lines = []
        if created:
            lines.append(("created", ", ".join(created)))
        if skipped:
            lines.append(("already there", ", ".join(skipped)))
        if failed:
            lines.append(("failed", ", ".join(failed)))
        lines.append(("rules in this server", f"{total}/10"))
        await ctx.send(view=ui.panel(
            "automod",
            "done. the rules block the message and alert the mod log channel when one is set.",
            rows=lines,
            kind="ok" if not failed else "warn",
        ))

    @automod_cmd.command(name="status")
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    @commands.bot_has_permissions(manage_guild=True)
    async def automod_status_cmd(self, ctx):
        try:
            rules = await _own_rules(ctx.guild)
        except discord.Forbidden:
            return await ctx.send(view=ui.panel(
                "automod", "i need the manage server permission to read the automod rules.", kind="err",
            ))
        except discord.HTTPException:
            return await ctx.send(view=ui.panel(
                "automod", "discord wouldnt give me the automod rules right now, try again in a bit.", kind="err",
            ))
        if not rules:
            return await ctx.send(view=ui.panel(
                "automod", f"no automod rules from me here yet. run `{m.PREFIX}automod setup` to create all 10.",
            ))
        rows = [(r.name[len(PREFIX):], "on" if r.enabled else "off") for r in rules]
        rows.append(("rules in this server", f"{len(rules)}/10"))
        await ctx.send(view=ui.panel("automod", "", rows=rows))

    @automod_cmd.command(name="remove")
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    @commands.bot_has_permissions(manage_guild=True)
    async def automod_remove_cmd(self, ctx):
        try:
            rules = await _own_rules(ctx.guild)
        except discord.Forbidden:
            return await ctx.send(view=ui.panel(
                "automod", "i need the manage server permission to read the automod rules.", kind="err",
            ))
        except discord.HTTPException:
            return await ctx.send(view=ui.panel(
                "automod", "discord wouldnt give me the automod rules right now, try again in a bit.", kind="err",
            ))
        if not rules:
            return await ctx.send(view=ui.panel("automod", "there are no automod rules from me to remove here."))
        removed, failed = [], []
        for rule in rules:
            try:
                await rule.delete(reason=f"automod remove by {ctx.author} ({ctx.author.id})")
            except (discord.Forbidden, discord.HTTPException):
                failed.append(rule.name)
            else:
                removed.append(rule.name)
        lines = []
        if removed:
            lines.append(("removed", f"{len(removed)} rules"))
        if failed:
            lines.append(("failed", ", ".join(failed)))
        await ctx.send(view=ui.panel(
            "automod", "done." if not failed else "some rules wouldnt delete.",
            rows=lines, kind="ok" if not failed else "warn",
        ))
