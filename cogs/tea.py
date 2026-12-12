import asyncio
import random
import re
import time
from collections import Counter
from pathlib import Path

import discord
from discord.ext import commands

import ui

m = None

LOBBY_SECONDS = 30
LIVES = 3
BT_START, BT_MIN = 12, 6
GT_ROUNDS, GT_SECONDS = 5, 20

WORDS_FILE = Path(__file__).resolve().parent.parent / "words.txt"
_words = None
_pool = None

games = {}


def words() -> set:
    global _words, _pool
    if _words is None:
        try:
            _words = set(WORDS_FILE.read_text(encoding="utf-8").split())
        except OSError:
            print("Tea: words.txt is missing next to bot.py, the word games won't work.")
            _words = set()
        c = Counter()
        for w in _words:
            seen = set()
            for n in (2, 3):
                for i in range(len(w) - n + 1):
                    seen.add(w[i:i + n])
            c.update(seen)
        _pool = c
    return _words


def pick_letters(min_count: int, sizes=(2, 3), avoid=()) -> str:
    words()
    options = [s for s, n in _pool.items() if n >= min_count and len(s) in sizes and s not in avoid]
    if not options:
        options = [s for s, n in _pool.most_common(200)]
    return random.choice(options)


def example(letters: str, used: set) -> str:
    hits = [w for w in words() if letters in w and w not in used and 4 <= len(w) <= 10]
    return random.choice(hits) if hits else ""


def clean(text: str) -> str:
    text = text.strip().lower()
    text = re.sub(r"^[^a-z]+|[^a-z]+$", "", text)
    return text if re.fullmatch(r"[a-z]{2,40}", text) else ""


def active(channel_id: int) -> bool:
    g = games.get(channel_id)
    return bool(g and not g.over)


async def react(msg, emoji):
    try:
        await msg.add_reaction(emoji)
    except discord.HTTPException:
        pass


def card(title, lines, extra=None, thumb=None, footer=None):
    desc = "\n".join(f"{k}; {v}" if k else v for k, v in lines)
    if extra:
        desc += "\n\n" + extra
    return ui.panel(title, desc, thumb=thumb, footer=footer)


def hearts(n):
    return "❤️" * n + "🖤" * (LIVES - n)


BT_RULES = (
    "how; when it's your turn, type **one word** that contains the letters shown\n"
    "example; letters **ing** → `singing`, `kingdom`, `fingers`\n"
    f"lives; you have {LIVES}. run out of time and you lose one\n"
    "rules; real english words only, and every word can only be used once per game\n"
    f"speed; you start with {BT_START}s, it gets shorter every lap (down to {BT_MIN}s)\n"
    "win; be the last one with lives left\n\n"
    "✅ = accepted // ❌ = not a word or missing the letters // 🔁 = already used"
)


