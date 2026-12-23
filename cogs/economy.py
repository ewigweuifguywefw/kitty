import asyncio
import copy
import math
import random
import re
import sqlite3
import time
from pathlib import Path
from typing import Optional, Union

import discord
from discord.ext import commands

import style
import ui

m = None
_db = None
_playing = set()
_dueling = set()
_chat_cd = {}

DEFAULTS = {
    "enabled": True,
    "currency": "BTC",
    "emoji": "<:BTC:1557786165514604584>",
    "start": 500,
    "daily": 250, "streak_bonus": 50, "streak_max": 7,
    "work_min": 50, "work_max": 200, "work_cooldown": 60,
    "chat": {"enabled": True, "min": 1, "max": 5, "cooldown": 60},
    "min_bet": 10,
    "edge": 2,
    "channels": [],
    "shop": [],
}
MAX_COINS = 9_000_000_000_000_000_000
WORK_RAISE_STEP = 3
WORK_RAISE = (1.27, 3.84)


def shifts_needed(level: int) -> int:
    return WORK_RAISE_STEP * (level + 1)
JOBS = ["mined a block", "fixed someone's PC", "streamed for 6 hours", "sold a rare skin", "walked dogs",
        "did a commission", "flipped sneakers", "won a small tournament", "wrote some code", "edited a TikTok",
        "moderated a server", "found coins in the couch", "babysat a discord kitten", "delivered pizza"]


def db() -> sqlite3.Connection:
    global _db
    if _db is None:
        _db = sqlite3.connect(str(Path(m.BASE_DIR) / ("economy" + getattr(m, "BOT_DB_SUFFIX", "") + ".db")))
        _db.executescript("""
            CREATE TABLE IF NOT EXISTS wallets (guild INTEGER, user INTEGER, bal INTEGER, daily_at REAL DEFAULT 0,
                streak INTEGER DEFAULT 0, work_at REAL DEFAULT 0, won INTEGER DEFAULT 0, lost INTEGER DEFAULT 0,
                PRIMARY KEY (guild, user));
        """)
        cols = {r[1] for r in _db.execute("PRAGMA table_info(wallets)")}
        if "work_count" not in cols:
            _db.execute("ALTER TABLE wallets ADD COLUMN work_count INTEGER DEFAULT 0")
            _db.execute("ALTER TABLE wallets ADD COLUMN work_mult REAL DEFAULT 1")
            _db.commit()
        if "work_level" not in cols:
            _db.execute("ALTER TABLE wallets ADD COLUMN work_level INTEGER DEFAULT 0")
            _db.execute("ALTER TABLE wallets ADD COLUMN work_prog INTEGER DEFAULT 0")
            _db.execute("UPDATE wallets SET work_level = COALESCE(work_count, 0) / 3, work_prog = 0")
            _db.commit()
    return _db


def cfg(guild_id: int) -> dict:
    g = m.store.guild(guild_id)
    c = g.setdefault("economy", {})
    for k, v in DEFAULTS.items():
        if k not in c:
            c[k] = copy.deepcopy(v)
        elif isinstance(v, dict):
            for kk, vv in v.items():
                c[k].setdefault(kk, copy.deepcopy(vv))
    return c


def wallet(guild_id: int, user_id: int) -> dict:
    row = db().execute("SELECT bal, daily_at, streak, work_at, won, lost, work_count, work_mult, work_level, work_prog FROM wallets WHERE guild=? AND user=?",
                       (guild_id, user_id)).fetchone()
    if row is None:
        start = int(cfg(guild_id)["start"])
        db().execute("INSERT INTO wallets (guild, user, bal) VALUES (?,?,?)", (guild_id, user_id, start))
        db().commit()
        row = (start, 0, 0, 0, 0, 0, 0, 1.0, 0, 0)
    w = dict(zip(("bal", "daily_at", "streak", "work_at", "won", "lost", "work_count", "work_mult", "work_level", "work_prog"), row))
    w["work_level"] = w["work_level"] or 0
    w["work_prog"] = w["work_prog"] or 0
    w["work_count"] = w["work_count"] or 0
    w["work_mult"] = w["work_mult"] or 1.0
    return w


def balance(guild_id: int, user_id: int) -> int:
    return wallet(guild_id, user_id)["bal"]


def add(guild_id: int, user_id: int, amount: int, won: int = 0, lost: int = 0) -> int:
    wallet(guild_id, user_id)
    amount, won, lost = (max(-MAX_COINS, min(int(x), MAX_COINS)) for x in (amount, won, lost))
    db().execute("UPDATE wallets SET bal = MIN(?, MAX(0, bal + ?)), won = MIN(?, won + ?), lost = MIN(?, lost + ?) WHERE guild=? AND user=?",
                 (MAX_COINS, amount, MAX_COINS, won, MAX_COINS, lost, guild_id, user_id))
    db().commit()
    return balance(guild_id, user_id)


def set_field(guild_id: int, user_id: int, **fields):
    wallet(guild_id, user_id)
    for k, v in fields.items():
        db().execute(f"UPDATE wallets SET {k} = ? WHERE guild=? AND user=?", (v, guild_id, user_id))
    db().commit()


def top(guild_id: int, limit: int = 10) -> list:
    return db().execute("SELECT user, bal FROM wallets WHERE guild=? ORDER BY bal DESC LIMIT ?", (guild_id, limit)).fetchall()


