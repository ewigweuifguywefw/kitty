
import asyncio
import time

import discord

import ui

COLOR = 0x2B2D31
GREEN = 0x57F287
RED = 0xED4245

_store = None
_bot = None
_hub_cooldown = {}


def config(guild_id: int) -> dict:
    vm = _store.guild(guild_id).setdefault("voicemaster", {})
    vm.setdefault("enabled", False)
    vm.setdefault("hub", None)
    vm.setdefault("name", "{user}'s call")
    vm.setdefault("limit", 0)
    vm.setdefault("calls", {})
    return vm


def owner_of(channel) -> int | None:
    if channel is None or getattr(channel, "guild", None) is None:
        return None
    return config(channel.guild.id)["calls"].get(str(channel.id))


def humans(channel) -> list:
    return [m for m in channel.members if not m.bot]


def panel_view(owner: discord.Member, channel: discord.VoiceChannel) -> discord.ui.LayoutView:
    return ui.panel(
        f"🎙️ {channel.name}",
        f"Hey {owner.mention}, this is your call!\n"
        "Use the buttons below to control it. It's deleted automatically when everyone leaves.",
        rows=[
            ("🔒 Lock  ·  🔓 Unlock", "Stop new people joining, or open it back up."),
            ("✅ Allow  ·  ⛔ Block", "Let specific people in (even when locked), or keep someone out. Blocking kicks them if they're in."),
            ("✏️ Rename  ·  👥 Limit", "Change the call's name or the max number of people."),
            ("👑 Claim", "Take over the call if the owner left."),
        ],
        thumb=owner.display_avatar.url,
        footer="Only the call owner can use these buttons.",
    )


def done(text: str, ok: bool = True) -> discord.ui.LayoutView:
    return ui.card("done" if ok else "can't do that", text, kind="ok" if ok else "err")


async def edit_overwrite(channel, target, **perms):
    ow = channel.overwrites_for(target)
    for k, v in perms.items():
        setattr(ow, k, v)
    await channel.set_permissions(target, overwrite=None if ow.is_empty() else ow, reason="Join to Create controls")


class PickUsers(discord.ui.UserSelect):
    def __init__(self, mode: str):
        super().__init__(
            placeholder="Pick people to allow in" if mode == "allow" else "Pick people to block",
            min_values=1, max_values=10,
        )
        self.mode = mode

    async def callback(self, interaction: discord.Interaction):
        channel = self.view.channel
        owner_id = owner_of(channel)
        names, skipped = [], []
        for user in self.values:
            if user.bot or user.id == owner_id:
                skipped.append(user.display_name)
                continue
            if self.mode == "allow":
                await edit_overwrite(channel, user, connect=True, view_channel=True)
            else:
                await edit_overwrite(channel, user, connect=False)
                member = channel.guild.get_member(user.id)
                if member and member.voice and member.voice.channel == channel:
                    try:
                        await member.move_to(None, reason="Blocked from the call")
                    except discord.HTTPException:
                        pass
            names.append(user.mention)
        text = (f"✅ Allowed {', '.join(names)}" if self.mode == "allow" else f"⛔ Blocked {', '.join(names)}") if names else "Nobody changed."
        if skipped:
            text += f"\n(Skipped {', '.join(skipped)}: bots and the owner can't be changed.)"
        await interaction.response.edit_message(view=done(text, bool(names)))


class PickView(discord.ui.LayoutView):
    def __init__(self, channel, mode):
        super().__init__(timeout=120)
        self.channel = channel
        self.mode = mode
        self.render()

    def render(self):
        self.clear_items()
        title = "allow" if self.mode == "allow" else "block"
        body = "Who should be able to join?" if self.mode == "allow" else "Who should be kept out?"
        self.add_item(ui.container(
            discord.ui.TextDisplay(ui.heading(title)),
            ui.divider(),
            ui.text(body),
            discord.ui.ActionRow(PickUsers(self.mode)),
        ))


