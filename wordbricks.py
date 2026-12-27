"""Game dictionary and bounded, opt-in contribution jobs. Python 3.10+, stdlib."""
if __name__ == "__main__":
    import sys
    sys.dont_write_bytecode = True
    from first_run import require
    require()

import argparse
from http_body import checked_body
from diagnostics import record, REPO
from instance import data_folder
import collections
import hashlib
import io
import json
import os
import random
import re
import time
import ssl
import sys
import unicodedata
import urllib.request
import zipfile
from pathlib import Path

from local_catalog import (BASE_MANIFEST, DIGEST, ORIGIN, SLOTS, URL, VERSION, archive_metadata, dictionary_config,
                           encode, enough_translations, regular, search_key, sha, staged_result, validate_message)

BLOCKS = 32
CACHE = data_folder()
LANG = re.compile(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*")


def __getattr__(name):
    if name == "PUBLICATION":  # support historical imports without loading the archive at startup
        return archive_metadata()
    raise AttributeError(name)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def download(url, limit):
    if not (url == "https://wordbricks.vet-ka.uz/wordbricks-core.json" or
            re.fullmatch(r"https://wordbricks[.]vet-ka[.]uz/wordbricks-core/[0-9a-f]{16}/(?:ru|fr|uz)-[0-9a-f][.]wbz", url)
            or url.startswith((ORIGIN, f"https://api.github.com/repos/{REPO}/issues",
                           f"https://raw.githubusercontent.com/{REPO}/"))):
        raise ValueError("Unknown dictionary origin")
    context = ssl.create_default_context()
    if sys.platform == "darwin" and Path("/etc/ssl/cert.pem").is_file():
        context.load_verify_locations("/etc/ssl/cert.pem")
    opener = urllib.request.build_opener(_NoRedirect(), urllib.request.HTTPSHandler(context=context))
    with opener.open(url, timeout=60) as response:
        data = checked_body(response, limit)
    if len(data) > limit:
        raise ValueError("Too large")
    return data


def display_sense(entry):
    """Localize generated Russian grammar notes without modifying the published data."""
    text = entry["sense"]
    tags = {"noun": "существительное", "adjective": "прилагательное", "verb": "глагол"}
    for tag, label in tags.items():
        suffix = f" ({tag})"
        if text.endswith(suffix) and entry.get("partOfSpeech", tag) == tag:
            return text.removesuffix(suffix) + f" ({label})"
    form = entry.get("formOf") or {}
    if form.get("language") != "ru" or entry.get("partOfSpeech") != "noun":
        return text
    cases = {"nominative": "Именительный", "genitive": "Родительный", "dative": "Дательный",
             "accusative": "Винительный", "instrumental": "Творительный", "prepositional": "Предложный"}
    numbers = {"singular": "единственное", "plural": "множественное"}
    for analysis in form.get("analyses", []):
        if len(analysis) == 2:
            case, number = analysis
            suffix = f" Selected Russian {case} {number} reading."
            if case in cases and number in numbers and text.endswith(suffix):
                return text.removesuffix(suffix) + f" {cases[case]} падеж, {numbers[number]} число."
    return text


class WordCatalog:
    """Read one matching page of the full publication without fetching its ZIP."""
    def __init__(self, fetch=download):
        self.fetch = fetch
        self.cache = collections.OrderedDict()

    def _asset(self, meta):
        path = meta["file"]
        limit = meta.get("byteCount", 1024 * 1024)
        if (not re.fullmatch(r"(?:[a-z0-9-]+/)*[a-z0-9-]+[.]json", path)
                or type(limit) != int or not 0 < limit <= 1024 * 1024):
            raise ValueError("Invalid index descriptor")
        digest = meta["sha256"]
        if digest not in self.cache:
            data = self.fetch(ORIGIN + VERSION + "/" + path, limit)
            if sha(data) != digest or len(data) != meta.get("byteCount", len(data)):
                raise ValueError("Invalid dictionary data")
            value = json.loads(data)
            if value["schemaVersion"] != 1 or value["version"] != VERSION:
                raise ValueError("Wrong publication")
            self.cache[digest] = value
            if len(self.cache) > 12:
                self.cache.popitem(last=False)
        self.cache.move_to_end(digest)
        return self.cache[digest]

    def lookup(self, language, word, *, target=None, basic=False):
        """Exact spelling, up to four data chunks. Return entries and a truncation flag."""
        query = search_key(word)
        if not 0 < len(query) <= 128 or not LANG.fullmatch(language):
            raise ValueError("Invalid query")
        manifest = self._asset({"file":"manifest.json", "sha256":BASE_MANIFEST})
        if (manifest["searchNormalization"] != "nfkc-lower-apostrophe-v1"
                or language not in manifest["languages"]
                or target is not None and (target not in manifest["languages"] or target == language)
                or basic and target is None):
            raise ValueError("Invalid direction")
        groups = self._asset(manifest["searchIndexes"][language])["groups"]
        group = next((item for item in groups if item["prefix"] == query[0]), None)
        if not group:
            return [], False
        chunks = self._asset(group["index"])["chunks"]
        pages = [ch for ch in chunks if ch["minKey"] <= query <= ch["maxKey"]]
        files = {item["file"]: item for item in manifest["chunks"]}
        loaded, results = {}, []
        for page in pages[:4]:
            locators = self._asset(page)
            if locators["language"] != language or locators["format"] != "locators-v1":
                raise ValueError("Wrong search index")
            for loc in locators["entries"]:
                if loc["searchKey"] != query:
                    continue
                name = loc["file"]
                if name not in loaded:
                    if len(loaded) == 4:
                        return results, True
                    loaded[name] = self._asset(files[name])["entries"]
                index = loc["index"]
                if type(index) != int or not 0 <= index < len(loaded[name]):
                    raise ValueError("Bad word reference")
                entry = loaded[name][index]
                if entry["conceptId"] != loc["conceptId"] or search_key(entry["terms"][language]) != query:
                    raise ValueError("Mismatched reference")
                if target and not entry["terms"].get(target):
                    continue
                if basic and f"{language}:{target}" not in entry["compactEligiblePairs"]:
                    continue
                results.append(entry)
        return results, len(pages) > 4


def save_result(path, data):
    """Keep the previous verified file readable even if the app exits mid-write."""
    with staged_result(path, data) as temp:
        temp.replace(path)


def archive():
    path = CACHE / f"{VERSION}.zip"
    if path.exists():
        data = path.read_bytes()
    else:
        data = download(URL, 32 * 1024 * 1024)
    if sha(data) != DIGEST:
        raise ValueError("Unexpected archive. Do not use it. Check " + str(path))
    if not path.exists():
        save_result(path, data)
    return data


def key(s):
    return unicodedata.normalize("NFC", s.casefold().strip()).translate(
        str.maketrans({c: "'" for c in "‘’ʻʼ"}))


def validate_dataset(manifest, rows, version=VERSION):
    directions = collections.Counter(r["sourceLanguage"] + "-" + r["targetLanguage"] for r in rows)
    if (manifest["version"] != version or manifest["profile"] != "basic"
            or manifest["schemaVersion"] != 1 or not rows
            or len(rows) != manifest["pairCount"] or dict(directions) != manifest["pairCounts"]
            or len({r["conceptId"] for r in rows}) != manifest["entryCount"]
            or any(r[k] not in manifest["languages"] for r in rows for k in ("sourceLanguage", "targetLanguage"))):
        raise ValueError("Dictionary manifest mismatch")


class Dictionary:
    def __init__(self, data=None, version=VERSION, digest=DIGEST, *, checkpoint=lambda: None):
        checkpoint()
        if data is None:
            # The dataset ID also identifies outstanding leases and receipts.
            # Reuse it only after checking every reconstructed pair and revision.
            from core_assets import load_assets, game_rows
            from core_library import bundled
            assets = load_assets()
            self.manifest = assets["dataset"]
            if (version, digest) != (VERSION, DIGEST):
                raise ValueError("Wrong dataset digest")
            self.version, self.digest = version, digest
            self.rows = game_rows(assets, bundled().by_id, checkpoint)
            validate_dataset(self.manifest, self.rows, version)
            self.blocks = None
            return
        if sha(data) != digest:
            raise ValueError("Wrong dataset digest")
        self.version, self.digest = version, digest
        # Read only these two bounded data streams. Never extract or execute a job.
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if len(z.infolist()) > 4096:
                raise ValueError("Unexpected member count")
            for name, limit in (("dataset.json", 65536), ("pairs.jsonl", 32 * 1024 * 1024)):
                if z.getinfo(name).file_size > limit:
                    raise ValueError("Oversize dictionary")
            self.manifest = json.loads(z.read("dataset.json"))
            self.rows = []
            with z.open("pairs.jsonl") as f:
                for i, line in enumerate(f):
                    if i % 512 == 0:
                        checkpoint()
                    if len(line) > 16384 or len(self.rows) >= 80000:
                        raise ValueError("Oversize row set")
                    self.rows.append(json.loads(line))
        validate_dataset(self.manifest, self.rows, version)
        self.blocks = None

    def prepare(self):
        if self.blocks is not None:
            return
        self.index = {(r["conceptId"], r["sourceLanguage"], r["targetLanguage"],
                       key(r["word"]), key(r["translation"])) for r in self.rows}
        if len(self.index) != len(self.rows):
            raise ValueError("Duplicate dictionary records")
        self.blocks = [[] for _ in range(BLOCKS)]
        for row in sorted(self.index):
            self.blocks[hashlib.sha256(row[0].encode()).digest()[3] % BLOCKS].append(row)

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


def game_resource(source, target, *, length=None, difficulty=None, book=None):
    """One canonical representation for the standalone export and linked game projects."""
    from core_assets import MODULES
    from core_library import LEGACY, bundled, require
    require(isinstance(source, str) and isinstance(target, str) and source in LEGACY
            and target in LEGACY and source != target, "Invalid game direction")
    require(length is None or type(length) is int and length > 0, "Expected a positive word length")
    require(difficulty is None or type(difficulty) is int and 1 <= difficulty <= 3, "Expected difficulty 1, 2 or 3")
    if book is None:
        book = Dictionary()
    rows = list(book.select(source, target, length=length, difficulty=difficulty))
    require(rows, "No eligible game pairs for this selection")
    # Keep the exact game sense and translation revision alongside the word.
    # A translation available for UI use does not grant gameplay eligibility.
    selection = dict(source=source, target=target, length=length, difficulty=difficulty)
    sources = dict(bundled().sources, selection="Direction and optional length and difficulty filters applied.")
    document = dict(format="wordbricks.game.v1", edition=MODULES, catalogVersion=book.manifest["catalogVersion"],
                    selection=selection, pairCount=len(rows), pairs=rows, sources=sources)
    data = encode(document) + b"\n"
    return data, dict(pairCount=len(rows), byteCount=len(data), sha256=sha(data), edition=MODULES)


def export_game(path, source, target, *, length=None, difficulty=None, check=False):
    """Prepare or compare one reproducible offline game resource. Never overwrite a project."""
    from core_library import require
    path = Path(path)
    require(path.suffix.lower() == ".json" and not path.is_symlink(), "Expected a regular game JSON path")
    require(check or not path.exists(), "Use a new game JSON file or --check")
    data, receipt = game_resource(source, target, length=length, difficulty=difficulty)
    if check:
        require(path.exists() and regular(path, len(data)) and path.read_bytes() == data,
                "Missing, modified or outdated game export")
    else:
        with staged_result(path, data) as staged:
            os.link(staged, path)
    return receipt


def audit(book, part):
    """Find directed pairs without a matching inverse. They may be intentional."""
    if type(part) is not int or not 0 <= part < BLOCKS:
        raise ValueError("Block must be 0..31")
    book.prepare()
    rows = book.blocks[part]
    gaps = []
    for concept, src, dst, word, translation in rows:
        if (concept, dst, src, translation, word) not in book.index:
            gaps.append([concept, src, dst])
    return {"version": book.version, "block": part, "checked": len(rows),
            "digest": sha(encode(rows)), "missingReverse": gaps}


def audit_summary(reports, digest=DIGEST):
    return {
        "version": reports[0]["version"], "dataset": digest,
        "checked": sum(r["checked"] for r in reports),
        "missing": sum(len(r["missingReverse"]) for r in reports),
        "blocks": [{"block": r["block"], "checked": r["checked"],
                    "missing": len(r["missingReverse"]), "sha256": sha(encode(r))} for r in reports],
    }


def valid_release(version, digest):
    return (isinstance(version, str) and isinstance(digest, str)
            and re.fullmatch(r"[0-9]{4}(?:[.][0-9]{1,6}){2,5}", version) is not None
            and re.fullmatch("[a-f0-9]{64}", digest) is not None)


def next_audit(previous=None, fetch=download, *, checkpoint=lambda: None):
    """Poll public releases, never execute instructions or accept a URL from the feed."""
    checkpoint()
    current = json.loads(fetch(ORIGIN + "latest.json", 8192))
    version = current["version"]
    if current["schemaVersion"] != 1 or not valid_release(version, current["manifestSha256"]):
        raise ValueError("Invalid release")
    if previous and previous["version"] == version and previous["manifest"] == current["manifestSha256"]:
        return None
    if previous and tuple(map(int, version.split("."))) < tuple(map(int, previous["version"].split("."))):
        raise ValueError("Older release")
    base = ORIGIN + version + "/"
    checkpoint()
    raw = fetch(base + "manifest.json", 1024 * 1024)
    if sha(raw) != current["manifestSha256"]:
        raise ValueError("Wrong manifest digest")
    manifest = json.loads(raw)
    info = manifest["downloads"]["basic"]
    size = info["byteCount"]
    if (manifest["version"] != version or manifest["schemaVersion"] != 1
            or info["file"] != "wordbricks-basic.zip" or type(size) != int
            or not 0 < size <= 16 * 1024 * 1024):
        raise ValueError("Unexpected release")
    if version == VERSION:
        if info["sha256"] != DIGEST:
            raise ValueError("Pinned version changed")
        book = Dictionary(checkpoint=checkpoint)
    else:
        checkpoint()
        data = fetch(base + "wordbricks-basic.zip", size)
        if len(data) != size:
            raise ValueError("Wrong dictionary size")
        book = Dictionary(data, version, info["sha256"], checkpoint=checkpoint)
    checkpoint()
    book.prepare()
    book.release = {"version": version, "manifest": current["manifestSha256"]}
    return book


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
    registry = json.loads((Path(__file__).resolve().parent / "catalog/languages.json").read_bytes())
    pilot = {row["code"] for row in registry["languages"] if row["ui"] == "pilot"}
    locales = {memory["source"].casefold()}
    for lang in memory["languages"]:
        if not LANG.fullmatch(lang) or lang.casefold() in locales or lang.lower() in {"con", "prn", "aux", "nul"}:
            raise ValueError("Invalid language")
        locales.add(lang.casefold())
        items = []
        missing[lang] = []
        for k, text in strings.items():
            entry = memory["messages"].get(k, {})
            if entry.get("original") != text or lang not in entry:
                missing[lang].append(k)
                continue
            validate_message(text, entry[lang])
            items.append({"id": k, "value": entry[lang]})
        translated = sum(row["value"].strip() != strings[row["id"]].strip() for row in items)
        if lang.split("-")[0] not in pilot and enough_translations(translated, len(strings)):
            packs[lang] = encode({"locale": lang, "revision": revision, "items": items})
    if not packs:
        raise ValueError("Нет готовых языков для распространения")
    manifest = {"revision": revision, "languages": [
        {"locale": lang, "sha256": sha(data)} for lang, data in packs.items()]}
    output.mkdir(parents=True, exist_ok=True)
    for lang, data in packs.items():
        save_result(output / (lang + ".json"), data)
    save_result(output / "manifest.json", encode(manifest))
    return missing


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    p = argparse.ArgumentParser()
    cmds = p.add_subparsers(dest="command", required=True)
    a = cmds.add_parser("contribute")
    mode = a.add_mutually_exclusive_group(required=True)
    mode.add_argument("--block", type=int, choices=range(BLOCKS))
    mode.add_argument("--all", action="store_true")
    cmds.add_parser("doctor")
    v = cmds.add_parser("verify")
    v.add_argument("issue", type=int)
    review = cmds.add_parser("review")
    review.add_argument("--block", type=int, choices=range(BLOCKS), required=True)
    review.add_argument("--item", type=int)
    review.add_argument("--decision", choices=["allow", "exclude", "unsure"])
    cmds.add_parser("check")
    game = cmds.add_parser("export-game", help="Prepare one offline game resource from approved Core pairs")
    game.add_argument("source")
    game.add_argument("target")
    game.add_argument("output", type=Path)
    game.add_argument("--length", type=int, help="Normalized source word length")
    game.add_argument("--difficulty", choices=(1, 2, 3), type=int)
    game.add_argument("--check", action="store_true", help="Compare an existing resource without writing")
    install = cmds.add_parser("install-forms", help="Attach one language for exact offline form lookup")
    install.add_argument("language", choices=("ru", "fr", "uz"))
    location = install.add_mutually_exclusive_group(required=True)
    location.add_argument("--source", type=Path, help="Verified local Core module directory")
    location.add_argument("--download", action="store_true", help="Fetch the selected language from WordBricks")
    lookup = cmds.add_parser("lookup")
    lookup.add_argument("language")
    lookup.add_argument("word")
    lookup.add_argument("--core", action="store_true", help="Search the offline multilingual Core")
    modules = lookup.add_mutually_exclusive_group()
    modules.add_argument("--historical", action="store_true", help="Search the archived public game index online")
    modules.add_argument("--all-readings", type=Path, metavar="DIR",
                         help="Search all four-language game modules offline, including reverse forms")
    modules.add_argument("--forms", type=Path, help="Include exact forms from a local Core module directory")
    modules.add_argument("--fetch-forms", action="store_true", help="Load one verified form shard from WordBricks")
    lookup.add_argument("--to", help="Return a Core result in this target language")
    lookup.add_argument("--concept", help="Require this exact concept ID in Core")
    lookup.add_argument("--core-file", type=Path, help="Read a newer public Core JSON for this lookup only")
    lookup.add_argument("--sha256", help="Published digest of --core-file")
    phrase = cmds.add_parser("phrase", help="Look up one complete interface label or expression offline")
    phrase.add_argument("language")
    phrase.add_argument("text")
    phrase.add_argument("--to", required=True)
    phrase.add_argument("--sense", default="", help="Exact expression context, for example planet or ceasefire")
    b = cmds.add_parser("build")
    b.add_argument("source", type=Path)
    b.add_argument("memory", type=Path)
    b.add_argument("out", type=Path)
    args = p.parse_args()
    try:
        run(args)
    except Exception as exc:
        print("Local report only:", record(args.command, exc), file=sys.stderr)
        raise SystemExit(str(exc)) from None


def run(args):
    if args.command == "doctor":
        from launch import main as desktop
        raise SystemExit(desktop(doctor=True))
    if args.command == "phrase":
        import project
        config = project.manifest(args.language, [args.to], words=False)
        value, kind = project.lookup(config, args.to, for_export=True)("", args.text, sense=args.sense)
        print(encode(dict(source=args.language, target=args.to, kind=kind, text=value,
                          matched=kind!="original")).decode())
        return
    if args.command == "export-game":
        report = export_game(args.output, args.source, args.target, length=args.length,
                             difficulty=args.difficulty, check=args.check)
        print(encode(report).decode())
        return
    if args.command == "install-forms":
        from core_assets import install_forms
        path = install_forms(CACHE, args.language, directory=args.source,
                             fetch=download if args.download else None)
        print("Core", args.language, path)
        return
    if args.command == "lookup":
        from core_library import Core, PACK, bundled
        from core_assets import FormReader, installed_forms
        if (args.core_file is None) != (args.sha256 is None):
            raise ValueError("--core-file and --sha256 are required together")
        if getattr(args, "all_readings", None):
            from core_assets import GameCatalog
            if args.core_file or args.core:
                raise ValueError("Use the fixed game profile separately from multilingual Core")
            game = GameCatalog(args.all_readings)
            entries, more = game.lookup(args.language, args.word, target=args.to)
            if args.concept is not None:
                entries = [r for r in entries if args.concept in
                           (r["conceptId"], r.get("formOf", {}).get("baseConceptId"))]
            print(encode(dict(entries=entries, truncated=more, edition=game.edition,
                              sources=bundled().sources)).decode())
            return
        if getattr(args, "historical", False):
            if args.core or args.concept or args.core_file:
                raise ValueError("Use historical and Core lookup separately")
            entries, more = WordCatalog().lookup(args.language, args.word, target=args.to)
            print(encode({"entries": entries, "truncated": more}).decode())
            return
        if getattr(args, "forms", None):
            forms = FormReader(args.forms)
        elif getattr(args, "fetch_forms", False):
            forms = FormReader(fetch=download)
        else:
            forms = installed_forms(CACHE, args.language)
        library = (Core(json.loads(PACK.read_bytes()), update=args.core_file, digest=args.sha256)
                   if args.core_file else bundled())
        entries = library.lookup(args.language, args.word, target=args.to, concept_id=args.concept, forms=forms)
        print(encode(dict(entries=entries, truncated=False, version=library.version,
                          ambiguous=len(entries)>1, sources=library.sources)).decode())
        return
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
        book.prepare()
        print("Manifest verified", book.manifest["languages"])
        return
    if args.command in {"review", "verify"}:
        from contribute import review_cli, verify_issue
        if args.command == "verify":
            print(verify_issue(book, args.issue))
        else:
            review_cli(book, args)
        return
    if args.all:
        reports = [audit(book, i) for i in range(BLOCKS)]
        summary = audit_summary(reports)
        save_result(CACHE / "audit.json", encode(summary))
        print("Checked", summary["checked"], "Review", summary["missing"],
              "Load %.3fs. Audit %.3fs. Local .work/audit.json" % (loaded-start, time.monotonic()-loaded))
        return
    result = audit(book, args.block)
    elapsed = time.monotonic() - loaded
    path = CACHE / f"block-{args.block}.json"
    save_result(path, encode(result))
    print(f"Loaded in {loaded-start:.3f}s. Audit {elapsed:.3f}s.")
    print("Checked", result["checked"], "pairs. Review", len(result["missingReverse"]))
    print(path, sha(path.read_bytes()), "No results sent.")


if __name__ == "__main__":
    main()
