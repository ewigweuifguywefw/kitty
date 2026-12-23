
import asyncio
import copy
import json
import os
import re
import sys
import time
import traceback
from collections import defaultdict, deque
from datetime import timedelta
from pathlib import Path
from typing import Optional, Union

import discord
from discord.ext import commands, tasks

_ROOT = Path(__file__).resolve().parent
for _sub in ("cards", "cogs", "core"):
    if str(_ROOT / _sub) not in sys.path:
        sys.path.insert(0, str(_ROOT / _sub))

import ui
import owners
from dotenv import load_dotenv

import ai
import notifiers
import voicemaster
import modtools
import selfpurge
import stats
import community
import responders
import giveaways
import tickets
import aimod
import verify
import economy
import extras
import uno
import tea
import ttt
import quote
import roblox
import roblox_banner
import roblox_cloud
import socials
import history
import slash
import indiefeed
import antinuke
import automod
import premium
import shop
import crypto
import vouch
import robuxshop
import limiteds
import proxy
import blacklist
import spending
import style
import help_menu
import restore
import receipts
import watches
import bundles
import giftcards
import leveling
import auctions
import rep
import wallettrack
import setupcmds
import digest
import socute

PREFIX = ","
COLOR = 0x2B2D31
GREEN = 0x57F287
RED = 0xED4245

BASE_DIR = Path(__file__).resolve().parent
DATA_FILE = BASE_DIR / os.environ.get("BOT_DATA_FILE", "data.json")
BOT_KEY_SUFFIX = "_2" if DATA_FILE.name == "data2.json" else ""
ai.KEY_SUFFIX = BOT_KEY_SUFFIX

DEFAULT_ANTISPAM = {
    "enabled": False,
    "max_messages": 5,
    "seconds": 5,
    "action": "timeout",
    "timeout_minutes": 10,
    "ignored_channels": [],
    "exempt_roles": [],
}


class Store:

    def __init__(self, path: Path):
        self.path = path
        self.data = {"guilds": {}, "tempbans": []}
        if path.exists():
            try:
                self.data = json.loads(path.read_text("utf-8"))
            except Exception:
                path.rename(path.with_suffix(".broken.json"))
                print("data.json was unreadable; it was renamed to data.broken.json")
        self.data.setdefault("guilds", {})
        self.data.setdefault("tempbans", [])
        self.data.setdefault("presence", {"type": "competing", "text": "alumni's harem", "status": "online"})

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2), "utf-8")
        os.replace(tmp, self.path)

    def guild(self, guild_id: int) -> dict:
        g = self.data["guilds"].setdefault(str(guild_id), {})
        g.setdefault("banned_words", [])
        spam = g.setdefault("antispam", {})
        for key, value in DEFAULT_ANTISPAM.items():
            spam.setdefault(key, copy.deepcopy(value))
        return g


store = Store(DATA_FILE)
owners.store = store
ui.store = store


