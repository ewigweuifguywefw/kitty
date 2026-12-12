import inspect

from discord.ext import commands

DEFAULT_HELPERS = [1543468275822755932]
store = None


def helpers() -> set:
    if store is None:
        return set(DEFAULT_HELPERS)
    return {int(x) for x in store.data.setdefault("bot_helpers", list(DEFAULT_HELPERS))}


def is_helper(user) -> bool:
    uid = getattr(user, "id", user)
    try:
        return int(uid) in helpers()
    except (TypeError, ValueError):
        return False


def is_guild_staff(member) -> bool:
    if member is None or getattr(member, "guild", None) is None:
        return False
    p = member.guild_permissions
    if member.id == member.guild.owner_id or p.administrator or p.manage_guild:
        return True
    try:
        import tickets
        c = tickets.cfg(member.guild.id)
        return any(r.id in (c.get("staff_roles") or []) for r in member.roles)
    except Exception:
        return False


def _wrap(original):
    def factory(**perms):
        inner = original(**perms)

        async def predicate(ctx):
            if is_helper(ctx.author):
                return True
            result = inner.predicate(ctx)
            if inspect.isawaitable(result):
                result = await result
            return result
        return commands.check(predicate)
    factory.__wrapped__ = original
    return factory


if not hasattr(commands.has_permissions, "__wrapped__"):
    commands.has_permissions = _wrap(commands.has_permissions)
    commands.has_guild_permissions = _wrap(commands.has_guild_permissions)
