import pytest

from gematria.books import parse_ref
from gematria.core import InvalidHebrew, all_values, hebrew_numeral, plain_words, value
from gematria.load import build


@pytest.fixture(scope="module")
def index():
    verses, entries = build()
    return verses, list(entries)


@pytest.mark.parametrize("word,expected", [
    ("שלום", 376), ("משה", 345), ("אבגדהוזחטיכלמנסעפצקרשת", 1495), ("ךםןףץ", 280), ("תורה", 611)])
def test_standard(word, expected):
    assert value(word) == expected


def test_other_methods():
    assert all_values("שלום") == {"standard": 376, "gadol": 936, "ordinal": 52, "katan": 16, "atbash": 112}


def test_normalization():
    assert plain_words("עַל־פְּנֵ֥י תְהֽוֹם׃") == ["על", "פני", "תהום"]
    assert plain_words('תשפ"ז') == ["תשפז"]
    for bad in ("hello", "שלום 5", "", "ׇ"):
        with pytest.raises(InvalidHebrew):
            plain_words(bad)


def test_numerals():
    assert [hebrew_numeral(n) for n in (1, 15, 16, 18, 100, 613, 5787)] == ["א׳", "ט״ו", "ט״ז", "י״ח", "ק׳", "תרי״ג", "ה׳תשפ״ז"]


def test_refs():
    assert parse_ref("Genesis 1:1") == ("Genesis", 1, 1, 1)
    assert parse_ref("1 Samuel 3:1-4") == parse_ref("I Samuel 3:1-4") == ("I Samuel", 3, 1, 4)
    assert parse_ref("שיר השירים ו:ג") == ("Song of Songs", 6, 3, 3)
    assert parse_ref("Psalms 23") == ("Psalms", 23, None, None)
    with pytest.raises(ValueError):
        parse_ref("Narnia 1:1")


def test_index_is_complete(index):
    verses, entries = index
    assert len(verses) == 23213
    words = sum(v[12] for v in verses)
    ketiv = [e for e in entries if e[10] == "ketiv"]
    count = lambda unit: sum(e[6] == unit for e in ketiv)
    assert count("one_word") == words == 305492
    assert count("two_words") == sum(max(v[12] - 1, 0) for v in verses)
    assert count("three_words") == sum(max(v[12] - 2, 0) for v in verses)
    assert count("verse") == 23213


def test_known_verses(index):
    totals = {(e[2], e[4], e[5]): e[12] for e in index[1] if e[6] == "verse" and e[10] == "ketiv"}
    assert totals["Genesis", 1, 1] == 2701
    assert totals["Deuteronomy", 6, 4] == 1118


def test_every_row_value_is_its_text(index):
    for e in index[1]:
        assert e[12] == value(e[8]) == value(e[9])
