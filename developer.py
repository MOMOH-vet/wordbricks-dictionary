"""Connect projects to word data and UI translations. Independently watch for new public dictionary releases."""
import atexit
from contextlib import ExitStack, contextmanager
from datetime import datetime, timedelta
import gc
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

from diagnostics import SDK, connection_failure, record
import desktop_releases

# Bind the session before importing modules that locate catalogs from __file__.
# A doctor probe creates Desktop directly and never calls main().
_files = ExitStack()
if _files.enter_context(desktop_releases.session_files(Path(__file__), SDK)):
    atexit.register(_files.close)

from desktop_home import Home, LABELS, SEARCH_LANGUAGES
from desktop_style import (Theme, language_flag, window_text, compact_name,
                           PAGE, PAPER, PRIMARY, MUTED, RED, CLOUD, INK, BORDER, SOFT, TEAL, AMBER)
import connect_install
import android_project
import desktop_android
import core_library
from core_assets import FormReader, installed_forms
import offline_models
import setup_guide
import instance
import login_start
import desktop_update
import preview
import project
import game_project
import weekly
import cloud
import pool
import pool_link
import reviewer
import participation
import publisher
from workload import Capacity
from wordbricks import (BLOCKS, CACHE, Dictionary, download, display_sense, export_game, key as game_key, next_audit,
                        audit, audit_summary, valid_release, encode, save_result, sha)

# Only the replacement process receives this hint. It never grants permission.
AI_REMINDER = "WORDBRICKS_UPDATE_AI_REMINDER"

# Applies only to the public dictionary GET. Queue deliveries and paid reviews
# have independent schedules and must never be replayed by a connectivity check.
AUDIT_RECONNECT = (15, 30, 60, 120, 300)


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


@contextmanager
def tkinter_collection(root):
    """Keep cyclic finalizers for closed dialogs on Tcl's owning thread."""
    # A worker expanding Core can trigger collection of a Tk variable cycle
    # left by a closed dialog. On Aqua its destructor can crash inside Tcl.
    # Only replace automatic scheduling for the duration of this event loop.
    if sys.platform != "darwin" or not gc.isenabled():
        yield
        return
    threshold, middle, oldest = gc.get_threshold()
    passes = 0
    timer = None

    def collect():
        nonlocal timer, passes
        if gc.get_count()[0] >= threshold:
            passes += 1
            # Keep the large, long-lived word index out of frequent sweeps.
            interval = max(1, middle)
            generation = 0
            if passes % interval == 0:
                generation = 1
            if passes >= interval * (oldest or 10):
                generation, passes = 2, 0
            gc.collect(generation)
        timer = root.after(1000, collect)

    gc.disable()
    try:
        timer = root.after(1000, collect)
        yield
    finally:
        try:
            if timer is not None:
                root.after_cancel(timer)
            gc.collect()
        finally:
            gc.enable()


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


