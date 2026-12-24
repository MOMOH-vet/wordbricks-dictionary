"""Link a project to public phrase packs. No project strings leave the computer."""
from pathlib import Path
from collections import Counter
from contextlib import contextmanager
from functools import lru_cache
from contribute import unique_keys
from instance import project_write
import argparse
import ast
import json
import re
import stat

from wordbricks import CACHE, DIGEST, SLOTS, dictionary_config, encode, enough_translations, save_result, search_key, sha, staged_result, validate_message

CATALOG = Path(__file__).resolve().parent / "catalog" / "v1"
PHRASES_ONLY = "153582b156525eedff3b3db7af40c1f8635ad7d5"
COMMIT = "5b72a221de515258281af224fa6d2c8b523f459f"
EXTENDED = "69bfaa795083f4e249a0d2f94092641d73fbc23b"
LANGUAGES = json.loads((CATALOG.parent / "languages.json").read_bytes())["languages"]
NAMES = {row["code"]: row["nativeName"] for row in LANGUAGES}
# v1 files with one spelling for both w./t. IDs use the same pinned extended revision.
# This is a storage detail, independent of whether a UI language is ready to ship.
EXTENDED_CODES = frozenset(("de", "ja", "kk"))
PILOT = {row["code"]: row["nativeName"] for row in LANGUAGES if row["ui"] == "pilot"}
BUNDLED = {row["code"] for row in LANGUAGES if row.get("bundled")}
LINK = CACHE / "project.json"
LINK_LIMIT = 1024 * 1024


