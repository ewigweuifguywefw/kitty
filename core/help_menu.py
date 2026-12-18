import re

import discord

import style
import ui
from discord.ext import commands

m = None

CATEGORIES = [
    ("mod", "moderation", "ban, kick, timeout, purge, rmute", [
        ("{p}ban <user> [reason]", "ban someone"),
        ("{p}tempban <user> <hours> [reason]", "ban, then unban automatically"),
        ("{p}unban <user / id / name> [reason]", "unban // {p}unban all"),
        ("{p}kick <member> [reason]", "kick someone"),
        ("{p}timeout <member> <10m / 2h / 1d> [reason]", "time someone out // {p}untimeout <member>"),
        ("{p}rmute <member> [reason]", "stop someone reacting // {p}runmute <member>"),
        ("{p}purge <number / all / user> [last N]", "delete messages here"),
        ("{p}selfpurge [N]", "delete the bot's own messages here"),
        ("{p}bc [N]", "clear the last N commands and the bot's replies (default 10)"),
        ("{p}nuke [#channel]", "delete and remake a channel with the same permissions"),
        ("{p}restore [minutes] [@user / id]", "undo a nuke: unban everyone banned in the last 15 min and rebuild deleted channels"),
        ("{p}panic [reason]", "lock every channel, pause invites and stop risky actions // {p}panic off"),
        ("{p}antinuke", "antinuke status and limits // {p}trust @user // {p}untrust @user (owner)"),
    ]),
    ("warn", "warnings & jail", "warn, jail, snipe, userinfo", [
        ("{p}warn <member> [reason]", "warn someone // punishes at the counts set in the app"),
        ("{p}warnings <user>", "their warnings // {p}delwarn <user> <#> // {p}clearwarns <user>"),
        ("{p}jail <member> [reason]", "lock someone in the jail channel // {p}unjail // {p}jailsetup"),
        ("{p}snipe [#]", "last deleted message // {p}esnipe edits // {p}rsnipe reactions // {p}cs clears"),
        ("{p}userinfo [user]", "profile card with account age, roles and warnings"),
    ]),
    ("channels", "channels & roles", "lock, slowmode, history lock, roles", [
        ("{p}lock [#channel] [reason]", "stop people talking // {p}unlock"),
        ("{p}lockdown [reason]", "lock every channel // {p}unlockdown"),
        ("{p}slowmode <10s / 1m / off> [#channel]", "set slowmode"),
        ("{p}history lock", "new joiners only see messages from after they joined // {p}history for more"),
        ("{p}role <member> <role>", "give or take a role"),
        ("{p}role create <name> [#hex]", "also delete, rename <role> | <name>, color <role> <#hex>"),
        ("{p}role info <role>", "also members <role>, all [remove] <role>, bots <role>"),
    ]),
    ("tickets", "tickets & shop", "tickets, transcripts, payments, shop", [
        ("{p}ticketpanel [panel name] [#channel]", "post the main ticket menu, or one of your extra panels"),
        ("{p}ticketpanels", "every ticket panel, its options and where it's posted"),
        ("{p}close [reason]", "close the ticket you're in"),
        ("{p}add <user id / @user / @role ...>", "let more people into a ticket // {p}remove the same way"),
        ("{p}rename <name>", "rename the ticket channel"),
        ("{p}transcripts [#number / @user / id / word]", "find closed tickets and jump to their chat"),
        ("{p}transcript <number>", "one closed ticket's card with links"),
        ("{p}ltc 50", "crypto payment request in a ticket (also {p}btc, {p}eth, {p}sol) // {p}cryptoset <coin> <address> // staff can mark paid on the invoice"),
        ("{p}addvouch @buyer [amount] [message]", "staff: add a vouch by hand // amount counts toward spend and tiers // {p}vouches has an add vouch button"),
        ("{p}shoppanel [#channel]", "post the shop menu"),
        ("{p}cashapp [amount]", "your $cashtag card // {p}markpaid delivers a cash app order"),
        ("{p}premium", "your premium // activate, deactivate // staff: give <user> [days], remove, list"),
    ]),
    ("community", "community", "giveaways, verification, auto responders", [
        ("{p}gstart <10m / 1d> <winners> <prize>", "start a giveaway // {p}gpick <id> @user chooses the winner // {p}gend <id> // {p}greroll <id> // {p}glist"),
        ("{p}verify <member>", "verify someone // {p}unverify // {p}verifypanel [#channel] // {p}verifycheck"),
        ("{p}customize", "change your onboarding answers"),
        ("{p}ar add <trigger> | <response>", "auto responder // {p}ar list // {p}ar remove <#>"),
        ("{p}indie", "daily digest of new indie games that would work on roblox // on, off, channel, time, roblox, preview, now"),
        ("{p}socute", "staff: auto post new #socute ugc // on, off, set #channel, ping @role, category all/hairs/accessories/hairs + accessories, check"),
    ]),
    ("profiles", "profiles & lookups", "roblox, tiktok, instagram, mourn, avatars", [
        ("{p}roblox <name / id / link>", "roblox profile card"),
        ("{p}roblox rank <user / id> <rank>", "hightier / midtier / lowtier, trial mod / mod / admin / head admin / manager / owner, unstaff, none"),
        ("{p}roblox ranks", "everyone with a rank // {p}roblox bg sets a card background (staff)"),
        ("{p}roblox banner <your roblox user>", "boosters: attach a picture to put it on your card // reset // unlink"),
        ("{p}roblox banner review #channel", "admins: banners wait for approval there (off = straight on)"),
        ("{p}tiktok <name>", "also {p}instagram, {p}twitch, {p}youtube"),
        ("{p}x <name>", "x / twitter profile card"),
        ("{p}steam <name / id / link>", "steam profile card: level, games, badges, what they're playing"),
        ("{p}mourn <name>", "mourn.bio profile // {p}mourn rank <user> staff // {p}mourn ranks"),
        ("{p}avatar [user]", "also {p}banner, {p}servericon, {p}serverbanner"),
    ]),
    ("fun", "fun & games", "uno, tea, tic tac toe, gifs, quotes", [
        ("{p}hug <user>", "anime gifs // {p}pat, {p}kiss, {p}slap, {p}bite, {p}kill"),
        ("{p}quote", "reply to a message to turn it into a quote picture // add `color` to keep colour"),
        ("{p}uno", "start uno (30s to join, 2-10 players) // {p}unoend"),
        ("{p}blacktea", "take turns typing words with the letters // {p}greentea races // {p}teastop"),
        ("{p}ttt [@user]", "tic tac toe // {p}tttstats [user]"),
        ("{p}afk [reason]", "tell people who ping you that you're away"),
        ("{p}games off [#channel]", "turn games off somewhere // {p}games on [#channel / all]"),
    ]),
    ("economy", "economy & casino", "daily, work, shop, slots, blackjack", [
        ("{p}daily", "free coins every day // {p}work"),
        ("{p}bal [user]", "balance // {p}give <user> <amount> // {p}rich"),
        ("{p}shop", "buy roles and items // {p}buy <#>"),
        ("{p}cf <bet> heads / tails", "coinflip // {p}cf @user <bet> to duel"),
        ("{p}slots <bet>", "also {p}bj <bet>, {p}crash <bet>, {p}dice <bet>"),
        ("{p}roulette <bet> red / black / odd / even / low / high / 0-36", "bets can be half, all or 1.5k"),
        ("{p}eco give / take / set / reset", "admins: change someone's balance"),
    ]),
    ("info", "info & stats", "stats, leaderboards, server info", [
        ("{p}stats [user / #channel]", "messages, voice hours and top channels"),
        ("{p}top [day / week / month]", "most active people"),
        ("{p}server", "everything public about this server"),
    ]),
    ("automod", "automod", "antispam and banned words", [
        ("{p}antispam", "show the settings // on / off"),
        ("{p}antispam limit <messages> <seconds>", "how fast is too fast"),
        ("{p}antispam action <timeout / kick / ban>", "what happens // {p}antispam timeout <minutes>"),
        ("{p}antispam ignore <#channel>", "toggle a channel // {p}antispam exempt <@role>"),
        ("{p}bannedwords add <word, word>", "auto-ban words // remove <word> // list // clear"),
    ]),
]

