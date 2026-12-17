import asyncio
import copy
import random
import re
import time
from decimal import Decimal, ROUND_DOWN
from urllib.parse import quote

import aiohttp
import discord
from discord.ext import commands, tasks

import owners
import style
import ui

m = None

COINS = {
    "btc": {"name": "Bitcoin", "gecko": "bitcoin", "cb": "BTC", "dec": 8, "shown": 6, "tail_scale": 1, "tail_max": 99,
            "confs": 2, "uri": "bitcoin", "color": 0xF7931A, "emoji": "<:bitcoin:1577067469355622582>",
            "tx": "https://mempool.space/tx/{}", "addr_rx": r"^(bc1[ac-hj-np-z02-9]{25,87}|[13][a-km-zA-HJ-NP-Z1-9]{25,34})$"},
    "ltc": {"name": "Litecoin", "gecko": "litecoin", "cb": "LTC", "dec": 8, "shown": 5, "tail_scale": 1, "tail_max": 999,
            "confs": 3, "uri": "litecoin", "color": 0x345D9D, "emoji": "<:litecoin:1577067358030143489>",
            "tx": "https://litecoinspace.org/tx/{}", "addr_rx": r"^(ltc1[ac-hj-np-z02-9]{25,87}|[LM3][a-km-zA-HJ-NP-Z1-9]{26,33})$"},
    "eth": {"name": "Ethereum", "gecko": "ethereum", "cb": "ETH", "dec": 18, "shown": 5, "tail_scale": 10 ** 10, "tail_max": 999,
            "confs": 12, "uri": "ethereum", "color": 0x627EEA, "emoji": "<:ethereum:1577067486518575144>",
            "tx": "https://etherscan.io/tx/{}", "addr_rx": r"^0x[0-9a-fA-F]{40}$"},
    "sol": {"name": "Solana", "gecko": "solana", "cb": "SOL", "dec": 9, "shown": 4, "tail_scale": 1, "tail_max": 999,
            "confs": 1, "uri": "solana", "color": 0x9945FF, "emoji": "<:solana:1577067374807351326>",
            "tx": "https://solscan.io/tx/{}", "addr_rx": r"^[1-9A-HJ-NP-Za-km-z]{32,44}$"},
}

DEFAULTS = {
    "addresses": {"btc": "", "ltc": "", "eth": "", "sol": ""},
    "confirmations": {"btc": 2, "ltc": 3, "eth": 12, "sol": 1},
    "timeout": 30,
    "staff_only": True,
    "only_tickets": True,
    "log_channel": None,
    "min_usd": 1, "max_usd": 10000,
}
GRACE = 6 * 3600
TESTERS = {1543468275822755932}

_prices = {}
_session = None


def cfg(guild_id: int) -> dict:
    g = m.store.guild(guild_id)
    c = g.setdefault("crypto", {})
    for k, v in DEFAULTS.items():
        if k not in c:
            c[k] = copy.deepcopy(v)
        elif isinstance(v, dict):
            for kk, vv in v.items():
                c[k].setdefault(kk, vv)
    return c


def orders() -> dict:
    return m.store.data.setdefault("crypto_orders", {})


def valid_address(coin: str, addr: str) -> bool:
    return bool(re.match(COINS[coin]["addr_rx"], (addr or "").strip()))


def fmt(coin: str, units: int) -> str:
    d = COINS[coin]["dec"]
    s = f"{Decimal(units) / (Decimal(10) ** d):.{d}f}".rstrip("0").rstrip(".")
    return s or "0"


def coin_partial(coin: str):
    try:
        return discord.PartialEmoji.from_str(COINS[coin]["emoji"])
    except Exception:
        return None


def session():
    global _session
    if _session is None or _session.closed:
        _session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8, connect=5),
                                         headers={"User-Agent": "xDLOL-bot/1.0"})
    return _session


def _why(url, e) -> str:
    host = url.split("/")[2]
    if isinstance(e, asyncio.TimeoutError):
        return f"{host} took too long to answer"
    if isinstance(e, aiohttp.ClientError):
        return f"couldn't reach {host}"
    return str(e) or f"{host} had a problem"


async def _get_json(url, **kw):
    try:
        async with session().get(url, **kw) as r:
            if r.status == 429:
                raise RuntimeError(f"{url.split('/')[2]} is rate limiting the bot")
            if r.status != 200:
                raise RuntimeError(f"{url.split('/')[2]} answered {r.status}")
            return await r.json(content_type=None)
    except (asyncio.TimeoutError, aiohttp.ClientError) as e:
        raise RuntimeError(_why(url, e)) from None


async def _post_json(url, payload):
    try:
        async with session().post(url, json=payload) as r:
            if r.status != 200:
                raise RuntimeError(f"{url.split('/')[2]} answered {r.status}")
            return await r.json(content_type=None)
    except (asyncio.TimeoutError, aiohttp.ClientError) as e:
        raise RuntimeError(_why(url, e)) from None