def reset_user(guild_id: int, user_id: int) -> bool:
    cur = db().execute("DELETE FROM wallets WHERE guild=? AND user=?", (guild_id, user_id))
    db().commit()
    _playing.discard((guild_id, user_id))
    return cur.rowcount > 0


def reset(guild_id: int):
    db().execute("DELETE FROM wallets WHERE guild=?", (guild_id,))
    db().commit()


def sym(guild: discord.Guild) -> str:
    raw = str(cfg(guild.id)["emoji"] or "").strip()
    if re.fullmatch(r"<a?:\w+:\d+>", raw):
        return raw
    name = raw.strip(":")
    if re.fullmatch(r"\w+", name or ""):
        e = discord.utils.get(guild.emojis, name=name) or discord.utils.get(m.bot.emojis, name=name)
        return str(e) if e else "🪙"
    return raw or "🪙"


def money(guild: discord.Guild, n: int) -> str:
    return f"{sym(guild)} {int(n):,}"


def card(title, *sections, color=None, footer=None):
    parts = []
    for sec in sections:
        if not sec:
            continue
        parts.append(f"{sec[0]}; {sec[1]}" if isinstance(sec, tuple) else str(sec))
    body = "\n\n".join(parts)[:4000]
    kind = "info"
    accent = None
    if color is not None:
        sem = style.semantic(color)
        if sem == style.OK:
            kind = "ok"
        elif sem == style.WARN:
            kind = "warn"
        elif sem == style.ERR:
            kind = "err"
        elif color != m.COLOR:
            accent = sem
    if title:
        return ui.panel(title, body, kind=kind, accent=accent, footer=footer)
    return ui.card(None, body, kind=kind, footer=footer)


def em(guild, title=None, desc=None, color=None):
    return card(title, desc, color=color)


async def fail(ctx, title: str, text: str):
    await m.safe_send(ctx, view=card(title, text, color=m.RED))


def parse_bet(raw: str, bal: int) -> Optional[int]:
    raw = str(raw).lower().replace(",", "").strip()
    if raw in ("all", "max", "allin", "all-in"):
        return bal
    if raw == "half":
        return bal // 2
    mt = re.fullmatch(r"(\d+(?:\.\d+)?)([km]?)", raw)
    if not mt:
        return None
    n = float(mt.group(1)) * {"": 1, "k": 1_000, "m": 1_000_000}[mt.group(2)]
    return int(n)


def payout(guild_id: int, bet: int, multiplier: float) -> int:
    edge = max(0, min(int(cfg(guild_id)["edge"]), 50)) / 100
    profit = bet * (multiplier - 1)
    return int(bet + profit * (1 - edge))


async def take_bet(ctx, raw) -> Optional[int]:
    c = cfg(ctx.guild.id)
    title = ctx.command.name if ctx.command else "casino"
    if not c["enabled"]:
        await fail(ctx, title, "the economy is turned off in this server.")
        return None
    if c["channels"] and ctx.channel.id not in c["channels"]:
        await fail(ctx, title, "games don't work in this channel // try " + " ".join(f"<#{x}>" for x in c["channels"][:5]))
        return None
    if raw is None:
        await fail(ctx, title, f"how much? like `{m.PREFIX}{title} 100`, `half` or `all`.")
        return None
    bal = balance(ctx.guild.id, ctx.author.id)
    bet = parse_bet(raw, bal)
    if bet is None:
        await fail(ctx, title, "that's not a valid bet // use a number like `250`, `1.5k`, `half` or `all`.")
        return None
    if bet < max(1, int(c["min_bet"])):
        await fail(ctx, title, f"the minimum bet is {money(ctx.guild, c['min_bet'])}.")
        return None
    if bet > bal:
        await m.safe_send(ctx, view=card(title, ("not enough", f"you have {money(ctx.guild, bal)}"),
                                          ("earn more", f"`{m.PREFIX}daily` // `{m.PREFIX}work`"), color=m.RED))
        return None
    add(ctx.guild.id, ctx.author.id, -bet)
    return bet


def settle(guild_id: int, user_id: int, bet: int, returned: int) -> int:
    net = returned - bet
    return add(guild_id, user_id, returned, won=max(0, net), lost=max(0, -net))


def chat_reward(message: discord.Message):
    c = cfg(message.guild.id)
    ch = c["chat"]
    if not c["enabled"] or not ch["enabled"] or len(message.content or "") < 3:
        return
    key = (message.guild.id, message.author.id)
    now = time.monotonic()
    if now - _chat_cd.get(key, -1e9) < max(5, int(ch["cooldown"])):
        return
    _chat_cd[key] = now
    lo, hi = sorted((int(ch["min"]), int(ch["max"])))
    if hi > 0:
        add(message.guild.id, message.author.id, random.randint(max(0, lo), hi))


SLOT_SYMBOLS = [("🍒", 30), ("🍋", 24), ("🍇", 18), ("🔔", 12), ("💎", 6), ("7️⃣", 3)]
SLOT_TRIPLE = {"🍒": 5, "🍋": 8, "🍇": 15, "🔔": 30, "💎": 75, "7️⃣": 250}
SLOT_PAIR = {"🍒": 0.5, "🍋": 0.75, "🍇": 1.5, "🔔": 2, "💎": 3, "7️⃣": 5}


