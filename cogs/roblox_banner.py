import io
import os
import random
import re
import time

import aiohttp
import discord
from discord.ext import commands

import roblox as R
import ui

m = None
MAX_BYTES = 8_000_000
COOLDOWN = 600
CODE_HOURS = 2
PENDING_DIR = os.path.join(R.BG_DIR, "pending")


def links() -> dict:
    return m.store.data.setdefault("roblox_links", {})


def bcfg() -> dict:
    c = m.store.data.setdefault("roblox_banners", {})
    c.setdefault("review", {})
    c.setdefault("pending", {})
    c.setdefault("codes", {})
    c.setdefault("last", {})
    return c


def linked_id(discord_id: int):
    x = links().get(str(discord_id))
    return int(x["id"]) if x else None


def is_staff(member) -> bool:
    import owners
    p = getattr(member, "guild_permissions", None)
    return bool(p and (p.administrator or p.manage_guild or p.manage_messages)) or owners.is_helper(member)


def is_booster(member) -> bool:
    return getattr(member, "premium_since", None) is not None


def boosting_anywhere(user_id: int) -> bool:
    for g in m.bot.guilds:
        mem = g.get_member(user_id)
        if mem is not None and is_booster(mem):
            return True
    return False


def save_picture(data: bytes, path: str):
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    im.load()
    if getattr(im, "is_animated", False):
        im.seek(0)
    im = im.convert("RGB")
    if im.width < 300 or im.height < 120:
        raise ValueError("too small")
    im.thumbnail((1600, 1600))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im.save(path, "JPEG", quality=90)


async def roblox_about(uid: int):
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8, connect=5)) as s:
            async with s.get(f"https://users.roblox.com/v1/users/{uid}", headers={"Accept": "application/json"}) as r:
                if r.status != 200:
                    return None
                return (await r.json(content_type=None)).get("description") or ""
    except Exception:
        return None


def new_code() -> str:
    return "xdlol-" + "".join(random.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(6))


class VerifyView(discord.ui.LayoutView):
    def __init__(self, author_id, target, picture, cog, card=None):
        super().__init__(timeout=CODE_HOURS * 3600)
        self.author_id, self.target, self.picture, self.cog = author_id, target, picture, cog
        self.message = None
        if card is not None:
            for item in list(card.children):
                card.remove_item(item)
                self.add_item(item)
        self.done_btn = discord.ui.Button(label="i added it", style=discord.ButtonStyle.success)
        self.cancel_btn = discord.ui.Button(label="cancel", style=discord.ButtonStyle.secondary)
        self.done_btn.callback = self.done
        self.cancel_btn.callback = self.cancel
        self.add_item(discord.ui.ActionRow(self.done_btn, self.cancel_btn))

    async def interaction_check(self, interaction):
        if interaction.user.id != self.author_id:
            await interaction.response.send_message("this isn't your banner.", ephemeral=True)
            return False
        return True

    async def done(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        code = (bcfg()["codes"].get(str(self.author_id)) or {}).get("code")
        about = await roblox_about(self.target["id"])
        if about is None:
            return await interaction.followup.send("roblox didn't answer. press it again in a few seconds.", ephemeral=True)
        if not code or code.lower() not in about.lower():
            return await interaction.followup.send(
                f"i can't see `{code}` in @{self.target['name']}'s about yet. save it on roblox, wait a few seconds and press again.",
                ephemeral=True)
        links()[str(self.author_id)] = {"id": self.target["id"], "name": self.target["name"], "at": time.time()}
        bcfg()["codes"].pop(str(self.author_id), None)
        m.store.save()
        for b in (self.done_btn, self.cancel_btn):
            b.disabled = True
        try:
            await interaction.message.edit(view=self)
        except discord.HTTPException:
            pass
        await interaction.followup.send(f"done, @{self.target['name']} is linked to you. you can take the code out of your about now.",
                                        ephemeral=True)
        await self.cog.submit(interaction.channel, interaction.user, interaction.guild, self.target, self.picture)
        self.stop()

    async def cancel(self, interaction):
        for b in (self.done_btn, self.cancel_btn):
            b.disabled = True
        await interaction.response.edit_message(view=self)
        self.stop()


class ReviewButton(discord.ui.DynamicItem[discord.ui.Button], template=r"rbn:(?P<act>ok|no):(?P<rid>[a-z0-9]{8})"):
    def __init__(self, act: str, rid: str):
        super().__init__(discord.ui.Button(label="approve" if act == "ok" else "deny",
                                           style=discord.ButtonStyle.success if act == "ok" else discord.ButtonStyle.danger,
                                           custom_id=f"rbn:{act}:{rid}"))
        self.act, self.rid = act, rid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], match["rid"])

    async def callback(self, interaction: discord.Interaction):
        if not is_staff(interaction.user):
            return await interaction.response.send_message("only staff can review banners.", ephemeral=True)
        req = bcfg()["pending"].pop(self.rid, None)
        if req is None:
            return await interaction.response.send_message("someone already handled this one.", ephemeral=True)
        src = os.path.join(PENDING_DIR, f"{self.rid}.jpg")
        ok = self.act == "ok"
        note = ""
        if ok:
            try:
                os.makedirs(R.BG_DIR, exist_ok=True)
                os.replace(src, os.path.join(R.BG_DIR, f"{req['roblox_id']}.jpg"))
            except OSError as e:
                note = f" (couldn't save it: {e})"
                ok = False
        else:
            try:
                os.remove(src)
            except OSError:
                pass
        m.store.save()
        view = ui.card("banner request", f"<@{req['user']}> wants this on `@{req['roblox_name']}`'s card\n-# roblox id {req['roblox_id']}",
                       kind="ok" if ok else "err",
                       footer=f"{'approved' if ok else 'denied'} by {interaction.user}" + note)
        await interaction.response.edit_message(view=view, attachments=[])
        user = interaction.client.get_user(req["user"])
        if user:
            await m.try_dm(user, (f"your banner for @{req['roblox_name']} was approved. see it with `{m.PREFIX}roblox {req['roblox_name']}`."
                                  if ok else f"your banner for @{req['roblox_name']} wasn't approved."))
        print(f"Roblox banner {self.rid} for @{req['roblox_name']} {'approved' if ok else 'denied'} by {interaction.user}.")


