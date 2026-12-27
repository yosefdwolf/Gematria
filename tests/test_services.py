"""End-to-end tests. Run both services first, then:
API_URL=... MCP_URL=.../mcp API_KEY=... pytest tests/test_services.py"""
import asyncio
import os

import httpx
import pytest

API, MCP, KEY = (os.environ.get(k, "") for k in ("API_URL", "MCP_URL", "API_KEY"))
pytestmark = pytest.mark.skipif(not (API and MCP and KEY), reason="set API_URL, MCP_URL and API_KEY")
AUTH = {"Authorization": f"Bearer {KEY}"}


def get(path, **params):
    return httpx.get(API + path, params=params or None, headers=AUTH, timeout=30)


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": KEY},
                                     {"Authorization": f"Basic {KEY}"}, {"X-API-Key": KEY}])
def test_rejected_without_key(headers):
    for path in ("/", "/v1/search?q=376", "/openapi.json", "/docs", "/nope"):
        assert httpx.get(API + path, headers=headers).status_code == 401
    assert httpx.post(MCP, headers=headers, json={}).status_code == 401
    assert httpx.get(MCP, headers=headers).status_code == 401


@pytest.mark.parametrize("q,kind,expected", [("376", "number", 376), ("שלום", "word", 376), ("שָׁלוֹם", "word", 376),
                                             ("משה רבנו", "name", 603)])
def test_search(q, kind, expected):
    d = get("/v1/search", q=q).json()
    assert d["query"]["type"] == kind and d["query"]["gematria"] == expected
    assert len(d["matches"]) == 20
    for m in d["matches"]:
        assert m["gematria"] == expected and m["text"] and m["source"]["book"] and m["source"]["verse"]


def test_search_options():
    first = get("/v1/search", q="שלום").json()["matches"][0]
    assert first["is_the_query"] and first["text_plain"] == "שלום"
    d = get("/v1/search", q="26", unit="verse", section="Torah").json()
    assert d["count"] == 0 and d["nearest_values_with_matches"]
    d = get("/v1/search", q="376", book="Psalms", unit="two_words").json()
    assert {m["source"]["book"] for m in d["matches"]} == {"Psalms"}
    a, b = (get("/v1/search", q="376", offset=o).json()["matches"] for o in (0, 20))
    assert not {m["text_plain"] for m in a} & {m["text_plain"] for m in b}


def test_bad_input():
    for q in ("hello", "0", "-5", "שלום5", "%"):
        assert get("/v1/search", q=q).status_code == 400
    assert get("/v1/verse", ref="Genesis 99:1").status_code == 404


@pytest.mark.parametrize("path,status", [
    ("/v1/search", 400), ("/v1/search?q=", 400), ("/v1/search?q=376&limit=500", 400), ("/v1/search?q=376&method=foo", 400),
    ("/v1/search?q=376&book=Narnia", 400), ("/v1/compare?text=אחד", 400), ("/v1/number/abc", 400),
    ("/v1/verse?ref=Genesis 99:1", 404), ("/v1/nope", 404)])
def test_errors_share_one_format(path, status):
    r = get(path)
    assert r.status_code == status
    assert list(r.json()) == ["error"] and isinstance(r.json()["error"], str)


def test_values_beyond_the_index():
    d = get("/v1/search?q=99999").json()
    assert d["count"] == 0 and str(d["nearest_values_with_matches"][0]) in d["note"]
    assert "note" not in get("/v1/search?q=376").json()


def test_name_verse_total_is_not_the_limit():
    totals = {get("/v1/name-verses", name="יוסף", limit=n).json()["names"][0]["total_verses"] for n in (1, 5)}
    assert totals == {2}


def test_every_verse_value_agrees_with_index():
    # Isaiah 9:6 has a final mem inside a word, which matters for gadol.
    verse = get("/v1/verse", ref="Isaiah 9:6").json()
    hits = get("/v1/search", q=verse["methods"]["gadol"], method="gadol", unit="verse", limit=100).json()
    assert "Isaiah 9:6" in {m["source"]["ref"] for m in hits["matches"]}


def test_extras():
    assert get("/v1/verse", ref="Genesis 1:1").json()["gematria"] == 2701
    assert get("/v1/compare", text=["אחד", "אהבה"]).json()["pairs"][0]["equal_in"][0] == "standard"
    refs = [m["source"]["ref"] for m in get("/v1/acrostic", letters="אלול", limit=100).json()["matches"]]
    assert "Song of Songs 6:3" in refs
    assert get("/v1/find", text="שמע ישראל").json()["total_verses"] == 4
    assert get("/v1/name-verses", name="דוד").json()["names"][0]["total_verses"] == 4
    assert get("/v1/number/5787").json()["hebrew_numeral"] == "ה׳תשפ״ז"


def test_mcp_tools():
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    args = {"search_gematria": {"query": "שלום"}, "calculate_gematria": {"text": "שלום"},
            "compare_gematria": {"texts": ["אחד", "אהבה"]}, "get_verse": {"reference": "Genesis 1:1"},
            "find_phrase": {"text": "שמע ישראל"}, "find_acrostic": {"letters": "אלול"},
            "verses_for_name": {"name": "דוד"}, "number_profile": {"number": 613}, "index_info": {}}

    async def run():
        async with httpx.AsyncClient(headers=AUTH, timeout=30) as http:
            async with streamable_http_client(MCP, http_client=http) as streams:
                async with ClientSession(streams[0], streams[1]) as s:
                    await s.initialize()
                    tools = (await s.list_tools()).tools
                    results = {n: await s.call_tool(n, a) for n, a in args.items()}
                    return tools, results, await s.call_tool("search_gematria", {"query": "hello"})

    tools, results, bad = asyncio.run(run())
    assert {t.name for t in tools} == set(args) and all(t.description for t in tools)
    assert not [n for n, r in results.items() if r.is_error]
    assert results["search_gematria"].structured_content["count"] == 20
    assert bad.is_error and "Hebrew letters" in bad.content[0].text
