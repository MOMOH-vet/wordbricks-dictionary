"""Local preview of connected games and legacy per-project packs."""
import json
import re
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
    return labels, f"{info}   {locale}.json   {len(data)} Б"


class ReaderSample:
    """Three scripted panels from the offline example. Never open a project or download a pack."""
    originals = ("雨が降ってきた。", "待って！", "一緒に行こう。")

    def __init__(self, config=None, content=None):
        import project
        self.locales = tuple(project.UI_NAMES)
        self.labels = {}
        for locale in self.locales:
            strings, _ = project.phrases(locale)
            self.labels[locale] = (strings["30"], strings["31"])
        from local_catalog import localization_tables
        japanese = self.locales.index("ja")
        lines = {row[japanese]: dict(zip(self.locales, row)) for row in localization_tables()[1]
                 if len(row) == len(self.locales) and row[japanese] in self.originals}
        self.dialogue = [lines[text] for text in self.originals]
        self.configure(config, content)

    def configure(self, config, content):
        if not config and not content:
            self.languages = self.locales
            self.interface = self.content = ("ja", self.languages)
            return
        buttons = (config["source"], [r["locale"] for r in config["languages"]]) if config else None
        lines = (content["source"], content["languages"]) if content else None
        self.interface, self.content = buttons or lines, lines or buttons
        # Each module can have a different source and a different set of translations.
        ui, ui_targets = self.interface
        text, text_targets = self.content
        self.languages = tuple(dict.fromkeys((*ui_targets, *text_targets, ui, text)))

    def page(self, index, language, interface, content):
        def locale(enabled, pair):
            source, targets = pair
            return language if enabled and language in targets else source
        labels = self.labels[locale(interface, self.interface)]
        return (*labels, self.dialogue[index][locale(content, self.content)])


