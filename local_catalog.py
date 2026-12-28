"""Offline catalog and UI lookup shared by the SDK and WordBricks plugin. Python 3.10+."""
import ast
from collections import Counter
from contextlib import contextmanager
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import unicodedata


def unique_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Repeated fields")
    return obj


# Frozen identifiers in Core v1, installed v1 UI labels and outstanding review
# receipts. Their meaning must not change when an archive moves or is retired.
VERSION = "2026.11.28.1.1"
BASE_MANIFEST = "f3bce5f4a4b7f758322d7cbbfd4424444e8635842f65647134380afe177b573b"
DIGEST = "7b96e4935921869adac83c0bf9840a870ffd25b9b5bf4dc30e88634e1e933e52"
ORIGIN = "https://wordbricks.vet-ka.uz/data/dictionary/"
URL = ORIGIN + VERSION + "/wordbricks-basic.zip"
SLOTS = re.compile(r"\{[a-zA-Z][a-zA-Z0-9_]*\}")

CATALOG = Path(__file__).resolve().parent / "catalog" / "v1"
PHRASES_ONLY = "153582b156525eedff3b3db7af40c1f8635ad7d5"
COMMIT = "5b72a221de515258281af224fa6d2c8b523f459f"
EXTENDED = "69bfaa795083f4e249a0d2f94092641d73fbc23b"
LOCALE = re.compile(r"[a-z]{2,3}(?:-[A-Z][a-z]{3})?(?:-(?:[A-Z]{2}|[0-9]{3}))?")
REGISTRY = json.loads((CATALOG.parent / "languages.json").read_bytes(), object_pairs_hook=unique_keys)
LANGUAGES = REGISTRY["languages"]
# Core v1 and the installed desktop UI retain their original column contract.
# Project localization can add complete columns without rewriting those files.
NAMES = {row["code"]: row["nativeName"] for row in LANGUAGES}
SUPPLEMENTS = {row["code"]:row for row in REGISTRY.get("supplements", ())}
if (len(SUPPLEMENTS) != len(REGISTRY.get("supplements", ())) or SUPPLEMENTS.keys() & NAMES.keys()
        or any(not LOCALE.fullmatch(k) for k in SUPPLEMENTS)):
    raise ValueError("Invalid localization registry")
UI_LANGUAGES = [*LANGUAGES, *SUPPLEMENTS.values()]
UI_NAMES = {row["code"]:row["nativeName"] for row in UI_LANGUAGES}


def language_rules(registry):
    """One reviewed locale map for local lookup and generated Connect clients."""
    rows = [*registry["languages"], *registry.get("supplements", ())]
    if any(not isinstance(row, dict) or not isinstance(row.get("code"), str)
           or not LOCALE.fullmatch(row["code"]) for row in rows):
        raise ValueError("Invalid language code")
    codes = {row["code"] for row in rows}
    rules = registry.get("rules", {})
    if not isinstance(rules, dict) or len(codes) != len(rows) or rules.keys() - codes:
        raise ValueError("Unknown or duplicate locale")
    aliases, cardinal, marks, numerals = {}, {}, {}, {}
    for row in rows:
        code = row["code"]
        rule = rules.get(code, {})
        if not isinstance(rule, dict) or rule.keys() - {"cardinal", "numberWords", "aliases", "punctuation", "homographs"}:
            raise ValueError("Unknown language rule: " + code)
        tags = rule.get("aliases", [])
        pairs = rule.get("homographs", [])
        if (not isinstance(tags, list) or not isinstance(rule.get("numberWords", False), bool)
                or not isinstance(pairs, list)
                or any(not isinstance(pair, list) or len(pair) < 2
                       or not all(isinstance(key, str) and key for key in pair)
                       or len(set(pair)) != len(pair) for pair in pairs)
                or len({frozenset(pair) for pair in pairs}) != len(pairs)):
            raise ValueError("Invalid language rule: " + code)
        for tag in (code, *tags):
            if (not isinstance(tag, str) or not LOCALE.fullmatch(tag) or tag.lower() in aliases
                    or tag.split("-")[0] != code.split("-")[0]
                    or ("-" in code and (tag == code.split("-")[0] or
                        (len(tag.split("-")[1]) == 4 and tag.split("-")[1] != code.split("-")[1])))):
                raise ValueError("Unsupported or conflicting language tag: " + str(tag))
            aliases[tag.lower()] = code
        cardinal[code] = rule.get("cardinal", "one")
        if cardinal[code] not in ("one", "zeroOne", "oneFewMany"):
            raise ValueError("Unknown cardinal rule: " + code)
        marks[code] = rule.get("punctuation", ".!?,")
        if (not isinstance(marks[code], str) or len(marks[code]) != 4
                or len(set(marks[code])) != 4 or not all(
                unicodedata.category(c).startswith("P") and ord(c) <= 65535 for c in marks[code])):
            raise ValueError("Expected four punctuation marks: " + code)
        if rule.get("numberWords"):
            numerals[code] = "words"
    columns = {}
    for chars in marks.values():
        for index, char in enumerate(chars):
            if columns.setdefault(char, index) != index:
                raise ValueError("Conflicting punctuation")
    return aliases, cardinal, marks, numerals


