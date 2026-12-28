"""Link a project to public phrase packs. No project strings leave the computer."""
from pathlib import Path
from collections import Counter
from contextlib import contextmanager
from instance import data_folder, project_write
import argparse
import json
import re

from local_catalog import (
    APOSTROPHES, BUNDLED, CATALOG, COMMIT, DIGEST, EXTENDED, EXTENDED_CODES, LANGUAGES, LATIN,
    LIBRARY_KINDS, NAMES, PHRASES_ONLY, PILOT, SLOTS, SUPPLEMENTS, UI_LANGUAGES, UI_NAMES, check_selection,
    automatic_targets, expanded_config,
    _labels, _line_key, _line_library,
    _line_value, _phrase_data, apply_names, authored_rows, check_authored, counts, dictionary_config,
    encode, enough_translations, game_labels, game_value, latin_name, local_labels, lookup, manifest,
    merge_metadata, overrides, phrases, project_path, read_arb, read_config, read_source, read_strings, regular,
    report, save_result, search_key, sha, source_labels, source_rows, staged_result, unique_keys, validate_message,
)

CACHE = data_folder()
LINK = CACHE / "project.json"
LINK_LIMIT = 1024 * 1024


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


def content_path(folder):
    return folder / "wordbricks.connect.json"


def manual_targets(config):
    if "languageSelection" in config:
        return list(config["languageSelection"]["manual"])
    return [row if isinstance(row, str) else row["locale"] for row in config.get("languages", [])]


def content_config(platform, source, languages, *, selection=None, installed=None):
    import connect_install
    if (not isinstance(platform,str) or platform not in connect_install.PATHS
            or not isinstance(source,str) or source not in UI_NAMES or not isinstance(languages,list)
            or not languages or any(not isinstance(k,str) or k not in UI_NAMES for k in languages)
            or len(set([source,*languages])) != len(languages)+1):
        raise ValueError("Проверьте платформу и языки контента")
    config = dict(format="wordbricks.connect.v1",platform=platform,source=source,languages=languages)
    if selection is not None:
        config["languageSelection"] = check_selection(selection, languages)
        if installed is None:
            installed = connect_install.package_digest(platform)
        if not isinstance(installed, str) or not re.fullmatch("[0-9a-f]{64}", installed):
            raise ValueError("Проверьте версию Connect")
        config["adapterSha256"] = installed
    return config


def read_content(folder):
    path = content_path(folder)
    if not path.exists() and not path.is_symlink():
        return None
    if regular(path,4096):
        data = json.loads(path.read_bytes(), object_pairs_hook=unique_keys)
        if isinstance(data,dict) and data == content_config(
                data.get("platform"),data.get("source"),data.get("languages"),
                selection=data.get("languageSelection"), installed=data.get("adapterSha256")):
            return data
    raise ValueError("Файл wordbricks.connect.json уже занят")


@contextmanager
def _content_settings(root, platform, source, languages, selection=None):
    if not platform:
        yield
        return
    settings = content_config(platform,source,languages,selection=selection)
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


def connect(folder, source=None, languages=None, *, cpp=False, words=None, content=None, interface=True,
            all_languages=False):
    import connect_install
    if not interface and (not content or cpp or words):
        raise ValueError("Выберите модуль локализации")
    root = folder.resolve()
    with project_write(folder):
        previous = read_config(root) if interface else None
        connected = read_content(root) if content else None
        selection = content_selection = None
        content_languages = languages
        if all_languages:
            prior = previous if previous and "source" in previous else connected
            def expand(config):
                manual = languages
                if manual is None:
                    if config and config["source"] != source:
                        raise ValueError("При смене исходного языка укажите языки модуля явно")
                    manual = manual_targets(config) if config else []
                return automatic_targets(source, manual), dict(mode="all", manual=list(manual))
            # Supplying a list means a deliberate joint choice. With no list,
            # never copy one existing module's manual selection over the other.
            content_languages, content_selection = expand(connected or prior)
            languages, selection = expand(prior)
        installed = (connected or {}).get("adapterSha256")
        # Only a deliberate setup can install an audited code migration. A
        # manual project benefits from the new adapter even with no extra language.
        migrate = bool(connected and connected["platform"] == content)
        with (connect_install.install(root, content, update_from=installed, migrate=migrate),
              _content_settings(root, content, source, content_languages, content_selection)):
            if not interface:
                return content_path(root)
            config = proposed_config(root, previous, source, languages, words)
            if selection:
                config["languageSelection"] = selection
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
            if "dictionary" in previous:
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


