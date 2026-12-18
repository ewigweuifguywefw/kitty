# What changed: #socute poster fixes

**cogs/socute.py, panel.py, panel.html, core/help_menu.py**
- accessory posts say accessory, not accessorie.
- new category choice hairs + accessories in the command and the panel, next to all, hairs and accessories. default stays all.
- the channel has to be a text channel kitty can post in, in the command and the panel. if posting fails the check says so instead of nothing new, and those items stay queued for the next check.
- a failed panel save no longer half applies, and item names can never ping everyone.

# What changed: #socute new ugc auto post

**cogs/socute.py, bot.py, panel.py, panel.html, core/help_menu.py**
- kitty checks the #socute group every 5 minutes and posts new ugc as it gets published, pink container with picture, price and catalog link.
- first check only marks what is already out, so nothing old spams. posted items never repeat.
- staff: `,socute on/off`, `,socute set #channel`, `,socute ping @role` or `none`, `,socute category all/hairs/accessories`, `,socute check`, `,socute status`.
- panel digests page has the same controls plus check now.

# What changed: manual server vouches say manual

**cogs/vouch.py**
- panel server vouches added without a buyer now show as manual in ,vouches and on vouch cards instead of <@0>.

# What changed: panel vouches by number and payment mark paid

**cogs/vouch.py, panel.py, panel.html**
- the panel vouches tab can add 1 to 500 vouches at once to the server or to a specific person by user id.
- buyer user id and amount paid are optional. when both are given, the amount is logged once toward the buyer spend, tiers and buyer role, and toward the server received total. it is not multiplied by the number of vouches.
- panel-added vouches are marked manual in recent vouches and do not post a pile of messages to the vouch channel.
- payment request rows in the panel now have a mark paid button beside open and cancel. it uses the same confirmed flow as the invoice button, including linked orders, spend, tiers, vouches and receipts. test and giveaway requests do not get the button.

# What changed: invoice mark paid and manual vouches

**cogs/crypto.py, cogs/vouch.py, bot.py, core/help_menu.py**
- crypto invoices now have a staff mark paid button for payments the watcher misses. it confirms the invoice once, logs it as confirmed money, and linked shop, robux, limited and subscription orders run their normal paid flow, including spend, tiers, buyer role, sales log, receipt and vouch prompt.
- standalone confirmed invoices also count toward the buyer spend and tiers and prompt for a vouch. test and giveaway invoices do not get the button and do not count as sales.
- staff can add a vouch by hand with `,addvouch @buyer 50 great service`, or with the add vouch button on `,vouches`. the amount is optional; when given it counts toward the buyer spend, tiers, buyer role and server received total.

# What changed: giveaways can have a chosen winner

**cogs/giveaways.py, panel.py, panel.html, core/help_menu.py**
- `,gpick <id> @user` chooses who wins a live giveaway, `,gpick <id> random` clears it back to random. on an ended giveaway it makes that person a winner right away, with the same announcement and prize prompts as a reroll.
- panel start form has a chosen winner user ids field, blank stays random. every giveaway row has a choose winner button, and a live chosen winner shows in the row.
- chosen winners win even if they never entered. if fewer are chosen than the winner count, the rest are picked random from entrants as before.

# What changed: roblox commands back to how they were

**cogs/roblox.py**
- reverted the kitty pink accent change, roblox commands use their original staff/tier accent again.

# What changed: the profile card pictures themselves are kitty themed now

**profile_card.py, roblox_card.py (new in repo)**
- the card picture modules were never in the repo, only on the pc, so the last update could only theme the container around the card. both modules are now written fresh in the kitty theme and live in the repo under cards/, which is where bot.py loads them from, so pulling replaces the pc copies. the root copies are thin shims that load the cards/ versions.
- new card look: near black background, pink dot grid, pink outline, avatar in a pink ring, display name and handle, badge/tag pills in pink, stat tiles with pink values, id bottom left, ~$ kitty bottom right. banners and custom backgrounds still show behind with a dark shade over them.
- roblox cards keep staff and tier colours for the ring and values (owner gold, manager orange, head admin pink red, admin purple, mod blue, trial mod green, hightier gold, midtier red, lowtier blue), everyone else gets kitty pink. verified, terminated, #BOSS, staff, tier and rap bracket tags, main group, past names and roblox badges details all carried over.
- discord, socials, server and activity cards all use the same renderer, so every profile command matches.
- verified by rendering real previews: hachikodere roblox card with live data, a discord card with badge pills, a server card with no icon, and a staff roblox card.

# What changed: profile commands are kitty pink now, and ,ui shows more

**cogs/modtools.py, cogs/socials.py, cogs/roblox.py, core/ui.py**
- every profile command container now uses the kitty pink accent like the rest of the bot: `,ui`, roblox, tiktok, instagram, twitch, youtube, x, steam and mourn, picture cards and text fallbacks both. before, ,ui fell back to blurple, socials used each platform's colour, and roblox used staff colour or nothing.
- `,ui` body now shows the badge marks line (the pink cat badge emojis, words until they are uploaded), a status/activity line, and the roles line, with the display name as the subtitle when it differs from the username. the card picture ring is kitty pink when the user has no colour of their own instead of the old default.
- `,ui` now also recognises hypesquad events and bug hunter lvl 2 badges, on the card, in the marks line and in the text fallback.
- the ,ui text fallback was rebuilt in the same theme: pink accent, discord // name title, lowercase rows for id, created, joined, top role, status, roles, warnings only when there are any, badges shown even when the person is not in the server.
- core/ui.py card() learned an accent argument so text cards can be themed the same way panels already could.
- verified offline: badge harness 105/105 and a new profile theme harness 12/12 (pink accents on card and text fallback, hypesquad events and bug hunter lvl 2 tags, pink card fallback).

# What changed: vouches are one tap now, no more typing a command

**cogs/vouch.py, bot.py**
- after an order is paid, the bot used to tell the buyer to type `,vouch @seller 5 your message`. most buyers never bothered. the prompt now has five star buttons instead, one tap and the vouch is saved and posted to the vouch channel.
- only the buyer can tap them, anyone else gets a private not for you reply. tapping a different star later changes the rating instead of making a second vouch.
- after tapping a star the message turns into a thank you with an add a message button. tapping it opens a small box where the buyer can write something, and it gets added to the vouch and to the post in the vouch channel.
- `,vouch` still works as before for anyone who wants to type one, and if the buyer already tapped a star for that order, typing `,vouch` in the ticket updates their vouch instead of making a duplicate.
- if the buyer does nothing, the ticket close still auto gives a 5 star vouch like before.
- verified with a new offline harness (40/40 checks, 0 fails): prompt has five star buttons and no type-this-command text, buyer tap saves and posts and edits the prompt to a thank you, non-buyer is rejected, re-tap updates without duplicating, message button opens the box and saves the text, vouch command updates instead of duplicating, auto vouch still works and skips when already vouched.

# What changed: ticket panel emojis no longer show as raw text or overlap

**cogs/tickets.py, panel.html**
- pasting a discord emoji id into a ticket option used to leak the raw `<:name:id>` text into the ticket's first message and into the panel list, where the long string spilled out of its little slot and overlapped the next line. the raw text is gone now.
- in discord, a ticket option's emoji is only ever used as a real button or menu emoji now. a full `<:name:id>` or animated tag still works, a bare id is looked up in the server and only used if that emoji actually exists there, and a plain word, a broken tag or a bare id that does not exist is dropped instead of showing as text. the ticket's first message no longer prints the emoji as text at all, so it can never show a raw tag there.
- in the panel, a pasted discord emoji now shows as the actual emoji image in the ticket option row and in the panel preview, a unicode emoji still shows as itself, and a bare id or broken tag shows nothing instead of a long string. the emoji slot is clipped to its own box, so nothing can spill over the option name or the next row.
- verified with a new offline harness (25/25 checks, 0 fails): full and animated tags parse, bare ids resolve only when the emoji is in the server, malformed tags and plain words are dropped, unicode emojis still work, the posted panel has no raw tag anywhere in it, and the ticket welcome message never contains a raw tag.

# What changed: coinflip duels // challenge someone to a coinflip

**cogs/economy.py, core/help_menu.py**
- `,coinflip` already flipped against the house. it now also does duels: `,cf @user 100` challenges them for 100 coins, `,cf @user 100 tails` challenges them with you on tails. the other side gets the opposite side.
- the challenged person gets a container with accept and decline buttons. only they can press them, and they have 60 seconds. if they decline or run out of time, your bet is refunded.
- on accept, both bets go in and the coin flips. winner takes the whole pot (both bets, no house edge), loser gets nothing. the result shows both balances.
- you cannot duel yourself, a bot, or someone already in a duel, and you cannot start a duel you cannot afford. if the other person spends their coins before accepting, the duel is cancelled and you are refunded.
- solo flips are unchanged, still against the house with the normal edge. the help menu now lists the duel form.
- verified with a new offline harness (36/36 checks, 0 fails): challenge deducts and sends accept/decline, only the target can click, accept settles the pot and clears the duel, decline and timeout refund, self/bot/no-bet/broke and double-duel are all rejected, accept with a broke target refunds.

# What changed: the look sliders no longer spray unsaved changes text everywhere, and panel see-through works again

**panel.html**
- moving a slider in the appearance tab made the words unsaved changes appear all over the swatches and sliders. the cause was the unsaved changes tracker: it watched every button added to the page, including the little color swatch buttons, and when a slider moved it wrote unsaved changes into each swatch button as if it were a save button. the tracker now only watches real save buttons, so the swatches stay clean. the save button label is also cleaned when it is first read, so the text can never pile up.
- the panel see-through slider did nothing because the cards were solid and nothing read the transparency value it writes. the card, tab and stat surfaces now use the panel color with that transparency, so moving the slider actually makes the panel more or less see-through. the panel color picker still controls the color, the slider controls how see-through it is.

# What changed: card hearts now show as hearts, and the left sidebar scrolls

**panel.html**
- the little hearts on the cards were showing as the text u2661. the css used a javascript style escape that css does not understand, so it printed the code instead of the heart. the hearts are now the real heart character, so they render pink like the rest of the theme.
- the left sidebar could not be scrolled, so settings below the fold could only be reached through search. the nav list now scrolls inside the sidebar on its own, with the brand and search staying at the top and your bot card staying pinned at the bottom.

# What changed: per-bot tabs at the top of the panel and separate ai and roblox keys per bot

**panel.html, panel.py, bot.py, cogs/ai.py, cogs/roblox_cloud.py, .gitignore**
- the panel now has a tab for each bot at the top, above every page. each tab shows that bot's live discord username when it is online, and its name (bot 1 or bot 2 unless renamed) when it is offline. the tab for the bot you are looking at is highlighted. clicking a tab switches the whole panel to that bot, using the same select the old view this bot button used, and the panel reloads.
- the old view this bot button in the bots card is gone, since the tabs do the same thing. the card still has the name and token fields and the save button.
- bot 2 now has its own anthropic key file (anthropic_key_2.txt), roblox key file (roblox_key_2.txt) and ai style file (ai_styles_2.json). bot 1 keeps the old filenames. if a bot 2 file does not exist yet, bot 2 reads the shared file, so nothing breaks on setups that only have the shared files.
- the ai tab key field and the roblox key field read from and write to the selected bot's own file only. saving a key while bot 2 is selected never touches bot 1's file, and the other way round.
- the ai module is now resolved through the same per-bot proxy as the other cogs instead of being fixed to whichever bot was selected when the panel started, so switching bots also switches which ai module the panel talks to.
- tokens.json is unchanged and still holds both bot tokens.
- the new key and style filenames are in .gitignore, so they can never be committed.
- verified with the offline harnesses (0 fails): new bottabs keys harness 68/68, twobots load 36/36, twobots 64/64, twobots e2e 15/15, digest 127/127, digest tab 36/36, digest panel 26/26, paymethods 46/46, typed 119/119, dropdown 125/125, verifybutton 45/45, verifycolor 31/31, badges 105/105, nitro 264/264.

