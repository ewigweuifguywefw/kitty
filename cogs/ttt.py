import functools
import random
import time

import discord
from discord.ext import commands

import ui

m = None

X, O = "❌", "⭕"
LINES = [(0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6), (1, 4, 7), (2, 5, 8), (0, 4, 8), (2, 4, 6)]
MOVE_SECONDS = 60
_open = {}
_pinged = {}


def winner(board):
    for a, b, c in LINES:
        if board[a] and board[a] == board[b] == board[c]:
            return board[a], (a, b, c)
    if all(board):
        return "draw", ()
    return None, ()


def bot_move(board, me, them, mistakes=0.2):
    free = [i for i in range(9) if not board[i]]
    for mark in (me, them):
        for i in free:
            b = board[:]
            b[i] = mark
            if winner(b)[0] == mark:
                return i
    if random.random() < mistakes:
        return random.choice(free)

    scores = {i: _score(tuple(board[:i]) + (me,) + tuple(board[i + 1:]), them, me) for i in free}
    best = max(scores.values())
    return random.choice([i for i, v in scores.items() if v == best])


@functools.lru_cache(maxsize=None)
def _score(board, turn, me):
    w, _ = winner(list(board))
    if w == me:
        return 1
    if w == "draw":
        return 0
    if w:
        return -1
    other = X if turn == O else O
    vals = [_score(board[:i] + (turn,) + board[i + 1:], other, me) for i in range(9) if not board[i]]
    return max(vals) if turn == me else min(vals)


def record(uid, result):
    s = m.store.data.setdefault("ttt", {}).setdefault(str(uid), [0, 0, 0])
    s[{"win": 0, "loss": 1, "draw": 2}[result]] += 1


def record_text(uid):
    w, l, d = m.store.data.get("ttt", {}).get(str(uid), [0, 0, 0])
    return f"{w}w {l}l {d}d"


def card(lines, title="tic tac toe", thumb=None, footer=None):
    return ui.panel(title, "\n".join(f"{k}; {v}" if k else v for k, v in lines), thumb=thumb, footer=footer)


class Square(discord.ui.Button):
    def __init__(self, i):
        super().__init__(label="​", style=discord.ButtonStyle.secondary)
        self.i = i
        self.game = None

    async def callback(self, interaction):
        await self.game.press(interaction, self.i)


