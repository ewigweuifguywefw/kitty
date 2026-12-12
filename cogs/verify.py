import asyncio
import copy
import io
import random
import re
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

import ui
import owners

m = None
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LEN = 5
MAX_TRIES = 3

DEFAULTS = {
    "enabled": False, "role": None, "channel": None, "log_channel": None, "staff_roles": [],
    "kick_after": 0, "min_account_days": 0, "after_verify": True, "tab_color": "",
    "questions": [],
    "panel": {"title": "Verify to get in", "color": "#e0569c", "button_label": "Verify", "button_emoji": "✅",
              "button_style": "success",
              "description": "Press **Verify** below and type the 5-character code from the picture to unlock the server."},
}
_codes = {}
_passed = {}


def cfg(guild_id: int) -> dict:
    g = m.store.guild(guild_id)
    c = g.setdefault("verify", {})
    for k, v in DEFAULTS.items():
        if k not in c:
            c[k] = copy.deepcopy(v)
        elif isinstance(v, dict):
            for kk, vv in v.items():
                c[k].setdefault(kk, copy.deepcopy(vv))
    return c


def pending(guild_id: int) -> dict:
    return m.store.guild(guild_id).setdefault("verify_pending", {})


def _color(v):
    try:
        return int(str(v or "").lstrip("#"), 16)
    except ValueError:
        return m.COLOR


BUTTON_STYLES = {
    "primary": discord.ButtonStyle.primary,
    "secondary": discord.ButtonStyle.secondary,
    "success": discord.ButtonStyle.success,
    "danger": discord.ButtonStyle.danger,
}


def _button_style(v):
    return BUTTON_STYLES.get(str(v or "").strip().lower(), discord.ButtonStyle.success)


def can_manually_verify(member: discord.Member) -> bool:
    p = member.guild_permissions
    if p.administrator or member.id == member.guild.owner_id or owners.is_helper(member):
        return True
    staff = cfg(member.guild.id)["staff_roles"]
    return any(r.id in staff for r in member.roles)


def is_verified(member: discord.Member) -> bool:
    rid = cfg(member.guild.id)["role"]
    return bool(rid) and any(r.id == rid for r in member.roles)


def new_code() -> str:
    return "".join(random.choice(ALPHABET) for _ in range(CODE_LEN))


def captcha_image(code: str):
    try:
        from PIL import Image, ImageDraw, ImageFilter, ImageFont
    except ImportError:
        return None
    w, h = 300, 100
    img = Image.new("RGB", (w, h), (24, 18, 30))
    d = ImageDraw.Draw(img)
    for _ in range(14):
        d.line([(random.randint(0, w), random.randint(0, h)) for _ in range(2)],
               fill=(random.randint(60, 120), random.randint(40, 90), random.randint(70, 130)), width=2)
    font = None
    for name in ("arialbd.ttf", "arial.ttf", "seguisb.ttf", "DejaVuSans-Bold.ttf"):
        try:
            font = ImageFont.truetype(name, 54)
            break
        except OSError:
            continue
    if font is None:
        try:
            font = ImageFont.load_default(size=54)
        except TypeError:
            font = ImageFont.load_default()
    x = 18
    for ch in code:
        tile = Image.new("RGBA", (70, 80), (0, 0, 0, 0))
        ImageDraw.Draw(tile).text((10, 4), ch, font=font,
                                  fill=(random.randint(200, 255), random.randint(120, 230), random.randint(170, 255)))
        tile = tile.rotate(random.uniform(-28, 28), resample=Image.BICUBIC, expand=False)
        img.paste(tile, (x, random.randint(2, 18)), tile)
        x += random.randint(48, 56)
    for _ in range(3):
        d.line([(0, random.randint(20, 80)), (w, random.randint(20, 80))], fill=(230, 130, 190), width=2)
    for _ in range(500):
        d.point((random.randint(0, w - 1), random.randint(0, h - 1)),
                fill=(random.randint(100, 255), random.randint(100, 255), random.randint(100, 255)))
    img = img.filter(ImageFilter.SMOOTH)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    buf.seek(0)
    return discord.File(buf, filename="captcha.png")


def challenge(member: discord.Member) -> dict:
    code = new_code()
    _codes[(member.guild.id, member.id)] = {"code": code, "tries": 0, "at": time.time()}
    file = captcha_image(code)
    view = CodeView(code, bool(file), _color(cfg(member.guild.id)["panel"]["color"]))
    out = {"view": view, "ephemeral": True}
    if file:
        out["file"] = file
    return out