class BlackTea:
    def __init__(self, channel, host):
        self.channel, self.host = channel, host
        self.players = [host]
        self.lives = {}
        self.used = set()
        self.over = False
        self.started = False
        self.lobby = None
        self.queue = asyncio.Queue()
        self.expect = None
        self.letters = None
        self.lobby_ends = time.time() + LOBBY_SECONDS
        self.stats = Counter()
        self.longest = ("", None)

    def lobby_body(self, note=None):
        lines = [("host", self.host.mention), ("starts", f"<t:{int(self.lobby_ends)}:R>"),
                 ("players", f"{len(self.players)} (need 2+)")]
        desc = "\n".join(f"{k}; {v}" for k, v in lines)
        if note:
            desc += "\n\n" + note
        desc += "\n\njoined; " + "\n".join(p.mention for p in self.players)[:1024]
        return desc

    def lobby_view(self, note=None):
        return ui.panel("☕ black tea lobby", self.lobby_body(note),
                        footer="press join to play // type words that contain the letters, don't run out of time")

    def feed(self, message):
        if self.expect and message.author.id == self.expect:
            self.queue.put_nowait(message)

    def alive(self):
        return [p for p in self.players if self.lives.get(p.id, 0) > 0]

    async def run(self):
        words()
        self.started = True
        random.shuffle(self.players)
        for p in self.players:
            self.lives[p.id] = LIVES
        order = ", ".join(p.mention for p in self.players)
        await self.channel.send(view=card("☕ black tea", [("players", order), ("lives", hearts(LIVES) + " each")],
                                          "first turn coming up..."))
        await asyncio.sleep(3)
        pos = 0
        n = len(self.players)
        while not self.over and len(self.alive()) > 1:
            while self.lives[self.players[pos % n].id] <= 0:
                pos += 1
            p = self.players[pos % n]
            lap = pos // n
            pos += 1
            seconds = max(BT_MIN, BT_START - lap)
            difficulty = 900 if lap < 2 else 450 if lap < 5 else 200
            self.letters = pick_letters(difficulty)
            ends = time.time() + seconds
            e = card("☕ black tea", [("", f"**{p.mention} it's your turn**"),
                                     ("letters", f"**`{self.letters.upper()}`**"),
                                     ("time", f"{seconds}s // <t:{int(ends) + 1}:R>"),
                                     ("lives", hearts(self.lives[p.id]))],
                     thumb=p.display_avatar.url, footer="type one word that contains those letters")
            await self.channel.send(view=ui.lead(e, p.mention), allowed_mentions=discord.AllowedMentions(users=[p]))
            self.queue = asyncio.Queue()
            self.expect = p.id
            ok = await self._answer(p, ends)
            self.expect = None
            if self.over:
                return
            if ok:
                continue
            self.lives[p.id] -= 1
            ex = example(self.letters, self.used)
            hint = ("", f"you could've said **{ex}**") if ex else ("", "")
            if self.lives[p.id] <= 0:
                await self.channel.send(view=card("☕ black tea", [("", f"⏰ {p.mention} ran out of time and **is out**"), hint]))
            else:
                await self.channel.send(view=card("☕ black tea", [("", f"⏰ {p.mention} ran out of time"),
                                                                  ("lives", hearts(self.lives[p.id])), hint]))
        await self.finish()

    async def _answer(self, p, ends) -> bool:
        while True:
            left = ends - time.time()
            if left <= 0:
                return False
            try:
                msg = await asyncio.wait_for(self.queue.get(), timeout=left)
            except asyncio.TimeoutError:
                return False
            if self.over:
                return True
            w = clean(msg.content)
            if not w:
                continue
            if self.letters not in w or w not in words():
                await react(msg, "❌")
                continue
            if w in self.used:
                await react(msg, "🔁")
                continue
            self.used.add(w)
            self.stats[p.id] += 1
            if len(w) > len(self.longest[0]):
                self.longest = (w, p)
            await react(msg, "✅")
            return True

    async def finish(self, note=None):
        if self.over and note is None:
            return
        self.over = True
        games.pop(self.channel.id, None)
        alive = self.alive()
        lines = []
        if note:
            lines.append(("", note))
        elif alive:
            lines.append(("winner", f"🏆 {alive[0].mention} with {hearts(self.lives[alive[0].id])}"))
        lines.append(("words played", str(len(self.used))))
        if self.longest[0]:
            lines.append(("longest word", f"**{self.longest[0]}** by {self.longest[1].mention}"))
        thumb = alive[0].display_avatar.url if alive and not note else None
        try:
            await self.channel.send(view=card("☕ black tea // game over", lines, thumb=thumb))
        except discord.HTTPException:
            pass