def spin() -> list:
    syms, weights = zip(*SLOT_SYMBOLS)
    return random.choices(syms, weights=weights, k=3)


def slot_multiplier(reels: list) -> float:
    a, b, c = reels
    if a == b == c:
        return SLOT_TRIPLE[a]
    for s in (a, b, c):
        if [a, b, c].count(s) == 2:
            return SLOT_PAIR[s]
    return 0


RED = {1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36}


def roulette_win(choice: str, n: int) -> float:
    if choice.isdigit():
        return 36 if int(choice) == n else 0
    if n == 0:
        return 0
    return 2 if {"red": n in RED, "black": n not in RED, "odd": n % 2 == 1, "even": n % 2 == 0,
                 "low": n <= 18, "high": n >= 19}[choice] else 0


SUITS = "♠♥♦♣"
RANKS = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]


def new_deck() -> list:
    d = [(r, s) for r in RANKS for s in SUITS] * 2
    random.shuffle(d)
    return d


def hand_value(hand: list) -> int:
    total, aces = 0, 0
    for r, _ in hand:
        if r == "A":
            total, aces = total + 11, aces + 1
        elif r in ("J", "Q", "K"):
            total += 10
        else:
            total += int(r)
    while total > 21 and aces:
        total, aces = total - 10, aces - 1
    return total


def show(hand: list, hide_second=False) -> str:
    cards = [f"`{r}{s}`" for r, s in hand]
    if hide_second and len(cards) > 1:
        cards[1] = "`??`"
    return " ".join(cards)


class Blackjack(discord.ui.LayoutView):
    def __init__(self, ctx, bet: int):
        super().__init__(timeout=120)
        self.ctx, self.bet, self.deck = ctx, bet, new_deck()
        self.player = [self.deck.pop(), self.deck.pop()]
        self.dealer = [self.deck.pop(), self.deck.pop()]
        self.message = None
        self.finished = False
        self._double_disabled = False
        self.hit = self.stand = self.double = None
        self.render()

    def render(self, result=None, color=None):
        g = self.ctx.guild
        dv = hand_value(self.dealer) if self.finished else "?"
        v = card(f"blackjack // {self.ctx.author.display_name}",
                 (f"your hand // {hand_value(self.player)}", show(self.player)),
                 (f"dealer // {dv}", show(self.dealer, hide_second=not self.finished)),
                 *(result or [("bet", money(g, self.bet))]), color=color)
        self.clear_items()
        for item in list(v.children):
            v.remove_item(item)
            if not self.finished:
                hit = discord.ui.Button(label="Hit", style=discord.ButtonStyle.primary)
                hit.callback = self._hit
                stand = discord.ui.Button(label="Stand", style=discord.ButtonStyle.secondary)
                stand.callback = self._stand
                double = discord.ui.Button(label="Double", style=discord.ButtonStyle.success, disabled=self._double_disabled)
                double.callback = self._double
                self.hit, self.stand, self.double = hit, stand, double
                item.add_item(discord.ui.ActionRow(hit, stand, double))
            self.add_item(item)
        return self

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.ctx.author.id:
            await interaction.response.send_message("this isn't your game.", ephemeral=True)
            return False
        return True

    async def finish(self, interaction=None, timeout=False):
        self.finished = True
        self.stop()
        _playing.discard((self.ctx.guild.id, self.ctx.author.id))
        g, uid = self.ctx.guild, self.ctx.author.id
        pv = hand_value(self.player)
        if pv <= 21:
            while hand_value(self.dealer) < 17:
                self.dealer.append(self.deck.pop())
        dv = hand_value(self.dealer)
        natural = pv == 21 and len(self.player) == 2
        if pv > 21:
            back, text, color = 0, f"bust // lost {money(g, self.bet)}", m.RED
        elif natural and not (dv == 21 and len(self.dealer) == 2):
            back = payout(g.id, self.bet, 2.5)
            text, color = f"blackjack // won {money(g, back - self.bet)}", m.GREEN
        elif dv > 21 or pv > dv:
            back = payout(g.id, self.bet, 2)
            text, color = ("dealer bust" if dv > 21 else "you win") + f" // won {money(g, back - self.bet)}", m.GREEN
        elif pv == dv:
            back, text, color = self.bet, "push // bet returned", 0x80848E
        else:
            back, text, color = 0, f"dealer wins // lost {money(g, self.bet)}", m.RED
        bal = settle(g.id, uid, self.bet, back)
        if timeout:
            text = "took too long, so you stood\n" + text
        self.render([("result", text), ("balance", money(g, bal))], color)
        if interaction:
            await interaction.response.edit_message(view=self)
        elif self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass

    async def on_timeout(self):
        if not self.finished:
            await self.finish(timeout=True)

    async def _hit(self, interaction: discord.Interaction):
        self.player.append(self.deck.pop())
        self._double_disabled = True
        if self.double is not None:
            self.double.disabled = True
        if hand_value(self.player) >= 21:
            return await self.finish(interaction)
        self.render()
        await interaction.response.edit_message(view=self)

    async def _stand(self, interaction: discord.Interaction):
        await self.finish(interaction)

    async def _double(self, interaction: discord.Interaction):
        g, uid = self.ctx.guild, self.ctx.author.id
        if balance(g.id, uid) < self.bet:
            return await interaction.response.send_message("not enough to double.", ephemeral=True)
        add(g.id, uid, -self.bet)
        self.bet *= 2
        self.player.append(self.deck.pop())
        await self.finish(interaction)


