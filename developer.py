"""Local Windows pilot. No daemon, admin access or background participation."""
import json
import preview
import secrets
import threading
import queue
import time
import webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog
from wordbricks import Dictionary, CACHE, build, encode, VERSION, sha, audit
from contribute import issue_url


def process(source, opt_in, block):
    memory = json.loads(Path("examples/memory.json").read_bytes())
    missing = build(json.loads(source.read_bytes()), memory, CACHE / "packs")
    summary = "Пакеты готовы в .work/packs · en, fr, uz\n" + "Без перевода: " + str(missing)
    if not opt_in:
        return summary + "\nСловарь не загружался. Участие выключено.", None
    start = time.monotonic()
    book = Dictionary()
    ready = time.monotonic()
    result = audit(book, block)
    duration = time.monotonic() - ready
    digest = sha(encode(result))
    (CACHE / f"block-{block}.json").write_bytes(encode(result))
    receipt = {"version": VERSION, "block": block, "sha256": digest}
    summary += (f"\nБлок {block} · проверено пар {result['checked']} · без обратной пары "
                f"{len(result['missingReverse'])}\nЗагрузка {ready-start:.3f} с · проверка {duration:.3f} с"
                "\nДанные для добровольного публичного отчёта на GitHub\n" + encode(receipt).decode())
    return summary, receipt


def main(on_ready=None):
    root = tk.Tk()
    root.title("WordBricks   /   Game tools   ·   0.1")
    root.geometry("760x560")
    root.minsize(680, 525)
    page = ttk.Frame(root, padding=24)
    page.pack(fill="both", expand=True)
    ttk.Label(page, text="Языки игры", font=("Segoe UI", 19, "bold")).pack(anchor="w")
    ttk.Label(page, text="Демо настроек · русский ARB → пакеты EN / FR / UZ из локальной памяти переводов").pack(anchor="w")
    src = tk.StringVar(value="examples/ru.arb")
    row = ttk.Frame(page)
    row.pack(fill="x", pady=12)
    ttk.Label(row, textvariable=src, wraplength=480).pack(side="left")
    def choose():
        path = filedialog.askopenfilename(filetypes=[("ARB","*.arb")])
        if path:
            src.set(path)
    pick = ttk.Button(row, text="Выбрать ARB", command=choose)
    pick.pack(side="right")
    enabled = tk.BooleanVar(value=False)
    block = tk.IntVar(value=secrets.randbelow(32))
    line = ttk.Frame(page)
    line.pack(fill="x")
    consent = ttk.Checkbutton(line, text="Помочь словарю · проверить один блок", variable=enabled)
    consent.pack(side="left")
    choice = ttk.Spinbox(line, from_=0, to=31, width=5, textvariable=block)
    choice.pack(side="right")
    ttk.Label(page, text="Блок 0–31. Один запуск на CPU. Первый раз загружается 4,1 МБ с wordbricks.vet-ka.uz.\n"
              "Файлы игры остаются здесь. Отправка результата только вручную через GitHub.",
              wraplength=665).pack(anchor="w", pady=8)
    log = tk.Text(page, height=9, wrap="word", padx=12, pady=10, bg="#122233", fg="#ebf7ff")
    log.pack(fill="both", expand=True, pady=8)
    buttons = ttk.Frame(page)
    buttons.pack(fill="x")
    replies = queue.Queue()
    def poll():
        try:
            text, result = replies.get_nowait()
        except queue.Empty:
            root.after(100, poll)
            return
        log.delete("1.0","end")
        log.insert("end", text)
        for widget in (run, consent, choice, pick):
            widget.configure(state="normal")
        if result:
            send.configure(state="normal", command=lambda: webbrowser.open(issue_url(result)))
    def start():
        send.configure(state="disabled")
        log.delete("1.0","end")
        try:
            number = block.get() if enabled.get() else 0
            if not 0 <= number < 32:
                raise ValueError()
        except (ValueError, tk.TclError):
            log.insert("end","Выбери блок от 0 до 31.")
            return
        args = (Path(src.get()), enabled.get(), number)
        for widget in (run, consent, choice, pick):
            widget.configure(state="disabled")
        log.insert("end","Выполняется… Закрытие окна остановит работу.")
        def worker():
            try:
                replies.put(process(*args))
            except Exception as exc:
                replies.put((str(exc), None))
        threading.Thread(target=worker, daemon=True).start()
        poll()
    run = ttk.Button(buttons, text="Собрать пакеты", command=start)
    run.pack(side="left")
    ttk.Button(buttons, text="Демо языков", command=lambda: preview.open_window(root)).pack(side="left",padx=6)
    send = ttk.Button(buttons, text="Открыть черновик отчёта на GitHub", state="disabled")
    send.pack(side="right")
    if on_ready:
        root.after(20, on_ready, root, enabled, block, run, send, log)
    root.mainloop()


if __name__ == "__main__":
    main()
