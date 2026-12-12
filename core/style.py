import contextvars
import re

DASH = "-" * 40
ENABLED = True
NEUTRAL = 0x2B2D31
ACCENT = 0xFF8FAB
current_command = contextvars.ContextVar("current_command", default=None)

OK, WARN, ERR = 0x4E9A6B, 0xC99A3B, 0xC0504A
_OK_IN = {OK, 0x57F287, 0x2ECC71, 0x43B581, 0x3BA55C, 0x23A55A}
_WARN_IN = {WARN, 0xF0B232, 0xFEE75C, 0xFAA61A, 0xF1C40F, 0xE67E22}
_ERR_IN = {ERR, 0xED4245, 0xE74C3C, 0xF04747, 0xDA373C}


def semantic(value) -> int:
    if value in _OK_IN:
        return OK
    if value in _WARN_IN:
        return WARN
    if value in _ERR_IN:
        return ERR
    return NEUTRAL

_PROTECT = re.compile(r"(<[^>\n]+>|https?://\S+|`[^`\n]*`|\[[^\]\n]*\]\([^)\n]*\))")
_LEAD_SYMBOLS = re.compile(r"^[^\w<`*]+\s*")

_EMO = (r"(?:[\U0001F000-\U0001FAFF\u2600-\u2604\u2607-\u27BF\u2B00-\u2BFF\u2300-\u23FF\u24C2\u3030\u303D\u3297\u3299]"
        r"(?:\uFE0F|\u200D|[\U0001F3FB-\U0001F3FF]|[\U0001F000-\U0001FAFF\u2600-\u27BF])*)")
_EMOJI_PREFIX = re.compile(r"(^|;\s|//\s|\|\s|·\s|\(\s?)" + _EMO + r"\s+(?=[\w<@#\[*`(]|$)")
_EMOJI_GAP = re.compile(r"(?<=[\w)])\s+" + _EMO + r"(?=\s*$)")


def strip_deco(line: str) -> str:
    line = _EMOJI_PREFIX.sub(lambda mt: mt.group(1), line)
    return _EMOJI_GAP.sub("", line)


def lower(text):
    if not text:
        return text
    out, quote = [], False
    for line in str(text).split("\n"):
        if quote or line.startswith(">>> "):
            quote = True
            out.append(line)
            continue
        if line.startswith("> "):
            out.append(line)
            continue
        parts = _PROTECT.split(line)
        line = "".join(p if i % 2 else strip_deco(p.lower()) for i, p in enumerate(parts))
        out.append(line.replace(" · ", " // ").replace(" • ", " // "))
    return "\n".join(out)


def label(name: str) -> str:
    if not name or name == "​":
        return name
    name = lower(_LEAD_SYMBOLS.sub("", name).strip()) or lower(name.strip())
    return name if name.endswith((";", ":")) else name + ";"