class LobbyView(discord.ui.LayoutView):
    def __init__(self, game):
        super().__init__(timeout=LOBBY_SECONDS + 30)
        self.game = game
        self.render()

    def render(self):
        self.clear_items()
        g = self.game
        join_btn = discord.ui.Button(label="join", style=discord.ButtonStyle.success, emoji="☕")
        join_btn.callback = self.btn_join
        leave_btn = discord.ui.Button(label="leave", style=discord.ButtonStyle.secondary)
        leave_btn.callback = self.btn_leave
        start_btn = discord.ui.Button(label="start now", style=discord.ButtonStyle.primary)
        start_btn.callback = self.btn_start
        rules_btn = discord.ui.Button(label="how to play", style=discord.ButtonStyle.secondary, emoji="❔")
        rules_btn.callback = self.btn_rules
        cancel_btn = discord.ui.Button(label="cancel", style=discord.ButtonStyle.danger)
        cancel_btn.callback = self.btn_cancel
        cont = g.lobby_view().children[0]
        parts = list(cont.children)
        parts.append(discord.ui.ActionRow(join_btn, leave_btn, start_btn, rules_btn, cancel_btn))
        self.add_item(ui.container(*parts, accent=cont.accent_colour))

    async def btn_join(self, interaction):
        g = self.game
        if g.started or g.over:
            return await interaction.response.send_message("this game already started.", ephemeral=True)
        if any(p.id == interaction.user.id for p in g.players):
            return await interaction.response.send_message("you're already in.", ephemeral=True)
        if len(g.players) >= 20:
            return await interaction.response.send_message("the game is full.", ephemeral=True)
        g.players.append(interaction.user)
        self.render()
        await interaction.response.edit_message(view=self)

    async def btn_leave(self, interaction):
        g = self.game
        p = next((p for p in g.players if p.id == interaction.user.id), None)
        if not p or g.started:
            return await interaction.response.send_message("you're not in this lobby.", ephemeral=True)
        if p.id == g.host.id:
            return await interaction.response.send_message("you're the host. press cancel to close the lobby.", ephemeral=True)
        g.players.remove(p)
        self.render()
        await interaction.response.edit_message(view=self)

    async def btn_start(self, interaction):
        g = self.game
        if interaction.user.id != g.host.id:
            return await interaction.response.send_message("only the host can start early.", ephemeral=True)
        if len(g.players) < 2:
            return await interaction.response.send_message("you need at least 2 players.", ephemeral=True)
        await interaction.response.edit_message(view=g.lobby_view("starting, good luck!"))
        self.stop()
        start_black(g)

    async def btn_rules(self, interaction):
        await interaction.response.send_message(view=card("how to play black tea", [("", BT_RULES)]), ephemeral=True)

    async def btn_cancel(self, interaction):
        g = self.game
        if interaction.user.id != g.host.id and not interaction.user.guild_permissions.manage_messages:
            return await interaction.response.send_message("only the host can cancel.", ephemeral=True)
        g.over = True
        games.pop(g.channel.id, None)
        self.stop()
        await interaction.response.edit_message(view=card("☕ black tea lobby", [("", "cancelled.")]))


def start_black(g):
    if g.started or g.over:
        return
    g.started = True
    asyncio.create_task(_safe(g.run(), g))


async def _safe(coro, g):
    try:
        await coro
    except Exception as e:
        import traceback
        traceback.print_exception(type(e), e, e.__traceback__)
        g.over = True
        games.pop(g.channel.id, None)


async def black_lobby_timer(g):
    await asyncio.sleep(LOBBY_SECONDS)
    if g.started or g.over:
        return
    if len(g.players) < 2:
        g.over = True
        games.pop(g.channel.id, None)
        try:
            await g.lobby.edit(view=card("☕ black tea lobby", [("", "not enough players joined, so the game was cancelled.")]))
        except discord.HTTPException:
            pass
        return
    try:
        await g.lobby.edit(view=g.lobby_view("starting, good luck!"))
    except discord.HTTPException:
        pass
    start_black(g)


class GreenTea:
    def __init__(self, channel, host):
        self.channel, self.host = channel, host
        self.over = False
        self.open = False
        self.letters = None
        self.used = set()
        self.points = Counter()
        self.round_points = Counter()
        self.best = ("", None)
        self.round_best = ("", None)

    def feed(self, message):
        if not self.open or message.author.bot:
            return
        w = clean(message.content)
        if not w:
            return
        if self.letters not in w or w not in words():
            return asyncio.create_task(react(message, "❌"))
        if w in self.used:
            return asyncio.create_task(react(message, "🔁"))
        self.used.add(w)
        pts = 2 if len(w) >= 8 else 1
        self.points[message.author.id] += pts
        self.round_points[message.author.id] += pts
        if len(w) > len(self.round_best[0]):
            self.round_best = (w, message.author)
        if len(w) > len(self.best[0]):
            self.best = (w, message.author)
        asyncio.create_task(react(message, "✅" if pts == 1 else "🌟"))

    async def run(self):
        words()
        await self.channel.send(view=card("🍵 green tea", [
            ("how", "type as many words as you can that contain the letters shown"),
            ("points", "1 per word // 🌟 2 for words with 8+ letters"),
            ("rounds", f"{GT_ROUNDS} rounds of {GT_SECONDS}s"),
            ("who", "everyone in this channel, no need to join"),
        ], "**first round starts in 10 seconds...**"))
        await asyncio.sleep(10)
        picked = set()
        for r in range(1, GT_ROUNDS + 1):
            if self.over:
                return
            self.letters = pick_letters(350, sizes=(3,), avoid=picked)
            picked.add(self.letters)
            self.round_points.clear()
            self.round_best = ("", None)
            ends = time.time() + GT_SECONDS
            await self.channel.send(view=card(f"🍵 green tea // round {r} of {GT_ROUNDS}", [
                ("letters", f"**`{self.letters.upper()}`**"),
                ("time", f"{GT_SECONDS}s // ends <t:{int(ends) + 1}:R>"),
            ], "go! type words containing those letters"))
            self.open = True
            await asyncio.sleep(GT_SECONDS)
            self.open = False
            if self.over:
                return
            top = self.round_points.most_common(5)
            lines = [("", " // ".join(f"<@{u}> +{p}" for u, p in top) if top else "nobody scored this round")]
            if self.round_best[0]:
                lines.append(("best word", f"**{self.round_best[0]}** by {self.round_best[1].mention}"))
            else:
                ex = example(self.letters, self.used)
                if ex:
                    lines.append(("you could've said", f"**{ex}**"))
            await self.channel.send(view=card(f"🍵 round {r} done // `{self.letters}`", lines))
            await asyncio.sleep(4)
        await self.finish()

    async def finish(self, note=None):
        if self.over and note is None:
            return
        self.over = True
        self.open = False
        games.pop(self.channel.id, None)
        top = self.points.most_common(10)
        lines = []
        if note:
            lines.append(("", note))
        if top:
            medals = ["🥇", "🥈", "🥉"]
            board = "\n".join(f"{medals[i] if i < 3 else f'`{i + 1}.`'} <@{u}> // **{p}** pts" for i, (u, p) in enumerate(top))
            lines.append(("", board))
        else:
            lines.append(("", "nobody scored."))
        lines.append(("words played", str(len(self.used))))
        if self.best[0]:
            lines.append(("longest word", f"**{self.best[0]}** by {self.best[1].mention}"))
        try:
            await self.channel.send(view=card("🍵 green tea // game over", lines))
        except discord.HTTPException:
            pass