# What changed: the panel is now called kitty

**panel.html, panel.py, cogs/modtools.py, cogs/economy.py, cogs/responders.py, cogs/aimod.py, Open Bot Panel.bat**
- the panel app is renamed from xdlol to kitty everywhere you see it: the browser tab title, the brand in the sidebar (now kitty with management under it), the ai tab (now kitty ai), the reloading and bot-not-running screens, the reload confirm, and the audit log reasons (now kitty app). the bot's own name was already kitty, so the panel matches it now.
- the panel window title in open bot panel is now kitty bot. the file is still called open bot panel so no shortcut breaks.
- the audit reason parsing in modtools was updated to match, so panel actions still show as kitty app in the logs instead of the raw reason text.
- this panel.py already includes the __main__ crash fix from the last update, so if that zip is not installed yet, this one covers it and the panelmainfix zip can be skipped.
- internal ids that nobody sees were left alone: the api user agents, the banner filename prefix and the container draft storage key.
- verified with the offline harnesses (0 fails): twobots load 36/36, twobots 62/62, twobots e2e 15/15, digest 127/127, paymethods 46/46, and the panel-as-main-program repro still resolves imports to the selected bot on both slots.

# What changed: panel crash fixed when it runs as the main program (two-bot mode)

**panel.py**
- the panel crashed on the health and modtools pages with `AttributeError: 'NoneType' object has no attribute 'store'` whenever it was started by double-clicking Open Bot Panel, because the two-bot loader figures out which bot a plain `import antinuke` or `import modtools` belongs to by looking at the call stack for the panel module, but it only recognised the panel under the name `panel`, while double-clicking runs it as `__main__`. the loader then fell through to the plain top-level cog copies, which never get their bot link set, so any call to their settings crashed. the stack check now recognises both `panel` and `__main__`, so the imports resolve to the selected bot's own copies.
- both bots still log in fine and nothing else changes. the fix only affects how the panel resolves plain cog imports when it is the main program.
- verified with a repro that runs panel.py as `__main__` (0 fails): the loader now returns the selected slot instead of 0, `import antinuke` and `import modtools` resolve to the selected bot's copies, and their settings calls work on both slot 1 and slot 2. existing harnesses still pass: twobots load 36/36, twobots 62/62, twobots e2e 15/15, digest 127/127, digest tab 36/36, digest panel 26/26, paymethods 46/46.

# What changed: robux and limiteds invoices now appear on buttons style with more than 5 payment methods

**cogs/robuxshop.py, cogs/limiteds.py**
- the invoice never appeared when the bot was on buttons style and more than 5 payment methods were set, because all the pay buttons were built as one action row and discord only allows 5 buttons per row, so the view failed to build and the invoice send died silently. the pay buttons are now split into rows of max 5, same chunking the shop panel already uses, with the staff buttons and the giftcard balance button on their own row after the payment rows.
- the invoice send in robux and limiteds order creation now catches any failure instead of only http errors, so a view building failure can never silently kill the order again, and the buyer still gets the "your order ticket is open" followup.
- the dropdown path, the methods shown and the invoice content are unchanged.
- verified with the repro script (0 fails) and a new offline harness (16/16 checks): buttons style with 7 methods builds and shows all 7 pay buttons across 2 rows plus staff, dropdown still works, 5 or fewer methods stay on a single row, and 0 methods still shows the "staff will tell you how to pay" text, for both robux and limiteds.

# What changed: verify button colour setting for the discord verify panel

**cogs/verify.py, panel.html, panel.py**
- the verify button in the discord verify panel now has a colour setting, next to the button text and emoji fields in the verify panel card. pick one of blurple, grey, green or red, and the button in discord uses that discord button style. discord buttons can only be one of those four styles, so there is no hex picker for it.
- defaults to green, so nothing changes until a colour is picked. a bad value falls back to green. the container accent still comes from the panel color setting, and the button label and emoji are unchanged.
- verified with an offline harness (45/45 checks): each of the four styles renders the verify button with that style, a bad style falls back to green, the default is green, the container accent and button label and emoji are unchanged, the setting saves and reads back through the panel api, and the tab colour setting from the last update is untouched.

# What changed: verification tab colour setting in the panel

**panel.html, panel.py, cogs/verify.py**
- the verification tab has its own colour setting now. pick a colour on the verification tab (tab colour row, under the verification settings) and the verification tab button and the whole verification pane take that colour, so the tab stands out. leave it blank for the default look.
- the colour is stored per server and validated as a hex code like #ff5599, bad values are rejected cleanly. it applies as soon as the server loads, so the tab button is coloured before the tab is opened.

---
# What changed: zelle is now a payment method, with links on all four manual methods

**cogs/shop.py, cogs/proxy.py, cogs/setupcmds.py, panel.html, panel.py**
- zelle is now a payment method in the shop, next to paypal, cash app and venmo. set the zelle phone or email in the panel shop settings or with `,setup shop zelle <phone or email>`, then add zelle to the payment options. it only shows on orders when a zelle handle is set.
- zelle has no direct payment page, so the link is built from the handle: an email gives a mailto link, a phone number gives a tel link that opens the bank app. the invoice still shows the zelle phone or email clearly as the address to send to, with an open zelle button. a handle that is neither a clear email nor a phone number shows as plain text with no button and never crashes, and it is not offered as a payment option.
- paypal, cash app and venmo links work as before and show on the invoice with the open button: cash.app with the amount, paypal.me with the amount, venmo with a pay link and the amount.
- sellers can pick zelle as a proxy payout method too, entering a phone number or email.

# What changed: both bots run at the same time, the panel switches which one it shows

**panel.html, panel.py, bot.py, cogs/stats.py, cogs/economy.py, Open Bot Panel.bat**
- both bots now run at the same time from the panel, each with its own token from tokens.json. switching no longer stops one bot to start the other.
- the bots card on the settings page now has a view this bot button instead of a switch button. picking it only changes which bot the panel shows, then reloads the whole panel so every tab, every setting, every guild list and every config page shows that bot. neither bot restarts or drops offline, the switch is instant.
- each bot keeps its own data: bot 1 uses data.json, stats.db and economy.db, bot 2 uses data2.json, stats_2.db and economy_2.db, so the two bots never step on each other.
- each bot can be started and stopped on its own from the panel. if one bot's token is bad it shows the clean login error for that bot only and the other bot keeps running.
- the tokens.json format is unchanged and the old token.txt still migrates into slot 1. the panel now opens with panel.py instead of bot.py, so open bot panel.bat runs panel.py.
- verified with offline harnesses (62/62 panel checks, 36/36 double load checks, 15/15 live panel checks): both bots start at once with different tokens, selecting one shows its guilds, presence and user and selecting the other shows its own, stopping one leaves the other online, a bad token on one errors cleanly without touching the other, a token fix restarts only that bot, the selection persists across panel restarts, selecting never restarts either bot, tokens never leak in any response, and the panel js passes node --check. the digest panel and tab harnesses still pass (26/26, 36/36).

# What changed: host two bots and swap between them

**panel.html, panel.py**
- the settings page has a new bots card with two slots, each with its own name and token. both bots share the same settings and data, only the discord account changes when you swap.
- paste a token into a slot and hit save. the panel never shows a token back, only whether one is saved and the bot username once it is online.
- hit switch to this bot on the inactive one and the panel stops the running bot cleanly and starts the other one with its token. no panel restart needed. if that slot has no token it tells you to paste one first, and if discord rejects the token you get the same clean login error the panel already uses.
- the active bot is remembered in tokens.json next to token.txt, so reopening the panel starts the same bot that was active. an existing token.txt is picked up into slot 1 the first time.
- the old bot token card still works and now saves into the active bot's slot.
- verified with an offline harness (38/38 checks): both tokens save and read back without ever leaking the values, the active bot persists on disk, switching stops one bot and starts the other with the right token, switching to an empty slot errors cleanly and leaves the running bot alone, a bad token shows the clean login error, the legacy token.txt migrates into slot 1, and the panel js passes node --check. the digest panel and tab harnesses still pass (26/26, 36/36).

# What changed: market digest links and honest uswap entry

**cogs/digest.py, panel.py, panel.html**
- the discord digest now links out everywhere the panel already did: every crypto symbol links to its coingecko coin page, every memecoin symbol links to its dexscreener pair page, the best investment coin links to its page too, and every exchange name links to that exchange's website. the `,exchanges` command and the panel post exchanges now button link the exchange names the same way. entries with no url still show as plain text.
- uswap is still always pinned at the top of the exchanges list, but its entry is honest now: it is a cross-chain swap service at https://app.uswap.net/, not a centralised exchange, so it has no trust score and no maker/taker spot fees. the old entry invented trust 10 with 0.10% maker and taker fees. the pinned line now shows pinned and its real fee instead: 0.5% swap fee, 0% on weekends. in the panel exchanges table the uswap row links to app.uswap.net, shows pinned in the trust column, and shows the fee note across the maker and taker cells. the other exchanges still show their trust score and base tier maker/taker fees, and their fee ranking is unchanged.
- the discord digest container is rebuilt so the links are actually clickable in discord: the markdown links stay in the text, and a dropdown is added underneath instead of link buttons. picking an option replies ephemerally with just that link, so only the person who picked it sees it. the dropdown holds the best investment, the top crypto, the top memecoin, uswap, and the top other exchange, each with a short description. the sections are separated by real dividers now instead of one plain block, with a clear best investment section at the top, then crypto, memecoins and exchanges. `,exchanges` gets the same dropdown for uswap and the next four exchanges.
- verified with offline harnesses (127/127 digest checks, 26/26 digest panel checks, 36/36 digest tab checks): discord digest lines link coins, memecoins, the best investment and exchanges, the exchanges command links names, uswap is first, links to app.uswap.net, shows the fee note with no fake trust or maker/taker numbers, the panel exchanges table links uswap and shows the note, the digest container has a link dropdown instead of buttons with an ephemeral link reply on pick, and dividers between sections, and the other exchanges render and rank exactly as before.

# What changed: dedicated digests tab with links, tidy layout and scam filters

**panel.html, panel.py, cogs/digest.py**
- the digests now live in their own dedicated tab in the panel sidebar, not inside tickets and shop. the market digest settings card moved there unchanged, and the tab also has a today's digest preview and an exchanges card.
- the preview shows the best investment of the day at the top, then the crypto gainers and the memecoins as tidy lined up rows with symbol, price and change. every coin and memecoin links out to its page in a new tab, coingecko for the crypto gainers and dexscreener for the memecoins, and the best investment links to that coin too.
- the exchanges card is now a tidy table with columns for exchange, trust, maker fee and taker fee instead of a plain text block. every exchange name links out to that exchange's website in a new tab, uswap is still always pinned at the top, and a post exchanges now button posts just the exchanges list to the digest channel, or dms the owner if no channel is set.
- memecoin scam filters: the digest only shows memecoins with at least $10,000 liquidity, $5,000 24h volume, 50 transactions in the last 24h, a pair at least an hour old, and a $250,000 market cap when dexscreener reports one. pairs on the main dexes for each chain (raydium, orca, meteora, pancakeswap) are preferred over other dexes when a token has more than one pair. dexscreener does not report whether liquidity is locked or burned, so that check is not possible from its data.
- crypto scam filters: the digest only shows coins with at least a $10,000,000 market cap, $1,000,000 24h volume, and a coingecko market cap rank in the top 500. coingecko's markets data does not say which exchanges list a coin, so the rank and volume are the stand-in for widely listed and really traded.
- verified with offline harnesses (33/33 panel tab checks, 25/25 digest panel checks, 99/99 digest checks): the digests tab renders with the preview card, the settings card and the exchanges table, the old tickets and shop digest tab is gone, the preview links point to the right coingecko and dexscreener pages and the best investment links to its coin, the exchanges table has uswap first with the rest linking out, settings still round-trip and stay in sync with the discord commands, post now and post exchanges now work to a channel and fall back to the owner dm, both fail cleanly when the apis fail, and the new crypto and memecoin filters exclude tiny market cap coins, low volume coins and pairs, very new pairs and low transaction pairs while passing coins still show. panel.py compiles and the panel script passes node --check.