def explain_role_error(e, member, role) -> str:
    code = getattr(e, "code", 0)
    if code == 10007:
        return f"{member} isn't in the server anymore."
    if code == 50013:
        return (f"Discord says the bot can't give @{role.name}. Check the bot's role has Manage Roles "
                f"and sits above @{role.name} (and above {member.display_name}'s highest role).")
    if code == 50001:
        hint = (" They still haven't finished Discord's own rules screen / onboarding, which can block role changes."
                if getattr(member, "pending", False) else "")
        return (f"Discord refused with Missing Access.{hint} Usually this means the bot was re-invited without the right "
                f"permissions, or @{role.name} is locked (linked role / integration). Re-invite the bot with Manage Roles, "
                f"or pick a different Verified role in the app.")
    return f"Couldn't give the role: {e.text or e}"


async def grant(member: discord.Member, by=None) -> str:
    guild = member.guild
    c = cfg(guild.id)
    role = guild.get_role(c["role"]) if c["role"] else None
    if role is None:
        return "Verification isn't set up yet (no Verified role). Ask an admin to run the setup."
    if role >= guild.me.top_role:
        return "The Verified role is above the bot's role, so it can't give it. Move the bot's role higher."
    if not guild.me.guild_permissions.manage_roles:
        return "The bot doesn't have the Manage Roles permission. Turn it on for the bot's role in Server Settings → Roles."
    if role.managed:
        return f"@{role.name} is managed by Discord or an integration, so no bot can give it. Pick a normal role as the Verified role."
    if role not in member.roles:
        try:
            await member.add_roles(role, reason=f"Verified{f' by {by}' if by else ' (captcha)'}")
        except discord.HTTPException as e:
            print(f"Verify: couldn't give @{role.name} to {member} in {guild.name}: {e.status} code {getattr(e, 'code', '?')} {e.text}")
            return explain_role_error(e, member, role)
    _codes.pop((guild.id, member.id), None)
    info = pending(guild.id).pop(str(member.id), None)
    m.store.save()
    print(f"Verified {member} in {guild.name}{f' (by {by})' if by else ''}.")
    import modtools
    await modtools.log(guild, "joins", "✅ Member verified", f"{member.mention} (`{member.id}`)", m.GREEN,
                       [("How", f"Manually by {by.mention}" if by else "Solved the captcha", True)], member.display_avatar.url)
    if info and info.get("alert"):
        ch = guild.get_channel(info["alert"][0])
        if ch:
            try:
                msg = await ch.fetch_message(info["alert"][1])
                age = int(member.created_at.timestamp())
                view = ui.panel("🆕 New member waiting to verify", f"{member.mention} (`{member.id}`)",
                                rows=[("Account created", f"<t:{age}:R>"),
                                      ("Verified", f"by {by.mention}" if by else "Solved the captcha")],
                                thumb=member.display_avatar.url, kind="ok",
                                footer=f"verify:{member.id}")
                await msg.edit(view=view)
            except discord.HTTPException:
                pass
    if c["after_verify"]:
        import community
        await community.after_verified(member)
    return None


async def revoke(member: discord.Member, by) -> str:
    c = cfg(member.guild.id)
    role = member.guild.get_role(c["role"]) if c["role"] else None
    if role is None or role not in member.roles:
        return "They aren't verified."
    try:
        await member.remove_roles(role, reason=f"Unverified by {by}")
    except discord.HTTPException as e:
        return f"Couldn't remove the role: {e.text or e}"
    return None


