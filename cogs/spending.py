import math
import time
from datetime import datetime, timedelta

import discord
from discord.ext import commands

import owners
import ui

m = None

KINDS = {
    "spend": {"list": "entries", "label": "category", "word": "spending", "verb": "spent"},
    "income": {"list": "income", "label": "source", "word": "income", "verb": "earned"},
}


def money(v) -> str:
    v = float(v or 0)
    sign = "-" if v < 0 else ""
    v = abs(v)
    return f"{sign}${v:,.0f}" if v == int(v) else f"{sign}${v:,.2f}"


def assistant_cfg() -> dict:
    c = m.store.data.setdefault("assistant_cfg", {})
    c.setdefault("emoji", "👑")
    return c


def assistant_users() -> dict:
    return m.store.data.setdefault("assistant_users", {})


def grant_user(user_id: int, by_id: int) -> dict:
    e = {"by": int(by_id), "at": time.time()}
    assistant_users()[str(int(user_id))] = e
    m.store.save()
    return e


def revoke_user(user_id: int) -> bool:
    users = assistant_users()
    if str(int(user_id)) not in users:
        return False
    del users[str(int(user_id))]
    m.store.save()
    return True


def is_authorized(user, guild=None) -> bool:
    uid = getattr(user, "id", user)
    if owners.is_helper(uid):
        return True
    try:
        if int(uid) in {int(k) for k in assistant_users()}:
            return True
    except (TypeError, ValueError):
        pass
    bot = getattr(m, "bot", None)
    owner_id = getattr(bot, "owner_id", None)
    if owner_id is not None and uid == owner_id:
        return True
    owner_ids = getattr(bot, "owner_ids", None) or set()
    return uid in owner_ids


def can_manage(user, guild=None) -> bool:
    if owners.is_helper(user):
        return True
    bot = getattr(m, "bot", None)
    uid = getattr(user, "id", user)
    if bot is not None and uid in (getattr(bot, "owner_id", None),):
        return True
    if guild is not None:
        if uid == getattr(guild, "owner_id", None):
            return True
        try:
            return bool(m.is_staff(user))
        except Exception:
            return False
    return False


def crown_text(user, guild=None) -> str:
    emoji = assistant_cfg().get("emoji") or "👑"
    name = getattr(user, "display_name", None) or getattr(user, "name", None) or str(user)
    return f"{emoji} {name}"


def denial_view() -> discord.ui.LayoutView:
    return ui.panel("not authorized", "the assistant is only for people with the vip rank.", kind="err", icon_name="money")


def _marked(view, mark: str = None):
    if not mark:
        return view
    try:
        first = view.children[0].children[0]
        content = first.content or ""
        first.content = ("### " + mark + " - " + content[4:]) if content.startswith("### ") else (mark + "\n" + content)
    except Exception:
        pass
    return view


def root() -> dict:
    return m.store.data.setdefault("personal_spend", {})


def record(user_id: int) -> dict:
    r = root().setdefault(str(user_id), {})
    r.setdefault("entries", [])
    r.setdefault("income", [])
    r.setdefault("budgets", {})
    return r


def clean_label(text) -> str:
    return " ".join(str(text or "").split()).strip().lower()[:32] or "other"


def clean_amount(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v) or v <= 0 or v > 1000000000:
        return None
    return round(v, 2)


def add_record(user_id: int, kind: str, amount, label, note: str = "", at: float = None):
    k = KINDS[kind]
    amt = clean_amount(amount)
    if amt is None:
        return None
    e = {k["label"]: clean_label(label), "amount": amt, "note": " ".join(str(note or "").split())[:200],
         "at": float(at if at is not None else time.time())}
    if kind == "spend":
        e = {"amount": e["amount"], "category": e["category"], "note": e["note"], "at": e["at"]}
    else:
        e = {"amount": e["amount"], "source": e["source"], "note": e["note"], "at": e["at"]}
    record(user_id)[k["list"]].append(e)
    m.store.save()
    return e


def records(user_id: int, kind: str) -> list:
    return list(record(user_id)[KINDS[kind]["list"]])