# What changed: market digest and exchange finder - daily top gainers and lowest fee exchanges

**cogs/digest.py, bot.py**
- `,digest` shows the top 10 gainers right now, split into crypto and memecoins, each with symbol, price and 24h percent gain. it highlights the single best investment of the day with a line like "if you put $100 into x this morning you would have $y now", computed from the 24h gain.
- crypto gainers come from coingecko and memecoin gainers come from dexscreener on solana and bnb chain, with a coingecko meme fallback if dexscreener has nothing. both are free with no api key needed. if an api fails the digest shows what loaded and says the other part couldn't load, and the bot never crashes.
- the digest can also post on a schedule: `,digest set <#channel>` picks the channel, `,digest time <hours>` sets the interval from 1 to 168 hours (default 24), `,digest on` and `,digest off` turn the scheduled post on and off, `,digest markets <crypto, memecoins or both>` picks which markets to include, and `,digest status` shows the current setup. if no channel is set the scheduled digest dms the server owner. the config commands are staff only.
- `,exchanges` lists the lowest fee crypto exchanges with a high trust score, ranked by lowest taker fee first. each line shows the exchange name, trust score, maker fee and taker fee. trust scores come from coingecko and only exchanges with a trust score of 8 or higher are shown, with fees from each exchange's published base tier spot fee schedule. uswap is always pinned at the top of the list. the top 5 exchanges also appear as their own section in the digest, on demand and scheduled.
- verified with an offline harness (99/99 checks): crypto gainers sorted with the market cap floor, memecoin gainers from dexscreener with best pair by liquidity and the coingecko fallback, best investment math, digest in both and single market modes, api failures on one or all sources, config commands with staff gating and bad input rejected, scheduled posts to the channel, owner dm fallback with no channel or a missing channel, skipping when disabled or not due, and exchange trust filtering, fee ranking and the exchanges section in the digest.

# What changed: custom kitty badges on ,ui, remade high quality, now application emojis, cat feature removed

**cogs/modtools.py, bot.py**
- the badges on the `,ui` userinfo card are now custom kitty designs instead of discords default badges. each badge is a soft pink circle in the bots #ff8fab accent with a clean white icon, remade with the image tool at high quality. there are 12 of them, one per badge: kitty_bot (robot), kitty_owner (crown), kitty_staff (shield with check), kitty_partner (heart), kitty_supporter (star), kitty_dev (code brackets), kitty_botdev (gear), kitty_bughunter (bug), kitty_mod (grad cap), kitty_booster (gem), kitty_timeout (clock), kitty_jailed (padlock). the png files are 128x128 with a transparent background and live in workspace/bot_badges/.
- these are now the bots application emojis, not server emojis. upload them in the discord developer portal: open the kitty application (id 1571832372385550506), go to emojis, upload each png with the exact name above. the bot looks them up by name from its own application emoji list, so no ids to configure and they work in every server.
- the text fallback for `,ui` now shows the custom badges: the status row uses the kitty booster, timeout and jailed emojis instead of the generic diamond, mute and lock, and there is a badges row listing the users discord badges (bot, owner, staff, partner, early supporter, active dev, bot dev, bug hunter, mod alumni) with the matching kitty emoji. if an emoji has not been uploaded yet it falls back to the plain badge word, so nothing breaks before the upload. the app emoji list is cached and refreshed at most every 5 minutes.
- the card data passed to the image card now includes a badges map (tag to emoji name) next to the tags, so the image card can draw the custom badges once its renderer is updated. the tags themselves are unchanged, so the current image card keeps working exactly as before.
- the custom emoji markup survives the bots lowercase styling because it is protected angle bracket text, while the old unicode emojis were stripped by it, so the custom badges are the ones that actually show.
- the cat feature is gone: the cats cog is deleted, the bot.py wiring and all cat lines on the `,ui` card are removed, and the install deletes cogs/cats.py from the live bot. the `,adopt`, `,cat`, `,petcat`, `,feed`, `,play` and `,release` commands no longer exist.
- verified with an offline harness (105/105 checks): app emoji lookup by name, cache refresh and fallback when an emoji is missing, card data badges map covers every tag, text fallback shows custom emojis in the status and badges rows, falls back cleanly without them, and the cats cog file is gone with no cats references left in bot.py or modtools.py and no cat row on the ,ui card.

# What changed: nitro giveaways - nitro as a third giveaway prize type

**cogs/giveaways.py, bot.py**
- `,gstart <duration> 1 nitro` starts a nitro giveaway. the bot dms the host for the nitro code (full discord.gift link or just the code), and the giveaway does not start until one is provided.
- when a winner is drawn the bot automatically dms them the full discord.gift link. if the winner's dms are off it rerolls to the next person, up to 10 rerolls or the number of entrants, never re-picking anyone already tried or already a winner.
- if nobody can receive dms the giveaway ends and the host is told the code was not delivered. the code is never posted in a channel or logged, and it is cleared from the giveaway record once delivered or when the giveaway ends. nitro giveaways always have 1 winner. crypto and robux giveaways work exactly as before.
- verified with an offline harness (264/264 checks): code collection via dm, winner dm delivery, dm-off reroll, reroll cap, and crypto/robux regression.

# What changed: setup dropdowns - every setting settable with dropdowns, no typing needed

**cogs/setupcmds.py**
- `,setup` now shows an area dropdown with all 14 areas instead of a text list. picking an area shows its settings card and a setting dropdown, with the area dropdown kept so you can switch areas without retyping. picking a setting shows its current value and a picker: on/off and fixed choices get a value dropdown, channels get a channel select, roles get a role select, numbers text colors and links get a button that opens a text input.
- the add and remove management settings (items, bundles, types, staff roles, tiers, levels, warn rules, autoreplies, domains, ignores) get a dropdown or modal path where it works, and the ones that are too complex for dropdowns show the exact typed command in the card.
- applying a value reuses the same setter and validation as the typed command, so the live post or panel refresh behaves the same.
- only the staff member who ran `,setup` can use the dropdowns. the typed `,setup` commands work exactly as before.
- verified with an offline harness (125/125 dropdown checks, 119/119 typed checks): the area dropdown lists all 14 areas, every picker type shows correctly, applying a value round-trips into the store, and non-staff users are blocked.

# What changed: tickets tab - one card per ticket type

**panel.html, panel.py, cogs/tickets.py**
- the tickets tab now has one card per ticket type: order tickets, robux orders, limiteds orders, proxy orders, seller pass, cashout, bundle orders, gift card orders, auction win, giveaway claim. each card has its own next ticket number, category, and transcript log channel, and the four shop types (robux, limiteds, bundle, gift card) also have their own open tickets per person limit.
- the open tickets per person limit moved out of the robux shop, limiteds, bundles, and gift cards tabs into the matching ticket type card.
- per-type categories now actually control where that type's tickets go instead of being ignored when a shop had its own category set.
- verified with an offline harness (57/57 checks): the panel renders 10 type cards with their own category, log channel, next number and save button, and the ticket counter, category and log writes all round-trip through the panel api.

# What changed: in-discord setup commands - every feature settable with `,setup`

**new cog: setupcmds, bot.py wiring, automod now included**
- `,setup` on its own lists all 14 areas. `,setup <area>` shows the current settings for that area. `,setup <area> <setting> <value>` changes one setting. everything is staff only (owner, admin, manage server, or a ticket staff role) and every reply is a container, never an embed.
- robux shop: `,setup robux rate <amount>`, `stock <number>`, `addstock <number>`, `presets <1000,5000,10000>`, `note <text>`, `panel_channel <#channel|none>`, `stock_channel`, `log_channel`, `max_tickets <0-25>`, `post_style <global|buttons|dropdown>`, `post_color <#hex|none>`, `panel_title`, `stock_title`.
- limiteds shop: `,setup limiteds rap_rate <amount>`, `show_rate <on|off>`, `reserve_minutes <1-1440>`, `note`, `panel_channel`, `stock_channel`, `log_channel`, `max_tickets`, `post_style`, `post_color`, `panel_title`, `stock_title`, plus `item add <item id> [manual price]`, `item remove <item id>`, `item list`.
- shop: `,setup shop title`, `description`, `placeholder`, `welcome`, `cashapp_note`, `color <#hex>`, `image <link>`, `cashapp <$cashtag>`, `paypal`, `venmo`, `category`, `customer_role`, `buyer_role`, `sales_channel`, `methods <cashapp,paypal,...>`, `dm_delivery <on|off>`, plus `tier <1-6> <min spend> [@role]`, `tiers` to list the six spend tiers, `item add <name> <price> [stock]`, `item remove`, `item set <item> <field> <value>`, `item list`, and the same add/remove/set/list for `sub` (subscriptions need a name, price, days and a role).
- crypto: `,setup crypto address <btc|ltc|eth|sol> <address>`, `confirmations <coin> <number>`, `timeout <minutes>`, `min_usd`, `max_usd`, `staff_only <on|off>`, `only_tickets <on|off>`, `log_channel`. max is clamped up to min if you set it lower.
- tickets: `,setup tickets category`, `log_channel`, `ask_reason`, `dm_transcript`, `ping_staff`, `show_claim`, `ratings`, `staff_close_only`, `claim_rename`, `ping_opener`, `max_open`, `open_cooldown`, `name`, `welcome`, `auto_close_hours`, `unpaid_close_minutes`, `panel_style <global|buttons|menu>`, `menu_placeholder`, `panel_title`, `panel_description`, `panel_color`, `panel_button`, `panel_emoji`, `panel_image`, plus `staff_role add|remove <@role>`, `required_role add|remove <@role>`, `typecat <type> <category|none>`, `typelog <type> <#channel|none>`, `counter <type> <number>` (per-type counters were panel-only before, and now settable), `type add|remove|set|list`, `type ping|req|staff <type> add|remove|list <@role>`, and `autoreply add <trigger> | <reply>`, `autoreply remove|list`.
- vouch: `,setup vouch channel <#channel|none>`.
- bundles: `,setup bundles enabled`, `max_tickets`, `panel_channel`, `panel_title`, `post_color`, plus `bundle add <name> <robux> <limited id> [discount%]`, `bundle remove|set|list`.
- gift cards: `,setup giftcards enabled`, `presets <5,10,25>`, `expiry_days`, `max_tickets`.
- auctions: `,setup auctions enabled`, `duration <hours>`, `increment <amount>`, `pay_window <hours>`, `channel`.
- leveling: `,setup leveling enabled`, `xp_message`, `msg_cooldown`, `xp_dollar`, plus `level add <xp> [@role] [reward]`, `level remove <xp>`, `level set <xp> <field> <value>`, `level list`.
- watchlist and restock alerts: `,setup watches enabled`, `dm_alerts`, `drop_pct`, `cooldown_hours`, `max_per_user`, `alert_channel`, plus `watch remove <@user>` to clear someone's watches.
- proxy: `,setup proxy enabled`, `seller_role`, `robux_enabled`, `limiteds_enabled`, `mm_fee <percent>`, `ticket_category`, `mm_ping_role`, `max_listings`, `warranty_days`, `payout_methods`, `instructions_dm`, `poison_warning`, `payout_welcome`, `ticket_warning`, `pass_text`, `pass_line`, `pass_color`, plus `tier add <name> @role [max listings] [fee%]`, `tier remove|set|list`, and `pass add <name> <tier id> <price> <days>`, `pass remove|set|list` (pass set also takes `tier <tier id>`).
- automod: `,setup automod invites`, `links`, `allow_gifs`, `max_mentions`, `caps`, `caps_percent`, `caps_min`, `raid_enabled`, `raid_joins`, `raid_seconds`, `raid_min_age`, `raid_minutes`, `nuke_enabled`, `nuke_seconds`, `nuke_punishment <strip|kick|ban>`, `nuke_restore`, `nuke_restore_minutes`, `modlog_channel`, `modlog_actions`, `modlog_automod`, `modlog_messages`, `modlog_joins`, plus `domain add|remove <domain>`, `ignore add|remove <#channel>`, and `warn add <count> <timeout|kick|ban> [minutes]`, `warn remove <count>`, `warn list`.
- style: `,setup style global <buttons|dropdown>` sets the global buttons/dropdown switch, `,setup style robux|limiteds <buttons|dropdown>` overrides one shop. changing a shop to buttons or dropdown also updates its live post.
- changing a setting refreshes the live post or panel for that feature the same way saving in the panel does, so the change shows up right away. a refresh failing never blocks the save.
- the automod cog is now included in this update and wired into bot.py, so a bot that installed the automod zip keeps `,automod` working and a bot that never installed it gains it. nothing else about automod changed.
- ticket type questions and custom ticket slash commands are still panel-only, they are too complex for chat commands. everything else the panel can set is now settable with `,setup`.
- verified with an offline harness (177/177 checks): every new command registers, every setting round-trips through the command into the store, and bad input is rejected cleanly.