ALIASES, CARDINAL, PUNCTUATION, NUMBER_WORDS = language_rules(REGISTRY)
MARKS = "".join(dict.fromkeys(PUNCTUATION.values()))


def catalog_files(*, lexical=True):
    """Files for a complete, offline UI compiler or a full dictionary consumer."""
    return ("catalog/languages.json", "catalog/ui.json", "catalog/shared.json",
            "connect/expressions.json", "connect/games.json",
            *(f"catalog/v1/{code}.json" for code in UI_NAMES),
            *(f"catalog/{code}.json" for code in SUPPLEMENTS),
            *(("catalog/core.json", *(f"catalog/core-{code}.json" for code in SUPPLEMENTS))
              if lexical else ()))


def locale_code(value):
    """Resolve device locales without guessing the script of an ambiguous language."""
    tag = value.lower().replace("_", "-") if isinstance(value, str) else ""
    if tag in ALIASES:
        return ALIASES[tag]
    if re.fullmatch(r"[a-z]{2,3}(?:-[a-z]{4})?-(?:[a-z]{2}|[0-9]{3})", tag):
        return ALIASES.get(tag.rsplit("-", 1)[0])
    return None


# v1 files with one spelling for both w./t. IDs use the same pinned extended revision.
# This is a storage detail, independent of whether a UI language is ready to ship.
EXTENDED_CODES = frozenset(("de", "ja", "kk", *SUPPLEMENTS))
PILOT = {row["code"]: row["nativeName"] for row in UI_LANGUAGES if row["ui"] == "pilot"}
BUNDLED = {row["code"] for row in UI_LANGUAGES if row.get("bundled")}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def archive_metadata():
    """Open the historical download descriptors only for explicit compatibility operations."""
    path = CATALOG.parent / "dictionary.json"
    if not regular(path, 8192):
        raise ValueError("Invalid historical dictionary metadata")
    data = json.loads(path.read_bytes(), object_pairs_hook=unique_keys)
    if (sha(encode(data)) != "52d722a010c88025da5ac9109dbab160df9d209107a257f1b6189f2a46467a57"
            or data["version"] != VERSION or data["manifestSha256"] != BASE_MANIFEST
            or data["basic"]["sha256"] != DIGEST):
        raise ValueError("Unexpected historical dictionary")
    return data


def __getattr__(name):
    if name == "PUBLICATION":  # older SDK users import this as a dict
        return archive_metadata()
    raise AttributeError(name)


def dictionary_config(full=False):
    basic = {"version": VERSION, "url": URL, "sha256": DIGEST, "rows": "pairs.jsonl",
             "metadata": "dataset.json", "licenses": ["licenses.json", "license-references/"]}
    if full:
        base = ORIGIN + VERSION + "/"
        detail = archive_metadata()["detailed"]
        basic.update(manifest=base + "manifest.json", manifestSha256=BASE_MANIFEST,
                     detailed={"url": base + detail["file"], "rows": "entries.jsonl",
                               **{k: detail[k] for k in ("byteCount", "entryCount", "composition", "sha256")}})
    return basic


def search_key(text):
    # nfkc-lower-apostrophe-v1, identical to the public dictionary index.
    text = unicodedata.normalize("NFKC", text).lower()
    return " ".join(text.translate(str.maketrans({c:"'" for c in "’ʼ‘`ʻʽ"})).split())


@contextmanager
def staged_result(path, data):
    """Flush the complete file before publishing it under its final name."""
    path.parent.mkdir(parents=True, exist_ok=True)
    f = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    temp = Path(f.name)
    try:
        with f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        yield temp
    finally:
        temp.unlink(missing_ok=True)


def save_result(path, data):
    """Keep the previous verified file readable even if the app exits mid-write."""
    with staged_result(path, data) as temp:
        temp.replace(path)


