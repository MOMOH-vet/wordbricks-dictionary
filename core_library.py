"""Offline, sense-preserving access to WordBricks Core. No automatic text replacement."""
from collections import defaultdict
from copy import deepcopy
from functools import lru_cache
import json
import os
from pathlib import Path
import unicodedata

from local_catalog import PUBLICATION, VERSION, encode, search_key, sha, staged_result

CATALOG = Path(__file__).resolve().parent / "catalog"
PACK = CATALOG / "core.json"
LANGUAGES = {r["code"]:r["nativeName"] for r in json.loads((CATALOG / "languages.json").read_bytes())["languages"]}
LEGACY = {"en", "fr", "ru", "uz"}
LIMIT = 16 * 1024 * 1024
QUERY_LIMIT = 256


def require(ok, message):
    if not ok:
        raise ValueError(message)


def checked_text(text, limit):
    return (isinstance(text, str) and 0 < len(text) <= limit and text == text.strip()
            and text.isprintable() and unicodedata.normalize("NFC", text) == text
            and not any(c in text for c in "<>{}"))


def validate(doc):
    """Require the exact public wire format, version and provenance."""
    require(doc["format"] == "wordbricks.core.v1" and doc["languages"] == LANGUAGES
            and doc["baseVersion"] == VERSION and doc["baseManifestSha256"] == PUBLICATION["manifestSha256"]
            and doc["sources"]["license"] == "https://creativecommons.org/licenses/by-sa/4.0/"
            and doc["sources"]["attribution"] and doc["sources"]["status"]
            and doc["version"] == sha(encode({k:v for k,v in doc.items() if k != "version"}))[:16],
            "Wrong or corrupt Core edition")
    entries = doc["entries"]
    by_id = {row["conceptId"]:row for row in entries}
    require(len(by_id) == len(entries) and list(by_id) == sorted(by_id)
            and doc["directions"] == {a+"-"+b:len(entries) for a in LANGUAGES for b in LANGUAGES if a != b},
            "Incomplete directions or duplicate concept")
    for key, row in by_id.items():
        terms = row["terms"]
        require(checked_text(key, 128) and checked_text(row["sense"], 512)
                and row["entryKind"] in ("base","form") and row["source"] in ("catalog","reviewed")
                and checked_text(row["partOfSpeech"], 48) and terms.keys() == LANGUAGES.keys()
                and all(checked_text(value, 256 if row["source"] == "catalog" and lang in LEGACY else 128)
                        for lang,value in terms.items()), "Invalid Core entry")
        if row["entryKind"] == "form":
            ref = row["formOf"]
            parent = by_id.get(ref["baseConceptId"])
            require(parent and parent["entryKind"] == "base" and ref["analyses"]
                    and ref["language"] in LANGUAGES and parent["terms"][ref["language"]] == ref["lemma"],
                    "Orphan Core form")
    distinct = {code:len({search_key(r["terms"][code]) for r in entries if r["entryKind"] == "base"})
                for code in LANGUAGES}
    require(distinct == doc["distinctBases"] and min(distinct.values()) >= 4900, "Incomplete Core edition")
    return by_id


def unpack(pack):
    """Columns reduce repeated UTF-8 data in the signed desktop ZIP. Rebuild the public JSON byte for byte."""
    require(pack["format"] == "wordbricks.core.columns.v1", "Unsupported Core format")
    fields, terms = pack["columns"], pack["terms"]
    count = len(fields["conceptId"])
    require(terms.keys() == LANGUAGES.keys() and count > 0
            and all(len(col) == count for col in (*fields.values(), *terms.values())),
            "Incomplete Core columns")
    entries = []
    for i in range(count):
        row = {field:values[i] for field,values in fields.items() if values[i] is not None}
        row["terms"] = {code:values[i] for code,values in terms.items()}
        entries.append(row)
    doc = dict(pack["metadata"], entries=entries)
    require(sha(encode(doc)+b"\n") == pack["sha256"] and sha(encode(pack["lemmas"])) == pack["lemmaSha256"],
            "Core checksum mismatch")
    return doc


