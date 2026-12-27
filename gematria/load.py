"""Build the Postgres index from data/tanach.tsv.gz. Safe to run on every boot:
it does nothing when the current version is already loaded."""
import gzip
import hashlib
import os
import pathlib
import time

import psycopg

from .books import BOOKS
from .core import METHODS, all_values, break_after, fold, is_complete_phrase, is_poetic, plain_words

DATA = pathlib.Path(__file__).resolve().parent.parent / "data" / "tanach.tsv.gz"
UNITS = {1: "one_word", 2: "two_words", 3: "three_words"}

SCHEMA = """
DROP TABLE IF EXISTS entries, verses, meta;
CREATE TABLE verses (
    id int PRIMARY KEY, book text NOT NULL, section text NOT NULL, chapter int NOT NULL, verse int NOT NULL,
    text text NOT NULL,          -- ketiv reading, with vowels and accents
    folded text NOT NULL,        -- consonants only, final letters as regular letters
    qere_text text, qere_folded text,  -- only where the read form differs
    breaks text NOT NULL,        -- one digit per word: strength of the pause after it
    initials text NOT NULL, finals text NOT NULL,
    word_count int NOT NULL, letter_count int NOT NULL,
    UNIQUE (book, chapter, verse)
);
CREATE TABLE entries (
    id int PRIMARY KEY, verse_id int NOT NULL,
    book text NOT NULL, section text NOT NULL, chapter int NOT NULL, verse int NOT NULL,
    unit text NOT NULL, start_word int NOT NULL,
    text text NOT NULL, folded text NOT NULL,
    reading text NOT NULL, complete boolean NOT NULL,
    standard int NOT NULL, gadol int NOT NULL, ordinal int NOT NULL, katan int NOT NULL, atbash int NOT NULL
);
CREATE TABLE meta (key text PRIMARY KEY, value text NOT NULL);
"""


def display(words: list[str]) -> str:
    """Join words for reading: accents removed, vowels kept, maqaf kept between words."""
    text = " ".join(words).replace("־ ", "־")
    return "".join(c for c in text if not ("\u0591" <= c <= "\u05af" or c in "\u05bd׀׃")).strip("־ ")


def with_accents(words: list[str]) -> str:
    return " ".join(words).replace("־ ", "־")


def read_verses(path=DATA):
    sections = {b[0]: b[2] for b in BOOKS}
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for vid, line in enumerate(f, 1):
            book, chapter, verse, words = line.rstrip("\n").split("\t")
            yield vid, book, sections[book], int(chapter), int(verse), words.split()


def readings(tokens: list[str], poetic: bool):
    """Split tokens into the ketiv and qere readings as lists of (word, break, is_qere)."""
    ketiv, qere = [], []
    for i, tok in enumerate(tokens):
        kind, word = (tok[0], tok[2:]) if tok[1:2] == "/" else ("w", tok)
        level = break_after(word, poetic)
        if kind == "k":
            # A ketiv has no accents of its own; it borrows those of the qere after it.
            follow = i + 1
            while follow < len(tokens) and tokens[follow].startswith("k/"):
                follow += 1
            if follow == i + 1:
                while follow < len(tokens) and tokens[follow].startswith("q/"):
                    level = break_after(tokens[follow][2:], poetic)
                    follow += 1
        if kind in "wk":
            ketiv.append((word, level, False))
        if kind in "wq":
            qere.append((word, level, kind == "q"))
    return ketiv, qere


def verse_entries(words, reading: str, poetic: bool):
    """Yield (unit, start, words, complete) for one reading of a verse."""
    breaks = [b for _, b, _ in words]
    breaks[-1] = 0
    n = len(words)
    changed = [reading == "ketiv" or q for _, _, q in words]
    yield "verse", 0, words, True
    main = 1 if 1 in breaks else 2 if poetic and 2 in breaks else None
    if main:
        cut = breaks.index(main) + 1
        for a, b in ((0, cut), (cut, n)):
            if any(changed[a:b]):
                yield "half_verse", a, words[a:b], True
    for size, unit in UNITS.items():
        for i in range(n - size + 1):
            if any(changed[i:i + size]):
                yield unit, i, words[i:i + size], is_complete_phrase(breaks, i, size)


def build():
    """Return (verse rows, entry rows generator)."""
    verse_rows, sources = [], []
    for vid, book, section, chapter, verse, tokens in read_verses():
        poetic = is_poetic(book, chapter, verse)
        ketiv, qere = readings(tokens, poetic)
        plain = [plain_words(w)[0] for w, _, _ in ketiv]
        folded = [fold(p) for p in plain]
        has_qere = any(q for _, _, q in qere) or len(qere) != len(ketiv)
        breaks = [b for _, b, _ in ketiv]
        breaks[-1] = 0
        verse_rows.append((
            vid, book, section, chapter, verse, with_accents([w for w, _, _ in ketiv]), " ".join(folded),
            with_accents([w for w, _, _ in qere]) if has_qere else None,
            " ".join(fold(plain_words(w)[0]) for w, _, _ in qere) if has_qere else None,
            "".join(map(str, breaks)), "".join(w[0] for w in folded), "".join(w[-1] for w in folded),
            len(plain), sum(map(len, plain)),
        ))
        sources.append((vid, book, section, chapter, verse, "ketiv", ketiv, poetic))
        if has_qere:
            sources.append((vid, book, section, chapter, verse, "qere", qere, poetic))

    def entries():
        eid = 0
        for vid, book, section, chapter, verse, reading, words, poetic in sources:
            for unit, start, chunk, complete in verse_entries(words, reading, poetic):
                eid += 1
                raw = [w for w, _, _ in chunk]
                plain = [plain_words(w)[0] for w in raw]
                yield (eid, vid, book, section, chapter, verse, unit, start + 1, display(raw),
                       fold(" ".join(plain)), reading, complete, *all_values("".join(plain)).values())
    return verse_rows, entries()


def version() -> str:
    h = hashlib.sha256()
    here = pathlib.Path(__file__).parent
    for p in (DATA, here / "load.py", here / "core.py", here / "books.py"):
        h.update(p.read_bytes())
    return h.hexdigest()[:16]


def load(url: str) -> None:
    started, current = time.time(), version()
    with psycopg.connect(url) as conn, conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(613)")  # one loader at a time
        cur.execute("SELECT to_regclass('public.meta') IS NOT NULL")
        if cur.fetchone()[0]:
            cur.execute("SELECT value FROM meta WHERE key = 'version'")
            if cur.fetchone() == (current,):
                print("Index is up to date.", flush=True)
                return
        print("Building the index...", flush=True)
        cur.execute(SCHEMA)
        verses, entries = build()
        with cur.copy("COPY verses FROM STDIN") as copy:
            for row in verses:
                copy.write_row(row)
        count = 0
        with cur.copy("COPY entries FROM STDIN") as copy:
            for row in entries:
                copy.write_row(row)
                count += 1
        for method in METHODS:
            cur.execute(f"CREATE INDEX ON entries ({method})")
        cur.execute("CREATE INDEX ON entries (folded)")
        cur.execute("INSERT INTO meta VALUES ('version', %s)", (current,))
        cur.execute("ANALYZE entries, verses")
    print(f"Loaded {len(verses)} verses and {count} entries in {time.time() - started:.0f}s.", flush=True)


if __name__ == "__main__":
    load(os.environ["DATABASE_URL"])
