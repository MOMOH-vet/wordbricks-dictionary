"""Reviewed, offline translation units shared by projects, the SDK and the plugin."""
from collections import defaultdict
from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path
import re
import unicodedata

from local_catalog import (NAMES, UI_NAMES, encode, localization_tables, phrases,
                           regular, search_key, sha, unique_keys, validate_message)

FORMAT = "wordbricks.library.v1"
MAX_BYTES = 16 * 1024 * 1024
MAX_ENTRIES = 50000
ID = re.compile(r"[a-z][a-z0-9_]*(?:[.-][a-z0-9_]+)+")
LOCALE = re.compile(r"[a-z]{2,3}(?:-[A-Z][a-z]{3})?(?:-(?:[A-Z]{2}|[0-9]{3}))?")
KINDS = ("ui", "word", "form", "phrase", "expression")
# Keep this subset of the Connect parameter grammar available in the offline plugin.
PRINTF = re.compile(r"%%|%(?:[0-9]+\$)?[-+#0']*(?:[0-9]+|\*(?:[0-9]+\$)?)?(?:\.(?:[0-9]+|\*(?:[0-9]+\$)?)?)?"
                    r"(?:hh|ll|[hljztL])?[diuoxXfFeEgGaAcCsSp@]")


def check(condition, message):
    if not condition:
        raise ValueError(message)


def read_json(path, limit=MAX_BYTES):
    path = Path(path)
    check(regular(path, limit), "Expected a bounded, local JSON file")
    data = path.read_bytes()
    check(len(data) <= limit, "File grew while reading")
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique_keys)


def identifier(key):
    check(isinstance(key, str) and len(key) <= 128 and ID.fullmatch(key), "Invalid translation ID")
    return key


def language(code, name):
    check(isinstance(code, str) and LOCALE.fullmatch(code) and isinstance(name, str)
          and 0 < len(name) <= 80 and name.strip() == name and name.isprintable()
          and "<" not in name and ">" not in name and UI_NAMES.get(code, name) == name,
          "Invalid language code or native name")


def label(key):
    check(isinstance(key, str) and 0 < len(key) <= 256 and key.isprintable()
          and key == key.strip() and not key.startswith(("@", "name_")), "Invalid or protected project key")


def _formats(text):
    fixed, movable = [], []
    for token in PRINTF.findall(text):
        (movable if re.match(r"%[0-9]+\$", token) else fixed).append(token)
    return fixed, sorted(movable)


def checked_pair(original, value):
    validate_message(original, value)
    check(value == value.strip() and unicodedata.is_normalized("NFC", value)
          and not re.search(r"[\x7f-\x9f\ud800-\udfff\ufffd]", value)
          and _formats(original) == _formats(value), "Invalid text or changed parameters")


def validate_entry(key, row, languages):
    identifier(key)
    check(isinstance(row, dict) and row.get("kind") in KINDS, "Invalid translation kind")
    expected = {"kind", "context", "terms"}
    if row["kind"] == "form":
        expected.add("formOf")
        identifier(row.get("formOf"))
    check(set(row) == expected, "Unexpected fields in " + key)
    context, terms = row["context"], row["terms"]
    check(isinstance(context, str) and 0 < len(context) <= 512 and context == context.strip()
          and context.isprintable() and not set("<>") & set(context), "Missing or invalid context: " + key)
    check(isinstance(terms, dict) and 2 <= len(terms) <= len(languages)
          and terms.keys() <= languages.keys(), "Invalid terms in " + key)
    original = next(iter(terms.values()))
    for value in terms.values():
        checked_pair(original, value)


def core_entry(key):
    """Address a Core surface by ID. A lemma hint or a verb example is not a translation."""
    from core_library import bundled as core
    row = core().by_id.get(identifier(key).removeprefix("core."))
    check(row and key.startswith("core."), "Unknown Core word")
    unit = dict(kind="word", context=row["sense"], terms=dict(row["terms"]))
    if row["entryKind"] == "form":
        check(row["partOfSpeech"] != "verb", "A Core usage example cannot be used as a translation")
        unit.update(kind="form", formOf="core." + row["formOf"]["baseConceptId"])
    return unit


def compact(key, row):
    """Only additional languages are stored for a pinned Core meaning."""
    if not key.startswith("core."):
        return row
    base = core_entry(key)
    extra = {k:v for k,v in row["terms"].items() if k not in NAMES}
    check(extra and row == {**base, "terms":{**base["terms"], **extra}},
          "Core meanings are immutable")
    return {"core":sha(encode(base)), "terms":extra}


