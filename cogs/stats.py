import sqlite3
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Optional, Union

import discord
from discord.ext import commands, tasks

import ui

m = None
_db = None
_msgs = Counter()
_voice = {}


def db() -> sqlite3.Connection:
    global _db
    if _db is None:
        _db = sqlite3.connect(str(Path(m.BASE_DIR) / ("stats" + getattr(m, "BOT_DB_SUFFIX", "") + ".db")))
        _db.executescript("""
            CREATE TABLE IF NOT EXISTS messages (guild INTEGER, user INTEGER, channel INTEGER, day TEXT, n INTEGER,
                PRIMARY KEY (guild, user, channel, day));
            CREATE TABLE IF NOT EXISTS voice (guild INTEGER, user INTEGER, channel INTEGER, day TEXT, secs INTEGER,
                PRIMARY KEY (guild, user, channel, day));
            CREATE INDEX IF NOT EXISTS msg_chan ON messages (guild, channel);
            CREATE INDEX IF NOT EXISTS voice_chan ON voice (guild, channel);
        """)
    return _db


def count_message(message: discord.Message):
    _msgs[(message.guild.id, message.author.id, message.channel.id, date.today().isoformat())] += 1


def _add_voice(guild_id, user_id, channel_id, secs):
    if secs <= 0:
        return
    db().execute("INSERT INTO voice VALUES (?,?,?,?,?) ON CONFLICT(guild,user,channel,day) DO UPDATE SET secs = secs + excluded.secs",
                 (guild_id, user_id, channel_id, date.today().isoformat(), int(secs)))


def flush():
    conn = db()
    if _msgs:
        conn.executemany(
            "INSERT INTO messages VALUES (?,?,?,?,?) ON CONFLICT(guild,user,channel,day) DO UPDATE SET n = n + excluded.n",
            [(g, u, c, d, n) for (g, u, c, d), n in _msgs.items()])
        _msgs.clear()
    now = time.time()
    for (g, u), session in _voice.items():
        _add_voice(g, u, session[0], now - session[1])
        session[1] = now
    conn.commit()


def _counts_voice(state) -> bool:
    ch = state.channel
    return ch is not None and not (ch.guild.afk_channel and ch.id == ch.guild.afk_channel.id)


def voice_update(member: discord.Member, before, after):
    if member.bot:
        return
    key = (member.guild.id, member.id)
    before_id = before.channel.id if _counts_voice(before) else None
    after_id = after.channel.id if _counts_voice(after) else None
    if before_id == after_id:
        return
    session = _voice.pop(key, None)
    if session:
        _add_voice(key[0], key[1], session[0], time.time() - session[1])
        db().commit()
    if after_id:
        _voice[key] = [after_id, time.time()]


def resume_voice_sessions(bot):
    for guild in bot.guilds:
        for ch in list(guild.voice_channels) + list(guild.stage_channels):
            if guild.afk_channel and ch.id == guild.afk_channel.id:
                continue
            for member in ch.members:
                if not member.bot:
                    _voice.setdefault((guild.id, member.id), [ch.id, time.time()])


def _since(days):
    return (date.today() - timedelta(days=days - 1)).isoformat() if days else "0000"


def user_stats(guild_id: int, user_id: int) -> dict:
    flush()
    q = db().execute
    week = _since(7)
    out = {
        "msgs": q("SELECT COALESCE(SUM(n),0) FROM messages WHERE guild=? AND user=?", (guild_id, user_id)).fetchone()[0],
        "msgs_week": q("SELECT COALESCE(SUM(n),0) FROM messages WHERE guild=? AND user=? AND day>=?", (guild_id, user_id, week)).fetchone()[0],
        "voice": q("SELECT COALESCE(SUM(secs),0) FROM voice WHERE guild=? AND user=?", (guild_id, user_id)).fetchone()[0],
        "voice_week": q("SELECT COALESCE(SUM(secs),0) FROM voice WHERE guild=? AND user=? AND day>=?", (guild_id, user_id, week)).fetchone()[0],
        "top_text": q("SELECT channel, SUM(n) t FROM messages WHERE guild=? AND user=? GROUP BY channel ORDER BY t DESC LIMIT 3", (guild_id, user_id)).fetchall(),
        "top_voice": q("SELECT channel, SUM(secs) t FROM voice WHERE guild=? AND user=? GROUP BY channel ORDER BY t DESC LIMIT 3", (guild_id, user_id)).fetchall(),
    }
    out["rank"] = q("SELECT COUNT(*) + 1 FROM (SELECT user, SUM(n) t FROM messages WHERE guild=? GROUP BY user) WHERE t > ?",
                    (guild_id, out["msgs"])).fetchone()[0] if out["msgs"] else None
    return out