class CrashView(discord.ui.LayoutView):
    def __init__(self, user_id: int):
        super().__init__(timeout=None)
        self.user_id = user_id
        self.cashed = asyncio.Event()
        self.cash = None

    def render(self, card_view):
        self.clear_items()
        for item in list(card_view.children):
            card_view.remove_item(item)
            cash = discord.ui.Button(label="Cash out", emoji="💸", style=discord.ButtonStyle.success)
            cash.callback = self._cash
            self.cash = cash
            item.add_item(discord.ui.ActionRow(cash))
            self.add_item(item)
        return self

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("This isn't your game.", ephemeral=True)
            return False
        return True

    async def _cash(self, interaction: discord.Interaction):
        self.cashed.set()
        await interaction.response.defer()


def _resolve_duel_target(ctx, arg):
    mt = re.fullmatch(r"<@!?(\d{15,20})>", str(arg).strip())
    uid = int(mt.group(1)) if mt else (int(arg) if str(arg).isdigit() else None)
    if uid is not None:
        return ctx.guild.get_member(uid)
    return ctx.guild.get_member_named(arg)


class DuelView(discord.ui.LayoutView):
    def __init__(self, ctx, target, bet, side):
        super().__init__(timeout=60)
        self.ctx, self.target, self.bet, self.side = ctx, target, bet, side
        self.challenger = ctx.author
        self.message = None
        self.resolved = False
        self.render()

    def _title(self):
        return f"coinflip duel // {self.challenger.display_name} vs {self.target.display_name}"

    def _sides(self):
        return ("heads", "tails") if self.side == "h" else ("tails", "heads")

    def render(self):
        g = self.ctx.guild
        cs, ts = self._sides()
        v = card(self._title(), ("bet", money(g, self.bet)),
                 (self.challenger.display_name, cs), (self.target.display_name, ts),
                 ("answer", f"{self.target.mention} // 60 seconds"))
        self.clear_items()
        for item in list(v.children):
            v.remove_item(item)
            if not self.resolved:
                accept = discord.ui.Button(label="Accept", style=discord.ButtonStyle.success)
                accept.callback = self._accept
                decline = discord.ui.Button(label="Decline", style=discord.ButtonStyle.danger)
                decline.callback = self._decline
                item.add_item(discord.ui.ActionRow(accept, decline))
            self.add_item(item)
        return self

    def _end(self):
        _dueling.discard((self.ctx.guild.id, self.challenger.id))
        _dueling.discard((self.ctx.guild.id, self.target.id))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.target.id:
            await interaction.response.send_message("this duel isn't for you.", ephemeral=True)
            return False
        return True

    async def _cancel(self, interaction, text):
        if self.resolved:
            return
        self.resolved = True
        self.stop()
        self._end()
        g = self.ctx.guild
        add(g.id, self.challenger.id, self.bet)
        e = card(self._title(), ("bet", money(g, self.bet)), ("cancelled", text),
                 ("refunded", money(g, self.bet)), color=0x80848E)
        if interaction is not None:
            await interaction.response.edit_message(view=e)
        elif self.message is not None:
            try:
                await self.message.edit(view=e)
            except discord.HTTPException:
                pass

    async def _decline(self, interaction: discord.Interaction):
        await self._cancel(interaction, f"{self.target.display_name} declined.")

    async def on_timeout(self):
        await self._cancel(None, f"{self.target.display_name} didn't answer in time.")

    async def _accept(self, interaction: discord.Interaction):
        if self.resolved:
            return
        g = self.ctx.guild
        if balance(g.id, self.target.id) < self.bet:
            return await self._cancel(interaction, f"{self.target.display_name} doesn't have {money(g, self.bet)} anymore.")
        self.resolved = True
        self.stop()
        self._end()
        add(g.id, self.target.id, -self.bet)
        name = {"h": "heads", "t": "tails"}
        await interaction.response.edit_message(view=card(self._title(), ("bet", money(g, self.bet)), "flipping…"))
        await asyncio.sleep(1.2)
        result = random.choice("ht")
        winner, loser = (self.challenger, self.target) if result == self.side else (self.target, self.challenger)
        wbal = settle(g.id, winner.id, self.bet, self.bet * 2)
        lbal = settle(g.id, loser.id, self.bet, 0)
        e = card(self._title(), ("bet", money(g, self.bet)),
                 ("landed on", name[result]),
                 ("winner", f"{winner.mention} // +{money(g, self.bet)}"),
                 ("loser", f"{loser.mention} // -{money(g, self.bet)}"),
                 (f"{winner.display_name} balance", money(g, wbal)),
                 (f"{loser.display_name} balance", money(g, lbal)), color=m.GREEN)
        if self.message is not None:
            try:
                await self.message.edit(view=e)
            except discord.HTTPException:
                pass


