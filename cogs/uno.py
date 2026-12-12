import asyncio
import random
import time

import discord
from discord.ext import commands

import uno_cards
import ui

m = None

LOBBY_SECONDS = 30
TURN_SECONDS = 60
MAX_PLAYERS = 10
START_CARDS = 7

COLORS = {"r": ("🟥", "red"), "y": ("🟨", "yellow"), "g": ("🟩", "green"), "b": ("🟦", "blue"), "w": ("⬛", "wild")}
VALUE_NAME = {"skip": "skip", "rev": "reverse", "+2": "+2", "wild": "wild", "+4": "wild +4"}

games = {}

RULES = (
    "goal; be the first to get rid of all your cards\n"
    "your turn; press **play / see cards**, then pick a card from the menu\n"
    "matching; play a card with the same **color** or the same **number / symbol**. wilds go on anything\n"
    "can't play; press **draw**. if the new card fits you can play it, otherwise your turn passes\n\n"
    "skip; next player misses a turn\n"
    "reverse; turn order flips (with 2 players it's a skip)\n"
    "+2; next player draws 2 and misses a turn\n"
    "wild; you pick the new color\n"
    "wild +4; you pick the color, next player draws 4 and misses a turn\n\n"
    f"timer; {TURN_SECONDS}s per turn. run out and you draw 1 and get skipped, twice in a row and you're out"
)


def rules_view():
    return ui.panel("how to play uno", RULES)


def short(card) -> str:
    c, v = card
    return f"{COLORS[c][0]} {VALUE_NAME.get(v, v)}"


def card_label(card) -> str:
    c, v = card
    if c == "w":
        return f"{COLORS['w'][0]} {VALUE_NAME[v]}"
    return f"{COLORS[c][0]} {COLORS[c][1]} {VALUE_NAME.get(v, v)}"


def new_deck() -> list:
    deck = []
    for c in "rygb":
        deck.append((c, "0"))
        for v in [str(n) for n in range(1, 10)] + ["skip", "rev", "+2"]:
            deck += [(c, v), (c, v)]
    deck += [("w", "wild")] * 4 + [("w", "+4")] * 4
    random.shuffle(deck)
    return deck


def sort_key(card):
    order = {"r": 0, "y": 1, "g": 2, "b": 3, "w": 4}
    vals = [str(n) for n in range(10)] + ["skip", "rev", "+2", "wild", "+4"]
    return order[card[0]], vals.index(card[1])


