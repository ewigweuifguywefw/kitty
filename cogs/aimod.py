import asyncio
import copy
import json
import re
import time
from collections import defaultdict, deque
from datetime import timedelta

import discord
from discord.ext import commands, tasks

import ai
import owners
import ui

m = None
CATEGORIES = {
    "harassment": "Harassment or bullying aimed at a person",
    "hate": "Hate speech or slurs about a group (race, religion, gender, sexuality, disability…)",
    "threats": "Threats of violence or doxxing",
    "sexual": "Sexual content, or anything sexual involving minors",
    "self_harm": "Someone talking about hurting themselves (flag so staff can check on them)",
    "scams": "Scams, phishing, fake Nitro/gift links, token grabbers",
}
DEFAULTS = {
    "enabled": False, "sensitivity": "medium", "categories": {k: True for k in CATEGORIES},
    "alert_channel": None, "ping_role": None, "auto_delete": False, "ignored_channels": [],
    "check_staff": False, "model": "",
}
SEVERITY_COLOR = {"high": 0xED4245, "medium": 0xF0B232, "low": 0x5865F2}
SEVERITY_RANK = {"low": 1, "medium": 2, "high": 3}
MIN_RANK = {"low": 3, "medium": 2, "high": 1}
BATCH = 30

_queues = defaultdict(deque)
_recent = defaultdict(lambda: deque(maxlen=4))
status = {"last_error": None, "checked": 0, "flagged": 0, "since": time.time()}


def cfg(guild_id: int) -> dict:
    g = m.store.guild(guild_id)
    c = g.setdefault("aimod", {})
    for k, v in DEFAULTS.items():
        if k not in c:
            c[k] = copy.deepcopy(v)
    for k in CATEGORIES:
        c["categories"].setdefault(k, True)
    return c


def queue(message: discord.Message):
    c = cfg(message.guild.id)
    text = (message.content or "").strip()
    ctx = _recent[message.channel.id]
    if not c["enabled"] or len(text) < 3 or message.channel.id in c["ignored_channels"] or text.startswith(m.PREFIX):
        ctx.append((message.author.display_name, text[:200]))
        return
    if not c["check_staff"] and isinstance(message.author, discord.Member) and m.is_staff(message.author):
        ctx.append((message.author.display_name, text[:200]))
        return
    _queues[message.guild.id].append({
        "id": message.id, "channel": message.channel.id, "channel_name": getattr(message.channel, "name", "?"),
        "user": message.author.id, "name": message.author.display_name, "text": text[:600],
        "context": list(ctx), "jump": message.jump_url,
    })
    ctx.append((message.author.display_name, text[:200]))


def _prompt(c) -> str:
    cats = "\n".join(f"- {k}: {v}" for k, v in CATEGORIES.items() if c["categories"].get(k))
    return (
        "You are a careful content moderator for a casual Discord server. You get a numbered list of chat messages "
        "(with a little earlier context). Find messages that clearly break these rules:\n" + cats + "\n\n"
        "This is a relaxed server: swearing, dark jokes, trash talk between friends, gaming banter, memes and edgy humor "
        "are NOT violations on their own. Only flag something when a reasonable moderator would want to look at it. "
        "Never flag a message just for mentioning a topic.\n\n"
        "Severity: high = clear, serious violation (slurs at someone, real threats, scam links, sexual content involving minors); "
        "medium = likely a violation; low = borderline.\n\n"
        'Answer with JSON only, no other text: {"flags": [{"n": <message number>, "category": "<one of the categories>", '
        '"severity": "low|medium|high", "reason": "<short reason, under 20 words>"}]}. Use {"flags": []} if nothing breaks the rules.'
    )


def _parse(text: str) -> list:
    mt = re.search(r"\{.*\}", text or "", re.S)
    if not mt:
        return []
    try:
        data = json.loads(mt.group(0))
    except ValueError:
        return []
    flags = data.get("flags") if isinstance(data, dict) else None
    return [f for f in flags or [] if isinstance(f, dict)]


async def check_batch(guild: discord.Guild, items: list):
    c = cfg(guild.id)
    key = ai.read_key(m.BASE_DIR)
    model = c["model"] or ai.config(m.store).get("model")
    if not key or not model:
        status["last_error"] = "Add your Anthropic API key and pick a model in the kitty AI tab."
        return
    lines = []
    for i, it in enumerate(items, 1):
        context = " | ".join(f"{n}: {t}" for n, t in it["context"][-2:])
        lines.append(f"[{i}] #{it['channel_name']} {it['name']}: {it['text']}" + (f"\n    (earlier: {context})" if context else ""))
    try:
        text, used = await ai.complete(key, model, _prompt(c), [{"role": "user", "content": "\n".join(lines)}], 700)
    except ai.AIError as e:
        status["last_error"] = str(e)
        print(f"AI moderation error: {e}")
        return
    status["last_error"] = None
    status["checked"] += len(items)
    usage = ai.usage_today(m.store)
    usage["input"] += int(used.get("input_tokens", 0))
    usage["output"] += int(used.get("output_tokens", 0))
    usage["mod_checks"] = usage.get("mod_checks", 0) + len(items)
    m.store.save()
    for f in _parse(text):
        try:
            it = items[int(f.get("n")) - 1]
        except (TypeError, ValueError, IndexError):
            continue
        sev = str(f.get("severity", "medium")).lower()
        cat = str(f.get("category", "")).lower()
        if SEVERITY_RANK.get(sev, 2) < MIN_RANK.get(c["sensitivity"], 2):
            continue
        if cat in CATEGORIES and not c["categories"].get(cat, True):
            continue
        await alert(guild, it, cat, sev, str(f.get("reason", ""))[:300])