def _consent(root, config):
    """Bind desktop consent to the exact connection, independent of SDK-added locales or edits."""
    if not config or "languageSelection" not in config:
        return None
    path = content_path(root) if "platform" in config else project_path(root)
    return sha(encode([str(path.resolve()), config["source"], config["languageSelection"],
                       config.get("platform"), "wordSource" in config]))


def sync_languages(folder, *, approved=None):
    """Sync a requested project, or just the modules explicitly enabled on this desktop."""
    import connect_install
    if (not folder.is_dir() or not connect_install.safe(folder)
            or approved is not None and folder.absolute() != folder.resolve()):
        raise ValueError("Проверьте папку проекта")
    root = folder.resolve()
    result = {}
    with project_write(root):
        def enabled(module, read):
            if approved is not None and module not in approved:
                return None
            config = read(root)
            if not config or "languageSelection" not in config:
                return None
            if approved is not None and approved[module] != _consent(root, config):
                raise ValueError("Настройки языков изменились. Откройте проект заново")
            return config
        ui = enabled("ui", read_config)
        content = enabled("content", read_content)
        updated = expanded_config(ui)
        platform = source = languages = selection = digest = None
        if content:
            languages = automatic_targets(content["source"], content["languages"])
            new_languages = languages[len(content["languages"]):]
            refresh = content["adapterSha256"] != connect_install.package_digest(content["platform"])
            if new_languages or refresh:
                platform, source = content["platform"], content["source"]
                selection, digest = content["languageSelection"], content["adapterSha256"]
                if new_languages:
                    result["content"] = new_languages
                if refresh:
                    result["tables"] = platform
        with (connect_install.install(root, platform, update_from=digest),
              _content_settings(root, platform, source, languages, selection)):
            if updated != ui:
                write_config(root, updated, ui)
                result["ui"] = [r["locale"] for r in updated["languages"][len(ui["languages"]):]]
    return result


def updates(folder, source=None, *, authored=(), bindings=None, library=None, against=None):
    """Read-only check. A product export is separate from the developer's connection."""
    import connect_install
    import library_store
    from diagnostics import SDK
    from core_library import bundled as core
    from localizer import _open
    if not folder.is_dir() or not connect_install.safe(folder):
        raise ValueError("Проверьте папку проекта")
    root = folder.resolve()
    ui, content = read_config(root), read_content(root)
    edition = _open(library)
    result = dict(sdk=SDK, core=core().version, coreCoverage=core().coverage(), library=edition.revision,
                  columns=library_store.revisions(edition))
    for key, config in (("ui", ui), ("content", content)):
        if not config or "source" not in config:
            continue
        selected = [row["locale"] for row in config["languages"]] if key == "ui" else config["languages"]
        auto = "languageSelection" in config
        available = automatic_targets(config["source"], selected) if auto else selected
        result[key] = dict(source=config["source"], automatic=auto, manual=manual_targets(config),
                           languages=selected, add=available[len(selected):])
    if content:
        result["adapter"] = connect_install.preview(root, content)
    if source:
        summary, _, _ = _compile_ui(root, source, authored=authored, bindings=bindings, library=library,
                                    fingerprint=True)
        result["export"] = {key:summary[key] for key in ("ready","distributed","deferred","sha256")
                            if key in summary}
        result["export"]["languages"] = {
            code:dict(translated=info["translated"], missing=len(info["missing"]), invalid=len(info["invalid"]))
            for code,info in summary["languages"].items()}
        if against is not None:
            if not regular(against, 4 * 1024 * 1024):
                raise ValueError("Проверьте прежний экспорт")
            saved = sha(against.read_bytes())
            result["export"].update(previous=saved, current=summary.get("sha256") == saved)
    elif against or authored or bindings:
        raise ValueError("Для сравнения экспорта нужны исходные строки проекта")
    return result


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
            and (link.get("arb") is None or isinstance(link.get("arb"), str))
            and isinstance(link.get("automatic", {}), dict)
            and all(k in ("ui", "content") and isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v)
                    for k,v in link.get("automatic", {}).items()) for link in saved):
        raise ValueError("Проверьте список проектов")
    return saved


