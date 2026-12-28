"""Tabbed SDK home. UI language, sample language and project languages are independent."""
import json
from pathlib import Path
import tkinter as tk
from tkinter import ttk
import webbrowser

import instance
import project
import reviewer
from desktop_reader import Comparison
from desktop_style import (HomeViewport, language_flag, vector, BORDER, CLOUD, DIALOG_BORDER,
                           INK, MUTED, PAGE, PAPER, PRIMARY, SOFT, compact_name)
from diagnostics import SDK
from wordbricks import ORIGIN, archive_metadata, save_result

LABELS = json.loads((Path(__file__).parent / "catalog/desktop.json").read_bytes())
SEARCH_LANGUAGES = {code: name + (" (пилот)" if code in project.PILOT else "")
                    for code, name in project.UI_NAMES.items()}


def language_setting():
    return instance.home() / "desktop-language"


def saved_language():
    path = language_setting()
    try:
        if not path.is_symlink() and path.is_file() and path.stat().st_size <= 4:
            code = path.read_text("ascii").strip()
            if code in LABELS["local"]:
                return code
    except (OSError, UnicodeError):
        pass
    return "ru"


class Home:
    language = "ru"
    page = None
    agent_choices = ()
    disclosure_open = False
    update_version = ""

    def t(self, key, **params):
        return LABELS[key][self.language].format(**params)

    def bind_text(self, widget, key, suffix=""):
        widget.configure(text=self.t(key)+suffix)
        self.captions.append((widget, key, suffix))
        return widget

    def caption(self, parent, key, *args, **options):
        return self.bind_text(self.ui.label(parent, "", *args, **options), key)

    def action(self, parent, key, command, kind="Light", suffix=""):
        return self.bind_text(self.ui.button(parent, "", command, kind), key, suffix)

    def icon(self, widget, name, size):
        side = self.ui.px(size)
        widget.icon = vector(widget, name, side, side)
        widget.configure(image=widget.icon, compound="left")
        return widget

    def build_home(self):
        ui, root, p = self.ui, self.root, self.ui.px
        self.captions, self.tabs, self.pages = [], {}, {}
        self.language = saved_language()
        ui.cancel_title = self.t("cancel")
        self.flags = {code: language_flag(root, code, p(20)) for code in LABELS["local"]}
        self.word_flags = {**self.flags, **{code:language_flag(root, code, p(20))
                                           for code in project.UI_NAMES if code not in self.flags}}
        self.styles()
        header = tk.Frame(root, bg=PAGE, padx=p(28), pady=p(15))
        header.pack(fill="x")
        ui.label(header, image=ui.logo).pack(side="left")
        identity = tk.Frame(header, bg=PAGE)
        identity.pack(side="left", padx=p(12))
        title = tk.Frame(identity, bg=PAGE)
        title.pack(anchor="w")
        ui.label(title, "WordBricks SDK", 21, PAPER, True).pack(side="left")
        ui.label(title, SDK.split("-")[0], 14, "#c7d6ed").pack(side="left", padx=p(8))
        self.action(identity, "by", lambda: webbrowser.open("https://project.vet-ka.uz/"),
                    "Credit", " VETKA").pack(anchor="w")
        update = tk.Frame(header, bg=PAGE)
        update.pack(side="right")
        self.update_button = self.action(update, "update", self.update_guide, "Quiet")
        self.icon(self.update_button, "refresh", 16).pack(fill="x")
        self.auto_check = self.bind_text(tk.Checkbutton(
            update, cursor=ui.select, font=ui.font(13), command=self.toggle_updates,
            variable=self.auto_updates, takefocus=1, bg=PAGE, fg=PAPER, selectcolor=PAGE,
            activebackground=PAGE, activeforeground=PAPER, highlightbackground=PAGE,
            highlightcolor=CLOUD, highlightthickness=1, bd=0), "auto")
        self.auto_check.pack(pady=(p(3), 0))
        if not self.only_help:
            bar = tk.Frame(root, bg=PAPER, padx=p(24))
            bar.pack(fill="x")
            for i, (key, icon) in enumerate((("local", "phrases"), ("dictionary", "words"), ("help", "audit"))):
                bar.columnconfigure(i, weight=1, uniform="tabs")
                btn = self.action(bar, key, lambda k=key: self.select_page(k), "Tab")
                btn.icon = vector(root, icon, p(19), p(19))
                btn.configure(image=btn.icon, compound="left")
                btn.grid(row=0, column=i, sticky="ew", pady=p(7))
                underline = tk.Frame(bar, bg=PAPER, height=p(3))
                underline.grid(row=1, column=i, sticky="ew")
                self.tabs[key] = btn, underline
            tk.Frame(root, height=1, bg=BORDER).pack(fill="x")
        footer = tk.Frame(root, bg=CLOUD, padx=p(28), pady=p(12))
        footer.pack(side="bottom", fill="x")
        tk.Frame(root, height=1, bg=BORDER).pack(side="bottom", fill="x")
        actions = tk.Frame(footer, bg=CLOUD)
        actions.pack(side="right")
        self.close_button = ui.button(actions, "", self.close, "Footer")
        self.exit_button = self.action(actions, "exit", self.quit, "Footer")
        for button in (self.exit_button, self.close_button):
            button.configure(width=9)
        self.locale = ui.button(footer, "", self.language_menu, "Footer")
        self.locale.pack(side="right", padx=p(12))
        ui.label(footer, image=ui.small).pack(side="left", padx=(0, p(9)))
        self.close_note = ui.label(footer, size=13, color=MUTED, justify="left", wraplength=p(488))
        self.close_note.pack(side="left")
        self.viewport = HomeViewport(root, ui, 20)
        if not self.only_help:
            self.build_local(self.new_page("local"))
            self.build_dictionary(self.new_page("dictionary"))
            root.bind("<Control-Tab>", lambda _: self.next_tab(1))
            root.bind("<Control-Shift-Tab>", lambda _: self.next_tab(-1))
        self.build_help(self.new_page("help"))
        self.translate_home()
        self.select_page("help" if self.only_help else "local", fit=False)

    def styles(self):
        ui, p = self.ui, self.ui.px
        ui.module_styles()
        ui.switch_style()
        ui.style.configure("Credit.TButton", padding=(p(1), p(2)), anchor="w")
        for name, base, size, color in (("Tab", "Link", 15, MUTED), ("Active", "Link", 15, PRIMARY),
                                         ("Choice", "Link", 13, INK), ("Selected", "Language", 13, PRIMARY)):
            target = name + ".TButton"
            if name in ("Active", "Tab"):
                # Selection is already indicated by the bar. Keep focus visible
                # for keyboard navigation without drawing a second border.
                ui.style.layout(target, [("Button.padding", {"sticky": "nswe", "children": [
                    ("Button.label", {"sticky": "nswe"})]})])
                ui.style.map(target, foreground=[("focus", "#1644a6"), ("active", PRIMARY)])
            else:
                ui.style.layout(target, ui.style.layout(base+".TButton"))
            ui.style.configure(target, padding=(p(7), p(8)), anchor="center", width=0,
                               foreground=color, background=PAPER, font=ui.font(size, True))
        ui.style.configure("Row.SDK.TCheckbutton", font=ui.font(16, True), foreground=INK,
                           background=PAPER, padding=p(4))
        ui.style.map("Row.SDK.TCheckbutton", background=[("active", PAPER), ("disabled", PAPER)],
                     foreground=[("disabled", MUTED)])

    def new_page(self, key):
        page = self.pages[key] = tk.Frame(self.viewport.body, bg=PAPER)
        return page

    def next_tab(self, direction):
        keys = list(self.pages)
        self.select_page(keys[(keys.index(self.page)+direction) % len(keys)])
        self.tabs[self.page][0].focus_set()
        return "break"

    def select_page(self, key, *, fit=True):
        if key not in self.pages or self.page == key:
            return
        if self.page:
            self.pages[self.page].pack_forget()
        self.page = key
        self.pages[key].pack(fill="both", expand=True)
        for name, (button, line) in self.tabs.items():
            line.configure(bg=PRIMARY if name == key else PAPER)
            button.configure(style="Active.TButton" if name == key else "Tab.TButton")
        self.viewport.xview_moveto(0)
        self.viewport.yview_moveto(0)
        if fit:
            self.resize()

    def language_menu(self):
        p, ui = self.ui.px, self.ui
        popup = tk.Toplevel(self.root, bg=DIALOG_BORDER, padx=1, pady=1)
        popup.withdraw()
        popup.overrideredirect(True)
        popup.transient(self.root)
        box = tk.Frame(popup, bg=PAPER, padx=p(4), pady=p(4))
        box.pack()
        def close(code=None):
            popup.destroy()
            self.locale.focus_set()
            if code:
                self.set_language(code)
        entries = []
        for code, mark in self.flags.items():
            name = project.NAMES[code] + ("   ✓" if code == self.language else "")
            button = ui.button(box, "  "+name, lambda c=code: close(c), "Choice")
            button.configure(image=mark, compound="left", width=17)
            button.pack(fill="x")
            entries.append(button)
        def step(n):
            focused = popup.focus_get()
            index = entries.index(focused) if focused in entries else 0
            entries[(index+n) % len(entries)].focus_set()
            return "break"
        popup.bind("<Up>", lambda _: step(-1))
        popup.bind("<Down>", lambda _: step(1))
        popup.bind("<Return>", lambda _: popup.focus_get().invoke() if popup.focus_get() in entries else None)
        popup.bind("<Escape>", lambda _: close())
        popup.bind("<ButtonPress-1>", lambda e: close() if e.widget == popup else None)
        popup.update_idletasks()
        left = self.locale.winfo_rootx()
        top = self.locale.winfo_rooty()-popup.winfo_reqheight()-p(5)
        popup.geometry(f"+{left}+{top}")
        popup.deiconify()
        popup.update_idletasks()
        if not popup.winfo_viewable():
            popup.wait_visibility()
        popup.grab_set()
        entries[list(self.flags).index(self.language)].focus_set()
        return popup

    def set_language(self, code):
        if code not in self.flags or code == self.language:
            return
        path = language_setting()
        try:
            if path.is_symlink():
                raise OSError()
            save_result(path, code.encode("ascii"))
        except OSError:
            self.problem("Не удалось сохранить язык SDK")
        self.language = code
        self.ui.cancel_title = self.t("cancel")
        self.translate_home()
        if not self.only_help:
            self.selection_changed()
            self.display_words()
        self.render_close()
        self.render()

    def translate_home(self):
        for widget, key, suffix in self.captions:
            widget.configure(text=self.t(key)+suffix)
        self.root.title("WordBricks SDK")
        self.locale.configure(image=self.flags[self.language], text="  "+self.language.upper(), compound="left")
        if self.update_version:
            self.update_button.configure(text=self.t("update")+" "+self.update_version)
        self.effort_picker.configure(values=[f"×{e}" if e else self.t("automatic") for e in self.efforts])
        self.agent_menu()
        if not self.only_help:
            self.translate_archives()
            self.reader.draw()
            if not self.folder:
                self.local.configure(text=self.t("all"))
            self.prompt.configure(text=self.t("type"))
            index = self.word_language.current()
            self.word_language.configure(values=list(self.search_languages().values()))
            self.word_language.current(max(0, index))
            self.display_words()

    def search_languages(self):
        return {code: name+(" ("+self.t("pilot").lower()+")" if code in project.PILOT else "")
                for code, name in project.UI_NAMES.items()}

    def project_heading(self, parent, key, command, callback):
        ui, p = self.ui, self.ui.px
        heading = tk.Frame(parent, bg=PAPER)
        heading.pack(fill="x")
        self.caption(heading, key, 18, INK, True).pack(side="left")
        row = tk.Frame(heading, bg=PAPER)
        row.pack(side="left", padx=p(10))
        picker = ttk.Combobox(row, state="readonly", width=16, font=ui.font(14), style="W.TCombobox")
        picker.bind("<<ComboboxSelected>>", callback)
        return picker, self.action(row, "another", command, "Link")

    def build_local(self, page):
        ui, p = self.ui, self.ui.px
        self.reader = Comparison(page, self)
        self.cards = cards = tk.Frame(page, bg=PAPER)
        cards.pack(fill="x", pady=(0, p(15)))
        cards.columnconfigure((0, 2), weight=1, uniform="modules")
        cards.columnconfigure(1, minsize=p(14))
        self.module_boxes = {}
        for col, key, var, icon, tint in ((0, "ui", self.ui_module, "interface", "#eff5ff"),
                                          (2, "content", self.content_module, "content", "#f6f3ff")):
            host = tk.Frame(cards, bg=PAPER)
            host.grid(row=0, column=col, sticky="nsew")
            box = ui.card(host, 0, inset=(16, 15), radius=12, fill=tint, expand=True,
                          stroke="#b5c9f2" if key == "ui" else "#cfc4f7")
            style = key + ".SDK.TCheckbutton"
            if tk.TkVersion >= 9:
                ui.style.layout(style, [("Checkbutton.padding", {"sticky":"nswe", "children":[
                    ("SDK.indicator" if key == "ui" else "Content.indicator", {"side":"right", "sticky":""}),
                    ("Checkbutton.focus", {"side":"left", "sticky":"w", "children":[
                        ("Checkbutton.label", {"sticky":"nswe"})]})]})])
            ui.style.configure(style, font=ui.font(16, True), foreground=INK, background=tint, padding=p(2))
            ui.style.map(style, background=[("active", "#e0eaff"), ("!disabled", tint)])
            check = ttk.Checkbutton(box, variable=var, cursor=ui.select, command=self.selection_changed,
                                    style=style, takefocus=True)
            self.bind_text(check, key)
            check.icon = vector(box, icon, p(21), p(21))
            check.configure(image=check.icon, compound="left")
            check.pack(fill="x")
            self.module_boxes[key] = check
            explainer = self.caption(box, key+"Desc", 14, MUTED, wraplength=p(388), justify="left",
                                     cursor=ui.select)
            explainer.pack(anchor="w", pady=(p(5), 0))
            for clickable in (box, explainer):
                clickable.bind("<Button-1>", lambda _, c=check: c.invoke())
        self.project_area = area = tk.Frame(page, bg=PAPER)
        area.pack(fill="x")
        actions = tk.Frame(area, bg=PAPER)
        actions.pack(side="right", padx=(p(6), 0))
        actions.columnconfigure(1, minsize=p(9))
        actions.rowconfigure(0, minsize=p(38))
        self.change = self.action(actions, "choose", self.connect, "Action")
        self.icon(self.change, "folder", 18)
        self.settings = self.action(actions, "config", self.configure, "Action")
        self.local = self.action(actions, "all", self.preview, "Link")
        self.local.grid(row=0, column=0, sticky="nsew")
        self.snippets = self.action(actions, "code", lambda: self.guide("phrases", page=1), "Link")
        left = tk.Frame(area, bg=PAPER)
        left.pack(side="left", fill="x", expand=True)
        self.project_list, self.more_projects = self.project_heading(
            left, "projects", self.connect, self.display_project)
        self.note = ui.label(left, size=13, color=MUTED, wraplength=p(478), justify="left")
        self.note.pack(anchor="w", pady=(p(4), 0))
        self.fold_button = self.action(page, "unfold", self.fold_example, "Link")

    def fold_example(self, state=None):
        frame = self.reader.frame
        if not frame.winfo_exists():
            return
        fold = bool(frame.winfo_manager()) if state is None else state
        if fold:
            frame.pack_forget()
            self.fold_button.pack(before=self.cards, anchor="w")
        else:
            self.fold_button.pack_forget()
            frame.pack(before=self.cards, fill="x")
        self.resize()


    def show_words(self, words=None, source=None, message=""):
        self.search_more.configure(text=self.t("details"))
        grid, ui, p = self.translations, self.ui, self.ui.px
        for child in grid.winfo_children():
            child.destroy()
        self.result_panel.pack_forget()
        self.search_note.pack_forget()
        self.search_note.configure(text=message)
        if not words:
            self.search_note.pack(side="left")
            return
        self.result_panel.pack(side="left", fill="both", expand=True)
        if message:
            ui.label(grid, message, 13, PRIMARY).grid(row=0, column=0, columnspan=3, sticky="w")
        for i, code in enumerate(k for k in project.UI_NAMES if k in words and k != source):
            cell = tk.Frame(grid, bg=grid["bg"], padx=p(6), pady=p(7))
            cell.grid(row=i//3+bool(message), column=i%3, sticky="nsew")
            ui.label(cell, image=self.word_flags[code]).pack(side="left", padx=(0, p(9)))
            ui.label(cell, project.UI_NAMES[code], 12, MUTED).pack(anchor="w")
            ui.label(cell, compact_name(words[code], 27), 15, INK, True,
                     wraplength=p(185), justify="left").pack(anchor="w")

    def build_dictionary(self, page):
        ui, p = self.ui, self.ui.px
        heading = tk.Frame(page, bg=PAPER)
        heading.pack(fill="x")
        self.caption(heading, "lookup", 18, INK, True).pack(side="left")
        self.word_note = ui.label(heading, size=13, color=MUTED)
        self.word_note.pack(side="right")
        row = tk.Frame(page, bg=PAPER)
        row.pack(fill="x", pady=(p(10), p(8)))
        self.search = self.action(row, "find", self.quick_search, "Action")
        self.search.configure(width=13)
        self.search.pack(side="right", fill="y")
        self.word_language = ttk.Combobox(row, state="readonly", width=17, font=ui.font(14),
                                          style="W.TCombobox", values=list(SEARCH_LANGUAGES.values()))
        self.word_language.current(0)
        self.word_language.pack(side="right", fill="y", padx=p(9))
        self.word_language.bind("<<ComboboxSelected>>", lambda _: self.quick_word.focus_set())
        self.word_language.bind("<<ComboboxSelected>>", lambda _: self.show_words(), add="+")
        field = ui.card(row, gap=0, inset=(12, 9), radius=9, expand=True, stroke=BORDER)
        self.icon(ui.label(field), "search", 19).pack(side="left", padx=(0, p(8)))
        self.quick_word = tk.Entry(field, relief="flat", font=ui.font(15), bg=PAPER, fg=INK,
                                   insertbackground=INK, bd=0, width=22, highlightthickness=0)
        self.quick_word.pack(fill="both", expand=True)
        self.prompt = ui.label(field, size=14, color=MUTED, cursor="xterm")
        self.prompt.place(in_=self.quick_word, x=0, rely=.5, anchor="w")
        self.prompt.bind("<Button-1>", lambda _: self.quick_word.focus_set())
        self.quick_word.bind("<FocusIn>", lambda _: self.prompt.place_forget())
        self.quick_word.bind("<FocusOut>", lambda _: None if self.quick_word.get() else
                             self.prompt.place(in_=self.quick_word, x=0, rely=.5, anchor="w"))
        self.quick_word.bind("<Return>", lambda _: self.quick_search())
        self.quick_query = tk.StringVar(self.root)
        self.quick_word.configure(textvariable=self.quick_query)
        self.quick_query.trace_add("write", lambda *_: self.show_words())
        self.results_box = tk.Frame(page, bg=PAPER)
        self.results_box.pack(fill="x")
        self.result_panel = tk.Frame(self.results_box, bg=PAPER)
        self.translations = ui.card(self.result_panel, gap=0, fill="#f3f7fd", inset=(12, 6), radius=12)
        self.translations.columnconfigure((0, 1, 2), weight=1, uniform="terms")
        self.search_note = ui.label(self.results_box, size=14, color=PRIMARY, wraplength=p(690), justify="left")
        self.search_note.pack(side="left")
        self.search_more = self.action(self.results_box, "details", self.search_details, "Link")
        self.search_more.pack(side="right")
        ui.divider(page, 13)
        library_row = tk.Frame(page, bg=PAPER)
        library_row.pack(fill="x")
        self.caption(library_row, "libraries", 18, INK, True).pack(side="left")
        self.game_export = self.action(library_row, "gameExport", self.game_export_window, "Action")
        self.game_export.pack(side="right", padx=(p(8), 0))
        self.action(library_row, "coreExport", self.save_core, "Outline").pack(side="right")
        meta = tk.Frame(page, bg=PAPER)
        meta.pack(fill="x", pady=(p(6), 0))
        self.license = ui.button(meta, "WordBricks / Wiktionary / CC BY-SA 4.0",
                                 lambda: webbrowser.open("https://wordbricks.vet-ka.uz/dictionary"), "Link")
        self.license.pack(side="left")
        self.downloads = {}
        self.archive_panel = tk.Frame(page, bg=PAPER)
        self.archive_button = ui.button(meta, "", self.toggle_archives, "Link")
        self.archive_button.pack(side="right")
        self.archive_anchor = ui.divider(page, 13)
        self.attach_words(page)

    def translate_archives(self):
        shown = bool(self.archive_panel.winfo_manager())
        self.archive_button.configure(text=self.t("archives")+("  ▴" if shown else "  ▾"))
        for key, button in self.downloads.items():
            size = f"{self.archive_info[key]['byteCount']/1e6:.1f}"
            amount = size.replace(".", ",")+" МБ" if self.language == "ru" else size+" MB"
            button.configure(text=self.t("download")+" "+amount)

    def toggle_archives(self):
        if self.archive_panel.winfo_manager():
            self.archive_panel.pack_forget()
        else:
            if not self.downloads:
                try:
                    self.archive_info = archive_metadata()
                except (OSError, ValueError):
                    self.problem(self.t("archiveError"))
                    return
                self.build_archives()
            self.archive_panel.pack(fill="x", before=self.archive_anchor)
        self.translate_archives()
        self.resize()

    def build_archives(self):
        ui, p, page = self.ui, self.ui.px, self.archive_panel
        self.caption(page, "libraryHint", 14, MUTED, wraplength=p(675), justify="left").pack(
            anchor="w", pady=(p(5), p(11)))
        for key, name in (("basic", "basic"), ("detailed", "full")):
            info = self.archive_info[key]
            url = ORIGIN + self.archive_info["version"] + "/" + info["file"]
            if key == "detailed":
                ui.divider(page, 8)
            box = tk.Frame(page, bg=PAPER)
            box.pack(fill="x")
            self.icon(ui.label(box), "package" if key == "basic" else "stack", 42).pack(
                side="left", padx=(0, p(14)))
            link = ui.button(box, "", lambda u=url: webbrowser.open(u), "Outline")
            self.icon(link, "download", 18)
            link.configure(width=21)
            link.pack(side="right", padx=(p(8), 0))
            self.downloads[key] = link
            self.caption(box, name, 16, INK, True).pack(anchor="w")
            self.caption(box, name+"Hint", 14, MUTED, wraplength=p(560), justify="left").pack(
                anchor="w", pady=(p(4), 0))
        ui.label(page, self.archive_info["version"], 13, MUTED).pack(anchor="w", pady=(p(4), 0))

    def attach_words(self, page):
        p = self.ui.px
        attach = tk.Frame(page, bg=PAPER)
        attach.pack(fill="x")
        actions = tk.Frame(attach, bg=PAPER)
        actions.pack(side="right")
        self.add_words = self.action(actions, "attach", self.connect_words, "Action")
        self.word_code = self.action(actions, "code", lambda: self.guide("words", page=1))
        left = tk.Frame(attach, bg=PAPER)
        left.pack(side="left", fill="x", expand=True)
        self.word_list, self.more_words = self.project_heading(
            left, "game", self.connect_words, self.display_words)
        self.caption(left, "gameDesc", 13, MUTED, wraplength=p(542), justify="left").pack(
            anchor="w", pady=(p(5), 0))

    def build_help(self, page):
        ui, p = self.ui, self.ui.px
        if self.only_help:
            self.caption(page, "help", 20, INK, True).pack(anchor="w", pady=(0, p(10)))
        card = ui.card(page, 2, fill=CLOUD, inset=(16, 15), radius=13)
        self.icon(ui.label(card), "status", 42).pack(side="left", padx=(0, p(15)))
        controls = tk.Frame(card, bg=card["bg"])
        controls.pack(side="right", padx=(p(9), 0))
        controls.columnconfigure((0, 2), weight=1, uniform="actions")
        controls.columnconfigure(1, minsize=p(8))
        self.toggle = ui.button(controls, "", self.toggle_job, "Footer")
        self.pause = ui.button(controls, "", self.pause_job, "Start")
        self.reconnect = self.action(controls, "checkNow", self.check_now, "Start")
        for button in (self.toggle, self.pause):
            button.configure(width=11)
        box = tk.Frame(card, bg=card["bg"])
        box.pack(side="left", fill="x", expand=True)
        line = tk.Frame(box, bg=box["bg"])
        line.pack(anchor="w")
        self.badge = ui.label(line, size=12, bold=True)
        self.badge.configure(padx=p(6), pady=p(3))
        self.badge.pack(side="right", padx=p(7))
        self.week_note = ui.label(line, size=17, color=INK, wraplength=p(355), justify="left")
        self.week_note.pack(side="left")
        self.status = ui.label(box, size=13, color=MUTED, wraplength=p(645), justify="left")

        def wrap_status(event):
            if event.width > 1 and event.width != int(self.status["wraplength"]):
                self.status.configure(wraplength=event.width)
        self.status.bind("<Configure>", wrap_status)
        self.status.pack(fill="x", pady=(p(5), 0))
        self.progress = tk.Canvas(box, bg=box["bg"], width=1, height=p(4), bd=0, highlightthickness=0)
        self.progress.bind("<Configure>", self.draw_progress)
        self.progress.pack(fill="x")
        self.rows = {}

        def row(key, icon):
            host = tk.Frame(page, bg=PAPER, padx=p(4), pady=p(19))
            self.rows[key] = host
            if key != "ai" or not self.only_help:
                host.pack(fill="x")
                tk.Frame(page, bg=BORDER, height=1).pack(fill="x")
            self.icon(ui.label(host), icon, 22).pack(side="left", padx=(0, p(16)))
            text = tk.Frame(host, bg=PAPER)
            text.pack(side="left", expand=True, fill="x", padx=(0, p(12)))
            self.caption(text, key, 16, INK, True).pack(anchor="w")
            note = ui.label(text, size=14, color=MUTED, wraplength=p(579), justify="left")
            note.pack(anchor="w", pady=(p(4), 0))
            return host, note

        def picker(host, callback):
            combo = ttk.Combobox(host, state="readonly", width=18, font=ui.font(14),
                                 style="Effort.TCombobox")
            combo.pack(side="right")
            combo.bind("<<ComboboxSelected>>", callback)
            return combo

        host, self.ai_status = row("ai", "spark")
        self.ai_check = picker(host, self.change_ai)
        self.ai_check.configure(postcommand=self.refresh_agents)
        host, self.effort_note = row("effort", "meter")
        self.effort_picker = picker(host, self.change_effort)
        host, hint = row("turbo", "bolt")
        self.bind_text(hint, "turboHint")
        self.turbo_check = self.switch(host, self.turbo, self.change_turbo)
        host, self.login_hint = row("login", "power")
        self.login_check = self.switch(host, self.login_choice, self.change_login)

        links = tk.Frame(page, bg=PAPER)
        links.pack(fill="x", pady=(p(9), 0))
        self.disclosure = self.action(links, "data", self.show_limits, "Link")
        self.icon(self.disclosure, "shield", 21).pack(side="left")
        self.data_action = self.action(links, "pending", self.help_data, "Link")
        self.ai_info = self.action(links, "ai", self.ai_guide, "Link")
        self.help_info = self.action(links, "details", lambda: self.guide("audit"), "Link")
        self.limits = ui.label(page, size=13, color=MUTED, wraplength=p(795), justify="left")

    def show_limits(self):
        self.disclosure_open = not self.disclosure_open
        self.update_limits()
        if self.disclosure_open:
            self.limits.pack(anchor="w", padx=self.ui.px(10), pady=self.ui.px(5))
            self.help_info.pack(side="right")
            if not self.only_help:
                self.ai_info.pack(side="right")
        else:
            self.limits.pack_forget()
            self.help_info.pack_forget()
            self.ai_info.pack_forget()
        self.resize()
        if self.disclosure_open:
            self.viewport.reveal(self.limits)

    def update_limits(self):
        self.disclosure.configure(text=self.t("data") + ("  ⌃" if self.disclosure_open else "  ⌄"))
        n, k = reviewer.limits(self.effort)
        text = self.t("privacy")
        if not self.only_help:
            text += "\n" + self.t("quota", n=n, k=k) + " " + self.t("spent")
        self.limits.configure(text=text)

    def switch(self, parent, variable, command):
        ui = self.ui
        control = ttk.Checkbutton(parent, cursor=ui.select, style="Row.SDK.TCheckbutton",
                                  variable=variable, takefocus=True, command=command)
        control.pack(side="right")
        def bind_row(widget):
            if widget == control:
                return
            widget.configure(cursor=ui.select)
            widget.bind("<Button-1>", lambda _: control.invoke())
            for child in widget.winfo_children():
                bind_row(child)
        bind_row(parent)
        return control

    def agent_menu(self):
        values = [self.t("aiOff"), *(agent.name for agent in self.agent_choices)]
        self.ai_check.configure(values=values)
        self.ai_check.current(0)
        if self.review_worker:
            self.ai_check.set(self.review_worker.agent.name)

    def refresh_agents(self):
        if self.only_help or self.ai_check.instate(["disabled"]):
            return
        self.agent_choices = tuple(reviewer.discover())
        if self.review_worker and self.review_worker.agent not in self.agent_choices:
            self.stop_ai(self.t("lostAgent"))
            if self.state != "off":
                self.save_help()
        elif not self.review_worker:
            self.ai_hint = "" if self.agent_choices else self.t("noAgent")
            self.render_ai()
        self.agent_menu()