class RenameModal(discord.ui.Modal, title="Rename your call"):
    new_name = discord.ui.TextInput(label="New name", max_length=100, min_length=1)

    def __init__(self, channel):
        super().__init__()
        self.channel = channel
        self.new_name.default = channel.name

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        name = str(self.new_name.value).strip()
        try:
            await asyncio.wait_for(self.channel.edit(name=name, reason="Join to Create rename"), timeout=6)
        except asyncio.TimeoutError:
            return await interaction.followup.send(view=done(
                "⏳ Discord only lets a channel be renamed twice every 10 minutes. Try again in a bit.", False), ephemeral=True)
        await interaction.followup.send(view=done(f"✏️ Renamed to **{name}**"), ephemeral=True)


class LimitModal(discord.ui.Modal, title="Set a user limit"):
    limit = discord.ui.TextInput(label="Max people (0 = no limit)", max_length=2, placeholder="e.g. 5")

    def __init__(self, channel):
        super().__init__()
        self.channel = channel
        self.limit.default = str(channel.user_limit or 0)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            n = int(str(self.limit.value).strip())
            assert 0 <= n <= 99
        except (ValueError, AssertionError):
            return await interaction.response.send_message(view=done("Enter a number from 0 to 99.", False), ephemeral=True)
        await self.channel.edit(user_limit=n, reason="Join to Create limit")
        await interaction.response.send_message(view=done(f"👥 Limit set to **{n or 'no limit'}**"), ephemeral=True)


