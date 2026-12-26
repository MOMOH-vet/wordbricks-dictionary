"""Android studio projects use Gradle, not the general ARB/JSON wizard."""
import threading
import tkinter as tk
from tkinter import ttk

import android_project as android
from desktop_style import PAPER, PRIMARY, MUTED, INK, RED, SOFT, language_flag
import offline_models
import project


def snippet(models):
    """A compilable session for the first selected route. Never embed a project path."""
    pair = "enru" if "enru" in models else sorted(models)[0]
    return f'''import android.content.Context
import java.io.Closeable
import uz.vetka.wordbricks.connect.WordBricksTranslator

class Labels(context: Context) : Closeable {{
    private val sdk = WordBricksTranslator(context)

    suspend fun translate(text: String) =
        sdk.translate(text, "{pair[:2]}", "{pair[2:]}", interfaceText = true)

    override fun close() = sdk.close()
}}'''


def show_code(app, folder, models=None):
    if models is None:
        try:
            models = android.preview(folder).models
        except (ValueError, OSError):
            app.problem(app.t("androidCheck"))
            return
    ui, p = app.ui, app.ui.px
    win, form = app.dialogue(app.t("code") + "  /  Android")
    win.grab_set()
    ui.label(form, app.t("androidUse"), 14, INK, wraplength=p(516), justify="left").pack(anchor="w")
    value = snippet(models)
    code = tk.Text(form, width=60, height=len(value.splitlines()) + 1, wrap="none",
                   font=("Consolas" if win.tk.call("tk", "windowingsystem") == "win32" else "Courier", -p(13)),
                   background=SOFT, fg=INK, relief="flat", padx=p(12), pady=p(12))
    code.insert("1.0", value)
    code.configure(state="disabled")
    code.pack(fill="both", expand=True, pady=p(14))
    ui.label(form, app.t("androidTools"), 13, MUTED, wraplength=p(516), justify="left").pack(anchor="w")
    actions = tk.Frame(form, bg=PAPER)
    actions.pack(fill="x", pady=(p(14), 0))

    def copy():
        win.clipboard_clear()
        win.clipboard_append(value)
        copy_button.configure(text=app.t("androidCopied"))

    copy_button = ui.button(actions, app.t("androidCopy"), copy, "Action")
    copy_button.pack(side="right")
    ui.button(actions, app.t("dismiss"), win.destroy).pack(side="right", padx=p(8))
    ui.fit(win, 552)
    return win


def wizard(app, folder, background):
    try:
        plan = android.preview(folder)
    except (OSError, ValueError):
        app.problem(app.t("androidCheck"))
        return
    ui, p, t = app.ui, app.ui.px, app.t
    win, form = app.dialogue(t("androidSetup"))
    win.title("WordBricks SDK — " + folder.name)
    win.grab_set()
    if app.page == "local" and app.reader.ready:
        app.fold_example(True)
        win.bind("<Destroy>", lambda e: app.fold_example(False) if e.widget == win else None, add="+")
    cancelled = threading.Event()
    win.bind("<Destroy>", lambda e: cancelled.set() if e.widget == win else None, add="+")
    width = p(490)

    def line(text, color=MUTED, bold=False, size=13):
        label = ui.label(form, text, size, color, bold, wraplength=width, justify="left")
        label.pack(anchor="w", pady=(0, p(5)))
        return label

    line(folder.name, PRIMARY, True, 16)
    line(t("androidPivot"))
    table = tk.Frame(form, bg=PAPER)
    table.pack(fill="x", pady=(p(4), p(8)))
    table.columnconfigure((0, 1, 2), weight=1)
    for col, key in enumerate(("language", "androidFrom", "androidTo")):
        ui.label(table, t(key) if col else "", 13, MUTED, True).grid(row=0, column=col, sticky="w")
    options, controls = {}, []
    cached = tk.BooleanVar(win, False)

    def chosen():
        return [pair for pair, var in options.items() if var.get()]

    def refresh():
        pairs = chosen()
        size = sum(file["size"] for file in android.assets(pairs).values()) if pairs else 0
        hint.configure(text=t("androidSize", size=f"{size / 1_000_000:.1f}") if size else t("oneTarget"),
                       fg=PRIMARY if pairs else RED)
        submit.configure(state="normal" if pairs else "disabled")
        status.configure(text=t("modelStorage") if cached.get() else t("androidBuild"), fg=MUTED)
        ui.fit(win, 534)

    rows = [c for c in project.NAMES if c + "en" in offline_models.MODELS or "en" + c in offline_models.MODELS]
    for row, lang in enumerate(rows, 1):
        name = ui.label(table, "  " + project.NAMES[lang], 14, INK, True)
        name.flag = language_flag(win, lang, p(22))
        name.configure(image=name.flag, compound="left")
        name.grid(row=row, column=0, sticky="w")
        for col, pair in enumerate(("en" + lang, lang + "en"), 1):
            if pair not in offline_models.MODELS:
                continue
            options[pair] = tk.BooleanVar(win, pair in plan.models)
            caption = pair[:2].upper() + " → " + pair[2:].upper()
            box = ttk.Checkbutton(table, text=caption, variable=options[pair], cursor=ui.select, command=refresh,
                                  style="Option.SDK.TCheckbutton")
            box.grid(row=row, column=col, sticky="ew", pady=p(2), padx=(0, p(6)))
            controls.append(box)
    hint = line("", PRIMARY, True, 14)
    check = ttk.Checkbutton(form, text=t("models"), variable=cached, command=refresh,
                            style="Option.SDK.TCheckbutton", cursor=ui.select)
    check.pack(anchor="w", pady=(p(3), p(6)))
    controls.append(check)
    status = line("")
    ui.divider(form, 6)
    names = [file.path.relative_to(folder).as_posix() for file in plan.edits]
    line(t("files") + "   " + ", ".join(["wordbricks/", *names]), INK, True)
    if names:
        line(t("androidLink"))
    line(t("remember"))
    actions = tk.Frame(form, bg=PAPER)
    actions.pack(fill="x", pady=(p(7), 0))

    def start():
        pairs = chosen()
        if not pairs:
            return
        preload = cached.get()
        for control in controls:
            control.configure(state="disabled")
        status.configure(text=t("tryJob"), fg=PRIMARY)
        ui.fit(win, 534)

        def ready(result, error):
            if cancelled.is_set():
                return
            if not error:
                try:
                    android.apply(plan, result)
                except (OSError, ValueError, TypeError):
                    error = True
                else:
                    win.destroy()
                    app.restore_project(active=folder)
                    show_code(app, folder, pairs)
                    return
            for control in controls:
                control.configure(state="normal")
            status.configure(text=t("androidCheck" if error is True else "androidRetry"), fg=RED)
            ui.fit(win, 534)

        background(win, lambda: android.prepare(pairs, preload, cancelled), ready)

    submit = ui.form_actions(actions, win, t("update" if plan.previous else "connect"), start)
    controls.append(submit)
    refresh()
    return win