class CodeModal(discord.ui.Modal, title="Enter the code"):
    code = discord.ui.TextInput(label="The 5 characters from the picture", min_length=CODE_LEN, max_length=CODE_LEN + 4,
                                placeholder="ABC12")

    async def on_submit(self, interaction: discord.Interaction):
        key = (interaction.guild.id, interaction.user.id)
        entry = _codes.get(key)
        if entry is None or time.time() - entry["at"] > 600:
            return await interaction.response.send_message("That code expired. Here's a new one:", **_strip_ephemeral(challenge(interaction.user)), ephemeral=True)
        typed = re.sub(r"\s", "", str(self.code.value)).upper()
        if typed == entry["code"]:
            if cfg(interaction.guild.id)["questions"]:
                _passed[key] = time.time()
                _codes.pop(key, None)
                view = Onboarding(interaction.user, verifying=True)
                view.render("✅ Code correct!")
                return await interaction.response.send_message(view=view, ephemeral=True)
            await interaction.response.defer(ephemeral=True, thinking=True)
            problem = await grant(interaction.user)
            return await interaction.followup.send(f"❌ {problem}" if problem else "✅ You're verified, welcome in!", ephemeral=True)
        entry["tries"] += 1
        if entry["tries"] >= MAX_TRIES:
            return await interaction.response.send_message("❌ Wrong code too many times. Here's a new one:",
                                                           **_strip_ephemeral(challenge(interaction.user)), ephemeral=True)
        left = MAX_TRIES - entry["tries"]
        await interaction.response.send_message(f"❌ That's not it. {left} tr{'y' if left == 1 else 'ies'} left on this code.", ephemeral=True)


def _strip_ephemeral(kw: dict) -> dict:
    kw = dict(kw)
    kw.pop("ephemeral", None)
    return kw


class CodeView(discord.ui.LayoutView):
    def __init__(self, code=None, has_image=False, accent=None):
        super().__init__(timeout=600)
        self.code = code
        self.has_image = has_image
        self.accent = accent
        self.render()

    def render(self):
        self.clear_items()
        parts = [discord.ui.TextDisplay(ui.heading("🔐 Verification")),
                 ui.divider(),
                 ui.text("Type the **5 characters** you see below. Capitals don't matter.\nPress **Enter code** when you're ready.")]
        if self.has_image:
            parts.append(ui.gallery("attachment://captcha.png"))
        elif self.code:
            parts.append(ui.text("Your code; `" + " ".join(self.code) + "`"))
        enter_btn = discord.ui.Button(label="Enter code", emoji="⌨️", style=discord.ButtonStyle.primary)
        enter_btn.callback = self.enter
        again_btn = discord.ui.Button(label="New picture", emoji="🔄", style=discord.ButtonStyle.secondary)
        again_btn.callback = self.again
        parts.append(discord.ui.ActionRow(enter_btn, again_btn))
        self.add_item(ui.container(*parts, accent=self.accent))

    async def enter(self, interaction: discord.Interaction):
        if (interaction.guild.id, interaction.user.id) not in _codes:
            return await interaction.response.send_message("That code expired. Press Verify again.", ephemeral=True)
        await interaction.response.send_modal(CodeModal())

    async def again(self, interaction: discord.Interaction):
        await interaction.response.send_message(**challenge(interaction.user))


class VerifyPanel(discord.ui.LayoutView):
    def __init__(self):
        super().__init__(timeout=None)
        self.panel_title = None
        self.panel_description = None
        self.panel_accent = None
        self.button_label = "Verify"
        self.button_emoji = "✅"
        self.button_style = "success"
        self.render()

    def render(self):
        self.clear_items()
        parts = []
        if self.panel_title:
            parts.append(discord.ui.TextDisplay(ui.heading(self.panel_title)))
        if self.panel_description:
            if parts:
                parts.append(ui.divider())
            parts.append(ui.text(self.panel_description))
        btn = discord.ui.Button(label=self.button_label, emoji=self.button_emoji,
                                style=_button_style(self.button_style), custom_id="vf:start")
        btn.callback = self.btn_start
        self.start_btn = btn
        parts.append(discord.ui.ActionRow(btn))
        self.add_item(ui.container(*parts, accent=self.panel_accent))

    async def btn_start(self, interaction: discord.Interaction):
        c = cfg(interaction.guild.id)
        member = interaction.user
        if not c["enabled"] or not c["role"]:
            return await interaction.response.send_message("Verification is turned off right now.", ephemeral=True)
        if is_verified(member):
            return await interaction.response.send_message("You're already verified ✅", ephemeral=True)
        if c["min_account_days"]:
            age = (discord.utils.utcnow() - member.created_at).days
            if age < c["min_account_days"]:
                return await interaction.response.send_message(
                    f"Your account is too new to verify here. It needs to be at least {c['min_account_days']} day(s) old.", ephemeral=True)
        if c["questions"] and time.time() - _passed.get((interaction.guild.id, member.id), 0) < 1800:
            view = Onboarding(member, verifying=True)
            return await interaction.response.send_message(view=view, ephemeral=True)
        await interaction.response.send_message(**challenge(member))


