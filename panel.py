
import asyncio
import copy
import base64
import importlib
import importlib.abc
import importlib.machinery
import importlib.util
import inspect
import io
import json
import logging
import math
import os
import re
import secrets
import sys
import time
import traceback
from collections import deque
from datetime import timedelta
from pathlib import Path

import aiohttp
import discord
from aiohttp import web

_RUNTIME = {"bots": {}, "ctrls": {}, "selected": 1}


class _Selected:
    def __init__(self, resolve, proxies=None):
        object.__setattr__(self, "_resolve", resolve)
        object.__setattr__(self, "_proxies", proxies or {})

    def __getattr__(self, name):
        proxies = object.__getattribute__(self, "_proxies")
        if name in proxies:
            return proxies[name]()
        try:
            target = object.__getattribute__(self, "_resolve")()
        except AttributeError:
            raise AttributeError(name)
        return getattr(target, name)

    def __setattr__(self, name, value):
        setattr(object.__getattribute__(self, "_resolve")(), name, value)

    def __dir__(self):
        try:
            target = object.__getattribute__(self, "_resolve")()
        except Exception:
            return []
        return sorted(set(dir(target)) | set(self.__dict__))

    def __repr__(self):
        try:
            return repr(object.__getattribute__(self, "_resolve")())
        except Exception:
            return "<bot target not loaded>"


def _bot_module(name):
    bots = _RUNTIME["bots"]
    if bots:
        mod = bots.get(_RUNTIME["selected"], {}).get(name)
        if mod is not None:
            return mod
    return importlib.import_module(name)


def _proxy(name):
    return _Selected(lambda n=name: _bot_module(n))


selfpurge = _proxy("selfpurge")
restore = _proxy("restore")
community = _proxy("community")
responders = _proxy("responders")
giveaways = _proxy("giveaways")
tickets = _proxy("tickets")
crypto = _proxy("crypto")
shop = _proxy("shop")
vouch = _proxy("vouch")
spending = _proxy("spending")
robuxshop = _proxy("robuxshop")
limiteds = _proxy("limiteds")
proxy = _proxy("proxy")
watches = _proxy("watches")
bundles = _proxy("bundles")
giftcards = _proxy("giftcards")
leveling = _proxy("leveling")
auctions = _proxy("auctions")
aimod = _proxy("aimod")
ai = _proxy("ai")
style = _proxy("style")
ui = _proxy("ui")
economy = _proxy("economy")
owners = _proxy("owners")
verify = _proxy("verify")
statsmod = _proxy("stats")

HOST = "127.0.0.1"
PORT = 8765
ALLOWED_HOSTS = {"127.0.0.1", "localhost"}


class LogBuffer:

    def __init__(self, log_path: Path):
        self.lines = deque(maxlen=1000)
        self.counter = 0
        try:
            if Path(log_path).exists() and Path(log_path).stat().st_size:
                Path(log_path).replace(Path(log_path).with_name("bot.prev.log"))
        except OSError:
            pass
        try:
            self.file = open(log_path, "w", encoding="utf-8", buffering=1)
        except OSError:
            self.file = None

    def add_line(self, line: str):
        if not line.strip():
            return
        self.counter += 1
        stamp = time.strftime("%H:%M:%S")
        self.lines.append({"id": self.counter, "time": stamp, "text": line})
        if self.file:
            try:
                self.file.write(f"[{stamp}] {line}\n")
            except OSError:
                pass

    def after(self, last_id: int):
        return [l for l in self.lines if l["id"] > last_id]


class Tee:

    def __init__(self, original, buffer: LogBuffer):
        self.original = original
        self.buffer = buffer
        self.pending = ""

    def write(self, text):
        if self.original is not None:
            try:
                self.original.write(text)
            except Exception:
                pass
        self.pending += text
        while "\n" in self.pending:
            line, self.pending = self.pending.split("\n", 1)
            self.buffer.add_line(line.rstrip("\r"))
        return len(text)

    def flush(self):
        if self.original is not None:
            try:
                self.original.flush()
            except Exception:
                pass

    def isatty(self):
        return False


def install_logging(base_dir: Path) -> LogBuffer:
    buffer = LogBuffer(base_dir / "bot.log")
    sys.stdout = Tee(sys.stdout, buffer)
    sys.stderr = Tee(sys.stderr, buffer)
    discord.utils.setup_logging(handler=logging.StreamHandler(sys.stderr), level=logging.INFO)
    return buffer


def startup_file() -> Path:
    return Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "Discord Bot.vbs"


def autostart_supported() -> bool:
    return sys.platform == "win32" and bool(os.environ.get("APPDATA"))


def autostart_enabled() -> bool:
    return autostart_supported() and startup_file().exists()


def set_autostart(enabled: bool, script: Path):
    path = startup_file()
    if not enabled:
        if path.exists():
            path.unlink()
        return
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    if pythonw.exists():
        exe = pythonw
    vbs = f'CreateObject("WScript.Shell").Run """{exe}"" ""{script}""", 0, False\r\n'
    path.write_text(vbs, encoding="utf-16")


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


BOTS_FILE = "tokens.json"
BOT_SLOT_NAMES = ("bot 1", "bot 2")


def bots_path(base_dir: Path) -> Path:
    return Path(base_dir) / BOTS_FILE


def load_bots(base_dir: Path, legacy_token: str = "") -> dict:
    data = {"active": 1, "bots": [{"name": BOT_SLOT_NAMES[0], "token": ""},
                                  {"name": BOT_SLOT_NAMES[1], "token": ""}]}
    path = bots_path(base_dir)
    if path.exists():
        try:
            raw = json.loads(path.read_text("utf-8"))
        except Exception:
            raw = None
        if isinstance(raw, dict):
            slots = raw.get("bots")
            if isinstance(slots, list):
                for i in range(2):
                    slot = slots[i] if i < len(slots) else {}
                    if isinstance(slot, dict):
                        data["bots"][i]["name"] = str(slot.get("name") or "").strip()[:32] or BOT_SLOT_NAMES[i]
                        data["bots"][i]["token"] = str(slot.get("token") or "").strip()
            if raw.get("active") in (1, 2):
                data["active"] = int(raw["active"])
    elif legacy_token:
        data["bots"][0]["token"] = legacy_token.strip()
    return data


