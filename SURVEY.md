# Bot codebase survey — seller features for the Robux / limiteds server

Surveyed 2026-11-30. Scope: `bot.py`, `panel.py`, `panel.html`, `cogs/`, `core/`, `requirements.txt`, `README.md`.
No code was changed. Bottom line up front: **the selling pipeline is already mostly built** — shop, order
tickets, crypto payment watching and delivery all exist and are wired into the panel. Of the 6 wanted
features, one exists in full (crypto payment checker), two exist in part (stock display, order status),
and three are missing but have an obvious home (vouch system, spend tiers, Robux price calculator).

---

## 1. Overall architecture

### One process, not two

There is no separate "bot" and "app" talking over a network. Running `bot.py` does everything:

- `bot.py`'s `__main__` block imports `panel` and calls `panel.run(sys.modules[__name__])`.
- `panel.run()` installs log capture, then `asyncio.run(_main(mod, logs))` starts an **aiohttp** web app
  (`panel.py`, `build_app()`) on `http://127.0.0.1:8765` and, in the **same event loop**, a `Controller`
  task that runs `bot.start(token)` (`Controller.start()` → `asyncio.create_task(self._run(token))`).
- Because bot and panel share one process, one event loop and one in-memory `store` object, panel
  handlers simply `await` bot coroutines and mutate `mod.store` directly — no IPC, no HTTP between them,
  no second copy of the data to keep in sync. Anything new built "into both" should follow this pattern:
  one feature module, bot commands in Discord, panel routes in `panel.py`, UI in `panel.html`.
- The panel is local-only: it binds `127.0.0.1`, checks the Host header against
  `{"127.0.0.1", "localhost"}`, and requires a per-run random key sent as an `X-Panel-Key` header
  (the key is injected into the served HTML in place of `__PANEL_KEY__`).
- Panel structure: ~103 routes on one `web.RouteTableDef()` in `build_app()`, almost all of the form
  `GET/PUT /api/guilds/{gid}/<feature>` (plus a few POST action routes). `panel.html` is a single-page
  app: sidebar `data-page` sections, and the Community page carries sub-tabs (`data-tabs`), e.g.
  `data-tabs="tickets,shop"` for the "Tickets & shop" entry. New panel UI means: a GET/PUT route pair
  in `panel.py` + a tab/section in `panel.html` that fetches it.

### Bot framework and cog loading

- `requirements.txt`: `discord.py>=2.4,<3`, `python-dotenv`, `Pillow`, `curl_cffi`. (aiohttp is used by
  `panel.py` and `crypto.py` but comes in as a discord.py dependency; it is not listed separately.)
- Prefix is `,` (`PREFIX` in `bot.py`), `case_insensitive=True`, `help_command=None` (custom menu in
  `core/help_menu.py`; new prefix commands appear in `,help` by themselves). Intents: default +
  `message_content` + `members`.
- **Cogs are NOT loaded with `load_extension`.** `bot.py` inserts `cards/`, `cogs/` and `core/` into
  `sys.path`, imports each feature module as a top-level module (`import tickets`, `import shop`, …),
  and `ModBot.setup_hook()` registers each cog by hand, guarded by `if self.get_cog("Shop") is None:`
  (setup_hook runs on every login, because the panel can stop/start the bot). Each cog is constructed
  with the bot module itself: `shop.Shop(sys.modules[__name__])`.