class Game:
    def __init__(self, channel, host):
        self.channel = channel
        self.host = host
        self.players = [host]
        self.hands = {}
        self.deck = []
        self.discard = []
        self.color = None
        self.turn = 0
        self.direction = 1
        self.drawn = None
        self.started = False
        self.over = False
        self.board = None
        self.lobby = None
        self.lock = asyncio.Lock()
        self.log = []
        self.turn_id = 0
        self.timer = None
        self.strikes = {}
        self.lobby_ends = time.time() + LOBBY_SECONDS

    @property
    def top(self):
        return self.discard[-1]

    @property
    def current(self):
        return self.players[self.turn]

    def player(self, uid):
        return next((p for p in self.players if p.id == uid), None)

    def say(self, text):
        self.log.append(text)
        self.log = self.log[-4:]

    def match_text(self) -> str:
        col = f"**{COLORS[self.color][0]} {COLORS[self.color][1]}**"
        c, v = self.top
        if c == "w":
            return f"{col} or play a wild"
        thing = f"a **{v}**" if v.isdigit() else f"a **{VALUE_NAME[v]}**"
        return f"{col} or {thing}, or play a wild"

    def playable(self, card) -> bool:
        c, v = card
        return c == "w" or c == self.color or v == self.top[1]

    def options(self, uid) -> list:
        if not self.started or self.over or self.current.id != uid:
            return []
        if self.drawn is not None:
            return [self.drawn] if self.drawn in self.hands[uid] and self.playable(self.drawn) else []
        return [c for c in self.hands[uid] if self.playable(c)]

    def take(self, uid, k) -> list:
        got = []
        for _ in range(k):
            if not self.deck:
                keep = self.discard[-1]
                self.deck = self.discard[:-1]
                random.shuffle(self.deck)
                self.discard = [keep]
                if not self.deck:
                    break
            got.append(self.deck.pop())
        self.hands[uid].extend(got)
        return got

    def step(self, n=1):
        self.turn = (self.turn + self.direction * n) % len(self.players)

    def next_player(self):
        return self.players[(self.turn + self.direction) % len(self.players)]

    def deal(self):
        self.deck = new_deck()
        random.shuffle(self.players)
        for p in self.players:
            self.hands[p.id] = []
            self.take(p.id, START_CARDS)
        first = self.deck.pop()
        while not first[1].isdigit():
            self.deck.insert(0, first)
            first = self.deck.pop()
        self.discard = [first]
        self.color = first[0]
        self.started = True
        self.say(f"game started with {short(first)}")

    def play(self, p, card, color=None):
        self.hands[p.id].remove(card)
        self.discard.append(card)
        self.color = color or card[0]
        self.drawn = None
        self.strikes.pop(p.id, None)
        c, v = card
        text = f"{p.mention} played {short(card)}"
        if c == "w":
            text += f" → {COLORS[self.color][0]} {COLORS[self.color][1]}"
        if not self.hands[p.id]:
            self.say(text)
            return p
        if len(self.hands[p.id]) == 1:
            text += " // uno!"
        if v == "skip":
            text += f" // {self.next_player().mention} is skipped"
            self.step(2)
        elif v == "rev":
            if len(self.players) == 2:
                text += f" // {self.next_player().mention} is skipped"
                self.step(2)
            else:
                self.direction *= -1
                text += " // direction reversed"
                self.step(1)
        elif v in ("+2", "+4"):
            victim = self.next_player()
            k = 2 if v == "+2" else 4
            self.take(victim.id, k)
            text += f" // {victim.mention} draws {k} and is skipped"
            self.step(2)
        else:
            self.step(1)
        self.say(text)
        return None

    def draw(self, p):
        got = self.take(p.id, 1)
        self.strikes.pop(p.id, None)
        if not got:
            self.say(f"{p.mention} couldn't draw (deck empty) and passed")
            self.step(1)
            return None
        card = got[0]
        if self.playable(card):
            self.drawn = card
            self.say(f"{p.mention} drew a card")
        else:
            self.say(f"{p.mention} drew a card and passed")
            self.step(1)
        return card

    def pass_turn(self, p):
        self.drawn = None
        self.say(f"{p.mention} passed")
        self.step(1)

    def remove(self, p, why):
        i = self.players.index(p)
        self.deck = self.hands.pop(p.id, []) + self.deck
        self.players.pop(i)
        self.say(f"{p.mention} {why}")
        if len(self.players) < 2:
            return self.players[0] if self.players else None
        if i < self.turn:
            self.turn -= 1
        elif i == self.turn:
            self.drawn = None
            if self.direction == -1:
                self.turn -= 1
        self.turn %= len(self.players)
        return None

    def board_body(self):
        arrow = "↻ clockwise" if self.direction == 1 else "↺ counter-clockwise"
        last = self.log[-1] if self.log else "game started"
        nxt = self.next_player()
        lines = [("match", self.match_text()),
                 ("turn", f"{self.current.mention} ({len(self.hands[self.current.id])} cards)"),
                 ("up next", nxt.mention),
                 ("direction", arrow)]
        desc = f"**{last}**\n\n" + "\n".join(f"{k}; {v}" for k, v in lines)
        order = []
        for i, p in enumerate(self.players):
            n = len(self.hands[p.id])
            mark = "▸ " if i == self.turn else "　"
            warn = " ⚠️ **uno**" if n == 1 else ""
            order.append(f"{mark}{p.mention} // {n} card{'' if n == 1 else 's'}{warn}")
        desc += "\n\nplayers; " + "\n".join(order)
        return desc

    def board_footer(self):
        return f"press play / see cards to take your turn // {TURN_SECONDS}s per turn // {len(self.deck)} cards in the deck"

    def board_file(self):
        try:
            f = uno_cards.table_file(self.top, len(self.deck))
        except Exception as ex:
            print(f"UNO picture failed: {ex}")
            f = None
        return f

    def lobby_body(self, note=None):
        names = "\n".join(f"`{i}.` {p.mention}" for i, p in enumerate(self.players, 1))
        desc = (f"host; {self.host.mention}\nstarts; <t:{int(self.lobby_ends)}:R>\n"
                f"players; {len(self.players)} / {MAX_PLAYERS} (need 2+)")
        if note:
            desc += f"\n\n{note}"
        desc += "\n\njoined; " + names
        return desc

    def lobby_view(self, note=None):
        return ui.panel("uno lobby", self.lobby_body(note), footer="press join to play // the host can start early")

    async def post_board(self):
        old, self.board = self.board, None
        if old:
            try:
                await old.delete()
            except discord.HTTPException:
                pass
        try:
            f = self.board_file()
            kwargs = {"content": f"{self.current.mention} it's your turn", "view": BoardView(self, bool(f)),
                      "allowed_mentions": discord.AllowedMentions(users=[self.current])}
            if f:
                kwargs["file"] = f
            self.board = await self.channel.send(**kwargs)
        except discord.HTTPException as e:
            print(f"UNO board failed: {e}")
        self.start_timer()

    def start_timer(self):
        if self.timer:
            self.timer.cancel()
        self.turn_id += 1
        self.timer = asyncio.create_task(self._turn_timer(self.turn_id))

    async def _turn_timer(self, tid):
        try:
            await asyncio.sleep(TURN_SECONDS)
        except asyncio.CancelledError:
            return
        async with self.lock:
            if self.over or tid != self.turn_id:
                return
            p = self.current
            self.strikes[p.id] = self.strikes.get(p.id, 0) + 1
            if self.strikes[p.id] >= 2:
                winner = self.remove(p, "was removed for not playing")
                if len(self.players) < 2:
                    return await self.finish(winner, "everyone else left")
            else:
                self.drawn = None
                self.take(p.id, 1)
                self.say(f"{p.mention} ran out of time, drew 1 and was skipped")
                self.step(1)
        await self.post_board()

    async def finish(self, winner, how=None):
        self.over = True
        if self.timer:
            self.timer.cancel()
        games.pop(self.channel.id, None)
        if self.board:
            try:
                await self.board.edit(view=None)
            except discord.HTTPException:
                pass
        if winner is None:
            e = ui.panel("uno", how or "game ended.")
        else:
            lines = [("winner", winner.mention)]
            if how:
                lines.append(("how", how))
            left = [f"{p.mention} // {len(self.hands.get(p.id, []))} cards" for p in self.players if p.id != winner.id]
            desc = "\n".join(f"{k}; {v}" for k, v in lines)
            if left:
                desc += "\n\ncards left; " + "\n".join(left)
            e = ui.panel("uno // game over", desc, thumb=winner.display_avatar.url)
        try:
            await self.channel.send(view=e)
        except discord.HTTPException:
            pass


