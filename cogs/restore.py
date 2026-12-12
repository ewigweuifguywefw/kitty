import asyncio
import re
import time
from datetime import timedelta

import discord
from discord.ext import commands

import ui

m = None
KEEP_SECONDS = 24 * 3600
BOT_BAN_REASONS = ("antinuke", "auto-ban", "antispam", "antiraid")


def deleted(guild_id: int) -> list:
    return m.store.guild(guild_id).setdefault("deleted_channels", [])


def _prune(guild_id: int):
    lst = deleted(guild_id)
    cut = time.time() - KEEP_SECONDS
    lst[:] = [x for x in lst if x["at"] > cut][-300:]


def snapshot(ch) -> dict:
    snap = {"id": ch.id, "name": ch.name, "kind": str(ch.type), "position": ch.position, "at": time.time(),
            "category": ch.category_id, "category_name": ch.category.name if getattr(ch, "category", None) else None,
            "by": None, "overwrites": []}
    for target, ow in ch.overwrites.items():
        allow, deny = ow.pair()
        snap["overwrites"].append({"id": target.id, "role": isinstance(target, discord.Role),
                                   "allow": allow.value, "deny": deny.value})
    for attr in ("topic", "nsfw", "slowmode_delay", "bitrate", "user_limit", "rtc_region", "default_auto_archive_duration"):
        v = getattr(ch, attr, None)
        if v is not None:
            snap[attr] = str(v) if attr == "rtc_region" else v
    return snap


async def who_did(guild, action, target_id, within=30):
    try:
        async for e in guild.audit_logs(limit=25, action=action):
            if (discord.utils.utcnow() - e.created_at).total_seconds() > within + 60:
                break
            if getattr(e, "_target_id", None) == target_id or getattr(e.target, "id", None) == target_id:
                return e.user_id
    except (discord.Forbidden, discord.HTTPException):
        pass
    return None


async def recent_bans(guild, minutes: int, only_user: int = None) -> list:
    after = discord.utils.utcnow() - timedelta(minutes=minutes)
    out, seen = [], set()
    async for e in guild.audit_logs(limit=None, action=discord.AuditLogAction.ban, after=after):
        target = e.target
        tid = getattr(target, "id", None) or getattr(e, "_target_id", None)
        if not tid or tid in seen:
            continue
        seen.add(tid)
        reason = (e.reason or "").lower()
        if e.user_id == m.bot.user.id and any(w in reason for w in BOT_BAN_REASONS):
            continue
        if only_user and e.user_id != only_user:
            continue
        out.append((target if isinstance(target, (discord.User, discord.Member)) else discord.Object(id=tid), e.user_id, e.reason))
    return out


def recent_channels(guild, minutes: int, only_user: int = None) -> list:
    cut = time.time() - minutes * 60
    gone = {c.id for c in getattr(guild, "channels", [])}
    rows = [x for x in deleted(guild.id) if x["at"] >= cut and x["id"] not in gone and not x.get("restored_as")]
    if only_user:
        rows = [x for x in rows if x.get("by") == only_user]
    return rows


async def unban_all(guild, bans, why: str):
    done, failed = [], []
    for user, _, _ in bans:
        try:
            await guild.unban(user, reason=f"Antinuke restore: {why}")
            done.append(user)
        except discord.NotFound:
            pass
        except discord.HTTPException:
            failed.append(user)
        await asyncio.sleep(0.4)
    return done, failed


async def rebuild(guild, rows, why: str):
    made, failed = [], []
    new_ids = {}
    order = sorted(rows, key=lambda x: (x["kind"] != "category", x["position"]))
    for snap in order:
        ow = {}
        for o in snap["overwrites"]:
            target = guild.get_role(o["id"]) if o["role"] else guild.get_member(o["id"])
            if target is None and o["role"]:
                continue
            target = target or discord.Object(id=o["id"])
            ow[target] = discord.PermissionOverwrite.from_pair(discord.Permissions(o["allow"]), discord.Permissions(o["deny"]))
        cat = None
        if snap.get("category"):
            cid = new_ids.get(snap["category"], snap["category"])
            cat = guild.get_channel(cid)
            if cat is None and snap.get("category_name"):
                cat = discord.utils.get(guild.categories, name=snap["category_name"])
        reason = f"Antinuke restore: {why}"
        try:
            kind = snap["kind"]
            if kind == "category":
                ch = await guild.create_category(snap["name"], overwrites=ow, position=snap["position"], reason=reason)
            elif kind == "voice":
                ch = await guild.create_voice_channel(snap["name"], category=cat, overwrites=ow, position=snap["position"],
                                                      bitrate=min(snap.get("bitrate") or 64000, guild.bitrate_limit),
                                                      user_limit=snap.get("user_limit") or 0, reason=reason)
            elif kind == "stage_voice":
                ch = await guild.create_stage_channel(snap["name"], category=cat, overwrites=ow, position=snap["position"], reason=reason)
            elif kind == "forum":
                ch = await guild.create_forum(snap["name"], category=cat, overwrites=ow, position=snap["position"],
                                              topic=snap.get("topic") or None, nsfw=bool(snap.get("nsfw")), reason=reason)
            else:
                ch = await guild.create_text_channel(snap["name"], category=cat, overwrites=ow, position=snap["position"],
                                                     topic=snap.get("topic") or None, nsfw=bool(snap.get("nsfw")),
                                                     slowmode_delay=snap.get("slowmode_delay") or 0, reason=reason)
            new_ids[snap["id"]] = ch.id
            snap["restored_as"] = ch.id
            made.append(ch)
            try:
                m.remap_channel(snap["id"], ch.id)
            except Exception as ex:
                print(f"Restore: couldn't update settings for #{snap['name']}: {ex!r}")
        except discord.HTTPException as ex:
            failed.append((snap["name"], ex.text or str(ex)))
        await asyncio.sleep(0.5)
    m.store.save()
    return made, failed