def validate_message(source, target):
    for text in (source, target):
        if not isinstance(text, str) or not text.strip() or len(text) > 1000:
            raise ValueError("Invalid string")
        if re.search(r"[{}<>\x00-\x08\x0b-\x1f\u202a-\u202e\u2066-\u2069]", SLOTS.sub("", text)):
            raise ValueError("Only plain text and simple {name} placeholders supported")
    if sorted(SLOTS.findall(source)) != sorted(SLOTS.findall(target)):
        raise ValueError("Placeholder mismatch")


def enough_translations(translated, total):
    """Keep the distribution threshold identical for local and product packs."""
    return 0 < total and 0 <= translated <= total and 2 * translated >= total


def regular(path, limit):
    info = path.lstat()
    return (stat.S_ISREG(info.st_mode) and info.st_size <= limit
            and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _labels(path, raw, *, locale=None, languages=None):
    if not isinstance(raw, dict):
        raise ValueError("Неверный формат строк")
    # Local authoring can opt into script-specific packs without making them
    # selectable by clients using the original two-letter registry.
    if languages is None and (locale in SUPPLEMENTS or
            any(path.stem.replace("_","-").endswith(code) or
                str(raw.get("@@locale", "")).replace("_","-") == code for code in SUPPLEMENTS)):
        languages = UI_NAMES
    if languages is not None:
        inferred = re.search(r"(?:^|_)([a-z]{2,3}(?:[-_][A-Z][a-z]{3})?(?:[-_](?:[A-Z]{2}|[0-9]{3}))?)$", path.stem)
        suffix = inferred[1].replace("_", "-") if inferred else None
        marked = suffix if suffix and (suffix in languages or "-" in suffix or "_" in path.stem) else None
        declared = raw.get("@@locale", marked or locale)
        code = declared.replace("_", "-") if isinstance(declared, str) else ""
        if code not in languages or (marked and code != marked) or (locale is not None and code != locale):
            raise ValueError("Missing or conflicting resource language")
        return code, _text_labels(raw), raw
    inferred = re.search(r"(?:^|_)([a-z]{2})(?:[_-][A-Z]{2})?$", path.stem)
    # A two-letter resource name like ui.json can be unlabeled. A real
    # locale suffix or a declaration in the file still takes precedence.
    marked = inferred and (inferred[1] in NAMES or "_" in path.stem)
    lang = raw.get("@@locale", inferred[1] if marked else locale)
    lang = re.split("[-_]", lang)[0] if isinstance(lang, str) else ""
    if lang not in NAMES or (locale is not None and lang != locale):
        raise ValueError("Язык строк пока не поддерживается")
    return lang, _text_labels(raw), raw


def _text_labels(raw):
    labels = {k: v for k, v in raw.items() if not k.startswith("@")}
    if not labels or not all(isinstance(v, str) for v in labels.values()):
        raise ValueError("Проверьте строки проекта")
    return labels


def read_arb(path, *, locale=None, languages=None):
    if path.suffix.lower() != ".arb" or not regular(path, 4 * 1024 * 1024):
        raise ValueError("Нужен ARB до 4 МБ")
    return _labels(path, json.loads(path.read_bytes(), object_pairs_hook=unique_keys), locale=locale, languages=languages)


def read_strings(path, *, locale=None, languages=None):
    """Read a flat JSON, ARB or literal UI_TEXT module. Never execute project code."""
    if path.suffix.lower() == ".json":
        if not regular(path, 4 * 1024 * 1024):
            raise ValueError("Нужен JSON до 4 МБ")
        return _labels(path, json.loads(path.read_bytes(), object_pairs_hook=unique_keys), locale=locale, languages=languages)
    if path.suffix.lower() != ".py":
        return read_arb(path, locale=locale, languages=languages)
    if not regular(path, 256 * 1024):
        raise ValueError("Нужен модуль Python до 256 КБ")
    try:
        body = ast.parse(path.read_text(encoding="utf-8-sig")).body
    except (SyntaxError, RecursionError) as exc:
        raise ValueError("Проверьте синтаксис модуля со строками") from exc
    if (len(body) != 1 or not isinstance(body[0], ast.Assign) or len(body[0].targets) != 1
            or not isinstance(body[0].targets[0], ast.Name) or body[0].targets[0].id != "UI_TEXT"
            or not isinstance(body[0].value, ast.Dict)):
        raise ValueError("Нужен модуль только с UI_TEXT = {ключ: строка}")
    table = body[0].value
    if not all(isinstance(node, ast.Constant) and isinstance(node.value, str)
               for node in table.keys + table.values):
        raise ValueError("Нужны строковые литералы")
    raw = unique_keys([(k.value, v.value) for k, v in zip(table.keys, table.values)])
    if any(not k or k.startswith("@") for k in raw):
        raise ValueError("Нужны непустые ключи без @ в начале")
    return _labels(path, raw, locale=locale, languages=languages)


def read_source(path):
    return (read_strings(path) if path.suffix.lower()==".json" else read_arb(path))[:2]


def _phrase_data(lang, words):
    if lang not in UI_NAMES:
        raise ValueError("Неизвестный язык")
    data = (CATALOG / (lang + ".json")).read_bytes()
    if lang in SUPPLEMENTS and sha(data) != SUPPLEMENTS[lang]["labelsSha256"]:
        raise ValueError("Check the installed label column")
    pack = json.loads(data)
    if pack["wordSource"]["sha256"] != DIGEST:
        raise ValueError("Проверьте версию словаря")
    if not words:
        # Reconstruct the original pinned UI-only payload, including whitespace.
        # Previously generated manifests must still match byte for byte.
        del pack["wordSource"]
        pack["items"] = [item for item in pack["items"] if not item["id"].startswith(("w.", "t."))]
        data = (json.dumps(pack, ensure_ascii=False, indent=2) + "\n").encode()
    return pack, data


def phrases(lang, *, words=True):
    pack, data = _phrase_data(lang, words)
    items = {item["id"]: item["value"] for item in pack["items"]}
    # Extended v1 catalogs do not invent case variants. A source label
    # has exactly one lookup ID, but the target covers both spellings in old packs.
    unique = source_labels(lang, items)
    if (pack["locale"] != lang or pack["revision"] != CATALOG.name or not items
            or len(items) != len(pack["items"]) or len(set(unique.values())) != len(unique)):
        raise ValueError("Проверьте каталог")
    return items, sha(data)


def source_labels(lang, items):
    if lang not in EXTENDED_CODES:
        return items
    if any(text != items.get("t." + key[2:]) for key,text in items.items() if key.startswith("w.")):
        raise ValueError("Проверьте регистр подписей")
    return {key:text for key,text in items.items() if not key.startswith("w.")}


def local_labels(lang, word):
    if lang not in UI_NAMES:
        return []
    query = search_key(word)
    ids = [k for k,v in phrases(lang)[0].items() if k.startswith("w.") and search_key(v) == query]
    return [dict(local=True, sense="Подпись предмета из локального набора",
                 terms={code:phrases(code)[0][key] for code in UI_NAMES}) for key in ids]


def counts(config=None):
    ids = ([r["id"] for r in config["originals"]] if config else phrases("ru")[0])
    return sum(not k.startswith(("w.", "t.")) for k in ids), sum(k.startswith("t.") for k in ids)


def manifest(source, languages, *, words=True):
    original, _ = phrases(source, words=words)
    if not languages or len({source, *languages}) != len(languages) + 1:
        raise ValueError("Выберите языки")
    extended = any(code in EXTENDED_CODES for code in (source, *languages))
    packs = []
    for lang in languages:
        # Existing engines fetch whole files by immutable Git revision. For the
        # extended catalog the UI-only choice restricts the source index.
        strings, digest = phrases(lang, words=words or extended)
        if extended and not words:
            strings = {k:v for k,v in strings.items() if not k.startswith(("w.", "t."))}
        if strings.keys() != original.keys():
            raise ValueError("Неполный каталог")
        for key, text in strings.items():
            validate_message(original[key], text)
        entry = {"locale": lang, "sha256": digest}
        if lang in BUNDLED:
            # The pinned revision predates this locale. Keep the exact
            # bytes (including LF on Windows) under the same SHA-256 check.
            entry["bundled"] = (CATALOG / (lang + ".json")).read_bytes().decode("utf-8")
        packs.append(entry)
    config = {"format": "wordbricks.phrases.v1", "source": source,
              "catalog": EXTENDED if extended else COMMIT if words else PHRASES_ONLY, "revision": CATALOG.name,
              "originals": [{"id": k, "value": v} for k, v in source_labels(source, original).items()],
              "languages": packs}
    if words:
        config["wordSource"] = json.loads((CATALOG / (source + ".json")).read_bytes())["wordSource"]
    return config


# Only explicitly listed proper names. Never apply these rules to general UI text.
LATIN = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
                 "a b v g d e yo zh z i y k l m n o p r s t u f kh ts ch sh shch - y - e yu ya".split()))