class LobbyView(discord.ui.LayoutView):
    def __init__(self, game):
        super().__init__(timeout=LOBBY_SECONDS + 30)
        self.game = game
        self.render()

    def render(self, note=None):
        self.clear_items()
        cont = self.game.lobby_view(note).children[0]
        parts = list(cont.children)
        join_btn = discord.ui.Button(label="join", style=discord.ButtonStyle.success, emoji="🃏")
        join_btn.callback = self.btn_join
        leave_btn = discord.ui.Button(label="leave", style=discord.ButtonStyle.secondary)
        leave_btn.callback = self.btn_leave
        start_btn = discord.ui.Button(label="start now", style=discord.ButtonStyle.primary)
        start_btn.callback = self.btn_start
        rules_btn = discord.ui.Button(label="how to play", style=discord.ButtonStyle.secondary, emoji="❔")
        rules_btn.callback = self.btn_rules
        cancel_btn = discord.ui.Button(label="cancel", style=discord.ButtonStyle.danger)
        cancel_btn.callback = self.btn_cancel
        parts.append(discord.ui.ActionRow(join_btn, leave_btn, start_btn, rules_btn, cancel_btn))
        self.add_item(ui.container(*parts, accent=cont.accent_colour))

    async def _refresh(self, interaction, note=None):
        self.render(note)
        await interaction.response.edit_message(view=self)

    async def btn_join(self, interaction):
        g = self.game
        if g.started or g.over:
            return await interaction.response.send_message("this game already started.", ephemeral=True)
        if g.player(interaction.user.id):
            return await interaction.response.send_message("you're already in.", ephemeral=True)
        if len(g.players) >= MAX_PLAYERS:
            return await interaction.response.send_message("the game is full.", ephemeral=True)
        g.players.append(interaction.user)
        await self._refresh(interaction)

    async def btn_leave(self, interaction):
        g = self.game
        p = g.player(interaction.user.id)
        if not p or g.started:
            return await interaction.response.send_message("you're not in this lobby.", ephemeral=True)
        if p.id == g.host.id:
            return await interaction.response.send_message("you're the host. press cancel to close the lobby.", ephemeral=True)
        g.players.remove(p)
        await self._refresh(interaction)

    async def btn_start(self, interaction):
        g = self.game
        if interaction.user.id != g.host.id:
            return await interaction.response.send_message("only the host can start early.", ephemeral=True)
        if len(g.players) < 2:
            return await interaction.response.send_message("you need at least 2 players.", ephemeral=True)
        await interaction.response.defer()
        await begin(g)

    async def btn_rules(self, interaction):
        await interaction.response.send_message(view=rules_view(), ephemeral=True)

    async def btn_cancel(self, interaction):
        g = self.game
        if interaction.user.id != g.host.id and not interaction.user.guild_permissions.manage_messages:
            return await interaction.response.send_message("only the host can cancel.", ephemeral=True)
        g.over = True
        games.pop(g.channel.id, None)
        self.stop()
        await interaction.response.edit_message(view=ui.panel("uno lobby", "cancelled by the host."))