class ModBot(commands.Bot):
    async def setup_hook(self):
        if not background_loop.is_running():
            background_loop.start()
        if not notifier_loop.is_running():
            notifier_loop.start()
        self.add_view(voicemaster.Controls())
        if self.get_cog("ModTools") is None:
            await self.add_cog(modtools.ModTools(sys.modules[__name__]))
        if self.get_cog("Stats") is None:
            await self.add_cog(stats.Stats(sys.modules[__name__]))
        if self.get_cog("Community") is None:
            await self.add_cog(community.Community(sys.modules[__name__]))
            await self.add_cog(responders.Responders(sys.modules[__name__]))
            await self.add_cog(giveaways.Giveaways(sys.modules[__name__]))
            await self.add_cog(tickets.Tickets(sys.modules[__name__]))
            await self.add_cog(aimod.AIMod(sys.modules[__name__]))
            await self.add_cog(verify.Verify(sys.modules[__name__]))
            await self.add_cog(economy.Economy(sys.modules[__name__]))
        if self.get_cog("Extras") is None:
            await self.add_cog(extras.Extras(sys.modules[__name__]))
        if self.get_cog("Uno") is None:
            await self.add_cog(uno.Uno(sys.modules[__name__]))
        if self.get_cog("Tea") is None:
            await self.add_cog(tea.Tea(sys.modules[__name__]))
        if self.get_cog("TicTacToe") is None:
            await self.add_cog(ttt.TicTacToe(sys.modules[__name__]))
        if self.get_cog("Quote") is None:
            await self.add_cog(quote.Quote(sys.modules[__name__]))
        if self.get_cog("Roblox") is None:
            await self.add_cog(roblox.Roblox(sys.modules[__name__]))
        if self.get_cog("Socials") is None:
            await self.add_cog(socials.Socials(sys.modules[__name__]))
        if self.get_cog("History") is None:
            await self.add_cog(history.History(sys.modules[__name__]))
        if self.get_cog("Shop") is None:
            await self.add_cog(shop.Shop(sys.modules[__name__]))
        if self.get_cog("Crypto") is None:
            await self.add_cog(crypto.Crypto(sys.modules[__name__]))
        if self.get_cog("Vouch") is None:
            await self.add_cog(vouch.Vouch(sys.modules[__name__]))
        if self.get_cog("RobuxShop") is None:
            await self.add_cog(robuxshop.RobuxShop(sys.modules[__name__]))
        if self.get_cog("Limiteds") is None:
            await self.add_cog(limiteds.Limiteds(sys.modules[__name__]))
        if self.get_cog("Proxy") is None:
            await self.add_cog(proxy.Proxy(sys.modules[__name__]))
        if self.get_cog("Blacklist") is None:
            await self.add_cog(blacklist.Blacklist(sys.modules[__name__]))
        if self.get_cog("Spending") is None:
            await self.add_cog(spending.Spending(sys.modules[__name__]))
        if self.get_cog("Restore") is None:
            await self.add_cog(restore.Restore(sys.modules[__name__]))
        if self.get_cog("Antinuke") is None:
            await self.add_cog(antinuke.Antinuke(sys.modules[__name__]))
        if self.get_cog("AutoMod") is None:
            await self.add_cog(automod.AutoMod(sys.modules[__name__]))
        if self.get_cog("Premium") is None:
            await self.add_cog(premium.Premium(sys.modules[__name__]))
        if self.get_cog("IndieFeed") is None:
            await self.add_cog(indiefeed.IndieFeed(sys.modules[__name__]))
        if self.get_cog("Slash") is None:
            await self.add_cog(slash.Slash(sys.modules[__name__]))
        if self.get_cog("Watches") is None:
            await self.add_cog(watches.Watches(sys.modules[__name__]))
        if self.get_cog("Bundles") is None:
            await self.add_cog(bundles.Bundles(sys.modules[__name__]))
        if self.get_cog("Giftcards") is None:
            await self.add_cog(giftcards.Giftcards(sys.modules[__name__]))
        if self.get_cog("Leveling") is None:
            await self.add_cog(leveling.Leveling(sys.modules[__name__]))
        if self.get_cog("Auctions") is None:
            await self.add_cog(auctions.Auctions(sys.modules[__name__]))
        if self.get_cog("Rep") is None:
            await self.add_cog(rep.Rep(sys.modules[__name__]))
        if self.get_cog("WalletTrack") is None:
            await self.add_cog(wallettrack.WalletTrack(sys.modules[__name__]))
        if self.get_cog("SetupCmds") is None:
            await self.add_cog(setupcmds.SetupCmds(sys.modules[__name__]))
        if self.get_cog("Digest") is None:
            await self.add_cog(digest.Digest(sys.modules[__name__]))
        if self.get_cog("Socute") is None:
            await self.add_cog(socute.Socute(sys.modules[__name__]))
        self.add_view(giveaways.GiveawayView())
        self.add_view(tickets.PanelView())
        self.add_dynamic_items(tickets.TypeButton, tickets.TypeMenu)
        self.add_dynamic_items(tickets.OpenButton, tickets.CloseButton, tickets.ClaimButton)
        self.add_dynamic_items(tickets.RateButton)
        self.add_dynamic_items(indiefeed.PickMenu)
        self.add_dynamic_items(modtools.CopyIdButton)
        self.add_dynamic_items(shop.ShopMenu, shop.ShopItemButton, shop.PayButton, shop.PayMenu, shop.StaffButton, shop.PassButton)
        self.add_dynamic_items(robuxshop.AmountButton, robuxshop.CustomButton, robuxshop.RobuxMenu, robuxshop.PayButton, robuxshop.PayMenu, robuxshop.StaffButton)
        self.add_dynamic_items(limiteds.BuyButton, limiteds.LimitedsMenu, limiteds.PayButton, limiteds.PayMenu, limiteds.StaffButton)
        self.add_dynamic_items(proxy.MethodMenu, proxy.ProxyRobuxButton, proxy.ProxyLimitedButton,
                               proxy.MMButton, proxy.PaidButton, proxy.ReceivedButton,
                               proxy.PanelListRobuxButton, proxy.PanelListLimitedButton, proxy.PanelMineButton,
                               proxy.PanelPayoutButton, proxy.PanelUnlistButton, proxy.PanelMenu,
                               proxy.TestListRobuxButton, proxy.TestListLimitedButton, proxy.TestMineButton,
                               proxy.TestPayoutButton, proxy.TestMethodMenu, proxy.TestPanelMenu,
                               proxy.PassPostButton, proxy.PassPostMenu)
        self.add_dynamic_items(crypto.OrderButton)
        self.add_dynamic_items(vouch.VouchStarButton, vouch.VouchMessageButton, vouch.ManualVouchButton)
        self.add_dynamic_items(giveaways.AddressButton)
        self.add_dynamic_items(giveaways.UsernameButton, giveaways.ConfirmButton)
        self.add_dynamic_items(bundles.BundleButton, bundles.BundleMenu)
        self.add_dynamic_items(giftcards.BalanceButton, giftcards.GiftcardButton, giftcards.GiftcardMenu)
        self.add_dynamic_items(auctions.BidButton, auctions.ClaimButton)
        self.add_dynamic_items(roblox_banner.ReviewButton)
        self.add_view(tickets.TicketView())
        self.add_view(aimod.AlertView())
        self.add_view(verify.VerifyPanel())
        self.add_view(verify.StaffAlert())

    async def close(self):
        try:
            stats.flush()
        except Exception as e:
            print(f"Couldn't save stats: {e}")
        background_loop.cancel()
        notifier_loop.cancel()
        await super().close()


intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = ModBot(
    command_prefix=PREFIX,
    intents=intents,
    help_command=None,
    case_insensitive=True,
    allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=True),
)


