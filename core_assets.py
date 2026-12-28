"""Optional, hash-pinned Core modules. The default reader only opens local data."""
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import zlib

from core_library import CATALOG, LEGACY, QUERY_LIMIT, require
from local_catalog import encode, search_key, sha

ASSETS = CATALOG / "core-game.json"
ORIGIN = "https://wordbricks.vet-ka.uz/wordbricks-core/"
MODULES = "c1627062816f9eda22059b6eb39e36c9bab0449333f467bf5e91607c3265a391"
ASSET_DIGEST = "1633db169775a58312c456a3476148521764549c31dc484fc71aaf153a645aba"
FORM_LANGUAGES = frozenset(LEGACY - {"en"})
MAX_PART = 2 * 1024 * 1024
MAX_RAW = 12 * 1024 * 1024
# Witness for the installed queue's ordered, directed records. Never assign
# the old dataset token to a different set, even for a one-word change.
PAIR_DIGEST = "1c81e8a0155a65e4cc2be49e512ce5961a28d50b93ec97713fc69403726c5f2b"


def unpack_part(data, meta):
    require(len(data) == meta["byteCount"] and sha(data) == meta["sha256"]
            and 0 < len(data) <= MAX_PART and 0 < meta["rawBytes"] <= MAX_RAW,
            "Core module checksum mismatch")
    decoder = zlib.decompressobj()
    raw = decoder.decompress(data, meta["rawBytes"] + 1)
    require(decoder.eof and not decoder.unused_data and len(raw) == meta["rawBytes"],
            "Truncated or oversized Core module")
    rows = json.loads(raw)
    require(isinstance(rows, list) and len(rows) == meta["entries"], "Incomplete Core module")
    return rows


def _local_data(directory, name, meta):
    path = directory / (name + ".wbz")
    require(path.is_file() and path.resolve() == path and path.stat().st_size == meta["byteCount"] <= MAX_PART,
            "Missing or unsafe Core module: " + name)
    return path.read_bytes()


def local_part(directory, name, meta):
    return unpack_part(_local_data(directory, name, meta), meta)


def module_rows(directory, parts):
    """One part in memory at a time, with the same routing checks as SDK import."""
    for name, meta in parts.items():
        for row in local_part(directory, name, meta):
            lang = row.get("formOf", {}).get("language")
            expected = ("anchors" if lang in (None, "en") else
                        lang + "-" + sha(search_key(row["terms"][lang]).encode())[0])
            require(name == expected, "Form in wrong module")
            yield row


def load_assets():
    require(ASSETS.is_file() and not ASSETS.is_symlink() and ASSETS.stat().st_size < 1024 * 1024,
            "Missing or oversized Core game pack")
    raw = ASSETS.read_bytes()
    require(sha(raw) == ASSET_DIGEST, "Core game pack checksum mismatch")
    assets = json.loads(raw)
    require(assets["format"] == "wordbricks.core.game.v1" and assets["edition"] == MODULES,
            "Invalid Core game pack")
    return assets


class GameCatalog:
    """Complete offline four-language game profile, including reverse readings.

    For content tools and batch imports. The usual interactive lookup should
    use the much smaller multilingual Core and optional FormReader instead.
    """

    def __init__(self, directory):
        self.directory = Path(directory).resolve()
        assets = load_assets()
        self.edition = assets["edition"]
        self.parts = assets["parts"]

    def entries(self):
        for row in module_rows(self.directory, self.parts):
            row.pop("approvalSha256", None)
            row.update(row.pop("game"))
            yield row

    def lookup_many(self, language, words, *, target=None, basic=False):
        """Return all readings keyed by normalized spelling, in one local pass."""
        require(not isinstance(words, (str, bytes)), "Expected a collection of game queries")
        require(language in LEGACY and (target is None or target in LEGACY and target != language)
                and (not basic or target is not None), "Invalid game direction")
        results = {}
        for word in words:
            key = search_key(word)
            require(0 < len(key) <= QUERY_LIMIT, "Invalid game query")
            results[key] = []
        if not results:
            return results
        for row in self.entries():
            key = search_key(row["terms"][language])
            if key in results and (not basic or language+":"+target in row["compactEligiblePairs"]):
                results[key].append(row)
        for rows in results.values():
            rows.sort(key=lambda row: row["conceptId"])
        return results

    def lookup(self, language, word, *, target=None, basic=False):
        """Match WordCatalog's (entries, truncated) convention, without the network cap."""
        rows = self.lookup_many(language, [word], target=target, basic=basic)
        return rows[search_key(word)], False


def _folder(root, language):
    require(language in FORM_LANGUAGES, "Unknown Core forms language")
    path = Path(root).absolute() / "core" / MODULES[:16] / language
    require(path.resolve() == path, "Linked Core cache")
    return path


def installed_forms(root, language):
    """Missing optional language packs leave the offline lemma index usable."""
    if language in FORM_LANGUAGES:
        path = _folder(root, language)
        if path.exists():
            require(path.is_dir(), "Invalid local Core directory")
            return FormReader(path)
    return None