class Library:
    """No fuzzy substitution. Identical spellings can carry different meanings."""
    def __init__(self, entries, languages=None):
        if languages is None:
            languages = {}
        check(isinstance(languages, dict) and len(NAMES.keys() | languages.keys()) <= 128,
              "Invalid language registry")
        for code, name in languages.items():
            language(code, name)
        self._languages = {**NAMES, **languages}
        check(isinstance(entries, dict) and len(entries) <= MAX_ENTRIES, "Invalid library size")
        self._entries = deepcopy(entries)
        self._index = defaultdict(list)
        self._core_terms = defaultdict(list)
        for key in sorted(self._entries):
            row = self._entries[key]
            if identifier(key).startswith("core."):
                base = core_entry(key)
                check(isinstance(row, dict) and set(row) == {"core", "terms"}
                      and row["core"] == sha(encode(base)) and isinstance(row["terms"], dict)
                      and row["terms"] and row["terms"].keys().isdisjoint(NAMES),
                      "Check the Core meaning and additional language columns")
                base["terms"].update(row["terms"])
                row = self._entries[key] = base
            validate_entry(key, row, self._languages)
            for code, text in row["terms"].items():
                if not key.startswith("core."):
                    self._index[code, text].append(key)
                elif code not in NAMES:
                    self._core_terms[code, search_key(text)].append(key)
        for key, row in self._entries.items():
            if row["kind"] == "form":
                parent = self.entry(row["formOf"])
                check(parent["kind"] == "word" and row["terms"].keys() <= parent["terms"].keys(),
                      "Unknown or incomplete base word: " + key)
        encoded = encode(self._document())
        check(len(encoded) <= MAX_BYTES, "Library is too large")
        self.revision = sha(encoded)
        self.complete = frozenset(code for code in self._languages if code in UI_NAMES and
                                  (code in NAMES or self._entries and
                                   all(code in row["terms"] for row in self._entries.values())))
        # A newly translated lexical meaning may exist in just one extra
        # language. It must not switch off a complete interface in another.
        interface = [row for key, row in self._entries.items() if not key.startswith("core.")]
        self.ui_complete = self.complete | frozenset(
            code for code in self._languages if code in UI_NAMES and interface
            and all(code in row["terms"] for row in interface))

    @classmethod
    def parse(cls, document):
        check(isinstance(document, dict) and set(document) == {"format", "languages", "entries"}
              and document["format"] == FORMAT and isinstance(document["languages"], dict),
              "Expected " + FORMAT)
        return cls(document["entries"], document["languages"])

    @classmethod
    def load(cls, path):
        return cls.parse(read_json(path))

    @property
    def languages(self):
        return dict(self._languages)

    def _document(self):
        return {"format": FORMAT, "languages": self._languages,
                "entries": {k:compact(k,v) for k,v in self._entries.items()}}

    def document(self):
        return deepcopy(self._document())

    def entry(self, key):
        if identifier(key).startswith("core.") and key not in self._entries:
            return core_entry(key)
        check(key in self._entries, "Unknown translation ID: " + key)
        return deepcopy(self._entries[key])

    def core_hits(self, source, text, target):
        """Resolve approved extra columns in this edition, including local corrections."""
        from core_library import bundled as core
        catalog = core()
        hits = catalog.lookup(source, text) if source in UI_NAMES else []
        query = search_key(text)
        known = {hit["conceptId"] for hit in hits}
        for key in self._core_terms.get((source, query), ()):
            ident = key.removeprefix("core.")
            if ident not in known:
                row = catalog.localized(ident)
                hits.append(dict(row, match=row["entryKind"]))
        for hit in hits:
            if hit["match"] != "example":
                hit["terms"] = self.entry("core." + hit["conceptId"])["terms"]
                if source not in NAMES and search_key(hit["terms"].get(source, "")) != query:
                    continue
            if target in hit["terms"]:
                field = {"lemma":"lemmaTranslation", "example":"example"}.get(hit["match"], "translation")
                hit[field] = hit["terms"][target]
            yield hit

    def find(self, source, text, target, *, include_core=False):
        check(source in self._languages and target in self._languages and source != target
              and isinstance(text, str), "Invalid language pair or text")
        keys = list(self._index.get((source, text), ()))
        if include_core and 0 < len(text) <= 256 and text.strip():
            for hit in self.core_hits(source, text, target):
                key = "core." + hit["conceptId"]
                if (hit["match"] in ("base", "form") and hit["terms"].get(source) == text
                        and key not in keys):
                    keys.append(key)
        result = []
        for key in keys:
            row = self.entry(key)
            result.append(dict(id=key, kind=row["kind"], context=row["context"],
                               value=row["terms"].get(target),
                               **({"formOf":row["formOf"]} if "formOf" in row else {})))
        return result

    def resolve(self, key, source, text, target):
        row = self._entries.get(key)
        if not row and key.startswith("core."):
            row = core_entry(key)
        if not row or source == target or not text or row["terms"].get(source) != text:
            return None
        return row["terms"].get(target)