# What changed: help menu - white heart home, cleaner category panels

**core/help_menu.py, core/style.py**
- the help home screen no longer lists the prefix, slash info and every category. it shows just the white heart emoji and the category dropdown only. picking a category still shows that category's commands the same as before.
- the home screen first had an ascii hello kitty face, then an ascii heart; bless rejected both and sent the white heart emoji, so the home screen now shows just 🤍.
- category panels are cleaner now: the header shows the category's short description under the title, there is a blank line between each command so the list breathes instead of being one dense wall, and the panel has the pink accent bar on the left.
- the accent is now one central pink (style.ACCENT, #ff8fab) that the help panels use, so the bot's look can go pink and cute from one place.
- verified with an offline harness (28/28 checks): the home view builds as heart, divider and dropdown, the category header carries the blurb, the body has blank lines between commands, both containers carry the pink accent, and category views still list every command.

# What changed: wallet tracker - `,coin` price command for any popular crypto

**cogs/wallettrack.py**
- `,coin <symbol, name or address>` shows a coin's price, 24h change, market cap, 24h volume, liquidity, chain and dex, plus a chart link. anyone can use it, no key needed. it checks coingecko first, so every major coin works (btc, eth, sol, bnb, xrp, doge and the rest), and falls back to dexscreener for anything dex-traded. a solana mint or a 0x address goes straight to dexscreener.

# What changed: panel - unsaved changes popup fix

**panel.html**
- the panel asked "unsaved changes, leave without saving?" every time you left a page, even when nothing was changed. the save buttons snapshotted their forms when the panel loaded, before the saved values arrived from the bot, so every form looked changed forever. only real typing or changes in a form now count as unsaved, and the warning only shows when you actually changed something.
- saving a form clears the warning again: every successful save (put) re-snapshots the forms, plus the few saves that use post instead (new notifier, new role, template delete, crypto cancel, modtools renders).

# What changed: wallet tracker - solana wallet copy alerts with pnl in dms

**new cog: wallettrack**
- `,track <wallet address> [name]` adds a solana wallet to track. the bot checks it every 30 seconds and dms the person who added it for every buy and every sell, with token, amount, sol spent or received, price, market cap and a solscan link. sells also show the realized pnl on that sale and the wallet's total realized pnl. only the owner and helpers can use it.
- `,trackpnl <wallet address>` shows the full breakdown: total realized pnl in sol and usd, trades, wins and losses, plus every open position with holding, average cost, current value and unrealized pnl.
- `,tracks` lists every tracked wallet with its realized pnl and trade count. `,untrack <wallet address>` stops tracking one and clears its positions and pnl.
- `,track` on its own shows status and usage. `,track key <helius api key>` saves the helius api key and only works in dm with the bot, never in a server.
- trades come from the helius enhanced transactions api for solana (free key at helius.dev, takes about 2 minutes) and the alchemy transfers api for bnb chain (free key at alchemy.com, enable bnb smart chain for the app in the dashboard or calls fail). the bot reads swap transactions only: buys are a token in plus sol or bnb out, sells are a token out plus sol or bnb in, including wsol and wbnb legs from routers. token to token swaps with no sol or bnb leg are skipped. the chain is picked from the address itself: base58 is solana, 0x is bnb chain. pnl uses average cost per token, in sol or bnb first with a usd equivalent at the current base price. prices and market cap come from dexscreener, sol price from jupiter.
- nothing here touches axiom or any trading account: the bot only watches the wallet on chain and never trades. no private keys or logins are needed, only the free helius api key.

# What changed: batch 4 - shop upgrades, leveling, robux giveaways, trust tools, auctions, restock alerts

**new cogs: watches, bundles, giftcards, leveling, auctions, rep, receipts**
- price watchlist (`,watch`, `,unwatch`, `,watches`): buyers track a limited by id or link. the bot checks rap every 5 minutes and dms them when rap drops by their percent or a copy lists at or below a price they set. restock alerts (`,restock`, `,unrestock`) share the same watch storage but are a separate kind: they fire once when the item is back in stock, then remove themselves. thresholds, cooldown between alerts, max watches per user and dm vs channel alerts are all in the panel.
- bundle deals (`,bundles`, `,bundlepanel`): robux + a limited together for a discount percent. bundles are configured in the panel, posted as a panel, and buying one opens one bundle ticket with one invoice for the discounted total. the limited is reserved like a normal limiteds order and released if the ticket fails.
- gift cards (`,giftcard`, `,redeem`, `,shopbalance`): buy a balance code for someone else. codes are one-time, have an amount and optional expiry, and redeeming adds shop balance to the redeemer's account. balance can pay any shop, robux or limiteds order in full. issued and redeemed codes are listed in the panel with revoke.
- leveling and xp (`,level`, `,levels`): xp for chatting (with cooldown) and for buying (per dollar spent). levels, xp amounts, roles and rewards are all in the panel. leveling never touches spend tier roles: level role sync skips any role used by a spend tier, the buyer role or the customer role, and spend never grants level roles.
- robux giveaways: same giveaway system as crypto, new prize type. `,gstart ... robux:5000` or the panel. the winner gets a giveaway claim ticket, drops their roblox username in it, the host confirms, then robux stock drops by the prize amount and the winner is dm'd. entry requirements work the same as crypto giveaways.
- trust tools: `,rep [@user]` reads only existing data - paid orders, proxy sales, vouches, ticket ratings, closed tickets and the blacklist history - and shows deals, vouches, staff rating and whether they were ever blacklisted. ticket ratings are asked in dm after a ticket closes (already existed) and now show on the vouch page in the panel as staff ratings, separate from vouch counts. every paid order (robux, limiteds, shop, bundles, proxy) now dms the buyer an order receipt.
- auctions (`,auction start|end|cancel|list`): timed limiteds auctions in a channel with a starting price, minimum increment and duration. bids go through a button and modal, the previous top bidder gets an outbid dm, and when time runs out the winner gets an auction ticket and an invoice. if the winner does not pay in the pay window, the item goes back on sale and the next highest bidder is offered it in dm.
- per-type ticket systems: robux, limiteds, proxy, cashout, seller pass, bundle, gift card, auction win and giveaway claim each have their own counter, category setting and transcript log channel, all editable in the panel tickets tab. ticket names keep the same style: robux-0001, bundle-0001, auction-0001, giveaway-0001. existing ticket types keep their counters.
- new staff check `owners.is_guild_staff` (owner, administrator, manage guild, or a tickets staff role) is used for the new staff-gated commands. it does not use the helper bypass, and no existing permission check was widened.

**panel.py / panel.html**
- new tabs under tickets & shop: bundles, gift cards, auctions, leveling, watches. each has its own settings card and list, following the existing tab patterns.
- the tickets tab gained a per-type tickets section: one row per ticket type with its own category and transcript log channel.
- the vouch tab gained a staff ratings section (from closed tickets, not vouches).
- the giveaways form gained a robux prize type with a robux prize amount field, and payout state shows for robux giveaways too.

**cogs/shop.py, cogs/robuxshop.py, cogs/limiteds.py, cogs/proxy.py, cogs/giveaways.py, cogs/tickets.py, core/owners.py**
- paid orders call the shared receipt sender and spend now also awards leveling xp.
- bundle orders decrement robux stock and mark the limited sold on payment, and release the limited if the order is cancelled.
- gift card orders issue the code on payment and dm it to the buyer.
- proxy sales are now recorded in data.json so `,rep` can count them, and proxy buyers get a receipt dm.
- blacklist adds and removes are recorded in a blacklist history list so `,rep` can show whether someone was ever blacklisted.
- tickets now use per-type counters and per-type category/log overrides, and unpaid bundle orders release their limited reservation like normal limiteds orders do.

# What changed: vouch system + spend tracker with tier roles

Two new features for the selling server. Everything Discord-facing in these two features uses Discord's
newer Components V2 containers (framed cards built with the bot's existing `ui.panel` helper), not embeds.
The control panel side is a web page, so that part is unchanged in style.

## Spend tracker + tier roles

**cogs/shop.py**
- Every paid order now adds its price to the buyer's spend total for that server (saved in data.json
  under "spend"). Test orders don't count.
- Six spend tiers live in the shop settings: $500, $1,000, $2,500, $5,000, $10,000 and $100,000. Each tier
  can be pointed at a role in the app. After a payment, the buyer is given the role of the highest tier
  they've reached and any lower tier roles are taken back. Roles the bot can't manage (ones above the
  bot's own role, or roles run by Discord/integrations) are skipped quietly and never break a delivery.
- New command: `,spend` shows your total spend, your current tier and how much more you need for the
  next tier. `,spend @user` works too; normal members can only check themselves, staff can check anyone.

**panel.py**
- The Shop settings now also send and save the six tiers (amount + role) and a top spenders list.

**panel.html (Shop tab)**
- New "Spend tiers" card: six rows, each with an amount box and a role dropdown, saved with the normal
  Shop save buttons. Under it, a "Top spenders" list shows who has spent the most.

## Vouch system

**cogs/vouch.py (new file)**
- `,vouch @user 5 great service` leaves a vouch: 1 to 5 stars plus an optional message. You can't vouch
  for yourself or for bots. If it's used inside an order ticket, the vouch is tied to that order.
- `,vouches [@user]` shows how many vouches someone has, their average stars and the newest five.
- Each new vouch is also posted as a card in the vouch channel (picked in the app).
- After a shop order is paid and delivered, the bot drops a card in the order ticket telling the buyer
  how to leave a vouch for the seller. If the vouch system is ever missing or broken, deliveries carry
  on as normal; it can never block an order.

**bot.py**
- The vouch cog is loaded like the others and wired in with the shop/tickets modules.

**panel.py**
- New settings endpoints for vouches: the vouch channel, the per-person vouch counts and the newest
  vouches.

**panel.html**
- New "Vouch" tab next to the Shop tab (under Tickets & shop): pick the vouch channel, see who has the
  most vouches, and read the recent ones.

## Setting it up

1. Copy the changed files over the ones in your bot folder (bot.py, panel.py, panel.html,
   cogs/shop.py, and the new cogs/vouch.py), then restart the bot from the panel.
2. In the app: Tickets & shop → Shop → Spend tiers: set the role for each tier amount.
3. In the app: Tickets & shop → Vouch: pick the channel vouch cards should post in.

---

# What changed: robux shop (automated robux orders, stock post, price calculator)

A self-service robux shop. A buyer presses an amount, a ticket opens, they pick how to pay, and a
crypto invoice starts on its own — no staff needed until it's time to hand over the robux. Like the
other new features, everything Discord-facing uses Components V2 containers, not embeds.

## Automated orders

**cogs/robuxshop.py (new file)**
- The buy panel is a posted message with one button per preset amount (1,000 / 5,000 / 10,000 /
  50,000 by default) plus a "custom amount" button that asks for the amount in a pop-up form.
  The buttons keep working after the bot restarts.
- Pressing an amount checks the rate is set and the stock covers it (out of stock = a short
  "only X robux in stock" reply and no ticket), works out the price, and opens an order ticket.
- In the ticket the buyer picks BTC, LTC, ETH, SOL or Cash App (only the ones you've set up show).
  Picking a coin starts the crypto invoice for the exact price automatically. Cash App shows the
  $cashtag instead and staff press "mark as paid", same as the normal shop.
- When a crypto payment confirms, the order finishes on its own: the robux stock goes down by the
  amount sold, the buyer's spend total goes up (so the spend tier roles apply to robux sales too),
  the order card flips to paid, and the delivery note is posted in the ticket so you just send the
  robux. The sale is also logged in the shop's sales channel, and the buyer gets the usual vouch
  prompt. Test orders (from the crypto test tools) don't touch stock or spend.

**cogs/crypto.py**
- Payment requests can now be tied to a robux order as well as a shop order. When one confirms,
  the robux shop gets the same "paid" call the shop gets. Nothing else about crypto changed.

**cogs/shop.py**
- The spend recording that already ran on every paid shop order was pulled into one shared helper
  (`record_spend`), so shop orders and robux orders feed the same totals and tier roles. Shop
  behaviour is unchanged.

## Stock post

- A stock message you post once: robux in stock, the rate per 1,000, and every preset amount with
  its price. It edits itself after every sale and after any settings change in the app, so it's
  never stale. `,robuxstock` (staff) re-posts it, `,robuxpanel` re-posts the buy panel.

## Price calculator

- `,calc 10000` shows what that much robux costs in USD and in BTC / LTC / ETH / SOL at the live
  coin prices. `,calc usd 50` does it backwards: how much robux $50 buys. `,price` works too.

**panel.py + panel.html**
- New "Robux shop" tab under Tickets & shop: rate, stock (with an Add stock button), preset
  amounts, the delivery note, channel pickers with Post panel / Post stock buttons, and the list
  of recent robux orders with links to their tickets.

## Setting it up

1. Copy the changed files over (bot.py, panel.py, panel.html, cogs/shop.py, cogs/crypto.py and the
   new cogs/robuxshop.py), then restart the bot from the panel.
2. In the app: Tickets & shop → Robux shop: set the rate per 1,000 robux, your starting stock, the
   preset amounts and the delivery note (e.g. "send your roblox username here").
3. Make sure your crypto addresses (Tickets → Crypto payments) and, if you want it, your Cash App
   $cashtag (Shop tab) are set — buyers only see payment options that are set up.
4. Pick the channels and press Post panel and Post stock.

---

# What changed: blacklist

People on the blacklist can't buy from you. Like the other new features, the Discord side uses
Components V2 containers, not embeds.

**How it works**
- The list is saved per server in data.json (`blacklist`: who, the reason, who added them, when).
- The check sits in the one place every ticket has to go through before it opens, so it covers
  everything at once: the ticket panels and their pop-up forms, the normal shop, and the robux
  shop. A blacklisted person who tries gets one short reply — "you are blacklisted from buying,
  so you can't open tickets" — and nothing opens.
- One thing to know: the bot can't reliably tell a "buying" ticket from a "support" ticket (your
  ticket options are custom), so the blacklist blocks **all** ticket types, not just orders.
  Orders can only happen inside tickets, so there's no way around it by ordering directly.

**In Discord (staff only)**
- `,blacklist add @user reason` — adds them (a user id works too, if they've left the server).
- `,blacklist remove @user` — takes them off.
- `,blacklist list` — shows everyone on it, newest first.
- `,blacklist` on its own shows the three commands. You can't blacklist yourself or a bot.

**In the app**
- Tickets & shop → Tickets → Blacklist (bottom card): the full list with reasons, a remove button
  on each entry, and an add box that takes a user id plus an optional reason.

## Setting it up

1. Copy the changed files over (bot.py, panel.py, panel.html, cogs/tickets.py and the new
   cogs/blacklist.py), then restart the bot from the panel.
2. Nothing else to set up — it works as soon as the bot is back. Add people with
   `,blacklist add @user reason` in Discord or from the app.

---

# What changed: limiteds shop (one-off limited items, reservations, RAP prices)

The robux shop sells a balance; this sells single limited items. Each item is listed once, and
when it's gone, it's gone. Like the other new features, everything Discord-facing uses
Components V2 containers, not embeds.

## Listings and prices

**cogs/limiteds.py (new file)**
- Add a limited in the app by its roblox asset id (a catalog link works too). The bot looks up
  the item's name and RAP itself (Rolimons item data, with roblox's own asset details as a
  backup for the name).
- Prices are either automatic — RAP × your rate — or a manual USD price you type in. The rate is
  a limiteds RAP rate (USD per 1,000 RAP); leave it at 0 and it uses your robux rate instead.
  RAP is re-fetched when you save in the app and whenever the stock post updates, so auto prices
  follow the market without you repricing by hand.

## Buying flow

- The buy post has one button per item for sale (the newest 20 listings), labelled with the name
  and price. Pressing buy **reserves** the item for that buyer for 30 minutes (you can change
  the time in the app) and opens their order ticket.
- In the ticket the buyer picks BTC, LTC, ETH, SOL or Cash App, exactly like the robux shop:
  picking a coin starts the crypto invoice on its own, Cash App shows the $cashtag and staff
  press "mark as paid".
- When the payment confirms, the item is marked sold, the buyer's spend total goes up (tier
  roles apply to limiteds sales too), the delivery note is posted in the ticket, the sale is
  logged, and the buyer gets the usual vouch prompt.
- If the buyer never pays, the reservation runs out on its own (checked every minute), the
  order is marked expired and the item goes back up for sale. Test orders release the
  reservation instead of selling the item.

**cogs/crypto.py**
- Payment requests can now be tied to a limited order as well as a shop or robux order. When
  one confirms, the limiteds shop gets the same "paid" call. Nothing else about crypto changed.

## Stock post

- A stock message listing every item still for sale (and any reserved ones, marked reserved)
  with name, RAP and price. Sold items drop off it. It edits itself after every sale, every
  reservation expiry and every settings save in the app.

## Commands

- `,limiteds` (staff) re-posts the buy post and the stock post.
- `,rap 1029025` or `,rap <catalog link>` shows an item's RAP and what it's worth in USD at
  your rate. `,rap <username>` shows that player's total inventory RAP and its USD value.

**panel.py + panel.html**
- New "Limiteds" tab under Tickets & shop: RAP rate, reserve time, the delivery note, an
  add-item box (asset id, auto/manual, manual price), the listings table with remove buttons,
  channel pickers with Post panel / Post stock buttons, and the list of recent limited orders.
- The default delivery note explains that delivery is by trade, the buyer needs trading
  enabled and 2-step verification on, and roblox trade holds can delay delivery. You can edit
  it in the tab.

## Setting it up

1. Copy the changed files over (bot.py, panel.py, panel.html, cogs/crypto.py and the new
   cogs/limiteds.py), then restart the bot from the panel.
2. In the app: Tickets & shop → Limiteds: set the RAP rate (or leave it at 0 to use your robux
   rate), the reserve time and the delivery note.
3. Add your items with the add box — asset id, auto or manual price.
4. Pick the channels and press Post panel and Post stock. Make sure your crypto addresses
   (Tickets → Crypto payments) and, if you want it, your Cash App $cashtag (Shop tab) are set —
   buyers only see payment options that are set up.

## Panel cleanup + container creator

### How the panel looks now (panel.html, stylesheet only)

The whole control panel got a visual tidy-up. Nothing about how it works changed — only the
stylesheet in panel.html was edited, plus the container preview styles mentioned below.

- One spacing scale everywhere: cards all use the same padding (22px) and the same gap
  between them (18px), pages share the same margins, and setting rows line up the same way
  on every tab.
- Buttons are now the same height as the text boxes and dropdowns next to them (36px), so
  rows of controls sit on one clean line instead of stepping up and down. Small buttons are
  uniformly 30px.
- The bright gradient on the main (primary) buttons is gone — they are flat accent colour
  now, and the red alarm card lost its gradient too. Everything else stays on the neutral
  charcoal/zinc glass palette with the one accent colour, which is still yours to change in
  the Look settings along with the wallpaper, font, corner size and transparency (all the
  theme hooks the panel already had still work exactly as before).
- Corners are a touch rounder and consistent (16px cards, 10px controls), shadows are
  softer, scrollbars are thinner.
- Tables got a little more row padding and a subtle highlight on the row under the mouse.
  Tabs and sidebar items have even heights, and keyboard focus now shows the same soft
  accent ring on buttons and tabs.
- Small screens (under 720px wide) now stack two-column forms into one column and shrink
  card padding and the sidebar instead of squeezing.

### The Embeds tab is now the Containers tab

The old embed builder is gone. The tab (same place in the sidebar, now labelled
"Containers") builds Discord Components V2 containers instead:

- **What you edit:** the message text that sits above the container, an accent colour
  (picker, hex box and swatches, same as before), and a list of text blocks. Each block is
  a chunk of markdown text inside the container. Blocks can be added (up to 10), removed
  and moved up, and each block has a "Separator after" tick that draws a divider line
  under it. The counter in the section header shows the total characters (Discord's limit
  is 4000 across all blocks in one message, and 4000 per block — the panel enforces both).
- **Preview:** the live preview now shows the container the way Discord does — a rounded
  box with the accent colour as its left bar, inside the usual bot message mock. It renders
  markdown as you type, including bold, italic, links, quotes, headings and bullet/numbered
  lists, and updates on every keystroke.
- **Sending:** posting sends a real container (LayoutView + Container with TextDisplay
  blocks and Separators) through the same route as before. No embed is attached.
- **Editing an existing message:** paste a message link as before. If the message already
  has a container, its accent and blocks load back into the editor. If it only has an old
  embed, the embed is converted into blocks on load (author becomes a bold block, the title
  becomes a heading block, the description and each field become blocks, the big image
  becomes an image block, the footer becomes a small subtext block, and the embed colour
  becomes the accent; thumbnails do not carry over). Saving then replaces the message with
  the container and clears the old embed. The editor tells you when a conversion happened.
- **Templates:** templates now save the container spec ({accent, blocks}) in the same
  storage the embed templates used, so the list, names and 100-template limit are unchanged.
  Old embed templates still load: they are converted to blocks the same way as above when
  the template list is fetched. The mini embed builders in the Welcome/Goodbye tabs can
  still copy a template in — a container template lands there as an embed with the blocks
  joined into the description and the accent as its colour.
- The editor draft is kept in the browser as before, under a new key so a stale embed draft
  from the old builder can't break the new one.

### Verification

- panel.html: the script is byte-for-byte identical outside the builder changes (the
  markdown renderer used by the preview is untouched), `node --check` passes, and every
  element id is unchanged except the old embed builder's own fields, which were replaced by
  the block editor's ids (em-blocks, em-blocks-n, em-block-add) consistently — no other
  page references them. All original CSS selectors are still present; new ones were only
  added (focus rings, table hover, container preview). No comments anywhere in the file.
- panel.py: `py_compile` passes and the file still has 0 comments and 0 docstrings. The
  send/load/template routes were exercised end to end against a fake bot: 22 checks passed,
  covering sending a container (accent, block order, separator placement), the empty/bad
  accent/too-long errors, editing a message (old embed cleared, container set), loading a
  container message back into a spec, converting an old embed message, and old templates
  being converted while new ones round-trip unchanged.

---

# What changed: personal assistant (spending + income tracker)

A private money tracker for ranked accounts, used through slash commands. It is real money
logging in data.json (a new global "personal_spend" section) — it has nothing to do with the
fake-money economy or the shop's customer spend tiers. There is no panel page for the tracker
itself; it is a Discord-side personal tool. Like the other new features, everything it sends
uses Components V2 containers, never embeds, and every slash reply is ephemeral (only you see it).

## Commands

**Spending — `/spending`**
- `/spending add amount category [note]` — logs an expense and replies with what was added,
  your total today, your total this month, and (if that category has a budget) how much of the
  budget is used and left.
- `/spending today`, `/spending week`, `/spending month` — totals with a per-category
  breakdown (month also lists the top categories).
- `/spending history [n]` — your last entries (10 by default, up to 25) with dates.
- `/spending remove` — deletes your most recent spending entry and says what it was.
- `/spending budget category amount` — sets a monthly budget for a category.
  `/spending budgets` lists every budget with this month's used / left and a small bar.
- `/spending summary` — the full money view (below).
- `,myspend` — a prefix shortcut that shows the month view (public reply, unlike the slash ones).

**Income — `/income`**
- Mirrors spending: `/income add amount source [note]`, `/income today`, `/income week`,
  `/income month` (with per-source breakdown), `/income history [n]`, `/income remove`.
- `/income summary` shows the same full money view as `/spending summary`.

**The summary** shows this month's income, this month's spending, and the net (income minus
spending) clearly at the top, plus today's in/out, the per-category spending breakdown with
budget bars where budgets exist, and — only for the server owner, in their own server — the
shop's all-time sales total next to it for comparison.

## The assistant rank (who can use it)

The commands are gated. The rank is **not a Discord role** — it is a list of accounts stored
inside the bot (global "assistant_users" in data.json: who has it, who gave it, when), so it
works the same in servers and in DMs. You can use the assistant if you are on that list, or
you are a bot helper / the bot's owner. Anyone else who tries gets one short ephemeral
"not authorized" container and nothing is logged.

- In Discord (staff/owner only): `,assistant grant @user` (a raw user id works too),
  `,assistant revoke @user`, `,assistant list`. Granting also DMs the person a short note
  saying they got the rank and listing the commands (if their DMs are open).
- In the app: Tickets & shop → Shop → **Assistant access** card — the ranked accounts with
  remove buttons, an add box that takes a user id, and the crown box (below). The data behind
  it is global, not per-server; the card just lives in that tab.

## The crown

Every container the assistant sends a ranked user — confirmations, today/week/month views,
history, budgets and the summary — is headed with a crown next to their name, like
"👑 bless - spending". The crown is the emoji in the Assistant access card (default 👑).
Paste a custom server emoji (e.g. `<:crown:123456>`) and it is used exactly as pasted.
Crowns appear on assistant output only, nowhere else in the bot.

## Setting it up

1. Copy the changed files over (bot.py, panel.py, panel.html, cogs/slash.py and the new
   cogs/spending.py), then restart the bot from the panel. The slash commands register on
   startup like the others.
2. Give yourself the rank: `,assistant grant @you` in Discord, or add your user id in the
   app's Assistant access card. (Bot helpers and the bot owner can always use it.)
3. Set the crown emoji in the same card if you don't want the default 👑.

- The assistant rank can also be managed with slash commands: `/assistant grant`, `/assistant revoke` and `/assistant list`, same staff-only gate, usable anywhere including DMs.

---

# What changed: `,check` — poisoned-copy checker for limiteds

A command that scores one specific copy of a limited (by its UAID) for how poisoned it
looks, using the ownership history Rolimons records for that copy. Like the other new
features, the reply is a Components V2 container, not an embed.

**How to use it**
- `,check 22158176467` or paste the full link: `,check https://www.rolimons.com/uaid/22158176467`.
  `,poisoncheck` and `,uaidcheck` work too. It lives in the Limiteds cog, so it loads with
  the limiteds shop — no new setup, no panel page.
- If Rolimons has never seen that copy, the bot says so. If Rolimons can't be reached, it
  says that instead (it never guesses).

**What it shows**
- The item name, serial (or none), the date the copy was created, the last known owner and
  how long they've held it, the total recorded owner changes (and how many in the last 30
  days), what share of the recorded owners are hidden / deleted / unavailable, a score with
  a rating — **looks clean** (0–24), **sketchy - check it properly** (25–54) or **avoid**
  (55+) — the top reasons for the score as short lines, a link back to the Rolimons UAID
  page, and the closing line "based on rolimons data only - not proof".