async def begin(g: Game):
    async with g.lock:
        if g.started or g.over:
            return
        g.deal()
    if g.lobby:
        try:
            await g.lobby.edit(view=g.lobby_view("game started, good luck!"))
        except discord.HTTPException:
            pass
    await g.post_board()


async def lobby_countdown(g: Game):
    await asyncio.sleep(LOBBY_SECONDS)
    if g.started or g.over:
        return
    if len(g.players) < 2:
        g.over = True
        games.pop(g.channel.id, None)
        if g.lobby:
            try:
                await g.lobby.edit(view=ui.panel("uno lobby", "not enough players joined, so the game was cancelled."))
            except discord.HTTPException:
                pass
        return
    await begin(g)


class BoardView(discord.ui.LayoutView):
    def __init__(self, game, has_image=False):
        super().__init__(timeout=None)
        self.game = game
        self.has_image = has_image
        self.render()

    def render(self):
        self.clear_items()
        g = self.game
        head = ui.heading("uno")
        top = discord.ui.Section(discord.ui.TextDisplay(head), accessory=discord.ui.Thumbnail(g.current.display_avatar.url))
        parts = [top, ui.divider(), ui.text(g.board_body())]
        if self.has_image:
            parts.append(ui.gallery("attachment://uno_table.png"))
        hand_btn = discord.ui.Button(label="play / see cards", style=discord.ButtonStyle.success, emoji="🃏")
        hand_btn.callback = self.btn_hand
        rules_btn = discord.ui.Button(label="how to play", style=discord.ButtonStyle.secondary, emoji="❔")
        rules_btn.callback = self.btn_rules
        quit_btn = discord.ui.Button(label="leave game", style=discord.ButtonStyle.secondary)
        quit_btn.callback = self.btn_quit
        end_btn = discord.ui.Button(label="end", style=discord.ButtonStyle.danger)
        end_btn.callback = self.btn_end
        parts.append(discord.ui.ActionRow(hand_btn, rules_btn, quit_btn, end_btn))
        parts.append(discord.ui.TextDisplay("-# " + g.board_footer()))
        self.add_item(ui.container(*parts))

    async def btn_hand(self, interaction):
        g = self.game
        if g.over or not g.player(interaction.user.id):
            return await interaction.response.send_message("you're not in this game.", ephemeral=True)
        view = HandView(g, interaction.user.id)
        f = view.render()
        kwargs = {"view": view, "ephemeral": True}
        if f:
            kwargs["file"] = f
        await interaction.response.send_message(**kwargs)

    async def btn_rules(self, interaction):
        await interaction.response.send_message(view=rules_view(), ephemeral=True)

    async def btn_quit(self, interaction):
        g = self.game
        async with g.lock:
            p = g.player(interaction.user.id)
            if g.over or not p:
                return await interaction.response.send_message("you're not in this game.", ephemeral=True)
            await interaction.response.send_message("you left the game.", ephemeral=True)
            winner = g.remove(p, "left the game")
            done = len(g.players) < 2
        if done:
            return await g.finish(winner, "everyone else left")
        await g.post_board()

    async def btn_end(self, interaction):
        g = self.game
        if interaction.user.id != g.host.id and not interaction.user.guild_permissions.manage_messages:
            return await interaction.response.send_message("only the host or staff can end the game.", ephemeral=True)
        await interaction.response.send_message("game ended.", ephemeral=True)
        await g.finish(None, f"ended by {interaction.user.mention}.")