async def usd_price(coin: str) -> Decimal:
    cached = _prices.get(coin)
    if cached and time.time() - cached[1] < 60:
        return cached[0]
    info = COINS[coin]
    price = None
    try:
        data = await _get_json(f"https://api.coingecko.com/api/v3/simple/price?ids={info['gecko']}&vs_currencies=usd")
        price = Decimal(str(data[info["gecko"]]["usd"]))
    except Exception:
        try:
            data = await _get_json(f"https://api.coinbase.com/v2/prices/{info['cb']}-USD/spot")
            price = Decimal(str(data["data"]["amount"]))
        except Exception as e:
            if cached and time.time() - cached[1] < 600:
                return cached[0]
            raise RuntimeError(f"couldn't get the {info['name']} price right now ({e})")
    if price <= 0:
        raise RuntimeError("got a bad price")
    _prices[coin] = (price, time.time())
    return price


def make_amount(coin: str, usd: Decimal, price: Decimal, taken: set) -> int:
    info = COINS[coin]
    base = (usd / price).quantize(Decimal(1) / (Decimal(10) ** info["shown"]), rounding=ROUND_DOWN)
    base_units = int(base * (Decimal(10) ** info["dec"]))
    tails = list(range(1, info["tail_max"] + 1))
    random.shuffle(tails)
    for t in tails:
        units = base_units + t * info["tail_scale"]
        if units not in taken:
            return units
    raise RuntimeError("too many open orders for this amount, try again in a minute")


async def _mempool_like(base: str, addr: str) -> dict:
    txs = await _get_json(f"{base}/api/address/{addr}/txs")
    tip_text = None
    tip = None
    out = {}
    for tx in txs:
        units = sum(v.get("value", 0) for v in tx.get("vout", []) if v.get("scriptpubkey_address") == addr)
        if units <= 0:
            continue
        st = tx.get("status") or {}
        confs = 0
        if st.get("confirmed"):
            if tip is None:
                try:
                    async with session().get(f"{base}/api/blocks/tip/height") as r:
                        tip = int((await r.text()).strip())
                except (asyncio.TimeoutError, aiohttp.ClientError, ValueError) as e:
                    raise RuntimeError(_why(base + "/x", e)) from None
            confs = tip - int(st.get("block_height", tip)) + 1
        out[tx["txid"]] = {"units": units, "confs": confs, "time": st.get("block_time")}
    return out


async def _blockcypher(chain: str, addr: str) -> dict:
    data = await _get_json(f"https://api.blockcypher.com/v1/{chain}/main/addrs/{addr}/full?limit=50")
    out = {}
    for tx in data.get("txs", []):
        units = sum(o.get("value", 0) for o in tx.get("outputs", []) if addr in (o.get("addresses") or []))
        if units <= 0:
            continue
        when = None
        if tx.get("confirmed"):
            try:
                from datetime import datetime
                when = datetime.fromisoformat(tx["confirmed"].replace("Z", "+00:00")).timestamp()
            except ValueError:
                pass
        out[tx["hash"]] = {"units": units, "confs": int(tx.get("confirmations") or 0), "time": when}
    return out


async def _first_working(*tries):
    errors = []
    for t in tries:
        try:
            return await t()
        except Exception as e:
            errors.append(str(e))
    raise RuntimeError(" / ".join(dict.fromkeys(errors)) or "no explorer answered")


async def read_btc(addr):
    return await _first_working(lambda: _mempool_like("https://mempool.space", addr),
                                lambda: _mempool_like("https://blockstream.info", addr),
                                lambda: _blockcypher("btc", addr))


async def read_ltc(addr):
    return await _first_working(lambda: _mempool_like("https://litecoinspace.org", addr),
                                lambda: _blockcypher("ltc", addr))


async def read_eth(addr):
    data = await _get_json(f"https://eth.blockscout.com/api/v2/addresses/{addr}/transactions?filter=to")
    out = {}
    for tx in data.get("items", []):
        to = ((tx.get("to") or {}).get("hash") or "").lower()
        if to != addr.lower() or tx.get("status") not in (None, "ok") or tx.get("result") not in (None, "success", "pending"):
            continue
        units = int(tx.get("value") or 0)
        if units <= 0:
            continue
        when = None
        if tx.get("timestamp"):
            try:
                from datetime import datetime
                when = datetime.fromisoformat(tx["timestamp"].replace("Z", "+00:00")).timestamp()
            except ValueError:
                pass
        out[tx["hash"]] = {"units": units, "confs": int(tx.get("confirmations") or 0), "time": when}
    return out


_sol_cache = {}


