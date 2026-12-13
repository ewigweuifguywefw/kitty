import io

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    Image = None

ACCENT = {
    "discord": (255, 143, 171),
    "roblox": (255, 143, 171),
    "tiktok": (255, 143, 171),
    "instagram": (255, 143, 171),
    "twitch": (255, 143, 171),
    "youtube": (255, 143, 171),
    "x": (255, 143, 171),
    "steam": (255, 143, 171),
    "mourn": (255, 143, 171),
    "server": (255, 143, 171),
    "activity": (255, 143, 171),
}

PINK = (255, 143, 171)
BG = (11, 11, 12)
CARD = (20, 20, 22)
TILE = (30, 31, 34)
TEXT = (243, 243, 244)
MUTED = (163, 163, 171)
FAINT = (111, 111, 119)

_FONTS = {}
_BOLD_PATHS = (
    "C:/Windows/Fonts/consolab.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)
_REG_PATHS = (
    "C:/Windows/Fonts/consola.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)


def _font(size, bold=False):
    key = (size, bold)
    if key in _FONTS:
        return _FONTS[key]
    found = None
    for path in (_BOLD_PATHS if bold else _REG_PATHS):
        try:
            found = ImageFont.truetype(path, size)
            break
        except Exception:
            continue
    if found is None:
        found = ImageFont.load_default()
    _FONTS[key] = found
    return found


def _fit(draw, text, font, max_w):
    text = str(text)
    if draw.textlength(text, font=font) <= max_w:
        return text
    while text and draw.textlength(text + "…", font=font) > max_w:
        text = text[:-1]
    return text + "…"


def _open(data):
    if not data:
        return None
    try:
        im = Image.open(io.BytesIO(data))
        if getattr(im, "is_animated", False):
            im.seek(0)
        return im.convert("RGBA")
    except Exception:
        return None


def _cover(im, w, h):
    scale = max(w / im.width, h / im.height)
    nw, nh = max(1, int(im.width * scale)), max(1, int(im.height * scale))
    im = im.resize((nw, nh))
    x, y = (nw - w) // 2, (nh - h) // 2
    return im.crop((x, y, x + w, y + h))


def render(p, avatar_bytes=None, banner_bytes=None):
    w, h = 1280, 720
    accent = p.get("accent") or ACCENT.get(p.get("platform"), PINK)
    ring = p.get("ring") or accent
    img = Image.new("RGB", (w, h), BG)
    banner = _open(banner_bytes)
    if banner is not None:
        img.paste(_cover(banner, w, h).convert("RGB"), (0, 0))
        shade = Image.new("RGB", (w, h), (5, 5, 6))
        img = Image.blend(img, shade, 0.72)
    d = ImageDraw.Draw(img)
    for gx in range(24, w - 12, 30):
        for gy in range(24, h - 12, 30):
            d.ellipse([gx, gy, gx + 3, gy + 3], fill=(66, 42, 52))
    d.rounded_rectangle([6, 6, w - 7, h - 7], radius=26, outline=accent, width=3)

    label = p.get("label") or f"{p.get('platform', 'profile')} // profile"
    d.text((56, 44), str(label).lower(), font=_font(27), fill=MUTED)

    av = _open(avatar_bytes)
    cx, cy, r = 256, 330, 168
    d.ellipse([cx - r - 7, cy - r - 7, cx + r + 7, cy + r + 7], outline=ring, width=6)
    if av is not None:
        av = _cover(av, r * 2, r * 2)
        mask = Image.new("L", (r * 2, r * 2), 0)
        ImageDraw.Draw(mask).ellipse([0, 0, r * 2, r * 2], fill=255)
        img.paste(av, (cx - r, cy - r), mask)
        d = ImageDraw.Draw(img)
    else:
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=TILE)
        initial = str(p.get("display") or p.get("handle") or "?")[:1].lower()
        d.text((cx, cy), initial, font=_font(150, True), fill=accent, anchor="mm")

    x = 500
    display = _fit(d, p.get("display") or p.get("handle") or "?", _font(64, True), w - x - 56)
    d.text((x, 108), display, font=_font(64, True), fill=TEXT)
    handle_text = p.get("handle_text") or f"@{p.get('handle', '')}"
    d.text((x, 192), _fit(d, handle_text, _font(32), w - x - 56), font=_font(32), fill=MUTED)

    tags = [str(t) for t in (p.get("tags") or [])][:6]
    tx, ty = x, 248
    for tag in tags:
        tw = int(d.textlength(tag, font=_font(25, True))) + 36
        if tx + tw > w - 56:
            tx, ty = x, ty + 52
        d.rounded_rectangle([tx, ty, tx + tw, ty + 42], radius=21, fill=(48, 27, 35),
                            outline=accent, width=2)
        d.text((tx + tw // 2, ty + 21), tag, font=_font(25, True), fill=accent, anchor="mm")
        tx += tw + 12

    tiles = list(p.get("tiles") or [])[:6]
    grid_y = 330 if tags else 300
    cols = 3
    tw = (w - x - 56 - (cols - 1) * 16) // cols
    th = 118
    for i, tile in enumerate(tiles):
        value = tile[0] if len(tile) > 0 else ""
        name = tile[1] if len(tile) > 1 else ""
        dot = tile[2] if len(tile) > 2 else None
        sub = tile[3] if len(tile) > 3 else None
        bx = x + (i % cols) * (tw + 16)
        by = grid_y + (i // cols) * (th + 16)
        d.rounded_rectangle([bx, by, bx + tw, by + th], radius=16, fill=TILE)
        vx = bx + 22
        if dot:
            d.ellipse([vx, by + 24, vx + 18, by + 42], fill=tuple(dot))
            vx += 30
        d.text((vx, by + 14), _fit(d, value, _font(38, True), bx + tw - vx - 14),
               font=_font(38, True), fill=accent)
        d.text((bx + 22, by + 64), _fit(d, name, _font(24), tw - 36), font=_font(24), fill=MUTED)
        if sub:
            d.text((bx + 22, by + 92), _fit(d, sub, _font(20), tw - 36), font=_font(20), fill=FAINT)

    details = list(p.get("details") or [])[:3]
    dy = grid_y + ((len(tiles) + cols - 1) // cols) * (th + 16) + 6 if tiles else grid_y
    for name, value in details:
        if dy > h - 120:
            break
        line = f"{name}; {value}"
        d.text((x, dy), _fit(d, line, _font(26), w - x - 56), font=_font(26), fill=MUTED)
        dy += 40

    if p.get("left_note"):
        d.text((56, h - 58), str(p["left_note"]), font=_font(25), fill=FAINT)
    d.text((w - 56, h - 58), "~$ kitty", font=_font(25, True), fill=accent, anchor="ra")

    buf = io.BytesIO()
    img.save(buf, "PNG")
    buf.seek(0)
    return buf
