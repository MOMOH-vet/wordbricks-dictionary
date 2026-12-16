"""Connect projects to word data and UI translations. Independently watch for new public dictionary releases."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import queue
import signal
import sys
import threading
import tkinter as tk
from tkinter import filedialog, ttk

from desktop_style import Theme, language_flag, PAGE, PAPER, PRIMARY, MUTED, RED, CLOUD, INK
from diagnostics import SDK, record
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
from workload import Capacity
from wordbricks import (BLOCKS, CACHE, PUBLICATION, WordCatalog, display_sense, next_audit,
                        audit, audit_summary, valid_release, encode, save_result, sha)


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
    deferred_projects = False
    restart = False
    pulse_busy = False
    pulse_timer = None
    queue_stage = "waiting"
    failures = 0
    update_window = None

    def __init__(self, root, *, only_help=False, at_login=False):
        self.only_help = only_help
        self.root = root
        self.updates = desktop_releases.Monitor(self, SDK, lambda *args: background(*args))
        self.native_dialog = False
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
        self.deferred_projects = at_login and not only_help

        page = tk.Frame(root, bg=PAGE, padx=p(22), pady=p(14))
        page.pack(fill="both", expand=True)
        header = tk.Frame(page, bg=PAGE)
        header.pack(fill="x", pady=(p(3), p(17)))
        ui.label(header, image=ui.logo).pack(side="left")
        ui.label(header, "WordBricks", 22, PAPER, True).pack(side="left", padx=(p(12), p(8)))
        ui.label(header, "Только помощь" if only_help else "SDK", 16, CLOUD).pack(side="left")

        def heading(parent, title, topic, size=20):
            row = tk.Frame(parent, bg=PAPER)
            row.pack(fill="x")
            ui.label(row, title, size, INK, True).pack(side="left")
            ui.button(row, "?", lambda: self.guide(topic), "Help").pack(side="left", padx=p(8))
            return row

        def module(title, topic, description, choose, inspect, label):
            card = ui.card(page, gap=12)
            left = tk.Frame(card, bg=PAPER)
            left.pack(side="left", fill="x", expand=True)
            heading(left, title, topic)
            ui.label(left, description, 15).pack(anchor="w", pady=(p(5), p(7)))
            detail = tk.Frame(left, bg=PAPER)
            detail.pack(fill="x")
            picker = ttk.Combobox(detail, state="readonly", width=18, font=ui.font(13), style="W.TCombobox")
            note = ui.label(detail, size=13, color=MUTED)
            controls = tk.Frame(card, bg=PAPER)
            controls.pack(side="right", padx=(p(12), 0))
            controls.columnconfigure(0, minsize=p(168))
            add = ui.button(controls, "Выбрать проект", choose, "Action")
            add.grid(row=0, column=0, sticky="ew")
            view = ui.button(controls, label, inspect)
            view.grid(row=1, column=0, sticky="ew", pady=(p(8), 0))
            return add, view, picker, note

        self.folder = self.source = self.config = None
        def connect():
            self.choose(lambda: self.guide("phrases", page=1))

        def connect_words():
            if self.choose_words():
                self.guide("words", page=1)

        if only_help:
            self.projects, self.word_folders = [], []
        else:
            self.change, self.local, self.project_list, self.note = module(
                "Локализация", "phrases", "Перевод кнопок, меню и сообщений", connect, self.preview, "Переводы")
            self.settings = ui.button(self.project_list.master, "Языки", self.configure)
            self.project_list.bind("<<ComboboxSelected>>", self.display_project)
            self.add_words, self.search, self.word_list, self.word_note = module(
                "Словарь", "words", "Слова, значения и формы для игр и обучения", connect_words,
                self.search_window, "Найти слово")
            self.word_list.bind("<<ComboboxSelected>>", self.display_words)
            if self.deferred_projects:
                self.projects, self.word_folders = [], []
            else:
                self.restore_project()
        words = ui.card(page, gap=6)
        title = heading(words, "Помочь словарю", "audit", 17)
        controls = tk.Frame(title, bg=PAPER)
        controls.pack(side="right")
        controls.columnconfigure(1, minsize=p(168))
        self.toggle = ui.button(controls, "Включить", self.toggle_job, "Soft")
        self.toggle.grid(row=0, column=1, sticky="ew")
        self.pause = ui.button(controls, "Пауза", self.pause_job)
        self.status = ui.label(words, size=13, color=MUTED, wraplength=p(586), justify="left")
        self.status.pack(anchor="w", pady=(p(8), 0))
        self.week_note = ui.label(words, size=13, color=PRIMARY, bold=True, wraplength=p(586), justify="left")
        self.progress = tk.Canvas(words, bg="#e7eff7", height=p(5), bd=0, highlightthickness=0)
        self.progress.bind("<Configure>", self.draw_progress)
        self.progress.pack(fill="x", pady=(p(10), 0))
        self.last_check = self.next_check = None
        self.week_status = ""
        self.week_busy = False
        self.week_retry = None
        self.pool_idle = 0
        self.review_worker = None
        self.ai_help = tk.BooleanVar(root, False)
        self.turbo = tk.BooleanVar(root, False)
        ai = tk.Frame(words, bg=PAPER)
        ai.pack(before=self.status, fill="x", pady=(p(5),0))
        self.ai_hint = ""
        self.ai_check = tk.Checkbutton(ai, text="Проверять с моим ИИ", cursor=ui.select,
                                       command=self.change_ai, variable=self.ai_help, font=ui.font(13),
                                       bg=PAPER, fg=INK, activebackground=PAPER, takefocus=1,
                                       highlightbackground=PAPER, highlightcolor=PRIMARY, highlightthickness=1, bd=0)
        self.ai_check.pack(side="left")
        self.ai_info = ui.button(ai, "?", self.ai_guide, "Help")
        self.ai_info.pack(side="left", padx=p(8))
        pace = tk.Frame(words, bg=PAPER)
        pace.pack(before=self.status, fill="x", pady=(p(6),0))
        ui.label(pace,"Усилие",13,INK,True).pack(side="left")
        self.effort_picker = ttk.Combobox(pace, state="readonly", width=6, font=ui.font(13),
            style="W.TCombobox", values=[f"×{e}" if e else "Авто" for e in self.efforts])
        self.effort_picker.pack(side="left",padx=p(10))
        self.effort_picker.bind("<<ComboboxSelected>>", self.change_effort)
        self.effort_note = ui.label(pace, size=13, color=MUTED)
        self.effort_note.pack(side="left")
        self.turbo_check = tk.Checkbutton(pace, text="Турбо", variable=self.turbo, command=self.change_turbo,
                    cursor=ui.select, font=ui.font(13), bg=PAPER, fg=INK, activebackground=PAPER,
                    highlightbackground=PAPER, highlightcolor=PRIMARY, highlightthickness=1, bd=0)
        self.turbo_check.pack(side="right")
        self.ai_status = ui.label(ai, size=13, color=MUTED, wraplength=p(265), justify="left")
        self.ai_status.pack(side="left")
        if only_help:
            self.ai_check.pack_forget()
            self.ai_info.pack_forget()
        self.capacity = Capacity()
        self.load_timer = None
        self.saved = self.previous_audit()
        self.help_scope = None
        footer = tk.Frame(page, bg=PAGE)
        footer.pack(side="bottom", fill="x")
        self.close_button = ui.button(footer, "Закрыть", self.close, "Quiet")
        self.close_button.pack(side="right")
        self.update_button = ui.button(footer, "Обновить", self.update_guide, "Quiet")
        self.update_button.pack(side="left")
        ui.label(footer, SDK.split("-")[0], 12, "#c7d6ed").pack(side="left", padx=p(4))
        self.update_consent = instance.home() / "desktop-auto-update"
        try:
            enabled = (not self.update_consent.is_symlink() and self.update_consent.is_file()
                       and self.update_consent.stat().st_size==5 and self.update_consent.read_bytes()==b"auto\n")
        except OSError:
            enabled = False
        self.auto_updates = tk.BooleanVar(root, enabled)
        self.auto_check = tk.Checkbutton(
            footer, text="Автообновление", cursor=ui.select, font=ui.font(13),
            command=self.toggle_updates, variable=self.auto_updates, takefocus=1,
            bg=PAGE, fg=CLOUD, selectcolor=PAGE, activebackground=PAGE, activeforeground=PAPER,
            highlightbackground=PAGE, highlightcolor=CLOUD, highlightthickness=1, bd=0)
        self.auto_check.pack(side="right", padx=p(10))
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
            if config and "source" in config:
                self.projects.append((folder, source, config))
            elif link.get("localization") or source:
                self.projects.append((folder, source, None))
            if config and "detailed" in config["dictionary"]:
                self.word_folders.append(folder)
            elif link.get("words") or (not config and link.get("localization") is False):
                self.word_folders.append(folder)
                self.missing_words.add(folder)

        def populate(widget, folders, selected):
            names = [f.name for f in folders]
            labels = [name if names.count(name) == 1 else str(f) for name, f in zip(names, folders)]
            widget.configure(values=labels)
            widget.current(folders.index(selected) if selected in folders else 0)
            widget.pack(side="left")

        for widget in (self.project_list, self.note, self.word_list, self.word_note):
            widget.pack_forget()
        if self.projects:
            populate(self.project_list, [row[0] for row in self.projects], active if not words and active else current)
            self.settings.pack(side="right")
            self.display_project()
        else:
            self.settings.pack_forget()
            self.local.configure(state="normal")
            self.folder = self.source = self.config = None
            phrases, words = project.counts()
            self.note.configure(text=f"{phrases} фраз  ·  {words} слов  ·  " +
                                "  ".join(code.upper() for code in project.NAMES), fg=MUTED)
        self.note.pack(side="left", fill="y", padx=self.ui.px(8 if self.projects else 0))
        self.change.configure(text="Добавить проект" if self.projects else "Выбрать проект")
        self.add_words.configure(text="Добавить проект" if self.word_folders else "Выбрать проект")
        if self.word_folders:
            populate(self.word_list, self.word_folders, active if words and active else current_words)
        self.display_words()
        self.word_note.pack(side="left", padx=self.ui.px(8 if self.word_folders else 0))
        if hasattr(self, "progress"):
            self.resize()

    def display_words(self, event=None):
        pos = self.word_list.current()
        if 0 <= pos < len(self.word_folders) and self.word_folders[pos] in self.missing_words:
            self.word_note.configure(text="Проверьте проект", fg=RED)
            return
        detail = PUBLICATION["detailed"]
        text = number(detail["entryCount"]) + " записей"
        if not self.word_folders:
            text += "  ·  " + number(detail["composition"]["forms"]) + " словоформ"
        self.word_note.configure(text=text, fg=MUTED)

    def resize(self):
        self.root.update_idletasks()
        height = self.root.winfo_reqheight()
        width = max(self.ui.px(694), self.root.winfo_reqwidth())
        self.root.minsize(width, height)
        self.root.geometry(f"{max(width, self.root.winfo_width())}x{height}")

    def display_project(self, event=None):
        self.folder, self.source, self.config = self.projects[self.project_list.current()]
        self.local.configure(state="normal" if self.config else "disabled")
        if not self.config:
            self.note.configure(text="Проверьте проект", fg=RED)
            return
        try:
            if self.source:
                matched, total = project.coverage(self.source, self.config)
                status = f"Переводы {matched}/{total}"
            else:
                codes = [row["locale"].upper() for row in self.config["languages"]]
                status = "Настроено · " + " ".join(codes)
            self.note.configure(text=status, fg=PRIMARY)
        except (OSError, ValueError):
            self.note.configure(text="Проверьте ARB", fg=RED)
            self.local.configure(state="disabled")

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
        ui, p = self.ui, self.ui.px
        win = tk.Toplevel(self.root, bg=PAGE)
        win.title("WordBricks · " + title)
        win.transient(self.root)
        page = tk.Frame(win, bg=PAGE, padx=p(13), pady=p(13))
        page.pack(fill="both", expand=True)
        body = ui.card(page, gap=0, expand=True)
        ui.label(body, title, 20, INK, True).pack(anchor="w", pady=(0, p(14)))
        win.bind("<Escape>", lambda _: win.destroy())
        return win, body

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
            self.update_button.configure(text="Обновить до " + notice.release, style="Action.TButton")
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
        ui.label(body, "Установлена версия " + SDK, 14, INK, True).pack(anchor="w", pady=(0,p(8)))
        note = ui.label(body, "Загружаем и проверяем выпуск…", 14, MUTED,
                        justify="left", wraplength=p(385))
        note.pack(anchor="w", pady=(0,p(15)))
        close = ui.button(body, "Отмена", win.destroy, "Soft")
        close.pack(side="right")
        win.grab_set()

        def show_status(message, finished):
            note.configure(text=message)
            if finished:
                close.configure(text="Закрыть")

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
        line("Агент получит только открытые слова, их значения и язык перевода. "
             "Ответы других участников и файлы проектов ему не передаются.")
        line(f"Обычно до {reviewer.LIMIT} запусков в сутки, до 32 слов за запуск. "
             "Счётчик обновляется в полночь по Ташкенту.", True)
        line("В «Турбо» лимит WordBricks снимается. Сохраняются ограничения вашего провайдера.")
        line("После входа в систему выбранные ИИ и «Турбо» возобновятся. Расход зависит от вашего тарифа. "
             "Снимите галочку, чтобы остановить новые запуски. Начатый запрос может завершиться.")
        ui.button(body, "Закрыть", win.destroy, "Soft").pack(anchor="e")

    def guide(self, topic, *, page=0):
        if topic != "audit":
            return setup_guide.open_guide(self, topic, page)
        ui, p = self.ui, self.ui.px
        win, body = self.dialogue("Помощь словарю")
        def line(text, bold=False):
            label = ui.label(body, text, 14, INK if bold else MUTED, bold, justify="left", wraplength=p(418))
            label.pack(anchor="w", pady=(0, p(9)))
            return label

        line("Wikidata получает открытые слова. WordBricks получает ответы, данные задания "
             "и временный псевдоним. Сервисам виден IP-адрес. Проекты для помощи не нужны.")
        line("У программы есть права вашей учётной записи. Не используйте её на устройствах "
             "с доступом к банковским системам или конфиденциальным базам.", True)
        line("«Включить» добавляет запуск при входе. «Пауза» сохраняется. "
             "«Выключить» убирает автозапуск. «Выйти» завершает текущий сеанс.")
        line("Усилие задаёт число партий за цикл. В каждой до 4 позиций. "
             "«Авто» подстраивается под нагрузку. Проверки ИИ идут отдельно.")
        if self.only_help:
            line("Только помощь · без проектов и ИИ", True)
            line("Нажмите «Включить» для сбора. «Турбо» получает задания чаще. "
                 "В этом режиме ИИ не запускается.")
            ui.button(body, "Закрыть", win.destroy, "Soft").pack(anchor="e")
            return
        line("После входа восстанавливаются выбранные ИИ и «Турбо». Снимите галочку ИИ для отмены.")
        line("Турбо ускоряет получение заданий. При высокой нагрузке помощь приостанавливается. "
             "При включённом ИИ в Турбо нет суточного лимита WordBricks.")
        line("Режим помощи", True)
        folder = CACHE/"weekly"
        choices = [None, *weekly.TEAM]
        labels = ["Только сверка"] + [f"Участник {k}" for k in weekly.TEAM]
        try:
            if not (folder/"slot.json").exists() or weekly.enabled(folder)==weekly.CLOUD:
                line("Облако · немецкий, новые слова и формы EN → RU")
            else:
                line(weekly.headings(weekly.schedule(folder), weekly.monday()))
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
        check.pack(anchor="w")
        refresh_timer = None
        def on_close(event):
            if event.widget is win and refresh_timer is not None:
                win.after_cancel(refresh_timer)
        win.bind("<Destroy>", on_close, add="+")
        def update():
            nonlocal refresh_timer
            roles.configure(state="readonly" if self.state == "off" else "disabled")
            lines = [self.status.cget("text")]
            if self.week_status:
                lines.append(self.week_status)
            if self.saved:
                lines.append("Версия " + self.saved["release"]["version"])
                summary = self.saved["audit"]
                lines.append("Пар " + number(summary["checked"]) +
                             "  ·  Без обратной пары " + number(summary["missing"]))
            if self.last_check:
                lines.append("Сверка с сайтом в " + self.last_check.strftime("%H:%M:%S"))
            information.configure(text="\n".join(lines))
            check.configure(state="normal" if self.state in ("waiting", "retry") and not self.week_busy else "disabled")
            refresh_timer = win.after(400, update)
        update()

    def search_window(self, example=""):
        ui, p = self.ui, self.ui.px
        win, body = self.dialogue("Найти слово")
        names = dict(project.NAMES)
        def warn(error):
            record("lookup", error)
            ui.label(body, "Часть локальных дополнений не удалось прочитать.", 13, RED).pack(anchor="w")
        extra = {row["lang"] for row in weekly.reviewed(CACHE/"weekly", warn)} - names.keys()
        for code in sorted(extra):
            names[code] = ("Deutsch" if code == "de" else code.upper()) + " · пилот"
        languages = tk.Frame(body, bg=PAPER)
        languages.pack(fill="x")
        active = "ru"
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
            languages.columnconfigure(column, weight=1, uniform="languages")
            button.grid(row=row, column=column, sticky="ew", padx=(p(6) if column else 0, 0),
                        pady=(p(6) if row else 0, 0))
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
                label = f"Словоформа  ·  {form['lemma']}" if form else "Основная форма"
                if entry.get("local"):
                    label = "Локальное дополнение  ·  пилот"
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
                if lang not in project.NAMES:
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
        except (OSError, ValueError, TypeError):
            self.problem("Проверьте доступ к папке и файл wordbricks.json")
            return
        same = "source" in current
        source = self.source if folder == self.folder else None
        choices = list(project.NAMES)
        selected = {row["locale"] for row in current.get("languages", [])}
        win, form = self.dialogue("Языки проекта")
        win.title("WordBricks · " + folder.name)
        win.grab_set()
        line = tk.Frame(form, bg=PAPER)
        line.pack(fill="x")
        ui.label(line, "Исходный язык", 17, INK, True).pack(side="left")
        picker = ttk.Combobox(line, width=13, font=ui.font(14), state="readonly",
                              style="W.TCombobox", values=list(project.NAMES.values()))
        picker.current(choices.index(current["source"]) if same else 0)
        picker.pack(side="right")
        flag = ui.label(line)
        flag.pack(side="right", padx=p(8))
        flags = {code: language_flag(win, code, p(21)) for code in choices}
        ui.label(form, "Переводы", 17, INK, True).pack(anchor="w", pady=(p(18), p(8)))
        buttons = tk.Frame(form, bg=PAPER)
        buttons.pack(fill="x")
        use_words = current.get("catalog") != project.PHRASES_ONLY
        word_bar = tk.Frame(form, bg=PAPER)
        word_bar.pack(fill="x", pady=(p(16), 0))
        count = project.counts()[1]

        def toggle_words():
            nonlocal use_words
            use_words = not use_words
            show_words()

        def show_words():
            choice.configure(text="Включены" if use_words else "Выключены",
                             style="Action.TButton" if use_words else "Light.TButton")

        caption = tk.Frame(word_bar, bg=PAPER)
        caption.pack(side="left")
        ui.label(caption, "Слова из словаря", 16, INK, True).pack(anchor="w")
        ui.label(caption, f"{count} значений  ·  CC BY-SA 4.0", 13, MUTED).pack(anchor="w")
        choice = ui.button(word_bar, "", toggle_words)
        choice.configure(width=12)
        choice.pack(side="right")
        show_words()
        bottom = tk.Frame(form, bg=PAPER)
        bottom.pack(fill="x", pady=(p(18), 0))
        info = ui.label(form, size=13, color=RED, wraplength=p(400))
        info.pack(anchor="w")

        def apply():
            try:
                src = choices[picker.current()]
                if source:
                    try:
                        lang, _ = project.read_source(source)
                    except (OSError, ValueError):
                        info.configure(text="Выберите доступный ARB или отвяжите файл")
                        return
                    if lang != src:
                        info.configure(text="Исходный язык должен совпадать с языком ARB")
                        return
                project.connections()
                target = project.connect(folder, src, [code for code in choices if code in selected], words=use_words)
                project.remember(folder, target, source)
                self.restore_project(active=folder)
                win.destroy()
                if completed:
                    completed()
            except (OSError, ValueError) as exc:
                record("build", exc)
                info.configure(text=str(exc) if isinstance(exc, ValueError) else "Не удалось сохранить wordbricks.json")

        def refresh(event=None):
            nonlocal source
            if event:
                source = None
            original = choices[picker.current()]
            flag.configure(image=flags[original])
            selected.discard(original)
            for code, button in options.items():
                button.configure(style=("Action" if code in selected else "Light") + ".TButton",
                                 state="disabled" if code == original else "normal")
            attach.configure(text=(source.name[:18] if source else "Выбрать ARB"))
            if source:
                detach.pack(side="left", padx=p(6))
            else:
                detach.pack_forget()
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
        def detach_arb():
            nonlocal source
            source = None
            refresh()
        detach = ui.button(bottom, "Отвязать", detach_arb, "Link")
        submit = ui.button(bottom, "Сохранить" if same else "Подключить", apply, "Action")
        submit.pack(side="right")
        options = {}
        for code in choices:
            button = ui.button(buttons, project.NAMES[code], lambda c=code: flip(c))
            button.configure(compound="left", image=flags[code])
            i = len(options)
            buttons.columnconfigure(i, weight=1, uniform="languages")
            button.grid(row=0, column=i, sticky="ew", padx=(p(6) if i else 0, 0))
            options[code] = button
        picker.bind("<<ComboboxSelected>>", refresh)
        refresh()
        return win

    def preview(self):
        if self.folder:
            try:
                return preview.edit_project(self, self.folder, self.source)
            except ValueError as exc:
                self.problem(str(exc))
                return
            except OSError:
                self.problem("Проверьте wordbricks.json и исходный ARB в настройках языков")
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

    def agent_stamp(self, worker):
        return sha(encode([worker.agent.command(), [x.hex() for x in worker.identity],
                           worker.agent.name, self.help_scope, self.turbo.get()]))

    def save_help(self, *, register=False):
        # Only a local, explicit start can grant login or recurring review consent.
        path = instance.home() / "help.json"
        mode = self.state if self.state in ("off","paused") else "on"
        enabled = mode != "off"
        if register:
            self.login_enabled = enabled
            self.login_warning = ""
        try:
            if not enabled:
                path.unlink(missing_ok=True)
            else:
                worker = self.review_worker
                save_result(path, encode(dict(mode=mode,scope=self.help_scope,
                    login=self.login_enabled,onlyHelp=self.only_help,turbo=self.turbo.get(),effort=self.effort,
                    ai=None if not worker else dict(name=worker.agent.name,stamp=self.agent_stamp(worker)))))
        except (OSError, ValueError, TypeError):
            self.login_enabled = False
            self.login_warning = "Проверьте настройки запуска при входе"
            try:
                path.unlink(missing_ok=True)
            except OSError:
                self.problem("Не удалось удалить старые настройки помощи. Проверьте права на папку WordBricks.")
            register = True
        if register:
            try:
                login_start.configure(self.login_enabled, self.only_help)
            except (OSError,ValueError):
                self.login_warning = ("Автозапуск недоступен · проверьте настройки входа" if enabled
                                      else "Проверьте отключение WordBricks в автозапуске системы")
                self.login_enabled = False
                if enabled:
                    try:
                        state = weekly.read(path,1024)
                        state["login"] = False
                        save_result(path,encode(state))
                    except (OSError,TypeError,ValueError):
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
                    or type(saved["login"]) is not bool or (at_login and not saved["login"])):
                return False
            folder = CACHE/"weekly"
            if ((self.only_help and weekly.enabled(folder)!=weekly.CLOUD)
                    or saved["scope"] != weekly.resume_scope(folder)):
                return False
        except (OSError, ValueError, TypeError):
            return False
        self.help_scope = saved["scope"]
        self.login_enabled = saved.get("login",False)
        if not self.login_enabled:
            self.login_warning = "Без автозапуска · выключите и включите помощь"
        turbo = saved.get("turbo",False) and weekly.enabled(folder)==weekly.CLOUD
        self.effort = saved.get("effort",1)
        self.turbo.set(turbo)
        self.capacity.turbo = turbo
        ai = saved.get("ai")
        rejected = False
        if ai is not None and not self.only_help and self.ai_check.cget("state")!="disabled":
            try:
                if not isinstance(ai,dict) or set(ai)!={"name","stamp"} or ai["name"] not in reviewer.NAMES:
                    raise ValueError("Bad consent")
                worker = reviewer.Reviewer(reviewer.installed(ai["name"]))
                if self.agent_stamp(worker)!=ai["stamp"]:
                    raise ValueError("CLI or consent changed")
                worker.turbo = turbo
                self.review_worker = worker
                self.ai_help.set(True)
            except (OSError,ValueError,TypeError):
                rejected = True
                self.ai_hint = "Агент или разрешение изменились либо недоступны · подтвердите ИИ заново"
        if saved["mode"] == "paused":
            self.state, self.resume_state = "paused", "restart"
            self.render()
        else:
            self.poll_release()
        if rejected:
            # A rollback to the previous executable must not silently revive consent.
            self.save_help()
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
        self.effort = self.efforts[index]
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

    def confirm_turbo(self):
        from tkinter import messagebox
        return self.ask(messagebox.askokcancel, "Турбо и ИИ",
            "ИИ будет проверять задания без суточного лимита WordBricks. "
            "Режим сохранится после входа в систему и расходует ваш тариф. Продолжить?",
            parent=self.root, default="cancel")

    def change_turbo(self):
        if self.turbo.get() and self.review_worker and not self.confirm_turbo():
            self.turbo.set(False)
            return
        if self.review_worker:
            self.review_worker.turbo = self.turbo.get()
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

    def render_ai(self):
        if self.only_help:
            self.ai_status.configure(text="Без проектов и ИИ")
            return
        worker = self.review_worker
        text = self.ai_hint or ("Без лимита WordBricks" if self.turbo.get() else f"До {reviewer.LIMIT} запусков в сутки")
        color = RED if self.ai_hint else MUTED
        if worker:
            used = worker.attempts if worker.day == reviewer.today() else 0
            status = ("Проверяет" if worker.running else "Пауза" if self.state == "paused"
                      else "Лимит" if not worker.turbo and used >= reviewer.LIMIT else "Ждёт задания")
            quota = f"{used} сегодня" if worker.turbo else f"{used}/{reviewer.LIMIT}"
            text = f"{worker.agent.name}  ·  {status}  ·  {quota}"
            color = PRIMARY if worker.running else MUTED
        self.ai_status.configure(text=text, fg=color)

    def confirm_agent(self, agent):
        from tkinter import messagebox
        entry = "\n".join(agent.command())
        return self.ask(messagebox.askokcancel, "Разрешить проверку с ИИ?",
            f"{agent.name} получит открытые слова, их значения и язык перевода. "
            "Запросы могут уходить провайдеру и расходуют ваш тариф. "
            "Агент работает под вашей учётной записью. Разрешайте только знакомую программу."
            f"\n\n{entry}\n\nВключится автозапуск. ИИ продолжит работу после входа в систему, пока вы не снимете галочку или не выключите помощь.",
            parent=self.root, default="cancel")

    def start_ai(self, agent):
        if self.only_help or self.ai_check.cget("state") == "disabled" or self.review_worker:
            return
        try:
            if agent != reviewer.installed(agent.name):
                self.stop_ai("Агент изменился. Выберите снова")
                return
            candidate = reviewer.Reviewer(agent)
            if not self.confirm_agent(agent) or (self.turbo.get() and not self.confirm_turbo()):
                self.stop_ai()
                return
            self.review_worker = candidate
            self.review_worker.turbo = self.turbo.get()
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
            self.ui.button(body, "Отмена", win.destroy).pack(anchor="e")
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
            except (ValueError, TypeError, OSError):
                self.stop_ai()
                self.problem("Проверьте режим помощи и папку обмена")
                return
            self.pool_idle = 0
            self.capacity = Capacity()
            self.capacity.turbo = self.turbo.get()
            self.poll_release()
        else:
            self.help_scope = None
            self.cycle_done, self.cycle_start = 0, None
            self.turbo.set(False)
            self.stop_ai()
            self.state = "off"
            self.render()
        self.save_help(register=True)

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
        self.week_busy = True
        gate = self.capacity
        worker = self.review_worker
        setting, progress, started = self.effort, self.cycle_done, datetime.now()
        self.week_status = "Проверяем задания…"
        def done(message, error):
            self.week_busy = False
            if gate.stopped:
                if self.state == "waiting":
                    self.run_week()
                    self.render()
                return
            if error:
                record("contribute", error)
                try:
                    coordinated = weekly.enabled(folder) in (weekly.POOL,weekly.CLOUD)
                except (OSError, ValueError):
                    coordinated = False
                if worker and worker.failed and worker is self.review_worker:
                    self.week_status = "Сбор продолжится без ИИ"
                    if self.state == "waiting":
                        self.week_retry = self.root.after(15_000, lambda: self.run_week(True))
                    self.stop_ai(f"{worker.agent.name} · Агент изменился или недоступен. Подтвердите заново"
                                 if worker.agent_changed else f"{worker.agent.name} · Проверьте вход и версию CLI")
                    self.save_help()
                elif coordinated and self.state == "waiting":
                    self.queue_stage = "retry"
                    self.failures = min(self.failures + 1, 4)
                    minutes = (1, 2, 5, 15)[self.failures-1]
                    self.week_status = f"Партия недоступна  ·  Повтор через {minutes} мин"
                    self.week_retry = self.root.after(minutes*60_000, lambda: self.run_week(True))
                else:
                    self.week_status = "Партия недоступна  ·  Повтор при следующей сверке"
            else:
                self.week_status = message
                self.failures = 0
                self.queue_stage = getattr(message,"stage","waiting")
                if self.state == "waiting" and isinstance(message,cloud.Status):
                    delay = self.collection_delay(message,setting,started)
                    if delay <= cloud.PERIOD:
                        self.week_status += " · далее в " + (datetime.now()+timedelta(seconds=delay)).strftime("%H:%M")
                    self.week_retry = self.root.after(delay*1000, lambda: self.run_week(True))
                elif self.state == "waiting" and (isinstance(message, pool.Accepted) or message == pool.IDLE):
                    if message == pool.IDLE:
                        minutes = min(15 * 2**self.pool_idle, 360)
                        self.pool_idle = min(self.pool_idle + 1, 5)
                        delay = minutes * 60
                        if self.next_check and self.next_check <= datetime.now() + timedelta(seconds=delay):
                            self.week_status += "  ·  Проверим в " + self.next_check.strftime("%H:%M")
                            delay = 0
                        else:
                            self.week_status += f"  ·  Проверим через {minutes} мин"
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
        note = f"До {self.effort*pool.CAP} позиций за цикл" if self.effort else "По нагрузке · до 80 позиций"
        if self.cycle_done:
            note = f"За цикл · {self.cycle_done} из {self.effort} партий"
        self.effort_note.configure(text=note if role==weekly.CLOUD else "Для облачной очереди")
        if role!=weekly.CLOUD:
            self.turbo.set(False)
            self.capacity.turbo = False
        self.ai_check.configure(state="normal" if permitted else "disabled")
        self.render_ai()
        self.toggle.configure(text="Выключить" if active else "Включить")
        if active:
            self.pause.configure(text="Продолжить" if self.state == "paused" else "Пауза")
            self.pause.grid(row=0, column=0, padx=(0, self.ui.px(8)))
        else:
            self.pause.grid_forget()
        progress = f"{len(self.results)} из {BLOCKS}"
        when = self.next_check.strftime("%H:%M") if self.next_check else ""
        done = f"{BLOCKS}/{BLOCKS}" if self.saved else ""
        caption = {"off": "Включить помощь и запуск при входе в систему",
                   "loading": "Проверяем обновления…", "running": "Проверено " + progress,
                   "paused": "Пауза" + ("  ·  " + progress if self.resume_state == "running" else ""),
                   "retry": "Проверка недоступна  ·  Повтор в " + when,
                   "waiting": f"Сверено {done} на ПК  ·  Следующая проверка словаря в {when}"}[self.state]
        if self.capacity.reason and self.state in ("loading", "running", "waiting"):
            caption = self.capacity.reason
            if self.state == "running":
                caption += "  ·  " + progress
        self.draw_progress()
        if self.login_warning:
            caption = self.login_warning
        elif active and self.login_enabled:
            caption += " · Автозапуск"
        self.status.configure(text=caption, fg=RED if self.state == "retry" or self.login_warning else PRIMARY if active else MUTED)
        visible = self.week_status if self.state == "waiting" and not self.capacity.reason else ""
        self.week_note.configure(text=visible)
        if bool(visible) != bool(self.week_note.winfo_manager()):
            if visible:
                self.week_note.pack(before=self.progress, anchor="w", pady=(self.ui.px(3),0))
            else:
                self.week_note.pack_forget()
        if self.state != "running" or len(self.results) == 1:
            self.resize()
        if self.tray:
            try:
                self.root.tk.call("tk", "systray", "configure", "-text", "WordBricks · " + caption)
            except tk.TclError:
                self.remove_tray()
                self.show()

    def draw_progress(self, event=None):
        self.progress.delete("all")
        complete = self.state == "waiting" or self.state == "paused" and self.resume_state == "waiting"
        count = BLOCKS if complete else len(self.results)
        if count:
            w = self.progress.winfo_width() * count / BLOCKS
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
        if self.review_worker:
            menu.add_command(label=self.ai_status.cget("text"), state="disabled")
        if self.state != "off":
            menu.add_command(label=self.pause.cget("text"), command=self.pause_job)
            menu.add_command(label="Выключить помощь", command=self.toggle_job)
        else:
            menu.add_command(label="Включить помощь и автозапуск", command=self.toggle_job)
        menu.add_separator()
        menu.add_command(label="Выйти", command=self.quit)
        try:
            menu.tk_popup(*self.root.winfo_pointerxy())
        finally:
            menu.grab_release()

    def show(self):
        if self.deferred_projects:
            self.deferred_projects = False
            self.restore_project()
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


def run(on_ready, root, signal_path, *, only_help=False, at_login=False):
    app = Desktop(root if root is not None else tk.Tk(), only_help=only_help, at_login=at_login)
    if not app.restore_help(at_login=at_login) and at_login:
        app.remove_tray()
        app.root.destroy()
        return
    if at_login and not app.tray:
        app.show()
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
    finally:
        if sys.platform == "darwin":
            signal.signal(signal.SIGTERM, previous)
        app.root.after_cancel(reopen_timer)
        app.updates.stop()
        if app.pulse_timer is not None:
            app.root.after_cancel(app.pulse_timer)
        app.remove_tray()
        app.root.destroy()
    return app.restart


if __name__ == "__main__":
    import subprocess
    sys.exit(subprocess.call(desktop_update.command(*sys.argv[1:])))
