"""Remote MCP server (Streamable HTTP). It only talks to the REST API over HTTP."""
import os
from typing import Annotated, Any, Literal

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field

from gematria.auth import RequireKey

API_URL = os.environ["API_URL"].rstrip("/")
Method = Literal["standard", "gadol", "ordinal", "katan", "atbash"]
Unit = Literal["one_word", "two_words", "three_words", "half_verse", "verse"]

METHOD_HELP = ("standard (default, final letters as regular letters), gadol (final letters 500-900), "
               "ordinal (alef=1 to tav=22), katan (zeros dropped), atbash (alef-tav swap)")
MethodArg = Annotated[Method, Field(description=f"Gematria method: {METHOD_HELP}. Use standard unless asked.")]
SectionArg = Annotated[Literal["Torah", "Neviim", "Ketuvim"] | None, Field(description="Only search this part of Tanach.")]
BookArg = Annotated[str | None, Field(description="Only search this book, e.g. Genesis, Bereshit, I Samuel, Psalms.")]
LimitArg = Annotated[int, Field(ge=1, le=100, description="How many results to return.")]
OffsetArg = Annotated[int, Field(ge=0, le=100_000, description="Skip this many results, to page through more.")]

mcp = MCPServer(
    "Tanach Gematria",
    instructions=(
        "Gematria over all of Tanach: every verse, half-verse, and 1-, 2- and 3-word sequence, with sources. "
        "Never compute gematria yourself or quote matches from memory; call these tools. "
        "The tools take Hebrew letters, so write English names and words in Hebrew first (Sarah -> שרה) and tell the "
        "user the spelling you used, since another spelling changes the value. "
        "Show matches in Hebrew with an English translation and their source."
    ),
)
READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
client = httpx.AsyncClient(base_url=API_URL, timeout=30,
                           headers={"Authorization": f"Bearer {os.environ.get('API_KEY', '')}"})


async def call(path: str, **params: Any) -> dict[str, Any]:
    params = {k: v for k, v in params.items() if v is not None}
    try:
        r = await client.get(path, params=params)
        data = r.json()
    except (httpx.HTTPError, ValueError):
        raise ToolError("The gematria API is not answering right now. Try again in a moment.") from None
    if r.status_code >= 400:
        raise ToolError(str(data.get("error") or data.get("detail") or f"API error {r.status_code}"))
    return data


@mcp.tool(title="Search Tanach by gematria", annotations=READ_ONLY)
async def search_gematria(
    query: Annotated[str, Field(description="A whole number (376), a Hebrew word (שלום), or a name of one or more "
                                            "Hebrew words (משה בן עמרם). Vowels are ignored.")],
    method: MethodArg = "standard",
    units: Annotated[list[Unit] | None, Field(description="Only return these types of match. Default: all.")] = None,
    section: SectionArg = None, book: BookArg = None,
    tolerance: Annotated[int, Field(ge=0, le=5, description="Also accept values this far away. 1 = im hakolel.")] = 0,
    complete_phrases_only: Annotated[bool, Field(description="Drop fragments that cut across a phrase.")] = False,
    limit: LimitArg = 20, offset: OffsetArg = 0,
) -> dict[str, Any]:
    """Find words, phrases and verses in Tanach with a given gematria.

    This is the main tool. Use it when the user gives a number, a Hebrew word or a person's name and wants its
    gematria or what in Tanach equals it. Returns the value and the top 20 matches, each with Hebrew text, book,
    chapter and verse, how often it occurs, and whether it is a complete phrase or a fragment
    (complete_phrase=false). A match with is_the_query=true is the searched word itself. If nothing matches, it
    returns the nearest values that do, with a note when the number is beyond every value in the index."""
    return await call("/v1/search", q=query, method=method, unit=units, section=section, book=book,
                      tolerance=tolerance, complete_only=complete_phrases_only, limit=limit, offset=offset)


@mcp.tool(title="Calculate gematria", annotations=READ_ONLY)
async def calculate_gematria(
    text: Annotated[str, Field(description="Any Hebrew text, up to 1000 characters.")],
) -> dict[str, Any]:
    """Calculate the gematria of Hebrew text without searching Tanach.

    Use it when the user only wants the value, the letter-by-letter working, or the value in other methods.
    Returns the total in all five methods, each word's values and each letter's value."""
    return await call("/v1/calculate", text=text)