HEART = "🤍"


def _usage_names(usage: str) -> set:
    return set(re.findall(re.escape(m.PREFIX) + r"([a-z0-9]+)", usage.replace("{p}", m.PREFIX)))


def listed_names() -> set:
    names = set()
    for _, _, _, rows in CATEGORIES:
        for usage, what in rows:
            names |= _usage_names(usage) | _usage_names(what)
    return names


def unlisted_commands() -> list:
    listed = listed_names()
    out = []
    for c in sorted(m.bot.commands, key=lambda c: c.name):
        if c.hidden or c.name == "help":
            continue
        if c.name not in listed and not (set(c.aliases) & listed):
            out.append(c)
    return out


def categories():
    cats = list(CATEGORIES)
    extra = unlisted_commands()
    if extra:
        cats.append(("other", "other", "everything else", [(m.usage_of(c).strip("`").replace(m.PREFIX, "{p}", 1),
                                                          (c.short_doc or "").lower() or "—") for c in extra]))
    return cats


def _line(usage, what):
    p = m.PREFIX
    return f"`{usage.replace('{p}', p)}` – {what.replace('{p}', p)}"


def command_view(cmd):
    p = m.PREFIX
    lines = []
    for _, title, _, rows in CATEGORIES:
        for usage, what in rows:
            if cmd.name in _usage_names(usage):
                lines.append(_line(usage, what))
    if not lines:
        lines.append(m.usage_of(cmd) + (f" – {cmd.short_doc.lower()}" if cmd.short_doc else ""))
    body = "\n".join(dict.fromkeys(lines))
    extra = []
    if cmd.aliases:
        extra.append(("also works as", " ".join(f"`{p}{a}`" for a in cmd.aliases)))
    subs = [s for s in getattr(cmd, "commands", []) if not s.hidden]
    if subs:
        extra.append(("sub commands", "\n".join(m.usage_of(s) for s in sorted(subs, key=lambda s: s.name))[:1024]))
    if extra:
        body += "\n\n" + "\n\n".join(f"{k}; {v}" for k, v in extra)
    cat = next((title for _, title, _, rows in CATEGORIES if any(cmd.name in _usage_names(u) for u, _ in rows)), None)
    return ui.panel(f"help // {p}{cmd.qualified_name}", body, footer=f"in {cat}" if cat else None)


