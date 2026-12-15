"""One screen from the generated demo. Only the standalone adapter is needed at runtime."""
import argparse
import json
from pathlib import Path
import re
from runpy import run_path
import tkinter as tk
from tkinter import ttk

ROOT = Path(__file__).resolve().parent


def strings(locale):
    arb = ROOT / f"game_{locale}.arb"
    if arb.is_file():
        return {k: v for k, v in json.loads(arb.read_bytes()).items() if not k.startswith("@")}
    return run_path(str(ROOT / f"game_{locale}.py"))["UI_TEXT"]


class Quest:
    def __init__(self, root, offline=False):
        Languages = run_path(str(ROOT / "wordbricks_game.py"))["Languages"]
        self.ui = Languages(ROOT / "wordbricks.json", ROOT / "cache")
        self.source, self.author = strings("ru"), strings("en")
        self.pref = ROOT / "locale.txt"
        self.offline = tk.BooleanVar(root, value=offline)
        self.count = 1
        root.title("WordBricks  /  " + ("ARB" if (ROOT / "game_ru.arb").exists() else "Python"))
        pane = ttk.Frame(root, padding=20)
        pane.grid()
        for column in (0, 1):
            pane.columnconfigure(column, weight=1, minsize=185)
        self.languages = {}
        for col, code in enumerate(self.ui.locales):
            button = ttk.Button(pane, text=code.upper(), command=lambda lang=code: self.select(lang))
            button.grid(row=0, column=col, sticky="ew")
            self.languages[code] = button
        self.labels = {}
        layout = [("player",), ("line",), ("inventory", "map"),
                  ("doorLock", "mapCastle"), ("keys",), ("play", "start")]
        if "hint" in self.source:
            layout.append(("hint",))
        for row, keys in enumerate(layout, 1):
            for col, key in enumerate(keys):
                if key in ("play", "start"):
                    widget = ttk.Button(pane, command=self.next_turn)
                else:
                    size = 21 if key in ("player", "doorLock", "mapCastle") else 14
                    widget = ttk.Label(pane, anchor="center", font=("TkDefaultFont", size))
                widget.grid(row=row, column=col, columnspan=2 // len(keys), sticky="ew",
                            pady=(16 if row in (1, 3, 5) else 2, 4))
                self.labels[key] = widget
        footer = len(layout) + 2
        ttk.Separator(pane).grid(row=footer - 1, columnspan=2, sticky="ew", pady=12)
        ttk.Checkbutton(pane, text="Без сети / Offline", variable=self.offline).grid(row=footer, column=0)
        self.status = ttk.Label(pane)
        self.status.grid(row=footer, column=1)
        self.select(self.pref.read_text(encoding="ascii") if self.pref.exists() else "ru")

    def select(self, code):
        def fetch(name):
            if self.offline.get():
                raise ConnectionError("offline")
            self.via = "EN · en.json"
            return (ROOT / name).read_bytes()  # Local stand-in for the public pack endpoint.

        self.via = "RU" if code == "ru" else "EN · cache"
        loaded = self.ui.select(code, fetch)
        self.locale = code if loaded else "ru"
        self.status.configure(text=self.via if loaded else "RU · нет пакета")
        if loaded:
            self.pref.write_text(code, encoding="ascii")
        self.refresh()

    def text(self, key):
        if self.locale == "en" and key in self.author:
            return self.author[key]
        return self.ui.get(key, self.source[key])

    def refresh(self):
        for key, label in self.labels.items():
            value = self.text(key)
            if key in ("player", "line"):
                value = value.replace("{name}", self.text("name_scout" if key == "player" else "nickname"))
            if key == "keys":
                # The host knows these two states. The SDK must leave the ICU template intact.
                forms = re.fullmatch(r"\{n, plural, one\{([^{}]+)\} other\{([^{}]+)\}\}", value)
                if forms:
                    value = forms[self.count]
            label.configure(text=value)

    def next_turn(self):
        self.count = 3 - self.count
        self.refresh()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    window = tk.Tk()
    Quest(window, args.offline)
    window.mainloop()
