"""REST API over the gematria index."""
import os
import re
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from starlette.exceptions import HTTPException as StarletteHTTPException

from gematria.auth import RequireKey
from gematria.books import HEBREW_NAMES, find_book, find_section, parse_ref
from gematria.core import (METHODS, all_values, fold, hebrew_numeral,
                           is_complete_phrase, plain_words, value)

Method = Literal["standard", "gadol", "ordinal", "katan", "atbash"]
Unit = Literal["one_word", "two_words", "three_words", "half_verse", "verse"]
UNIT_ORDER = ["one_word", "two_words", "three_words", "verse", "half_verse"]
RANKING = ("The searched word itself first, if it is in Tanach. Then results alternate between single words, "
           "2-word phrases, 3-word phrases, verses and half-verses. Within each type: complete phrases (by the "
           "cantillation) before fragments, then more occurrences first, then the order of Tanach.")

pool = ConnectionPool(os.environ["DATABASE_URL"], min_size=1, max_size=8, open=False,
                      kwargs={"row_factory": dict_row, "autocommit": True,
                              "options": "-c statement_timeout=15000"})


@asynccontextmanager
async def lifespan(_):
    pool.open(wait=True, timeout=60)
    yield
    pool.close()


app = FastAPI(title="Tanach Gematria API", version="1.0.0", lifespan=lifespan,
              description="Gematria lookup over every verse, word and short phrase in Tanach. "
                          "Every request needs the header `Authorization: Bearer <key>`.")
app.add_middleware(RequireKey)


@app.exception_handler(ValueError)
def bad_input(_, exc):
    return JSONResponse({"error": str(exc)}, status_code=400)


@app.exception_handler(RequestValidationError)
def bad_parameter(_, exc):
    problems = []
    for e in exc.errors():
        name = next((p for p in reversed(e["loc"]) if isinstance(p, str)), "request")
        if e["type"] in ("missing", "string_too_short"):
            hint = "a number, a Hebrew word, or a name" if name == "q" else "a value"
            problems.append(f"{name} is empty or missing. Give {hint}.")
        else:
            problems.append(f"{name}: {e['msg']}.")
    return JSONResponse({"error": " ".join(problems)}, status_code=400)


@app.exception_handler(StarletteHTTPException)
def http_error(_, exc):
    message = "No such endpoint. GET / lists them all." if exc.detail == "Not Found" else exc.detail
    return JSONResponse({"error": message}, status_code=exc.status_code, headers=exc.headers)


@app.exception_handler(Exception)
def server_error(_, exc):
    return JSONResponse({"error": "Something went wrong on the server. Try again in a moment."}, status_code=500)


def db(sql: str, params=()) -> list[dict]:
    with pool.connection() as conn:
        return conn.execute(sql, params).fetchall()


def consonants(text: str) -> str:
    return " ".join(plain_words(text))


def source(r: dict) -> dict:
    he = HEBREW_NAMES[r["book"]]
    return {"book": r["book"], "book_hebrew": he, "chapter": r["chapter"], "verse": r["verse"],
            "ref": f"{r['book']} {r['chapter']}:{r['verse']}",
            "ref_hebrew": f"{he} {hebrew_numeral(r['chapter'], False)}:{hebrew_numeral(r['verse'], False)}"}


def scope(section: str | None, book: str | None) -> tuple[str, list]:
    sql, params = "", []
    if section:
        sql, params = sql + " AND section = %s", params + [find_section(section)]
    if book:
        sql, params = sql + " AND book = %s", params + [find_book(book)]
    return sql, params


def like(s: str) -> str:
    return re.sub(r"([%_\\])", r"\\\1", s)


def hebrew(text: str) -> tuple[str, str]:
    """User input -> (consonants for display, folded search key)."""
    plain = " ".join(plain_words(text))
    return plain, fold(plain)


Text = Annotated[str, Query(min_length=1, max_length=1000)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=100_000)]
Section = Annotated[str | None, Query(description="Torah, Neviim or Ketuvim")]
Book = Annotated[str | None, Query(description="English, transliterated or Hebrew book name")]


@app.get("/")
def about():
    return {
        "name": app.title,
        "try": ["/v1/search?q=376", "/v1/search?q=שלום", "/v1/search?q=משה רבנו"],
        "endpoints": {r.path: (r.endpoint.__doc__ or "").strip().split("\n")[0]
                      for r in app.routes if r.path.startswith("/v1")},
        "docs": "/openapi.json",
        "methods": {m: d for m, (_, d) in METHODS.items()},
        "ranking": RANKING,
    }