- Every cog module follows the same shape: a module docstring describing the feature and its panel
  location, `m = None` at module level, and the cog's `__init__(self, bot_module)` doing `global m; m =
  bot_module`. Through `m` the cog reaches the shared helpers in `bot.py`: `m.store`, `m.bot`,
  `m.ok / m.err / m.warn / m.note` (house-style reply cards), `m.COLOR`, `m.PREFIX`, `m.is_staff`,
  `m.bot_outranks`. A handful of modules whose *module-level functions* are called from other modules
  or the panel are additionally wired in one line in `bot.py`:
  `tickets.m = … = crypto.m = shop.m = … = sys.modules[__name__]`.
- Persistent buttons/menus survive restarts by being registered in `setup_hook()`:
  `bot.add_view(...)` for static views and `bot.add_dynamic_items(...)` for `discord.ui.DynamicItem`
  classes whose `custom_id` is a regex template (e.g. shop's `shop:pay:(?P<oid>…):(?P<mth>…)`,
  crypto's `cr:(?P<act>…):(?P<oid>…)`).
- Slash commands: the main ones are global, defined in `cogs/slash.py` (thin wrappers that re-run the
  prefix commands) and synced once in `bot.py`'s `sync_slash_commands()` on ready. Per-guild slash
  commands (custom ticket commands, and crypto's `/btc /ltc /eth /sol /testpay /confirm` built by
  `crypto.slash_commands(guild_id)`) are registered by `tickets.sync_guild(guild)`.

### Shared helpers in bot.py worth knowing

- `Store` (see §2), `ok/err/warn/note` reply cards built on `core/ui.py`'s `ui.card(...)`.
- `is_staff(member)`: guild owner, Administrator, Manage Messages, or a bot helper (`core/owners.py`).
  `tickets.is_staff(member)` is the ticket-scoped variant (also honours the ticket config's
  `staff_roles`). `bot_outranks(member)` / `hierarchy_problem(ctx, target)` guard role/moderation actions.

---

## 2. Data storage

Three stores, all living next to `bot.py` at runtime. Settings and most feature state are in
`data.json`; only two features use SQLite, each with a lazy module-level singleton connection
(`db()` in the cog) opened against `Path(m.BASE_DIR) / "<name>.db"`.

### data.json — the main store (`Store` class in `bot.py`)

- Shape: `{"guilds": { "<guild id>": { …per-feature dicts… } }, "tempbans": [], "presence": {...}}`
  plus a growing set of **global** (not per-guild) keys added by features via
  `store.data.setdefault(...)`.
- `store.guild(guild_id)` returns the per-guild dict (creating it, and seeding antispam defaults).
  Each feature keeps its config under its own key in that dict, filled from a module-level `DEFAULTS`
  dict by a `cfg(guild_id)` function — this is the pattern every cog uses (see §5).
- `store.save()` writes `data.json.tmp` then `os.replace()`s it over `data.json` (atomic). It is
  called explicitly after mutations; there is no autosave. Loaded once at startup; a corrupt file is
  renamed to `data.broken.json` and the bot starts fresh.
- Keys relevant to selling:
  - per guild: `"shop"` (shop config incl. `items`), `"shop_orders"` (order id → order dict),
    `"crypto"` (addresses, confirmations, timeouts…), `"tickets"`, `"tickets_open"`,
    `"ticket_archive"`, `"ticket_ratings"`, `"economy"` (economy *settings* only — balances are in
    economy.db), `"verify"`.
  - global: `"crypto_orders"` (order id → order dict, with a `"guild"` field inside each order —
    note the asymmetry: shop orders are per-guild, crypto orders are global), `"premium"`
    (config + `"subs"`: user id → `{"until": ts, "reminded": bool}`), `"giveaways"` (a list),
    `"roblox_rap"` (roblox user id → last known RAP), `"roblox_ranks"`, `"roblox_links"`,
    `"roblox_banners"`, `"roblox_cloud"`, `"bot_helpers"`.

### stats.db — activity only (`cogs/stats.py`)

- Tables: `messages(guild, user, channel, day, n)` and `voice(guild, user, channel, day, secs)`,
  composite primary keys, plus channel indexes. Counts are buffered in memory and flushed by a
  periodic task and on bot close (`stats.flush()` is called from `ModBot.close()`).
- Read by `stats.py` itself (`,stats`, `,top`, profile/server cards) and by `panel.py`
  (`import stats as statsmod`) for the activity views. Nothing money-related is in here.

### economy.db — fake-money wallets only (`cogs/economy.py`)

- One table: `wallets(guild, user, bal, daily_at, streak, work_at, won, lost, work_count, work_mult,
  work_level, work_prog)`, primary key `(guild, user)`; later columns were added by
  `PRAGMA table_info` checks + `ALTER TABLE` migrations inside `db()`.
- This is the play-money economy/casino currency — **not real sales money**. `panel.py` reads it
  directly in one place (wallet count / total balance for the Economy tab). Real-money totals
  (shop sales) are computed from `data.json` shop orders instead (`shop.sales_summary()`).

---

## 3. The existing cogs that matter here

### `cogs/shop.py` (439 lines) — the shop and order pipeline

A shop panel message with a dropdown of items (name, USD price, emoji, description, per-item role,
per-item delivery text, `stock` where -1 = unlimited). Picking an item opens an order ticket via
`tickets.create_ticket()`, records an order in `guild["shop_orders"]` (status `pending`), and posts
payment buttons: Cash App (posts the $cashtag; staff press "mark as paid") or BTC/LTC/ETH/SOL
(hands off to `crypto.create_request()`). `on_paid()` is the single delivery funnel — called by
crypto on confirmation or by staff — it flips the order to `paid`, decrements stock, gives the
customer role + item role, posts the delivery message in the ticket (+ optional DM), handles premium
items, and logs to the sales channel. `sales_summary(guild_id)` computes totals (all-time, last 7
days, pending count, per-item counts/totals) for the panel. Commands: `,shoppanel`, `,cashapp`,
`,markpaid`. Panel: Community → Tickets & shop → Shop tab (`GET/PUT /api/guilds/{gid}/shop`,
`POST …/shop/panel`); the panel page also lists the ~40 most recent orders with status, method,
buyer and a link to the ticket.

### `cogs/crypto.py` (692 lines) — crypto payment requests and watching

Complete payment checker for BTC, LTC, ETH and SOL using **public addresses only** (the bot never
holds keys). `/btc 50` (or `,btc 50`) converts a USD amount at the live price (CoinGecko, Coinbase
backup, 60 s cache), then asks for an exact amount with a unique tiny "tail" added so two orders to
the same address can be told apart. A `tasks.loop(seconds=30)` watcher polls free explorers
(mempool.space for BTC, litecoinspace.org for LTC, eth.blockscout.com for ETH, Solana public RPC for
SOL), matches incoming transactions to orders by exact amount, tracks confirmations per coin
(defaults BTC 2, LTC 3, ETH 12, SOL 1), handles underpayment (flags it for staff) and late payment
(6-hour grace at the locked price), and on confirmation posts the confirmation card, logs it, and —
if the request was for a shop order — calls `shop.on_paid()`. Orders live in the global
`store.data["crypto_orders"]` with statuses `pending → seen → confirmed` (plus `expired`).
Restricted to tickets and to staff by default (configurable). Panel: Community → Tickets → Crypto
payments — addresses (regex-validated on save), confirmations, timeout, pending order list, cancel
button (`GET/PUT /api/guilds/{gid}/crypto`, `POST …/crypto/{oid}/cancel`).

### `cogs/economy.py` (784 lines) — fake-money economy & casino

Play currency (default name "BTC" but purely fictional): `,daily`, `,work` with levels/raises,
`,bal`, `,give`, `,rich`, and casino games (coinflip, slots, blackjack, roulette, dice, crash), plus
its own little in-economy shop. Balances are in economy.db (see §2); settings (currency name/emoji,
amounts, house edge, channels) are per-guild in `data.json` under `"economy"`, edited in the panel's
Economy tab. **Not connected to real sales** — don't build seller features on top of its balances.

### `cogs/tickets.py` (1463 lines) — tickets, the backbone of selling

Panel-posted ticket system: typed ticket panels (buttons or dropdown), per-type categories, staff
roles, question forms (modals, up to 25 questions), open limits/cooldowns, claim/close/rename,
auto-replies, auto-close. On close it builds a transcript (summary card + chat thread + searchable
`.html` with media saved), archives it under `guild["ticket_archive"]`, and DMs the opener a 1–5
star **rating** prompt; ratings are stored in `guild["ticket_ratings"]` with a `rating_summary()`
helper. Exposes the API the shop is built on: `create_ticket()`, `ticket_of(channel)`,
`can_open()`, `is_staff()`, `sync_guild()`. Panel: Community → Tickets & shop → Tickets tab,
including closed-ticket search.

### `cogs/premium.py` (324 lines) — role-based subscription sold through the shop

Sells bot premium as a shop item that grants a role in a chosen "home" server: each paid order adds
30 days (stacking), expiry is tracked per user in global `store.data["premium"]["subs"]`, buyers get
a renewal DM a few days before expiry, and the role is removed when time runs out. `shop.on_paid()`
calls `premium.on_purchase(guild, user_id, item, test)` for this. It is the codebase's existing
example of "payment → role with bookkeeping", and the closest pattern to copy for spend-tier roles
(minus the expiry — spend tiers are permanent).

### `cogs/stats.py` (492 lines) — activity stats

Counts messages and voice seconds per user/channel/day into stats.db and renders `,stats`, `,top`
and picture cards (profile/server/activity) with Pillow. Also hosts `,avatar`, `,banner`, `,server`
etc. Useful to know about because it owns the stats.db pattern (lazy sqlite singleton + flush task),
but it tracks activity, not customers or money.

### `cogs/roblox.py` (735 lines) — Roblox profile lookups + limiteds RAP

`,roblox <username | id | link>` renders a profile card from Roblox's public APIs (no login/cookie;
5-minute result cache, per-user cooldown). Notably it already computes a user's **total RAP**
(Recent Average Price of their limiteds): it pages the public inventory collectibles endpoint
summing `recentAveragePrice`, falls back to Rolimons when the inventory is private, and caches the
last known value in `store.data["roblox_rap"]`. Also keeps `roblox_ranks` / special-id data used for
profile badges. Companion modules: `roblox_banner.py` (booster banner pictures on cards) and
`roblox_cloud.py` (Open Cloud: reads real playtime from the user's game and pushes OG tiers into
its data stores).

### `cogs/giveaways.py` (368 lines) — giveaways

Button-to-enter giveaways with requirements, bonus entries, rerolls and custom looks; started from
the panel (Community → Giveaways) or `,gstart 1d 1 Prize`. State is a global list in
`store.data["giveaways"]` keyed by message id; a persistent `GiveawayView` is registered in
`setup_hook()`. Not sales-related, but a working example of a global (non-guild) list in data.json.

### `cogs/verify.py` (763 lines) — captcha verification

New members press a button, solve a 5-character captcha image (Pillow-drawn, 3 tries), and get the
Verified role; staff get an alert with a one-click Verify button; optional unverified-kick timer and
minimum account age. Config per guild in `data.json` (`cfg()`/`DEFAULTS` pattern), pending state in
`guild["verify_pending"]`. Panel: Community → Verification, plus `,verifysetup`, `,verify`,
`,unverify`. Relevant only as another clean example of the cfg/panel conventions.

---

## 4. The 6 wanted features: what exists, what's missing, where it goes

### 1. Vouch system — **does not exist**

No vouch concept anywhere in the code (the word doesn't appear). The nearest thing is ticket
**ratings** in `tickets.py`: after a ticket closes, the opener is DM'd 1–5 stars + an optional
comment, stored per guild in `"ticket_ratings"`, with `rating_summary()`. That's a private service
rating tied to tickets, not a public, per-seller/per-customer vouch wall, and it isn't shown in a
channel or on a profile.

- **Natural home:** a new `cogs/vouch.py` (it deserves its own module — it's a headline trust
  feature), reusing tickets' patterns: a `cfg(guild_id)` with a vouch channel, a per-guild
  `"vouches"` store in data.json (user → list of {from, stars/text, order id, time}), a persistent
  button/modal view for leaving a vouch, and optionally auto-prompting the buyer for a vouch inside
  `shop.on_paid()` the way tickets auto-prompt for a rating on close. Panel: a new tab next to Shop
  in "Tickets & shop" (`GET/PUT /api/guilds/{gid}/vouch`) listing recent vouches + per-user counts.
- Reuse, don't duplicate: `tickets.RateButton`/`FeedbackModal` show the house pattern for
  star buttons + modal in DMs.

### 2. Spend tracker with auto tier roles — **does not exist, but the hook is already there**

Nothing accumulates per-customer spend today (no per-user totals anywhere; `sales_summary()` only
aggregates per item and per guild). However, **every** real payment already funnels through one
function — `shop.on_paid(guild_id, oid, how, by, test)` — whether it was confirmed by the crypto
watcher or by staff pressing "mark as paid", and each order dict already carries `user`, `price`,
`paid_at` and a `test` flag. Premium (above) proves the "paid order → role + per-user bookkeeping in
data.json" pattern in this codebase.

- **Natural home:** extend `cogs/shop.py`. In `on_paid()`, after the order flips to `paid` (and
  skipping `test` orders), add `o["price"]` to a per-guild store, e.g. `guild["spend"] =
  {user_id: total_usd}`, then sync tier roles: tiers configured in the shop cfg as
  `[{min: 500, role: <id>}, …]` for vip $500 / gold $1,000 / platinum $2,500 / diamond $5,000 /
  royal $10,000 / black card $100,000 — give the highest tier reached (and, if following the premium
  pattern, remove lower tier roles), using `m.bot_outranks()`-style hierarchy care before
  add/remove. A `,spend [@user]` command can show a customer's total + current tier.
- **Panel:** extend the existing Shop tab — the `shop_json()`/`shop_put()` pair in `panel.py`
  already round-trips role ids (it stringifies `customer_role` and item `role` for the UI), so tier
  role pickers and a top-spenders list (from the new `"spend"` dict, same shape as
  `sales_summary()` output) slot straight in. No new storage file needed.

### 3. Crypto payment checker (BTC/ETH/SOL/LTC) — **already exists in full**

`cogs/crypto.py` is exactly this feature, and it's the real thing, not a stub: per-coin public
addresses (regex-validated, set in the panel or with `,cryptoset`), live USD→coin conversion,
unique per-order amounts, a 30-second blockchain watcher, per-coin confirmation thresholds,
underpayment/late-payment handling, explorer links, a staff test mode (`/testpay`, `/confirm`), and
automatic shop delivery on confirmation. Panel page already exists (Community → Tickets → Crypto
payments) with live order list and cancel. **Nothing to build** — at most cosmetic tweaks (e.g.
default confirmations or the timeout) via existing config.

### 4. Robux price calculator — **does not exist**

There is no Robux↔USD rate setting and no calculator command anywhere. Two ingredients already
exist: `roblox.py` can value a limiteds inventory in Robux (total RAP via inventory API / Rolimons,
cached in `store.data["roblox_rap"]`), and `crypto.usd_price()` + `shop.money()` show the house
patterns for live prices and USD formatting.

- **Natural home:** `cogs/roblox.py` — add a `,calc <robux>` / `,price` command (and optionally a
  slash wrapper in `cogs/slash.py`) driven by a per-guild config: rate per 1,000 Robux (and, if
  wanted, a separate limiteds rate / fee %). Config belongs in a small `cfg()`-style dict — either a
  `"rates"` key inside the shop cfg (selling context) or its own key in the guild dict managed from
  the panel's Shop tab, where prices are already edited. With RAP already available, the same
  command can grow into "value my inventory in USD" later without new plumbing.

### 5. Stock / inventory display — **partially exists**

What exists: shop items carry a numeric `stock` (-1 = unlimited); it decrements in `on_paid()`,
sold-out items disappear from the shop dropdown and are marked "// sold out" on the posted shop
panel message, and stock is editable in the panel's Shop tab. What's missing for a Robux/limiteds
seller: there's no dedicated, always-visible **stock display** (e.g. "Robux in stock: 48,000" or a
list of limiteds currently for sale with RAP), the posted shop panel only refreshes when re-posted
(`shop.panel_message()` is rebuilt on post, not auto-updated when stock changes), and Robux balance
itself isn't a stock concept — items are fixed-price listings only.

- **Natural home:** `cogs/shop.py`. Add a stock panel message (same build-a-`{"embed", "view"}`
  pattern as `panel_message()`) whose message id is stored in the shop cfg, and refresh it from
  `on_paid()` whenever stock changes; a "Robux stock" figure can be a simple cfg number (or a
  special shop item's stock) edited in the panel. For limiteds, `roblox.fetch_rap()` can supply RAP
  values for display. Panel side is mostly already there (stock field in the shop PUT handler).

### 6. Order status tracking — **partially exists**

What exists: shop orders have a real status lifecycle (`pending → paid / cancelled`) stored per
guild in `"shop_orders"`; the order embed inside the ticket updates in place when paid; the panel's
Shop tab lists recent orders with status, method, buyer, time and a jump link to the ticket; crypto
orders have their own richer lifecycle (`pending → seen → confirmed / expired`) visible in the
panel's Crypto page. What's missing: a **customer-facing** way to check an order (buyers can only
look inside their ticket — there's no `,order <id>` lookup), no status beyond the ticket (no
"delivered" step distinct from "paid" — `order_embed()` literally renders paid as
"paid // delivered"), and no orders view in Discord (list is panel-only).

- **Natural home:** `cogs/shop.py` again — orders, `_find(oid)` (already searches all guilds for an
  order id) and `order_embed()` are all there. Add a `,order <id>` command (buyer-or-staff check,
  mirroring `PayButton.callback`'s permission logic) that re-renders `order_embed()`, and if a
  separate delivered state is wanted, add it to the status map in `order_embed()` + a staff button
  next to the existing `StaffButton` pair. Panel needs little or nothing (recent-orders list exists).

---

## 5. Conventions new code should follow

- **Module shape:** one feature per file in `cogs/`, starting with a plain-English docstring saying
  what it does, its commands, and where its panel page lives. Module-level `m = None`; the cog
  class is `class X(commands.Cog)` with `def __init__(self, bot_module): global m; m = bot_module`.
- **Registration is manual, in two places in `bot.py`:** add the `import` at the top (imports are
  grouped with a comment saying which panel tab the feature belongs to), and add the guarded
  `if self.get_cog("X") is None: await self.add_cog(x.X(sys.modules[__name__]))` block in
  `ModBot.setup_hook()`. If other modules/panel need its module-level functions, add it to the
  `….m = sys.modules[__name__]` wiring line too. There is no auto-discovery — a new cog that isn't
  registered there simply never loads.
- **Config:** per-feature `DEFAULTS` dict + `cfg(guild_id)` that does
  `m.store.guild(guild_id).setdefault("<key>", {})` and back-fills every default with
  `copy.deepcopy` (nested dicts get a second-level `setdefault` pass — see `crypto.cfg` /
  `economy.cfg`). Global (cross-guild) state goes in `m.store.data.setdefault("<key>", …)` instead.
  Mutate, then call `m.store.save()`. IDs are stored as ints in data.json; the panel stringifies
  them for JSON and converts back with its `to_id()` helper.
- **SQLite (only if truly needed):** follow `stats.py`/`economy.py` — lazy singleton `db()`,
  `CREATE TABLE IF NOT EXISTS`, `PRAGMA table_info` + `ALTER TABLE` for migrations. For sales
  features, data.json is the established choice (shop orders, crypto orders, premium subs all live
  there); don't put real-money state in economy.db.
- **Commands:** prefix commands with `@commands.command(name=…, aliases=[…])`,
  `@commands.guild_only()`, permission checks via decorators (`@commands.has_permissions(...)`) or
  `m.is_staff()` / `tickets.is_staff()`; reply with `m.ok(ctx, …)` / `m.err(ctx, …, usage=…)`
  cards, not raw text. New prefix commands appear in `,help` automatically. Slash versions are
  thin wrappers added in `cogs/slash.py` (global) or built per-guild like
  `crypto.slash_commands()` and registered via `tickets.sync_guild()`.
- **Embed style:** the bot's own embeds go through `core/style.py` (`style.install()` monkey-patches
  discord.py at startup): titles and text are lowercased, wrapped in dashed lines, labels end in
  `;`, `//` is the separator, and the colour is normalised to neutral `0x2B2D31` with muted
  semantic colours for ok/warn/error. Write embed text in that voice ("item; **x**\nprice; **$5**")
  and let the styler do its work; embeds the *user* authors are marked raw via `style.raw(e)` and
  left untouched (see `shop.panel_message()`). For reply cards, `core/ui.py`'s `ui.card(title, text,
  rows, kind=)` is the standard builder.
- **Buttons that must survive restarts:** use `discord.ui.DynamicItem` subclasses with a regex
  `template` custom_id and register them in `setup_hook()` with `bot.add_dynamic_items(...)`
  (shop, crypto, tickets and giveaways all do this). Plain `View(timeout=None)` + `bot.add_view()`
  is the other accepted pattern.
- **Owner / helper checks:** `core/owners.py` — `owners.is_helper(user)` (the `bot_helpers` list in
  data.json) bypasses permission checks via wrapped `has_permissions`/`has_any_role` predicates that
  `bot.py` installs by importing `owners` before any command is defined. Ticket-scoped staff checks
  go through `tickets.is_staff()`. Anything that moves roles must respect hierarchy
  (`bot_outranks`, and the bot's role needs to sit above the tier roles).
- **Panel additions:** a `GET`/`PUT` route pair inside `build_app()` in `panel.py` following the
  shop/crypto handlers (validate input, raise `ApiError(status, message)` for user-facing errors,
  return `web.json_response(...)` / the shared `ok()`), backed by the feature module's own
  `cfg()`/summary functions — panel.py imports cog modules directly and calls them. UI goes in
  `panel.html` as a new tab in the Community page (the "Tickets & shop" nav entry,
  `data-tabs="tickets,shop"`) or a new `data-page` section if it outgrows that.
- **Style of the code itself:** heavy use of small module-level helper functions callable from both
  the cog and the panel (`shop.sales_summary`, `crypto.fmt`, `tickets.rating_summary` are the model),
  generous plain-English comments, no comments-free minimalism — match the surrounding files.
