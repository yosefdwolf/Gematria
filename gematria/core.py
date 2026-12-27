"""Hebrew text handling: normalization, gematria methods, cantillation breaks."""
import re
import unicodedata

LETTERS = "אבגדהוזחטיכלמנסעפצקרשת"
FINALS = {"ך": "כ", "ם": "מ", "ן": "נ", "ף": "פ", "ץ": "צ"}
_FOLD = str.maketrans(FINALS)

STANDARD = dict(zip(LETTERS, [*range(1, 10), *range(10, 100, 10), 100, 200, 300, 400]))
GADOL = {**STANDARD, "ך": 500, "ם": 600, "ן": 700, "ף": 800, "ץ": 900}
ORDINAL = {c: i for i, c in enumerate(LETTERS, 1)}
KATAN = {c: int(str(v)[0]) for c, v in STANDARD.items()}
ATBASH = {c: STANDARD[LETTERS[21 - i]] for i, c in enumerate(LETTERS)}

# name -> (letter table, whether final letters have their own values, description)
METHODS = {
    "standard": (STANDARD, "Mispar hechrechi: alef=1 to tav=400; final letters count as regular letters."),
    "gadol": (GADOL, "Mispar gadol: as standard, but final kaf/mem/nun/pe/tsadi = 500/600/700/800/900."),
    "ordinal": (ORDINAL, "Mispar siduri: position in the alphabet, alef=1 to tav=22."),
    "katan": (KATAN, "Mispar katan: standard values with zeros dropped (yod=1, kaf=2, kuf=1, tav=4)."),
    "atbash": (ATBASH, "Atbash: swap alef-tav, bet-shin, and so on, then take the standard value."),
}

_YIDDISH = str.maketrans({"װ": "וו", "ױ": "וי", "ײ": "יי"})
# Maqaf, paseq, sof pasuq and dashes separate words.
_SEPARATORS = re.compile(r"[\u05be\u05c0\u05c3\-\u2010-\u2015/,.;:!?()\[\]|\s]+")
# Vowels, cantillation, geresh/gershayim, quotes and invisible formatting are dropped.
_DROP = re.compile(r"[\u0591-\u05bd\u05bf\u05c1\u05c2\u05c4\u05c5\u05c7\u034f\u05f3\u05f4'\"`´‘’“”\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")


class InvalidHebrew(ValueError):
    pass


def fold(text: str) -> str:
    """Replace final letters with their regular forms."""
    return text.translate(_FOLD)


def plain_words(text: str) -> list[str]:
    """Bare consonants, word by word (final forms kept). Raises on non-Hebrew characters."""
    text = unicodedata.normalize("NFKD", text).translate(_YIDDISH)
    text = _DROP.sub("", _SEPARATORS.sub(" ", text))
    words = text.split()
    for ch in "".join(words):
        if ch not in STANDARD and ch not in FINALS:
            raise InvalidHebrew(
                f"Unsupported character {ch!r}. Write the word or name in Hebrew letters, e.g. שלום."
            )
    if not words:
        raise InvalidHebrew("No Hebrew letters found.")
    return words


def value(letters: str, method: str = "standard") -> int:
    table = METHODS[method][0]
    return sum(table.get(c) or table.get(FINALS.get(c, ""), 0) for c in letters)


def all_values(letters: str) -> dict[str, int]:
    return {m: value(letters, m) for m in METHODS}


def hebrew_numeral(n: int, punctuate: bool = True) -> str:
    """Write a number in Hebrew letters: 15 -> ט״ו, 5787 -> ה׳תשפ״ז."""
    if not 1 <= n <= 999_999:
        return ""
    thousands, rest = divmod(n, 1000)
    out = ""
    while rest >= 400:
        out, rest = out + "ת", rest - 400
    for v in (300, 200, 100):
        if rest >= v:
            out, rest = out + LETTERS[[*STANDARD.values()].index(v)], rest - v
    if rest in (15, 16):
        out += "טו" if rest == 15 else "טז"
    else:
        if rest >= 10:
            out, rest = out + LETTERS[8 + rest // 10], rest % 10
        if rest:
            out += LETTERS[rest - 1]
    if not punctuate:
        return (hebrew_numeral(thousands, False) if thousands else "") + out
    if len(out) == 1:
        out += "׳"
    elif out:
        out = out[:-1] + "״" + out[-1]
    return (hebrew_numeral(thousands, False) + "׳" if thousands else "") + out


# --- Cantillation -----------------------------------------------------------
# Lower number = stronger pause after the word. 6 = joined by a conjunctive
# accent, 7 = joined by a maqaf. These are the traditional ranks, simplified.
_PROSE = {
    "\u0591": 1,                                            # etnahta
    "\u0592": 2, "\u0593": 2, "\u0594": 2, "\u0595": 2,     # segol, shalshelet, zaqef
    "\u0596": 3,                                            # tipeha
    "\u0597": 4, "\u0598": 4, "\u05ae": 4, "\u0599": 4,     # revia, zarqa, pashta
    "\u059a": 4, "\u059b": 4,                               # yetiv, tevir
    "\u059c": 5, "\u059d": 5, "\u059e": 5, "\u059f": 5,     # geresh, gershayim, qarney para
    "\u05a0": 5, "\u05a1": 5,                               # telisha gedola, pazer
}
_POETIC = {
    "\u05ab": 1, "\u0591": 2, "\u0597": 3,                  # ole veyored, etnahta, revia
    "\u05ad": 4, "\u05ae": 4, "\u0593": 4,                  # dehi, zinor, shalshelet
    "\u05a1": 5,                                            # pazer
}
_LEGARMEH = {False: "\u05a3", True: "\u05a4\u05a8"}         # with a following paseq


def is_poetic(book: str, chapter: int, verse: int) -> bool:
    """Psalms, Proverbs and the poetry of Job use a different accent system."""
    if book in ("Psalms", "Proverbs"):
        return True
    if book != "Job":
        return False
    return (3, 2) <= (chapter, verse) <= (42, 6)


def break_after(word: str, poetic: bool) -> int:
    table = _POETIC if poetic else _PROSE
    if word.endswith("־"):
        return 7
    level = min((table[c] for c in word if c in table), default=6)
    if level == 6 and "׀" in word and any(a in word for a in _LEGARMEH[poetic]):
        level = 5
    return level


def is_complete_phrase(breaks: list[int], start: int, size: int) -> bool:
    """True when the accents group these words together: every pause inside the
    phrase is weaker than the pauses on both sides of it."""
    if size == 1:
        return True
    inner = min(breaks[start:start + size - 1])
    before = breaks[start - 1] if start else 0
    return inner > before and inner > breaks[start + size - 1]
