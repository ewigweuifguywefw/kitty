import datetime
import random
import re
import time
from collections import defaultdict, deque
from typing import Optional, Union

import aiohttp
import discord

import ui
from discord.ext import commands

import owners
import profanity

m = None

SNIPE_KEEP = 25
SNIPE_MAX_AGE = 2 * 3600

_deleted = defaultdict(lambda: deque(maxlen=SNIPE_KEEP))
_bot_deleted = set()
_bot_deleted_order = deque(maxlen=5000)


def _remember_bot_delete(func):
    async def wrapper(self, *args, **kwargs):
        mid = getattr(self, "id", None)
        if mid is not None:
            if len(_bot_deleted_order) == _bot_deleted_order.maxlen:
                _bot_deleted.discard(_bot_deleted_order[0])
            _bot_deleted_order.append(mid)
            _bot_deleted.add(mid)
        return await func(self, *args, **kwargs)
    wrapper.__snipe_tracked__ = True
    return wrapper


for _cls in (discord.Message, discord.PartialMessage):
    if not getattr(_cls.delete, "__snipe_tracked__", False):
        _cls.delete = _remember_bot_delete(_cls.delete)


def snipe_blocked(guild_id: int, *texts) -> bool:
    words = m.store.data["guilds"].get(str(guild_id), {}).get("banned_words", [])
    return any(profanity.is_vulgar(t or "", words) for t in texts)
_edited = defaultdict(lambda: deque(maxlen=SNIPE_KEEP))
_reactions = defaultdict(lambda: deque(maxlen=SNIPE_KEEP))


def rcfg(guild_id: int) -> dict:
    g = m.store.guild(guild_id)
    c = g.setdefault("rmute", {})
    c.setdefault("role", None)
    c.setdefault("members", [])
    return c


def find_role(guild: discord.Guild, text: str) -> Optional[discord.Role]:
    text = (text or "").strip()
    if not text:
        return None
    mt = re.fullmatch(r"<@&(\d+)>|(\d{15,21})", text)
    if mt:
        return guild.get_role(int(mt.group(1) or mt.group(2)))
    roles = [r for r in guild.roles if not r.is_default()]
    low = text.lower().lstrip("@")
    for test in (lambda r: r.name == text, lambda r: r.name.lower() == low,
                 lambda r: r.name.lower().startswith(low), lambda r: low in r.name.lower()):
        hits = [r for r in roles if test(r)]
        if hits:
            return max(hits, key=lambda r: r.position)
    return None


def role_problem(ctx, role: discord.Role) -> Optional[str]:
    if role.is_default():
        return "That's @everyone, it can't be given."
    if role.managed:
        return f"{role.mention} is managed by Discord or an integration (bot role, booster role, linked role), so nobody can give it."
    if role >= ctx.guild.me.top_role:
        return f"{role.mention} is above or equal to my top role. Move my role higher in Server Settings → Roles."
    if ctx.author.id != ctx.guild.owner_id and not owners.is_helper(ctx.author) and role >= ctx.author.top_role:
        return f"{role.mention} is above or equal to your top role."
    return None


def parse_color(text: str) -> Optional[discord.Colour]:
    text = (text or "").strip().lower().lstrip("#")
    named = {"red": 0xED4245, "green": 0x57F287, "blue": 0x5865F2, "yellow": 0xFEE75C, "orange": 0xE67E22,
             "purple": 0x9B59B6, "pink": 0xEB459E, "white": 0xFFFFFF, "black": 0x010101, "grey": 0x95A5A6,
             "gray": 0x95A5A6, "none": 0, "default": 0}
    if text in named:
        return discord.Colour(named[text])
    if re.fullmatch(r"[0-9a-f]{6}|[0-9a-f]{3}", text):
        if len(text) == 3:
            text = "".join(ch * 2 for ch in text)
        return discord.Colour(int(text, 16))
    return None


def _fresh(q: deque):
    cutoff = time.time() - SNIPE_MAX_AGE
    while q and q[0]["at"] < cutoff:
        q.popleft()
    return q


def _pick(q: deque, n: int):
    _fresh(q)
    if not q:
        return None, 0
    n = max(1, n)
    if n > len(q):
        return None, len(q)
    return q[-n], len(q)


def _cut(text: str, n: int = 1800) -> str:
    text = text or ""
    return text if len(text) <= n else text[:n - 1] + "…"


async def setup_rmute_role(guild: discord.Guild) -> discord.Role:
    c = rcfg(guild.id)
    role = guild.get_role(c["role"]) if c["role"] else None
    if role is None:
        role = await guild.create_role(name="Reaction Muted", reason="Reaction mute setup",
                                       permissions=discord.Permissions.none())
        c["role"] = role.id
        m.store.save()
    no_react = discord.PermissionOverwrite(add_reactions=False)
    for ch in guild.channels:
        if ch.category is not None and ch.permissions_synced:
            continue
        cur = ch.overwrites_for(role)
        if cur.add_reactions is False:
            continue
        try:
            await ch.set_permissions(role, overwrite=no_react, reason="Reaction mute setup")
        except discord.HTTPException:
            pass
    return role


_afk_noticed = {}


def afk_map(guild_id: int) -> dict:
    return m.store.guild(guild_id).setdefault("afk", {})