def remove_last(user_id: int, kind: str):
    lst = record(user_id)[KINDS[kind]["list"]]
    if not lst:
        return None
    e = lst.pop()
    m.store.save()
    return e


def period_range(period: str):
    now = datetime.now()
    if period == "today":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return start.timestamp(), (start + timedelta(days=1)).timestamp()
    if period == "week":
        return time.time() - 7 * 86400, time.time() + 1
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    nxt = (start + timedelta(days=32)).replace(day=1)
    return start.timestamp(), nxt.timestamp()


def in_period(user_id: int, kind: str, period: str) -> list:
    lo, hi = period_range(period)
    return [e for e in records(user_id, kind) if lo <= float(e.get("at", 0)) < hi]


def total(rows) -> float:
    return round(sum(float(e.get("amount", 0)) for e in rows), 2)


def breakdown(rows, kind: str) -> list:
    key = KINDS[kind]["label"]
    per = {}
    for e in rows:
        per[e.get(key) or "other"] = round(per.get(e.get(key) or "other", 0) + float(e.get("amount", 0)), 2)
    return sorted(per.items(), key=lambda kv: -kv[1])


def budget_rows(user_id: int) -> list:
    budgets = record(user_id).get("budgets", {})
    month = in_period(user_id, "spend", "month")
    spent = dict(breakdown(month, "spend"))
    out = []
    for cat in sorted(budgets):
        limit = float(budgets[cat])
        used = float(spent.get(cat, 0))
        out.append({"category": cat, "limit": limit, "used": used, "left": round(limit - used, 2),
                    "pct": (used / limit) if limit > 0 else 0})
    return out


def bar(pct: float, width: int = 10) -> str:
    filled = int(round(max(0.0, min(1.0, pct)) * width))
    return "█" * filled + "░" * (width - filled)


def breakdown_text(rows, kind: str) -> str:
    parts = breakdown(rows, kind)
    if not parts:
        return "nothing yet."
    return "\n".join(f"{name}; **{money(v)}**" for name, v in parts)


def period_view(user_id: int, kind: str, period: str, mark: str = None) -> discord.ui.LayoutView:
    k = KINDS[kind]
    rows = in_period(user_id, kind, period)
    title = {"today": f"{k['word']} today", "week": f"{k['word']} // last 7 days",
             "month": f"{k['word']} // this month"}[period]
    body = breakdown_text(rows, kind)
    if period == "month":
        tops = breakdown(rows, kind)[:3]
        if tops:
            body += "\n\ntop; " + ", ".join(f"{n} {money(v)}" for n, v in tops)
    return _marked(ui.panel(title, body, rows=[("total", money(total(rows)))], icon_name="money"), mark)


def history_view(user_id: int, kind: str, n: int = 10, mark: str = None) -> discord.ui.LayoutView:
    k = KINDS[kind]
    n = max(1, min(25, int(n or 10)))
    rows = records(user_id, kind)[-n:]
    title = f"{k['word']} history"
    if not rows:
        return _marked(ui.panel(title, "nothing logged yet.", icon_name="money"), mark)
    lines = []
    for e in reversed(rows):
        line = f"<t:{int(e.get('at', 0))}:d> // {e.get(k['label']) or 'other'}; **{money(e.get('amount', 0))}**"
        if e.get("note"):
            line += f" // {e['note']}"
        lines.append(line)
    return _marked(ui.panel(title, "\n".join(lines), icon_name="money"), mark)


def budgets_view(user_id: int, mark: str = None) -> discord.ui.LayoutView:
    rows = budget_rows(user_id)
    title = "budgets"
    if not rows:
        return _marked(ui.panel(title, "no budgets set. use `/spending budget` to add one.", icon_name="money"), mark)
    lines = [f"{r['category']}; **{money(r['used'])}** of {money(r['limit'])} // {bar(r['pct'])} // "
             f"{money(r['left'])} left" for r in rows]
    return _marked(ui.panel(f"{title} // this month", "\n".join(lines), icon_name="money"), mark)