class Controls(discord.ui.LayoutView):

    def __init__(self, owner=None, channel=None):
        super().__init__(timeout=None)
        self.owner = owner
        self.channel = channel
        self.render()

    def render(self):
        self.clear_items()
        parts = []
        accent = None
        if self.owner is not None and self.channel is not None:
            cont = panel_view(self.owner, self.channel).children[0]
            parts.extend(list(cont.children))
            accent = cont.accent_colour
        lock_btn = discord.ui.Button(label="Lock", emoji="🔒", style=discord.ButtonStyle.secondary, custom_id="vm:lock")
        lock_btn.callback = self.lock
        unlock_btn = discord.ui.Button(label="Unlock", emoji="🔓", style=discord.ButtonStyle.secondary, custom_id="vm:unlock")
        unlock_btn.callback = self.unlock
        allow_btn = discord.ui.Button(label="Allow", emoji="✅", style=discord.ButtonStyle.success, custom_id="vm:allow")
        allow_btn.callback = self.allow
        block_btn = discord.ui.Button(label="Block", emoji="⛔", style=discord.ButtonStyle.danger, custom_id="vm:block")
        block_btn.callback = self.block
        rename_btn = discord.ui.Button(label="Rename", emoji="✏️", style=discord.ButtonStyle.primary, custom_id="vm:rename")
        rename_btn.callback = self.rename
        limit_btn = discord.ui.Button(label="Limit", emoji="👥", style=discord.ButtonStyle.primary, custom_id="vm:limit")
        limit_btn.callback = self.set_limit
        claim_btn = discord.ui.Button(label="Claim", emoji="👑", style=discord.ButtonStyle.secondary, custom_id="vm:claim")
        claim_btn.callback = self.claim
        parts.append(discord.ui.ActionRow(lock_btn, unlock_btn, allow_btn, block_btn))
        parts.append(discord.ui.ActionRow(rename_btn, limit_btn, claim_btn))
        self.add_item(ui.container(*parts, accent=accent))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        owner_id = owner_of(interaction.channel)
        if owner_id is None:
            await interaction.response.send_message(view=done("This call isn't managed by the bot any more.", False), ephemeral=True)
            return False
        if interaction.data.get("custom_id") == "vm:claim":
            return True
        perms = interaction.user.guild_permissions
        import owners
        if interaction.user.id == owner_id or perms.manage_channels or perms.administrator or owners.is_helper(interaction.user):
            return True
        await interaction.response.send_message(view=done(f"Only the call owner (<@{owner_id}>) can use these buttons.", False), ephemeral=True)
        return False

    async def on_error(self, interaction: discord.Interaction, error: Exception, item):
        text = "I don't have permission to do that. Give my role **Manage Channels**, **Manage Roles** and **Move Members**." \
            if isinstance(error, discord.Forbidden) else f"Something went wrong: {error}"
        print(f"Join to Create button error: {error!r}")
        try:
            if interaction.response.is_done():
                await interaction.followup.send(view=done(text, False), ephemeral=True)
            else:
                await interaction.response.send_message(view=done(text, False), ephemeral=True)
        except discord.HTTPException:
            pass

    async def lock(self, interaction: discord.Interaction):
        await edit_overwrite(interaction.channel, interaction.guild.default_role, connect=False)
        await interaction.response.send_message(view=done("🔒 Locked. Only people already in or allowed can join."), ephemeral=True)

    async def unlock(self, interaction: discord.Interaction):
        await edit_overwrite(interaction.channel, interaction.guild.default_role, connect=None)
        await interaction.response.send_message(view=done("🔓 Unlocked. Anyone can join again."), ephemeral=True)

    async def allow(self, interaction: discord.Interaction):
        await interaction.response.send_message(view=PickView(interaction.channel, "allow"), ephemeral=True)

    async def block(self, interaction: discord.Interaction):
        await interaction.response.send_message(view=PickView(interaction.channel, "block"), ephemeral=True)

    async def rename(self, interaction: discord.Interaction):
        await interaction.response.send_modal(RenameModal(interaction.channel))

    async def set_limit(self, interaction: discord.Interaction):
        await interaction.response.send_modal(LimitModal(interaction.channel))

    async def claim(self, interaction: discord.Interaction):
        channel = interaction.channel
        vm = config(interaction.guild.id)
        owner_id = vm["calls"].get(str(channel.id))
        if owner_id == interaction.user.id:
            return await interaction.response.send_message(view=done("You already own this call."), ephemeral=True)
        if any(m.id == owner_id for m in channel.members):
            return await interaction.response.send_message(view=done("The owner is still in the call.", False), ephemeral=True)
        if not (interaction.user.voice and interaction.user.voice.channel == channel):
            return await interaction.response.send_message(view=done("Join the call first to claim it.", False), ephemeral=True)
        vm["calls"][str(channel.id)] = interaction.user.id
        _store.save()
        await edit_overwrite(channel, interaction.user, connect=True, view_channel=True, speak=True, stream=True, move_members=True)
        await interaction.response.send_message(view=done(f"👑 {interaction.user.mention} now owns this call."))


async def create_call(member: discord.Member, hub: discord.VoiceChannel, vm: dict):
    guild = member.guild

    for cid, uid in list(vm["calls"].items()):
        if uid == member.id:
            existing = guild.get_channel(int(cid))
            if existing:
                try:
                    await member.move_to(existing, reason="Join to Create: back to their call")
                except discord.HTTPException:
                    pass
                return

    now = time.monotonic()
    if now - _hub_cooldown.get(member.id, -60) < 8:
        return
    _hub_cooldown[member.id] = now

    name = vm["name"].replace("{user}", member.display_name)[:100] or f"{member.display_name}'s call"
    category = hub.category
    overwrites = dict(category.overwrites) if category else {}
    owner_perms = discord.PermissionOverwrite(connect=True, view_channel=True, speak=True, stream=True, move_members=True)
    overwrites[member] = owner_perms
    try:
        channel = await guild.create_voice_channel(
            name, category=category, overwrites=overwrites, user_limit=vm["limit"] or 0,
            reason=f"Join to Create for {member}",
        )
    except discord.Forbidden:
        overwrites[member] = discord.PermissionOverwrite(connect=True, view_channel=True, speak=True, stream=True)
        try:
            channel = await guild.create_voice_channel(name, category=category, overwrites=overwrites,
                                                       user_limit=vm["limit"] or 0, reason=f"Join to Create for {member}")
        except discord.HTTPException as e:
            print(f"Join to Create: couldn't create a call in {guild.name}: {e}")
            return
    except discord.HTTPException as e:
        print(f"Join to Create: couldn't create a call in {guild.name}: {e}")
        return

    vm["calls"][str(channel.id)] = member.id
    _store.save()
    try:
        await member.move_to(channel, reason="Join to Create")
    except discord.HTTPException:
        await delete_call(channel, vm)
        return
    print(f"Join to Create: made {channel.name} for {member} in {guild.name}.")
    try:
        await channel.send(view=ui.lead(Controls(member, channel), member.mention),
                           allowed_mentions=discord.AllowedMentions(users=True, everyone=False, roles=False))
    except discord.HTTPException as e:
        print(f"Join to Create: couldn't post the control panel: {e}")