class Board(discord.ui.LayoutView):
    def __init__(self, p1, p2, bot_user=None):
        super().__init__(timeout=MOVE_SECONDS)
        self.players = [p1, p2]
        self.marks = {p1.id: X, p2.id: O}
        self.bot_id = bot_user.id if bot_user else None
        self.board = [None] * 9
        self.turn = 0
        self.message = None
        self.last = None
        self.done = False
        self.result = None
        self.squares = []
        for i in range(9):
            sq = Square(i)
            sq.game = self
            self.squares.append(sq)
        self.quit_btn = discord.ui.Button(label="give up", style=discord.ButtonStyle.danger)
        self.quit_btn.callback = self.on_quit
        self.render()

    @property
    def current(self):
        return self.players[self.turn]

    def content_parts(self, result=None):
        p1, p2 = self.players
        lines = [("", f"{X} {p1.mention}  vs  {O} {p2.mention}")]
        if result:
            lines.append(("", ""))
            lines.append(("", result))
        else:
            lines.append(("turn", f"{self.marks[self.current.id]} {self.current.mention}"))
            if self.last:
                lines.append(("last move", self.last))
        cont = card(lines, footer=None if result else f"press a square // {MOVE_SECONDS}s per move").children[0]
        return list(cont.children)

    def render(self, result=None):
        if result is not None:
            self.result = result
        self.clear_items()
        parts = self.content_parts(self.result)
        for r in range(3):
            parts.append(discord.ui.ActionRow(*self.squares[r * 3:r * 3 + 3]))
        parts.append(discord.ui.ActionRow(self.quit_btn))
        self.add_item(ui.container(*parts))

    def paint(self, line=()):
        for item in self.squares:
            mark = self.board[item.i]
            item.emoji = mark
            item.label = None if mark else "​"
            item.disabled = bool(mark) or self.done
            if item.i in line:
                item.style = discord.ButtonStyle.success
            elif mark == X:
                item.style = discord.ButtonStyle.danger
            elif mark == O:
                item.style = discord.ButtonStyle.primary
            else:
                item.style = discord.ButtonStyle.secondary

    def place(self, i, who):
        self.board[i] = self.marks[who.id]
        spot = ["top left", "top", "top right", "left", "middle", "right", "bottom left", "bottom", "bottom right"][i]
        self.last = f"{who.mention} took the {spot}"
        self.turn ^= 1

    async def press(self, interaction, i):
        if self.done:
            return await interaction.response.send_message("this game is over.", ephemeral=True)
        if interaction.user.id not in self.marks:
            return await interaction.response.send_message("you're not in this game. start your own with `" + m.PREFIX + "ttt`.", ephemeral=True)
        if interaction.user.id != self.current.id:
            return await interaction.response.send_message("it's not your turn.", ephemeral=True)
        if self.board[i]:
            return await interaction.response.send_message("that square is taken.", ephemeral=True)
        self.place(i, interaction.user)
        if await self.check(interaction):
            return
        if self.bot_id and self.current.id == self.bot_id:
            me = self.marks[self.bot_id]
            them = X if me == O else O
            self.place(bot_move(self.board, me, them), self.current)
            if await self.check(interaction):
                return
        self.paint()
        self.render()
        await interaction.response.edit_message(view=self)

    async def check(self, interaction=None) -> bool:
        w, line = winner(self.board)
        if not w:
            return False
        self.done = True
        self.stop()
        p1, p2 = self.players
        if w == "draw":
            text = "🤝 **it's a draw**"
            for p in self.players:
                if p.id != self.bot_id:
                    record(p.id, "draw")
        else:
            win = p1 if self.marks[p1.id] == w else p2
            lose = p2 if win is p1 else p1
            text = f"🏆 **{win.mention} wins**"
            if win.id != self.bot_id:
                record(win.id, "win")
            if lose.id != self.bot_id:
                record(lose.id, "loss")
        m.store.save()
        await self.end(interaction, text, line)
        return True

    async def end(self, interaction, text, line=()):
        self.done = True
        self.stop()
        self.paint(line)
        humans = [p for p in self.players if p.id != self.bot_id]
        text += "\n\nrecord; " + " // ".join(f"{p.mention} {record_text(p.id)}" for p in humans)
        self.render(text)
        view = EndView(self)
        if interaction is not None and not interaction.response.is_done():
            await interaction.response.edit_message(view=view)
        elif self.message:
            try:
                await self.message.edit(view=view)
            except discord.HTTPException:
                pass

    async def on_quit(self, interaction):
        if interaction.user.id not in self.marks or self.done:
            return await interaction.response.send_message("you're not in this game.", ephemeral=True)
        loser = next(p for p in self.players if p.id == interaction.user.id)
        win = next(p for p in self.players if p.id != loser.id)
        if win.id != self.bot_id:
            record(win.id, "win")
        record(loser.id, "loss")
        m.store.save()
        await self.end(interaction, f"🏳️ {loser.mention} gave up // **{win.mention} wins**")

    async def on_timeout(self):
        if self.done:
            return
        loser = self.current
        win = next(p for p in self.players if p.id != loser.id)
        if win.id != self.bot_id:
            record(win.id, "win")
        if loser.id != self.bot_id:
            record(loser.id, "loss")
        m.store.save()
        await self.end(None, f"⏰ {loser.mention} took too long // **{win.mention} wins**")


class EndView(discord.ui.LayoutView):
    def __init__(self, game: Board):
        super().__init__(timeout=120)
        self.game = game
        self.render()

    def render(self):
        self.clear_items()
        parts = self.game.content_parts(self.game.result)
        for r in range(3):
            parts.append(discord.ui.ActionRow(*self.game.squares[r * 3:r * 3 + 3]))
        b = discord.ui.Button(label="rematch", emoji="🔁", style=discord.ButtonStyle.primary)
        b.callback = self.on_rematch
        parts.append(discord.ui.ActionRow(b))
        self.add_item(ui.container(*parts))

    async def on_rematch(self, interaction):
        g = self.game
        if interaction.user.id not in g.marks:
            return await interaction.response.send_message("only the players can start a rematch.", ephemeral=True)
        p1, p2 = g.players
        bot_user = interaction.client.user if g.bot_id else None
        await interaction.response.edit_message(view=None)
        new = Board(p2, p1, bot_user)
        if bot_user and new.current.id == g.bot_id:
            me = new.marks[g.bot_id]
            new.place(bot_move(new.board, me, X if me == O else O), new.current)
        new.paint()
        new.render()
        new.message = await interaction.channel.send(view=new)
        self.stop()