def regular(path, limit):
    info = path.lstat()
    return (stat.S_ISREG(info.st_mode) and info.st_size <= limit
            and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _labels(path, raw):
    if not isinstance(raw, dict):
        raise ValueError("Неверный формат строк")
    inferred = re.search(r"(?:^|_)([a-z]{2})(?:[_-][A-Z]{2})?$", path.stem)
    lang = raw.get("@@locale", inferred[1] if inferred else "")
    lang = re.split("[-_]", lang)[0] if isinstance(lang, str) else ""
    if lang not in NAMES:
        raise ValueError("Язык строк пока не поддерживается")
    labels = {k: v for k, v in raw.items() if not k.startswith("@")}
    if not labels or not all(isinstance(v, str) for v in labels.values()):
        raise ValueError("Проверьте строки проекта")
    return lang, labels, raw


def read_arb(path):
    if path.suffix.lower() != ".arb" or not regular(path, 4 * 1024 * 1024):
        raise ValueError("Нужен ARB до 4 МБ")
    return _labels(path, json.loads(path.read_bytes(), object_pairs_hook=unique_keys))


def read_strings(path):
    """Read a flat JSON, ARB or literal UI_TEXT module. Never execute project code."""
    if path.suffix.lower() == ".json":
        if not regular(path, 4 * 1024 * 1024):
            raise ValueError("Нужен JSON до 4 МБ")
        return _labels(path, json.loads(path.read_bytes(), object_pairs_hook=unique_keys))
    if path.suffix.lower() != ".py":
        return read_arb(path)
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
    return _labels(path, raw)


def read_source(path):
    return (read_strings(path) if path.suffix.lower()==".json" else read_arb(path))[:2]


def _phrase_data(lang, words):
    if lang not in NAMES:
        raise ValueError("Неизвестный язык")
    data = (CATALOG / (lang + ".json")).read_bytes()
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
    if lang not in NAMES:
        return []
    query = search_key(word)
    ids = [k for k,v in phrases(lang)[0].items() if k.startswith("w.") and search_key(v) == query]
    return [dict(local=True, sense="Подпись предмета из локального набора",
                 terms={code:phrases(code)[0][key] for code in NAMES}) for key in ids]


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
              "dictionary": dictionary_config(),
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
                any(k not in NAMES or not proper(v) for k,v in overrides.items())):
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
        if (src not in NAMES or lang not in NAMES or src == lang or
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


def cpp_header(config, *, legacy=False):
    """Portable UTF-8 C++17 adapter for engines without a common HTTP runtime."""
    locales = [config["source"]] + [p["locale"] for p in config["languages"]]
    def literal(text):
        return '"' + "".join(f"\\x{b:02x}" for b in text.encode()) + '"'
    columns = [phrases(code, words="wordSource" in config)[0] for code in locales]
    rows = ["        {" + ", ".join(literal(column[key]) for column in columns) + "},"
            for key in source_labels(locales[0], columns[0])]
    name_columns = [{item["id"]:item["value"] for item in lang.get("names", [])} for lang in config["languages"]]
    aliases = ["        {" + ", ".join(literal(v) for v in [name, *(c[name] for c in name_columns)]) + "},"
               for name in sorted(config.get("names", {}))]
    edits = ["        {" + ", ".join(map(literal, [code, key, text, value])) + "},"
             for (code, key, text), value in overrides(config).items() if code in locales]
    credit = ("// Selected labels adapted from WordBricks editors and Wiktionary contributors "
              "via Wiktextract and Kaikki.org. CC BY-SA 4.0. https://wordbricks.vet-ka.uz/dictionary\n"
              if "wordSource" in config else "")
    template = ("""// WordBricks generated game phrases v1
""" + credit + """#pragma once
#include <string_view>

namespace WordBricks {
class Languages {
    using View = std::string_view;
    unsigned active = 0;
public:
    inline static constexpr View Locales[] = {""" + ", ".join(literal(code) for code in locales) + """};
    bool Select(View code) {
        active = 0;
        for (unsigned i = 0; i < sizeof(Locales)/sizeof(View); ++i) {
            if (Locales[i] == code) { active = i; return true; }
        }
        return false;
    }
""" + ("""    View Text(View original) const {
""" if legacy else """    View Get(View id, View original) const {
        if (!active) return original;
        View replacement;
        for (const auto& edit : Edits) {
            if (edit[0] != Locales[active] || edit[2] != original) continue;
            if (edit[1] == id) return edit[3];
            if (edit[1].empty()) replacement = edit[3];
        }
        if (!replacement.empty()) return replacement;
        if (id.substr(0, 5) == "name_") return Name(original);
""") + """        if (active) for (const auto& row : Rows) if (row[0] == original) return row[active];
        return original;
    }
""" + ("" if legacy else """    View Text(View original) const { return Get({}, original); }
""") + """    // For a reviewed project-specific translation, including an intentionally empty label.
    View Text(View original, View authored) const {
        return active ? authored : original;
    }
    View Name(View original) const {
""" + ("" if legacy else """        if (active) for (const auto& edit : Edits)
            if (edit[0] == Locales[active] && edit[1].empty() && edit[2] == original) return edit[3];
""") + """        if (active) for (const auto& row : Names) if (row[0] == original) return row[active];
        return original;
    }
private:
""" + ("" if legacy else """    inline static constexpr View Edits[][4] = {
        {},
""" + "\n".join(edits) + """
    };
""") + """    inline static constexpr View Names[][sizeof(Locales)/sizeof(View)] = {
        {},
""" + "\n".join(aliases) + """
    };
    inline static constexpr View Rows[][sizeof(Locales)/sizeof(View)] = {
""" + "\n".join(rows) + """
    };
};
}
""").encode()
    if legacy:
        return template
    return b"// WordBricks generated SHA256 " + sha(template).encode() + b"\n" + template


def project_path(folder):
    if (folder / "Assets").is_dir() and (folder / "ProjectSettings").is_dir():
        return folder / "Assets" / "Resources" / "wordbricks.json"
    if any(folder.glob("*.uproject")):
        return folder / "Content" / "WordBricks" / "wordbricks.json"
    return folder / "wordbricks.json"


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
            expected = manifest(previous["source"], [row["locale"] for row in previous["languages"]],
                                words="wordSource" in previous)
            apply_names(expected, previous.get("names", {}))
            if "overrides" in previous:
                overrides(previous)
                expected["overrides"] = previous["overrides"]
            if "detailed" in previous["dictionary"]:
                expected["dictionary"] = dictionary_config(True)
        else:
            expected = {"format": "wordbricks.dictionary.v1", "dictionary": dictionary_config(True)}
        if previous == expected:
            return previous
    except (KeyError, TypeError):
        pass
    raise ValueError("Файл wordbricks.json уже занят")


def content_path(folder):
    return folder / "wordbricks.connect.json"


def content_config(platform, source, languages):
    import connect_install
    if (not isinstance(platform,str) or platform not in connect_install.PATHS
            or not isinstance(source,str) or source not in NAMES or not isinstance(languages,list)
            or not languages or any(not isinstance(k,str) or k not in NAMES for k in languages)
            or len(set([source,*languages])) != len(languages)+1):
        raise ValueError("Проверьте платформу и языки контента")
    return dict(format="wordbricks.connect.v1",platform=platform,source=source,languages=languages)


def read_content(folder):
    path = content_path(folder)
    if not path.exists() and not path.is_symlink():
        return None
    if regular(path,4096):
        data = json.loads(path.read_bytes(), object_pairs_hook=unique_keys)
        if isinstance(data,dict) and data == content_config(
                data.get("platform"),data.get("source"),data.get("languages")):
            return data
    raise ValueError("Файл wordbricks.connect.json уже занят")


@contextmanager
def _content_settings(root, platform, source, languages):
    if not platform:
        yield
        return
    settings = content_config(platform,source,languages)
    path = content_path(root)
    previous = read_content(root)
    if previous and previous["platform"] != platform:
        raise ValueError("У проекта уже есть платформа Connect. Сохраните настройки отдельно")
    if previous == settings:
        yield
        return
    before = path.read_bytes() if previous else None
    data = encode(settings)
    if read_content(root) != previous:
        raise ValueError("Настройки контента изменились. Откройте проект заново")
    save_result(path, data)
    try:
        yield
    except Exception:
        if path.exists() and regular(path,4096) and path.read_bytes() == data:
            if before is None:
                path.unlink()
            else:
                save_result(path,before)
        raise


def connect(folder, source=None, languages=None, *, cpp=False, words=None, content=None, interface=True):
    import connect_install
    if not interface and (not content or cpp or words):
        raise ValueError("Выберите модуль локализации")
    root = folder.resolve()
    with project_write(folder), connect_install.install(root, content), _content_settings(root,content,source,languages):
        if not interface:
            return content_path(root)
        return _connect(folder, source, languages, cpp=cpp, words=words)


def _connect(folder, source, languages, *, cpp, words):
    previous = read_config(folder)
    root = folder.resolve()
    config = proposed_config(root, previous, source, languages, words)
    write_config(root, config, previous, cpp=cpp and source is not None)
    return project_path(folder)


def proposed_config(root, previous, source, languages, words=None):
    if source is None:
        config = previous.copy() if previous else {"format": "wordbricks.dictionary.v1"}
        config["dictionary"] = dictionary_config(True)
    else:
        if words is None:
            words = not previous or "source" not in previous or "wordSource" in previous
        config = manifest(source, languages, words=words)
        glossary = root / "wordbricks.names.json"
        if glossary.is_symlink():
            raise ValueError("Check name list path")
        if glossary.exists():
            if not regular(glossary,65536):
                raise ValueError("Oversize name list")
            apply_names(config, json.loads(glossary.read_bytes()))
        elif previous and previous.get("names"):
            raise ValueError("Restore wordbricks.names.json or explicitly clear with {}")
        if previous:
            config["dictionary"] = previous["dictionary"]
            if previous.get("overrides"):
                config["overrides"] = previous["overrides"]
    return config


def write_config(root, config, previous, *, cpp=False):
    target = project_path(root)
    if read_config(root) != previous:
        raise ValueError("Настройки изменены. Откройте проект заново")
    header = root / "Source" / "WordBricksLanguages.h"
    data = encode(config)
    if len(data) > 1024*1024:
        raise ValueError("Manifest too large")
    old_header = code = None
    if "source" in config and (cpp or target.parent == root / "Content" / "WordBricks" or header.exists()):
        if header.is_symlink() or not header.resolve().is_relative_to(root):
            raise ValueError("Проверьте путь заголовка")
        code = cpp_header(config)
        if header.exists():
            if not regular(header,8 * 1024 * 1024):
                raise ValueError("Проверьте файл WordBricksLanguages.h")
            old_header = header.read_bytes()
            mark, _, body = old_header.partition(b"\n")
            generated = (mark == b"// WordBricks generated SHA256 " + sha(body).encode()
                         and body.startswith(b"// WordBricks generated game phrases v1\n"))
            if not generated and not (previous and "source" in previous
                                      and old_header == cpp_header(previous, legacy=True)):
                raise ValueError("Файл WordBricksLanguages.h изменён вручную. Сохраните его отдельно")
        if old_header != code:
            save_result(header, code)
    try:
        if target != project_path(root) or read_config(root) != previous:
            raise ValueError("Настройки изменены. Откройте проект заново")
        if not target.exists() or target.read_bytes() != data:
            save_result(target, data)
    except (OSError, ValueError):
        if code != old_header and header.exists() and regular(header,8*1024*1024) and header.read_bytes() == code:
            if old_header is None:
                header.unlink()
            else:
                save_result(header, old_header)
        raise
    return target


def connections():
    if not LINK.exists():
        return []
    if LINK.is_symlink() or not LINK.is_file() or LINK.stat().st_size > LINK_LIMIT:
        raise ValueError("Проверьте список проектов")
    saved = json.loads(LINK.read_bytes(), object_pairs_hook=unique_keys)
    # The 0.4 desktop held a single record.
    if isinstance(saved, dict):
        saved = [saved]
    if not isinstance(saved, list) or not all(
            isinstance(link, dict) and isinstance(link.get("folder"), str)
            and isinstance(link.get("target"), str)
            and (link.get("arb") is None or isinstance(link.get("arb"), str)) for link in saved):
        raise ValueError("Проверьте список проектов")
    return saved


def remember(folder, target, source=None, *, words=False, content_only=False):
    folder = folder.resolve()
    saved = connections()
    other = []
    prior = {}
    for link in saved:
        if Path(link["folder"]) == folder:
            prior = link
            if words or content_only:
                source = link.get("arb")
        else:
            other.append(link)
    if content_only or target == content_path(folder):
        item = dict(prior, folder=str(folder), target=prior.get("target",str(target.resolve())),
                    content=True, localization=bool(prior.get("localization")), words=bool(prior.get("words")),
                    arb=prior.get("arb"))
    else:
        config = read_config(folder)
        item = {"folder": str(folder), "target": str(target.resolve()), "localization": "source" in config,
                "words": "detailed" in config["dictionary"],
                "arb": str(Path(source).resolve()) if source else None}
        if prior.get("content") or content_path(folder).is_file():
            item["content"] = True
    data = encode([item, *other])
    if len(data) > LINK_LIMIT:
        raise ValueError("Список проектов заполнен")
    save_result(LINK, data)


def forget(folder):
    """Forget only the desktop reference, even if the project has moved."""
    links = connections()
    remaining = [row for row in links if Path(row["folder"]) != folder]
    if len(remaining) != len(links):
        save_result(LINK, encode(remaining))


def source_rows(source, config):
    if source:
        lang, labels, raw = read_strings(source)
        if lang != config["source"]:
            raise ValueError("Изменился исходный язык")
        return labels, raw
    return {item["id"]: item["value"] for item in config["originals"]}, {}


@lru_cache(maxsize=len(NAMES))
def game_labels(source):
    games = json.loads((CATALOG.parents[1] / "connect/games.json").read_bytes())
    result, patterns = {}, {}
    for words in games["ui"]:
        if len(words) != len(NAMES):
            raise ValueError("Неполный набор игровых подписей")
        row = dict(zip(NAMES, words))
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
    ui = json.loads((CATALOG.parent / "ui.json").read_bytes(), object_pairs_hook=unique_keys)
    lines = json.loads((CATALOG.parents[1] / "connect/expressions.json").read_bytes())
    if ui["format"] != "wordbricks.ui.v1" or ui["languages"] != list(NAMES):
        raise ValueError("Проверьте языки библиотеки интерфейса")
    index = {}
    for kind, rows in (("ui", ui["items"].values()), ("expression", lines)):
        for row in rows:
            if len(row) != len(NAMES) and (kind != "expression" or len(row) != len(NAMES) + 1):
                raise ValueError("Неполный перевод")
            sense = row[-1] if len(row)>len(NAMES) else ""
            terms = dict(zip(NAMES, row[:len(NAMES)], strict=True))
            for lang, term in terms.items():
                validate_message(row[0], term)
                key = (lang, sense, _line_key(term))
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
    suffix = text[-1] if text[-1] in ".!?,。！？、" else ""
    term = text.removesuffix(suffix).lower()
    match = re.search("[0-9]+", term)
    if not match and source == "ru":
        match = next((m for m in re.finditer("[а-яё]+", term) if m[0] in words), None)
    if not match:
        return None
    digits = words.get(match[0], match[0])
    row = patterns.get(term[:match.start()] + "#" + term[match.end():])
    if not row or not re.fullmatch("0|[1-9][0-9]{0,8}", digits):
        return None
    forms = row[lang].split("|")
    n = int(digits)
    if lang == "ru":
        if 11 <= n % 100 <= 14:
            index = 2
        else:
            index = 0 if n % 10 == 1 else 1 if 2 <= n % 10 <= 4 else 2
    else:
        index = 0 if len(forms) == 1 or n == 1 or (lang == "fr" and n == 0) else 1
    latin, japanese = ".!?,", "。！？、"
    convert = str.maketrans(latin, japanese) if lang == "ja" else str.maketrans(japanese, latin)
    return forms[index].replace("#", digits) + suffix.translate(convert)


def lookup(config, lang, *, for_export=False):
    strings, digest = phrases(lang, words=config["catalog"] != PHRASES_ONLY)
    pack = next((p for p in config["languages"] if p["locale"] == lang and p["sha256"] == digest), None)
    if not pack:
        raise ValueError("Проверьте подключение проекта")
    index = {x["value"]: strings[x["id"]] for x in config["originals"]}
    aliases = {row["id"]: row["value"] for row in pack.get("names", [])}
    edits = overrides(config)
    games = game_labels(config["source"]) if for_export else None
    lines = _line_library()[0] if for_export else None

    def resolve(key, text, *, sense=""):
        if key and (lang, key, text) in edits:
            return edits[lang, key, text], "key"
        if (lang, "", text) in edits:
            return edits[lang, "", text], "project"
        if key.startswith("name_"):
            return (aliases[text], "name") if text in aliases else (text, "original")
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


def coverage(source, config):
    labels, _ = source_rows(source, config)
    targets = [lookup(config, row["locale"], for_export=bool(source)) for row in config["languages"]]
    return sum(all(get(k, v)[1] != "original" for get in targets)
               for k, v in labels.items()), len(labels)


def translated(source, config, lang):
    labels, _ = source_rows(source, config)
    if lang == config["source"]:
        return labels
    get = lookup(config, lang, for_export=bool(source))
    return {key: get(key if source else "", value)[0] for key, value in labels.items()}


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


def snapshot(folder, source, authored=()):
    config = read_config(folder)
    if not config or "source" not in config:
        raise ValueError("Сначала подключите локализацию")
    header = folder / "Source" / "WordBricksLanguages.h"
    if header.exists() or project_path(folder).parent == folder / "Content" / "WordBricks":
        if (header.is_symlink() or not header.resolve().is_relative_to(folder.resolve())
                or not header.is_file() or header.stat().st_size > 8 * 1024 * 1024
                or header.read_bytes() not in (cpp_header(config), cpp_header(config, legacy=True))):
            raise ValueError("Проверьте заголовок C++ и заново сохраните языки проекта")
    labels, raw = source_rows(source, config)
    host = authored_rows(authored, source, config)
    inputs = [str(project_path(folder).resolve()), config, str(source.resolve()) if source else None, raw]
    if source:
        inputs.append(_line_library()[1])
    if host:
        inputs.append(host)
    return config, labels, raw, host, sha(encode(inputs))


def review(folder, source=None, *, authored=()):
    """Show exact matches and candidates for human or agent review, never infer a sense."""
    config, labels, raw, host, revision = snapshot(folder, source, authored)
    return dict(revision=revision, **report(config, source, labels, raw, host))


def distribution_language(code, translated, total):
    """Only stable SDK locales with at least half of this project's UI translated."""
    return (any(row["code"] == code and row["ui"] == "catalog" for row in LANGUAGES)
            and enough_translations(translated, total))


def _reusable_ui(path, source):
    """Only take exact, keyed UI rows from an explicitly trusted local export."""
    if not path:
        return {}
    if not regular(path, 16 * 1024 * 1024):
        raise ValueError("Нужен локальный экспорт интерфейса до 16 МБ")
    pack = json.loads(path.read_bytes(), object_pairs_hook=unique_keys)
    if (not isinstance(pack, dict) or pack.get("format") != "wordbricks.phrases.v1"
            or pack.get("source") != source or not isinstance(pack.get("languages"), list)
            or not pack["languages"]):
        raise ValueError("Укажите экспорт интерфейса с тем же исходным языком")
    languages = set()
    for item in pack["languages"]:
        if (not isinstance(item, dict) or not isinstance(item.get("locale"), str)
                or item["locale"] not in NAMES or item["locale"] in languages
                or not isinstance(item.get("bundled"), str)
                or sha(item["bundled"].encode()) != item.get("sha256")):
            raise ValueError("Проверьте комплект языков экспорта")
        languages.add(item["locale"])
    return {(lang, key, text): value for (lang, key, text), value in overrides(pack).items()
            if lang in languages and key and not key.startswith("name_")}


def application_ui(folder, source, *, authored=(), reuse=None):
    """Resolve the same reviewed keys as --export-ui for native build adapters."""
    return _application_tables(folder, source, authored, reuse)[0]


def _application_tables(folder, source, authored, reuse):
    summary, tables, metadata = _compile_ui(folder, source, authored=authored, reuse=reuse)
    if not summary["ready"]:
        raise ValueError("Проверьте готовность языков, пропуски и параметры интерфейса")
    return tables, metadata


def build_ui(folder, source, *, authored=(), reuse=None, destination=None, expected_revision=None):
    result, _, _ = _compile_ui(folder, source, authored=authored, reuse=reuse,
                               destination=destination, expected_revision=expected_revision)
    return result


def _compile_ui(folder, source, *, authored=(), reuse=None, destination=None, expected_revision=None):
    """Compile only the product's current keys. Never write a partial set or edit the project."""
    if not source:
        raise ValueError("Укажите исходные строки проекта")
    config, labels, raw, host, revision = snapshot(folder, source, authored)
    if expected_revision is not None and revision != expected_revision:
        raise ValueError("Проект изменился. Обновите переводы перед экспортом")
    src = config["source"]
    memory = _reusable_ui(reuse, src)
    if any(not k.strip() or k != k.strip() or len(k)>256 or not k.isprintable() for k in labels):
        raise ValueError("Проверьте ключи строк проекта")
    result = dict(source=src, total=len(labels), languages={}, ready=True, distributed=[])
    tables = {src: labels}
    # Do not ship stale edits, source descriptions or an author's private name list.
    output = {k:v for k,v in config.items() if k not in ("names", "languages", "overrides")}
    output["languages"], output["overrides"] = [], []
    for pack in config["languages"]:
        lang = pack["locale"]
        get = lookup(config, lang, for_export=True)
        _, data = _phrase_data(lang, config["catalog"] != PHRASES_ONLY)
        if sha(data) != pack["sha256"]:
            raise ValueError("Изменился базовый набор языка")
        resolved, changes = {}, []
        library_matches = 0
        counts, missing, invalid = Counter(), [], []
        for key, original in labels.items():
            value, kind = get(key, original)
            if kind in LIBRARY_KINDS:
                library_matches += 1
            if key in host.get(lang, {}):
                value, kind = host[lang][key], "authored"
            elif (kind == "original" or kind in LIBRARY_KINDS) and (lang, key, original) in memory:
                value, kind = memory[lang, key, original], "reused"
            if kind == "original":
                missing.append(key)
                continue
            try:
                validate_message(original, value)
            except ValueError:
                invalid.append(key)
                continue
            counts[kind] += 1
            resolved[key] = value
            if kind != "catalog":
                changes.append(dict(source=src, locale=lang, id=key, original=original, value=value))
        translated = sum(value.strip() != labels[key].strip() for key, value in resolved.items())
        eligible = distribution_language(lang, translated, len(labels))
        result["languages"][lang] = dict(kinds=dict(counts), missing=missing, invalid=invalid,
                                          translated=translated, eligible=eligible, libraryMatches=library_matches)
        # An incomplete build must never replace an installed catalog.
        # Unfinished languages below the threshold do not hold up the other
        # locales. A malformed authored value always requires correction.
        if invalid or (eligible and missing):
            result["ready"] = False
        elif eligible:
            tables[lang] = resolved
            result["distributed"].append(lang)
            output["languages"].append(dict(locale=lang, sha256=pack["sha256"], bundled=data.decode("utf-8")))
            output["overrides"].extend(changes)
    if not result["distributed"]:
        result["ready"] = False
    if result["ready"] and destination is not None:
        overrides(output)
        payload = encode(output)
        if len(payload) > 4*1024*1024:
            raise ValueError("Слишком большой каталог интерфейса")
        if destination.suffix.lower() != ".json" or destination.is_symlink() or destination.exists():
            raise ValueError("Выберите новый файл JSON")
        with staged_result(destination, payload) as temp:
            if snapshot(folder, source, authored)[-1] != revision or _reusable_ui(reuse, src) != memory:
                raise ValueError("Строки изменились во время подготовки")
            destination.hardlink_to(temp)
    return result, tables, raw


def flutter_ui(folder, source, *, authored=(), reuse=None):
    """Return eligible locales and typed offline Dart labels from the same snapshot."""
    tables, metadata = _application_tables(folder, source, authored, reuse)
    original = next(iter(tables.values()))
    # Keep UI keys separate from translated values, including homonyms.
    reserved = set(("abstract as assert async await base break case catch class const continue "
                    "covariant default deferred do dynamic else enum export extends extension "
                    "external factory false final finally for Function get hide if implements "
                    "import in interface is late library mixin new null of on operator part "
                    "required rethrow return sealed set show static super switch sync this throw "
                    "true try type typedef var void when while with yield hashCode noSuchMethod "
                    "runtimeType toString WordBricksLabels localeName message supportedCodes String Object").split())

    def identifier(value):
        if value in reserved or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]*", value):
            raise ValueError("Недопустимое имя Dart в интерфейсе: " + value)
        return value

    def literal(value):
        return json.dumps(value, ensure_ascii=False, indent=2 if isinstance(value, dict) else None).replace("$", r"\$")

    lines = ["// Generated by WordBricks project.flutter_ui. Do not edit.",
             "import 'package:wordbricks_connect/wordbricks_connect.dart';", "",
             "class WordBricksLabels extends WordBricksInterface {",
             "  WordBricksLabels(String code) : super(code, _translations);",
             "  static const supportedCodes = " + literal(list(tables)) + ";", ""]
    for key, text in original.items():
        name = identifier(key)
        params = list(dict.fromkeys(identifier(slot[1:-1]) for slot in SLOTS.findall(text)))
        if params:
            attributes = metadata.get("@" + name, {})
            slots = attributes.get("placeholders", {}) if isinstance(attributes, dict) else {}

            def parameter(p):
                info = slots.get(p, {}) if isinstance(slots, dict) else {}
                kind = info.get("type", "Object") if isinstance(info, dict) else "Object"
                if kind not in ("Object", "String", "num", "double", "int", "bool"):
                    raise ValueError("Неподдерживаемый тип параметра Dart: " + name + "." + p)
                return kind + " " + p

            args = ", ".join(map(parameter, params))
            values = ", ".join(literal(p)+": "+p for p in params)
            lines.append(f"  String {name}({args}) => message({literal(key)}, {{{values}}});")
        else:
            lines.append(f"  String get {name} => message({literal(key)});")
    lines += ["}", "", "const _translations = <String, Map<String, String>>" + literal(tables) + ";"]
    return list(tables), "\n".join(lines) + "\n"