def fmt_ago(seconds: float) -> str:
    seconds = int(seconds)
    for unit, n in (("d", 86400), ("h", 3600), ("m", 60)):
        if seconds >= n:
            big, rest = divmod(seconds, n)
            small = {"d": ("h", 3600), "h": ("m", 60), "m": ("s", 1)}[unit]
            r = rest // small[1]
            return f"{big}{unit}" + (f" {r}{small[0]}" if r else "")
    return f"{seconds}s"


GAME_NAMES = "uno, black tea, green tea and tic tac toe"


def games_off(guild_id: int) -> list:
    return m.store.guild(guild_id).setdefault("games_off", [])


def check_games(ctx) -> bool:
    if ctx.guild is None:
        return True
    off = games_off(ctx.guild.id)
    if ctx.channel.id in off or getattr(ctx.channel, "parent_id", None) in off:
        allowed = [c for c in ctx.guild.text_channels if c.id not in off and c.permissions_for(ctx.author).send_messages]
        hint = f" try {' '.join(c.mention for c in allowed[:3])}" if allowed and len(allowed) < len(ctx.guild.text_channels) else ""
        raise commands.CheckFailure(f"games are turned off in this channel.{hint}")
    return True


TAILS_SOFT = ["(˶ˆ ᗜ ˆ˵)", "♡", "(っ˘ω˘ς )", "₍ᐢ. .ᐢ₎", "(づ ᴗ _ᴗ)づ♡", "ദ്ദി(˵ •̀ ᴗ - ˵ ) ✧", "˚₊‧꒰ა ♡ ໒꒱ ‧₊˚"]
TAILS_ROUGH = ["(╬ Ò﹏Ó)", "(ง •̀_•́)ง", "( •̀ᴗ•́ )و", "(¬_¬ )", "ᕦ(ò_óˇ)ᕤ", "(｀へ´)", "💥"]

ACTIONS = {
    "hug": {
        "src": [("nekos", "hug"), ("waifu", "hug")], "soft": True, "pair": True, "count": "hug #{n} between you two",
        "lines": ["{a} wraps {b} up in the biggest, warmest hug", "{a} runs over and squeezes {b} tight",
                  "{a} gives {b} a soft little hug, no reason needed", "{a} hugs {b} and refuses to let go",
                  "{a} sneaks up and hugs {b} from behind", "{a} pulls {b} into a cozy hug",
                  "{a} gives {b} a hug that fixes everything", "{a} hugs {b} like they haven't seen them in years"],
        "self": "{a} hugs themselves. you deserve it", "bot": "{a} hugs me?? thank you, hugging you back",
    },
    "pat": {
        "src": [("nekos", "pat"), ("waifu", "pat")], "soft": True, "pair": False, "count": "{a} has patted {b} {times}",
        "lines": ["{a} pats {b} on the head. good job", "{a} gives {b} gentle head pats", "{a} pats {b}, they earned it",
                  "{a} ruffles {b}'s hair", "{a} pat pat pats {b}", "{a} gives {b} a proud little pat"],
        "self": "{a} pats their own head. proud of you", "bot": "{a} pats me... i'll allow it",
    },
    "kiss": {
        "src": [("nekos", "kiss"), ("waifu", "kiss")], "soft": True, "pair": True, "count": "kiss #{n} between you two",
        "lines": ["{a} kisses {b} on the cheek", "{a} gives {b} a quick little kiss", "{a} plants a kiss on {b}",
                  "{a} sneaks a kiss from {b}", "{a} kisses {b} and runs away blushing", "{a} gives {b} a soft forehead kiss"],
        "self": "{a} blows a kiss to the mirror. iconic", "bot": "{a} kissed me?? i'm just a bot (⁄ ⁄>⁄ ▽ ⁄<⁄ ⁄)",
    },
    "slap": {
        "src": [("nekos", "slap"), ("waifu", "slap")], "soft": False, "pair": False, "count": "{a} has slapped {b} {times}",
        "lines": ["{a} slaps {b} across the face", "{a} gives {b} a slap they'll remember", "{a} slaps {b} back to reality",
                  "{a} slaps the soul out of {b}", "{a} delivers a clean slap to {b}", "{a} slaps {b}. no further questions"],
        "self": "{a} slaps themselves. wake up!", "bot": "{a} tried to slap me but i dodged",
    },
    "bite": {
        "src": [("nekos", "bite"), ("waifu", "bite")], "soft": False, "pair": False, "count": "{a} has bitten {b} {times}",
        "lines": ["{a} bites {b}. nom", "{a} chomps on {b}", "{a} gives {b} a little bite", "{a} sinks their teeth into {b}",
                  "{a} bites {b} and won't let go", "{a} nibbles on {b}"],
        "self": "{a} bites their own arm. you okay?", "bot": "{a} bit me. i'm made of code, that can't taste good",
    },
    "kill": {
        "src": [("waifu", "kill"), ("nekos", "shoot")], "soft": False, "pair": False, "count": "{a} has taken out {b} {times}",
        "lines": ["{a} took {b} out. rip", "{a} eliminated {b} 💀", "{a} sent {b} back to the lobby", "{a} unalived {b} (in anime)",
                  "{a} finished {b} off. gg", "{a} deleted {b} from existence"],
        "self": None, "bot": "{a} tried to take me out but i just respawned 😎",
    },
}