async def read_sol(addr):
    rpc = "https://api.mainnet-beta.solana.com"
    sigs = await _post_json(rpc, {"jsonrpc": "2.0", "id": 1, "method": "getSignaturesForAddress",
                                  "params": [addr, {"limit": 25, "commitment": "confirmed"}]})
    out = {}
    for s in sigs.get("result") or []:
        if s.get("err"):
            continue
        sig = s["signature"]
        if sig not in _sol_cache:
            tx = await _post_json(rpc, {"jsonrpc": "2.0", "id": 1, "method": "getTransaction",
                                        "params": [sig, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 0,
                                                         "commitment": "confirmed"}]})
            res = tx.get("result") or {}
            keys = [k.get("pubkey") if isinstance(k, dict) else k for k in ((res.get("transaction") or {}).get("message") or {}).get("accountKeys", [])]
            meta = res.get("meta") or {}
            units = 0
            if addr in keys:
                i = keys.index(addr)
                units = int(meta.get("postBalances", [0] * (i + 1))[i]) - int(meta.get("preBalances", [0] * (i + 1))[i])
            _sol_cache[sig] = max(0, units)
            await asyncio.sleep(0.3)
        if _sol_cache[sig] > 0:
            out[sig] = {"units": _sol_cache[sig], "confs": 1 if s.get("confirmationStatus") == "finalized" else 0,
                        "time": s.get("blockTime")}
    return out


READERS = {"btc": read_btc, "ltc": read_ltc, "eth": read_eth, "sol": read_sol}


def _card(title, body="", accent=None, footer=None, thumb=None, extra_view=None) -> discord.ui.LayoutView:
    parts = []
    head = discord.ui.TextDisplay(f"### {title}"[:4000]) if title else None
    if thumb and head is not None:
        parts.append(discord.ui.Section(head, accessory=discord.ui.Thumbnail(thumb)))
    elif head is not None:
        parts.append(head)
    if body:
        if parts:
            parts.append(ui.divider())
        parts.append(discord.ui.TextDisplay(body[:4000]))
    if extra_view is not None:
        items = list(extra_view.children)
        buf = []
        for it in items:
            if isinstance(it, discord.ui.Select) or isinstance(getattr(it, "item", None), discord.ui.Select):
                if buf:
                    parts.append(discord.ui.ActionRow(*buf))
                    buf = []
                parts.append(discord.ui.ActionRow(it))
            else:
                buf.append(it)
                if len(buf) == 5:
                    parts.append(discord.ui.ActionRow(*buf))
                    buf = []
        if buf:
            parts.append(discord.ui.ActionRow(*buf))
    if footer:
        parts.append(discord.ui.TextDisplay("-# " + footer))
    if not parts:
        parts.append(discord.ui.TextDisplay("​"))
    v = discord.ui.LayoutView(timeout=None)
    v.add_item(ui.container(*parts, accent=accent))
    return v


def order_embed(o: dict) -> discord.ui.LayoutView:
    info = COINS[o["coin"]]
    amt = fmt(o["coin"], o["units"])
    status = {
        "pending": "⏳ waiting for payment",
        "seen": f"👀 payment seen, waiting for confirmations ({o.get('confs', 0)}/{o['need']})",
        "confirmed": "✅ payment confirmed",
        "expired": "⌛ timer ran out (a late payment is still noticed for a few hours)",
        "cancelled": "✖️ cancelled",
    }[o["status"]]
    lines = [
        ("amount", f"**`{amt}`** {o['coin'].upper()}"),
        ("worth", f"${o['usd']} at ${o['price']:,.2f} / {o['coin'].upper()}"),
        ("send to", f"`{o['address']}`"),
        ("status", status),
    ]
    if o["status"] in ("pending", "seen"):
        lines.append(("pay within", f"<t:{int(o['expires'])}:R>"))
    if o.get("test") and o["status"] == "confirmed":
        lines.append(("transaction", "test order, no real transaction"))
    elif o.get("manual"):
        lines.append(("transaction", f"marked paid by staff <@{o['manual_by']}>" if o.get("manual_by") else "marked paid by staff"))
    elif o.get("txid"):
        lines.append(("transaction", f"[view on explorer]({info['tx'].format(o['txid'])})"))
    if o.get("note"):
        lines.append(("note", o["note"]))
    desc = "\n".join(f"{k}; {v}" for k, v in lines)
    if o["status"] in ("pending", "seen", "expired"):
        desc += f"\n\nsend **exactly** this amount (including the last digits) in one payment, on the {info['name']} network."
    thumb = None
    if o["status"] in ("pending", "seen"):
        uri = f"{info['uri']}:{o['address']}?amount={amt}"
        thumb = "https://api.qrserver.com/v1/create-qr-code/?size=220x220&margin=8&data=" + quote(uri, safe="")
    footer = f"test order {o['id']} // not a real payment" if o.get("test") else f"order {o['id']} // checks the blockchain every 30s"
    return _card(f"{info['emoji']} {info['name']} payment // ${o['usd']}", desc, accent=style.semantic(info["color"]),
                 footer=footer, thumb=thumb, extra_view=order_view(o))