def latin_name(name):
    parts = []
    for c in name:
        part = LATIN.get(c.lower())
        if part is None:
            parts.append(c)
        elif part != "-":
            parts.append((part.upper() if name.isupper() else part.capitalize()) if c.isupper() else part)
    return "".join(parts) or name


def apply_names(config, names):
    if not isinstance(names, dict) or len(names) > 512:
        raise ValueError("Invalid name list")
    def proper(value):
        return (isinstance(value, str) and 0 < len(value) <= 64 and value[0].isalpha()
                and all(c.isalpha() or c in " -’'ʻ" for c in value))
    for original, overrides in names.items():
        if (not proper(original) or not isinstance(overrides, dict) or
                any(k not in UI_NAMES or not proper(v) for k,v in overrides.items())):
            raise ValueError("Invalid name or alias")
    if names:
        config["names"] = names
        for lang in config["languages"]:
            code = lang["locale"]
            latin = config["source"] == "ru" and code in ("en","fr","uz","de")
            lang["names"] = [{"id":name, "value":values.get(code, latin_name(name) if latin else name)}
                             for name, values in sorted(names.items())]


def overrides(config):
    """Index only the current source. Keep other directions when languages change."""
    rows = config.get("overrides", [])
    if not isinstance(rows, list):
        raise ValueError("Проверьте правки проекта")
    result, seen = {}, set()
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {"source", "locale", "id", "original", "value"}
                or not all(isinstance(v, str) for v in row.values())):
            raise ValueError("Неверный формат правки")
        src, lang, key, text = (row[k] for k in ("source", "locale", "id", "original"))
        if (src not in UI_NAMES or lang not in UI_NAMES or src == lang or
                key and (key.startswith("@") or key != key.strip() or len(key) > 256
                         or not key.isprintable())):
            raise ValueError("Проверьте язык и ключ строки")
        try:
            validate_message(text, row["value"])
        except ValueError as exc:
            raise ValueError("Нужен обычный текст до 1000 символов с теми же переменными {имя}") from exc
        if (src, lang, key, text) in seen:
            raise ValueError("Повторная правка одной строки")
        seen.add((src, lang, key, text))
        if src == config["source"]:
            result[lang, key, text] = row["value"]
    return result