class Challenge(discord.ui.LayoutView):
    def __init__(self, host, target=None):
        super().__init__(timeout=60)
        self.host, self.target = host, target
        self.message = None
        self.taken = False
        self.render()

    def render(self):
        self.clear_items()
        if self.target:
            lines = [("", f"{self.host.mention} challenged {self.target.mention} to tic tac toe"),
                     ("", f"{self.target.mention}, press **accept** to play")]
        else:
            lines = [("", f"{self.host.mention} wants to play tic tac toe"),
                     ("", "anyone can press **accept**, or play against the bot")]
        cont = card(lines, footer="expires in 60s").children[0]
        parts = list(cont.children)
        accept_btn = discord.ui.Button(label="accept", emoji="✅", style=discord.ButtonStyle.success)
        accept_btn.callback = self.btn_accept
        buttons = [accept_btn]
        if self.target is None:
            bot_btn = discord.ui.Button(label="play the bot", emoji="🤖", style=discord.ButtonStyle.secondary)
            bot_btn.callback = self.btn_bot
            buttons.append(bot_btn)
        decline_btn = discord.ui.Button(label="decline", style=discord.ButtonStyle.danger)
        decline_btn.callback = self.btn_decline
        buttons.append(decline_btn)
        parts.append(discord.ui.ActionRow(*buttons))
        self.add_item(ui.container(*parts, accent=cont.accent_colour))

    async def _start(self, interaction, opponent, bot_user=None):
        self.taken = True
        self.stop()
        g = Board(self.host, opponent, bot_user)
        g.paint()
        await interaction.response.edit_message(view=g)
        g.message = interaction.message

    async def btn_accept(self, interaction):
        u = interaction.user
        if u.id == self.host.id:
            return await interaction.response.send_message("you can't play yourself. press **play the bot** instead.", ephemeral=True)
        if self.target and u.id != self.target.id:
            return await interaction.response.send_message("this challenge isn't for you.", ephemeral=True)
        await self._start(interaction, u)

    async def btn_bot(self, interaction):
        if interaction.user.id != self.host.id:
            return await interaction.response.send_message("only the person who started it can pick the bot.", ephemeral=True)
        await self._start(interaction, interaction.guild.me, interaction.client.user)

    async def btn_decline(self, interaction):
        u = interaction.user
        if u.id not in (self.host.id, getattr(self.target, "id", None)):
            return await interaction.response.send_message("this challenge isn't for you.", ephemeral=True)
        self.taken = True
        self.stop()
        word = "cancelled" if u.id == self.host.id else "declined"
        await interaction.response.edit_message(view=card([("", f"challenge {word} by {u.mention}")]))

    async def on_timeout(self):
        if self.taken or not self.message:
            return
        try:
            await self.message.edit(view=card([("", "nobody accepted in time.")]))
        except discord.HTTPException:
            pass


class TicTacToe(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        self.bot = bot_module.bot

    async def cog_check(self, ctx):
        import extras
        return extras.check_games(ctx)

    @commands.command(name="ttt", aliases=["tictactoe", "xo"])
    @commands.guild_only()
    @commands.cooldown(1, 15, commands.BucketType.user)
    async def ttt_cmd(self, ctx, opponent: discord.Member = None):
        old = _open.get(ctx.author.id)
        if old and not old.is_finished():
            return await m.err(ctx, "you already have a challenge waiting. wait for it to be accepted or expire.", title="tic tac toe")
        if opponent is not None and opponent.id != self.bot.user.id:
            last = _pinged.get((ctx.author.id, opponent.id), 0)
            if time.time() - last < 120:
                left = int(120 - (time.time() - last))
                return await m.err(ctx, f"you just challenged {opponent.mention}. try again in {left}s.", title="tic tac toe")
        if opponent is not None:
            if opponent.id == ctx.author.id:
                return await m.err(ctx, f"you can't play yourself. use `{m.PREFIX}ttt` and press **play the bot**.", title="tic tac toe")
            if opponent.id == self.bot.user.id:
                g = Board(ctx.author, ctx.guild.me, self.bot.user)
                g.paint()
                g.message = await ctx.send(view=g)
                return
            if opponent.bot:
                return await m.err(ctx, "other bots can't play.", title="tic tac toe")
        view = Challenge(ctx.author, opponent)
        _open[ctx.author.id] = view
        if opponent is not None:
            _pinged[(ctx.author.id, opponent.id)] = time.time()
        if opponent is not None:
            ui.lead(view, opponent.mention)
        view.message = await ctx.send(view=view,
                                      allowed_mentions=discord.AllowedMentions(users=[opponent] if opponent else []))

    @commands.command(name="tttstats", aliases=["tttrecord"])
    @commands.guild_only()
    async def tttstats_cmd(self, ctx, member: discord.Member = None):
        member = member or ctx.author
        w, l, d = m.store.data.get("ttt", {}).get(str(member.id), [0, 0, 0])
        total = w + l + d
        rate = f"{w / total * 100:.0f}%" if total else "—"
        e = card([("player", member.mention), ("wins", str(w)), ("losses", str(l)), ("draws", str(d)), ("win rate", rate)],
                 title="tic tac toe record", thumb=member.display_avatar.url)
        await m.safe_send(ctx, view=e)
