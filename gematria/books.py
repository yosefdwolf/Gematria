"""The 39 book divisions of Tanach in traditional Jewish order, and reference parsing."""
import re

from .core import InvalidHebrew, fold, plain_words, value

# English name, Hebrew name, section, source file name, other names
BOOKS = [
    ("Genesis", "בראשית", "Torah", "Genesis", "gen bereshit bereishit bereishis"),
    ("Exodus", "שמות", "Torah", "Exodus", "ex exod shemot shemos"),
    ("Leviticus", "ויקרא", "Torah", "Leviticus", "lev vayikra"),
    ("Numbers", "במדבר", "Torah", "Numbers", "num bamidbar bemidbar"),
    ("Deuteronomy", "דברים", "Torah", "Deuteronomy", "deut dt devarim"),
    ("Joshua", "יהושע", "Neviim", "Joshua", "josh yehoshua"),
    ("Judges", "שופטים", "Neviim", "Judges", "judg shoftim"),
    ("I Samuel", "שמואל א", "Neviim", "Samuel_1", "1sam isam 1shmuel ishmuel"),
    ("II Samuel", "שמואל ב", "Neviim", "Samuel_2", "2sam iisam 2shmuel iishmuel"),
    ("I Kings", "מלכים א", "Neviim", "Kings_1", "1kgs 1melachim imelachim"),
    ("II Kings", "מלכים ב", "Neviim", "Kings_2", "2kgs 2melachim iimelachim"),
    ("Isaiah", "ישעיהו", "Neviim", "Isaiah", "isa yeshayahu yeshaya ישעיה"),
    ("Jeremiah", "ירמיהו", "Neviim", "Jeremiah", "jer yirmiyahu yirmiya ירמיה"),
    ("Ezekiel", "יחזקאל", "Neviim", "Ezekiel", "ezek yechezkel"),
    ("Hosea", "הושע", "Neviim", "Hosea", "hos hoshea"),
    ("Joel", "יואל", "Neviim", "Joel", "yoel"),
    ("Amos", "עמוס", "Neviim", "Amos", ""),
    ("Obadiah", "עובדיה", "Neviim", "Obadiah", "obad ovadiah ovadia"),
    ("Jonah", "יונה", "Neviim", "Jonah", "yonah yona"),
    ("Micah", "מיכה", "Neviim", "Micah", "mic michah"),
    ("Nahum", "נחום", "Neviim", "Nahum", "nah nachum"),
    ("Habakkuk", "חבקוק", "Neviim", "Habakkuk", "hab chavakuk"),
    ("Zephaniah", "צפניה", "Neviim", "Zephaniah", "zeph tzefaniah tzefania"),
    ("Haggai", "חגי", "Neviim", "Haggai", "hag chaggai chagai"),
    ("Zechariah", "זכריה", "Neviim", "Zechariah", "zech zechariah zecharia"),
    ("Malachi", "מלאכי", "Neviim", "Malachi", "mal"),
    ("Psalms", "תהילים", "Ketuvim", "Psalms", "ps psalm tehillim tehilim תהלים"),
    ("Proverbs", "משלי", "Ketuvim", "Proverbs", "prov mishlei"),
    ("Job", "איוב", "Ketuvim", "Job", "iyov"),
    ("Song of Songs", "שיר השירים", "Ketuvim", "Song_of_Songs", "song songofsolomon shirhashirim"),
    ("Ruth", "רות", "Ketuvim", "Ruth", "rus"),
    ("Lamentations", "איכה", "Ketuvim", "Lamentations", "lam eichah eicha"),
    ("Ecclesiastes", "קהלת", "Ketuvim", "Ecclesiastes", "eccl kohelet koheles"),
    ("Esther", "אסתר", "Ketuvim", "Esther", "esth ester"),
    ("Daniel", "דניאל", "Ketuvim", "Daniel", "dan"),
    ("Ezra", "עזרא", "Ketuvim", "Ezra", ""),
    ("Nehemiah", "נחמיה", "Ketuvim", "Nehemiah", "neh nechemiah nechemia"),
    ("I Chronicles", "דברי הימים א", "Ketuvim", "Chronicles_1", "1chr idivreihayamim 1divreihayamim"),
    ("II Chronicles", "דברי הימים ב", "Ketuvim", "Chronicles_2", "2chr iidivreihayamim 2divreihayamim"),
]
SECTIONS = {"torah": "Torah", "neviim": "Neviim", "prophets": "Neviim", "ketuvim": "Ketuvim", "writings": "Ketuvim"}
HEBREW_NAMES = {b[0]: b[1] for b in BOOKS}


def _key(name: str) -> str:
    k = re.sub(r"[^a-z0-9א-ת]", "", fold(name.lower()))
    return re.sub(r"^(first|1st)", "1", re.sub(r"^(second|2nd)", "2", k))


_ALIASES: dict[str, str] = {}
for _en, _he, _, _file, _more in BOOKS:
    names = [_en, _he, *_more.split()]
    if _en.startswith("I"):
        num, _, base = _en.partition(" ")
        if num in ("I", "II"):
            names.append(f"{len(num)}{base}")
    for _n in names:
        _ALIASES[_key(_n)] = _en


def find_book(name: str) -> str:
    book = _ALIASES.get(_key(name))
    if not book:
        raise ValueError(f"Unknown book {name!r}. Use names like Genesis, Bereshit, I Samuel or בראשית.")
    return book


def find_section(name: str) -> str:
    section = SECTIONS.get(re.sub(r"[^a-z]", "", name.lower()))
    if not section:
        raise ValueError("section must be Torah, Neviim or Ketuvim.")
    return section


def _number(token: str) -> int:
    return int(token) if token.isdigit() else value("".join(plain_words(token)))


def parse_ref(ref: str) -> tuple[str, int, int | None, int | None]:
    """'Genesis 1:1', 'Genesis 1:1-5', 'Genesis 1', 'בראשית א:א' -> book, chapter, first, last."""
    n = r"(\d+|[א-ת\"'׳״]+)"
    m = re.fullmatch(rf"\s*(.+?)\s+{n}(?:\s*[:.,]\s*{n}(?:\s*[-–]\s*{n})?)?\s*", ref)
    if not m:
        raise ValueError("Could not read the reference. Use a form like Genesis 1:1, Genesis 1:1-5 or בראשית א:א.")
    book, chapter, first, last = m.groups()
    try:
        c, a, b = (_number(x) if x else None for x in (chapter, first, last))
    except InvalidHebrew as e:
        raise ValueError(str(e)) from None
    if a and b and b < a:
        raise ValueError("The verse range ends before it starts.")
    return find_book(book), c, a, b or a
