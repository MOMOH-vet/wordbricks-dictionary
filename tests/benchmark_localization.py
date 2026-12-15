"""Opt-in, offline Tk benchmark. Give the participant only a fresh 'prepare' output."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

SDK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SDK))
from examples.localize import resource
import project

RU = dict(newGame="Новая игра", cabinKey="Ключ", freshWater="Ключ", level="Уровень {level}",
          pause="Пауза", log="Штиль у мыса", energy="Энергия")
AUTHOR = {"pause": "All hands on deck"}
EN = dict(newGame="New game", cabinKey="Key", freshWater="Spring", level="Level {level}",
          **AUTHOR, log=RU["log"], energy="Energy")

# The evaluator keeps the oracle and edit outside the participant's project.
SCREEN = '''
import json
from pathlib import Path
from runpy import run_path
import tkinter as tk
from tkinter import ttk

root = Path(__file__).resolve().parent


def strings(code):
    file = root / ("harbor_" + code + ".arb")
    if file.exists():
        return {k: v for k, v in json.loads(file.read_bytes()).items() if not k.startswith("@")}
    return run_path(str(file.with_suffix(".py")))["UI_TEXT"]


class Harbor:
    def __init__(self, window, level):
        self.level = level
        self.source = strings("ru")
        self.host = strings("en")
        self.labels = {}
        for key in self.source:
            self.labels[key] = ttk.Label(window, padding=5)
            self.labels[key].pack()
        self.buttons = {}
        for code in ["ru", "en"]:
            button = ttk.Button(window, text=code.upper(), command=lambda lang=code: self.select(lang))
            button.pack()
            self.buttons[code] = button
        self.select("ru")

    def select(self, code):
        for key, text in self.source.items():
            value = self.host.get(key, text) if code == "en" else text
            self.labels[key].configure(text=value.replace("{level}", str(self.level)))


if __name__ == "__main__":
    window = tk.Tk()
    Harbor(window, 7)
    window.mainloop()
'''

PROBE = '''
import json, runpy, tkinter as tk
root = tk.Tk()
game = runpy.run_path("harbor.py")["Harbor"](root, 13)
for locale in ("ru", "en", "ru"):
    game.buttons[locale].invoke()
    root.update()
    print(json.dumps({k: w["text"] for k, w in game.labels.items() if w.winfo_ismapped()}))
root.destroy()
'''


def inputs(mode, edited=False):
    ru = dict(RU, freshWater="Грот") if edited else RU
    if mode == "arb":
        ru = dict(ru, **{"@level": {"placeholders": {"level": {"type": "int"}}},
                         "@cabinKey": {"description": "Открывает дверь каюты."},
                         "@freshWater": {"description": "Источник питьевой воды."}})
    return ru


def prepare(folder, mode):
    folder.mkdir()
    (folder / "harbor.py").write_text(SCREEN.lstrip(), encoding="utf-8")
    for code, entries in (("ru", inputs(mode)), ("en", AUTHOR)):
        resource(folder, mode, code, entries, stem="harbor")


def check(folder, mode, edited):
    # Run reviewed code only, inside the same disposable environment as the participant.
    result = subprocess.run([sys.executable, "-I", "-B", "-c", PROBE], cwd=folder,
                            check=True, capture_output=True, timeout=15)
    first, actual, last = map(json.loads, result.stdout.splitlines())
    expected = dict(EN, freshWater="Grotto") if edited else EN
    def rendered(rows):
        return {k: v.replace("{level}", "13") for k, v in rows.items()}

    ru = dict(RU, freshWater="Грот") if edited else RU
    misses = [k for k, v in rendered(expected).items() if actual.get(k) != v]
    with tempfile.TemporaryDirectory() as scratch:
        clean = Path(scratch) / "original"
        prepare(clean, mode)
        if edited:
            edit(clean, mode)
        intact = all(p.read_bytes() == (folder / p.name).read_bytes()
                     for p in clean.glob("harbor_*"))
    return dict(matches=len(expected) - len(misses), total=len(expected), missed=misses,
                returned=first == last == rendered(ru), resourcesUnchanged=intact,
                visible=actual)


def edit(folder, mode):
    path = folder / f"harbor_ru.{mode}"
    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected original resource")
    with tempfile.TemporaryDirectory() as scratch:
        def data(edited):
            return resource(Path(scratch), mode, "ru", inputs(mode, edited)).read_bytes()
        if path.read_bytes() != data(False):
            raise ValueError("Original resource differs. Do not overwrite it.")
        project.save_result(path, data(True))


def pilot(mode):
    """Negative control, reference integration, stale translation and one reviewed correction."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "Harbor"
        prepare(folder, mode)
        source, author = (folder / f"harbor_{code}.{mode}" for code in ("ru", "en"))
        baseline = check(folder, mode, False)
        shutil.copyfile(SDK / "python/wordbricks_game.py", folder / "wordbricks_game.py")
        shutil.copyfile(project.CATALOG / "en.json", folder / "en.json")
        project.connect(folder, "ru", ["en"])

        def apply(values):
            info = project.review(folder, source, authored=[author])
            changes = [dict(locale="en", id=r["id"], original=r["original"], value=values[r["id"]])
                       for r in info["rows"] if r["id"] in values and "stale" not in r["issues"]]
            project.apply_changes(folder, source, dict(revision=info["revision"], changes=changes),
                                  authored=[author])

        apply({"cabinKey": "Key", "freshWater": "Spring"})
        code = SCREEN.replace('self.source = strings("ru")',
            'self.source = strings("ru")\n        Languages = run_path(str(root / "wordbricks_game.py"))["Languages"]'
            '\n        self.ui = Languages(root / "wordbricks.json", root / "cache")')
        code = code.replace('for key, text in self.source.items():',
            'self.ui.select(code, lambda name: (root / name).read_bytes())\n        for key, text in self.source.items():')
        code = code.replace('self.host.get(key, text)', 'self.host.get(key, self.ui.get(key, text))')
        (folder / "harbor.py").write_text(code, encoding="utf-8")
        connected = check(folder, mode, False)
        edit(folder, mode)
        stale = check(folder, mode, True)
        apply({"freshWater": "Grotto"})
        fixed = check(folder, mode, True)
        print(json.dumps(dict(mode=mode, baseline=baseline, connected=connected,
                              afterEdit=stale, corrected=fixed), ensure_ascii=False))
        if (baseline["matches"] != 2 or stale["missed"] != ["freshWater"]
                or stale["visible"]["freshWater"] != "Грот"
                or any(s["missed"] or not s["returned"] or not s["resourcesUnchanged"]
                       for s in (connected, fixed))):
            raise SystemExit("Benchmark self-check failed")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=["prepare", "check", "edit", "recheck", "pilot"])
    cli.add_argument("mode", choices=["arb", "py"])
    cli.add_argument("folder", type=Path, nargs="?")
    args = cli.parse_args()
    if args.action == "pilot":
        pilot(args.mode)
    elif not args.folder:
        cli.error("Provide a dedicated benchmark folder")
    elif args.action == "prepare":
        prepare(args.folder, args.mode)
    elif args.action == "edit":
        edit(args.folder, args.mode)
    else:
        outcome = check(args.folder, args.mode, args.action == "recheck")
        print(json.dumps(outcome, ensure_ascii=False))
        if outcome["missed"] or not outcome["resourcesUnchanged"] or not outcome["returned"]:
            raise SystemExit(1)
