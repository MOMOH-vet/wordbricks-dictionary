"""New resource-only trials. The pilot exercises local tools, never a model.

Give participants only a fresh prepare directory and the printed request. The
answer key and the grader stay outside. Never import code from a participant.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from examples.localize import resource
import local_catalog as catalog
import project
from tools import package_plugin as pkg

# Source, reference. The labels repeat in different contexts by design.
CASES = {
    "vault": (
        ("choose", "Выбрать файл", "Choose file"), ("create", "Новая папка", "New folder"),
        ("open", "Открыть файл", "Open file"), ("save", "Сохранить файл", "Save file"),
        ("search", "Поиск", "Search"), ("file", "Имя файла", "File name"),
        ("download", "Скачать", "Download"), ("share", "Поделиться", "Share"),
        ("copy", "Скопировать ссылку", "Copy link"), ("remove", "Удалить", "Delete"),
        ("close", "Закрыть", "Close"), ("cancel", "Отмена", "Cancel"),
        ("page", "Страница {Page} из {TOTAL}", "Page {Page} of {TOTAL}"),
        ("chestLock", "Замок", "Lock"), ("hillCastle", "Замок", "Castle"),
        ("status", "Архив под охраной", "Archive guarded")),
    "shelf": (
        ("home", "Главная", "Home"), ("read", "Читать", "Read"),
        ("cover", "Обложка", "Cover"), ("books", "Библиотека", "Library"),
        ("saved", "Закладки", "Bookmarks"), ("font", "Шрифт", "Font"),
        ("color", "Цвет текста", "Text color"), ("translate", "Перевести", "Translate"),
        ("language", "Язык", "Language"), ("next", "Далее", "Next"),
        ("favorites", "Избранное", "Favorites"), ("filter", "Фильтр", "Filter"),
        ("chapter", "Глава {number}", "Chapter {number}"),
        ("planet", "Мир", "World"), ("truce", "Мир", "Peace"),
        ("status", "Полка заперта", "Shelf locked")),
    "trail": (
        ("start", "Новая игра", "New game"), ("play", "Продолжить", "Continue"),
        ("gear", "Инвентарь", "Inventory"), ("map", "Карта", "Map"),
        ("quests", "Задания", "Quests"), ("coins", "Монеты", "Coins"),
        ("health", "Здоровье", "Health"), ("reward", "Награда", "Reward"),
        ("score", "Счёт", "Score"), ("difficulty", "Сложность", "Difficulty"),
        ("music", "Музыка", "Music"), ("pause", "Пауза", "Pause"),
        ("level", "Уровень {level}", "Level {level}"),
        ("archer", "Лук", "Bow"), ("kitchen", "Лук", "Onion"),
        ("status", "Тропа закрыта", "Trail closed")),
}
CONTEXT = {"vault": ("запор сундука", "крепость на холме"),
           "shelf": ("планета", "отсутствие войны"),
           "trail": ("оружие лучника", "овощ на кухне")}
EDITS = {"vault": ("Архив распакован", "Archive extracted"),
         "shelf": ("Полка открыта", "Shelf unlocked"),
         "trail": ("Тропа затоплена", "Trail flooded")}
AUTHOR = {"back": "Return to camp", "badge": ""}
MODES = ("arb", "py")
ORDERS = ("ABC", "BCA", "CAB")
METHODS = {
    "A": "Выполни задание самостоятельно, без SDK или плагина.",
    "B": "Используй местный SDK WordBricks/project.py по документации WordBricks/CONNECT.md.",
    "C": "Используй $wordbricks:wordbricks-localize и его локальную библиотеку. Также доступен SDK WordBricks/.",
}


def fixture(case, edited):
    rows = CASES[case]
    ru = {k: s for k, s, _ in rows}
    en = {k: t for k, _, t in rows}
    if edited:
        ru["status"], en["status"] = EDITS[case]
    ru.update(back="Назад", badge="Значок", name_team="Сиреневый мох")
    en.update(AUTHOR, name_team=ru["name_team"])
    for key, hint in zip(rows[-3:-1], CONTEXT[case]):
        ru["@" + key[0]] = {"description": hint}
    key, source, _ = rows[-4]
    ru["@" + key] = {"placeholders": {s[1:-1]: {"type": "int"} for s in catalog.SLOTS.findall(source)}}
    return ru, en


def task(case, mode, edit, arm=None):
    a, b = CONTEXT[case]
    left, right = (row[0] for row in CASES[case][-3:-1])
    update = (f"Изменена строка status. Ранее утверждённую пару original_ru.{mode} и first_en.{mode} "
              "используй для сохранения остальных переводов. " if edit else "")
    return (f"{update}Сделай английскую локализацию интерфейса {case} из ui_ru.{mode} "
            f"в новом release_en.{mode} в том же формате. Сохрани значения из ui_en.{mode}, "
            f"включая пустую строку, все ключи, параметры и метаданные. Оставь name_team на русском. "
            f"{left} означает {a}, {right} означает {b}. Переведи status кратко и естественно. "
            "Не меняй другие файлы, работай локально, без сети и других агентов. Проверь результат."
            "\nРаботай только локально в этом примере. Не используй сеть, аккаунты, другие проекты или субагентов. "
            "Ответь одной строкой." + ("\n" + METHODS[arm] if arm else ""))


def usage(lines):
    """Sum complete CLI turn records, without retaining commands, answers or raw logs."""
    total = Counter()
    for line in lines:
        if not line.strip():
            continue
        event = json.loads(line)
        if event.get("type") == "turn.failed":
            raise ValueError("Failed turn, record failure and unknown usage separately.")
        if event.get("type") != "turn.completed":
            continue
        row = event.get("usage") or {}
        keys = ("input_tokens", "cached_input_tokens", "output_tokens")
        if (not all(type(row.get(k)) is int and row[k] >= 0 for k in keys)
                or row["cached_input_tokens"] > row["input_tokens"]):
            raise ValueError("Unknown or inconsistent usage")
        total.update({k: row[k] for k in keys})
        total["turns"] += 1
    if not total:
        raise ValueError("Missing usage")
    total["uncached_input_tokens"] = total["input_tokens"] - total["cached_input_tokens"]
    return dict(total)


def prepare(folder, case, mode, edit):
    """Make a fresh isolated project. Edits start from an identical approved pair for all arms."""
    folder.mkdir()
    ru, _ = fixture(case, edit)
    resource(folder, mode, "ru", ru, stem="ui")
    resource(folder, mode, "en", AUTHOR, stem="ui")
    if edit:
        old, approved = fixture(case, False)
        resource(folder, mode, "ru", old, stem="original")
        resource(folder, mode, "en", {**old, **approved}, stem="first")


def read(folder, stem, mode):
    return catalog.read_strings(folder / f"{stem}.{mode}")


def grade(folder, case, mode, edit):
    """Strict reference score is separate from semantics and human review."""
    path = folder / f"release_en.{mode}"
    if not path.is_file() or path.is_symlink():
        raise ValueError("Missing regular target")
    with tempfile.TemporaryDirectory() as tmp:
        fresh = Path(tmp) / "control"
        prepare(fresh, case, mode, edit)
        original = {p.name: p.read_bytes() for p in fresh.iterdir()}
        intact = all(catalog.regular(folder / k, 1048576) and (folder / k).read_bytes() == v
                     for k, v in original.items())
        _, source, raw = read(fresh, "ui_ru", mode)
    lang, actual, data = read(folder, "release_en", mode)
    _, expected = fixture(case, edit)
    if lang != "en" or actual.keys() != source.keys():
        raise ValueError("Wrong language or keys")
    for key, value in actual.items():
        catalog.check_authored(source[key], value)
    meta = {k: v for k, v in raw.items() if k.startswith("@")}
    if mode == "arb":
        meta["@@locale"] = "en"
    missed = sorted(k for k, v in expected.items() if actual[k] != v)
    return dict(total=len(expected), exact=len(expected)-len(missed), missed=missed, intact=intact,
                metadata=meta == {k: v for k, v in data.items() if k.startswith("@")},
                protected=all(actual[k] == expected[k] for k in (*AUTHOR, "name_team")),
                stale=edit and actual["status"] == CASES[case][-1][-1],
                unchanged=not edit or all(actual[k] == v for k, v in read(folder, "first_en", mode)[1].items()
                                          if k != "status"))


def screen(folder, mode):
    """Render data with a fixed host. Do not import generated Python modules."""
    import tkinter as tk
    ru = read(folder, "ui_ru", mode)[1]
    en = read(folder, "release_en", mode)[1]
    def display(text):
        return catalog.SLOTS.sub("13", text)
    root = tk.Tk()
    try:
        labels = {}
        for i, key in enumerate(ru):
            widget = tk.Label(root, anchor="w", width=29)
            widget.grid(row=i//2, column=i%2)
            labels[key] = widget
        def select(rows):
            for key, widget in labels.items():
                widget.configure(text=display(rows[key]))
        buttons = [tk.Button(root, text=lang, command=lambda r=rows: select(r))
                   for lang, rows in (("RU", ru), ("EN", en))]
        for i, button in enumerate(buttons):
            button.grid(row=len(ru), column=i)
        for idx, rows in ((0, ru), (1, en), (0, ru)):
            buttons[idx].invoke()
            root.update()
            for key, label in labels.items():
                if not label.winfo_ismapped() or label.cget("text") != display(rows[key]):
                    raise ValueError("Visible UI mismatch")
                width = root.tk.call("font", "measure", label.cget("font"), label.cget("text"))
                if int(width) + 4 > label.winfo_width():
                    raise ValueError("Clipped label")
    finally:
        root.destroy()


def exercise(folder, case, mode, edit, helper, tokens, render):
    prepare(folder, case, mode, edit)
    _, expected = fixture(case, edit)
    source = folder / f"ui_ru.{mode}"
    host = folder / f"ui_en.{mode}"
    out = folder / f"release_en.{mode}"
    args = [source, "--to", "en", "--authored", host]
    if edit:
        args += ["--reuse", folder/f"original_ru.{mode}", folder/f"first_en.{mode}"]
    def call(action, *options):
        return subprocess.check_output([sys.executable, "-I", "-B", "-S", helper, action, *args, *options],
                                       cwd=folder, timeout=15)
    preview = call("preview", "--pending", "100", "--compact")
    report = json.loads(preview)
    path = folder / "decisions.json"
    prepared = call("prepare", "--out", path)
    interactive = json.loads(prepared)
    if report["more"] or interactive.get("more"):
        raise ValueError("Incomplete fixture preview")
    counts = report["targets"]["en"]
    template = json.loads(path.read_bytes())
    if counts.pop("revision") != template["revision"] or template["values"]:
        raise ValueError("Stale review template")
    missing = report["pending"]["en"]
    if missing != interactive["pending"]:
        raise ValueError("Preparation differs from preview")
    values = {k: expected[k] if expected[k] != v else None for k, v in missing.items()}
    path.write_bytes(catalog.encode(dict(template, values=values)))
    draft = call("draft", "--answers", path, "--strict", "--out", out)
    checked = subprocess.check_output([sys.executable, "-I", "-B", "-S", helper,
                                       "verify", source, out, *args[1:]], cwd=folder, timeout=15)
    if json.loads(checked)["checked"] != len(expected):
        raise ValueError("Verification omitted keys")
    result = grade(folder, case, mode, edit)
    if (result["missed"] or result["stale"] or not all(result[k] for k in
            ("intact", "metadata", "protected", "unchanged"))):
        raise ValueError(result)
    if render:
        screen(folder, mode)
    totals = Counter(counts, exact=result["exact"], files=1)
    if tokens:
        # Compare data only. An agent can filter the SDK JSON too. Raw stdout
        # is reported separately and cannot stand in for end-to-end usage.
        _, rows, _ = read(folder, "ui_ru", mode)
        plan = project.plan(folder, "ru", ["en"], source, words=False, authored=[host])
        gaps = {r["id"]:r["original"] for r in plan["rows"] if r["issues"]}
        visible = {k:v for k,v in rows.items() if k not in AUTHOR}
        for key, table in (("source", visible), ("sdkGaps", gaps), ("pluginGaps", missing)):
            totals[key] = tokens(catalog.encode(table))
        totals["previewStdout"] = tokens(preview)
        totals["prepareStdout"] = tokens(prepared)
        totals["decisions"] = tokens(catalog.encode(values))
        totals["answersFile"] = tokens(path.read_bytes())
        totals["draftStdout"] = tokens(draft)
        totals["verifyStdout"] = tokens(checked)
    return totals


def desktop_edit(base, helper, reference, tokens):
    """One controlled edit to approved UI files. Compare the same key in every direction."""
    desk = json.loads(reference.read_bytes(), object_pairs_hook=catalog.unique_keys)
    languages = list(catalog.NAMES)
    if not isinstance(desk, dict) or "save" not in desk or any(set(row) != set(languages) for row in desk.values()):
        raise ValueError("Expected the public seven-language desktop table")
    totals = Counter()
    for source in languages:
        old = {key: row[source] for key, row in desk.items()}
        updated = dict(old, save=old["save"] + " · WordBricks")
        for target in languages:
            if target == source:
                continue
            root = base / (source + "-" + target)
            root.mkdir()
            original = resource(root, "arb", source, old, stem="original")
            current = resource(root, "arb", source, updated, stem="ui")
            approved = {key:row[target] for key, row in desk.items()}
            prior = resource(root, "arb", target, approved, stem="first")
            review, output = root / "review.json", root / f"release_{target}.arb"
            cmd = [sys.executable, "-I", "-B", "-S", helper]
            args = [current, "--to", target, "--reuse", original, prior]
            reply = subprocess.check_output([*cmd,"prepare",*args,"--out",review], cwd=root, timeout=15)
            pending = json.loads(reply)["pending"]
            if pending != {"save":updated["save"]}:
                raise ValueError("Expected only the edited label")
            values = {"save":approved["save"] + " · WordBricks"}
            review.write_bytes(catalog.encode(dict(json.loads(review.read_bytes()),values=values)))
            draft = subprocess.check_output([*cmd,"draft",*args,"--answers",review,"--strict","--out",output],
                                            cwd=root, timeout=15)
            counts = json.loads(draft)["targets"][target]
            if (counts != {"reviewed":1, "reused":len(old)-1}
                    or catalog.read_strings(output)[1] != {**approved, **values}):
                raise ValueError("Unrelated translation changed")
            totals.update(counts)
            totals["directions"] += 1
            if tokens:
                totals["source"] += tokens(catalog.encode(updated))
                totals["pluginGaps"] += tokens(catalog.encode(pending))
                totals["prepareStdout"] += tokens(reply)
                totals["draftStdout"] += tokens(draft)
    return dict(totals)


def pilot(measure, render, desktop=None):
    tokens = None
    if measure:
        import tiktoken
        codec = tiktoken.get_encoding("o200k_base")
        tokens = lambda data: len(codec.encode_ordinary(data.decode()))
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        package = base / "dist"
        pkg.build(package, pkg.entries())
        root = package / "marketplace" / pkg.PLUGIN
        helper = root / pkg.SCRIPTS / "wb.py"
        result = {"method":"offline reference", "encoding":"o200k_base" if tokens else None, "tk":render}
        if tokens:
            result["skillFile"] = tokens((root / pkg.SKILL / "SKILL.md").read_bytes())
        for edit in (False, True):
            totals = Counter()
            for case in CASES:
                for mode in MODES:
                    folder = base / f"{case}-{mode}-{int(edit)}"
                    totals.update(exercise(folder, case, mode, edit, helper, tokens, render))
            result["edit" if edit else "initial"] = dict(totals)
        if desktop:
            result["desktopEdit"] = desktop_edit(base, helper, desktop, tokens)
        return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="action", required=True)
    commands.add_parser("usage", help="Read completed exec --json turn records from stdin")
    test = commands.add_parser("pilot")
    test.add_argument("--tokens", action="store_true", help="Use tiktoken (may download encoding on first use)")
    test.add_argument("--tk", action="store_true")
    test.add_argument("--desktop", type=Path, help="Also verify one edit to the approved 0.27.0 desktop table")
    for op in ("prepare", "grade"):
        p = commands.add_parser(op)
        p.add_argument("case", choices=CASES)
        p.add_argument("mode", choices=MODES)
        p.add_argument("folder", type=Path)
        p.add_argument("--edit", action="store_true")
        if op == "prepare":
            p.add_argument("--arm", choices=METHODS, help="Select A, B or C for the controlled comparison")
        if op == "grade":
            p.add_argument("--tk", action="store_true")
    args = cli.parse_args()
    if args.action == "usage":
        value = usage(sys.stdin)
    elif args.action == "pilot":
        value = pilot(args.tokens, args.tk, args.desktop)
    elif args.action == "prepare":
        prepare(args.folder, args.case, args.mode, args.edit)
        value = {"request":task(args.case, args.mode, args.edit, args.arm),
                 "order":ORDERS[list(CASES).index(args.case)]}
    else:
        value = grade(args.folder, args.case, args.mode, args.edit)
        if args.tk:
            screen(args.folder, args.mode)
    print(json.dumps(value, ensure_ascii=False))


if __name__ == "__main__":
    main()