def answers_of(guild_id: int, user_id: int) -> dict:
    return m.store.guild(guild_id).setdefault("onboard_answers", {}).get(str(user_id), {})


def _emoji(v):
    v = (v or "").strip()
    if not v:
        return None
    try:
        return discord.PartialEmoji.from_str(v)
    except Exception:
        return None


async def apply_answers(member: discord.Member, picked: dict) -> tuple:
    guild = member.guild
    qs = cfg(guild.id)["questions"]
    want, managed = set(), set()
    for q in qs:
        for o in q.get("options", []):
            ids = set(o.get("roles") or [])
            managed |= ids
            if o["id"] in picked.get(q["id"], []):
                want |= ids
    me_top = guild.me.top_role
    give = [r for r in (guild.get_role(i) for i in want) if r and r not in member.roles]
    take = [r for r in (guild.get_role(i) for i in managed - want) if r and r in member.roles]
    ok_give = [r for r in give if r < me_top and not r.managed]
    ok_take = [r for r in take if r < me_top and not r.managed]
    skipped = [r for r in give + take if r not in ok_give and r not in ok_take]
    try:
        if ok_give:
            await member.add_roles(*ok_give, reason="Onboarding answers")
        if ok_take:
            await member.remove_roles(*ok_take, reason="Onboarding answers changed")
    except discord.HTTPException as e:
        print(f"Onboarding: couldn't change roles for {member} in {guild.name}: {e.text or e}")
    if skipped:
        print(f"Onboarding ({guild.name}): can't give " + ", ".join(f"@{r.name}" for r in skipped) + " (above the bot's role)")
    m.store.guild(guild.id).setdefault("onboard_answers", {})[str(member.id)] = picked
    m.store.save()
    return ok_give, skipped


class Onboarding(discord.ui.LayoutView):
    def __init__(self, member: discord.Member, verifying: bool):
        super().__init__(timeout=900)
        self.member, self.verifying = member, verifying
        self.qs = [q for q in cfg(member.guild.id)["questions"] if q.get("options")]
        self.i = 0
        self.picked = {} if verifying else {k: list(v) for k, v in answers_of(member.guild.id, member.id).items()}
        self.render()

    @property
    def q(self):
        return self.qs[self.i]

    def body(self, note: str = None):
        q = self.q
        chosen = self.picked.get(q["id"], [])
        lines = []
        if note:
            lines.append(f"**{note}**\n")
        lines.append(f"### {q['title']}")
        how = "pick as many as you like" if q.get("multi") else "pick one"
        lines.append(how + ("" if q.get("required") else " (optional)"))
        if chosen:
            names = [f"{o.get('emoji', '')} {o['label']}".strip() for o in q["options"] if o["id"] in chosen]
            lines.append("\nyour pick; " + ", ".join(names))
        return "\n".join(lines)

    def render(self, note: str = None):
        self.clear_items()
        q = self.q
        chosen = self.picked.get(q["id"], [])
        opts = q["options"][:25]
        sel = discord.ui.Select(
            placeholder="Pick " + ("one or more…" if q.get("multi") else "one…"),
            min_values=0 if not q.get("required") or q.get("multi") else 1,
            max_values=len(opts) if q.get("multi") else 1,
            options=[discord.SelectOption(label=o["label"][:100], value=o["id"], description=(o.get("description") or "")[:100] or None,
                                          emoji=_emoji(o.get("emoji")), default=o["id"] in chosen) for o in opts])
        sel.callback = self.on_pick
        parts = [discord.ui.TextDisplay(ui.heading(f"question {self.i + 1} of {len(self.qs)}")),
                 ui.divider(),
                 ui.text(self.body(note)),
                 discord.ui.ActionRow(sel)]
        buttons = []
        if self.i > 0:
            b = discord.ui.Button(label="Back", style=discord.ButtonStyle.secondary)
            b.callback = self.on_back
            buttons.append(b)
        last = self.i == len(self.qs) - 1
        can_go = bool(chosen) or not q.get("required")
        nxt = discord.ui.Button(label=("Finish" if last else "Next") if chosen or q.get("required") else "Skip",
                                style=discord.ButtonStyle.success if last else discord.ButtonStyle.primary,
                                disabled=not can_go)
        nxt.callback = self.on_next
        buttons.append(nxt)
        parts.append(discord.ui.ActionRow(*buttons))
        parts.append(discord.ui.TextDisplay("-# " + "your answers give you roles // you can change them later with " + m.PREFIX + "customize"))
        self.add_item(ui.container(*parts))

    async def _show(self, interaction, note=None):
        self.render(note)
        await interaction.response.edit_message(view=self)

    async def on_pick(self, interaction):
        self.picked[self.q["id"]] = list(interaction.data.get("values") or [])
        await self._show(interaction)

    async def on_back(self, interaction):
        self.i = max(0, self.i - 1)
        await self._show(interaction)

    async def on_next(self, interaction):
        q = self.q
        if q.get("required") and not self.picked.get(q["id"]):
            return await self._show(interaction, "This one needs an answer.")
        if self.i < len(self.qs) - 1:
            self.i += 1
            return await self._show(interaction)
        await interaction.response.edit_message(view=ui.panel("almost done", "setting up your roles…"))
        member = interaction.guild.get_member(self.member.id) or self.member
        given, skipped = await apply_answers(member, self.picked)
        problem = None
        if self.verifying:
            problem = await grant(member)
            _passed.pop((interaction.guild.id, member.id), None)
        lines = []
        if problem:
            lines.append(f"❌ {problem}")
        else:
            lines.append("✅ You're verified, welcome in!" if self.verifying else "✅ Your answers are saved.")
        if given:
            lines.append("roles; " + " ".join(r.mention for r in given))
        if skipped:
            lines.append("some roles couldn't be given (staff need to move the bot's role higher).")
        self.stop()
        await interaction.edit_original_response(view=ui.panel("all set" if not problem else "something went wrong",
                                                               "\n".join(lines)))