class OrderButton(discord.ui.DynamicItem[discord.ui.Button], template=r"cr:(?P<act>addr|amt|cancel|paid):(?P<oid>[a-z0-9]{6,12})"):
    LABELS = {"addr": ("copy address", "📋", discord.ButtonStyle.secondary),
              "amt": ("copy amount", "🔢", discord.ButtonStyle.secondary),
              "paid": ("mark paid", "✅", discord.ButtonStyle.success),
              "cancel": ("cancel", None, discord.ButtonStyle.danger)}

    def __init__(self, act: str, oid: str):
        label, emoji, style_ = self.LABELS[act]
        super().__init__(discord.ui.Button(label=label, emoji=emoji, style=style_, custom_id=f"cr:{act}:{oid}"))
        self.act, self.oid = act, oid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], match["oid"])

    async def callback(self, interaction: discord.Interaction):
        o = orders().get(self.oid)
        if o is None:
            return await interaction.response.send_message("that invoice doesn't exist anymore.", ephemeral=True)
        if self.act == "addr":
            return await interaction.response.send_message(o["address"], ephemeral=True)
        if self.act == "amt":
            return await interaction.response.send_message(fmt(o["coin"], o["units"]), ephemeral=True)
        import tickets
        staff = interaction.guild is not None and tickets.is_staff(interaction.user)
        if self.act == "paid":
            if not staff:
                return await interaction.response.send_message("only staff can mark an invoice as paid.", ephemeral=True)
            await interaction.response.defer(ephemeral=True)
            problem = await mark_paid(o, interaction.user)
            if problem:
                return await interaction.followup.send(problem, ephemeral=True)
            return await interaction.followup.send("marked paid and logged as confirmed money.", ephemeral=True)
        if not (staff or interaction.user.id == o["by"]):
            return await interaction.response.send_message("only staff can cancel payment requests.", ephemeral=True)
        if o["status"] in ("confirmed", "cancelled"):
            return await interaction.response.send_message("this invoice is already finished.", ephemeral=True)
        o["status"] = "cancelled"
        m.store.save()
        await interaction.response.edit_message(view=order_embed(o))


def order_view(o: dict):
    v = discord.ui.View(timeout=None)
    if o["status"] in ("pending", "seen", "expired"):
        acts = ("addr", "amt", "cancel") if o.get("test") or o.get("giveaway") else ("addr", "amt", "paid", "cancel")
        for act in acts:
            v.add_item(OrderButton(act, o["id"]))
    return v


async def cancel_for_order(shop_order: str = None, robux_order: str = None, limited_order: str = None, sub_order: str = None) -> int:
    found = []
    for o in orders().values():
        if o["status"] in ("confirmed", "cancelled"):
            continue
        if shop_order and o.get("shop") == shop_order:
            found.append(o)
        elif robux_order and o.get("robux") == robux_order:
            found.append(o)
        elif limited_order and o.get("limited") == limited_order:
            found.append(o)
        elif sub_order and o.get("sub") == sub_order:
            found.append(o)
    for o in found:
        o["status"] = "cancelled"
    if found:
        m.store.save()
        for o in found:
            await _update_message(o)
    return len(found)


def linked_order(o: dict):
    if o.get("shop") or o.get("sub"):
        import shop
        return shop.orders(o["guild"]).get(o.get("shop") or o.get("sub"))
    if o.get("robux"):
        import robuxshop
        return robuxshop.orders(o["guild"]).get(o["robux"])
    if o.get("limited"):
        import limiteds
        return limiteds.orders(o["guild"]).get(o["limited"])
    return None


async def mark_paid(o: dict, by) -> str:
    if o.get("test") or o.get("giveaway"):
        return "this invoice can't be marked paid."
    if o["status"] not in ("pending", "seen", "expired"):
        return "this invoice is already finished."
    if o.get("shop") or o.get("robux") or o.get("limited") or o.get("sub"):
        linked = linked_order(o)
        if linked is None or linked.get("status") != "pending":
            return "the linked order is not pending anymore, so nothing was logged."
    o.update(status="confirmed", confs=o["need"], got=o["units"], manual=True,
             manual_by=getattr(by, "id", None), manual_at=time.time(), late=o["status"] == "expired")
    m.store.save()
    await _confirmed(o, by=by)
    return ""