@app.get("/v1/search")
def search(
    q: Annotated[str, Query(min_length=1, max_length=1000, description="A number, a Hebrew word, or a name")],
    method: Method = "standard",
    unit: Annotated[list[Unit] | None, Query(description="Only these types of match (repeatable)")] = None,
    section: Section = None, book: Book = None,
    tolerance: Annotated[int, Query(ge=0, le=5, description="Also match values this far away; 1 = im hakolel")] = 0,
    complete_only: Annotated[bool, Query(description="Leave out fragments that cut across a phrase")] = False,
    limit: Limit = 20, offset: Offset = 0,
):
    """Top matches in Tanach for a number, Hebrew word or name."""
    q = q.strip()
    folded = None
    if re.fullmatch(r"[+-]?[\d,]+", q):
        digits = q.replace(",", "")
        if not digits.lstrip("+-") or not 1 <= int(digits) <= 1_000_000:
            raise ValueError("The number must be between 1 and 1,000,000.")
        target = int(digits)
        query = {"input": q, "type": "number", "gematria": target}
    else:
        plain, folded = hebrew(q)
        target = value(plain, method)
        query = {"input": q, "type": "name" if " " in plain else "word", "text": plain, "gematria": target,
                 "in_all_methods": all_values(plain)}
    query["hebrew_numeral"] = hebrew_numeral(target)

    where, params = scope(section, book)
    if unit:
        where, params = where + " AND unit = ANY(%s)", params + [list(unit)]
    if complete_only:
        where += " AND complete"
    rows = db(f"""
        WITH hits AS (
            SELECT folded, min({method}) AS val,
                   min(array_position(%s::text[], unit)) AS kind,
                   bool_or(complete) AS complete,
                   count(DISTINCT (verse_id, start_word)) AS occurrences,
                   (array_agg(id ORDER BY complete DESC, id))[1] AS best
            FROM entries WHERE {method} BETWEEN %s AND %s {where} GROUP BY folded
        ), ranked AS (
            SELECT *, coalesce(folded = %s, false) AS is_query, abs(val - %s) AS distance,
                   row_number() OVER (PARTITION BY abs(val - %s), kind
                       ORDER BY coalesce(folded = %s, false) DESC, complete DESC, occurrences DESC, best) AS place,
                   count(*) OVER () AS total
            FROM hits
        )
        SELECT r.val, r.complete AS whole, r.occurrences, r.is_query, r.total, r.kind, e.*
        FROM ranked r JOIN entries e ON e.id = r.best
        ORDER BY r.is_query DESC, r.distance, r.place, r.kind LIMIT %s OFFSET %s
    """, [UNIT_ORDER, target - tolerance, target + tolerance, *params, folded, target, target, folded, limit, offset])

    also = {}
    repeated = [r["folded"] for r in rows if r["occurrences"] > 1]
    if repeated:
        for r in db(f"""SELECT folded, book, chapter, verse FROM (
                SELECT DISTINCT ON (folded, verse_id) folded, verse_id, book, chapter, verse,
                       dense_rank() OVER (PARTITION BY folded ORDER BY verse_id) AS n
                FROM entries WHERE folded = ANY(%s) {where}) x WHERE n <= 6 ORDER BY verse_id""", [repeated, *params]):
            also.setdefault(r["folded"], []).append(f"{r['book']} {r['chapter']}:{r['verse']}")

    matches = []
    for i, r in enumerate(rows, offset + 1):
        src = source(r)
        matches.append({
            "rank": i, "text": r["text"], "text_plain": consonants(r["text"]), "gematria": r["val"],
            "unit": UNIT_ORDER[r["kind"] - 1], "source": src, "occurrences": r["occurrences"],
            "also_in": [x for x in also.get(r["folded"], []) if x != src["ref"]][:5],
            "complete_phrase": r["whole"], "reading": r["reading"], "is_the_query": r["is_query"],
        })
    total = rows[0]["total"] if rows else 0
    out = {"query": query, "method": method, "total_distinct_matches": total, "count": len(matches),
           "matches": matches, "ranking": RANKING}
    if not rows and not offset:
        near = db(f"""(SELECT {method} AS v FROM entries WHERE {method} < %s {where} ORDER BY {method} DESC LIMIT 1)
                      UNION ALL (SELECT {method} FROM entries WHERE {method} > %s {where} ORDER BY {method} LIMIT 1)""",
                  [target, *params, target, *params])
        values = out["nearest_values_with_matches"] = [r["v"] for r in near]
        if values and max(values) < target:
            out["note"] = f"{target} is higher than any value in this search. The highest is {max(values)}."
        elif values and min(values) > target:
            out["note"] = f"{target} is lower than any value in this search. The lowest is {min(values)}."
    return out


