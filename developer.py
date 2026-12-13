"""Desktop localization and an optional, bounded dictionary check."""
import json
from pathlib import Path
import queue
import signal
import sys
import threading
import tkinter as tk
from tkinter import filedialog, ttk
import webbrowser

from contribute import issue_url
from desktop_style import Theme, PAGE, PAPER, PRIMARY, MUTED, RED, CLOUD, INK
from diagnostics import SDK, draft, record
import preview
from wordbricks import Dictionary, CACHE, VERSION, audit, audit_summary, build, encode, save_result


def build_packs(source, memory):
    original = json.loads(source.read_bytes())
    missing = build(original, json.loads(memory.read_bytes()), CACHE / "packs")
    count = sum(not k.startswith("@") for k in original)
    return {lang: (count-len(keys), count) for lang, keys in missing.items()}


def load_book():
    book = Dictionary()
    book.prepare()
    return book


def background(root, task, callback):
    # Only the Tk thread touches widgets. Stop polling as soon as the task settles.
    result = queue.SimpleQueue()

    def worker():
        try:
            result.put((task(), None))
        except Exception as exc:
            result.put((None, exc))

    def poll():
        try:
            value, error = result.get_nowait()
        except queue.Empty:
            root.after(60, poll)
            return
        callback(value, error)

    threading.Thread(target=worker, daemon=True).start()
    root.after(60, poll)