class HandView(discord.ui.LayoutView):
    def __init__(self, game, uid):
        super().__init__(timeout=180)
        self.game, self.uid = game, uid

    def render(self, note=None):
        g = self.game
        hand = sorted(g.hands.get(self.uid, []), key=sort_key)
        mine = g.started and not g.over and g.current.id == self.uid
        can = g.options(self.uid) if mine else []
        lines = []
        if note:
            lines.append(f"**{note}**\n")
        if g.over:
            lines.append("the game is over.")
        elif mine:
            lines.append("**it's your turn**")
            lines.append(f"match; {g.match_text()}")
            if g.drawn:
                lines.append(f"you drew; {short(g.drawn)} // play it or press pass")
            elif can:
                lines.append(f"you can play; **{len(can)}** card{'' if len(can) == 1 else 's'} // pick one from the menu")
            else:
                lines.append("you can play; nothing // press **draw**")
        else:
            lines.append(f"waiting for {g.current.mention}")
            lines.append(f"match; {g.match_text()}")
        if mine and can:
            lines.append(f"you can play; " + " · ".join(short(c) for c in sorted(set(can), key=sort_key))[:1024])
            rest = [c for c in hand if c not in can]
            if rest:
                lines.append("other cards; " + " · ".join(short(c) for c in rest)[:1024])
        else:
            lines.append("cards; " + (" · ".join(short(c) for c in hand)[:1024] or "none"))
        f = None
        try:
            f = uno_cards.hand_file(hand, playable=can if mine else None)
        except Exception as ex:
            print(f"UNO picture failed: {ex}")
        self.clear_items()
        parts = [discord.ui.TextDisplay(ui.heading(f"your hand // {len(hand)} card{'' if len(hand) == 1 else 's'}")),
                 ui.divider(), ui.text("\n".join(lines))]
        if f:
            parts.append(ui.gallery("attachment://uno_hand.png"))
        opts = g.options(self.uid)
        if opts:
            seen, choices = set(), []
            for c in sorted(opts, key=sort_key):
                key = f"{c[0]}:{c[1]}"
                if key in seen:
                    continue
                seen.add(key)
                choices.append(discord.SelectOption(label=card_label(c)[2:].strip(), value=key, emoji=COLORS[c[0]][0]))
            sel = discord.ui.Select(placeholder="play a card…", options=choices[:25])
            sel.callback = self.on_pick
            parts.append(discord.ui.ActionRow(sel))
        buttons = []
        if mine and g.drawn is None:
            b = discord.ui.Button(label="draw", style=discord.ButtonStyle.secondary, emoji="➕")
            b.callback = self.on_draw
            buttons.append(b)
        if mine and g.drawn is not None:
            b = discord.ui.Button(label="pass", style=discord.ButtonStyle.secondary)
            b.callback = self.on_pass
            buttons.append(b)
        r = discord.ui.Button(label="refresh", style=discord.ButtonStyle.secondary, emoji="🔄")
        r.callback = self.on_refresh
        buttons.append(r)
        parts.append(discord.ui.ActionRow(*buttons))
        self.add_item(ui.container(*parts))
        return f

    async def _show(self, interaction, note=None):
        f = self.render(note)
        await interaction.response.edit_message(view=self, attachments=[f] if f else [])

    async def on_refresh(self, interaction):
        await self._show(interaction)

    async def on_pick(self, interaction):
        g = self.game
        c, v = interaction.data["values"][0].split(":")
        card = (c, v)
        if card not in g.options(self.uid):
            return await self._show(interaction, "you can't play that right now.")
        if c == "w":
            view = ColorView(self, card)
            return await interaction.response.edit_message(view=view, attachments=[])
        await self.do_play(interaction, card)

    async def do_play(self, interaction, card, color=None):
        g = self.game
        async with g.lock:
            if card not in g.options(self.uid):
                return await self._show(interaction, "you can't play that right now.")
            winner = g.play(g.player(self.uid), card, color)
        await self._show(interaction, f"you played {card_label(card)}")
        if winner:
            return await g.finish(winner, f"played their last card, {card_label(card)}")
        await g.post_board()

    async def on_draw(self, interaction):
        g = self.game
        async with g.lock:
            if g.over or g.current.id != self.uid or g.drawn is not None:
                return await self._show(interaction, "it's not your turn.")
            card = g.draw(g.player(self.uid))
            still_mine = g.drawn is not None
        note = f"you drew {card_label(card)}" if card else "the deck is empty"
        if card and not still_mine:
            note += " // it doesn't fit, so your turn passed"
        await self._show(interaction, note)
        if still_mine:
            g.start_timer()
            if g.board:
                try:
                    await g.board.edit(view=BoardView(g, bool(g.board.attachments)))
                except discord.HTTPException:
                    pass
        else:
            await g.post_board()

    async def on_pass(self, interaction):
        g = self.game
        async with g.lock:
            if g.over or g.current.id != self.uid or g.drawn is None:
                return await self._show(interaction, "you can only pass after drawing.")
            g.pass_turn(g.player(self.uid))
        await self._show(interaction, "you passed")
        await g.post_board()


