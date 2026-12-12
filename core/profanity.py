import re

ANYWHERE = [
    "fuck", "shit", "bitch", "cunt", "nigg", "fagg", "faggot", "motherf", "whore", "wank", "slutt",
    "dickhead", "cocksuck", "asshole", "pussies", "retard", "tranny", "trannie",
]

WHOLE = [
    "ass", "asses", "arse", "dick", "dicks", "cock", "cocks", "pussy", "slut", "sluts", "fag", "fags",
    "kike", "kikes", "spic", "spics", "chink", "chinks", "gook", "gooks", "coon", "coons", "beaner", "beaners",
    "wetback", "paki", "pakis", "raghead", "dyke", "dykes", "twat", "twats", "cum", "cumming", "porn", "porno",
    "rape", "raped", "rapist", "kys", "thot", "bastard", "bastards",
    "nudes", "nude", "sex", "sexy", "boobs", "tits", "titties", "penis", "vagina", "jizz", "dildo", "milf",
]

SAFE = ["shiitake", "scunthorpe", "penistone", "cockburn", "dickensian", "dickens", "matsushita", "shitsuke",
        "wankel", "bitcoin", "assassin", "classic"]

PHRASES = ["kill yourself", "kill urself", "kill your self", "go die", "neck yourself"]

LEET = str.maketrans({"0": "o", "1": "i", "!": "i", "|": "i", "3": "e", "4": "a", "@": "a", "5": "s", "$": "s",
                      "7": "t", "+": "t", "8": "b", "9": "g", "(": "c", "<": "c", "€": "e", "¡": "i"})

_whole_rx = re.compile(r"\b(" + "|".join(map(re.escape, sorted(WHOLE, key=len, reverse=True))) + r")\b")


def _variants(text: str):
    t = text.lower().translate(LEET)
    words_only = re.sub(r"[^a-z\s]", "", t)
    spaced = re.sub(r"[^a-z]+", " ", t)
    squashed = re.sub(r"(.)\1{2,}", r"\1", words_only)
    squashed2 = re.sub(r"(.)\1+", r"\1", words_only)
    joined = re.sub(r"\b(?:[a-z] ){2,}[a-z]\b", lambda mt: mt.group(0).replace(" ", ""), spaced)
    return t, words_only, spaced, squashed, squashed2, joined


def is_vulgar(text: str, extra_words=()) -> bool:
    if not text:
        return False
    if "*" in text or "#" in text:
        return any(is_vulgar(re.sub(r"[*#]", v, text), extra_words) for v in "aeiou") or \
            is_vulgar(re.sub(r"[*#]", "", text), extra_words)
    low = text.lower()
    for safe in SAFE:
        low = low.replace(safe, " ")
    t, words_only, spaced, squashed, squashed2, joined = _variants(low)
    blob = " ".join((words_only, squashed, squashed2, joined))
    nospace = re.sub(r"\s+", "", words_only)
    for w in ANYWHERE:
        if w in blob or (len(w) >= 5 and w in nospace):
            return True
    for v in (spaced, re.sub(r"(.)\1{2,}", r"\1", spaced), joined):
        if _whole_rx.search(v):
            return True
    for p in PHRASES:
        if p in spaced or p in re.sub(r"(.)\1{2,}", r"\1", spaced):
            return True
    for w in extra_words:
        w = str(w).lower().strip()
        if w and re.search(rf"(?<!\w){re.escape(w)}(?!\w)", spaced + " " + t):
            return True
    return False