async def action_gif(name):
    timeout = aiohttp.ClientTimeout(total=8)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as s:
            for site, cat in ACTIONS[name]["src"]:
                url = f"https://nekos.best/api/v2/{cat}" if site == "nekos" else f"https://api.waifu.pics/sfw/{cat}"
                try:
                    async with s.get(url) as r:
                        if r.status != 200:
                            continue
                        data = await r.json()
                        if site == "nekos":
                            res = data.get("results") or []
                            if res and res[0].get("url"):
                                return res[0]["url"], res[0].get("anime_name")
                        elif data.get("url"):
                            return data["url"], None
                except (aiohttp.ClientError, ValueError, TimeoutError):
                    continue
    except Exception as e:
        print(f"{name} gif failed: {e}")
    return None, None


def count_action(name, a: int, b: int) -> int:
    if name == "hug":
        box = m.store.data.setdefault("hugs", {})
    else:
        box = m.store.data.setdefault("interactions", {}).setdefault(name, {})
    pair = ACTIONS[name]["pair"]
    key = "-".join(str(x) for x in (sorted((a, b)) if pair else (a, b)))
    box[key] = box.get(key, 0) + 1
    m.store.save()
    return box[key]


class Extras(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        self.bot = bot_module.bot

    @commands.command(name="unban")
    @commands.guild_only()
    @commands.has_permissions(ban_members=True)
    @commands.bot_has_permissions(ban_members=True)
    async def unban_cmd(self, ctx, who: str, *, reason: str = "No reason provided"):
        if who.lower() == "all":
            return await self._unban_all(ctx)
        target = None
        mt = re.fullmatch(r"<@!?(\d+)>|(\d{15,21})", who)
        if mt:
            uid = int(mt.group(1) or mt.group(2))
            try:
                target = (await ctx.guild.fetch_ban(discord.Object(uid))).user
            except discord.NotFound:
                return await m.err(ctx, f"`{uid}` isn't banned.")
        else:
            low = who.lower().lstrip("@")
            async for entry in ctx.guild.bans(limit=None):
                u = entry.user
                names = {u.name.lower(), str(u).lower(), (u.global_name or "").lower()}
                if low in names:
                    target = u
                    break
                if target is None and any(n.startswith(low) for n in names if n):
                    target = u
            if target is None:
                return await m.err(ctx, f"No banned user called **{who}**. Try their user ID.")
        await ctx.guild.unban(target, reason=f"{ctx.author} ({ctx.author.id}): {reason}")
        m.remove_tempban(ctx.guild.id, target.id)
        m.store.save()
        await m.ok(ctx, f"Unbanned **{target}** (`{target.id}`) – {reason}")

    async def _unban_all(self, ctx):
        bans = [b async for b in ctx.guild.bans(limit=None)]
        if not bans:
            return await m.err(ctx, "Nobody is banned here.")
        view = m.ConfirmView(ctx.author.id, f"Unban {len(bans)}", card=ui.card("are you sure?", f"{ctx.author.mention}: Unban **all {len(bans)}** banned users?", kind="warn"))
        prompt = await ctx.send(view=view)
        await view.wait()
        if not view.confirmed:
            return await prompt.edit(view=ui.card(None, "Cancelled."))
        await prompt.edit(view=ui.card(None, f"⏳ Unbanning {len(bans)} users…"))
        done = 0
        for b in bans:
            try:
                await ctx.guild.unban(b.user, reason=f"Unban all by {ctx.author} ({ctx.author.id})")
                m.remove_tempban(ctx.guild.id, b.user.id)
                done += 1
            except discord.HTTPException:
                pass
        m.store.save()
        await prompt.edit(view=ui.card("done", f"Unbanned **{done}** of {len(bans)} users.", kind="ok"))

    @commands.command(name="rmute", aliases=["reactionmute", "rm"])
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    @commands.bot_has_permissions(manage_roles=True, manage_channels=True)
    async def rmute_cmd(self, ctx, member: discord.Member, *, reason: str = "No reason provided"):
        problem = m.hierarchy_problem(ctx, member)
        if problem:
            return await m.err(ctx, problem)
        c = rcfg(ctx.guild.id)
        role = ctx.guild.get_role(c["role"]) if c["role"] else None
        if role is None:
            note = await m.safe_send(ctx, view=ui.card(None, "⏳ First time: setting up the Reaction Muted role in every channel…"))
            role = await setup_rmute_role(ctx.guild)
            if note:
                try:
                    await note.delete()
                except discord.HTTPException:
                    pass
        if role >= ctx.guild.me.top_role:
            return await m.err(ctx, f"{role.mention} is above my top role. Move my role higher.")
        if role in member.roles:
            return await m.err(ctx, f"**{member}** is already reaction muted.")
        await member.add_roles(role, reason=f"Reaction muted by {ctx.author}: {reason}")
        if member.id not in c["members"]:
            c["members"].append(member.id)
        m.store.save()
        await m.ok(ctx, f"Reaction muted **{member}**. They can't add reactions anymore – {reason}")

    @commands.command(name="runmute", aliases=["reactionunmute", "unrmute", "rum"])
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    @commands.bot_has_permissions(manage_roles=True)
    async def runmute_cmd(self, ctx, member: discord.Member):
        c = rcfg(ctx.guild.id)
        role = ctx.guild.get_role(c["role"]) if c["role"] else None
        was = member.id in c["members"]
        if member.id in c["members"]:
            c["members"].remove(member.id)
            m.store.save()
        if role is None or role not in member.roles:
            if was:
                return await m.ok(ctx, f"Cleared **{member}**'s reaction mute.")
            return await m.err(ctx, f"**{member}** isn't reaction muted.")
        await member.remove_roles(role, reason=f"Reaction unmuted by {ctx.author}")
        await m.ok(ctx, f"**{member}** can react again.")

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        if not payload.guild_id or not payload.member or payload.member.bot:
            return
        c = m.store.data["guilds"].get(str(payload.guild_id), {}).get("rmute")
        if not c or payload.user_id not in c.get("members", []):
            return
        guild = payload.member.guild
        channel = guild.get_channel_or_thread(payload.channel_id)
        if channel is None or not channel.permissions_for(guild.me).manage_messages:
            return
        try:
            await channel.get_partial_message(payload.message_id).remove_reaction(payload.emoji, payload.member)
        except discord.HTTPException:
            pass

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel):
        c = m.store.data["guilds"].get(str(channel.guild.id), {}).get("rmute")
        role = channel.guild.get_role(c["role"]) if c and c.get("role") else None
        if role and not (channel.category and channel.permissions_synced):
            try:
                await channel.set_permissions(role, add_reactions=False, reason="Reaction mute")
            except discord.HTTPException:
                pass

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        c = m.store.data["guilds"].get(str(member.guild.id), {}).get("rmute")
        if not c or member.id not in c.get("members", []):
            return
        role = member.guild.get_role(c["role"]) if c.get("role") else None
        if role and role < member.guild.me.top_role:
            try:
                await member.add_roles(role, reason="Still reaction muted (rejoined)")
            except discord.HTTPException:
                pass

    @commands.group(name="role", aliases=["r"], invoke_without_command=True)
    @commands.guild_only()
    @commands.has_permissions(manage_roles=True)
    @commands.bot_has_permissions(manage_roles=True)
    async def role_cmd(self, ctx, member: Optional[discord.Member] = None, *, role: str = None):
        if member is None or not role:
            p = m.PREFIX
            return await m.err(ctx, f"Usage: `{p}role <member> <role>` to give/take a role. "
                                    f"More: `{p}role add/remove/create/delete/rename/color/info/members/all`")
        r = find_role(ctx.guild, role)
        if r is None:
            return await m.err(ctx, f"I couldn't find a role called **{role}**.")
        if r in member.roles:
            await self._take(ctx, member, r)
        else:
            await self._give(ctx, member, r)

    async def _give(self, ctx, member, r):
        problem = role_problem(ctx, r)
        if problem:
            return await m.err(ctx, problem)
        if r in member.roles:
            return await m.err(ctx, f"**{member}** already has {r.mention}.")
        await member.add_roles(r, reason=f"Role given by {ctx.author}")
        await m.ok(ctx, f"Gave {r.mention} to **{member}**.")

    async def _take(self, ctx, member, r):
        problem = role_problem(ctx, r)
        if problem:
            return await m.err(ctx, problem)
        if r not in member.roles:
            return await m.err(ctx, f"**{member}** doesn't have {r.mention}.")
        await member.remove_roles(r, reason=f"Role removed by {ctx.author}")
        await m.ok(ctx, f"Removed {r.mention} from **{member}**.")

    async def _role_arg(self, ctx, text):
        r = find_role(ctx.guild, text)
        if r is None:
            await m.err(ctx, f"I couldn't find a role called **{text}**.")
        return r

    @role_cmd.command(name="add", aliases=["give"])
    @commands.guild_only()
    @commands.has_permissions(manage_roles=True)
    async def role_add(self, ctx, member: discord.Member, *, role: str):
        r = await self._role_arg(ctx, role)
        if r:
            await self._give(ctx, member, r)

    @role_cmd.command(name="remove", aliases=["take", "rm"])
    @commands.guild_only()
    @commands.has_permissions(manage_roles=True)
    async def role_remove(self, ctx, member: discord.Member, *, role: str):
        r = await self._role_arg(ctx, role)
        if r:
            await self._take(ctx, member, r)

    @role_cmd.command(name="create", aliases=["make", "new"])
    @commands.guild_only()
    @commands.has_permissions(manage_roles=True)
    async def role_create(self, ctx, *, text: str):
        parts = text.rsplit(" ", 1)
        colour = parse_color(parts[1]) if len(parts) == 2 else None
        name = parts[0] if colour is not None else text
        name = name.strip()[:100]
        if not name:
            return await m.err(ctx, "Give the role a name.")
        r = await ctx.guild.create_role(name=name, colour=colour or discord.Colour.default(),
                                        reason=f"Created by {ctx.author}")
        await m.ok(ctx, f"Created {r.mention}.")

    @role_cmd.command(name="delete", aliases=["del"])
    @commands.guild_only()
    @commands.has_permissions(manage_roles=True)
    async def role_delete(self, ctx, *, role: str):
        r = await self._role_arg(ctx, role)
        if not r:
            return
        problem = role_problem(ctx, r)
        if problem:
            return await m.err(ctx, problem)
        view = m.ConfirmView(ctx.author.id, "Delete", card=ui.card("are you sure?", f"{ctx.author.mention}: Delete **@{r.name}**? {len(r.members)} member(s) have it.", kind="warn"))
        prompt = await ctx.send(view=view)
        await view.wait()
        if not view.confirmed:
            return await prompt.edit(view=ui.card(None, "Cancelled."))
        name = r.name
        await r.delete(reason=f"Deleted by {ctx.author}")
        await prompt.edit(view=ui.card("done", f"Deleted **@{name}**.", kind="ok"))

    @role_cmd.command(name="rename", aliases=["name"])
    @commands.guild_only()
    @commands.has_permissions(manage_roles=True)
    async def role_rename(self, ctx, *, text: str):
        if "|" not in text:
            return await m.err(ctx, f"Usage: `{m.PREFIX}role rename <role> | <new name>`")
        old, new = (x.strip() for x in text.split("|", 1))
        r = await self._role_arg(ctx, old)
        if not r:
            return
        problem = role_problem(ctx, r)
        if problem:
            return await m.err(ctx, problem)
        if not new:
            return await m.err(ctx, "Give it a new name.")
        before = r.name
        await r.edit(name=new[:100], reason=f"Renamed by {ctx.author}")
        await m.ok(ctx, f"Renamed **@{before}** to {r.mention}.")

    @role_cmd.command(name="color", aliases=["colour"])
    @commands.guild_only()
    @commands.has_permissions(manage_roles=True)
    async def role_color(self, ctx, *, text: str):
        parts = text.rsplit(" ", 1)
        colour = parse_color(parts[-1]) if len(parts) == 2 else None
        if colour is None:
            return await m.err(ctx, f"Usage: `{m.PREFIX}role color <role> <#hex>` (or a name like red, pink, none)")
        r = await self._role_arg(ctx, parts[0])
        if not r:
            return
        problem = role_problem(ctx, r)
        if problem:
            return await m.err(ctx, problem)
        await r.edit(colour=colour, reason=f"Colour changed by {ctx.author}")
        await m.ok(ctx, f"{r.mention} is now `#{colour.value:06x}`.")

    @role_cmd.command(name="info", aliases=["i"])
    @commands.guild_only()
    @commands.has_permissions(manage_roles=True)
    async def role_info(self, ctx, *, role: str):
        r = await self._role_arg(ctx, role)
        if not r:
            return
        key = [p.replace("_", " ") for p, v in r.permissions if v and p in (
            "administrator", "manage_guild", "manage_roles", "manage_channels", "ban_members", "kick_members",
            "moderate_members", "manage_messages", "mention_everyone", "manage_webhooks")]
        lines = [("role", r.mention), ("id", f"`{r.id}`"), ("color", f"`#{r.colour.value:06x}`"),
                 ("members", f"{len(r.members):,}"), ("position", f"{r.position} of {len(ctx.guild.roles) - 1}"),
                 ("created", f"<t:{int(r.created_at.timestamp())}:R>"),
                 ("shown separately", "yes" if r.hoist else "no"),
                 ("mentionable", "yes" if r.mentionable else "no"),
                 ("key perms", ", ".join(key) or "none")]
        thumb = r.display_icon.url if r.display_icon and hasattr(r.display_icon, "url") else None
        await m.safe_send(ctx, view=ui.card("role info", "", lines, thumb=thumb))

    @role_cmd.command(name="members", aliases=["inrole", "list"])
    @commands.guild_only()
    @commands.has_permissions(manage_roles=True)
    async def role_members(self, ctx, *, role: str):
        r = await self._role_arg(ctx, role)
        if not r:
            return
        people = sorted(r.members, key=lambda x: x.display_name.lower())
        lines = [f"{x.mention} · `{x.id}`" for x in people[:40]]
        more = f"\n…and {len(people) - 40} more" if len(people) > 40 else ""
        await m.safe_send(ctx, view=ui.card(f"in role · {len(people)}",
                          f"role; {r.mention}\n\n" + (("\n".join(lines) + more) or "nobody has this role.")))

    @role_cmd.command(name="all", aliases=["everyone", "humans", "bots"])
    @commands.guild_only()
    @commands.has_permissions(manage_roles=True)
    async def role_all(self, ctx, *, role: str):
        bots_only = ctx.invoked_with == "bots"
        take = False
        if role.lower().startswith("remove "):
            take, role = True, role[7:]
        r = await self._role_arg(ctx, role)
        if not r:
            return
        problem = role_problem(ctx, r)
        if problem:
            return await m.err(ctx, problem)
        targets = [x for x in ctx.guild.members if x.bot == bots_only and ((r in x.roles) == take)]
        if not targets:
            return await m.err(ctx, "Nobody to change.")
        who = "bots" if bots_only else "members"
        verb = "Remove" if take else "Give"
        view = m.ConfirmView(ctx.author.id, f"{verb} ({len(targets)})", card=ui.card("are you sure?", f"{ctx.author.mention}: {verb} {r.mention} {'from' if take else 'to'} **{len(targets)}** {who}? "
                        f"Big servers take a while (about 1 per second).", kind="warn"))
        prompt = await ctx.send(view=view)
        await view.wait()
        if not view.confirmed:
            return await prompt.edit(view=ui.card(None, "Cancelled."))
        await prompt.edit(view=ui.card(None, f"⏳ Working on {len(targets)} {who}…"))
        done, last = 0, time.time()
        for x in targets:
            try:
                if take:
                    await x.remove_roles(r, reason=f"Mass role by {ctx.author}")
                else:
                    await x.add_roles(r, reason=f"Mass role by {ctx.author}")
                done += 1
            except discord.HTTPException:
                pass
            if time.time() - last > 8:
                last = time.time()
                try:
                    await prompt.edit(view=ui.card(None, f"⏳ {done} / {len(targets)} done…"))
                except discord.HTTPException:
                    pass
        await prompt.edit(view=ui.card("done", f"{'Removed' if take else 'Gave'} {r.mention} {'from' if take else 'to'} **{done}** of {len(targets)} {who}.", kind="ok"))

    @commands.command(name="afk")
    @commands.guild_only()
    async def afk_cmd(self, ctx, *, reason: str = "afk"):
        reason = discord.utils.escape_mentions(reason)[:200]
        entry = {"reason": reason, "since": time.time(), "nick": None}
        me = ctx.guild.me
        member = ctx.author
        if (me.guild_permissions.manage_nicknames and member.id != ctx.guild.owner_id
                and member.top_role < me.top_role and not member.display_name.lower().startswith("[afk]")):
            try:
                entry["nick"] = member.nick or ""
                await member.edit(nick=f"[afk] {member.display_name}"[:32], reason="AFK")
            except discord.HTTPException:
                entry["nick"] = None
        afk_map(ctx.guild.id)[str(member.id)] = entry
        m.store.save()
        await m.ok(ctx, f"{member.mention} is now afk // {reason}", title="afk")

    async def _back(self, message, entry):
        member = message.author
        afk_map(message.guild.id).pop(str(member.id), None)
        m.store.save()
        if entry.get("nick") is not None:
            try:
                await member.edit(nick=entry["nick"] or None, reason="Back from AFK")
            except discord.HTTPException:
                pass
        e = ui.card("welcome back", f"{member.mention} you were afk for **{fmt_ago(time.time() - entry['since'])}**.")
        try:
            await message.reply(view=e, mention_author=False, delete_after=10)
        except discord.HTTPException:
            pass

    @commands.Cog.listener("on_message")
    async def afk_watch(self, message: discord.Message):
        if message.guild is None or message.author.bot:
            return
        afk = m.store.data["guilds"].get(str(message.guild.id), {}).get("afk")
        if not afk:
            return
        mine = afk.get(str(message.author.id))
        if mine and message.created_at.timestamp() > mine["since"] + 2:
            prefix = m.PREFIX + "afk"
            if not message.content.lower().startswith(prefix):
                await self._back(message, mine)
        targets = {u.id for u in message.mentions}
        ref = message.reference.resolved if message.reference else None
        if isinstance(ref, discord.Message):
            targets.add(ref.author.id)
        targets.discard(message.author.id)
        lines = []
        now = time.time()
        for uid in targets:
            entry = afk.get(str(uid))
            if not entry:
                continue
            key = (message.channel.id, uid)
            if now - _afk_noticed.get(key, 0) < 30:
                continue
            _afk_noticed[key] = now
            lines.append(f"<@{uid}> // {entry['reason']} // <t:{int(entry['since'])}:R>")
        if lines:
            e = ui.card("afk", "\n".join(lines[:10]))
            try:
                await message.reply(view=e, mention_author=False, delete_after=15,
                                    allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException:
                pass

    @commands.group(name="games", invoke_without_command=True)
    @commands.guild_only()
    async def games_cmd(self, ctx):
        off = [ctx.guild.get_channel(c) for c in games_off(ctx.guild.id)]
        off = [c for c in off if c]
        p = m.PREFIX
        lines = [("games", GAME_NAMES),
                 ("turned off in", " ".join(c.mention for c in off) if off else "nowhere, they work everywhere"),
                 ("", ""),
                 ("change it", f"`{p}games off [#channel]` // `{p}games on [#channel]` // `{p}games on all`")]
        await m.safe_send(ctx, view=ui.card("games", "\n".join(f"{k}; {v}" if k else v for k, v in lines)))

    @games_cmd.command(name="off", aliases=["disable"])
    @commands.has_permissions(manage_channels=True)
    async def games_off_cmd(self, ctx, channels: commands.Greedy[discord.abc.GuildChannel] = None):
        channels = channels or [ctx.channel]
        off = games_off(ctx.guild.id)
        for c in channels:
            if c.id not in off:
                off.append(c.id)
        m.store.save()
        await m.ok(ctx, f"games are now off in {' '.join(c.mention for c in channels)}.", title="games")

    @games_cmd.command(name="on", aliases=["enable"])
    @commands.has_permissions(manage_channels=True)
    async def games_on_cmd(self, ctx, *, where: str = None):
        off = games_off(ctx.guild.id)
        if where and where.strip().lower() == "all":
            off.clear()
            m.store.save()
            return await m.ok(ctx, "games work in every channel again.", title="games")
        if where:
            ids = [int(a or b) for a, b in re.findall(r"<#(\d+)>|\b(\d{15,21})\b", where)]
        else:
            ids = [ctx.channel.id]
        if where and not ids:
            return await m.err(ctx, f"mention the channel, like `{m.PREFIX}games on #general`.", title="games")
        for i in ids:
            if i in off:
                off.remove(i)
        m.store.save()
        await m.ok(ctx, f"games are now on in {' '.join(f'<#{i}>' for i in ids)}.", title="games")

    async def _act(self, ctx, name, member):
        cfg = ACTIONS[name]
        if member is None:
            return await m.err(ctx, f"who? `{m.PREFIX}{name} @someone`", title=name)
        a, b = ctx.author, member
        gif_name = name
        if b.id == a.id:
            if cfg["self"] is None:
                gif_name = "hug"
                line = f"not happening, {a.mention}. here's a hug instead"
            else:
                line = cfg["self"].format(a=a.mention)
        elif b.id == self.bot.user.id:
            line = cfg["bot"].format(a=a.mention)
        else:
            line = random.choice(cfg["lines"]).format(a=a.mention, b=b.mention)
        line += " " + random.choice(TAILS_SOFT if cfg["soft"] or gif_name == "hug" else TAILS_ROUGH)
        async with ctx.typing():
            url, anime = await action_gif(gif_name)
        bits = []
        if b.id != a.id and b.id != self.bot.user.id:
            n = count_action(name, a.id, b.id)
            bits.append(cfg["count"].format(a=a.display_name, b=b.display_name, n=f"{n:,}",
                                            times="once" if n == 1 else f"{n:,} times"))
        if anime:
            bits.append(f"from {anime}")
        e = ui.card(name if gif_name == name else "hug", line, image=url, footer=" // ".join(bits) if bits else None)
        await m.safe_send(ctx, view=e)

    @commands.command(name="hug", aliases=["cuddle"])
    @commands.guild_only()
    @commands.cooldown(1, 4, commands.BucketType.user)
    async def hug_cmd(self, ctx, *, member: Optional[discord.Member] = None):
        await self._act(ctx, "hug", member)

    @commands.command(name="pat", aliases=["pet", "headpat"])
    @commands.guild_only()
    @commands.cooldown(1, 4, commands.BucketType.user)
    async def pat_cmd(self, ctx, *, member: Optional[discord.Member] = None):
        await self._act(ctx, "pat", member)

    @commands.command(name="kiss", aliases=["smooch"])
    @commands.guild_only()
    @commands.cooldown(1, 4, commands.BucketType.user)
    async def kiss_cmd(self, ctx, *, member: Optional[discord.Member] = None):
        await self._act(ctx, "kiss", member)

    @commands.command(name="slap")
    @commands.guild_only()
    @commands.cooldown(1, 4, commands.BucketType.user)
    async def slap_cmd(self, ctx, *, member: Optional[discord.Member] = None):
        await self._act(ctx, "slap", member)

    @commands.command(name="bite", aliases=["nom"])
    @commands.guild_only()
    @commands.cooldown(1, 4, commands.BucketType.user)
    async def bite_cmd(self, ctx, *, member: Optional[discord.Member] = None):
        await self._act(ctx, "bite", member)

    @commands.command(name="kill")
    @commands.guild_only()
    @commands.cooldown(1, 4, commands.BucketType.user)
    async def kill_cmd(self, ctx, *, member: Optional[discord.Member] = None):
        await self._act(ctx, "kill", member)

    @commands.Cog.listener()
    async def on_message_delete(self, msg: discord.Message):
        if msg.guild is None or msg.author.bot or not (msg.content or msg.attachments or msg.stickers):
            return
        if msg.id in _bot_deleted:
            _bot_deleted.discard(msg.id)
            return
        if snipe_blocked(msg.guild.id, msg.content):
            return
        _deleted[msg.channel.id].append({
            "author": msg.author, "content": msg.content, "at": time.time(), "sent": msg.created_at,
            "files": [(a.filename, a.proxy_url, (a.content_type or "").startswith("image/")) for a in msg.attachments],
            "stickers": [s.name for s in msg.stickers],
            "reply": msg.reference.message_id if msg.reference else None,
        })

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        if after.guild is None or after.author.bot or before.content == after.content:
            return
        if snipe_blocked(after.guild.id, before.content, after.content):
            return
        _edited[after.channel.id].append({
            "author": after.author, "before": before.content, "after": after.content,
            "at": time.time(), "url": after.jump_url,
        })

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload: discord.RawReactionActionEvent):
        if not payload.guild_id:
            return
        guild = self.bot.get_guild(payload.guild_id)
        member = guild.get_member(payload.user_id) if guild else None
        if member is None or member.bot:
            return
        _reactions[payload.channel_id].append({
            "author": member, "emoji": str(payload.emoji), "at": time.time(),
            "url": f"https://discord.com/channels/{payload.guild_id}/{payload.channel_id}/{payload.message_id}",
        })

    def _card(self, title, lines, quote=None, n=1, total=1, avatar=None, image=None):
        body = "\n".join(f"{k}; {v}" for k, v in lines)
        if quote is not None:
            body += "\n\n>>> " + (_cut(quote) or "*(no text)*")
        return ui.card(title, body, thumb=avatar, image=image,
                       footer=f"{n} of {total} // {m.PREFIX}{title.split()[0]} <number> for older ones")

    @commands.command(name="bc", aliases=["botclear", "cleanup"])
    @commands.guild_only()
    @commands.has_permissions(manage_messages=True)
    @commands.cooldown(1, 5, commands.BucketType.channel)
    async def bc_cmd(self, ctx, amount: int = 10):
        amount = max(1, min(amount, 50))
        me = ctx.guild.me
        can_others = ctx.channel.permissions_for(me).manage_messages
        cutoff = discord.utils.utcnow() - datetime.timedelta(days=13, hours=23)
        found, commands_seen = [ctx.message], 0
        async for msg in ctx.channel.history(limit=300, before=ctx.message):
            if msg.created_at < cutoff:
                break
            if msg.author.id == me.id:
                found.append(msg)
            elif not msg.author.bot and msg.content.startswith(m.PREFIX) and len(msg.content) > len(m.PREFIX):
                commands_seen += 1
                if can_others:
                    found.append(msg)
                if commands_seen >= amount:
                    break
        for msg in found:
            _bot_deleted.add(msg.id)
            _bot_deleted_order.append(msg.id)
        deleted = 0
        if can_others:
            for i in range(0, len(found), 100):
                chunk = found[i:i + 100]
                try:
                    await ctx.channel.delete_messages(chunk, reason=f",bc by {ctx.author}")
                    deleted += len(chunk)
                except discord.HTTPException:
                    for msg in chunk:
                        try:
                            await msg.delete()
                            deleted += 1
                        except discord.HTTPException:
                            pass
        else:
            for msg in found:
                if msg.author.id == me.id:
                    try:
                        await msg.delete()
                        deleted += 1
                    except discord.HTTPException:
                        pass
        note = "" if can_others else " (i need manage messages to delete the commands too, so only my replies went)"
        await ctx.send(view=ui.card("bot clear",
            f"cleared {commands_seen} command{'s' if commands_seen != 1 else ''} and the replies // {deleted} messages{note}"),
            delete_after=4)

    @commands.command(name="snipe", aliases=["s"])
    @commands.guild_only()
    async def snipe_cmd(self, ctx, n: int = 1):
        item, total = _pick(_deleted[ctx.channel.id], n)
        if item is None:
            return await m.err(ctx, "Nothing to snipe here." if not total else f"Only {total} deleted message{'' if total == 1 else 's'} saved here.")
        a = item["author"]
        pics = [f for f in item["files"] if f[2]]
        lines = [("from", f"{a.mention} // @{a.name}"),
                 ("sent", f"<t:{int(item['sent'].timestamp())}:R>"),
                 ("deleted", f"<t:{int(item['at'])}:R>")]
        files = [f[0] for f in item["files"] if not f[2]] + [f[0] for f in pics[1:]]
        if files:
            lines.append(("files", f"`{', '.join(files)[:900]}`"))
        if item["stickers"]:
            lines.append(("stickers", f"`{', '.join(item['stickers'])}`"))
        e = self._card("snipe", lines, item["content"], n, total, a.display_avatar.url, pics[0][1] if pics else None)
        await m.safe_send(ctx, view=e)

    @commands.command(name="esnipe", aliases=["editsnipe", "es"])
    @commands.guild_only()
    async def esnipe_cmd(self, ctx, n: int = 1):
        item, total = _pick(_edited[ctx.channel.id], n)
        if item is None:
            return await m.err(ctx, "No edited messages to snipe here." if not total else f"Only {total} edit{'' if total == 1 else 's'} saved here.")
        a = item["author"]
        e = self._card("esnipe", [("from", f"{a.mention} // @{a.name}"),
                                  ("edited", f"<t:{int(item['at'])}:R> // [jump to it]({item['url']})"),
                                  ("before", ">>> " + (_cut(item["before"], 1000) or "*(empty)*")),
                                  ("after", ">>> " + (_cut(item["after"], 1000) or "*(empty)*"))],
                       None, n, total, a.display_avatar.url)
        await m.safe_send(ctx, view=e)

    @commands.command(name="rsnipe", aliases=["reactionsnipe", "rs"])
    @commands.guild_only()
    async def rsnipe_cmd(self, ctx, n: int = 1):
        item, total = _pick(_reactions[ctx.channel.id], n)
        if item is None:
            return await m.err(ctx, "No removed reactions to snipe here." if not total else f"Only {total} removed reaction{'' if total == 1 else 's'} saved here.")
        a = item["author"]
        e = self._card("rsnipe", [("from", f"{a.mention} // @{a.name}"), ("reaction", item["emoji"]),
                                  ("removed", f"<t:{int(item['at'])}:R> // [jump to message]({item['url']})")],
                       None, n, total, a.display_avatar.url)
        await m.safe_send(ctx, view=e)

    @commands.command(name="clearsnipe", aliases=["cs", "clearsnipes"])
    @commands.guild_only()
    @commands.has_permissions(manage_messages=True)
    async def clearsnipe_cmd(self, ctx):
        for store in (_deleted, _edited, _reactions):
            store.pop(ctx.channel.id, None)
        await m.ok(ctx, "Cleared the snipes in this channel.")