def _other_editions(target):
    """Bound the search to recent SDK cache folders for this language."""
    parent = target.parent
    candidates = []
    for previous in parent.parent.iterdir():
        if previous == parent or not re.fullmatch("[a-f0-9]{16}", previous.name):
            continue
        folder = previous / target.name
        try:
            if (not previous.is_symlink() and not folder.is_symlink()
                    and folder.resolve() == folder and folder.is_dir()):
                candidates.append((folder.stat().st_mtime_ns, folder))
        except (OSError, RuntimeError):
            continue  # Optional editions may disappear during an update.
    return [folder for _, folder in sorted(candidates, reverse=True)[:8]]


def _reuse_part(folders, name, meta):
    # Old indexes are not trusted. Compare with the *new* manifest, and stage
    # independent bytes so repairing one edition never modifies another.
    for folder in folders:
        try:
            data = _local_data(folder, name, meta)
            if sha(data) == meta["sha256"]:
                return data
        except (OSError, ValueError, RuntimeError):
            continue
    return None


def install_forms(root, language, *, directory=None, fetch=None):
    """Stage a whole language or repair only damaged cache entries on explicit request."""
    target = _folder(root, language)
    reader = FormReader(directory, fetch=fetch)
    parts = {k:v for k,v in reader.parts.items() if k.startswith(language + "-")}
    require(set(parts) == {language + "-" + d for d in "0123456789abcdef"}, "Missing form shards")
    fresh = not target.exists()
    needed = {}
    if fresh:
        needed = parts
    else:
        require(target.is_dir(), "Invalid local Core directory")
        for name, meta in parts.items():
            file = target / (name + ".wbz")
            require(file.resolve() == file and (not file.exists() or file.is_file()),
                    "Unsafe Core cache entry: " + name)
            if (not file.is_file() or file.stat().st_size != meta["byteCount"]
                    or sha(file.read_bytes()) != meta["sha256"]):
                needed[name] = meta
    if needed:
        target.parent.mkdir(parents=True, exist_ok=True)
        previous = _other_editions(target)
        with TemporaryDirectory(dir=target.parent) as tmp:
            staged = Path(tmp)
            for name, meta in needed.items():
                data = _reuse_part(previous, name, meta)
                if data is None:
                    data = reader._data(name)
                unpack_part(data, meta)
                (staged / (name + ".wbz")).write_bytes(data)
            if fresh:
                # A concurrent install can only win with a complete directory.
                try:
                    staged.rename(target)
                except OSError:
                    if not target.is_dir() or target.is_symlink():
                        raise
            else:
                # Do not touch the cache until every replacement is verified.
                for name in needed:
                    file = target / (name + ".wbz")
                    require(file.resolve() == file, "Linked Core cache entry: " + name)
                    (staged / file.name).replace(file)
    for name, meta in parts.items():
        local_part(target, name, meta)
    return target


class FormReader:
    """Resolve an observed inflection, never infer grammar from a partial hit."""

    def __init__(self, directory=None, *, fetch=None):
        require((directory is None) != (fetch is None), "Choose a local Core directory or an explicit fetcher")
        assets = load_assets()
        self.parts = assets["parts"]
        self.edition = assets["edition"]
        self.directory = Path(directory).resolve() if directory is not None else None
        self.fetch = fetch
        self._cache = {}

    def _data(self, name):
        meta = self.parts[name]
        if self.directory is not None:
            return _local_data(self.directory, name, meta)
        url = ORIGIN + self.edition[:16] + "/" + name + ".wbz"
        return self.fetch(url, meta["byteCount"])

    def lookup(self, language, query):
        if language not in FORM_LANGUAGES:
            return []
        key = search_key(query)
        require(0 < len(key) <= 256, "Invalid Core form query")
        name = language + "-" + sha(key.encode())[0]
        if name not in self._cache:
            rows = unpack_part(self._data(name), self.parts[name])
            if len(self._cache) >= 2:
                self._cache.pop(next(iter(self._cache)))
            self._cache[name] = rows
        return [deepcopy(r) for r in self._cache[name] if r["formOf"]["language"] == language
                and search_key(r["terms"][language]) == key]


def game_rows(assets, entries, checkpoint):
    """Expand approved directions over the shared headwords, preserving order."""
    header = assets["dataset"]
    result = []
    for i, (key, choices) in enumerate(assets["pairs"].items()):
        if i % 64 == 0:
            checkpoint()
        base = entries[key]
        require(base["entryKind"] == "base" and base["source"] == "catalog", "Invalid game anchor")
        sense = assets["senses"].get(key, base["sense"])
        terms = base["terms"]
        notes = assets["notes"].get(key, {})
        for direction, level in choices:
            src, dst = assets["directions"][direction].split(":")
            require(src != dst and src in LEGACY and dst in LEGACY and level in (1,2,3),
                    "Invalid Core game direction")
            revision = [key, "base", base["partOfSpeech"], sense, src, terms[src], dst, terms[dst],
                        [notes.get("target",""), notes.get(src,""), notes.get(dst,"")], ["","",[],""]]
            result.append(dict(conceptId=key, sourceLanguage=src, targetLanguage=dst, word=terms[src],
                               translation=terms[dst], sense=sense, translationRevision=sha(encode(revision)),
                               generationClass=level))
    require(sha(encode(result)) == PAIR_DIGEST, "Core game records changed")
    counts = Counter(r["sourceLanguage"]+"-"+r["targetLanguage"] for r in result)
    require(dict(counts) == header["pairCounts"], "Wrong Core game directions")
    return result