class Tea(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        self.bot = bot_module.bot

    async def cog_check(self, ctx):
        import extras
        return extras.check_games(ctx)

    @commands.Cog.listener("on_message")
    async def tea_listen(self, message):
        if message.author.bot or message.guild is None:
            return
        g = games.get(message.channel.id)
        if g and not g.over and not message.content.startswith(m.PREFIX):
            g.feed(message)

    async def _busy(self, ctx):
        g = games.get(ctx.channel.id)
        if g and not g.over:
            await m.err(ctx, "there's already a tea game running in this channel. `" + m.PREFIX + "teastop` ends it.", title="tea")
            return True
        import uno
        u = uno.games.get(ctx.channel.id)
        if u and not u.over:
            await m.err(ctx, "there's an uno game in this channel. finish that first.", title="tea")
            return True
        return False

    @commands.command(name="blacktea", aliases=["bt"])
    @commands.guild_only()
    async def blacktea_cmd(self, ctx):
        if await self._busy(ctx):
            return
        if not words():
            return await m.err(ctx, "the word list (words.txt) is missing next to bot.py.", title="black tea")
        g = BlackTea(ctx.channel, ctx.author)
        games[ctx.channel.id] = g
        g.lobby = await ctx.send(view=LobbyView(g))
        asyncio.create_task(black_lobby_timer(g))

    @commands.command(name="greentea", aliases=["gt"])
    @commands.guild_only()
    async def greentea_cmd(self, ctx):
        if await self._busy(ctx):
            return
        if not words():
            return await m.err(ctx, "the word list (words.txt) is missing next to bot.py.", title="green tea")
        g = GreenTea(ctx.channel, ctx.author)
        games[ctx.channel.id] = g
        asyncio.create_task(_safe(g.run(), g))

    @commands.command(name="teastop", aliases=["stoptea", "endtea"])
    @commands.guild_only()
    async def teastop_cmd(self, ctx):
        g = games.get(ctx.channel.id)
        if not g or g.over:
            return await m.err(ctx, "there's no tea game in this channel.", title="tea")
        if ctx.author.id != g.host.id and not ctx.author.guild_permissions.manage_messages and not m.owners.is_helper(ctx.author):
            return await m.err(ctx, "only the person who started it, or staff, can stop it.", title="tea")
        if isinstance(g, BlackTea) and not g.started:
            g.over = True
            games.pop(ctx.channel.id, None)
            try:
                await g.lobby.edit(view=card("☕ black tea lobby", [("", "cancelled.")]))
            except discord.HTTPException:
                pass
            return await m.ok(ctx, "lobby cancelled.", title="tea")
        await g.finish(f"stopped by {ctx.author.mention}")
        if isinstance(g, BlackTea):
            g.queue.put_nowait(ctx.message)