def project_path(folder):
    if (folder / "Assets").is_dir() and (folder / "ProjectSettings").is_dir():
        return folder / "Assets" / "Resources" / "wordbricks.json"
    if any(folder.glob("*.uproject")):
        return folder / "Content" / "WordBricks" / "wordbricks.json"
    return folder / "wordbricks.json"


def automatic_targets(source, manual=()):
    """Keep explicit choices, add stable locales in registry order, never add a pilot."""
    if (source not in UI_NAMES or not isinstance(manual, (list, tuple))
            or any(code not in UI_NAMES or code == source for code in manual)
            or len(set(manual)) != len(manual)):
        raise ValueError("Проверьте исходный язык и выбор переводов")
    return [*manual, *(row["code"] for row in UI_LANGUAGES if row["ui"] == "catalog"
                       and row["code"] != source and row["code"] not in manual)]


def expanded_config(config):
    """Resolve a saved opt-in against this SDK without writing to the project."""
    if not config or "languageSelection" not in config:
        return config
    source = config["source"]
    selected = [row["locale"] for row in config["languages"]]
    languages = automatic_targets(source, selected)
    if selected == languages:
        return config
    result = manifest(source, languages, words="wordSource" in config)
    apply_names(result, config.get("names", {}))
    for key in ("languageSelection", "overrides", "dictionary"):
        if key in config:
            result[key] = config[key]
    return result


def check_selection(selection, languages):
    """The expanded list can be from an older SDK. Its saved manual subset is authoritative."""
    if (not isinstance(selection, dict) or set(selection) != {"mode", "manual"}
            or selection["mode"] != "all" or not isinstance(selection["manual"], list)
            or any(not isinstance(code, str) or code not in languages for code in selection["manual"])
            or len(set(selection["manual"])) != len(selection["manual"])):
        raise ValueError("Проверьте режим выбора языков")
    return selection


