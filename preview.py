"""Fetch only the selected public demo pack. Never send a project's ARB."""
import json
import queue
import re
import threading
from pathlib import Path
from wordbricks import LANG, validate_message, sha, encode, CACHE, download, save_result

BASE = ("https://raw.githubusercontent.com/MOMOH-vet/wordbricks-dictionary/"
        "d5507d536be5045fff012e6815dd3c878220b64b/examples/packs/")


def selected(locale, fetch=download, cache=CACHE / "preview", *, source=Path("examples/ru.arb"), folder=None):
    original = json.loads(source.read_bytes())
    labels = {k: v for k, v in original.items() if not k.startswith("@")}
    if locale == original["@@locale"]:
        return labels, "Исходный текст"
    manifest = json.loads(((folder or Path("examples/packs")) / "manifest.json").read_bytes())
    if manifest["revision"] != sha(encode(original)):
        raise ValueError("Source changed")
    digest = {row["locale"]: row["sha256"] for row in manifest["languages"]}[locale]
    if not re.fullmatch("[a-f0-9]{64}", digest) or not LANG.fullmatch(locale):
        raise ValueError("Invalid digest")
    path = cache / (digest + ".json")
    data = (folder / (locale + ".json")).read_bytes() if folder else (path.read_bytes() if path.exists() else b"")
    if folder and sha(data) != digest:
        raise ValueError("Wrong local checksum")
    info = "Локально" if folder else "Из кеша"
    if sha(data) != digest:
        data = fetch(BASE + locale + ".json", 4194304)
        info = "Загружено с GitHub"
        if sha(data) != digest:
            raise ValueError("Wrong checksum")
        save_result(path, data)
    pack = json.loads(data)
    if pack["locale"] != locale or pack["revision"] != manifest["revision"]:
        raise ValueError("Wrong revision")
    for row in pack["items"]:
        validate_message(labels[row["id"]], row["value"])
        labels[row["id"]] = row["value"]
    return labels, f"{info} · {locale}.json · {len(data)} Б"


def open_window(root, source=Path("examples/ru.arb"), folder=None, *, ui):
    original = json.loads(source.read_bytes())
    manifest = json.loads(((folder or Path("examples/packs")) / "manifest.json").read_bytes())
    if sha(encode(original)) != manifest["revision"]:
        raise ValueError("Source changed")
    base = original["@@locale"]
    import tkinter as tk
    from tkinter import ttk
    from desktop_style import PAGE, PAPER, INK, MUTED, CLOUD
    p = ui.px
    window = tk.Toplevel(root, bg=PAGE)
    title = "Мои пакеты" if folder else "Демо с GitHub"
    window.title("WordBricks · " + title)
    outer = tk.Frame(window, bg=PAGE, padx=p(18), pady=p(12))
    outer.pack(fill="both", expand=True)
    ui.label(outer, title, 18, CLOUD, True).pack(anchor="w", pady=(0, p(12)))
    frame = ui.card(outer, gap=0)
    lang = tk.StringVar(window, value=base.upper())
    status = tk.StringVar(window)
    bar = tk.Frame(frame, bg=PAPER)
    bar.pack(fill="x")
    ui.label(bar, "Язык игры", 18, INK, True).pack(side="left")
    codes = [base] + [row["locale"] for row in manifest["languages"]]
    picker = ttk.Combobox(bar, width=10, state="readonly", textvariable=lang,
                          font=ui.font(14), style="W.TCombobox", values=[code.upper() for code in codes])
    picker.current(0)
    picker.pack(side="right")
    text = tk.Text(frame, wrap="word", width=42, height=17, padx=p(14), pady=p(10),
                   bg=CLOUD, fg=INK, bd=0, highlightthickness=0, spacing3=p(8), font=ui.font(15))
    text.pack(fill="both", expand=True, pady=(p(12), 0))
    ui.label(frame, textvariable=status, size=13, color=MUTED).pack(anchor="w", pady=(p(12), 0))
    jobs = queue.SimpleQueue()

    def poll():
        try:
            rows, note = jobs.get_nowait()
        except queue.Empty:
            window.after(60, poll)
            return
        text.configure(state="normal")
        text.delete("1.0", "end")
        text.insert("end", "\n".join(rows.values()))
        text.configure(state="disabled")
        status.set(note)
        picker.configure(state="readonly")

    def choose(event=None):
        code = codes[picker.current()]
        status.set("Загрузка…")
        picker.configure(state="disabled")

        def run():
            try:
                jobs.put(selected(code, source=source, folder=folder))
            except Exception:
                jobs.put(({k: v for k, v in original.items() if not k.startswith("@")},
                          "Пакет недоступен · показан исходный текст"))
        threading.Thread(target=run, daemon=True).start()
        poll()

    picker.bind("<<ComboboxSelected>>", choose)
    choose()
    window.update_idletasks()
    window.minsize(window.winfo_reqwidth(), window.winfo_reqheight())
    return window