class ColorView(discord.ui.LayoutView):
    def __init__(self, hand: HandView, card):
        super().__init__(timeout=120)
        self.hand, self.card = hand, card
        self.render()

    def render(self):
        self.clear_items()
        buttons = []
        for code in "rygb":
            emo, name = COLORS[code]
            b = discord.ui.Button(label=name, emoji=emo, style=discord.ButtonStyle.secondary)
            b.callback = self._pick(code)
            buttons.append(b)
        back = discord.ui.Button(label="back", style=discord.ButtonStyle.secondary)
        back.callback = self.on_back
        self.add_item(ui.container(
            discord.ui.TextDisplay(ui.heading("pick a color")),
            ui.divider(),
            ui.text(f"you're playing **{short(self.card)}**. which color should it be?"),
            discord.ui.ActionRow(*buttons),
            discord.ui.ActionRow(back),
        ))

    def _pick(self, code):
        async def cb(interaction):
            await self.hand.do_play(interaction, self.card, code)
        return cb

    async def on_back(self, interaction):
        await self.hand._show(interaction)


class Uno(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        self.bot = bot_module.bot

    async def cog_check(self, ctx):
        import extras
        return extras.check_games(ctx)

    @commands.command(name="uno")
    @commands.guild_only()
    async def uno_cmd(self, ctx):
        old = games.get(ctx.channel.id)
        if old and not old.over:
            return await m.err(ctx, "there's already an uno game in this channel.", title="uno")
        g = Game(ctx.channel, ctx.author)
        games[ctx.channel.id] = g
        g.lobby = await ctx.send(view=LobbyView(g))
        asyncio.create_task(lobby_countdown(g))

    @commands.command(name="unoend", aliases=["stopuno"])
    @commands.guild_only()
    @commands.has_permissions(manage_messages=True)
    async def unoend_cmd(self, ctx):
        g = games.get(ctx.channel.id)
        if not g:
            return await m.err(ctx, "there's no uno game in this channel.", title="uno")
        await g.finish(None, f"ended by {ctx.author.mention}.")
        if not g.started and g.lobby:
            try:
                await g.lobby.edit(view=None)
            except discord.HTTPException:
                pass
        await m.ok(ctx, "uno game ended.")