def read_config(folder):
    target = project_path(folder)
    if target.is_symlink() or not target.resolve().is_relative_to(folder.resolve()):
        raise ValueError("Проверьте путь проекта")
    if not target.exists():
        return None
    if not regular(target,1024*1024):
        raise ValueError("Слишком большой файл")
    previous = json.loads(target.read_bytes(), object_pairs_hook=unique_keys)
    try:
        if previous["format"] == "wordbricks.phrases.v1":
            if previous.get("revision") != CATALOG.name:
                raise ValueError("Другая редакция wordbricks.json. Проверьте совместимость перед переносом")
            expected = manifest(previous["source"], [row["locale"] for row in previous["languages"]],
                                words="wordSource" in previous)
            if (previous.get("catalog") != expected["catalog"] or
                    any(a.get("sha256") != b["sha256"] for a,b in zip(previous["languages"],expected["languages"]))):
                raise ValueError("Базовые пакеты v1 не совпадают. Проверьте версию SDK и исходный wordbricks.json")
            apply_names(expected, previous.get("names", {}))
            if "languageSelection" in previous:
                expected["languageSelection"] = check_selection(
                    previous["languageSelection"], [row["locale"] for row in previous["languages"]])
            if "overrides" in previous:
                overrides(previous)
                expected["overrides"] = previous["overrides"]
            # Older UI manifests carry a compatibility link to the game
            # archive. Verify it if present without adding it to new UIs.
            if "dictionary" in previous:
                expected["dictionary"] = dictionary_config("detailed" in previous["dictionary"])
        else:
            expected = {"format": "wordbricks.dictionary.v1", "dictionary": dictionary_config(True)}
        if previous == expected:
            return previous
        if previous["format"] == "wordbricks.phrases.v1":
            raise ValueError("Нарушена целостность wordbricks.json. Проверьте изменения проекта")
        if isinstance(previous["format"], str) and previous["format"].startswith("wordbricks.phrases."):
            raise ValueError("Неизвестная версия подключения wordbricks.json")
    except (KeyError, TypeError):
        pass
    raise ValueError("Файл wordbricks.json уже занят")


def source_rows(source, config):
    if source:
        lang, labels, raw = read_strings(source)
        if lang != config["source"]:
            raise ValueError("Изменился исходный язык")
        return labels, raw
    return {item["id"]: item["value"] for item in config["originals"]}, {}


def supplement(code, *, lexical=False):
    """Read only the release-pinned columns named by the shipped registry."""
    spec = SUPPLEMENTS[code]
    name = ("core-" if lexical else "") + code + ".json"
    raw = (CATALOG.parent / name).read_bytes()
    if sha(raw) != spec["coreSha256" if lexical else "columnSha256"]:
        raise ValueError("Unexpected localization column: " + code)
    doc = json.loads(raw, object_pairs_hook=unique_keys)
    expected = "wordbricks.core.language.v1" if lexical else "wordbricks.localization.column.v1"
    if doc["format"] != expected or doc["locale"] != code:
        raise ValueError("Wrong localization column")
    return doc


@lru_cache(maxsize=2)
def localization_tables(extended=True):
    """Private, read-only tables used by the compiler, Connect and offline plugin."""
    def read(path):
        return json.loads((CATALOG.parents[1]/path).read_bytes(), object_pairs_hook=unique_keys)
    ui, lines = read("catalog/ui.json"), read("connect/expressions.json")
    games, shared = read("connect/games.json"), read("catalog/shared.json")
    if ui["format"] != "wordbricks.ui.v1" or ui["languages"] != list(NAMES):
        raise ValueError("Проверьте языки библиотеки интерфейса")
    source = sha(encode([ui,lines,games,shared]))
    for code, spec in SUPPLEMENTS.items() if extended else ():
        doc = supplement(code)
        if (doc["source"] != source or doc["ui"].keys() != ui["items"].keys()
                or doc["shared"].keys() != shared["entries"].keys()
                or doc["patterns"].keys() != games["patterns"].keys()):
            raise ValueError("Translation column needs review: " + code)
        for key, row in ui["items"].items():
            row.append(doc["ui"][key])
        for row, text in zip(lines, doc["expressions"], strict=True):
            row.insert(len(ui["languages"]), text)
        for row, text in zip(games["ui"], doc["games"], strict=True):
            row.append(text)
        for key, variants in games["patterns"].items():
            variants[code] = doc["patterns"][key]
        for key, row in shared["entries"].items():
            row["terms"][code] = doc["shared"][key]
        shared["languages"][code] = spec["nativeName"]
        ui["languages"].append(code)
    return ui, lines, games, shared


@lru_cache(maxsize=len(UI_NAMES))
def game_labels(source):
    games = localization_tables()[2]
    result, patterns = {}, {}
    for words in games["ui"]:
        if len(words) != len(UI_NAMES):
            raise ValueError("Неполный набор игровых подписей")
        row = dict(zip(UI_NAMES, words))
        if row[source] in result:
            raise ValueError("Повтор игровой подписи")
        result[row[source]] = row
    for translations in games["patterns"].values():
        for form in translations[source].split("|"):
            patterns[form.lower()] = translations
    return result, patterns, games["words"]