class ReaderPanel:
    """An interactive reader using the same artwork and approved strings as WordBricks-Local."""
    def __init__(self, parent, ui, interface, content):
        import tkinter as tk
        from tkinter import ttk
        from desktop_style import BRAND, INK, MUTED, PAPER, language_flag
        from project import UI_NAMES
        self.interface, self.content = interface, content
        self.index = 0
        self.p = p = ui.px
        # Two layers of web/local.html. The umbrella advances by 50 of 600 source units per page.
        def artwork(name, width, height):
            folder = BRAND / "ui"
            large = str(folder / (name + "-2x.png"))
            if "nsimage" in parent.tk.call("image", "types"):
                return tk.Image("nsimage", master=parent, **{
                    "as":"file", "source":large, "width":width, "height":height})
            from fractions import Fraction
            scale = Fraction(round(ui.scale * 4), 4)
            if scale == 1:
                return tk.PhotoImage(master=parent, file=str(folder / (name + ".png")))
            picture = tk.PhotoImage(master=parent, file=large)
            ratio = scale / 2
            if ratio.numerator != 1:
                picture = picture.zoom(ratio.numerator)
            return picture if ratio.denominator == 1 else picture.subsample(ratio.denominator)

        try:
            self.sample = ReaderSample()
            self.scene = artwork("reader", 320, 172)
            self.figure = artwork("umbrella", 124, 61)
        except (OSError, ValueError, KeyError, TypeError, tk.TclError):
            self.sample = None
            ui.label(parent, "Пример недоступен. Проверьте файлы SDK.", 14, MUTED,
                     wraplength=p(280)).pack(padx=p(12), pady=p(16))
            return
        self.flags = {code: language_flag(parent, code, p(21)) for code in UI_NAMES}
        top = tk.Frame(parent, bg=PAPER, height=p(38))
        top.pack(fill="x")
        top.pack_propagate(False)
        ui.label(top, "Пример", 16, INK, True).pack(side="left")
        self.picker = ttk.Combobox(top, width=11, state="readonly", font=ui.font(14), style="W.TCombobox")
        self.picker.pack(side="right")
        self.picker.bind("<<ComboboxSelected>>", self.draw)
        self.flag = ui.label(top)
        self.flag.pack(side="right", padx=p(8))

        self.stage = tk.Canvas(parent, width=p(320), height=p(172), bg=PAPER, bd=0, highlightthickness=0)
        self.stage.pack(pady=(p(7 if ui.compact_home else 12), p(8)))
        self.backdrop = self.stage.create_image(p(160), p(86), image=self.scene)
        self.stage.create_image(0, 0, image=self.figure, anchor="s", tags="reader")
        self.line = ui.label(self.stage, size=15, color=INK, bold=True,
                             wraplength=p(161), justify="left")
        self.line.configure(bg=PAPER)
        nav = tk.Frame(parent, bg=PAPER)
        nav.pack(fill="x")
        nav.columnconfigure((0, 2), uniform="arrows", minsize=p(99))
        nav.columnconfigure(1, weight=1)
        self.back = ui.button(nav, "", lambda: self.turn(-1))
        self.next = ui.button(nav, "", lambda: self.turn(1))
        self.counter = ui.label(nav, size=14, color=MUTED)
        self.back.grid(row=0, column=0, sticky="ew")
        self.counter.grid(row=0, column=1)
        self.next.grid(row=0, column=2, sticky="ew")
        self.configure(None, None, reset=True)
        self.draw()

    def configure(self, config, content, *, reset=False):
        if self.sample is None:
            return
        from project import UI_NAMES
        current = self.picker.get()
        self.sample.configure(config, content)
        values = [UI_NAMES[code] for code in self.sample.languages]
        self.picker.configure(values=values)
        if reset or current not in values:
            self.picker.current(0)
            self.index = 0
        else:
            self.picker.current(values.index(current))

    def turn(self, step):
        target = self.index + step
        if 0 <= target < len(self.sample.dialogue):
            self.index = target
            self.draw()

    def draw(self, event=None):
        if self.sample is None:
            return
        from desktop_style import PAPER
        language = self.sample.languages[self.picker.current()]
        self.flag.configure(image=self.flags[language])
        back, ahead, words = self.sample.page(self.index, language, self.interface.get(), self.content.get())
        total = len(self.sample.dialogue)
        self.back.configure(text=back, state="normal" if self.index else "disabled")
        self.next.configure(text=ahead, state="normal" if self.index + 1 < total else "disabled")
        self.counter.configure(text=f"{self.index + 1} / {total}")
        if self.line.cget("text") == words:
            return
        p, canvas = self.p, self.stage
        # A partial canvas repaint on macOS stretches the background into the
        # damaged rectangle. Invalidate the entire scene when changing layers.
        canvas.itemconfigure(self.backdrop, image=self.scene)
        canvas.coords("reader", p(100 + self.index * 320/12), p(172))
        self.line.configure(text=words)
        canvas.delete("dialogue")
        x, y, radius = p(21), p(16), p(12)
        w, h = self.line.winfo_reqwidth() + p(26), self.line.winfo_reqheight() + p(19)
        right, bottom = x + w, y + h
        paint = dict(fill=PAPER, outline="", tags="dialogue")
        canvas.create_polygon(x+radius, y, right-radius, y, right, y, right, y+radius,
                              right, bottom-radius, right, bottom, right-radius, bottom,
                              x+radius, bottom, x, bottom, x, bottom-radius,
                              x, y+radius, x, y, smooth=True, **paint)
        left = x + min(w // 2, p(74))
        canvas.create_polygon(left, bottom-p(2), left+p(16), bottom-p(2),
                              left+p(3), bottom+p(11), **paint)
        canvas.create_window(x + w//2, y + h//2, window=self.line, tags="dialogue")


def open_window(root, source, config, *, ui):
    from project import translated, coverage, UI_NAMES
    base = config["source"]
    import tkinter as tk
    from tkinter import ttk
    from desktop_style import PAPER, INK, CLOUD
    p = ui.px
    window, frame = ui.dialogue(root, source.name if source else "Примеры фраз")
    bar = tk.Frame(frame, bg=PAPER)
    bar.pack(fill="x")
    ui.label(bar, "Язык", 18, INK, True).pack(side="left")
    codes = [base] + [row["locale"] for row in config["languages"]]
    picker = ttk.Combobox(bar, width=14, state="readonly",
                          font=ui.font(14), style="W.TCombobox", values=[UI_NAMES[code] for code in codes])
    picker.current(0)
    picker.pack(side="right")
    text = tk.Text(frame, wrap="word", width=42, height=17, padx=p(14), pady=p(10),
                   bg=CLOUD, fg=INK, bd=0, highlightthickness=0, spacing3=p(8), font=ui.font(15))
    text.pack(fill="both", expand=True, pady=(p(12), 0))
    text.tag_configure("section", font=ui.font(14, True), foreground=INK, spacing1=p(12))
    def choose(event=None):
        try:
            rows = translated(source, config, codes[picker.current()])
            if source:
                matched, total = coverage(source, config)
                window.title(f"WordBricks SDK — {source.name} ({matched} из {total})")
            # Lower- and initial-uppercase spellings share one sense. Show it once.
            content = "\n".join(v for k, v in rows.items() if source or not k.startswith(("w.", "t.")))
            words = [] if source else [v for k, v in rows.items() if k.startswith("w.")]
        except (ValueError, OSError, KeyError):
            content, words = "Проверьте исходный файл", []
        text.configure(state="normal")
        text.delete("1.0", "end")
        text.insert("end", content)
        if words:
            text.insert("end", f"\nСлова из словаря ({len(words)})\n", "section")
            text.insert("end", "\n".join(words))
        text.configure(state="disabled")

    picker.bind("<<ComboboxSelected>>", choose)
    choose()
    ui.fit(window)
    return window


def draft_dialog(app, parent, folder, source, report, background, finished):
    """Explicit, cancellable local suggestions. Never approve or write a translation here."""
    import shutil
    import threading
    import tkinter as tk
    from tkinter import ttk, filedialog
    import offline_models as models
    from desktop_style import PAPER, INK, MUTED, RED

    ui, p = app.ui, app.ui.px
    summary, _ = models.ui_plan(report)
    targets = [lang.upper() for lang in summary["languages"] if lang not in summary["lookup"]]
    win, body = app.dialogue("Черновики интерфейса")
    win.transient(parent)
    win.grab_set()
    ui.label(body, f'Строк для перевода — {summary["count"]}    {", ".join(targets)}',
             15, INK, True).pack(anchor="w")
    note = "Текст останется на компьютере. Проверьте каждый перевод перед сохранением."
    if summary["lookup"]:
        note += " Только библиотека и правки автора для " + ", ".join(x.upper() for x in summary["lookup"]) + "."
    ui.label(body, note, 14, MUTED, wraplength=p(425), justify="left").pack(anchor="w", pady=p(7))
    ui.label(body, "Доверенный Node.js 22 или новее", 14, INK, True).pack(anchor="w")
    row = tk.Frame(body, bg=PAPER)
    row.pack(fill="x", pady=p(6))
    path = tk.StringVar(win)
    entry = ttk.Entry(row, textvariable=path, state="readonly", width=36)
    entry.pack(side="left", fill="x", expand=True, padx=(0, p(8)))
    allow = tk.BooleanVar(win, False)
    stopped = threading.Event()
    win.bind("<Destroy>", lambda event: stopped.set() if event.widget == win else None, add=True)

    def choose():
        name = app.ask(filedialog.askopenfilename, parent=win, title="Выберите установленный Node.js")
        if name:
            try:
                path.set(str(models.node_binary(name, folder)))
                status.configure(text="")
                submit.configure(state="normal")
            except (OSError, ValueError):
                path.set("")
                submit.configure(state="disabled")
                status.configure(text="Выберите node или node.exe вне папки проекта", fg=RED)

    browse = ui.button(row, "Выбрать", choose)
    browse.pack(side="right")
    size = f'{(summary["modelBytes"]+models.RUNTIME["size"])/1_000_000:.1f}'.replace(".", ",")
    download = ttk.Checkbutton(body, text=f"Скачать недостающие модели   ≈ {size} МБ", variable=allow,
                               cursor=ui.select, style="Labels.SDK.TCheckbutton")
    download.pack(anchor="w", pady=(p(6), 0))
    ui.label(body, "Движок Bergamot из npm и модели Mozilla. Без галочки используются только файлы в профиле SDK.",
             13, MUTED, wraplength=p(425), justify="left").pack(anchor="w", pady=(p(5), 0))
    status = ui.label(body, size=13, color=MUTED, wraplength=p(425), justify="left")
    status.pack(anchor="w", pady=p(8))
    controls = tk.Frame(body, bg=PAPER)
    controls.pack(fill="x")

    def submit_drafts():
        binary, fetch = path.get(), models.get_bytes if allow.get() else None
        for widget in (submit, browse, download):
            widget.configure(state="disabled")
        status.configure(text="Готовлю черновики…", fg=MUTED)
        def done(result, error):
            if error:
                status.configure(text=str(error) if isinstance(error, ValueError)
                                 else "Проверьте Node.js и доступ к моделям", fg=RED)
                for widget in (submit, browse, download):
                    widget.configure(state="normal")
                ui.fit(win)
                return
            win.destroy()
            if parent.winfo_exists():
                finished(result)
        background(win, lambda: models.draft_ui(folder, source, binary, report["revision"],
                                                fetch=fetch, cancelled=stopped), done)

    submit = ui.form_actions(controls, win, "Подготовить", submit_drafts)
    try:
        path.set(str(models.node_binary(shutil.which("node") or "", folder)))
    except (OSError, ValueError):
        status.configure(text="Выберите установленный Node.js для локального перевода")
        submit.configure(state="disabled")
    ui.fit(win, 465)
    return win


def edit_project(app, folder, source, *, background):
    """Keep this window bound to its original project even if the main selection changes."""
    import tkinter as tk
    from tkinter import ttk
    from desktop_style import PAPER, INK, MUTED, PRIMARY, CLOUD, RED, BORDER, SOFT, compact_name
    import project
    import setup_guide
    import translation_queue

    report = project.review(folder, source, core=True)
    drafts = {}
    ui, p = app.ui, app.ui.px
    title = compact_name(folder.name, 38)
    win, body = app.dialogue("Переводы проекта " + title)
    win.title("WordBricks SDK — " + folder.name)
    bar = tk.Frame(body, bg=PAPER)
    bar.pack(fill="x")
    scope = ui.label(bar, size=14, color=MUTED)
    scope.pack(side="left")
    picker = ttk.Combobox(bar, width=13, state="readonly", font=ui.font(14), style="W.TCombobox")
    picker.pack(side="right")
    ui.label(bar, "Перевод на", 14, INK).pack(side="right", padx=p(8))
    queue_file = translation_queue.location(folder, source) if source else None
    queued = {}
    enabled = tk.BooleanVar(win, value=bool(queue_file and queue_file.is_file()))

    def toggle_queue():
        from tkinter import messagebox
        enable = enabled.get()
        text = ("Сохранять исходные подписи, ключи и языки на этом компьютере при открытии "
                "и обновлении переводов? Выбирайте только строки интерфейса без личных данных. "
                "Отправки и публикации нет." if enable else
                "Остановить сбор и удалить локальную очередь этого файла? Переводы проекта сохранятся.")
        if not app.ask(messagebox.askyesno, "Очередь переводов", text, parent=win, default="no"):
            enabled.set(not enable)
            return
        try:
            if not enable:
                translation_queue.disable(folder, source)
            load(report, locale())
            if enable and enabled.get():
                mode.set("Очередь")
                filter_rows()
        except (OSError, ValueError):
            enabled.set(queue_file.is_file())
            note.configure(text="Проверьте файл очереди. Строки проекта сохранены.", fg=RED)

    if source:
        ui.style.configure("Edit.SDK.TCheckbutton", background=PAPER, foreground=INK, font=ui.font(14))
        ttk.Checkbutton(bar, text="Локальная очередь", variable=enabled, command=toggle_queue,
                        style="Edit.SDK.TCheckbutton", cursor=ui.select).pack(side="left", padx=p(10))

    search = tk.Frame(body, bg=PAPER)
    search.pack(fill="x", pady=p(10))
    ui.label(search, "Поиск", 14, INK, True).pack(side="left")
    query = tk.StringVar(win)

    def field(parent, **opts):
        return tk.Entry(parent, bg=CLOUD, fg=INK, insertbackground=INK, bd=0, highlightthickness=p(1),
                        highlightbackground=BORDER, highlightcolor=PRIMARY, font=ui.font(15), **opts)

    entry = field(search, textvariable=query)
    entry.pack(side="left", fill="x", expand=True, ipady=p(7), padx=p(10))
    if source:
        ui.button(search, "Перевести", lambda: suggest()).pack(side="right", padx=(p(8), 0))
    modes = ["Все строки", "На проверку", "Мои правки"] + (["Черновики"] if source else [])
    mode = ttk.Combobox(search, state="readonly", width=15, font=ui.font(14), style="W.TCombobox",
                        values=modes)
    mode.current(0)
    mode.pack(side="right")
    surface = tk.Frame(body, bg=PAPER)
    surface.pack(fill="both", expand=True)
    ui.style.configure("Edit.Treeview", font=ui.font(14), foreground=INK, background=PAPER,
                       fieldbackground=PAPER, rowheight=p(33), borderwidth=0)
    ui.style.configure("Edit.Treeview.Heading", font=ui.font(13, True), foreground=INK,
                       background=CLOUD, relief="flat", padding=p(6))
    ui.style.map("Edit.Treeview", background=[("selected", SOFT)], foreground=[("selected", INK)])
    table = ttk.Treeview(surface, columns=("key", "original", "value", "status"), show="headings",
                         height=7 if ui.compact else 9, selectmode="browse", style="Edit.Treeview")
    for col, label, width in (("key", "Ключ", 142), ("original", "Оригинал", 180),
                              ("value", "Перевод", 180), ("status", "Статус", 136)):
        table.column(col, width=p(width), minwidth=p(85), anchor="w")
        table.heading(col, text=label, anchor="w")
    scroll = ttk.Scrollbar(surface, orient="vertical", command=table.yview)
    table.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    table.pack(side="left", fill="both", expand=True)
    table.tag_configure("attention", foreground=RED)
    table.tag_configure("draft", foreground=PRIMARY)
    table.tag_configure("alternate", background=CLOUD)
    note = ui.label(body, size=13, color=MUTED, wraplength=p(640), justify="left")
    note.pack(anchor="w", pady=p(10))
    buttons = tk.Frame(body, bg=PAPER)
    buttons.pack(fill="x")
    kinds = {"original": "Нет перевода", "catalog": "Библиотека", "key": "Моя строка", "game": "Для экспорта",
             "project": "Весь проект", "name": "Имя", "ui": "Интерфейс", "expression": "Выражение",
             "authored": "Авторский"}

    def locale():
        return report["languages"][picker.current()]

    def selected():
        ids = table.selection()
        return report["rows"][int(ids[0])] if ids else None

    def suggestion(row):
        if row and row["kind"] == "original":
            return drafts.get((report["source"], row["locale"], row["id"], row["original"]))

    def suggest():
        def show(batch):
            if report["revision"] != batch["revision"]:
                note.configure(text="Набор строк изменился. Обновите переводы.", fg=RED)
                return
            if not batch["changes"]:
                note.configure(text="Нет новых вариантов. Проверьте языки и модели.", fg=MUTED)
                return
            for row in batch["changes"]:
                drafts[report["source"], row["locale"], row["id"], row["original"]] = row["value"]
            codes = [r["locale"] for r in batch["changes"]]
            if locale() not in codes:
                picker.current(report["languages"].index(codes[0]))
            mode.current(3)
            query.set("")
            note.configure(text=f"Черновиков на всех языках — {len(codes)}. Откройте строку или выделите "
                                "несколько и нажмите «Принять». До сохранения они видны только здесь.", fg=PRIMARY)
        try:
            draft_dialog(app, win, folder, source, report, background, show)
        except ValueError as exc:
            note.configure(text=str(exc), fg=RED)

    def filter_rows(*_):
        code, find, group = locale(), query.get().strip().casefold(), mode.current()
        pending = mode.get() == "Очередь"
        lexical = mode.get() == "Варианты Core"
        table.configure(selectmode="extended" if group == 3 else "browse")
        table.delete(*table.get_children())
        count = 0
        for i, row in enumerate(report["rows"]):
            if row["locale"] != code or (group == 1 and not row["issues"]):
                continue
            if group == 2 and (row["kind"] not in ("project", "key") or
                               row["kind"] == "project" and row["id"]):
                continue
            task = queued.get(row["id"], {}).get("targets", {}).get(code)
            if pending and (not task or "stale" in row["issues"]):
                continue
            candidate = suggestion(row) if not lexical and not pending else None
            options = row.get("core", ())
            if (group == 3 and not candidate) or (lexical and not options):
                continue
            if (find and find not in (candidate or "").casefold() and not any(
                    find in row[k].casefold() for k in ("id", "original", "value", "description"))
                    and not any(find in option["translation"].casefold() for option in options)):
                continue
            count += 1
            if count > 500:
                continue
            status = kinds[row["kind"]]
            if "stale" in row["issues"]:
                status = "Устарело"
            elif "context" in row["issues"]:
                status = "Нужен контекст"
            if options:
                status = "Выбор смысла" if len(options) > 1 else "Вариант Core"
            if pending and task["reason"] == "context":
                status = "Нужен контекст"
            tags = ["alternate"] if count % 2 == 0 else []
            if candidate or options or row["issues"]:
                tags.append("draft" if candidate or options else "attention")
            variants = " / ".join(item["translation"] for item in options) if lexical else ""
            values = [row["id"] or "—", row["original"], candidate or variants or row["value"],
                      "Черновик" if candidate else status]
            table.insert("", "end", iid=str(i), values=[" ".join(x.split()) for x in values], tags=tags)
        if count:
            table.selection_set(table.get_children()[0])
        edit.configure(state="normal" if count else "disabled")
        add.configure(text="Принять" if group == 3 else "Добавить",
                      state="disabled" if group == 3 and not count else "normal")
        info = f"Найдено {count}" if count else "Совпадений нет. Можно добавить свою строку."
        if group == 3 and not count:
            info = "Здесь нет черновиков. Проверьте другой язык или вернитесь ко всем строкам."
        if pending:
            info = f"В очереди для этого языка — {count}. Откройте строку для проверки смысла."
        if lexical:
            info = (f"Найдено {count}. Откройте «Изменить» и выберите значение. В проект попадёт только сохранённый перевод."
                    if count else "Нет пропусков с подходящими вариантами Core. Проверьте поиск и язык.")
        if count > 500:
            info += ". Показаны первые 500. Уточните поиск."
        note.configure(text=info, fg=MUTED)

    def load(new, code=None):
        nonlocal report
        report = new
        queued.clear()
        failed = False
        if enabled.get():
            try:
                translation_queue.refresh(folder, source, queue_file, expected_revision=new["revision"])
                queued.update(translation_queue.load(queue_file)["items"])
            except (OSError, ValueError, TypeError, KeyError, RecursionError):
                failed = True
                enabled.set(queue_file.is_file())
        mode.configure(values=modes + (["Варианты Core"] if "coreVersion" in report else [])
                       + (["Очередь"] if enabled.get() and not failed else []))
        if mode.current() < 0:
            mode.current(0)
        codes = report["languages"]
        picker.configure(values=[project.UI_NAMES[c] for c in codes])
        picker.current(codes.index(code) if code in codes else 0)
        scope.configure(text=report["source"].upper() + "    " +
                        (compact_name(source.name, 30) if source else "Библиотека и мои строки"))
        filter_rows()
        if failed:
            note.configure(text="Очередь не обновлена. Проверьте доступ к файлу и обновите переводы.", fg=RED)

    def refresh():
        try:
            load(project.review(folder, source, core=True), locale())
            app.restore_project()
        except (ValueError, OSError):
            note.configure(text="Проверьте настройки проекта и исходный файл.", fg=RED)

    def copy():
        app.root.clipboard_clear()
        app.root.clipboard_append(setup_guide.review_prompt(folder, source))
        note.configure(text="Промпт для проверки всех языков скопирован", fg=PRIMARY)

    def select_visible(event):
        if mode.current() == 3:
            table.selection_set(table.get_children())
            return "break"

    def accept_selection():
        if mode.current() != 3:
            return editor()
        changes = []
        for iid in table.selection():
            row = report["rows"][int(iid)]
            value = suggestion(row)
            if value and row["locale"] == locale():
                changes.append(dict(locale=row["locale"], id=row["id"], original=row["original"], value=value))
        if not changes:
            note.configure(text="Выделите черновики для проверки", fg=MUTED)
            return
        batch = dict(revision=report["revision"], changes=changes)
        form, panel = app.dialogue("Проверка перевода")
        form.transient(win)
        form.grab_set()
        ui.label(panel, f"{project.UI_NAMES[locale()]}    Выбрано строк — {len(changes)}", 15, INK, True).pack(anchor="w")
        area = tk.Frame(panel, bg=CLOUD)
        area.pack(fill="both", expand=True, pady=p(9))
        sample = tk.Text(area, width=49, height=10 if ui.compact else 14, wrap="word", bd=0, bg=CLOUD,
                         fg=INK, font=ui.font(15), padx=p(9), pady=p(8))
        scroller = ttk.Scrollbar(area, command=sample.yview)
        sample.configure(yscrollcommand=scroller.set)
        scroller.pack(side="right", fill="y")
        sample.pack(fill="both", expand=True)
        sample.tag_configure("key", foreground=MUTED, font=ui.font(13))
        sample.tag_configure("target", foreground=PRIMARY, font=ui.font(15, True))
        for change in changes:
            sample.insert("end", change["id"]+"\n", "key")
            sample.insert("end", change["original"]+"\n")
            sample.insert("end", change["value"]+"\n\n", "target")
        sample.configure(state="disabled")
        status = ui.label(panel, "Сохранённые строки станут правками проекта.", 13, MUTED,
                          wraplength=p(430), justify="left")
        status.pack(anchor="w", pady=(0, p(9)))
        def save_selection():
            try:
                project.apply_changes(folder, source, batch)
            except (OSError, ValueError) as exc:
                status.configure(text=str(exc) if isinstance(exc, ValueError) else "Проверьте доступ к проекту", fg=RED)
                ui.fit(form)
                return
            form.destroy()
            refresh()
            note.configure(text=f"Сохранено строк — {len(changes)}", fg=PRIMARY)
        actions = tk.Frame(panel, bg=PAPER)
        actions.pack(fill="x")
        ui.form_actions(actions, form, "Сохранить", save_selection)
        ui.fit(form, 480)

    def editor(row=None):
        code, revision = locale(), report["revision"]
        stale = bool(row and "stale" in row["issues"])
        key = row["id"] if row else ""
        original = row["original"] if row else query.get()
        form, panel = app.dialogue("Своя строка")
        form.transient(win)
        form.grab_set()
        form.title("WordBricks SDK — " + title)
        ui.label(panel, f'{title}     {report["source"].upper()} → {project.UI_NAMES[code]}',
                 14, MUTED, True, wraplength=p(425)).pack(anchor="w", pady=(0, p(12)))
        key_field = None
        if key or not source:
            ui.label(panel, "Ключ строки" if source else "Ключ строки (пустой для всего проекта)",
                     14, INK, True).pack(anchor="w")
            key_field = field(panel)
            key_field.pack(fill="x", ipady=p(6), pady=(p(5), p(10)))
            key_field.insert(0, key)
            if source or key or row and row["kind"] == "project":
                key_field.configure(state="readonly", readonlybackground=CLOUD)
        def area(label, value, locked):
            ui.label(panel, label, 14, INK, True).pack(anchor="w")
            text = tk.Text(panel, width=43, height=2, wrap="word", font=ui.font(15), bg=CLOUD,
                           fg=INK, insertbackground=INK, bd=0, padx=p(8), pady=p(7), undo=True,
                           highlightthickness=p(1), highlightbackground=BORDER, highlightcolor=PRIMARY)
            text.pack(fill="x", pady=(p(5), p(10)))
            text.insert("1.0", value)
            if locked:
                text.configure(state="disabled")
            return text

        base = area("Оригинал", original, bool(row))
        if row and row["description"]:
            ui.label(panel, row["description"][:240], 13, MUTED, wraplength=p(430),
                     justify="left").pack(anchor="w", pady=(0, p(8)))
        candidate = suggestion(row) if mode.get() not in ("Варианты Core","Очередь") else None
        target = area("Черновик для проверки" if candidate else "Перевод",
                      row["value"] if row and row["kind"] != "original" else candidate or "", stale)
        whole = tk.BooleanVar(form, value=not key)
        options = list(row.get("core", ())) if row else []
        task = queued.get(key, {}).get("targets", {}).get(code)
        if task and not stale and task["choices"]:
            from shared_library import bundled
            for ident in task["choices"]:
                unit = bundled().entry(ident)
                options.append(dict(translation=unit["terms"][code], sense=unit["context"]))
        if options:
            bar = tk.Frame(panel, bg=PAPER)
            bar.pack(fill="x")
            ui.label(bar, "Из библиотеки" if task and task["choices"] else "Из Core", 14, INK, True).pack(side="left")
            senses = ttk.Combobox(bar, state="readonly", width=18, font=ui.font(14), style="W.TCombobox",
                                  values=[f'{i}. {item["translation"]}' for i, item in enumerate(options, 1)])
            senses.pack(side="left", fill="x", expand=True, padx=p(8))
            meaning = ui.label(panel, size=13, color=MUTED, wraplength=p(430), justify="left")
            meaning.pack(anchor="w", pady=(p(5), p(8)))

            def use_option():
                if senses.current() < 0:
                    return
                target.delete("1.0", "end")
                target.insert("1.0", options[senses.current()]["translation"])
                if len(options) > 1 or "context" in row["issues"]:
                    whole.set(False)
                    switch.configure(state="disabled")
                    show_scope()
                target.focus_set()

            insert = ui.button(bar, "Подставить", use_option)
            insert.pack(side="right")

            def show_meaning(*_):
                index = senses.current()
                insert.configure(state="normal" if index >= 0 else "disabled")
                meaning.configure(text=options[index]["sense"][:180] if index >= 0
                                  else "Сверьте значение с описанием строки.")
                ui.fit(form)

            if len(options) == 1:
                senses.current(0)
            else:
                senses.set("Выберите значение")
            senses.bind("<<ComboboxSelected>>", show_meaning)
            show_meaning()
        if key and not stale and row["kind"] not in ("key", "project"):
            switch = ttk.Checkbutton(panel, text="Для всего проекта", variable=whole,
                                     style="Edit.SDK.TCheckbutton", cursor=ui.select)
            ui.style.configure("Edit.SDK.TCheckbutton", background=PAPER, foreground=INK, font=ui.font(14))
            switch.pack(anchor="w")
            scope = ui.label(panel, size=13, color=MUTED)
            scope.pack(anchor="w", pady=(p(4), 0))
            def show_scope():
                scope.configure(text="Все точные совпадения в проекте" if whole.get()
                                else "Только для этого ключа и точного оригинала")
            switch.configure(command=show_scope)
            show_scope()
        elif not key and source:
            ui.label(panel, "Для всего проекта при точном совпадении", 14, MUTED).pack(anchor="w")
        message = ui.label(panel, size=13, color=RED, wraplength=p(430), justify="left")
        message.pack(anchor="w", pady=p(7))
        controls = tk.Frame(panel, bg=PAPER)
        controls.pack(fill="x")

        def error(text):
            message.configure(text=text)
            ui.fit(form)

        def save(reset=False):
            ident = key_field.get() if key_field and (not key or not whole.get()) else ""
            change = dict(locale=code, id=ident, original=base.get("1.0", "end-1c"),
                          value=None if reset else target.get("1.0", "end-1c"))
            if not row and any(old["locale"] == code and old["id"] == ident
                               and old["original"] == change["original"] and old["kind"] in ("project", "key")
                               for old in report["rows"]):
                error("Такая правка уже есть. Выберите её в «Моих правках».")
                return
            try:
                project.apply_changes(folder, source, dict(revision=revision, changes=[change]), manual=True)
            except ValueError as exc:
                error(str(exc))
                return
            except OSError:
                error("Не удалось записать файлы проекта")
                return
            form.destroy()
            refresh()
            note.configure(text="Правка удалена" if reset else "Сохранено в проекте для " + code.upper(), fg=PRIMARY)

        if stale:
            message.configure(text="Ключ или исходный текст изменился. Эта правка больше не действует.")
        else:
            ui.form_actions(controls, form, "Сохранить", save)
        if row and (row["kind"] == "key" or row["kind"] == "project" and not key):
            if stale:
                ui.form_actions(controls, form, "Удалить правку", lambda: save(True))
            else:
                ui.button(controls, "Удалить правку", lambda: save(True), "Link").pack(side="left")
        if not stale:
            (target if original else base).focus_set()
        ui.fit(form)

    def export_ui():
        from tkinter import filedialog
        try:
            def check(destination=None):
                return project.build_ui(folder, source, destination=destination,
                                        expected_revision=report["revision"])
            summary = check()
            if not summary["ready"]:
                blocked = [(lang, row) for lang, row in summary["languages"].items()
                           if row["invalid"] or (row["eligible"] and row["missing"])]
                if not blocked:
                    note.configure(text="Для экспорта нужен стабильный язык с переводом хотя бы половины строк.", fg=RED)
                    return
                code, issues = blocked[0]
                picker.current(report["languages"].index(code))
                mode.current(1)
                query.set("")
                first = (issues["missing"] or issues["invalid"])[0]
                note.configure(text=f"До экспорта проверьте {code.upper()}. Пропуски — {len(issues['missing'])}. "
                                    f"Ошибки формата — {len(issues['invalid'])}. Первый ключ — {first[:60]}", fg=RED)
                return
            path = app.ask(filedialog.asksaveasfilename, parent=win, title="Сохранить готовые языки интерфейса",
                           initialfile="wordbricks-ui.json", filetypes=[("JSON", "*.json")], defaultextension=".json")
            if path:
                check(Path(path))
                note.configure(text=f"Сохранено в {compact_name(Path(path).name,32)}. "
                                    f"Строк — {summary['total']}. Языки перевода — {', '.join(summary['distributed'])}.", fg=PRIMARY)
        except ValueError as exc:
            note.configure(text=str(exc), fg=RED)
        except OSError:
            note.configure(text="Выберите новый доступный файл. Исходные строки сохранены.", fg=RED)

    def change(event=None):
        row = selected()
        if row and (event is None or event.keysym == "Return" or table.identify_row(event.y)):
            editor(row)

    ui.button(buttons, "Скопировать промпт", copy, "Link").pack(side="left")
    ui.button(buttons, "Обновить", refresh).pack(side="left", padx=p(6))
    if source:
        ui.button(buttons, "Экспорт JSON", export_ui).pack(side="left")
    edit = ui.button(buttons, "Изменить", change, "Action")
    edit.pack(side="right")
    add = ui.button(buttons, "Добавить", accept_selection)
    add.pack(side="right", padx=p(8))
    picker.bind("<<ComboboxSelected>>", filter_rows)
    mode.bind("<<ComboboxSelected>>", filter_rows)
    table.bind("<Double-1>", change)
    table.bind("<Return>", change)
    table.bind("<Control-a>", select_visible)
    if table.tk.call("tk", "windowingsystem") == "aqua":
        table.bind("<Command-a>", select_visible)
    entry.bind("<Return>", change)
    query.trace_add("write", filter_rows)
    load(report)
    entry.focus_set()
    win.update_idletasks()
    win.minsize(win.winfo_reqwidth(), win.winfo_reqheight())
    return win