def summary_view(user_id: int, guild=None, mark: str = None) -> discord.ui.LayoutView:
    month_spend = in_period(user_id, "spend", "month")
    month_income = in_period(user_id, "income", "month")
    spent = total(month_spend)
    earned = total(month_income)
    rows = [("income this month", money(earned)), ("spent this month", money(spent)),
            ("net", money(round(earned - spent, 2))), ("spent today", money(total(in_period(user_id, "spend", "today")))),
            ("earned today", money(total(in_period(user_id, "income", "today"))))]
    parts = breakdown(month_spend, "spend")
    budgets = {r["category"]: r for r in budget_rows(user_id)}
    lines = []
    for name, v in parts:
        line = f"{name}; **{money(v)}**"
        b = budgets.get(name)
        if b:
            line += f" // {bar(b['pct'])} {money(b['left'])} of {money(b['limit'])} left"
        lines.append(line)
    body = "\n".join(lines) if lines else "no spending logged this month."
    if guild is not None and getattr(guild, "owner_id", None) == user_id:
        try:
            import shop
            s = shop.sales_summary(guild.id)
            rows.append(("shop sales", f"{money(s.get('total', 0))} all time // {s.get('count', 0)} orders"))
        except Exception:
            pass
    return _marked(ui.panel("your money // this month", body, rows=rows, icon_name="money"), mark)


async def _reply(interaction, view):
    await interaction.response.send_message(view=view, ephemeral=True)


async def _gate(interaction) -> bool:
    if is_authorized(interaction.user, getattr(interaction, "guild", None)):
        return True
    await _reply(interaction, denial_view())
    return False


def _mark(interaction) -> str:
    return crown_text(interaction.user, getattr(interaction, "guild", None))


async def slash_add(interaction, kind: str, amount, label, note: str = None):
    if not await _gate(interaction):
        return
    k = KINDS[kind]
    mark = _mark(interaction)
    e = add_record(interaction.user.id, kind, amount, label, note or "")
    if e is None:
        return await _reply(interaction, _marked(ui.panel(k["word"], "that amount doesn't look right.", kind="err", icon_name="money"), mark))
    uid = interaction.user.id
    rows = [("added", f"{money(e['amount'])} // {e[k['label']]}"), ("today", money(total(in_period(uid, kind, "today")))),
            ("this month", money(total(in_period(uid, kind, "month"))))]
    if e.get("note"):
        rows.insert(1, ("note", e["note"]))
    if kind == "spend":
        b = next((r for r in budget_rows(uid) if r["category"] == e["category"]), None)
        if b:
            rows.append(("budget", f"{money(b['used'])} of {money(b['limit'])} used // {money(b['left'])} left"))
    await _reply(interaction, _marked(ui.panel(k["word"], rows=rows, kind="ok", icon_name="money"), mark))


async def slash_period(interaction, kind: str, period: str):
    if not await _gate(interaction):
        return
    await _reply(interaction, period_view(interaction.user.id, kind, period, _mark(interaction)))


async def slash_history(interaction, kind: str, n: int = None):
    if not await _gate(interaction):
        return
    await _reply(interaction, history_view(interaction.user.id, kind, n or 10, _mark(interaction)))


async def slash_remove(interaction, kind: str):
    if not await _gate(interaction):
        return
    k = KINDS[kind]
    mark = _mark(interaction)
    e = remove_last(interaction.user.id, kind)
    if e is None:
        return await _reply(interaction, _marked(ui.panel(k["word"], "nothing to remove.", kind="err", icon_name="money"), mark))
    text = f"removed {money(e['amount'])} // {e.get(k['label']) or 'other'}"
    if e.get("note"):
        text += f" // {e['note']}"
    await _reply(interaction, _marked(ui.panel(k["word"], text, kind="ok", icon_name="money"), mark))


