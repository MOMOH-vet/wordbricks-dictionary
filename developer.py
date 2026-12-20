"""Connect projects to word data and UI translations. Independently watch for new public dictionary releases."""
from datetime import datetime, timedelta
import json
import math
import os
from pathlib import Path
import queue
import signal
import sys
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import filedialog, ttk

from desktop_style import (HomeViewport, Theme, language_flag, vector, window_text, compact_name,
                           PAGE, PAPER, PRIMARY, MUTED, RED, CLOUD, INK, BORDER, SOFT, TEAL, AMBER)
from diagnostics import SDK, record
import connect_install
import offline_models
import setup_guide
import instance
import login_start
import desktop_releases
import desktop_update
import preview
import project
import weekly
import cloud
import pool
import pool_link
import reviewer
import participation
import publisher
from workload import Capacity
from wordbricks import (BLOCKS, CACHE, PUBLICATION, WordCatalog, display_sense, next_audit,
                        audit, audit_summary, valid_release, encode, save_result, sha)

SEARCH_LANGUAGES = {code: name + (" (пилот)" if code in project.PILOT else "")
                    for code, name in project.NAMES.items()}

# Only the replacement process receives this hint. It never grants permission.
AI_REMINDER = "WORDBRICKS_UPDATE_AI_REMINDER"


def review_stamp(worker, scope):
    return sha(encode([worker.agent.command(), [x.hex() for x in worker.identity],
                       worker.profile, scope]))


def take_reminder(only_help):
    raw = os.environ.pop(AI_REMINDER, "")
    if not raw or only_help or "--recovered" in sys.argv or len(raw) > 160:
        return None
    parts = raw.split("|")
    if len(parts) != 4:
        return None
    version, mode, name, stamp = parts
    if (version == SDK and mode in ("hidden", "open") and name in reviewer.NAMES
            and len(stamp) == 64 and all(c in "0123456789abcdef" for c in stamp)):
        return mode, name, stamp
    return None


def number(value):
    return f"{value:,}".replace(",", " ")


def background(root, task, callback, *, gate=None):
    # Only the Tk thread touches widgets. Stop polling as soon as the task settles.
    result = queue.SimpleQueue()

    def worker():
        try:
            result.put((task(), None))
        except Exception as exc:
            result.put((None, exc))

    scheduler = root.winfo_toplevel().master or root

    def poll():
        if not root.winfo_exists():
            return
        try:
            value, error = result.get_nowait()
        except queue.Empty:
            scheduler.after(600 if gate and not gate.ready.is_set() else 60, poll)
            return
        callback(value, error)

    threading.Thread(target=worker, daemon=True).start()
    scheduler.after(60, poll)