class BannerCommands:

    @commands.Cog.listener("on_member_update")
    async def banner_boost_check(self, before, after):
        if before.premium_since is None or after.premium_since is not None:
            return
        rid = linked_id(after.id)
        path = R.background_of(rid) if rid else None
        if not path or boosting_anywhere(after.id) or is_staff(after):
            return
        try:
            os.remove(path)
        except OSError:
            return
        print(f"Roblox banner for {after} taken off (stopped boosting).")
        await m.try_dm(after, f"your roblox card banner came off because you stopped boosting **{after.guild.name}**. "
                              f"boost again and use `{m.PREFIX}roblox banner` to put it back.")

    async def submit(self, channel, author, guild, target, picture: bytes):
        c = bcfg()
        review_id = c["review"].get(str(guild.id)) if guild else None
        review = guild.get_channel(review_id) if review_id else None
        c["last"][str(author.id)] = time.time()
        if review is None:
            try:
                await self.bot.loop.run_in_executor(None, save_picture, picture, os.path.join(R.BG_DIR, f"{target['id']}.jpg"))
            except Exception:
                return await channel.send(view=ui.card("roblox banner",
                                          "that isn't a picture i can read (png, jpg, webp or gif, at least 300×120).", kind="err"))
            m.store.save()
            return await channel.send(view=ui.card("roblox banner",
                                      f"done. your banner is on `{m.PREFIX}roblox {target['name']}` now."
                                      "\n-# it doesn't show while you have the gold card"))
        rid = "".join(random.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(8))
        path = os.path.join(PENDING_DIR, f"{rid}.jpg")
        try:
            await self.bot.loop.run_in_executor(None, save_picture, picture, path)
        except Exception:
            return await channel.send(view=ui.card("roblox banner",
                                      "that isn't a picture i can read (png, jpg, webp or gif, at least 300×120).", kind="err"))
        c["pending"][rid] = {"user": author.id, "roblox_id": target["id"], "roblox_name": target["name"],
                             "guild": guild.id, "at": time.time()}
        m.store.save()
        v = discord.ui.LayoutView(timeout=None)
        card = ui.card("banner request", f"{author.mention} wants this on `@{target['name']}`'s card\n-# roblox id {target['id']}",
                       image="attachment://banner.jpg")
        for item in list(card.children):
            card.remove_item(item)
            v.add_item(item)
        v.add_item(ReviewButton("ok", rid))
        v.add_item(ReviewButton("no", rid))
        try:
            await review.send(view=v, file=discord.File(path, filename="banner.jpg"),
                              allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            c["pending"].pop(rid, None)
            await self.bot.loop.run_in_executor(None, save_picture, picture, os.path.join(R.BG_DIR, f"{target['id']}.jpg"))
            m.store.save()
            return await channel.send(view=ui.card("roblox banner",
                                      "i couldn't post in the review channel, so it's on your card now."))
        await channel.send(view=ui.card("roblox banner", "sent to staff. i'll dm you when it's approved."))

    async def banner_cmd(self, ctx, args: str):
        parts = args.split()
        sub = parts[0].lower() if parts else ""
        usage = (f"{m.PREFIX}roblox banner <your roblox user> + attach a picture\n"
                 f"{m.PREFIX}roblox banner reset // unlink")
        c = bcfg()

        if sub in ("reset", "off", "clear", "none"):
            rid = linked_id(ctx.author.id)
            path = R.background_of(rid) if rid else None
            if not path:
                return await m.err(ctx, "you don't have a banner on.", title="roblox banner")
            os.remove(path)
            return await m.ok(ctx, "your banner is off.", title="roblox banner")

        if sub == "unlink":
            if not links().pop(str(ctx.author.id), None):
                return await m.err(ctx, "you haven't linked a roblox account.", title="roblox banner")
            m.store.save()
            return await m.ok(ctx, "forgot your roblox account. your banner stays until someone resets it.", title="roblox banner")

        if sub == "remove":
            if not is_staff(ctx.author):
                return await m.err(ctx, "only staff can take other people's banners off.", title="roblox banner")
            try:
                t = await R.rank_target(" ".join(parts[1:]))
            except Exception:
                return await m.err(ctx, "give a roblox user or id.", title="roblox banner", usage=f"{m.PREFIX}roblox banner remove <user>")
            path = R.background_of(t["id"])
            if not path:
                return await m.err(ctx, f"`@{t['name']}` doesn't have a banner.", title="roblox banner")
            os.remove(path)
            return await m.ok(ctx, f"took `@{t['name']}`'s banner off.", title="roblox banner")

        if sub == "review":
            if not ctx.author.guild_permissions.administrator:
                return await m.err(ctx, "only admins can set where banners get reviewed.", title="roblox banner")
            ch = ctx.message.channel_mentions[0] if ctx.message.channel_mentions else None
            if ch is None and (len(parts) < 2 or parts[1].lower() not in ("off", "none")):
                return await m.err(ctx, "mention a channel, or `off` to put banners on straight away.", title="roblox banner",
                                   usage=f"{m.PREFIX}roblox banner review #channel // off")
            if ch:
                c["review"][str(ctx.guild.id)] = ch.id
            else:
                c["review"].pop(str(ctx.guild.id), None)
            m.store.save()
            return await m.ok(ctx, f"new banners wait for approval in {ch.mention}." if ch else "new banners go on straight away now.",
                              title="roblox banner")

        if not is_booster(ctx.author) and not is_staff(ctx.author):
            return await m.err(ctx, "custom banners are a perk for people boosting the server. boost, then try again.",
                               title="roblox banner")
        url = None
        if parts and re.match(r"https?://", parts[-1]):
            url, parts = parts[-1].strip("<>"), parts[:-1]
        elif ctx.message.attachments:
            url = ctx.message.attachments[0].url
        mine = links().get(str(ctx.author.id))
        if not parts and not mine:
            return await m.err(ctx, "give your roblox username and attach a picture.", title="roblox banner", usage=usage)
        if not url:
            return await m.err(ctx, "attach the picture (or paste a link to it).", title="roblox banner", usage=usage)
        wait = COOLDOWN - (time.time() - c["last"].get(str(ctx.author.id), 0))
        if wait > 0 and not is_staff(ctx.author):
            return await m.err(ctx, f"you changed your banner recently. try again in {int(wait // 60) + 1} min.", title="roblox banner")
        try:
            async with ctx.typing():
                target = await R.rank_target(" ".join(parts)) if parts else {"id": int(mine["id"]), "name": mine["name"]}
                picture = await R.download(url)
        except R.NotFound:
            return await m.err(ctx, f"no roblox account called `{' '.join(parts)[:40]}`.", title="roblox banner")
        except Exception as e:
            print(f"roblox banner lookup failed: {e!r}")
            return await m.err(ctx, "couldn't reach roblox. try again in a bit.", title="roblox banner")
        if not picture:
            return await m.err(ctx, "couldn't download that picture.", title="roblox banner")
        if len(picture) > MAX_BYTES:
            return await m.err(ctx, "that picture is too big (max 8 mb).", title="roblox banner")

        owner_of = {int(v["id"]): k for k, v in links().items()}
        if owner_of.get(int(target["id"])) not in (None, str(ctx.author.id)) and not is_staff(ctx.author):
            return await m.err(ctx, f"`@{target['name']}` is linked to someone else.", title="roblox banner")
        if linked_id(ctx.author.id) == int(target["id"]):
            return await self.submit(ctx.channel, ctx.author, ctx.guild, target, picture)

        code_rec = c["codes"].get(str(ctx.author.id))
        if not code_rec or code_rec.get("rid") != target["id"] or time.time() - code_rec.get("at", 0) > CODE_HOURS * 3600:
            code_rec = {"code": new_code(), "rid": target["id"], "at": time.time()}
            c["codes"][str(ctx.author.id)] = code_rec
            m.store.save()
        card = ui.card("roblox banner // prove it's yours",
                       f"put this in **@{target['name']}**'s roblox About, save it, then press **i added it**:\n\n"
                       f"```{code_rec['code']}```\n"
                       f"roblox.com → your profile → edit About. you can take it out again once you're linked.",
                       footer=f"the code works for {CODE_HOURS} hours // only needed once")
        view = VerifyView(ctx.author.id, target, picture, self, card=card)
        view.message = await m.safe_send(ctx, view=view)
