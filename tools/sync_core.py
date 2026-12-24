"""Verify the public Core JSON against the pinned detailed ZIP and rebuild the offline bundle."""
import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import sys
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core_library import Core, LEGACY, PACK, read_public, require, unpack
from wordbricks import PUBLICATION, encode, save_result, search_key, sha


def archive_rows(path):
    meta = PUBLICATION["detailed"]
    require(not path.is_symlink() and path.is_file() and path.stat().st_size == meta["byteCount"],
            "Expected the full pinned ZIP")
    with path.open("rb") as stream:
        digest = hashlib.sha256()
        for block in iter(lambda:stream.read(1024*1024), b""):
            digest.update(block)
        require(digest.hexdigest() == meta["sha256"], "Wrong detailed ZIP")
        with ZipFile(stream) as archive, archive.open("entries.jsonl") as entries:
            for line in entries:
                yield json.loads(line)


def compile_lemmas(doc, path):
    """Round-trip every attested form to its actual parent and preserve competing readings."""
    anchors = {r["conceptId"]:r for r in doc["entries"] if r["source"] == "catalog"}
    bases = [k for k,r in anchors.items() if r["entryKind"] == "base"]
    seen = set()
    observed = defaultdict(lambda:defaultdict(set))
    for row in archive_rows(path):
        key, terms = row["conceptId"], row["terms"]
        require(key not in seen and row["review"]["status"] == "approved", "Repeated or unverified archive row")
        seen.add(key)
        if key in anchors:
            ref = anchors[key]
            require(row["partOfSpeech"] == ref["partOfSpeech"] and row["entryKind"] == ref["entryKind"]
                    and row.get("formOf") == ref.get("formOf") and terms.items() <= ref["terms"].items(),
                    "Core does not match the archive")
            continue
        require(row["entryKind"] == "form", "Published base missing in Core")
        ref = row["formOf"]
        lang, parent = ref["language"], ref["baseConceptId"]
        require(lang in LEGACY and anchors[parent]["entryKind"] == "base"
                and ref["lemma"] == anchors[parent]["terms"][lang], "Unknown form parent")
        observed[lang][parent].add(search_key(terms[lang]))
    require(anchors.keys() <= seen and len(seen) == PUBLICATION["detailed"]["entryCount"], "Incomplete archive")
    result = {}
    for lang, families in observed.items():
        groups = []
        for key in bases:
            words = sorted(families.get(key, ()))
            if not words:
                groups.append(None)
                continue
            lemma = search_key(anchors[key]["terms"][lang])
            prefix = os.path.commonprefix([lemma, *words])
            groups.append([len(lemma)-len(prefix), *(s[len(prefix):] for s in words)])
        result[lang] = groups
    return result, observed


def build(doc, path):
    entries = doc["entries"]
    keys = sorted(set().union(*(r.keys() for r in entries)) - {"terms"})
    lemmas, observed = compile_lemmas(doc, path)
    pack = dict(format="wordbricks.core.columns.v1", metadata={k:v for k,v in doc.items() if k != "entries"},
                sha256=sha(encode(doc)+b"\n"), columns={k:[r.get(k) for r in entries] for k in keys},
                terms={c:[r["terms"][c] for r in entries] for c in doc["languages"]},
                lemmas=lemmas, lemmaSha256=sha(encode(lemmas)))
    require(unpack(pack) == doc, "Lossy conversion")
    index = Core(pack)
    for lang, families in observed.items():
        expanded = defaultdict(set)
        for text, results in index._index(lang).items():
            for key, kind in results:
                if kind == "lemma":
                    expanded[key].add(text)
        require(expanded == families, "Form index differs from archive")
    return encode(pack) + b"\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="wordbricks-core.json")
    parser.add_argument("--sha256", required=True, help="From the published dictionary page")
    parser.add_argument("--archive", required=True, type=Path, help="Pinned wordbricks-dictionary.zip")
    parser.add_argument("--write", action="store_true", help="Replace the SDK bundle after full verification")
    args = parser.parse_args()
    require(not PACK.is_symlink(), "Linked SDK catalog")
    old = PACK.read_bytes() if PACK.exists() else None
    doc = read_public(args.source, args.sha256, unpack(json.loads(old)) if old else None)
    raw = build(doc, args.archive)
    if args.write and raw != old:
        require((PACK.read_bytes() if PACK.exists() else None) == old, "Concurrent SDK edition")
        save_result(PACK, raw)
    require(PACK.read_bytes() == raw, "SDK bundle is stale")
    print(doc["version"], len(doc["entries"]), "entries,", len(doc["directions"]), "directions,",
          PUBLICATION["detailed"]["composition"]["forms"], "forms verified")


if __name__ == "__main__":
    main()