async def undo(guild, minutes: int, only_user: int = None, why: str = "manual") -> dict:
    bans = await recent_bans(guild, minutes, only_user)
    rows = recent_channels(guild, minutes, only_user)
    unbanned, unban_failed = await unban_all(guild, bans, why)
    made, made_failed = await rebuild(guild, rows, why)
    res = {"unbanned": len(unbanned), "unban_failed": len(unban_failed), "channels": len(made),
           "channel_failed": made_failed, "made": made}
    print(f"Antinuke restore in {guild.name} ({why}): unbanned {len(unbanned)}, rebuilt {len(made)} channels"
          + (f", {len(unban_failed)} unbans failed" if unban_failed else "") + (f", {len(made_failed)} channels failed" if made_failed else ""))
    try:
        import modtools
        await modtools.log(guild, "actions", "♻️ Antinuke restore",
                           f"unbanned **{len(unbanned)}** // rebuilt **{len(made)}** channel{'s' if len(made) != 1 else ''}"
                           + (f" // only <@{only_user}>'s actions" if only_user else "") + f"\nwhy; {why}", m.GREEN)
    except Exception:
        pass
    return res


async def auto_undo(guild, nuker_id: int, what: str):
    import modtools
    an = modtools.cfg(guild.id)["antinuke"]
    if not an.get("auto_restore"):
        return
    await asyncio.sleep(3)
    await undo(guild, int(an.get("restore_minutes") or 15), nuker_id, f"antinuke caught <@{nuker_id}> ({what})")


def summary(guild, bans, rows, minutes, only_user):
    head = f"last **{minutes}** minute{'s' if minutes != 1 else ''}" + (f" // only what <@{only_user}> did" if only_user else "")
    by = {}
    for _, uid, _ in bans:
        by[uid] = by.get(uid, 0) + 1
    ban_lines = " // ".join(f"<@{u}> banned {n}" for u, n in sorted(by.items(), key=lambda kv: -kv[1])[:6])
    desc = head + "\n\n" + \
        f"**{len(bans)}** ban{'s' if len(bans) != 1 else ''} to undo" + (f"\n-# {ban_lines}" if ban_lines else "") + \
        f"\n**{len(rows)}** deleted channel{'s' if len(rows) != 1 else ''} to rebuild"
    extra = []
    if rows:
        names = ", ".join(("📁 " if r["kind"] == "category" else "#") + r["name"] for r in rows[:25])
        extra.append(("channels", names[:1024]))
    return ui.card("antinuke // restore", desc, extra, kind="err",
                   footer="messages in deleted channels can't come back // bans the bot made itself stay")