class CustomizeButton(discord.ui.LayoutView):
    def __init__(self, owner_id: int, mention: str = None):
        super().__init__(timeout=300)
        self.owner_id = owner_id
        self.mention = mention
        self.render()

    def render(self):
        self.clear_items()
        parts = []
        if self.mention:
            parts.append(discord.ui.TextDisplay(ui.heading("customize")))
            parts.append(ui.divider())
            parts.append(ui.text(f"{self.mention} press the button to change your answers and roles."))
        btn = discord.ui.Button(label="Change my answers", emoji="🎛️", style=discord.ButtonStyle.primary)
        btn.callback = self.btn_open
        parts.append(discord.ui.ActionRow(btn))
        self.add_item(ui.container(*parts))

    async def btn_open(self, interaction: discord.Interaction):
        if interaction.user.id != self.owner_id:
            return await interaction.response.send_message(f"Use `{m.PREFIX}customize` to change your own answers.", ephemeral=True)
        view = Onboarding(interaction.user, verifying=False)
        await interaction.response.send_message(view=view, ephemeral=True)


def _component_texts(item):
    content = getattr(item, "content", None)
    if content:
        yield content
    for child in getattr(item, "children", None) or []:
        yield from _component_texts(child)


class StaffAlert(discord.ui.LayoutView):
    def __init__(self, target_id: int = None, body: str = None, thumb: str = None, stamp: int = None):
        super().__init__(timeout=None)
        self.target_id = target_id
        self.body = body
        self.thumb = thumb
        self.stamp = stamp
        self.render()

    def render(self):
        self.clear_items()
        parts = []
        if self.body:
            head = discord.ui.TextDisplay(ui.heading("🆕 New member waiting to verify"))
            if self.thumb:
                head = discord.ui.Section(head, accessory=discord.ui.Thumbnail(self.thumb))
            parts.append(head)
            parts.append(ui.divider())
            parts.append(ui.text(self.body))
        verify_btn = discord.ui.Button(label="Verify", emoji="✅", style=discord.ButtonStyle.success, custom_id="vf:manual")
        verify_btn.callback = self.btn_verify
        kick_btn = discord.ui.Button(label="Kick", emoji="👢", style=discord.ButtonStyle.danger, custom_id="vf:kick")
        kick_btn.callback = self.btn_kick
        parts.append(discord.ui.ActionRow(verify_btn, kick_btn))
        if self.target_id:
            foot = f"verify:{self.target_id}"
            if self.stamp:
                foot = f"<t:{self.stamp}:F> // " + foot
            parts.append(discord.ui.TextDisplay("-# " + foot))
        self.add_item(ui.container(*parts, accent=0xF0B232 if self.body else None))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if can_manually_verify(interaction.user):
            return True
        await interaction.response.send_message("Only the roles picked in the app can verify people.", ephemeral=True)
        return False

    def _target(self, interaction):
        if self.target_id:
            return interaction.guild.get_member(self.target_id)
        text = "\n".join(t for comp in (interaction.message.components or []) for t in _component_texts(comp))
        mt = re.search(r"verify:(\d+)", text)
        return interaction.guild.get_member(int(mt.group(1))) if mt else None

    async def btn_verify(self, interaction: discord.Interaction):
        member = self._target(interaction)
        if member is None:
            return await interaction.response.send_message("They're not in the server anymore.", ephemeral=True)
        await interaction.response.defer()
        problem = await grant(member, by=interaction.user)
        if problem:
            await interaction.followup.send(f"❌ {problem}", ephemeral=True)

    async def btn_kick(self, interaction: discord.Interaction):
        member = self._target(interaction)
        if member is None:
            return await interaction.response.send_message("They're not in the server anymore.", ephemeral=True)
        if not (interaction.user.guild_permissions.kick_members or interaction.user.guild_permissions.administrator
                or owners.is_helper(interaction.user)):
            return await interaction.response.send_message("You need Kick Members for that.", ephemeral=True)
        await interaction.response.defer()
        try:
            await member.kick(reason=f"{interaction.user} ({interaction.user.id}): not verified")
        except discord.HTTPException as ex:
            return await interaction.followup.send(f"❌ Couldn't kick: {ex.text or ex}", ephemeral=True)
        pending(interaction.guild.id).pop(str(member.id), None)
        m.store.save()
        age = int(member.created_at.timestamp())
        view = ui.panel("🆕 New member waiting to verify", f"{member.mention} (`{member.id}`)",
                        rows=[("Account created", f"<t:{age}:R>"),
                              ("Kicked", f"by {interaction.user.mention}")],
                        thumb=member.display_avatar.url, kind="err",
                        footer=f"verify:{member.id}")
        await interaction.message.edit(view=view)


