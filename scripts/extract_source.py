"""Turn the UXLC XML files from https://tanach.us/Books/Tanach.xml.zip into data/tanach.tsv.gz.

Usage: python scripts/extract_source.py <folder with Genesis.xml etc.>

Each output line is: book, chapter, verse, words. Words are separated by single
spaces and keep their vowels, accents and trailing maqaf. A ketiv (written form)
is prefixed with "k/" and a qere (read form) with "q/".
"""
import gzip
import pathlib
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from gematria.books import BOOKS  # noqa: E402


def word_text(el) -> str:
    parts = [el.text or ""]
    for sub in el:
        if sub.tag != "x":  # x = a transcription-note marker, not text
            parts.append(sub.text or "")
        parts.append(sub.tail or "")
    text = "".join("".join(parts).split()).replace("\u034f", "").replace("\u200d", "")
    # One <w> is one word, so a maqaf is only meaningful at its end.
    end = "־" if text.rstrip("׀").endswith("־") else ""
    return text.replace("־", "") + end


def main(folder: str) -> None:
    lines = []
    for name, _, _, filename, _ in BOOKS:
        for c in ET.parse(pathlib.Path(folder) / f"{filename}.xml").getroot().iter("c"):
            for v in c.findall("v"):
                words = [("" if e.tag == "w" else e.tag + "/") + word_text(e) for e in v if e.tag in "wkq"]
                lines.append("\t".join([name, c.get("n"), v.get("n"), " ".join(words)]))
    out = ROOT / "data" / "tanach.tsv.gz"
    with open(out, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as f:
        f.write(("\n".join(lines) + "\n").encode())
    print(f"{len(lines)} verses -> {out}")


if __name__ == "__main__":
    main(sys.argv[1])