voicemaster.setup(bot, store)
modtools.m = automod.m = community.m = stats.m = responders.m = giveaways.m = tickets.m = aimod.m = verify.m = economy.m = crypto.m = shop.m = vouch.m = robuxshop.m = limiteds.m = proxy.m = spending.m = help_menu.m = restore.m = roblox_cloud.m = receipts.m = watches.m = bundles.m = giftcards.m = leveling.m = auctions.m = rep.m = wallettrack.m = setupcmds.m = digest.m = sys.modules[__name__]


def user_install_url() -> str:
    return f"https://discord.com/oauth2/authorize?client_id={bot.user.id}&integration_type=1&scope=applications.commands"


async def safe_send(dest, **kwargs):
    try:
        return await dest.send(**kwargs)
    except discord.HTTPException:
        return None


async def _card_reply(ctx, title: str, text: str, lines=(), private: bool = False, kind: str = "info"):
    e = ui.card(title, text, lines, kind=kind)
    if getattr(ctx, "interaction", None) is not None:
        return await safe_send(ctx, view=e, ephemeral=private)
    msg = getattr(ctx, "message", None)
    if msg is not None:
        try:
            return await msg.reply(view=e, mention_author=False)
        except discord.HTTPException:
            pass
    return await safe_send(ctx, view=e)


async def ok(ctx, text: str, title: str = "done"):
    return await _card_reply(ctx, title, text, kind="ok")


async def err(ctx, text: str, title: str = "can't do that", usage: str = None):
    return await _card_reply(ctx, title, text, [("usage", usage)] if usage else (), private=True, kind="err")


async def warn(ctx, text: str, title: str = "heads up"):
    return await _card_reply(ctx, title, text, kind="warn")


async def note(ctx, text: str, title: str = None, rows=()):
    return await _card_reply(ctx, title or style.current_command.get() or "notice", text, rows)


def usage_of(command) -> str:
    if command is None:
        return ""
    parts = []
    for name, param in command.clean_params.items():
        name = name.replace("_", " ")
        if param.kind == param.VAR_POSITIONAL:
            parts.append(f"[{name}...]")
        elif param.required:
            parts.append(f"<{name}>")
        else:
            parts.append(f"[{name}]")
    return f"`{PREFIX}{command.qualified_name}{(' ' + ' '.join(parts)) if parts else ''}`"


def is_staff(member: discord.Member) -> bool:
    p = member.guild_permissions
    return member.id == member.guild.owner_id or p.administrator or p.manage_messages or owners.is_helper(member)


def bot_outranks(member: discord.Member) -> bool:
    guild = member.guild
    return member.id != guild.owner_id and member.top_role < guild.me.top_role


def hierarchy_problem(ctx, target: Union[discord.Member, discord.User]) -> Optional[str]:
    if target.id == ctx.author.id:
        return "You can't do that to yourself."
    if target.id == ctx.bot.user.id:
        return "I can't do that to myself."
    if target.id == ctx.guild.owner_id:
        return "You can't do that to the server owner."
    if isinstance(target, discord.Member):
        if ctx.author.id != ctx.guild.owner_id and not owners.is_helper(ctx.author) and target.top_role >= ctx.author.top_role:
            return "That member's top role is equal to or higher than yours."
        if not bot_outranks(target):
            return "That member's top role is equal to or higher than mine. Move my role higher in Server Settings → Roles."
    return None


async def try_dm(user, text: str):
    try:
        await user.send(text)
    except discord.HTTPException:
        pass


def parse_hours(arg: str) -> float:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(h|hr|hrs|hour|hours)?", arg.strip().lower())
    if not m:
        raise commands.BadArgument("Hours must be a number, like `2` or `1.5`.")
    hours = float(m.group(1))
    if hours <= 0 or hours > 8760:
        raise commands.BadArgument("Hours must be between 0 and 8760 (one year).")
    return hours


def fmt_hours(hours: float) -> str:
    return f"{hours:g} hour{'' if hours == 1 else 's'}"


def find_banned_word(content: str, words: list) -> Optional[str]:
    text = content.lower()
    for word in words:
        if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", text):
            return word
    return None


def remove_tempban(guild_id: int, user_id: int):
    store.data["tempbans"] = [
        t for t in store.data["tempbans"] if not (t["guild"] == guild_id and t["user"] == user_id)
    ]


TOKEN_FILE = BASE_DIR / "token.txt"


def read_token() -> str:
    load_dotenv(BASE_DIR / ".env")
    token = os.getenv("DISCORD_TOKEN", "").strip()
    if not token and TOKEN_FILE.exists():
        token = TOKEN_FILE.read_text("utf-8").strip()
    return "" if token == "paste-your-token-here" else token


ACTIVITY_TYPES = {
    "playing": discord.ActivityType.playing,
    "watching": discord.ActivityType.watching,
    "listening": discord.ActivityType.listening,
    "competing": discord.ActivityType.competing,
}


async def apply_presence():
    p = store.data["presence"]
    activity = None
    if p.get("type") in ACTIVITY_TYPES and p.get("text"):
        activity = discord.Activity(type=ACTIVITY_TYPES[p["type"]], name=p["text"])
    status = getattr(discord.Status, p.get("status", "online"), discord.Status.online)
    await bot.change_presence(activity=activity, status=status)