def panel_message(guild: discord.Guild) -> dict:
    p = cfg(guild.id)["panel"]
    v = VerifyPanel()
    v.panel_title = p["title"][:256] or None
    v.panel_description = p["description"][:4096] or None
    v.panel_accent = _color(p["color"])
    v.button_label = (p.get("button_label") or "Verify")[:80]
    v.button_emoji = p.get("button_emoji") or None
    v.button_style = p.get("button_style") or "success"
    v.render()
    return {"view": v}


def plain(guild, text: str) -> str:
    def name(mt):
        ch = guild.get_channel(int(mt.group(1)))
        return "#" + (ch.name if ch else "verify")
    return re.sub(r"<#(\d+)>", name, text)


async def open_channel(guild: discord.Guild) -> list:
    c = cfg(guild.id)
    channel = guild.get_channel(c["channel"]) if c["channel"] else None
    if channel is None:
        return []
    changed = []
    everyone = guild.default_role
    ow = channel.overwrites_for(everyone)
    if ow.view_channel is not True or ow.read_message_history is not True:
        ow.update(view_channel=True, read_message_history=True)
        await channel.set_permissions(everyone, overwrite=ow, reason="Verification: unverified people need to see this channel")
        changed.append(f"Let unverified people see {channel.mention}")
    me_ow = channel.overwrites_for(guild.me)
    if not (me_ow.view_channel and me_ow.send_messages and me_ow.embed_links):
        me_ow.update(view_channel=True, send_messages=True, embed_links=True, attach_files=True)
        await channel.set_permissions(guild.me, overwrite=me_ow, reason="Verification: the bot posts the panel here")
        changed.append(f"Let the bot post in {channel.mention}")
    role = guild.get_role(c["role"]) if c["role"] else None
    if role is not None and channel.overwrites_for(role).view_channel is None:
        await channel.set_permissions(role, view_channel=False, reason="Verification: hide the verify channel once verified")
        changed.append(f"Hid {channel.mention} from people who already verified")
    return changed