def channel_stats(guild_id: int, channel_id: int) -> dict:
    flush()
    q = db().execute
    week = _since(7)
    return {
        "msgs": q("SELECT COALESCE(SUM(n),0) FROM messages WHERE guild=? AND channel=?", (guild_id, channel_id)).fetchone()[0],
        "msgs_week": q("SELECT COALESCE(SUM(n),0) FROM messages WHERE guild=? AND channel=? AND day>=?", (guild_id, channel_id, week)).fetchone()[0],
        "voice": q("SELECT COALESCE(SUM(secs),0) FROM voice WHERE guild=? AND channel=?", (guild_id, channel_id)).fetchone()[0],
        "voice_week": q("SELECT COALESCE(SUM(secs),0) FROM voice WHERE guild=? AND channel=? AND day>=?", (guild_id, channel_id, week)).fetchone()[0],
        "top_text": q("SELECT user, SUM(n) t FROM messages WHERE guild=? AND channel=? GROUP BY user ORDER BY t DESC LIMIT 5", (guild_id, channel_id)).fetchall(),
        "top_voice": q("SELECT user, SUM(secs) t FROM voice WHERE guild=? AND channel=? GROUP BY user ORDER BY t DESC LIMIT 5", (guild_id, channel_id)).fetchall(),
    }


def server_top(guild_id: int, days: int = 0, limit: int = 10) -> dict:
    flush()
    q = db().execute
    since = _since(days)
    return {
        "text": q("SELECT user, SUM(n) t FROM messages WHERE guild=? AND day>=? GROUP BY user ORDER BY t DESC LIMIT ?", (guild_id, since, limit)).fetchall(),
        "voice": q("SELECT user, SUM(secs) t FROM voice WHERE guild=? AND day>=? GROUP BY user ORDER BY t DESC LIMIT ?", (guild_id, since, limit)).fetchall(),
        "msgs": q("SELECT COALESCE(SUM(n),0) FROM messages WHERE guild=? AND day>=?", (guild_id, since)).fetchone()[0],
        "voice_total": q("SELECT COALESCE(SUM(secs),0) FROM voice WHERE guild=? AND day>=?", (guild_id, since)).fetchone()[0],
    }


def messages_of(guild_id: int, user_id: int) -> int:
    pending = sum(n for (g, u, c, d), n in _msgs.items() if g == guild_id and u == user_id)
    return db().execute("SELECT COALESCE(SUM(n),0) FROM messages WHERE guild=? AND user=?", (guild_id, user_id)).fetchone()[0] + pending