LIBRARY_KINDS = frozenset(("catalog", "game", "ui", "expression"))
APOSTROPHES = str.maketrans({c: "'" for c in "‘’ʻʼ"})


def _line_key(text):
    return text.lower().translate(APOSTROPHES)


@lru_cache(maxsize=1)
def _line_library():
    """Index complete lines by source language, optional meaning and spelling."""
    ui, lines, _, _ = localization_tables()
    index = {}
    ambiguous = set()
    for kind, rows in (("ui", ui["items"].values()), ("expression", lines)):
        for row in rows:
            if len(row) != len(UI_NAMES) and (kind != "expression" or len(row) != len(UI_NAMES) + 1):
                raise ValueError("Неполный перевод")
            sense = row[-1] if len(row)>len(UI_NAMES) else ""
            terms = dict(zip(UI_NAMES, row[:len(UI_NAMES)], strict=True))
            for lang, term in terms.items():
                validate_message(row[0], term)
                key = (lang, sense, _line_key(term))
                if lang in SUPPLEMENTS and (key in index or key in ambiguous):
                    ambiguous.add(key)
                    index.pop(key, None)
                    continue
                if key in index:
                    raise ValueError("Неоднозначная строка без отдельного контекста")
                index[key] = terms, kind
    return index, sha(encode([ui, lines]))


def _line_value(index, source, lang, text, sense):
    match = index.get((source, sense, _line_key(text)))
    if match is None:
        return None
    terms, kind = match
    value = terms[lang]
    if "{" in value:
        slots = {s.lower():s for s in SLOTS.findall(text)}
        value = SLOTS.sub(lambda m: slots[m[0]], value)
        validate_message(text, value)
    return value, kind


def game_value(data, source, lang, text):
    """Match a whole game label or objective from the same templates as Connect."""
    labels, patterns, words = data
    slot = re.search(r"\{count\}", text, re.IGNORECASE)
    key = text.replace(slot[0], "{count}") if slot else text
    if key in labels:
        value = labels[key][lang]
        return value.replace("{count}", slot[0]) if slot else value
    if not text or "#" in text or "|" in text or len(text) > 1000:
        return None
    suffix = text[-1] if text[-1] in MARKS else ""
    term = text.removesuffix(suffix).lower()
    match = re.search("[0-9]+", term)
    if not match and source in NUMBER_WORDS:
        match = next((m for m in re.finditer(r"[^\W\d_]+", term) if m[0] in words), None)
    if not match:
        return None
    digits = words.get(match[0], match[0])
    row = patterns.get(term[:match.start()] + "#" + term[match.end():])
    if not row or not re.fullmatch("0|[1-9][0-9]{0,8}", digits):
        return None
    forms = row[lang].split("|")
    n = int(digits)
    if CARDINAL[lang] == "oneFewMany" and len(forms) > 1:
        if 11 <= n % 100 <= 14:
            index = 2
        else:
            index = 0 if n % 10 == 1 else 1 if 2 <= n % 10 <= 4 else 2
    else:
        index = 0 if len(forms) == 1 or n == 1 or (CARDINAL[lang] == "zeroOne" and n == 0) else 1
    end = PUNCTUATION[lang][MARKS.index(suffix) % 4] if suffix else ""
    return forms[index].replace("#", digits) + end


def lookup(config, lang, *, for_export=False, shared=None):
    if shared and (lang not in UI_NAMES or config["source"] not in UI_NAMES or not config.get("catalog")):
        # Standalone authoring can use an additional language without making
        # up a v1 manifest, or guessing that two scripts are interchangeable.
        def exact(key, text, *, sense=""):
            value = shared.resolve(key, config["source"], text, lang) if key in shared.keys else None
            return (value, "shared") if value is not None else (text, "original")
        return exact
    strings, digest = phrases(lang, words=config["catalog"] != PHRASES_ONLY)
    pack = next((p for p in config["languages"] if p["locale"] == lang and p["sha256"] == digest), None)
    if not pack:
        raise ValueError("Проверьте подключение проекта")
    index = {x["value"]: strings[x["id"]] for x in config["originals"]}
    aliases = {row["id"]: row["value"] for row in pack.get("names", [])}
    edits = overrides(config)
    games = game_labels(config["source"]) if for_export else None
    lines = _line_library()[0] if for_export else None
    partial = shared and any(code in SUPPLEMENTS and code not in shared.library.ui_complete
                             for code in (lang, config["source"]))

    def resolve(key, text, *, sense=""):
        if key and (lang, key, text) in edits:
            return edits[lang, key, text], "key"
        if (lang, "", text) in edits:
            return edits[lang, "", text], "project"
        if key.startswith("name_"):
            return (aliases[text], "name") if text in aliases else (text, "original")
        if shared and key in shared.keys:
            value = shared.resolve(key, config["source"], text, lang)
            # A selected meaning may be missing or stale. Never guess another one.
            return (value, "shared") if value is not None else (text, "original")
        if partial:
            # An explicit sparse edition must not silently pick up other columns from this SDK.
            return text, "original"
        if sense:
            return (_line_value(lines, config["source"], lang, text, sense) if lines else None) or (text, "original")
        if text in index:
            return index[text], "catalog"
        if games:
            value = game_value(games, config["source"], lang, text)
            if value is not None:
                return value, "game"
            match = _line_value(lines, config["source"], lang, text, "")
            if match is not None:
                return match
        return text, "original"
    return resolve