**How the score is built** (points, all tunable constants at the top of the check section
in cogs/limiteds.py)
- Owner changes in the last 7 days: 6 points each (max 30). In the last 30 days: 3 points
  each (max 24). A change counts when Rolimons labels it "Owner Changed", or when two
  recorded owners in a row are visibly different people.
- Hidden / deleted / unavailable owners: 15%+ of the record scores 5, 30%+ scores 12,
  50%+ scores 22, 75%+ scores 30. A few hidden owners is normal; a long chain of them is
  the classic poison trail.
- The current owner only just got it: under a day scores 15, under 3 days 10, under a
  week 5, under a month 2.
- Total changes for the copy's age: 2 points per change-per-year (max 20).
- Rolimons flags the item itself as projected: +20 (the flag now comes back with the
  item lookup the limiteds shop already does).

**Where the data comes from**
- Rolimons has no public API for UAID pages, so the bot reads the server-rendered UAID
  page itself (www.rolimons.com/uaid/<id>): the stat block at the top (name, owner, owned
  since, serial, created, discovered — the dates are epoch stamps in the page) and the
  "Recorded Owners" cards (owner, event type, time). It fetches the same way the rest of
  the bot fetches protected pages: plain request first, browser-style request as a
  fallback. Results are cached for 10 minutes, same as the Rolimons item data.