async def delete_call(channel, vm: dict):
    vm["calls"].pop(str(channel.id), None)
    _store.save()
    try:
        await channel.delete(reason="Join to Create: call is empty")
    except discord.NotFound:
        pass
    except discord.HTTPException as e:
        print(f"Join to Create: couldn't delete {channel.name}: {e}")


async def on_voice_state_update(member: discord.Member, before, after):
    if member.bot or before.channel == after.channel:
        return
    vm = config(member.guild.id)
    if after.channel and vm["enabled"] and after.channel.id == vm["hub"]:
        await create_call(member, after.channel, vm)
    if before.channel and str(before.channel.id) in vm["calls"] and not humans(before.channel):
        await delete_call(before.channel, vm)


async def on_guild_channel_delete(channel):
    vm = config(channel.guild.id)
    changed = False
    if str(channel.id) in vm["calls"]:
        vm["calls"].pop(str(channel.id))
        changed = True
    if vm["hub"] == channel.id:
        vm["hub"] = None
        vm["enabled"] = False
        changed = True
    if changed:
        _store.save()


async def cleanup():
    for guild in _bot.guilds:
        vm = config(guild.id)
        for cid in list(vm["calls"]):
            channel = guild.get_channel(int(cid))
            if channel is None:
                vm["calls"].pop(cid)
            elif not humans(channel):
                await delete_call(channel, vm)
    _store.save()


async def on_ready():
    await cleanup()


def info(guild: discord.Guild) -> dict:
    vm = config(guild.id)
    calls = []
    for cid, uid in vm["calls"].items():
        ch = guild.get_channel(int(cid))
        if ch:
            owner = guild.get_member(uid)
            calls.append({"id": cid, "name": ch.name, "owner": owner.display_name if owner else str(uid), "members": len(humans(ch))})
    return {
        "enabled": vm["enabled"],
        "hub": str(vm["hub"]) if vm["hub"] else None,
        "name": vm["name"],
        "limit": vm["limit"],
        "calls": calls,
        "voice_channels": [
            {"id": str(c.id), "name": c.name, "category": c.category.name if c.category else None}
            for c in guild.voice_channels if str(c.id) not in vm["calls"]
        ],
    }


async def create_hub(guild: discord.Guild) -> discord.VoiceChannel:
    category = await guild.create_category("🔊 Voice Calls", reason="Join to Create setup")
    hub = await guild.create_voice_channel("➕ Join to Create", category=category, reason="Join to Create setup")
    vm = config(guild.id)
    vm["hub"] = hub.id
    vm["enabled"] = True
    _store.save()
    return hub


def setup(bot, store):
    global _bot, _store
    _bot, _store = bot, store
    bot.add_listener(on_voice_state_update, "on_voice_state_update")
    bot.add_listener(on_guild_channel_delete, "on_guild_channel_delete")
    bot.add_listener(on_ready, "on_ready")