CAT_ICONS = {"mod": "shield", "warn": "alert", "channels": "hash", "tickets": "ticket", "community": "users",
             "profiles": "user", "fun": "game", "economy": "coin", "info": "activity", "automod": "filter", "other": "grid"}


def _menu_select(current):
    opts = [discord.SelectOption(label="home", value="home", description="all categories", default=current is None,
                                 emoji=ui.emoji("grid"))]
    for key, title, blurb, _ in categories()[:24]:
        opts.append(discord.SelectOption(label=title, value=key, description=blurb[:100], default=key == current,
                                         emoji=ui.emoji(CAT_ICONS.get(key, "grid"))))
    return discord.ui.Select(placeholder="pick a category…", options=opts)





def category_text(key: str):
    cats = categories()
    i, (k, title, blurb, rows) = next((i, c) for i, c in enumerate(cats) if c[0] == key)
    return title, blurb, "\n\n".join(_line(u, w) for u, w in rows)[:3800], f"{i + 1} / {len(cats)} // {m.PREFIX}help <command> for details"


class HelpMenu(discord.ui.LayoutView):

    def __init__(self, author_id: int, current: str = None):
        super().__init__(timeout=300)
        self.author_id, self.current, self.message = author_id, current, None
        self.select = _menu_select(current)
        self.select.callback = self.pick
        if current is None:
            self.add_item(ui.container(discord.ui.TextDisplay(HEART),
                                       ui.divider(), discord.ui.ActionRow(self.select), accent=style.ACCENT))
            return
        title, blurb, body, foot = category_text(current)
        title, icon_name = f"help // {title}", CAT_ICONS.get(current, "grid")
        head = ui.heading(title, sub=blurb, icon_name=icon_name)
        self.add_item(ui.container(discord.ui.TextDisplay(head), ui.divider(), discord.ui.TextDisplay(style.lower(body)),
                                   discord.ui.ActionRow(self.select), discord.ui.TextDisplay("-# " + style.lower(foot)), accent=style.ACCENT))

    async def pick(self, interaction: discord.Interaction):
        key = self.select.values[0]
        view = HelpMenu(self.author_id, None if key == "home" else key)
        view.message = self.message
        self.stop()
        await interaction.response.edit_message(view=view)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.author_id:
            return True
        key = self.select.values[0] if self.select.values else "home"
        await interaction.response.send_message(view=HelpMenu(interaction.user.id, None if key == "home" else key), ephemeral=True)
        return False

    async def on_timeout(self):
        self.select.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


def find_category(text: str):
    low = text.lower().strip()
    for key, title, _, _ in categories():
        if low in (key, title) or (len(low) >= 3 and title.startswith(low)):
            return key
    return None


async def send_help(ctx, topic: str = ""):
    topic = (topic or "").strip().lstrip(m.PREFIX)
    if topic:
        cmd = m.bot.get_command(topic.lower())
        if cmd:
            return await m.safe_send(ctx, view=command_view(cmd))
        key = find_category(topic)
        if key:
            view = HelpMenu(ctx.author.id, key)
            view.message = await m.safe_send(ctx, view=view)
            return
        return await m.err(ctx, f"no command or category called `{topic[:40]}`.", title="help", usage=f"{m.PREFIX}help [command / category]")
    view = HelpMenu(ctx.author.id)
    view.message = await m.safe_send(ctx, view=view)