@mcp.tool(title="Compare words by gematria", annotations=READ_ONLY)
async def compare_gematria(
    texts: Annotated[list[str], Field(min_length=2, max_length=10, description="2 to 10 Hebrew words or phrases.")],
) -> dict[str, Any]:
    """Compare 2 to 10 Hebrew words, names or phrases with each other.

    Use it for questions like "do these two names have the same gematria?", for couples or families, or to check a
    claimed gematria. Returns every value, the methods in which each pair is equal, the difference for each pair,
    and the combined total. To find what fills a gap, pass the difference to search_gematria."""
    return await call("/v1/compare", text=texts)


@mcp.tool(title="Look up a verse", annotations=READ_ONLY)
async def get_verse(
    reference: Annotated[str, Field(description="Genesis 1:1, Genesis 1:1-5, a whole chapter such as Psalms 23, "
                                                "or Hebrew such as בראשית א:א. Hebrew-Bible verse numbers.")],
) -> dict[str, Any]:
    """Get the Hebrew text and gematria of a verse, a range of verses or a chapter.

    Use it when the user names a place in Tanach, or to read the full verse behind a match. Returns the text with
    vowels and accents, the value in all five methods, word and letter counts, and the qere where it differs from
    the ketiv. A single verse also lists the value of each word."""
    return await call("/v1/verse", ref=reference)


@mcp.tool(title="Find a phrase in Tanach", annotations=READ_ONLY)
async def find_phrase(
    text: Annotated[str, Field(description="Hebrew word or phrase of any length. Vowels are ignored.")],
    whole_words: Annotated[bool, Field(description="False also finds the letters inside longer words, such as with "
                                                   "prefixes and suffixes.")] = True,
    section: SectionArg = None, book: BookArg = None, limit: LimitArg = 20, offset: OffsetArg = 0,
) -> dict[str, Any]:
    """Find the verses that contain exact Hebrew wording.

    Use it to check whether a word, name or phrase appears in Tanach, and where. It matches spelling, not gematria
    and not meaning. Returns the number of verses and each verse's text, source and gematria."""
    return await call("/v1/find", text=text, whole_words=whole_words, section=section, book=book,
                      limit=limit, offset=offset)


@mcp.tool(title="Find hidden acrostics", annotations=READ_ONLY)
async def find_acrostic(
    letters: Annotated[str, Field(description="The Hebrew word or name to look for, at least 2 letters.")],
    position: Annotated[Literal["initials", "finals"], Field(
        description="initials = first letters (roshei teivot); finals = last letters (sofei teivot).")] = "initials",
    section: SectionArg = None, book: BookArg = None, limit: LimitArg = 20, offset: OffsetArg = 0,
) -> dict[str, Any]:
    """Find consecutive words in one verse whose first or last letters spell a word or name.

    Use it for roshei teivot, sofei teivot, acrostics or "is my name hidden in Tanach?". Example: אלול is spelled by
    אני לדודי ודודי לי. Returns the words, their source, their gematria and the full verse."""
    return await call("/v1/acrostic", letters=letters, position=position, section=section, book=book,
                      limit=limit, offset=offset)


@mcp.tool(title="Verses for a name", annotations=READ_ONLY)
async def verses_for_name(
    name: Annotated[str, Field(description="A personal name in Hebrew. Each word of a full name is handled separately.")],
    limit: Annotated[int, Field(ge=1, le=100, description="Verses per name.")] = 5,
) -> dict[str, Any]:
    """Find the traditional "pasuk for a name": verses that begin with its first letter and end with its last.

    Many people say such a verse at the end of the Amidah. Use it when someone wants a verse for their name, a baby,
    a gift or an inscription. Returns verses for each name, those containing the name first, then the shortest.
    total_verses is how many exist in all of Tanach, not how many are shown; for some names it is only one or two."""
    return await call("/v1/name-verses", name=name, limit=limit)


@mcp.tool(title="Number profile", annotations=READ_ONLY)
async def number_profile(
    number: Annotated[int, Field(ge=1, le=1_000_000, description="The number to describe.")],
    method: MethodArg = "standard",
) -> dict[str, Any]:
    """Describe a number: its Hebrew numeral, prime factors, and how common it is in Tanach.

    Use it to write a number or Hebrew year in Hebrew letters (5787 -> ה׳תשפ״ז), or to judge whether a match is rare
    or ordinary. Returns counts of words, phrases and verses with that value. For the matches, use search_gematria."""
    return await call(f"/v1/number/{number}", method=method)


@mcp.tool(title="About the index", annotations=READ_ONLY)
async def index_info() -> dict[str, Any]:
    """Return the source text, its size and the row counts of the index.

    Use it when the user asks where the data comes from or what it covers."""
    return await call("/v1/stats")


# The bearer key already blocks unknown callers, so the localhost-only Host check is off.
app = RequireKey(mcp.streamable_http_app(
    stateless_http=True, json_response=True,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False)))
