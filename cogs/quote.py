import io
import re
import textwrap

import discord
from discord.ext import commands

try:
    from PIL import Image, ImageDraw, ImageFont, ImageOps
except ImportError:
    Image = None

m = None

W, H = 1200, 630
_fonts = {}


def font(kind, size):
    key = (kind, size)
    if key in _fonts:
        return _fonts[key]
    names = {
        "quote": ("georgiai.ttf", "Georgia Italic.ttf", "timesi.ttf", "LiberationSerif-Italic.ttf",
                  "DejaVuSerif-Italic.ttf", "DejaVuSerifCondensed-Italic.ttf"),
        "name": ("segoeui.ttf", "arial.ttf", "LiberationSans-Regular.ttf", "DejaVuSans.ttf"),
        "user": ("segoeuil.ttf", "arial.ttf", "LiberationSans-Regular.ttf", "DejaVuSans.ttf"),
    }[kind]
    f = None
    for n in names:
        try:
            f = ImageFont.truetype(n, size)
            break
        except OSError:
            continue
    if f is None:
        try:
            f = ImageFont.load_default(size=size)
        except TypeError:
            f = ImageFont.load_default()
    _fonts[key] = f
    return f


def tidy(text: str) -> str:
    text = re.sub(r"<a?:(\w+):\d+>", r":\1:", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[*_~`|>]{1,3}", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def fit_text(draw, text, box_w, box_h):
    for size in (64, 58, 52, 47, 42, 38, 34, 30, 27, 24, 21, 19):
        f = font("quote", size)
        avg = max(1, draw.textlength("abcdefghijklmnopqrstuvwxyz", font=f) / 26)
        width = max(8, int(box_w / avg))
        lines = []
        for para in text.split("\n"):
            lines += textwrap.wrap(para, width=width, break_long_words=True) or [""]
        while lines and any(draw.textlength(l, font=f) > box_w for l in lines):
            width -= 1
            if width < 8:
                break
            lines = []
            for para in text.split("\n"):
                lines += textwrap.wrap(para, width=width, break_long_words=True) or [""]
        line_h = int(size * 1.28)
        if len(lines) * line_h <= box_h:
            return f, lines, line_h
    f = font("quote", 19)
    line_h = 24
    keep = max(1, box_h // line_h)
    lines = textwrap.wrap(text.replace("\n", " "), width=int(box_w / 9))
    if len(lines) > keep:
        lines = lines[:keep]
        lines[-1] = lines[-1][: max(0, len(lines[-1]) - 1)] + "…"
    return f, lines, line_h


def render(avatar_bytes: bytes, text: str, display: str, username: str, color=False) -> io.BytesIO:
    img = Image.new("RGB", (W, H), (0, 0, 0))
    try:
        av = Image.open(io.BytesIO(avatar_bytes)).convert("RGB")
    except Exception:
        av = Image.new("RGB", (H, H), (60, 60, 60))
    av = ImageOps.fit(av, (H, H), Image.LANCZOS)
    if not color:
        av = ImageOps.grayscale(av).convert("RGB")
    fade = Image.linear_gradient("L").rotate(-90).resize((H, H))
    def curve(v):
        a = min(1.0, (v / 255) / 0.55)
        return int(255 * a * a * (3 - 2 * a))
    fade = fade.point(curve)
    img.paste(av, (0, 0), fade)

    d = ImageDraw.Draw(img)
    left = int(H * 0.86)
    box_w = W - left - 60
    f, lines, line_h = fit_text(d, f"“{text}”" if text else "…", box_w, H - 230)
    name_f, user_f = font("name", 30), font("user", 22)
    block = len(lines) * line_h + 30 + 36 + 28
    y = (H - block) // 2
    cx = left + box_w // 2
    for line in lines:
        d.text((cx, y), line, font=f, fill=(255, 255, 255), anchor="ma")
        y += line_h
    y += 30
    d.text((cx, y), f"- {display}", font=name_f, fill=(235, 235, 235), anchor="ma")
    y += 36
    d.text((cx, y), f"@{username}", font=user_f, fill=(140, 140, 140), anchor="ma")
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    buf.seek(0)
    return buf


async def find_message(ctx, ref: str):
    if ctx.message.reference and ctx.message.reference.message_id:
        r = ctx.message.reference.resolved
        if isinstance(r, discord.Message):
            return r
        return await ctx.channel.fetch_message(ctx.message.reference.message_id)
    if not ref:
        return None
    mt = re.search(r"channels/\d+/(\d+)/(\d+)", ref)
    if mt:
        ch = ctx.guild.get_channel_or_thread(int(mt.group(1)))
        if ch is None:
            return None
        return await ch.fetch_message(int(mt.group(2)))
    if re.fullmatch(r"\d{15,21}", ref):
        return await ctx.channel.fetch_message(int(ref))
    return None


class Quote(commands.Cog):
    def __init__(self, bot_module):
        global m
        m = bot_module
        self.bot = bot_module.bot

    @commands.command(name="quote", aliases=["q", "miq"])
    @commands.guild_only()
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def quote_cmd(self, ctx, *, args: str = ""):
        if Image is None:
            return await m.err(ctx, "the quote picture needs Pillow. run `pip install pillow` where the bot runs.", title="quote")
        parts = args.split()
        color = any(p.lower() in ("color", "colour", "c") for p in parts)
        ref = next((p for p in parts if p.lower() not in ("color", "colour", "c")), "")
        try:
            msg = await find_message(ctx, ref)
        except (discord.NotFound, discord.Forbidden):
            msg = None
        if msg is None:
            return await m.err(ctx, f"reply to a message with `{m.PREFIX}quote`, or give a message link.", title="quote")
        text = tidy(msg.clean_content)
        if not text:
            return await m.err(ctx, "that message has no text to quote.", title="quote")
        if len(text) > 600:
            text = text[:597].rstrip() + "…"
        author = msg.author
        async with ctx.typing():
            try:
                avatar = await author.display_avatar.replace(size=512, static_format="png").read()
            except discord.HTTPException:
                avatar = b""
            buf = await self.bot.loop.run_in_executor(
                None, render, avatar, text, author.display_name, author.name, color)
        file = discord.File(buf, filename="quote.png")
        try:
            await ctx.reply(file=file, mention_author=False)
        except discord.HTTPException:
            await ctx.send(file=file)
