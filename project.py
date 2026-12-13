"""Link a project to public phrase packs. No project strings leave the computer."""
from pathlib import Path
import argparse
import json
import re

from wordbricks import CACHE, DIGEST, dictionary_config, encode, save_result, sha, validate_message

CATALOG = Path(__file__).resolve().parent / "catalog" / "v1"
PHRASES_ONLY = "153582b156525eedff3b3db7af40c1f8635ad7d5"
COMMIT = "5b72a221de515258281af224fa6d2c8b523f459f"
NAMES = {"ru": "Русский", "en": "English", "fr": "Français", "uz": "Oʻzbekcha"}
LINK = CACHE / "project.json"


def read_source(path):
    if path.suffix.lower() != ".arb" or path.stat().st_size > 4 * 1024 * 1024:
        raise ValueError("Нужен ARB до 4 МБ")
    raw = json.loads(path.read_bytes())
    if not isinstance(raw, dict):
        raise ValueError("Неверный формат ARB")
    inferred = re.search(r"(?:^|_)([a-z]{2})(?:[_-][A-Z]{2})?$", path.stem)
    lang = raw.get("@@locale", inferred[1] if inferred else "")
    lang = re.split("[-_]", lang)[0] if isinstance(lang, str) else ""
    if lang not in NAMES:
        raise ValueError("Язык ARB пока не поддерживается")
    labels = {k: v for k, v in raw.items() if not k.startswith("@")}
    if not labels or not all(isinstance(v, str) for v in labels.values()):
        raise ValueError("Проверьте строки ARB")
    return lang, labels


def phrases(lang, *, words=True):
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
    items = {item["id"]: item["value"] for item in pack["items"]}
    if (pack["locale"] != lang or pack["revision"] != CATALOG.name or not items
            or len(items) != len(pack["items"]) or len(set(items.values())) != len(items)):
        raise ValueError("Проверьте каталог")
    return items, sha(data)


def counts(config=None):
    ids = ([r["id"] for r in config["originals"]] if config else phrases("ru")[0])
    return sum(not k.startswith(("w.", "t.")) for k in ids), sum(k.startswith("w.") for k in ids)