def record_dm(user, incoming: bool):
    dms = store.data.setdefault("dms", [])
    entry = next((d for d in dms if d["id"] == user.id), None)
    if entry is None:
        entry = {"id": user.id, "unread": 0}
        dms.append(entry)
    entry.update(name=user.display_name, username=user.name, avatar=user.display_avatar.url, last=time.time())
    if incoming:
        entry["unread"] = entry.get("unread", 0) + 1
    dms.sort(key=lambda d: d["last"], reverse=True)
    del dms[100:]
    store.save()


def mark_dm_read(user_id: int):
    for d in store.data.get("dms", []):
        if d["id"] == user_id and d.get("unread"):
            d["unread"] = 0
            store.save()


@tasks.loop(seconds=30)
async def background_loop():
    now = time.time()
    due = [t for t in store.data["tempbans"] if t["unban_at"] <= now]
    changed = False
    for t in due:
        guild = bot.get_guild(t["guild"])
        if guild is not None:
            try:
                await guild.unban(discord.Object(id=t["user"]), reason="Tempban expired")
            except (discord.NotFound, discord.Forbidden):
                pass
            except discord.HTTPException:
                continue
        store.data["tempbans"].remove(t)
        changed = True
    if changed:
        store.save()

    try:
        await selfpurge.run_due(bot, store)
    except Exception as e:
        print(f"Self purge error: {e}")

    cutoff = time.monotonic() - 120
    for key in [k for k, dq in spam_tracker.items() if not dq or dq[-1][0] < cutoff]:
        spam_tracker.pop(key, None)


@background_loop.before_loop
async def _wait_ready():
    await bot.wait_until_ready()


@tasks.loop(seconds=30)
async def notifier_loop():
    await notifiers.check_all(bot, store)


@notifier_loop.before_loop
async def _wait_ready_notifiers():
    await bot.wait_until_ready()


spam_tracker: dict = defaultdict(deque)
punishing: set = set()


async def handle_banned_word(message: discord.Message):
    member = message.author
    modtools._automod_deleted.append(message.id)
    try:
        await message.delete()
    except discord.HTTPException:
        pass
    if not bot_outranks(member) or not message.guild.me.guild_permissions.ban_members:
        return
    await try_dm(member, f"You were banned from **{message.guild.name}** for using a banned word.")
    try:
        await message.guild.ban(member, reason="Auto-ban: used a banned word", delete_message_seconds=0)
    except discord.HTTPException:
        return
    await safe_send(
        message.channel,
        view=ui.card("banned", f"**{member}** was banned for using a banned word.", kind="err"),
        delete_after=10,
    )
    await modtools.log(message.guild, "automod", "🔨 Banned word", f"{member.mention} (`{member.id}`) was auto-banned.", RED,
                       [("Message", message.content[:1000], False)])


async def check_spam(message: discord.Message, cfg: dict) -> bool:
    member = message.author
    key = (message.guild.id, member.id)
    now = time.monotonic()
    history = spam_tracker[key]
    history.append((now, message))
    while history and now - history[0][0] > cfg["seconds"]:
        history.popleft()

    if len(history) < cfg["max_messages"]:
        return False
    if key in punishing:
        return True

    punishing.add(key)
    spam_msgs = [m for _, m in history]
    history.clear()
    try:
        by_channel = defaultdict(list)
        for m in spam_msgs:
            by_channel[m.channel].append(m)
        for channel, msgs in by_channel.items():
            modtools._automod_deleted.extend(x.id for x in msgs)
            try:
                await channel.delete_messages(msgs, reason="Antispam")
            except discord.HTTPException:
                pass

        if not bot_outranks(member):
            return True

        action = cfg["action"]
        reason = f"Antispam: {cfg['max_messages']} messages in {cfg['seconds']}s"
        try:
            if action == "ban":
                await message.guild.ban(member, reason=reason, delete_message_seconds=0)
                text = f"🔨 **{member}** was banned for spamming."
            elif action == "kick":
                await message.guild.kick(member, reason=reason)
                text = f"👢 **{member}** was kicked for spamming."
            else:
                await member.timeout(timedelta(minutes=cfg["timeout_minutes"]), reason=reason)
                text = f"🔇 {member.mention} was timed out for {cfg['timeout_minutes']} min for spamming."
        except discord.HTTPException:
            return True
        await safe_send(message.channel, view=ui.card(None, text, kind="err"), delete_after=10)
        return True
    finally:
        punishing.discard(key)


@bot.event
async def on_ready():
    print(f"Logged in as {bot.user} (ID {bot.user.id}) in {len(bot.guilds)} server(s).")
    print("Invite link:")
    print(discord.utils.oauth_url(bot.user.id, permissions=discord.Permissions(administrator=True)))
    print("Add to your account (use the lookups in any server or DM):")
    print(user_install_url())
    await apply_presence()
    n = await ui.sync_icons(bot)
    print(f"Icons: {n} ready.")
    await sync_slash_commands()


_slash_synced = False


async def sync_slash_commands():
    global _slash_synced
    if _slash_synced:
        return
    _slash_synced = True
    try:
        done = await bot.tree.sync()
        print(f"Slash commands: {len(done)} registered everywhere.")
    except discord.HTTPException as e:
        print(f"Couldn't register the global slash commands: {e.text or e}")
    for guild in bot.guilds:
        problem = await tickets.sync_guild(guild)
        if problem:
            print(f"Couldn't register slash commands in {guild.name}: {problem}")


@bot.event
async def on_guild_join(guild: discord.Guild):
    await tickets.sync_guild(guild)