class Desktop:
    efforts = (*cloud.EFFORTS, 0)
    effort = 1
    cycle_done = 0
    cycle_start = None
    only_help = False
    login_enabled = False
    login_warning = ""
    stopped_notice = ""
    deferred_projects = False
    restart = False
    pulse_busy = False
    pulse_timer = None
    queue_stage = "waiting"
    failures = 0
    update_window = None
    ai_reminder = None
    ai_notice = None

    def __init__(self, root, *, only_help=False, at_login=False):
        self.only_help = only_help
        self.root = root
        self.updates = desktop_releases.Monitor(self, SDK, lambda *args: background(*args))
        self.native_dialog = False
        root.withdraw()
        root.title("WordBricks SDK" if only_help else "Локализация и словарь")
        root.configure(bg=PAGE)
        ui = self.ui = Theme(root)
        p = ui.px

        self.book = self.timer = self.resume_state = None
        self.state, self.results, self.session = "off", [], 0
        self.tray = False
        self.menu = tk.Menu(root, tearoff=False)
        self.install_tray()
        self.deferred_projects = at_login and not only_help

        header = tk.Frame(root, bg=PAGE, padx=p(24), pady=p(8 if ui.compact_home else 13))
        header.pack(fill="x")
        ui.label(header, image=ui.logo).pack(side="left")
        identity = tk.Frame(header, bg=PAGE)
        identity.pack(side="left", padx=(p(12), p(8)))
        title = tk.Frame(identity, bg=PAGE)
        title.pack(anchor="w")
        ui.label(title, "WordBricks SDK", 20, PAPER, True).pack(side="left")
        ui.label(title, SDK.split("-")[0], 13, "#c7d6ed").pack(side="left", padx=p(8))
        ui.style.configure("Credit.TButton", padding=(p(1), p(2)), anchor="w")
        ui.button(identity, "Разработчик Ветка", lambda: webbrowser.open("https://project.vet-ka.uz/"),
                  "Credit").pack(anchor="w")
        self.update_button = ui.button(header, "Обновить", self.update_guide, "Quiet")
        self.update_button.pack(side="right")
        self.update_consent = instance.home() / "desktop-auto-update"
        try:
            enabled = (not self.update_consent.is_symlink() and self.update_consent.is_file()
                       and self.update_consent.stat().st_size==5 and self.update_consent.read_bytes()==b"auto\n")
        except OSError:
            enabled = False
        self.auto_updates = tk.BooleanVar(root, enabled)
        self.auto_check = tk.Checkbutton(
            header, text="Автообновление", cursor=ui.select, font=ui.font(13),
            command=self.toggle_updates, variable=self.auto_updates, takefocus=1,
            bg=PAGE, fg=PAPER, selectcolor=PAGE, activebackground=PAGE, activeforeground=PAPER,
            highlightbackground=PAGE, highlightcolor=CLOUD, highlightthickness=1, bd=0)
        self.auto_check.pack(side="right", padx=p(14))

        gap = 9 if ui.compact_home else 14
        self.viewport = HomeViewport(root, ui, gap)
        page = self.viewport.body

        columns = []

        def headline(left, title, topic):
            heading = tk.Frame(left, bg=PAPER)
            heading.pack(fill="x")
            mark = vector(root, topic, p(38), p(38))
            ui.images.append(mark)
            ui.label(heading, image=mark).pack(side="left")
            ui.label(heading, title, 21, INK, True).pack(side="left", padx=(p(11), p(8)))
            ui.button(heading, "?", lambda: self.guide(topic), "Help").pack(side="left")
            return heading

        def section(title, topic):
            row = tk.Frame(page, bg=PAPER)
            row.pack(fill="x")
            left = tk.Frame(row, bg=PAPER)
            left.pack(side="left", fill="x", expand=True)
            heading = headline(left, title, topic)
            actions = tk.Frame(row, bg=PAPER)
            actions.pack(side="right", padx=(p(12), 0))
            columns.append(actions)
            for i in (0, 2):
                actions.rowconfigure(i, minsize=p(38), uniform="actions")
            actions.rowconfigure(1, minsize=p(8))
            return left, heading, actions

        def projects(heading, choose, inspect):
            row = tk.Frame(heading, bg=PAPER)
            row.pack(side="right", padx=(p(8), 0))
            picker = ttk.Combobox(row, state="readonly", width=12, font=ui.font(14), style="W.TCombobox")
            picker.bind("<<ComboboxSelected>>", inspect)
            return picker, ui.button(row, "Добавить", choose, "Link")

        self.folder = self.source = self.config = self.content = None
        self.ui_module = tk.BooleanVar(root, True)
        self.content_module = tk.BooleanVar(root, False)
        if only_help:
            self.projects, self.word_folders = [], []
        else:
            # First choose modules. Only the setup dialog can write to the selected project.
            region = tk.Frame(page, bg=PAPER)
            region.pack(fill="x")
            left = tk.Frame(region, bg=PAPER)
            left.pack(side="left", fill="both", expand=True)
            heading = headline(left, "Локализация", "phrases")
            self.project_list, self.more_projects = projects(heading, self.connect, self.display_project)
            # Reserve the project picker even before the first connection. The left column
            # and its actions should not jump sideways when the selected folder changes.
            self.project_list.grid(row=0, column=0, sticky="w")
            self.more_projects.grid(row=0, column=1, sticky="w", padx=(p(4), 0))
            heading.update_idletasks()
            project_width = heading.winfo_reqwidth()
            choices = tk.Frame(left, bg=PAPER)
            choices.pack(fill="both", expand=True, pady=(p(7 if ui.compact_home else 12), 0))
            ui.module_styles()
            self.module_controls(choices, self.ui_module, self.content_module, self.selection_changed, cards=True)
            self.note = ui.label(left, size=14, color=MUTED, justify="left", wraplength=p(400))
            self.note.pack(anchor="w", pady=p(9 if ui.compact_home else 13))
            actions = tk.Frame(left, bg=PAPER)
            actions.pack(fill="x")
            actions.columnconfigure(1, minsize=p(12))
            actions.rowconfigure(0, minsize=p(38))
            self.change = ui.button(actions, "Выбрать проект", self.connect, "Action")
            self.local = ui.button(actions, "Все фразы", self.preview)
            self.settings = ui.button(actions, "Настроить", self.configure, "Action")
            self.local.grid(row=0, column=0, sticky="nsew")
            reader = tk.Frame(region, bg=PAPER)
            reader.pack(side="right", padx=(p(24), 0))
            self.reader = preview.ReaderPanel(reader, ui, self.ui_module, self.content_module)
            localization_actions = actions
            ui.divider(page, gap)
            words_left, words_heading, actions = section("Словарь", "words")
            self.word_list, self.more_words = projects(words_heading, self.connect_words, self.display_words)
            self.word_note = ui.label(words_heading, size=13, color=MUTED)
            self.word_note.pack(side="left", padx=(p(12), 0))
            query = tk.Frame(words_left, bg=PAPER)
            query.pack(fill="x", pady=(p(8), 0))
            self.word_language = ttk.Combobox(query, state="readonly", width=15, font=ui.font(14),
                                              style="W.TCombobox", values=list(SEARCH_LANGUAGES.values()))
            self.word_language.current(0)
            self.word_language.pack(side="right", fill="y", padx=(p(8), 0))
            self.word_language.bind("<<ComboboxSelected>>", lambda _: self.quick_word.focus_set())
            field = ui.card(query, gap=0, fill=CLOUD, inset=(12, 8), radius=9)
            self.quick_word = tk.Entry(field, relief="flat", font=ui.font(15), bg=CLOUD, fg=INK,
                                       insertbackground=INK, bd=0, width=22, highlightthickness=0)
            self.quick_word.pack(fill="x", expand=True)
            prompt = ui.label(field, "Введите слово", 14, MUTED, cursor="xterm")
            prompt.place(x=0, rely=.5, anchor="w")
            prompt.bind("<Button-1>", lambda _: self.quick_word.focus_set())
            self.quick_word.bind("<FocusIn>", lambda _: prompt.place_forget())
            self.quick_word.bind("<FocusOut>", lambda _: None if self.quick_word.get() else
                                 prompt.place(x=0, rely=.5, anchor="w"))
            self.quick_word.bind("<Return>", lambda _: self.quick_search())
            self.search = ui.button(actions, "Найти слово", self.quick_search)
            self.search.grid(row=2, column=0, sticky="nsew")
            self.add_words = ui.button(actions, "Подключить к проекту", self.connect_words)
            self.word_code = ui.button(actions, "Код для проекта", lambda: self.guide("words", page=1))
            ui.divider(page, gap)
            if self.deferred_projects:
                self.projects, self.word_folders = [], []
            else:
                self.restore_project()

        words, heading, controls = section("Только помощь" if only_help else "Помощь словарю", "audit")
        self.badge = ui.label(heading, size=12, bold=True)
        self.badge.configure(padx=p(8), pady=p(4))
        self.badge.pack(side="left", padx=p(10))
        self.login_choice = tk.BooleanVar(root, False)
        self.login_check = tk.Checkbutton(
            heading, text="Автозапуск", variable=self.login_choice, command=self.change_login,
            cursor=ui.select, font=ui.font(13), bg=PAPER, fg=INK, selectcolor=PAPER,
            activebackground=PAPER, activeforeground=INK, takefocus=1, bd=0,
            highlightbackground=PAPER, highlightcolor=PRIMARY, highlightthickness=1)
        self.pace_open = False
        self.pace_button = ui.button(heading, "Усилие и ИИ", self.toggle_pace, "Link")
        self.data_action = ui.button(controls, "Данные помощи", self.help_data, "Link")
        self.toggle = ui.button(controls, "Включить", self.toggle_job)
        self.pause = ui.button(controls, "Пауза", self.pause_job)
        width = max(p(182), *(btn.winfo_reqwidth() for col in columns for btn in col.winfo_children()))
        if not only_help:
            width = max(width, (project_width - p(12) + 1)//2,
                        *(btn.winfo_reqwidth() for btn in localization_actions.winfo_children()))
            localization_actions.columnconfigure((0, 2), weight=1, minsize=width, uniform="commands")
        for col in columns:
            col.columnconfigure(0, minsize=width)
        self.week_note = ui.label(words, size=14, color=TEAL, wraplength=p(430), justify="left")
        self.week_note.pack(anchor="w", pady=(p(6), p(4)))
        self.status = ui.label(words, size=13, color=MUTED, wraplength=p(430), justify="left")
        self.status.pack(anchor="w")
        self.progress = tk.Canvas(words, bg=PAPER, height=p(4), bd=0, highlightthickness=0)
        self.progress.bind("<Configure>", self.draw_progress)
        self.progress.pack(fill="x", pady=(p(5), 0))
        self.last_check = self.next_check = None
        self.week_status = ""
        self.week_busy = False
        self.week_retry = None
        self.pool_idle = 0
        self.review_worker = None
        self.ai_help = tk.BooleanVar(root, False)
        self.turbo = tk.BooleanVar(root, False)
        pace = ui.card(page, gap=0, fill=CLOUD, inset=(14, 7 if ui.compact_home else 10), radius=10)
        self.pace = pace.master
        self.pace.pack_configure(pady=(p(12), 0))
        self.ai_hint = ""
        ui.label(pace, "Усилие", 14, INK, True).pack(side="left")
        self.effort_picker = ttk.Combobox(pace, state="readonly", width=6, font=ui.font(14),
            style="Effort.TCombobox", values=[f"×{e}" if e else "Авто" for e in self.efforts])
        self.effort_picker.pack(side="left", padx=p(8))
        self.effort_picker.bind("<<ComboboxSelected>>", self.change_effort)
        self.effort_note = ui.label(pace, size=12, color=MUTED, wraplength=p(110), justify="left")
        self.effort_note.pack(side="left", expand=True)

        def check(text, variable, command):
            return tk.Checkbutton(pace, text=text, variable=variable, command=command,
                                  cursor=ui.select, font=ui.font(14), bg=CLOUD, fg=INK, selectcolor=PAPER,
                                  activebackground=CLOUD, activeforeground=INK, takefocus=1,
                                  highlightbackground=CLOUD, highlightcolor=PRIMARY, highlightthickness=1, bd=0)

        tk.Frame(pace, bg=BORDER, width=p(1)).pack(side="left", fill="y", padx=p(12))
        self.turbo_check = check("Турбо", self.turbo, self.change_turbo)
        self.turbo_check.pack(side="left", expand=True)
        tk.Frame(pace, bg=BORDER, width=p(1)).pack(side="left", fill="y", padx=p(12))
        self.ai_check = check("Мой ИИ", self.ai_help, self.change_ai)
        self.ai_info = ui.button(pace, "?", self.ai_guide, "Info")
        if not only_help:
            self.ai_check.pack(side="left")
            self.ai_info.pack(side="left", padx=(p(4), p(8)))
        self.ai_status = ui.label(pace, size=12, color=MUTED, wraplength=p(185), justify="left")
        self.ai_status.pack(side="left", expand=True)
        self.capacity = Capacity()
        self.load_timer = None
        self.saved = self.previous_audit()
        self.help_scope = None
        # Reserve both fixed edges before the scrollable body. When the window
        # manager delays a resize, only the viewport should give up space.
        footer = tk.Frame(root, bg=CLOUD, padx=p(24), pady=p(7 if ui.compact_home else 11))
        footer.pack(side="bottom", fill="x", before=self.viewport)
        tk.Frame(root, height=p(1), bg=BORDER).pack(side="bottom", fill="x", before=self.viewport)
        ui.label(footer, image=ui.small).pack(side="left", padx=(0, p(9)))
        self.close_note = ui.label(footer, size=13, color=MUTED)
        self.close_note.pack(side="left")
        self.close_button = ui.button(footer, "Скрыть", self.close, "Footer")
        self.exit_button = ui.button(footer, "Выйти", self.quit, "Footer")
        self.exit_button.configure(width=9)
        self.close_button.configure(width=9)
        self.render_close()
        self.render()
        root.protocol("WM_DELETE_WINDOW", self.close)
        if sys.platform == "darwin":
            root.createcommand("tk::mac::Quit", self.quit)
            root.createcommand("tk::mac::ReopenApplication", self.show)
            root.bind("<Command-w>", lambda event: self.close() if event.widget.winfo_toplevel() == root else None)
        if sys.platform == "win32":
            root.iconphoto(True, ui.icon)
        root.resizable(True, False)
        if not only_help:
            root.bind("<FocusIn>", self.refresh_selected, add="+")
        if not at_login:
            root.deiconify()

    def render_close(self):
        self.close_button.pack_forget()
        self.exit_button.pack_forget()
        if self.tray:
            self.close_note.configure(text="Крестик скроет окно. SDK останется работать в фоне.")
            self.close_button.configure(text="Скрыть")
        else:
            self.close_note.configure(text="Значок недоступен. Закрытие завершит сеанс.")
            self.close_button.configure(text="Выйти")
        self.close_button.pack(side="right")
        if self.tray:
            self.exit_button.pack(side="right", padx=(0, self.ui.px(8)))

    def module_controls(self, row, interface, content, command, *, cards=False):
        row.columnconfigure((0, 2), weight=1, uniform="module")
        row.columnconfigure(1, minsize=self.ui.px(12 if cards else 8))
        row.rowconfigure(0, weight=1)
        for col, text, var, name in ((0, "Интерфейс", interface, "interface"), (2, "Контент", content, "content")):
            style = "Card.TCheckbutton" if cards else "Option.SDK.TCheckbutton"
            option = ttk.Checkbutton(row, text=text, variable=var, style=style, cursor=self.ui.select,
                                     command=command)
            if cards:
                option.configure(image=self.ui.module_marks[name], compound="top")
            option.grid(row=0, column=col, sticky="nsew")

    def selection_changed(self):
        interface, content = self.ui_module.get(), self.content_module.get()
        self.reader.draw()
        state = "normal" if interface or content else "disabled"
        for button in (self.change, self.settings, self.more_projects):
            button.configure(state=state)
        if not self.folder:
            text = {(True, False): "Переводятся кнопки и меню", (False, True): "Переводятся реплики на страницах",
                    (True, True): "Переводятся кнопки и реплики", (False, False): "Выберите один или оба модуля"}
            self.note.configure(text=text[interface, content], fg=MUTED)
        elif self.config or self.content:
            self.module_status()
            if not interface and not content and self.note.cget("fg") != RED:
                self.note.configure(text="Выберите, что настроить", fg=MUTED)
        if hasattr(self, "progress"):
            self.resize()

    def connect(self):
        self.choose(lambda: self.guide("phrases", page=1))

    def connect_words(self):
        if self.choose_words():
            self.guide("words", page=1)

    def refresh_selected(self, event):
        # Re-read changes made in an editor while the utility was in the background.
        if event.widget is self.root and (self.projects or self.word_folders):
            self.restore_project()

    def restore_project(self, *, active=None, words=False):
        current = self.folder
        old_words = getattr(self, "word_folders", [])
        pos = self.word_list.current()
        current_words = old_words[pos] if 0 <= pos < len(old_words) else None
        self.projects, self.word_folders, self.missing_words = [], [], set()
        self.content_configs = {}
        self.incomplete = {}
        try:
            links = project.connections()
        except (OSError, ValueError, TypeError):
            self.problem("Не удалось прочитать список проектов")
            links = []
        for link in links:
            folder = Path(link["folder"])
            source = Path(link["arb"]) if link.get("arb") else None
            try:
                config = project.read_config(folder)
            except (OSError, ValueError, TypeError):
                config = None
            if link.get("content"):
                try:
                    connected = project.read_content(folder)
                    if connected and connect_install.present(folder, connected["platform"]):
                        self.content_configs[folder] = connected
                except (OSError, ValueError, TypeError):
                    pass
            if link.get("content") and folder not in self.content_configs:
                self.incomplete[folder] = "Проверьте контент"
            elif link.get("localization") and not (config and "source" in config):
                self.incomplete[folder] = "Проверьте интерфейс"
            if config and "source" in config:
                self.projects.append((folder, source, config))
            elif link.get("localization") or source or link.get("content"):
                self.projects.append((folder, source, None))
            if config and "detailed" in config["dictionary"]:
                self.word_folders.append(folder)
            elif link.get("words") or (not config and not link.get("content") and link.get("localization") is False):
                self.word_folders.append(folder)
                self.missing_words.add(folder)

        def populate(widget, folders, selected):
            names = [f.name for f in folders]
            labels = [name if names.count(name) == 1 else str(f) for name, f in zip(names, folders)]
            widget.configure(values=labels)
            widget.current(folders.index(selected) if selected in folders else 0)
            widget.grid(row=0, column=0, sticky="w")

        def project_row(folders, picker, extra):
            if folders:
                extra.grid(row=0, column=1, sticky="w", padx=(self.ui.px(4), 0))
            else:
                picker.grid_remove()
                extra.grid_remove()

        project_row(self.projects, self.project_list, self.more_projects)
        project_row(self.word_folders, self.word_list, self.more_words)
        if self.projects:
            populate(self.project_list, [row[0] for row in self.projects], active if not words and active else current)
            self.change.grid_remove()
            self.settings.grid(row=0, column=2, sticky="nsew")
            self.display_project(reset=bool(active and not words))
        else:
            self.settings.grid_remove()
            self.change.grid(row=0, column=2, sticky="nsew")
            self.local.configure(text="Все фразы", state="normal")
            self.folder = self.source = self.config = self.content = None
            if current:
                self.ui_module.set(True)
                self.content_module.set(False)
            self.reader.configure(None, None, reset=bool(current))
            self.selection_changed()
        if self.word_folders:
            populate(self.word_list, self.word_folders, active if words and active else current_words)
            self.add_words.grid_remove()
            self.word_code.grid(row=0, column=0, sticky="nsew")
        else:
            self.word_code.grid_remove()
            self.add_words.grid(row=0, column=0, sticky="nsew")
        self.display_words()

    def display_words(self, event=None):
        pos = self.word_list.current()
        if 0 <= pos < len(self.word_folders) and self.word_folders[pos] in self.missing_words:
            self.word_note.configure(text="Проверьте проект", fg=RED)
            return
        detail = PUBLICATION["detailed"]
        total = number(detail["entryCount"])
        self.word_note.configure(text=f"{total} записей", fg=MUTED)

    def quick_search(self):
        language = tuple(SEARCH_LANGUAGES)[self.word_language.current()]
        return self.search_window(self.quick_word.get().strip(), language=language)

    def resize(self):
        self.viewport.fit()
        height = self.root.winfo_reqheight()
        width = max(self.ui.px(704), self.root.winfo_reqwidth())
        self.root.minsize(width, height)
        self.root.geometry(f"{max(width, self.root.winfo_width())}x{height}")

    def display_project(self, event=None, *, reset=False):
        previous = self.folder
        self.folder, self.source, self.config = self.projects[self.project_list.current()]
        self.content = self.content_configs.get(self.folder)
        self.reader.configure(self.config, self.content, reset=self.folder != previous or reset)
        if self.folder != previous or event or reset:
            self.ui_module.set(bool(self.config or not self.content))
            self.content_module.set(bool(self.content))
        if not self.config and not self.content:
            self.local.configure(text="Переводы", state="disabled")
            self.note.configure(text="Проверьте проект", fg=RED)
        self.selection_changed()

    def module_status(self):
        def pair(src, targets):
            return src.upper() + " → " + ", ".join(code.upper() for code in targets)

        self.local.configure(text="Код для проекта" if self.content_only() else "Переводы", state="normal")
        try:
            rows = []
            if self.config and self.ui_module.get():
                status = "Интерфейс"
                if self.source:
                    matched, total = project.coverage(self.source, self.config)
                    status = f"Переводы {matched}/{total}"
                rows.append(status + "   " + pair(self.config["source"], [r["locale"] for r in self.config["languages"]]))
            if self.content and self.content_module.get():
                direction = pair(self.content["source"], self.content["languages"])
                if rows == ["Интерфейс   " + direction]:
                    rows[0] = "Оба модуля   " + direction
                else:
                    rows.append("Контент   " + direction)
            if self.ui_module.get() and not self.config:
                rows.append("Настройте интерфейс")
            if self.content_module.get() and not self.content:
                rows.append("Настройте контент")
            warning = self.incomplete.get(self.folder)
            if warning:
                rows.append(warning)
            self.note.configure(text="\n".join(rows), fg=RED if warning else PRIMARY, justify="left")
        except (OSError, ValueError):
            self.note.configure(text="Проверьте файл строк", fg=RED)
            self.local.configure(state="disabled")

    def content_only(self):
        return bool(self.content and (not self.config or
                    (self.content_module.get() and not self.ui_module.get())))

    def problem(self, text):
        from tkinter import messagebox
        self.ask(messagebox.showerror, "WordBricks", text, parent=self.root)

    def ask(self, dialog, *args, **kwargs):
        # Native dialogs may run a nested event loop without a Tk Toplevel.
        previous, self.native_dialog = self.native_dialog, True
        try:
            return dialog(*args, **kwargs)
        finally:
            self.native_dialog = previous

    def choose(self, completed=None):
        path = self.ask(filedialog.askdirectory, parent=self.root, title="Папка проекта", mustexist=True)
        if path:
            folder = Path(path).resolve()
            for i, row in enumerate(self.projects):
                if folder == row[0]:
                    self.project_list.current(i)
                    self.display_project()
                    break
            return self.configure(folder, completed)

    def choose_words(self):
        path = self.ask(filedialog.askdirectory, parent=self.root, title="Подключить словарь к проекту", mustexist=True)
        if not path:
            return
        folder = Path(path).resolve()
        try:
            project.connections()
            target = project.connect(folder)
            project.remember(folder, target, words=True)
            self.restore_project(active=folder, words=True)
            return True
        except (OSError, ValueError, TypeError) as exc:
            record("build", exc)
            self.problem("Проверьте доступ к папке и файл wordbricks.json")

    def dialogue(self, title):
        return self.ui.dialogue(self.root, title)

    def toggle_updates(self):
        try:
            if self.auto_updates.get():
                save_result(self.update_consent, b"auto\n")
                self.updates.start()
            else:
                self.update_consent.unlink(missing_ok=True)
                self.updates.stop()
                self.updates.cancel()
        except (OSError, ValueError):
            self.auto_updates.set(not self.auto_updates.get())
            self.problem("Не удалось сохранить настройку обновлений.")

    def display_release(self, notice):
        if notice:
            self.update_button.configure(text="Обновить до " + notice.release, style="Update.TButton")
        else:
            self.update_button.configure(text="Обновить", style="Quiet.TButton")
        self.resize()

    def update_busy(self):
        return (self.native_dialog or self.week_busy or self.state in ("loading", "running") or
                (self.state == "paused" and self.resume_state in ("loading", "running")) or
                (self.review_worker and self.review_worker.running) or
                any(isinstance(w, tk.Toplevel) and w is not self.update_window
                    for w in self.root.winfo_children()))

    def update_guide(self):
        if self.update_window and self.update_window.winfo_exists():
            self.update_window.lift()
            return
        if any(isinstance(w, tk.Toplevel) and w.winfo_viewable() for w in self.root.winfo_children()):
            self.problem("Сначала закройте дополнительные окна WordBricks, чтобы сохранить правки.")
            return
        win, body = self.dialogue("Обновление SDK")
        self.update_window = win
        ui, p = self.ui, self.ui.px
        ui.label(body, f"SDK {SDK}     Python {sys.version.split()[0]}", 15, INK, True).pack(anchor="w", pady=(0,p(6)))
        ui.label(body, "Автообновление меняет только приложение. Для замены Python на Windows "
                 "нужна полная версия.", 13, MUTED, justify="left", wraplength=p(405)).pack(anchor="w",pady=(0,p(10)))
        note = ui.label(body, "Загружаем и проверяем выпуск…", 14, MUTED,
                        justify="left", wraplength=p(385))
        note.pack(anchor="w", pady=(0,p(15)))
        ui.divider(body, 8)
        ui.label(body, "Проверка архива " + SDK, 15, INK, True).pack(anchor="w")
        check = ui.label(body, "Сохраните рядом с ZIP файлы WordBricks-release.txt и "
                         "WordBricks-release.sig. Проверка проходит на устройстве.",
                         13, MUTED, wraplength=p(405), justify="left")
        check.pack(anchor="w",pady=(p(4),p(12)))
        footer = tk.Frame(body,bg=PAPER)
        footer.pack(fill="x")
        close = ui.cancel(footer, win)
        win.grab_set()

        def check_archive():
            path = self.ask(filedialog.askopenfilename, parent=win, title="Проверить ZIP",
                            filetypes=[("WordBricks ZIP","*.zip")])
            if not path:
                return
            try:
                verified = publisher.check_zip(path,SDK)
                kind = "Windows, Python " + verified["python"] if verified["kind"]=="windows" else "исходный код"
                check.configure(text="Подпись Ветки подтверждена. SDK " + SDK + ", " + kind +
                                ". Коммит " + verified["commit"][:12] + ".",fg=TEAL)
            except FileNotFoundError:
                check.configure(text="Нужны ZIP, WordBricks-release.txt и WordBricks-release.sig в одной папке.",fg=RED)
            except (OSError, ValueError, TypeError):
                check.configure(text="Подпись или версия архива не совпала. Не запускайте его.",fg=RED)
            ui.fit(win,456)

        verify = ui.button(footer,"Проверить ZIP",check_archive)
        verify.configure(state="disabled",width=14)
        verify.pack(side="right",padx=(0,p(8)))
        ui.button(footer, "Файлы версии", lambda: webbrowser.open(
            "https://github.com/MOMOH-vet/wordbricks-dictionary/releases/tag/v"+SDK), "Link").pack(side="left")
        ui.fit(win,456)

        def show_status(message, finished):
            note.configure(text=message)
            if finished:
                close.configure(text="Закрыть")
                verify.configure(state="normal")
            ui.fit(win,456)

        def closed(event):
            if event.widget is win:
                self.updates.cancel()
                self.update_window = None

        win.bind("<Destroy>", closed)
        self.updates.request(show_status)

    def ai_guide(self):
        ui, p = self.ui, self.ui.px
        win, body = self.dialogue("Проверка с ИИ")
        def line(text, bold=False):
            ui.label(body, text, 14, INK if bold else MUTED, bold, justify="left",
                     wraplength=p(408)).pack(anchor="w", pady=(0,p(8)))
        line("Как включить", True)
        line("Поставьте галочку. WordBricks найдёт Codex CLI, Claude Code или Gemini CLI. "
             "Если их несколько, выберите один. Если ни одного нет, галочка останется пустой.")
        line("Как проходит проверка", True)
        line("Когда придёт задание на проверку, агент запустится в фоне, предложит свой "
             "перевод и завершит работу. Открывать чат не нужно.")
        line("Агент получит открытые слова или реплики, контекст и язык. "
             "Ответы других участников и файлы проектов ему не передаются.")
        launches, positions = reviewer.limits(self.effort)
        line(f"При этом усилии до {launches} запусков и {positions} позиций в сутки. "
             "До 32 позиций за запуск. Счётчики общие до полуночи по Ташкенту.", True)
        line("«Турбо» ускоряет сбор. Лимит ИИ тот же. Стоимость определяет провайдер.")
        line("После сбоя ИИ подождём две минуты и попробуем новое задание. "
             "Тот же запрос не отправим повторно. После двух сбоев подряд ИИ отключится.")
        line("Согласие действует до выхода. После обновления SDK напомнит об ИИ. Перед сменой аккаунта выключите ИИ. "
             "Снимите галочку, чтобы остановить новые запуски. Начатый запрос может завершиться.")
        ui.button(body, "Закрыть", win.destroy, "Soft").pack(anchor="e")

    def guide(self, topic, *, page=0):
        if topic != "audit":
            return setup_guide.open_guide(self, topic, page)
        ui, p = self.ui, self.ui.px
        win, body = self.dialogue("Помощь словарю")
        def line(text, bold=False):
            label = ui.label(body, text, 14, INK if bold else MUTED, bold, justify="left", wraplength=p(585 if ui.compact else 464))
            label.pack(anchor="w", pady=(0, p(5 if ui.compact else 9)))
            return label

        line("Wikidata получает открытые слова. WordBricks получает ответы, данные задания "
             "и временный псевдоним. Сервисам виден IP-адрес. Ответы на сервере хранятся без срока удаления.")
        line("У программы есть права вашей учётной записи. Не используйте её на устройствах "
             "с доступом к банковским системам или конфиденциальным базам.", True)
        line("«Включить» действует до выхода. «Автозапуск» сохраняет помощь и паузу при входе. "
             "«Выключить» убирает автозапуск. «Выйти» завершает текущий сеанс.")
        line("Усилие задаёт число партий за цикл. В каждой до 4 позиций. "
             "«Авто» подстраивается под нагрузку. Проверки ИИ идут отдельно.")
        if self.only_help:
            line("Только помощь без проектов и ИИ", True)
            line("Нажмите «Включить» для сбора. «Турбо» получает задания чаще. "
                 "В этом режиме ИИ не запускается.")
            ui.button(body, "Закрыть", win.destroy, "Soft").pack(anchor="e")
            return
        line("ИИ включается отдельно на один сеанс. Усилие задаёт и суточный лимит ИИ. "
             "«Авто» использует лимит ×1. «Турбо» ускоряет сбор без повышения лимита. "
             "При высокой нагрузке помощь приостанавливается.")
        line("Режим помощи", True)
        folder = CACHE/"weekly"
        choices = [None, *weekly.TEAM]
        labels = ["Только сверка"] + [f"Участник {k}" for k in weekly.TEAM]
        try:
            if not (folder/"slot.json").exists() or weekly.enabled(folder)==weekly.CLOUD:
                line("В облаке проверяем слова, формы и открытые реплики.")
            else:
                line(window_text(weekly.headings(weekly.schedule(folder), weekly.monday())))
        except (OSError, ValueError):
            line("Расписание временно недоступно")
        if weekly.invitation(folder).is_file():
            choices.append(weekly.POOL)
            labels.append("Локальный координатор")
            line("На сбор даётся 15 минут, на проверку 30. Следующая партия приходит после сдачи.")
        choices.append(weekly.CLOUD)
        labels.append("Облачная очередь")
        if (folder/"exchange.json").exists():
            line("Для номерных заданий включена передача в общую папку.")
        line("Режим можно сменить при выключенной помощи. Номера предназначены для прежних заданий.")
        roles = ttk.Combobox(body, state="readonly", font=ui.font(14), style="W.TCombobox", values=labels)
        roles.pack(fill="x", pady=(0, p(10)))
        try:
            roles.current(choices.index(weekly.enabled(folder)) if (folder/"slot.json").exists() else len(choices)-1)
        except (OSError, ValueError):
            roles.current(0)
        def choose_role(event):
            if self.state != "off":
                return
            try:
                save_result(folder/"slot.json", encode(choices[roles.current()]))
                self.stop_ai()
                self.week_status = ""
                self.render()
            except OSError:
                self.problem("Не удалось сохранить режим помощи")
        roles.bind("<<ComboboxSelected>>", choose_role)
        information = line("", True)
        check = ui.button(body, "Проверить сейчас", self.check_now, "Action")
        check.pack(anchor="e")
        refresh_timer = None
        def on_close(event):
            if event.widget is win and refresh_timer is not None:
                win.after_cancel(refresh_timer)
        win.bind("<Destroy>", on_close, add="+")
        def update():
            nonlocal refresh_timer
            roles.configure(state="readonly" if self.state == "off" else "disabled")
            lines = [self.status.cget("text")]
            if self.state == "waiting" and self.week_status:
                lines.append(window_text(self.week_status))
            if self.saved:
                lines.append("Версия " + self.saved["release"]["version"])
                summary = self.saved["audit"]
                lines.append("Пар " + number(summary["checked"]) +
                             ". Без обратной пары " + number(summary["missing"]))
            if self.last_check:
                lines.append("Сверка с сайтом в " + self.last_check.strftime("%H:%M:%S"))
            information.configure(text="\n".join(lines))
            check.configure(state="normal" if self.state in ("waiting", "retry") and not self.week_busy else "disabled")
            refresh_timer = win.after(400, update)
        update()

    def search_window(self, example="", *, language="ru"):
        ui, p = self.ui, self.ui.px
        win, body = self.dialogue("Найти слово")
        names = SEARCH_LANGUAGES.copy()
        def warn(error):
            record("lookup", error)
            ui.label(body, "Часть локальных дополнений не удалось прочитать.", 13, RED).pack(anchor="w")
        extra = {row["lang"] for row in weekly.reviewed(CACHE/"weekly", warn)} - names.keys()
        for code in sorted(extra):
            names[code] = ("Deutsch" if code == "de" else code.upper()) + " (пилот)"
        languages = tk.Frame(body, bg=PAPER)
        languages.pack(fill="x")
        active = language
        buttons = {}

        def select(code):
            nonlocal active
            active = code
            for key, button in buttons.items():
                button.configure(style="Action.TButton" if key == code else "Light.TButton")
            query.focus_set()
            show("Введите слово на выбранном языке")

        for i, (code, name) in enumerate(names.items()):
            button = ui.button(languages, name, lambda c=code: select(c))
            if code in project.NAMES or code == "de":
                button.flag = language_flag(win, code, p(18))
                button.configure(image=button.flag, compound="left")
            row, column = divmod(i, 5)
            languages.columnconfigure(2*column, weight=1, uniform="languages")
            if column:
                languages.columnconfigure(2*column-1, minsize=p(6))
            button.grid(row=row, column=2*column, sticky="ew", pady=(p(6) if row else 0, 0))
            buttons[code] = button

        row = tk.Frame(body, bg=PAPER)
        row.pack(fill="x", pady=p(14))
        input_box = tk.Frame(row, bg=PAPER)
        input_box.pack(side="left", fill="both", expand=True, padx=(0, p(8)))
        field = ui.card(input_box, gap=0, fill=CLOUD, inset=(12, 8), radius=9, expand=True)
        query = tk.Entry(field, relief="flat", font=ui.font(16), bg=CLOUD, fg=INK,
                         insertbackground=INK, bd=0, width=22, highlightthickness=0)
        query.pack(fill="x", expand=True)
        tk.Frame(body, bg=CLOUD, height=p(2)).pack(fill="x")
        output = tk.Text(body, height=8, width=54, font=ui.font(14), relief="flat", wrap="word",
                         bg=PAPER, fg=INK, bd=0, highlightthickness=0, state="disabled", spacing3=p(5))
        output.pack(fill="both", expand=True, pady=(p(14), 0))
        output.tag_configure("title", foreground=PRIMARY, font=ui.font(13, True))
        output.tag_configure("word", font=ui.font(17, True))
        output.tag_configure("hint", foreground=MUTED)
        catalog = WordCatalog()

        def show(message="", rows=(), more=False):
            output.configure(state="normal")
            output.delete("1.0", "end")
            if message:
                output.insert("end", message, "hint")
            for entry in rows:
                form = entry.get("formOf")
                label = f"Словоформа от {form['lemma']}" if form else "Основная форма"
                if entry.get("local"):
                    label = "Локальное дополнение (пилот)"
                output.insert("end", label + "\n", "title")
                for code, text in entry["terms"].items():
                    if text:
                        output.insert("end", code.upper() + "  ", "hint")
                        output.insert("end", text + "     ", "word")
                output.insert("end", "\n" + display_sense(entry) + "\n\n", "hint")
            if more:
                output.insert("end", "Показана часть совпадений.", "hint")
            output.yview_moveto(0)
            output.configure(state="disabled")

        def result(value, error):
            for widget in (query, submit, *buttons.values()):
                widget.configure(state="normal")
            query.focus_set()
            if error:
                record("lookup", error)
                show("Не удалось загрузить словарь. Проверьте подключение.")
                return
            rows, more = value
            show("" if rows else "Слово не найдено", rows, more)

        def search(event=None):
            if submit.instate(["disabled"]):
                return
            word, lang = query.get().strip(), active
            if not 1 <= len(word) <= 128:
                show("Введите от 1 до 128 символов")
                return
            for widget in (query, submit, *buttons.values()):
                widget.configure(state="disabled")
            show("Ищем…")
            def lookup():
                local = weekly.local_matches(lang, word, CACHE/"weekly")
                local += project.local_labels(lang, word)
                if lang not in project.NAMES or lang in project.PILOT:
                    return local, False
                try:
                    rows, more = catalog.lookup(lang, word)
                except OSError:
                    if local:
                        return local, True
                    raise
                return local + rows, more
            background(win, lookup, result)
        submit = ui.button(row, "Найти", search, "Action")
        submit.pack(side="right")
        query.bind("<Return>", search)
        select(active)
        if example:
            query.insert(0, example)
            search()
        win.update_idletasks()
        win.minsize(win.winfo_reqwidth(), win.winfo_reqheight())
        return win

    def configure(self, folder=None, completed=None):
        ui, p = self.ui, self.ui.px
        folder = folder or self.folder
        if not folder or not folder.is_dir():
            self.problem("Папка недоступна. Выберите текущее расположение проекта.")
            return
        try:
            current = project.read_config(folder) or {}
            connected = project.read_content(folder) or {}
        except (OSError, ValueError, TypeError):
            self.problem("Проверьте папку проекта, wordbricks.json и wordbricks.connect.json")
            return
        same = "source" in current
        source = self.source if folder == self.folder else None
        choices = list(project.NAMES)
        ui_targets = {row["locale"] for row in current.get("languages", [])}
        content_targets = set(connected.get("languages", ()))
        win, form = self.dialogue("Локализация проекта")
        win.title("WordBricks SDK — " + folder.name)
        win.grab_set()
        interface = tk.BooleanVar(win, self.ui_module.get())
        content = tk.BooleanVar(win, self.content_module.get())
        modules = tk.Frame(form, bg=PAPER)
        modules.pack(fill="x", pady=(0, p(12)))
        self.module_controls(modules, interface, content, lambda: refresh(modules_changed=True))
        different = bool(same and connected and (current["source"] != connected["source"]
                                                   or ui_targets != content_targets))
        confirmed = tk.BooleanVar(win, False)
        base_content = bool(connected and (not same or not interface.get()))
        initial = connected if base_content else current
        targets = content_targets if base_content else ui_targets
        line = tk.Frame(form, bg=PAPER)
        line.pack(fill="x")
        ui.label(line, "Исходный язык", 17, INK, True).pack(side="left")
        picker = ttk.Combobox(line, width=13, font=ui.font(14), state="readonly",
                              style="W.TCombobox", values=list(project.NAMES.values()))
        picker.current(choices.index(initial.get("source", choices[0])))
        picker.pack(side="right")
        flag = ui.label(line)
        flag.pack(side="right", padx=p(8))
        flags = {code: language_flag(win, code, p(24)) for code in choices}
        ui.label(form, "Языки перевода", 16, INK, True).pack(anchor="w", pady=(p(10), p(7)))
        buttons = tk.Frame(form, bg=PAPER)
        buttons.pack(fill="x")
        ui.style.configure("Labels.SDK.TCheckbutton", font=ui.font(15, True), foreground=INK,
                           background=PAPER, focuscolor=PRIMARY)
        selected = {code: tk.BooleanVar(win, code in targets) for code in choices}
        ui.divider(form, 10)
        details = tk.Frame(form, bg=PAPER)
        details.pack(fill="x")
        file_row = tk.Frame(details, bg=PAPER)
        use_words = tk.BooleanVar(win, not same or "wordSource" in current)
        ttk.Checkbutton(file_row, text="Слова из словаря", variable=use_words, cursor=ui.select,
                        style="Labels.SDK.TCheckbutton").pack(side="left")
        ui.label(file_row, "CC BY-SA 4.0", 12, MUTED).pack(side="left", padx=p(6))
        row = tk.Frame(details, bg=PAPER)
        ui.label(row, "Платформа Connect", 15, INK, True).pack(side="left")
        platform = ttk.Combobox(row, width=11, state="disabled" if connected else "readonly",
                                style="W.TCombobox", font=ui.font(14), values=list(connect_install.PATHS))
        platform.set(connected.get("platform") or connect_install.detect(folder) or "Web")
        platform.pack(side="right")
        download_models = tk.BooleanVar(win, False)
        model_row = ttk.Checkbutton(details, variable=download_models, cursor=ui.select,
                                    command=lambda: show_destination(), style="Labels.SDK.TCheckbutton")
        cancelled = threading.Event()
        win.bind("<Destroy>", lambda event: cancelled.set() if event.widget == win else None, add=True)
        merge = ttk.Checkbutton(details, text="Заменить разные наборы языков одним", variable=confirmed,
                                command=lambda: refresh(), cursor=ui.select, style="Labels.SDK.TCheckbutton")
        destination = ui.label(form, size=13, color=MUTED, wraplength=p(494), justify="left")
        destination.pack(anchor="w", pady=(p(7), 0))

        def show_destination(*_):
            files = []
            if interface.get():
                target = project.project_path(folder)
                files.append(target.relative_to(folder).as_posix())
                header = folder / "Source" / "WordBricksLanguages.h"
                if target.parent == folder / "Content" / "WordBricks" or header.exists():
                    files.append("Source/WordBricksLanguages.h")
            if content.get():
                files.extend(["wordbricks.connect.json", connect_install.PATHS[platform.get()] + "/"])
            lines = ["В проекте   " + ", ".join(files)] if files else []
            if files:
                lines.append("В SDK   пути к папке и файлу строк в .work/project.json" if interface.get() and source
                             else "В SDK   путь к папке в .work/project.json")
            original = choices[picker.current()]
            active = [code for code in choices if code != original and selected[code].get()]
            model_row.pack_forget()
            if content.get() and active:
                plan = offline_models.plan(original, active)
                if plan["models"]:
                    size = f'{(plan["modelBytes"]+offline_models.RUNTIME["size"])/1_000_000:.1f}'.replace(".", ",")
                    model_row.configure(text=f"Скачать модели для новых фраз   ≈ {size} МБ")
                    model_row.pack(anchor="w", pady=(p(5), 0))
                    if download_models.get():
                        lines.append("Движок Bergamot из npm и модели Mozilla сохранятся в профиле SDK. Текст остаётся на устройстве.")
                else:
                    download_models.set(False)
                if plan["lookup"]:
                    lines.append("Только библиотека и правки автора   " + ", ".join(lang.upper() for lang in plan["lookup"]))
            else:
                download_models.set(False)
            if files and (original in project.PILOT or any(selected[code].get() for code in project.PILOT)):
                pilot = [code.upper() for code in project.PILOT if code == original or selected[code].get()]
                lines.append("Пилот " + ", ".join(pilot) + ". Проверьте перевод и контекст.")
            destination.configure(text="\n".join(lines))
            ui.fit(win, 540)

        platform.bind("<<ComboboxSelected>>", show_destination)
        info = ui.label(form, size=13, color=RED, wraplength=p(445), justify="left")
        info.pack(anchor="w", pady=(p(5), 0))
        tk.Frame(form, bg=BORDER, height=p(1)).pack(fill="x", pady=(0, p(14)))
        bottom = tk.Frame(form, bg=PAPER)
        bottom.pack(fill="x")

        def error(text):
            info.configure(text=text, fg=RED)
            ui.fit(win, 500)

        def apply(prepared=None):
            try:
                src = choices[picker.current()]
                selected_platform = platform.get() if content.get() else None
                if interface.get() and source:
                    try:
                        lang, _ = project.read_source(source)
                    except (OSError, ValueError):
                        error("Выберите доступный ARB или JSON либо отвяжите файл")
                        return
                    if lang != src:
                        error("Исходный язык должен совпадать с языком файла")
                        return
                project.connections()
                languages = [code for code in choices if selected[code].get()]
                if (interface.get() and project.read_config(folder) != (current or None)
                        or content.get() and project.read_content(folder) != (connected or None)):
                    error("Настройки изменились. Откройте проект заново")
                    return
                if content.get() and download_models.get() and prepared is None:
                    settings = project.content_config(selected_platform, src, languages)
                    controls = [*options.values(), picker, platform, merge, model_row, submit,
                                *modules.winfo_children(), *file_row.winfo_children()]
                    enabled = [(widget, widget.cget("state")) for widget in controls
                               if isinstance(widget, (ttk.Button, ttk.Checkbutton, ttk.Combobox))]
                    for widget, _ in enabled:
                        widget.configure(state="disabled")
                    info.configure(text="Загружаю и проверяю модели…", fg=PRIMARY)
                    def done(path, failure):
                        for widget, state in enabled:
                            widget.configure(state=state)
                        if failure:
                            error(str(failure) if isinstance(failure, ValueError) else
                                  "Не удалось загрузить модели. Повторите или снимите галочку.")
                        elif (path and content.get() and download_models.get() and platform.get() == settings["platform"]
                              and choices[picker.current()] == src and [k for k in choices if selected[k].get()] == languages):
                            apply(path)
                        else:
                            error("Выбор языков изменился. Проверьте настройки")
                    background(win, lambda: offline_models.install(settings, cancelled=cancelled), done)
                    return
                target = project.connect(folder, src, languages, words=interface.get() and use_words.get(),
                                         content=selected_platform,
                                         interface=interface.get())
                project.remember(folder, target, source, content_only=not interface.get())
                self.restore_project(active=folder)
                win.destroy()
                if prepared:
                    self.show_models(prepared, platform=selected_platform, completed=completed)
                elif completed:
                    completed()
            except (OSError, ValueError) as exc:
                record("build", exc)
                error(str(exc) if isinstance(exc, ValueError) else "Не удалось сохранить wordbricks.json")

        def refresh(event=None, *, modules_changed=False):
            nonlocal source, base_content
            if modules_changed:
                confirmed.set(False)
                editing_content = bool(connected and (not same or not interface.get()))
                if editing_content != base_content:
                    base_content = editing_content
                    lang = (connected if editing_content else current).get("source", choices[0])
                    picker.current(choices.index(lang))
                    for code, option in selected.items():
                        option.set(code in (content_targets if editing_content else ui_targets))
            if event and interface.get():
                source = None
            original = choices[picker.current()]
            flag.configure(image=flags[original])
            selected[original].set(False)
            column = 0
            for code, button in options.items():
                if code == original:
                    button.grid_remove()
                    continue
                button.grid(row=column//3, column=2*(column%3), sticky="ew", pady=p(2))
                column += 1
            for widget in (file_row, row, merge):
                widget.pack_forget()
            if interface.get():
                file_row.pack(fill="x")
            if content.get():
                row.pack(fill="x", pady=(p(5), 0))
            needs_consent = different and interface.get() and content.get()
            if needs_consent:
                merge.pack(anchor="w", pady=(p(5), 0))
            attach.configure(text=compact_name(source.name, 18) if source else "Выбрать ARB или JSON")
            if source:
                detach.pack(side="right")
            else:
                detach.pack_forget()
            hint = ""
            if not interface.get() and not content.get():
                hint = "Выберите хотя бы один модуль"
            elif not any(value.get() for value in selected.values()):
                hint = "Выберите хотя бы один язык перевода"
            elif needs_consent and not confirmed.get():
                hint = "Можно настроить модули по отдельности"
            submit.configure(state="disabled" if hint else "normal")
            if not hint and (same and not interface.get() or connected and not content.get()):
                hint = "Настройки второго модуля сохранятся"
            info.configure(text=hint, fg=MUTED)
            show_destination()

        def choose_strings():
            nonlocal source
            path = filedialog.askopenfilename(parent=win, title="Исходные строки интерфейса",
                                              filetypes=[("ARB или JSON", ("*.arb", "*.json"))])
            if path:
                try:
                    lang, _ = project.read_source(Path(path))
                except (OSError, ValueError):
                    error("Нужны строки с языком в имени файла (например, game_ru.json) или в @@locale")
                    return
                source = Path(path)
                picker.current(choices.index(lang))
                refresh()

        attach = ui.button(file_row, "", choose_strings)
        attach.pack(side="right")
        def detach_strings():
            nonlocal source
            source = None
            refresh()
        detach = ui.button(file_row, "Отвязать", detach_strings, "Link")
        submit = ui.form_actions(bottom, win, "Сохранить" if same or connected else "Подключить", apply)
        options = {}
        for index in range(3):
            buttons.columnconfigure(2*index, weight=1, uniform="languages")
            if index:
                buttons.columnconfigure(2*index-1, minsize=p(8))
        for code in choices:
            options[code] = ttk.Checkbutton(
                buttons, text=project.NAMES[code], command=refresh, variable=selected[code],
                image=flags[code], compound="left", cursor=ui.select, style="Option.SDK.TCheckbutton")
        picker.bind("<<ComboboxSelected>>", refresh)
        refresh()
        return win

    def show_models(self, path, *, platform, completed=None):
        ui, p = self.ui, self.ui.px
        win, form = self.dialogue("Локальный перевод готов")
        note = {"Web": "Разместите комплект на своём сайте в папке wordbricks-models. Нужен HTTPS или localhost.",
                "Unity": "Для подготовки в редакторе Unity укажите папку комплекта и путь к Node.js 22. Готовые переводы читаются в игре без Node.js.",
                "Flutter": "Для Android подключите эту папку как пакет wordbricks_offline. Для подготовки на компьютере используйте Node.js 22."}
        ui.label(form, note[platform] + " Пример доступен в разделе «Код для проекта».",
                 14, INK, wraplength=p(430), justify="left").pack(anchor="w")
        location = ttk.Entry(form, width=45)
        location.insert(0, str(path))
        location.configure(state="readonly")
        location.pack(fill="x", pady=p(12))
        bar = tk.Frame(form, bg=PAPER)
        bar.pack(fill="x")
        def copy():
            self.root.clipboard_clear()
            self.root.clipboard_append(str(path))
            button.configure(text="Скопировано")
        button = ui.button(bar, "Скопировать путь", copy)
        button.pack(side="left")
        def done():
            win.destroy()
            if completed:
                completed()
        ui.button(bar, "Готово", done, "Action").pack(side="right")
        ui.fit(win, 450)
        return win

    def preview(self):
        if self.content_only():
            return self.guide("phrases", page=1)
        if self.folder:
            try:
                return preview.edit_project(self, self.folder, self.source, background=background)
            except ValueError as exc:
                self.problem(str(exc))
                return
            except OSError:
                self.problem("Проверьте wordbricks.json и файл строк в настройках языков")
                return
        config = project.manifest("ru", [code for code in project.NAMES if code != "ru"])
        return preview.open_window(self.root, None, config, ui=self.ui)

    def previous_audit(self):
        try:
            saved = weekly.read(CACHE / "latest-audit.json", 1024 * 1024)
            release, result = saved["release"], saved["audit"]
            if (valid_release(release["version"], release["manifest"])
                    and release["version"] == result["version"] and type(result["checked"]) == int
                    and result["checked"] > 0 and type(result["missing"]) == int
                    and [row["block"] for row in result["blocks"]] == list(range(BLOCKS))
                    and all(type(row["checked"]) == int and type(row["missing"]) == int
                            and 0 <= row["missing"] <= row["checked"] for row in result["blocks"])
                    and sum(row["missing"] for row in result["blocks"]) == result["missing"]
                    and sum(row["checked"] for row in result["blocks"]) == result["checked"]):
                return saved
        except (OSError, ValueError, TypeError, KeyError, IndexError):
            pass
        return None

    def help_data(self):
        from tkinter import messagebox
        if self.state != "off" or self.week_busy or self.pulse_busy:
            return
        folder = CACHE / "weekly"
        try:
            items = participation.pending(folder)
        except (OSError, ValueError):
            self.problem("Не удалось проверить папку отложенных ответов")
            return
        win, body = self.dialogue("Данные помощи")
        ui, p = self.ui, self.ui.px
        win.grab_set()
        def line(text):
            ui.label(body, text, 14, INK, wraplength=p(448), justify="left").pack(anchor="w", pady=(0,p(10)))
        line(f"Пакетов к отправке на этом компьютере: {len(items)}. "
             "Новые отправки возможны только после включения помощи.")
        line("Удаление действует только на этом устройстве. Переводы, квитанции, счётчики ИИ "
             "и уже переданные данные сохранятся.")
        line("Сервер хранит принятые ответы без автоматического удаления. "
             "По вопросам удаления обратитесь в поддержку Ветки.")
        ui.button(body, "Связаться с поддержкой", lambda: webbrowser.open(
            "https://wordbricks.vet-ka.uz/support"), "Link").pack(anchor="w", pady=(0,p(10)))
        def clear():
            title = "Удалить отложенные пакеты?" if items else "Сбросить номер участника?"
            notice = (f"Неотправленные пакеты ({len(items)}) будут удалены без возможности восстановления."
                      if items else "При следующем включении облачной помощи будет создан новый номер.")
            if not self.ask(messagebox.askyesno, title, notice, parent=win, default="no"):
                return
            win.destroy()
            if self.state != "off" or self.week_busy or self.pulse_busy:
                return
            try:
                if items:
                    participation.discard(folder, items)
                else:
                    participation.forget_device(folder)
                self.update_stopped_notice()
                self.render()
            except (OSError, ValueError):
                self.problem("Проверьте папку WordBricks и откройте данные помощи заново")
        if items or (instance.home()/"contributor.json").is_file():
            ui.form_actions(body, win, "Удалить пакеты" if items else "Сбросить номер", clear)
        else:
            line("Номер участника не сохранён.")
            ui.button(body, "Закрыть", win.destroy, "Soft").pack(anchor="e")
        ui.fit(win, 500)
        return win

    def update_stopped_notice(self):
        try:
            count = len(participation.pending(CACHE / "weekly"))
            self.stopped_notice = f"Автозапуск выключен. Пакетов к отправке: {count}"
        except (OSError, ValueError):
            self.stopped_notice = "Не удалось проверить папку ответов"

    def change_login(self):
        if self.state != "off":
            self.save_help(register=self.login_choice.get())

    def save_help(self, *, register=None):
        """Only an explicit login choice persists participation. AI is always per process."""
        path = instance.home() / "help.json"
        if self.state == "off":
            register = False if self.login_enabled or register is not None else None
        if register is not None:
            self.login_warning = ""
            self.login_enabled = register
        try:
            if self.login_enabled:
                mode = "paused" if self.state == "paused" else "on"
                save_result(path, encode(dict(mode=mode, scope=self.help_scope, login=True,
                    onlyHelp=self.only_help, turbo=self.turbo.get(), effort=self.effort, ai=None)))
            elif register is False or self.state == "off" and getattr(self, "legacy_permission", False):
                path.unlink(missing_ok=True)
                self.legacy_permission = False
        except (OSError, ValueError, TypeError):
            self.login_enabled = False
            register = False
            self.login_warning = "Не удалось сохранить настройки. Проверьте папку WordBricks"
            try:
                path.unlink(missing_ok=True)
            except OSError:
                self.problem("Не удалось удалить старые настройки помощи. Проверьте права на папку WordBricks.")
        if register is not None:
            try:
                login_start.configure(self.login_enabled, self.only_help)
            except (OSError, ValueError):
                self.login_warning = ("Автозапуск недоступен. Проверьте настройки входа" if register
                                      else "Проверьте отключение WordBricks в автозапуске системы")
                self.login_enabled = False
                if register:
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:
                        self.problem("Проверьте разрешение запуска при входе в настройках системы.")
        self.render()

    def restore_help(self, *, at_login=False):
        path = instance.home() / "help.json"
        try:
            saved = weekly.read(path, 1024)
            if not isinstance(saved,dict) or saved.get("mode") not in ("on","paused"):
                return False
            legacy = set(saved) == {"mode","scope"}
            if legacy:
                # Prior releases only offered resumption on manual launch.
                if self.only_help or at_login:
                    return False
            elif (set(saved)-{"effort"}!={"mode","scope","login","onlyHelp","turbo","ai"}
                    or type(saved.get("effort",1)) is not int or saved.get("effort",1) not in self.efforts
                    or saved["onlyHelp"] is not self.only_help or type(saved["turbo"]) is not bool
                    or saved["login"] is not True):
                return False
            folder = CACHE/"weekly"
            if ((self.only_help and weekly.enabled(folder)!=weekly.CLOUD)
                    or saved["scope"] != weekly.resume_scope(folder)):
                return False
        except (OSError, ValueError, TypeError):
            return False
        self.help_scope = saved["scope"]
        self.login_enabled = saved.get("login",False)
        self.legacy_permission = legacy
        turbo = saved.get("turbo",False) and weekly.enabled(folder)==weekly.CLOUD
        self.effort = saved.get("effort",1)
        self.turbo.set(turbo)
        self.capacity.turbo = turbo
        # Revoke pre-0.23 unattended CLI grants before doing any work, even after rollback.
        if saved.get("ai") is not None:
            self.ai_hint = "Подтвердите ИИ заново на этот сеанс"
            try:
                save_result(path, encode(dict(saved, ai=None)))
            except (OSError, ValueError):
                self.login_warning = "Не удалось сбросить старое разрешение ИИ. Проверьте папку WordBricks"
                self.login_enabled = False
                self.render()
                return False
        if saved["mode"] == "paused":
            self.state, self.resume_state = "paused", "restart"
            self.render()
        else:
            self.poll_release()
        return True

    def check_now(self):
        if self.state in ("waiting", "retry") and not self.week_busy:
            self.cancel_timer()
            self.poll_release()

    def cancel_timer(self):
        self.cancel_week()
        self.next_check = None
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None

    def stop_ai(self, hint=""):
        self.dismiss_reminder()
        if self.review_worker:
            self.review_worker.cancelled = True
        self.review_worker = None
        self.ai_help.set(False)
        self.ai_hint = hint
        self.render_ai()

    def change_effort(self, event):
        index = self.effort_picker.current()
        if index<0 or self.efforts[index]==self.effort:
            return
        target = self.efforts[index]
        worker = self.review_worker
        if worker:
            if reviewer.limits(target) > reviewer.limits(worker.effort):
                # Restore the old setting even while a native dialog runs its event loop.
                self.effort_picker.current(self.efforts.index(self.effort))
                if (not self.confirm_agent(worker.agent, effort=target) or
                        worker is not self.review_worker or worker.cancelled):
                    return
            worker.effort = target
        self.effort = target
        self.cycle_done, self.cycle_start = 0, None
        if self.state!="off":
            self.save_help()
        else:
            self.render()
        if self.state=="waiting" and not self.week_busy:
            self.cancel_week()
            self.run_week()

    def collection_delay(self, message, setting, started):
        delay = message.seconds
        if setting!=self.effort or setting!=100 or not message.collected:
            return delay
        if not self.cycle_done:
            self.cycle_start = started
        self.cycle_done += message.collected
        if self.cycle_done < setting:
            # Release the UI and pace calls from computers sharing a connection.
            return 110
        if delay == cloud.PERIOD:
            delay = max(110, cloud.PERIOD-int((datetime.now()-self.cycle_start).total_seconds()))
        self.cycle_done, self.cycle_start = 0, None
        return min(delay,cloud.PERIOD)

    def toggle_pace(self):
        self.pace_open = not self.pace_open
        self.show_pace()
        self.resize()
        if self.pace_open:
            self.viewport.reveal(self.pace)

    def show_pace(self):
        active = self.state != "off"
        if active:
            self.login_check.pack(side="left")
        else:
            self.login_check.pack_forget()
        # Never tuck a running job, an AI warning or a non-default workload away.
        always = active or self.only_help or self.turbo.get() or self.effort != 1 or self.ai_hint
        if always:
            self.pace_button.pack_forget()
        else:
            self.pace_button.configure(text="Свернуть" if self.pace_open else "Усилие и ИИ")
            self.pace_button.pack(side="right")
        if always or self.pace_open:
            self.pace.pack(fill="x", pady=(self.ui.px(12), 0))
        else:
            self.pace.pack_forget()

    def change_turbo(self):
        self.capacity.turbo = self.turbo.get()
        if self.state!="off":
            self.save_help()
        if self.state=="waiting" and not self.week_busy:
            self.cancel_week()
            self.run_week()
        self.render_ai()

    def cancel_week(self):
        if self.week_retry is not None:
            self.root.after_cancel(self.week_retry)
            self.week_retry = None

    def render_ai(self, *, fit=True):
        self.show_pace()
        if self.only_help:
            self.ai_status.configure(text="Без проектов и ИИ")
            return
        worker = self.review_worker
        calls, positions = reviewer.limits(self.effort)
        limit = f"В сутки до {calls} запусков\nи {positions} позиций"
        text = self.ai_hint or (limit + "\nПо вашему тарифу")
        color = RED if self.ai_hint else MUTED
        if worker:
            left, room = worker.remaining()
            status = ("Проверяет" if worker.running else "Пауза" if self.state == "paused"
                      else "Лимит до 00:00" if not worker.allocation()
                      else "ПК занят" if self.capacity.busy
                      else "Ждём сеть" if self.queue_stage == "retry"
                      else "Ждём других" if self.queue_stage == "peer" else "Ждёт задания")
            text = (f"{worker.agent.name}   {status}\nОсталось запусков {left}/{calls}"
                    f"\nПозиций {room}/{positions}")
            color = TEAL if worker.running else MUTED
            if worker.retry_at > time.time() and self.state != "paused":
                when = datetime.fromtimestamp(worker.retry_at).strftime("%H:%M:%S")
                text = f"{worker.agent.name}   Сбой\nПовтор после {when}\nЗапросы по вашему тарифу"
                color = AMBER
        changed = text != self.ai_status.cget("text")
        self.ai_status.configure(text=text, fg=color)
        if fit and changed:
            self.resize()

    def pass_reminder(self):
        worker = self.review_worker
        if (not self.restart or self.only_help or not self.updates.pending or not self.help_scope
                or not self.ai_help.get() or not worker or worker.failed or worker.cancelled
                or worker.agent_changed):
            return
        mode = "hidden" if self.root.state() in ("withdrawn", "iconic") else "open"
        os.environ[AI_REMINDER] = "|".join((self.updates.pending[0], mode, worker.agent.name,
                                           review_stamp(worker, self.help_scope)))

    def hide_ai_notice(self):
        if self.ai_notice is not None:
            self.ai_notice.destroy()
            self.ai_notice = None

    def dismiss_reminder(self):
        self.ai_reminder = None
        self.hide_ai_notice()

    def remind_ai(self):
        if not self.ai_reminder or self.ai_notice is not None:
            return
        _, name, stamp = self.ai_reminder
        if self.only_help or self.review_worker:
            self.dismiss_reminder()
            return
        if self.root.state() in ("withdrawn", "iconic"):
            # A transient dialog attached to a hidden parent is also hidden.
            self.ai_notice = self.ui.update_notice(SDK, name, self.show, self.dismiss_reminder)
            self.root.after(20_000, self.hide_ai_notice)
            return
        self.dismiss_reminder()
        if self.ai_check.cget("state") == "disabled":
            self.stop_ai("Проверка ИИ недоступна в этом режиме")
            return
        try:
            agent = reviewer.installed(name)
        except (OSError, ValueError):
            self.stop_ai(f"{name} недоступен. Проверьте «Мой ИИ»")
            return
        self.start_ai(agent, reminder=stamp)

    def confirm_agent(self, agent, *, after_update=False, effort=None):
        from tkinter import messagebox
        calls, positions = reviewer.limits(self.effort if effort is None else effort)
        if effort is not None:
            return self.ask(messagebox.askokcancel, "Повысить лимит ИИ?",
                f"При усилии ×{effort} для {agent.name} доступно до {calls} запусков "
                f"и {positions} позиций в сутки. Уже потраченное учитывается. "
                "Расход по вашему тарифу может вырасти.", parent=self.root, default="cancel")
        entry = "\n".join(agent.command())
        intro = (f"Продолжить проверку с {agent.name} в WordBricks SDK {SDK}?\n"
                 "После обновления ИИ выключен до подтверждения.\n\n" if after_update else "")
        return self.ask(messagebox.askokcancel, "Разрешить проверку с ИИ?",
            intro + f"{agent.name} получит открытые слова или реплики, контекст и язык перевода. "
            "Запросы могут уходить провайдеру и расходуют ваш тариф. "
            "Проверьте программу и аккаунт. SDK не видит, кто оплачивает запросы."
            f"\n\n{entry}\n\nДо {calls} запусков и {positions} позиций в сутки по Ташкенту, "
            "включая «Турбо». Это не лимит стоимости. "
            "Перед сменой аккаунта выключите ИИ."
            "\n\nРазрешаете использовать тариф текущего аккаунта до выхода из SDK?"
            + (" Вместе с ИИ включится разовая помощь словарю." if self.state == "off" else ""),
            parent=self.root, default="cancel")

    def start_ai(self, agent, *, reminder=None):
        if self.only_help or self.ai_check.cget("state") == "disabled" or self.review_worker:
            return
        session = self.session
        try:
            if agent != reviewer.installed(agent.name):
                self.stop_ai("Агент изменился. Выберите снова")
                return
            candidate = reviewer.Reviewer(agent, effort=self.effort)
            if reminder is not None:
                if review_stamp(candidate, weekly.resume_scope(CACHE / "weekly")) != reminder:
                    self.stop_ai("Изменились агент или профиль. Включите «Мой ИИ» заново")
                    return
                approved = self.confirm_agent(agent, after_update=True)
            else:
                approved = self.confirm_agent(agent)
            if (not approved or session != self.session or self.ai_check.cget("state") == "disabled"
                    or candidate.effort != self.effort):
                self.stop_ai()
                return
            if reminder is not None and (not candidate.same_agent() or
                    review_stamp(candidate, weekly.resume_scope(CACHE / "weekly")) != reminder):
                self.stop_ai("Изменились агент или профиль. Включите «Мой ИИ» заново")
                return
            self.review_worker = candidate
        except (OSError, ValueError):
            self.stop_ai("Проверьте настройки ИИ")
            return
        self.ai_hint = ""
        self.ai_help.set(True)
        self.render_ai()
        if self.state == "off":
            self.toggle_job()
        else:
            self.save_help()
            if self.state == "waiting" and not self.week_busy:
                self.check_now()

    def change_ai(self):
        self.dismiss_reminder()
        if self.only_help or not self.ai_help.get():
            self.stop_ai()
            if self.state != "off":
                self.save_help()
            return
        self.ai_help.set(False)
        agents = reviewer.discover()
        if not agents:
            self.stop_ai("Агент не найден. Откройте «?»")
        elif len(agents) == 1:
            self.start_ai(agents[0])
        else:
            win, body = self.dialogue("Выберите ИИ для проверки")
            def select(agent):
                win.destroy()
                self.start_ai(agent)
            for agent in agents:
                self.ui.button(body, agent.name, lambda a=agent: select(a), "Soft").pack(
                    fill="x", pady=(0,self.ui.px(7)))
            self.ui.cancel(body, win)
            win.grab_set()

    def toggle_job(self):
        self.stop_load()
        self.week_status = ""
        self.session += 1
        self.cancel_timer()
        self.book, self.results, self.resume_state = None, [], None
        if self.state == "off":
            try:
                folder = CACHE / "weekly"
                if not (folder/"slot.json").exists():
                    weekly.write_once(folder/"slot.json",weekly.CLOUD)
                if self.only_help and weekly.enabled(folder) != weekly.CLOUD:
                    raise ValueError("This mode needs a cloud profile")
                self.help_scope = weekly.resume_scope(folder)
            except (ValueError, TypeError, OSError) as error:
                self.stop_ai()
                self.problem("Нет доступа к папке данных WordBricks. Проверьте права на запись."
                             if isinstance(error, PermissionError) else "Проверьте режим помощи и папку обмена")
                return
            self.pool_idle = 0
            self.stopped_notice = ""
            self.capacity = Capacity()
            self.capacity.turbo = self.turbo.get()
            self.poll_release()
        else:
            self.help_scope = None
            self.cycle_done, self.cycle_start = 0, None
            self.turbo.set(False)
            self.stop_ai()
            self.state = "off"
            self.update_stopped_notice()
        self.save_help()

    def poll_release(self):
        self.timer = None
        self.cancel_week()
        session = self.session
        self.state = "loading"
        self.render()

        previous = self.saved["release"] if self.saved else None

        def loaded(book, error):
            if self.session != session:
                return
            self.book = book
            if error:
                record("contribute", error)
            else:
                self.last_check = datetime.now()
            after = "retry" if error else "waiting" if book is None else "running"
            if book:
                self.results = []
            if self.state == "paused":
                self.resume_state = after
            else:
                self.resume(after)

        gate = self.capacity
        background(self.root, lambda: next_audit(previous, checkpoint=gate.checkpoint), loaded, gate=gate)

    def pause_job(self):
        if self.state == "paused":
            if self.resume_state == "restart":
                self.poll_release()
            else:
                self.resume(self.resume_state)
        elif self.state != "off":
            self.cancel_timer()
            self.resume_state, self.state = self.state, "paused"
            self.render()
        self.save_help()

    def resume(self, state):
        self.state = state
        if state == "running":
            self.step()
            return
        if state == "waiting":
            self.run_week()
        if state in ("waiting", "retry"):
            delay = 6 * 3600 if state == "waiting" else 1800
            self.next_check = datetime.now() + timedelta(seconds=delay)
            self.timer = self.root.after(delay * 1000, self.poll_release)
        self.render()

    def report_presence(self):
        # Only the real primary instance schedules this. No ping on manual
        # pause, after disabling help, or in offline/numbered modes.
        self.pulse_timer = self.root.after(240_000, self.report_presence)
        if self.pulse_busy or self.state in ("off","paused") or not self.help_scope:
            return
        if self.capacity.busy:
            stage = "load"
        elif self.review_worker and self.review_worker.running:
            stage = "reviewing"
        elif self.state == "retry":
            stage = "retry"
        elif self.state != "waiting":
            stage = "checking"
        elif self.week_busy:
            stage = "collecting"
        else:
            stage = self.queue_stage
        gate, scope = self.capacity, self.help_scope
        self.pulse_busy = True
        def ping():
            if not gate.stopped and self.state not in ("paused", "off"):
                cloud.pulse(CACHE/"weekly", scope, stage)
        def done(value,error):
            self.pulse_busy = False
            if self.state == "off":
                self.render()
        background(self.root, ping, done)

    def run_week(self, retry=False):
        if retry:
            self.week_retry = None
        folder = CACHE/"weekly"
        if self.state != "waiting" or self.week_busy or not (folder/"slot.json").is_file():
            return
        try:
            if weekly.read(folder/"slot.json",128) is None:
                return
        except (OSError,ValueError):
            self.week_status = "Проверьте настройки помощи"
            return
        worker = self.review_worker
        retry_at = worker.retry_at if worker else 0
        if retry_at > time.time():
            self.wait_for_agent(retry_at)
            return
        self.week_busy = True
        gate = self.capacity
        setting, progress, started = self.effort, self.cycle_done, datetime.now()
        self.week_status = "Проверяем задания…"
        def done(message, error):
            self.week_busy = False
            if gate.stopped:
                if self.state == "off":
                    self.update_stopped_notice()
                    self.render()
                if self.state == "waiting":
                    self.run_week()
                    self.render()
                return
            if error:
                review_error = isinstance(error, reviewer.ReviewError)
                record("review" if review_error else "contribute", error)
                try:
                    coordinated = weekly.enabled(folder) in (weekly.POOL,weekly.CLOUD)
                except (OSError, ValueError):
                    coordinated = False
                if worker and worker.failed and worker is self.review_worker:
                    if (self.state == "waiting" and not worker.cancelled and not retry_at
                            and review_error and error.code in reviewer.RETRYABLE):
                        # Keep the spent batch reserved. Only the normal queue can supply new work.
                        worker.retry_at = math.ceil(time.time()) + reviewer.RETRY_SECONDS
                        worker.failed = False
                        self.wait_for_agent(worker.retry_at)
                        self.render()
                        return
                    self.week_status = "Сбор продолжится без ИИ"
                    if self.state == "waiting":
                        self.week_retry = self.root.after(15_000, lambda: self.run_week(True))
                    reason = {"agent-changed": "Изменился агент или профиль. Подтвердите заново",
                              "cli-timeout": "Время ожидания истекло",
                              "cli-reply": "Ответ не прошёл проверку",
                              "cli-exit": "Проверьте вход и версию CLI",
                              "cli-local": "Проверьте доступ к файлам"}.get(
                                  error.code if review_error else "", "Проверьте настройки ИИ")
                    self.stop_ai(f"{worker.agent.name}. {reason}")
                    self.save_help()
                elif coordinated and self.state == "waiting":
                    self.queue_stage = "retry"
                    self.failures = min(self.failures + 1, 4)
                    minutes = (1, 2, 5, 15)[self.failures-1]
                    self.week_status = f"Партия недоступна. Повтор через {minutes} мин"
                    self.week_retry = self.root.after(minutes*60_000, lambda: self.run_week(True))
                else:
                    self.week_status = "Партия недоступна. Повтор при следующей сверке"
            else:
                self.week_status = message
                self.failures = 0
                self.queue_stage = getattr(message,"stage","waiting")
                if self.state == "waiting" and isinstance(message,cloud.Status):
                    delay = self.collection_delay(message,setting,started)
                    if delay <= cloud.PERIOD:
                        self.week_status += ". Следующий запрос в " + (datetime.now()+timedelta(seconds=delay)).strftime("%H:%M")
                    self.week_retry = self.root.after(delay*1000, lambda: self.run_week(True))
                elif self.state == "waiting" and (isinstance(message, pool.Accepted) or message == pool.IDLE):
                    if message == pool.IDLE:
                        minutes = min(15 * 2**self.pool_idle, 360)
                        self.pool_idle = min(self.pool_idle + 1, 5)
                        delay = minutes * 60
                        if self.next_check and self.next_check <= datetime.now() + timedelta(seconds=delay):
                            self.week_status += ". Проверим в " + self.next_check.strftime("%H:%M")
                            delay = 0
                        else:
                            self.week_status += f". Проверим через {minutes} мин"
                    else:
                        self.pool_idle = 0
                        # At most six dual-mode iterations (three calls each) per 125 seconds.
                        delay = 22 if worker else 15
                    if delay:
                        self.week_retry = self.root.after(delay * 1000, lambda: self.run_week(True))
            self.render()
        self.watch_load()
        scope = self.help_scope
        turbo = getattr(gate,"turbo",False)
        def work():
            gate.checkpoint()
            target = setting or gate.auto_effort
            count = min(cloud.BATCH_SIZE,target-progress)
            return weekly.tick(folder, checkpoint=gate.checkpoint, scope=scope,
                               refresh=not retry, review=worker, turbo=turbo, effort=target, count=count)
        background(self.root, work, done, gate=gate)

    def wait_for_agent(self, retry_at):
        self.cancel_week()
        self.queue_stage = "retry"
        self.week_status = "После сбоя ИИ проверим новое задание"
        delay = max(1, math.ceil((retry_at - time.time()) * 1000))
        self.week_retry = self.root.after(delay, lambda: self.run_week(True))

    def stop_load(self):
        self.capacity.stop()
        if self.load_timer is not None:
            self.root.after_cancel(self.load_timer)
            self.load_timer = None

    def watch_load(self):
        # Only the Tk thread samples the OS. No monitoring between scheduled checks.
        due = self.state in ("loading", "running") or self.state == "waiting" and self.week_busy
        if not due or self.capacity.stopped:
            if self.load_timer is not None:
                self.root.after_cancel(self.load_timer)
                self.load_timer = None
            if not self.capacity.stopped:
                self.capacity.hold()
        elif self.load_timer is None:
            delay = self.capacity.sample()
            self.load_timer = self.root.after(delay, self.sample_load)

    def sample_load(self):
        self.load_timer = None
        old_reason = self.capacity.reason
        self.watch_load()
        if self.review_worker:
            self.render_ai()
        if self.state == "running" and self.timer is None and self.capacity.ready.is_set():
            self.step()
        elif self.capacity.reason != old_reason:
            self.render()

    def step(self):
        self.timer = None
        if self.state != "running":
            return
        if not self.capacity.ready.is_set():
            self.render()
            return
        try:
            self.results.append(audit(self.book, len(self.results)))
            if len(self.results) == BLOCKS:
                result = audit_summary(self.results, self.book.digest)
                saved = {"release": self.book.release, "audit": result}
                save_result(CACHE / "latest-audit.json", encode(saved))
                self.saved = saved
                self.book = None
                self.resume("waiting")
                return
            self.timer = self.root.after(self.capacity.delay, self.step)
        except Exception as exc:
            record("contribute", exc)
            self.book = None
            self.resume("retry")
            return
        self.render()

    def render(self):
        self.watch_load()
        active = self.state != "off"
        folder = CACHE/"weekly"
        try:
            role = weekly.enabled(folder) if (folder/"slot.json").exists() else weekly.CLOUD
            permitted = not self.only_help and (role == weekly.CLOUD or
                         (role == weekly.POOL and pool_link.credentials(folder).get("review")))
        except (OSError,ValueError):
            role, permitted = None, False
        self.turbo_check.configure(state="normal" if role==weekly.CLOUD else "disabled")
        self.effort_picker.configure(state="readonly" if role==weekly.CLOUD else "disabled")
        self.effort_picker.current(self.efforts.index(self.effort))
        note = f"До {self.effort*pool.CAP} позиций\nза цикл" if self.effort else "По нагрузке\nдо 80 позиций"
        if self.cycle_done:
            note = f"За цикл\n{self.cycle_done} из {self.effort} партий"
        self.effort_note.configure(text=note if role==weekly.CLOUD else "Для облачной\nочереди")
        if role!=weekly.CLOUD:
            self.turbo.set(False)
            self.capacity.turbo = False
        self.login_choice.set(self.login_enabled)
        self.login_check.configure(state="normal" if active else "disabled")
        self.ai_check.configure(state="normal" if permitted else "disabled")
        self.render_ai(fit=False)
        self.toggle.configure(text="Выключить" if active else "Включить",
                              style="Link.TButton" if active else "Light.TButton")
        if active:
            self.data_action.grid_remove()
            self.pause.configure(text="Продолжить" if self.state == "paused" else "Пауза")
            self.pause.grid(row=0, column=0, sticky="nsew")
        else:
            self.pause.grid_remove()
            self.data_action.grid(row=2, column=0, sticky="nsew")
            self.data_action.configure(state="disabled" if self.week_busy or self.pulse_busy else "normal")
        self.toggle.grid(row=2 if active else 0, column=0, sticky="nsew")

        progress = f"{len(self.results)} из {BLOCKS}"
        when = self.next_check.strftime("%H:%M") if self.next_check else ""
        done = f" {BLOCKS}/{BLOCKS}" if self.saved else ""
        caption = {"off": "До выхода из SDK. Автозапуск можно включить отдельно.",
                   "loading": "Проверяем версию словаря…", "running": "Проверено " + progress,
                   "paused": "Пауза сохранится после перезапуска." if self.login_enabled else "Пауза до продолжения или выхода.",
                   "retry": "Проверка недоступна. Повтор в " + when,
                   "waiting": f"Сверено{done} на ПК. Следующая проверка словаря в {when}"}[self.state]
        enabled = "Включена" if self.login_enabled else "До выхода"
        badge, color, fill = (enabled, TEAL, "#dbf6f0") if active else ("Выключена", MUTED, CLOUD)
        headline = "Добровольный сбор открытых слов"
        if self.only_help:
            headline = "Сбор открытых слов без проектов и ИИ"
        if self.state == "paused":
            badge, color, fill = "На паузе", AMBER, "#fff1d7"
            headline = "Сверено " + progress if self.resume_state == "running" else "Новые задания не запрашиваются"
        elif self.state == "retry":
            badge, color, fill = "Ошибка", RED, "#ffeaee"
            headline = "Не удалось проверить словарь"
        elif self.state == "waiting":
            headline = window_text(self.week_status) if self.week_status else "Локальная сверка завершена"
            if self.week_busy:
                headline = "Проверяем задания…"
        if self.capacity.reason and self.state in ("loading", "running", "waiting"):
            caption = window_text(self.capacity.reason).removeprefix("Автопауза, ")
            if self.state == "running":
                caption += ". Проверено " + progress
            if self.capacity.busy:
                badge, color, fill = "Автопауза", AMBER, "#fff1d7"
                headline = "Продолжим, когда снизится нагрузка"
        if not active and not self.only_help:
            headline = "Добровольная сверка открытых слов до выхода из SDK"
            caption = "Автозапуск и ИИ по вашему тарифу включаются отдельно."
        if not active and self.stopped_notice:
            caption = "Завершаем текущую операцию…" if self.week_busy or self.pulse_busy else self.stopped_notice
        if self.login_warning:
            caption = self.login_warning
            color, fill = RED, "#ffeaee"
        self.badge.configure(text=badge, fg=color, bg=fill)
        self.week_note.configure(text=headline, fg=color if active else INK, font=self.ui.font(14, active))
        self.status.configure(text=caption, fg=RED if self.state == "retry" or self.login_warning else MUTED)
        self.draw_progress()
        if self.state != "running" or len(self.results) == 1 or self.capacity.busy:
            self.resize()
        if self.tray:
            try:
                self.root.tk.call("tk", "systray", "configure", "-text", "WordBricks SDK — " + caption)
            except tk.TclError:
                self.remove_tray()
                self.render_close()
                self.show()

    def draw_progress(self, event=None):
        self.progress.delete("all")
        show = self.state == "running" or self.state == "paused" and self.resume_state == "running"
        self.progress.configure(bg=CLOUD if show else PAPER)
        if show and self.results:
            w = self.progress.winfo_width() * len(self.results) / BLOCKS
            self.progress.create_rectangle(0, 0, w, self.progress.winfo_height(), fill="#60c4b6", outline="")

    def install_tray(self):
        root = self.root
        if root.tk.call("tk", "windowingsystem") not in ("win32", "aqua"):
            return
        try:
            title = "WordBricks SDK"
            root.tk.call("tk", "systray", "create", "-image", self.ui.small, "-text", title,
                         "-button1", root.register(self.show), "-button3", root.register(self.popup))
            self.tray = bool(root.tk.getboolean(root.tk.call("tk", "systray", "exists")))
        except tk.TclError:
            self.tray = False
        if self.tray and sys.platform == "darwin":
            try:
                import mac_tray
                self.tray_template = mac_tray.set_template(title)
            except (ImportError, OSError, AttributeError):
                self.tray_template = False  # Keep Tk's PNG and the working menu.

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
        menu.add_command(label="Открыть WordBricks SDK", command=self.show)
        menu.add_separator()
        menu.add_command(label=self.badge.cget("text"), state="disabled")
        menu.add_command(label=self.week_note.cget("text"), state="disabled")
        menu.add_command(label=self.status.cget("text"), state="disabled")
        if self.review_worker:
            menu.add_command(label=self.ai_status.cget("text").replace("\n", "   "), state="disabled")
        if self.state != "off":
            menu.add_command(label=self.pause.cget("text"), command=self.pause_job)
            menu.add_command(label="Выключить помощь", command=self.toggle_job)
        else:
            menu.add_command(label="Помогать до выхода", command=self.toggle_job)
        menu.add_separator()
        menu.add_command(label="Выйти", command=self.quit)
        try:
            menu.tk_popup(*self.root.winfo_pointerxy())
        finally:
            menu.grab_release()

    def show(self):
        self.hide_ai_notice()
        if self.deferred_projects:
            self.deferred_projects = False
            self.restore_project()
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        if self.ai_reminder:
            self.root.after_idle(self.remind_ai)

    def close(self):
        if not self.tray:
            self.quit()
            return
        for child in self.root.winfo_children():
            if isinstance(child, tk.Toplevel):
                child.destroy()
        self.root.withdraw()

    def quit(self):
        self.updates.stop()
        self.stop_load()
        self.root.quit()


def main(on_ready=None, *, root=None, only_help=False, at_login=False):
    state = instance.home()
    signal_path = state / "show"
    with instance.exclusive(state / "desktop.lock") as acquired:
        if not acquired:
            if at_login:
                if root is not None:
                    root.destroy()
                return
            if only_help:
                from tkinter import messagebox
                messagebox.showinfo("WordBricks", "Сначала выйдите из запущенной версии через меню значка.", parent=root)
            else:
                save_result(signal_path, b"")
            if root is not None:
                root.destroy()
            return
        return run(on_ready, root, signal_path, only_help=only_help, at_login=at_login)


def _relaunch(only_help, background_restart):
    args = ["--at-login", "--after-update"] if background_restart else []
    if only_help:
        args.append("--contribute-only")
    if hasattr(desktop_update, "Relaunch"):
        return desktop_update.Relaunch(*args)
    if sys.platform != "darwin":
        return True  # Older launchers use a boolean restart request.

    # A signed update cannot replace an old bootstrap. Returning True here
    # would start a child that launchd reaps when the login process exits.
    # Wait until the launcher has released the lock and temporary directory.
    import atexit
    cmd = desktop_update.command(*args)

    def replace():
        try:
            os.execv(cmd[0], cmd)
        except OSError as exc:
            record("startup", exc)

    atexit.register(replace)
    return False


def run(on_ready, root, signal_path, *, only_help=False, at_login=False):
    reminder = take_reminder(only_help)
    hidden = at_login or bool(reminder and reminder[0] == "hidden")
    app = Desktop(root if root is not None else tk.Tk(), only_help=only_help, at_login=hidden)
    if not app.restore_help(at_login=at_login) and at_login:
        if sys.platform != "darwin" or "--after-update" not in sys.argv[1:]:
            app.remove_tray()
            app.root.destroy()
            return
        # An update can change the scope of consent. Keep the existing
        # desktop reachable without resuming work or changing permissions.
        app.stopped_notice = "После обновления помощь не возобновилась. Проверьте настройки."
        app.render()
    if hidden and not app.tray:
        app.show()
    if reminder:
        app.ai_reminder = reminder
        app.root.after(250, app.remind_ai)
    reopen_timer = None
    def reopen():
        nonlocal reopen_timer
        try:
            if signal_path.is_file():
                signal_path.unlink()
                app.show()
        except OSError:
            pass
        reopen_timer = app.root.after(1200, reopen)
    reopen()
    if on_ready:
        app.root.after(20, on_ready, app)
    else:
        # Only the live primary instance. A probe, doctor or GUI test must not poll.
        app.updates.start()
        app.pulse_timer = app.root.after(30_000, app.report_presence)
    # Aqua installs a native SIGTERM handler which can tear down Tk while
    # Python is outside the interpreter. Return through the normal event loop.
    if sys.platform == "darwin":
        previous = signal.signal(signal.SIGTERM, lambda *_: app.root.quit())
    try:
        app.root.mainloop()
        app.pass_reminder()
        background_restart = (app.restart and sys.platform == "darwin" and at_login and
                              app.login_enabled and (not app.tray or app.root.state() == "withdrawn"))
    finally:
        if sys.platform == "darwin":
            signal.signal(signal.SIGTERM, previous)
        app.root.after_cancel(reopen_timer)
        app.updates.stop()
        if app.pulse_timer is not None:
            app.root.after_cancel(app.pulse_timer)
        app.remove_tray()
        app.root.destroy()
    return _relaunch(only_help, background_restart) if app.restart else False


if __name__ == "__main__":
    import subprocess
    sys.exit(subprocess.call(desktop_update.command(*sys.argv[1:])))