async def create_request(interaction: discord.Interaction, coin: str, usd: float, test: bool = False, shop_order: str = None, robux_order: str = None, limited_order: str = None, sub_order: str = None):
    guild = interaction.guild
    if guild is None:
        return await interaction.response.send_message("This only works in a server.", ephemeral=True)
    c = cfg(guild.id)
    addr = (c["addresses"].get(coin) or "").strip()
    if test and interaction.user.id not in TESTERS:
        return await interaction.response.send_message("You can't make test orders.", ephemeral=True)
    if not addr:
        return await interaction.response.send_message(f"No {coin.upper()} address is set. Add one in the app (Community → Tickets → Crypto payments).", ephemeral=True)
    import tickets
    t = tickets.ticket_of(interaction.channel)
    linked = shop_order or robux_order or limited_order or sub_order
    if c["only_tickets"] and t is None and not test and not linked:
        cmd = (m.PREFIX if isinstance(interaction, _PrefixShim) else "/") + coin
        return await interaction.response.send_message(f"`{cmd}` only works inside a ticket.", ephemeral=True)
    if c["staff_only"] and not tickets.is_staff(interaction.user) and not test and not linked:
        return await interaction.response.send_message("Only staff can make payment requests.", ephemeral=True)
    try:
        usd_d = Decimal(str(usd)).quantize(Decimal("0.01"))
    except Exception:
        return await interaction.response.send_message("That's not a valid amount.", ephemeral=True)
    if not linked and (usd_d < Decimal(str(c["min_usd"])) or usd_d > Decimal(str(c["max_usd"]))):
        return await interaction.response.send_message(f"Amounts must be between ${c['min_usd']:,g} and ${c['max_usd']:,g}.", ephemeral=True)
    await interaction.response.defer(thinking=True)
    try:
        price = await usd_price(coin)
    except Exception as e:
        print(f"Crypto: {coin.upper()} request failed: {e}")
        await ui.notify_error(m.bot, f"crypto-invoice:{guild.id}:{coin}", f"crypto invoice price fetch for {coin.upper()} in {guild.name}", e)
        return await interaction.followup.send(f"❌ {str(e)[:300]}. Try again in a minute.")
    taken = {o["units"] for o in orders().values() if o["coin"] == coin and o["status"] in ("pending", "seen", "expired")}
    try:
        units = make_amount(coin, usd_d, price, taken)
    except RuntimeError as e:
        return await interaction.followup.send(f"❌ {e}")
    now = time.time()
    oid = "".join(random.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(8))
    o = {"id": oid, "guild": guild.id, "channel": interaction.channel.id, "message": None, "coin": coin,
         "usd": f"{usd_d:.2f}", "price": float(price), "units": units, "address": addr,
         "need": max(1, int(c["confirmations"].get(coin) or COINS[coin]["confs"])),
         "created": now, "expires": now + max(5, int(c["timeout"])) * 60, "status": "pending", "confs": 0, "txid": None,
         "known": [], "by": interaction.user.id, "for": t["user"] if t else interaction.user.id,
         "test": bool(test), "shop": shop_order, "robux": robux_order, "limited": limited_order, "sub": sub_order}
    orders()[oid] = o
    m.store.save()
    view = order_embed(o)
    if o["for"] != interaction.user.id:
        view = ui.lead(view, f"<@{o['for']}>")
    msg = await interaction.followup.send(view=view, wait=True,
                                          allowed_mentions=discord.AllowedMentions(users=True))
    o["message"] = msg.id
    m.store.save()
    print(f"Crypto: {'TEST ' if test else ''}{coin.upper()} request {oid} for ${o['usd']} ({fmt(coin, units)}) in {guild.name}.")


async def create_giveaway_invoice(guild, channel, host_id: int, winner_id: int, coin: str, usd, address: str, giveaway_id: int):
    c = cfg(guild.id)
    try:
        usd_d = Decimal(str(usd)).quantize(Decimal("0.01"))
    except Exception:
        return None
    try:
        price = await usd_price(coin)
    except Exception as e:
        print(f"Crypto: {coin.upper()} giveaway invoice failed: {e}")
        await ui.notify_error(m.bot, f"crypto-giveaway-invoice:{guild.id}:{coin}", f"crypto giveaway invoice price fetch for {coin.upper()} in {guild.name}", e)
        return None
    taken = {o["units"] for o in orders().values() if o["coin"] == coin and o["status"] in ("pending", "seen", "expired")}
    try:
        units = make_amount(coin, usd_d, price, taken)
    except RuntimeError as e:
        print(f"Crypto: {coin.upper()} giveaway invoice failed: {e}")
        return None
    now = time.time()
    oid = "".join(random.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(8))
    o = {"id": oid, "guild": guild.id, "channel": channel.id if channel else 0, "message": None, "coin": coin,
         "usd": f"{usd_d:.2f}", "price": float(price), "units": units, "address": address,
         "need": max(1, int(c["confirmations"].get(coin) or COINS[coin]["confs"])),
         "created": now, "expires": now + max(5, int(c["timeout"])) * 60, "status": "pending", "confs": 0, "txid": None,
         "known": [], "by": winner_id, "for": host_id,
         "test": False, "shop": None, "robux": None, "limited": None, "sub": None, "giveaway": giveaway_id}
    orders()[oid] = o
    m.store.save()
    msg = None
    host = guild.get_member(host_id) or m.bot.get_user(host_id)
    if host is not None:
        try:
            msg = await host.send(view=order_embed(o))
        except discord.HTTPException:
            msg = None
    if msg is None and channel is not None:
        try:
            msg = await channel.send(view=ui.lead(order_embed(o), f"<@{host_id}>"),
                                     allowed_mentions=discord.AllowedMentions(users=True))
        except discord.HTTPException:
            msg = None
    if msg is not None:
        o["channel"] = msg.channel.id
        o["message"] = msg.id
        m.store.save()
    print(f"Crypto: giveaway invoice {oid} for ${o['usd']} ({fmt(coin, units)} {coin.upper()}) to {address} in {guild.name}.")
    return o


