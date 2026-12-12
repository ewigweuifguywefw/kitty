import time

import discord
from discord.ext import commands

import limiteds
import robuxshop
import shop
import tickets
import ui
import vouch

m = None


def _paid_orders(guild_id: int) -> list:
    out = []
    for source in (shop.orders(guild_id), robuxshop.orders(guild_id), limiteds.orders(guild_id)):
        for o in source.values():
            if o.get("status") == "paid" and not o.get("test"):
                out.append(o)
    return out


def _proxy_sales(guild_id: int) -> list:
    return m.store.guild(guild_id).get("proxy_sales") or []


def history(guild_id: int, user_id: int) -> dict:
    paid = [o for o in _paid_orders(guild_id) if int(o.get("user") or 0) == int(user_id)]
    proxy_deals = [s for s in _proxy_sales(guild_id)
                   if int(s.get("buyer") or 0) == int(user_id) or int(s.get("seller") or 0) == int(user_id)]
    proxy_bought = [s for s in proxy_deals if int(s.get("buyer") or 0) == int(user_id)]
    proxy_sold = [s for s in proxy_deals if int(s.get("seller") or 0) == int(user_id)]
    vs = vouch.summary(guild_id, user_id)
    bl = tickets.blacklist(guild_id).get(str(user_id))
    ever = [h for h in (m.store.guild(guild_id).get("blacklist_history") or [])
            if int(h.get("user") or 0) == int(user_id)]
    sm = tickets.rating_summary(guild_id)
    staff_rating = sm["staff"].get(str(user_id)) or sm["staff"].get(int(user_id))
    archive = [r for r in tickets.archive(guild_id) if r.get("user") == int(user_id)]
    first = min([o.get("paid_at") or o.get("created") or 0 for o in paid] or [0])
    return {"deals": len(paid), "spent": round(sum(float(o.get("price") or 0) for o in paid), 2),
            "first_deal": first, "proxy_bought": len(proxy_bought), "proxy_sold": len(proxy_sold),
            "proxy_total": round(sum(float(s.get("price") or 0) for s in proxy_deals), 2),
            "vouches": vs["count"], "vouch_avg": vs["average"],
            "blacklisted_now": bool(bl), "blacklist_reason": (bl or {}).get("reason", ""),
            "blacklisted_ever": bool(ever), "blacklist_times": len(ever),
            "staff_rating": staff_rating["average"] if staff_rating else None,
            "staff_ratings": staff_rating["count"] if staff_rating else 0,
            "tickets_closed": len(archive)}


class Rep(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module

    @commands.command(name="rep")
    @commands.guild_only()
    async def rep_cmd(self, ctx, member: discord.Member = None):
        target = member or ctx.author
        h = history(ctx.guild.id, target.id)
        rows = [("deals bought", f"**{h['deals']}** // {shop.money(h['spent'])} spent"),
                ("proxy deals", f"**{h['proxy_bought']}** bought // **{h['proxy_sold']}** sold // {shop.money(h['proxy_total'])} total"),
                ("vouches", f"**{h['vouches']}**" + (f" // {h['vouch_avg']}/5 average" if h["vouch_avg"] is not None else "")),
                ("tickets closed", f"**{h['tickets_closed']}**")]
        if h["staff_ratings"]:
            rows.append(("staff rating", f"**{h['staff_rating']}/5** from {h['staff_ratings']} rating{'s' if h['staff_ratings'] != 1 else ''}"))
        if h["first_deal"]:
            rows.append(("first deal", f"<t:{int(h['first_deal'])}:D>"))
        if h["blacklisted_now"]:
            rows.append(("blacklisted", f"yes // {h['blacklist_reason'] or 'no reason given'}"))
        elif h["blacklisted_ever"]:
            rows.append(("blacklisted", f"not now, but {h['blacklist_times']} time{'s' if h['blacklist_times'] != 1 else ''} before"))
        else:
            rows.append(("blacklisted", "never"))
        await ctx.send(view=ui.panel(f"rep // {target.display_name}", rows=rows),
                       allowed_mentions=discord.AllowedMentions.none())