- Rolimons only knows a copy's history from when it first discovered it, and private
  inventories hide owners, so some entries just say unavailable — that's why the result
  is a risk score with reasons, never a yes/no.

## Panel pass 2: notes removed + alignment (panel.html only)

The panel interface is now title, controls, done. 165 blocks of the app's own
explainer text were removed from the static markup, and 4 more were emptied
because the script rewrites them at runtime anyway:

- 73 card descriptions (the small paragraph under almost every card title)
- 56 setting descriptions (the muted line under individual setting labels)
- 9 page subtitles (Moderation, Security, Containers, Roles, Economy,
  Features, mage AI, Settings, Logs) plus the Community subtitle, which the
  script fills in: its text and the two nav data-sub values were emptied, and
  an empty subtitle now takes no space
- 13 hint blocks (the variable lists under ticket settings, the delivery /
  crypto explainers in the shop, the verify admins hint, the Roblox key
  instructions, the modal hints, the container builder markdown hint, etc.)
- 7 static notes in card footers ("test sends it with the server owner…",
  "panels you've already posted update by themselves…", "wipes every wallet…")
- 7 standalone notes: the quick-setup paragraph, the Anthropic costs
  paragraph, the two profile fine-print lines, the bot-helpers warning
  paragraph, the economy reset explainer, and the always-on crypto
  "public address only" banner in the Tickets tab
- Emptied but kept, because the script overwrites them with live values:
  the activity subtitle, the bot status preview line, the indie AI-judge
  note and the Community subtitle