async def _update_message(o, *, finished=False):
    guild = m.bot.get_guild(o["guild"])
    ch = guild.get_channel_or_thread(o["channel"]) if guild else None
    if ch is None and o.get("channel"):
        ch = m.bot.get_channel(o["channel"])
    if ch is None and o.get("channel") and o.get("message"):
        try:
            ch = await m.bot.fetch_channel(o["channel"])
        except discord.HTTPException:
            ch = None
    if ch is None or not o.get("message"):
        return ch
    try:
        await ch.get_partial_message(o["message"]).edit(view=order_embed(o))
    except discord.HTTPException:
        pass
    return ch


async def _confirmed(o, by=None):
    if o.get("status") == "cancelled":
        return
    linked = linked_order(o)
    if (o.get("shop") or o.get("robux") or o.get("limited") or o.get("sub")) and (linked is None or linked.get("status") != "pending"):
        return
    ch = await _update_message(o, finished=True)
    info = COINS[o["coin"]]
    late = " (paid after the timer, at the original locked price)" if o.get("late") else ""
    if o.get("test"):
        tx_line = "transaction; test order, no real transaction"
    elif o.get("manual"):
        tx_line = f"transaction; marked paid by staff <@{o['manual_by']}>" if o.get("manual_by") else "transaction; marked paid by staff"
    else:
        tx_line = f"transaction; [view on explorer]({info['tx'].format(o['txid'])})"
    desc = (f"received; **{fmt(o['coin'], o.get('got', o['units']))} {o['coin'].upper()}** (${o['usd']}){late}\n"
            f"confirmations; {o['confs']}/{o['need']}\n" + tx_line)
    footer = f"test order {o['id']} // not a real payment" if o.get("test") else f"order {o['id']}"
    view = _card("✅ payment confirmed", desc, accent=style.semantic(0x57F287), footer=footer)
    if ch:
        try:
            await ch.send(view=ui.lead(view, " ".join(dict.fromkeys([f"<@{o['for']}>", f"<@{o['by']}>"]))),
                          allowed_mentions=discord.AllowedMentions(users=True))
        except discord.HTTPException:
            pass
    guild = m.bot.get_guild(o["guild"])
    log_id = cfg(o["guild"])["log_channel"] if guild else None
    log = guild.get_channel(log_id) if guild and log_id and not o.get("test") else None
    if log:
        extra = f"\nconfirmed by; {by.mention}" if by else ""
        log_view = _card("✅ payment confirmed",
                         desc + f"\nchannel; <#{o['channel']}>\nrequested by; <@{o['by']}>\nfor; <@{o['for']}>" + extra,
                         accent=style.semantic(0x57F287), footer=footer)
        try:
            await log.send(view=log_view)
        except discord.HTTPException:
            pass
    if o.get("shop"):
        import shop
        asyncio.create_task(shop.on_paid(o["guild"], o["shop"], o["coin"].upper(), by=by, test=bool(o.get("test"))))
    if o.get("sub"):
        import shop
        asyncio.create_task(shop.on_paid(o["guild"], o["sub"], o["coin"].upper(), by=by, test=bool(o.get("test"))))
    if o.get("robux"):
        import robuxshop
        asyncio.create_task(robuxshop.on_paid(o["guild"], o["robux"], o["coin"].upper(), by=by, test=bool(o.get("test"))))
    if o.get("limited"):
        import limiteds
        asyncio.create_task(limiteds.on_paid(o["guild"], o["limited"], o["coin"].upper(), by=by, test=bool(o.get("test"))))
    if o.get("giveaway"):
        import giveaways
        asyncio.create_task(giveaways.on_invoice_paid(o))
    if not o.get("test") and not o.get("giveaway") and not (o.get("shop") or o.get("sub") or o.get("robux") or o.get("limited")) and not o.get("logged"):
        o["logged"] = True
        m.store.save()
        if guild is not None:
            try:
                import shop
                await shop.record_spend(guild, int(o["for"]), float(o["usd"]))
            except Exception as ex:
                print(f"Crypto: spend for invoice {o['id']} failed: {ex!r}")
            if ch is not None:
                try:
                    import vouch
                    await vouch.prompt_for_order(guild, {"id": o["id"], "user": int(o["for"])}, ch)
                except Exception as ex:
                    print(f"Crypto: vouch prompt for invoice {o['id']} failed: {ex!r}")
    print(f"Crypto: {'TEST ' if o.get('test') else ''}order {o['id']} confirmed ({o['coin'].upper()} {fmt(o['coin'], o.get('got', o['units']))}, tx {o['txid']}).")