@lru_cache(maxsize=2)
def bundled(*, extended=True):
    """Index existing sources once, without making another copy on disk."""
    names = UI_NAMES if extended else NAMES
    ui, lines, games, extra = localization_tables(extended)
    entries = Library.parse(extra).document()["entries"]
    def add(key, kind, context, terms):
        check(key not in entries, "Duplicate translation ID: " + key)
        entries[key] = dict(kind=kind, context=context, terms=terms)
    basic = {code:phrases(code, words=False)[0] for code in names}
    uses = {"44":"Подтвердить действие", "45":"Вернуть исходные настройки",
            "47":"Выйти из игры", "52":"Завершить действие",
            "111":"Загрузка данных", "115":"Обновить версию приложения"}
    for key in basic["ru"]:
        add("catalog." + key, "ui", uses.get(key, "catalog." + key),
            {code:labels[key] for code, labels in basic.items()})
    check(ui["languages"] == list(names), "UI registry drift")
    for key, values in ui["items"].items():
        add("ui." + key, "ui", key, dict(zip(names, values, strict=True)))
    for values in games["ui"]:
        terms = dict(zip(names, values, strict=True))
        add("game." + sha(encode(terms["ru"]))[:20], "ui", "Игровой интерфейс", terms)
    for values in lines:
        sense = values[-1] if len(values) == len(names) + 1 else ""
        terms = dict(zip(names, values[:-1] if sense else values, strict=True))
        key = "sense." + sense if sense else "line." + sha(encode(terms["ru"]))[:20]
        add(key, "expression" if sense else "phrase", sense or "dialogue", terms)
    if extended and names.keys() - NAMES.keys():
        from core_library import bundled as core
        catalog = core()
        for key, row in catalog.by_id.items():
            if row["entryKind"] == "form" and row["partOfSpeech"] == "verb":
                continue
            unit = "core." + key
            check(unit not in entries, "Duplicate Core reference")
            terms = {code:values[key] for code,values in catalog.additional.items() if key in values}
            if terms:
                entries[unit] = {"core":sha(encode(core_entry(unit))), "terms":terms}
    return Library(entries, extra["languages"])


def bind_key(key, entry_id, raw):
    """An ARB note is part of a key's meaning. Keep its bytes out of the shared catalog."""
    label(key)
    identifier(entry_id)
    if "@" + key not in raw:
        return entry_id
    return {"id": entry_id, "metadataSha256": sha(encode(raw["@" + key]))}


class Bindings:
    """An explicit mapping belongs to one project. A stale mapping never falls through."""
    def __init__(self, library, mapping, raw):
        check(isinstance(mapping, dict) and 0 < len(mapping) <= MAX_ENTRIES, "Expected project bindings")
        self.library = library
        self.keys = {}
        for key, value in mapping.items():
            entry = identifier(value.get("id") if isinstance(value, dict) else value)
            check(key in raw and value == bind_key(key, entry, raw), "Unknown key or changed metadata: " + key)
            library.entry(entry)
            self.keys[key] = entry
        lexical = {key:library.entry(key) for key in set(self.keys.values()) if key.startswith("core.")}
        self.revision = sha(encode([library.revision, mapping, lexical]))

    def resolve(self, key, source, text, target):
        return self.library.resolve(self.keys[key], source, text, target)


def for_project(bindings, library, raw):
    if bindings is None:
        check(library is None, "A shared library needs project bindings")
        return None
    if not isinstance(library, Library):
        library = Library.load(library) if library is not None else bundled()
    return Bindings(library, read_json(bindings, 4 * 1024 * 1024), raw)