def support_report(folder, source=None, *, authored=()):
    """Project counts only. No IDs, previous values, paths or identifiers from the host."""
    from diagnostics import SDK
    result = review(folder, source, authored=authored)
    return dict(sdk=SDK, source=result["source"], summary=result["summary"])


def plan(folder, language, languages, source, *, words=None, authored=()):
    """Preview the same catalog, glossary and retained edits as connect, without writing."""
    config = proposed_config(folder.resolve(), read_config(folder), language, languages, words)
    labels, raw = source_rows(source, config)
    return dict(manifest=str(project_path(folder)), catalog=config["catalog"],
                **report(config, source, labels, raw, authored_rows(authored, source, config)))


def report(config, source, labels, raw, host):
    locales = [p["locale"] for p in config["languages"]]
    repeated = Counter(labels.values())
    edits = overrides(config)
    rows, summary = [], {}
    for lang in locales:
        kinds, flags = Counter(), Counter()
        get = lookup(config, lang, for_export=bool(source))
        for label, text in labels.items():
            key = label if source else ""
            value, kind = get(key, text)
            if key in host.get(lang, {}):
                value, kind = host[lang][key], "authored"
            issues = []
            if kind == "original":
                issues.append("missing")
            if repeated[text] > 1 and kind not in ("key", "authored"):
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