@bot.event
async def on_message(message: discord.Message):
    if bot.user and message.author.id == bot.user.id:
        selfpurge.track(store, message)
        return
    if message.author.bot:
        return
    if message.guild is None:
        record_dm(message.author, incoming=True)
        if giveaways.awaiting_code(message.author.id):
            return
        print(f"DM from {message.author}: {message.content[:200]}")
        ai.record_sample(ai.config(store), BASE_DIR, message, PREFIX)
        if not message.content.startswith(PREFIX) and ai.should_reply(ai.config(store), bot, message):
            asyncio.create_task(ai.respond(bot, store, BASE_DIR, message))
        return
    member = message.author
    if isinstance(member, discord.Member) and not is_staff(member):
        cfg = store.guild(message.guild.id)
        if cfg["banned_words"] and find_banned_word(message.content, cfg["banned_words"]):
            await handle_banned_word(message)
            return
        if await modtools.check_message(message):
            return
        spam = cfg["antispam"]
        if (
            spam["enabled"]
            and message.channel.id not in spam["ignored_channels"]
            and not tea.active(message.channel.id)
            and not any(r.id in spam["exempt_roles"] for r in member.roles)
            and await check_spam(message, spam)
        ):
            return

    stats.count_message(message)
    economy.chat_reward(message)
    aimod.queue(message)
    try:
        await leveling.on_chat_message(message)
    except Exception as ex:
        print(f"Leveling: chat xp failed: {ex!r}")

    if not message.content.startswith(PREFIX) and await responders.check(message):
        return

    ai.record_sample(ai.config(store), BASE_DIR, message, PREFIX)
    if (not message.content.startswith(PREFIX) and ai.should_reply(ai.config(store), bot, message)
            and premium.feature_ok(message.guild.id, "ai")):
        asyncio.create_task(ai.respond(bot, store, BASE_DIR, message))
        return

    await bot.process_commands(message)


@bot.event
async def on_message_edit(before: discord.Message, after: discord.Message):
    if after.author.bot or after.guild is None or before.content == after.content:
        return
    if isinstance(after.author, discord.Member) and not is_staff(after.author):
        cfg = store.guild(after.guild.id)
        if cfg["banned_words"] and find_banned_word(after.content, cfg["banned_words"]):
            await handle_banned_word(after)


@bot.before_invoke
async def _remember_command(ctx):
    style.current_command.set(ctx.command.qualified_name if ctx.command else None)


@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.CommandNotFound):
        return
    error = getattr(error, "original", error)
    usage = usage_of(ctx.command)

    if isinstance(error, commands.CommandOnCooldown):
        await err(ctx, f"try again in {error.retry_after:.0f}s.", title="slow down")
    elif isinstance(error, commands.MissingPermissions):
        perms = ", ".join(p.replace("_", " ") for p in error.missing_permissions)
        await err(ctx, f"you need the **{perms}** permission to use this.", title="no permission")
    elif isinstance(error, commands.BotMissingPermissions):
        perms = ", ".join(p.replace("_", " ") for p in error.missing_permissions)
        await err(ctx, f"i need the **{perms}** permission to do that.", title="missing permission")
    elif isinstance(error, commands.MissingRequiredArgument):
        await err(ctx, "", title=f"missing {error.param.name.replace('_', ' ')}", usage=usage)
    elif isinstance(error, (commands.MemberNotFound, commands.UserNotFound)):
        await err(ctx, f"i couldn't find `{getattr(error, 'argument', 'that user')}`.", title="user not found", usage=usage)
    elif isinstance(error, (commands.ChannelNotFound, commands.RoleNotFound)):
        await err(ctx, f"i couldn't find `{getattr(error, 'argument', 'that')}`.", title="not found", usage=usage)
    elif isinstance(error, commands.BadUnionArgument):
        await err(ctx, "i couldn't find that.", title="not found", usage=usage)
    elif isinstance(error, commands.BadArgument):
        await err(ctx, str(error), title="wrong input", usage=usage)
    elif isinstance(error, commands.NoPrivateMessage):
        await err(ctx, "That command only works in a server.")
    elif isinstance(error, commands.CheckFailure) and str(error):
        await err(ctx, str(error))
    elif isinstance(error, discord.Forbidden):
        await err(ctx, "Discord said I don't have permission. Check my role is high enough and has the right permissions.")
    else:
        traceback.print_exception(type(error), error, error.__traceback__)
        await err(ctx, "Something went wrong. Check the bot's console for details.")


@bot.command(name="help", aliases=["h", "commands"])
async def help_cmd(ctx, *, topic: str = ""):
    await help_menu.send_help(ctx, topic)


@bot.tree.command(name="help", description="Show the bot's commands")
async def slash_help(interaction: discord.Interaction):
    view = help_menu.HelpMenu(interaction.user.id)
    await interaction.response.send_message(view=view)
    try:
        view.message = await interaction.original_response()
    except discord.HTTPException:
        pass


@bot.command()
@commands.guild_only()
@commands.has_permissions(ban_members=True)
@commands.bot_has_permissions(ban_members=True)
async def ban(ctx, user: Union[discord.Member, discord.User], *, reason: str = "No reason provided"):
    problem = hierarchy_problem(ctx, user)
    if problem:
        return await err(ctx, problem)
    if isinstance(user, discord.Member):
        await try_dm(user, f"You were banned from **{ctx.guild.name}**. Reason: {reason}")
    await ctx.guild.ban(user, reason=f"{ctx.author} ({ctx.author.id}): {reason}", delete_message_seconds=0)
    remove_tempban(ctx.guild.id, user.id)
    store.save()
    await ok(ctx, f"Banned **{user}** – {reason}")