@app.get("/v1/calculate")
def calculate(text: Text):
    """Gematria of any Hebrew text in all five methods, letter by letter."""
    plain, _ = hebrew(text)
    words = plain.split()
    letters = [{"letter": c, "value": value(c)} for c in plain if c != " "]
    return {"text": plain, "gematria": value(plain), "hebrew_numeral": hebrew_numeral(value(plain)),
            "methods": {m: {"value": v, "description": METHODS[m][1]} for m, v in all_values(plain).items()},
            "words": [{"text": w, **all_values(w)} for w in words],
            "letters": letters[:100], "word_count": len(words), "letter_count": len(letters)}


@app.get("/v1/compare")
def compare(text: Annotated[list[str], Query(min_length=2, max_length=10,
                                             description="Repeat for each word or phrase (2 to 10)")]):
    """Compare 2 to 10 words or phrases: which are equal, by which method, and the gaps."""
    if any(len(t) > 1000 for t in text):
        raise ValueError("Each text can be at most 1000 characters.")
    items = [{"text": p, **all_values(p)} for p in (hebrew(t)[0] for t in text)]
    pairs = []
    for i, a in enumerate(items):
        for b in items[i + 1:]:
            gap = b["standard"] - a["standard"]
            pairs.append({"a": a["text"], "b": b["text"], "equal_in": [m for m in METHODS if a[m] == b[m]],
                          "standard_difference": gap, "equal_im_hakolel": abs(gap) == 1})
    return {"items": items, "all_equal_in": [m for m in METHODS if len({x[m] for x in items}) == 1],
            "combined_standard": sum(x["standard"] for x in items), "pairs": pairs}


@app.get("/v1/verse")
def verse(ref: Annotated[str, Query(max_length=100, description="Genesis 1:1, Genesis 1:1-5, Genesis 1, בראשית א:א")]):
    """Text and gematria of a verse, a range of verses, or a chapter."""
    book, chapter, first, last = parse_ref(ref)
    rows = db("""SELECT * FROM verses WHERE book = %s AND chapter = %s AND verse BETWEEN %s AND %s ORDER BY id""",
              [book, chapter, first or 1, last or 1000])
    if not rows or (last and rows[-1]["verse"] != last):
        size = db("SELECT max(chapter) AS c, max(verse) FILTER (WHERE chapter = %s) AS v FROM verses WHERE book = %s",
                  [chapter, book])[0]
        raise HTTPException(404, f"{book} {chapter} has {size['v']} verses." if size["v"]
                            else f"{book} has {size['c']} chapters.")
    totals = dict.fromkeys(METHODS, 0)
    verses = []
    for r in rows:
        plain = consonants(r["text"])
        vals = all_values(plain)
        for m in METHODS:
            totals[m] += vals[m]
        v = {"source": source(r), "text": r["text"], "gematria": vals["standard"], "methods": vals,
             "word_count": r["word_count"], "letter_count": r["letter_count"]}
        if r["qere_text"]:
            v["qere"] = {"text": r["qere_text"], "gematria": value(r["qere_folded"])}
        if len(rows) == 1:
            v["words"] = [{"text": w, "gematria": value(w)} for w in plain.split()]
        verses.append(v)
    return {"ref": ref, "gematria": totals["standard"], "methods": totals, "verse_count": len(rows),
            "word_count": sum(r["word_count"] for r in rows), "letter_count": sum(r["letter_count"] for r in rows),
            "verses": verses}


@app.get("/v1/find")
def find(text: Text, whole_words: bool = True, section: Section = None, book: Book = None,
         limit: Limit = 20, offset: Offset = 0):
    """Find where a Hebrew word or phrase of any length appears in Tanach."""
    plain, folded = hebrew(text)
    if not whole_words and len(folded) < 2:
        raise ValueError("Give at least two letters when searching inside words.")
    where, params = scope(section, book)
    pad = " " if whole_words else ""
    pattern = f"%{pad}{like(folded)}{pad}%"
    rows = db(f"""SELECT *, count(*) OVER () AS total, (' ' || folded || ' ') NOT LIKE %s AS only_qere FROM verses
                  WHERE ((' ' || folded || ' ') LIKE %s OR (' ' || qere_folded || ' ') LIKE %s) {where}
                  ORDER BY id LIMIT %s OFFSET %s""", [pattern, pattern, pattern, *params, limit, offset])
    return {"text": plain, "gematria": value(plain), "total_verses": rows[0]["total"] if rows else 0,
            "count": len(rows),
            "verses": [{"source": source(r), "text": r["qere_text"] if r["only_qere"] else r["text"],
                        "reading": "qere" if r["only_qere"] else "ketiv", "gematria": value(r["folded"])}
                       for r in rows]}