async def slash_budget(interaction, category: str, amount):
    if not await _gate(interaction):
        return
    mark = _mark(interaction)
    amt = clean_amount(amount)
    if amt is None:
        return await _reply(interaction, _marked(ui.panel("budgets", "that amount doesn't look right.", kind="err", icon_name="money"), mark))
    cat = clean_label(category)
    record(interaction.user.id)["budgets"][cat] = amt
    m.store.save()
    b = next((r for r in budget_rows(interaction.user.id) if r["category"] == cat), None)
    rows = [("budget", f"{cat}; **{money(amt)}** a month")]
    if b:
        rows.append(("this month", f"{money(b['used'])} used // {money(b['left'])} left"))
    await _reply(interaction, _marked(ui.panel("budgets", rows=rows, kind="ok", icon_name="money"), mark))


async def slash_budgets(interaction):
    if not await _gate(interaction):
        return
    await _reply(interaction, budgets_view(interaction.user.id, _mark(interaction)))


async def slash_summary(interaction):
    if not await _gate(interaction):
        return
    await _reply(interaction, summary_view(interaction.user.id, getattr(interaction, "guild", None), _mark(interaction)))


async def dm_rank_notice(target):
    view = ui.panel("assistant rank", "you got the assistant rank. your personal money commands:",
                    rows=[("spending", "`/spending add`, `/spending today`, `/spending month`, `/spending summary`"),
                          ("income", "`/income add`, `/income month`, `/income summary`"),
                          ("budgets", "`/spending budget`, `/spending budgets`")], kind="ok", icon_name="money")
    try:
        await target.send(view=view)
    except Exception:
        pass


async def _manage_gate(interaction) -> bool:
    if can_manage(interaction.user, getattr(interaction, "guild", None)):
        return True
    await _reply(interaction, denial_view())
    return False


async def slash_assistant_grant(interaction, user):
    if not await _manage_gate(interaction):
        return
    uid = int(user.id)
    if str(uid) in assistant_users():
        return await _reply(interaction, ui.panel("assistant rank", f"{user.mention} already has the assistant rank.", kind="err", icon_name="money"))
    grant_user(uid, interaction.user.id)
    await _reply(interaction, ui.panel("assistant rank", f"{user.mention} has the assistant rank now.", rows=[("commands", "`/spending` and `/income`")], kind="ok", icon_name="money"))
    await dm_rank_notice(user)


async def slash_assistant_revoke(interaction, user):
    if not await _manage_gate(interaction):
        return
    uid = int(user.id)
    if revoke_user(uid):
        return await _reply(interaction, ui.panel("assistant rank", f"{user.mention} lost the assistant rank.", kind="ok", icon_name="money"))
    await _reply(interaction, ui.panel("assistant rank", f"{user.mention} doesn't have the assistant rank.", kind="err", icon_name="money"))