Kept on purpose: labels, placeholders, button text, table content, and
anything the script fills with live data (role counts, status lines, the
JS-fed hint slots in the shop/premium cards, every id'd footer status note),
the state-driven banners (no-token, captcha/Pillow, permission and error
banners), the confirm/reload/bot-down screens, the "editing an existing
message" indicator, and the clickable Variables rows in the welcome/goodbye
cards (those are controls, not notes). Sections the script builds at runtime
(Moderation and Security bodies, the role editor, server health checks)
still carry their own wording, because that text lives in the script, which
this pass did not touch. One side effect: the "find a setting" search no
longer matches the removed description text; it still matches every card
title and setting label.

Alignment fixes, all in the stylesheet (plus two attribute touch-ups):

- Setting-row dropdowns are now 240px wide, matching the text inputs next
  to them (they were 190px while most rows used 240px inline); text inputs
  in setting rows got the same 240px default, and the Overview server
  picker went from 230px to 240px to match
- Two-column settings grids (Shop panel/Payments, Ticket settings/panel,
  Verification, Economy, Settings, AI) now stretch so the paired cards in a
  row share the same height and their bottoms line up
- Tables inside cards are pulled 8px out on both sides so the first and
  last column text lines up with the card's 22px padding edge instead of
  floating 8px inside it
- Form column gaps unified: the 2- and 3-column form grids and the paired
  input rows all use 12px; the two-column content grids use the standard
  18px card gap
- Sidebar search box is now 36px tall, the same as every other input
- Stat tiles now use the same 22px padding as cards, and the stats row and
  Security grid spacing moved from 16px to the standard 18px; the profile
  page columns and the container-builder cards use the standard gap too

Verification: the script section is byte-for-byte identical to before
(node --check passes), all 691 element ids are unchanged, every literal
getElementById target still exists, no CSS selector was lost (4 added:
setting-row text inputs, two-column stretch, card tables, empty-subtitle),
div/section tag balance is exact, and the file still contains zero comments.


## /assistant is now one interactive panel

`/assistant` used to be a group of manager commands (grant / revoke / list).
It is now a single slash command that opens your personal money panel, and
only you can see it or press its buttons.

- Type `/assistant` and you get a private container with this month's
  income, spending and net, plus what you spent today, all under your
  crown and name.
- "add spending" and "add income" open small forms; submitting one saves
  the entry and refreshes the panel with the new totals (and your budget
  line for that category, if you have one).
- "sheet" swaps the panel to your full monthly sheet, "history" shows your
  latest spending and income together, "undo" removes your most recent
  entry of either kind, and "back" returns to the home view.
- Staff and the owner also get "grant" and "revoke" buttons on their
  panel: type a user id, and the rank is given or taken (granting still
  sends the welcome DM).
- The rank is still required: anyone without it who tries `/assistant`
  just gets the private "not authorized" reply.
- The `/assistant grant`, `/assistant revoke` and `/assistant list` slash
  subcommands are gone. Granting still works with the `,assistant`
  prefix commands and from the Assistant access card in the app.
- `/spending` and `/income` work exactly as before.

---

# What changed: buyer role (any completed purchase)

Anyone who completes a purchase now gets a buyer role, even if they spent
under $500. It is separate from the spend tiers: the tiers still start at
$500 and still swap as spend grows, but the buyer role is given once on the
first completed purchase and is never taken back automatically.

- Set it in the app: Tickets & shop → Shop → Spend tiers card → Buyer role.
  Leave it on "No role" and nothing happens.
- It covers all three shops at once — normal shop orders, robux orders and
  limiteds orders — because all three already record the buyer's spend
  through the same helper when a payment completes, and the role is given
  in that same step. Cash App orders count too: when staff press
  "mark as paid", that runs through the same paid flow. Crypto orders
  count when the payment confirms.
- Test orders don't count, same as spend.
- If the role isn't set, was deleted, the buyer has left the server, or
  Discord refuses the grant, the purchase still completes as normal —
  the role can never block a delivery.
- roblox profile lookups now have a trade button next to profile and games, opening that user's roblox trade page.
- overview layout fixed: the servers card now gets the wider column and its header buttons wrap inside the card instead of spilling under recent activity, both bottom cards stretch to the same height, and every server row uses one fixed icon box so names, member counts and chevrons line up.
- the panel can now change the app icon itself: Settings has an App icon card with the current icon, a Change picture button and an Apply button. pick any image and the panel crops it square and saves it as icon.png (512x512) and icon.ico (16 to 256) in the bot folder, and the panel preview, sidebar logo and browser tab icon update straight away. a bad file is rejected and the old icon stays in place. the desktop shortcut and taskbar icon only pick the new icon up after the app is restarted, because windows caches it.
- the overview servers list now has a Leave button on each server row. it asks to confirm with the server name first, then the bot leaves that server, the row disappears from the list and the server count updates. if the leave fails, the row stays and an error shows.
- removed the Roblox game card from Settings (place id, game name, api key, the playtime toggle and its save/remove buttons are gone from the panel). the bot-side roblox cloud settings and key stay as they are, the panel just no longer has a card for them.
- the panel now opens in windowed fullscreen with no title bar at the top. the new "Open Bot Panel.bat" (in the bot folder, it replaces the old one) starts the bot in the background like before, then opens the panel in edge or chrome with the start fullscreen flag, so the panel fills the screen but is still a normal window underneath. press F11 to get the title bar back and go back to a normal window, and F11 again to go fullscreen again. nothing about the choice is saved, so every launch starts fullscreen. if neither edge nor chrome is found, the panel opens in the normal browser instead, and F11 in the page toggles fullscreen there too. the desktop shortcut may need its target pointed at the new bat file if it was made by hand.
- fixed the roblox lookup fallback: when the picture card can't be made, ,roblox (and /roblox) now sends the profile as a container with the same text, stats and buttons (profile, games, trade, full avatar) instead of an embed, and the full avatar popup and ,roblox ranks use containers too, so the lookup never sends an embed anymore. also hardened the shared embed styler so an unset (missing sentinel) embed, title, description or field is treated as empty instead of throwing and skipping the styling with an "Embed style skipped" log line.

---

# embeds are gone: everything is containers now

the rest of the bot still had old-style embeds in a lot of places. all of them are
containers now, the same components v2 cards the newer features use. same text, same
buttons, same commands - just no embeds anywhere.

**the core change**
- the reply cards behind every ok / error / warning message (ui.card, used by `,purge`,
  `,nuke`, the antispam card, banned words and most commands) now build a container
  instead of an embed, and the confirm prompts for purge and nuke carry their card and
  their buttons in one container view.
- the shared embed styler is deleted. it used to reformat every embed the bot sent
  (lowercase, dashed lines); containers do their own styling now, so nothing can send
  an embed by accident anymore. the unset-embed tolerance fix from the roblox build
  went with it, because there are no embeds left to tolerate.
- welcome / goodbye messages and auto responders: the message builder behind them
  returns a container now, so panel-made messages post as containers with the same
  text, fields, pictures and colours.
- the panel's own message sender (messages tab and the dm tool) posts containers too.

**converted, by area**
- help: `,help <command>` is a container (the help menu already was one).
- mod tools and logs: the mod log, warnings, userinfo, jail, lock and lockdown cards.
- economy and casino: balance, daily, work, the shop, and the coinflip / slots /
  roulette / dice / blackjack / crash games all render as containers, buttons included.
- tickets: the ticket panels, transcript pages (sent as containers now), auto replies,
  close and question prompts.
- shop and crypto: shop panel, order cards, cash app card, delivery and sales log
  cards, crypto payment cards and the confirmed-payment cards, all merged with their
  buttons into single container views.
- verify and voice calls: the verification panel, captcha and onboarding flows, staff
  alerts, and the voice master panel and its controls.
- games: tic tac toe, uno (lobby, board, hand and colour picker) and both tea games.
- everything else: giveaways (entry button on the container, same as before), roblox
  banners, ai mod alerts, twitch / tiktok notifiers, social profile cards, stats and
  leaderboards, avatars and banners, restore, premium, history lock, indie feed explain
  cards, and the extras (snipe, role tools, afk, hug gifs).

**checked**
- a search of the whole bot (bot.py, every cog, the core helpers) finds zero embed
  building and zero embed sends left. everything compiles, and a sample of the
  converted cards (help, mod log, economy, shop, giveaway, roblox banner, ok/error
  cards) was built in tests to confirm each one is a container view.
- two things still read the embeds of messages other people posted, on purpose:
  transcripts copy the text out of old messages that had embeds, and the ai chat
  feature can describe an embed someone pasted. neither sends an embed.
- the panel file still contains the word in three web-side spots that never send an
  embed: the auto responder settings storage, the containers tab's converter that
  reads an old message's embed into the editor, and the line that clears old embeds
  when a message is replaced by a container.
- ticket channels now name themselves after what they are for: robux orders open as robux-0007, limiteds orders as limiteds-0007 and cashout tickets as cashout-0007, using the same per-server ticket counter as before, so the numbers run in the same sequence they always did. every other ticket type keeps whatever name format it already had, and tickets that are already open keep their names.

**shop log channels, unpaid ticket auto close, /vouches and auto vouches**
- the robux shop and the limiteds shop each have their own sales log channel now, set on their panel tabs. when one is picked, that shop's sale logs post there. when it is left empty, they post to the shop sales channel like before.
- tickets can close themselves when nobody pays: the tickets tab has a "close unpaid order tickets after" setting in minutes, and 0 means never. a check runs every minute, and any open order ticket from the shop, the robux shop or the limiteds whose order is still unpaid past the limit gets closed with a note in the ticket saying no payment was confirmed. the pending crypto request for it is cancelled, a limiteds reservation is released back on sale, and the buyer can open a new ticket. if money somehow confirms after that, it does not pay the order out or reopen anything. paid orders are never touched by this.
- /vouches shows the server's totals in one public message: how many vouches there are, the total money received across all three shops, the total spend recorded when it differs, and the average star rating.
- closing a ticket whose order was paid now leaves a 5 star vouch from the buyer by itself when the buyer never vouched, and posts the card in the vouch channel like a normal vouch. these are marked as auto vouches. unpaid orders, test orders and orders that already have a vouch never get one.
- coin emojis: payment cards, the pay buttons in the shop / robux / limiteds order panels, and the ,calc price lines now use the servers own bitcoin, ethereum, solana and litecoin emojis instead of the generic circle/diamond ones. cash app is unchanged.
- per-person ticket limits for the two shops: the robux shop tab and the limiteds tab each have a "max open tickets per person" setting (default 1, 0 = no limit). a buyer who already has that many open tickets in that section gets a short refusal when they press buy, before any ticket, order or limiteds reservation is made. the limit only counts that section's tickets, so an open robux ticket never blocks a limiteds one, and normal tickets are untouched.
- fixed the "MessageFlags.IS_COMPONENTS_V2" rejection discord kept throwing: welcome and goodbye messages (and auto responders, which shared the same code) were being sent with plain text riding alongside the container, and discord does not allow that. the text now lives at the top of the container itself, so the messages look the same and send cleanly. the same fix went everywhere else it was hiding: the crypto invoice and payment confirmed messages, the delivered notes in all three shops, giveaway pings, twitch/tiktok announcements, the black tea turn ping, tic tac toe challenges, voice call control panels, the jail and automod pings, ai mod alerts, and the containers tab in the panel, which now folds its message text into the container instead of sending it alongside.
- if one of the shop, robux or limiteds posts that the bot keeps updated (buy panels and stock posts, and ticket panels) was originally posted before containers existed, updating it used to fail silently. the bot now deletes that old post and puts up a fresh container in its place, and remembers the new post so later updates edit it normally. other errors do not trigger a repost.
- crypto giveaways: a giveaway can now have a crypto prize instead of a normal one. in the panel, set the prize type to crypto, pick the coin (btc, ltc, eth or sol) and the dollar value; from the bot, start one with ,gstart 1d 1 crypto:ltc:50. the giveaway post shows the prize as the coin amount at the live price plus the dollar value, with that coin's own emoji. when a winner is picked, the bot dms them a container with a "submit your address" button and a form for their address for that coin (if their dms are closed, the prompt is posted in the giveaway channel with a ping instead). the address is checked against the same address rules the payment system uses, and a bad one is rejected with no invoice made. once the winner submits, a real invoice is made through the normal payment system, except the receiving address is the winner's and the invoice card is dmd to the host (or posted in the giveaway channel with a ping if the host's dms fail). the host pays it from their own wallet like any other invoice, and the same blockchain watcher confirms it. when it confirms, the giveaway is marked paid, the winner gets a dm saying the prize has been sent with the amount and a transaction link, and the host's invoice card flips to its confirmed state with the usual confirmation message. underpaying or letting the invoice timer run out works exactly like a normal invoice and never marks the giveaway paid. the panel's giveaway list shows the payout state for ended crypto giveaways: awaiting address, invoiced or paid. normal giveaways are completely unchanged.
- shop post style: the robux shop tab and the limiteds tab each have a post style choice, buttons or dropdown. buttons is the default and looks exactly like before. dropdown swaps the buy post's buttons for one menu: robux amounts with their prices plus a custom amount option, or limiteds items with their price and rap (up to 25). picking from the menu runs the same order flow as the buttons did, and saving the choice refreshes the posted buy panel in the new style.
- shop subscriptions: the shop tab in the panel has a new Subscriptions card where you add plans (name, role, length in days, price) and see everyone currently subscribed with their days left. plans show on the shop post in the same dropdown as items, marked as subscriptions with their length. buying one opens a normal order ticket and uses the normal payment paths: crypto makes a regular invoice that grants the subscription by itself when the payment confirms, and Cash App ones grant when staff press mark as paid. when a plan is paid, the buyer gets the role right away and the clock starts; buying the same plan again while it is still active adds the days on top of the time left instead of restarting it. an hourly check takes the role back when a subscription runs out and dms the buyer a short note that it expired. buyers can check their own subscriptions any time with ,mysub or /mysub, which shows each plan, its role and how many days are left. test orders never grant or extend a subscription, and subscriptions count toward spend and the buyer role like any other paid order.
- proxy selling: people who hold the seller role (the one you pick on the shop tab's new Proxy selling card, usually sold as a subscription) can list their own robux and limiteds in the shop posts, in a separate proxy section under your own stock, with their name on each listing. it works with both post styles: buttons get one button per proxy listing, and the dropdown gets the proxy listings as extra options marked "proxy -" after your own. when someone buys a seller role, the bot dms them the instructions (with the listing commands filled in), the poison warning, and a payout setup: they pick a payment method from a dropdown (btc, ltc, eth, sol or cash app) and type their address or username into a form. crypto addresses are checked with the same address rules as the payment system, and a bad one is rejected. they can redo it any time with ,proxy payout. listings are made with commands: ,proxy list robux <amount> <price usd>, ,proxy list limited <item id or catalog link> <price usd> (the name and rap are looked up like the normal limiteds shop), ,proxy unlist <id> and ,proxy mine. nobody can list before their payout method is set, and nobody without the seller role can list at all. buying a proxy listing opens a proxy-#### ticket with the buyer and the seller both in it. the first message says this is a proxy deal and not the server owners selling, that the owners are not responsible for proxy deals, that limiteds deals should always use a 3 day warranty, and that the owner can middleman for the fee you set (2% to start with). it also shows the seller's own payment method and address, because buyers pay the seller directly: your invoice system is not used for proxy deals, nothing is watched on chain, and proxy sales do not add to the buyer's spend total or touch your stock. the ticket has a request middleman button (pings the server owner and the staff roles), a payment received button only the seller can press (posts the delivery instructions), and a received button only the buyer can press once payment is confirmed, which finishes the sale, takes the listing down, refreshes the shop post and logs the sale marked as a proxy sale. everything wordy is yours to edit on the proxy selling card: the instructions dm, the poison warning, the payout welcome, the buyer warning and the middleman fee, plus the seller role and separate on/off switches for proxy robux and proxy limiteds. saving refreshes the shop posts.
- proxy panel update: sellers do everything from a panel in their dms now, not server commands. the dm they get when the seller role lands is the panel itself, with four buttons: list robux and list limited open small forms for the amount/item and price, my listings shows their listings with a take down button on each, and payout method holds the payment dropdown and address form. every button checks the seller role is still active when pressed, so an expired pass turns the panel off. ,proxy on its own re-sends the panel (in a server it answers that the panel is in their dms). the instructions text in that dm now just explains the buttons.
- seller pass on the shop post: the main shop post has its own section, "sell ur own items here", offering the subscription plan that gives the proxy seller role (the cheapest one if there are several, and the section is hidden when no plan gives that role). it shows as its own labelled option in the shop dropdown and as a "buy the seller pass" button under it, and buying either way runs the normal subscription order flow.
- ticket categories overflow by themselves now: discord caps a category at 50 channels, so when the ticket category fills up the next ticket opens in a sibling category with the same name plus a number ("tickets 2", then "tickets 3"), with the same permission overwrites copied over. if discord still refuses a channel creation because the category filled between the check and the create, the bot retries once in the next overflow category instead of failing the ticket.
- proxy test buttons on the panel's proxy selling card: "DM me the proxy panel" sends you a test copy of the seller dm panel (it only works for the server owner, and listing + payout submissions inside it are switched off, so nothing test ever reaches the live shops), and "Open a test proxy ticket" opens a sample proxy ticket with a fake listing, your real current buyer warning and fee, and a fake payout address. the test ticket is flagged as a test, so finishing it never logs a sale and never touches listings, stock or spend.

**seller pass tab**
- the proxy selling card left the shop tab: the seller pass now has its own tab in the panel, next to tickets & shop, with everything in one place. nothing you already set up changes, the same settings carry over.
- general: a master on/off switch for proxy selling (off hides the proxy sections on the shop posts and stops new listings and proxy tickets, and the role-grant dm is not sent), the seller role, and the robux / limiteds switches.
- pass plans: the plans that give the seller role are made and edited right on the seller pass tab (name, price, length in days). they are still normal shop subscription plans underneath, so the shop post's "sell ur own items here" section and the buying flow work exactly like before. plans for other roles stay on the shop tab, untouched. switching the seller role switches which plans this tab shows.
- messages: the same four texts as before (instructions dm, poison warning, payout welcome, buyer warning in proxy tickets).
- proxy tickets: proxy deals can open in their own ticket category now (leave it on "same as shop tickets" to keep the old behaviour), the middleman button can ping a role you pick instead of the server owner and staff roles (leave it on server owner to keep the old behaviour), and the middleman fee is still set here.
- warranty days: the "3 day warranty" line in the buyer warning is a setting now. the warning text uses {days} where the number goes (the default text already does), and whatever you set here is what buyers see.
- listings: a seller can be capped at a number of live listings (0 = no limit). hitting the cap answers the listing form with a refusal until they take one down.
- payout methods: you can switch off any of btc, ltc, eth, sol and cash app, and the payout dropdown in the sellers' dm panel only offers the ones left on. at least one has to stay on.
- the two test buttons (dm me the proxy panel, open a test proxy ticket) moved to the seller pass tab too, in their own "test it" card.

**seller tiers**
- the seller pass is split into tiers now, on its own card on the seller pass tab. each tier has a name, its own seller role, its own max listings (0 = no limit), switches for whether that tier can list robux and limiteds, and its own middleman fee (leave the fee blank to use the default fee from the proxy tickets card). tiers are ranked by their order in the list: lower down outranks higher up, so a seller holding two tier roles gets the better one's perks, and the move up / move down buttons change the ranking. if you already had the single seller role set up, it carries over as one tier called "seller" with your old listing cap and shop switches, so nothing changes until you add more tiers.
- pass plans are made per tier now: each plan on the seller pass tab picks which tier it gives, and the plan still lands in the shop subscriptions with that tier's role. the shop post's "sell ur own items here" section shows one part per tier that has a plan (the cheapest plan for that tier), with a dropdown option and a buy button per tier. deleting a tier drops its plans on the next save; plans for other tiers and other roles are kept.
- what a tier allows is enforced in the sellers' dm panel: a tier without limiteds gets a refusal naming the tier when it tries to list one, and the listing cap that counts is the seller's own tier's. new listings remember the tier they were made under, and the proxy options in the shop dropdowns show it: "proxy - sellername (tiername)". the middleman fee in a proxy ticket is the seller's tier fee when their tier has one, otherwise the default fee.
- paypal and venmo joined the proxy payout methods: sellers can pick them in the payout dropdown and just give a username or email, no address checking like the coins have. they are in the default set with btc, ltc, eth, sol and cash app, and can be switched off on the seller pass tab like the rest.

**paypal and venmo in the shops**
- buyers can pay with paypal and venmo now, next to cash app and the coins. they are manual methods like cash app: put your paypal (email or paypal.me name) and your venmo username in on the shop tab, switch the methods on, and picking one on any order (shop, robux shop, limiteds, subscriptions and seller passes) posts a payment card with your handle and the amount, plus an open paypal / open venmo button when the handle makes a link. staff press mark as paid like cash app and the sale goes through exactly the same way, with the method named on the order and in the sales log. a method only shows when its handle is filled in, same as cash app.

**seller pass post**
- the seller pass has its own post now, separate from the shop post: a container listing each tier with what it allows (robux and/or limiteds, and the listing cap) and its plans, with a buy button per tier for the cheapest plan and a dropdown with every plan. post it from the seller pass tab (pick the channel, press post / update; posting again in the same channel edits the post instead of making a new one) or with ,passpanel. buying from it opens its own ticket (pass-0001 style) in the proxy ticket category when one is set, and paying in it, by crypto, cash app, paypal or venmo, grants the pass and sends the seller panel dm like any other pass sale. the section on the main shop post is unchanged.

**seller dm panel dropdown**
- the seller panel the bot dms is one dropdown now instead of four buttons: list robux, list limited, my listings and payout method are the four options, and each one does exactly what its button did. the take down buttons inside my listings are still buttons. the test copy of the panel works the same way, still with submissions off.

**one post style switch**
- every picker in the bot follows one switch now: buttons or dropdown. it lives on the panel's settings page ("post style" card) and applies everywhere at once: the main shop post, the robux and limiteds buy panels, the seller pass post, the seller dm panel, the ticket panels, and the payment method picker on orders. action buttons (mark as paid, cancel, copy, confirm) never change, only the pickers do.
- it starts on dropdown, which is how most of those posts already looked. saving it re-posts the robux, limiteds, seller pass and ticket panels in the new style. the main shop post is posted by hand, so it picks the new style up the next time it is posted.
- the robux and limiteds post style settings are three-way now: global follows the settings page switch, buttons and dropdown force that one shop. shops already saved as buttons or dropdown keep working as forced settings; new shops follow the global switch.

**,rank for seller tiers**
- bot helpers (and you) can hand a seller tier to someone with ,rank @user <tier name>: it takes their other tier roles off, gives the tier's role, and sends the seller panel dm if they did not already have that tier. ,rank @user off takes all their tier roles away, and ,rank @user on its own says which tier they have. a wrong tier name answers with the list of tier names.
- a rank is a staff grant of the role only: no subscription is created, so it never expires and nothing is charged. buying a pass later still works normally on top of it.

**limiteds rate line toggle**
- the limiteds tab has a "show rate on the post" toggle next to the rate: turn it off and the rate line disappears from the limiteds stock post and buy panel, while auto prices keep being worked out from the rate exactly as before.

**shop post passes in dropdown mode**
- on the main shop post, when the post style is dropdown the seller passes are only in the dropdown now: the separate "buy the ... pass" buttons no longer sit next to it. buttons mode is unchanged. the dropdown's pass options are the same ones as before ("seller pass // <tier>") and picking one opens the same subscription ticket the buttons did.

**editable pass post text**
- the seller pass tab's messages card has two new fields: the pass post intro (the paragraph at the top of the seller pass post) and the pass tier lines template. the template takes {tier}, {shops}, {listings}, {name}, {price} and {days}, and it is used on the seller pass post and for the tier lines in the main shop post's seller pass section. leaving a field empty uses the built-in wording, which says exactly what the posts said before.

**per-tier pass post lines**
- each seller tier has its own post lines box on the seller pass tab now: fill it in and that tier's lines on the seller pass post and in the shop post's seller pass section use it (same {tier}, {shops}, {listings}, {name}, {price} and {days} placeholders). leave it blank and the tier uses the shared pass tier lines like before.

**pass post accent colour**
- the seller pass tab's pass post card has an accent colour picker now: it sets the colour of the bar on the left of the seller pass post. it starts on the green the post already used, and saving re-posts the pass post in the new colour. the seller pass section inside the main shop post keeps the shop post's own colour.

**sales only count confirmed payments**
- the sales logs and sales totals only ever include orders whose payment actually confirmed: opening an order or creating a crypto invoice logs nothing, the sale is logged once when the payment confirms (or when staff mark a manual payment as paid).
- proxy sales work the same way now: the sale is only logged once the seller has pressed payment received. if the buyer presses received first, they are told the seller hasn't confirmed the payment yet and nothing is logged or completed.
- seller pass tickets always use a dropdown for the payment picker, whatever the global post style is set to, with the same payment methods as the rest of the shop.

**seller pass payment dropdown fix**
- fixed the shop order card so its payment dropdown is posted properly: the dropdown now always sits in its own row on the order message. before, on seller pass tickets (and any shop order shown as a dropdown) the dropdown was packed into the same row as the staff buttons, discord refused the whole message, and the ticket opened with no way to pay on it. the crypto invoice card got the same fix. if posting an order card ever fails now, the bot logs why instead of staying silent.

**proxy section divider** - the robux and limiteds shop and stock posts now separate the server's listings from proxy listings with a large divider and a big proxy heading.

**self test, error dms, panel polish and post colours**
- overview gained a self test button: it checks every post (shop, robux, limiteds, seller pass, ticket panels) still builds a valid discord payload, the saved coin addresses are valid, the channels and roles in the settings still exist, crypto prices load, and data.json parses, and shows a pass/fail list. nothing gets posted.
- when a post fails to send or refresh, an invoice price fetch fails, or the crypto watcher hits an error, the bot now dms the owner a short note saying what failed and where, at most once per half hour per problem.
- save buttons in the panel now show "unsaved changes" when a field differs from what was loaded, and switching pages or tabs with unsaved edits asks first.
- the robux, limiteds and seller pass post cards now say where each post currently lives.
- the seller pass intro and tier line boxes got a live discord style preview that updates as you type.
- robux and limiteds posts got an accent colour picker and editable buy/stock post titles on their tabs, following the seller pass colour pattern. blank colour or title keeps the current default look.

**seller panel dm fix**
- buying a seller pass or renewing one now always sends the seller panel dm, even when the buyer already had the role. before, renewals and staff-granted roles skipped the dm completely.
- if the dm can't be delivered (the buyer's dms are closed), the failure is logged in bot.log instead of being swallowed, and the bot posts in the buyer's ticket telling them to open their dms and type `,proxy` in the server.
- `,rank` sends the panel dm on re-grants too, and if the dm fails it tells staff in the reply instead of saying nothing.
- buyers stuck right now can still type `,proxy` in the server to get the panel dm'd on demand.

# What changed: slash commands grouped into /mod and /profile

**cogs/slash.py**
- the 12 moderation slash commands (ban, tempban, unban, kick, timeout, untimeout, warn, warnings, purge, lock, unlock, slowmode) now live under one /mod group. the group is guild installs only and guild context only, so the commands no longer follow your account into other servers or dms, and each subcommand carries the same default member permission its prefix version already asks for (ban members, kick members, moderate members, manage messages, manage channels). they still run the exact same prefix commands underneath.
- the 7 profile card lookups (roblox, tiktok, instagram, twitch, x, youtube, steam) now live under one /profile group and still work anywhere, including user installs and dms.
- /mourn, /assistant, /vouches and /mysub stay standalone, and the /ticket, /spending and /income groups are untouched. the top level slash list goes from 26 entries down to 9.

**panel.html**
- the "add to my account" button tooltip now points at /profile roblox, /profile tiktok and /profile x instead of the old flat names.