@bot.command()
@commands.guild_only()
@commands.has_permissions(kick_members=True)
@commands.bot_has_permissions(kick_members=True)
async def kick(ctx, member: discord.Member, *, reason: str = "No reason provided"):
    problem = hierarchy_problem(ctx, member)
    if problem:
        return await err(ctx, problem)
    await try_dm(member, f"You were kicked from **{ctx.guild.name}**. Reason: {reason}")
    await ctx.guild.kick(member, reason=f"{ctx.author} ({ctx.author.id}): {reason}")
    await ok(ctx, f"Kicked **{member}** – {reason}")


@bot.command()
@commands.guild_only()
@commands.has_permissions(ban_members=True)
@commands.bot_has_permissions(ban_members=True)
async def tempban(ctx, user: Union[discord.Member, discord.User], hours: parse_hours, *, reason: str = "No reason provided"):
    problem = hierarchy_problem(ctx, user)
    if problem:
        return await err(ctx, problem)
    unban_at = time.time() + hours * 3600
    if isinstance(user, discord.Member):
        await try_dm(user, f"You were banned from **{ctx.guild.name}** for {fmt_hours(hours)}. Reason: {reason}")
    await ctx.guild.ban(
        user,
        reason=f"{ctx.author} ({ctx.author.id}): [tempban {fmt_hours(hours)}] {reason}",
        delete_message_seconds=0,
    )
    remove_tempban(ctx.guild.id, user.id)
    store.data["tempbans"].append({"guild": ctx.guild.id, "user": user.id, "unban_at": unban_at})
    store.save()
    await ok(ctx, f"Banned **{user}** for {fmt_hours(hours)} – unbanned <t:{int(unban_at)}:R> – {reason}")


PURGE_MAX = 10000


@bot.command()
@commands.guild_only()
@commands.has_permissions(manage_messages=True)
@commands.bot_has_permissions(manage_messages=True, read_message_history=True)
async def purge(ctx, user: Optional[Union[discord.Member, discord.User]] = None, amount: Optional[str] = None):
    p = PREFIX
    usage = f"Use `{p}purge <number>`, `{p}purge all`, or `{p}purge @user [last N messages]`."
    if amount is not None and amount.lower() != "all" and not amount.isdigit():
        return await err(ctx, usage)
    everything = amount is not None and amount.lower() == "all"
    count = int(amount) if amount and amount.isdigit() else None
    if user is None and not everything and count is None:
        return await err(ctx, usage)
    if count is not None and not 1 <= count <= PURGE_MAX:
        return await err(ctx, f"Pick a number from 1 to {PURGE_MAX:,}. For the whole channel use `{p}purge all`.")

    if user is None and everything:
        view = ConfirmView(ctx.author.id, "Purge everything", card=ui.card("purge everything?", f"{ctx.author.mention}: Delete **every message** in {ctx.channel.mention}? Pinned messages are kept.\n"
                        f"Messages older than 2 weeks delete slowly. "
                        f"`{p}nuke` is instant if you don't need to keep pins.", kind="warn"))
        prompt = await ctx.send(view=view)
        await view.wait()
        try:
            await prompt.delete()
        except discord.HTTPException:
            pass
        if not view.confirmed:
            return await safe_send(ctx, view=ui.card(None, "Purge cancelled."), delete_after=5)

    if ctx.interaction is None:
        try:
            await ctx.message.delete()
        except discord.HTTPException:
            pass
    if user is not None:
        what = f"messages from **{user}**"
        scope = f"in the last {count:,} messages" if count else "in this channel"
    else:
        what = "every message" if everything else f"the last **{count:,}** messages"
        scope = "in this channel"
    status = await safe_send(ctx, view=ui.card("purge", f"Deleting {what} {scope}… older messages take longer.", kind="info"))
    status_id = status.id if status else None

    def check(m: discord.Message) -> bool:
        if m.id == status_id or m.pinned:
            return False
        return user is None or m.author.id == user.id

    limit = None if (everything or (user is not None and count is None)) else count
    try:
        deleted = await ctx.channel.purge(limit=limit, check=check, before=status.created_at if status else None,
                                          reason=f"Purge by {ctx.author} ({ctx.author.id})")
    except discord.HTTPException as e:
        if status:
            try:
                await status.delete()
            except discord.HTTPException:
                pass
        return await err(ctx, f"Purge stopped early: {e.text or e}")
    n = len(deleted)
    target = f" from **{user}**" if user else ""
    print(f"Purged {n} messages{f' from {user}' if user else ''} in #{ctx.channel} ({ctx.guild.name}) for {ctx.author}.")
    await modtools.log(ctx.guild, "actions", "🧹 Messages purged",
                       f"{n} message(s){f' from {user.mention}' if user else ''} in {ctx.channel.mention}", COLOR,
                       [("By", ctx.author.mention, True)])
    text = f"✅ {ctx.author.mention}: Deleted **{n:,}** message{'' if n == 1 else 's'}{target}."
    if status:
        try:
            await status.edit(view=ui.card(None, text, kind="ok"))
            await status.delete(delay=8)
            return
        except discord.HTTPException:
            pass
    await safe_send(ctx, view=ui.card(None, text, kind="ok"), delete_after=8)



