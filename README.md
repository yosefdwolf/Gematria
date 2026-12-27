# Gematria

A gematria lookup over all of Tanach. It has three parts:

1. **Index**: a Postgres database with the gematria of every verse, half-verse, and 1-, 2- and 3-word sequence in Tanach (922,146 rows).
2. **REST API**: give it a number, a Hebrew word or a name, and it returns the gematria and the top 20 matches with their sources.
3. **MCP server**: lets Claude use the API as tools. It calls the API over HTTP and never touches the database.

| | URL |
|---|---|
| MCP server | `https://gematria.graydates.com/mcp` |
| REST API | `https://api-production-86a5b8b7.up.railway.app` |

Both reject every request that does not carry the class key as `Authorization: Bearer <key>`.

## Source text

The text is the **Unicode/XML Leningrad Codex (UXLC 2.6)** from [tanach.us](https://tanach.us), whose Hebrew text may be copied without restriction. [`scripts/extract_source.py`](scripts/extract_source.py) turns its XML files into `data/tanach.tsv.gz`, which is what the index is built from.

- 23,213 verses, 305,492 words, 1,197,043 letters.
- Verse numbers follow this edition. A few places, such as the Ten Commandments, are numbered differently in other editions.
- Where the written word (ketiv) differs from the word read aloud (qere), the main index uses the **ketiv**. The sequences that change under the qere are indexed too, and marked `"reading": "qere"`.

## How gematria is computed

- Standard gematria: א = 1 through ת = 400. Final letters count as their regular letters.
- Vowels and cantillation marks are removed first.
- Words joined by a maqaf (־) count as separate words.
- Every row stores its Hebrew text, its gematria, and its book, chapter and verse.

## Ranking rule

The same text often appears many times, so identical texts are combined into one match that shows how many times it occurs. Then:

1. **The searched word comes first**, if it appears in Tanach.
2. **Types take turns**: best single word, best 2-word phrase, best 3-word phrase, best verse, best half-verse, then the second best of each, and so on. Otherwise, common single words would fill the whole list.
3. **Within each type, complete phrases come before fragments.** The cantillation marks show which words belong together. "בָּרָא אֱלֹהִים" is a phrase; "אֱלֹהִים אֵת" is two words that happen to be neighbours. A sequence is complete when every pause inside it is weaker than the pauses on both sides.
4. **Then more occurrences first**, then the order of Tanach.

With `tolerance`, exact values come before near ones.

## What I added (Part 4)

| Addition | What it is for |
|---|---|
| Phrase detection from the cantillation | Puts meaningful phrases ahead of random fragments |
| Half-verses (split at the etnachta, or oleh veyored in poetry) | Matches a full thought when the whole verse is too long |
| Qere readings | Finds matches for the text as it is read aloud |
| Five methods: standard, gadol, ordinal, katan, atbash | Every row is searchable by each method |
| Filters by section, book and type of match, plus paging | "Only in Psalms", "only whole verses", "show me more" |
| Tolerance | Matches *im hakolel* (off by one) |
| Nearest values | A number with no match still gets a useful answer |
| Calculate | Letter-by-letter working for any Hebrew text |
| Compare | Checks whether names or phrases are equal, by which method, and the gap between them |
| Verse lookup | Text and gematria of a verse, a range or a chapter |
| Phrase search | Checks whether a wording appears in Tanach, and where |
| Acrostics (roshei and sofei teivot) | Finds a word or name spelled by first or last letters |
| Verses for a name | The verse many people say at the end of the Amidah: starts and ends with the letters of their name |
| Number profile | Hebrew numeral or year, prime factors, and how common the value is |

## REST API

All endpoints are `GET` and return JSON. Errors look like `{"error": "..."}`.

```bash
curl -G "$API_URL/v1/search" -H "Authorization: Bearer $API_KEY" --data-urlencode "q=שלום"
```

| Endpoint | Parameters |
|---|---|
| `/v1/search` | `q` (number, word or name), `method`, `unit` (repeatable), `section`, `book`, `tolerance`, `complete_only`, `limit`, `offset` |
| `/v1/calculate` | `text` |
| `/v1/compare` | `text` (repeat 2 to 10 times) |
| `/v1/verse` | `ref`, such as `Genesis 1:1`, `Genesis 1:1-5`, `Psalms 23` or `בראשית א:א` |
| `/v1/find` | `text`, `whole_words`, `section`, `book`, `limit`, `offset` |
| `/v1/acrostic` | `letters`, `position` (`initials` or `finals`), `section`, `book`, `limit`, `offset` |
| `/v1/name-verses` | `name`, `limit` |
| `/v1/number/{n}` | `method` |
| `/v1/stats` | none |

`/` lists the endpoints and `/openapi.json` has the full schema. Both need the key too.

## MCP tools

| Tool | What it does |
|---|---|
| `search_gematria` | Finds words, phrases and verses equal to a number, word or name |
| `calculate_gematria` | Works out the gematria of any Hebrew text in five methods |
| `compare_gematria` | Compares 2 to 10 words or names with each other |
| `get_verse` | Returns the text and gematria of a verse, range or chapter |
| `find_phrase` | Finds the verses that contain exact Hebrew wording |
| `find_acrostic` | Finds words spelled by first or last letters |
| `verses_for_name` | Finds verses that start and end with the letters of a name |
| `number_profile` | Gives a number's Hebrew numeral, factors and frequency in Tanach |
| `index_info` | Describes the source text and the size of the index |

### Connect it to Claude

Add a custom connector in Claude with the MCP server URL above, choose **API key** as the sign-in method, and enter the class key. Then try:

- "What in Tanach has the same gematria as שלום?"
- "Do אחד and אהבה have the same gematria?"
- "Find me a verse for the name Yosef."
- "Is אלול hidden as an acrostic anywhere in Tanach?"

## Run it yourself

You need Python 3.13 and Postgres.

```bash
pip install -r requirements.txt pytest
export API_KEY=choose-a-key DATABASE_URL=postgresql://localhost/gematria API_URL=http://localhost:8101
SERVICE=api PORT=8101 sh start.sh   # builds the index on first run
SERVICE=mcp PORT=8102 sh start.sh   # in a second terminal
MCP_URL=http://localhost:8102/mcp python -m pytest
```

On Railway, one repo runs as two services next to a Postgres database. Each service sets `SERVICE` to `api` or `mcp`; [`.env.example`](.env.example) lists the other settings. The API builds the index on its first boot and skips that step afterwards.