async def alert(guild: discord.Guild, it: dict, cat: str, sev: str, reason: str):
    c = cfg(guild.id)
    status["flagged"] += 1
    deleted = False
    if c["auto_delete"] and sev == "high":
        channel = guild.get_channel(it["channel"])
        if channel:
            try:
                await channel.get_partial_message(it["id"]).delete()
                deleted = True
            except discord.HTTPException:
                pass
    import modtools
    target = guild.get_channel(c["alert_channel"]) if c["alert_channel"] else None
    if target is None and modtools.cfg(guild.id)["modlog"].get("channel"):
        target = guild.get_channel(modtools.cfg(guild.id)["modlog"]["channel"])
    print(f"AI moderation flagged {it['name']} in #{it['channel_name']} ({cat}, {sev}): {reason}")
    if target is None:
        return
    member = guild.get_member(it["user"])
    data = {"title": f"🤖 Flagged: {CATEGORIES.get(cat, cat or 'rule break').split(' (')[0]}",
            "text": f">>> {discord.utils.escape_mentions(it['text'])[:1500]}",
            "author": f"{it['name']} ({it['user']})", "thumb": member.display_avatar.url if member else None,
            "reason": reason or "—", "sev": sev, "channel": it["channel"], "jump": it["jump"],
            "user": it["user"], "mid": it["id"], "deleted": deleted}
    ping = f"<@&{c['ping_role']}>" if c["ping_role"] and sev == "high" else None
    view = AlertView(data)
    if ping:
        ui.lead(view, ping)
    try:
        await target.send(view=view,
                          allowed_mentions=discord.AllowedMentions(roles=True, users=False, everyone=False))
    except discord.HTTPException as ex:
        print(f"Couldn't post the AI moderation alert: {ex}")


def _texts(message):
    out = []
    def walk(item):
        content = getattr(item, "content", None)
        if isinstance(content, str):
            out.append(content)
        for child in getattr(item, "children", None) or []:
            walk(child)
        acc = getattr(item, "accessory", None)
        if acc is not None:
            walk(acc)
    for item in getattr(message, "components", None) or []:
        walk(item)
    return out


def _ids(message):
    mt = re.search(r"aimod:(\d+):(\d+):(\d+)", "\n".join(_texts(message)))
    return tuple(int(x) for x in mt.groups()) if mt else (None, None, None)


def _why(message):
    for text in _texts(message):
        for line in text.split("\n"):
            if line.lower().startswith("why;"):
                return line.split(";", 1)[1].strip()
    return "AI moderation alert"


def _alert_container(data, handled=None):
    rows = [("Why", data["reason"]), ("Severity", data["sev"].title()),
            ("Where", f"<#{data['channel']}> · [jump]({data['jump']})"), ("User", f"<@{data['user']}>")]
    if data.get("deleted"):
        rows.append(("Auto action", "🗑️ Message deleted automatically"))
    if handled:
        rows.append(("Handled", handled))
    return ui.panel(data["title"], data["text"], rows, sub=data["author"], thumb=data["thumb"],
                    accent=0x80848E if handled else SEVERITY_COLOR.get(data["sev"], 0xF0B232),
                    footer=f"aimod:{data['channel']}:{data['mid']}:{data['user']} · AI can be wrong, check before acting")