async def slash_assistant_list(interaction):
    if not await _manage_gate(interaction):
        return
    users = assistant_users()
    if not users:
        return await _reply(interaction, ui.panel("assistant rank", "nobody has the assistant rank yet.", icon_name="money"))
    lines = [f"<@{uid}> // given by <@{e.get('by')}> // <t:{int(e.get('at', 0))}:d>"
             for uid, e in sorted(users.items(), key=lambda kv: -float(kv[1].get("at", 0)))]
    await interaction.response.send_message(view=ui.panel("assistant rank", "\n".join(lines), icon_name="money"),
                                            ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


def parse_user_id(text) -> int:
    digits = "".join(ch for ch in str(text or "") if ch.isdigit())
    try:
        return int(digits)
    except ValueError:
        return 0


class Spending(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module

    @commands.command(name="myspend")
    async def myspend_cmd(self, ctx):
        if not is_authorized(ctx.author, ctx.guild):
            return await ctx.send(view=denial_view())
        await ctx.send(view=period_view(ctx.author.id, "spend", "month", crown_text(ctx.author, ctx.guild)))

    @commands.group(name="assistant", invoke_without_command=True)
    async def assistant_cmd(self, ctx):
        rows = [("grant", f"`{m.PREFIX}assistant grant @user`"), ("revoke", f"`{m.PREFIX}assistant revoke @user`"),
                ("list", f"`{m.PREFIX}assistant list`")]
        await ctx.send(view=ui.panel("assistant rank", rows=rows, icon_name="money"))

    @assistant_cmd.command(name="grant")
    async def assistant_grant(self, ctx, *, who: str = ""):
        if not can_manage(ctx.author, ctx.guild):
            return await ctx.send(view=ui.panel("assistant rank", "only staff can give the assistant rank.", kind="err", icon_name="money"))
        uid = parse_user_id(who)
        if not uid:
            return await ctx.send(view=ui.panel("assistant rank", f"usage; `{m.PREFIX}assistant grant @user`", kind="err", icon_name="money"))
        grant_user(uid, ctx.author.id)
        await ctx.send(view=ui.panel("assistant rank", f"<@{uid}> has the assistant rank now.", rows=[("commands", "`/spending` and `/income`")], kind="ok", icon_name="money"))
        target = m.bot.get_user(uid)
        if target is None:
            try:
                target = await m.bot.fetch_user(uid)
            except Exception:
                target = None
        if target is not None:
            await dm_rank_notice(target)

    @assistant_cmd.command(name="revoke")
    async def assistant_revoke(self, ctx, *, who: str = ""):
        if not can_manage(ctx.author, ctx.guild):
            return await ctx.send(view=ui.panel("assistant rank", "only staff can take the assistant rank.", kind="err", icon_name="money"))
        uid = parse_user_id(who)
        if not uid:
            return await ctx.send(view=ui.panel("assistant rank", f"usage; `{m.PREFIX}assistant revoke @user`", kind="err", icon_name="money"))
        if revoke_user(uid):
            return await ctx.send(view=ui.panel("assistant rank", f"<@{uid}> lost the assistant rank.", kind="ok", icon_name="money"))
        await ctx.send(view=ui.panel("assistant rank", f"<@{uid}> doesn't have the assistant rank.", kind="err", icon_name="money"))

    @assistant_cmd.command(name="list")
    async def assistant_list(self, ctx):
        if not can_manage(ctx.author, ctx.guild):
            return await ctx.send(view=ui.panel("assistant rank", "only staff can see the assistant rank list.", kind="err", icon_name="money"))
        users = assistant_users()
        if not users:
            return await ctx.send(view=ui.panel("assistant rank", "nobody has the assistant rank yet.", icon_name="money"))
        lines = [f"<@{uid}> // given by <@{e.get('by')}> // <t:{int(e.get('at', 0))}:d>"
                 for uid, e in sorted(users.items(), key=lambda kv: -float(kv[1].get("at", 0)))]
        await ctx.send(view=ui.panel("assistant rank", "\n".join(lines), icon_name="money"),
                       allowed_mentions=discord.AllowedMentions.none())


def remove_newest(user_id: int):
    r = record(user_id)
    best = None
    for kind in ("spend", "income"):
        for idx, e in enumerate(r[KINDS[kind]["list"]]):
            at = float(e.get("at", 0))
            if best is None or at >= best[0]:
                best = (at, kind, idx)
    if best is None:
        return None
    _, kind, idx = best
    e = r[KINDS[kind]["list"]].pop(idx)
    m.store.save()
    return kind, e


def _view_text(view) -> str:
    try:
        texts = [c.content for c in view.children[0].children if isinstance(c, discord.ui.TextDisplay)]
        return texts[1] if len(texts) > 1 else ""
    except Exception:
        return ""


class AssistantPanel(discord.ui.LayoutView):
    def __init__(self, user, guild=None, manager: bool = False):
        super().__init__(timeout=900)
        self.owner_id = int(user.id)
        self.guild = guild
        self.manager = bool(manager)
        self.mark = crown_text(user, guild)
        self.page = "home"
        self.notice = None
        self._message = None
        self.render()

    async def interaction_check(self, interaction) -> bool:
        if int(getattr(interaction.user, "id", 0) or 0) == self.owner_id:
            msg = getattr(interaction, "message", None)
            if msg is not None:
                self._message = msg
            return True
        try:
            await interaction.response.send_message(
                view=ui.panel("assistant", "this panel isn't yours. open your own with `/assistant`.",
                              kind="err", icon_name="money"), ephemeral=True)
        except Exception:
            pass
        return False

    async def on_timeout(self):
        for item in self._walk():
            if isinstance(item, discord.ui.Button):
                item.disabled = True
        if self._message is not None:
            try:
                await self._message.edit(view=self)
            except Exception:
                pass

    def _walk(self):
        stack = list(self.children)
        while stack:
            item = stack.pop()
            yield item
            stack.extend(getattr(item, "children", None) or [])

    def _head(self, title: str) -> str:
        head = ui.heading(title, icon_name="money")
        if head.startswith("### "):
            head = "### " + self.mark + " - " + head[4:]
        return head

    def _home_body(self) -> str:
        uid = self.owner_id
        spent = total(in_period(uid, "spend", "month"))
        earned = total(in_period(uid, "income", "month"))
        rows = [("income this month", money(earned)), ("spent this month", money(spent)),
                ("net", money(round(earned - spent, 2))),
                ("spent today", money(total(in_period(uid, "spend", "today"))))]
        body = ui.rows_text(rows)
        if self.notice:
            body = self.notice + "\n\n" + body
        return body

    def _sheet_body(self) -> str:
        return _view_text(summary_view(self.owner_id, self.guild))

    def _history_body(self) -> str:
        rows = []
        for kind in ("spend", "income"):
            k = KINDS[kind]
            for e in record(self.owner_id)[k["list"]]:
                rows.append((float(e.get("at", 0)), kind, e))
        rows.sort(key=lambda r: -r[0])
        if not rows:
            return "nothing logged yet."
        lines = []
        for at, kind, e in rows[:12]:
            k = KINDS[kind]
            sign = "-" if kind == "spend" else "+"
            line = f"<t:{int(at)}:d> // {sign}{money(e.get('amount', 0))} // {e.get(k['label']) or 'other'}"
            if e.get("note"):
                line += f" // {e['note']}"
            lines.append(line)
        return "\n".join(lines)

    def _button(self, label, custom_id, callback, style=discord.ButtonStyle.secondary):
        b = discord.ui.Button(label=label, custom_id=custom_id, style=style)
        b.callback = callback
        return b

    def render(self):
        self.clear_items()
        if self.page == "sheet":
            title, body = "assistant // sheet", self._sheet_body()
        elif self.page == "history":
            title, body = "assistant // history", self._history_body()
        else:
            title, body = "assistant", self._home_body()
        parts = [discord.ui.TextDisplay(self._head(title))]
        if body:
            parts += [ui.divider(), ui.text(body)]
        if self.page == "home":
            parts.append(discord.ui.ActionRow(
                self._button("add spending", "assistant:add_spend", self._cb_add_spend, discord.ButtonStyle.primary),
                self._button("add income", "assistant:add_income", self._cb_add_income, discord.ButtonStyle.primary),
                self._button("sheet", "assistant:sheet", self._cb_sheet),
                self._button("history", "assistant:history", self._cb_history),
                self._button("undo", "assistant:undo", self._cb_undo, discord.ButtonStyle.danger)))
            if self.manager:
                parts.append(discord.ui.ActionRow(
                    self._button("grant", "assistant:grant", self._cb_grant),
                    self._button("revoke", "assistant:revoke", self._cb_revoke)))
        else:
            parts.append(discord.ui.ActionRow(self._button("back", "assistant:back", self._cb_back)))
        self.add_item(ui.container(*parts, kind="info"))

    async def _refresh(self, interaction, notice=None):
        self.notice = notice
        self.page = "home"
        self.render()
        try:
            await interaction.response.edit_message(view=self)
        except Exception:
            try:
                await interaction.message.edit(view=self)
            except Exception:
                pass

    async def _show(self, interaction, page):
        self.page = page
        self.notice = None
        self.render()
        await interaction.response.edit_message(view=self)

    async def _cb_sheet(self, interaction):
        await self._show(interaction, "sheet")

    async def _cb_history(self, interaction):
        await self._show(interaction, "history")

    async def _cb_back(self, interaction):
        await self._show(interaction, "home")

    async def _cb_undo(self, interaction):
        gone = remove_newest(self.owner_id)
        if gone is None:
            notice = "nothing to undo."
        else:
            kind, e = gone
            k = KINDS[kind]
            notice = f"removed {money(e.get('amount', 0))} // {e.get(k['label']) or 'other'} ({k['word']})"
        self.notice = notice
        self.page = "home"
        self.render()
        await interaction.response.edit_message(view=self)

    async def _cb_add_spend(self, interaction):
        await interaction.response.send_modal(AddEntryModal(self, "spend"))

    async def _cb_add_income(self, interaction):
        await interaction.response.send_modal(AddEntryModal(self, "income"))

    async def _cb_grant(self, interaction):
        await interaction.response.send_modal(RankModal(self, "grant"))

    async def _cb_revoke(self, interaction):
        await interaction.response.send_modal(RankModal(self, "revoke"))


class AddEntryModal(discord.ui.Modal):
    def __init__(self, panel, kind):
        k = KINDS[kind]
        super().__init__(title=f"add {k['word']}")
        self.panel = panel
        self.kind = kind
        self.amount = discord.ui.TextInput(label="amount", placeholder="e.g. 12.50", max_length=20)
        self.label_field = discord.ui.TextInput(label=k["label"],
                                                placeholder="e.g. food" if kind == "spend" else "e.g. sales",
                                                max_length=32)
        self.note = discord.ui.TextInput(label="note (optional)", required=False, max_length=200)
        self.add_item(self.amount)
        self.add_item(self.label_field)
        self.add_item(self.note)

    async def on_submit(self, interaction):
        amt = clean_amount(self.amount.value)
        if amt is None:
            return await interaction.response.send_message(
                view=ui.panel("assistant", "that amount doesn't look right.", kind="err", icon_name="money"),
                ephemeral=True)
        e = add_record(self.panel.owner_id, self.kind, amt, self.label_field.value, self.note.value or "")
        k = KINDS[self.kind]
        notice = f"added {money(e['amount'])} // {e[k['label']]} ({k['word']})"
        if self.kind == "spend":
            b = next((r for r in budget_rows(self.panel.owner_id) if r["category"] == e["category"]), None)
            if b:
                notice += f"\nbudget; {money(b['used'])} of {money(b['limit'])} used // {money(b['left'])} left"
        await self.panel._refresh(interaction, notice)


class RankModal(discord.ui.Modal):
    def __init__(self, panel, action):
        super().__init__(title=f"{action} assistant rank")
        self.panel = panel
        self.action = action
        self.user_id = discord.ui.TextInput(label="user id", placeholder="their discord user id", max_length=25)
        self.add_item(self.user_id)

    async def on_submit(self, interaction):
        uid = parse_user_id(self.user_id.value)
        if not uid:
            return await interaction.response.send_message(
                view=ui.panel("assistant rank", "that user id doesn't look right.", kind="err", icon_name="money"),
                ephemeral=True)
        if self.action == "grant":
            if str(uid) in assistant_users():
                notice = f"<@{uid}> already has the assistant rank."
            else:
                grant_user(uid, interaction.user.id)
                notice = f"<@{uid}> has the assistant rank now."
                target = None
                try:
                    target = m.bot.get_user(uid)
                    if target is None:
                        target = await m.bot.fetch_user(uid)
                except Exception:
                    target = None
                if target is not None:
                    await dm_rank_notice(target)
        else:
            if revoke_user(uid):
                notice = f"<@{uid}> lost the assistant rank."
            else:
                notice = f"<@{uid}> doesn't have the assistant rank."
        await self.panel._refresh(interaction, notice)


async def slash_assistant_panel(interaction):
    if not await _gate(interaction):
        return
    guild = getattr(interaction, "guild", None)
    panel = AssistantPanel(interaction.user, guild, manager=can_manage(interaction.user, guild))
    await interaction.response.send_message(view=panel, ephemeral=True)
    try:
        panel._message = await interaction.original_response()
    except Exception:
        pass