def remember(folder, target, source=None, *, words=False, content_only=False, with_content=False):
    import game_project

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
    if target.name == game_project.NAME:
        if target != game_project.path(folder) or not game_project.inspect(folder, verify=False):
            raise ValueError("Проверьте подключение слов для игры")
        item = dict(prior, folder=str(folder), target=prior.get("target",str(target.resolve())),
                    game=True, localization=bool(prior.get("localization")), arb=prior.get("arb"))
    elif content_only or target == content_path(folder):
        item = dict(prior, folder=str(folder), target=prior.get("target",str(target.resolve())),
                    content=True, localization=bool(prior.get("localization")), words=bool(prior.get("words")),
                    arb=prior.get("arb"))
    else:
        config = read_config(folder)
        item = {"folder": str(folder), "target": str(target.resolve()), "localization": "source" in config,
                "words": "detailed" in config.get("dictionary", {}),
                "arb": str(Path(source).resolve()) if source else None}
        if prior.get("content") or content_path(folder).is_file():
            item["content"] = True
        if prior.get("game"):
            item["game"] = True
    automatic = dict(prior.get("automatic", {}))
    if not words and target.name != game_project.NAME:
        if not content_only and target == project_path(folder):
            automatic["ui"] = _consent(folder, read_config(folder))
        if with_content or content_only or target == content_path(folder):
            automatic["content"] = _consent(folder, read_content(folder))
    automatic = {k:v for k,v in automatic.items() if v}
    if automatic:
        item["automatic"] = automatic
    else:
        item.pop("automatic", None)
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
    previous = config
    config = expanded_config(config)
    labels, raw = source_rows(source, config)
    host = authored_rows(authored, source, config)
    inputs = [str(project_path(folder).resolve()), config, str(source.resolve()) if source else None, raw]
    if previous != config:
        inputs.append(sha(encode(previous)))
    if source:
        inputs.append(_line_library()[1])
    if host:
        inputs.append(host)
    return config, labels, raw, host, sha(encode(inputs))


def _snapshot(folder, source, authored, bindings, library):
    config, labels, raw, host, revision = snapshot(folder, source, authored)
    shared = None
    if bindings is not None or library is not None:
        from shared_library import for_project
        if not source:
            raise ValueError("Shared translations require source strings")
        if library is not None and Path(library).is_dir():
            import library_store
            library = library_store.load(library)
        shared = for_project(bindings, library, raw)
        revision = sha(encode([revision, shared.revision]))
    return config, labels, raw, host, shared, revision


def review(folder, source=None, *, authored=(), core=False, bindings=None, library=None):
    """Show exact matches and candidates for human or agent review, never infer a sense."""
    config, labels, raw, host, shared, revision = _snapshot(folder, source, authored, bindings, library)
    result = dict(revision=revision, **report(config, source, labels, raw, host, shared=shared))
    if core and source and "wordSource" in config:
        from core_library import bundled
        library = bundled()
        result["coreVersion"] = library.version
        for row, options in library.label_options(result["source"], result["rows"], config.get("names", {})):
            row["core"] = options
    return result