class AlertView(discord.ui.LayoutView):
    def __init__(self, data=None):
        super().__init__(timeout=None)
        self.data = data
        self.channel_id = data["channel"] if data else None
        self.message_id = data["mid"] if data else None
        self.user_id = data["user"] if data else None
        self.reason = data["reason"] if data else None
        self.delete_btn = discord.ui.Button(label="Delete message", emoji="🗑️", style=discord.ButtonStyle.secondary, custom_id="aimod:delete")
        self.timeout_btn = discord.ui.Button(label="Timeout 1h", emoji="🔇", style=discord.ButtonStyle.secondary, custom_id="aimod:timeout")
        self.warn_btn = discord.ui.Button(label="Warn", emoji="⚠️", style=discord.ButtonStyle.secondary, custom_id="aimod:warn")
        self.ban_btn = discord.ui.Button(label="Ban", emoji="🔨", style=discord.ButtonStyle.danger, custom_id="aimod:ban")
        self.ok_btn = discord.ui.Button(label="Looks fine", emoji="✅", style=discord.ButtonStyle.success, custom_id="aimod:ok")
        self.delete_btn.callback = self.btn_delete
        self.timeout_btn.callback = self.btn_timeout
        self.warn_btn.callback = self.btn_warn
        self.ban_btn.callback = self.btn_ban
        self.ok_btn.callback = self.btn_dismiss
        if data is not None:
            card = _alert_container(data)
            for item in list(card.children):
                card.remove_item(item)
                self.add_item(item)
        self.add_item(discord.ui.ActionRow(self.delete_btn, self.timeout_btn, self.warn_btn, self.ban_btn, self.ok_btn))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        p = interaction.user.guild_permissions
        if p.administrator or p.moderate_members or p.manage_messages or owners.is_helper(interaction.user):
            return True
        await interaction.response.send_message("Only moderators can use these buttons.", ephemeral=True)
        return False

    def _state(self, interaction):
        if self.channel_id is not None:
            return self.channel_id, self.message_id, self.user_id
        return _ids(interaction.message)

    async def _finish(self, interaction, text: str):
        handled = f"{text} by {interaction.user.mention}"
        if self.data is not None:
            view = _alert_container(self.data, handled)
        else:
            body = "\n\n".join(x for x in _texts(interaction.message) if not x.startswith("-# aimod:"))
            view = ui.card(None, (body + f"\n\nhandled; {handled}")[:4000])
        await interaction.message.edit(view=view)

    async def on_error(self, interaction, error, item):
        msg = "I don't have permission to do that." if isinstance(error, discord.Forbidden) else f"That didn't work: {error}"
        try:
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
        except discord.HTTPException:
            pass

    async def btn_delete(self, interaction: discord.Interaction):
        ch, mid, uid = self._state(interaction)
        await interaction.response.defer()
        channel = interaction.guild.get_channel(ch)
        try:
            await channel.get_partial_message(mid).delete()
        except discord.NotFound:
            pass
        await self._finish(interaction, "🗑️ Message deleted")

    async def btn_timeout(self, interaction: discord.Interaction):
        ch, mid, uid = self._state(interaction)
        member = interaction.guild.get_member(uid)
        if member is None:
            return await interaction.response.send_message("They left the server.", ephemeral=True)
        await interaction.response.defer()
        await member.timeout(timedelta(hours=1), reason=f"{interaction.user} ({interaction.user.id}): AI moderation alert")
        await self._finish(interaction, "🔇 Timed out for 1 hour")

    async def btn_warn(self, interaction: discord.Interaction):
        import modtools
        ch, mid, uid = self._state(interaction)
        member = interaction.guild.get_member(uid)
        if member is None:
            return await interaction.response.send_message("They left the server.", ephemeral=True)
        await interaction.response.defer()
        why = self.reason if self.reason and self.reason != "—" else _why(interaction.message)
        await modtools.add_warning(interaction.guild, member, interaction.user, why[:400])
        await self._finish(interaction, "⚠️ Warned")

    async def btn_ban(self, interaction: discord.Interaction):
        if not (interaction.user.guild_permissions.ban_members or interaction.user.guild_permissions.administrator
                or owners.is_helper(interaction.user)):
            return await interaction.response.send_message("You need Ban Members for that.", ephemeral=True)
        ch, mid, uid = self._state(interaction)
        await interaction.response.defer()
        await interaction.guild.ban(discord.Object(id=uid), reason=f"{interaction.user} ({interaction.user.id}): AI moderation alert",
                                    delete_message_seconds=3600)
        await self._finish(interaction, "🔨 Banned")

    async def btn_dismiss(self, interaction: discord.Interaction):
        await interaction.response.defer()
        await self._finish(interaction, "✅ Dismissed")


class AIMod(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        self.worker.start()

    def cog_unload(self):
        self.worker.cancel()

    @tasks.loop(seconds=12)
    async def worker(self):
        for gid in list(_queues):
            q = _queues[gid]
            guild = m.bot.get_guild(gid)
            if not q or guild is None:
                continue
            items = [q.popleft() for _ in range(min(BATCH, len(q)))]
            if len(q) > 300:
                for _ in range(len(q) - 300):
                    q.popleft()
            try:
                await check_batch(guild, items)
            except Exception as e:
                status["last_error"] = f"{e}"
                print(f"AI moderation error: {e!r}")


def remap_channel(old_id: int, new_id: int):
    for g in m.store.data.get("guilds", {}).values():
        c = g.get("aimod", {})
        if c.get("alert_channel") == old_id:
            c["alert_channel"] = new_id
        if "ignored_channels" in c:
            c["ignored_channels"] = [new_id if x == old_id else x for x in c["ignored_channels"]]
