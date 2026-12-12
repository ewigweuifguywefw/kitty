# Cleanup: AI notes and over-explanations removed

Done 2026-11-30. Two parts: (1) comments and docstrings stripped from all Python source,
(2) over-explained Discord-facing text shortened. No executable code was changed in part 1,
and part 2 changed only the 5 strings listed below.

## Part 1 - source comments and docstrings

Method: tokenize/AST-based stripping (comments found with Python's tokenize module, docstrings
found as the first statement of module/class/function bodies via the AST). After stripping, every
file was checked two ways:

- the AST of the stripped file, with docstrings excluded, is identical to the original's
- `python3 -m py_compile` passes

All 40 files passed both checks. No file had to be skipped.
Totals: 657 comments and 279 docstrings removed, 1 `pass` inserted (a body in cogs/socials.py
that contained only a docstring). No shebang, encoding or tool-directive comments
(type: ignore, noqa, ...) existed in the codebase, so there was nothing of that kind to keep.
Triple-quoted strings that are data, not docstrings, were left alone (SQL table definitions in
cogs/economy.py and cogs/stats.py, the Twitch GraphQL query in cogs/socials.py, a VBS string in
panel.py).

| file | comments removed | docstrings removed | AST identical (excl. docstrings) | py_compile |
|---|---|---|---|---|
| bot.py | 89 | 14 | yes | ok |
| panel.py | 56 | 9 | yes | ok |
| cogs/ai.py | 25 | 6 | yes | ok |
| cogs/aimod.py | 6 | 2 | yes | ok |
| cogs/antinuke.py | 13 | 13 | yes | ok |
| cogs/community.py | 4 | 3 | yes | ok |
| cogs/crypto.py | 29 | 5 | yes | ok |
| cogs/economy.py | 27 | 9 | yes | ok |
| cogs/extras.py | 28 | 14 | yes | ok |
| cogs/giveaways.py | 6 | 2 | yes | ok |
| cogs/history.py | 11 | 5 | yes | ok |
| cogs/indie_judge.py | 11 | 5 | yes | ok |
| cogs/indiefeed.py | 24 | 14 | yes | ok |
| cogs/modtools.py | 24 | 8 | yes | ok |
| cogs/notifiers.py | 11 | 2 | yes | ok |
| cogs/premium.py | 12 | 8 | yes | ok |
| cogs/quote.py | 6 | 2 | yes | ok |
| cogs/responders.py | 1 | 2 | yes | ok |
| cogs/restore.py | 10 | 7 | yes | ok |
| cogs/roblox.py | 22 | 14 | yes | ok |
| cogs/roblox_banner.py | 11 | 8 | yes | ok |
| cogs/roblox_cloud.py | 6 | 4 | yes | ok |
| cogs/selfpurge.py | 5 | 5 | yes | ok |
| cogs/shop.py | 16 | 8 | yes | ok |
| cogs/slash.py | 9 | 4 | yes | ok |
| cogs/socials.py | 28 | 14 | yes | ok |
| cogs/stats.py | 13 | 6 | yes | ok |
| cogs/tea.py | 11 | 2 | yes | ok |
| cogs/tickets.py | 48 | 33 | yes | ok |
| cogs/ttt.py | 9 | 4 | yes | ok |
| cogs/uno.py | 13 | 6 | yes | ok |
| cogs/verify.py | 18 | 13 | yes | ok |
| cogs/voicemaster.py | 12 | 3 | yes | ok |
| cogs/vouch.py | 4 | 6 | yes | ok |
| core/embeds.py | 1 | 3 | yes | ok |
| core/help_menu.py | 3 | 4 | yes | ok |
| core/owners.py | 1 | 1 | yes | ok |
| core/profanity.py | 10 | 1 | yes | ok |
| core/style.py | 16 | 4 | yes | ok |
| core/ui.py | 8 | 6 | yes | ok |

One side effect to know about: `core/help_menu.py` builds the "other" section of `,help` from
each unlisted command's `short_doc`, which is the first line of the command's docstring. With
docstrings gone, unlisted commands (for example the new `,vouch`, `,vouches` and `,spend`) show
"—" there instead of a description. Every command listed in the menu's own categories is
unaffected, because those descriptions are written out in help_menu.py itself.

## Part 2 - Discord-facing text shortened

Only clear AI-written over-explanation was trimmed. Each change was diffed against the
part-1-only version of the same file to confirm nothing else moved.

1. **bot.py** - purge-everything confirmation card
   - before: "Messages older than 2 weeks have to be deleted one at a time, so big channels take a while."
   - after: "Messages older than 2 weeks delete slowly."

2. **cogs/history.py** - history lock result footer
   - before: "new people can see and talk in the channels, but only see messages from after they joined. give someone {role} (`,history give @user`) to let them read older messages."
   - after: "new people only see messages from after they joined. give {role} (`,history give @user`) to let someone read older messages."

3. **cogs/responders.py** - `,ar` help card, last line
   - before: "More options (exact match, embeds, reactions, channels, cooldowns) are in the xDLOL app → Community."
   - after: "More options are in the xDLOL app → Community."

4. **cogs/crypto.py** - payment request card instructions
   - before: "send **exactly** this amount (including the last digits) in one payment, on the {coin} network. the amount tells the bot it's your payment."
   - after: "send **exactly** this amount (including the last digits) in one payment, on the {coin} network."

5. **cogs/tickets.py** - ticket rating DM
   - before: "tap a rating below. you can add a comment after, it only goes to the server owner."
   - after: "tap a rating below. comments only go to the server owner."

Deliberately left alone (checked, not over-explanation):

- the long prompts in cogs/ai.py, cogs/aimod.py and cogs/indie_judge.py: those are instructions
  to the AI model, not text shown to Discord users
- game rules in cogs/uno.py and cogs/tea.py: already short "label; ..." rows in the house style,
  and players need them
- short error and instruction cards (role hierarchy, permissions, captcha, payment steps):
  one or two plain sentences carrying information the user needs
- user-editable templates and defaults (ticket welcome text, Cash App note, panel text) and
  anything that is data (SQL, GraphQL, transcripts formatting)
- the new vouch/spend text in cogs/vouch.py and cogs/shop.py: already short and in the house style

### panel.html

Comments only, no UI text changed: 103 comments removed (12 HTML section markers, 30 CSS block
comments, 61 JS line comments). Verification: the extracted script still passes `node --check`,
all 4,545 string/template/regex literals in the script are byte-identical to before, and a
re-scan of the cleaned file finds 0 comments left.

## Files skipped

None. Every .py file and panel.html were cleaned and verified.