def manifest(source, languages, *, words=True):
    original, _ = phrases(source, words=words)
    if not languages or len({source, *languages}) != len(languages) + 1:
        raise ValueError("Выберите языки")
    packs = []
    for lang in languages:
        strings, digest = phrases(lang, words=words)
        if strings.keys() != original.keys():
            raise ValueError("Неполный каталог")
        for key, text in strings.items():
            validate_message(original[key], text)
        packs.append({"locale": lang, "sha256": digest})
    config = {"format": "wordbricks.phrases.v1", "source": source,
              "catalog": COMMIT if words else PHRASES_ONLY, "revision": CATALOG.name,
              "dictionary": dictionary_config(),
              "originals": [{"id": k, "value": v} for k, v in original.items()],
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
            latin = config["source"] == "ru" and code in ("en","fr","uz")
            lang["names"] = [{"id":name, "value":values.get(code, latin_name(name) if latin else name)}
                             for name, values in sorted(names.items())]


def cpp_header(config):
    """Portable UTF-8 C++17 adapter for engines without a common HTTP runtime."""
    locales = [config["source"]] + [p["locale"] for p in config["languages"]]
    def literal(text):
        return '"' + "".join(f"\\x{b:02x}" for b in text.encode()) + '"'
    columns = [phrases(code, words=config["catalog"] == COMMIT)[0] for code in locales]
    rows = ["        {" + ", ".join(literal(column[key]) for column in columns) + "},"
            for key in columns[0]]
    name_columns = [{item["id"]:item["value"] for item in lang.get("names", [])} for lang in config["languages"]]
    aliases = ["        {" + ", ".join(literal(v) for v in [name, *(c[name] for c in name_columns)]) + "},"
               for name in sorted(config.get("names", {}))]
    credit = ("// Selected labels adapted from WordBricks editors and Wiktionary contributors "
              "via Wiktextract and Kaikki.org. CC BY-SA 4.0. https://wordbricks.vet-ka.uz/dictionary\n"
              if config["catalog"] == COMMIT else "")
    return ("""// WordBricks generated game phrases v1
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
    View Text(View original) const {
        if (active) for (const auto& row : Rows) if (row[0] == original) return row[active];
        return original;
    }
    // For a reviewed project-specific translation, including an intentionally empty label.
    View Text(View original, View authored) const {
        return active ? authored : original;
    }
    View Name(View original) const {
        if (active) for (const auto& row : Names) if (row[0] == original) return row[active];
        return original;
    }
private:
    inline static constexpr View Names[][sizeof(Locales)/sizeof(View)] = {
        {},
""" + "\n".join(aliases) + """
    };
    inline static constexpr View Rows[][sizeof(Locales)/sizeof(View)] = {
""" + "\n".join(rows) + """
    };
};
}
""").encode()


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
    if target.stat().st_size > 1024*1024:
        raise ValueError("Слишком большой файл")
    previous = json.loads(target.read_bytes())
    try:
        if previous["format"] == "wordbricks.phrases.v1":
            expected = manifest(previous["source"], [row["locale"] for row in previous["languages"]],
                                words=previous["catalog"] != PHRASES_ONLY)
            apply_names(expected, previous.get("names", {}))
            if "detailed" in previous["dictionary"]:
                expected["dictionary"] = dictionary_config(True)
        else:
            expected = {"format": "wordbricks.dictionary.v1", "dictionary": dictionary_config(True)}
        if previous == expected:
            return previous
    except (KeyError, TypeError):
        pass
    raise ValueError("Файл wordbricks.json уже занят")


def connect(folder, source=None, languages=None, *, cpp=False, words=None):
    previous = read_config(folder)
    root = folder.resolve()
    target = project_path(folder)
    if source is None:
        config = previous or {"format": "wordbricks.dictionary.v1"}
        config["dictionary"] = dictionary_config(True)
        cpp = False
    else:
        if words is None:
            words = not previous or previous.get("catalog") != PHRASES_ONLY
        config = manifest(source, languages, words=words)
        glossary = root / "wordbricks.names.json"
        if glossary.is_symlink():
            raise ValueError("Check name list path")
        if glossary.exists():
            if not glossary.is_file() or glossary.stat().st_size > 65536:
                raise ValueError("Oversize name list")
            apply_names(config, json.loads(glossary.read_bytes()))
        elif previous and previous.get("names"):
            raise ValueError("Restore wordbricks.names.json or explicitly clear with {}")
        if previous:
            config["dictionary"] = previous["dictionary"]
        cpp = cpp or target.parent.name == "WordBricks" and target.parent.parent.name == "Content"
    data = encode(config)
    if len(data) > 1024*1024:
        raise ValueError("Manifest too large")
    if cpp:
        header = root / "Source" / "WordBricksLanguages.h"
        if header.is_symlink() or not header.resolve().is_relative_to(root):
            raise ValueError("Проверьте путь заголовка")
        code = cpp_header(config)
        if header.exists() and not header.read_bytes().startswith(b"// WordBricks generated game phrases v1\n"):
            raise ValueError("Файл WordBricksLanguages.h уже занят")
        if not header.exists() or header.read_bytes() != code:
            save_result(header, code)
    if not target.exists() or target.read_bytes() != data:
        save_result(target, data)
    return target


def connections():
    if not LINK.exists():
        return []
    saved = json.loads(LINK.read_bytes())
    # The 0.4 desktop held a single record.
    if isinstance(saved, dict):
        saved = [saved]
    if not isinstance(saved, list) or not all(
            isinstance(link, dict) and isinstance(link.get("folder"), str)
            and isinstance(link.get("target"), str)
            and (link.get("arb") is None or isinstance(link.get("arb"), str)) for link in saved):
        raise ValueError("Проверьте список проектов")
    return saved


def remember(folder, target, source=None, *, words=False):
    folder = folder.resolve()
    saved = connections()
    other = []
    for link in saved:
        if Path(link["folder"]) == folder:
            if words:
                source = link.get("arb")
        else:
            other.append(link)
    item = {"folder": str(folder), "target": str(target.resolve()),
            "arb": str(Path(source).resolve()) if source else None}
    save_result(LINK, encode([item, *other]))


def coverage(source, config):
    lang, labels = read_source(source)
    if lang != config["source"]:
        raise ValueError("Изменился исходный язык")
    known = {item["value"] for item in config["originals"]}
    return sum(text in (config.get("names", {}) if key.startswith("name_") else known)
               for key, text in labels.items()), len(labels)


def translated(source, config, lang):
    src = config["source"]
    if source:
        src, labels = read_source(source)
    else:
        labels = {item["id"]: item["value"] for item in config["originals"]}
    if src != config["source"]:
        raise ValueError("Изменился исходный язык")
    if lang == src:
        return labels
    strings, digest = phrases(lang, words=config["catalog"] == COMMIT)
    if not any(p["locale"] == lang and p["sha256"] == digest for p in config["languages"]):
        raise ValueError("Проверьте подключение проекта")
    index = {x["value"]: strings[x["id"]] for x in config["originals"]}
    aliases = {row["id"]:row["value"] for p in config["languages"] if p["locale"]==lang
               for row in p.get("names", [])}
    return {k: aliases.get(v, v) if k.startswith("name_") else index.get(v, v)
            for k, v in labels.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Create a WordBricks manifest for one game.")
    parser.add_argument("folder", type=Path)
    parser.add_argument("source", nargs="?", help="Source language code or ARB file")
    parser.add_argument("languages", nargs="*")
    parser.add_argument("--words", action="store_true", help="Link the full and basic dictionaries")
    parser.add_argument("--word-labels", action=argparse.BooleanOptionalAction, default=None,
                        help="Include reviewed individual words, on for new projects")
    parser.add_argument("--cpp", action="store_true", help="Also export the offline C++17 header")
    args = parser.parse_args()
    if args.words:
        if args.source or args.languages or args.cpp or args.word_labels is not None:
            parser.error("Use --words separately from localization")
        print(connect(args.folder))
    elif args.source and args.languages:
        source = read_source(Path(args.source))[0] if args.source.endswith(".arb") else args.source
        print(connect(args.folder, source, args.languages, cpp=args.cpp, words=args.word_labels))
    else:
        parser.error("Select a source and target languages or --words")