class RestoreView(discord.ui.LayoutView):
    def __init__(self, author_id, minutes, only_user, card=None):
        super().__init__(timeout=120)
        self.author_id, self.minutes, self.only_user = author_id, minutes, only_user
        self.message = None
        if card is not None:
            for item in list(card.children):
                card.remove_item(item)
                self.add_item(item)
        self.all_btn = discord.ui.Button(label="undo everything", style=discord.ButtonStyle.danger)
        self.bans_btn = discord.ui.Button(label="only unban", style=discord.ButtonStyle.secondary)
        self.chans_btn = discord.ui.Button(label="only channels", style=discord.ButtonStyle.secondary)
        self.cancel_btn = discord.ui.Button(label="cancel", style=discord.ButtonStyle.secondary)
        self.all_btn.callback = self.all_
        self.bans_btn.callback = self.bans_
        self.chans_btn.callback = self.chans_
        self.cancel_btn.callback = self.cancel_
        self.add_item(discord.ui.ActionRow(self.all_btn, self.bans_btn, self.chans_btn, self.cancel_btn))

    async def interaction_check(self, interaction):
        if interaction.user.id != self.author_id:
            await interaction.response.send_message("this isn't your restore.", ephemeral=True)
            return False
        return True

    async def _run(self, interaction, do_bans, do_channels):
        for b in (self.all_btn, self.bans_btn, self.chans_btn, self.cancel_btn):
            b.disabled = True
        await interaction.response.edit_message(view=self)
        g = interaction.guild
        why = f"{interaction.user} ({interaction.user.id}) used ,restore"
        res = {"unbanned": 0, "unban_failed": 0, "channels": 0, "channel_failed": []}
        if do_bans:
            done, failed = await unban_all(g, await recent_bans(g, self.minutes, self.only_user), why)
            res["unbanned"], res["unban_failed"] = len(done), len(failed)
        if do_channels:
            made, failed = await rebuild(g, recent_channels(g, self.minutes, self.only_user), why)
            res["channels"], res["channel_failed"] = len(made), failed
        lines = [f"unbanned; **{res['unbanned']}**" + (f" ({res['unban_failed']} failed)" if res["unban_failed"] else ""),
                 f"channels rebuilt; **{res['channels']}**"]
        for name, err in res["channel_failed"][:5]:
            lines.append(f"couldn't rebuild #{name}; {err[:80]}")
        e = ui.card("antinuke // restored", "\n".join(lines), kind="ok",
                    footer="settings that used the old channels (tickets, logs, welcome...) now point at the new ones")
        await interaction.followup.send(view=e)
        try:
            import modtools
            await modtools.log(g, "actions", "♻️ Antinuke restore", f"{interaction.user.mention} ran ,restore\n" + "\n".join(lines), m.GREEN)
        except Exception:
            pass

    async def all_(self, interaction):
        await self._run(interaction, True, True)

    async def bans_(self, interaction):
        await self._run(interaction, True, False)

    async def chans_(self, interaction):
        await self._run(interaction, False, True)

    async def cancel_(self, interaction):
        for b in (self.all_btn, self.bans_btn, self.chans_btn, self.cancel_btn):
            b.disabled = True
        await interaction.response.edit_message(view=self)
        self.stop()

    async def on_timeout(self):
        if self.message:
            for b in (self.all_btn, self.bans_btn, self.chans_btn, self.cancel_btn):
                b.disabled = True
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


def can_restore(member) -> bool:
    import owners
    return member.id == member.guild.owner_id or member.guild_permissions.administrator or owners.is_helper(member)


class Restore(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        self.bot = bot_module.bot

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        try:
            snap = snapshot(channel)
        except Exception as ex:
            return print(f"Restore: couldn't remember #{getattr(channel, 'name', '?')}: {ex!r}")
        _prune(channel.guild.id)
        deleted(channel.guild.id).append(snap)
        m.store.save()
        uid = await who_did(channel.guild, discord.AuditLogAction.channel_delete, channel.id)
        if uid:
            snap["by"] = uid
            m.store.save()

    @commands.command(name="restore", aliases=["undonuke", "antinukerestore"])
    @commands.guild_only()
    async def restore_cmd(self, ctx, *, args: str = ""):
        if not can_restore(ctx.author):
            return await m.err(ctx, "only admins can undo a nuke.", title="restore")
        me = ctx.guild.me.guild_permissions
        if not (me.ban_members and me.manage_channels and me.view_audit_log):
            return await m.err(ctx, "i need ban members, manage channels and view audit log to do this.", title="restore")
        minutes, only_user = 15, None
        for tok in args.split():
            if re.fullmatch(r"\d{1,4}m?", tok) and len(tok.rstrip("m")) <= 4:
                minutes = max(1, min(1440, int(tok.rstrip("m"))))
            elif re.fullmatch(r"<@!?\d+>|\d{15,20}", tok):
                only_user = int(re.sub(r"\D", "", tok))
        async with ctx.typing():
            try:
                bans = await recent_bans(ctx.guild, minutes, only_user)
            except discord.Forbidden:
                return await m.err(ctx, "i can't read the audit log here.", title="restore")
            rows = recent_channels(ctx.guild, minutes, only_user)
        if not bans and not rows:
            return await m.ok(ctx, f"nothing to undo in the last {minutes} minutes" + (f" from <@{only_user}>." if only_user else "."),
                              title="restore")
        view = RestoreView(ctx.author.id, minutes, only_user, card=summary(ctx.guild, bans, rows, minutes, only_user))
        view.message = await m.safe_send(ctx, view=view,
                                         allowed_mentions=discord.AllowedMentions.none())