@app.get("/v1/acrostic")
def acrostic(letters: Annotated[str, Query(min_length=2, max_length=60)],
             position: Literal["initials", "finals"] = "initials",
             section: Section = None, book: Book = None, limit: Limit = 20, offset: Offset = 0):
    """Find consecutive words whose first (or last) letters spell a word: roshei / sofei teivot."""
    key = fold("".join(plain_words(letters)))
    if len(key) < 2:
        raise ValueError("Give at least two letters.")
    where, params = scope(section, book)
    hits = []
    for r in db(f"SELECT * FROM verses WHERE {position} LIKE %s {where} ORDER BY id", [f"%{key}%", *params]):
        breaks, words = [int(b) for b in r["breaks"]], plain_words(r["text"])
        at = r[position].find(key)
        while at >= 0:
            hits.append((not is_complete_phrase(breaks, at, len(key)), r["id"], at, r, words[at:at + len(key)]))
            at = r[position].find(key, at + 1)
    hits.sort(key=lambda h: h[:3])
    return {"letters": key, "position": position, "total": len(hits), "count": len(hits[offset:offset + limit]),
            "ranking": "Complete phrases (by the cantillation) first, then the order of Tanach.",
            "matches": [{"words": " ".join(w), "gematria": value("".join(w)), "source": source(r),
                         "complete_phrase": not frag, "verse_text": r["text"]}
                        for frag, _, _, r, w in hits[offset:offset + limit]]}


@app.get("/v1/name-verses")
def name_verses(name: Annotated[str, Query(min_length=1, max_length=100)], limit: Limit = 5):
    """Verses for a personal name: they start with its first letter and end with its last."""
    out = []
    for word in plain_words(name)[:6]:
        f = fold(word)
        rows = db("""SELECT *, (' ' || folded || ' ') LIKE %s AS has_name, count(*) OVER () AS total FROM verses
                     WHERE left(folded, 1) = %s AND right(folded, 1) = %s
                     ORDER BY has_name DESC, letter_count, id LIMIT %s""", [f"% {f} %", f[0], f[-1], limit])
        out.append({"name": word, "gematria": value(word), "total_verses": rows[0]["total"] if rows else 0,
                    "verses": [{"source": source(r), "text": r["text"], "contains_name": r["has_name"],
                                "gematria": value(r["folded"])} for r in rows]})
    return {"names": out, "ranking": "Verses containing the name first, then shorter verses first."}


@app.get("/v1/number/{n}")
def number(n: int, method: Method = "standard"):
    """Profile of a number: Hebrew numeral, factors, and how common it is in Tanach."""
    if not 1 <= n <= 1_000_000:
        raise ValueError("The number must be between 1 and 1,000,000.")
    counts = {r["unit"]: r for r in db(
        f"SELECT unit, count(*) AS total, count(DISTINCT folded) AS distinct_texts FROM entries "
        f"WHERE {method} = %s GROUP BY unit", [n])}
    factors, rest, p = [], n, 2
    while p * p <= rest:
        while rest % p == 0:
            factors.append(p)
            rest //= p
        p += 1
    if rest > 1:
        factors.append(rest)
    return {"number": n, "method": method, "hebrew_numeral": hebrew_numeral(n), "prime_factors": factors,
            "is_prime": len(factors) == 1,
            "in_tanach": {u: {"total": counts[u]["total"], "distinct_texts": counts[u]["distinct_texts"]}
                          if u in counts else {"total": 0, "distinct_texts": 0} for u in UNIT_ORDER}}


@app.get("/v1/stats")
def stats():
    """Size of the index and the source text it was built from."""
    rows = db("SELECT reading, unit, count(*) AS n FROM entries GROUP BY 1, 2 ORDER BY 1, 3")
    totals = db("SELECT count(*) AS verses, sum(word_count) AS words, sum(letter_count) AS letters FROM verses")[0]
    return {"source_text": "Unicode/XML Leningrad Codex (UXLC 2.6), https://tanach.us",
            "total_rows": sum(r["n"] for r in rows), **totals,
            "rows": {k: {r["unit"]: r["n"] for r in rows if r["reading"] == k} for k in ("ketiv", "qere")}}