def distribution_language(code, translated, total):
    """Only stable SDK locales with at least half of this project's UI translated."""
    return (any(row["code"] == code and row["ui"] == "catalog" for row in UI_LANGUAGES)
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
                or item["locale"] not in UI_NAMES or item["locale"] in languages
                or not isinstance(item.get("bundled"), str)
                or sha(item["bundled"].encode()) != item.get("sha256")):
            raise ValueError("Проверьте комплект языков экспорта")
        languages.add(item["locale"])
    return {(lang, key, text): value for (lang, key, text), value in overrides(pack).items()
            if lang in languages and key and not key.startswith("name_")}


def application_ui(folder, source, *, authored=(), reuse=None, bindings=None, library=None):
    """Resolve the same reviewed keys as --export-ui for native build adapters."""
    return _application_tables(folder, source, authored, reuse, bindings, library)[0]


def _application_tables(folder, source, authored, reuse, bindings, library):
    summary, tables, metadata = _compile_ui(folder, source, authored=authored, reuse=reuse,
                                            bindings=bindings, library=library)
    if not summary["ready"]:
        raise ValueError("Проверьте готовность языков, пропуски и параметры интерфейса")
    return tables, metadata


def build_ui(folder, source, *, authored=(), reuse=None, destination=None, expected_revision=None,
             bindings=None, library=None):
    result, _, _ = _compile_ui(folder, source, authored=authored, reuse=reuse,
                               destination=destination, expected_revision=expected_revision,
                               bindings=bindings, library=library)
    return result


def _compile_ui(folder, source, *, authored=(), reuse=None, destination=None, expected_revision=None,
                bindings=None, library=None, fingerprint=False):
    """Compile only the product's current keys. Never write a partial set or edit the project."""
    if not source:
        raise ValueError("Укажите исходные строки проекта")
    config, labels, raw, host, shared, revision = _snapshot(folder, source, authored, bindings, library)
    if expected_revision is not None and revision != expected_revision:
        raise ValueError("Проект изменился. Обновите переводы перед экспортом")
    src = config["source"]
    memory = _reusable_ui(reuse, src)
    if any(not k.strip() or k != k.strip() or len(k)>256 or not k.isprintable() for k in labels):
        raise ValueError("Проверьте ключи строк проекта")
    result = dict(source=src, total=len(labels), languages={}, ready=True, distributed=[])
    tables = {src: labels}
    # Do not ship stale edits, source descriptions or an author's private name list.
    output = {k:v for k,v in config.items() if k not in ("names", "languages", "overrides", "languageSelection")}
    required = set(manual_targets(config))
    # Older projects included a basic archive link even for UI-only setup.
    # Keep explicit --words integrations and leave the input manifest untouched.
    if "detailed" not in output.get("dictionary", {}):
        output.pop("dictionary", None)
    output["languages"], output["overrides"] = [], []
    for pack in config["languages"]:
        lang = pack["locale"]
        get = lookup(config, lang, for_export=True, shared=shared)
        _, data = _phrase_data(lang, config["catalog"] != PHRASES_ONLY)
        if sha(data) != pack["sha256"]:
            raise ValueError("Изменился базовый набор языка")
        resolved, changes = {}, []
        library_matches = 0
        kind_counts, missing, invalid = Counter(), [], []
        for key, original in labels.items():
            value, kind = get(key, original)
            if kind in LIBRARY_KINDS or kind == "shared":
                library_matches += 1
            if key in host.get(lang, {}):
                value, kind = host[lang][key], "authored"
            elif ((not shared or key not in shared.keys) and (lang, key, original) in memory
                  and (kind == "original" or kind in LIBRARY_KINDS)):
                value, kind = memory[lang, key, original], "reused"
            if kind == "original":
                missing.append(key)
                continue
            try:
                validate_message(original, value)
            except ValueError:
                invalid.append(key)
                continue
            kind_counts[kind] += 1
            resolved[key] = value
            if kind != "catalog":
                changes.append(dict(source=src, locale=lang, id=key, original=original, value=value))
        translated = sum(value.strip() != labels[key].strip() for key, value in resolved.items())
        eligible = distribution_language(lang, translated, len(labels))
        result["languages"][lang] = dict(kinds=dict(kind_counts), missing=missing, invalid=invalid,
                                          translated=translated, eligible=eligible, libraryMatches=library_matches)
        # An incomplete build must never replace an installed catalog.
        # Unfinished languages below the threshold do not hold up the other
        # locales. A malformed authored value always requires correction.
        if missing and not invalid and lang not in required:
            result.setdefault("deferred", []).append(lang)
        elif invalid or (eligible and missing) or (shared and any(key in shared.keys for key in missing)):
            result["ready"] = False
        elif eligible:
            tables[lang] = resolved
            result["distributed"].append(lang)
            output["languages"].append(dict(locale=lang, sha256=pack["sha256"], bundled=data.decode("utf-8")))
            output["overrides"].extend(changes)
    if not result["distributed"]:
        result["ready"] = False
    if result["ready"] and (destination is not None or fingerprint):
        overrides(output)
        payload = encode(output)
        if len(payload) > 4*1024*1024:
            raise ValueError("Слишком большой каталог интерфейса")
        if fingerprint:
            result["sha256"] = sha(payload)
    if result["ready"] and destination is not None:
        if destination.suffix.lower() != ".json" or destination.is_symlink() or destination.exists():
            raise ValueError("Выберите новый файл JSON")
        with staged_result(destination, payload) as temp:
            if (_snapshot(folder, source, authored, bindings, library)[-1] != revision
                    or _reusable_ui(reuse, src) != memory):
                raise ValueError("Строки изменились во время подготовки")
            destination.hardlink_to(temp)
    return result, tables, raw