class Desktop(Home):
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
    queue_issue = None
    failures = 0
    audit_disconnects = 0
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

        self.book = self.timer = self.resume_state = None
        self.state, self.results, self.session = "off", [], 0
        self.tray = False
        self.menu = tk.Menu(root, tearoff=False)
        self.install_tray()
        self.deferred_projects = at_login and not only_help

        self.update_consent = instance.home() / "desktop-auto-update"
        try:
            enabled = (not self.update_consent.is_symlink() and self.update_consent.is_file()
                       and self.update_consent.stat().st_size==5 and self.update_consent.read_bytes()==b"auto\n")
        except OSError:
            enabled = False
        self.auto_updates = tk.BooleanVar(root, enabled)
        self.folder = self.source = self.config = self.content = None
        self.ui_module = tk.BooleanVar(root, True)
        self.content_module = tk.BooleanVar(root, True)
        self.projects, self.word_folders = [], []
        self.embedded = {}
        self.login_choice = tk.BooleanVar(root, False)
        self.last_check = self.next_check = None
        self.week_status = ""
        self.week_busy = False
        self.week_retry = None
        self.pool_idle = 0
        self.review_worker = None
        self.ai_help = tk.BooleanVar(root, False)
        self.turbo = tk.BooleanVar(root, False)
        self.ai_hint = ""
        self.capacity = Capacity()
        self.load_timer = None
        self.saved = self.previous_audit()
        self.help_scope = None
        self.build_home()
        if not only_help and not self.deferred_projects:
            self.restore_project()
        self.render_close()
        self.render()
        root.protocol("WM_DELETE_WINDOW", self.close)
        if sys.platform == "darwin":
            root.createcommand("tk::mac::Quit", self.quit)
            root.createcommand("tk::mac::ReopenApplication", self.show)
            root.bind("<Command-w>", lambda event: self.close() if event.widget.winfo_toplevel() == root else None)
        if sys.platform == "win32":
            root.iconphoto(True, ui.icon)
        # Keep both dimensions resizable. On Aqua a locked height can pin the
        # native window to a short display even after wm geometry requests more.
        root.resizable(True, True)
        if not only_help:
            root.bind("<FocusIn>", self.refresh_selected, add="+")
        if not at_login:
            root.deiconify()

    def render_close(self):
        self.close_button.pack_forget()
        self.exit_button.pack_forget()
        self.close_note.configure(text=self.t("foot" if self.tray else "noTray"))
        self.close_button.configure(text=self.t("hide" if self.tray else "exit"))
        self.close_button.pack(side="right")
        if self.tray:
            self.exit_button.pack(side="right", padx=(0, self.ui.px(8)))

    def module_controls(self, row, interface, content, command, *, cards=False):
        row.columnconfigure((0, 2), weight=1, uniform="module")
        row.columnconfigure(1, minsize=self.ui.px(12 if cards else 8))
        row.rowconfigure(0, weight=1)
        for col, text, var, name in ((0, self.t("ui"), interface, "interface"), (2, self.t("content"), content, "content")):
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
            self.note.configure(text=self.t("empty" if interface or content else "none"), fg=MUTED)
        elif self.folder in self.embedded:
            self.embedded_status()
        elif self.config or self.content:
            self.module_status()
            if not interface and not content and self.note.cget("fg") != RED:
                self.note.configure(text=self.t("none"), fg=MUTED)
        if hasattr(self, "progress"):
            self.resize()

    def connect(self):
        self.choose(lambda: self.guide("phrases", page=1))

    def connect_words(self):
        return self.choose_words(lambda: self.guide("words", page=1))

    def check_game_packs(self, folder, button, status):
        button.configure(state="disabled")
        status.configure(text="Проверяем наборы…", fg=MUTED)

        def done(result, error):
            button.configure(state="normal")
            if error:
                status.configure(text=self.t("gameLinkError"), fg=RED)
            else:
                status.configure(text=f'Проверено наборов — {len(result["packs"])}. Все данные совпадают с Core.',
                                 fg=PRIMARY)

        background(button, lambda: game_project.inspect(folder), done)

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
        self.game_packs = {}
        self.content_configs = {}
        self.embedded = {}
        self.incomplete = {}
        try:
            links = project.connections()
        except (OSError, ValueError, TypeError):
            self.problem("Не удалось прочитать список проектов")
            links = []
        for link in links:
            folder = Path(link["folder"])
            source = Path(link["arb"]) if link.get("arb") else None
            if link.get("automatic") and folder not in getattr(self, "_languages_checked", set()):
                try:
                    if not connect_install.embedded(folder):
                        project.sync_languages(folder, approved=link["automatic"])
                except (OSError, ValueError, TypeError) as exc:
                    record("build", exc)
                    self.incomplete[folder] = "checkContent" if "content" in link["automatic"] else "checkUI"
                else:
                    self.__dict__.setdefault("_languages_checked", set()).add(folder)
            try:
                config = project.read_config(folder)
            except (OSError, ValueError, TypeError):
                config = None
            try:
                modules = connect_install.embedded(folder)
                if modules:
                    self.embedded[folder] = modules
            except OSError:
                pass
            if link.get("content"):
                try:
                    connected = project.read_content(folder)
                    if connected and connect_install.present(folder, connected["platform"]):
                        self.content_configs[folder] = connected
                except (OSError, ValueError, TypeError):
                    pass
            if link.get("content") and folder not in self.content_configs and folder not in self.embedded:
                self.incomplete[folder] = "checkContent"
            elif link.get("localization") and not (config and "source" in config):
                self.incomplete[folder] = "checkUI"
            if config and "source" in config:
                self.projects.append((folder, source, config))
            elif link.get("localization") or source or link.get("content") or folder in self.embedded:
                self.projects.append((folder, source, None))
            if link.get("game"):
                try:
                    doc = game_project.inspect(folder, verify=False)
                    if doc:
                        self.game_packs[folder] = doc["packs"]
                except (OSError, ValueError):
                    pass
                self.word_folders.append(folder)
                if folder not in self.game_packs:
                    self.missing_words.add(folder)
            elif config and "detailed" in config.get("dictionary", {}):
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
            self.snippets.grid_remove()
            self.change.grid(row=0, column=2, sticky="nsew")
            self.local.configure(text=self.t("all"), state="normal")
            self.folder = self.source = self.config = self.content = None
            if current:
                self.ui_module.set(True)
                self.content_module.set(False)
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
            self.word_note.configure(text=self.t("check"), fg=RED)
            return
        self.word_note.configure(text=self.t("coreInfo", search=len(SEARCH_LANGUAGES),
                                             export=len(core_library.LANGUAGES)), fg=MUTED)

    def save_core(self):
        dest = self.ask(filedialog.asksaveasfilename, parent=self.root, title=self.t("coreExport"),
                        initialfile="wordbricks-core.json", defaultextension=".json",
                        filetypes=[("JSON", "*.json")])
        if dest:
            try:
                core_library.export_public(Path(dest))
            except (ValueError, OSError, KeyError, TypeError):
                self.problem(self.t("coreSaveError"))

    def game_export_window(self, folder=None, completed=None):
        """Choose one Core selection, either standalone or attached to the selected project."""
        ui, p = self.ui, self.ui.px
        win, body = self.dialogue(self.t("gameExport" if folder is None else "attach"))
        win.grab_set()
        if folder is not None:
            ui.label(body, str(folder), 13, INK, True, wraplength=p(426), justify="left").pack(
                fill="x", pady=(0, p(12)))
        names = {k:v for k,v in project.NAMES.items() if k in core_library.LEGACY}
        codes = {v:k for k,v in names.items()}
        default = tuple(SEARCH_LANGUAGES)[self.word_language.current()]
        form = tk.Frame(body, bg=PAPER)
        form.pack(fill="x")
        form.columnconfigure((0, 1), weight=1, uniform="game")
        controls = []
        for index, title in enumerate(("source", "gameTarget", "gameLength", "gameLevel")):
            row, col = divmod(index, 2)
            box = tk.Frame(form, bg=PAPER)
            box.grid(row=row, column=col, sticky="ew", padx=(0, p(8)) if not col else (p(8), 0),
                     pady=(0, p(14)))
            ui.label(box, self.t(title), 13, MUTED).pack(anchor="w", pady=(0, p(5)))
            field = ttk.Combobox(box, state="disabled", style="W.TCombobox", width=17, font=ui.font(14))
            field.pack(fill="x")
            controls.append(field)
        source, target, length, level = controls
        source.configure(values=list(names.values()))
        source.set(names.get(default, names["en"]))
        any_value = self.t("gameAny")
        level.configure(values=(any_value, "1", "2", "3"))
        level.current(0)
        info = ui.label(body, self.t("gamePairs", count="…"), 15, PRIMARY, True, wraplength=p(426), justify="left")
        info.pack(anchor="w")
        ui.label(body, self.t("gameHint" if folder is None else "gameDesc"), 13, MUTED,
                 wraplength=p(426), justify="left").pack(
            fill="x", pady=(p(5), 0))
        ui.divider(body, 14)
        actions = tk.Frame(body, bg=PAPER)
        actions.pack(fill="x")
        book = None

        def selection():
            return dict(source=codes[source.get()], target=codes[target.get()],
                        length=int(length.get()) if length.current() > 0 else None,
                        difficulty=level.current() or None)

        def update(event=None):
            src = codes[source.get()]
            previous = target.get()
            choices = [v for k,v in names.items() if k != src]
            target.configure(values=choices)
            target.set(previous if previous in choices else choices[0])
            options = sorted({len(game_key(r["word"])) for r in book.select(src, codes[target.get()])})
            previous = length.get()
            widths = [any_value, *map(str, options)]
            length.configure(values=widths)
            length.set(previous if previous in widths else any_value)
            count = sum(1 for _ in book.select(**selection()))
            info.configure(text=self.t("gamePairs", count=number(count)), fg=PRIMARY if count else RED)
            submit.configure(state="normal" if count else "disabled")

        def saved(result, error):
            if not error:
                win.destroy()
                if folder is not None:
                    try:
                        project.remember(folder, game_project.path(folder))
                        self.latest_game_pack = (folder, result["id"])
                        self.restore_project(active=folder, words=True)
                    except (OSError, ValueError) as exc:
                        record("build", exc)
                        self.problem(self.t("gameListError"))
                        return
                    if completed:
                        completed()
                return
            for field in controls:
                field.configure(state="readonly")
            for control in actions.winfo_children():
                control.configure(state="normal")
            win.protocol("WM_DELETE_WINDOW", win.destroy)
            win.bind("<Escape>", lambda _: win.destroy())
            update()
            info.configure(text=self.t("coreSaveError" if folder is None else "gameLinkError"), fg=RED)
            ui.fit(win, 480)

        def save():
            if submit.instate(["disabled"]):
                return
            options = selection()
            if folder is None:
                name = "wordbricks-{}-{}.json".format(options["source"], options["target"])
                dest = self.ask(filedialog.asksaveasfilename, parent=win, title=self.t("gameExport"),
                                initialfile=name, defaultextension=".json", filetypes=[("JSON", "*.json")])
                if not dest:
                    return
            for field in (*controls, *actions.winfo_children()):
                field.configure(state="disabled")
            win.protocol("WM_DELETE_WINDOW", lambda: None)
            win.bind("<Escape>", lambda _: "break")
            info.configure(text="…")
            background(win, lambda: (export_game(dest, **options) if folder is None
                                     else game_project.attach(folder, **options)), saved)

        def ready(result, error):
            nonlocal book
            if error:
                info.configure(text=self.t("auditFailed"), fg=RED)
                return
            book = result
            for field in controls:
                field.configure(state="readonly")
                field.bind("<<ComboboxSelected>>", update)
            update()

        submit = ui.form_actions(actions, win, self.t("save"), save)
        submit.configure(state="disabled")
        ui.fit(win, 480)
        background(win, Dictionary, ready)
        return win

    def lookup(self, lang, word, *, remote=None):
        # The quick panel is always offline. An explicit detailed lookup can
        # request one verified language shard if the local index has a form.
        library = core_library.bundled()
        partial = False
        try:
            forms = installed_forms(CACHE, lang) or remote
            local = library.lookup(lang, word, forms=forms) if lang in project.UI_NAMES else []
        except (OSError, ValueError):
            local = library.lookup(lang, word) if lang in project.UI_NAMES else []
            if not local:
                raise
            partial = True
        for extra in weekly.local_matches(lang, word, CACHE/"weekly") + project.local_labels(lang, word):
            if not any(extra["terms"].items() <= r["terms"].items() for r in local):
                local.append(extra)
        return local, partial

    def search_details(self):
        language = tuple(SEARCH_LANGUAGES)[self.word_language.current()]
        return self.search_window(self.quick_word.get().strip(), language=language)

    def quick_search(self):
        if self.search.instate(["disabled"]):
            return
        word = self.quick_word.get().strip()
        language = tuple(SEARCH_LANGUAGES)[self.word_language.current()]
        if not 1 <= len(word) <= core_library.QUERY_LIMIT:
            self.show_words(message=self.t("length"))
            self.quick_word.focus_set()
            return
        self.show_words(message="…")
        for button in (self.search, self.quick_word, self.word_language, self.search_more):
            button.configure(state="disabled")

        def show(result, error):
            for button in (self.search, self.quick_word, self.search_more):
                button.configure(state="normal")
            self.word_language.configure(state="readonly")
            if error:
                self.show_words(message=self.t("offline"))
            else:
                rows, more = result
                # The full form and the base linked from the same spelling
                # are useful in details, but must not be conflated here.
                parents = {r["formOf"]["baseConceptId"] for r in rows if r.get("formOf")}
                rows = [r for r in rows if r.get("match") != "lemma" or r["conceptId"] not in parents]
                choices = {}
                for row in rows:
                    for code, text in row["terms"].items():
                        if text:
                            choices.setdefault(code, {})[text] = None
                words = {code:" / ".join(values) for code,values in choices.items()}
                if any(k != language and k in words for k in project.UI_NAMES):
                    kind = rows[0].get("match")
                    note = ("coreVariants" if len(rows) > 1 else "coreExample" if kind == "example"
                            else "coreLemma" if kind == "lemma" else None)
                    self.show_words(words, language, self.t(note) if note else "")
                else:
                    self.show_words(message=compact_name(words.get(language, ""), 27) or self.t("missing"))
                if more or len(rows) > 1:
                    self.search_more.configure(text=self.t("details")+" …")
            self.resize()
        background(self.root, lambda: self.lookup(language, word), show)

    def resize(self):
        self.viewport.fit()
        width, height = self.root.winfo_reqwidth(), self.root.winfo_reqheight()
        self.root.minsize(width, height)
        if getattr(self, "_preferred_height", None) == height:
            height = max(height, self.root.winfo_height())
        self._preferred_height = self.root.winfo_reqheight()
        self.root.geometry(f"{max(width, self.root.winfo_width())}x{height}")

    def display_project(self, event=None, *, reset=False):
        previous = self.folder
        self.folder, self.source, self.config = self.projects[self.project_list.current()]
        self.content = self.content_configs.get(self.folder)
        linked = self.folder in self.embedded
        self.settings.configure(text=self.t("details" if linked else "config"))
        if self.folder != previous or event or reset:
            self.ui_module.set(bool(self.config or not (self.content or linked)))
            self.content_module.set(bool(self.content or linked))
        if not self.config and not self.content and not linked:
            self.snippets.grid(row=0, column=1)
            self.local.configure(text=self.t("translations"), state="disabled")
            self.note.configure(text=self.t("check"), fg=RED)
        self.selection_changed()

    def embedded_status(self, details=False):
        modules = self.embedded[self.folder]
        native = "Android" in modules
        platforms = [self.t("readerModule") + " Web" if k == "Web" else k for k in modules]
        rows = [self.t("embedded") + " · " + " + ".join(platforms)]
        self.settings.configure(text=self.t("config" if native else "details"))
        self.local.configure(text=self.t("detach"), state="normal")
        if native:
            self.snippets.grid(row=0, column=1, padx=(0, self.ui.px(6)))
        else:
            self.snippets.grid_remove()
        warning = self.incomplete.get(self.folder)
        if self.config:
            src = self.config["source"].upper()
            targets = [r["locale"].upper() for r in self.config["languages"]]
            rows.insert(0, self.t("ui") + " · " + src + " → " + ", ".join(targets))
        if warning:
            rows.append(self.t(warning))
        self.note.configure(text="\n".join(rows), fg=RED if warning else PRIMARY, justify="left")
        if not details:
            return
        if native:
            return desktop_android.wizard(self, self.folder, background)
        from tkinter import messagebox
        if self.config and self.source:
            try:
                coverage = connect_install.interface_coverage(self.folder, self.source, self.config)
                for lang, (count, total, eligible) in coverage.items():
                    rows.append(f"{lang.upper()} · {count}/{total}" + ("" if eligible else " · " + self.t("checkUI")))
            except (OSError, ValueError, TypeError):
                rows.append(self.t("noSource"))
        rows += ["", self.t("externalProject"), "", *(str(p.relative_to(self.folder)) for p in modules.values())]
        self.ask(messagebox.showinfo, self.folder.name, "\n".join(rows), parent=self.root)

    def module_status(self):
        def pair(src, targets):
            return src.upper() + " → " + ", ".join(code.upper() for code in targets)

        self.local.configure(text=self.t("code" if self.content_only() else "translations"), state="normal")
        if self.content_only():
            self.snippets.grid_remove()
        else:
            self.snippets.grid(row=0, column=1, padx=(0, self.ui.px(6)))
        try:
            rows = []
            if self.config and self.ui_module.get():
                status = self.t("ui")
                if self.source:
                    matched, total = project.coverage(self.source, self.config)
                    status = self.t("translations") + f" {matched}/{total}"
                rows.append(status + "   " + pair(self.config["source"], [r["locale"] for r in self.config["languages"]]))
            if self.content and self.content_module.get():
                direction = pair(self.content["source"], self.content["languages"])
                if rows == [self.t("ui") + "   " + direction]:
                    rows[0] = self.t("both") + "   " + direction
                else:
                    rows.append(self.t("content") + "   " + direction)
            if self.ui_module.get() and not self.config:
                rows.append(self.t("setupUI"))
            if self.content_module.get() and not self.content:
                rows.append(self.t("setupContent"))
            warning = self.incomplete.get(self.folder)
            if warning:
                rows.append(self.t(warning))
            self.note.configure(text="\n".join(rows), fg=RED if warning else PRIMARY, justify="left")
        except (OSError, ValueError):
            self.note.configure(text=self.t("noSource"), fg=RED)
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
        path = self.ask(filedialog.askdirectory, parent=self.root, title=self.t("folder"), mustexist=True)
        if path:
            folder = Path(path).resolve()
            try:
                if connect_install.link_existing(folder):
                    self.restore_project(active=folder)
                    return True
            except (OSError, ValueError, TypeError):
                self.problem(self.t("check"))
                return
            return self.configure(folder, completed)

    def choose_words(self, completed=None):
        path = self.ask(filedialog.askdirectory, parent=self.root, title=self.t("attach"), mustexist=True)
        if not path:
            return
        folder = Path(path).resolve()
        try:
            project.connections()
            game_project.path(folder)
            return self.game_export_window(folder, completed)
        except (OSError, ValueError, TypeError) as exc:
            record("build", exc)
            self.problem(self.t("gameLinkError"))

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
        self.update_version = notice.release if notice else ""
        if notice:
            self.update_button.configure(text=self.t("update") + (" до " if self.language == "ru" else " ") + notice.release, style="Update.TButton")
        else:
            self.update_button.configure(text=self.t("update"), style="Quiet.TButton")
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
        win, body = self.dialogue(self.t("updateSDK"))
        self.update_window = win
        ui, p = self.ui, self.ui.px
        ui.label(body, f"SDK {SDK}     Python {sys.version.split()[0]}", 15, INK, True).pack(anchor="w", pady=(0,p(6)))
        ui.label(body, self.t("updateRuntime"), 13, MUTED, justify="left", wraplength=p(405)).pack(anchor="w",pady=(0,p(10)))
        note = ui.label(body, self.t("updating"), 14, MUTED,
                        justify="left", wraplength=p(385))
        note.pack(anchor="w", pady=(0,p(15)))
        ui.divider(body, 8)
        ui.label(body, self.t("archive") + " " + SDK, 15, INK, True).pack(anchor="w")
        check = ui.label(body, self.t("filesNeeded"),
                         13, MUTED, wraplength=p(405), justify="left")
        check.pack(anchor="w",pady=(p(4),p(12)))
        footer = tk.Frame(body,bg=PAPER)
        footer.pack(fill="x")
        close = ui.cancel(footer, win)
        win.grab_set()

        def check_archive():
            path = self.ask(filedialog.askopenfilename, parent=win, title=self.t("verify"),
                            filetypes=[("WordBricks ZIP","*.zip")])
            if not path:
                return
            try:
                verified = publisher.check_zip(path,SDK)
                kind = "Windows, Python " + verified["python"] if verified["kind"]=="windows" else "Source ZIP"
                check.configure(text=self.t("verified") + " SDK " + SDK + ", " + kind +
                                "  " + verified["commit"][:12],fg=TEAL)
            except FileNotFoundError:
                check.configure(text=self.t("filesNeeded"),fg=RED)
            except (OSError, ValueError, TypeError):
                check.configure(text=self.t("mismatch"),fg=RED)
            ui.fit(win,456)

        verify = ui.button(footer,self.t("verify"),check_archive)
        verify.configure(state="disabled",width=14)
        verify.pack(side="right",padx=(0,p(8)))
        ui.button(footer, self.t("release"), lambda: webbrowser.open(
            "https://github.com/MOMOH-vet/wordbricks-dictionary/releases/tag/v"+SDK), "Link").pack(side="left")
        ui.fit(win,456)

        def show_status(message, finished):
            for key in ("upToDate", "updateNet", "updateFailed"):
                if message == LABELS[key]["ru"]:
                    message = self.t(key)
                    break
            note.configure(text=message)
            if finished:
                close.configure(text=self.t("dismiss"))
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
        line("В списке «Мой ИИ» выберите доступную программу. Поддерживаются Codex CLI, "
             "Claude Code и Gemini CLI. Войдите в нужный аккаунт перед подключением.")
        line("Как проходит проверка", True)
        line("Когда придёт задание на проверку, агент запустится в фоне, предложит свой "
             "перевод и завершит работу. Открывать чат не нужно.")
        line("Агент получит открытые слова или реплики, контекст и язык. "
             "Ответы других участников и файлы проектов ему не передаются.")
        launches, positions = reviewer.limits(self.effort)
        line(f"При этом усилии до {launches} запусков и {positions} позиций в сутки. "
             "До 32 позиций за запуск. Счётчики общие для всех агентов.", True)
        line("«Турбо» ускоряет сбор. Лимит ИИ тот же. Стоимость определяет провайдер.")
        line("После сбоя ИИ подождём две минуты и попробуем новое задание. "
             "Тот же запрос не отправим повторно. После двух сбоев подряд ИИ отключится.")
        line("Согласие действует до выхода. После обновления SDK напомнит об ИИ. Перед сменой аккаунта выключите ИИ. "
             "Выберите «Выключено», чтобы остановить новые запуски. Начатый запрос может завершиться.")
        ui.button(body, "Закрыть", win.destroy, "Soft").pack(anchor="e")

    def guide(self, topic, *, page=0):
        if topic == "phrases" and page == 1 and "Android" in self.embedded.get(self.folder, {}):
            return desktop_android.show_code(self, self.folder)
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
        check = ui.button(body, self.t("checkNow"), self.check_now, "Action")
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
        win, body = self.dialogue(self.t("lookup"))
        names = self.search_languages()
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
            show(self.t("type"))

        for i, (code, name) in enumerate(names.items()):
            button = ui.button(languages, name, lambda c=code: select(c))
            if code in project.UI_NAMES:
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
        catalog = FormReader(fetch=download)

        def show(message="", rows=(), more=False):
            output.configure(state="normal")
            output.delete("1.0", "end")
            if message:
                output.insert("end", message, "hint")
            for entry in rows:
                form = entry.get("formOf")
                label = self.t("coreForm", word=form["lemma"]) if form else self.t("coreBase")
                if entry.get("match") == "lemma":
                    label = self.t("coreLemma")
                if entry.get("match") == "example":
                    label += " / " + self.t("coreExample")
                if entry.get("local"):
                    label = self.t("coreLocal")
                output.insert("end", label + "\n", "title")
                for code, text in entry["terms"].items():
                    if text:
                        output.insert("end", code.upper() + "  ", "hint")
                        output.insert("end", text + "     ", "word")
                output.insert("end", "\n" + display_sense(entry) + "\n\n", "hint")
            if more:
                output.insert("end", self.t("corePartial"), "hint")
            output.yview_moveto(0)
            output.configure(state="disabled")

        def result(value, error):
            for widget in (query, submit, *buttons.values()):
                widget.configure(state="normal")
            query.focus_set()
            if error:
                record("lookup", error)
                show(self.t("offline"))
                return
            rows, more = value
            show("" if rows else self.t("missing"), rows, more)

        def search(event=None):
            if submit.instate(["disabled"]):
                return
            word, lang = query.get().strip(), active
            if not 1 <= len(word) <= core_library.QUERY_LIMIT:
                show(self.t("length"))
                return
            for widget in (query, submit, *buttons.values()):
                widget.configure(state="disabled")
            show("…")
            background(win, lambda: self.lookup(lang, word, remote=catalog), result)
        submit = ui.button(row, self.t("find"), search, "Action")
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
            modules = connect_install.embedded(folder)
        except (OSError, ValueError, TypeError):
            self.problem("Проверьте папку проекта, wordbricks.json и wordbricks.connect.json")
            return
        # Configuration can also be opened directly by the guide. Re-probe
        # before offering an install in case the developer just added a package.
        if not modules and not connected and "source" not in current and android_project.candidate(folder):
            return desktop_android.wizard(self, folder, background)
        if modules:
            self.restore_project(active=folder)
            if folder == self.folder and folder in self.embedded:
                return self.embedded_status(details=True)
            return
        same = "source" in current
        source = self.source if folder == self.folder else None
        choices = list(project.UI_NAMES)
        ui_targets = {row["locale"] for row in current.get("languages", [])}
        content_targets = set(connected.get("languages", ()))
        win, form = self.dialogue(self.t("wizard"))
        if self.page == "local" and self.reader.ready:
            self.fold_example(True)
            win.bind("<Destroy>", lambda event: self.fold_example(False) if event.widget == win else None, add="+")
        win.title("WordBricks SDK — " + folder.name)
        win.grab_set()
        interface = tk.BooleanVar(win, self.ui_module.get())
        content = tk.BooleanVar(win, self.content_module.get())
        modules = tk.Frame(form, bg=PAPER)
        modules.pack(fill="x", pady=(0, p(12)))
        self.module_controls(modules, interface, content, lambda: refresh(modules_changed=True))
        different = bool(same and connected and (current["source"] != connected["source"]
                                                   or ui_targets != content_targets
                                                   or current.get("languageSelection") != connected.get("languageSelection")))
        confirmed = tk.BooleanVar(win, False)
        base_content = bool(connected and (not same or not interface.get()))
        initial = connected if base_content else current
        manual = project.manual_targets(initial)
        automatic = tk.BooleanVar(win, "languageSelection" in initial)
        line = tk.Frame(form, bg=PAPER)
        line.pack(fill="x")
        ui.label(line, self.t("source"), 17, INK, True).pack(side="left")
        picker = ttk.Combobox(line, width=13, font=ui.font(14), state="readonly",
                              style="W.TCombobox", values=list(project.UI_NAMES.values()))
        original = initial.get("source", choices[0])
        if not initial:
            found = [lang for lang in choices if connect_install.flutter_strings(folder, lang)]
            if len(found) == 1:
                original = found[0]
            source = connect_install.flutter_strings(folder, original)
        picker.current(choices.index(original))
        picker.pack(side="right")
        flag = ui.label(line)
        flag.pack(side="right", padx=p(8))
        flags = {code: language_flag(win, code, p(24)) for code in choices}
        ui.label(form, self.t("targets"), 16, INK, True).pack(anchor="w", pady=(p(10), p(7)))
        buttons = tk.Frame(form, bg=PAPER)
        buttons.pack(fill="x")
        ui.style.configure("Labels.SDK.TCheckbutton", font=ui.font(15, True), foreground=INK,
                           background=PAPER, focuscolor=PRIMARY)
        selected = {code: tk.BooleanVar(win, code in manual) for code in choices}
        def selected_codes():
            return [code for code in dict.fromkeys([*manual, *choices]) if selected[code].get()]

        def toggle_all():
            nonlocal manual
            if automatic.get():
                manual = selected_codes()
            else:
                for code in choices:
                    selected[code].set(code in manual)
            refresh()
        all_button = ttk.Checkbutton(form, text=self.t("allLanguages"), variable=automatic,
                                     command=toggle_all, cursor=ui.select, style="Labels.SDK.TCheckbutton")
        all_button.pack(anchor="w", pady=(p(5), 0))
        ui.divider(form, 10)
        details = tk.Frame(form, bg=PAPER)
        details.pack(fill="x")
        file_row = tk.Frame(details, bg=PAPER)
        use_words = tk.BooleanVar(win, not same or "wordSource" in current)
        ttk.Checkbutton(file_row, text=self.t("words"), variable=use_words, cursor=ui.select,
                        style="Labels.SDK.TCheckbutton").pack(side="left")
        ui.label(file_row, "CC BY-SA 4.0", 12, MUTED).pack(side="left", padx=p(6))
        row = tk.Frame(details, bg=PAPER)
        ui.label(row, self.t("platform"), 15, INK, True).pack(side="left")
        platform = ttk.Combobox(row, width=11, state="disabled" if connected else "readonly",
                                style="W.TCombobox", font=ui.font(14), values=list(connect_install.PATHS))
        platform.set(connected.get("platform") or connect_install.detect(folder) or "Web")
        platform.pack(side="right")
        download_models = tk.BooleanVar(win, False)
        model_row = ttk.Checkbutton(details, variable=download_models, cursor=ui.select,
                                    command=lambda: show_destination(), style="Labels.SDK.TCheckbutton")
        cancelled = threading.Event()
        win.bind("<Destroy>", lambda event: cancelled.set() if event.widget == win else None, add=True)
        merge = ttk.Checkbutton(details, text=self.t("merge"), variable=confirmed,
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
            lines = [self.t("files")+"   " + ", ".join(files)] if files else []
            if files and automatic.get():
                lines.append(self.t("languageUpdates"))
            if files:
                lines.append(self.t("rememberSource") if interface.get() and source
                             else self.t("remember"))
            original = choices[picker.current()]
            active = [code for code in choices if code != original and selected[code].get()]
            model_row.pack_forget()
            if content.get() and active:
                plan = offline_models.plan(original, active)
                if plan["models"]:
                    size = f'{(plan["modelBytes"]+offline_models.RUNTIME["size"])/1_000_000:.1f}'.replace(".", ",")
                    model_row.configure(text=self.t("models")+f"   ≈ {size} "+("МБ" if self.language=="ru" else "MB"))
                    model_row.pack(anchor="w", pady=(p(5), 0))
                    if download_models.get():
                        lines.append(self.t("modelStorage"))
                else:
                    download_models.set(False)
                if plan["lookup"]:
                    lines.append(self.t("onlyLibrary")+"   " + ", ".join(lang.upper() for lang in plan["lookup"]))
            else:
                download_models.set(False)
            if files and (original in project.PILOT or any(selected[code].get() for code in project.PILOT)):
                pilot = [code.upper() for code in project.PILOT if code == original or selected[code].get()]
                lines.append(self.t("pilot") + " " + ", ".join(pilot) + ". " + self.t("review"))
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
                languages = selected_codes()
                saved = [code for code in manual if code != src] if automatic.get() else languages
                if (connect_install.embedded(folder)
                        or interface.get() and project.read_config(folder) != (current or None)
                        or content.get() and project.read_content(folder) != (connected or None)):
                    error("Настройки изменились. Откройте проект заново")
                    return
                if content.get() and download_models.get() and prepared is None:
                    settings = project.content_config(selected_platform, src, languages)
                    controls = [*options.values(), picker, platform, merge, model_row, submit, all_button,
                                *modules.winfo_children(), *file_row.winfo_children()]
                    enabled = [(widget, widget.cget("state")) for widget in controls
                               if isinstance(widget, (ttk.Button, ttk.Checkbutton, ttk.Combobox))]
                    for widget, _ in enabled:
                        widget.configure(state="disabled")
                    info.configure(text=self.t("tryJob"), fg=PRIMARY)
                    def done(path, failure):
                        for widget, state in enabled:
                            widget.configure(state=state)
                        if failure:
                            error(str(failure) if isinstance(failure, ValueError) else
                                  self.t("failedJob"))
                        elif (path and content.get() and download_models.get() and platform.get() == settings["platform"]
                              and choices[picker.current()] == src and selected_codes() == languages):
                            apply(path)
                        else:
                            error("Выбор языков изменился. Проверьте настройки")
                    background(win, lambda: offline_models.install(settings, cancelled=cancelled), done)
                    return
                target = project.connect(folder, src, saved, words=interface.get() and use_words.get(),
                                         content=selected_platform,
                                         interface=interface.get(), all_languages=automatic.get())
                project.remember(folder, target, source, content_only=not interface.get(),
                                 with_content=content.get())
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
            nonlocal source, base_content, manual
            if modules_changed:
                confirmed.set(False)
                editing_content = bool(connected and (not same or not interface.get()))
                if editing_content != base_content:
                    base_content = editing_content
                    module = connected if editing_content else current
                    lang = module.get("source", choices[0])
                    picker.current(choices.index(lang))
                    manual = project.manual_targets(module)
                    automatic.set("languageSelection" in module)
                    for code, option in selected.items():
                        option.set(code in manual)
            original = choices[picker.current()]
            if event and interface.get():
                source = connect_install.flutter_strings(folder, original)
            flag.configure(image=flags[original])
            selected[original].set(False)
            if automatic.get():
                targets = project.automatic_targets(original, [code for code in manual if code != original])
                for code, option in selected.items():
                    option.set(code in targets)
            column = 0
            for code, button in options.items():
                button.configure(state="disabled" if automatic.get() else "normal")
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
            attach.configure(text=compact_name(source.name, 18) if source else self.t("pickFile"))
            if source:
                detach.pack(side="right")
            else:
                detach.pack_forget()
            hint = ""
            if not interface.get() and not content.get():
                hint = self.t("none")
            elif not any(value.get() for value in selected.values()):
                hint = self.t("oneTarget")
            elif needs_consent and not confirmed.get():
                hint = self.t("separate")
            submit.configure(state="disabled" if hint else "normal")
            if not hint and (same and not interface.get() or connected and not content.get()):
                hint = self.t("retain")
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
        detach = ui.button(file_row, self.t("detach"), detach_strings, "Link")
        submit = ui.form_actions(bottom, win, self.t("save" if same or connected else "connect"), apply)
        options = {}
        for index in range(3):
            buttons.columnconfigure(2*index, weight=1, uniform="languages")
            if index:
                buttons.columnconfigure(2*index-1, minsize=p(8))
        for code in choices:
            options[code] = ttk.Checkbutton(
                buttons, text=project.UI_NAMES[code], command=refresh, variable=selected[code],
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
        if self.folder in self.embedded:
            from tkinter import messagebox
            folder = self.folder
            if self.ask(messagebox.askyesno, folder.name, self.t("unlinkOnly"), default="no", parent=self.root):
                try:
                    project.forget(folder)
                    self.restore_project()
                except (OSError, ValueError):
                    self.problem(self.t("check"))
            return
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
            self.cancel_timer(keep_queue=True)
            self.poll_release()

    def cancel_timer(self, *, keep_queue=False):
        if not keep_queue:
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
        if self.only_help:
            return
        worker = self.review_worker
        calls, positions = reviewer.limits(self.effort)
        value = worker.agent.name if worker else self.t("aiOff")
        if self.ai_check.get() != value:
            self.ai_check.set(value)
        text = self.t("aiHint")
        color = MUTED
        if self.ai_hint:
            text += " " + self.ai_hint
            color = RED
        elif worker:
            left, room = worker.remaining()
            status = ("running" if worker.running else "onHold" if self.state == "paused"
                      else "daily" if not worker.allocation() else "busy" if self.capacity.busy
                      else "network" if self.state == "retry" and self.audit_disconnects
                      else self.queue_issue[0] if self.state == "waiting" and self.queue_issue
                      else "peer" if self.queue_stage == "peer" else "waitTitle")
            reason = self.t(status)
            color = TEAL if worker.running else MUTED
            if worker.retry_at > time.time() and self.state != "paused":
                when = datetime.fromtimestamp(worker.retry_at).strftime("%H:%M:%S")
                reason = self.t("retry", time=when)
                color = AMBER
            text += " " + reason + "\n" + self.t("remaining", n=f"{left}/{calls}", k=f"{room}/{positions}")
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
            self.ai_notice = self.ui.update_notice(SDK, name, self.show, self.dismiss_reminder, self.t)
            self.root.after(20_000, self.hide_ai_notice)
            return
        self.dismiss_reminder()
        if str(self.ai_check.cget("state")) == "disabled":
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
        if self.language != "ru":
            limits = self.t("quota", n=calls, k=positions)
            if effort is not None:
                return self.ask(messagebox.askokcancel, self.t("raise"),
                                f"{agent.name} ×{effort}\n" + limits + " " + self.t("rise"),
                                parent=self.root, default="cancel")
            parts = ([self.t("reconfirm")] if after_update else [])
            parts += [self.t("bill"), self.t("aiHint"), "\n".join(agent.command()), limits, self.t("spent")]
            if self.state == "off":
                parts.append(self.t("alsoHelp"))
            parts.append(self.t("permission"))
            return self.ask(messagebox.askokcancel, self.t("askAgent", name=agent.name),
                            "\n\n".join(parts), parent=self.root, default="cancel")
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
            f"\n\n{entry}\n\nДо {calls} запусков и {positions} позиций в сутки, "
            "включая «Турбо». Это не лимит стоимости. "
            "Перед сменой аккаунта выключите ИИ."
            "\n\nРазрешаете использовать тариф текущего аккаунта до выхода из SDK?"
            + (" Вместе с ИИ включится разовая помощь словарю." if self.state == "off" else ""),
            parent=self.root, default="cancel")

    def start_ai(self, agent, *, reminder=None):
        if self.only_help or str(self.ai_check.cget("state")) == "disabled" or self.review_worker:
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
            if (not approved or session != self.session or str(self.ai_check.cget("state")) == "disabled"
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
                self.cancel_week()  # The user explicitly started this agent.
                self.check_now()

    def change_ai(self, event=None):
        if self.only_help or self.ai_check.instate(["disabled"]):
            return
        self.dismiss_reminder()
        index = self.ai_check.current() - 1
        agent = self.agent_choices[index] if 0 <= index < len(self.agent_choices) else None
        if self.review_worker and agent == self.review_worker.agent:
            return
        # Revoke the previous grant before asking about a different account.
        self.stop_ai()
        if self.state != "off":
            self.save_help()
        if agent:
            self.start_ai(agent)

    def toggle_job(self):
        self.stop_load()
        self.week_status = ""
        self.queue_issue = None
        self.queue_stage, self.failures, self.audit_disconnects = "waiting", 0, 0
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
        self.next_check = None
        session = self.session
        self.state = "loading"
        self.render()

        previous = self.saved["release"] if self.saved else None

        def loaded(book, error):
            if self.session != session:
                return
            self.book = book
            if connection_failure(error) == "network":
                self.audit_disconnects = min(self.audit_disconnects + 1, len(AUDIT_RECONNECT))
            else:
                self.audit_disconnects = 0
            if error:
                record("audit", error)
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
            if self.resume_state == "restart" or self.resume_state == "retry" and self.audit_disconnects:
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
            self.schedule_check(6 * 3600)
            # Preserve an existing queue deadline. If it elapsed while the
            # dictionary was unavailable run_week cleared it without doing work.
            if self.week_retry is None:
                self.run_week()
        elif state == "retry":
            self.schedule_check(AUDIT_RECONNECT[self.audit_disconnects - 1] if self.audit_disconnects else 1800)
        self.render()

    def schedule_check(self, delay):
        state = self.state

        def due():
            if self.timer != timer or self.state != state:
                return
            if self.week_busy:
                # Don't suspend an active delivery or review at its checkpoint.
                self.schedule_check(15)
            else:
                self.poll_release()

        self.next_check = datetime.now() + timedelta(seconds=delay)
        self.timer = timer = self.root.after(delay * 1000, due)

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
        reconnect = self.timer if self.state == "retry" and self.audit_disconnects else None
        self.pulse_busy = True
        def ping():
            if not gate.stopped and self.state not in ("paused", "off"):
                return cloud.pulse(CACHE/"weekly", scope, stage)
        def done(value,error):
            self.pulse_busy = False
            if self.state == "off":
                self.render()
            elif (value is True and error is None and reconnect is not None and self.timer == reconnect
                  and self.state == "retry" and self.capacity is gate and self.help_scope == scope):
                # Only an acknowledged heartbeat from this same wait can bring
                # the public check forward. It cannot grant or renew AI consent.
                self.check_now()
        background(self.root, ping, done)

    def run_week(self, retry=False):
        if retry:
            self.week_retry = None
        folder = CACHE/"weekly"
        if self.state != "waiting" or self.week_busy or not (folder/"slot.json").is_file():
            return
        self.queue_issue = None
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
                missing = (isinstance(error, FileNotFoundError) and isinstance(error.filename, (str, Path))
                           and Path(error.filename).parent == weekly.SCHEDULE.parent)
                record("review" if review_error else "catalog" if missing else "contribute", error)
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
                              "cli-format": "Неверный формат ответа ИИ",
                              "cli-count": "Число переводов не совпало с заданием",
                              "cli-length": "Перевод длиннее 64 символов",
                              "cli-text": "Недопустимые символы или пустой перевод",
                              "cli-exit": "Проверьте вход и версию CLI",
                              "cli-local": "Проверьте доступ к файлам"}.get(
                                  error.code if review_error else "", "Проверьте настройки ИИ")
                    self.stop_ai(f"{worker.agent.name}. {reason}")
                    self.save_help()
                elif coordinated and self.state == "waiting":
                    self.queue_stage = "retry"
                    self.failures = min(self.failures + 1, 4)
                    minutes = (1, 2, 5, 15)[self.failures-1]
                    issue = ("missingCatalog" if missing else
                             "network" if connection_failure(error) == "network" else "taskFailed")
                    self.queue_issue = issue, (datetime.now() + timedelta(minutes=minutes)).strftime("%H:%M:%S")
                    self.week_status = self.t(issue)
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
            record("audit", exc)
            self.book = None
            self.resume("retry")
            return
        self.render()

    def render(self):
        self.watch_load()
        active = self.state != "off"
        reconnecting = self.state == "retry" and self.audit_disconnects > 0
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
        note = self.t("cycle", n=self.effort*pool.CAP if self.effort else 80)
        if self.cycle_done:
            note = self.t("batches") + f"  {self.cycle_done}/{self.effort}"
        self.effort_note.configure(text=note if role==weekly.CLOUD else self.t("effortHint"))
        self.login_hint.configure(text=self.t("loginHint" if active else "loginFirst"))
        self.update_limits()
        if role!=weekly.CLOUD:
            self.turbo.set(False)
            self.capacity.turbo = False
        self.login_choice.set(self.login_enabled)
        self.login_check.configure(state="normal" if active else "disabled")
        self.ai_check.configure(state="readonly" if permitted else "disabled")
        self.render_ai(fit=False)
        self.toggle.configure(text=self.t("stop" if active else "start"),
                              style="Footer.TButton" if active else "Start.TButton")
        if active:
            self.data_action.pack_forget()
            self.pause.configure(text=self.t("resume" if self.state == "paused" else "pause"),
                                 style="Footer.TButton" if reconnecting else "Start.TButton")
            self.pause.grid(row=0, column=2, sticky="nsew")
        else:
            self.pause.grid_remove()
            self.data_action.pack(side="right")
            self.data_action.configure(state="disabled" if self.week_busy or self.pulse_busy else "normal")
        self.toggle.grid(row=0, column=0, columnspan=1 if active else 3, sticky="nsew")
        if reconnecting:
            self.reconnect.configure(state="disabled" if self.week_busy else "normal")
            self.reconnect.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(self.ui.px(7), 0))
        else:
            self.reconnect.grid_remove()

        progress = f"{len(self.results)} из {BLOCKS}"
        when = self.next_check.strftime("%H:%M:%S" if reconnecting else "%H:%M") if self.next_check else ""
        done = f" {BLOCKS}/{BLOCKS}" if self.saved else ""
        caption = {"off": "До выхода из SDK. Автозапуск можно включить отдельно.",
                   "loading": "Проверяем версию словаря…", "running": "Проверено " + progress,
                   "paused": "Пауза сохранится после перезапуска." if self.login_enabled else "Пауза до продолжения или выхода.",
                   "retry": self.t("auditRetry", time=when),
                   "waiting": f"Сверено{done} на ПК. Следующая проверка словаря в {when}"}[self.state]
        enabled = "Включена" if self.login_enabled else "До выхода"
        badge, color, fill = (enabled, TEAL, "#dbf6f0") if active else ("Выключена", MUTED, CLOUD)
        headline = "Добровольный сбор открытых слов"
        if self.only_help:
            headline = "Сбор открытых слов без проектов и ИИ"
        if self.state == "paused":
            badge, color, fill = "На паузе", AMBER, "#fff1d7"
            headline = "Сверено " + progress if self.resume_state == "running" else "Новые задания не запрашиваются"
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
            headline = self.t("offTitle")
            caption = self.t("offText")
        if self.language != "ru":
            badge = self.t("enabled" if self.login_enabled else "session") if active else self.t("aiOff")
            if self.state == "paused":
                badge, headline, caption = self.t("onHold"), self.t("pausedTitle"), self.t("pausedText")
            elif active and self.state != "retry":
                headline = self.t("loading" if self.state == "loading" else "running")
                caption = f"{len(self.results)}/{BLOCKS}"
                if self.state == "waiting":
                    headline = self.t("running" if self.week_busy else
                                      "peer" if self.queue_stage == "peer" else "waitTitle")
                    caption = self.t("waiting", time=when) if when else self.t("waitText")
                if self.capacity.busy:
                    badge, headline = self.t("onHold"), self.t("busy")
            elif not active:
                headline, caption = self.t("offTitle"), self.t("offText")
        if reconnecting:
            headline, color, fill = self.t("network"), AMBER, "#fff1d7"
        elif self.state == "retry":
            badge, headline, color, fill = self.t("error"), self.t("auditFailed"), RED, "#ffeaee"
        elif self.state == "waiting" and self.queue_issue and not self.capacity.reason:
            issue, retry = self.queue_issue
            headline = self.t(issue)
            if issue == "missingCatalog":
                badge, color, fill = self.t("error"), RED, "#ffeaee"
                caption = self.t("restartDesktop")
            else:
                color, fill = AMBER, "#fff1d7"
                caption = self.t("retry", time=retry)
        if not active and self.stopped_notice:
            caption = "Завершаем текущую операцию…" if self.week_busy or self.pulse_busy else self.stopped_notice
        if self.login_warning:
            caption = self.login_warning
            color, fill = RED, "#ffeaee"
        if active and not self.badge.winfo_manager():
            self.badge.pack(side="right", padx=self.ui.px(7))
        elif not active:
            self.badge.pack_forget()
        self.badge.configure(text=badge, fg=color, bg=fill)
        self.week_note.configure(text=headline, fg=color if active else INK, font=self.ui.font(17, True))
        self.status.configure(text=caption, fg=RED if color == RED else MUTED)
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
        self.progress.configure(bg=BORDER if show else self.progress.master["bg"])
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
        menu.add_command(label="Открыть WordBricks SDK" if self.language == "ru" else self.t("open"), command=self.show)
        menu.add_separator()
        menu.add_command(label=self.badge.cget("text"), state="disabled")
        menu.add_command(label=self.week_note.cget("text"), state="disabled")
        menu.add_command(label=self.status.cget("text"), state="disabled")
        if self.review_worker:
            menu.add_command(label=self.ai_status.cget("text").replace("\n", "   "), state="disabled")
        if self.state != "off":
            menu.add_command(label=self.pause.cget("text"), command=self.pause_job)
            menu.add_command(label="Выключить помощь" if self.language == "ru" else self.t("stop"), command=self.toggle_job)
        else:
            menu.add_command(label="Помогать до выхода" if self.language == "ru" else self.t("start"), command=self.toggle_job)
        menu.add_separator()
        menu.add_command(label=self.t("exit"), command=self.quit)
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
    with _files, instance.exclusive(state / "desktop.lock") as acquired:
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
        if sys.platform == "darwin" and on_ready is None:
            import mac_tray
            handoff = mac_tray.needs_fresh_process()
        else:
            handoff = False
        if not handoff:
            return run(on_ready, root, signal_path, only_help=only_help, at_login=at_login)
    # A second click still signals the existing window. Start a fresh
    # interpreter only after releasing the singleton lock.
    if root is not None:
        root.destroy()
    mac_tray.start_fresh(desktop_update.command, AI_REMINDER)


def _relaunch(only_help, background_restart):
    args = ["--at-login", "--after-update"] if background_restart else []
    if only_help:
        args.append("--contribute-only")
    if sys.platform == "darwin":
        import mac_tray
        if mac_tray.request_restart(args, os.environ.get(AI_REMINDER)):
            return False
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
        with tkinter_collection(app.root):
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