def fmt_time(secs: int) -> str:
    if secs < 60:
        return "0m" if secs <= 0 else f"{int(secs)}s"
    h, mins = divmod(int(secs) // 60, 60)
    if h >= 100:
        return f"{h:,}h"
    return f"{h}h {mins}m" if h else f"{mins}m"


def _num(n) -> str:
    return f"{int(n):,}"


def asset_links(asset: discord.Asset) -> str:
    fmts = ["png", "jpg", "webp"] + (["gif"] if asset.is_animated() else [])
    return " · ".join(f"[{f.upper()}]({asset.replace(format=f, size=4096).url})" for f in fmts)


FEATURE_NAMES = {
    "COMMUNITY": "Community", "PARTNERED": "Partnered", "VERIFIED": "Verified", "DISCOVERABLE": "Discoverable",
    "VANITY_URL": "Vanity URL", "ANIMATED_ICON": "Animated icon", "BANNER": "Banner", "INVITE_SPLASH": "Invite splash",
    "ANIMATED_BANNER": "Animated banner", "WELCOME_SCREEN_ENABLED": "Welcome screen", "MEMBER_VERIFICATION_GATE_ENABLED": "Rules screening",
    "NEWS": "Announcement channels", "ROLE_ICONS": "Role icons", "AUTO_MODERATION": "AutoMod", "GUILD_ONBOARDING": "Onboarding",
    "TICKETED_EVENTS_ENABLED": "Ticketed events", "PREVIEW_ENABLED": "Preview", "MONETIZATION_ENABLED": "Monetization",
    "ROLE_SUBSCRIPTIONS_ENABLED": "Role subscriptions", "SOUNDBOARD": "Soundboard",
}


def _month(ts) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%b %Y").lower()


def _ago(ts) -> str:
    secs = time.time() - ts
    for size, unit in ((31536000, "y"), (2592000, "mo"), (86400, "d"), (3600, "h"), (60, "m")):
        if secs >= size:
            return f"{int(secs // size)}{unit} ago"
    return "just now"


def style_safe(text: str) -> str:
    return discord.utils.escape_mentions(text or "")[:400]


async def draw_card(bot, p: dict, avatar_asset, banner_asset):
    try:
        import profile_card
    except ImportError:
        return None
    if profile_card.Image is None:
        return None

    async def grab(asset, size):
        if asset is None:
            return None
        try:
            return await asset.replace(size=size, static_format="png").read()
        except (discord.HTTPException, ValueError):
            return None
    av, banner = await grab(avatar_asset, 512), await grab(banner_asset, 1024)
    try:
        return await bot.loop.run_in_executor(None, profile_card.render, p, av, banner)
    except Exception as ex:
        print(f"{p.get('platform')} card picture failed: {ex!r}")
        return None


def server_card_data(g: discord.Guild) -> dict:
    total = g.member_count or len(g.members)
    humans = sum(1 for x in g.members if not x.bot)
    created = int(g.created_at.timestamp())
    tags = []
    if "VERIFIED" in g.features:
        tags.append("verified")
    if "PARTNERED" in g.features:
        tags.append("partnered")
    if g.premium_tier:
        tags.append(f"boost level {g.premium_tier}")
    if "COMMUNITY" in g.features:
        tags.append("community")
    text_n, voice_n = len(g.text_channels), len(g.voice_channels) + len(g.stage_channels)
    animated = sum(1 for x in g.emojis if x.animated)
    tiles = [(_num(total), "members", None, f"{humans:,} people"),
             (str(g.premium_subscription_count or 0), "boosts", None, f"level {g.premium_tier}"),
             (_month(created), "created", None, _ago(created)),
             (str(text_n + voice_n), "channels", None, f"{text_n} text // {voice_n} voice"),
             (str(len(g.roles) - 1), "roles"),
             (str(len(g.emojis)), "emojis", None, f"{animated} animated // {len(g.stickers)} stickers")]
    owner = g.owner
    mfa = "on" if int(getattr(g.mfa_level, "value", g.mfa_level) or 0) else "off"
    details = [("owner", owner.name if owner else str(g.owner_id))]
    if g.vanity_url_code:
        details.append(("vanity", f"discord.gg/{g.vanity_url_code}"))
    details.append(("security", f"verification {str(g.verification_level).replace('_', ' ')} // 2fa for mods {mfa}"))
    if g.preferred_locale:
        details.append(("language", str(g.preferred_locale)))
    return {"platform": "server", "label": "discord server", "handle": g.name, "display": g.name,
            "handle_text": f"{total:,} members // since {_month(created)}", "tags": tags, "tiles": tiles, "details": details[:4]}


def activity_card_data(g, target, member, s: dict) -> dict:
    live = _voice.get((g.id, target.id))
    tags = ["in voice"] if live else []

    def chan(cid):
        ch = g.get_channel(int(cid))
        return f"#{ch.name}" if ch else "#deleted"
    tiles = [(_num(s["msgs"]), "messages", None, f"{_num(s['msgs_week'])} this week"),
             (f"#{s['rank']}" if s["rank"] else "-", "rank", None, "by messages"),
             (fmt_time(s["voice"]) if s["voice"] else "0m", "voice", None, f"{fmt_time(s['voice_week'])} this week")]
    details = []
    if s["top_text"]:
        details.append(("top chats", " // ".join(f"{chan(c)} {_num(n)}" for c, n in s["top_text"][:3])))
    if s["top_voice"]:
        details.append(("top calls", " // ".join(f"{chan(c)} {fmt_time(t)}" for c, t in s["top_voice"][:3])))
    if live:
        details.append(("in voice now", chan(live[0])))
    return {"platform": "activity", "label": "activity", "handle": target.name, "display": target.display_name,
            "tags": tags, "tiles": tiles, "details": details}


class Stats(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        self.bot = bot_module.bot
        db()
        self.flusher.start()

    def cog_unload(self):
        self.flusher.cancel()
        try:
            flush()
        except Exception:
            pass

    @tasks.loop(seconds=60)
    async def flusher(self):
        flush()

    @commands.Cog.listener()
    async def on_ready(self):
        resume_voice_sessions(self.bot)

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        voice_update(member, before, after)

    @commands.command(name="stats", aliases=["activity"])
    @commands.guild_only()
    async def stats_cmd(self, ctx, *, target: Optional[Union[discord.Member, discord.TextChannel, discord.VoiceChannel,
                                                             discord.StageChannel, discord.User]] = None):
        target = target or ctx.author
        g = ctx.guild
        if isinstance(target, (discord.TextChannel, discord.VoiceChannel, discord.StageChannel)):
            s = channel_stats(g.id, target.id)
            rows = [("💬 Messages", f"**{_num(s['msgs'])}** // {_num(s['msgs_week'])} this week"),
                    ("🎙️ Voice time", f"**{fmt_time(s['voice'])}** // {fmt_time(s['voice_week'])} this week")]
            if s["top_text"]:
                rows.append(("Top chatters", "\n".join(f"`{i}.` <@{u}> · {_num(n)} msgs" for i, (u, n) in enumerate(s["top_text"], 1))))
            if s["top_voice"]:
                rows.append(("Most time in this call", "\n".join(f"`{i}.` <@{u}> · {fmt_time(t)}" for i, (u, t) in enumerate(s["top_voice"], 1))))
            e = ui.card(f"📊 Stats for #{target.name}", "", rows, footer="Counted since stats tracking was turned on")
        else:
            s = user_stats(g.id, target.id)
            member = g.get_member(target.id)
            async with ctx.typing():
                p = activity_card_data(g, target, member, s)
                buf = await draw_card(self.bot, p, target.display_avatar, None)
            if buf is not None:
                view = ui.picture_panel(f"stats // {target.name}", "attachment://stats.png", target.mention,
                                        accent=(78, 154, 107), footer="counted since stats tracking was turned on")
                return await m.safe_send(ctx, view=view, file=discord.File(buf, filename="stats.png"),
                                         allowed_mentions=discord.AllowedMentions.none())
            live = _voice.get((g.id, target.id))
            rows = [("💬 Messages", f"**{_num(s['msgs'])}** // {_num(s['msgs_week'])} this week"
                     + (f" // Rank **#{s['rank']}**" if s["rank"] else "")),
                    ("🎙️ Voice time", f"**{fmt_time(s['voice'])}** // {fmt_time(s['voice_week'])} this week"
                     + (f" // 🟢 In <#{live[0]}> now" if live else "")),
                    ("Top chat channels", "\n".join(f"<#{c}> · {_num(n)}" for c, n in s["top_text"]) or "None yet"),
                    ("Top voice channels", "\n".join(f"<#{c}> · {fmt_time(t)}" for c, t in s["top_voice"]) or "None yet")]
            e = ui.card(f"Stats for {target.display_name}", "", rows, thumb=target.display_avatar.url,
                        footer="Counted since stats tracking was turned on")
        await m.safe_send(ctx, view=e, allowed_mentions=discord.AllowedMentions.none())

    @commands.command(name="top", aliases=["leaderboard", "lb"])
    @commands.guild_only()
    async def top_cmd(self, ctx, period: str = "all"):
        days = {"day": 1, "today": 1, "week": 7, "month": 30}.get(period.lower(), 0)
        s = server_top(ctx.guild.id, days)
        e = ui.card(f"🏆 Most active {'(' + period.lower() + ')' if days else '(all time)'}", "",
                    [(f"💬 Messages · {_num(s['msgs'])}", "\n".join(f"`{i}.` <@{u}> {_num(n)}" for i, (u, n) in enumerate(s["text"], 1)) or "Nothing yet"),
                     (f"🎙️ Voice · {fmt_time(s['voice_total'])}", "\n".join(f"`{i}.` <@{u}> {fmt_time(t)}" for i, (u, t) in enumerate(s["voice"], 1)) or "Nothing yet")],
                    footer=f"{m.PREFIX}top day / week / month / all")
        await m.safe_send(ctx, view=e, allowed_mentions=discord.AllowedMentions.none())

    @commands.command(name="avatar", aliases=["av", "pfp"])
    async def avatar_cmd(self, ctx, *, user: Optional[Union[discord.Member, discord.User]] = None):
        user = user or ctx.author
        desc = asset_links(user.display_avatar)
        thumb = None
        if isinstance(user, discord.Member) and user.guild_avatar and user.avatar:
            desc = f"**Server avatar** {asset_links(user.guild_avatar)}\n**Main avatar** {asset_links(user.avatar)}"
            thumb = user.avatar.url
        e = ui.card(f"{user.display_name}'s avatar", desc, image=user.display_avatar.replace(size=1024).url, thumb=thumb)
        await m.safe_send(ctx, view=e)

    @commands.command(name="banner")
    async def banner_cmd(self, ctx, *, user: Optional[Union[discord.Member, discord.User]] = None):
        user = user or ctx.author
        try:
            full = await self.bot.fetch_user(user.id)
        except discord.HTTPException:
            return await m.err(ctx, "Couldn't load that user.")
        if not full.banner:
            color = f" Their profile color is `{full.accent_color}`." if full.accent_color else ""
            return await m.safe_send(ctx, view=ui.card(None, f"**{user.display_name}** has no banner.{color}"))
        e = ui.card(f"{user.display_name}'s banner", asset_links(full.banner), image=full.banner.replace(size=1024).url)
        await m.safe_send(ctx, view=e)

    @commands.command(name="servericon", aliases=["icon", "sicon"])
    @commands.guild_only()
    async def servericon_cmd(self, ctx):
        if not ctx.guild.icon:
            return await m.err(ctx, "This server has no icon.")
        e = ui.card(f"{ctx.guild.name}'s icon", asset_links(ctx.guild.icon), image=ctx.guild.icon.replace(size=1024).url)
        await m.safe_send(ctx, view=e)

    @commands.command(name="serverbanner", aliases=["sbanner"])
    @commands.guild_only()
    async def serverbanner_cmd(self, ctx):
        art = ctx.guild.banner or ctx.guild.splash
        if not art:
            return await m.err(ctx, "This server has no banner or invite background.")
        e = ui.card(f"{ctx.guild.name}'s {'banner' if ctx.guild.banner else 'invite background'}",
                    asset_links(art), image=art.replace(size=1024).url)
        await m.safe_send(ctx, view=e)

    @commands.command(name="server", aliases=["serverinfo", "si", "guild"])
    @commands.guild_only()
    @commands.cooldown(1, 4, commands.BucketType.user)
    async def server_cmd(self, ctx):
        g = ctx.guild
        async with ctx.typing():
            p = server_card_data(g)
            buf = await draw_card(self.bot, p, g.icon, g.banner or g.splash)
        if buf is None:
            return await self.server_text(ctx)
        body = [style_safe(g.description)] if g.description else []
        top_roles = [r for r in reversed(g.roles) if not r.is_default()]
        if top_roles:
            body.append(f"-# roles // {len(top_roles)}; " + " ".join(r.mention for r in top_roles[:15])
                        + (f" +{len(top_roles) - 15}" if len(top_roles) > 15 else ""))
        feats = [FEATURE_NAMES[f] for f in g.features if f in FEATURE_NAMES]
        if feats:
            body.append("-# features; " + " // ".join(sorted(feats))[:600])
        buttons = [ui.link("icon", g.icon.url, "image")] if g.icon else []
        if g.banner or g.splash:
            buttons.append(ui.link("banner", (g.banner or g.splash).replace(size=1024).url, "image"))
        view = ui.picture_panel(f"server // {g.name}", "attachment://server.png", "\n".join(body)[:3000],
                                accent=(88, 101, 242), buttons=buttons, footer=f"id {g.id}")
        await m.safe_send(ctx, view=view, file=discord.File(buf, filename="server.png"),
                          allowed_mentions=discord.AllowedMentions.none())

    async def server_text(self, ctx):
        g = ctx.guild
        humans = sum(1 for x in g.members if not x.bot)
        bots = sum(1 for x in g.members if x.bot)
        created = int(g.created_at.timestamp())
        total = g.member_count or len(g.members)
        rows = [("owner", f"<@{g.owner_id}>"),
                ("created", f"<t:{created}:d> // <t:{created}:R>"),
                ("members", f"{_num(total)}"),
                ("people", _num(humans)),
                ("bots", _num(bots)),
                ("boosts", f"{g.premium_subscription_count or 0} // level {g.premium_tier}")]
        chans = [f"{len(g.text_channels)} text", f"{len(g.voice_channels)} voice"]
        if g.stage_channels:
            chans.append(f"{len(g.stage_channels)} stage")
        if getattr(g, "forums", None):
            chans.append(f"{len(g.forums)} forum")
        chans.append(f"{len(g.categories)} categories")
        rows.append((f"channels // {len(g.channels) - len(g.categories)}", " // ".join(chans)))
        top_roles = [r for r in reversed(g.roles) if not r.is_default()]
        shown = " ".join(r.mention for r in top_roles[:15])
        if len(top_roles) > 15:
            shown += f" +{len(top_roles) - 15} more"
        rows.append((f"roles // {len(g.roles) - 1}", shown[:1000] or "none"))
        animated = sum(1 for x in g.emojis if x.animated)
        rows.append(("emojis", f"{len(g.emojis) - animated} still // {animated} animated // {len(g.stickers)} stickers"))
        mfa = "on" if int(getattr(g.mfa_level, "value", g.mfa_level) or 0) else "off"
        rows.append(("security", f"verification {str(g.verification_level).replace('_', ' ')} // 2fa for mods {mfa}"))
        extra = []
        if g.vanity_url_code:
            extra.append(f"vanity; discord.gg/{g.vanity_url_code}")
        if g.rules_channel:
            extra.append(f"rules; {g.rules_channel.mention}")
        if g.system_channel:
            extra.append(f"system messages; {g.system_channel.mention}")
        if g.afk_channel:
            extra.append(f"afk; {g.afk_channel.mention} after {g.afk_timeout // 60} min")
        if g.preferred_locale:
            extra.append(f"language; {g.preferred_locale}")
        if extra:
            rows.append(("other", "\n".join(extra)))
        feats = [FEATURE_NAMES[f] for f in g.features if f in FEATURE_NAMES]
        if feats:
            rows.append(("features", " // ".join(sorted(feats))[:1000]))
        links = [f"[icon]({g.icon.url})" if g.icon else None, f"[banner]({g.banner.url})" if g.banner else None,
                 f"[invite background]({g.splash.url})" if g.splash else None]
        if any(links):
            rows.append(("images", " // ".join(x for x in links if x)))
        e = ui.card(g.name, g.description or "", rows, thumb=g.icon.url if g.icon else None,
                    image=(g.banner or g.splash).replace(size=1024).url if (g.banner or g.splash) else None,
                    footer=f"id {g.id}")
        await m.safe_send(ctx, view=e, allowed_mentions=discord.AllowedMentions.none())