def changes_since(before, after):
    """One entry per changed key. Keep old overrides separate from active text."""
    def indexed(data):
        def slot(row):
            extra = not row["id"] or "stale" in row["issues"]
            return row["locale"], row["id"], row["original"] if extra else None
        return {slot(row): row for row in data["rows"]}
    try:
        if any(before[key] != after[key] for key in ("scope", "source")):
            raise ValueError("Выберите отчёт с тем же типом и языком исходника")
        old, new = indexed(before), indexed(after)
    except (KeyError, TypeError) as exc:
        raise ValueError("Нужен сохранённый отчёт --review") from exc
    return [dict(before=old.get(k), after=new.get(k)) for k in dict.fromkeys([*old, *new])
            if old.get(k) != new.get(k)]


def export_arb(folder, source, lang, destination, *, authored=()):
    """An optional new resource for a host generator. Never overwrite source or author files."""
    if not source or source.suffix.lower() != ".arb" or destination.suffix.lower() != ".arb":
        raise ValueError("Укажите исходный и новый ARB")
    config, labels, raw, host, _ = snapshot(folder, source, authored)
    get = lookup(config, lang, for_export=True)
    result = {**raw, "@@locale": lang}
    author = host.get(lang, {})
    for key, text in labels.items():
        if key in author:
            try:
                check_authored(text, author[key])
            except ValueError as exc:
                raise ValueError(f"Проверьте формат и переменные авторского перевода {key}") from exc
            result[key] = author[key]
        else:
            result[key] = get(key, text)[0]
    for key, value in author.items():
        if key.startswith("@") and key[1:] in labels:
            original = result.get(key, {})
            if not isinstance(original, dict) or not isinstance(value, dict):
                raise ValueError("Проверьте метаданные ARB")
            if "placeholders" in value:
                slots = original.get("placeholders", {})
                if (not isinstance(slots, dict) or not isinstance(value["placeholders"], dict)
                        or slots.keys() != value["placeholders"].keys()):
                    raise ValueError(f"Проверьте метаданные переменных {key}")
            result[key] = {**original, **value}
    data = (json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode()
    with destination.open("xb") as out:
        out.write(data)
    return destination


def apply_changes(folder, source, batch, *, manual=False, authored=()):
    """Apply one reviewed batch. A stale editor, changed input or different project invalidates it."""
    with project_write(folder):
        return _apply_changes(folder, source, batch, manual, authored)


def _apply_changes(folder, source, batch, manual, authored):
    config, labels, _, host, revision = snapshot(folder, source, authored)
    previous = config.copy()
    if (not isinstance(batch, dict) or set(batch) != {"revision", "changes"}
            or batch["revision"] != revision):
        raise ValueError("Проект изменился. Заново откройте переводы")
    if not isinstance(batch["changes"], list) or not batch["changes"]:
        raise ValueError("Пустой список правок")
    src = config["source"]
    enabled = {row["locale"] for row in config["languages"]}
    edits = overrides(config)
    seen = set()
    for row in batch["changes"]:
        if (not isinstance(row, dict) or set(row) != {"locale", "id", "original", "value"}
                or not all(isinstance(row[k], str) for k in ("locale", "id", "original"))):
            raise ValueError("Проверьте формат правок")
        slot = lang, key, text = row["locale"], row["id"], row["original"]
        if lang not in enabled or slot in seen:
            raise ValueError("Язык отключён или строка повторяется")
        seen.add(slot)
        if manual and row["value"] is None and slot in edits:
            del edits[slot]
            continue
        if key and source and labels.get(key) != text:
            raise ValueError("Ключ и оригинал должны совпадать с исходником")
        if key in host.get(lang, {}):
            raise ValueError("Сохраните авторский перевод")
        alias = config.get("names", {}).get(text, {})
        if not manual and (slot in edits or (source and not key) or (lang, "", text) in edits
                           or lang in alias and (not key or key.startswith("name_"))):
            raise ValueError("Для замены своей правки или всего проекта откройте редактор")
        edits[slot] = row["value"]
    rows = [r for r in config.get("overrides", []) if r["source"] != src]
    rows.extend(dict(source=src, locale=lang, id=key, original=text, value=value)
                for (lang, key, text), value in sorted(edits.items()))
    if rows:
        config["overrides"] = rows
        overrides(config)
    else:
        config.pop("overrides", None)
    return write_config(folder.resolve(), config, previous)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Create a WordBricks manifest for one game.")
    parser.add_argument("folder", type=Path)
    parser.add_argument("source", nargs="?", help="Source language code or ARB file")
    parser.add_argument("languages", nargs="*")
    parser.add_argument("--words", action="store_true", help="Link the full and basic dictionaries")
    parser.add_argument("--word-labels", action=argparse.BooleanOptionalAction, default=None,
                        help="Include reviewed individual words, on for new projects")
    parser.add_argument("--cpp", action="store_true", help="Also export the offline C++17 header")
    from connect_install import PATHS
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--content-only", choices=tuple(PATHS), help="Install content with its own project languages")
    mode.add_argument("--with-content", choices=tuple(PATHS), help="Configure interface and content together")
    mode.add_argument("--plan", action="store_true", help="Preview localization setup without writing")
    mode.add_argument("--support", action="store_true", help="Preview anonymous totals without strings or paths")
    mode.add_argument("--review", action="store_true", help="Print a local translation review as JSON")
    mode.add_argument("--check-ui", action="store_true", help="Check all product keys in every configured UI language")
    mode.add_argument("--export-ui", type=Path, help="Build a complete standalone offline UI manifest in a new JSON file")
    mode.add_argument("--apply", type=Path, help="Apply checked project translations from a JSON batch")
    mode.add_argument("--export-arb", nargs=2, metavar=("LOCALE", "NEW_FILE"), help="Create a separate ARB")
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--arb", type=Path, help="Original ARB")
    inputs.add_argument("--json", type=Path, help="Flat source strings, e.g. game_ru.json")
    inputs.add_argument("--python", type=Path, help="Literal UI_TEXT resource module, e.g. game_ru.py")
    parser.add_argument("--authored", type=Path, action="append", default=[], help="Existing target ARB, JSON or UI_TEXT module")
    parser.add_argument("--reuse-ui", type=Path, help="Reuse exact keyed labels from a trusted local --export-ui file")
    parser.add_argument("--since", type=Path, help="Compare with a saved --review report")
    args = parser.parse_args()
    strings = args.arb or args.python or args.json
    if ((args.json and args.json.suffix.lower() != ".json") or
            (args.python and args.python.suffix.lower() != ".py") or
            (args.arb and args.arb.suffix.lower() != ".arb")):
        parser.error("Check the extension of --arb, --json or --python")
    if args.reuse_ui and not (args.check_ui or args.export_ui):
        parser.error("--reuse-ui requires --check-ui or --export-ui")
    if args.since and not args.review:
        parser.error("--since requires --review")
    if args.plan or args.review or args.support or args.apply or args.export_arb or args.check_ui or args.export_ui:
        if args.cpp or args.words or (not args.plan and (args.source or args.languages or args.word_labels is not None)):
            parser.error("Separate project setup from review, export and edits")
        try:
            if args.plan:
                if not args.source or not args.languages:
                    parser.error("--plan requires source and target language codes")
                result = plan(args.folder, args.source, args.languages, strings,
                              words=args.word_labels, authored=args.authored)
                print(json.dumps(result, ensure_ascii=False))
            elif args.support:
                print(json.dumps(support_report(args.folder, strings, authored=args.authored)))
            elif args.check_ui or args.export_ui:
                result = build_ui(args.folder, strings, authored=args.authored, reuse=args.reuse_ui,
                                  destination=args.export_ui)
                print(json.dumps(result, ensure_ascii=False))
                if not result["ready"]:
                    raise SystemExit(1)
            elif args.review:
                result = review(args.folder, strings, authored=args.authored)
                if args.since:
                    if not regular(args.since, 32 * 1024 * 1024):
                        raise ValueError("Нужен отчёт до 32 МБ")
                    before = json.loads(args.since.read_bytes(), object_pairs_hook=unique_keys)
                    result["changes"] = changes_since(before, result)
                print(json.dumps(result, ensure_ascii=False))
            elif args.export_arb:
                lang, path = args.export_arb
                print(export_arb(args.folder, strings, lang, Path(path), authored=args.authored))
            else:
                if not regular(args.apply, 1024*1024):
                    raise ValueError("Нужен файл правок до 1 МБ")
                batch = json.loads(args.apply.read_bytes(), object_pairs_hook=unique_keys)
                print(apply_changes(args.folder, strings, batch, authored=args.authored))
        except (ValueError, OSError) as exc:
            if args.support:
                parser.error("Could not build support summary")
            parser.error(str(exc))
    elif args.content_only or args.with_content:
        if (not args.source or not args.languages or args.source.endswith(".arb") or strings or args.authored
                or args.cpp or args.words or (args.content_only and args.word_labels is not None)):
            parser.error("Connect needs language codes and a platform. Keep dictionary and review actions separate")
        try:
            print(connect(args.folder, args.source, args.languages, content=args.content_only or args.with_content,
                          interface=bool(args.with_content), words=args.word_labels))
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
    elif strings or args.authored:
        parser.error("Specify --plan, --review, --check-ui, --export-ui, --support, --apply or --export-arb")
    elif args.words:
        if args.source or args.languages or args.cpp or args.word_labels is not None:
            parser.error("Use --words separately from localization")
        print(connect(args.folder))
    elif args.source and args.languages:
        source = read_source(Path(args.source))[0] if args.source.endswith(".arb") else args.source
        print(connect(args.folder, source, args.languages, cpp=args.cpp, words=args.word_labels))
    else:
        parser.error("Select a source and target languages or --words")
