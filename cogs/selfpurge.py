import copy
import time

import discord

DEFAULTS = {
    "enabled": False,
    "minutes": 10,
    "keep_embeds": False,
    "ignored_channels": [],
}
MAX_QUEUE = 20000

_dirty = False


def config(store, guild_id: int) -> dict:
    g = store.guild(guild_id)
    sp = g.setdefault("selfpurge", {})
    for k, v in DEFAULTS.items():
        sp.setdefault(k, copy.deepcopy(v))
    return sp


def queue(store) -> list:
    return store.data.setdefault("selfpurge_queue", [])


def _protected(message: discord.Message, keep_embeds: bool) -> bool:
    return bool(message.pinned or message.components or (keep_embeds and message.embeds))


def track(store, message: discord.Message):
    global _dirty
    if message.guild is None:
        return
    cfg = config(store, message.guild.id)
    if not cfg["enabled"] or message.channel.id in cfg["ignored_channels"]:
        return
    if _protected(message, cfg["keep_embeds"]):
        return
    q = queue(store)
    q.append({"g": message.guild.id, "c": message.channel.id, "m": message.id,
              "at": time.time() + max(1, cfg["minutes"]) * 60})
    if len(q) > MAX_QUEUE:
        del q[: len(q) - MAX_QUEUE]
    _dirty = True


def forget_guild(store, guild_id: int):
    store.data["selfpurge_queue"] = [e for e in queue(store) if e["g"] != guild_id]


def pending(store, guild_id: int) -> int:
    return sum(1 for e in queue(store) if e["g"] == guild_id)


async def run_due(bot, store):
    global _dirty
    q = queue(store)
    now = time.time()
    due = [e for e in q if e["at"] <= now][:200]
    for e in due:
        channel = bot.get_channel(e["c"])
        keep = False
        if channel is not None:
            try:
                await channel.get_partial_message(e["m"]).delete()
            except (discord.NotFound, discord.Forbidden):
                pass
            except discord.HTTPException:
                e["tries"] = e.get("tries", 0) + 1
                keep = e["tries"] < 5
        if not keep:
            try:
                q.remove(e)
            except ValueError:
                pass
        _dirty = True
    if _dirty:
        _dirty = False
        store.save()


async def purge_channel(bot, channel: discord.TextChannel, limit: int = 100, keep_embeds: bool = False,
                        reason: str = "Self purge") -> int:
    perms = channel.permissions_for(channel.guild.me)
    if not perms.read_message_history or not perms.view_channel:
        return 0
    deleted = await channel.purge(
        limit=limit,
        check=lambda m: m.author.id == bot.user.id and not _protected(m, keep_embeds),
        bulk=perms.manage_messages,
        reason=reason,
    )
    return len(deleted)
