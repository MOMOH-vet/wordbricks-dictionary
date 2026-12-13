"""Fetch only the selected public demo pack. Never send a project's ARB."""
import json
import queue
import re
import threading
from pathlib import Path
from wordbricks import LANG, validate_message, sha, encode, CACHE, download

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
        cache.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    pack = json.loads(data)
    if pack["locale"] != locale or pack["revision"] != manifest["revision"]:
        raise ValueError("Wrong revision")
    for row in pack["items"]:
        validate_message(labels[row["id"]], row["value"])
        labels[row["id"]] = row["value"]
    return labels, f"{info} · {locale}.json · {len(data)} Б"


def open_window(root, source=Path("examples/ru.arb"), folder=None):
    original = json.loads(source.read_bytes())
    manifest = json.loads(((folder or Path("examples/packs")) / "manifest.json").read_bytes())
    if sha(encode(original)) != manifest["revision"]:
        raise ValueError("Source changed")
    base = original["@@locale"]
    import tkinter as tk
    from tkinter import ttk
    window = tk.Toplevel(root)
    window.title("WordBricks · Демо языковых пакетов")
    frame = ttk.Frame(window, padding=22)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame,text="Настройки игры  /  Предпросмотр",font=("Segoe UI",14,"bold")).pack(anchor="w")
    ttk.Label(frame,text="Только локальные файлы" if folder else "При первом выборе загружается один файл с GitHub.\nТолько демо. Действия аккаунта недоступны.").pack(anchor="w",pady=8)
    bar = ttk.Frame(frame)
    bar.pack(fill="x")

    status = tk.StringVar()
    text = tk.Text(frame, wrap="word", width=48, height=15)
    text.pack(fill="both", expand=True, pady=12)
    ttk.Label(frame, textvariable=status).pack(anchor="w")
    jobs = queue.Queue()
    controls = []

    def poll():
        try:
            rows, note = jobs.get_nowait()
        except queue.Empty:
            window.after(60,poll)
            return
        text.configure(state="normal")
        text.delete("1.0","end")
        text.insert("end","\n\n".join(rows.values()))
        text.configure(state="disabled")
        status.set(note)
        for button in controls:
            button.configure(state="normal")

    def choose(lang):
        status.set("…")
        for button in controls:
            button.configure(state="disabled")
        def run():
            try:
                jobs.put(selected(lang, source=source, folder=folder))
            except Exception:
                jobs.put(({k:v for k,v in original.items() if not k.startswith("@")}, "Пакет недоступен · показан исходный текст"))
        threading.Thread(target=run, daemon=True).start()
        poll()

    for code in [base] + [item["locale"] for item in manifest["languages"]]:
        b = ttk.Button(bar,text=code.upper(),command=lambda lang=code:choose(lang))
        b.pack(side="left",padx=2)
        controls.append(b)
    choose(base)