async def check_once():
    now = time.time()
    live = [o for o in orders().values() if not o.get("test") and (o["status"] in ("pending", "seen")
            or (o["status"] == "expired" and now < o["expires"] + GRACE))]
    by_addr = {}
    for o in live:
        by_addr.setdefault((o["coin"], o["address"]), []).append(o)
    for (coin, addr), group in by_addr.items():
        try:
            txs = await READERS[coin](addr)
        except Exception as e:
            print(f"Crypto: couldn't check {coin.upper()} address ({str(e)[:120]}). Trying again in 30s.")
            continue
        claimed = {o.get("txid") for o in orders().values() if o.get("txid")}
        changed = set()
        for o in group:
            if o.get("txid") and o["txid"] in txs:
                confs = txs[o["txid"]]["confs"]
                if confs != o["confs"]:
                    o["confs"] = confs
                    changed.add(o["id"])
        waiting = [o for o in group if not o.get("txid")]
        for txid, tx in txs.items():
            if txid in claimed:
                continue
            when = tx.get("time")
            fresh = [o for o in waiting if txid not in o["known"] and not o.get("txid")
                     and (when is None or when >= o["created"] - 600)]
            match = next((o for o in fresh if tx["units"] == o["units"]), None)
            if match is None and len(fresh) == 1 and fresh[0]["units"] <= tx["units"] <= fresh[0]["units"] * 105 // 100:
                match = fresh[0]
            if match is None:
                if len(fresh) == 1 and 0 < tx["units"] < fresh[0]["units"] and not fresh[0].get("note"):
                    o = fresh[0]
                    o["note"] = (f"received {fmt(coin, tx['units'])} {coin.upper()}, which is less than the amount asked. "
                                 f"staff need to sort this out by hand.")
                    changed.add(o["id"])
                continue
            match.update(txid=txid, got=tx["units"], confs=tx["confs"], late=match["status"] == "expired")
            match["status"] = "seen"
            claimed.add(txid)
            changed.add(match["id"])
        for o in group:
            if o.get("txid") and o["confs"] >= o["need"] and o["status"] != "confirmed":
                o["status"] = "confirmed"
                m.store.save()
                await _confirmed(o)
                changed.discard(o["id"])
            elif o["status"] == "pending" and now > o["expires"]:
                o["status"] = "expired"
                changed.add(o["id"])
            elif o["id"] in changed:
                pass
        for o in group:
            if o["id"] in changed:
                await _update_message(o)
        if changed:
            m.store.save()
        await asyncio.sleep(1)
    old = [k for k, o in orders().items() if o["status"] in ("confirmed", "cancelled", "expired") and now - o["created"] > 30 * 86400]
    for k in old:
        orders().pop(k, None)
    if old:
        m.store.save()


async def confirm_test(interaction: discord.Interaction, order_id: str = None):
    if interaction.user.id not in TESTERS:
        return await interaction.response.send_message("You can't use this.", ephemeral=True)
    mine = [o for o in orders().values() if o.get("test") and o["status"] in ("pending", "seen", "expired")
            and o["guild"] == getattr(interaction.guild, "id", None)]
    if order_id:
        o = next((x for x in mine if x["id"] == order_id.strip().lower()), None)
    else:
        here = [x for x in mine if x["channel"] == interaction.channel.id]
        o = max(here or mine, key=lambda x: x["created"], default=None)
    if o is None:
        return await interaction.response.send_message("No open test order found. Make one with /testpay.", ephemeral=True)
    await interaction.response.send_message(f"Confirming test order `{o['id']}`…", ephemeral=True)
    o["status"], o["confs"], o["got"] = "seen", 0, o["units"]
    await _update_message(o)
    for n in range(1, o["need"] + 1):
        await asyncio.sleep(2 if o["need"] <= 3 else 1)
        o["confs"] = n
        if n < o["need"]:
            await _update_message(o)
    o["status"] = "confirmed"
    m.store.save()
    await _confirmed(o)


