"""Fetch only the selected public demo pack. Never send a project's ARB."""
import json
import queue
import re
import threading
from pathlib import Path
from wordbricks import sha, encode, CACHE, download

BASE = ("https://raw.githubusercontent.com/MOMOH-vet/wordbricks-dictionary/"
        "d5507d536be5045fff012e6815dd3c878220b64b/examples/packs/")


def selected(locale, fetch=download, cache=CACHE / "preview"):
    original = json.loads(Path("examples/ru.arb").read_bytes())
    labels = {k: v for k, v in original.items() if not k.startswith("@")}
    if locale == "ru":
        return labels, "Встроенный русский"
    manifest = json.loads(Path("examples/packs/manifest.json").read_bytes())
    if manifest["revision"] != sha(encode(original)):
        raise ValueError("Source changed")
    digest = {row["locale"]: row["sha256"] for row in manifest["languages"]}[locale]
    if not re.fullmatch("[a-f0-9]{64}", digest) or locale not in ("en","fr","uz"):
        raise ValueError("Invalid digest")
    path = cache / (digest + ".json")
    data = path.read_bytes() if path.exists() else b""
    info = "Из кеша"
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
    labels.update({row["id"]:row["value"] for row in pack["items"]})
    return labels, f"{info} · {locale}.json · {len(data)} Б"


def open_window(root):
    import tkinter as tk
    from tkinter import ttk
    window = tk.Toplevel(root)
    window.title("WordBricks · Демо языковых пакетов")
    frame = ttk.Frame(window, padding=22)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame,text="Настройки игры  /  Предпросмотр",font=("Segoe UI",14,"bold")).pack(anchor="w")
    ttk.Label(frame,text="При первом выборе загружается один файл с GitHub.\nТолько демо. Действия аккаунта недоступны.").pack(anchor="w",pady=8)
    bar = ttk.Frame(frame)
    bar.pack(fill="x")
    text = tk.StringVar()
    status = tk.StringVar()
    ttk.Label(frame, textvariable=text, font=("Segoe UI",12), width=42).pack(anchor="w",pady=14)
    ttk.Label(frame, textvariable=status).pack(anchor="w")
    jobs = queue.Queue()
    controls = []

    def poll():
        try:
            rows, note = jobs.get_nowait()
        except queue.Empty:
            window.after(60,poll)
            return
        text.set("\n\n".join(rows[k] for k in ("accountSettings","notifications",
                 "switchProfile","deleteAccount","privacy","adSettings","deletionPolicy")))
        status.set(note)
        for button in controls:
            button.configure(state="normal")

    def choose(lang):
        status.set("…")
        for button in controls:
            button.configure(state="disabled")
        def run():
            try:
                jobs.put(selected(lang))
            except Exception:
                jobs.put((selected("ru")[0],"Пакет недоступен · показан русский"))
        threading.Thread(target=run, daemon=True).start()
        poll()

    for code in ("ru","en","fr","uz"):
        b = ttk.Button(bar,text=code.upper(),command=lambda lang=code:choose(lang))
        b.pack(side="left",padx=2)
        controls.append(b)
    choose("ru")
