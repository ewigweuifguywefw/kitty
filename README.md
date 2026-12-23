# Discord bot + control panel

## Everyday use
Double-click **Open Bot Panel.bat**. It starts the bot in the background (no window) and opens the control panel.

The panel lets you:
- **Find a setting** – type in the box at the top of the sidebar (or press `/`) and jump straight to any card
- **Overview** – start / stop / restart the bot, see servers, ping, uptime, and get the invite link
- **Messages** – read channels and send messages (or embeds) as the bot
- **Embeds** – build embeds with a live preview, save templates, and edit embeds the bot already sent
- **Moderation** – automod, warnings, antiraid / antinuke, jail, mod log and AI assist
- **Roles** – edit roles, colours, icons and permissions
- **Community** – welcome & goodbye, autorole, verification, activity, auto responders and giveaways
- **Tickets & shop** – the ticket menu, closed tickets (search + links to their chat), ratings, crypto payments and the shop
- **Economy** – the coin & casino settings
- **Features** / **mage AI** – notifiers, join to create, self purge and the AI
- **Settings** – bot token, the bot's status, start with Windows, shut down
- **Logs** – everything the bot prints (also saved to bot.log)

To start the bot when you log in to Windows, turn on **Start with Windows** in Settings.
Closing the panel window does **not** stop the bot. Use Settings → Shut down for that.

## First-time setup
1. Install Python from https://www.python.org/downloads/ (tick **Add python.exe to PATH**).
2. In the Developer Portal (https://discord.com/developers/applications) → your app → **Bot**:
   turn ON **Server Members Intent** and **Message Content Intent**, then Save.
3. Double-click **Open Bot Panel.bat**, go to **Settings** and paste your bot token.
4. On **Overview**, click **Add to a server**.
5. In Server Settings → Roles, drag the bot's role **above** anyone it should moderate.

## What's in this folder
- `bot.py` – start here: connects to Discord and starts the control app (`panel.py` + `panel.html`)
- `core/` – shared building blocks: the embed style, the `,help` menu, bot helpers, word lists
- `cogs/` – one file per feature: tickets, roblox, socials, economy, verify, uno…
- `cards/` – the pictures and pages the bot draws: profile cards, uno cards, ticket transcripts
- `data.json`, `economy.db`, `stats.db`, `token.txt` – your settings and data (never shared)
- `badges/`, `backgrounds/` – pictures used on the profile cards
- `_old_files/` – the loose .py files from before the folders existed. Nothing uses them; you can delete that folder.

## Troubleshooting
- Run **start.bat** to watch the bot in a console window instead.
- Check **bot.log** in this folder for errors.

## Commands (prefix `,`)
Type `,help` (or `/help`) in Discord for the menu, `,help tickets` for one category, or `,help <command>` for how
a command works. New commands show up in the menu by themselves.

Ticket transcripts: every closed ticket is posted to the transcripts channel with a summary card, the chat in a
thread and a searchable `.html` file (pictures saved inside it). Find old ones with `,transcripts @user`,
`,transcripts #12`, `,transcript 12` or in the app under **Tickets & shop → Closed tickets**.

The economy & casino (fake money) is set up in the **Economy** tab; wallets are saved in economy.db.
The bot's own embeds use the dashed lowercase style (core/style.py); embeds you write yourself are left as-is.
Captcha verification is in **Community → Verification** (use Quick setup the first time).
AI moderation assist is in **Moderation → AI assist** (uses your Anthropic key; off by default).
Activity stats are counted from when this was installed and saved in stats.db.
Self purge (auto-delete the bot's own messages) is in **Features**.
Mod log, warning rules, filters, antiraid, antinuke and jail are set up in the app's **Moderation** tab.
The bot needs Administrator (or: Ban/Kick/Timeout Members, Manage Channels/Roles/Messages, Move Members, View Audit Log, Mention Everyone).