def split_flutter_arb(catalogs, *, template):
    """Route full ICU expressions to gen-l10n and preserve its Dart signature contract.

    One message is a single unit across locales, including one-form translations.
    gen-l10n validates/compiles ICU grammar. The plain compiler never parses it.
    """
    pattern = re.compile(r"\{\s*[a-zA-Z][a-zA-Z0-9_]*\s*,\s*(?:plural|select|selectordinal)\s*,")
    keys = {k for k in catalogs[template] if not k.startswith("@")}
    complex_keys = set()
    for code, data in catalogs.items():
        if (not isinstance(data, dict) or {k for k in data if not k.startswith("@")} != keys
                or data.get("@@locale", code).replace("_", "-") != code):
            raise ValueError("Inconsistent ARB resources: " + code)
        for key in keys:
            text = data[key]
            if not isinstance(text, str) or not text.strip():
                raise ValueError("Empty ARB message: " + key)
            if pattern.search(text):
                complex_keys.add(key)
    plain, forms = {}, {}
    for code, data in catalogs.items():
        plain[code] = {k: v for k, v in data.items() if k.removeprefix("@") not in complex_keys}
        forms[code] = {"@@locale": code.replace("-", "_")}
        for key in sorted(complex_keys):
            forms[code][key] = data[key]
            if "@" + key in data:
                forms[code]["@" + key] = data["@" + key]
    return plain, forms


def flutter_ui(folder, source, *, authored=(), reuse=None, bindings=None, library=None, template=None):
    """Return eligible locales and typed offline Dart labels from the same snapshot."""
    tables, metadata = _application_tables(folder, source, authored, reuse, bindings, library)
    original = next(iter(tables.values()))
    if template is not None:
        code, labels, metadata = read_strings(template)
        if code not in tables or labels != tables[code]:
            raise ValueError("Flutter template must match the approved table")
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

            if template is not None:
                # gen-l10n takes declared placeholders in metadata order, then
                # appends implicit ones alphabetically. Keep positional callers valid.
                if not isinstance(slots, dict) or slots.keys() - set(params):
                    raise ValueError("Check template placeholders: " + name)
                params = [*slots, *sorted(set(params) - slots.keys())]

            def parameter(p, slots=slots, name=name):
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


