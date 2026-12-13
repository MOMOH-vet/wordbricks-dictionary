"""Exercise real Tk controls and the tray bridge. No browser or external submission."""
import faulthandler
import json
from pathlib import Path
import sys
import time
import tempfile
from unittest.mock import patch
import tkinter as tk
from tkinter import ttk

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import developer
import wordbricks

if sys.stderr is not None:
    faulthandler.dump_traceback_later(65, exit=True)

finished = []
temp = tempfile.TemporaryDirectory()
folder = Path(temp.name)
developer.CACHE = folder
developer.project.LINK = folder / "project.json"
def available(previous):
    if previous:
        return None
    book = wordbricks.Dictionary()
    book.prepare()
    book.release = {"version":book.version, "manifest":"fixture"}
    return book
developer.next_audit = available



def ready(app):
    root = app.root
    def unexpected_problem(text):
        raise AssertionError(text)
    app.problem = unexpected_problem
    def background_error(message):
        if sys.stderr is not None:
            print(str(message), file=sys.stderr, flush=True)
        app.quit()
    root.createcommand("bgerror", background_error)
    deadline = time.monotonic() + 35

    def wait_for(condition, then):
        if time.monotonic() > deadline:
            raise TimeoutError(app.state)
        if condition():
            then()
        else:
            root.after(50, wait_for, condition, then)

    def opened():
        assert app.local.instate(["!disabled"]), app.note.cget("text")
        assert app.state == "off"
        app.local.invoke()
        children = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
        assert len(children) == 1
        win = children[0]

        def widgets(parent):
            for child in parent.winfo_children():
                yield child
                yield from widgets(child)

        picker = next(w for w in widgets(win) if isinstance(w, ttk.Combobox))
        text = next(w for w in widgets(win) if isinstance(w, tk.Text))

        def change():
            picker.current(1)
            picker.event_generate("<<ComboboxSelected>>")
            wait_for(lambda: picker.instate(["!disabled"]), checked)

        def checked():
            assert "Leaderboard" in text.get("1.0", "end")
            win.destroy()
            app.toggle.invoke()
            app.pause.invoke()
            assert app.state == "paused"
            wait_for(lambda: app.book is not None, loaded)

        wait_for(lambda: picker.instate(["!disabled"]), change)

    def loaded():
        assert app.state == "paused" and not app.results
        app.pause.invoke()
        assert len(app.results) == 1
        app.pause.invoke()
        root.after(320, paused)

    def paused():
        assert len(app.results) == 1 and app.state == "paused"
        if app.tray:
            root.tk.call(root.protocol("WM_DELETE_WINDOW"))
            assert root.state() == "withdrawn"
            app.pause.invoke()
            wait_for(lambda: len(app.results) >= 3, restore)
        else:
            app.pause.invoke()
            restore()

    def restore():
        if app.tray:
            assert root.state() == "withdrawn"
            root.tk.call(root.tk.call("tk", "systray", "configure", "-button1"))
            assert root.state() != "withdrawn"
        app.toggle.invoke()
        assert app.state == "off" and app.timer is None and not app.results
        app.toggle.invoke()
        wait_for(lambda: app.state == "waiting", done)

    def done():
        assert len(app.results) == wordbricks.BLOCKS
        assert json.loads((folder/"latest-audit.json").read_bytes())["audit"] == wordbricks.audit_summary(app.results)
        assert app.timer is not None
        app.pause.invoke()
        assert app.state == "paused" and app.timer is None
        app.pause.invoke()
        assert app.state == "waiting" and app.timer is not None
        app.toggle.invoke()
        app.toggle.invoke()
        wait_for(lambda: app.state == "waiting", unchanged)

    def unchanged():
        assert "Следующая проверка" in app.status.cget("text")
        assert app.progress.find_all() and app.next_check is not None
        old = app.last_check
        app.guide("audit")
        info = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
        button(info, "Проверить сейчас").invoke()
        info.destroy()
        assert app.state == "loading"
        wait_for(lambda: app.state == "waiting" and app.last_check != old, checked_again)

    def checked_again():
        assert not app.results
        app.toggle.invoke()
        root.update_idletasks()
        assert app.close_button.winfo_ismapped()
        assert app.root.winfo_height() >= app.root.winfo_reqheight(), (root.geometry(), root.winfo_reqheight())
        if app.tray:
            app.close_button.invoke()
            assert app.state == "off" and app.timer is None and root.state() == "withdrawn"
            root.tk.call(root.tk.call("tk", "systray", "configure", "-button1"))
            assert root.state() != "withdrawn"
        app.guide("audit")
        guide = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
        slot = next(w for w in descendants(guide) if isinstance(w, ttk.Combobox))
        slot.current(2)
        slot.event_generate("<<ComboboxSelected>>")
        assert developer.weekly.enabled(folder/"weekly") == "2"
        before = set(root.tk.call("after", "info"))
        guide.destroy()
        assert before - set(root.tk.call("after", "info")), "Guide polling must stop on close"
        print("Tray", app.tray, "Tk", tk.TkVersion, "linked, paused, stopped, resumed, idle, exited")
        app.remove_tray()
        app.close()
        finished.append(True)

    def fail(*args):
        sys.excepthook(*args)
        app.quit()

    root.report_callback_exception = fail
    root.after(40000, app.quit)
    assert app.state == "off"
    for image in (app.ui.small, app.ui.icon):
        n = image.width()
        assert all(image.transparency_get(x, y) for x in (0, n-1) for y in (0, n-1))
        assert not image.transparency_get(n//2, n//2)
    if tk.TkVersion >= 9 and sys.platform in ("win32", "darwin"):
        assert app.tray
    if sys.platform in ("darwin", "win32"):
        assert "echo" in str(root.cget("cursor")), root.cget("cursor")
        assert "echo-select" in str(app.change.cget("cursor"))
        assert "echo-select" in str(app.project_list.cget("cursor")), app.project_list.cget("cursor")
    def descendants(parent):
        for w in parent.winfo_children():
            yield w
            yield from descendants(w)

    def button(parent, text):
        return next(w for w in descendants(parent) if isinstance(w,ttk.Button) and w.cget("text")==text)

    assert app.folder is None
    main_buttons = [w.cget("text") for w in descendants(root) if isinstance(w,ttk.Button)]
    assert not set(main_buttons).intersection({"Отчёт","Демо с GitHub","Скрыть","Выйти"})
    with patch.object(developer.filedialog,"askdirectory",return_value=str(folder)):
        app.change.invoke()
    form = next(w for w in root.winfo_children() if isinstance(w,tk.Toplevel))
    assert button(form,"English").cget("image")
    button(form,"English").invoke()
    button(form,"Français").invoke()
    button(form,"Подключить").invoke()
    assert app.source is None and (folder/"wordbricks.json").is_file()
    app.settings.invoke()
    form = next(w for w in root.winfo_children() if isinstance(w,tk.Toplevel))
    with patch.object(developer.filedialog,"askopenfilename",return_value="examples/ru.arb"):
        button(form,"Выбрать ARB").invoke()
    button(form,"Сохранить").invoke()
    app.restore_project()
    assert app.source == Path("examples/ru.arb").resolve()
    for topic in ("words", "phrases"):
        app.guide(topic)
        guide = next(w for w in root.winfo_children() if isinstance(w,tk.Toplevel))
        button(guide, "Скопировать промпт для агента")
        guide.destroy()
    other = folder / "Second"
    other.mkdir()
    with patch.object(developer.filedialog, "askdirectory",return_value=str(other)):
        app.add_words.invoke()
        app.change.invoke()
    form = next(w for w in root.winfo_children() if isinstance(w,tk.Toplevel))
    button(form,"Français").invoke()
    button(form,"Подключить").invoke()
    assert len(app.projects) == 2 and app.folder == other.resolve()
    assert app.config["dictionary"]["detailed"]["rows"] == "entries.jsonl"
    with patch.object(developer.filedialog, "askdirectory",return_value=str(folder)):
        app.add_words.invoke()
    app.restore_project()
    assert len(app.word_folders) == 2 and app.folder == other.resolve()
    app.project_list.current(next(i for i,r in enumerate(app.projects) if r[0] == folder.resolve()))
    app.display_project()
    assert app.source == Path("examples/ru.arb").resolve()
    assert app.config["languages"][0]["locale"] == "en"
    root.update_idletasks()
    assert app.local.winfo_ismapped() and app.settings.winfo_ismapped()
    assert app.note.winfo_width() >= app.note.winfo_reqwidth()
    opened()


developer.main(ready)
temp.cleanup()
assert finished
if sys.stderr is not None:
    faulthandler.cancel_dump_traceback_later()
