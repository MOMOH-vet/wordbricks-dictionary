"""Connect one project. Independently watch for new public dictionary releases."""
import json
from pathlib import Path
import queue
import signal
import sys
import threading
import tkinter as tk
from tkinter import filedialog, ttk

from desktop_style import Theme, PAGE, PAPER, PRIMARY, MUTED, RED, CLOUD, INK
from diagnostics import SDK, record
import preview
import project
from wordbricks import BLOCKS, CACHE, next_audit, audit, audit_summary, encode, save_result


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

        self.book = self.timer = self.resume_state = None
        self.state, self.results, self.session = "off", [], 0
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

        card = ui.card(page)
        title = tk.Frame(card, bg=PAPER)
        title.pack(fill="x")
        ui.label(title, "Локализация игры", 20, INK, True).pack(side="left")
        self.change = ui.button(title, "Выбрать проект", self.choose, "Action")
        self.change.pack(side="right")
        actions = tk.Frame(card, bg=PAPER)
        actions.pack(fill="x", pady=(p(12), 0))
        self.settings = ui.button(actions, "Языки", self.configure)
        actions.configure(height=self.settings.winfo_reqheight())
        actions.pack_propagate(False)
        self.local = ui.button(actions, "Переводы", self.preview)
        self.note = ui.label(actions, size=14, color=MUTED)
        self.note.pack(side="left", fill="y")
        self.folder = self.source = self.config = None
        self.restore_project()

        help_card = ui.card(page, 6)
        title = tk.Frame(help_card, bg=PAPER)
        title.pack(fill="x")
        ui.label(title, "Помочь словарю", 20, INK, True).pack(side="left")
        self.toggle = ui.button(title, "Включить", self.toggle_job, "Soft")
        self.toggle.pack(side="right")
        self.pause = ui.button(title, "Пауза", self.pause_job)
        self.status = ui.label(help_card, size=14, color=MUTED)
        self.status.pack(anchor="w", pady=(p(12), 0))
        self.progress = tk.Canvas(help_card, bg="#e7eff7", height=p(6), bd=0, highlightthickness=0)
        self.progress.bind("<Configure>", self.draw_progress)
        self.progress.pack(fill="x", pady=(p(13), 0))
        footer = tk.Frame(page, bg=PAGE)
        footer.pack(side="bottom", fill="x")
        self.close_button = ui.button(footer, "Закрыть", self.close, "Quiet")
        self.close_button.pack(side="right")
        ui.label(footer, SDK.split("-")[0], 12, "#c7d6ed").pack(side="left", padx=p(4))
        self.render()
        root.protocol("WM_DELETE_WINDOW", self.close)
        if sys.platform == "darwin":
            root.createcommand("tk::mac::Quit", self.quit)
            root.createcommand("tk::mac::ReopenApplication", self.show)
            root.bind("<Command-w>", lambda event: self.close() if event.widget.winfo_toplevel() == root else None)
        if sys.platform == "win32":
            root.iconphoto(True, ui.icon)
        root.update_idletasks()
        w, h = max(root.winfo_reqwidth(), p(648)), root.winfo_reqheight()
        root.minsize(w, h)
        root.geometry(f"{w}x{h}")
        root.resizable(True, False)
        root.deiconify()

    def restore_project(self):
        self.note.configure(text="Проект не выбран")
        if not project.LINK.exists():
            return
        try:
            link = json.loads(project.LINK.read_bytes())
            config = json.loads(Path(link["target"]).read_bytes())
            if config != project.manifest(config["source"], [row["locale"] for row in config["languages"]]):
                raise ValueError("Catalog changed")
            self.display_project(Path(link["folder"]), Path(link["arb"]) if link["arb"] else None, config)
        except (OSError, ValueError, KeyError, TypeError):
            self.note.configure(text="Подключите проект заново", fg=RED)

    def display_project(self, folder, source, config):
        self.folder, self.source, self.config = folder, source, config
        name = folder.name
        if len(name) > 20:
            name = name[:17] + "…"
        codes = [config["source"]] + [row["locale"] for row in config["languages"]]
        self.note.configure(text=name + "   ·   " + "  ".join(c.upper() for c in codes), fg=PRIMARY)
        self.change.configure(text="Сменить проект")
        self.settings.pack(side="right")
        self.local.pack(side="right", padx=self.ui.px(8))

    def choose(self):
        path = filedialog.askdirectory(parent=self.root, title="Папка игры", mustexist=True)
        if path:
            self.configure(Path(path))

    def configure(self, folder=None):
        ui, p = self.ui, self.ui.px
        folder = folder or self.folder
        same = self.config and folder == self.folder
        source = self.source if same else None
        choices = list(project.NAMES)
        selected = {row["locale"] for row in self.config["languages"]} if same else set()
        win = tk.Toplevel(self.root, bg=PAGE)
        win.title("WordBricks · " + folder.name)
        win.transient(self.root)
        win.grab_set()
        form = tk.Frame(win, bg=PAPER, padx=p(24), pady=p(22))
        form.pack(fill="both", expand=True)
        line = tk.Frame(form, bg=PAPER)
        line.pack(fill="x")
        ui.label(line, "Язык игры", 17, INK, True).pack(side="left")
        picker = ttk.Combobox(line, width=13, font=ui.font(14), state="readonly",
                              style="W.TCombobox", values=list(project.NAMES.values()))
        picker.current(choices.index(self.config["source"]) if same else 0)
        picker.pack(side="right")
        ui.label(form, "Переводы", 17, INK, True).pack(anchor="w", pady=(p(18), p(8)))
        buttons = tk.Frame(form, bg=PAPER)
        buttons.pack(fill="x")
        bottom = tk.Frame(form, bg=PAPER)
        bottom.pack(fill="x", pady=(p(18), 0))
        info = ui.label(form, size=13, color=RED, wraplength=p(400))
        info.pack(anchor="w")

        def apply():
            try:
                src = choices[picker.current()]
                target = project.connect(folder, src, [code for code in choices if code in selected])
                save_result(project.LINK, encode({"folder": str(folder), "target": str(target),
                                                  "arb": str(source) if source else None}))
                self.display_project(folder, source, json.loads(target.read_bytes()))
                win.destroy()
            except (OSError, ValueError) as exc:
                record("build", exc)
                info.configure(text="Не удалось сохранить wordbricks.json")

        def refresh(event=None):
            nonlocal source
            if event:
                source = None
            original = choices[picker.current()]
            selected.discard(original)
            for code, button in options.items():
                button.configure(style=("Action" if code in selected else "Light") + ".TButton",
                                 state="disabled" if code == original else "normal")
            attach.configure(text=(source.name[:18] if source else "Выбрать ARB"))
            submit.configure(state="normal" if selected else "disabled")
            info.configure(text="")

        def flip(code):
            selected.symmetric_difference_update([code])
            refresh()

        def choose_arb():
            nonlocal source
            path = filedialog.askopenfilename(parent=win, filetypes=[("ARB", "*.arb")])
            if path:
                try:
                    lang, _ = project.read_source(Path(path))
                except (OSError, ValueError):
                    info.configure(text="Проверьте ARB и язык файла")
                    return
                source = Path(path)
                picker.current(choices.index(lang))
                refresh()

        attach = ui.button(bottom, "", choose_arb)
        attach.pack(side="left")
        submit = ui.button(bottom, "Сохранить" if same else "Подключить", apply, "Action")
        submit.pack(side="right")
        options = {}
        for code in choices:
            button = ui.button(buttons, project.NAMES[code], lambda c=code: flip(c))
            button.pack(side="left", padx=p(3))
            options[code] = button
        picker.bind("<<ComboboxSelected>>", refresh)
        refresh()

    def preview(self):
        preview.open_window(self.root, self.source, self.config, ui=self.ui)

    def cancel_timer(self):
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None

    def toggle_job(self):
        self.session += 1
        self.cancel_timer()
        self.book, self.results, self.resume_state = None, [], None
        if self.state == "off":
            self.poll_release()
        else:
            self.state = "off"
            self.render()

    def poll_release(self):
        self.timer = None
        session = self.session
        self.state = "loading"
        self.render()

        def load():
            try:
                last = json.loads((CACHE / "latest-audit.json").read_bytes())["release"]
                if not isinstance(last, dict) or not all(isinstance(last.get(k), str) for k in ("version", "manifest")):
                    last = None
            except (OSError, ValueError, TypeError, KeyError):
                last = None
            return next_audit(last)

        def loaded(book, error):
            if self.session != session:
                return
            self.book = book
            if error:
                record("contribute", error)
            after = "retry" if error else "waiting" if book is None else "running"
            if book:
                self.results = []
            if self.state == "paused":
                self.resume_state = after
            else:
                self.resume(after)

        background(self.root, load, loaded)

    def pause_job(self):
        if self.state == "paused":
            self.resume(self.resume_state)
        elif self.state != "off":
            self.cancel_timer()
            self.resume_state, self.state = self.state, "paused"
            self.render()

    def resume(self, state):
        self.state = state
        if state == "running":
            self.step()
            return
        if state in ("waiting", "retry"):
            delay = 6 * 3600 if state == "waiting" else 1800
            self.timer = self.root.after(delay * 1000, self.poll_release)
        self.render()

    def step(self):
        self.timer = None
        if self.state != "running":
            return
        try:
            self.results.append(audit(self.book, len(self.results)))
            if len(self.results) == BLOCKS:
                result = audit_summary(self.results, self.book.digest)
                save_result(CACHE / "latest-audit.json", encode({"release": self.book.release, "audit": result}))
                self.book = None
                self.resume("waiting")
                return
            self.timer = self.root.after(250, self.step)
        except Exception as exc:
            record("contribute", exc)
            self.book = None
            self.resume("retry")
            return
        self.render()

    def render(self):
        active = self.state != "off"
        self.toggle.configure(text="Выключить" if active else "Включить")
        if active:
            self.pause.configure(text="Продолжить" if self.state == "paused" else "Пауза")
            self.pause.pack(side="right", padx=self.ui.px(8))
        else:
            self.pause.pack_forget()
        progress = f"{len(self.results)} из {BLOCKS}"
        caption = {"off": "Выключено", "loading": "Проверяем обновления…", "running": "Проверено " + progress,
                   "paused": "Пауза", "retry": "Проверка недоступна · повторим позже",
                   "waiting": "Ждём обновления" + ("  ·  " + progress if self.results else "")}[self.state]
        self.draw_progress()
        self.status.configure(text=caption, fg=RED if self.state == "retry" else PRIMARY if active else MUTED)
        if self.tray:
            try:
                self.root.tk.call("tk", "systray", "configure", "-text", "WordBricks · " + caption)
            except tk.TclError:
                self.remove_tray()
                self.show()

    def draw_progress(self, event=None):
        self.progress.delete("all")
        if self.results:
            w = self.progress.winfo_width() * len(self.results) / BLOCKS
            self.progress.create_rectangle(0, 0, w, self.progress.winfo_height(), fill="#60c4b6", outline="")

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
        if self.state != "off":
            menu.add_command(label=self.pause.cget("text"), command=self.pause_job)
            menu.add_command(label="Выключить помощь", command=self.toggle_job)
        else:
            menu.add_command(label="Включить помощь", command=self.toggle_job)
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