def save_bots(base_dir: Path, data: dict):
    clean = {"active": 2 if data.get("active") == 2 else 1, "bots": []}
    slots = data.get("bots") or []
    for i in range(2):
        slot = slots[i] if i < len(slots) and isinstance(slots[i], dict) else {}
        clean["bots"].append({"name": str(slot.get("name") or "").strip()[:32] or BOT_SLOT_NAMES[i],
                              "token": str(slot.get("token") or "").strip()})
    path = bots_path(base_dir)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(clean, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def active_token(mod) -> str:
    data = load_bots(mod.BASE_DIR, mod.read_token())
    return data["bots"][data["active"] - 1]["token"]


def slot_token(mod, slot: int) -> str:
    data = load_bots(mod.BASE_DIR, mod.read_token())
    return data["bots"][slot - 1]["token"]


class _ReuseLoader(importlib.abc.Loader):
    def __init__(self, existing):
        self.existing = existing

    def create_module(self, spec):
        return self.existing

    def exec_module(self, module):
        return None


def _bot_local_names(base_dir):
    names = {}
    for sub in ("core", "cogs", "cards"):
        d = Path(base_dir) / sub
        if d.is_dir():
            for f in sorted(d.glob("*.py")):
                names.setdefault(f.stem, f)
    for f in sorted(Path(base_dir).glob("*.py")):
        names.setdefault(f.stem, f)
    for drop in ("panel", "bot"):
        names.pop(drop, None)
    return names


class _BotFinder:
    def __init__(self, base_dir):
        self.base_dir = Path(base_dir)
        self.names = _bot_local_names(base_dir)
        self.loading = 0

    def _slot_from_stack(self):
        frame = inspect.currentframe()
        try:
            frames = []
            f = frame.f_back if frame is not None else None
            while f is not None:
                frames.append(f)
                f = f.f_back
            for f in frames:
                if f.f_code.co_name in ("find_spec", "_slot_from_stack"):
                    continue
                g = f.f_globals
                if not isinstance(g, dict):
                    continue
                slot = g.get("BOT_SLOT")
                if slot in (1, 2):
                    return slot
                name = g.get("__name__", "")
                if isinstance(name, str):
                    if name == "bot_b" or name.startswith("bot_b."):
                        return 2
                    if name == "bot_a" or name.startswith("bot_a."):
                        return 1
            for f in frames:
                if f.f_code.co_name in ("find_spec", "_slot_from_stack"):
                    continue
                g = f.f_globals
                if isinstance(g, dict) and g.get("__name__") in ("panel", "__main__"):
                    return _RUNTIME["selected"] if _RUNTIME["selected"] in (1, 2) else 0
        finally:
            del frame
        return 0

    def find_spec(self, fullname, path=None, target=None):
        if fullname == "bot_a" or fullname.startswith("bot_a."):
            short = fullname.split(".", 1)[1] if "." in fullname else None
            if short is None or short not in self.names:
                return None
            return importlib.util.spec_from_file_location(fullname, str(self.names[short]))
        if fullname == "bot_b" or fullname.startswith("bot_b."):
            short = fullname.split(".", 1)[1] if "." in fullname else None
            if short is None or short not in self.names:
                return None
            return importlib.util.spec_from_file_location(fullname, str(self.names[short]))
        if fullname not in self.names:
            return None
        slot = self.loading or self._slot_from_stack()
        if slot not in (1, 2):
            return None
        ns = "bot_a" if slot == 1 else "bot_b"
        full = ns + "." + fullname
        if full in sys.modules:
            return importlib.machinery.ModuleSpec(full, _ReuseLoader(sys.modules[full]), origin="reuse")
        return importlib.util.spec_from_file_location(full, str(self.names[fullname]))


def _stamp_slot(modules, slot):
    for mod in modules.values():
        try:
            mod.__dict__["BOT_SLOT"] = slot
        except Exception:
            pass


def _snapshot_bots(base_dir, names):
    out = {}
    main = sys.modules.get("__main__")
    if main is not None and getattr(main, "bot", None) is not None and getattr(main, "store", None) is not None:
        out["bot"] = main
    for name, mod in list(sys.modules.items()):
        if name in names:
            out[name] = mod
    return out


def _collect_namespace(ns, names):
    out = {}
    prefix = ns + "."
    for name, mod in list(sys.modules.items()):
        if name == ns:
            out["bot"] = mod
        elif name.startswith(prefix):
            short = name[len(prefix):]
            if short in names:
                out[short] = mod
    return out


def _load_bot_copy(base_dir, slot, finder):
    name = "bot_a" if slot == 1 else "bot_b"
    path = Path(base_dir) / "bot.py"
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    finder.loading = slot
    try:
        spec.loader.exec_module(mod)
    finally:
        finder.loading = 0
    return mod


def load_bot_copies(base_dir):
    base_dir = Path(base_dir)
    names = _bot_local_names(base_dir)
    finder = _BotFinder(base_dir)
    if finder not in sys.meta_path:
        sys.meta_path.insert(0, finder)
    registries = {}
    main = sys.modules.get("__main__")
    if main is not None and getattr(main, "bot", None) is not None and getattr(main, "store", None) is not None:
        snap = _snapshot_bots(base_dir, names)
        _stamp_slot(snap, 1)
        for name in list(snap):
            if name != "bot" and name in sys.modules:
                del sys.modules[name]
        sys.modules["bot_a"] = main
        registries[1] = snap
    else:
        _load_bot_copy(base_dir, 1, finder)
        snap_a = _collect_namespace("bot_a", names)
        _stamp_slot(snap_a, 1)
        registries[1] = snap_a
    os.environ["BOT_DATA_FILE"] = "data2.json"
    try:
        mod_b = _load_bot_copy(base_dir, 2, finder)
    finally:
        os.environ.pop("BOT_DATA_FILE", None)
    snap_b = _collect_namespace("bot_b", names)
    _stamp_slot(snap_b, 2)
    mod_b.BOT_DB_SUFFIX = "_2"
    registries[2] = snap_b
    return registries


class PanelState:
    def __init__(self):
        self.quit_event = asyncio.Event()
        self.reload = False


def _selected_controller():
    def resolve():
        c = _RUNTIME.get("ctrls", {}).get(_RUNTIME["selected"])
        if c is None:
            raise AttributeError("no bot selected")
        return c

    mod_p = _Selected(lambda: resolve().mod)
    bot_p = _Selected(lambda: resolve().bot)
    store_p = _Selected(lambda: resolve().store)
    return _Selected(resolve, proxies={"mod": lambda: mod_p, "bot": lambda: bot_p, "store": lambda: store_p})


class Controller:
    def __init__(self, mod, logs: LogBuffer, slot=1, state=None):
        self.mod = mod
        self.bot = mod.bot
        self.store = mod.store
        self.slot = slot
        self.state = state if state is not None else PanelState()
        self.logs = logs
        self.task = None
        self.error = None
        self.started_at = None
        self.stopping = False
        self.retry_at = None

    @property
    def quit_event(self):
        return self.state.quit_event

    @property
    def reload(self):
        return self.state.reload

    @reload.setter
    def reload(self, value):
        self.state.reload = value

    @property
    def running(self) -> bool:
        return self.task is not None and not self.task.done()

    @property
    def online(self) -> bool:
        return self.running and self.bot.is_ready() and not self.bot.is_closed()

    async def start(self):
        if self.running:
            return
        token = slot_token(self.mod, self.slot)
        if not token:
            self.error = "No bot token yet. Paste it in Settings."
            return
        self.error = None
        self.stopping = False
        self._fresh_session()
        self.started_at = time.time()
        self.task = asyncio.create_task(self._run(token))

    def _fresh_session(self):
        if self.bot.is_closed():
            self.bot.clear()
        http = self.bot.http
        connector = getattr(http, "connector", discord.utils.MISSING)
        if connector is not discord.utils.MISSING and getattr(connector, "closed", False):
            http.connector = discord.utils.MISSING
        if hasattr(http, "clear"):
            http.clear()

    async def _run(self, token: str):
        delay = 5
        while True:
            try:
                if not isinstance(self.bot.loop, asyncio.AbstractEventLoop):
                    await self.bot._async_setup_hook()
                await self.bot.start(token)
                print("Bot stopped.")
                return
            except (aiohttp.ClientConnectorError, aiohttp.ClientOSError, aiohttp.ServerDisconnectedError,
                    asyncio.TimeoutError, discord.GatewayNotFound, OSError) as e:
                if self.stopping:
                    return
                self.error = f"Can't reach Discord (no internet?). Trying again in {delay} seconds…"
                print(f"Couldn't connect to Discord ({type(e).__name__}). Retrying in {delay}s.")
                try:
                    await self.bot.close()
                except Exception:
                    pass
                self.retry_at = time.time() + delay
                try:
                    await asyncio.sleep(delay)
                except asyncio.CancelledError:
                    print("Bot stopped.")
                    return
                self.retry_at = None
                if self.stopping:
                    return
                delay = min(delay * 2, 60)
                self._fresh_session()
                self.error = None
                continue
            except BaseException as e:
                await self._handle_exit(e)
                return

    async def _handle_exit(self, exc):
        try:
            raise exc
        except discord.LoginFailure:
            self.error = "Discord rejected the token. Reset it in the Developer Portal and paste the new one in Settings."
            print(self.error)
        except discord.PrivilegedIntentsRequired:
            self.error = "Turn on 'Message Content Intent' and 'Server Members Intent' in the Developer Portal (Bot tab), then press Start."
            print(self.error)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            self.error = f"The bot crashed: {e}"
            traceback.print_exc()
        finally:
            if not self.bot.is_closed():
                try:
                    await self.bot.close()
                except Exception:
                    pass
            print("Bot stopped.")

    async def stop(self):
        self.stopping = True
        task = self.task
        if task and not task.done() and self.retry_at:
            task.cancel()
            return
        if task and not task.done():
            await self.bot.close()
            try:
                await asyncio.wait_for(asyncio.shield(task), 15)
            except Exception:
                task.cancel()

    def require_online(self):
        if not self.online:
            raise ApiError(503, "The bot is offline. Start it first.")

    def guild(self, guild_id: str) -> discord.Guild:
        self.require_online()
        guild = self.bot.get_guild(to_id(guild_id))
        if guild is None:
            raise ApiError(404, "The bot isn't in that server.")
        return guild

    def text_channel(self, channel_id: str) -> discord.TextChannel:
        self.require_online()
        channel = self.bot.get_channel(to_id(channel_id))
        if not isinstance(channel, discord.TextChannel):
            raise ApiError(404, "Couldn't find that text channel.")
        return channel


def to_id(value) -> int:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        raise ApiError(400, "Invalid ID.")


def decode_image(value, label: str) -> bytes:
    match = re.fullmatch(r"data:image/(png|jpeg|gif|webp);base64,(.+)", str(value), re.S)
    if not match:
        raise ApiError(400, f"The {label} must be a PNG, JPG, GIF or WEBP image.")
    data = base64.b64decode(match.group(2))
    if len(data) > 10 * 1024 * 1024:
        raise ApiError(400, f"The {label} must be under 10 MB.")
    return data


def int_in(body: dict, key: str, low: int, high: int, label: str) -> int:
    try:
        value = int(body[key])
    except (TypeError, ValueError):
        raise ApiError(400, f"{label} must be a number.")
    if not low <= value <= high:
        raise ApiError(400, f"{label} must be between {low} and {high}.")
    return value


def build_app(ctrl: Controller, key: str, html_path: Path) -> web.Application:
    mod, bot, store = ctrl.mod, ctrl.bot, ctrl.store
    routes = web.RouteTableDef()

    @web.middleware
    async def guard(request, handler):
        if request.host.rsplit(":", 1)[0] not in ALLOWED_HOSTS:
            return web.Response(status=403, text="Forbidden")
        if request.path.startswith("/api/"):
            if not secrets.compare_digest(request.headers.get("X-Panel-Key", ""), key):
                return web.json_response({"error": "The bot was restarted. Reload the panel."}, status=401)
        try:
            return await handler(request)
        except ApiError as e:
            return web.json_response({"error": e.message}, status=e.status)
        except discord.Forbidden:
            return web.json_response({"error": "Discord says the bot doesn't have permission to do that."}, status=403)
        except discord.HTTPException as e:
            return web.json_response({"error": f"Discord error: {e.text or e}"}, status=502)
        except web.HTTPException:
            raise
        except Exception as e:
            traceback.print_exc()
            return web.json_response({"error": f"Something went wrong: {e}"}, status=500)

    async def body_of(request) -> dict:
        try:
            data = await request.json()
        except Exception:
            raise ApiError(400, "Bad request.")
        if not isinstance(data, dict):
            raise ApiError(400, "Bad request.")
        return data

    def ok(**extra):
        return web.json_response({"ok": True, **extra})

    @routes.get("/")
    async def index(request):
        html = html_path.read_text("utf-8").replace("__PANEL_KEY__", key)
        return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-store"})

    BG_TYPES = {"png": "image/png", "jpeg": "image/jpeg", "jpg": "image/jpeg", "gif": "image/gif", "webp": "image/webp"}

    def background_file():
        for ext in BG_TYPES:
            f = mod.BASE_DIR / f"background.{ext}"
            if f.exists():
                return f
        return None

    @routes.get("/background")
    async def background(request):
        f = background_file()
        if f is None:
            return web.Response(status=404, text="No background")
        return web.Response(body=f.read_bytes(), content_type=BG_TYPES[f.suffix[1:]], headers={"Cache-Control": "no-cache"})

    @routes.put("/api/background")
    async def set_background(request):
        image = (await body_of(request)).get("image")
        data = None
        if image is not None:
            match = re.fullmatch(r"data:image/(png|jpeg|gif|webp);base64,(.+)", str(image), re.S)
            if not match:
                raise ApiError(400, "The background must be a PNG, JPG, GIF or WEBP image.")
            data = base64.b64decode(match.group(2))
            if len(data) > 15 * 1024 * 1024:
                raise ApiError(400, "The background must be under 15 MB.")
        while (old := background_file()) is not None:
            old.unlink()
        if data is not None:
            (mod.BASE_DIR / f"background.{match.group(1)}").write_bytes(data)
        return ok()

    @routes.get("/icon.png")
    async def icon(request):
        f = mod.BASE_DIR / "icon.png"
        if not f.exists():
            return web.Response(status=404, text="No icon")
        return web.Response(body=f.read_bytes(), content_type="image/png", headers={"Cache-Control": "no-cache"})

    @routes.post("/api/icon")
    async def set_icon(request):
        from PIL import Image
        data = decode_image((await body_of(request)).get("image"), "icon")
        png_tmp = mod.BASE_DIR / "icon.png.tmp"
        ico_tmp = mod.BASE_DIR / "icon.ico.tmp"
        try:
            with Image.open(io.BytesIO(data)) as im:
                im = im.convert("RGBA")
                side = min(im.size)
                left = (im.width - side) // 2
                top = (im.height - side) // 2
                im = im.crop((left, top, left + side, top + side)).resize((512, 512), Image.LANCZOS)
                im.save(png_tmp, "PNG")
                im.save(ico_tmp, format="ICO", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
        except Exception:
            for tmp in (png_tmp, ico_tmp):
                try:
                    tmp.unlink()
                except OSError:
                    pass
            raise ApiError(400, "That file isn't an image the panel can use.")
        png_tmp.replace(mod.BASE_DIR / "icon.png")
        ico_tmp.replace(mod.BASE_DIR / "icon.ico")
        return ok()

    @routes.get("/ping")
    async def ping(request):
        return web.Response(text="ok")

    @routes.get("/api/status")
    async def status(request):
        if ctrl.online:
            state = "online"
        elif ctrl.running:
            state = "connecting"
        else:
            state = "offline"
        data = {
            "state": state,
            "error": ctrl.error,
            "has_token": bool(active_token(mod)),
            "presence": store.data["presence"],
            "prefix": mod.PREFIX,
            "autostart_supported": autostart_supported(),
            "autostart": autostart_enabled(),
            "has_background": background_file() is not None,
            "dm_unread": sum(d.get("unread", 0) for d in store.data.get("dms", [])),
        }
        if state == "online":
            user = bot.user
            latency = bot.latency
            data.update(
                user={"name": user.name, "id": str(user.id), "avatar": user.display_avatar.url},
                guilds=len(bot.guilds),
                latency=round(latency * 1000) if math.isfinite(latency) else None,
                uptime=int(time.time() - (ctrl.started_at or time.time())),
                invite=discord.utils.oauth_url(user.id, permissions=discord.Permissions(administrator=True)),
                user_install=f"https://discord.com/oauth2/authorize?client_id={user.id}&integration_type=1&scope=applications.commands",
            )
        return web.json_response(data)

    def payload_problem(node):
        if isinstance(node, dict):
            if node.get("type") == 1:
                kinds = {c.get("type") for c in node.get("components") or [] if isinstance(c, dict)}
                if 2 in kinds and 3 in kinds:
                    return "a row mixes buttons and a dropdown"
            for v in node.values():
                p = payload_problem(v)
                if p:
                    return p
        elif isinstance(node, list):
            for v in node:
                p = payload_problem(v)
                if p:
                    return p
        return None

    @routes.post("/api/selftest")
    async def selftest(request):
        b = await body_of(request)
        g = ctrl.guild(b.get("guild_id"))
        checks = []

        def add(name, ok_, detail):
            checks.append({"name": name, "ok": bool(ok_), "detail": str(detail)[:300]})

        def view_check(name, make):
            try:
                view = make()
                comps = view.to_components()
                json.dumps(comps, default=str)
                problem = payload_problem(comps)
                add(name, problem is None, problem or "payload looks valid")
            except Exception as e:
                add(name, False, f"{type(e).__name__}: {e}")

        view_check("shop post", lambda: shop.panel_message(g)["view"])
        view_check("robux buy post", lambda: robuxshop.panel_view(g))
        view_check("robux stock post", lambda: robuxshop.stock_view(g))
        view_check("limiteds buy post", lambda: limiteds.panel_view(g))
        view_check("limiteds stock post", lambda: limiteds.stock_view(g))
        view_check("seller pass post", lambda: proxy.pass_post_view(g))
        view_check("ticket panel", lambda: tickets.panel_message(g)["view"])
        for p in tickets.cfg(g.id).get("panels") or []:
            pid = p.get("id")
            if pid:
                view_check(f"ticket panel ({p.get('title') or pid})",
                           lambda pid=pid: tickets.panel_message(g, pid)["view"])
        try:
            addrs = crypto.cfg(g.id).get("addresses") or {}
            bad = [coin.upper() for coin, addr in addrs.items()
                   if str(addr or "").strip() and coin in crypto.COINS and not crypto.valid_address(coin, addr)]
            used = sum(1 for addr in addrs.values() if str(addr or "").strip())
            add("coin addresses", not bad,
                f"{used} address{'es' if used != 1 else ''} set, all valid" if not bad
                else "invalid: " + ", ".join(bad))
        except Exception as e:
            add("coin addresses", False, f"{type(e).__name__}: {e}")
        try:
            chans = {}
            sc, tc, cc = shop.cfg(g.id), tickets.cfg(g.id), crypto.cfg(g.id)
            rc, lc, pc, vc = robuxshop.cfg(g.id), limiteds.cfg(g.id), proxy.cfg(g.id), vouch.cfg(g.id)
            for label, cid in (("shop sales", sc.get("sales_channel")), ("shop category", sc.get("category")),
                               ("ticket log", tc.get("log_channel")), ("ticket category", tc.get("category")),
                               ("crypto log", cc.get("log_channel")), ("robux buy post", rc.get("panel_channel")),
                               ("robux stock post", rc.get("stock_channel")), ("robux log", rc.get("log_channel")),
                               ("limiteds buy post", lc.get("panel_channel")),
                               ("limiteds stock post", lc.get("stock_channel")), ("limiteds log", lc.get("log_channel")),
                               ("pass post", pc.get("pass_channel")), ("proxy ticket category", pc.get("ticket_category")),
                               ("vouch", vc.get("channel"))):
                if cid:
                    chans[label] = int(cid)
            for post in tc.get("panel_posts") or []:
                if post.get("channel"):
                    chans["ticket panel post"] = int(post["channel"])
            missing = [f"{label} ({cid})" for label, cid in chans.items() if g.get_channel(cid) is None]
            add("channels", not missing,
                f"all {len(chans)} configured channels found" if not missing else "missing: " + ", ".join(missing))
        except Exception as e:
            add("channels", False, f"{type(e).__name__}: {e}")
        try:
            roles = {}
            for label, rid in (("shop customer role", sc.get("customer_role")), ("buyer role", sc.get("buyer_role")),
                               ("middleman ping role", pc.get("mm_ping_role"))):
                if rid:
                    roles[label] = int(rid)
            for t in sc.get("tiers") or []:
                if t.get("role"):
                    roles[f"spend tier ${t.get('min') or 0:g}"] = int(t["role"])
            for it in sc.get("items") or []:
                if it.get("role"):
                    roles[f"item {it.get('name') or ''}"] = int(it["role"])
            for p in sc.get("subs") or []:
                if p.get("role"):
                    roles[f"plan {p.get('name') or ''}"] = int(p["role"])
            for rid in tc.get("staff_roles") or []:
                roles["ticket staff role"] = int(rid)
            for rid in tc.get("required_roles") or []:
                roles["ticket required role"] = int(rid)
            for t in pc.get("tiers") or []:
                if t.get("role"):
                    roles[f"seller tier {t.get('name') or ''}"] = int(t["role"])
            missing = [f"{label} ({rid})" for label, rid in roles.items() if g.get_role(rid) is None]
            add("roles", not missing,
                f"all {len(roles)} configured roles found" if not missing else "missing: " + ", ".join(missing))
        except Exception as e:
            add("roles", False, f"{type(e).__name__}: {e}")
        try:
            price = await crypto.usd_price("btc")
            add("crypto prices", bool(price and float(price) > 0), f"btc is ${float(price):,.2f}" if price else "no price came back")
        except Exception as e:
            add("crypto prices", False, f"{type(e).__name__}: {e}")
        try:
            path = getattr(store, "path", None)
            if path is not None and Path(path).exists():
                json.loads(Path(path).read_text("utf-8"))
                add("data.json", True, "the saved data file parses")
            else:
                json.dumps(store.data)
                add("data.json", True, "the in-memory data serializes")
        except Exception as e:
            add("data.json", False, f"{type(e).__name__}: {e}")
        return web.json_response({"ok": all(c["ok"] for c in checks), "checks": checks})

    @routes.post("/api/start")
    async def start(request):
        await ctrl.start()
        if ctrl.error and not ctrl.running:
            raise ApiError(400, ctrl.error)
        return ok()

    @routes.post("/api/stop")
    async def stop(request):
        await ctrl.stop()
        return ok()

    @routes.post("/api/restart")
    async def restart(request):
        await ctrl.stop()
        await ctrl.start()
        if ctrl.error and not ctrl.running:
            raise ApiError(400, ctrl.error)
        return ok()

    @routes.post("/api/reload")
    async def reload_(request):
        print("Reloading the bot and the app…")
        ctrl.reload = True
        asyncio.get_running_loop().call_later(0.3, ctrl.quit_event.set)
        return ok()

    @routes.post("/api/quit")
    async def quit_(request):
        asyncio.get_running_loop().call_later(0.3, ctrl.quit_event.set)
        return ok()

    @routes.get("/api/logs")
    async def logs(request):
        try:
            after = int(request.query.get("after", "0"))
        except ValueError:
            after = 0
        return web.json_response({"lines": ctrl.logs.after(after)})

    @routes.post("/api/token")
    async def set_token(request):
        token = str((await body_of(request)).get("token", "")).strip().strip('"')
        if len(token) < 50 or " " in token:
            raise ApiError(400, "That doesn't look like a bot token. Copy it from the Bot tab in the Developer Portal.")
        data = load_bots(mod.BASE_DIR, mod.read_token())
        data["bots"][data["active"] - 1]["token"] = token
        save_bots(mod.BASE_DIR, data)
        mod.TOKEN_FILE.write_text(token + "\n", encoding="utf-8")
        print("New token saved.")
        await ctrl.stop()
        await ctrl.start()
        return ok()

    def bots_public(data: dict) -> dict:
        ctrls = _RUNTIME.get("ctrls") or {}
        out = []
        for i, b in enumerate(data["bots"]):
            slot = i + 1
            username = None
            c = ctrls.get(slot, ctrl if slot == data["active"] else None)
            if c is not None and c.online and getattr(c.bot, "user", None) is not None:
                username = c.bot.user.name
            out.append({"slot": slot, "name": b["name"], "has_token": bool(b["token"]),
                        "active": slot == data["active"], "username": username})
        return {"active": data["active"], "bots": out}

    @routes.get("/api/bots")
    async def get_bots(request):
        return web.json_response(bots_public(load_bots(mod.BASE_DIR, mod.read_token())))

    @routes.put("/api/bots")
    async def set_bots(request):
        body = await body_of(request)
        slots = body.get("bots")
        if not isinstance(slots, list) or not 1 <= len(slots) <= 2:
            raise ApiError(400, "Send one or two bots.")
        data = load_bots(mod.BASE_DIR, mod.read_token())
        changed = []
        for i, slot in enumerate(slots):
            if not isinstance(slot, dict):
                raise ApiError(400, "Each bot needs a name and a token.")
            data["bots"][i]["name"] = str(slot.get("name") or "").strip()[:32] or BOT_SLOT_NAMES[i]
            token = slot.get("token")
            if token is not None:
                token = str(token).strip().strip('"')
                if token:
                    if len(token) < 50 or " " in token:
                        raise ApiError(400, "That doesn't look like a bot token. Copy it from the Bot tab in the Developer Portal.")
                    if data["bots"][i]["token"] != token:
                        changed.append(i + 1)
                    data["bots"][i]["token"] = token
        save_bots(mod.BASE_DIR, data)
        if changed:
            active = data["active"]
            mod.TOKEN_FILE.write_text(data["bots"][active - 1]["token"] + "\n", encoding="utf-8")
            ctrls = _RUNTIME.get("ctrls") or {}
            for slot in changed:
                c = ctrls.get(slot, ctrl if slot == active else None)
                if c is not None and (c.running or c.error):
                    await c.stop()
                    await c.start()
                    if c.error and not c.running:
                        raise ApiError(400, c.error)
        return web.json_response(bots_public(data))

    @routes.post("/api/bots/select")
    async def select_bot(request):
        body = await body_of(request)
        try:
            slot = int(body.get("slot"))
        except (TypeError, ValueError):
            raise ApiError(400, "Pick bot 1 or bot 2.")
        if slot not in (1, 2):
            raise ApiError(400, "Pick bot 1 or bot 2.")
        data = load_bots(mod.BASE_DIR, mod.read_token())
        data["active"] = slot
        save_bots(mod.BASE_DIR, data)
        _RUNTIME["selected"] = slot
        return web.json_response(bots_public(data))

    @routes.put("/api/presence")
    async def set_presence(request):
        body = await body_of(request)
        kind = str(body.get("type", "none"))
        status_ = str(body.get("status", "online"))
        text = str(body.get("text", "")).strip()[:128]
        if kind not in (*mod.ACTIVITY_TYPES, "none"):
            raise ApiError(400, "Unknown activity type.")
        if status_ not in ("online", "idle", "dnd", "invisible"):
            raise ApiError(400, "Unknown status.")
        store.data["presence"] = {"type": kind, "text": text, "status": status_}
        store.save()
        if ctrl.online:
            await mod.apply_presence()
        return ok()

    @routes.get("/api/ui-style")
    async def ui_style_get(request):
        return web.json_response({"ui_style": ui.global_style()})

    @routes.put("/api/ui-style")
    async def ui_style_put(request):
        body = await body_of(request)
        v = str(body.get("ui_style") or "").lower()
        if v not in ("buttons", "dropdown"):
            raise ApiError(400, "Pick buttons or dropdown.")
        ui.set_global_style(v)
        if ctrl.online:
            for g in list(bot.guilds):
                for fn in (robuxshop.refresh_panel, limiteds.refresh_panel,
                           proxy.refresh_pass_post, tickets.refresh_panels):
                    try:
                        await fn(g)
                    except Exception:
                        pass
        return web.json_response({"ui_style": ui.global_style()})

    @routes.put("/api/autostart")
    async def autostart(request):
        if not autostart_supported():
            raise ApiError(400, "Only available on Windows.")
        enabled = bool((await body_of(request)).get("enabled"))
        set_autostart(enabled, mod.BASE_DIR / "bot.py")
        return ok(autostart=autostart_enabled())

    mt = mod.modtools

    def ids(values, kind):
        out = []
        for v in values or []:
            out.append(to_id(v))
        return out

    @routes.get("/api/guilds/{gid}/modtools")
    async def mt_get(request):
        return web.json_response(mt.info(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/modtools")
    async def mt_put(request):
        g = ctrl.guild(request.match_info["gid"])
        body = await body_of(request)
        c = mt.cfg(g.id)
        if "modlog" in body:
            b = body["modlog"]
            new = dict(c["modlog"])
            if "channel" in b:
                if b["channel"] in (None, ""):
                    new["channel"] = None
                else:
                    ch = ctrl.text_channel(b["channel"])
                    if ch.guild.id != g.id:
                        raise ApiError(400, "That channel isn't in this server.")
                    new["channel"] = ch.id
            for k in ("actions", "automod", "messages", "joins"):
                if k in b:
                    new[k] = bool(b[k])
            c["modlog"] = new
        if "warn_rules" in body:
            rules, seen = [], set()
            for r in body["warn_rules"][:10]:
                count = int_in(r, "count", 1, 50, "Warning count")
                if count in seen:
                    raise ApiError(400, f"Two rules both trigger at {count} warnings.")
                seen.add(count)
                action = r.get("action")
                if action not in ("timeout", "kick", "ban", "jail"):
                    raise ApiError(400, "Rule action must be timeout, kick, ban or jail.")
                rule = {"count": count, "action": action}
                if action == "timeout":
                    rule["minutes"] = int_in(r, "minutes", 1, 40320, "Timeout minutes")
                rules.append(rule)
            c["warn_rules"] = sorted(rules, key=lambda r: r["count"])
        if "automod" in body:
            b = body["automod"]
            a = dict(c["automod"])
            for k in ("invites", "links", "caps", "allow_gifs"):
                if k in b:
                    a[k] = bool(b[k])
            if "allowed_domains" in b:
                doms = []
                for d in b["allowed_domains"]:
                    d = re.sub(r"^https?://(www\.)?", "", str(d).strip().lower()).split("/")[0]
                    if d and d not in doms:
                        doms.append(d[:100])
                a["allowed_domains"] = doms[:100]
            if "max_mentions" in b:
                a["max_mentions"] = int_in(b, "max_mentions", 0, 50, "Max mentions")
            if "caps_percent" in b:
                a["caps_percent"] = int_in(b, "caps_percent", 50, 100, "Caps percent")
            if "caps_min" in b:
                a["caps_min"] = int_in(b, "caps_min", 5, 200, "Caps minimum length")
            if "ignored_channels" in b:
                a["ignored_channels"] = ids(b["ignored_channels"], "channel")
            c["automod"] = a
        if "antiraid" in body:
            b = body["antiraid"]
            a = dict(c["antiraid"])
            if "enabled" in b:
                a["enabled"] = bool(b["enabled"])
            for k, lo, hi, label in (("joins", 3, 100, "Joins"), ("seconds", 5, 300, "Seconds"),
                                     ("min_age_days", 0, 365, "Minimum account age"), ("raid_minutes", 1, 240, "Raid mode minutes")):
                if k in b:
                    a[k] = int_in(b, k, lo, hi, label)
            c["antiraid"] = a
        if "antinuke" in body:
            an = __import__("antinuke").cfg(g.id)
            for k in ("enabled", "auto_restore"):
                if k in body["antinuke"]:
                    an[k] = bool(body["antinuke"][k])
        store.save()
        return web.json_response(mt.info(g))

    import antinuke as an_mod


    def security_payload(g):
        c = mt.cfg(g.id)
        info = mt.info(g)
        return {"antinuke": an_mod.info(g), "antiraid": c["antiraid"], "raid_until": info.get("raid_until"),
                "lockdown": len(c["lockdown_channels"]), "bot_top": info.get("bot_top", True),
                "perms_ok": g.me.guild_permissions.administrator or all(getattr(g.me.guild_permissions, p) for p in
                            ("ban_members", "kick_members", "manage_roles", "manage_channels", "view_audit_log", "manage_webhooks"))}

    @routes.get("/api/guilds/{gid}/security")
    async def security_get(request):
        return web.json_response(security_payload(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/antinuke")
    async def antinuke_put(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        an = an_mod.cfg(g.id)
        for k in ("enabled", "auto_restore", "cleanup", "auto_panic"):
            if k in b:
                an[k] = bool(b[k])
        if "seconds" in b:
            an["seconds"] = int_in(b, "seconds", 10, 600, "Time window")
        if "restore_minutes" in b:
            an["restore_minutes"] = int_in(b, "restore_minutes", 1, 1440, "Look back")
        if "punishment" in b:
            if b["punishment"] not in ("strip", "kick", "ban"):
                raise ApiError(400, "Punishment must be strip, kick or ban.")
            an["punishment"] = b["punishment"]
        if isinstance(b.get("limits"), dict):
            for k, v in b["limits"].items():
                if k in an_mod.ACTIONS:
                    an["limits"][k] = int_in({"v": v}, "v", 1, 50, an_mod.ACTIONS[k][0].capitalize())
        if isinstance(b.get("instant"), dict):
            for k, v in b["instant"].items():
                if k in an_mod.INSTANT:
                    an["instant"][k] = bool(v)
        store.save()
        return web.json_response(security_payload(g))

    def find_member(g, text):
        t = str(text or "").strip().lstrip("@")
        if re.fullmatch(r"<@!?\d+>|\d{15,21}", t):
            return int(re.sub(r"\D", "", t))
        low = t.lower()
        mem = next((x for x in g.members if low in (x.name.lower(), x.display_name.lower())), None)
        if mem is None:
            raise ApiError(400, "Couldn't find that member. Use their user ID or exact username.")
        return mem.id

    @routes.post("/api/guilds/{gid}/antinuke/trust")
    async def antinuke_trust(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        uid = find_member(g, b.get("user"))
        t = an_mod.cfg(g.id)["trusted"]
        if b.get("remove"):
            if uid in t:
                t.remove(uid)
        elif uid not in t:
            if uid == g.owner_id:
                raise ApiError(400, "The owner is always trusted.")
            t.append(uid)
        store.save()
        return web.json_response(security_payload(g))

    @routes.post("/api/guilds/{gid}/panic")
    async def panic_toggle(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        out = await an_mod.panic(g, bool(b.get("on")), None, "started from the app" if b.get("on") else "")
        print(f"Panic mode {'on' if b.get('on') else 'off'} in {g.name} (from the app): {out['channels']} channels.")
        return web.json_response({**security_payload(g), "result": out})

    @routes.get("/api/guilds/{gid}/health")
    async def health(request):
        g = ctrl.guild(request.match_info["gid"])
        c, an = mt.cfg(g.id), an_mod.cfg(g.id)
        import tickets as tk, verify as vf, indiefeed as ind
        gc = store.guild(g.id)
        tc = tk.cfg(g.id)
        info = mt.info(g)
        checks = [
            {"key": "antinuke", "label": "Antinuke", "ok": an["enabled"], "go": "security", "hint": "stops nukes"},
            {"key": "antiraid", "label": "Antiraid", "ok": c["antiraid"]["enabled"], "go": "security", "hint": "stops join raids"},
            {"key": "bot_top", "label": "Bot role at the top", "ok": bool(info.get("bot_top", True)), "go": "roles", "hint": "needed to stop admins"},
            {"key": "modlog", "label": "Mod log channel", "ok": bool(c["modlog"].get("channel")), "go": "server", "tab": "log", "hint": "keeps a record"},
            {"key": "tickets", "label": "Ticket panel posted", "ok": bool(tc.get("panel_posts")), "go": "community", "tab": "tickets", "hint": "members can get help"},
            {"key": "welcome", "label": "Welcome message", "ok": bool((gc.get("community") or {}).get("welcome", {}).get("enabled")),
             "go": "community", "tab": "welcome", "hint": "greets new members"},
        ]
        return web.json_response({"name": g.name, "members": g.member_count, "checks": checks,
                                  "panic": an_mod.panicking(g.id), "raid_until": info.get("raid_until"),
                                  "lockdown": len(c["lockdown_channels"]), "trusted": len(an["trusted"]),
                                  "open_tickets": len(tk.open_tickets(g.id))})

    @routes.get("/api/guilds/{gid}/restore")
    async def restore_preview(request):
        g = ctrl.guild(request.match_info["gid"])
        minutes = max(1, min(1440, int(request.query.get("minutes") or 15)))
        try:
            bans = await restore.recent_bans(g, minutes)
        except discord.Forbidden:
            raise ApiError(400, "The bot can't read this server's audit log.")
        rows = restore.recent_channels(g, minutes)
        by = {}
        for _, uid, _ in bans:
            by[uid] = by.get(uid, 0) + 1
        def name(uid):
            mem = g.get_member(uid) if uid else None
            return mem.display_name if mem else str(uid)
        return web.json_response({"minutes": minutes, "bans": len(bans),
                                  "banned_by": [{"name": name(u), "count": n} for u, n in sorted(by.items(), key=lambda kv: -kv[1])],
                                  "channels": [{"name": r["name"], "kind": r["kind"], "by": name(r.get("by")) if r.get("by") else None}
                                               for r in rows]})

    @routes.post("/api/guilds/{gid}/restore")
    async def restore_run(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        minutes = max(1, min(1440, int(b.get("minutes") or 15)))
        res = await restore.undo(g, minutes, None, "restore button in the kitty app")
        res.pop("made", None)
        res["channel_failed"] = [f"#{n}: {e}" for n, e in res["channel_failed"]]
        return web.json_response(res)

    @routes.post("/api/guilds/{gid}/modtools/jail-setup")
    async def mt_jail_setup(request):
        g = ctrl.guild(request.match_info["gid"])
        role, channel = await mt.setup_jail(g)
        print(f"Jail set up in {g.name}: role {role.name}, channel #{channel.name}")
        return web.json_response(mt.info(g))

    @routes.post("/api/guilds/{gid}/modtools/lockdown")
    async def mt_lockdown(request):
        g = ctrl.guild(request.match_info["gid"])
        on = bool((await body_of(request)).get("on"))
        n = await mt.lockdown(g, on, "From the kitty app")
        return web.json_response({**mt.info(g), "changed": n})

    @routes.post("/api/guilds/{gid}/modtools/end-raid")
    async def mt_end_raid(request):
        g = ctrl.guild(request.match_info["gid"])
        mt._raid_until.pop(g.id, None)
        return web.json_response(mt.info(g))

    @routes.post("/api/guilds/{gid}/warnings/clear")
    async def mt_clear_warns(request):
        g = ctrl.guild(request.match_info["gid"])
        uid = to_id((await body_of(request)).get("user_id"))
        store.guild(g.id).get("warnings", {}).pop(str(uid), None)
        store.save()
        return web.json_response(mt.info(g))

    @routes.post("/api/guilds/{gid}/unjail")
    async def mt_unjail(request):
        g = ctrl.guild(request.match_info["gid"])
        uid = to_id((await body_of(request)).get("user_id"))
        member = g.get_member(uid)
        if member is None:
            mt.cfg(g.id)["jailed"].pop(str(uid), None)
            store.save()
        else:
            okay, text = await mt.unjail_member(g, member, "Unjailed from the kitty app")
            if not okay:
                raise ApiError(400, text)
        return web.json_response(mt.info(g))

    vm = mod.voicemaster
    nf = mod.notifiers

    @routes.get("/api/guilds/{gid}/voicemaster")
    async def vm_get(request):
        return web.json_response(vm.info(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/voicemaster")
    async def vm_put(request):
        g = ctrl.guild(request.match_info["gid"])
        body = await body_of(request)
        cfg = vm.config(g.id)
        new = dict(cfg)
        if "hub" in body:
            if body["hub"] in (None, ""):
                new["hub"] = None
            else:
                ch = g.get_channel(to_id(body["hub"]))
                if not isinstance(ch, discord.VoiceChannel):
                    raise ApiError(400, "Pick a voice channel.")
                new["hub"] = ch.id
        if "name" in body:
            name = str(body["name"]).strip()
            if not name or len(name) > 90:
                raise ApiError(400, "The call name must be 1-90 characters. Use {user} for the person's name.")
            new["name"] = name
        if "limit" in body:
            new["limit"] = int_in(body, "limit", 0, 99, "User limit")
        if "enabled" in body:
            new["enabled"] = bool(body["enabled"])
        if new["enabled"] and not new["hub"]:
            raise ApiError(400, "Pick the Join to Create channel first (or click Create one for me).")
        cfg.update(new)
        store.save()
        return web.json_response(vm.info(g))

    @routes.post("/api/guilds/{gid}/voicemaster/create-hub")
    async def vm_create_hub(request):
        g = ctrl.guild(request.match_info["gid"])
        hub = await vm.create_hub(g)
        print(f"Join to Create: made the hub channel in {g.name}.")
        return web.json_response({**vm.info(g), "created": hub.name})

    import premium as prem

    def prem_payload(g):
        c = prem.conf()
        is_home = str(c["home"] or "") == str(g.id)
        home = prem.home_guild()
        import help_menu
        cmds, seen = [], set()
        for _, title, _, rows in help_menu.categories():
            for usage, what in rows:
                for n in help_menu._usage_names(usage):
                    cmd = bot.get_command(n)
                    if cmd and cmd.name not in seen and cmd.name not in ("premium", "help"):
                        seen.add(cmd.name)
                        cmds.append({"name": cmd.name, "cat": title})
        for cmd in help_menu.unlisted_commands():
            if cmd.name not in seen and cmd.name not in ("premium", "help"):
                seen.add(cmd.name)
                cmds.append({"name": cmd.name, "cat": "other"})
        subs = []
        role = prem.premium_role()
        if is_home and role:
            ids = {mm.id for mm in role.members} | {int(u) for u in c["subs"]}
            for uid in ids:
                mem = g.get_member(uid)
                until = prem.until_of(uid)
                subs.append({"id": str(uid), "name": str(mem) if mem else f"left the server ({uid})",
                             "until": int(until) if until else None, "servers": len(prem.servers_of(uid)),
                             "has_role": bool(mem and role in mem.roles)})
            subs.sort(key=lambda x: x["until"] or 10**12)
        import shop as _shop
        selling = [it["name"] for it in _shop.cfg(g.id).get("items", []) if c["role"] and str(it.get("role") or "") == str(c["role"])]
        return {"is_home": is_home, "home_name": home.name if home and not is_home else "",
                "role": str(c["role"]) if is_home and c["role"] else "", "days": c["days"], "remind_days": c["remind_days"],
                "max_servers": c["max_servers"], "renew_channel": str(c["renew_channel"]) if is_home and c["renew_channel"] else "",
                "locked": c["locked"], "features": c["features"], "feature_names": prem.FEATURES, "commands": cmds,
                "subscribers": subs, "selling": selling if is_home else [], "links": len(c["links"])}

    @routes.get("/api/guilds/{gid}/premium")
    async def prem_get(request):
        return web.json_response(prem_payload(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/premium")
    async def prem_put(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        c = prem.conf()
        if "is_home" in b:
            if b["is_home"]:
                if c["home"] and str(c["home"]) != str(g.id) and prem.home_guild():
                    raise ApiError(400, f"Premium is already sold from {prem.home_guild().name}. Turn it off there first.")
                if str(c["home"] or "") != str(g.id):
                    c["role"] = c["renew_channel"] = None
                c["home"] = g.id
            elif str(c["home"] or "") == str(g.id):
                c["home"] = c["role"] = c["renew_channel"] = None
        is_home = str(c["home"] or "") == str(g.id)
        if is_home and "role" in b:
            if b["role"] in (None, ""):
                c["role"] = None
            else:
                r = g.get_role(to_id(b["role"]))
                if r is None or r.is_default() or r.managed:
                    raise ApiError(400, "Pick a normal role for premium.")
                if r >= g.me.top_role:
                    raise ApiError(400, f"The bot's role has to be above @{r.name} to give it out. Move it up in Server Settings → Roles.")
                c["role"] = r.id
        if is_home and "renew_channel" in b:
            ch = g.get_channel(to_id(b["renew_channel"])) if b["renew_channel"] else None
            c["renew_channel"] = ch.id if isinstance(ch, discord.TextChannel) else None
        if "days" in b:
            c["days"] = int_in(b, "days", 1, 365, "Days per purchase")
        if "remind_days" in b:
            c["remind_days"] = int_in(b, "remind_days", 0, 30, "Reminder")
        if "max_servers" in b:
            c["max_servers"] = int_in(b, "max_servers", 1, 50, "Servers per buyer")
        if "locked" in b and isinstance(b["locked"], list):
            c["locked"] = [str(x) for x in b["locked"] if bot.get_command(str(x)) and str(x) not in ("premium", "help")][:200]
        if "features" in b and isinstance(b["features"], dict):
            c["features"] = {k: bool(b["features"].get(k, c["features"].get(k))) for k in prem.FEATURES}
        store.save()
        return web.json_response(prem_payload(g))

    @routes.post("/api/guilds/{gid}/premium/{uid}/extend")
    async def prem_extend(request):
        g = ctrl.guild(request.match_info["gid"])
        if not prem.configured():
            raise ApiError(400, "Pick the premium role first.")
        b = await body_of(request)
        days = int_in(b, "days", 1, 3650, "Days")
        await prem.extend(to_id(request.match_info["uid"]), days, "Given from the kitty app")
        return web.json_response(prem_payload(g))

    @routes.post("/api/guilds/{gid}/premium/{uid}/remove")
    async def prem_remove(request):
        g = ctrl.guild(request.match_info["gid"])
        await prem.end(to_id(request.match_info["uid"]), "Removed from the kitty app")
        return web.json_response(prem_payload(g))

    import indiefeed as ind

    @routes.get("/api/guilds/{gid}/indie")
    async def indie_get(request):
        return web.json_response(ind.info(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/indie")
    async def indie_put(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        c = ind.cfg(g.id)
        new = {}
        if "channel" in b:
            if b["channel"] in (None, ""):
                new["channel"] = None
            else:
                ch = g.get_channel(to_id(b["channel"]))
                if not isinstance(ch, discord.TextChannel):
                    raise ApiError(400, "Pick a text channel.")
                new["channel"] = ch.id
        if "time" in b:
            try:
                new["time"] = ind.parse_time(b["time"])
            except ValueError as e:
                raise ApiError(400, str(e))
        if "sources" in b and isinstance(b["sources"], dict):
            new["sources"] = {k: bool(b["sources"].get(k, c["sources"].get(k))) for k in ind.SOURCES}
        if "subreddits" in b:
            raw = b["subreddits"] if isinstance(b["subreddits"], list) else re.split(r"[,\s]+", str(b["subreddits"]))
            subs, bad = [], []
            for x in raw:
                if not str(x).strip():
                    continue
                cs = ind.clean_sub(x)
                (subs if cs else bad).append(cs or str(x).strip())
            if bad:
                raise ApiError(400, f"Not a subreddit name: {', '.join(bad[:3])}")
            new["subreddits"] = list(dict.fromkeys(subs))[:20]
        for key in ("include", "exclude"):
            if key in b:
                raw = b[key] if isinstance(b[key], list) else str(b[key]).split(",")
                new[key] = list(dict.fromkeys(w.strip().lower()[:40] for w in raw if str(w).strip()))[:60]
        if "min_upvotes" in b:
            new["min_upvotes"] = int_in(b, "min_upvotes", 0, 100000, "Min upvotes")
        if "per_source" in b:
            new["per_source"] = int_in(b, "per_source", 1, 8, "Games per site")
        if "roblox_only" in b:
            new["roblox_only"] = bool(b["roblox_only"])
        if "use_ai" in b:
            new["use_ai"] = bool(b["use_ai"])
        if "min_fit" in b:
            new["min_fit"] = int_in(b, "min_fit", 0, 10, "Min Roblox fit")
        if "enabled" in b:
            new["enabled"] = bool(b["enabled"])
        if new.get("enabled", c["enabled"]) and not new.get("channel", c["channel"]):
            raise ApiError(400, "Pick the channel the digest goes in first.")
        if "time" in new and new["time"] != c["time"]:
            from datetime import datetime as _dt
            if _dt.now().strftime("%H:%M") >= new["time"]:
                new["last_post"] = _dt.now().strftime("%Y-%m-%d")
            else:
                new["last_post"] = ""
        c.update(new)
        store.save()
        return web.json_response(ind.info(g))

    @routes.post("/api/guilds/{gid}/indie/fetch")
    async def indie_fetch(request):
        g = ctrl.guild(request.match_info["gid"])
        await ind.fetch_all(force=True)
        return web.json_response(ind.info(g))

    @routes.post("/api/guilds/{gid}/indie/post")
    async def indie_post(request):
        g = ctrl.guild(request.match_info["gid"])
        msg, text = await ind.post_digest(g)
        if msg is None:
            raise ApiError(400, text[:1].upper() + text[1:])
        print(f"Indie digest ({g.name}): {text}")
        return web.json_response({**ind.info(g), "result": text[:1].upper() + text[1:]})

    def digest_mod():
        try:
            import digest as digestmod
        except ImportError:
            raise ApiError(400, "The market digest isn't installed yet, install the digest update first.")
        if digestmod.m is None:
            raise ApiError(400, "The market digest isn't loaded yet, restart the bot.")
        return digestmod

    def digest_json(g):
        dm = digest_mod()
        c = dm.cfg(g.id)
        return {"enabled": bool(c.get("enabled")),
                "channel": str(c.get("channel_id")) if c.get("channel_id") else "",
                "interval_hours": int(c.get("interval_hours") or 24),
                "markets": (c.get("markets") or "both").lower(),
                "last_posted": int(c.get("last_posted") or 0)}

    @routes.get("/api/guilds/{gid}/digest")
    async def digest_get(request):
        return web.json_response(digest_json(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/digest")
    async def digest_put(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        dm = digest_mod()
        c = dm.cfg(g.id)
        if "enabled" in b:
            c["enabled"] = bool(b["enabled"])
        if "channel" in b:
            if b["channel"] in (None, ""):
                c["channel_id"] = 0
            else:
                ch = g.get_channel(to_id(b["channel"]))
                if not isinstance(ch, discord.TextChannel):
                    raise ApiError(400, "Pick a text channel.")
                c["channel_id"] = ch.id
        if "interval_hours" in b:
            c["interval_hours"] = int_in(b, "interval_hours", 1, 168, "Hours between digests")
        if "markets" in b:
            choice = str(b["markets"] or "").lower()
            if choice not in ("crypto", "memecoins", "both"):
                raise ApiError(400, "Pick crypto, memecoins or both.")
            c["markets"] = choice
        store.save()
        return web.json_response(digest_json(g))

    @routes.post("/api/guilds/{gid}/digest/post")
    async def digest_post(request):
        g = ctrl.guild(request.match_info["gid"])
        dm = digest_mod()
        c = dm.cfg(g.id)
        data = await dm.build_digest(c.get("markets") or "both")
        if not data.get("ok"):
            raise ApiError(400, "Couldn't pull market data right now, try again in a bit.")
        view = dm.render_digest(data)
        sent = False
        cid = int(c.get("channel_id") or 0)
        if cid:
            ch = g.get_channel(cid)
            if isinstance(ch, discord.TextChannel):
                await ch.send(view=view)
                sent = True
        if not sent:
            if not g.owner_id:
                raise ApiError(400, "Couldn't post the digest anywhere, pick a channel first.")
            sent = await dm._dm_owner(g.owner_id, view)
        if not sent:
            raise ApiError(400, "Couldn't post the digest, the owner has DMs closed and no channel is set.")
        c["last_posted"] = time.time()
        store.save()
        return web.json_response({**digest_json(g), "result": "Digest posted."})

    def socute_mod():
        try:
            import socute as socutemod
        except ImportError:
            raise ApiError(400, "The #socute poster isn't installed yet, pull the latest update first.")
        if socutemod.m is None:
            raise ApiError(400, "The #socute poster isn't loaded yet, restart the bot.")
        return socutemod

    def socute_json(g):
        sm = socute_mod()
        c = sm.cfg(g.id)
        return {"enabled": bool(c.get("enabled")),
                "channel": str(c.get("channel_id")) if c.get("channel_id") else "",
                "ping_role": str(c.get("ping_role_id")) if c.get("ping_role_id") else "",
                "category": (c.get("category") or "all").lower(),
                "last_checked": int(c.get("last_checked") or 0),
                "last_posted": int(c.get("last_posted") or 0)}

    @routes.get("/api/guilds/{gid}/socute")
    async def socute_get(request):
        return web.json_response(socute_json(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/socute")
    async def socute_put(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        sm = socute_mod()
        c = sm.cfg(g.id)
        updates = {}
        if "enabled" in b:
            updates["enabled"] = bool(b["enabled"])
        if "channel" in b:
            if b["channel"] in (None, ""):
                updates["channel_id"] = 0
            else:
                ch = g.get_channel(to_id(b["channel"]))
                if sm.channel_problem(ch):
                    raise ApiError(400, "Pick a text channel kitty can post in.")
                updates["channel_id"] = ch.id
        if "ping_role" in b:
            if b["ping_role"] in (None, ""):
                updates["ping_role_id"] = 0
            else:
                role = g.get_role(to_id(b["ping_role"]))
                if role is None or role.id == g.id:
                    raise ApiError(400, "Pick a role.")
                updates["ping_role_id"] = role.id
        if "category" in b:
            choice = sm.normalize_category(b["category"])
            if not choice:
                raise ApiError(400, "Pick all, hairs, accessories or hairs + accessories.")
            updates["category"] = choice
        c.update(updates)
        store.save()
        return web.json_response(socute_json(g))

    @routes.post("/api/guilds/{gid}/socute/check")
    async def socute_check(request):
        g = ctrl.guild(request.match_info["gid"])
        sm = socute_mod()
        result = await sm.check_guild(g.id)
        if not result.get("ok"):
            errors = {"off": "Turn it on first.", "no channel": "Pick a channel first.",
                      "bad channel": "Couldn't post in that channel, pick a text channel kitty can post in.",
                      "send failed": "Couldn't post in that channel, check kitty's permissions there.",
                      "fetch failed": "Couldn't pull #socute right now, try again in a bit."}
            message = errors.get(result.get("error"), "Check failed.")
            if result.get("error") == "send failed" and result.get("posted"):
                message = f"Posted {result['posted']}, then {message[0].lower()}{message[1:]}"
            raise ApiError(400, message)
        if result.get("seeded"):
            text = "Ready, only new UGC from now on will post."
        elif result.get("posted"):
            text = f"Posted {result['posted']} new item{'s' if result['posted'] != 1 else ''}."
        else:
            text = "Nothing new."
        return web.json_response({**socute_json(g), "result": text})

    @routes.get("/api/guilds/{gid}/exchanges")
    async def exchanges_get(request):
        ctrl.guild(request.match_info["gid"])
        dm = digest_mod()
        try:
            entries, ok = await dm.top_exchanges(10)
        except Exception:
            entries, ok = [], False
        if not ok or not entries:
            raise ApiError(400, "Couldn't pull exchange data right now, try again in a bit.")
        return web.json_response({"exchanges": [{"name": e["name"], "trust": e.get("trust"),
                                                "maker": e.get("maker"), "taker": e.get("taker"),
                                                "url": e.get("url") or "", "note": e.get("note") or "",
                                                "pinned": bool(e.get("pinned"))} for e in entries]})

    @routes.get("/api/guilds/{gid}/digest/preview")
    async def digest_preview(request):
        dm = digest_mod()
        data = await dm.build_digest("both")
        if not data.get("ok"):
            raise ApiError(400, "Couldn't pull market data right now, try again in a bit.")

        def ent(e):
            return {"symbol": e.get("symbol") or "",
                    "price": dm.fmt_price(float(e.get("price") or 0)),
                    "change": dm.fmt_change(float(e.get("change") or 0)),
                    "url": e.get("url") or ""}

        best = data.get("best") or {}
        return web.json_response({
            "best": ({**ent(best), "value": f"${dm.best_value(float(best.get('change') or 0)):,.2f}"}
                     if best else None),
            "crypto": [ent(e) for e in data.get("crypto") or []],
            "memes": [ent(e) for e in data.get("memes") or []]})

    @routes.post("/api/guilds/{gid}/exchanges/post")
    async def exchanges_post(request):
        g = ctrl.guild(request.match_info["gid"])
        dm = digest_mod()
        c = dm.cfg(g.id)
        try:
            entries, ok = await dm.top_exchanges(10)
        except Exception:
            entries, ok = [], False
        if not ok or not entries:
            raise ApiError(400, "Couldn't pull exchange data right now, try again in a bit.")
        lines = ["lowest fees first, only high trust exchanges:"]
        for i, e in enumerate(entries, 1):
            lines.append(dm.exchange_line(i, e))
        lines.append("-# base tier spot fees")
        view = ui.panel("lowest fee exchanges", "\n".join(lines), accent=style.ACCENT)
        sent = False
        cid = int(c.get("channel_id") or 0)
        if cid:
            ch = g.get_channel(cid)
            if isinstance(ch, discord.TextChannel):
                await ch.send(view=view)
                sent = True
        if not sent:
            if not g.owner_id:
                raise ApiError(400, "Couldn't post the exchanges anywhere, pick a channel first.")
            sent = await dm._dm_owner(g.owner_id, view)
        if not sent:
            raise ApiError(400, "Couldn't post the exchanges, the owner has DMs closed and no channel is set.")
        return web.json_response({"result": "Exchanges posted."})

    def nf_json(n):
        st = n.get("state", {})
        return {
            "id": n["id"], "platform": n["platform"], "account": n["account"], "channel": str(n["channel"]),
            "message": n["message"], "feed": n.get("feed", ""), "enabled": n.get("enabled", True),
            "live": st.get("live"), "last_check": st.get("last_check"), "last_post": st.get("last_post"),
            "error": st.get("error"),
        }

    def nf_find(nid):
        n = next((x for x in nf.notifiers(store) if x["id"] == nid), None)
        if n is None:
            raise ApiError(404, "That notifier doesn't exist any more.")
        return n

    def nf_fields(body, n, guild):
        platform = n["platform"]
        if "account" in body:
            try:
                account = nf.clean_account(platform, body["account"])
            except nf.NotifierError as e:
                raise ApiError(400, str(e))
            if account != n.get("account"):
                n["account"] = account
                n["state"] = {}
        if body.get("channel_id") not in (None, ""):
            ch = ctrl.text_channel(body["channel_id"])
            if ch.guild.id != guild.id:
                raise ApiError(400, "That channel isn't in this server.")
            n["channel"] = ch.id
        if "message" in body:
            msg = str(body["message"]).strip()
            if len(msg) > 1500:
                raise ApiError(400, "The message can be at most 1500 characters.")
            n["message"] = msg or nf.DEFAULT_MESSAGES[platform]
        if "feed" in body:
            feed = str(body["feed"] or "").strip()
            if feed and not feed.startswith(("http://", "https://")):
                raise ApiError(400, "The feed link must start with https://")
            if feed != n.get("feed", ""):
                n["feed"] = feed
                n["state"] = {}
        if "enabled" in body:
            n["enabled"] = bool(body["enabled"])

    @routes.get("/api/guilds/{gid}/notifiers")
    async def nf_list(request):
        g = ctrl.guild(request.match_info["gid"])
        st = nf.settings(store)
        return web.json_response({
            "items": [nf_json(n) for n in nf.notifiers(store) if n["guild"] == g.id],
            "settings": {"twitch_client_id": st["twitch_client_id"], "twitch_secret_saved": bool(st["twitch_client_secret"]),
                         "rsshub": st["rsshub"]},
        })

    @routes.post("/api/guilds/{gid}/notifiers")
    async def nf_create(request):
        g = ctrl.guild(request.match_info["gid"])
        body = await body_of(request)
        platform = body.get("platform")
        if platform not in ("twitch", "tiktok"):
            raise ApiError(400, "Unknown platform.")
        n = nf.new_notifier(platform, "", g.id, 0)
        nf_fields(body, n, g)
        if not n["account"]:
            raise ApiError(400, "Fill in the account name.")
        if not n["channel"]:
            raise ApiError(400, "Pick a channel to post in.")
        nf.notifiers(store).append(n)
        store.save()
        print(f"Notifier added: {platform} {n['account']} -> #{g.get_channel(n['channel'])} ({g.name})")
        return web.json_response(nf_json(n))

    @routes.put("/api/notifiers/{nid}")
    async def nf_update(request):
        n = nf_find(request.match_info["nid"])
        nf_fields(await body_of(request), n, ctrl.guild(str(n["guild"])))
        store.save()
        return web.json_response(nf_json(n))

    @routes.post("/api/notifiers/{nid}/delete")
    async def nf_delete(request):
        n = nf_find(request.match_info["nid"])
        nf.notifiers(store).remove(n)
        store.save()
        return ok()

    async def nf_preview(n):
        async with nf.session() as s:
            try:
                if n["platform"] == "twitch":
                    return await nf.twitch_status(s, store, n["account"])
                posts = await nf.tiktok_posts(s, store, n)
                return {"posts": posts[:5]}
            except nf.NotifierError as e:
                raise ApiError(400, str(e))

    @routes.post("/api/notifiers/{nid}/check")
    async def nf_check(request):
        n = nf_find(request.match_info["nid"])
        return web.json_response(await nf_preview(n))

    @routes.post("/api/notifiers/{nid}/test")
    async def nf_test(request):
        n = nf_find(request.match_info["nid"])
        ctrl.require_online()
        if n["platform"] == "twitch":
            try:
                info = await nf_preview(n)
            except ApiError:
                info = {}
            if not info.get("live"):
                info = {"name": n["account"], "title": "Example stream title (test)", "game": "Just Chatting",
                        "thumb": f"https://static-cdn.jtvnw.net/previews-ttv/live_user_{n['account']}-1280x720.jpg"}
        else:
            try:
                posts = (await nf_preview(n)).get("posts") or []
            except ApiError:
                posts = []
            info = posts[0] if posts else {"link": f"https://www.tiktok.com/@{n['account']}", "title": "Example video (test)", "thumb": ""}
        try:
            await nf.post(bot, n, info, test=True)
        except nf.NotifierError as e:
            raise ApiError(400, str(e))
        return ok()

    @routes.put("/api/notifier-settings")
    async def nf_settings(request):
        body = await body_of(request)
        st = nf.settings(store)
        if body.get("twitch_client_id") and body.get("twitch_client_secret"):
            async with nf.session() as sess:
                try:
                    await nf._helix_token(sess, str(body["twitch_client_id"]).strip(), str(body["twitch_client_secret"]).strip())
                except nf.NotifierError as e:
                    raise ApiError(400, str(e))
        if "twitch_client_id" in body:
            st["twitch_client_id"] = str(body["twitch_client_id"] or "").strip()
        if body.get("twitch_client_secret"):
            st["twitch_client_secret"] = str(body["twitch_client_secret"]).strip()
        if body.get("clear_twitch"):
            st["twitch_client_id"] = st["twitch_client_secret"] = ""
        if "rsshub" in body:
            url = str(body["rsshub"] or "").strip().rstrip("/") or "https://rsshub.app"
            if not url.startswith(("http://", "https://")):
                raise ApiError(400, "The RSSHub address must start with https://")
            st["rsshub"] = url
        store.save()
        return ok()

    def ai_payload():
        cfg = ai.config(store)
        key = ai.read_key(mod.BASE_DIR)
        usage = store.data.get("ai_usage", {})
        week = sorted(usage.items())[-7:]
        out = dict(cfg)
        out["channels"] = [str(c) for c in cfg["channels"]]
        out.update(
            has_key=bool(key),
            key_hint=("…" + key[-4:]) if key else None,
            last_error=ai.status["last_error"],
            today=ai.usage_today(store),
            week=[{"day": d, **u} for d, u in week],
            recent=list(ai.status["recent"]),
        )
        if ctrl.online:
            out["servers"] = [
                {"id": str(g.id), "name": g.name,
                 "channels": [{"id": str(c.id), "name": c.name} for c in sorted(g.text_channels, key=lambda c: c.position)]}
                for g in sorted(bot.guilds, key=lambda g: g.name.lower())
            ]
        return out

    @routes.get("/api/ai")
    async def ai_get(request):
        return web.json_response(ai_payload())

    @routes.put("/api/ai")
    async def ai_put(request):
        body = await body_of(request)
        cfg = ai.config(store)
        new = dict(cfg)
        for flag in ("enabled", "on_mention", "in_dms", "match_style", "vision"):
            if flag in body:
                new[flag] = bool(body[flag])
        if "persona" in body:
            persona = str(body["persona"]).strip()
            if len(persona) > 20000:
                raise ApiError(400, "The personality can be at most 20,000 characters.")
            new["persona"] = persona or ai.DEFAULTS["persona"]
        if "model" in body:
            new["model"] = str(body["model"]).strip()
        if "cooldown" in body:
            new["cooldown"] = int_in(body, "cooldown", 0, 3600, "Cooldown")
        if "max_tokens" in body:
            new["max_tokens"] = int_in(body, "max_tokens", 50, 4000, "Reply length")
        if "memory" in body:
            new["memory"] = int_in(body, "memory", 1, 50, "Memory")
        if "daily_limit" in body:
            new["daily_limit"] = 0 if body["daily_limit"] in (None, "", 0) else int_in(body, "daily_limit", 1, 100000, "Daily limit")
        if "channels" in body:
            new["channels"] = [to_id(c) for c in body["channels"]]
        if new["enabled"] and not ai.read_key(mod.BASE_DIR):
            raise ApiError(400, "Add your Anthropic API key first.")
        if new["enabled"] and not new["model"]:
            raise ApiError(400, "Pick a model first.")
        cfg.update(new)
        store.save()
        return web.json_response(ai_payload())

    def rbx_payload():
        import roblox_cloud
        c = roblox_cloud.cfg()
        k = roblox_cloud.read_key()
        return {"has_key": bool(k), "key_hint": (k[:4] + "…" + k[-4:]) if len(k) > 12 else "",
                "place_id": str(c["place_id"]), "game_name": c.get("game_name", ""), "show_playtime": c.get("show_playtime", True)}

    @routes.get("/api/roblox-cloud")
    async def rbx_get(request):
        return web.json_response(rbx_payload())

    @routes.put("/api/roblox-cloud")
    async def rbx_put(request):
        import roblox_cloud
        b = await body_of(request)
        c = roblox_cloud.cfg()
        if "place_id" in b:
            pid = re.sub(r"\D", "", str(b["place_id"]))
            if not pid:
                raise ApiError(400, "The place ID is the number in your game's link.")
            c["place_id"] = int(pid)
            roblox_cloud._cache.clear()
        if "game_name" in b:
            c["game_name"] = str(b["game_name"] or "").strip().lower()[:24]
        if "show_playtime" in b:
            c["show_playtime"] = bool(b["show_playtime"])
        key = str(b.get("key") or "").strip().strip('"')
        if key:
            if " " in key or len(key) < 20:
                raise ApiError(400, "That doesn't look like a Roblox Open Cloud API key.")
            roblox_cloud.key_file().write_text(key + "\n", encoding="utf-8")
            print("Roblox Open Cloud key saved.")
        store.save()
        res = rbx_payload()
        if roblox_cloud.read_key():
            res["test"] = await roblox_cloud.test()
        return web.json_response(res)

    @routes.post("/api/roblox-cloud/key/remove")
    async def rbx_key_remove(request):
        import roblox_cloud
        f = roblox_cloud.key_file()
        if f.exists():
            f.unlink()
        return web.json_response(rbx_payload())

    @routes.post("/api/ai/key")
    async def ai_key(request):
        key = str((await body_of(request)).get("key", "")).strip().strip('"')
        if not key.startswith("sk-ant-") or " " in key:
            raise ApiError(400, "That doesn't look like an Anthropic API key (they start with sk-ant-).")
        try:
            models = await ai.list_models(key)
        except ai.AIError as e:
            raise ApiError(400, str(e))
        ai.key_file(mod.BASE_DIR).write_text(key + "\n", encoding="utf-8")
        cfg = ai.config(store)
        if not cfg["model"] or cfg["model"] not in {m["id"] for m in models}:
            cfg["model"] = ai.pick_default_model(models)
            store.save()
        ai.status["last_error"] = None
        print("Anthropic API key saved.")
        return web.json_response({**ai_payload(), "models": models})

    @routes.post("/api/ai/key/remove")
    async def ai_key_remove(request):
        f = ai.key_file(mod.BASE_DIR)
        if f.exists():
            f.unlink()
        ai.config(store)["enabled"] = False
        store.save()
        return web.json_response(ai_payload())

    @routes.get("/api/ai/models")
    async def ai_models(request):
        key = ai.read_key(mod.BASE_DIR)
        if not key:
            raise ApiError(400, "Add your Anthropic API key first.")
        try:
            return web.json_response(await ai.list_models(key))
        except ai.AIError as e:
            raise ApiError(400, str(e))

    @routes.get("/api/ai/styles")
    async def ai_styles(request):
        return web.json_response(ai.list_styles(mod.BASE_DIR))

    @routes.post("/api/ai/styles/forget")
    async def ai_styles_forget(request):
        uid = (await body_of(request)).get("user_id")
        ai.forget_style(mod.BASE_DIR, None if uid in (None, "", "all") else to_id(uid))
        return web.json_response(ai.list_styles(mod.BASE_DIR))

    @routes.post("/api/ai/test")
    async def ai_test(request):
        text = str((await body_of(request)).get("text", "")).strip()
        if not text:
            raise ApiError(400, "Type a message to try.")
        name = bot.user.display_name if ctrl.online else "the bot"
        try:
            return web.json_response(await ai.try_it(store, mod.BASE_DIR, name, text[:2000]))
        except ai.AIError as e:
            raise ApiError(400, str(e))

    @routes.get("/api/profile")
    async def get_profile(request):
        ctrl.require_online()
        app_info = await bot.application_info()
        user = bot.user
        return web.json_response({
            "username": user.name,
            "avatar": user.display_avatar.url,
            "has_avatar": user.avatar is not None,
            "banner": user.banner.url if user.banner else None,
            "description": app_info.description or "",
        })

    @routes.put("/api/profile")
    async def set_profile(request):
        ctrl.require_online()
        body = await body_of(request)
        changes = {}
        if "username" in body:
            name = str(body["username"]).strip()
            if not 2 <= len(name) <= 32:
                raise ApiError(400, "The name must be 2-32 characters.")
            if name != bot.user.name:
                changes["username"] = name
        for field in ("avatar", "banner"):
            if field in body:
                label = "profile picture" if field == "avatar" else "banner"
                changes[field] = None if body[field] is None else decode_image(body[field], label)
        if changes:
            await bot.user.edit(**changes)
            print("Profile updated: " + ", ".join(changes))
        if "description" in body:
            description = str(body["description"]).strip()
            if len(description) > 400:
                raise ApiError(400, "The About Me can be at most 400 characters.")
            app_info = await bot.application_info()
            await app_info.edit(description=description or None)
            print("About Me updated.")
        return ok()

    @routes.get("/api/guilds")
    async def guilds(request):
        ctrl.require_online()
        return web.json_response([
            {
                "id": str(g.id),
                "name": g.name,
                "icon": g.icon.url if g.icon else None,
                "members": g.member_count,
            }
            for g in sorted(bot.guilds, key=lambda g: g.name.lower())
        ])

    @routes.post("/api/guilds/{gid}/leave")
    async def guild_leave(request):
        g = ctrl.guild(request.match_info["gid"])
        await g.leave()
        return ok()

    @routes.get("/api/guilds/{gid}")
    async def guild_detail(request):
        g = ctrl.guild(request.match_info["gid"])
        me = g.me

        def sort_key(c):
            return (c.category.position if c.category else -1, c.position)

        channels = []
        for c in sorted(g.text_channels, key=sort_key):
            perms = c.permissions_for(me)
            channels.append({
                "id": str(c.id),
                "name": c.name,
                "category": c.category.name if c.category else None,
                "can_view": perms.view_channel,
                "can_send": perms.send_messages,
            })
        roles = [
            {"id": str(r.id), "name": r.name, "color": str(r.color)}
            for r in reversed(g.roles)
            if not r.is_default() and not r.managed
        ]
        cfg = store.guild(g.id)
        spam = dict(cfg["antispam"])
        spam["ignored_channels"] = [str(c) for c in spam["ignored_channels"]]
        spam["exempt_roles"] = [str(r) for r in spam["exempt_roles"]]

        tempbans = []
        for t in store.data["tempbans"]:
            if t["guild"] != g.id:
                continue
            user = bot.get_user(t["user"])
            if user is None:
                try:
                    user = await bot.fetch_user(t["user"])
                except discord.HTTPException:
                    user = None
            tempbans.append({"user_id": str(t["user"]), "name": str(user) if user else None, "unban_at": t["unban_at"]})

        p = me.guild_permissions
        needed = {
            "ban_members": "Ban Members",
            "kick_members": "Kick Members",
            "moderate_members": "Timeout Members",
            "manage_channels": "Manage Channels",
            "manage_messages": "Manage Messages",
        }
        missing = [] if p.administrator else [label for attr, label in needed.items() if not getattr(p, attr)]

        return web.json_response({
            "id": str(g.id),
            "name": g.name,
            "icon": g.icon.url if g.icon else None,
            "members": g.member_count,
            "bot_role": me.top_role.name,
            "missing_perms": missing,
            "channels": channels,
            "roles": roles,
            "antispam": spam,
            "banned_words": cfg["banned_words"],
            "tempbans": tempbans,
            "verify_tab_color": verify.cfg(g.id).get("tab_color") or "",
        })

    async def member_or_user(g: discord.Guild, raw_id):
        user_id = to_id(raw_id)
        member = g.get_member(user_id)
        if member is None:
            try:
                member = await g.fetch_member(user_id)
            except discord.HTTPException:
                member = None
        if member is not None:
            return member
        try:
            return await bot.fetch_user(user_id)
        except discord.NotFound:
            raise ApiError(404, "Couldn't find that user.")

    def action_problem(g: discord.Guild, target):
        if target.id == bot.user.id:
            return "The bot can't do that to itself."
        if target.id == g.owner_id:
            return "Nobody can do that to the server owner."
        if isinstance(target, discord.Member) and not mod.bot_outranks(target):
            return f"{target.display_name}'s top role is equal to or higher than the bot's. Move the bot's role higher in Server Settings > Roles."
        return None

    @routes.get("/api/guilds/{gid}/members/{uid}")
    async def member_info(request):
        g = ctrl.guild(request.match_info["gid"])
        target = await member_or_user(g, request.match_info["uid"])
        is_member = isinstance(target, discord.Member)
        until = target.timed_out_until if is_member else None
        timed_out = bool(until and until.timestamp() > time.time())
        return web.json_response({
            "id": str(target.id),
            "name": target.display_name,
            "username": target.name,
            "avatar": target.display_avatar.url,
            "bot": target.bot,
            "in_server": is_member,
            "top_role": target.top_role.name if is_member and not target.top_role.is_default() else None,
            "timed_out_until": until.timestamp() if timed_out else None,
            "warnings": len(mod.modtools.warnings_of(g.id, target.id)),
            "jailed": str(target.id) in mod.modtools.cfg(g.id)["jailed"],
            "jail_ready": bool(mod.modtools.cfg(g.id)["jail"]["role"]),
            "verify_on": bool(verify.cfg(g.id)["enabled"] and verify.cfg(g.id)["role"]),
            "verified": is_member and verify.is_verified(target),
            "problem": action_problem(g, target),
        })

    @routes.post("/api/guilds/{gid}/members/{uid}/action")
    async def member_action(request):
        g = ctrl.guild(request.match_info["gid"])
        target = await member_or_user(g, request.match_info["uid"])
        body = await body_of(request)
        action = body.get("action")
        reason = str(body.get("reason") or "").strip()[:400] or "No reason provided"
        audit = f"kitty panel: {reason}"
        is_member = isinstance(target, discord.Member)

        if action == "purge":
            channel = ctrl.text_channel(body.get("channel_id"))
            if channel.guild.id != g.id:
                raise ApiError(400, "That channel isn't in this server.")
            limit = body.get("messages")
            limit = int_in(body, "messages", 1, 100000, "Messages") if limit not in (None, "") else None
            deleted = await channel.purge(limit=limit, check=lambda m: m.author.id == target.id, reason=f"kitty panel purge of {target}")
            print(f"Panel: purged {len(deleted)} messages from {target} in #{channel.name} ({g.name}).")
            return ok(message=f"Deleted {len(deleted)} message{'' if len(deleted) == 1 else 's'} from {target.display_name}.")

        problem = action_problem(g, target)
        if problem:
            raise ApiError(400, problem)

        if action in ("verify", "unverify"):
            if not is_member:
                raise ApiError(400, f"{target.display_name} isn't in this server.")
            problem = await (verify.grant(target, by=g.me) if action == "verify" else verify.revoke(target, g.me))
            if problem:
                raise ApiError(400, problem)
            return ok(message=f"{'Verified' if action == 'verify' else 'Unverified'} {target.display_name}.")

        if action in ("warn", "jail", "unjail"):
            if not is_member:
                raise ApiError(400, f"{target.display_name} isn't in this server.")
            if action == "warn":
                count, punished = await mod.modtools.add_warning(g, target, "kitty app", reason)
                msg = f"Warned {target.display_name} ({count} warning{'s' if count != 1 else ''})." + (f" Auto-punish: {punished}." if punished else "")
            elif action == "jail":
                okay, text = await mod.modtools.jail_member(g, target, f"{reason} (kitty app)")
                if not okay:
                    raise ApiError(400, text)
                await mod.try_dm(target, f"🔒 You were jailed in **{g.name}**. Reason: {reason}")
                msg = f"Jailed {target.display_name}."
            else:
                okay, text = await mod.modtools.unjail_member(g, target, "Unjailed from the kitty app")
                if not okay:
                    raise ApiError(400, text)
                msg = f"Unjailed {target.display_name}."
            print(f"Panel: {msg} ({g.name})")
            return ok(message=msg)

        if action == "timeout" or action == "untimeout":
            if not is_member:
                raise ApiError(400, f"{target.display_name} isn't in this server.")
            if action == "untimeout":
                await target.timeout(None, reason=audit)
                msg = f"Removed {target.display_name}'s timeout."
            else:
                minutes = int_in(body, "minutes", 1, 40320, "Minutes")
                await target.timeout(timedelta(minutes=minutes), reason=audit)
                msg = f"Timed out {target.display_name} for {minutes} minute{'' if minutes == 1 else 's'}."
        elif action == "kick":
            if not is_member:
                raise ApiError(400, f"{target.display_name} isn't in this server.")
            await mod.try_dm(target, f"You were kicked from **{g.name}**. Reason: {reason}")
            await g.kick(target, reason=audit)
            msg = f"Kicked {target.display_name}."
        elif action in ("ban", "tempban"):
            hours = None
            if action == "tempban":
                try:
                    hours = mod.parse_hours(str(body.get("hours", "")))
                except Exception:
                    raise ApiError(400, "Hours must be a number between 0 and 8760.")
            if is_member:
                length = f" for {mod.fmt_hours(hours)}" if hours else ""
                await mod.try_dm(target, f"You were banned from **{g.name}**{length}. Reason: {reason}")
            await g.ban(target, reason=audit, delete_message_seconds=0)
            mod.remove_tempban(g.id, target.id)
            if hours:
                unban_at = time.time() + hours * 3600
                store.data["tempbans"].append({"guild": g.id, "user": target.id, "unban_at": unban_at})
                msg = f"Banned {target.display_name} for {mod.fmt_hours(hours)}."
            else:
                msg = f"Banned {target.display_name}."
            store.save()
        else:
            raise ApiError(400, "Unknown action.")
        print(f"Panel: {msg} ({g.name}) Reason: {reason}")
        return ok(message=msg)

    @routes.put("/api/guilds/{gid}/antispam")
    async def set_antispam(request):
        g = ctrl.guild(request.match_info["gid"])
        body = await body_of(request)
        s = store.guild(g.id)["antispam"]
        new = dict(s)
        if "enabled" in body:
            new["enabled"] = bool(body["enabled"])
        if "max_messages" in body:
            new["max_messages"] = int_in(body, "max_messages", 2, 50, "Messages")
        if "seconds" in body:
            new["seconds"] = int_in(body, "seconds", 1, 120, "Seconds")
        if "timeout_minutes" in body:
            new["timeout_minutes"] = int_in(body, "timeout_minutes", 1, 40320, "Timeout minutes")
        if "action" in body:
            if body["action"] not in ("timeout", "kick", "ban"):
                raise ApiError(400, "Action must be timeout, kick or ban.")
            new["action"] = body["action"]
        if "ignored_channels" in body:
            new["ignored_channels"] = [to_id(c) for c in body["ignored_channels"]]
        if "exempt_roles" in body:
            new["exempt_roles"] = [to_id(r) for r in body["exempt_roles"]]
        s.update(new)
        store.save()
        return ok()

    @routes.put("/api/guilds/{gid}/bannedwords")
    async def set_banned_words(request):
        g = ctrl.guild(request.match_info["gid"])
        words = (await body_of(request)).get("words", [])
        if not isinstance(words, list):
            raise ApiError(400, "Bad request.")
        clean = []
        for w in words:
            w = str(w).strip().lower()[:100]
            if w and w not in clean:
                clean.append(w)
        store.guild(g.id)["banned_words"] = clean[:500]
        store.save()
        return ok(words=clean[:500])

    @routes.post("/api/guilds/{gid}/unban")
    async def unban(request):
        g = ctrl.guild(request.match_info["gid"])
        user_id = to_id((await body_of(request)).get("user_id"))
        try:
            await g.unban(discord.Object(id=user_id), reason="Unbanned from the control panel")
        except discord.NotFound:
            pass
        mod.remove_tempban(g.id, user_id)
        store.save()
        return ok()

    @routes.get("/api/channels/{cid}/messages")
    async def messages(request):
        channel = ctrl.text_channel(request.match_info["cid"])
        return web.json_response({"channel": channel.name, "messages": await history(channel)})

    @routes.post("/api/channels/{cid}/messages")
    async def send(request):
        channel = ctrl.text_channel(request.match_info["cid"])
        content, view, files = build_message(await body_of(request))
        await deliver(channel, content, view, files)
        return ok()

    async def delete_own(channel, mid):
        try:
            msg = await channel.fetch_message(int(mid))
        except (ValueError, TypeError):
            raise ApiError(400, "That isn't a message ID.")
        except discord.NotFound:
            return ok(gone=True)
        if msg.author.id != bot.user.id:
            raise ApiError(400, "The bot can only delete its own messages from here.")
        try:
            await msg.delete()
        except discord.NotFound:
            pass
        return ok()

    @routes.delete("/api/channels/{cid}/messages/{mid}")
    async def message_delete(request):
        channel = ctrl.text_channel(request.match_info["cid"])
        return await delete_own(channel, request.match_info["mid"])

    async def deliver(target, content, view, files):
        kwargs = {"content": content or None}
        if view is not None:
            kwargs["view"] = view
        if files:
            kwargs["files"] = files
        try:
            await target.send(**kwargs)
        except discord.HTTPException as e:
            if getattr(e, "status", None) == 413:
                raise ApiError(413, "That's too big for Discord. Files can be up to 10 MB (more in boosted servers).")
            raise

    def build_message(body: dict):
        content = str(body.get("content", "")).strip()
        files = []
        total = 0
        raw_files = body.get("files") or []
        if not isinstance(raw_files, list) or len(raw_files) > 10:
            raise ApiError(400, "You can attach up to 10 files.")
        for f in raw_files:
            match = re.fullmatch(r"data:([\w/.+-]*);base64,(.*)", str(f.get("data", "")), re.S)
            if not match:
                raise ApiError(400, "Couldn't read one of the attached files.")
            data = base64.b64decode(match.group(2))
            total += len(data)
            name = re.sub(r"[^\w.-]", "_", str(f.get("name") or "file"))[:100] or "file"
            files.append(discord.File(io.BytesIO(data), filename=name))
        if total > 25 * 1024 * 1024:
            raise ApiError(400, "Attachments can be at most 25 MB in total.")
        embed_data = body.get("embed")
        view = None
        if isinstance(embed_data, dict):
            title = str(embed_data.get("title", "")).strip()[:256] or None
            color = str(embed_data.get("color", "")).lstrip("#")
            try:
                color_value = int(color, 16) if color else mod.COLOR
            except ValueError:
                raise ApiError(400, "Embed color must be a hex code like #5865F2.")
            if not title and not content and not files:
                raise ApiError(400, "Write something first.")
            parts = []
            if title:
                parts.append(discord.ui.TextDisplay("### " + title))
            if content:
                if parts:
                    parts.append(discord.ui.Separator(spacing=discord.SeparatorSpacing.small))
                parts.append(discord.ui.TextDisplay(content[:4000]))
            image = next((f for f in files if f.filename.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp"))), None)
            if image:
                parts.append(discord.ui.MediaGallery(discord.MediaGalleryItem(f"attachment://{image.filename}")))
            if not parts:
                parts.append(discord.ui.TextDisplay("\u200b"))
            view = discord.ui.LayoutView(timeout=None)
            view.add_item(discord.ui.Container(*parts, accent_colour=color_value))
            content = ""
        if not content and view is None and not files:
            raise ApiError(400, "Write something or attach a file first.")
        if len(content) > 2000:
            raise ApiError(400, "Messages can be at most 2000 characters.")
        return content, view, files

    def community_json(g):
        c = community.cfg(g.id)
        out = copy.deepcopy(c)
        for k in ("welcome", "goodbye"):
            out[k]["channel"] = str(c[k]["channel"]) if c[k]["channel"] else ""
        out["autorole"]["humans"] = [str(r) for r in c["autorole"]["humans"]]
        out["autorole"]["bots"] = [str(r) for r in c["autorole"]["bots"]]
        out["bot_top_role"] = g.me.top_role.position
        out["role_positions"] = {str(r.id): r.position for r in g.roles}
        return out

    def clean_embed_data(e):
        if not isinstance(e, dict):
            return {}
        out = {k: str(e.get(k) or "")[:4096] for k in ("title", "url", "description", "color", "thumbnail", "image")}
        out["timestamp"] = bool(e.get("timestamp"))
        out["author"] = {k: str((e.get("author") or {}).get(k) or "")[:2000] for k in ("name", "url", "icon")}
        out["footer"] = {k: str((e.get("footer") or {}).get(k) or "")[:2048] for k in ("text", "icon")}
        out["fields"] = [{"name": str(f.get("name") or "")[:256], "value": str(f.get("value") or "")[:1024],
                          "inline": bool(f.get("inline"))} for f in (e.get("fields") or [])[:25] if isinstance(f, dict)]
        return out

    @routes.get("/api/guilds/{gid}/community")
    async def community_get(request):
        return web.json_response(community_json(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/community")
    async def community_put(request):
        g = ctrl.guild(request.match_info["gid"])
        body = await body_of(request)
        c = community.cfg(g.id)
        for kind in ("welcome", "goodbye"):
            if kind not in body:
                continue
            b, w = body[kind], c[kind]
            w["enabled"] = bool(b.get("enabled"))
            ch = b.get("channel")
            w["channel"] = to_id(ch) if ch else None
            if w["enabled"] and not w["channel"]:
                raise ApiError(400, f"Pick a channel for the {kind} message.")
            w["content"] = str(b.get("content") or "")[:2000]
            w["use_embed"] = bool(b.get("use_embed"))
            w["embed"] = clean_embed_data(b.get("embed"))
            if kind == "welcome":
                w["dm"] = bool(b.get("dm"))
                w["dm_content"] = str(b.get("dm_content") or "")[:2000]
                try:
                    w["delete_after"] = max(0, min(int(b.get("delete_after") or 0), 3600))
                except (TypeError, ValueError):
                    raise ApiError(400, "Delete after must be a number of seconds.")
        if "autorole" in body:
            b = body["autorole"]
            c["autorole"]["humans"] = [to_id(r) for r in (b.get("humans") or [])][:10]
            c["autorole"]["bots"] = [to_id(r) for r in (b.get("bots") or [])][:10]
            try:
                c["autorole"]["delay"] = max(0, min(int(b.get("delay") or 0), 3600))
            except (TypeError, ValueError):
                raise ApiError(400, "Delay must be a number of seconds.")
        store.save()
        return web.json_response(community_json(g))

    @routes.post("/api/guilds/{gid}/community/test")
    async def community_test(request):
        g = ctrl.guild(request.match_info["gid"])
        kind = (await body_of(request)).get("kind")
        if kind not in ("welcome", "goodbye"):
            raise ApiError(400, "Unknown message.")
        sample = g.owner or g.get_member(g.owner_id) or g.me
        problem = await community.send_welcome(sample, kind)
        if problem:
            raise ApiError(400, problem)
        return ok()

    @routes.get("/api/guilds/{gid}/stats")
    async def stats_get(request):
        g = ctrl.guild(request.match_info["gid"])
        try:
            days = int(request.query.get("days", "0"))
        except ValueError:
            days = 0
        top = statsmod.server_top(g.id, days, 10)

        def who(uid):
            mem = g.get_member(uid) or bot.get_user(uid)
            return {"id": str(uid), "name": mem.display_name if mem else f"Unknown ({uid})",
                    "avatar": mem.display_avatar.url if mem else None}
        return web.json_response({
            "msgs": top["msgs"], "voice": top["voice_total"],
            "text": [{**who(u), "n": n} for u, n in top["text"]],
            "voice_top": [{**who(u), "secs": t} for u, t in top["voice"]],
            "in_voice": sum(1 for (gid, _u) in statsmod._voice if gid == g.id),
        })

    def responders_json(g):
        out = []
        for r in responders.responders(g.id):
            x = copy.deepcopy(r)
            x["channels"] = [str(c) for c in r.get("channels", [])]
            x["roles"] = [str(c) for c in r.get("roles", [])]
            out.append(x)
        return out

    @routes.get("/api/guilds/{gid}/responders")
    async def responders_get(request):
        return web.json_response(responders_json(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/responders")
    async def responders_put(request):
        g = ctrl.guild(request.match_info["gid"])
        items = (await body_of(request)).get("items")
        if not isinstance(items, list) or len(items) > 100:
            raise ApiError(400, "You can have up to 100 auto responders.")
        clean = []
        for i, b in enumerate(items, 1):
            trig = str(b.get("trigger") or "").strip()[:200]
            if not trig:
                raise ApiError(400, f"Auto responder #{i} needs a trigger.")
            match = b.get("match") if b.get("match") in responders.MATCH_TYPES else "contains"
            if match == "regex":
                try:
                    re.compile(trig)
                except re.error as e:
                    raise ApiError(400, f"Auto responder #{i}: the regex is broken ({e}).")
            r = responders.new_responder(
                id=str(b.get("id") or "")[:16] or None, enabled=bool(b.get("enabled", True)), trigger=trig, match=match,
                case=bool(b.get("case")), response=str(b.get("response") or "")[:2000], use_embed=bool(b.get("use_embed")),
                embed=clean_embed_data(b.get("embed")), reply=bool(b.get("reply")), delete_trigger=bool(b.get("delete_trigger")),
                react=str(b.get("react") or "").strip()[:64], channels=[to_id(c) for c in b.get("channels") or []],
                roles=[to_id(c) for c in b.get("roles") or []])
            if not r["id"]:
                r["id"] = secrets.token_hex(4)
            try:
                r["cooldown"] = max(0, min(int(b.get("cooldown") or 0), 86400))
            except (TypeError, ValueError):
                r["cooldown"] = 5
            if not r["response"].strip() and not (r["use_embed"] and any(r["embed"].get(k) for k in ("title", "description", "image"))) and not r["react"]:
                raise ApiError(400, f"Auto responder #{i} (“{trig[:30]}”) needs a response, an embed or a reaction.")
            clean.append(r)
        store.guild(g.id)["autoresponders"] = clean
        store.save()
        return web.json_response(responders_json(g))

    def giveaway_json(x, g):
        host = g.get_member(x["host"]) or bot.get_user(x["host"])
        return {**{k: v for k, v in x.items() if k not in ("entrants", "winner_ids", "required_roles", "blocked_roles", "bonus_roles")},
                "id": str(x["id"]), "channel": str(x["channel"]), "host_name": host.display_name if host else str(x["host"]),
                "entries": len(x["entrants"]), "winner_names": [getattr(g.get_member(w), "display_name", str(w)) for w in x.get("winner_ids", [])],
                "chosen_names": [getattr(g.get_member(w), "display_name", str(w)) for w in x.get("chosen_winners", [])],
                "chosen_winners": [str(w) for w in x.get("chosen_winners", [])],
                "payout_state": giveaways.payout_state(x) if x.get("prize_type") in ("crypto", "robux") else "",
                "url": f"https://discord.com/channels/{x['guild']}/{x['channel']}/{x['id']}"}

    @routes.get("/api/guilds/{gid}/giveaways")
    async def giveaways_get(request):
        g = ctrl.guild(request.match_info["gid"])
        items = [giveaway_json(x, g) for x in giveaways.all_giveaways() if x["guild"] == g.id]
        items.sort(key=lambda x: (x["ended"], -x["ends_at"] if x["ended"] else x["ends_at"]))
        return web.json_response(items)

    @routes.post("/api/guilds/{gid}/giveaways")
    async def giveaways_start(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        channel = ctrl.text_channel(b.get("channel_id"))
        prize = str(b.get("prize") or "").strip()[:200]
        prize_type = str(b.get("prize_type") or "")
        coin = str(b.get("coin") or "").lower()
        amount_usd = 0.0
        robux_amount = 0
        if prize_type == "crypto":
            if coin not in crypto.COINS:
                raise ApiError(400, "Pick a coin for the crypto prize.")
            try:
                amount_usd = float(b.get("amount_usd") or 0)
            except (TypeError, ValueError):
                raise ApiError(400, "The prize value must be a number.")
            if not 0 < amount_usd <= 1000000:
                raise ApiError(400, "The prize value must be more than $0.")
        elif prize_type == "robux":
            try:
                robux_amount = int(float(b.get("robux_amount") or 0))
            except (TypeError, ValueError):
                raise ApiError(400, "The robux prize must be a number.")
            if not 0 < robux_amount <= 10000000:
                raise ApiError(400, "The robux prize must be more than 0.")
            if int(robuxshop.cfg(g.id).get("stock") or 0) < robux_amount:
                raise ApiError(400, f"There are only {int(robuxshop.cfg(g.id).get('stock') or 0):,} robux in stock.")
        else:
            prize_type, coin = "", ""
            if not prize:
                raise ApiError(400, "What's the prize?")
        try:
            duration = int(b.get("duration") or 0)
            winners = int(b.get("winners") or 1)
            nums = {k: max(0, min(int(b.get(k) or 0), 100000)) for k in ("min_account_days", "min_server_days", "min_messages")}
        except (TypeError, ValueError):
            raise ApiError(400, "Durations and counts must be numbers.")
        if not 10 <= duration <= 60 * 86400:
            raise ApiError(400, "Giveaways can last from 10 seconds to 60 days.")
        if not 1 <= winners <= 50:
            raise ApiError(400, "Pick 1 to 50 winners.")
        for key in ("image", "thumbnail"):
            if b.get(key) and not re.match(r"https?://\S+$", str(b[key]).strip()):
                raise ApiError(400, f"The {key} must be a link starting with https://")
        bonus = {}
        for rid, n in (b.get("bonus_roles") or {}).items():
            try:
                if int(n) > 0:
                    bonus[str(to_id(rid))] = min(int(n), 100)
            except (TypeError, ValueError):
                pass
        host = b.get("host_id")
        host_id = to_id(host) if host else g.owner_id
        ping = str(b.get("ping") or "")
        if ping not in ("", "everyone", "here"):
            ping = str(to_id(ping))
        chosen = giveaways.clean_chosen(re.findall(r"\d{15,22}", str(b.get("chosen_winners") or "")), g)
        if len(chosen) > winners:
            raise ApiError(400, "Chosen winners can't be more than the winner count.")
        opts = {"prize": prize, "prize_type": prize_type, "coin": coin, "amount_usd": amount_usd, "chosen_winners": chosen,
                "robux_amount": robux_amount,
                "description": str(b.get("description") or "")[:2000], "winners": winners, "duration": duration,
                "color": str(b.get("color") or "#e0569c")[:7], "image": str(b.get("image") or "").strip(),
                "thumbnail": str(b.get("thumbnail") or "").strip(),
                "required_roles": [to_id(r) for r in b.get("required_roles") or []],
                "blocked_roles": [to_id(r) for r in b.get("blocked_roles") or []], "bonus_roles": bonus, "ping": ping,
                "dm_winners": bool(b.get("dm_winners")), "button_label": str(b.get("button_label") or "Enter")[:60],
                "button_emoji": str(b.get("button_emoji") or "").strip()[:64],
                "winner_message": str(b.get("winner_message") or "")[:1500] or None, **nums}
        if opts["winner_message"] is None:
            opts.pop("winner_message")
        try:
            x = await giveaways.start(g, channel, host_id, opts)
        except discord.Forbidden:
            raise ApiError(403, f"The bot can't post in #{channel.name}.")
        except discord.HTTPException as e:
            raise ApiError(400, f"Discord rejected the giveaway: {e.text or e}")
        return web.json_response(giveaway_json(x, g))

    def giveaway_by_id(raw):
        ctrl.require_online()
        x = giveaways.find(to_id(raw))
        if x is None:
            raise ApiError(404, "That giveaway doesn't exist anymore.")
        return x

    @routes.post("/api/giveaways/{id}/end")
    async def giveaway_end(request):
        x = giveaway_by_id(request.match_info["id"])
        if x.get("ended"):
            raise ApiError(400, "It already ended.")
        return ok(winners=[str(w) for w in await giveaways.end(x, early=True)])

    @routes.post("/api/giveaways/{id}/reroll")
    async def giveaway_reroll(request):
        x = giveaway_by_id(request.match_info["id"])
        if not x.get("ended"):
            raise ApiError(400, "End the giveaway first.")
        try:
            count = int((await body_of(request)).get("count") or 1)
        except (TypeError, ValueError):
            count = 1
        winners = await giveaways.reroll(x, count)
        if not winners:
            raise ApiError(400, "There's nobody left to pick.")
        return ok(winners=[str(w) for w in winners])

    @routes.post("/api/giveaways/{id}/choose")
    async def giveaway_choose(request):
        x = giveaway_by_id(request.match_info["id"])
        guild = bot.get_guild(x["guild"])
        raw = str((await body_of(request)).get("winner_ids") or "")
        if raw.strip().lower() in ("none", "random", "clear", "off"):
            if x.get("ended"):
                raise ApiError(400, "It already ended.")
            x["chosen_winners"] = []
            store.save()
            return ok(chosen=[])
        ids = giveaways.clean_chosen(re.findall(r"\d{15,22}", raw), guild)
        if not ids:
            raise ApiError(400, "Paste a user ID from this server.")
        if not x.get("ended") and len(ids) > x["winners"]:
            raise ApiError(400, "Chosen winners can't be more than the winner count.")
        picked = await giveaways.choose(x, ids, guild)
        if not picked:
            raise ApiError(400, "They already won this giveaway.")
        return ok(chosen=[str(w) for w in picked])

    @routes.post("/api/giveaways/{id}/cancel")
    async def giveaway_cancel(request):
        await giveaways.cancel(giveaway_by_id(request.match_info["id"]))
        return ok()

    def tickets_json(g):
        c = copy.deepcopy(tickets.cfg(g.id))
        c["category"] = str(c["category"]) if c["category"] else ""
        c["log_channel"] = str(c["log_channel"]) if c["log_channel"] else ""
        c["type_categories"] = {k: (str(v) if v else "") for k, v in (c.get("type_categories") or {}).items()}
        c["type_logs"] = {k: (str(v) if v else "") for k, v in (c.get("type_logs") or {}).items()}

        def _tmax(mod):
            try:
                v = mod.cfg(g.id).get("max_tickets")
                return max(0, min(25, int(v))) if v is not None else 1
            except (TypeError, ValueError):
                return 1
        c["type_max"] = {"robux": _tmax(robuxshop), "limited": _tmax(limiteds),
                         "bundle": _tmax(bundles), "giftcard": _tmax(giftcards)}
        c["staff_roles"] = [str(r) for r in c["staff_roles"]]
        c["required_roles"] = [str(r) for r in c.get("required_roles", [])]
        for t in c["types"]:
            t["category"] = str(t["category"]) if t.get("category") else ""
            t["log_channel"] = str(t["log_channel"]) if t.get("log_channel") else ""
            for k in ("staff_roles", "ping_roles", "required_roles"):
                t[k] = [str(r) for r in t.get(k) or []]
        c["categories"] = [{"id": str(x.id), "name": x.name} for x in g.categories]

        def posted(posts):
            out = []
            for ch_id, _ in posts or []:
                ch = g.get_channel(ch_id)
                if ch and ch.name not in out:
                    out.append(ch.name)
            return out
        c["panel_where"] = posted(c.pop("panel_posts", []))
        for x in c.get("panels", []):
            x["where"] = posted(x.pop("posts", []))
        c["open"] = []
        for cid, t in tickets.open_tickets(g.id).items():
            ch = g.get_channel(int(cid))
            if ch is None:
                continue
            user = g.get_member(t["user"]) or bot.get_user(t["user"])
            c["open"].append({"channel": cid, "name": ch.name, "user": user.display_name if user else str(t["user"]),
                              "opened": t["opened"], "number": t["number"], "reason": t.get("reason", ""),
                              "claimed": getattr(g.get_member(t["claimed"]), "display_name", None) if t.get("claimed") else None,
                              "url": f"https://discord.com/channels/{g.id}/{cid}"})
        c["open"].sort(key=lambda t: -t["opened"])
        return c

    @routes.get("/api/guilds/{gid}/tickets")
    async def tickets_get(request):
        return web.json_response(tickets_json(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/tickets")
    async def tickets_put(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        c = tickets.cfg(g.id)
        c["category"] = to_id(b["category"]) if b.get("category") else None
        c["log_channel"] = to_id(b["log_channel"]) if b.get("log_channel") else None
        if "type_categories" in b:
            tc = {}
            for k, v in (b.get("type_categories") or {}).items():
                tc[str(k)] = to_id(v) if v else None
            c["type_categories"] = tc
        if "type_logs" in b:
            tl = {}
            for k, v in (b.get("type_logs") or {}).items():
                tl[str(k)] = to_id(v) if v else None
            c["type_logs"] = tl
        if "type_max" in b:
            for tid, mod in (("robux", robuxshop), ("limited", limiteds), ("bundle", bundles), ("giftcard", giftcards)):
                if tid in (b.get("type_max") or {}):
                    try:
                        mod.cfg(g.id)["max_tickets"] = max(0, min(25, int(b["type_max"][tid] or 0)))
                    except (TypeError, ValueError):
                        raise ApiError(400, "The ticket limit isn't a whole number.")
        if "type_next" in b:
            for prefix, raw in (b.get("type_next") or {}).items():
                try:
                    n = int(raw)
                except (TypeError, ValueError):
                    raise ApiError(400, "The next ticket number isn't a whole number.")
                if n < 1 or n > 999999:
                    raise ApiError(400, "The next ticket number has to be between 1 and 999999.")
                if str(prefix) == "shop":
                    c["counter"] = n - 1
                else:
                    c.setdefault("counters", {})[str(prefix)] = n - 1
        c["staff_roles"] = [to_id(r) for r in b.get("staff_roles") or []][:20]
        c["ask_reason"] = bool(b.get("ask_reason"))
        c["dm_transcript"] = bool(b.get("dm_transcript"))
        c["ping_staff"] = bool(b.get("ping_staff"))
        try:
            c["max_open"] = max(0, min(int(b.get("max_open") or 0), 50))
        except (TypeError, ValueError):
            c["max_open"] = 0
        c["name"] = str(b.get("name") or "ticket-{number}")[:80]
        c["welcome"] = str(b.get("welcome") or "")[:3000]
        c["show_claim"] = bool(b.get("show_claim", True))
        c["ratings"] = bool(b.get("ratings", True))
        c["staff_close_only"] = bool(b.get("staff_close_only"))
        c["required_roles"] = [to_id(r) for r in b.get("required_roles") or []][:10]
        try:
            c["auto_close_hours"] = max(0, min(int(b.get("auto_close_hours") or 0), 720))
        except (TypeError, ValueError):
            c["auto_close_hours"] = 0
        try:
            c["unpaid_close_minutes"] = max(0, min(int(b.get("unpaid_close_minutes") or 0), 43200))
        except (TypeError, ValueError):
            c["unpaid_close_minutes"] = 0
        c["panel_style"] = "global" if b.get("panel_style") == "global" else ("buttons" if b.get("panel_style") == "buttons" else "menu")
        c["claim_rename"] = bool(b.get("claim_rename"))
        c["ping_opener"] = bool(b.get("ping_opener", True))
        try:
            c["open_cooldown"] = max(0, min(int(b.get("open_cooldown") or 0), 10080))
        except (TypeError, ValueError):
            c["open_cooldown"] = 0
        c["menu_placeholder"] = str(b.get("menu_placeholder") or "")[:150]
        types, seen = [], set()
        for i, t in enumerate((b.get("types") or [])[:25], 1):
            label = str(t.get("label") or "").strip()[:80]
            if not label:
                raise ApiError(400, f"Ticket option {i} needs a name.")
            tid = re.sub(r"[^a-z0-9]", "", str(t.get("id") or "").lower())[:20]
            if not tid or tid in seen:
                tid = secrets.token_hex(3)
            seen.add(tid)
            qs = []
            for j, q in enumerate((t.get("questions") or [])[:tickets.MAX_QUESTIONS], 1):
                ql = str(q.get("label") or "").strip()[:45]
                if not ql:
                    raise ApiError(400, f"Question {j} in “{label}” is empty.")
                qs.append({"label": ql, "placeholder": str(q.get("placeholder") or "")[:100],
                           "long": bool(q.get("long")), "required": bool(q.get("required", True))})
            color = str(t.get("color") or "").strip()
            if color and not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
                raise ApiError(400, f"The colour for “{label}” should look like #ff5599.")
            try:
                tmax = max(0, min(int(t.get("max_open") or 0), 10))
            except (TypeError, ValueError):
                tmax = 0
            types.append({"id": tid, "label": label, "emoji": str(t.get("emoji") or "").strip()[:64],
                          "color": color, "max_open": tmax,
                          "ping_roles": [to_id(r) for r in t.get("ping_roles") or []][:10],
                          "required_roles": [to_id(r) for r in t.get("required_roles") or []][:10],
                          "log_channel": to_id(t["log_channel"]) if t.get("log_channel") else None,
                          "description": str(t.get("description") or "").strip()[:100],
                          "style": t.get("style") if t.get("style") in ("blurple", "grey", "green", "red") else "blurple",
                          "category": to_id(t["category"]) if t.get("category") else None,
                          "staff_roles": [to_id(r) for r in t.get("staff_roles") or []][:10],
                          "name": str(t.get("name") or "").strip()[:80], "welcome": str(t.get("welcome") or "")[:3000],
                          "questions": qs})
        c["types"] = types
        if "auto_replies" in b:
            valid = {t["id"] for t in types}
            rules = []
            for i, r in enumerate((b.get("auto_replies") or [])[:50], 1):
                trig = str(r.get("trigger") or "").strip()[:200]
                resp = str(r.get("response") or "").strip()[:2000]
                if not trig and not resp:
                    continue
                if not trig or not resp:
                    raise ApiError(400, f"Auto reply {i} needs both a trigger and a reply.")
                match = r.get("match") if r.get("match") in tickets.AUTO_MATCH else "contains"
                if match == "regex":
                    try:
                        re.compile(trig)
                    except re.error:
                        raise ApiError(400, f"Auto reply {i}: that regex isn't valid.")
                rtype = str(r.get("type") or "")
                rules.append({"type": rtype if rtype in valid else "", "trigger": trig, "match": match, "response": resp,
                              "who": r.get("who") if r.get("who") in ("anyone", "opener", "members", "staff") else "anyone",
                              "once": bool(r.get("once")), "delete": bool(r.get("delete")), "as_embed": bool(r.get("as_embed"))})
            c["auto_replies"] = rules
        p = b.get("panel") or {}
        for k in ("title", "description", "color", "button_label", "button_emoji", "image"):
            c["panel"][k] = str(p.get(k) or "")[:4000 if k == "description" else 256]
        if c["panel"]["image"] and not c["panel"]["image"].startswith("http"):
            raise ApiError(400, "The panel image must be a link starting with https://")
        if "panels" in b:
            valid = [t["id"] for t in types]
            old = {x["id"]: x for x in c.get("panels", [])}
            panels, names = [], set()
            for i, x in enumerate((b.get("panels") or [])[:15], 1):
                name = re.sub(r"\s+", " ", str(x.get("name") or "")).strip().lower()[:32]
                if not name:
                    raise ApiError(400, f"Panel {i} needs a name.")
                if name in names or name in ("main", "default"):
                    raise ApiError(400, f"There's already a panel called “{name}”.")
                names.add(name)
                pid = re.sub(r"[^a-z0-9]", "", str(x.get("id") or "").lower())[:20]
                if not pid or pid in {q["id"] for q in panels}:
                    pid = secrets.token_hex(3)
                color = str(x.get("color") or "").strip()
                if color and not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
                    raise ApiError(400, f"The colour for panel “{name}” should look like #ff5599.")
                image = str(x.get("image") or "").strip()[:500]
                if image and not image.startswith("http"):
                    raise ApiError(400, f"The image for panel “{name}” must be a link starting with https://")
                panels.append({"id": pid, "name": name, "title": str(x.get("title") or "")[:256],
                               "description": str(x.get("description") or "")[:4000], "color": color, "image": image,
                               "style": "buttons" if x.get("style") == "buttons" else "menu",
                               "placeholder": str(x.get("placeholder") or "")[:150],
                               "types": [t for t in (x.get("types") or []) if t in valid][:25],
                               "posts": old.get(pid, {}).get("posts", [])})
            c["panels"] = panels
        store.save()
        try:
            await tickets.refresh_panels(g)
        except Exception as ex:
            print(f"Couldn't update posted ticket panels: {ex!r}")
        return web.json_response(tickets_json(g))

    @routes.get("/api/guilds/{gid}/ticket-ratings")
    async def ticket_ratings(request):
        g = ctrl.guild(request.match_info["gid"])
        try:
            days = max(0, int(request.query.get("days") or 0))
        except ValueError:
            days = 0
        since = time.time() - days * 86400 if days else 0
        sm = tickets.rating_summary(g.id, since)

        def who(uid):
            if not uid:
                return {"id": "", "name": "No staff", "avatar": None}
            mem = g.get_member(int(uid)) or bot.get_user(int(uid))
            return {"id": str(uid), "name": mem.display_name if mem else f"left the server ({uid})",
                    "avatar": mem.display_avatar.url if mem else None}
        staff = [{**who(sid), "average": v["average"], "count": v["count"], "dist": v["dist"]} for sid, v in sm["staff"].items()]
        staff.sort(key=lambda x: (-x["average"], -x["count"]))
        recent = [{"id": r["id"], "stars": r["stars"], "feedback": r.get("feedback", ""), "ticket": r["ticket"], "type": r.get("type"),
                   "rated": r.get("rated"), "closed": r["closed"], "user": who(r["user"]), "staff": who(r.get("staff"))}
                  for r in sm["recent"]]
        return web.json_response({"average": sm["average"], "count": sm["count"], "asked": sm["asked"], "closed": sm["closed"],
                                  "response_rate": sm["response_rate"], "dist": sm["dist"], "staff": staff, "recent": recent,
                                  "enabled": tickets.cfg(g.id).get("ratings", True)})

    @routes.get("/api/guilds/{gid}/ticket-archive")
    async def ticket_archive(request):
        g = ctrl.guild(request.match_info["gid"])
        found = tickets.archive_find(g, request.query.get("q", ""))

        def name(uid):
            if not uid:
                return None
            mem = g.get_member(int(uid)) or bot.get_user(int(uid))
            return mem.display_name if mem else str(uid)
        rows = [{"n": r["n"], "user": name(r["user"]) or r.get("user_name"), "user_id": str(r["user"]), "type": r.get("type"),
                 "opened": r.get("opened"), "closed": r.get("closed"), "messages": r.get("messages"), "stars": r.get("stars"),
                 "claimed": name(r.get("claimed")), "staff": [name(x) for x in (r.get("staff") or [])][:6],
                 "reason": r.get("reason"), "close_reason": r.get("close_reason"),
                 "thread": r.get("thread"), "link": r.get("link")} for r in found[:100]]
        return web.json_response({"total": len(found), "rows": rows})

    @routes.delete("/api/guilds/{gid}/ticket-ratings/{rid}")
    async def delete_ticket_rating(request):
        g = ctrl.guild(request.match_info["gid"])
        rid = request.match_info["rid"]
        lst = tickets.ratings(g.id)
        keep = [r for r in lst if str(r.get("id")) != rid]
        if len(keep) == len(lst):
            raise ApiError(404, "That review is already gone.")
        lst[:] = keep
        store.save()
        print(f"Panel: removed ticket review {rid} in {g.name}.")
        return ok()

    @routes.post("/api/guilds/{gid}/ticket-ratings/remove")
    async def delete_ticket_ratings(request):
        g = ctrl.guild(request.match_info["gid"])
        ids = {str(x) for x in ((await body_of(request)).get("ids") or [])}
        lst = tickets.ratings(g.id)
        before = len(lst)
        lst[:] = [r for r in lst if str(r.get("id")) not in ids]
        store.save()
        print(f"Panel: removed {before - len(lst)} ticket review(s) in {g.name}.")
        return ok(removed=before - len(lst))

    def crypto_json(g):
        c = copy.deepcopy(crypto.cfg(g.id))
        c["log_channel"] = str(c["log_channel"]) if c["log_channel"] else ""
        recent = sorted((o for o in crypto.orders().values() if o["guild"] == g.id), key=lambda o: -o["created"])[:30]
        c["orders"] = []
        for o in recent:
            who = g.get_member(o["for"])
            c["orders"].append({"id": o["id"], "coin": o["coin"], "usd": o["usd"], "amount": crypto.fmt(o["coin"], o["units"]),
                                "status": o["status"], "confs": o.get("confs", 0), "need": o["need"], "created": o["created"],
                                "for": who.display_name if who else str(o["for"]), "txid": o.get("txid"),
                                "tx_url": crypto.COINS[o["coin"]]["tx"].format(o["txid"]) if o.get("txid") else None,
                                "note": o.get("note"), "test": bool(o.get("test")), "giveaway": bool(o.get("giveaway")),
                                "manual": bool(o.get("manual")),
                                "url": f"https://discord.com/channels/{g.id}/{o['channel']}/{o['message']}" if o.get("message") else None})
        return c

    @routes.get("/api/guilds/{gid}/crypto")
    async def crypto_get(request):
        return web.json_response(crypto_json(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/crypto")
    async def crypto_put(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        c = crypto.cfg(g.id)
        addrs = b.get("addresses") or {}
        for coin, info in crypto.COINS.items():
            a = str(addrs.get(coin) or "").strip()
            if a and not crypto.valid_address(coin, a):
                raise ApiError(400, f"That doesn't look like a {info['name']} address. Double-check it, a wrong address means lost money.")
            c["addresses"][coin] = a
            try:
                c["confirmations"][coin] = max(1, min(int((b.get("confirmations") or {}).get(coin) or info["confs"]), 100))
            except (TypeError, ValueError):
                c["confirmations"][coin] = info["confs"]
        try:
            c["timeout"] = max(5, min(int(b.get("timeout") or 30), 1440))
            c["min_usd"] = max(0.5, min(float(b.get("min_usd") or 1), 1_000_000))
            c["max_usd"] = max(c["min_usd"], min(float(b.get("max_usd") or 10000), 1_000_000))
        except (TypeError, ValueError):
            raise ApiError(400, "Numbers only, please.")
        c["staff_only"] = bool(b.get("staff_only"))
        c["only_tickets"] = bool(b.get("only_tickets"))
        c["log_channel"] = to_id(b["log_channel"]) if b.get("log_channel") else None
        store.save()
        problem = await tickets.sync_guild(g)
        if problem:
            raise ApiError(400, "Saved, but " + problem[0].lower() + problem[1:])
        return web.json_response(crypto_json(g))

    @routes.post("/api/guilds/{gid}/crypto/{oid}/paid")
    async def crypto_paid(request):
        g = ctrl.guild(request.match_info["gid"])
        o = crypto.orders().get(request.match_info["oid"])
        if o is None or o["guild"] != g.id:
            raise ApiError(404, "that payment request doesn't exist.")
        problem = await crypto.mark_paid(o, None)
        if problem:
            raise ApiError(400, problem)
        return web.json_response(crypto_json(g))

    @routes.post("/api/guilds/{gid}/crypto/{oid}/cancel")
    async def crypto_cancel(request):
        g = ctrl.guild(request.match_info["gid"])
        o = crypto.orders().get(request.match_info["oid"])
        if o is None or o["guild"] != g.id:
            raise ApiError(404, "That order doesn't exist.")
        if o["status"] not in ("confirmed", "cancelled"):
            o["status"] = "cancelled"
            store.save()
            await crypto._update_message(o, finished=True)
        return web.json_response(crypto_json(g))

    RESERVED_CMDS = {"help", "btc", "ltc", "eth", "sol", "testpay", "confirm"}

    def ticket_cmds_json(g):
        return {"commands": tickets.cfg(g.id)["commands"]}

    @routes.get("/api/guilds/{gid}/ticket-commands")
    async def ticket_cmds_get(request):
        return web.json_response(ticket_cmds_json(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/ticket-commands")
    async def ticket_cmds_put(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        out, seen = [], set()
        mine = {c.get("name") for c in tickets.cfg(g.id)["commands"]}
        reserved = RESERVED_CMDS | ({c.name for c in bot.tree.get_commands()} - mine)
        for i, c in enumerate((b.get("commands") or [])[:50], 1):
            name = str(c.get("name") or "").strip().lower().lstrip("/").replace(" ", "-")
            if not tickets.CMD_NAME.match(name):
                raise ApiError(400, f"Command {i}: names can only use lowercase letters, numbers, - and _ (max 32), like “prices”.")
            if name in reserved:
                raise ApiError(400, f"/{name} is already one of the bot's commands. Pick another name.")
            if name in seen:
                raise ApiError(400, f"There are two /{name} commands.")
            seen.add(name)
            emb = c.get("embed") or {}
            color = str(emb.get("color") or "").strip()
            if color and not re.fullmatch(r"#?[0-9a-fA-F]{6}", color):
                raise ApiError(400, f"/{name}: colors look like #ff5599.")
            for k in ("image", "thumbnail"):
                if emb.get(k) and not str(emb[k]).startswith(("http://", "https://")):
                    raise ApiError(400, f"/{name}: the {k} must be a link starting with https://")
            buttons = []
            for bt in (c.get("buttons") or [])[:5]:
                label, url = str(bt.get("label") or "").strip()[:80], str(bt.get("url") or "").strip()[:512]
                if not label and not url:
                    continue
                if not label or not url.startswith(("http://", "https://")):
                    raise ApiError(400, f"/{name}: every button needs a name and a link starting with https://")
                buttons.append({"label": label, "url": url, "emoji": str(bt.get("emoji") or "").strip()[:64]})
            out.append({
                "name": name, "description": str(c.get("description") or "").strip()[:100] or "Ticket command",
                "staff_only": bool(c.get("staff_only")), "ephemeral": bool(c.get("ephemeral")),
                "only_tickets": bool(c.get("only_tickets", True)), "content": str(c.get("content") or "")[:2000],
                "embed": {"title": str(emb.get("title") or "")[:256], "description": str(emb.get("description") or "")[:4096],
                          "color": ("#" + color.lstrip("#")) if color else "", "image": str(emb.get("image") or "")[:512],
                          "thumbnail": str(emb.get("thumbnail") or "")[:512], "footer": {"text": str((emb.get("footer") or {}).get("text") or "")[:2048]}},
                "buttons": buttons})
        tickets.cfg(g.id)["commands"] = out
        store.save()
        problem = await tickets.sync_guild(g)
        if problem:
            raise ApiError(400, "Saved, but " + problem[0].lower() + problem[1:])
        return web.json_response(ticket_cmds_json(g))

    @routes.post("/api/guilds/{gid}/tickets/panel")
    async def tickets_panel(request):
        g = ctrl.guild(request.match_info["gid"])
        body = await body_of(request)
        channel = ctrl.text_channel(body.get("channel_id"))
        pid = body.get("panel") or None
        if pid and not tickets.get_panel(g.id, pid):
            raise ApiError(400, "Save the panel first.")
        try:
            await tickets.post_panel(g, channel, pid)
        except discord.Forbidden:
            raise ApiError(403, f"The bot can't post in #{channel.name}.")
        return ok()

    def shop_json(g):
        c = copy.deepcopy(shop.cfg(g.id))
        for k in ("category", "customer_role", "buyer_role", "sales_channel"):
            c[k] = str(c[k]) if c.get(k) else ""
        for it in c["items"]:
            it["role"] = str(it["role"]) if it.get("role") else ""
        for t in c.get("tiers", []):
            t["role"] = str(t["role"]) if t.get("role") else ""
        for p in c.get("subs", []):
            p["role"] = str(p["role"]) if p.get("role") else ""
        c["categories"] = [{"id": str(x.id), "name": x.name} for x in g.categories]
        c["ready"] = shop.methods_for(g.id)
        c["coins_set"] = [k for k, v in crypto.cfg(g.id)["addresses"].items() if (v or "").strip()]
        c["summary"] = shop.sales_summary(g.id)
        recent = sorted(shop.orders(g.id).values(), key=lambda o: -o.get("paid_at", o["created"]))[:40]
        def who(uid):
            mem = g.get_member(uid) or bot.get_user(uid)
            return mem.display_name if mem else str(uid)
        c["orders"] = [{"id": o["id"], "name": o["name"], "price": o["price"], "status": o["status"], "method": o.get("method"),
                        "user": who(o["user"]), "time": o.get("paid_at") or o["created"], "test": bool(o.get("test")),
                        "url": f"https://discord.com/channels/{g.id}/{o['channel']}"} for o in recent]
        c["spenders"] = [{"user": who(r["user"]), "total": r["total"]} for r in shop.top_spenders(g.id)]
        now = time.time()
        act = []
        for r in shop.active_subs(g.id):
            if float(r.get("expires") or 0) <= now:
                continue
            role = g.get_role(r["role"]) if r.get("role") else None
            act.append({"user": who(r["user"]), "name": r.get("name") or "subscription",
                        "role": role.name if role else "role gone",
                        "days_left": max(0, math.ceil((float(r["expires"]) - now) / 86400)),
                        "expires": r["expires"]})
        c["active_subs"] = sorted(act, key=lambda x: x["expires"])
        return c

    @routes.get("/api/guilds/{gid}/shop")
    async def shop_get(request):
        return web.json_response(shop_json(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/shop")
    async def shop_put(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        c = shop.cfg(g.id)
        for k, n in (("title", 256), ("description", 2000), ("placeholder", 150), ("welcome", 2000), ("cashapp_note", 100)):
            c[k] = str(b.get(k) or "")[:n]
        color = str(b.get("color") or "#e0569c").strip()
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            raise ApiError(400, "The colour should look like #ff5599.")
        c["color"] = color
        image = str(b.get("image") or "").strip()
        if image and not image.startswith("http"):
            raise ApiError(400, "The image must be a link starting with https://")
        c["image"] = image
        tag = str(b.get("cashapp") or "").strip().lstrip("$")
        if tag and not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,19}", tag):
            raise ApiError(400, "That doesn't look like a Cash App $cashtag (letters and numbers, starting with a letter).")
        c["cashapp"] = tag
        pp = str(b.get("paypal") or "").strip()[:100]
        if " " in pp:
            raise ApiError(400, "That doesn't look like a PayPal email or paypal.me name.")
        c["paypal"] = pp
        c["venmo"] = str(b.get("venmo") or "").strip().lstrip("@")[:64]
        c["zelle"] = str(b.get("zelle") or "").strip()[:100]
        for k in ("category", "customer_role", "buyer_role", "sales_channel"):
            c[k] = to_id(b[k]) if b.get(k) else None
        c["methods"] = [x for x in (b.get("methods") or []) if x in ("cashapp", "paypal", "venmo", "zelle", "btc", "ltc", "eth", "sol")]
        c["dm_delivery"] = bool(b.get("dm_delivery", True))
        if isinstance(b.get("tiers"), list):
            tiers = []
            for t in b["tiers"][:6]:
                try:
                    tmin = round(float(str(t.get("min") or "0").replace("$", "").replace(",", "")), 2)
                except (TypeError, ValueError):
                    tmin = 0
                tiers.append({"min": max(0, tmin), "role": to_id(t["role"]) if t.get("role") else None})
            c["tiers"] = tiers
        items, seen = [], set()
        for i, it in enumerate((b.get("items") or [])[:25], 1):
            name = str(it.get("name") or "").strip()[:100]
            if not name:
                raise ApiError(400, f"Item {i} needs a name.")
            try:
                price = round(float(str(it.get("price") or "0").replace("$", "").replace(",", "")), 2)
            except ValueError:
                raise ApiError(400, f"The price for “{name}” isn't a number.")
            if price <= 0:
                raise ApiError(400, f"“{name}” needs a price above $0.")
            try:
                stock = int(it.get("stock") if it.get("stock") not in (None, "") else -1)
            except (TypeError, ValueError):
                stock = -1
            iid = re.sub(r"[^a-z0-9]", "", str(it.get("id") or "").lower())[:12]
            if not iid or iid in seen:
                iid = secrets.token_hex(3)
            seen.add(iid)
            items.append({"id": iid, "name": name, "price": price, "emoji": str(it.get("emoji") or "").strip()[:64],
                          "description": str(it.get("description") or "").strip()[:90],
                          "delivery": str(it.get("delivery") or "")[:2000],
                          "role": to_id(it["role"]) if it.get("role") else None, "stock": max(-1, stock)})
        c["items"] = items
        if isinstance(b.get("subs"), list):
            plans, seenp = [], set()
            for i, p in enumerate(b["subs"][:25], 1):
                name = str(p.get("name") or "").strip()[:100]
                if not name:
                    raise ApiError(400, f"Subscription {i} needs a name.")
                try:
                    price = round(float(str(p.get("price") or "0").replace("$", "").replace(",", "")), 2)
                except ValueError:
                    raise ApiError(400, f"The price for “{name}” isn't a number.")
                if price <= 0:
                    raise ApiError(400, f"“{name}” needs a price above $0.")
                try:
                    days = int(p.get("days") or 0)
                except (TypeError, ValueError):
                    days = 0
                if days < 1:
                    raise ApiError(400, f"“{name}” needs a length of at least 1 day.")
                role = to_id(p["role"]) if p.get("role") else None
                if not role:
                    raise ApiError(400, f"“{name}” needs a role.")
                pid = re.sub(r"[^a-z0-9]", "", str(p.get("id") or "").lower())[:12]
                if not pid or pid in seenp or pid in seen:
                    pid = secrets.token_hex(3)
                seenp.add(pid)
                plans.append({"id": pid, "name": name, "price": price, "role": role,
                              "days": max(1, min(3650, days))})
            c["subs"] = plans
        store.save()
        try:
            await proxy.refresh_pass_post(g)
        except Exception:
            pass
        return web.json_response(shop_json(g))

    @routes.post("/api/guilds/{gid}/shop/panel")
    async def shop_panel(request):
        g = ctrl.guild(request.match_info["gid"])
        if not shop.cfg(g.id)["items"] and not shop.cfg(g.id).get("subs"):
            raise ApiError(400, "Add at least one item or subscription first.")
        channel = ctrl.text_channel((await body_of(request)).get("channel_id"))
        try:
            await channel.send(**shop.panel_message(g))
        except discord.Forbidden:
            raise ApiError(403, f"The bot can't post in #{channel.name}.")
        return ok()

    def proxy_json(g):
        d = proxy.panel_data(g.id)
        d["seller_role"] = str(d["seller_role"]) if d["seller_role"] else ""
        d["ticket_category"] = str(d["ticket_category"]) if d["ticket_category"] else ""
        d["mm_ping_role"] = str(d["mm_ping_role"]) if d["mm_ping_role"] else ""
        d["pass_channel"] = str(d["pass_channel"]) if d.get("pass_channel") else ""
        pc = proxy.cfg(g.id)
        if not pc.get("pass_message"):
            d["pass_where"] = "not posted yet"
        else:
            pch = g.get_channel(int(pc["pass_channel"])) if pc.get("pass_channel") else None
            d["pass_where"] = f"posted in #{pch.name}" if pch is not None else "posted (channel gone)"
        d["tiers"] = [{**t, "role": str(t["role"]) if t["role"] else ""} for t in d["tiers"]]
        d["categories"] = [{"id": str(x.id), "name": x.name} for x in g.categories]
        return d

    @routes.get("/api/guilds/{gid}/proxy")
    async def proxy_get(request):
        return web.json_response(proxy_json(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/proxy")
    async def proxy_put(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        c = proxy.cfg(g.id)
        old_tiers = [dict(t) for t in (c.get("tiers") or [])]
        old_roles = {int(t.get("role") or 0) for t in old_tiers} | {int(c.get("seller_role") or 0)}
        if isinstance(b.get("tiers"), list):
            new_tiers = []
            seent = set()
            for i, t in enumerate(b["tiers"][:25], 1):
                tname = str(t.get("name") or "").strip()[:60]
                if not tname:
                    raise ApiError(400, f"Tier {i} needs a name.")
                trole = to_id(t["role"]) if t.get("role") else 0
                if not trole:
                    raise ApiError(400, f"Tier “{tname}” needs a role.")
                tid = re.sub(r"[^a-z0-9]", "", str(t.get("id") or "").lower())[:12]
                if not tid or tid in seent:
                    tid = secrets.token_hex(3)
                seent.add(tid)
                fee_raw = t.get("fee_percent")
                if fee_raw is None or (isinstance(fee_raw, str) and not fee_raw.strip()):
                    tfee = None
                else:
                    try:
                        tfee = max(0.0, min(100.0, float(str(fee_raw).replace("%", "").strip())))
                    except (TypeError, ValueError):
                        raise ApiError(400, f"The fee for tier “{tname}” must be a number.")
                try:
                    tmax = int(t.get("max_listings") or 0)
                except (TypeError, ValueError):
                    raise ApiError(400, f"Max listings for tier “{tname}” must be a whole number.")
                new_tiers.append({"id": tid, "name": tname, "role": trole,
                                  "max_listings": max(0, min(500, tmax)),
                                  "robux": bool(t.get("robux", True)),
                                  "limiteds": bool(t.get("limiteds", True)),
                                  "fee_percent": tfee,
                                  "line": str(t.get("line") or "")[:4000]})
        else:
            new_tiers = old_tiers
        tier_roles = {int(t["role"]) for t in new_tiers}
        new_role = new_tiers[0]["role"] if new_tiers else 0
        new_plans = None
        if isinstance(b.get("plans"), list):
            plans_in = b["plans"][:25]
            by_tier = {str(t["id"]): t for t in new_tiers}
            seenp = {p["id"] for p in shop.cfg(g.id)["subs"]
                     if int(p.get("role") or 0) not in old_roles | tier_roles}
            new_plans = []
            for i, p in enumerate(plans_in, 1):
                name = str(p.get("name") or "").strip()[:100]
                if not name:
                    raise ApiError(400, f"Pass plan {i} needs a name.")
                tier = by_tier.get(str(p.get("tier") or ""))
                if tier is None and len(new_tiers) == 1:
                    tier = new_tiers[0]
                if tier is None:
                    raise ApiError(400, f"Pass plan “{name}” needs a tier. Pick one of the tiers above.")
                try:
                    price = round(float(str(p.get("price") or "0").replace("$", "").replace(",", "")), 2)
                except ValueError:
                    raise ApiError(400, f"The price for “{name}” isn't a number.")
                if price <= 0:
                    raise ApiError(400, f"“{name}” needs a price above $0.")
                try:
                    days = int(p.get("days") or 0)
                except (TypeError, ValueError):
                    days = 0
                if days < 1:
                    raise ApiError(400, f"“{name}” needs a length of at least 1 day.")
                pid = re.sub(r"[^a-z0-9]", "", str(p.get("id") or "").lower())[:12]
                if not pid or pid in seenp:
                    pid = secrets.token_hex(3)
                seenp.add(pid)
                new_plans.append({"id": pid, "name": name, "price": price, "role": int(tier["role"]),
                                  "days": max(1, min(3650, days))})
        new_pass_color = None
        if "pass_color" in b:
            raw_color = str(b.get("pass_color") or "").strip()
            if raw_color:
                if not re.fullmatch(r"#?[0-9a-fA-F]{6}", raw_color):
                    raise ApiError(400, "The pass post colour should look like #ff5599.")
                new_pass_color = int(raw_color.lstrip("#"), 16)
        c["enabled"] = bool(b.get("enabled", True))
        c["tiers"] = new_tiers
        c["tiers_set"] = True
        c["seller_role"] = new_role
        if new_pass_color is not None:
            c["pass_color"] = new_pass_color
        if "robux_enabled" in b:
            c["robux_enabled"] = bool(b.get("robux_enabled"))
        if "limiteds_enabled" in b:
            c["limiteds_enabled"] = bool(b.get("limiteds_enabled"))
        try:
            fee = float(str(b.get("mm_fee_percent") if b.get("mm_fee_percent") is not None else 2).replace("%", "").strip())
        except (TypeError, ValueError):
            raise ApiError(400, "The middleman fee must be a number.")
        c["mm_fee_percent"] = max(0.0, min(100.0, fee))
        c["ticket_category"] = to_id(b["ticket_category"]) if b.get("ticket_category") else 0
        c["mm_ping_role"] = to_id(b["mm_ping_role"]) if b.get("mm_ping_role") else 0
        if "max_listings" in b:
            try:
                max_listings = int(b.get("max_listings") or 0)
            except (TypeError, ValueError):
                raise ApiError(400, "Max listings must be a whole number.")
            c["max_listings"] = max(0, min(500, max_listings))
        try:
            wdays = int(b.get("warranty_days") if b.get("warranty_days") is not None else 3)
        except (TypeError, ValueError):
            raise ApiError(400, "Warranty days must be a whole number.")
        c["warranty_days"] = max(0, min(365, wdays))
        methods = [x for x in (b.get("payout_methods") or []) if x in proxy.METHODS]
        if not methods:
            raise ApiError(400, "Keep at least one payout method on.")
        c["payout_methods"] = methods
        for k in ("instructions_dm", "poison_warning", "payout_welcome", "ticket_warning",
                  "pass_text", "pass_line"):
            c[k] = str(b.get(k) or "")[:4000]
        if new_plans is not None:
            sc = shop.cfg(g.id)
            drop_roles = old_roles | tier_roles
            keep = [p for p in sc["subs"] if int(p.get("role") or 0) not in drop_roles]
            sc["subs"] = keep + new_plans
        store.save()
        try:
            await robuxshop.refresh_panel(g)
            await robuxshop.refresh_stock(g)
            await limiteds.refresh_panel(g)
            await limiteds.refresh_stock(g)
            await proxy.refresh_pass_post(g)
        except Exception:
            pass
        return web.json_response(proxy_json(g))

    @routes.post("/api/guilds/{gid}/proxy/test-panel")
    async def proxy_test_panel(request):
        g = ctrl.guild(request.match_info["gid"])
        owner = g.get_member(g.owner_id) or bot.get_user(g.owner_id)
        if owner is None:
            raise ApiError(404, "Couldn't find the server owner.")
        try:
            await owner.send(view=proxy.proxy_panel_view(g.id, owner.id, test=True))
        except discord.HTTPException:
            raise ApiError(400, "Couldn't DM the owner. Their DMs may be closed.")
        return ok()

    @routes.post("/api/guilds/{gid}/proxy/test-ticket")
    async def proxy_test_ticket(request):
        g = ctrl.guild(request.match_info["gid"])
        owner = g.get_member(g.owner_id)
        if owner is None:
            raise ApiError(400, "The server owner isn't in the server cache.")
        channel, problem = await proxy.open_test_ticket(g, owner)
        if problem:
            raise ApiError(400, problem)
        return web.json_response({"ok": True, "channel": str(channel.id)})

    @routes.post("/api/guilds/{gid}/proxy/pass-panel")
    async def proxy_pass_panel(request):
        g = ctrl.guild(request.match_info["gid"])
        if not proxy.seller_plans(g.id):
            raise ApiError(400, "Add a pass plan on this tab first.")
        channel = ctrl.text_channel((await body_of(request)).get("channel_id"))
        try:
            await proxy.post_pass_post(g, channel)
        except discord.Forbidden:
            raise ApiError(403, f"The bot can't post in #{channel.name}.")
        return ok()

    def vouch_json(g):
        d = vouch.panel_data(g.id)
        sm = tickets.rating_summary(g.id)

        def who(uid):
            if not uid:
                return "manual"
            mem = g.get_member(uid) or bot.get_user(uid)
            return mem.display_name if mem else str(uid)
        return {"channel": str(d["channel"]) if d["channel"] else "",
                "counts": [{"user": who(r["user"]), "count": r["count"], "average": r["average"]} for r in d["counts"]],
                "recent": [{"for": who(v["for"]), "from": who(v["from"]), "stars": v["stars"], "text": v["text"],
                            "order": v["order"], "at": v["at"], "amount": v.get("amount") or 0,
                            "manual": bool(v.get("manual"))} for v in d["recent"]],
                "ratings": {"average": sm["average"], "count": sm["count"], "asked": sm["asked"],
                            "staff": [{"user": who(int(sid)), "average": v["average"], "count": v["count"]}
                                      for sid, v in sm["staff"].items()]}}

    @routes.get("/api/guilds/{gid}/vouch")
    async def vouch_get(request):
        return web.json_response(vouch_json(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/vouch")
    async def vouch_put(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        vouch.cfg(g.id)["channel"] = to_id(b["channel"]) if b.get("channel") else 0
        store.save()
        return web.json_response(vouch_json(g))

    @routes.post("/api/guilds/{gid}/vouch/add")
    async def vouch_add(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        mode = str(b.get("mode") or "server")
        if mode not in ("server", "person"):
            raise ApiError(400, "pick server or specific person.")
        count = int_in(b, "count", 1, 500, "number of vouches")
        raw_amount = str(b.get("amount") or "").strip()
        amount = vouch.parse_amount(raw_amount) if raw_amount else 0
        if amount is None:
            raise ApiError(400, "amount must be a dollar amount like 50 or 50.00.")

        def user_id(key, label, required=False):
            raw = str(b.get(key) or "").strip()
            found = re.search(r"\d{15,25}", raw)
            if not found:
                if required or raw:
                    raise ApiError(400, f"enter a valid {label}.")
                return 0
            return int(found.group())

        target_id = int(g.owner_id or 0) if mode == "server" else user_id("target_id", "person user id", True)
        buyer_id = user_id("buyer_id", "buyer user id")
        added, total, problem = await vouch.add_manual_vouches(
            g, target_id, buyer_id, count, amount, str(b.get("text") or ""))
        if problem:
            raise ApiError(400, problem)
        return web.json_response({**vouch_json(g), "added": len(added), "total_spend": total})

    def assistant_json():
        users = []
        for uid, e in spending.assistant_users().items():
            u = bot.get_user(int(uid))
            users.append({"id": str(uid), "name": u.display_name if u else str(uid),
                          "by": str(e.get("by") or ""), "at": e.get("at") or 0})
        users.sort(key=lambda r: -float(r["at"]))
        return {"emoji": spending.assistant_cfg().get("emoji") or "👑", "users": users}

    @routes.get("/api/guilds/{gid}/assistant")
    async def assistant_get(request):
        return web.json_response(assistant_json())

    @routes.put("/api/guilds/{gid}/assistant")
    async def assistant_put(request):
        b = await body_of(request)
        old = spending.assistant_users()
        new = {}
        for raw in b.get("users") or []:
            try:
                uid = int(str(raw).strip())
            except (TypeError, ValueError):
                continue
            if uid <= 0:
                continue
            prev = old.get(str(uid)) or {}
            new[str(uid)] = {"by": int(prev.get("by") or 0), "at": float(prev.get("at") or time.time())}
        store.data["assistant_users"] = new
        spending.assistant_cfg()["emoji"] = (str(b.get("emoji") or "").strip()[:64] or "👑")
        store.save()
        return web.json_response(assistant_json())

    def robuxshop_json(g):
        d = robuxshop.panel_data(g.id)

        def who(uid):
            mem = g.get_member(uid) or bot.get_user(uid)
            return mem.display_name if mem else str(uid)
        d["panel_channel"] = str(d["panel_channel"]) if d["panel_channel"] else ""
        d["stock_channel"] = str(d["stock_channel"]) if d["stock_channel"] else ""
        d["log_channel"] = str(d["log_channel"]) if d.get("log_channel") else ""
        rc = robuxshop.cfg(g.id)

        def rwhere(cid, mid):
            if not mid:
                return "not posted yet"
            ch = g.get_channel(int(cid)) if cid else None
            return f"posted in #{ch.name}" if ch is not None else "posted (channel gone)"
        d["panel_where"] = rwhere(rc.get("panel_channel"), rc.get("panel_message"))
        d["stock_where"] = rwhere(rc.get("stock_channel"), rc.get("stock_message"))
        d["orders"] = [{**o, "user": who(o["user"]),
                        "url": f"https://discord.com/channels/{g.id}/{o['channel']}"} for o in d["orders"]]
        return d

    @routes.get("/api/guilds/{gid}/robuxshop")
    async def robuxshop_get(request):
        return web.json_response(robuxshop_json(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/robuxshop")
    async def robuxshop_put(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        c = robuxshop.cfg(g.id)
        new_post_color = c.get("post_color")
        if "post_color" in b:
            raw_color = str(b.get("post_color") or "").strip()
            if raw_color:
                if not re.fullmatch(r"#?[0-9a-fA-F]{6}", raw_color):
                    raise ApiError(400, "The robux post colour should look like #ff5599.")
                new_post_color = int(raw_color.lstrip("#"), 16)
            else:
                new_post_color = None
        try:
            rate = round(float(str(b.get("rate") or "0").replace("$", "").replace(",", "")), 2)
        except ValueError:
            raise ApiError(400, "The rate isn't a number.")
        if rate < 0:
            raise ApiError(400, "The rate can't be negative.")
        c["rate"] = rate
        try:
            c["stock"] = max(0, int(b.get("stock") or 0))
        except (TypeError, ValueError):
            raise ApiError(400, "The stock isn't a whole number.")
        raw = b.get("presets")
        if isinstance(raw, str):
            raw = raw.split(",")
        presets = []
        for p in (raw or []):
            try:
                n = int(float(str(p).replace(",", "").strip()))
            except (TypeError, ValueError):
                continue
            if n > 0 and n not in presets:
                presets.append(n)
        if len(presets) > 10:
            raise ApiError(400, "Ten preset amounts is the most.")
        if presets:
            c["presets"] = presets
        c["note"] = str(b.get("note") or "")[:2000]
        if "panel_channel" in b:
            c["panel_channel"] = to_id(b["panel_channel"]) if b.get("panel_channel") else 0
        if "stock_channel" in b:
            c["stock_channel"] = to_id(b["stock_channel"]) if b.get("stock_channel") else 0
        if "log_channel" in b:
            c["log_channel"] = to_id(b["log_channel"]) if b.get("log_channel") else 0
        if "max_tickets" in b:
            try:
                c["max_tickets"] = max(0, min(25, int(b.get("max_tickets") or 0)))
            except (TypeError, ValueError):
                raise ApiError(400, "The ticket limit isn't a whole number.")
        if "post_style" in b:
            pv = str(b.get("post_style") or "").lower()
            c["post_style"] = pv if pv in ("global", "buttons", "dropdown") else "global"
        if "post_color" in b:
            c["post_color"] = new_post_color
        if "panel_title" in b:
            c["panel_title"] = str(b.get("panel_title") or "").strip()[:256]
        if "stock_title" in b:
            c["stock_title"] = str(b.get("stock_title") or "").strip()[:256]
        store.save()
        await robuxshop.refresh_stock(g)
        await robuxshop.refresh_panel(g)
        return web.json_response(robuxshop_json(g))

    @routes.post("/api/guilds/{gid}/robuxshop/panel")
    async def robuxshop_panel(request):
        g = ctrl.guild(request.match_info["gid"])
        if not float(robuxshop.cfg(g.id).get("rate") or 0) > 0:
            raise ApiError(400, "Set a rate first.")
        channel = ctrl.text_channel((await body_of(request)).get("channel_id"))
        try:
            await robuxshop.post_panel(g, channel)
        except discord.Forbidden:
            raise ApiError(403, f"The bot can't post in #{channel.name}.")
        return ok()

    @routes.post("/api/guilds/{gid}/robuxshop/stock")
    async def robuxshop_stock(request):
        g = ctrl.guild(request.match_info["gid"])
        channel = ctrl.text_channel((await body_of(request)).get("channel_id"))
        try:
            await robuxshop.post_stock(g, channel)
        except discord.Forbidden:
            raise ApiError(403, f"The bot can't post in #{channel.name}.")
        return ok()

    @routes.post("/api/guilds/{gid}/robuxshop/addstock")
    async def robuxshop_addstock(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        try:
            amount = int(b.get("amount") or 0)
        except (TypeError, ValueError):
            raise ApiError(400, "The amount isn't a whole number.")
        if amount <= 0:
            raise ApiError(400, "Add at least 1 robux.")
        c = robuxshop.cfg(g.id)
        c["stock"] = int(c.get("stock") or 0) + amount
        store.save()
        await robuxshop.refresh_stock(g)
        await robuxshop.refresh_panel(g)
        return web.json_response(robuxshop_json(g))

    def limiteds_json(g):
        d = limiteds.panel_data(g.id)

        def who(uid):
            if not uid:
                return ""
            mem = g.get_member(uid) or bot.get_user(uid)
            return mem.display_name if mem else str(uid)
        d["panel_channel"] = str(d["panel_channel"]) if d["panel_channel"] else ""
        d["stock_channel"] = str(d["stock_channel"]) if d["stock_channel"] else ""
        d["log_channel"] = str(d["log_channel"]) if d.get("log_channel") else ""
        lc = limiteds.cfg(g.id)

        def lwhere(cid, mid):
            if not mid:
                return "not posted yet"
            ch = g.get_channel(int(cid)) if cid else None
            return f"posted in #{ch.name}" if ch is not None else "posted (channel gone)"
        d["panel_where"] = lwhere(lc.get("panel_channel"), lc.get("panel_message"))
        d["stock_where"] = lwhere(lc.get("stock_channel"), lc.get("stock_message"))
        d["orders"] = [{**o, "user": who(o["user"]),
                        "url": f"https://discord.com/channels/{g.id}/{o['channel']}"} for o in d["orders"]]
        return d

    @routes.get("/api/guilds/{gid}/limiteds")
    async def limiteds_get(request):
        return web.json_response(limiteds_json(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/limiteds")
    async def limiteds_put(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        c = limiteds.cfg(g.id)
        new_post_color = c.get("post_color")
        if "post_color" in b:
            raw_color = str(b.get("post_color") or "").strip()
            if raw_color:
                if not re.fullmatch(r"#?[0-9a-fA-F]{6}", raw_color):
                    raise ApiError(400, "The limiteds post colour should look like #ff5599.")
                new_post_color = int(raw_color.lstrip("#"), 16)
            else:
                new_post_color = None
        try:
            rate = round(float(str(b.get("rap_rate") if b.get("rap_rate") is not None else c["rap_rate"]).replace("$", "").replace(",", "")), 2)
        except (TypeError, ValueError, AttributeError):
            raise ApiError(400, "The RAP rate isn't a number.")
        if rate < 0:
            raise ApiError(400, "The RAP rate can't be negative.")
        c["rap_rate"] = rate
        if "show_rate" in b:
            c["show_rate"] = bool(b.get("show_rate"))
        try:
            mins = int(b.get("reserve_minutes") if b.get("reserve_minutes") is not None else c["reserve_minutes"])
        except (TypeError, ValueError):
            raise ApiError(400, "The reserve time isn't a whole number.")
        c["reserve_minutes"] = max(1, min(1440, mins))
        if b.get("note") is not None:
            c["note"] = str(b.get("note") or "")[:2000]
        if "panel_channel" in b:
            c["panel_channel"] = to_id(b["panel_channel"]) if b.get("panel_channel") else 0
        if "stock_channel" in b:
            c["stock_channel"] = to_id(b["stock_channel"]) if b.get("stock_channel") else 0
        if "log_channel" in b:
            c["log_channel"] = to_id(b["log_channel"]) if b.get("log_channel") else 0
        if "max_tickets" in b:
            try:
                c["max_tickets"] = max(0, min(25, int(b.get("max_tickets") or 0)))
            except (TypeError, ValueError):
                raise ApiError(400, "The ticket limit isn't a whole number.")
        if "post_style" in b:
            pv = str(b.get("post_style") or "").lower()
            c["post_style"] = pv if pv in ("global", "buttons", "dropdown") else "global"
        if "post_color" in b:
            c["post_color"] = new_post_color
        if "panel_title" in b:
            c["panel_title"] = str(b.get("panel_title") or "").strip()[:256]
        if "stock_title" in b:
            c["stock_title"] = str(b.get("stock_title") or "").strip()[:256]
        store.save()
        await limiteds.refresh_listings_rap(g.id)
        await limiteds.refresh_stock(g)
        await limiteds.refresh_panel(g)
        return web.json_response(limiteds_json(g))

    @routes.post("/api/guilds/{gid}/limiteds/panel")
    async def limiteds_panel(request):
        g = ctrl.guild(request.match_info["gid"])
        channel = ctrl.text_channel((await body_of(request)).get("channel_id"))
        try:
            await limiteds.post_panel(g, channel)
        except discord.Forbidden:
            raise ApiError(403, f"The bot can't post in #{channel.name}.")
        return ok()

    @routes.post("/api/guilds/{gid}/limiteds/stock")
    async def limiteds_stock(request):
        g = ctrl.guild(request.match_info["gid"])
        channel = ctrl.text_channel((await body_of(request)).get("channel_id"))
        try:
            await limiteds.post_stock(g, channel)
        except discord.Forbidden:
            raise ApiError(403, f"The bot can't post in #{channel.name}.")
        return ok()

    @routes.post("/api/guilds/{gid}/limiteds/add")
    async def limiteds_add(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        mt = re.search(r"(\d{3,})", str(b.get("asset_id") or ""))
        if not mt:
            raise ApiError(400, "That asset id doesn't work.")
        asset_id = int(mt.group(1))
        mode = "manual" if str(b.get("price_mode") or "auto").lower() == "manual" else "auto"
        try:
            price_usd = round(float(str(b.get("price_usd") or "0").replace("$", "").replace(",", "")), 2)
        except ValueError:
            raise ApiError(400, "The price isn't a number.")
        if mode == "manual" and price_usd <= 0:
            raise ApiError(400, "A manual price needs to be more than $0.")
        if limiteds.listing_of(g.id, asset_id) is not None:
            raise ApiError(400, "That item is already listed.")
        info = await limiteds.fetch_item(asset_id)
        if info is None:
            raise ApiError(400, "Couldn't find that item. Check the asset id.")
        limiteds.add_listing(g.id, info, mode, price_usd)
        await limiteds.refresh_stock(g)
        await limiteds.refresh_panel(g)
        return web.json_response(limiteds_json(g))

    @routes.post("/api/guilds/{gid}/limiteds/remove")
    async def limiteds_remove(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        try:
            asset_id = int(str(b.get("asset_id") or "0").strip())
        except ValueError:
            raise ApiError(400, "That asset id doesn't work.")
        if not limiteds.remove_listing(g.id, asset_id):
            raise ApiError(400, "That item isn't listed, or it's reserved mid-sale.")
        await limiteds.refresh_stock(g)
        await limiteds.refresh_panel(g)
        return web.json_response(limiteds_json(g))

    def bundles_json(g):
        d = bundles.panel_data(g.id)
        d["panel_channel"] = str(d["panel_channel"]) if d["panel_channel"] else ""
        return d

    @routes.get("/api/guilds/{gid}/bundles")
    async def bundles_get(request):
        return web.json_response(bundles_json(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/bundles")
    async def bundles_put(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        c = bundles.cfg(g.id)
        c["enabled"] = bool(b.get("enabled", True))
        if "max_tickets" in b:
            try:
                c["max_tickets"] = max(0, min(25, int(b.get("max_tickets") or 0)))
            except (TypeError, ValueError):
                raise ApiError(400, "The ticket limit isn't a whole number.")
        if "panel_channel" in b:
            c["panel_channel"] = to_id(b["panel_channel"]) if b.get("panel_channel") else 0
        if "panel_title" in b:
            c["panel_title"] = str(b.get("panel_title") or "").strip()[:256]
        if "post_color" in b:
            raw_color = str(b.get("post_color") or "").strip()
            if raw_color:
                if not re.fullmatch(r"#?[0-9a-fA-F]{6}", raw_color):
                    raise ApiError(400, "The bundles post colour should look like #ff5599.")
                c["post_color"] = int(raw_color.lstrip("#"), 16)
            else:
                c["post_color"] = None
        if "bundles" in b:
            old = {x["id"]: x for x in c.get("bundles", [])}
            new = []
            for i, x in enumerate((b.get("bundles") or [])[:25], 1):
                try:
                    robux = int(float(str(x.get("robux") or "0").replace(",", "")))
                except (TypeError, ValueError):
                    raise ApiError(400, f"Bundle {i}: the robux amount isn't a whole number.")
                mt = re.search(r"(\d{3,})", str(x.get("asset_id") or ""))
                if robux <= 0 or not mt:
                    raise ApiError(400, f"Bundle {i} needs robux and a limited item id.")
                try:
                    disc = round(float(str(x.get("discount") or "0").replace("%", "")), 2)
                except (TypeError, ValueError):
                    raise ApiError(400, f"Bundle {i}: the discount isn't a number.")
                if not 0 <= disc < 100:
                    raise ApiError(400, f"Bundle {i}: the discount has to be 0-99%.")
                bid = str(x.get("id") or "")
                if bid not in old:
                    bid = bundles._new_id({y["id"] for y in new} | set(old))
                new.append({"id": bid, "name": str(x.get("name") or "").strip()[:80] or "bundle",
                            "robux": robux, "asset_id": int(mt.group(1)), "discount": disc,
                            "active": bool(x.get("active", True))})
            c["bundles"] = new
        store.save()
        await bundles.refresh_panel(g)
        return web.json_response(bundles_json(g))

    @routes.post("/api/guilds/{gid}/bundles/panel")
    async def bundles_panel(request):
        g = ctrl.guild(request.match_info["gid"])
        if not bundles.bundles(g.id):
            raise ApiError(400, "Add a bundle first.")
        channel = ctrl.text_channel((await body_of(request)).get("channel_id"))
        try:
            await bundles.post_panel(g, channel)
        except discord.Forbidden:
            raise ApiError(403, f"The bot can't post in #{channel.name}.")
        return ok()

    def giftcards_json(g):
        d = giftcards.panel_data(g.id)

        def who(uid):
            mem = g.get_member(uid) or bot.get_user(uid)
            return mem.display_name if mem else str(uid)
        d["codes"] = [{**x, "buyer_name": who(x["buyer"]),
                       "redeemed_name": who(x["redeemed_by"]) if x.get("redeemed_by") else ""} for x in d["codes"]]
        return d

    @routes.get("/api/guilds/{gid}/giftcards")
    async def giftcards_get(request):
        return web.json_response(giftcards_json(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/giftcards")
    async def giftcards_put(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        c = giftcards.cfg(g.id)
        c["enabled"] = bool(b.get("enabled", True))
        try:
            c["expiry_days"] = max(0, min(int(b.get("expiry_days") or 0), 3650))
        except (TypeError, ValueError):
            raise ApiError(400, "The expiry days isn't a whole number.")
        if "max_tickets" in b:
            try:
                c["max_tickets"] = max(0, min(25, int(b.get("max_tickets") or 0)))
            except (TypeError, ValueError):
                raise ApiError(400, "The ticket limit isn't a whole number.")
        raw = b.get("presets")
        if isinstance(raw, str):
            raw = raw.split(",")
        presets = []
        for p in (raw or []):
            try:
                n = round(float(str(p).replace("$", "").replace(",", "").strip()), 2)
            except (TypeError, ValueError):
                continue
            if n > 0 and n not in presets:
                presets.append(n)
        if len(presets) > 10:
            raise ApiError(400, "Ten preset amounts is the most.")
        if presets:
            c["presets"] = presets
        store.save()
        return web.json_response(giftcards_json(g))

    @routes.post("/api/guilds/{gid}/giftcards/revoke")
    async def giftcards_revoke(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        code = str(b.get("code") or "").strip()
        x = next((y for y in giftcards.codes(g.id) if y["code"] == code), None)
        if x is None:
            raise ApiError(404, "That code doesn't exist.")
        if x.get("redeemed_by"):
            raise ApiError(400, "That code was already redeemed.")
        giftcards.codes(g.id).remove(x)
        store.save()
        return web.json_response(giftcards_json(g))

    def auctions_json(g):
        d = auctions.panel_data(g.id)
        d["channel"] = str(d["channel"]) if d["channel"] else ""
        return d

    @routes.get("/api/guilds/{gid}/auctions")
    async def auctions_get(request):
        return web.json_response(auctions_json(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/auctions")
    async def auctions_put(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        c = auctions.cfg(g.id)
        c["enabled"] = bool(b.get("enabled", True))
        try:
            c["default_duration_hours"] = max(1, min(720, float(b.get("default_duration_hours") or 24)))
        except (TypeError, ValueError):
            raise ApiError(400, "The default duration isn't a number.")
        try:
            c["default_min_increment"] = max(0, round(float(b.get("default_min_increment") or 1), 2))
        except (TypeError, ValueError):
            raise ApiError(400, "The default increment isn't a number.")
        try:
            c["pay_window_hours"] = max(1, min(720, float(b.get("pay_window_hours") or 24)))
        except (TypeError, ValueError):
            raise ApiError(400, "The pay window isn't a number.")
        if "channel" in b:
            c["channel"] = to_id(b["channel"]) if b.get("channel") else 0
        store.save()
        return web.json_response(auctions_json(g))

    @routes.post("/api/guilds/{gid}/auctions/start")
    async def auctions_start(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        c = auctions.cfg(g.id)
        mt = re.search(r"(\d{3,})", str(b.get("asset_id") or ""))
        if not mt:
            raise ApiError(400, "That asset id doesn't work.")
        asset_id = int(mt.group(1))
        try:
            start_price = round(float(str(b.get("start_price") or "0").replace("$", "").replace(",", "")), 2)
            inc = round(float(str(b.get("min_increment") or c.get("default_min_increment") or 1).replace("$", "").replace(",", "")), 2)
            hours = float(b.get("duration_hours") or c.get("default_duration_hours") or 24)
        except (TypeError, ValueError):
            raise ApiError(400, "The prices and duration have to be numbers.")
        if start_price <= 0 or inc <= 0 or hours <= 0 or hours > 720:
            raise ApiError(400, "The starting price, increment and duration have to be more than 0 (max 720 hours).")
        l = limiteds.listing_of(g.id, asset_id)
        if l is None or l.get("status") != "available":
            raise ApiError(400, "That item isn't listed as available right now.")
        channel = ctrl.text_channel(b.get("channel_id")) or g.get_channel(c.get("channel") or 0)
        if channel is None:
            raise ApiError(400, "Pick a channel for the auction.")
        a = {"id": auctions._new_id({x["id"] for x in auctions.auctions(g.id)}), "asset_id": asset_id,
             "name": l["name"], "rap": int(l.get("rap") or 0), "start_price": start_price,
             "min_inc": inc, "ends_at": time.time() + hours * 3600, "channel": channel.id,
             "message": 0, "bids": [], "status": "live", "winner": None, "winner_order": None,
             "pay_until": 0, "offered_to": []}
        l["status"] = "auction"
        auctions.auctions(g.id).append(a)
        store.save()
        try:
            msg = await channel.send(view=auctions.auction_view(g, a))
            a["message"] = msg.id
            store.save()
        except discord.Forbidden:
            raise ApiError(403, f"The bot can't post in #{channel.name}.")
        await limiteds.refresh_stock(g)
        await limiteds.refresh_panel(g)
        return web.json_response(auctions_json(g))

    @routes.post("/api/guilds/{gid}/auctions/end")
    async def auctions_end(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        a = auctions.auction_of(g.id, str(b.get("id") or ""))
        if a is None or a.get("status") != "live":
            raise ApiError(400, "No live auction with that id.")
        await auctions.end_auction(g, a)
        return web.json_response(auctions_json(g))

    @routes.post("/api/guilds/{gid}/auctions/cancel")
    async def auctions_cancel(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        a = auctions.auction_of(g.id, str(b.get("id") or ""))
        if a is None or a.get("status") != "live":
            raise ApiError(400, "No live auction with that id.")
        a["status"] = "cancelled"
        l = limiteds.listing_of(g.id, int(a["asset_id"]))
        if l is not None and l.get("status") == "auction":
            l["status"] = "available"
        store.save()
        await auctions.refresh_message(g, a)
        await limiteds.refresh_stock(g)
        await limiteds.refresh_panel(g)
        return web.json_response(auctions_json(g))

    def leveling_json(g):
        d = leveling.panel_data(g.id)

        def who(uid):
            mem = g.get_member(uid) or bot.get_user(uid)
            return mem.display_name if mem else str(uid)
        d["top"] = [{**t, "name": who(t["user"])} for t in d["top"]]
        return d

    @routes.get("/api/guilds/{gid}/leveling")
    async def leveling_get(request):
        return web.json_response(leveling_json(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/leveling")
    async def leveling_put(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        c = leveling.cfg(g.id)
        c["enabled"] = bool(b.get("enabled", True))
        try:
            c["xp_per_message"] = max(0, min(1000, int(b.get("xp_per_message") or 0)))
            c["message_cooldown"] = max(0, min(86400, int(b.get("message_cooldown") or 0)))
            c["xp_per_dollar"] = max(0, min(10000, int(b.get("xp_per_dollar") or 0)))
        except (TypeError, ValueError):
            raise ApiError(400, "The xp numbers have to be whole numbers.")
        if "levels" in b:
            seen, new = set(), []
            for i, lv in enumerate((b.get("levels") or [])[:20], 1):
                try:
                    xp = int(lv.get("xp") or 0)
                except (TypeError, ValueError):
                    raise ApiError(400, f"Level {i}: the xp isn't a whole number.")
                if xp <= 0 or xp in seen:
                    raise ApiError(400, f"Level {i}: the xp has to be more than 0 and different from the others.")
                seen.add(xp)
                new.append({"xp": xp, "role": to_id(lv["role"]) if lv.get("role") else None,
                            "reward": str(lv.get("reward") or "")[:300]})
            c["levels"] = sorted(new, key=lambda x: x["xp"])
        store.save()
        return web.json_response(leveling_json(g))

    def watches_json(g):
        d = watches.panel_data(g.id)
        d["alert_channel"] = str(d["alert_channel"]) if d["alert_channel"] else ""

        def who(uid):
            mem = g.get_member(uid) or bot.get_user(uid)
            return mem.display_name if mem else str(uid)
        d["watches"] = [{**w, "user_name": who(w["user"])} for w in d["watches"]]
        return d

    @routes.get("/api/guilds/{gid}/watches")
    async def watches_get(request):
        return web.json_response(watches_json(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/watches")
    async def watches_put(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        c = watches.cfg(g.id)
        c["enabled"] = bool(b.get("enabled", True))
        c["dm_alerts"] = bool(b.get("dm_alerts", True))
        try:
            c["default_drop_pct"] = max(1, min(99, float(b.get("default_drop_pct") or 10)))
            c["cooldown_hours"] = max(0, min(720, float(b.get("cooldown_hours") or 24)))
            c["max_per_user"] = max(1, min(25, int(b.get("max_per_user") or 5)))
        except (TypeError, ValueError):
            raise ApiError(400, "The watch numbers have to be numbers.")
        if "alert_channel" in b:
            c["alert_channel"] = to_id(b["alert_channel"]) if b.get("alert_channel") else 0
        store.save()
        return web.json_response(watches_json(g))

    @routes.post("/api/guilds/{gid}/watches/remove")
    async def watches_remove(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        ws = watches.watches(g.id)
        before = len(ws)
        ws[:] = [w for w in ws if not (str(w["user"]) == str(b.get("user") or "")
                                       and int(w["asset_id"]) == int(b.get("asset_id") or 0)
                                       and w["kind"] == str(b.get("kind") or ""))]
        if len(ws) == before:
            raise ApiError(404, "That watch doesn't exist anymore.")
        store.save()
        return web.json_response(watches_json(g))

    def blacklist_json(g):
        def who(uid):
            mem = g.get_member(uid) or bot.get_user(uid)
            return mem.display_name if mem else str(uid)
        entries = [{"user": uid, "name": who(int(uid)), "reason": e.get("reason", ""),
                    "by": who(e["by"]) if e.get("by") else "", "at": e.get("at", 0)}
                   for uid, e in tickets.blacklist(g.id).items()]
        entries.sort(key=lambda x: -float(x["at"] or 0))
        return {"entries": entries}

    @routes.get("/api/guilds/{gid}/blacklist")
    async def blacklist_get(request):
        return web.json_response(blacklist_json(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/blacklist")
    async def blacklist_put(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        old = tickets.blacklist(g.id)
        new = {}
        for e in (b.get("entries") or [])[:200]:
            try:
                uid = int(str(e.get("user") or "").strip())
            except ValueError:
                continue
            prev = old.get(str(uid)) or {}
            new[str(uid)] = {"reason": str(e.get("reason") or "")[:300],
                             "by": int(prev.get("by") or 0),
                             "at": float(prev.get("at") or time.time())}
        old.clear()
        old.update(new)
        store.save()
        return web.json_response(blacklist_json(g))

    @routes.post("/api/guilds/{gid}/tickets/{cid}/close")
    async def tickets_close(request):
        g = ctrl.guild(request.match_info["gid"])
        channel = g.get_channel(to_id(request.match_info["cid"]))
        if channel is None or tickets.ticket_of(channel) is None:
            raise ApiError(404, "That ticket is already closed.")
        asyncio.create_task(tickets.close_ticket(channel, g.me, "Closed from the control panel"))
        return ok()

    def aimod_json(g):
        c = copy.deepcopy(aimod.cfg(g.id))
        c["alert_channel"] = str(c["alert_channel"]) if c["alert_channel"] else ""
        c["ping_role"] = str(c["ping_role"]) if c["ping_role"] else ""
        c["ignored_channels"] = [str(x) for x in c["ignored_channels"]]
        c["category_names"] = aimod.CATEGORIES
        c["status"] = {k: v for k, v in aimod.status.items()}
        c["queued"] = len(aimod._queues.get(g.id, ()))
        c["has_key"] = bool(ai.read_key(mod.BASE_DIR))
        c["chat_model"] = ai.config(store).get("model", "")
        c["modlog_set"] = bool(mt.cfg(g.id)["modlog"].get("channel"))
        return c

    @routes.get("/api/guilds/{gid}/aimod")
    async def aimod_get(request):
        return web.json_response(aimod_json(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/aimod")
    async def aimod_put(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        c = aimod.cfg(g.id)
        c["enabled"] = bool(b.get("enabled"))
        c["sensitivity"] = b.get("sensitivity") if b.get("sensitivity") in ("low", "medium", "high") else "medium"
        c["categories"] = {k: bool((b.get("categories") or {}).get(k, True)) for k in aimod.CATEGORIES}
        c["alert_channel"] = to_id(b["alert_channel"]) if b.get("alert_channel") else None
        c["ping_role"] = to_id(b["ping_role"]) if b.get("ping_role") else None
        c["auto_delete"] = bool(b.get("auto_delete"))
        c["check_staff"] = bool(b.get("check_staff"))
        c["ignored_channels"] = [to_id(x) for x in b.get("ignored_channels") or []]
        c["model"] = str(b.get("model") or "").strip()[:100]
        if c["enabled"]:
            if not ai.read_key(mod.BASE_DIR):
                c["enabled"] = False
                raise ApiError(400, "Add your Anthropic API key in the kitty AI tab first.")
            if not c["alert_channel"] and not mt.cfg(g.id)["modlog"].get("channel"):
                c["enabled"] = False
                raise ApiError(400, "Pick a channel for alerts (or set up the mod log channel first).")
        store.save()
        return web.json_response(aimod_json(g))

    def verify_json(g):
        c = copy.deepcopy(verify.cfg(g.id))
        for k in ("role", "channel", "log_channel"):
            c[k] = str(c[k]) if c[k] else ""
        c["staff_roles"] = [str(r) for r in c["staff_roles"]]
        for q in c.get("questions", []):
            for o in q.get("options", []):
                o["roles"] = [str(r) for r in o.get("roles") or []]
        role = g.get_role(int(c["role"])) if c["role"] else None
        c["role_name"] = role.name if role else None
        c["role_too_high"] = bool(role and role.position >= g.me.top_role.position)
        c["everyone_hidden"] = not g.default_role.permissions.view_channel
        c["pillow"] = verify.captcha_image("ABCDE") is not None
        c["waiting"] = []
        for uid, info in verify.pending(g.id).items():
            mem = g.get_member(int(uid))
            if mem:
                c["waiting"].append({"id": uid, "name": mem.display_name, "avatar": mem.display_avatar.url, "joined": info["joined"]})
        c["waiting"].sort(key=lambda x: -x["joined"])
        return c

    @routes.get("/api/guilds/{gid}/verify")
    async def verify_get(request):
        return web.json_response(verify_json(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/verify")
    async def verify_put(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        c = verify.cfg(g.id)
        c["enabled"] = bool(b.get("enabled"))
        c["role"] = to_id(b["role"]) if b.get("role") else None
        c["channel"] = to_id(b["channel"]) if b.get("channel") else None
        c["log_channel"] = to_id(b["log_channel"]) if b.get("log_channel") else None
        c["staff_roles"] = [to_id(r) for r in b.get("staff_roles") or []][:20]
        c["after_verify"] = bool(b.get("after_verify"))
        raw_tab = str(b.get("tab_color") or "").strip()
        if raw_tab:
            if not re.fullmatch(r"#?[0-9a-fA-F]{6}", raw_tab):
                raise ApiError(400, "The verification tab colour should look like #ff5599.")
            c["tab_color"] = "#" + raw_tab.lstrip("#").lower()
        else:
            c["tab_color"] = ""
        for k, hi in (("kick_after", 10080), ("min_account_days", 3650)):
            try:
                c[k] = max(0, min(int(b.get(k) or 0), hi))
            except (TypeError, ValueError):
                raise ApiError(400, "Numbers only, please.")
        p = b.get("panel") or {}
        for k in ("title", "description", "color", "button_label", "button_emoji", "button_style"):
            c["panel"][k] = str(p.get(k) or "")[:4000 if k == "description" else 256]
        bs = str(c["panel"].get("button_style") or "success").strip().lower()
        c["panel"]["button_style"] = bs if bs in ("primary", "secondary", "success", "danger") else "success"
        if "questions" in b:
            qs = []
            for i, q in enumerate((b.get("questions") or [])[:5], 1):
                title = str(q.get("title") or "").strip()[:200]
                if not title:
                    raise ApiError(400, f"Question {i} needs a title.")
                opts, seen = [], set()
                for j, o in enumerate((q.get("options") or [])[:25], 1):
                    label = str(o.get("label") or "").strip()[:100]
                    if not label:
                        raise ApiError(400, f"Answer {j} in “{title}” needs a name.")
                    oid = re.sub(r"[^a-z0-9]", "", str(o.get("id") or "").lower())[:12] or secrets.token_hex(3)
                    while oid in seen:
                        oid = secrets.token_hex(3)
                    seen.add(oid)
                    opts.append({"id": oid, "label": label, "emoji": str(o.get("emoji") or "").strip()[:64],
                                 "description": str(o.get("description") or "").strip()[:100],
                                 "roles": [to_id(r) for r in o.get("roles") or []][:10]})
                if not opts:
                    raise ApiError(400, f"“{title}” needs at least one answer.")
                qid = re.sub(r"[^a-z0-9]", "", str(q.get("id") or "").lower())[:12] or secrets.token_hex(3)
                qs.append({"id": qid, "title": title, "multi": bool(q.get("multi")), "required": bool(q.get("required")), "options": opts})
            c["questions"] = qs
        if c["enabled"] and not c["role"]:
            c["enabled"] = False
            raise ApiError(400, "Pick the Verified role first (or use Quick setup).")
        store.save()
        if c["enabled"] and c["channel"]:
            try:
                for line in await verify.open_channel(g):
                    print(f"Verify ({g.name}): {verify.plain(g, line)}")
            except discord.HTTPException as e:
                print(f"Verify ({g.name}): couldn't open the verify channel: {e.text or e}")
        return web.json_response(verify_json(g))

    @routes.post("/api/guilds/{gid}/verify/setup")
    async def verify_setup(request):
        g = ctrl.guild(request.match_info["gid"])
        lock = bool((await body_of(request)).get("lock", True))
        try:
            done = await verify.setup_server(g, lock)
        except discord.Forbidden:
            raise ApiError(403, "The bot needs Manage Roles and Manage Channels (or Administrator) for the setup.")
        except discord.HTTPException as e:
            raise ApiError(400, f"Discord said no: {e.text or e}")
        return web.json_response({**verify_json(g), "done": done})

    @routes.post("/api/guilds/{gid}/verify/panel")
    async def verify_panel(request):
        g = ctrl.guild(request.match_info["gid"])
        channel = ctrl.text_channel((await body_of(request)).get("channel_id"))
        try:
            await channel.send(**verify.panel_message(g))
        except discord.Forbidden:
            raise ApiError(403, f"The bot can't post in #{channel.name}.")
        return ok()

    @routes.post("/api/guilds/{gid}/verify/member/{uid}")
    async def verify_member(request):
        g = ctrl.guild(request.match_info["gid"])
        mem = g.get_member(to_id(request.match_info["uid"]))
        if mem is None:
            raise ApiError(404, "They left the server.")
        problem = await verify.grant(mem, by=g.me)
        if problem:
            raise ApiError(400, problem)
        return web.json_response(verify_json(g))

    def helpers_json():
        out = []
        for uid in sorted(owners.helpers()):
            u = bot.get_user(uid) if ctrl.online else None
            out.append({"id": str(uid), "name": u.display_name if u else None, "username": u.name if u else None,
                        "avatar": u.display_avatar.url if u else None})
        return out

    @routes.get("/api/helpers")
    async def helpers_get(request):
        return web.json_response(helpers_json())

    @routes.put("/api/helpers")
    async def helpers_put(request):
        ids = []
        for raw in (await body_of(request)).get("ids") or []:
            uid = to_id(re.sub(r"[<@!>\s]", "", str(raw)))
            if uid not in ids:
                ids.append(uid)
        store.data["bot_helpers"] = ids[:25]
        store.save()
        print(f"Bot helpers updated: {ids}")
        return web.json_response(helpers_json())

    def emoji_url(tag):
        mt = re.fullmatch(r"<(a?):\w+:(\d+)>", tag or "")
        return f"https://cdn.discordapp.com/emojis/{mt.group(2)}.{'gif' if mt.group(1) else 'png'}" if mt else None

    def economy_json(g):
        c = copy.deepcopy(economy.cfg(g.id))
        c["channels"] = [str(x) for x in c["channels"]]
        c["shop"] = [{**it, "role": str(it["role"])} for it in c["shop"]]
        symbol = economy.sym(g)
        c["symbol"] = symbol
        c["symbol_url"] = emoji_url(symbol)
        c["emoji_missing"] = bool(re.fullmatch(r"<a?:\w+:(\d+)>", symbol)) and bot.get_emoji(int(re.findall(r"\d+", symbol)[-1])) is None
        rows = economy.top(g.id, 10)
        c["top"] = []
        for uid, bal in rows:
            mem = g.get_member(uid) or bot.get_user(uid)
            c["top"].append({"id": str(uid), "name": mem.display_name if mem else str(uid),
                             "avatar": mem.display_avatar.url if mem else None, "bal": bal})
        tot = economy.db().execute("SELECT COUNT(*), COALESCE(SUM(bal),0) FROM wallets WHERE guild=?", (g.id,)).fetchone()
        c["players"], c["total"] = tot
        return c

    @routes.get("/api/emojis")
    async def emojis_list(request):
        ctrl.require_online()
        return web.json_response([{"tag": str(e), "name": e.name, "url": str(e.url), "server": e.guild.name if e.guild else "App"}
                                  for e in bot.emojis][:400])

    PERM_GROUPS = [
        ("General", [
            ("view_channel", "View channels", ""),
            ("manage_channels", "Manage channels", "Create, edit and delete channels."),
            ("manage_roles", "Manage roles", "Create and edit roles below their own."),
            ("create_expressions", "Create emojis & stickers", ""),
            ("manage_expressions", "Manage emojis & stickers", "Edit or delete everyone's emojis and stickers."),
            ("view_audit_log", "View audit log", ""),
            ("view_guild_insights", "View server insights", ""),
            ("manage_webhooks", "Manage webhooks", "Webhooks can post as anyone. Only for people you trust."),
            ("manage_guild", "Manage server", "Change the server's name, region, invites, bots and more."),
        ]),
        ("Members", [
            ("create_instant_invite", "Create invites", ""),
            ("change_nickname", "Change own nickname", ""),
            ("manage_nicknames", "Manage nicknames", "Change other people's nicknames."),
            ("kick_members", "Kick members", ""),
            ("ban_members", "Ban members", ""),
            ("moderate_members", "Timeout members", ""),
        ]),
        ("Text", [
            ("send_messages", "Send messages", ""),
            ("send_messages_in_threads", "Send messages in threads", ""),
            ("create_public_threads", "Create public threads", ""),
            ("create_private_threads", "Create private threads", ""),
            ("embed_links", "Embed links", ""),
            ("attach_files", "Attach files", ""),
            ("add_reactions", "Add reactions", ""),
            ("external_emojis", "Use external emojis", ""),
            ("external_stickers", "Use external stickers", ""),
            ("mention_everyone", "Mention @everyone, @here and all roles", "Can ping the whole server."),
            ("manage_messages", "Manage messages", "Delete or pin other people's messages."),
            ("pin_messages", "Pin messages", ""),
            ("bypass_slowmode", "Bypass slowmode", ""),
            ("manage_threads", "Manage threads", ""),
            ("read_message_history", "Read message history", ""),
            ("send_tts_messages", "Send text-to-speech messages", ""),
            ("send_voice_messages", "Send voice messages", ""),
            ("send_polls", "Create polls", ""),
        ]),
        ("Voice", [
            ("connect", "Connect", ""),
            ("speak", "Speak", ""),
            ("stream", "Video & screen share", ""),
            ("use_soundboard", "Use soundboard", ""),
            ("use_external_sounds", "Use external sounds", ""),
            ("use_voice_activation", "Use voice activity", "Off = push-to-talk only."),
            ("priority_speaker", "Priority speaker", ""),
            ("mute_members", "Mute members", ""),
            ("deafen_members", "Deafen members", ""),
            ("move_members", "Move members", "Move or disconnect people from voice."),
            ("set_voice_channel_status", "Set voice channel status", ""),
        ]),
        ("Apps & events", [
            ("use_application_commands", "Use app commands", ""),
            ("use_embedded_activities", "Use activities", ""),
            ("use_external_apps", "Use external apps", ""),
            ("create_events", "Create events", ""),
            ("manage_events", "Manage events", ""),
        ]),
        ("Advanced", [
            ("administrator", "Administrator", "Every permission and bypasses all channel settings. Very dangerous."),
        ]),
    ]
    VALID_PERMS = set(getattr(discord.Permissions, "VALID_FLAGS", {}))
    PERM_GROUPS = [(g, [p for p in ps if p[0] in VALID_PERMS]) for g, ps in PERM_GROUPS]
    PERM_NAMES = [p[0] for _, ps in PERM_GROUPS for p in ps]

    def role_json(g, r):
        me = g.me
        problem = None
        if r.managed:
            problem = "Managed by Discord or an integration (a bot's role, booster role or linked role). It can't be edited."
        elif not r.is_default() and r >= me.top_role:
            problem = "This role is above (or is) the bot's highest role. Move the bot's role higher in Server Settings → Roles to edit it."
        hexc = lambda c: f"#{c.value:06x}" if c is not None and c.value else ""
        c2, c3 = getattr(r, "secondary_colour", None), getattr(r, "tertiary_colour", None)
        style_ = "holographic" if c3 is not None and c3.value else "gradient" if c2 is not None and c2.value else "solid"
        icon = r.display_icon
        return {"id": str(r.id), "name": r.name, "color": hexc(r.colour), "color2": hexc(c2), "style": style_,
                "hoist": r.hoist, "mentionable": r.mentionable, "position": r.position,
                "members": len(r.members), "managed": r.managed, "everyone": r.is_default(),
                "problem": problem, "perms": {p: bool(getattr(r.permissions, p, False)) for p in PERM_NAMES},
                "icon": icon.url if icon is not None and hasattr(icon, "url") else None,
                "emoji": icon if isinstance(icon, str) else None,
                "movable": problem is None and not r.is_default() and r.position < me.top_role.position}

    def roles_payload(g):
        me = g.me
        bp = me.guild_permissions
        return {
            "roles": [role_json(g, r) for r in sorted(g.roles, key=lambda r: r.position, reverse=True)],
            "groups": [{"name": n, "perms": [{"key": k, "label": l, "desc": d} for k, l, d in ps]} for n, ps in PERM_GROUPS],
            "bot_admin": bp.administrator,
            "bot_perms": {p: bool(getattr(bp, p, False)) for p in PERM_NAMES},
            "can_manage": bp.manage_roles or bp.administrator,
            "bot_role": me.top_role.name,
            "bot_position": me.top_role.position,
            "icons": "ROLE_ICONS" in g.features,
            "gradients": "ENHANCED_ROLE_COLORS" in g.features,
        }

    def parse_color(value):
        value = str(value or "").strip().lstrip("#")
        if not value:
            return discord.Colour.default()
        if not re.fullmatch(r"[0-9a-fA-F]{6}", value):
            raise ApiError(400, "Colors look like #ff5599.")
        return discord.Colour(int(value, 16))

    def perms_from(g, body, current=None):
        want = body.get("perms") or {}
        perms = discord.Permissions(current.value if current else 0)
        bp = g.me.guild_permissions
        missing = []
        for p in PERM_NAMES:
            if p not in want:
                continue
            on = bool(want[p])
            if on and not getattr(perms, p) and not bp.administrator and not getattr(bp, p, False):
                missing.append(p.replace("_", " "))
                continue
            setattr(perms, p, on)
        if missing:
            raise ApiError(400, "The bot can't give permissions it doesn't have itself: " + ", ".join(missing) +
                           ". Give the bot's role those permissions (or Administrator) first.")
        return perms

    HOLO = (11127295, 16759788, 16761760)

    def look_kwargs(g, b):
        kw = {"name": _txt(b.get("name"), 100) or "new role", "hoist": bool(b.get("hoist")),
              "mentionable": bool(b.get("mentionable"))}
        style_ = b.get("style") or "solid"
        if style_ != "solid" and "ENHANCED_ROLE_COLORS" not in g.features:
            raise ApiError(400, "Gradient and holographic colors need more server boosts (Discord's enhanced role styles).")
        if style_ == "holographic":
            kw.update(colour=discord.Colour(HOLO[0]), secondary_colour=discord.Colour(HOLO[1]), tertiary_colour=discord.Colour(HOLO[2]))
        elif style_ == "gradient":
            kw.update(colour=parse_color(b.get("color")), secondary_colour=parse_color(b.get("color2")), tertiary_colour=None)
        else:
            kw["colour"] = parse_color(b.get("color"))
            if "ENHANCED_ROLE_COLORS" in g.features:
                kw.update(secondary_colour=None, tertiary_colour=None)
        icon = b.get("icon") or {}
        if icon:
            if "ROLE_ICONS" not in g.features:
                raise ApiError(400, "Role icons need a server with boost level 2.")
            if icon.get("clear"):
                kw["display_icon"] = None
            elif icon.get("emoji"):
                kw["display_icon"] = str(icon["emoji"]).strip()[:32]
            elif icon.get("image"):
                try:
                    raw = base64.b64decode(str(icon["image"]).split(",", 1)[-1])
                except (ValueError, TypeError):
                    raise ApiError(400, "That image couldn't be read.")
                if len(raw) > 256 * 1024:
                    raise ApiError(400, "Role icons can be up to 256 KB.")
                kw["display_icon"] = raw
        return kw

    @routes.get("/api/guilds/{gid}/roles/{rid}/members")
    async def role_members(request):
        g = ctrl.guild(request.match_info["gid"])
        r = g.get_role(to_id(request.match_info["rid"]))
        if r is None:
            raise ApiError(404, "That role doesn't exist anymore.")
        people = sorted(r.members, key=lambda x: x.display_name.lower())
        return web.json_response({"total": len(people), "members": [
            {"id": str(x.id), "name": x.display_name, "username": x.name, "avatar": x.display_avatar.url, "bot": x.bot}
            for x in people[:500]]})

    @routes.get("/api/guilds/{gid}/member-search")
    async def member_search(request):
        g = ctrl.guild(request.match_info["gid"])
        q = (request.query.get("q") or "").strip().lower()
        if not q:
            return web.json_response([])
        out = []
        for x in g.members:
            if q in x.name.lower() or q in x.display_name.lower() or q == str(x.id):
                out.append({"id": str(x.id), "name": x.display_name, "username": x.name, "avatar": x.display_avatar.url})
                if len(out) >= 15:
                    break
        return web.json_response(out)

    @routes.post("/api/guilds/{gid}/roles/{rid}/members")
    async def role_member_add(request):
        g = ctrl.guild(request.match_info["gid"])
        r = editable_role(g, request.match_info["rid"])
        mem = g.get_member(to_id((await body_of(request)).get("user_id")))
        if mem is None:
            raise ApiError(404, "That person isn't in the server.")
        await mem.add_roles(r, reason="Added in the kitty app")
        return ok()

    @routes.delete("/api/guilds/{gid}/roles/{rid}/members/{uid}")
    async def role_member_remove(request):
        g = ctrl.guild(request.match_info["gid"])
        r = editable_role(g, request.match_info["rid"])
        mem = g.get_member(to_id(request.match_info["uid"]))
        if mem is None:
            raise ApiError(404, "That person isn't in the server.")
        await mem.remove_roles(r, reason="Removed in the kitty app")
        return ok()

    @routes.post("/api/guilds/{gid}/roles/{rid}/move")
    async def role_move(request):
        g = ctrl.guild(request.match_info["gid"])
        r = editable_role(g, request.match_info["rid"])
        if r.is_default():
            raise ApiError(400, "@everyone is always at the bottom.")
        try:
            pos = int((await body_of(request)).get("position"))
        except (TypeError, ValueError):
            raise ApiError(400, "Bad position.")
        top = g.me.top_role.position - 1
        if pos > top:
            raise ApiError(400, f"Roles can't go above the bot's role (@{g.me.top_role.name}). Move the bot's role higher in Discord first.")
        pos = max(1, pos)
        if pos != r.position:
            await r.edit(position=pos, reason="Moved in the kitty app")
            print(f"Panel: moved role @{r.name} to position {pos} in {g.name}.")
        return web.json_response({**roles_payload(g), "selected": str(r.id)})

    @routes.post("/api/guilds/{gid}/roles/{rid}/duplicate")
    async def role_duplicate(request):
        g = ctrl.guild(request.match_info["gid"])
        r = editable_role(g, request.match_info["rid"])
        if r.is_default():
            raise ApiError(400, "@everyone can't be duplicated.")
        kw = {"name": f"{r.name} (copy)"[:100], "colour": r.colour, "hoist": r.hoist, "mentionable": r.mentionable,
              "permissions": r.permissions, "reason": "Duplicated in the kitty app"}
        if getattr(r, "secondary_colour", None) is not None and "ENHANCED_ROLE_COLORS" in g.features:
            kw["secondary_colour"] = r.secondary_colour
            if getattr(r, "tertiary_colour", None) is not None:
                kw["tertiary_colour"] = r.tertiary_colour
        new = await g.create_role(**kw)
        try:
            await new.edit(position=max(1, min(r.position, g.me.top_role.position - 1)))
        except discord.HTTPException:
            pass
        return web.json_response({**roles_payload(g), "selected": str(new.id)})

    @routes.get("/api/guilds/{gid}/roles")
    async def roles_list(request):
        g = ctrl.guild(request.match_info["gid"])
        return web.json_response(roles_payload(g))

    @routes.post("/api/guilds/{gid}/roles")
    async def role_create(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        kw = look_kwargs(g, b)
        icon = kw.pop("display_icon", None)
        kw = {k: v for k, v in kw.items() if v is not None}
        try:
            r = await g.create_role(permissions=perms_from(g, b), reason="Created in the kitty app", **kw)
            if icon:
                await r.edit(display_icon=icon)
        except discord.Forbidden:
            raise ApiError(403, "The bot needs the Manage Roles permission to make roles.")
        print(f"Panel: created role @{r.name} in {g.name}.")
        return web.json_response({**roles_payload(g), "selected": str(r.id)})

    def editable_role(g, rid):
        r = g.get_role(to_id(rid))
        if r is None:
            raise ApiError(404, "That role doesn't exist anymore. Press refresh.")
        info = role_json(g, r)
        if info["problem"]:
            raise ApiError(400, info["problem"])
        return r

    @routes.put("/api/guilds/{gid}/roles/{rid}")
    async def role_edit(request):
        g = ctrl.guild(request.match_info["gid"])
        r = editable_role(g, request.match_info["rid"])
        b = await body_of(request)
        kwargs = {"permissions": perms_from(g, b, r.permissions)}
        if not r.is_default():
            kwargs.update(look_kwargs(g, b))
        try:
            await r.edit(reason="Edited in the kitty app", **kwargs)
        except discord.Forbidden:
            raise ApiError(403, "Discord says the bot can't edit this role. Its role needs Manage Roles and must be above this one.")
        print(f"Panel: edited role @{r.name} in {g.name}.")
        return web.json_response({**roles_payload(g), "selected": str(r.id)})

    @routes.delete("/api/guilds/{gid}/roles/{rid}")
    async def role_delete(request):
        g = ctrl.guild(request.match_info["gid"])
        r = editable_role(g, request.match_info["rid"])
        if r.is_default():
            raise ApiError(400, "@everyone can't be deleted.")
        name = r.name
        await r.delete(reason="Deleted in the kitty app")
        print(f"Panel: deleted role @{name} in {g.name}.")
        return web.json_response(roles_payload(g))

    @routes.get("/api/guilds/{gid}/games")
    async def games_get(request):
        g = ctrl.guild(request.match_info["gid"])
        return web.json_response({"off": [str(c) for c in store.guild(g.id).get("games_off", [])]})

    @routes.put("/api/guilds/{gid}/games")
    async def games_put(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        store.guild(g.id)["games_off"] = [to_id(x) for x in (b.get("off") or [])][:500]
        store.save()
        return web.json_response({"off": [str(c) for c in store.guild(g.id)["games_off"]]})

    @routes.get("/api/guilds/{gid}/economy")
    async def economy_get(request):
        return web.json_response(economy_json(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/economy")
    async def economy_put(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        c = economy.cfg(g.id)
        c["enabled"] = bool(b.get("enabled"))
        c["currency"] = str(b.get("currency") or "coins").strip()[:32]
        c["emoji"] = str(b.get("emoji") or "🪙").strip()[:100]
        nums = {"start": 10**9, "daily": 10**9, "streak_bonus": 10**9, "streak_max": 365, "work_min": 10**9, "work_max": 10**9,
                "work_cooldown": 10080, "min_bet": 10**9, "edge": 50}
        for k, hi in nums.items():
            try:
                c[k] = max(0, min(int(b.get(k, c[k]) or 0), hi))
            except (TypeError, ValueError):
                raise ApiError(400, f"{k.replace('_', ' ')} must be a number.")
        ch = b.get("chat") or {}
        try:
            c["chat"] = {"enabled": bool(ch.get("enabled")), "min": max(0, int(ch.get("min") or 0)),
                         "max": max(0, int(ch.get("max") or 0)), "cooldown": max(5, int(ch.get("cooldown") or 60))}
        except (TypeError, ValueError):
            raise ApiError(400, "Chat coin amounts must be numbers.")
        c["channels"] = [to_id(x) for x in b.get("channels") or []]
        shop = []
        for it in (b.get("shop") or [])[:25]:
            try:
                price = max(0, int(it.get("price") or 0))
            except (TypeError, ValueError):
                raise ApiError(400, "Shop prices must be numbers.")
            if it.get("role"):
                shop.append({"role": to_id(it["role"]), "price": price, "desc": str(it.get("desc") or "")[:100]})
        c["shop"] = shop
        store.save()
        return web.json_response(economy_json(g))

    @routes.post("/api/guilds/{gid}/economy/adjust")
    async def economy_adjust(request):
        g = ctrl.guild(request.match_info["gid"])
        b = await body_of(request)
        uid = to_id(b.get("user_id"))
        try:
            amount = int(b.get("amount"))
        except (TypeError, ValueError):
            raise ApiError(400, "Amount must be a number.")
        mode = b.get("mode")
        if mode == "set":
            economy.set_field(g.id, uid, bal=max(0, amount))
        elif mode in ("give", "take"):
            economy.add(g.id, uid, abs(amount) if mode == "give" else -abs(amount))
        else:
            raise ApiError(400, "Unknown action.")
        return web.json_response({**economy_json(g), "new_balance": economy.balance(g.id, uid)})

    @routes.post("/api/guilds/{gid}/economy/reset-user")
    async def economy_reset_user(request):
        g = ctrl.guild(request.match_info["gid"])
        uid = to_id((await body_of(request)).get("user_id"))
        economy.reset_user(g.id, uid)
        print(f"Economy: reset one wallet ({uid}) in {g.name} from the panel.")
        return web.json_response(economy_json(g))

    @routes.post("/api/guilds/{gid}/economy/reset")
    async def economy_reset(request):
        g = ctrl.guild(request.match_info["gid"])
        economy.reset(g.id)
        print(f"Economy reset in {g.name} from the panel.")
        return web.json_response(economy_json(g))

    def selfpurge_json(g):
        cfg = selfpurge.config(store, g.id)
        return {**cfg, "ignored_channels": [str(c) for c in cfg["ignored_channels"]],
                "pending": selfpurge.pending(store, g.id)}

    @routes.get("/api/guilds/{gid}/selfpurge")
    async def selfpurge_get(request):
        return web.json_response(selfpurge_json(ctrl.guild(request.match_info["gid"])))

    @routes.put("/api/guilds/{gid}/selfpurge")
    async def selfpurge_put(request):
        g = ctrl.guild(request.match_info["gid"])
        body = await body_of(request)
        cfg = selfpurge.config(store, g.id)
        try:
            minutes = int(body.get("minutes", cfg["minutes"]))
        except (TypeError, ValueError):
            raise ApiError(400, "The delay must be a number.")
        if not 1 <= minutes <= 60 * 24 * 7:
            raise ApiError(400, "The delay can be from 1 minute to 7 days.")
        cfg["minutes"] = minutes
        cfg["enabled"] = bool(body.get("enabled"))
        cfg["keep_embeds"] = bool(body.get("keep_embeds"))
        cfg["ignored_channels"] = [to_id(c) for c in body.get("ignored_channels") or []]
        if not cfg["enabled"]:
            selfpurge.forget_guild(store, g.id)
        store.save()
        return web.json_response(selfpurge_json(g))

    @routes.post("/api/guilds/{gid}/selfpurge/run")
    async def selfpurge_run(request):
        g = ctrl.guild(request.match_info["gid"])
        body = await body_of(request)
        try:
            limit = int(body.get("limit", 100))
        except (TypeError, ValueError):
            limit = 100
        limit = max(1, min(limit, 1000))
        keep_embeds = bool(body.get("keep_embeds"))
        target = str(body.get("channel_id") or "")
        channels = g.text_channels if target == "all" else [ctrl.text_channel(target)]
        total = 0
        for ch in channels:
            try:
                total += await selfpurge.purge_channel(bot, ch, limit, keep_embeds, "Self purge from the control panel")
            except discord.HTTPException as e:
                if target != "all":
                    raise ApiError(400, f"Stopped early: {e.text or e}")
        print(f"Self purge from the panel: deleted {total} bot messages in {g.name}.")
        return ok(deleted=total)

    LINK_RE = re.compile(r"discord(?:app)?\.com/channels/(\d+|@me)/(\d+)/(\d+)")
    IMG_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp")

    def _url(value, label):
        value = str(value or "").strip()
        if not value:
            return None
        if not re.match(r"https?://\S+$", value):
            raise ApiError(400, f"The {label} must be a link starting with http:// or https://")
        return value[:2000]

    def _txt(value, limit):
        return str(value or "").strip()[:limit]

    def build_container(data: dict):
        if not isinstance(data, dict):
            return None
        accent = str(data.get("accent") or "").lstrip("#")
        accent_value = None
        if accent:
            try:
                accent_value = int(accent, 16)
            except ValueError:
                raise ApiError(400, "Accent colour must be a hex code like #e0569c.")
        blocks = []
        for b in (data.get("blocks") or [])[:10]:
            if not isinstance(b, dict):
                continue
            text = str(b.get("text") or "")
            if len(text) > 4000:
                raise ApiError(400, "Each text block can have at most 4000 characters.")
            if text.strip():
                blocks.append((text, bool(b.get("separator"))))
        if not blocks:
            return None
        total = sum(len(t) for t, _ in blocks)
        if total > 4000:
            raise ApiError(400, f"Containers can have at most 4000 characters of text in total (this one has {total}).")
        container = discord.ui.Container(accent_colour=accent_value)
        for i, (text, sep) in enumerate(blocks):
            container.add_item(discord.ui.TextDisplay(text))
            if sep and i < len(blocks) - 1:
                container.add_item(discord.ui.Separator())
        view = discord.ui.LayoutView(timeout=None)
        view.add_item(container)
        return view

    def container_to_spec(msg):
        for comp in (msg.components or []):
            if getattr(comp, "type", None) != discord.ComponentType.container:
                continue
            accent = getattr(comp, "accent_colour", None)
            accent_hex = ""
            if accent is not None:
                value = accent.value if isinstance(accent, discord.Colour) else int(accent)
                accent_hex = f"#{value:06x}"
            blocks = []
            for child in (getattr(comp, "children", None) or []):
                if getattr(child, "type", None) == discord.ComponentType.text_display:
                    blocks.append({"text": getattr(child, "content", "") or "", "separator": False})
                elif getattr(child, "type", None) == discord.ComponentType.separator and blocks:
                    blocks[-1]["separator"] = True
            return {"accent": accent_hex, "blocks": blocks}
        return None

    def embed_dict_to_container(data: dict) -> dict:
        data = data or {}
        blocks = []

        def add(text):
            text = str(text or "").strip()
            if text:
                blocks.append({"text": text[:4000], "separator": False})

        author = data.get("author") or {}
        if author.get("name"):
            add(f"**{author['name']}**")
        title = str(data.get("title") or "").strip()
        if title:
            url = str(data.get("url") or "").strip()
            add(f"## [{title}]({url})" if url else f"## {title}")
        add(data.get("description"))
        for f in (data.get("fields") or [])[:25]:
            name, value = str(f.get("name") or ""), str(f.get("value") or "")
            if name or value:
                add(f"**{name}**\n{value}" if name else value)
        if data.get("image"):
            add(f"![]({data['image']})")
        footer = data.get("footer") or {}
        if footer.get("text"):
            add(f"-# {footer['text']}")
        color = str(data.get("color") or "")
        return {"accent": color if re.fullmatch(r"#[0-9a-fA-F]{6}", color) else "", "blocks": blocks[:10]}

    async def message_from_link(link: str):
        ctrl.require_online()
        m = LINK_RE.search(str(link or ""))
        if not m:
            raise ApiError(400, "Paste a message link (right-click a message → Copy Message Link).")
        channel = bot.get_channel(int(m.group(2)))
        if channel is None or not hasattr(channel, "fetch_message"):
            raise ApiError(404, "The bot can't see that channel.")
        try:
            return await channel.fetch_message(int(m.group(3)))
        except discord.NotFound:
            raise ApiError(404, "That message doesn't exist anymore.")
        except discord.Forbidden:
            raise ApiError(403, "The bot can't read that channel.")

    def embed_to_editor(e: discord.Embed) -> dict:
        return {
            "title": e.title or "", "url": e.url or "", "description": e.description or "",
            "color": f"#{e.color.value:06x}" if e.color else "",
            "timestamp": bool(e.timestamp),
            "author": {"name": e.author.name or "", "url": e.author.url or "", "icon": e.author.icon_url or ""},
            "fields": [{"name": f.name, "value": f.value, "inline": f.inline} for f in e.fields],
            "thumbnail": e.thumbnail.url or "", "image": e.image.url or "",
            "footer": {"text": e.footer.text or "", "icon": e.footer.icon_url or ""},
        }

    @routes.post("/api/embeds/send")
    async def embed_send(request):
        body = await body_of(request)
        content = _txt(body.get("content"), 2000)
        spec = body.get("container") or {}
        view = build_container(spec)
        if view is not None and content:
            blocks = [{"text": content, "separator": True}] + list(spec.get("blocks") or [])
            view = build_container({**spec, "blocks": blocks})
        if not content and view is None:
            raise ApiError(400, "The container is empty. Add a text block first.")
        edit = body.get("edit_link")
        try:
            if edit:
                msg = await message_from_link(edit)
                if msg.author.id != bot.user.id:
                    raise ApiError(400, "The bot can only edit its own messages.")
                if view is not None:
                    await msg.edit(embeds=[], view=view)
                else:
                    await msg.edit(content=content, embeds=[])
                return ok(url=msg.jump_url, edited=True)
            channel = ctrl.text_channel(body.get("channel_id"))
            if view is not None:
                msg = await channel.send(view=view)
            else:
                msg = await channel.send(content=content)
            return ok(url=msg.jump_url, link=msg.jump_url)
        except discord.Forbidden:
            raise ApiError(403, "The bot isn't allowed to post there (it needs Send Messages).")
        except discord.HTTPException as e:
            raise ApiError(400, f"Discord rejected the container: {e.text or e}")

    @routes.post("/api/embeds/load")
    async def embed_load(request):
        msg = await message_from_link((await body_of(request)).get("link"))
        spec = container_to_spec(msg)
        converted = False
        if spec is None and msg.embeds:
            spec = embed_dict_to_container(embed_to_editor(msg.embeds[0]))
            converted = True
        return web.json_response({
            "own": msg.author.id == bot.user.id,
            "guild_id": str(msg.guild.id) if msg.guild else None,
            "channel_id": str(msg.channel.id),
            "content": msg.content,
            "container": spec,
            "converted": converted,
        })

    @routes.get("/api/embeds/templates")
    async def embed_templates(request):
        out = {}
        for name, data in store.data.get("embed_templates", {}).items():
            if isinstance(data, dict) and "container" not in data and isinstance(data.get("embed"), dict):
                out[name] = {"content": str(data.get("content") or ""),
                             "container": embed_dict_to_container(data["embed"])}
            else:
                out[name] = data
        return web.json_response(out)

    @routes.put("/api/embeds/templates")
    async def embed_template_save(request):
        body = await body_of(request)
        name = _txt(body.get("name"), 60)
        if not name:
            raise ApiError(400, "Give the template a name.")
        data = body.get("data")
        if not isinstance(data, dict):
            raise ApiError(400, "Nothing to save.")
        container = data.get("container")
        templates = store.data.setdefault("embed_templates", {})
        if name not in templates and len(templates) >= 100:
            raise ApiError(400, "You can save up to 100 templates.")
        templates[name] = {"content": _txt(data.get("content"), 2000),
                           "container": container if isinstance(container, dict) else {}}
        store.save()
        return ok()

    @routes.post("/api/embeds/templates/delete")
    async def embed_template_delete(request):
        store.data.setdefault("embed_templates", {}).pop(_txt((await body_of(request)).get("name"), 60), None)
        store.save()
        return ok()

    async def history(channel):
        out = []
        async for m in channel.history(limit=40):
            out.append({
                "id": str(m.id),
                "author": m.author.display_name,
                "author_id": str(m.author.id),
                "avatar": m.author.display_avatar.url,
                "bot": m.author.bot,
                "content": m.clean_content,
                "time": m.created_at.timestamp(),
                "embeds": [
                    {"title": e.title, "description": e.description, "image": e.image.url if e.image else None}
                    for e in m.embeds
                ],
                "attachments": [
                    {"name": a.filename, "url": a.url, "image": (a.content_type or "").startswith("image/")}
                    for a in m.attachments
                ],
            })
        out.reverse()
        return out

    def user_json(user, server=None):
        return {
            "id": str(user.id),
            "name": user.display_name,
            "username": user.name,
            "avatar": user.display_avatar.url,
            "server": server,
        }

    async def resolve_user(raw_id):
        ctrl.require_online()
        user_id = to_id(raw_id)
        user = bot.get_user(user_id)
        if user is None:
            try:
                user = await bot.fetch_user(user_id)
            except discord.NotFound:
                raise ApiError(404, "Couldn't find that user.")
        if user.bot:
            raise ApiError(400, "Bots can't DM other bots.")
        return user

    @routes.get("/api/dms")
    async def dm_list(request):
        ctrl.require_online()
        return web.json_response([
            {"id": str(d["id"]), "name": d.get("name"), "username": d.get("username"),
             "avatar": d.get("avatar"), "unread": d.get("unread", 0), "last": d.get("last")}
            for d in store.data.get("dms", [])
        ])

    @routes.get("/api/users/search")
    async def user_search(request):
        ctrl.require_online()
        q = request.query.get("q", "").strip().lower().lstrip("@")
        results = {}
        if not q:
            return web.json_response([])
        if q.isdigit() and len(q) >= 15:
            try:
                user = await resolve_user(q)
                results[user.id] = user_json(user)
            except ApiError:
                pass
        for g in bot.guilds:
            for m in g.members:
                if m.bot or m.id in results:
                    continue
                names = (m.name, m.display_name, getattr(m, "global_name", None) or "")
                if any(q in n.lower() for n in names):
                    results[m.id] = user_json(m, g.name)
                if len(results) >= 25:
                    break
        return web.json_response(list(results.values()))

    @routes.get("/api/dms/{uid}/messages")
    async def dm_messages(request):
        user = await resolve_user(request.match_info["uid"])
        channel = user.dm_channel or await user.create_dm()
        msgs = await history(channel)
        mod.mark_dm_read(user.id)
        return web.json_response({"channel": user.display_name, "user": user_json(user), "messages": msgs})

    @routes.post("/api/dms/{uid}/messages")
    async def dm_send(request):
        user = await resolve_user(request.match_info["uid"])
        content, view, files = build_message(await body_of(request))
        try:
            await deliver(user, content, view, files)
        except discord.Forbidden:
            raise ApiError(403, "Discord won't let the bot DM this person. They may have DMs from server members turned off, have blocked the bot, or not share a server with it.")
        mod.record_dm(user, incoming=False)
        return ok()

    @routes.delete("/api/dms/{uid}/messages/{mid}")
    async def dm_message_delete(request):
        user = await resolve_user(request.match_info["uid"])
        channel = user.dm_channel or await user.create_dm()
        return await delete_own(channel, request.match_info["mid"])

    app = web.Application(middlewares=[guard], client_max_size=40 * 1024 * 1024)
    app.add_routes(routes)
    return app


async def _main_two(ctrls, state, logs: LogBuffer, base_dir):
    base_dir = Path(base_dir)
    ctrl = _selected_controller()
    key = secrets.token_urlsafe(24)
    app = build_app(ctrl, key, base_dir / "panel.html")
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, HOST, PORT)
    reloading = os.environ.pop("KITTY_RELOAD", None) == "1"
    for attempt in range(40 if reloading else 1):
        try:
            await site.start()
            break
        except OSError:
            if attempt == (39 if reloading else 0):
                print(f"The bot is already running. Its control panel is at http://{HOST}:{PORT}")
                await runner.cleanup()
                return False
            await asyncio.sleep(0.25)
    print(f"Control panel: http://{HOST}:{PORT}")

    mod1 = ctrls[1].mod
    if autostart_supported() and not mod1.store.data.get("autostart_configured"):
        try:
            set_autostart(True, base_dir / "panel.py")
            print("The bot will now start automatically when you log in to Windows.")
        except OSError as e:
            print(f"Couldn't set up start-with-Windows: {e}")
        mod1.store.data["autostart_configured"] = True
        mod1.store.save()

    for slot in (1, 2):
        c = ctrls[slot]
        if slot_token(c.mod, slot):
            await c.start()
        else:
            print(f"No bot token yet for bot {slot}. Open the control panel and paste it in Settings.")

    await state.quit_event.wait()
    print("Reloading..." if state.reload else "Shutting down...")
    for slot in (1, 2):
        await ctrls[slot].stop()
    for slot in (1, 2):
        try:
            ctrls[slot].store.save()
        except Exception:
            pass
    await runner.cleanup()
    return state.reload


def relaunch(base_dir):
    import subprocess
    env = dict(os.environ, KITTY_RELOAD="1")
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen([sys.executable, str(Path(base_dir) / "panel.py")], cwd=str(base_dir), env=env, creationflags=flags,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)


def run_two():
    base_dir = Path(__file__).resolve().parent
    logs = install_logging(base_dir)
    registries = load_bot_copies(base_dir)
    _RUNTIME["bots"] = registries
    data = load_bots(base_dir, registries[1]["bot"].read_token())
    _RUNTIME["selected"] = data["active"] if data["active"] in (1, 2) else 1
    state = PanelState()
    ctrls = {}
    for slot in (1, 2):
        ctrls[slot] = Controller(registries[slot]["bot"], logs, slot=slot, state=state)
    _RUNTIME["ctrls"] = ctrls
    reload = False
    try:
        reload = asyncio.run(_main_two(ctrls, state, logs, base_dir))
    except KeyboardInterrupt:
        pass
    if reload:
        relaunch(base_dir)


if __name__ == "__main__":
    run_two()