class Desktop:
    def __init__(self, root):
        self.root = root
        root.withdraw()
        root.title("WordBricks SDK")
        root.configure(bg=PAGE)
        ui = self.ui = Theme(root)
        p = ui.px
        self.pack_error = self.audit_error = self.book = self.timer = None
        self.building = False
        self.state = "off"
        self.results = []
        self.source = tk.StringVar(root, "examples/ru.arb")
        self.memory = tk.StringVar(root, "examples/memory.json")
        self.tray = False
        self.menu = tk.Menu(root, tearoff=False)
        self.install_tray()

        page = tk.Frame(root, bg=PAGE, padx=p(22), pady=p(14))
        page.pack(fill="both", expand=True)
        header = tk.Frame(page, bg=PAGE)
        header.pack(fill="x", pady=(p(3), p(17)))
        ui.label(header, image=ui.logo).pack(side="left")
        ui.label(header, "WordBricks", 22, PAPER, True).pack(side="left", padx=(p(12), p(8)))
        ui.label(header, "SDK", 16, CLOUD).pack(side="left")
        ui.button(header, "Демо с GitHub", lambda: self.preview(False), "Quiet").pack(side="right")

        card = ui.card(page)
        ui.label(card, "Локализация игры", 22, INK, True).pack(anchor="w", pady=(0, p(17)))
        files = tk.Frame(card, bg=PAPER)
        files.pack(fill="x")
        files.columnconfigure((0, 1), weight=1, uniform="file")
        self.pickers = []
        for column, (title, variable, ext) in enumerate((
                ("Тексты игры", self.source, "arb"), ("Память переводов", self.memory, "json"))):
            cell = tk.Frame(files, bg=PAPER)
            cell.grid(row=0, column=column, sticky="ew", padx=(p(7*column), p(7*(1-column))))
            ui.label(cell, title, 13, MUTED, True).pack(anchor="w", pady=(0, p(6)))
            button = ui.button(cell, "", lambda v=variable, e=ext: self.choose(v, e))
            button.pack(fill="x")
            self.pickers.append(button)
        actions = tk.Frame(card, bg=PAPER)
        actions.pack(fill="x", pady=(p(18), 0))
        self.run = ui.button(actions, "Собрать пакеты", self.start_build, "Action")
        self.run.pack(side="left")
        self.local = ui.button(actions, "Мои пакеты", lambda: self.preview(True))
        self.local.pack(side="left", padx=p(10))
        self.build_details = ui.button(actions, "Подробнее", self.show_build)
        self.note = ui.label(actions, size=13, color=MUTED)
        self.note.pack(side="left")
        self.reset_files()

        help_card = ui.card(page, 6)
        title = tk.Frame(help_card, bg=PAPER)
        title.pack(fill="x")
        ui.label(title, "Помочь словарю", 19, INK, True).pack(side="left")
        self.toggle = ui.button(title, "Включить", self.toggle_job, "Soft")
        self.toggle.pack(side="right")
        self.pause = ui.button(title, "Пауза", self.pause_job)
        controls = tk.Frame(help_card, bg=PAPER)
        controls.pack(fill="x", pady=(p(12), 0))
        self.choice = ttk.Combobox(controls, width=14, font=ui.font(13), state="readonly", style="W.TCombobox",
                                   values=["Все 32 блока"] + [f"Блок {i}" for i in range(32)])
        self.choice.current(0)
        self.choice.pack(side="left")
        self.choice.bind("<<ComboboxSelected>>", self.selection)
        self.report = ui.button(controls, "Отчёт", self.show_report)
        self.report.pack(side="right")
        self.status = ui.label(controls, size=13, color=MUTED)
        self.status.pack(side="left", padx=p(12))
        self.progress = tk.Canvas(help_card, bg="#e7eff7", height=p(6), bd=0, highlightthickness=0)
        self.progress.bind("<Configure>", self.draw_progress)
        self.progress.pack(fill="x", pady=(p(13), 0))
        footer = tk.Frame(page, bg=PAGE)
        footer.pack(side="bottom", fill="x")
        self.quit_button = ui.button(footer, "Выйти", self.quit, "Quiet")
        self.quit_button.pack(side="right")
        self.hide_button = ui.button(footer, "Скрыть", self.close, "Quiet")
        ui.label(footer, SDK.split("-")[0], 12, "#c7d6ed").pack(side="left", padx=p(4))
        if self.tray:
            self.hide_button.pack(side="right")
        self.render()
        root.protocol("WM_DELETE_WINDOW", self.close)
        if sys.platform == "darwin":
            root.createcommand("tk::mac::Quit", self.quit)
            root.createcommand("tk::mac::ReopenApplication", self.show)
            root.bind("<Command-w>", lambda event: self.close() if event.widget.winfo_toplevel() == root else None)
        if sys.platform == "win32":
            root.iconphoto(True, ui.icon)
        root.update_idletasks()
        w, h = max(root.winfo_reqwidth(), p(676)), root.winfo_reqheight()
        root.minsize(w, h)
        root.geometry(f"{w}x{h}")
        root.resizable(True, False)
        root.deiconify()

    def choose(self, variable, ext):
        path = filedialog.askopenfilename(parent=self.root, filetypes=[(ext.upper(), "*."+ext)])
        if path:
            variable.set(path)
            self.reset_files()

    def reset_files(self):
        for button, var in zip(self.pickers, (self.source, self.memory)):
            name = Path(var.get()).name
            if len(name) > 23:
                name = name[:12] + "…" + name[-9:]
            button.configure(text=name + "    ·    Выбрать")
        self.build_details.pack_forget()
        self.local.state(["disabled"])
        self.note.configure(text="", fg=MUTED)

    def preview(self, local):
        try:
            if local:
                preview.open_window(self.root, Path(self.source.get()), CACHE / "packs", ui=self.ui)
            else:
                preview.open_window(self.root, ui=self.ui)
        except Exception as exc:
            self.build_failed(exc, "preview")

    def start_build(self):
        if self.building:
            return
        self.building = True
        self.reset_files()
        self.note.configure(text="Собираем пакеты…")
        for button in [self.run, *self.pickers]:
            button.state(["disabled"])
        paths = Path(self.source.get()), Path(self.memory.get())
        background(self.root, lambda: build_packs(*paths), self.built)

    def built(self, value, error):
        self.building = False
        for button in [self.run, *self.pickers]:
            button.state(["!disabled"])
        if error:
            self.build_failed(error, "build")
            return
        self.pack_error = None
        self.local.state(["!disabled"])
        self.build_details.pack(side="right")
        self.pack_text = "\n".join(f"{k.upper()}   ·   {done} из {total} строк" for k, (done, total) in value.items())
        missing = sum(total - done for done, total in value.values())
        caption = f"Без перевода · {missing}" if missing else "Готово"
        self.note.configure(text=caption, fg=PRIMARY)

    def build_failed(self, error, stage):
        self.pack_error = record(stage, error)
        self.pack_text = str(error)
        self.note.configure(text="Ошибка", fg=RED)
        self.build_details.pack(side="right")

    def show_build(self):
        self.details("Сборка пакетов", self.pack_text + "\n\nПапка результата\n.work/packs", self.pack_error)

    def selection(self, event=None):
        if self.state in ("off", "done", "error"):
            self.state, self.results, self.audit_error = "off", [], None
            self.render()

    def toggle_job(self):
        if self.state == "stopping":
            return
        if self.state in ("running", "paused"):
            if self.timer:
                self.root.after_cancel(self.timer)
                self.timer = None
            self.state = "stopping" if self.book is None else "off"
            self.results, self.book = [], None
            self.render()
            return
        part = self.choice.current() - 1
        self.blocks = list(range(32)) if part == -1 else [part]
        self.results, self.audit_error, self.state = [], None, "running"
        self.render()
        background(self.root, load_book, self.loaded)

    def loaded(self, book, error):
        if self.state == "stopping":
            self.state = "off"
        elif error:
            self.failed(error)
        else:
            self.book = book
            if self.state == "running":
                self.step()
                return
        self.render()

    def failed(self, error):
        self.audit_error = record("contribute", error)
        self.state, self.book = "error", None

    def pause_job(self):
        if self.state == "running":
            self.state = "paused"
            if self.timer:
                self.root.after_cancel(self.timer)
                self.timer = None
        elif self.state == "paused":
            self.state = "running"
            if self.book is not None:
                self.step()
                return
        self.render()

    def step(self):
        self.timer = None
        if self.state != "running":
            return
        try:
            part = self.blocks[len(self.results)]
            self.results.append(audit(self.book, part))
            if len(self.results) == len(self.blocks):
                if len(self.blocks) == 1:
                    save_result(CACHE / f"block-{part}.json", encode(self.results[0]))
                else:
                    save_result(CACHE / "audit.json", encode(audit_summary(self.results)))
                self.state, self.book = "done", None
            else:
                # Give the foreground application time between bounded CPU jobs.
                self.timer = self.root.after(250, self.step)
        except Exception as exc:
            self.failed(exc)
        self.render()

    def render(self):
        active = self.state in ("running", "paused")
        stopping = self.state == "stopping"
        self.choice.configure(state="disabled" if active or stopping else "readonly")
        self.toggle.configure(text="Выключить" if active else "Включить", state="disabled" if stopping else "normal")
        if active:
            self.pause.configure(text="Продолжить" if self.state == "paused" else "Пауза")
            self.pause.pack(side="right", padx=self.ui.px(8))
        else:
            self.pause.pack_forget()
        self.report.configure(state="normal" if self.state in ("done", "error") else "disabled")
        total = 32 if self.choice.current() == 0 else 1
        progress = f"{len(self.results)} из {total}"
        off = "Выключено" if (CACHE / f"{VERSION}.zip").is_file() else "Выключено  ·  4,1 МБ"
        caption = {"off": off, "running": "Загрузка…" if self.book is None else "Проверено " + progress,
                   "paused": "Пауза  ·  " + progress, "stopping": "Завершаем загрузку…",
                   "done": "Готово  ·  " + progress, "error": "Не удалось проверить"}[self.state]
        self.draw_progress()
        self.status.configure(text=caption, fg=RED if self.state == "error" else PRIMARY if active else MUTED)
        if self.tray:
            try:
                self.root.tk.call("tk", "systray", "configure", "-text", "WordBricks · " + caption)
            except tk.TclError:
                self.remove_tray()
                self.hide_button.pack_forget()
                self.show()

    def draw_progress(self, event=None):
        self.progress.delete("all")
        if self.results:
            w = self.progress.winfo_width() * len(self.results) / len(self.blocks)
            self.progress.create_rectangle(0, 0, w, self.progress.winfo_height(), fill="#60c4b6", outline="")

    def show_report(self):
        if self.audit_error:
            self.details("Проверка словаря", "Проверьте подключение и доступ к папке .work.", self.audit_error)
            return
        summary = audit_summary(self.results)
        self.details("Проверка словаря",
                     f"Проверено пар    {summary['checked']}\nБез обратной пары    {summary['missing']}\n"
                     "Обратный перевод нужен не всегда.\n\nВыберите блок для черновика на GitHub.",
                     blocks=summary["blocks"])

    def details(self, title, content, error=None, blocks=None):
        ui = self.ui
        win = tk.Toplevel(self.root, bg=PAGE)
        win.title("WordBricks · " + title)
        frame = tk.Frame(win, bg=PAPER, padx=ui.px(22), pady=ui.px(20))
        frame.pack(fill="both", expand=True)
        ui.label(frame, title, 19, bold=True).pack(anchor="w", pady=(0, ui.px(12)))
        text = tk.Text(frame, width=48, height=min(12, 3 + content.count("\n")), font=ui.font(14),
                       wrap="word", fg=INK, bg=PAPER, relief="flat", highlightthickness=0)
        text.pack(fill="both", expand=True)
        text.insert("1.0", content)
        text.configure(state="disabled")
        if error or blocks:
            receipt = ui.label(frame, size=13, color=MUTED, justify="left", wraplength=ui.px(380))
            button = ui.button(frame, "Открыть черновик GitHub", None, "Soft")

            def update(event=None):
                if error:
                    data, url = error, draft(error)
                else:
                    item = blocks[picker.current()]
                    data = {"version": VERSION, "block": item["block"], "sha256": item["sha256"]}
                    url = issue_url(data)
                receipt.configure(text="Данные для GitHub\n" + encode(data).decode())
                button.configure(command=lambda: webbrowser.open(url))

            if blocks:
                picker = ttk.Combobox(frame, state="readonly", values=[f"Блок {b['block']}" for b in blocks])
                picker.current(0)
                picker.bind("<<ComboboxSelected>>", update)
                picker.pack(anchor="w")
            receipt.pack(anchor="w", pady=ui.px(12))
            button.pack(anchor="w")
            update()

    def install_tray(self):
        root = self.root
        if root.tk.call("tk", "windowingsystem") not in ("win32", "aqua"):
            return
        try:
            root.tk.call("tk", "systray", "create", "-image", self.ui.small, "-text", "WordBricks",
                         "-button1", root.register(self.show), "-button3", root.register(self.popup))
            self.tray = bool(root.tk.getboolean(root.tk.call("tk", "systray", "exists")))
        except tk.TclError:
            self.tray = False

    def remove_tray(self):
        if self.tray:
            self.tray = False
            try:
                self.root.tk.call("tk", "systray", "destroy")
            except tk.TclError:
                pass

    def popup(self):
        menu = self.menu
        menu.delete(0, "end")
        menu.add_command(label="Открыть WordBricks", command=self.show)
        menu.add_separator()
        menu.add_command(label=self.status.cget("text"), state="disabled")
        if self.state in ("paused", "running"):
            menu.add_command(label=self.pause.cget("text"), command=self.pause_job)
            menu.add_command(label="Выключить проверку", command=self.toggle_job)
        elif self.state != "stopping":
            menu.add_command(label="Проверить словарь (4,1 МБ)", command=self.toggle_job)
        menu.add_separator()
        menu.add_command(label="Выйти", command=self.quit)
        try:
            menu.tk_popup(*self.root.winfo_pointerxy())
        finally:
            menu.grab_release()

    def show(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def close(self):
        if not self.tray:
            self.quit()
            return
        for child in self.root.winfo_children():
            if isinstance(child, tk.Toplevel):
                child.destroy()
        self.root.withdraw()

    def quit(self):
        self.root.quit()


def main(on_ready=None, *, root=None):
    app = Desktop(root if root is not None else tk.Tk())
    if on_ready:
        app.root.after(20, on_ready, app)
    # Aqua installs a native SIGTERM handler which can tear down Tk while
    # Python is outside the interpreter. Return through the normal event loop.
    if sys.platform == "darwin":
        previous = signal.signal(signal.SIGTERM, lambda *_: app.root.quit())
    try:
        app.root.mainloop()
    finally:
        if sys.platform == "darwin":
            signal.signal(signal.SIGTERM, previous)
        app.remove_tray()
        app.root.destroy()


if __name__ == "__main__":
    main()