async def diagnose(guild: discord.Guild) -> list:
    c = cfg(guild.id)
    out = []
    channel = guild.get_channel(c["channel"]) if c["channel"] else None
    if channel is None:
        return ["No verify channel is set. Pick one in the app (Community → Verification) or run Quick setup."]
    if not channel.permissions_for(guild.default_role).view_channel:
        out.append(f"Unverified people still can't see {channel.mention}. Give the bot Manage Channels (or Administrator) so it can fix it.")
    blocked = [r for r, ow in channel.overwrites.items()
               if isinstance(r, discord.Role) and not r.is_default() and ow.view_channel is False and r.id != c["role"]]
    if blocked:
        out.append(f"These roles are blocked from {channel.mention}: " + ", ".join(r.mention for r in blocked[:10]) +
                   ". If new members get one of them when they join, they won't see the channel.")
    try:
        ob = await guild.onboarding()
        if ob.enabled and channel.id not in set(ob.default_channel_ids):
            out.append(f"Discord's **Onboarding** is on, and {channel.mention} isn't one of its default channels, so new members "
                       "don't get it in their channel list. Add it in Server Settings → Onboarding → Default Channels.")
    except (discord.HTTPException, AttributeError):
        pass
    return out


async def setup_server(guild: discord.Guild, lock: bool = True) -> list:
    c = cfg(guild.id)
    done = []
    role = guild.get_role(c["role"]) if c["role"] else None
    if role is None:
        role = await guild.create_role(name="Verified", reason="Verification setup")
        c["role"] = role.id
        done.append(f"Made the **{role.name}** role")
    channel = guild.get_channel(c["channel"]) if c["channel"] else None
    if channel is None:
        channel = await guild.create_text_channel(
            "verify", position=0, reason="Verification setup",
            overwrites={guild.default_role: discord.PermissionOverwrite(view_channel=True, read_message_history=True, send_messages=False,
                                                                        add_reactions=False),
                        role: discord.PermissionOverwrite(view_channel=False),
                        guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, embed_links=True, attach_files=True)})
        c["channel"] = channel.id
        done.append(f"Made {channel.mention}")
    else:
        c["channel"] = channel.id
        done += await open_channel(guild)
    if lock:
        everyone = guild.default_role
        if everyone.permissions.view_channel:
            perms = everyone.permissions
            perms.update(view_channel=False)
            await everyone.edit(permissions=perms, reason="Verification: hide the server until people verify")
            done.append("Hid the server from @everyone")
        if not role.permissions.view_channel:
            rp = role.permissions
            rp.update(view_channel=True)
            await role.edit(permissions=rp, reason="Verification: verified people can see the server")
            done.append(f"Let **{role.name}** see the server")
        added = 0
        for member in guild.members:
            if not member.bot and role not in member.roles:
                try:
                    await member.add_roles(role, reason="Verification setup: already a member")
                    added += 1
                except discord.HTTPException:
                    pass
                await asyncio.sleep(0.4)
        if added:
            done.append(f"Gave **{role.name}** to the {added} people already here")
    await channel.send(**panel_message(guild))
    done.append(f"Posted the verify panel in {channel.mention}")
    done += [f"⚠️ {p}" for p in await diagnose(guild)]
    c["enabled"] = True
    m.store.save()
    return done