@bot.command(name="selfpurge", aliases=["botpurge", "sp"])
@commands.guild_only()
@commands.has_permissions(manage_messages=True)
async def selfpurge_cmd(ctx, messages: int = 100):
    if not 1 <= messages <= 1000:
        return await err(ctx, "Pick a number from 1 to 1000.")
    try:
        await ctx.message.delete()
    except discord.HTTPException:
        pass
    try:
        n = await selfpurge.purge_channel(bot, ctx.channel, messages, reason=f"Self purge by {ctx.author} ({ctx.author.id})")
    except discord.HTTPException as e:
        return await err(ctx, f"Self purge stopped early: {e.text or e}")
    print(f"Self purge: deleted {n} bot messages in #{ctx.channel} ({ctx.guild.name}) for {ctx.author}.")
    await modtools.log(ctx.guild, "actions", "🧹 Self purge",
                       f"{n} of the bot's message(s) in {ctx.channel.mention}", COLOR, [("By", ctx.author.mention, True)])
    await safe_send(ctx, view=ui.card("done", f"Deleted **{n}** of my message{'' if n == 1 else 's'}.", kind="ok"), delete_after=5)


def remap_channel(old_id: int, new_id: int):
    for n in store.data.get("notifiers", []):
        if n.get("channel") == old_id:
            n["channel"] = new_id
    ai_cfg = store.data.get("ai", {})
    ai_cfg["channels"] = [new_id if c == old_id else c for c in ai_cfg.get("channels", [])]
    for g in store.data.get("guilds", {}).values():
        spam = g.get("antispam", {})
        spam["ignored_channels"] = [new_id if c == old_id else c for c in spam.get("ignored_channels", [])]
        sp = g.get("selfpurge", {})
        if "ignored_channels" in sp:
            sp["ignored_channels"] = [new_id if c == old_id else c for c in sp["ignored_channels"]]
        mt = g.get("modtools", {})
        if mt.get("modlog", {}).get("channel") == old_id:
            mt["modlog"]["channel"] = new_id
        if "automod" in mt:
            mt["automod"]["ignored_channels"] = [new_id if c == old_id else c for c in mt["automod"].get("ignored_channels", [])]
        if "games_off" in g:
            g["games_off"] = [new_id if c == old_id else c for c in g["games_off"]]
        if "lockdown_channels" in mt:
            mt["lockdown_channels"] = [new_id if c == old_id else c for c in mt["lockdown_channels"]]
    community.remap_channel(old_id, new_id)
    tickets.remap_channel(old_id, new_id)
    aimod.remap_channel(old_id, new_id)
    verify.remap_channel(old_id, new_id)
    economy.remap_channel(old_id, new_id)
    store.save()


ConfirmView = ui.ConfirmView


@bot.command()
@commands.guild_only()
@commands.has_permissions(manage_channels=True)
@commands.bot_has_permissions(manage_channels=True)
async def nuke(ctx, channel: Optional[discord.TextChannel] = None):
    channel = channel or ctx.channel
    if not isinstance(channel, discord.TextChannel):
        return await err(ctx, "I can only nuke text channels.")

    view = ConfirmView(ctx.author.id, card=ui.card("nuke?", f"{ctx.author.mention}: Nuke {channel.mention}? Every message in it will be gone.", kind="warn"))
    prompt = await ctx.send(view=view)
    await view.wait()
    if not view.confirmed:
        await prompt.edit(view=ui.card(None, "Nuke cancelled."))
        return

    new = await channel.clone(reason=f"Nuked by {ctx.author} ({ctx.author.id})")
    try:
        await new.edit(
            position=channel.position,
            topic=channel.topic,
            nsfw=channel.nsfw,
            slowmode_delay=channel.slowmode_delay,
        )
    except discord.HTTPException:
        pass
    try:
        await channel.delete(reason=f"Nuked by {ctx.author} ({ctx.author.id})")
    except discord.HTTPException:
        await new.delete(reason="Nuke failed, removing copy")
        return await err(ctx, "Discord wouldn't let me delete that channel (Community rules/updates channels can't be deleted).")

    remap_channel(channel.id, new.id)
    await modtools.log(ctx.guild, "actions", "💥 Channel nuked", f"{new.mention} by {ctx.author.mention}", RED)
    await safe_send(new, view=ui.card("nuked", f"Channel nuked by {ctx.author.mention}", kind="info"))
    if channel.id != ctx.channel.id:
        await prompt.edit(view=ui.card("done", f"Nuked {new.mention}", kind="ok"))


def antispam_view(guild: discord.Guild):
    s = store.guild(guild.id)["antispam"]
    action = s["action"] + (f" ({s['timeout_minutes']} min)" if s["action"] == "timeout" else "")
    channels = ", ".join(f"<#{c}>" for c in s["ignored_channels"]) or "None"
    roles = ", ".join(f"<@&{r}>" for r in s["exempt_roles"]) or "None"
    return ui.panel("antispam settings", rows=[
        ("status", "🟢 on" if s["enabled"] else "🔴 off"),
        ("trigger", f"{s['max_messages']} messages in {s['seconds']}s"),
        ("action", action),
        ("ignored channels", channels),
        ("exempt roles", roles),
    ])


@bot.group(name="antispam", aliases=["as"], invoke_without_command=True)
@commands.guild_only()
@commands.has_permissions(manage_guild=True)
async def antispam(ctx):
    await safe_send(ctx, view=antispam_view(ctx.guild))


