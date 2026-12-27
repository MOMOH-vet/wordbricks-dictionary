"""Build the offline SDK from a verified Core reference and language modules."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path
import sys
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core_library import Core, LEGACY, PACK, read_public, require, unpack
from core_assets import ASSETS, ASSET_DIGEST, MODULES, local_part, game_rows, module_rows
from wordbricks import archive_metadata, encode, save_result, search_key, sha


def archive_rows(path):
    meta = archive_metadata()["detailed"]
    require(not path.is_symlink() and path.is_file() and path.stat().st_size == meta["byteCount"],
            "Expected the full pinned ZIP")
    with path.open("rb") as stream:
        digest = hashlib.sha256()
        for block in iter(lambda:stream.read(1024*1024), b""):
            digest.update(block)
        require(digest.hexdigest() == meta["sha256"], "Wrong detailed ZIP")
        with ZipFile(stream) as archive, archive.open("entries.jsonl") as entries:
            for line in entries:
                row = json.loads(line)
                require(row["review"]["status"] == "approved", "Unreviewed archive record")
                yield row


def game_pack(doc, path, meta):
    """Use the same terms as Core. Only the eligibility matrix and sense exceptions are extra."""
    anchors = {r["conceptId"]:r for r in doc["entries"] if r["source"] == "catalog"}
    game = meta["game"]
    languages = game["languages"]
    directions = [a+":"+b for a in languages for b in languages if a!=b]
    counts = Counter()
    pairs, senses, notes = {}, {}, {}
    for row in local_part(path, "anchors", meta["parts"]["anchors"]):
        key = row["conceptId"]
        rules = row["game"]
        if not rules["compactEligiblePairs"]:
            continue
        classes = {c["pair"]:c["generationClass"] for c in rules["generationClasses"]}
        pairs[key] = [[directions.index(d), classes[d]] for d in rules["compactEligiblePairs"]]
        counts.update(d.replace(":", "-") for d in rules["compactEligiblePairs"])
        if row["sense"] != anchors[key]["sense"]:
            senses[key] = row["sense"]
        if row.get("referenceNotes") or row.get("referenceTargetLanguage"):
            notes[key] = dict(row.get("referenceNotes", {}), target=row.get("referenceTargetLanguage", ""))
    dataset = dict(schemaVersion=1, profile="basic", version=doc["baseVersion"],
                   catalogVersion=game["catalogVersion"], languages=languages,
                   generationPolicy=game["generationPolicy"], sourceSha256=meta["sourceSha256"],
                   # These are properties of the frozen queue contract, not of future Core additions.
                   status="partial-migration", licenseFile="licenses.json",
                   semanticBacklogRecords=1, semanticBacklogPending=1,
                   entryCount=len(pairs), pairCount=sum(counts.values()), pairCounts=counts)
    assets = dict(format="wordbricks.core.game.v1", edition=MODULES, parts=meta["parts"], dataset=dataset,
                  directions=directions, pairs=pairs, senses=senses, notes=notes)
    # Verify the actual on-disk ordering, including the legacy queue identity.
    raw = encode(assets) + b"\n"
    game_rows(json.loads(raw), anchors, lambda: None)
    return raw


def compile_lemmas(doc, rows, expected_count):
    """Round-trip every attested form to its actual parent and preserve competing readings."""
    anchors = {r["conceptId"]:r for r in doc["entries"] if r["source"] == "catalog"}
    bases = [k for k,r in anchors.items() if r["entryKind"] == "base"]
    seen = set()
    observed = defaultdict(lambda:defaultdict(set))
    for row in rows:
        key, terms = row["conceptId"], row["terms"]
        require(key not in seen, "Repeated or unverified Core row")
        seen.add(key)
        if key in anchors:
            ref = anchors[key]
            require(row["partOfSpeech"] == ref["partOfSpeech"] and row["entryKind"] == ref["entryKind"]
                    and row.get("formOf") == ref.get("formOf") and terms.items() <= ref["terms"].items(),
                    "Core entries disagree with the input")
            continue
        require(row["entryKind"] == "form", "Published base missing in Core")
        ref = row["formOf"]
        lang, parent = ref["language"], ref["baseConceptId"]
        require(lang in LEGACY and anchors[parent]["entryKind"] == "base"
                and ref["lemma"] == anchors[parent]["terms"][lang], "Unknown form parent")
        observed[lang][parent].add(search_key(terms[lang]))
    require(anchors.keys() <= seen and len(seen) == expected_count, "Incomplete Core input")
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


def build(doc, rows, expected_count):
    entries = doc["entries"]
    keys = sorted(set().union(*(r.keys() for r in entries)) - {"terms"})
    lemmas, observed = compile_lemmas(doc, rows, expected_count)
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
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--modules", type=Path, help="Directory containing the pinned Core module manifest")
    inputs.add_argument("--archive", type=Path, help="Compatibility check against a historical dictionary ZIP")
    parser.add_argument("--write", action="store_true", help="Replace the SDK bundle after full verification")
    args = parser.parse_args()
    require(not PACK.is_symlink(), "Linked SDK catalog")
    old = PACK.read_bytes() if PACK.exists() else None
    doc = read_public(args.source, args.sha256, unpack(json.loads(old)) if old else None)
    if args.modules:
        require(not ASSETS.is_symlink(), "Linked game pack")
        old_game = ASSETS.read_bytes() if ASSETS.exists() else None
        path = args.modules.resolve()
        manifest = path / "manifest.json"
        require(not manifest.is_symlink() and manifest.stat().st_size <= 65536, "Invalid module manifest")
        data = manifest.read_bytes()
        require(sha(data) == MODULES, "Unexpected Core modules")
        meta = json.loads(data)
        expected_count = meta["entries"]
        raw = build(doc, module_rows(path, meta["parts"]), expected_count)
        game = game_pack(doc, path, meta)
        require(sha(game) == ASSET_DIGEST, "Review the generated game pack digest before updating")
        if args.write and old_game != game:
            require(not ASSETS.is_symlink() and (ASSETS.read_bytes() if ASSETS.exists() else None) == old_game
                    and (PACK.read_bytes() if PACK.exists() else None) == old, "Concurrent SDK edition")
            save_result(ASSETS, game)
        require(ASSETS.read_bytes() == game, "SDK game pack is stale")
    else:
        require(not args.write, "Use --modules to update the SDK")
        expected_count = archive_metadata()["detailed"]["entryCount"]
        raw = build(doc, archive_rows(args.archive), expected_count)
    if args.write and raw != old:
        require((PACK.read_bytes() if PACK.exists() else None) == old, "Concurrent SDK edition")
        save_result(PACK, raw)
    require(PACK.read_bytes() == raw, "SDK bundle is stale")
    bases = sum(r["entryKind"] == "base" and r["source"] == "catalog" for r in doc["entries"])
    print(doc["version"], len(doc["entries"]), "entries,", len(doc["directions"]), "directions,",
          expected_count - bases, "forms verified")


if __name__ == "__main__":
    main()