def export_arb(folder, source, lang, destination, *, authored=(), bindings=None, library=None):
    """An optional new resource for a host generator. Never overwrite source or author files."""
    if not source or source.suffix.lower() != ".arb" or destination.suffix.lower() != ".arb":
        raise ValueError("Укажите исходный и новый ARB")
    config, labels, raw, host, shared, revision = _snapshot(folder, source, authored, bindings, library)
    get = lookup(config, lang, for_export=True, shared=shared)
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
            result[key], kind = get(key, text)
            if kind == "original" and shared and key in shared.keys:
                raise ValueError("Проверьте выбранное значение и перевод для " + key)
    for key, value in author.items():
        if key.startswith("@") and key[1:] in labels:
            result[key] = merge_metadata(result.get(key, {}), value, labels[key[1:]])
    data = (json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode()
    with staged_result(destination, data) as temp:
        if _snapshot(folder, source, authored, bindings, library)[-1] != revision:
            raise ValueError("Строки изменились во время подготовки")
        destination.hardlink_to(temp)
    return destination


def apply_changes(folder, source, batch, *, manual=False, authored=(), bindings=None, library=None):
    """Apply one reviewed batch. A stale editor, changed input or different project invalidates it."""
    with project_write(folder):
        return _apply_changes(folder, source, batch, manual, authored, bindings, library)


def _apply_changes(folder, source, batch, manual, authored, bindings, library):
    previous = read_config(folder)
    config, labels, _, host, shared, revision = _snapshot(folder, source, authored, bindings, library)
    if config != expanded_config(previous):
        raise ValueError("Настройки изменены. Откройте проект заново")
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
    if shared and _snapshot(folder, source, authored, bindings, library)[-1] != revision:
        raise ValueError("Проект изменился. Заново откройте переводы")
    return write_config(folder.resolve(), config, previous)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Create a WordBricks manifest for one game.")
    parser.add_argument("folder", type=Path)
    parser.add_argument("source", nargs="?", help="Source language code or ARB file")
    parser.add_argument("languages", nargs="*")
    parser.add_argument("--all-languages", action="store_true",
                        help="Keep the manual choices and include future catalog languages on update")
    parser.add_argument("--words", action="store_true", help="Compatibility only: link the historical archives")
    parser.add_argument("--game", nargs=2, metavar=("FROM","TO"), help="Attach one offline Core game pack")
    parser.add_argument("--length", type=int, help="Source word length for --game")
    parser.add_argument("--difficulty", type=int, choices=(1,2,3), help="Game generation class for --game")
    parser.add_argument("--word-labels", action=argparse.BooleanOptionalAction, default=None,
                        help="Include reviewed individual words, on for new projects")
    parser.add_argument("--cpp", action="store_true", help="Also export the offline C++17 header")
    from connect_install import PATHS
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--sync-languages", action="store_true", help="Refresh only modules using all languages")
    mode.add_argument("--updates", action="store_true", help="Preview languages, Connect changes and UI export")
    parser.add_argument("--queue", type=Path, help="Refresh a private review queue outside the project")
    parser.add_argument("--against-ui", type=Path, help="Compare with the previous offline UI export")
    mode.add_argument("--content-only", choices=tuple(PATHS), help="Install content with its own project languages")
    mode.add_argument("--with-content", choices=tuple(PATHS), help="Configure interface and content together")
    mode.add_argument("--plan", action="store_true", help="Preview localization or --game setup without writing")
    mode.add_argument("--check-game", action="store_true", help="Rebuild and compare every attached game pack")
    mode.add_argument("--support", action="store_true", help="Preview anonymous totals without strings or paths")
    mode.add_argument("--review", action="store_true", help="Print a local translation review as JSON")
    parser.add_argument("--core", action="store_true", help="Show candidate Core senses in a source review")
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
    parser.add_argument("--bindings", type=Path, help="Project keys mapped to approved translation IDs")
    parser.add_argument("--library", type=Path, help="Approved library JSON or installed cache instead of the bundled index")
    parser.add_argument("--since", type=Path, help="Compare with a saved --review report")
    args = parser.parse_args()
    strings = args.arb or args.python or args.json
    shared_options = dict(bindings=args.bindings, library=args.library)
    if args.library and not args.bindings and not (args.updates and not strings):
        parser.error("--library requires --bindings")
    if args.against_ui and not args.updates:
        parser.error("--against-ui requires --updates")
    if args.bindings and (not strings or not (args.queue or args.updates or args.review or args.check_ui or args.export_ui
                                               or args.export_arb or args.apply)):
        parser.error("--bindings requires source strings and a review, edit or export")
    if ((args.json and args.json.suffix.lower() != ".json") or
            (args.python and args.python.suffix.lower() != ".py") or
            (args.arb and args.arb.suffix.lower() != ".arb")):
        parser.error("Check the extension of --arb, --json or --python")
    if args.reuse_ui and not (args.check_ui or args.export_ui):
        parser.error("--reuse-ui requires --check-ui or --export-ui")
    if args.since and not args.review:
        parser.error("--since requires --review")
    if args.core and not (args.review and strings):
        parser.error("--core requires --review and --arb, --json or --python")
    if not args.game and (args.length is not None or args.difficulty is not None):
        parser.error("--length and --difficulty require --game")
    if args.all_languages and (not args.source or args.words or args.game or args.check_game or args.sync_languages
                               or args.review or args.support or args.apply or args.export_arb
                               or args.check_ui or args.export_ui):
        parser.error("Use --all-languages with a source language during setup or --plan")
    if args.queue:
        if (not strings or args.source or args.languages or args.cpp or args.words or args.word_labels is not None
                or args.game or args.content_only or args.with_content or args.plan or args.check_game
                or args.apply or args.export_arb or args.export_ui or args.support or args.updates or args.sync_languages
                or args.reuse_ui):
            parser.error("Use --queue with a source file, optionally with --review or --check-ui")
        import translation_queue
        try:
            queued = translation_queue.refresh(args.folder, strings, args.queue, authored=args.authored,
                                               **shared_options)
        except (ValueError, OSError, TypeError, KeyError, RecursionError) as exc:
            parser.error(str(exc) if type(exc) is ValueError else "Check source and local queue")
        if not (args.review or args.check_ui):
            print(json.dumps(queued))
            raise SystemExit(0)
    if args.updates:
        if args.source or args.languages or args.words or args.game or args.cpp or args.word_labels is not None:
            parser.error("Use --updates without project setup arguments")
        try:
            print(json.dumps(updates(args.folder, strings, authored=args.authored, against=args.against_ui,
                                     **shared_options), ensure_ascii=False))
        except (OSError, ValueError, TypeError, KeyError, RecursionError) as exc:
            parser.error(str(exc) if type(exc) is ValueError else "Check project files")
    elif args.sync_languages:
        if (args.source or args.languages or strings or args.authored or args.words or args.cpp
                or args.game or args.word_labels is not None):
            parser.error("Use --sync-languages separately")
        try:
            print(json.dumps(sync_languages(args.folder)))
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
    elif args.game or args.check_game:
        import game_project

        if (args.source or args.languages or strings or args.authored or args.words or args.cpp
                or args.word_labels is not None or args.content_only or args.with_content or args.review
                or args.support or args.apply or args.export_arb or args.check_ui or args.export_ui
                or args.game and args.check_game):
            parser.error("Select only --game FROM TO [--plan] or --check-game")
        try:
            if args.check_game:
                result = game_project.inspect(args.folder)
            else:
                result = game_project.attach(args.folder, *args.game, length=args.length,
                                             difficulty=args.difficulty, preview=args.plan)
            print(json.dumps(result, ensure_ascii=False))
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
    elif args.plan or args.review or args.support or args.apply or args.export_arb or args.check_ui or args.export_ui:
        if args.cpp or args.words or (not args.plan and (args.source or args.languages or args.word_labels is not None)):
            parser.error("Separate project setup from review, export and edits")
        try:
            if args.plan:
                if not args.source or not (args.languages or args.all_languages):
                    parser.error("--plan requires source and target language codes")
                selected = args.languages
                if args.all_languages:
                    previous = read_config(args.folder) or {}
                    if not selected and previous.get("source") == args.source:
                        selected = manual_targets(previous)
                    selected = automatic_targets(args.source, selected)
                result = plan(args.folder, args.source, selected, strings,
                              words=args.word_labels, authored=args.authored)
                print(json.dumps(result, ensure_ascii=False))
            elif args.support:
                print(json.dumps(support_report(args.folder, strings, authored=args.authored)))
            elif args.check_ui or args.export_ui:
                result = build_ui(args.folder, strings, authored=args.authored, reuse=args.reuse_ui,
                                  destination=args.export_ui, **shared_options)
                if args.queue:
                    result["queue"] = queued
                print(json.dumps(result, ensure_ascii=False))
                if not result["ready"]:
                    raise SystemExit(1)
            elif args.review:
                result = review(args.folder, strings, authored=args.authored, core=args.core, **shared_options)
                if args.queue:
                    result["queue"] = queued
                if args.since:
                    if not regular(args.since, 32 * 1024 * 1024):
                        raise ValueError("Нужен отчёт до 32 МБ")
                    before = json.loads(args.since.read_bytes(), object_pairs_hook=unique_keys)
                    result["changes"] = changes_since(before, result)
                print(json.dumps(result, ensure_ascii=False))
            elif args.export_arb:
                lang, path = args.export_arb
                print(export_arb(args.folder, strings, lang, Path(path), authored=args.authored, **shared_options))
            else:
                if not regular(args.apply, 1024*1024):
                    raise ValueError("Нужен файл правок до 1 МБ")
                batch = json.loads(args.apply.read_bytes(), object_pairs_hook=unique_keys)
                print(apply_changes(args.folder, strings, batch, authored=args.authored, **shared_options))
        except (ValueError, OSError) as exc:
            if args.support:
                parser.error("Could not build support summary")
            parser.error(str(exc))
    elif args.content_only or args.with_content:
        if (not args.source or not (args.languages or args.all_languages) or args.source.endswith(".arb")
                or strings or args.authored
                or args.cpp or args.words or (args.content_only and args.word_labels is not None)):
            parser.error("Connect needs language codes and a platform. Keep dictionary and review actions separate")
        try:
            print(connect(args.folder, args.source, args.languages or None, content=args.content_only or args.with_content,
                          interface=bool(args.with_content), words=args.word_labels, all_languages=args.all_languages))
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
    elif strings or args.authored:
        parser.error("Specify --plan, --review, --check-ui, --export-ui, --support, --apply or --export-arb")
    elif args.words:
        if args.source or args.languages or args.cpp or args.word_labels is not None:
            parser.error("Use --words separately from localization")
        print(connect(args.folder))
    elif args.source and (args.languages or args.all_languages):
        try:
            source = read_source(Path(args.source))[0] if args.source.endswith(".arb") else args.source
            print(connect(args.folder, source, args.languages or None, cpp=args.cpp, words=args.word_labels,
                          all_languages=args.all_languages))
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
    else:
        parser.error("Select a source and target languages or --words")
