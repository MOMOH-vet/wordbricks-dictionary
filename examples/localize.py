"""Prepare an independent one-screen Python game. Run from the SDK with -m examples.localize."""
import argparse
import json
from pathlib import Path
import shutil

import project

HERE = Path(__file__).resolve().parent
EXTRA = {
    "player": "Игрок {name}",
    "name_scout": "Шнырь",
    "inventory": "Инвентарь",
    "map": "Карта",
    "start": "Начать",
    "keys": "{n, plural, one{Один ключ} other{Два ключа}}",
}


def resource(folder, mode, locale, entries, *, stem="game"):
    path = folder / f"{stem}_{locale}.{mode}"
    if mode == "py":
        entries = {k: v for k, v in entries.items() if not k.startswith("@")}
    else:
        entries = {"@@locale": locale, **entries}
    data = json.dumps(entries, ensure_ascii=False, indent=2)
    path.write_text(("UI_TEXT = " if mode == "py" else "") + data + "\n", encoding="utf-8")
    return path


def create(folder, mode):
    folder.mkdir()  # Always a new project. Never refresh over local edits.
    if mode == "arb":
        entries = project.read_arb(HERE / "context_ru.arb")[2]
        entries["@keys"] = {"placeholders": {"n": {"type": "int"}}}
        entries["@player"] = {"placeholders": {"name": {}}}
    else:
        entries = {"doorLock": "Замок", "mapCastle": "Замок", "play": "Играть",
                   "nickname": "Брыкля", "line": "Привет, {name}"}
    source = resource(folder, mode, "ru", {**entries, **EXTRA})
    author = resource(folder, mode, "en", {"start": "Set out"})
    (folder / "wordbricks.names.json").write_bytes(project.encode({"Шнырь": {}}))
    shutil.copyfile(HERE / "quest.py", folder / "quest.py")
    shutil.copyfile(HERE.parent / "python/wordbricks_game.py", folder / "wordbricks_game.py")
    shutil.copyfile(project.CATALOG / "en.json", folder / "en.json")
    project.connect(folder, "ru", ["en"])
    before = project.review(folder, source, authored=[author])
    changes = [dict(locale="en", id=k, original="Замок", value=v)
               for k, v in [("doorLock", "Lock"), ("mapCastle", "Castle")]]
    project.apply_changes(folder, source, dict(revision=before["revision"], changes=changes),
                          authored=[author])
    return source, author


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["arb", "py"])
    parser.add_argument("folder", type=Path, help="A new folder")
    args = parser.parse_args()
    src, target = create(args.folder, args.mode)
    print("Source:", src, " Author:", target)
    print("Run:", args.folder / "quest.py")