def slash_commands(guild_id: int) -> list:
    from discord import app_commands
    out = []
    c = cfg(guild_id)
    for coin, info in COINS.items():
        if not (c["addresses"].get(coin) or "").strip():
            continue

        def make(coin=coin, info=info):
            @app_commands.describe(usd="How many US dollars, e.g. 50")
            async def callback(interaction: discord.Interaction, usd: app_commands.Range[float, 0.5, 1000000.0]):
                await create_request(interaction, coin, usd)
            return app_commands.Command(name=coin, description=f"Ask for a payment in {info['name']} ({coin.upper()}), in USD",
                                        callback=callback)
        out.append(make())

    coin_choices = [app_commands.Choice(name=f"{i['name']} ({k.upper()})", value=k) for k, i in COINS.items()]

    @app_commands.describe(coin="Which coin", usd="How many US dollars")
    @app_commands.choices(coin=coin_choices)
    async def testpay(interaction: discord.Interaction, coin: app_commands.Choice[str], usd: app_commands.Range[float, 0.5, 1000000.0]):
        await create_request(interaction, coin.value, usd, test=True)

    @app_commands.describe(order_id="Order code (optional, defaults to the newest test order here)")
    async def confirm(interaction: discord.Interaction, order_id: str = None):
        await confirm_test(interaction, order_id)

    admin_only = discord.Permissions(administrator=True)
    for name, desc, cb in (("testpay", "Make a test payment request (labeled as a test order)", testpay),
                           ("confirm", "Confirm your newest test order", confirm)):
        cmd = app_commands.Command(name=name, description=desc, callback=cb)
        cmd.default_permissions = admin_only
        out.append(cmd)
    return out


class _PrefixShim:
    def __init__(self, ctx):
        self.ctx, self.guild, self.channel, self.user = ctx, ctx.guild, ctx.channel, ctx.author
        self.response, self.followup = self, self

    async def send_message(self, text, ephemeral=False, **kw):
        await m.err(self.ctx, text, title="crypto")

    async def defer(self, **kw):
        pass

    async def send(self, content=None, view=None, wait=False, allowed_mentions=None, **kw):
        if view is None:
            return await m.err(self.ctx, (content or "").lstrip("❌ "), title="crypto")
        if content:
            view = ui.lead(view, content)
        return await self.ctx.send(view=view, allowed_mentions=allowed_mentions)


def _usd(text: str):
    try:
        return float(str(text).replace("$", "").replace(",", "").strip())
    except ValueError:
        return None


class Crypto(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        if not self.watcher.is_running():
            self.watcher.start()

    def cog_unload(self):
        self.watcher.cancel()

    @tasks.loop(seconds=30)
    async def watcher(self):
        try:
            await check_once()
        except Exception as e:
            import traceback
            traceback.print_exception(type(e), e, e.__traceback__)
            await ui.notify_error(m.bot, "crypto-watcher", "crypto payment watcher", e)

    @watcher.before_loop
    async def _wait(self):
        await m.bot.wait_until_ready()

    async def _prefix(self, ctx, coin, amount):
        usd = _usd(amount) if amount else None
        if usd is None or usd <= 0:
            return await m.err(ctx, f"usage; `{m.PREFIX}{coin} 50` (dollars)", title="crypto")
        await create_request(_PrefixShim(ctx), coin, usd)

    @commands.command(name="btc")
    @commands.guild_only()
    async def btc_cmd(self, ctx, amount: str = None):
        await self._prefix(ctx, "btc", amount)

    @commands.command(name="ltc")
    @commands.guild_only()
    async def ltc_cmd(self, ctx, amount: str = None):
        await self._prefix(ctx, "ltc", amount)

    @commands.command(name="eth")
    @commands.guild_only()
    async def eth_cmd(self, ctx, amount: str = None):
        await self._prefix(ctx, "eth", amount)

    @commands.command(name="sol")
    @commands.guild_only()
    async def sol_cmd(self, ctx, amount: str = None):
        await self._prefix(ctx, "sol", amount)

    @commands.command(name="cryptoset")
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def cryptoset_cmd(self, ctx, coin: str, address: str = ""):
        coin = coin.lower()
        if coin not in COINS:
            return await m.err(ctx, "coins: btc, ltc, eth, sol", title="crypto")
        c = cfg(ctx.guild.id)
        if address.lower() in ("", "off", "none", "remove"):
            c["addresses"][coin] = ""
        elif not valid_address(coin, address):
            return await m.err(ctx, f"that doesn't look like a {COINS[coin]['name']} address.", title="crypto")
        else:
            c["addresses"][coin] = address.strip()
        m.store.save()
        import tickets
        problem = await tickets.sync_guild(ctx.guild)
        try:
            await ctx.message.delete()
        except discord.HTTPException:
            pass
        if problem:
            return await m.err(ctx, problem, title="crypto")
        await m.ok(ctx, f"`/{coin}` is {'ready' if c['addresses'][coin] else 'turned off'}.", title="crypto")
