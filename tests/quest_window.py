"""Opt-in desktop check. python -m unittest discover -s tests -p quest_window.py -v"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from examples.localize import create, resource
import project


# Each launch gets its own Tk event loop and Python interpreter with no SDK search path.
PROBE = """
import json, runpy, sys, tkinter as tk
window = tk.Tk()
game = runpy.run_path("quest.py")["Quest"](window, offline=True)
screens = []
def capture():
    window.update()
    assert all(w.winfo_ismapped() for w in game.labels.values())
    screens.append(dict(status=game.status["text"], raw=game.text("keys"),
                        **{k: w["text"] for k, w in game.labels.items()}))
capture()
if sys.argv[1] == "first":
    game.languages["en"].invoke()
    capture()
    game.offline.set(False)
    game.languages["en"].invoke()
    capture()
    game.labels["play"].invoke()
    capture()
    game.languages["ru"].invoke()
    capture()
    game.offline.set(True)
    game.languages["en"].invoke()
    capture()
window.destroy()
print(json.dumps(screens))
"""


def launch(folder, phase):
    result = subprocess.run([sys.executable, "-I", "-B", "-c", PROBE, phase], cwd=folder,
                            timeout=15, capture_output=True, check=True)
    return json.loads(result.stdout)


class QuestWindow(unittest.TestCase):
    def test_windows(self):
        for mode in ("arb", "py"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp) / "Демо"
                source, author = create(folder, mode)
                self.assertEqual(bool(list(folder.glob("*.arb"))), mode == "arb")
                original = {file: file.read_bytes() for file in (author, folder / "wordbricks.json")}
                ru, failed, en, turn, back, cached = launch(folder, "first")
                self.assertEqual(failed, dict(ru, status="RU · нет пакета"))
                self.assertEqual(ru["doorLock"], ru["mapCastle"])
                self.assertEqual(ru["player"], "Игрок Шнырь")
                self.assertEqual(ru["start"], "Начать")
                self.assertEqual(en, dict(status="EN · en.json", inventory="Inventory", map="Map",
                                          doorLock="Lock", mapCastle="Castle", play="Play", start="Set out",
                                          player="Player Shnyr", line="Привет, Брыкля", raw=ru["raw"], keys="Один ключ"))
                self.assertIn("plural", en["raw"])
                self.assertEqual(turn, dict(en, keys="Два ключа"))
                self.assertEqual(back, dict(ru, keys="Два ключа"))
                self.assertEqual(cached, dict(turn, status="EN · cache"))
                (folder / "en.json").unlink()
                self.assertEqual(launch(folder, "restart"), [dict(en, status="EN · cache")])
                raw = project.read_strings(source)[2]
                resource(folder, mode, "ru", dict(raw, mapCastle="Башня", hint="Продолжить"))
                self.assertEqual(launch(folder, "edited"),
                                 [dict(en, status="EN · cache", mapCastle="Башня", hint="Continue")])
                self.assertEqual(original, {file: file.read_bytes() for file in original})
                next((folder / "cache").iterdir()).write_bytes(b"corrupt")
                self.assertEqual(launch(folder, "bad-cache"),
                                 [dict(failed, mapCastle="Башня", hint="Продолжить")])
