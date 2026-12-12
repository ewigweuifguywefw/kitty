import time

import discord

import shop
import ui

m = None


async def send(guild, user_id: int, rows: list, title: str = "order receipt") -> bool:
    user = guild.get_member(user_id) or m.bot.get_user(user_id)
    if user is None:
        return False
    view = ui.panel(title, "\n".join(rows), footer=f"{guild.name} // <t:{int(time.time())}:f>")
    try:
        await user.send(view=view)
        return True
    except discord.HTTPException:
        return False


def _base(o: dict) -> list:
    rows = [("order", f"`{o['id']}`"), ("price", f"**{shop.money(o['price'])}**")]
    if o.get("method"):
        rows.append(("paid with", o["method"]))
    return rows


async def send_for_order(guild, kind: str, o: dict):
    if o.get("kind") == "giftcard":
        return False
    if kind == "shop":
        rows = [("item", f"**{o['name']}**")]
        if o.get("kind") == "bundle":
            rows.append(("robux", f"**{int(o.get('robux') or 0):,}**"))
            if o.get("limited_name"):
                rows.append(("limited", f"**{o['limited_name']}**"))
            rows.append(("discount", f"**{o.get('discount') or 0}% off**"))
        if o.get("kind") == "sub":
            rows.append(("length", f"{int(o.get('days') or 0)} days"))
        rows += _base(o)
        if o.get("channel"):
            rows.append(("ticket", f"<#{o['channel']}>"))
        return await send(guild, o["user"], ui.rows_text(rows).split("\n"))
    if kind == "robux":
        rows = [("robux", f"**{int(o['robux']):,}**")] + _base(o)
        if o.get("channel"):
            rows.append(("ticket", f"<#{o['channel']}>"))
        return await send(guild, o["user"], ui.rows_text(rows).split("\n"))
    if kind == "limited":
        rows = [("item", f"**{o['name']}**"), ("rap", f"**{int(o.get('rap') or 0):,}**")] + _base(o)
        if o.get("channel"):
            rows.append(("ticket", f"<#{o['channel']}>"))
        return await send(guild, o["user"], ui.rows_text(rows).split("\n"))
    return False


async def send_proxy_receipt(guild, o: dict):
    rows = [("item", f"**{o['desc']}**"), ("price", f"**{shop.money(o['price'])}**"),
            ("seller", f"<@{o['seller']}>"), ("order", f"`{o['id']}`"),
            ("ticket", f"<#{o['channel']}>")]
    return await send(guild, o["buyer"], ui.rows_text(rows).split("\n"))
