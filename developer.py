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
import preview
import project
import weekly
from wordbricks import BLOCKS, CACHE, PUBLICATION, WordCatalog, next_audit, audit, audit_summary, encode, save_result


def number(value):
    return f"{value:,}".replace(",", " ")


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

        def heading(parent, title, topic, size=20):
            row = tk.Frame(parent, bg=PAPER)
            row.pack(fill="x")
            ui.label(row, title, size, INK, True).pack(side="left")
            ui.button(row, "?", lambda: self.guide(topic)).pack(side="left", padx=p(9))
            return row

        card = ui.card(page)
        title = heading(card, "Локализация", "phrases")
        self.change = ui.button(title, "Выбрать проект", self.choose, "Action")
        self.change.pack(side="right")
        actions = tk.Frame(card, bg=PAPER)
        actions.pack(fill="x", pady=(p(12), 0))
        self.settings = ui.button(actions, "Языки", self.configure)
        actions.configure(height=self.settings.winfo_reqheight())
        actions.pack_propagate(False)
        self.local = ui.button(actions, "Переводы", self.preview)
        self.note = ui.label(actions, size=14, color=MUTED)
        self.project_list = ttk.Combobox(actions, state="readonly", width=19, font=ui.font(13), style="W.TCombobox")
        self.project_list.bind("<<ComboboxSelected>>", self.display_project)
        self.folder = self.source = self.config = None

        words = ui.card(page, 6)
        title = heading(words, "Словарь", "words")
        self.add_words = ui.button(title, "Выбрать проект", self.choose_words, "Action")
        self.add_words.pack(side="right")
        line = tk.Frame(words, bg=PAPER)
        line.pack(fill="x", pady=(p(12), p(15)))
        self.word_list = ttk.Combobox(line, state="readonly", width=19, font=ui.font(13), style="W.TCombobox")
        self.word_note = ui.label(line, size=14, color=MUTED)
        self.search = ui.button(line, "Найти слово", self.search_window)
        self.search.pack(side="right")
        self.restore_project()
        tk.Frame(words, bg=CLOUD, height=p(2)).pack(fill="x", pady=(0, p(12)))
        title = heading(words, "Помочь словарю", "audit", 16)
        self.toggle = ui.button(title, "Включить", self.toggle_job, "Soft")
        self.toggle.pack(side="right")
        self.pause = ui.button(title, "Пауза", self.pause_job)
        self.status = ui.label(words, size=13, color=MUTED)
        self.status.pack(anchor="w", pady=(p(8), 0))
        self.week_note = ui.label(words, size=13, color=PRIMARY, bold=True)
        self.progress = tk.Canvas(words, bg="#e7eff7", height=p(5), bd=0, highlightthickness=0)
        self.progress.bind("<Configure>", self.draw_progress)
        self.progress.pack(fill="x", pady=(p(10), 0))
        self.last_check = self.next_check = None
        self.week_status = ""
        self.week_busy = False
        self.week_cancel = threading.Event()
        self.saved = self.previous_audit()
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
        w, h = max(root.winfo_reqwidth(), p(694)), root.winfo_reqheight()
        root.minsize(w, h)
        root.geometry(f"{w}x{h}")
        root.resizable(True, False)
        root.deiconify()

    def restore_project(self, *, active=None, words=False):
        current = self.folder
        old_words = getattr(self, "word_folders", [])
        pos = self.word_list.current()
        current_words = old_words[pos] if 0 <= pos < len(old_words) else None
        self.projects, self.word_folders = [], []
        try:
            links = project.connections()
        except (OSError, ValueError, TypeError):
            self.problem("Не удалось прочитать список проектов")
            links = []
        for link in links:
            folder = Path(link["folder"])
            try:
                config = project.read_config(folder)
                if not config:
                    continue
                if "source" in config:
                    source = Path(link["arb"]) if link.get("arb") else None
                    self.projects.append((folder, source, config))
                if "detailed" in config["dictionary"]:
                    self.word_folders.append(folder)
            except (OSError, ValueError, TypeError):
                continue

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
            self.local.pack(side="right", padx=self.ui.px(6))
            self.display_project()
        else:
            self.settings.pack_forget()
            self.local.pack_forget()
            self.folder = self.source = self.config = None
            self.note.configure(text=f"{len(project.phrases('ru')[0])} фраз  ·  {len(project.NAMES)} языка")
        self.note.pack(side="left", fill="y", padx=self.ui.px(8 if self.projects else 0))
        self.change.configure(text="Добавить проект" if self.projects else "Выбрать проект")
        self.add_words.configure(text="Добавить проект" if self.word_folders else "Выбрать проект")
        if self.word_folders:
            populate(self.word_list, self.word_folders, active if words and active else current_words)
        detail = PUBLICATION["detailed"]
        text = number(detail["entryCount"]) + " записей"
        if not self.word_folders:
            text += "  ·  " + number(detail["composition"]["forms"]) + " словоформ"
        self.word_note.configure(text=text)
        self.word_note.pack(side="left", padx=self.ui.px(8 if self.word_folders else 0))

    def display_project(self, event=None):
        self.folder, self.source, self.config = self.projects[self.project_list.current()]
        codes = [self.config["source"]] + [row["locale"] for row in self.config["languages"]]
        self.note.configure(text="  ".join(code.upper() for code in codes), fg=PRIMARY)

    def problem(self, text):
        from tkinter import messagebox
        messagebox.showerror("WordBricks", text, parent=self.root)

    def choose(self):
        path = filedialog.askdirectory(parent=self.root, title="Папка проекта", mustexist=True)
        if path:
            folder = Path(path).resolve()
            for i, row in enumerate(self.projects):
                if folder == row[0]:
                    self.project_list.current(i)
                    self.display_project()
                    break
            self.configure(folder)

    def choose_words(self):
        path = filedialog.askdirectory(parent=self.root, title="Подключить словарь к проекту", mustexist=True)
        if not path:
            return
        folder = Path(path).resolve()
        try:
            project.connections()
            target = project.connect(folder)
            project.remember(folder, target, words=True)
            self.restore_project(active=folder, words=True)
        except (OSError, ValueError, TypeError) as exc:
            record("build", exc)
            self.problem("Проверьте доступ к папке и файл wordbricks.json")

    def dialogue(self, title):
        ui, p = self.ui, self.ui.px
        win = tk.Toplevel(self.root, bg=PAGE)
        win.title("WordBricks · " + title)
        win.transient(self.root)
        body = tk.Frame(win, bg=PAPER, padx=p(24), pady=p(20))
        body.pack(fill="both", expand=True)
        ui.label(body, title, 19, INK, True).pack(anchor="w", pady=(0, p(12)))
        win.bind("<Escape>", lambda _: win.destroy())
        return win, body

    def guide(self, topic):
        ui, p = self.ui, self.ui.px
        if topic == "phrases":
            title = "Локализация"
            intro = ("При смене языка сайт, приложение или игра получает выбранный пакет. "
                     "Знакомые фразы переводятся сразу, остальные остаются в оригинале. "
                     "В C++ выбранные языки встроены и доступны без сети.")
            steps = ["Выберите папку проекта.", "Укажите исходный язык и переводы. Нажмите «Подключить».",
                     "Один раз подключите WordBricks к выводу текста в проекте. Это может сделать ваш ИИ-агент.",
                     "Проверьте переключение языка. Для новых знакомых фраз повторять настройку не нужно."]
        elif topic == "words":
            title = "Словарь"
            counts = PUBLICATION["detailed"]["composition"]
            intro = (f"Для игр и обучения доступны {number(counts['base'])} базовых записей и "
                     f"{number(counts['forms'])} словоформ. Для игровых заданий есть отдельный набор "
                     f"из {number(PUBLICATION['basic']['pairCount'])} пар с уровнями сложности.")
            steps = ["В блоке «Словарь» выберите папку проекта. Локализация для этого не требуется.",
                     "Подключите данные из wordbricks.json. Передайте промпт агенту или используйте инструкцию SDK.",
                     "Проверьте слово через «Найти слово». Поиск загружает только нужные части словаря."]
        else:
            title = "Помощь словарю"
            intro = ("Сверка ищет пропущенные обратные переводы. В пилоте раз в неделю "
                     "проверяем слова из открытого словаря через Wikidata. Результат остаётся "
                     "на компьютере, если вы не настроили общую папку. Тексты проектов не отправляются.")
            steps = []
        win, body = self.dialogue(title)

        def line(text, bold=False):
            label = ui.label(body, text, 14, INK if bold else MUTED, bold, justify="left", wraplength=p(418))
            label.pack(anchor="w", pady=(0, p(9)))
            return label

        line(intro)
        if steps:
            if topic == "words" and self.word_list.current() >= 0:
                line("Проект · " + self.word_folders[self.word_list.current()].name, True)
            line("Как подключить", True)
            for i, item in enumerate(steps, 1):
                line(f"{i}.  {item}")
            def copy():
                section = "WORDS" if topic == "words" else "PHRASES"
                guide = Path(__file__).with_name("CONNECT.md").read_text(encoding="utf-8")
                prompt = guide.split("<!-- " + section + " -->", 1)[1].split("```text", 1)[1].split("```", 1)[0].strip()
                self.root.clipboard_clear()
                self.root.clipboard_append(prompt)
                copy_btn.configure(text="Скопировано")
            copy_btn = ui.button(body, "Скопировать промпт для агента", copy, "Action")
            copy_btn.pack(anchor="w", pady=(p(6), 0))
        else:
            line("После завершения проверяем наличие новой версии каждые 6 часов. "
                 "Пауза останавливает работу между блоками. Выключение отменяет следующие проверки.")
            line("Еженедельные задания  ·  пилот", True)
            if (CACHE/"weekly"/"exchange.json").exists():
                line("Включена передача результатов в общую папку.")
            line("Укажите выданный номер при выключенной помощи. "
                 "Если номера нет, оставьте только сверку.")
            choices = [None, *weekly.TEAM]
            roles = ttk.Combobox(body, state="readonly", font=ui.font(14), style="W.TCombobox",
                                 values=["Только сверка"] + [f"Участник {k}  ·  DE и FR" for k in weekly.TEAM])
            roles.pack(fill="x", pady=(0, p(10)))
            folder = CACHE/"weekly"
            try:
                roles.current(choices.index(weekly.enabled(folder)))
            except (OSError, ValueError):
                roles.current(0)
            def choose_role(event):
                if self.state != "off":
                    return
                try:
                    save_result(folder/"slot.json", encode(choices[roles.current()]))
                    self.week_status = ""
                    self.render()
                except OSError:
                    self.problem("Не удалось сохранить номер участника")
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
                    lines.append("Проверено пар · " + number(self.saved["audit"]["checked"]))
                if self.last_check:
                    lines.append("Сверка с сайтом в " + self.last_check.strftime("%H:%M:%S"))
                information.configure(text="\n".join(lines))
                check.configure(state="normal" if self.state in ("waiting", "retry") else "disabled")
                refresh_timer = win.after(400, update)
            update()

    def search_window(self):
        ui, p = self.ui, self.ui.px
        win, body = self.dialogue("Найти слово")
        row = tk.Frame(body, bg=PAPER)
        row.pack(fill="x")
        names = dict(project.NAMES)
        if (CACHE/"weekly"/"reviewed").is_dir():
            names["de"] = "Deutsch · пилот"
        language = ttk.Combobox(row, state="readonly", width=15, values=list(names.values()),
                                style="W.TCombobox", font=ui.font(14))
        language.current(0)
        language.pack(side="left")
        query = tk.Entry(row, relief="flat", font=ui.font(16), bg=CLOUD, fg=INK, insertbackground=INK,
                         width=18, highlightthickness=0)
        query.pack(side="left", padx=p(9), ipady=p(8), fill="x", expand=True)
        output = tk.Text(body, height=12, width=48, font=ui.font(14), relief="flat", wrap="word",
                         bg=CLOUD, fg=INK, highlightthickness=0, padx=p(12), pady=p(12), state="disabled")
        output.pack(fill="both", expand=True, pady=(p(12), 0))
        catalog = WordCatalog()

        def write(text):
            output.configure(state="normal")
            output.delete("1.0", "end")
            output.insert("1.0", text)
            output.configure(state="disabled")

        def result(value, error):
            submit.configure(state="normal")
            language.configure(state="readonly")
            query.configure(state="normal")
            query.focus_set()
            if error:
                record("lookup", error)
                write("Не удалось загрузить словарь. Проверьте подключение.")
                return
            rows, more = value
            cards = []
            for entry in rows:
                words = "   ·   ".join(f"{code.upper()}  {text}" for code,text in entry["terms"].items() if text)
                form = entry.get("formOf")
                label = f"Словоформа  ·  {form['lemma']}" if form else "Основная форма"
                if entry.get("local"):
                    label = "Локальное дополнение  ·  пилот"
                cards.append("\n".join([label, words, entry["sense"]]))
            if more:
                cards.append("Показана часть совпадений.")
            write("\n\n".join(cards) or "Слово не найдено")

        def search(event=None):
            if submit.instate(["disabled"]):
                return
            word, lang = query.get().strip(), list(names)[language.current()]
            if not 1 <= len(word) <= 128:
                write("Введите слово до 128 символов")
                return
            for widget in (query, language, submit):
                widget.configure(state="disabled")
            write("Ищем…")
            def lookup():
                local = weekly.local_matches(lang, word, CACHE/"weekly")
                if lang == "de":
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
        query.focus_set()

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
        ui.label(line, "Исходный язык", 17, INK, True).pack(side="left")
        picker = ttk.Combobox(line, width=13, font=ui.font(14), state="readonly",
                              style="W.TCombobox", values=list(project.NAMES.values()))
        picker.current(choices.index(self.config["source"]) if same else 0)
        picker.pack(side="right")
        flag = ui.label(line)
        flag.pack(side="right", padx=p(8))
        flags = {code: language_flag(win, code, p(21)) for code in choices}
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
                project.connections()
                target = project.connect(folder, src, [code for code in choices if code in selected])
                project.remember(folder, target, source)
                self.restore_project(active=folder)
                win.destroy()
            except (OSError, ValueError) as exc:
                record("build", exc)
                info.configure(text="Не удалось сохранить wordbricks.json")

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
            button.configure(compound="left", image=flags[code])
            button.pack(side="left", padx=p(3))
            options[code] = button
        picker.bind("<<ComboboxSelected>>", refresh)
        refresh()

    def preview(self):
        preview.open_window(self.root, self.source, self.config, ui=self.ui)

    def previous_audit(self):
        try:
            saved = json.loads((CACHE / "latest-audit.json").read_bytes())
            release, result = saved["release"], saved["audit"]
            if (isinstance(release["version"], str) and isinstance(release["manifest"], str)
                    and release["version"] == result["version"] and type(result["checked"]) == int
                    and [row["block"] for row in result["blocks"]] == list(range(BLOCKS))
                    and sum(row["checked"] for row in result["blocks"]) == result["checked"]):
                return saved
        except (OSError, ValueError, TypeError, KeyError):
            pass
        return None

    def check_now(self):
        if self.state in ("waiting", "retry"):
            self.cancel_timer()
            self.poll_release()

    def cancel_timer(self):
        self.next_check = None
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None

    def toggle_job(self):
        self.week_cancel.set()
        self.week_status = ""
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

        background(self.root, lambda: next_audit(previous), loaded)

    def pause_job(self):
        if self.state == "paused":
            self.resume(self.resume_state)
        elif self.state != "off":
            self.cancel_timer()
            self.week_cancel.set()
            self.resume_state, self.state = self.state, "paused"
            self.render()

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

    def run_week(self):
        folder = CACHE/"weekly"
        if self.week_busy or not (folder/"slot.json").is_file():
            return
        self.week_busy = True
        cancel = self.week_cancel = threading.Event()
        self.week_status = "Проверяем задания недели…"
        def done(message, error):
            self.week_busy = False
            if cancel.is_set():
                if self.state == "waiting":
                    self.run_week()
                return
            if error:
                record("contribute", error)
                self.week_status = "Партия недоступна  ·  Повтор при следующей сверке"
            else:
                self.week_status = message
            self.render()
        background(self.root, lambda: weekly.tick(folder, cancel.is_set), done)

    def step(self):
        self.timer = None
        if self.state != "running":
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
        when = self.next_check.strftime("%H:%M") if self.next_check else ""
        done = f"{BLOCKS}/{BLOCKS}" if self.saved else ""
        caption = {"off": "Выключено", "loading": "Проверяем обновления…", "running": "Проверено " + progress,
                   "paused": "Пауза" + ("  ·  " + progress if self.resume_state == "running" else ""),
                   "retry": "Проверка недоступна  ·  Повтор в " + when,
                   "waiting": f"Готово  ·  {done}  ·  Новых данных нет  ·  Следующая проверка в {when}"}[self.state]
        self.draw_progress()
        visible = self.week_status if self.state == "waiting" else ""
        self.week_note.configure(text=visible)
        if bool(visible) != bool(self.week_note.winfo_manager()):
            if visible:
                self.week_note.pack(before=self.progress, anchor="w", pady=(self.ui.px(3),0))
            else:
                self.week_note.pack_forget()
            self.root.update_idletasks()
            height = self.root.winfo_reqheight()
            self.root.minsize(max(self.ui.px(694), self.root.winfo_reqwidth()), height)
            self.root.geometry(f"{max(self.ui.px(694), self.root.winfo_width())}x{height}")
        self.status.configure(text=caption, fg=RED if self.state == "retry" else PRIMARY if active else MUTED)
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
        self.week_cancel.set()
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