@antispam.command(name="on", aliases=["enable"])
@commands.guild_only()
@commands.has_permissions(manage_guild=True)
async def antispam_on(ctx):
    store.guild(ctx.guild.id)["antispam"]["enabled"] = True
    store.save()
    await ok(ctx, "Antispam is now **on**.")


@antispam.command(name="off", aliases=["disable"])
@commands.guild_only()
@commands.has_permissions(manage_guild=True)
async def antispam_off(ctx):
    store.guild(ctx.guild.id)["antispam"]["enabled"] = False
    store.save()
    await ok(ctx, "Antispam is now **off**.")


@antispam.command(name="limit")
@commands.guild_only()
@commands.has_permissions(manage_guild=True)
async def antispam_limit(ctx, messages: int, seconds: int):
    if not (2 <= messages <= 50) or not (1 <= seconds <= 120):
        return await err(ctx, "Messages must be 2–50 and seconds 1–120.")
    s = store.guild(ctx.guild.id)["antispam"]
    s["max_messages"], s["seconds"] = messages, seconds
    store.save()
    await ok(ctx, f"Spam is now **{messages} messages in {seconds} seconds**.")


@antispam.command(name="action")
@commands.guild_only()
@commands.has_permissions(manage_guild=True)
async def antispam_action(ctx, action: str):
    action = action.lower()
    if action not in ("timeout", "kick", "ban"):
        return await err(ctx, "Action must be `timeout`, `kick` or `ban`.")
    store.guild(ctx.guild.id)["antispam"]["action"] = action
    store.save()
    word = {"timeout": "timed out", "kick": "kicked", "ban": "banned"}[action]
    await ok(ctx, f"Spammers will now be **{word}**.")


@antispam.command(name="timeout")
@commands.guild_only()
@commands.has_permissions(manage_guild=True)
async def antispam_timeout(ctx, minutes: int):
    if not 1 <= minutes <= 40320:
        return await err(ctx, "Minutes must be 1–40320 (28 days is Discord's max).")
    store.guild(ctx.guild.id)["antispam"]["timeout_minutes"] = minutes
    store.save()
    await ok(ctx, f"Spam timeouts now last **{minutes} minutes**.")


@antispam.command(name="ignore")
@commands.guild_only()
@commands.has_permissions(manage_guild=True)
async def antispam_ignore(ctx, channel: discord.TextChannel):
    ignored = store.guild(ctx.guild.id)["antispam"]["ignored_channels"]
    if channel.id in ignored:
        ignored.remove(channel.id)
        msg = f"Antispam now **watches** {channel.mention}."
    else:
        ignored.append(channel.id)
        msg = f"Antispam now **ignores** {channel.mention}."
    store.save()
    await ok(ctx, msg)


@antispam.command(name="exempt")
@commands.guild_only()
@commands.has_permissions(manage_guild=True)
async def antispam_exempt(ctx, role: discord.Role):
    exempt = store.guild(ctx.guild.id)["antispam"]["exempt_roles"]
    if role.id in exempt:
        exempt.remove(role.id)
        msg = f"{role.mention} is **no longer exempt** from antispam."
    else:
        exempt.append(role.id)
        msg = f"{role.mention} is now **exempt** from antispam."
    store.save()
    await ok(ctx, msg)


@bot.group(name="bannedwords", aliases=["bw", "filter"], invoke_without_command=True)
@commands.guild_only()
@commands.has_permissions(manage_guild=True)
async def bannedwords(ctx):
    await bw_list(ctx)


@bannedwords.command(name="add")
@commands.guild_only()
@commands.has_permissions(manage_guild=True)
async def bw_add(ctx, *, words: str):
    current = store.guild(ctx.guild.id)["banned_words"]
    added = []
    for w in (w.strip().lower() for w in words.split(",")):
        if w and w not in current:
            current.append(w)
            added.append(w)
    store.save()
    try:
        await ctx.message.delete()
    except discord.HTTPException:
        pass
    if added:
        await ok(ctx, f"Added {len(added)} banned word(s): " + ", ".join(f"||{w}||" for w in added))
    else:
        await err(ctx, "Those words are already on the list.")


@bannedwords.command(name="remove", aliases=["delete", "del"])
@commands.guild_only()
@commands.has_permissions(manage_guild=True)
async def bw_remove(ctx, *, word: str):
    current = store.guild(ctx.guild.id)["banned_words"]
    word = word.strip().lower()
    if word not in current:
        return await err(ctx, "That word isn't on the list.")
    current.remove(word)
    store.save()
    await ok(ctx, f"Removed ||{word}|| from banned words.")


@bannedwords.command(name="list")
@commands.guild_only()
@commands.has_permissions(manage_guild=True)
async def bw_list(ctx):
    words = store.guild(ctx.guild.id)["banned_words"]
    text = ", ".join(f"||{w}||" for w in words) if words else "No banned words yet."
    await safe_send(ctx, view=ui.card("banned words", text[:4000]))


@bannedwords.command(name="clear")
@commands.guild_only()
@commands.has_permissions(manage_guild=True)
async def bw_clear(ctx):
    store.guild(ctx.guild.id)["banned_words"] = []
    store.save()
    await ok(ctx, "Cleared all banned words.")


if __name__ == "__main__":
    import panel
    panel.run_two()