class Economy(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        self.bot = bot_module.bot
        db()

    async def cog_check(self, ctx):
        if ctx.guild is None:
            raise commands.NoPrivateMessage()
        return True

    def _name(self, ctx):
        return ctx.author.display_name

    def _pay_range(self, g, w):
        c = cfg(g.id)
        lo, hi = sorted((max(0, int(c["work_min"])), max(0, int(c["work_max"]))))
        m_ = w["work_mult"]
        return (f"{money(g, int(lo * m_))} - {money(g, int(hi * m_))} // x{m_:,.2f}\n"
                f"level {w['work_level']} // next raise {w['work_prog']}/{shifts_needed(w['work_level'])} shifts")

    @commands.command(name="balance", aliases=["bal", "wallet", "money"])
    async def bal_cmd(self, ctx, *, user: Optional[Union[discord.Member, discord.User]] = None):
        user = user or ctx.author
        g = ctx.guild
        w = wallet(g.id, user.id)
        rank = db().execute("SELECT COUNT(*) + 1 FROM wallets WHERE guild=? AND bal > ?", (g.id, w["bal"])).fetchone()[0]
        await m.safe_send(ctx, view=card(
            f"wallet // {user.display_name}",
            ("balance", money(g, w["bal"])),
            ("rank", f"#{rank} in {g.name}"),
            ("record", f"won {w['won']:,} // lost {w['lost']:,}"),
            ("work pay", self._pay_range(g, w)),
            ("daily streak", f"{w['streak']} day{'s' if w['streak'] != 1 else ''}") if w["streak"] else None))

    @commands.command(name="daily")
    async def daily_cmd(self, ctx):
        c, g = cfg(ctx.guild.id), ctx.guild
        if not c["enabled"]:
            return await fail(ctx, "daily", "the economy is turned off in this server.")
        w = wallet(g.id, ctx.author.id)
        now = time.time()
        if now - w["daily_at"] < 86400:
            return await fail(ctx, "daily", f"already claimed // come back <t:{int(w['daily_at'] + 86400)}:R>")
        streak = w["streak"] + 1 if now - w["daily_at"] < 2 * 86400 else 1
        bonus = int(c["streak_bonus"]) * (min(streak, int(c["streak_max"])) - 1)
        amount = int(c["daily"]) + bonus
        set_field(g.id, ctx.author.id, daily_at=now, streak=streak)
        bal = add(g.id, ctx.author.id, amount)
        await m.safe_send(ctx, view=card(
            f"daily // {self._name(ctx)}",
            ("claimed", f"+{money(g, amount)}"),
            ("streak", f"{streak} day{'s' if streak != 1 else ''} // +{bonus:,} bonus") if bonus else ("streak", "1 day // come back tomorrow for a bonus"),
            ("balance", money(g, bal)), color=m.GREEN))

    @commands.command(name="work")
    async def work_cmd(self, ctx):
        c, g = cfg(ctx.guild.id), ctx.guild
        if not c["enabled"]:
            return await fail(ctx, "work", "the economy is turned off in this server.")
        w = wallet(g.id, ctx.author.id)
        cd = max(1, int(c["work_cooldown"])) * 60
        if time.time() - w["work_at"] < cd:
            return await fail(ctx, "work", f"you're tired // work again <t:{int(w['work_at'] + cd)}:R>")
        lo, hi = sorted((max(0, int(c["work_min"])), max(0, int(c["work_max"]))))
        mult = w["work_mult"]
        pay_lo, pay_hi = min(int(lo * mult), MAX_COINS), min(int(hi * mult), MAX_COINS)
        amount = random.randint(pay_lo, max(pay_lo, pay_hi))
        level, prog = w["work_level"], w["work_prog"] + 1
        raise_text = None
        if prog >= shifts_needed(level):
            bump = random.uniform(*WORK_RAISE)
            mult = min(mult * bump, MAX_COINS / max(hi, 1))
            level, prog = level + 1, 0
            raise_text = (f"level {level} // x{bump:.2f}\nyou now earn {money(g, int(lo * mult))} - {money(g, int(hi * mult))} per shift\n"
                          f"next raise takes {shifts_needed(level)} shifts")
        set_field(g.id, ctx.author.id, work_at=time.time(), work_count=w["work_count"] + 1, work_mult=mult,
                  work_level=level, work_prog=prog)
        bal = add(g.id, ctx.author.id, amount)
        left = shifts_needed(level) - prog
        await m.safe_send(ctx, view=card(
            f"work // {self._name(ctx)}",
            ("shift", f"you {random.choice(JOBS)}"),
            ("earned", f"+{money(g, amount)}"),
            ("pay raise", raise_text) if raise_text else
            ("next raise", f"in {left} shift{'s' if left != 1 else ''} // {prog}/{shifts_needed(level)} // level {level}"),
            ("balance", money(g, bal)), color=m.GREEN))

    @commands.command(name="give", aliases=["pay", "send"])
    async def give_cmd(self, ctx, user: discord.Member, amount: str):
        g = ctx.guild
        if user.bot or user.id == ctx.author.id:
            return await fail(ctx, "give", "you can't give money to yourself or to bots.")
        bal = balance(g.id, ctx.author.id)
        n = parse_bet(amount, bal)
        if not n or n <= 0:
            return await fail(ctx, "give", "give a positive amount, like `500` or `half`.")
        if n > bal:
            return await fail(ctx, "give", f"you only have {money(g, bal)}")
        add(g.id, ctx.author.id, -n)
        add(g.id, user.id, n)
        await m.safe_send(ctx, view=card("transfer", ("from", ctx.author.mention), ("to", user.mention),
                                          ("amount", money(g, n)), color=m.GREEN), allowed_mentions=discord.AllowedMentions.none())

    @commands.command(name="rich", aliases=["richest", "baltop", "ecolb"])
    async def rich_cmd(self, ctx):
        g = ctx.guild
        rows = top(g.id, 10)
        if not rows:
            return await m.safe_send(ctx, view=card(f"richest // {g.name}", f"nobody has any money yet // try `{m.PREFIX}daily`"))
        lines = [f"`{i:02d}` <@{u}> // {money(g, b)}" for i, (u, b) in enumerate(rows, 1)]
        await m.safe_send(ctx, view=card(f"richest // {g.name}", "\n".join(lines)), allowed_mentions=discord.AllowedMentions.none())

    @commands.command(name="shop", aliases=["store"])
    async def shop_cmd(self, ctx):
        g = ctx.guild
        items = cfg(g.id)["shop"]
        if not items:
            return await m.safe_send(ctx, view=card("shop", "the shop is empty // admins add roles in the kitty app."))
        lines = [f"`{i:02d}` <@&{it['role']}> // {money(g, it['price'])}" + (f"\n{it['desc']}" if it.get("desc") else "")
                 for i, it in enumerate(items, 1)]
        await m.safe_send(ctx, view=card("shop", "\n\n".join(lines), footer=f"buy with {m.PREFIX}buy <number>"),
                          allowed_mentions=discord.AllowedMentions.none())

    @commands.command(name="buy")
    async def buy_cmd(self, ctx, number: int):
        g = ctx.guild
        items = cfg(g.id)["shop"]
        if not 1 <= number <= len(items):
            return await fail(ctx, "buy", f"pick a number from `{m.PREFIX}shop`")
        it = items[number - 1]
        role = g.get_role(int(it["role"]))
        if role is None:
            return await fail(ctx, "buy", "that role doesn't exist anymore.")
        if role in ctx.author.roles:
            return await fail(ctx, "buy", f"you already have {role.mention}")
        if role >= g.me.top_role:
            return await fail(ctx, "buy", "that role is above mine, so i can't give it // tell an admin.")
        bal = balance(g.id, ctx.author.id)
        if bal < it["price"]:
            return await fail(ctx, "buy", f"that costs {money(g, it['price'])} // you have {money(g, bal)}")
        add(g.id, ctx.author.id, -int(it["price"]))
        try:
            await ctx.author.add_roles(role, reason="Bought in the shop")
        except discord.HTTPException:
            add(g.id, ctx.author.id, int(it["price"]))
            return await fail(ctx, "buy", "i couldn't give you the role, so you weren't charged.")
        await m.safe_send(ctx, view=card(f"purchase // {self._name(ctx)}", ("bought", role.mention), ("paid", money(g, it["price"])),
                                          ("balance", money(g, balance(g.id, ctx.author.id))), color=m.GREEN),
                          allowed_mentions=discord.AllowedMentions.none())

    def _result(self, g, bet, back, extra=None):
        if back > bet:
            res, color = f"won {money(g, back - bet)}", m.GREEN
        elif back == bet:
            res, color = "push // bet returned", 0x80848E
        elif back > 0:
            res, color = f"lost {money(g, bet - back)}", m.RED
        else:
            res, color = f"lost {money(g, bet)}", m.RED
        return [("result", (extra + "\n" if extra else "") + res)], color

    @commands.command(name="coinflip", aliases=["cf", "flip"])
    async def coinflip_cmd(self, ctx, *args: str):
        target = None
        bet_raw, side_raw = None, "heads"
        if args:
            target = _resolve_duel_target(ctx, args[0])
            if target is not None:
                bet_raw = args[1] if len(args) > 1 else None
                side_raw = args[2] if len(args) > 2 else "heads"
            else:
                bet_raw = args[0]
                side_raw = args[1] if len(args) > 1 else "heads"
        if target is not None:
            return await self._duel(ctx, target, bet_raw, side_raw)
        if not args:
            return await fail(ctx, "coinflip",
                              f"flip against the house: `{m.PREFIX}cf 100 tails`\n"
                              f"duel someone: `{m.PREFIX}cf @user 100`")
        side = side_raw.lower()[:1]
        if side not in ("h", "t"):
            return await fail(ctx, "coinflip", f"pick `heads` or `tails`, like `{m.PREFIX}cf 100 tails`")
        bet = await take_bet(ctx, bet_raw)
        if bet is None:
            return
        g = ctx.guild
        name = {"h": "heads", "t": "tails"}
        title = f"coinflip // {self._name(ctx)}"
        msg = await m.safe_send(ctx, view=card(title, ("bet", f"{money(g, bet)} on {name[side]}"), "flipping…"))
        await asyncio.sleep(1.2)
        result = random.choice("ht")
        back = payout(g.id, bet, 2) if result == side else 0
        bal = settle(g.id, ctx.author.id, bet, back)
        sections, color = self._result(g, bet, back, f"landed on {name[result]}")
        e = card(title, ("bet", f"{money(g, bet)} on {name[side]}"), *sections, ("balance", money(g, bal)), color=color)
        await (msg.edit(view=e) if msg else m.safe_send(ctx, view=e))

    async def _duel(self, ctx, target, bet_raw, side_raw):
        g = ctx.guild
        side = side_raw.lower()[:1]
        if side not in ("h", "t"):
            return await fail(ctx, "coinflip", f"pick `heads` or `tails`, like `{m.PREFIX}cf {target.mention} 100 tails`")
        if target.bot:
            return await fail(ctx, "coinflip", "you can't duel a bot.")
        if target.id == ctx.author.id:
            return await fail(ctx, "coinflip", f"you can't duel yourself // flip against the house with `{m.PREFIX}cf 100`")
        ckey = (g.id, ctx.author.id)
        tkey = (g.id, target.id)
        if ckey in _dueling or tkey in _dueling:
            return await fail(ctx, "coinflip", "one of you is already in a duel.")
        if bet_raw is None:
            return await fail(ctx, "coinflip", f"how much? like `{m.PREFIX}cf {target.mention} 100`")
        bet = await take_bet(ctx, bet_raw)
        if bet is None:
            return
        _dueling.add(ckey)
        _dueling.add(tkey)
        view = DuelView(ctx, target, bet, side)
        msg = await m.safe_send(ctx, view=view.render())
        if msg is None:
            _dueling.discard(ckey)
            _dueling.discard(tkey)
            add(g.id, ctx.author.id, bet)
            return
        view.message = msg

    @commands.command(name="slots", aliases=["slot", "sl"])
    async def slots_cmd(self, ctx, bet: str = None):
        bet = await take_bet(ctx, bet)
        if bet is None:
            return
        g = ctx.guild
        title = f"slots // {self._name(ctx)}"
        reels = spin()
        reel = lambda shown: "[  " + "  ".join(reels[:shown] + ["🔄"] * (3 - shown)) + "  ]"
        msg = await m.safe_send(ctx, view=card(title, ("reels", reel(0)), ("bet", money(g, bet))))
        for shown in range(1, 4):
            await asyncio.sleep(0.8)
            if msg:
                try:
                    await msg.edit(view=card(title, ("reels", reel(shown)), ("bet", money(g, bet))))
                except discord.HTTPException:
                    pass
        mult = slot_multiplier(reels)
        back = payout(g.id, bet, mult) if mult > 1 else int(bet * mult)
        bal = settle(g.id, ctx.author.id, bet, back)
        sections, color = self._result(g, bet, back, (f"jackpot // {mult:g}x" if mult >= 75 else f"{mult:g}x") if mult else None)
        e = card(title, ("reels", reel(3)), ("bet", money(g, bet)), *sections, ("balance", money(g, bal)), color=color,
                 footer="3 of a kind: 🍒5x 🍋8x 🍇15x 🔔30x 💎75x 7️⃣250x // pairs of 🍇🔔💎7️⃣ pay 1.5-5x")
        await (msg.edit(view=e) if msg else m.safe_send(ctx, view=e))

    @commands.command(name="roulette", aliases=["rl", "spin"])
    async def roulette_cmd(self, ctx, bet: str = None, choice: str = None):
        valid = ("red", "black", "odd", "even", "low", "high")
        choice = (choice or "").lower()
        if not (choice in valid or (choice.isdigit() and 0 <= int(choice) <= 36)):
            return await fail(ctx, "roulette", f"bet on `red` `black` `odd` `even` `low` `high` or a number `0-36`\nlike `{m.PREFIX}roulette 100 red`")
        bet = await take_bet(ctx, bet)
        if bet is None:
            return
        g = ctx.guild
        title = f"roulette // {self._name(ctx)}"
        msg = await m.safe_send(ctx, view=card(title, ("bet", f"{money(g, bet)} on {choice}"), "spinning…"))
        await asyncio.sleep(1.8)
        n = random.randint(0, 36)
        dot = "🟢" if n == 0 else ("🔴" if n in RED else "⚫")
        mult = roulette_win(choice, n)
        back = payout(g.id, bet, mult) if mult else 0
        bal = settle(g.id, ctx.author.id, bet, back)
        sections, color = self._result(g, bet, back, f"landed on {dot} {n}")
        e = card(title, ("bet", f"{money(g, bet)} on {choice}"), *sections, ("balance", money(g, bal)), color=color)
        await (msg.edit(view=e) if msg else m.safe_send(ctx, view=e))

    @commands.command(name="dice", aliases=["roll"])
    async def dice_cmd(self, ctx, bet: str = None):
        bet = await take_bet(ctx, bet)
        if bet is None:
            return
        g = ctx.guild
        you, bot = random.randint(1, 6) + random.randint(1, 6), random.randint(1, 6) + random.randint(1, 6)
        back = payout(g.id, bet, 2) if you > bot else (bet if you == bot else 0)
        bal = settle(g.id, ctx.author.id, bet, back)
        sections, color = self._result(g, bet, back)
        await m.safe_send(ctx, view=card(f"dice // {self._name(ctx)}", ("rolls", f"you {you} // me {bot}"), ("bet", money(g, bet)),
                                          *sections, ("balance", money(g, bal)), color=color))

    @commands.command(name="blackjack", aliases=["bj", "21"])
    async def blackjack_cmd(self, ctx, bet: str = None):
        key = (ctx.guild.id, ctx.author.id)
        if key in _playing:
            return await fail(ctx, "blackjack", "finish your other game first.")
        bet = await take_bet(ctx, bet)
        if bet is None:
            return
        _playing.add(key)
        game = Blackjack(ctx, bet)
        if hand_value(game.player) == 21:
            game.message = await ctx.send(view=game.render())
            return await game.finish()
        game.message = await ctx.send(view=game.render())

    @commands.command(name="crash")
    async def crash_cmd(self, ctx, bet: str = None):
        key = (ctx.guild.id, ctx.author.id)
        if key in _playing:
            return await fail(ctx, "crash", "finish your other game first.")
        bet = await take_bet(ctx, bet)
        if bet is None:
            return
        _playing.add(key)
        g = ctx.guild
        title = f"crash // {self._name(ctx)}"
        try:
            edge = max(0, min(int(cfg(g.id)["edge"]), 50)) / 100
            crash_at = max(1.0, math.floor(100 * (1 - edge) / (1 - random.random())) / 100)
            view = CrashView(ctx.author.id)
            mult, start = 1.0, time.monotonic()

            def live():
                return view.render(card(title, ("multiplier", f"{mult:.2f}x"), ("bet", money(g, bet)),
                                        ("cash out now", money(g, int(bet * mult))), "press cash out before it crashes"))
            msg = await ctx.send(view=live())
            crashed = False
            while True:
                try:
                    await asyncio.wait_for(view.cashed.wait(), timeout=1.3)
                except asyncio.TimeoutError:
                    pass
                if view.cashed.is_set():
                    break
                mult = round(min(math.exp(0.11 * (time.monotonic() - start)), 100.0), 2)
                if mult >= crash_at:
                    mult, crashed = crash_at, True
                    break
                if mult >= 100:
                    break
                try:
                    await msg.edit(view=live())
                except discord.HTTPException:
                    pass
            if not crashed:
                back = int(bet * mult)
                bal = settle(g.id, ctx.author.id, bet, back)
                e = card(title, ("cashed out", f"{mult:.2f}x // would have crashed at {crash_at:.2f}x"), ("bet", money(g, bet)),
                         ("result", f"won {money(g, back - bet)}"), ("balance", money(g, bal)), color=m.GREEN)
            else:
                bal = settle(g.id, ctx.author.id, bet, 0)
                e = card(title, ("crashed", f"{crash_at:.2f}x"), ("bet", money(g, bet)),
                         ("result", f"lost {money(g, bet)}"), ("balance", money(g, bal)), color=m.RED)
            await msg.edit(view=e)
        finally:
            _playing.discard(key)

    @commands.group(name="eco", aliases=["economy"], invoke_without_command=True)
    @commands.has_permissions(manage_guild=True)
    async def eco(self, ctx):
        p = m.PREFIX
        await m.safe_send(ctx, view=card("economy admin", ("change a balance", f"`{p}eco give @user <amount>`\n`{p}eco take @user <amount>`\n"
                                                                                f"`{p}eco set @user <amount>`"),
                                          ("start someone over", f"`{p}eco reset @user` // wipes balance, won/lost, work level & streak"),
                                          ("everything else", "in the kitty app // economy tab")))

    async def _admin_done(self, ctx, user, action):
        g = ctx.guild
        await m.safe_send(ctx, view=card("economy admin", ("done", f"{action} // {user.mention}"),
                                          ("their balance", money(g, balance(g.id, user.id))), color=m.GREEN),
                          allowed_mentions=discord.AllowedMentions.none())

    @eco.command(name="reset", aliases=["wipe"])
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def eco_reset(self, ctx, user: Union[discord.Member, discord.User]):
        g = ctx.guild
        w = wallet(g.id, user.id)
        view = m.ConfirmView(ctx.author.id, "Reset them", card=card("economy admin", ("reset", f"{user.mention} back to a brand new wallet?"),
                                           ("they lose", f"{money(g, w['bal'])} // won {w['won']:,} // lost {w['lost']:,}\n"
                                                         f"work level {w['work_level']} (x{w['work_mult']:,.2f}) // {w['streak']}-day streak")))
        prompt = await ctx.send(view=view, allowed_mentions=discord.AllowedMentions.none())
        await view.wait()
        if not view.confirmed:
            return await prompt.edit(view=card("economy admin", "reset cancelled."))
        reset_user(g.id, user.id)
        await prompt.edit(view=card("economy admin", ("done", f"{user.mention} was reset"),
                                     ("their balance", f"{money(g, int(cfg(g.id)['start']))} (starting balance)"), color=m.GREEN))

    @eco.command(name="give")
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def eco_give(self, ctx, user: discord.Member, amount: int):
        add(ctx.guild.id, user.id, abs(amount))
        await self._admin_done(ctx, user, f"gave {money(ctx.guild, abs(amount))}")

    @eco.command(name="take")
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def eco_take(self, ctx, user: discord.Member, amount: int):
        add(ctx.guild.id, user.id, -abs(amount))
        await self._admin_done(ctx, user, f"took {money(ctx.guild, abs(amount))}")

    @eco.command(name="set")
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def eco_set(self, ctx, user: discord.Member, amount: int):
        set_field(ctx.guild.id, user.id, bal=max(0, amount))
        await self._admin_done(ctx, user, "set balance")


def remap_channel(old_id: int, new_id: int):
    for g in m.store.data.get("guilds", {}).values():
        c = g.get("economy", {})
        if "channels" in c:
            c["channels"] = [new_id if x == old_id else x for x in c["channels"]]