def authored_rows(paths, source, config):
    result = {}
    enabled = {p["locale"] for p in config["languages"]}
    for path in paths:
        lang, _, raw = read_strings(path)
        if not source or lang not in enabled or lang in result:
            raise ValueError("Для авторских строк нужен исходник и один файл на выбранный язык")
        result[lang] = raw
    return result


def check_authored(text, value):
    if text == value:
        return
    # The host may intentionally blank a plain label, but never drop a variable.
    if value == "" and not SLOTS.search(text):
        validate_message(text, text)
    else:
        validate_message(text, value)


def merge_metadata(original, authored, text=None):
    """An author's ARB descriptions can refine the source, never rename variables."""
    if not isinstance(original, dict) or not isinstance(authored, dict):
        raise ValueError("Проверьте метаданные ARB")
    result = {**original, **authored}
    if "placeholders" in result:
        slots = original.get("placeholders", authored.get("placeholders"))
        edits = authored.get("placeholders", slots)
        if not isinstance(slots, dict) or not isinstance(edits, dict) or slots.keys() != edits.keys():
            raise ValueError("Проверьте метаданные переменных ARB")
        if text is not None and not re.search(r"[{}]", SLOTS.sub("", text)):
            if {term[1:-1] for term in SLOTS.findall(text)} != slots.keys():
                raise ValueError("Проверьте имена переменных ARB")
        result["placeholders"] = {}
        for key, slot in slots.items():
            edit = edits[key]
            if (not isinstance(slot, dict) or not isinstance(edit, dict) or
                    ("type" in slot and "type" in edit and slot["type"] != edit["type"])):
                raise ValueError("Проверьте тип переменной ARB")
            result["placeholders"][key] = {**slot, **edit}
    return result


def report(config, source, labels, raw, host, *, shared=None):
    locales = [p["locale"] for p in config["languages"]]
    repeated = Counter(labels.values())
    edits = overrides(config)
    rows, summary = [], {}
    for lang in locales:
        kinds, flags = Counter(), Counter()
        get = lookup(config, lang, for_export=bool(source), shared=shared)
        for label, text in labels.items():
            key = label if source else ""
            value, kind = get(key, text)
            if key in host.get(lang, {}):
                value, kind = host[lang][key], "authored"
            issues = []
            if kind == "original":
                issues.append("missing")
            if repeated[text] > 1 and kind not in ("key", "authored", "shared"):
                issues.append("context")
            try:
                validate_message(text, text)
            except ValueError:
                issues.append("unsupported")
            if kind == "authored":
                try:
                    check_authored(text, value)
                except ValueError:
                    issues.append("check-author")
            kinds[kind] += 1
            flags.update(issues)
            meta = raw.get("@" + key)
            description = meta.get("description") if isinstance(meta, dict) else None
            rows.append(dict(locale=lang, id=key, original=text, value=value, kind=kind,
                             issues=issues, description=description if isinstance(description, str) else ""))
            if shared and key in shared.keys:
                rows[-1]["meaning"] = shared.keys[key]
        # Show manually added strings and orphaned keys so they can be removed.
        for (code, key, text), value in edits.items():
            if code != lang or (key and source and labels.get(key) == text):
                continue
            if not key and not source and text in repeated:
                continue
            stale = bool(key and source)
            if stale:
                flags["stale"] += 1
            rows.append(dict(locale=lang, id=key, original=text, value=value,
                             kind="key" if key else "project", issues=["stale"] if stale else [],
                             description=""))
        summary[lang] = dict(total=len(labels), kinds=dict(kinds), issues=dict(flags))
    return dict(source=config["source"], languages=locales, summary=summary,
                scope=source.suffix[1:].lower() if source else "catalog", rows=rows)
