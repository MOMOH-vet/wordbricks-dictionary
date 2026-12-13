"""Exercise real Tk controls and the tray bridge. No browser or external submission."""
import json
from pathlib import Path
import sys
import time
import tkinter as tk
from tkinter import ttk

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import developer
import wordbricks

finished = []


def ready(app):
    root = app.root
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
        app.choice.current(1)
        app.toggle.invoke()
        wait_for(lambda: app.state == "done", single)

    def single():
        assert app.report.instate(["!disabled"])
        assert json.loads(Path(".work/block-0.json").read_bytes()) == app.results[0]
        app.report.invoke()
        for child in root.winfo_children():
            if isinstance(child, tk.Toplevel):
                child.destroy()
        app.choice.current(0)
        app.toggle.invoke()
        wait_for(lambda: app.state == "done", done)

    def done():
        assert len(app.results) == 32
        assert json.loads(Path(".work/audit.json").read_bytes()) == wordbricks.audit_summary(app.results)
        root.update_idletasks()
        assert app.quit_button.winfo_ismapped()
        assert app.root.winfo_height() >= app.root.winfo_reqheight(), (root.geometry(), root.winfo_reqheight())
        print("Tray", app.tray, "Tk", tk.TkVersion, "32 blocks, paused, stopped, resumed, exited")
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
    app.run.invoke()
    wait_for(lambda: not app.building, opened)


developer.main(ready)
assert finished
