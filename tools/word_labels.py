"""Compile reviewed object labels from the pinned basic dictionary, offline after 'check'."""
from collections import defaultdict
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from project import EXTENDED_CODES
from wordbricks import Dictionary, DIGEST, search_key, sha

CATALOG = ROOT / "catalog" / "v1"
# Editorial review applies to these meanings and source bytes only. A future
# dictionary revision needs another review, even when spelling is unique.
REVIEWED = "7b96e4935921869adac83c0bf9840a870ffd25b9b5bf4dc30e88634e1e933e52"
OBJECTS = """
airplane airport almond ant apple apricot axe banana beach beard bed beet beetle
blanket boat book bowl bracelet broom bucket cabbage cake candle carrot cave chair
cheese cherry chocolate computer cow crab crocodile cucumber cup dolphin drum
elephant fish flower forest fox frog garlic giraffe guitar hammer hedgehog horse
island keyboard knife lake lamp lemon milk mirror monkey mountain mushroom
ocean pear penguin rabbit shark sheep snow spider spoon strawberry sun tiger tomato
turtle umbrella waterfall watermelon whale wolf zebra
""".split()


def labels(rows, languages, reserved, approved):
    # A unique outgoing pair is insufficient. E.g. "замок" also occurs as
    # the *destination* of a translation for a different meaning.
    by_text, values, directions = defaultdict(set), defaultdict(set), defaultdict(set)
    for row in rows:
        concept = row["conceptId"]
        src, dst = row["sourceLanguage"], row["targetLanguage"]
        directions[concept].add((src, dst))
        for lang, term in ((src, row["word"]), (dst, row["translation"])):
            by_text[lang, search_key(term)].add(concept)
            values[concept, lang].add(term)
    needed = {(a, b) for a in languages for b in languages if a != b}
    for concept in sorted(approved):
        if not needed.issubset(directions[concept]):
            continue
        words = {}
        for lang in languages:
            variants = values[concept, lang]
            if len(variants) != 1:
                break
            value, = variants
            key = search_key(value)
            if (len(by_text[lang, key]) != 1 or key in reserved[lang] or not value.isalpha()
                    or value != value.lower() or len(value) > 48):
                break
            words[lang] = value
        else:
            yield concept, words


def build(check):
    if DIGEST != REVIEWED:
        raise ValueError("Review the object senses for this dataset before rebuilding")
    # Published dictionary v1 contains four languages. Do not attribute the new
    # editorial strings to that dataset, or synthesize case.
    files = [CATALOG / (code + ".json") for code in ("en", "fr", "ru", "uz")]
    languages = json.loads((CATALOG.parent/"languages.json").read_bytes())["languages"]
    for code in (row["code"] for row in languages if row["code"] in EXTENDED_CODES):
        new = json.loads((CATALOG / (code + ".json")).read_bytes())
        pairs = {row["id"]: row["value"] for row in new["items"]}
        if (new["locale"] != code or new["wordSource"]["sha256"] != REVIEWED
                or len(pairs) != len(new["items"])
                or set(pairs) != {r["id"] for r in json.loads(files[0].read_bytes())["items"]}
                or any(pairs["w."+key] != pairs["t."+key] for key in OBJECTS)
                or len(set(pairs.values())) != len(pairs) - len(OBJECTS)
                or any(not text.strip() for text in pairs.values())):
            raise ValueError("Check authored labels in " + code)
        print(code + ".json", len(OBJECTS), "editorial concepts")
    packs = {path.stem: json.loads(path.read_bytes()) for path in files}
    reserved = {}
    for lang, pack in packs.items():
        pack.pop("wordSource", None)
        pack["items"] = [r for r in pack["items"] if not r["id"].startswith(("w.", "t."))]
        reserved[lang] = {search_key(r["value"]) for r in pack["items"]}
    selected = dict(labels(Dictionary().rows, packs, reserved, OBJECTS))
    if len(selected) != len(OBJECTS):
        raise ValueError("Ineligible or duplicate labels: " + str(set(OBJECTS) - selected.keys()))
    for lang, pack in packs.items():
        for concept, words in selected.items():
            label = words[lang]
            pack["items"].extend([{"id": "w." + concept, "value": label},
                                  {"id": "t." + concept, "value": label[0].upper() + label[1:]}])
        pack["wordSource"] = {
            "sha256": REVIEWED, "license": "CC-BY-SA-4.0",
            "credit": "WordBricks editors and Wiktionary contributors via Wiktextract and Kaikki.org",
            "changes": "Selected object labels and initial capitals",
            "url": "https://wordbricks.vet-ka.uz/dictionary"}
        path = CATALOG / (lang + ".json")
        data = (json.dumps(pack, ensure_ascii=False, indent=2) + "\n").encode()
        if check and data != path.read_bytes():
            raise ValueError("Drift in " + path.name)
        if not check:
            path.write_bytes(data)
        print(path.name, len(selected), "senses", len(data), "bytes", sha(data))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    build(parser.parse_args().check)