class Verify(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        self.bot = bot_module.bot
        self.sweeper.start()
        self.ctx_menu = app_commands.ContextMenu(name="Verify member", callback=self.verify_context,
                                                 allowed_contexts=app_commands.AppCommandContext(guild=True))
        self.bot.tree.add_command(self.ctx_menu)

    @commands.Cog.listener()
    async def on_ready(self):
        if getattr(self, "_checked", False):
            return
        self._checked = True
        for g in self.bot.guilds:
            c = cfg(g.id)
            if not c["enabled"] or not c["channel"]:
                continue
            try:
                for line in await open_channel(g):
                    print(f"Verify ({g.name}): {plain(g, line)}")
            except discord.HTTPException as e:
                print(f"Verify ({g.name}): couldn't fix the verify channel: {e.text or e}")

    @commands.command(name="customize", aliases=["onboarding", "myroles"])
    @commands.guild_only()
    async def customize_cmd(self, ctx):
        if not [q for q in cfg(ctx.guild.id)["questions"] if q.get("options")]:
            return await m.err(ctx, "this server has no onboarding questions set up.", title="customize")
        await ctx.send(view=CustomizeButton(ctx.author.id, ctx.author.mention))

    @commands.command(name="verifycheck", aliases=["verifyfix"])
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def verifycheck_cmd(self, ctx):
        try:
            fixed = await open_channel(ctx.guild)
        except discord.Forbidden:
            fixed = ["couldn't change the channel: the bot needs Manage Channels"]
        problems = await diagnose(ctx.guild)
        lines = [f"✅ {f}" for f in fixed] + [f"⚠️ {p}" for p in problems]
        if not lines:
            lines = ["everything looks right. new members should see the verify channel."]
        await m.safe_send(ctx, view=ui.panel("verify check", "\n".join(lines)[:4000]))

    def cog_unload(self):
        self.sweeper.cancel()
        self.bot.tree.remove_command(self.ctx_menu.name, type=self.ctx_menu.type)

    async def verify_context(self, interaction: discord.Interaction, member: discord.Member):
        if not can_manually_verify(interaction.user):
            return await interaction.response.send_message("Only the roles picked in the app can verify people.", ephemeral=True)
        if is_verified(member):
            return await interaction.response.send_message(f"{member.mention} is already verified.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        problem = await grant(member, by=interaction.user)
        await interaction.followup.send(f"❌ {problem}" if problem else f"✅ Verified {member.mention}.", ephemeral=True)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        c = cfg(member.guild.id)
        if not c["enabled"] or member.bot or not c["role"]:
            return
        await asyncio.sleep(1.5)
        if member.guild.get_member(member.id) is None:
            return
        info = {"joined": time.time()}
        log_id = c["log_channel"]
        if not log_id:
            import modtools
            log_id = modtools.cfg(member.guild.id)["modlog"].get("channel")
        ch = member.guild.get_channel(log_id) if log_id else None
        if ch:
            age = int(member.created_at.timestamp())
            lines = [f"{member.mention} (`{member.id}`)", f"Account created; <t:{age}:R>"]
            if c["kick_after"]:
                lines.append(f"Auto-kick; <t:{int(time.time() + c['kick_after'] * 60)}:R> if not verified")
            view = StaffAlert(member.id, "\n".join(lines), member.display_avatar.url,
                              int(discord.utils.utcnow().timestamp()))
            try:
                msg = await ch.send(view=view, allowed_mentions=discord.AllowedMentions.none())
                info["alert"] = [ch.id, msg.id]
            except discord.HTTPException:
                pass
        pending(member.guild.id)[str(member.id)] = info
        m.store.save()

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        if pending(member.guild.id).pop(str(member.id), None) is not None:
            m.store.save()

    @tasks.loop(seconds=60)
    async def sweeper(self):
        if not self.bot.is_ready():
            return
        now = time.time()
        for guild in self.bot.guilds:
            c = cfg(guild.id)
            if not c["enabled"] or not c["kick_after"]:
                continue
            for uid, info in list(pending(guild.id).items()):
                if now - info["joined"] < c["kick_after"] * 60:
                    continue
                member = guild.get_member(int(uid))
                pending(guild.id).pop(uid, None)
                if member is None or is_verified(member) or not m.bot_outranks(member):
                    continue
                await m.try_dm(member, f"You were removed from **{guild.name}** because you didn't verify in time. You can join again and verify.")
                try:
                    await member.kick(reason=f"Didn't verify within {c['kick_after']} minutes")
                except discord.HTTPException:
                    pass
            m.store.save()

    @commands.command(name="verify")
    @commands.guild_only()
    async def verify_cmd(self, ctx, member: discord.Member):
        if not can_manually_verify(ctx.author):
            return await m.err(ctx, "Only the roles picked in the app can verify people.")
        if is_verified(member):
            return await m.err(ctx, f"{member.mention} is already verified.")
        problem = await grant(member, by=ctx.author)
        await (m.err(ctx, problem) if problem else m.ok(ctx, f"Verified {member.mention}."))

    @commands.command(name="unverify")
    @commands.guild_only()
    async def unverify_cmd(self, ctx, member: discord.Member):
        if not can_manually_verify(ctx.author):
            return await m.err(ctx, "Only the roles picked in the app can do that.")
        problem = await revoke(member, ctx.author)
        await (m.err(ctx, problem) if problem else m.ok(ctx, f"Removed {member.mention}'s verification."))

    @commands.command(name="verifypanel")
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def verifypanel_cmd(self, ctx, channel: discord.TextChannel = None):
        await (channel or ctx.channel).send(**panel_message(ctx.guild))


def remap_channel(old_id: int, new_id: int):
    for g in m.store.data.get("guilds", {}).values():
        c = g.get("verify", {})
        for k in ("channel", "log_channel"):
            if c.get(k) == old_id:
                c[k] = new_id