def read_public(path, digest, previous=None):
    """Only import the caller's local file with an independently supplied published digest."""
    require(not path.is_symlink() and path.is_file() and path.stat().st_size <= LIMIT, "Invalid Core file")
    with path.open("rb") as stream:
        raw = stream.read(LIMIT + 1)
    require(len(raw) <= LIMIT and sha(raw) == digest, "Core checksum mismatch")
    doc = json.loads(raw)
    require(encode(doc) + b"\n" == raw, "Unexpected Core encoding")
    by_id = validate(doc)
    if previous:
        require(all(by_id.get(r["conceptId"]) == r for r in previous["entries"]), "Changed or lost Core entry")
        require(previous["sources"] == doc["sources"], "Review Core provenance before updating")
    return doc


def export_public(path):
    """Publish a complete local file without overwriting existing user data."""
    require(path.suffix.lower() == ".json" and not path.exists() and not path.is_symlink(), "New JSON file required")
    doc = unpack(json.loads(PACK.read_bytes()))
    validate(doc)
    with staged_result(path, encode(doc) + b"\n") as tmp:
        os.link(tmp, path)


class Core:
    """Search all seven languages by spelling, by ID, or by recorded family."""

    def __init__(self, pack, *, update=None, digest=None):
        doc = unpack(pack)
        self.by_id = validate(doc)
        if update is not None:
            doc = read_public(update, digest, doc)
            self.by_id = {r["conceptId"]:r for r in doc["entries"]}
        self.version = doc["version"]
        self.sources = doc["sources"]
        self.directions = doc["directions"]
        self._indexes = {}
        self._lemmas = pack["lemmas"]
        self._bases = [r for r in self.by_id.values() if r["entryKind"] == "base" and r["source"] == "catalog"]
        self._children = defaultdict(list)
        for row in self.by_id.values():
            if row["entryKind"] == "form":
                self._children[row["formOf"]["baseConceptId"]].append(row["conceptId"])
        composition = PUBLICATION["detailed"]["composition"]
        require(len(self._bases) == composition["base"] and self._lemmas.keys() <= LEGACY
                and all(len(v) == len(self._bases) for v in self._lemmas.values())
                and sum(len(group)-1 for col in self._lemmas.values() for group in col if group)
                + sum(r["entryKind"] == "form" and r["source"] == "catalog" for r in self.by_id.values())
                == composition["forms"], "Incomplete form index")

    def family(self, concept_id):
        """Return the base and explicitly translated forms, never unrelated homographs."""
        entry = self.by_id[concept_id]
        base = entry["formOf"]["baseConceptId"] if entry["entryKind"] == "form" else concept_id
        return [deepcopy(self.by_id[k]) for k in [base, *self._children.get(base, ())]]

    def _index(self, lang):
        if lang not in self._indexes:
            table = defaultdict(list)
            for key, row in self.by_id.items():
                kind = row["entryKind"]
                if kind == "form" and row["partOfSpeech"] == "verb":
                    kind = "example"
                table[search_key(row["terms"][lang])].append((key,kind))
            # Suffixes are a lossless encoding of *observed* surfaces of one
            # specific base. Never apply a paradigm to an unlisted lemma.
            if lang in self._lemmas:
                for row, group in zip(self._bases, self._lemmas[lang], strict=True):
                    if not group:
                        continue
                    lemma = search_key(row["terms"][lang])
                    trim = group[0]
                    require(type(trim) == int and 0 <= trim <= len(lemma), "Invalid lemma prefix")
                    stem = lemma[:len(lemma)-trim]
                    for suffix in group[1:]:
                        table[stem + suffix].append((row["conceptId"],"lemma"))
            self._indexes[lang] = table
        return self._indexes[lang]

    def lookup(self, language, word, *, target=None, concept_id=None):
        """Exact whole terms only. A lemma hit is explicitly distinct from a translated surface."""
        require(language in LANGUAGES and (target is None or target in LANGUAGES and target != language),
                "Invalid Core direction")
        query = search_key(word)
        require(0 < len(query) <= QUERY_LIMIT, "Invalid Core query")
        results = []
        for key,kind in self._index(language).get(query, ()):
            if concept_id is not None and concept_id != key:
                continue
            row = deepcopy(self.by_id[key])
            row["match"] = kind
            if target:
                field = {"lemma":"lemmaTranslation", "example":"example"}.get(kind, "translation")
                row[field] = row["terms"][target]
            results.append(row)
        return results


@lru_cache(maxsize=1)
def bundled():
    return Core(json.loads(PACK.read_bytes()))
