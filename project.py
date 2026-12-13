"""Link a project to public phrase packs. No project strings leave the computer."""
from pathlib import Path
import argparse
import json
import re

from wordbricks import CACHE, DIGEST, URL, VERSION, encode, save_result, sha, validate_message

CATALOG = Path(__file__).resolve().parent / "catalog" / "v1"
COMMIT = "153582b156525eedff3b3db7af40c1f8635ad7d5"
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


def phrases(lang):
    if lang not in NAMES:
        raise ValueError("Неизвестный язык")
    data = (CATALOG / (lang + ".json")).read_bytes()
    pack = json.loads(data)
    items = {item["id"]: item["value"] for item in pack["items"]}
    if (pack["locale"] != lang or pack["revision"] != CATALOG.name or not items
            or len(items) != len(pack["items"]) or len(set(items.values())) != len(items)):
        raise ValueError("Проверьте каталог")
    return items, sha(data)


def manifest(source, languages):
    original, _ = phrases(source)
    if not languages or len({source, *languages}) != len(languages) + 1:
        raise ValueError("Выберите языки")
    packs = []
    for lang in languages:
        strings, digest = phrases(lang)
        if strings.keys() != original.keys():
            raise ValueError("Неполный каталог")
        for key, text in strings.items():
            validate_message(original[key], text)
        packs.append({"locale": lang, "sha256": digest})
    return {"format": "wordbricks.phrases.v1", "source": source,
            "catalog": COMMIT, "revision": CATALOG.name,
            "dictionary": {"version": VERSION, "url": URL, "sha256": DIGEST,
                           "rows": "pairs.jsonl", "metadata": "dataset.json",
                           "licenses": ["licenses.json", "license-references/"]},
            "originals": [{"id": k, "value": v} for k, v in original.items()],
            "languages": packs}


def cpp_header(config):
    """Portable UTF-8 C++17 adapter for engines without a common HTTP runtime."""
    locales = [config["source"]] + [p["locale"] for p in config["languages"]]
    def literal(text):
        return '"' + "".join(f"\\x{b:02x}" for b in text.encode()) + '"'
    columns = [phrases(code)[0] for code in locales]
    rows = ["        {" + ", ".join(literal(column[key]) for column in columns) + "},"
            for key in columns[0]]
    return ("""// WordBricks generated game phrases v1
#pragma once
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
private:
    inline static constexpr View Rows[][sizeof(Locales)/sizeof(View)] = {
""" + "\n".join(rows) + """
    };
};
}
""").encode()


def connect(folder, source, languages, *, cpp=False):
    config = manifest(source, languages)
    data = encode(config)
    root = folder.resolve()
    if (folder / "Assets").is_dir() and (folder / "ProjectSettings").is_dir():
        folder = folder / "Assets" / "Resources"
    elif any(folder.glob("*.uproject")):
        cpp = True
        folder = folder / "Content" / "WordBricks"
    target = folder / "wordbricks.json"
    if target.is_symlink() or not target.resolve().is_relative_to(root):
        raise ValueError("Проверьте путь проекта")
    if target.exists():
        previous = json.loads(target.read_bytes())
        if not isinstance(previous, dict) or previous.get("format") != "wordbricks.phrases.v1":
            raise ValueError("Файл wordbricks.json уже занят")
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


def coverage(source, config):
    lang, labels = read_source(source)
    if lang != config["source"]:
        raise ValueError("Изменился исходный язык")
    known = {item["value"] for item in config["originals"]}
    return sum(text in known for text in labels.values()), len(labels)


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
    strings, digest = phrases(lang)
    if not any(p["locale"] == lang and p["sha256"] == digest for p in config["languages"]):
        raise ValueError("Проверьте подключение проекта")
    index = {x["value"]: strings[x["id"]] for x in config["originals"]}
    return {k: index.get(v, v) for k, v in labels.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Create a WordBricks manifest for one game.")
    parser.add_argument("folder", type=Path)
    parser.add_argument("source", help="Source language code or ARB file")
    parser.add_argument("languages", nargs="+", choices=list(NAMES))
    parser.add_argument("--cpp", action="store_true", help="Also export the offline C++17 header")
    args = parser.parse_args()
    source = read_source(Path(args.source))[0] if args.source.endswith(".arb") else args.source
    print(connect(args.folder, source, args.languages, cpp=args.cpp))
