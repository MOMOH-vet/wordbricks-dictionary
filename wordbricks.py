"""Game dictionary and bounded, opt-in contribution jobs. Python 3.10+, stdlib."""
import argparse
import collections
import hashlib
import io
import json
import random
import re
import time
import ssl
import sys
import unicodedata
import urllib.request
import zipfile
from pathlib import Path

VERSION = "2026.11.28.1.1"
DIGEST = "7b96e4935921869adac83c0bf9840a870ffd25b9b5bf4dc30e88634e1e933e52"
URL = f"https://wordbricks.vet-ka.uz/data/dictionary/{VERSION}/wordbricks-basic.zip"
CACHE = Path(".work")
LANG = re.compile(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*")
SLOTS = re.compile(r"\{[a-zA-Z][a-zA-Z0-9_]*\}")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def download(url, limit):
    context = ssl.create_default_context()
    if sys.platform == "darwin" and Path("/etc/ssl/cert.pem").is_file():
        context.load_verify_locations("/etc/ssl/cert.pem")
    with urllib.request.urlopen(url, timeout=60, context=context) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Too large")
    return data


def archive():
    path = CACHE / f"{VERSION}.zip"
    if path.exists():
        data = path.read_bytes()
    else:
        data = download(URL, 4109184)
    if sha(data) != DIGEST:
        raise ValueError("Unexpected archive. Do not use it. Check " + str(path))
    if not path.exists():
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
    return data


def key(s):
    return unicodedata.normalize("NFC", s.casefold().strip()).translate(
        str.maketrans({c: "'" for c in "‘’ʻʼ"}))


class Dictionary:
    def __init__(self):
        with zipfile.ZipFile(io.BytesIO(archive())) as z:
            self.rows = [json.loads(line) for line in z.open("pairs.jsonl")]

    def select(self, source, target, *, word=None, length=None, difficulty=None):
        for row in self.rows:
            if (row["sourceLanguage"], row["targetLanguage"]) != (source, target):
                continue
            if word is not None and key(row["word"]) != key(word):
                continue
            if length is not None and len(key(row["word"])) != length:
                continue
            if difficulty is None or row["generationClass"] == difficulty:
                yield row

    def pick(self, *args, **kwargs):
        choices = list(self.select(*args, **kwargs))
        return random.choice(choices) if choices else None


def audit(book, part):
    """Find directed pairs without a matching inverse. They may be intentional."""
    if type(part) is not int or not 0 <= part < 32:
        raise ValueError("Block must be 0..31")
    def identity(row):
        return (row["conceptId"], row["sourceLanguage"], row["targetLanguage"],
                key(row["word"]), key(row["translation"]))
    index = {identity(r) for r in book.rows}
    rows = sorted(t for t in index if int(sha(t[0].encode())[:8], 16) % 32 == part)
    gaps = []
    for concept, src, dst, word, translation in rows:
        if (concept, dst, src, translation, word) not in index:
            gaps.append([concept, src, dst])
    return {"version": VERSION, "block": part, "checked": len(rows),
            "digest": sha(encode(rows)), "missingReverse": gaps}


def validate_message(source, target):
    for text in (source, target):
        if not isinstance(text, str) or not text.strip() or len(text) > 1000:
            raise ValueError("Invalid string")
        if re.search(r"[{}<>\x00-\x08\x0b-\x1f\u202a-\u202e\u2066-\u2069]", SLOTS.sub("", text)):
            raise ValueError("Only plain text and simple {name} placeholders supported")
    if sorted(SLOTS.findall(source)) != sorted(SLOTS.findall(target)):
        raise ValueError("Placeholder mismatch")


def build(source, memory, output):
    """Match stable keys AND exact source text. Unknown strings fall back to source."""
    if not LANG.fullmatch(source["@@locale"]):
        raise ValueError("Invalid source language")
    strings = {k: v for k, v in source.items() if not k.startswith("@")}
    for k, v in strings.items():
        if not re.fullmatch("[A-Za-z][A-Za-z0-9_]{0,63}", k):
            raise ValueError("Invalid id")
        validate_message(v, v)
    revision = sha(encode(source))
    packs = {}
    missing = {}
    if source["@@locale"] != memory["source"]:
        raise ValueError("Unexpected source locale")
    for lang in memory["languages"]:
        if not LANG.fullmatch(lang) or lang in packs or lang == memory["source"]:
            raise ValueError("Invalid language")
        items = []
        missing[lang] = []
        for k, text in strings.items():
            entry = memory["messages"].get(k, {})
            if entry.get("original") != text or lang not in entry:
                missing[lang].append(k)
                continue
            validate_message(text, entry[lang])
            items.append({"id": k, "value": entry[lang]})
        packs[lang] = encode({"locale": lang, "revision": revision, "items": items})
    manifest = {"revision": revision, "languages": [
        {"locale": lang, "sha256": sha(data)} for lang, data in packs.items()]}
    output.mkdir(parents=True, exist_ok=True)
    for lang, data in packs.items():
        (output / (lang + ".json")).write_bytes(data)
    (output / "manifest.json").write_bytes(encode(manifest))
    return missing


def main():
    p = argparse.ArgumentParser()
    cmds = p.add_subparsers(dest="command", required=True)
    a = cmds.add_parser("contribute")
    a.add_argument("--block", type=int, choices=range(32), required=True)
    cmds.add_parser("check")
    b = cmds.add_parser("build")
    b.add_argument("source", type=Path)
    b.add_argument("memory", type=Path)
    b.add_argument("out", type=Path)
    args = p.parse_args()
    if args.command == "build":
        print("Fallback keys:", build(json.loads(args.source.read_bytes()),
                                      json.loads(args.memory.read_bytes()), args.out))
        return
    start = time.monotonic()
    book = Dictionary()
    loaded = time.monotonic()
    if args.command == "check":
        counts = collections.Counter((r["sourceLanguage"], r["targetLanguage"]) for r in book.rows)
        print(VERSION, len(book.rows), "pairs,", len(counts), "directions")
        if len(book.rows) != 28392 or len(counts) != 12:
            raise ValueError("Wrong dataset")
        return
    result = audit(book, args.block)
    elapsed = time.monotonic() - loaded
    path = CACHE / f"block-{args.block}.json"
    path.write_bytes(encode(result))
    print(f"Loaded in {loaded-start:.3f}s. Audit {elapsed:.3f}s.")
    print("Checked", result["checked"], "pairs. Review", len(result["missingReverse"]))
    print(path, sha(path.read_bytes()), "No results sent.")


if __name__ == "__main__":
    main()
